"""Галерея телефона без окна: список и перемены, пачки картинок, что уже на компьютере, команды и ответы по сети."""

import dataclasses
import json
import os
import struct
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))
import gallerycore as g  # noqa: E402
import test_livecore  # noqa: E402
from test_phonecore import ME  # noqa: E402


def row(i, when=1_700_000_000_000, name=None, size=100, mtime=1_700_000_000_000, video=0, dur=0):
    return [i, video, when, size, mtime, name or f"IMG_{i}.jpg", dur]


def frame(i, data):
    return struct.pack(">QI", i, len(data)) + data


class Lists(unittest.TestCase):
    def test_all_then_changes(self):
        items = g.merge([], {"all": [row(1, 10), row(3, 30), row(2, 20)]})
        self.assertEqual([s.id for s in items], [3, 2, 1], "свежие первыми")
        items = g.merge(items, {"add": [row(4, 40), row(2, 20, size=7)], "gone": [3]})
        self.assertEqual([(s.id, s.size) for s in items], [(4, 100), (2, 7), (1, 100)])
        self.assertEqual([s.id for s in g.merge(items, {"all": [row(9)]})], [9], "весь список — вместо прежнего")

    def test_bad_rows_are_skipped_and_names_are_safe(self):
        bad = [None, 5, [1], row(-1), row("x"), row(2 ** 70), row(5, when=-1), row(6, size=-5), [7, 0, None, 1, 1, "a", 0]]
        items = g.merge([], {"all": bad + [row(8, name=r"..\..\Windows\evil.jpg")]})
        self.assertEqual([(s.id, s.name) for s in items], [(8, "evil.jpg")])

    def test_albums_and_days(self):
        rows = [row(1, 10) + ["Camera"], row(2, 50) + ["WhatsApp"], row(3, 40) + ["Camera"], row(4, 90) + ["Screenshots"], row(5, 5)]
        items = g.merge([], {"all": rows})
        self.assertEqual([(a, n, c.id) for a, n, c in g.albums(items)],
                         [("Camera", 2, 3), ("Screenshots", 1, 4), ("WhatsApp", 1, 2), ("", 1, 5)], "камера первой, дальше — где свежее")
        cells = g.by_day(items, 3, lambda ms: "сегодня" if ms >= 40 else "вчера")
        self.assertEqual([(s and s.id, d) for s, d in cells],
                         [(4, "сегодня"), (2, ""), (3, ""), (1, "вчера"), (5, "")], "день кончился ровно в конце ряда — пустых нет")
        cells = g.by_day(items, 4, lambda ms: "сегодня" if ms >= 40 else "вчера")
        self.assertEqual([(s and s.id, d) for s, d in cells],
                         [(4, "сегодня"), (2, ""), (3, ""), (None, ""), (1, "вчера"), (5, "")], "новый день — с новой строки")
        self.assertEqual(g.by_day([], 4, str), [])

    def test_frames(self):
        self.assertEqual(g.frames(frame(5, b"abc") + frame(6, b"")), {5: b"abc", 6: b""})
        for bad in (frame(5, b"abc")[:-1], b"123", struct.pack(">QI", 1, 4_000_000_000)):
            with self.assertRaises(ValueError):
                g.frames(bad)


