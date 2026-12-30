"""«Duplio» в Проводнике: настоящие облачные файлы Windows во временной папке; читает и трогает их другой процесс, как любая программа."""

import hashlib
import io
import os
import random
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import winreg

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import explorercore as X  # noqa: E402
from gallerycore import Shot  # noqa: E402

ME, OTHER = "00112233445566ff", "aabbccddeeff0011"
WHEN = 1_700_000_000_000
READ = "import sys,hashlib;print(hashlib.sha256(open(sys.argv[1],'rb').read()).hexdigest())"


COPY = "import _winapi;_winapi.CopyFile2(sys.argv[1],sys.argv[2],0)"      # open() и read() Python настоящую ошибку Windows прячут


def other(code, *args, timeout=40):
    """Другая программа: (что напечатала, код ошибки Windows или 0)."""
    code = "import sys\ntry:\n" + "".join("    " + x + "\n" for x in code.split(";")) + "except OSError as e: print('!',e.winerror or e.errno)"
    out = subprocess.run([sys.executable, "-c", code, *args], capture_output=True, text=True, timeout=timeout).stdout.strip()
    return ("", int(out.split()[-1])) if out.startswith("!") else (out, 0)


class Phone:
    """Телефон: номер → байты; отдаёт из своего потока, как сервер."""

    def __init__(self, test, bodies):
        self.t, self.bodies, self.asked, self.stopped, self.online, self.slow = test, bodies, [], [], True, 0

    def ask(self, phone, job, i):
        self.asked.append((phone, i))
        if self.online:
            threading.Thread(target=self.send, args=(job, i), daemon=True).start()
        return self.online

    def send(self, job, i):
        body, cloud = self.bodies[i], self.t.cloud
        if cloud.accept(job, i, len(body)):
            for at in range(0, len(body), 70_000):
                time.sleep(self.slow)
                if not cloud.write(job, body[at:at + 70_000]):
                    return


