"""Приём с телефона: настоящий сервер на 127.0.0.1 и настоящие запросы, как шлёт телефон."""

import ctypes
import hashlib
import http.client
import json
import os
import shutil
import socket
import ssl
import sys
import tempfile
import threading
import time
import unittest
from urllib.parse import quote

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import phonecore  # noqa: E402
import qrcore  # noqa: E402
import securecore  # noqa: E402

PAGE = os.path.join(os.path.dirname(__file__), "..", "phone", "page.html")


def free_port():
    """Порт, свободный и для приёма, и для поиска: часть UDP-портов Windows держит для себя."""
    while True:
        with socket.socket() as t, socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as u:
            t.bind(("127.0.0.1", 0))
            try:
                u.bind(t.getsockname())
                return t.getsockname()[1]
            except OSError:
                pass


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


ME, MINE = "00112233445566ff", "ab" * 32          # подключённый телефон и его ключ


class Tls(http.client.HTTPSConnection):
    """Соединение, как у приложения: сертификат — любой, а какой именно — в cert."""

    def __init__(self, port):
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
        super().__init__("127.0.0.1", port, timeout=20, context=ctx)
        self.connect()
        self.cert = hashlib.sha256(self.sock.getpeercert(True)).hexdigest()


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.keys = tempfile.mkdtemp(prefix="phone_key_")
        cls.addClassCleanup(shutil.rmtree, cls.keys, True)

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="phone_test_")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.to = os.path.join(self.dir, "С телефона")
        self.apk = os.path.join(self.dir, "a.apk")
        self.rc = phonecore.Receiver(self.to, PAGE, self.apk, secret=os.path.join(self.keys, "k.pem"))
        self.rc.token = "abcdefg"
        self.rc.phones = [{"id": ME, "name": "Мой", "secret": MINE, "added": 0}]
        self.got = []
        self.rc.on_file = lambda p, s: self.got.append((os.path.basename(p), s))
        self.rc.start("127.0.0.1", free_port())
        self.addCleanup(self.rc.stop)

    def ask(self, method, path=None, body=None, **head):
        """Просьба приложения. Путь со страницы (/код…) — обычным HTTP, как браузер."""
        path = path or "/app"
        app = path.startswith("/app") or path == "/pair"
        c = Tls(self.rc.port) if app else http.client.HTTPConnection("127.0.0.1", self.rc.port, timeout=20)
        if app:
            head = {"X-Duplio": f"{ME}.{MINE}"} | head
        try:
            c.request(method, path, body, {k.replace("_", "-"): v for k, v in head.items()})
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
        c = Tls(self.rc.port)
        s = c.sock
        self.addCleanup(s.close)
        s.sendall(f"PUT /app HTTP/1.1\r\nX-Duplio: {ME}.{MINE}\r\nContent-Length: {size}\r\nX-Name: cut.jpg\r\n\r\n".encode()
                  + b"x" * sent)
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
        bad = "/abcdefX"
        self.assertEqual([self.put("a", b"1", path=p) for p in (bad, "/", bad + "/info")], [404] * 3)
        with open(self.apk, "wb") as f:
            f.write(b"apk")
        self.assertEqual([self.ask("GET", p)[0] for p in (bad, "/", bad + "/info", bad + "/Duplio.apk")], [404] * 4)
        self.assertEqual(self.files(), [])

    def test_only_a_linked_phone_gets_in(self):
        for who in ("", ME, f"{ME}.", f"{ME}.{'cd' * 32}", f"ffffffffffffffff.{MINE}", "ffffffffffffffff.", f".{MINE}", "."):
            self.assertEqual([self.ask(m, "/app" + t, b"{}", **{"X-Duplio": who})[0] for m, t in (
                ("PUT", ""), ("GET", "/info"), ("GET", "/Duplio.apk"), ("POST", "/have"), ("POST", "/same"),
                ("POST", "/bye"))], [404] * 6, who)
        self.assertEqual((self.files(), len(self.rc.phones)), ([], 1))
        self.rc.unpair(ME)                                                    # отключили — сразу чужой
        self.assertEqual(self.ask("GET", "/app/info")[0], 404)

    def test_nothing_but_the_page_without_encryption(self):
        page = "/" + self.rc.token
        head = {"X-Duplio": f"{ME}.{MINE}"}
        plain = lambda: [self.ask(m, page + t, b"{}", **head)[0] for m, t in (                    # noqa: E731
            ("GET", ""), ("GET", "/info"), ("PUT", ""), ("POST", "/have"), ("POST", "/same"), ("POST", "/taken"))]
        self.assertEqual(plain(), [200, 404, 404, 404, 404, 404])
        self.assertIn("WEB=''", self.ask("GET", page)[1].decode())
        c = http.client.HTTPConnection("127.0.0.1", self.rc.port, timeout=5)                     # путь приложения без TLS
        c.request("GET", "/app/info", headers=head)
        self.assertEqual(c.getresponse().status, 404)
        c.close()
        self.rc.browser = True                                                # человек разрешил приём со страницы
        self.assertEqual(plain(), [200, 200, 200, 404, 404, 404])
        self.assertIn("WEB='1'", self.ask("GET", page)[1].decode())

    def test_page_info_and_app(self):
        page_at = "/" + self.rc.token
        code, page = self.ask("GET", page_at)
        self.assertEqual(code, 200)
        self.assertIn("LANG='ru',APK=''", page.decode())              # приложения нет — кнопки «Установить» тоже
        self.assertEqual(self.ask("GET", f"/app/Duplio.apk")[0], 404)
        with open(self.apk, "wb") as f:
            f.write(b"apk")
        self.assertIn("APK='1'", self.ask("GET", page_at)[1].decode())
        self.assertEqual(self.ask("GET", f"/app/Duplio.apk"), (200, b"apk"))
        self.rc.apk_version = 7
        other = os.path.join(self.dir, "другая")
        self.rc.folders = lambda: [self.to, other]
        info = json.loads(self.ask("GET", f"/app/info")[1])
        new = {k: info.pop(k) for k in ("v", "pc", "name", "out", "sort")}
        self.assertEqual(new, {"v": 6, "sort": False, "pc": phonecore.pc_id(), "name": socket.gethostname(), "out": []})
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
        self.rc.start("127.0.0.1", free_port())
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
        return self.ask("POST", f"/app/{tail}", body)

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

    def test_each_phone_has_its_own_folder(self):
        other = os.path.join(self.dir, "другая")
        self.rc.folders = lambda: [self.to, other]
        for name, to in (("a", phonecore.folder_id(other)), ("b", "нет такой".encode().hex()), ("c", None)):
            head = {"X_Name": name, "X_Mtime": "1500000000000"} | ({"X_To": to} if to else {})
            self.assertEqual(self.ask("PUT", None, b"1", **head)[0], 200)
        self.assertEqual((os.listdir(other), self.files(), self.rc.folder), (["a"], ["b", "c"], self.to))
        files = [["a", 1, 1500000000000], ["b", 1, 1500000000000]]
        ask = lambda **k: json.loads(self.post("have", {"files": files, **k})[1])["have"]     # noqa: E731
        self.assertEqual([ask(), ask(to=phonecore.folder_id(other)), ask(all=True)], [[1], [0], [0, 1]])

    def test_same_means_every_byte(self):
        """По этому ответу снимок убирают с телефона: похожий — не такой же."""
        good, spoiled = os.urandom(2_500_000), bytearray(os.urandom(2_500_000))
        self.put("a.jpg", good)
        self.put("b.jpg", bytes(spoiled))
        was = bytes(spoiled)
        spoiled[1_700_000] ^= 1
        path = os.path.join(self.to, "b.jpg")
        with open(path, "wb") as f:                                           # на компьютере испортился один бит
            f.write(spoiled)
        os.utime(path, (1500000000.123, 1500000000.123))                      # имя, размер и дата — прежние
        self.assertEqual(self.have(["b.jpg", len(was), 1500000000123]), [0])
        files = [[len(d), hashlib.sha256(d).hexdigest()] for d in (was, good, good[:-1])]
        self.assertEqual(json.loads(self.post("same", {"files": files})[1]), {"same": [1]})

    def test_same_looks_in_all_known_folders_but_not_in_the_cloud(self):
        other = os.path.join(self.dir, "другая")
        os.mkdir(other)
        self.rc.folders = lambda: [self.to, other]
        with open(os.path.join(other, "x"), "wb") as f:
            f.write(b"123")
        files = {"files": [[3, hashlib.sha256(b"123").hexdigest()]]}
        self.assertEqual(json.loads(self.post("same", files)[1]), {"same": [0]})
        ctypes.windll.kernel32.SetFileAttributesW(os.path.join(other, "x"), 0x1000)       # «только в облаке»
        self.assertEqual(json.loads(self.post("same", files)[1]), {"same": []})

    def test_files_for_the_phone(self):
        src, taken = os.path.join(self.dir, "Отпуск 😀.mp4"), []
        data = os.urandom(3_000_000)
        with open(src, "wb") as f:
            f.write(data)
        os.utime(src, (1500000000, 1500000000))
        self.rc.on_taken = taken.append
        self.rc.send_out([src, src, self.dir, src + ".нет"], ME)
        out = json.loads(self.ask("GET", f"/app/info")[1])["out"]
        self.assertEqual([(o["name"], o["size"], o["ms"]) for o in out], [("Отпуск 😀.mp4", 3_000_000, 1500000000000)])
        key = out[0]["id"]
        self.assertEqual(self.ask("GET", f"/app/out/{key}"), (200, data))
        self.assertEqual(self.ask("GET", f"/abcdefX/out/{key}")[0], 404)
        self.assertEqual(self.ask("GET", f"/app/out/0123456789abcdef")[0], 404)
        self.assertEqual((len(self.rc.out(ME)), taken), (1, []))                # отдали — ещё не значит, что сохранил
        self.assertEqual([self.post("taken", {"id": key})[0] for _ in range(2)], [200, 404])
        self.assertEqual((self.rc.out(ME), taken, os.path.exists(src)), ([], [src], True))
        self.rc.send_out([src], ME)
        os.remove(src)
        self.assertEqual(self.rc.out(ME), [])

    def test_files_go_only_to_the_chosen_phone(self):
        her, key = "aabbccddeeff0011", "cd" * 32
        self.rc.phones.append({"id": her, "name": "Мамин", "secret": key, "added": 0})
        src = os.path.join(self.dir, "a.txt")
        with open(src, "wb") as f:
            f.write(b"1")
        self.rc.send_out([src], her)
        (k, *_rest), head = self.rc.out(her)[0], {"X-Duplio": f"{her}.{key}"}
        self.assertEqual(json.loads(self.ask("GET", "/app/info")[1])["out"], [], "другой телефон о файле не знает")
        self.assertEqual((self.ask("GET", f"/app/out/{k}")[0], self.post("taken", {"id": k})[0]), (404, 404), "не возьмёт и не отметит")
        self.rc.browser = True
        self.assertEqual(json.loads(self.ask("GET", f"/{self.rc.token}/info", **{"X-Duplio": ""})[1])["out"], [], "и странице в браузере не видно")
        self.assertEqual(self.ask("GET", f"/app/out/{k}", **head), (200, b"1"))
        self.rc.send_out([src], ME)
        self.rc.clear_out(ME)
        self.assertEqual((len(self.rc.out(her)), self.rc.out(ME)), (1, []), "«Отменить» — только у своего")
        self.rc.unpair(her)
        self.assertEqual(self.rc.out(her), [], "телефон отключили — файлы его больше не ждут")

    def test_computer_does_not_fall_asleep(self):
        calls, real = [], phonecore.stay_awake
        phonecore.stay_awake = lambda: calls.append(1)
        self.addCleanup(setattr, phonecore, "stay_awake", real)
        self.put("a", b"1" * 3_000_000)
        self.assertEqual(len(calls), 1)                                       # раз в 20 с, а не на каждый кусок
        self.rc._awake -= phonecore.AWAKE_EVERY + 1
        self.put("b", b"1")
        self.assertEqual(len(calls), 2)

    def test_rubbish_is_refused(self):
        for body in (b"", b"[", b"[]", b"{}", b'{"files": 5}', b'{"files": [["a"]]}', b"\xff"):
            self.assertEqual([self.post(t, body)[0] for t in ("have", "same")], [400, 400], body)
        self.assertEqual(self.post("taken", b"[]")[0], 400)
        self.assertEqual(self.ask("POST", "/abcdefX/have", b"{}")[0], 404)
        self.assertEqual(self.ask("POST", "/app/have", b"", Content_Length="999999999")[0], 413)

    def find(self, key, nonce="0123456789abcdef", me=""):
        ask = f"duplio?2 {me} {nonce}" if me else f"duplio?3 {nonce}"
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(1)
            for _ in range(3):                                               # поток ответа мог ещё не подняться
                s.sendto(f"{ask} {securecore.seal(key, 'find ' + nonce)}".encode(), ("127.0.0.1", self.rc.port))
                try:
                    return s.recvfrom(512)[0].decode()
                except OSError:
                    pass
        return ""

    def test_answers_only_to_its_own_phone(self):
        here = f"0123456789abcdef 127.0.0.1 {self.rc.port}"
        reply = self.find(MINE)
        self.assertEqual(reply, f"duplio!2 {here} {securecore.seal(MINE, 'here ' + here)}")
        self.assertNotIn(MINE, reply)
        self.assertNotIn(ME, reply)
        self.assertEqual(self.find(MINE, me=ME), reply, "приложение до 0.8.25 спрашивает с номером")
        self.assertEqual((self.find("cd" * 32), self.find("cd" * 32, me=ME), self.find("", me="ffffffffffffffff")), ("", "", ""))

    def test_says_only_that_it_is_here(self):
        """Телефон с чужим кодом узнаёт одно: Duplio рядом есть. Ни имени, ни адреса, ни кода."""
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(3)
            s.sendto(b"duplio?0 0123456789abcdef", ("127.0.0.1", self.rc.port))
            self.assertEqual(s.recvfrom(512)[0], b"duplio!0 0123456789abcdef")

    def test_log_tells_who_knocked(self):
        with self.assertLogs(phonecore.log, "INFO") as got:
            self.assertEqual(self.find("zz" * 32), "")
            self.ask("GET", "/app/info")
            for path in ("/zzzzzzz", "/zzzzzzz"):
                c = http.client.HTTPConnection("127.0.0.1", self.rc.port, timeout=5)
                c.request("GET", path)
                c.getresponse().read()
                c.close()
        said = [r.getMessage() for r in got.records]
        self.assertEqual(sorted(x.split(" — ")[1] for x in said if "127.0.0.1" in x),
                         ["ищет по сети, не подключён", "код страницы чужой", "на связи"])
        self.assertFalse([x for x in said if any(k in x for k in (self.rc.token, "zzz", ME, MINE))], "ни кода, ни ключа")

    def test_browser_icon_is_not_a_stranger(self):
        """Значок браузер просит сам, без кода: в журнале это не «чужой код»."""
        with self.assertNoLogs(phonecore.log, "INFO"):
            c = http.client.HTTPConnection("127.0.0.1", self.rc.port, timeout=5)
            c.request("GET", "/favicon.ico")
            self.assertEqual(c.getresponse().status, 404)
            c.close()

    def test_silent_after_stop(self):
        port = self.rc.port
        self.assertTrue(self.find(MINE))
        self.rc.start("127.0.0.1", port)                                       # выкл → вкл
        self.assertEqual(self.rc.port, port)
        time.sleep(0.5)                                                      # прежний поток точно ушёл — отвечает новый
        self.assertTrue(self.find(MINE))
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

    def test_rest_is_not_awaited_after_cancel(self):
        self.put("a", b"123", total=5)
        self.assertIsNone(self.rc.take_finished())
        self.rc.enough()
        self.assertEqual(self.rc.take_finished(), (1, 3, 1))

    def test_file_started_at_the_moment_of_cancel_is_the_last(self):
        self.put("a", b"123", total=5)
        self.rc.enough()
        self.rc.take_finished()
        self.put("b", b"45", total=5)
        self.assertEqual(self.rc.take_finished(), (1, 2, 1))

    def test_whole_size_is_known_only_if_told_about_every_pack(self):
        def put(name, batch, size):
            head = {"X_Bytes": str(size)} if size else {}
            self.ask("PUT", None, b"123", X_Name=name, X_Batch=batch, X_Total="3", X_Mtime="1", **head)
        put("a", "1", 100)
        put("b", "1", 100)
        self.assertEqual(self.rc.plan(), 100)                          # одну пачку дважды не считаем
        put("c", "2", 0)
        self.assertEqual(self.rc.plan(), 0)                            # про вторую не сказали — всего не знаем
        self.rc.enough()
        self.rc.take_finished()
        put("d", "3", 50)
        self.assertEqual(self.rc.plan(), 50)

    def test_wanted_files_go_to_their_own_folder(self):
        """«Каждый раз спрашивать»: в выбранную папку — только те файлы, для которых её выбрали, и один раз."""
        other = os.path.join(self.to, "Отпуск")
        self.rc.sort = True                              # выбрал папку сам — внутри неё не раскладываем
        self.rc.want([("a.jpg", 3, 5_000_000), ("b.jpg", 3, 5_000_000)], other)
        self.assertEqual(self.put("a.jpg", b"123", total=1, mtime=5_000_900), 200)
        self.assertEqual(os.listdir(other), ["a.jpg"])
        self.assertEqual(self.rc.last_folder, other)
        self.put("b.jpg", b"123", batch="2", mtime=9_000_000)      # имя и размер те же, а снимок другой
        self.put("a.jpg", b"123", batch="3", mtime=5_000_000)      # просьба уже выполнена
        self.assertEqual(os.listdir(other), ["a.jpg"])
        self.assertEqual(self.rc.last_folder, self.rc.folder)
        self.rc.enough()
        self.put("b.jpg", b"123", batch="4", mtime=5_000_000)
        self.assertEqual(os.listdir(other), ["a.jpg"], "отменили — просьбы больше нет")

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
        text = f"http://255.255.255.255:65535/{t}#{phonecore.new_key()}"
        self.assertLessEqual(len(text), 53)
        qrcore.matrix(text)


