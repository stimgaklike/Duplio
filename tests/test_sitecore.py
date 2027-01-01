"""Вход на сайты: где лежит, кому уходит, что стирается. yt-dlp и окно входа подменены — сеть и аккаунты не нужны."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
import dlcore  # noqa: E402
import settings  # noqa: E402
import sitecore as S  # noqa: E402

YT, VK = S.SITES["youtube"], S.SITES["vk"]
GOOD = "good-login-value"
COLORS = {"bg": "#202020", "text": "#eeeeee"}


def cookie(name, value=GOOD, domain=".youtube.com", **kw):
    return dict(dict(name=name, value=value, domain=domain, path="/", secure=True, http=True, until=2000000000), **kw)


def entry(value=GOOD):
    return [cookie(n, value) for n in YT.marks]


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="site_test_")
        self.addCleanup(shutil.rmtree, self.dir, True)
        for mod, name, value in ((settings, "DIR", os.path.join(self.dir, "настройки")), (dlcore, "WORK", os.path.join(self.dir, "work")),
                                 (dlcore, "COMMAND", [sys.executable, os.path.join(HERE, "fake_ytdlp.py")]),
                                 (S, "COMMAND", [sys.executable, os.path.join(HERE, "fake_login.py")]),
                                 (S, "DATA", os.path.join(self.dir, "login")), (S, "PAUSE", (0, 0)), (S, "_last", {})):
            self.addCleanup(setattr, mod, name, getattr(mod, name))
            setattr(mod, name, value)
        self.jars_path = os.path.join(self.dir, "jars.txt")
        os.environ["FAKE_JARS"] = self.jars_path
        self.addCleanup(os.environ.pop, "FAKE_JARS", None)
        self.out = os.path.join(self.dir, "Загрузки")

    def jars(self):
        """[(ссылка, файл, что в нём было)] — запуски yt-dlp по порядку."""
        if not os.path.exists(self.jars_path):
            return []
        with open(self.jars_path, encoding="utf-8") as f:
            return [json.loads(x) for x in f]

    def get(self, url, **kw):
        it = dlcore.Item(url, **kw)
        self.steps = []
        S.download(it, self.out, lambda i: self.steps.append((i.state, i.stage)))
        return it

    def left(self):
        return os.listdir(dlcore.WORK) if os.path.isdir(dlcore.WORK) else []


class Sites(unittest.TestCase):
    def test_only_own_hosts(self):
        for url, key in (("https://youtu.be/x", "youtube"), ("https://m.youtube.com/watch?v=1", "youtube"), ("https://VK.com/video1", "vk"),
                         ("https://vkvideo.ru/video-1_2", "vk"), ("https://vk.ru/x", "vk")):
            self.assertEqual(S.site_of(url).key, key, url)
        for url in ("https://notyoutube.com/x", "https://youtube.com.evil.ru/x", "https://youtube.com@evil.ru/x", "https://evil.ru/youtube.com",
                    "ftp://youtube.com/x", "https://rutube.ru/video/1", "https://[bad", ""):
            self.assertIsNone(S.site_of(url), url)


class Store(Base):
    def test_locked_on_disk(self):
        self.assertTrue(S.save(YT, entry()))
        with open(S._path(YT), "rb") as f:
            raw = f.read()
        self.assertNotIn(GOOD.encode(), raw)
        self.assertNotIn(b"LOGIN_INFO", raw)
        self.assertEqual({c["value"] for c in S.load(YT)}, {GOOD})
        self.assertEqual(os.listdir(os.path.dirname(S._path(YT))), ["youtube.dat"])

    def test_not_signed_in_is_not_saved(self):
        S.save(YT, entry())
        for bad in ([], None, "x", [5], [cookie("LOGIN_INFO")], [cookie("LOGIN_INFO"), cookie("SAPISID", "")]):
            self.assertFalse(S.save(YT, bad), bad)
        self.assertEqual(len(S.load(YT)), 2, "прежний вход цел")

    def test_foreign_cookies_are_dropped(self):
        S.save(YT, entry() + [cookie("SID", domain=".google.com"), cookie("X", domain="mail.google.com"), cookie("Y", domain="notyoutube.com")])
        self.assertEqual({c["domain"] for c in S.load(YT)}, {".youtube.com"})

    def test_line_break_cannot_add_a_cookie(self):
        S.save(YT, entry() + [cookie("bad", "x\n.evil.ru\tTRUE\t/\tTRUE\t0\ta\tb"), cookie("tab\tname")])
        self.assertEqual(len(S.load(YT)), 2)

    def test_vk_moves_to_vk_com(self):
        S.save(VK, [cookie("remixsid", domain=".vk.ru"), cookie("remixlang", domain="vk.ru"), cookie("p", domain=".login.vk.ru")])
        got = S.load(VK)
        self.assertEqual({c["domain"] for c in got}, {".vk.com"})
        self.assertEqual({c["name"] for c in got}, {"remixsid", "remixlang"}, "cookies страницы входа — не для видео")

    def test_foreign_file(self):
        S.save(YT, entry())
        with open(S._path(YT), "wb") as f:
            f.write(b"\1" * 200)
        self.assertEqual(S.load(YT), [])
        self.assertFalse(S.have(YT))

    def test_forget(self):
        S.save(YT, entry())
        S.save(VK, [cookie("remixsid", domain=".vk.ru")])
        S.forget(YT)
        S.forget(YT)
        self.assertEqual((S.have(YT), S.have(VK)), (False, True))

    def test_text_there_and_back(self):
        S.save(YT, entry() + [cookie("PREF", "a=b&c", secure=False, http=False, until=0, domain="www.youtube.com")])
        got = S.load(YT)
        self.assertEqual(S._good(YT, S.from_text(S.to_text(got))), got)
        import http.cookiejar                            # чужими глазами: так этот файл читают Python и yt-dlp
        path = os.path.join(self.dir, "c.txt")
        with open(path, "w", encoding="utf-8") as f:
            f.write(S.to_text(got))
        j = http.cookiejar.MozillaCookieJar(path)
        j.load(ignore_discard=True, ignore_expires=True)
        self.assertEqual({(c.name, c.value, c.domain, c.secure) for c in j}, {(c["name"], c["value"], c["domain"], c["secure"]) for c in got})


class Download(Base):
    URL = "https://www.youtube.com/v/signin"

    def test_open_video_never_gets_the_login(self):
        S.save(YT, entry())
        self.assertEqual(self.get("https://www.youtube.com/v/ok").state, "done")
        self.assertEqual(self.jars(), [])
        self.get(self.URL)
        self.assertEqual([bool(j) for _u, j, _t in self.jars()], [False, True], "сначала без входа, потом с ним")

    def test_with_login(self):
        S.save(YT, entry())
        it = self.get(self.URL)
        self.assertEqual((it.state, it.need, it.error), ("done", "", ""))
        self.assertTrue(os.path.exists(it.path))
        self.assertNotIn("failed", [s for s, _ in self.steps], "отказ «войди» на миг не показываем")
        self.assertEqual(self.left(), [], "файл со входом стёрт")

    def test_asks_to_sign_in(self):
        it = self.get(self.URL)
        self.assertEqual((it.state, it.need, it.error, it.signed), ("failed", "youtube", dlcore.LOGIN_WHY, False))
        it = self.get("https://vkvideo.ru/v/signin")
        self.assertEqual((it.state, it.need), ("failed", "vk"))

    def test_foreign_site_is_never_offered_a_login(self):
        S.save(YT, entry())
        it = self.get("https://example.com/v/signin")
        self.assertEqual((it.state, it.need), ("failed", ""))
        self.assertEqual([j for _u, j, _t in self.jars()], [None])

    def test_each_site_gets_only_its_own(self):
        S.save(YT, entry())
        S.save(VK, [cookie("remixsid", domain=".vk.ru")])
        self.get("https://vk.com/v/signin", signed=True)
        self.assertNotIn("youtube", self.jars()[-1][2])
        self.assertIn("vk.com\tTRUE", self.jars()[-1][2])

    def test_old_login(self):
        S.save(YT, entry("old"))
        it = self.get(self.URL)
        self.assertEqual((it.state, it.need, it.error, it.signed), ("failed", "youtube", S.AGAIN_WHY, True))
        self.assertEqual(self.left(), [])
        with self.assertRaises(dlcore.NeedLogin) as e:
            S.probe(dlcore.Item(self.URL))
        self.assertEqual(str(e.exception), S.AGAIN_WHY)

    def test_probe(self):
        it = dlcore.Item(self.URL)
        with self.assertRaises(dlcore.NeedLogin):
            S.probe(it)
        self.assertEqual((it.need, it.signed), ("youtube", False))
        S.save(YT, entry())
        self.assertEqual(len(S.probe(it)), 1)
        self.assertEqual((it.need, it.signed), ("", True), "дальше качаем сразу со входом")
        self.assertEqual(self.left(), [])

    def test_site_renews_the_login(self):
        S.save(YT, entry())
        self.get("https://www.youtube.com/v/signin_new")
        self.assertEqual({c["value"] for c in S.load(YT)}, {GOOD + "-2"})

    def test_sign_out_during_download_stays_out(self):
        S.save(YT, entry())
        with S.jar(YT, S.load(YT)) as path:
            S.forget(YT)
            with open(path, encoding="utf-8") as f:
                text = f.read()
            with open(path, "w", encoding="utf-8") as f:
                f.write(text.replace(GOOD, "new"))
        self.assertFalse(S.have(YT))

    def test_file_is_erased_even_after_a_crash_inside(self):
        with self.assertRaises(ZeroDivisionError):
            with S.jar(YT, entry()):
                self.assertEqual(len(self.left()), 1)
                raise ZeroDivisionError
        self.assertEqual(self.left(), [])

    def test_no_value_in_reason(self):
        S.save(YT, entry())
        it = self.get("https://www.youtube.com/v/signin_leak", signed=True)
        self.assertEqual(it.state, "failed")
        self.assertIn("Sign in", it.tech)
        self.assertNotIn(GOOD, it.tech)

    def test_pause_between_and_stop_in_it(self):
        S.save(YT, entry())
        S.PAUSE = (0.5, 0.5)
        self.get(self.URL, signed=True)
        self.assertNotIn(("work", "pause"), self.steps, "первое — сразу")
        t = time.monotonic()
        self.get("https://www.youtube.com/v/signin2", signed=True, state="work")
        self.assertGreater(time.monotonic() - t, 0.5)
        self.assertIn(("work", "pause"), self.steps)
        S.PAUSE = (30, 30)
        stop = threading.Event()
        threading.Timer(0.2, stop.set).start()
        t = time.monotonic()
        with self.assertRaises(dlcore.Cancelled):
            S.download(dlcore.Item(self.URL, signed=True), self.out, None, stop)
        self.assertLess(time.monotonic() - t, 5)


class Window(Base):
    def run_with(self, what, site=YT):
        os.environ["FAKE_LOGIN"] = what
        self.addCleanup(os.environ.pop, "FAKE_LOGIN", None)
        return S.Window(site, "Вход", "Подсказка", COLORS)

    def test_signed(self):
        self.assertEqual(self.run_with("youtube").run(), "ok")
        self.assertEqual({c["value"] for c in S.load(YT)}, {GOOD})
        self.assertEqual(os.listdir(S.DATA), [], "папка движка стёрта")
        self.assertEqual(self.run_with("vk", VK).run(), "ok")
        self.assertEqual([c["domain"] for c in S.load(VK)], [".vk.com"])

    def test_other_ends(self):
        for what, want in (("closed", "closed"), ("engine", "engine"), ("garbage", "fail"), ("vk", "fail")):
            self.assertEqual(self.run_with(what).run(), want)
            self.assertFalse(S.have(YT))

    def test_program_closes_the_window(self):
        w, got = self.run_with("wait"), []
        t = threading.Thread(target=lambda: got.append(w.run()))
        t.start()
        while w.p is None:
            time.sleep(0.02)
        w.close()
        t.join(10)
        self.assertEqual(got, ["closed"])

    def test_real_window_needs_duplio(self):
        """Настоящее окно собрано и без просьбы от Duplio ничего не открывает."""
        S.COMMAND = None
        cmd = S.command()
        self.assertIsNotNone(cmd, "python tools/fetch_tools.py")
        self.assertEqual(subprocess.run(cmd, stdin=subprocess.DEVNULL, timeout=30).returncode, 2)


if __name__ == "__main__":
    unittest.main()