@unittest.skipUnless(X.possible(), "Windows без облачных файлов")
class Folder(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="explorer_")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.root = os.path.join(self.dir, "Duplio")
        r = random.Random(1)
        self.phone = Phone(self, {1: r.randbytes(3_000_001), 2: r.randbytes(500), 3: r.randbytes(9_000_000), 4: b"MZ" * 50, 5: r.randbytes(500), 6: r.randbytes(4096)})
        self.cloud = X.Cloud(self.root, self.phone.ask, lambda p, j: self.phone.stopped.append(p))
        self.cloud.start()
        self.addCleanup(self.cloud.remove)
        self.shots = [self.shot(1, "a.jpg"), self.shot(2, "b.JPG"), self.shot(3, "видео 😀.mp4"), self.shot(4, "c.jpg.exe"), self.shot(5, "a.jpg"),
                      self.shot(6, "s.png", "Screenshots")]
        self.cloud.files(ME, "S24 Ultra", self.shots, lambda a: {"Camera": "Камера"}.get(a, a))
        self.cam = os.path.join(self.root, "S24 Ultra", "Камера")

    def shot(self, i, name, album="Camera", mtime=WHEN):
        return Shot(i, name.endswith("mp4"), WHEN, len(self.phone.bodies[i]), mtime, name, 0, album)

    def local(self, name):
        return not os.lstat(os.path.join(self.cam, name)).st_file_attributes & X.RECALL

    def until(self, cond, sec=8):
        end = time.monotonic() + sec
        while not cond() and time.monotonic() < end:
            time.sleep(0.05)
        return cond()

    def sha(self, name, i):
        self.assertEqual(other(READ, os.path.join(self.cam, name)), (hashlib.sha256(self.phone.bodies[i]).hexdigest(), 0), name)
        self.assertTrue(self.until(lambda: self.local(name) and not self.cloud.pulls), f"{name}: теперь на диске")      # отметку Windows ставит чуть позже последних байт

    def test_everything_is_seen_and_nothing_is_fetched(self):
        self.assertEqual(sorted(os.listdir(self.cam)), sorted(["a.jpg", "a (2).jpg", "b.JPG", "видео 😀.mp4"]), "программа под видом снимка сюда не попала")
        self.assertEqual(os.listdir(os.path.join(self.root, "S24 Ultra", "Screenshots")), ["s.png"])
        st = os.stat(os.path.join(self.cam, "a.jpg"))
        self.assertEqual((st.st_size, round(st.st_mtime * 1000)), (3_000_001, WHEN))
        self.assertEqual((self.phone.asked, self.local("a.jpg")), ([], False))

    def test_reads_byte_for_byte(self):
        for name, i in (("a.jpg", 1), ("a (2).jpg", 5), ("видео 😀.mp4", 3), ("b.JPG", 2)):
            self.sha(name, i)
        n = len(self.phone.asked)
        self.sha("a.jpg", 1)
        self.assertEqual(len(self.phone.asked), n, "уже здесь — второй раз не везём")

    def test_several_at_once(self):
        self.phone.slow = 0.01
        got = []
        t = [threading.Thread(target=lambda n=n: got.append(other(READ, os.path.join(self.cam, n)))) for n in ("a.jpg", "видео 😀.mp4", "b.JPG")]
        [x.start() for x in t]
        [x.join() for x in t]
        self.assertEqual({g[0] for g in got}, {hashlib.sha256(self.phone.bodies[i]).hexdigest() for i in (1, 2, 3)})

    def test_asked_in_pieces(self):
        """Копирование просит файл кусками, в несколько потоков и повторно, а телефон шлёт его один раз и с начала (31.12.2026: зависало)."""
        want, out = hashlib.sha256(self.phone.bodies[3]).hexdigest(), os.path.join(self.dir, "o")
        for n in range(6):
            self.phone.online = False
            self.assertEqual(other(COPY, os.path.join(self.cam, "видео 😀.mp4"), out), ("", 388))
            self.phone.online = True
            self.phone.asked.clear()
            self.assertEqual(other(COPY + ";print(1)", os.path.join(self.cam, "видео 😀.mp4"), out, timeout=20), ("1", 0))
            with open(out, "rb") as f:
                self.assertEqual(hashlib.sha256(f.read()).hexdigest(), want)
            self.assertLessEqual(len(self.phone.asked), 2, "не на каждый кусок заново")
            self.assertTrue(self.until(lambda: self.cloud.free(os.path.join(self.cam, "видео 😀.mp4"))))

    def test_phone_is_away(self):
        self.phone.online = False
        t = time.monotonic()
        self.assertEqual(other(COPY, os.path.join(self.cam, "a.jpg"), os.path.join(self.dir, "o")), ("", 388), "«нет доступа к сети»")
        self.assertLess(time.monotonic() - t, 5, "сразу, а не через минуту")
        self.phone.online = True
        self.sha("a.jpg", 1)

    def test_link_breaks_in_the_middle(self):
        self.phone.slow = 0.05
        threading.Timer(1, lambda: self.cloud.lost(ME)).start()
        self.assertEqual(other(COPY, os.path.join(self.cam, "видео 😀.mp4"), os.path.join(self.dir, "o")), ("", 388))
        self.assertFalse(os.path.exists(os.path.join(self.dir, "o")), "обрезанной копии нет")
        self.assertFalse(self.cloud.pulls)

    def test_changed_on_the_phone_is_not_given(self):
        self.phone.bodies[1] += b"1"
        self.assertEqual(other(COPY, os.path.join(self.cam, "a.jpg"), os.path.join(self.dir, "o"))[1], 389)

    def test_nothing_can_be_deleted_or_moved(self):
        a, away = os.path.join(self.cam, "a.jpg"), os.path.join(self.dir, "a.jpg")
        self.assertNotEqual(other("import os;os.remove(sys.argv[1])", a)[1], 0)
        self.assertNotEqual(other("import os;os.rename(sys.argv[1],sys.argv[2])", a, away)[1], 0)
        self.assertNotEqual(other("import os;os.rename(sys.argv[1],sys.argv[2])", a, os.path.join(self.cam, "z.jpg"))[1], 0)
        self.assertTrue(os.path.lexists(a) and not os.path.exists(away))
        self.assertEqual(self.phone.asked, [])
        self.assertEqual(other("import shutil;shutil.copy(sys.argv[1],sys.argv[2])", a, away)[1], 0, "а скопировать можно")
        with open(away, "rb") as f:
            self.assertEqual(f.read(), self.phone.bodies[1])
        self.assertFalse(os.stat(away).st_file_attributes & (X.RECALL | 1), "копия — обычный файл")

    def test_follows_the_phone(self):
        self.sha("b.JPG", 2)
        new = [self.shot(1, "a.jpg"), self.shot(5, "new.jpg"), self.shot(3, "видео 😀.mp4", mtime=WHEN + 60_000)]
        self.cloud.files(ME, "S24 Ultra", new, lambda a: "Камера")
        self.assertEqual(sorted(os.listdir(self.cam)), sorted(["a.jpg", "new.jpg", "видео 😀.mp4"]))
        self.assertEqual(round(os.stat(os.path.join(self.cam, "видео 😀.mp4")).st_mtime * 1000), WHEN + 60_000)
        self.assertFalse(os.path.exists(os.path.join(self.root, "S24 Ultra", "Screenshots")), "опустевший альбом ушёл")
        self.sha("new.jpg", 5)

    def test_several_phones(self):
        self.cloud.files(OTHER, "S24 Ultra", [self.shot(2, "x.jpg")], lambda a: "Камера")
        self.assertEqual(sorted(os.listdir(self.root)), ["S24 Ultra", "S24 Ultra (2)"])
        x = os.path.join(self.root, "S24 Ultra (2)", "Камера", "x.jpg")
        self.assertEqual(self.cloud.find(x)[0], OTHER)
        self.assertEqual(other(READ, x)[1], 0)
        self.assertEqual(self.phone.asked, [(OTHER, 2)])
        self.cloud.forget(OTHER)
        self.assertEqual(os.listdir(self.root), ["S24 Ultra"])

    def test_after_restart(self):
        """Duplio закрыли: файлы видны, но не открываются; открыли — всё как было, лишнего не осталось."""
        self.sha("b.JPG", 2)
        self.cloud.stop()
        self.assertIn("a.jpg", os.listdir(self.cam))
        self.assertNotEqual(other(READ, os.path.join(self.cam, "a.jpg"))[1], 0)
        self.cloud = X.Cloud(self.root, self.phone.ask, lambda p, j: None)
        self.cloud.start()
        self.cloud.files(ME, "S24 Ultra", self.shots[:2], lambda a: "Камера")
        self.assertEqual(sorted(os.listdir(self.cam)), ["a.jpg", "b.JPG"])
        self.assertTrue(self.local("b.JPG"), "уже просмотренное не выбросили")
        self.sha("a.jpg", 1)

    def test_space_comes_back(self):
        self.sha("a.jpg", 1)
        self.sha("b.JPG", 2)
        self.assertEqual(self.cloud.tidy(), 0, "только что смотрели")
        subprocess.run(["attrib", "+p", os.path.join(self.cam, "b.JPG")], check=True)      # «Всегда сохранять на этом устройстве»
        self.cloud.tidy()
        self.assertEqual(self.cloud.tidy(time.time() + X.KEEP + 60), 1)
        self.assertEqual((self.local("a.jpg"), self.local("b.JPG")), (False, True))
        self.sha("a.jpg", 1)

    def test_cancelled_in_explorer(self):
        """Крестик на полоске хода: телефон больше не шлёт, а запоздалые байты никому не нужны."""
        import ctypes
        self.phone.slow = 0.05
        t = threading.Thread(target=other, args=(READ, os.path.join(self.cam, "видео 😀.mp4")))
        t.start()
        self.assertTrue(self.until(lambda: any(x.at for x in self.cloud.pulls.values())), "поехало")
        p = next(iter(self.cloud.pulls.values()))
        self.cloud._cancelled(ctypes.pointer(X._Info(transfer=p.transfer + 1)), None)
        self.assertIn(p.job, self.cloud.pulls, "отменили не этот")
        self.cloud._cancelled(ctypes.pointer(X._Info(transfer=p.transfer)), None)
        self.assertEqual((self.phone.stopped, self.cloud.pulls, self.cloud.write(p.job, b"1")), ([ME], {}, False))
        self.cloud._send(p, 0, b"", X.OFFLINE, p.size)            # настоящей отмены не было — отпустить читающего
        t.join()

    def test_turning_off_spares_other_peoples_files(self):
        mine = os.path.join(self.cam, "моё.txt")
        with open(mine, "w") as f:
            f.write("заметка")
        self.cloud.remove()
        left = [os.path.join(b, n) for b, _d, ns in os.walk(self.root) for n in ns]
        self.assertEqual(left, [mine])
        os.remove(mine)