class Link(Base):
    """Подключение: одноразовый ключ из QR-кода, отпечаток сертификата, ключ телефона."""

    N = "0f" * 16

    def ask_pair(self, key=None, cert=None, join=True, phone="aabbccddeeff0011", name="Galaxy", said=None, n=N, **more):
        """Один вопрос /pair: (код, ответ, сертификат)."""
        c, key = Tls(self.rc.port), self.rc.key if key is None else key
        text = f"wait {phone} {n} {int(more.get('ok') is True)} " if more.get("wait") else f"phone {phone} {n} {int(join)} "
        try:
            c.request("POST", "/pair", json.dumps({"id": phone, "n": n, "name": name, "join": join if said is None else said, "v": 2,
                                                   "m": securecore.seal(key, text + (cert or c.cert))} | more))
            r = c.getresponse()
            return r.status, json.loads(r.read()), c.cert
        finally:
            c.close()

    def link_phone(self, name="Galaxy", phone="aabbccddeeff0011"):
        """Весь путь, как у приложения: имя, просьба, код сошёлся, «да» с обеих сторон."""
        key = self.rc.key
        look = self.ask_pair(join=False, phone=phone)[1]
        code, got, cert = self.ask_pair(phone=phone, name=name)
        self.assertEqual((code, phonecore.commit(got["r"])), (200, look["c"]), "число то самое, что обещали")
        self.assertEqual(self.rc.asking(), (name, phonecore.pair_code(got["r"], phone, self.N, cert)), "коды на экранах одинаковые")
        self.rc.answer(True)
        return key, self.ask_pair(key=key, phone=phone, wait=True, ok=True)[1]

    def test_link_and_send(self):
        calls = []
        self.rc.on_pair = lambda: calls.append(1)
        key, got = self.link_phone()
        self.assertEqual((got["state"], calls), ("yes", [1]))
        self.assertEqual(got["m"], securecore.seal(key, f"pc aabbccddeeff0011 {self.N} {got['secret']} {self.rc.cert}"))
        self.assertEqual([p["name"] for p in self.rc.phones], ["Мой", "Galaxy"])
        head = {"X-Duplio": "aabbccddeeff0011." + got["secret"]}
        self.assertEqual(self.ask("PUT", None, b"1", X_Name="a", **head)[0], 200)
        self.assertEqual(self.files(), ["a"])
        again = self.ask_pair(key=key, wait=True, ok=True)[1]                  # ответ потерялся — тот же ещё раз
        self.assertEqual((again["secret"], calls), (got["secret"], [1]))

    def test_nobody_is_linked_without_both_answers(self):
        """Ключ из QR-кода сам по себе ничего не даёт: нужно «да» и на компьютере, и на телефоне."""
        key = self.rc.key
        self.assertNotIn("secret", self.ask_pair()[1])
        for ok in (False, True):
            self.assertEqual(self.ask_pair(key=key, wait=True, ok=ok)[1], {"state": "wait"}, "компьютер молчит")
        self.rc.answer(True)
        self.assertEqual(self.ask_pair(key=key, wait=True, ok=False)[1], {"state": "wait"}, "телефон ещё не подтвердил")
        unsigned = securecore.seal(key, f"wait aabbccddeeff0011 {self.N} 0 {self.rc.cert}")
        self.assertEqual(self.ask_pair(key=key, wait=True, ok=True, m=unsigned)[0], 404, "«ok» — под подписью")
        self.assertEqual(self.ask_pair(key=key, wait=True, ok=True, n="0e" * 16)[0], 404, "чужой вопрос")
        self.assertEqual(self.ask_pair(key=key, wait=True, ok=True, phone="aabbccddeeff0022")[0], 404)
        self.assertEqual(len(self.rc.phones), 1)

    def test_refusal(self):
        key = self.rc.key
        self.ask_pair()
        self.rc.answer(False)
        self.assertIsNone(self.rc.asking())
        self.assertEqual(self.ask_pair(key=key, wait=True, ok=True)[1], {"state": "no"})
        self.rc.answer(True)                                                   # поздно
        self.assertEqual(self.ask_pair(key=key, wait=True, ok=True)[0], 404)
        key = self.rc.key
        self.ask_pair()
        self.ask_pair(key=key, wait=True, stop=True)                           # отменили на телефоне
        self.assertIsNone(self.rc.asking())
        self.assertEqual(len(self.rc.phones), 1)

    def test_codes_differ_when_someone_is_between(self):
        a = phonecore.pair_code("aa" * 16, "aabbccddeeff0011", self.N, "11" * 32)
        self.assertRegex(a, r"^\d{3} \d{3}$")
        self.assertNotEqual(a, phonecore.pair_code("aa" * 16, "aabbccddeeff0011", self.N, "22" * 32), "сертификат другой")
        self.assertNotEqual(a, phonecore.pair_code("ab" * 16, "aabbccddeeff0011", self.N, "11" * 32))

    def test_old_key_and_forgotten_question(self):
        self.rc._key_at -= phonecore.KEY_LIFE + 1
        self.assertEqual((self.ask_pair(join=False)[0], self.ask_pair()[0]), (404, 404), "ключ полежал — не годится")
        self.rc.new_key()
        self.ask_pair()
        self.rc._ask["seen"] -= phonecore.ASK_SILENT + 1
        self.assertIsNone(self.rc.asking(), "телефон ушёл — спрашивать не о чем")
        self.rc._ask["at"] -= phonecore.ASK_LIFE + 1
        self.rc.answer(True)
        self.assertEqual(self.ask_pair(key=self.rc._ask["key"], wait=True, ok=True)[0], 404)

    def test_old_app_is_told_to_update(self):
        self.assertEqual(self.ask_pair(v=1)[0], 409)
        self.assertEqual((self.rc.asking(), len(self.rc.phones)), (None, 1))

    def test_key_works_once(self):
        key = self.rc.key
        self.assertEqual(self.ask_pair()[0], 200)
        self.assertNotEqual(self.rc.key, key)
        self.assertEqual(self.ask_pair(key=key, phone="aabbccddeeff0022")[0], 404)

    def test_looking_first_changes_nothing(self):
        """Телефон сначала спрашивает имя и только потом просится."""
        key = self.rc.key
        code, got, _ = self.ask_pair(join=False)
        self.assertEqual((code, got["name"], got["secret"], self.rc.key, len(self.rc.phones), self.rc.asking()),
                         (200, socket.gethostname(), "", key, 1, None))
        self.assertEqual(self.ask_pair(join=False, said=True)[0], 404)         # вопрос не выдать за просьбу

    def test_man_in_the_middle_and_strangers(self):
        self.assertEqual(self.ask_pair(key="не тот")[0], 404)
        self.assertEqual(self.ask_pair(key="")[0], 404)
        self.assertEqual(self.ask_pair(cert="0" * 64)[0], 404)                 # телефон видел другой сертификат
        for body in (b"", b"[]", b"{}", b'{"id": 5, "n": 1, "m": 2}', b"\xff"):
            self.assertEqual(self.ask("POST", "/pair", body)[0], 400 if len(body) < 3 or body == b"\xff" else 404, body)
        self.assertEqual(self.ask("POST", "/pair", b"x" * 5000)[0], 413)
        self.assertEqual(len(self.rc.phones), 1)

    def test_same_phone_again_takes_its_place(self):
        a = self.link_phone("Старое")[1]["secret"]
        b = self.link_phone("Новое")[1]["secret"]
        self.assertEqual([(p["name"], p["secret"]) for p in self.rc.phones[1:]], [("Новое", b)])
        self.assertNotEqual(a, b)

    def test_phone_leaves_by_itself(self):
        other = {"id": "aabbccddeeff0033", "name": "x", "secret": "cd" * 32, "added": 0}
        self.rc.phones.append(other)
        self.assertEqual(self.ask("POST", "/app/bye", b"{}")[0], 200)
        self.assertEqual(self.rc.phones, [other])

    def test_link_outlives_restart(self):
        """Компьютер перезапустили, адрес и порт другие — сертификат тот же, телефон свой."""
        again = phonecore.Receiver(self.to, PAGE, secret=self.rc.secret)
        again.token, again.phones = self.rc.token, json.loads(json.dumps(self.rc.phones))
        self.addCleanup(again.stop)
        cert = self.rc.cert
        self.rc.stop()
        again.start("127.0.0.1", free_port())
        self.rc = again
        self.assertEqual((again.cert, self.ask("GET", "/app/info")[0]), (cert, 200))

    def test_broken_key_file_is_replaced(self):
        path = os.path.join(self.dir, "x", "k.pem")
        first = securecore.identity(path)[1]
        self.assertEqual(securecore.identity(path)[1], first)
        with open(path, "w") as f:
            f.write("мусор")
        self.assertNotEqual(securecore.identity(path)[1], first)
        self.assertEqual(os.listdir(os.path.dirname(path)), ["k.pem"])

    def crowd(self, n):
        out = []
        for _ in range(n):
            c = socket.create_connection(("127.0.0.1", self.rc.port), 5)
            self.addCleanup(c.close)
            out.append(c)
        return out

    def closed(self, socks):
        """Сколько из них компьютер уже закрыл."""
        n = 0
        for c in socks:
            c.settimeout(0.01)
            try:
                n += c.recv(1) == b""
            except TimeoutError:
                pass
            except OSError:
                n += 1
        return n

    def test_crowd_of_strangers(self):
        """Молчаливых незнакомых — не больше предела, а свой телефон проходит и сквозь толпу."""
        socks = self.crowd(phonecore.GUESTS_IP * 3)
        time.sleep(0.5)
        self.assertLessEqual(len(self.rc._server.guests), phonecore.GUESTS_IP)
        self.assertEqual(self.closed(socks), phonecore.GUESTS_IP * 2, "лишние закрыты, самые давние")
        for _ in range(5):
            self.assertEqual(self.ask("GET", "/app/info")[0], 200)

    def test_strangers_do_not_stay(self):
        self.addCleanup(setattr, phonecore, "GUEST_LIFE", phonecore.GUEST_LIFE)
        phonecore.GUEST_LIFE = 1
        slow = self.crowd(3)
        slow[0].sendall(b"GET / HTTP/1.1\r\n")                                 # и тот, кто тянет заголовки по байту
        end = time.monotonic() + 6
        while time.monotonic() < end and self.rc._server.guests:
            try:
                slow[0].sendall(b"X")
            except OSError:
                pass
            time.sleep(0.2)
        self.assertEqual((len(self.rc._server.guests), self.closed(slow[1:])), (0, 2))

    def test_own_phone_takes_its_time(self):
        """Свой телефон шлёт файл дольше, чем терпят незнакомого, и предел его не касается."""
        self.addCleanup(setattr, phonecore, "GUEST_LIFE", phonecore.GUEST_LIFE)
        phonecore.GUEST_LIFE = 0.5
        s = self.half(size=2000, sent=1000)
        time.sleep(1.5)
        self.assertEqual(len(self.rc._server.guests), 0)
        s.sendall(b"0" * 1000)
        end = time.monotonic() + 5
        while time.monotonic() < end and not [f for f in self.files() if not f.endswith(".part")]:
            time.sleep(0.05)
        self.assertTrue([f for f in self.files() if not f.endswith(".part")], "дошёл целиком")

    def test_silent_guest_does_not_block_others(self):
        with socket.create_connection(("127.0.0.1", self.rc.port)):            # подключился и молчит
            t = time.time()
            self.assertEqual(self.ask("GET", "/app/info")[0], 200)
            self.assertLess(time.time() - t, 2)


