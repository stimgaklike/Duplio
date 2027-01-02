"""«Сообщить о проблеме»: в отчёте нет личного. Сторож читает исходники: в каждую строку log.…() подставляет секрет и ищет его после очистки."""

import ast
import glob
import gzip
import http.server
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)
import i18n  # noqa: E402
import logs  # noqa: E402
import reportcore as R  # noqa: E402

S = "СЕКРЕТ"
HOSTILE = {
    "файл": rf"C:\Users\{S}\Мама — море (1) · лето → юг\{S} ночь.jpg",
    "файл без расширения": rf"E:\1. {S}\{S} — копия",
    "папка": rf"D:\{S} — дом · {S}\Фото ({S})",
    "папка с обманкой": rf"D:\{S} · нагрузка {S}",
    "сеть": rf"\\{S}\общая {S}\отпуск.mp4",
    "длинный путь": rf"\\?\C:\{S}\x.png",
    "ссылка": f"https://{S}.ru/watch?v={S}",
    "ошибка Windows": f"[WinError 2] Не удается найти указанный файл: 'C:\\\\Users\\\\{S}\\\\a b.jpg'",
    "ошибка с двумя путями": f"[Errno 13] Permission denied: 'C:\\\\{S}\\\\a.jpg' -> 'D:\\\\{S} {S}\\\\b.jpg'",
    "ошибка сайта": f"[youtube] {S}123456: Sign in to confirm your age",
    "почта": f"{S.lower()}@example.com",
}


def formats():
    """(файл, строка, шаблон) каждого log.…("…") в программе."""
    for path in sorted(glob.glob(os.path.join(ROOT, "*.py"))):
        with open(path, encoding="utf-8") as f:
            tree = ast.parse(f.read())
        for n in ast.walk(tree):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name) and n.func.value.id == "log" and n.args:
                a = n.args[1] if n.func.attr == "log" else n.args[0]
                if isinstance(a, ast.Constant) and isinstance(a.value, str):
                    yield os.path.basename(path), n.lineno, a.value


def fill(fmt, bad):
    """Шаблон с секретом на месте каждого %s по очереди: [готовые строки]."""
    import re
    spots = re.findall(r"%[-0-9.]*([sdfxr])", fmt)
    for k in [i for i, t in enumerate(spots) if t == "s"]:
        yield fmt % tuple((bad if i == k else "3") if t == "s" else 3 for i, t in enumerate(spots))


class NothingPersonal(unittest.TestCase):
    def test_every_log_line_of_the_program(self):
        seen, leaks = 0, []
        for file, line, fmt in formats():
            for kind, bad in HOSTILE.items():
                for text in fill(fmt, bad):
                    seen += 1
                    got = R.clean("2027-01-02 03:04:05,678 INFO    MainThread: " + text)
                    if S.lower() in got.lower():
                        leaks.append(f"{file}:{line} [{kind}] {got[:160]}")
        self.assertGreater(seen, 500, "сторож видит строки журнала")
        self.assertEqual(leaks, [], "\n" + "\n".join(leaks[:30]))

    def test_useful_part_stays(self):
        why = next(k for k in i18n.EN if k.startswith("снимок изменился бы"))
        for line, want in (
                (r"   заменён: E:\Мама\a.jpg → a.jpg (1,2 МБ → 300 КБ)", "   заменён: ‹файл.jpg› (1,2 МБ → 300 КБ)"),
                (r"Поиск: E:\Мама (1) · типы photo,video · нагрузка normal", "Поиск: ‹папка› · типы photo,video · нагрузка normal"),
                (rf"   пропущен: E:\Мама\b.CR2 — {why}", f"   пропущен: ‹файл.cr2› — {why}"),
                ("С телефона: 192.168.1.5 — на связи", "С телефона: ‹адрес› — на связи"),
                ("—— запуск Duplio 1.5.0 · Python 3.14.5 · Windows 10.0.26300", "—— запуск Duplio 1.5.0 · Python 3.14.5 · Windows 10.0.26300"),
                ('  File "C:\\Users\\Иван\\Duplio\\app.py", line 12, in main', '  File "app.py", line 12, in main'),
                ("Скачать: не вышло https://a.b/c — [vk] Video only available", "Скачать: не вышло ‹ссылка› — [vk] Video only available")):
            self.assertEqual(R.clean("2027-01-02 03:04:05,678 " + line), "2027-01-02 03:04:05,678 " + want)

    def test_traceback(self):
        text = f"""2027-01-02 03:04:05,678 ERROR   MainThread: Необработанная ошибка
Traceback (most recent call last):
  File "C:\\Users\\{S}\\AppData\\Local\\Programs\\Duplio\\dups_page.py", line 831, in _work
    with open(path) as f:
FileNotFoundError: [Errno 2] No such file or directory: 'E:\\\\{S}\\\\{S} и я.jpg'
OSError: {S} и я.jpg"""
        got = R.clean(text)
        self.assertNotIn(S, got)
        for part in ('File "dups_page.py", line 831, in _work', "with open(path) as f:", "FileNotFoundError: [Errno 2] No such file or directory: '‹файл.jpg›'"):
            self.assertIn(part, got)

    def test_names_of_people_and_devices(self):
        words = R.own_words([{"name": "S24 Ultra пользователя Фёдор"}, {"name": "Anna's Pixel"}])
        phone = "S24 Ultra пользователя Фёдор  2027-01-02 03:04:05 I связь: failed to connect to /192.168.1.61 (port 8765) from /fe80::1c2d:3e4f:5a6b:7c8d%wlan0"
        got = R.clean(phone + "\nС телефона ФЁДОР и anna\nключ " + "ab12" * 16, words)
        for bad in ("Фёдор", "ФЁДОР", "anna", "192.168", "fe80", "1c2d", "ab12ab12"):
            self.assertNotIn(bad, got)
        self.assertTrue(got.startswith("2027-01-02 03:04:05 I связь: failed to connect to"), got)
        self.assertIn("port 8765", got)
        self.assertIn(os.environ["USERNAME"], words)


