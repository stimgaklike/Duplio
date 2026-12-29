"""Видео потоком: проигрыватель — настоящие запросы по HTTP, телефон — поток, который шлёт с просимого места."""

import http.client
import os
import random
import shutil
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import gallerycore  # noqa: E402
import streamcore  # noqa: E402

DATA = random.Random(3).randbytes(12_000_000)


class Phone:
    """Шлёт с просимого места, пока не попросят другое."""

    def __init__(self, speed=60e6):
        self.asks, self.stops, self.speed, self.films, self.dead, self.sent = [], 0, speed, None, False, 0

    def say(self, m):
        if self.dead:
            return False
        if m["do"] == "filmstop":
            self.stops += 1
        else:
            self.asks.append(m["from"])
            threading.Thread(target=self.send, args=(m,), daemon=True).start()
        return True

    def send(self, m):
        time.sleep(.02)
        film = next(f for f in self.films.films.values() if f.shot.id == m["ids"][0])
        at = m["from"]
        if not film.accept(m["job"], at, len(DATA) - at):
            return
        while at < len(DATA) and not self.dead:
            part = DATA[at:at + 65536]
            time.sleep(len(part) / self.speed)
            self.sent += len(part)
            if not film.write(m["job"], at, part):
                return
            at += len(part)


class Stream(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="dup_film_")
        self.addCleanup(self.clean)
        for name, value in ((gallerycore, ("WORK", self.dir)), (streamcore, ("NEAR", 1 << 20))):
            old = getattr(name, value[0])
            setattr(name, *value)
            self.addCleanup(setattr, name, value[0], old)
        self.phone, self.done = Phone(), []
        self.films = self.phone.films = streamcore.Films(self.phone.say, self.done.append)
        self.addCleanup(self.films.close)
        self.shot = gallerycore.Shot(7, True, 1, len(DATA), 5000, "Видео 1.mp4", 1000)
        self.url = self.films.url(self.shot)
        self.film = next(iter(self.films.films.values()))

    def clean(self):
        """Файл ещё держит поток, который отдавал его проигрывателю, — ждём, иначе папка остаётся на диске."""
        def gone():
            shutil.rmtree(self.dir, True)
            return not os.path.exists(self.dir)
        self.assertTrue(self.wait(gone), "временная папка не убралась")

    def get(self, rng=None, n=None, path=None, method="GET"):
        host, tail = self.url[7:].split("/", 1)
        c = http.client.HTTPConnection(host, timeout=10)
        c.request(method, path or "/" + tail, headers={"Range": f"bytes={rng}"} if rng else {})
        r = c.getresponse()
        shut = c.close
        c.close = lambda: (r.close(), shut())            # недочитанный ответ сам держит соединение открытым
        self.addCleanup(c.close)
        return r.status, dict(r.getheaders()), r.read(n) if n else r.read(), c

    def wait(self, cond, sec=5):
        end = time.time() + sec
        while not cond() and time.time() < end:
            time.sleep(.01)
        return cond()

    def test_plays_from_the_start_before_all_came(self):
        code, head, data, _c = self.get("0-", 200_000)
        self.assertEqual((code, head["Content-Range"], data), (206, f"bytes 0-{len(DATA) - 1}/{len(DATA)}", DATA[:200_000]))
        self.assertLess(self.phone.sent, len(DATA) // 2)

    def test_index_at_the_end_then_the_start(self):
        """Так открывает MPC-HC: начало, хвост с оглавлением, снова начало."""
        self.get("0-", 1000)[3].close()
        self.assertEqual(self.get(f"{len(DATA) - 5000}-")[2], DATA[-5000:])
        self.assertEqual(self.get("48-", 3_000_000)[2], DATA[48:3_000_048])
        self.assertIn(len(DATA) - 5000, self.phone.asks)

    def test_seek_asks_the_phone_for_that_place(self):
        self.get("0-", 1000)[3].close()
        start = time.time()
        self.assertEqual(self.get("9000000-", 1000)[2], DATA[9_000_000:9_001_000])
        self.assertLess(time.time() - start, .5)
        self.assertEqual(self.phone.asks[-1], 9_000_000)

    def test_near_place_is_waited_for(self):
        self.get("0-", 1000)[3].close()
        n = len(self.phone.asks)
        self.assertEqual(self.get(f"{self.film.at + 300_000}-", 1000)[0], 206)
        self.assertEqual(len(self.phone.asks), n)

    def test_holes_are_filled_and_the_file_is_whole(self):
        self.get("9000000-", 1000)
        c = self.get("4000000-", 1000)[3]
        self.assertTrue(self.wait(lambda: self.film.whole, 8))
        c.close()
        with open(self.film.path, "rb") as f:
            self.assertEqual(f.read(), DATA)
        self.assertLess(self.phone.sent, len(DATA) * 1.2)         # что уже есть, второй раз почти не едет

    def test_what_is_here_already_is_skipped(self):
        """Середина уже есть — телефон шлёт начало и конец, а её перескакивает."""
        ask, self.film.ask = self.film.ask, lambda *a: True
        with self.film.cond:
            self.film._call(2_000_000)
            self.film.readers = 1
        self.film.write(self.film.job, 2_000_000, DATA[2_000_000:9_000_000])
        self.film.ask = ask
        with self.film.cond:
            self.film._call(0)
        self.assertTrue(self.wait(lambda: self.film.whole, 8))
        self.assertEqual(self.phone.asks, [0, 9_000_000])
        self.assertLess(self.phone.sent, 5_500_000)

    def test_player_closed_phone_rests_and_opening_again_continues(self):
        old, streamcore.IDLE = streamcore.IDLE, .1
        self.addCleanup(setattr, streamcore, "IDLE", old)
        self.phone.speed = 8e6
        self.get("0-", 200_000)[3].close()
        self.assertTrue(self.wait(lambda: not self.film.job))
        sent = self.phone.sent
        time.sleep(.3)
        self.assertEqual(self.phone.sent, sent)
        self.assertLess(sent, len(DATA))
        self.assertEqual(self.films.url(self.shot), self.url)
        self.assertEqual(self.get("0-", 100_000)[2], DATA[:100_000])

    def test_connection_lost_and_back(self):
        old, streamcore.WAIT = streamcore.WAIT, .6
        self.addCleanup(setattr, streamcore, "WAIT", old)
        self.get("0-", 1000)[3].close()
        self.phone.dead = True
        self.film.lost(self.film.job)
        with self.assertRaises(http.client.IncompleteRead):
            self.get("9000000-")
        self.phone.dead = False
        self.assertEqual(self.get("9000000-", 1000)[2], DATA[9_000_000:9_001_000])

    def test_small_pieces_are_fast(self):
        """По сети с шифрованием файл приходит кусочками по 16 КБ — на каждый открывать файл нельзя."""
        self.phone.say = lambda m: True
        self.film.ask = lambda *a: True
        with self.film.cond:
            self.film._call(0)
            self.film.readers = 1
        start = time.time()
        for at in range(0, len(DATA), 16384):
            self.film.write(self.film.job, at, DATA[at:at + 16384])
        self.assertLess(time.time() - start, .5)                   # 12 МБ — от 24 МБ/с и быстрее
        self.assertTrue(self.film.whole)

    def test_refused(self):
        self.phone.speed = 1
        threading.Timer(.2, lambda: self.film.refused(self.film.job)).start()
        start = time.time()
        with self.assertRaises(http.client.IncompleteRead):
            self.get("0-")
        self.assertLess(time.time() - start, 3)

    def test_stranger_gets_nothing(self):
        self.assertEqual(self.get(path="/" + "0" * 32 + "/x.mp4")[0], 404)
        self.assertEqual(self.get(path="/")[0], 404)
        self.assertEqual(self.films.server.server_address[0], "127.0.0.1")
        self.assertFalse(self.film.accept("чужая", 0, len(DATA)))

    def test_whole_request_and_head(self):
        self.assertEqual(self.get()[2], DATA)
        code, head, body, _c = self.get(method="HEAD")
        self.assertEqual((code, head["Content-Length"], body), (200, str(len(DATA)), b""))
        self.assertEqual(self.get(f"{len(DATA)}-")[0], 416)

    def test_whole_file_is_reported_once(self):
        self.get()
        self.assertTrue(self.wait(lambda: self.done))
        time.sleep(.1)
        self.assertEqual(self.done, [self.film])


if __name__ == "__main__":
    unittest.main()