class Layout(unittest.TestCase):
    def test_names_stay_in_the_folder(self):
        s = [Shot(1, False, 1, 1, 1, "..\\..\\evil.jpg", 0, "..\\up"), Shot(2, False, 1, 1, 1, "con.jpg", 0, ".."), Shot(3, False, 1, 1, 1, "a.svg", 0, "x"),
             Shot(4, False, 1, 0, 1, "empty.jpg", 0, "x")]
        got = X.layout(s, lambda a: a)
        self.assertEqual({os.path.normpath(p) for p in got}, set(got))
        self.assertFalse([p for p in got if p.startswith("..") or os.path.isabs(p) or p.count(os.sep) != 1], got)
        self.assertEqual(sorted(x.id for x in got.values()), [1, 2], "рисунки-программы и пустое — мимо")

    def test_numbers_do_not_jump(self):
        a = [Shot(i, False, 1, 1, 1, "a.jpg", 0, "x") for i in (7, 3)]
        self.assertEqual({p: s.id for p, s in X.layout(a, str).items()}, {"x\\a.jpg": 3, "x\\a (2).jpg": 7})


class Registry(unittest.TestCase):
    """Записи для Проводника — в отдельной ветке реестра, чтобы не тронуть настоящие."""

    BASE = "Software\\DuplioTest"

    def test_written_and_removed_without_trace(self):
        base, me = f"{self.BASE}{os.getpid()}", winreg.HKEY_CURRENT_USER

        class Here(X.Entry):
            def _put(self, hive, path, vals):
                super()._put(me, f"{base}\\{'M' if hive == winreg.HKEY_LOCAL_MACHINE else 'U'}\\{path}", vals)

            def _drop(self, hive, path):
                super()._drop(me, path if path.startswith(base) else f"{base}\\{'M' if hive == winreg.HKEY_LOCAL_MACHINE else 'U'}\\{path}")
            tell = staticmethod(lambda: None)
        e = Here(r"C:\x\Duplio", r"C:\x\icon.ico")
        self.addCleanup(lambda: X.Entry._drop(e, me, base))
        e.write()

        def value(path, name):
            with winreg.OpenKey(me, f"{base}\\{path}") as k:
                return winreg.QueryValueEx(k, name)[0]
        sync = f"M\\{X.Entry.SYNC}\\{e.id}"
        self.assertEqual((value(sync, "NamespaceCLSID"), value(sync, "ThumbnailProvider"), value(sync + "\\UserSyncRoots", e.sid)), (X.NAV, X.THUMB, e.root))
        self.assertEqual(value(f"U\\{X.Entry.CLS}\\{X.NAV}\\Instance\\InitPropertyBag", "TargetFolderPath"), e.root)
        e.remove()
        for path in (sync, f"U\\{X.Entry.CLS}\\{X.NAV}", f"U\\{X.Entry.CLS}\\{X.THUMB}", f"U\\{X.Entry.SPACE}\\{X.NAV}"):
            with self.assertRaises(FileNotFoundError, msg=path):
                winreg.OpenKey(me, f"{base}\\{path}")