class PicsQueue(unittest.TestCase):
    def setUp(self):
        self.asked = []
        self.pics = g.Pics(lambda ids: self.asked.append(list(ids)) or True)

    def test_asks_once_in_small_batches(self):
        self.pics.want(range(1, 200))
        self.assertEqual([len(a) for a in self.asked], [g.BATCH] * g.FLYING)
        self.assertEqual(self.asked[0], list(range(1, g.BATCH + 1)), "сначала то, что выше")
        self.pics.want(range(1, 200))
        self.assertEqual(len(self.asked), g.FLYING, "пока едут — больше не просим")
        self.pics.put({i: b"x" for i in self.asked[0]})
        self.pics.want(range(1, 200))
        self.assertEqual(self.asked[-1][0], g.BATCH * g.FLYING + 1, "приехали — просим следующие")

    def test_lost_answer_is_asked_again_and_empty_is_not(self):
        self.pics.want([1, 2])
        self.pics.put({2: b""})
        self.pics.flying[1] -= g.WAIT + 1
        self.pics.want([1, 2])
        self.assertEqual(self.asked, [[1, 2], [1]], "без ответа — снова; «картинки нет» — тоже ответ")

    def test_memory_is_bounded(self):
        old, g.KEEP = g.KEEP, 1000
        self.addCleanup(lambda: setattr(g, "KEEP", old))
        for i in range(20):
            self.pics.put({i: b"x" * 100})
            self.pics.get(0)                             # на первую всё время смотрят
        self.assertLessEqual(sum(map(len, self.pics.data.values())), 1000)
        self.assertEqual(self.pics.bytes, sum(map(len, self.pics.data.values())))
        self.assertIsNotNone(self.pics.get(0), "уходят давно не виденные")
        self.assertIsNone(self.pics.get(1))

    def test_no_link(self):
        pics = g.Pics(lambda ids: False)
        pics.want([1])
        self.assertEqual(pics.flying, {}, "связи нет — ничего не ждём")


class Wire(test_livecore.LiveLink):
    """Настоящий сервер: команда уходит сразу, ответы приходят, чужим отказано."""

    def test_command_and_answers(self):
        seen, changes = [], []
        self.rc.on_gallery = lambda phone, data: seen.append((phone, data))
        self.rc.on_thumbs = lambda phone, side, got: seen.append((phone, side, got))
        self.rc.live.on_change = lambda phone: changes.append((self.rc.live.about(phone) or {}).get("can"))
        self.assertFalse(self.rc.live.say(ME, {"do": "list"}), "связи нет — и сказать некому")
        p = test_livecore.Phone(self.rc.port)
        self.addCleanup(p.close)
        p.say(about={"can": ["gallery"]})
        self.assertTrue(self.until(lambda: ["gallery"] in changes))
        self.assertEqual(p.ping(), 1)
        p.say(pong=1, screen=0)
        time.sleep(0.2)
        start = time.monotonic()
        self.assertTrue(self.rc.live.say(ME, {"do": "thumbs", "ids": [1]}))
        self.assertEqual(json.loads(p.f.readline()), {"do": "thumbs", "ids": [1]})
        self.assertLess(time.monotonic() - start, 0.3, "команда не ждёт очередной проверки связи")
        self.assertEqual(self.ask("POST", "/app/gallery", json.dumps({"all": [row(1)]}))[0], 200)
        self.assertEqual(self.ask("POST", "/app/thumbs", frame(1, b"jpg"), X_Side="320")[0], 200)
        self.assertEqual(seen, [(ME, {"all": [row(1)]}), (ME, 320, {1: b"jpg"})])
        for path, body in (("/app/gallery", b"[]"), ("/app/gallery", b"{"), ("/app/thumbs", b"123")):
            self.assertEqual(self.ask("POST", path, body)[0], 400, path)
        for path in ("/app/gallery", "/app/thumbs"):
            self.assertEqual(self.ask("POST", path, b"{}", X_Duplio=f"{ME}.{'00' * 32}")[0], 404, "чужому телефону — нет")
        self.assertEqual(len(seen), 2)
        p.close()
        self.assertTrue(self.until(lambda: len(changes) >= 2), "и о пропаже связи окно узнаёт")

    def test_what_is_already_home(self):
        self.assertEqual(self.put("a.jpg", b"12345", mtime=1_500_000_000_000), 200)
        items = g.merge([], {"all": [row(1, name="a.jpg", size=5, mtime=1_500_000_000_000), row(2, name="a.jpg", size=6),
                                     row(3, name="b.jpg", size=5, mtime=1_500_000_000_000),
                                     row(4, name="a.jpg", size=5, mtime=1_500_000_009_000)]})
        self.assertEqual(g.at_home([self.to], items), {1: os.path.join(self.to, "a.jpg")})


for name in [n for n in dir(test_livecore.LiveLink) if n.startswith("test_")]:
    setattr(Wire, name, None)                            # проверки самой связи — в test_livecore