class Report(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="report_")
        self.addCleanup(shutil.rmtree, self.dir, True)
        for mod, name in ((logs, "DIR"), (R, "URL"), (R, "TIMEOUT")):
            self.addCleanup(setattr, mod, name, getattr(mod, name))
        logs.DIR = self.dir
        with open(os.path.join(self.dir, logs.FILE), "w", encoding="utf-8") as f:
            f.write(f"2027-01-02 03:04:05,678 INFO    MainThread: Поиск: D:\\{S} · типы photo · нагрузка normal\n" * 9000)
        with open(os.path.join(self.dir, logs.PHONE_FILE), "w", encoding="utf-8") as f:
            f.write(f"Телефон {S}  2027-01-02 03:04:05 I связь: пропал Wi-Fi\n")

    def serve(self, code=200):
        got = []

        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                got.append((dict(self.headers), json.loads(gzip.decompress(self.rfile.read(int(self.headers["Content-Length"]))))))
                self.send_response(code)
                self.end_headers()

            def log_message(self, *a):
                pass
        s = http.server.HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        self.addCleanup(s.server_close)
        self.addCleanup(s.shutdown)
        R.URL = f"http://127.0.0.1:{s.server_port}/r"
        return got

    def test_log_only_with_the_tick(self):
        self.assertNotIn("log", R.make("не ищет"))
        r = R.make(" не ищет ", " a@b.c ", True, "1920×1080")
        self.assertEqual((r["text"], r["reply"]), ("не ищет", "a@b.c"))
        self.assertIn("Поиск: ‹папка›", r["log"])
        self.assertIn("—— телефон\n2027-01-02 03:04:05 I связь: пропал", r["log"])
        self.assertNotIn(S, json.dumps(r, ensure_ascii=False))
        self.assertLess(len(r["log"]), R.LOG_MAX + R.PHONE_MAX + 100)
        self.assertTrue(r["log"].startswith("2027-01-02"), "начинается с целой строки")
        self.assertNotIn("reply", R.make("x"))

    def test_about_has_no_names(self):
        a = json.dumps(R.about("1×1"), ensure_ascii=False).lower()
        for w in R.own_words():
            self.assertNotIn(w.lower(), a)
        self.assertEqual(R.about()["Duplio"], R.VERSION)

    def test_goes_as_it_was_shown(self):
        got = self.serve()
        r = R.make("не ищет", with_log=True)
        self.assertEqual(R.send(r), r["id"])
        head, body = got[0]
        self.assertEqual(body, r)
        self.assertEqual(head["User-Agent"], "Duplio")

    def test_why_not_sent(self):
        for code, why in ((429, "Слишком много"), (500, "Сервер не принял"), (404, "Сервер не принял")):
            self.serve(code)
            with self.assertRaises(R.Failed) as e:
                R.send(R.make("x"))
            self.assertTrue(str(e.exception).startswith(why), e.exception)
            self.assertIn(str(e.exception), i18n.EN)
        R.URL, R.TIMEOUT = "http://127.0.0.1:1/r", 3
        with self.assertRaises(R.Failed) as e:
            R.send(R.make("x"))
        self.assertIn("интернет", str(e.exception))

    def test_only_encrypted(self):
        for bad in ("", "http://example.com/r", "ftp://x"):
            R.URL = bad
            with self.assertRaises(R.Failed):
                R.send(R.make("x"))

    def test_off_until_there_is_where_to_send(self):
        R.URL = ""
        self.assertFalse(R.on())


if __name__ == "__main__":
    unittest.main()
