"""Приём с телефона: настоящий сервер на 127.0.0.1 и настоящие запросы, как шлёт телефон."""

import http.client
import json
import os
import shutil
import socket
import sys
import tempfile
import threading
import time
import unittest
from urllib.parse import quote

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import phonecore  # noqa: E402
import qrcore  # noqa: E402

PAGE = os.path.join(os.path.dirname(__file__), "..", "phone", "page.html")


class Qr(unittest.TestCase):
    def test_error_correction_adds_up(self):
        """Синдромы Рида — Соломона нулевые: код с такими словами читается без единой ошибки."""
        cw = qrcore.codewords(b"http://192.168.1.10:8765/abcdefghijklmnop")
        self.assertEqual(len(cw), 70)
        self.assertEqual(qrcore._mul(128, 2), 29)                      # α⁸ = 29 — из стандарта, а не из нашего кода
        root = 1
        for _ in range(qrcore.ECC):
            r = 0
            for c in cw:
                r = qrcore._mul(r, root) ^ c
            self.assertEqual(r, 0)
            root = qrcore._mul(root, 2)

    def test_format_and_text_read_back(self):
        """Читаем код, как камера: вид маски — из служебных точек, текст — змейкой снизу справа."""
        text = "http://255.255.255.255:65535/abcdefghijklmnop"
        rows = qrcore.matrix(text)
        self.assertEqual({len(r) for r in rows} | {len(rows)}, {29})
        # известные из стандарта 15 бит уровня L для масок 0…7
        known = ["111011111000100", "111001011110011", "111110110101010", "111100010011101",
                 "110011000101111", "110001100011000", "110110001000001", "110100101110110"]
        seen = "".join(rows[8][x] for x in (0, 1, 2, 3, 4, 5, 7, 8)) + "".join(rows[y][8] for y in (7, 5, 4, 3, 2, 1, 0))
        self.assertIn(seen, known)
        fn = qrcore.MASKS[known.index(seen)]

        def service(x, y):
            return (x < 9 and y < 9 or x > 20 and y < 9 or x < 9 and y > 20 or x == 6 or y == 6
                    or 20 <= x <= 24 and 20 <= y <= 24)
        bits, x, up = "", 28, True
        while x > 0:
            x -= x == 6
            for y in range(28, -1, -1) if up else range(29):
                for c in (x, x - 1):
                    if not service(c, y):
                        bits += str(int(rows[y][c]) ^ (fn(c, y) == 0))
            x, up = x - 2, not up
        self.assertEqual(bits[:4], "0100")
        n = int(bits[4:12], 2)
        self.assertEqual(bytes(int(bits[12 + 8 * i:20 + 8 * i], 2) for i in range(n)).decode(), text)


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="phone_test_")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.to = os.path.join(self.dir, "С телефона")
        self.apk = os.path.join(self.dir, "a.apk")
        self.rc = phonecore.Receiver(self.to, PAGE, self.apk)
        self.rc.token = "abcdefghijklmnop"
        self.got = []
        self.rc.on_file = lambda p, s: self.got.append((os.path.basename(p), s))
        self.rc.start("127.0.0.1", 0)
        self.addCleanup(self.rc.stop)

    def ask(self, method, path=None, body=None, **head):
        c = http.client.HTTPConnection("127.0.0.1", self.rc.port, timeout=20)
        try:
            c.request(method, path or "/" + self.rc.token, body, {k.replace("_", "-"): v for k, v in head.items()})
            r = c.getresponse()
            return r.status, r.read()
        finally:
            c.close()

    def put(self, name, body, batch="1", total=1, mtime=1500000000123, path=None):
        return self.ask("PUT", path, body, X_Name=quote(name), X_Batch=batch, X_Total=str(total), X_Mtime=str(mtime))[0]

    def files(self):
        return sorted(os.listdir(self.to)) if os.path.isdir(self.to) else []

    def read(self, name):
        with open(os.path.join(self.to, name), "rb") as f:
            return f.read()

    def half(self, size=5_000_000, sent=1000):
        """Телефон начал файл и замолчал."""
        s = socket.create_connection(("127.0.0.1", self.rc.port))
        self.addCleanup(s.close)
        s.sendall(f"PUT /{self.rc.token} HTTP/1.1\r\nContent-Length: {size}\r\nX-Name: cut.jpg\r\n\r\n".encode() + b"x" * sent)
        end = time.time() + 5
        while self.rc.state()[2] < sent and time.time() < end:
            time.sleep(0.01)
        return s