class Loans(unittest.TestCase):
    """Оригиналы «посмотреть»: приходит только то, что просили, и только пока просят."""

    def setUp(self):
        import tempfile
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        was = g.WORK
        self.addCleanup(lambda: setattr(g, "WORK", was))
        g.WORK = os.path.join(self.dir.name, "clip")
        self.s = [g.Shot(i, False, 0, 4, 1_700_000_000_000, "a.jpg", 0) for i in (1, 2)]
        self.loans = g.Loans()

    def bring(self, job, i, body=b"1234", whole=True):
        part = self.loans.accept(job, i)
        if part is None:
            return False
        with open(part, "wb") as f:
            f.write(body)
        self.loans.step(job, len(body))
        self.loans.end(job, i, part, whole)
        return True

    def test_two_files_of_one_name(self):
        job = self.loans.begin(self.s)
        self.assertTrue(self.bring(job, 1) and self.bring(job, 2, b"5678"))
        self.assertEqual(self.loans.state(), (8, 8, True))
        self.assertEqual([os.path.basename(self.loans.ready(s)) for s in self.s], ["a.jpg", "a (2).jpg"])
        self.assertEqual(int(os.path.getmtime(self.loans.ready(self.s[0]))), 1_700_000_000)

    def test_stranger_and_late_are_refused(self):
        self.assertFalse(self.bring("", 1), "ничего не просили")
        job = self.loans.begin(self.s[:1])
        self.assertFalse(self.bring(job, 2), "этого не просили")
        self.assertFalse(self.bring("ff" * 8, 1), "номер просьбы чужой")
        new = self.loans.begin(self.s[1:])
        self.assertFalse(self.bring(job, 1), "прежняя просьба отменена новой")
        self.assertTrue(self.bring(new, 2))
        self.assertFalse(self.bring(new, 2), "второй раз тот же")

    def test_cancel_midway_leaves_nothing(self):
        job = self.loans.begin(self.s[:1])
        part = self.loans.accept(job, 1)
        open(part, "wb").close()
        self.loans.cancel()
        self.assertFalse(self.loans.step(job, 4))
        self.loans.end(job, 1, part, True)
        self.assertEqual((os.path.exists(part), self.loans.ready(self.s[0])), (False, ""))

    def test_broken_file_is_not_ready(self):
        job = self.loans.begin(self.s[:1])
        self.bring(job, 1, whole=False)
        self.assertEqual((self.loans.state()[2], self.loans.ready(self.s[0])), (True, ""))

    def test_edited_on_phone_comes_again(self):
        self.bring(self.loans.begin(self.s[:1]), 1)
        self.assertTrue(self.loans.ready(self.s[0]))
        self.assertEqual(self.loans.ready(dataclasses.replace(self.s[0], size=5)), "")

    def test_old_ones_make_room(self):
        self.loans.KEEP = 6
        self.bring(self.loans.begin(self.s[:1]), 1)
        first = self.loans.ready(self.s[0])
        self.bring(self.loans.begin(self.s[1:]), 2)
        self.assertEqual((os.path.exists(first), bool(self.loans.ready(self.s[1]))), (False, True))


class OnlyMedia(unittest.TestCase):
    def test_programs_do_not_pretend_to_be_photos(self):
        def seen(name):
            got = g.shot([1, 0, 1, 1, 1, name, 0, "Camera"])
            return got and got.name
        for name in ("a.jpg.exe", "a.bat", ".exe", "a.jpg.", "a.lnk", "a.svg", "a.html", "a.jpg.scr ", "фото\u202egpj.exe"):
            self.assertIn(seen(name), (None, "a.jpg"), name)
        for name in ("a.JPG", "b.heic", "c.mp4", "d.dng", "e.webp", "IMG_0001"):
            self.assertEqual(seen(name), name)
        self.assertEqual(seen("фото\u202e4pm.jpg"), "фото4pm.jpg", "знак «пиши наоборот» убран")


if __name__ == "__main__":
    unittest.main()