class Pics(unittest.TestCase):
    def test_asks_in_packs_and_waits(self):
        packs = []

        def ask(phone, ids):
            packs.append(ids)
            threading.Timer(0.05, lambda: t.put(phone, {i: b"j%d" % i for i in ids})).start()
            return True
        t, got = X.Thumbs(ask), {}
        ts = [threading.Thread(target=lambda i=i: got.__setitem__(i, t.get(ME, i))) for i in range(30)]
        [x.start() for x in ts]
        [x.join() for x in ts]
        self.assertEqual(got, {i: b"j%d" % i for i in range(30)})
        self.assertLess(len(packs), 15, "не по одной")
        self.assertFalse(t.have or t.wait, "в памяти ничего не копится")
        t.ask = lambda phone, ids: False
        at = time.monotonic()
        self.assertEqual((t.get(ME, 1), time.monotonic() - at < 1), (b"", True), "телефона нет — не ждём")

    def test_bitmap(self):
        import ctypes

        from PIL import Image
        out = io.BytesIO()
        Image.new("RGB", (400, 200), (200, 30, 10)).save(out, "JPEG", quality=95)
        m = X.bitmap(out.getvalue(), 100)
        info = (ctypes.c_long * 8)()
        ctypes.windll.gdi32.GetObjectW(ctypes.c_void_p(m), 32, info)
        self.assertEqual((info[1], abs(info[2])), (100, 50))
        ctypes.windll.gdi32.DeleteObject(ctypes.c_void_p(m))
        self.assertIsNone(X.bitmap(b"<svg", 100))


if __name__ == "__main__":
    unittest.main()