class Receive(Base):
    def test_file_is_the_same_with_name_and_date(self):
        data = os.urandom(3_000_000)
        self.assertEqual(self.put("Фото 😀 + 1%.jpg", data), 200)
        self.assertEqual(self.files(), ["Фото 😀 + 1%.jpg"])
        self.assertEqual(self.read("Фото 😀 + 1%.jpg"), data)
        self.assertAlmostEqual(os.path.getmtime(os.path.join(self.to, self.files()[0])), 1500000000.123, 2)
        self.assertEqual(self.got, [("Фото 😀 + 1%.jpg", 3_000_000)])

    def test_same_name_never_overwrites(self):
        for i in range(3):
            self.put("a.jpg", bytes([i]) * 10)
        self.assertEqual(self.files(), ["a (2).jpg", "a (3).jpg", "a.jpg"])
        self.assertEqual([self.read(n)[0] for n in ("a.jpg", "a (2).jpg", "a (3).jpg")], [0, 1, 2])

    def test_same_name_at_once(self):
        ts = [threading.Thread(target=self.put, args=("s.jpg", bytes([i]) * 50_000)) for i in range(8)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual({self.read(n)[0] for n in self.files()}, set(range(8)))

    def test_bad_names_stay_in_the_folder(self):
        for n in ("..\\..\\e1.txt", "../../e2.txt", "C:\\x\\y.txt", "a:b.txt", "CON.jpg", "", "..", "конец. ."):
            self.assertEqual(self.put(n, b"1"), 200)
        self.assertEqual(self.files(), sorted(["e1.txt", "e2.txt", "y.txt", "a_b.txt", "_CON.jpg", "файл", "файл (2)", "конец"]))
        self.assertEqual(os.listdir(self.dir), ["С телефона"])

    def test_wrong_code_gets_nothing(self):
        bad = "/abcdefghijklmnoX"
        self.assertEqual([self.put("a", b"1", path=p) for p in (bad, "/", bad + "/info")], [404] * 3)
        with open(self.apk, "wb") as f:
            f.write(b"apk")
        self.assertEqual([self.ask("GET", p)[0] for p in (bad, "/", bad + "/info", bad + "/Duplio.apk")], [404] * 4)
        self.assertEqual(self.files(), [])

    def test_page_info_and_app(self):
        code, page = self.ask("GET")
        self.assertEqual(code, 200)
        self.assertIn("LANG='ru',APK=''", page.decode())              # приложения нет — кнопки «Установить» тоже
        self.assertEqual(self.ask("GET", f"/{self.rc.token}/Duplio.apk")[0], 404)
        with open(self.apk, "wb") as f:
            f.write(b"apk")
        self.assertIn("APK='1'", self.ask("GET")[1].decode())
        self.assertEqual(self.ask("GET", f"/{self.rc.token}/Duplio.apk"), (200, b"apk"))
        self.rc.apk_version = 7
        other = os.path.join(self.dir, "другая")
        self.rc.folders = lambda: [self.to, other]
        info = json.loads(self.ask("GET", f"/{self.rc.token}/info")[1])
        self.assertEqual(info, {"dest": "С телефона", "id": phonecore.folder_id(self.to), "app": 7, "folders": [
            {"id": phonecore.folder_id(self.to), "name": "С телефона"}, {"id": phonecore.folder_id(other), "name": "другая"}]})
        self.assertNotIn(os.path.basename(self.dir), json.dumps(info))       # полный путь телефону не говорим

    def test_broken_connection_leaves_nothing(self):
        s = self.half()
        self.assertEqual(len(self.files()), 1)                         # временный файл пока есть
        s.close()
        end = time.time() + 5
        while self.files() and time.time() < end:
            time.sleep(0.02)
        self.assertEqual(self.files(), [])
        self.assertEqual(self.got, [])

    def test_stop_ends_unfinished_file_and_frees_port(self):
        self.half()
        t = time.time()
        self.rc.stop()
        self.assertLess(time.time() - t, 3)
        self.assertEqual(self.files(), [])
        with socket.socket() as s:
            self.assertNotEqual(s.connect_ex(("127.0.0.1", self.rc.port)), 0)

    def test_no_space(self):
        real = shutil.disk_usage
        phonecore.shutil.disk_usage = lambda p: real(p)._replace(free=phonecore.FREE_LEFT + 5)
        try:
            self.assertEqual(self.put("a", b"123456"), 507)
            self.assertEqual(self.put("b", b"12345"), 200)
        finally:
            phonecore.shutil.disk_usage = real
        self.assertEqual(self.files(), ["b"])

    def test_folder_changes_on_the_go(self):
        self.put("a", b"1")
        self.rc.folder = os.path.join(self.dir, "другая")
        self.put("b", b"1")
        self.assertEqual((self.files(), os.listdir(self.rc.folder)), (["a"], ["b"]))

    def test_leftovers_of_a_crash_are_removed_and_nothing_else(self):
        self.put("a.part", b"1")
        for n in (".duplio-0123456789abcdef.part", ".duplio-notes.part"):
            with open(os.path.join(self.to, n), "w"):
                pass
        self.rc.start("127.0.0.1", 0)
        self.assertEqual(self.files(), [".duplio-notes.part", "a.part"])

    def test_busy_port_is_not_shared(self):
        other = phonecore.Receiver(self.to, PAGE)
        other.token = self.rc.token
        self.addCleanup(other.stop)
        other.start("127.0.0.1", self.rc.port)
        self.assertNotEqual(other.port, self.rc.port)


class Phone(Base):
    """То, что телефон спрашивает и просит, кроме самих файлов."""

    def post(self, tail, body):
        body = body if isinstance(body, bytes) else json.dumps(body).encode()
        return self.ask("POST", f"/{self.rc.token}/{tail}", body)

    def have(self, *files):
        code, body = self.post("have", {"files": files})
        self.assertEqual(code, 200)
        return json.loads(body)["have"]

    def test_knows_what_is_already_here(self):
        self.put("Фото.jpg", b"12345")
        self.put("Фото.jpg", b"1234567")                                     # легло как «Фото (2).jpg»
        t = 1500000000000
        self.assertEqual(self.have(["Фото.jpg", 5, t], ["фото.JPG", 7, t], ["Фото.jpg", 6, t], ["нет.jpg", 5, t],
                                   ["Фото.jpg", 5, t + 60_000]), [0, 1])

    def test_folder_only_from_the_list(self):
        other, foreign, seen = os.path.join(self.dir, "другая"), os.path.join(self.dir, "чужая"), []
        self.rc.folders = lambda: [self.to, other]
        self.rc.on_folder = seen.append
        self.assertEqual(self.post("dest", {"id": phonecore.folder_id(foreign)})[0], 404)
        self.assertEqual(self.rc.folder, self.to)
        self.assertEqual(self.post("dest", {"id": phonecore.folder_id(other)})[0], 200)
        self.assertEqual((self.rc.folder, seen), (other, [other]))

    def test_rubbish_is_refused(self):
        for body in (b"", b"[", b"[]", b"{}", b'{"files": 5}', b'{"files": [["a"]]}', b"\xff"):
            self.assertEqual(self.post("have", body)[0], 400, body)
        self.assertEqual(self.ask("POST", "/abcdefghijklmnoX/have", b"{}")[0], 404)
        self.assertEqual(self.ask("POST", f"/{self.rc.token}/have", b"", Content_Length="999999999")[0], 413)

    def find(self, token, nonce="0123456789abcdef"):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(1)
            for _ in range(3):                                               # поток ответа мог ещё не подняться
                s.sendto(f"duplio?1 {nonce} {phonecore.seal(token, 'find ' + nonce)}".encode(), ("127.0.0.1", self.rc.port))
                try:
                    return s.recvfrom(512)[0].decode()
                except OSError:
                    pass
        return ""

    def test_answers_only_to_its_own_phone(self):
        here = f"0123456789abcdef 127.0.0.1 {self.rc.port}"
        reply = self.find(self.rc.token)
        self.assertEqual(reply, f"duplio!1 {here} {phonecore.seal(self.rc.token, 'here ' + here)}")
        self.assertNotIn(self.rc.token, reply)
        self.assertEqual(self.find("abcdefghijklmnoX"), "")

    def test_silent_after_stop(self):
        port = self.rc.port
        self.assertTrue(self.find(self.rc.token))
        self.rc.start("127.0.0.1", port)                                       # выкл → вкл
        self.assertEqual(self.rc.port, port)
        time.sleep(0.5)                                                      # прежний поток точно ушёл — отвечает новый
        self.assertTrue(self.find(self.rc.token))
        self.rc.stop()
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.bind(("127.0.0.1", port))                                      # порт свободен


class Count(Base):
    def test_pack_ends_when_all_came(self):
        self.assertIsNone(self.rc.take_finished())
        self.put("a", b"123", total=2)
        self.assertIsNone(self.rc.take_finished())                     # ждём второй
        self.assertEqual(self.rc.state(), (1, 2, 3, True))
        self.put("b", b"45", total=2)
        self.assertEqual(self.rc.take_finished(), (2, 5, 2))
        self.assertIsNone(self.rc.take_finished())
        self.assertFalse(self.rc.state()[3])

    def test_phone_gone_in_the_middle(self):
        self.put("a", b"123", total=5)
        self.rc._last -= phonecore.QUIET + 1
        self.assertEqual(self.rc.take_finished(), (1, 3, 5))

    def test_new_pack_after_an_abandoned_one(self):
        self.put("a", b"1", batch="1", total=50)
        self.put("b", b"1", batch="2", total=1)
        self.assertEqual(self.rc.take_finished(), (2, 2, 2))


class Network(unittest.TestCase):
    def test_gateways_are_addresses(self):
        for index, ip in phonecore.gateways():
            self.assertGreater(index, 0)
            socket.inet_aton(ip)

    def test_token_fits_the_code_and_the_app(self):
        t = phonecore.new_token()
        self.assertRegex(t, phonecore.TOKEN)
        qrcore.matrix(f"http://255.255.255.255:65535/{t}")


if __name__ == "__main__":
    unittest.main()