class Sort(Base):
    def test_by_kind(self):
        self.put("до.jpg", b"0")
        self.rc.sort = True
        for n in ("a.JPG", "b.mp4", "c.mp3", "d.pdf", "e.zip", "f.apk", "g", "a.JPG"):
            self.assertEqual(self.put(n, b"1"), 200)
        got = sorted(os.path.relpath(os.path.join(r, f), self.to) for r, _, fs in os.walk(self.to) for f in fs)
        self.assertEqual(got, sorted(["до.jpg", "Фото\\a.JPG", "Фото\\a (2).JPG", "Видео\\b.mp4", "Музыка\\c.mp3",
                                      "Документы\\d.pdf", "Архивы\\e.zip", "Приложения\\f.apk", "Другое\\g"]))
        self.rc.sort = False                                                  # выключили — разложенное всё равно узнаём
        files = [["a.JPG", 1, 1500000000123], ["до.jpg", 1, 1500000000123], ["нет.jpg", 1, 1500000000123]]
        self.assertEqual(json.loads(self.ask("POST", "/app/have", json.dumps({"files": files}))[1]), {"have": [0, 1]})
        same = {"files": [[1, hashlib.sha256(b"1").hexdigest()]]}
        self.assertEqual(json.loads(self.ask("POST", "/app/same", json.dumps(same))[1]), {"same": [0]})

    def test_taken_name_is_not_a_reason_to_lose_a_file(self):
        self.put("Фото", b"file")
        self.rc.sort = True
        self.assertEqual(self.put("a.jpg", b"1"), 200)
        self.assertEqual(self.files(), ["a.jpg", "Фото"])


if __name__ == "__main__":
    unittest.main()
