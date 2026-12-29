"""Видео с телефона потоком: проигрыватель берёт его по адресу 127.0.0.1, телефон шлёт с того места, которое сейчас нужно.

Приехавшее складывается в файл на своё место, дыры дополняются потом. Файл собрался весь — он обычный «посмотренный»
(gallerycore.Loans). Проигрыватель закрыли — телефон больше не шлёт, а при новом открытии продолжим с того, что есть.
"""

import ctypes
import http.server
import msvcrt
import os
import re
import secrets
import shutil
import threading
import time
from urllib.parse import quote

import gallerycore
from logs import log

PLAYERS = {"mpc-hc64.exe", "mpc-hc.exe", "mpc-be64.exe", "mpc-be.exe", "vlc.exe", "mpv.exe"}      # берут видео по адресу; проверен MPC-HC
SMALL = 30 << 20                 # меньше — быстрее привезти целиком
NEAR = 8 << 20                   # до нужного места столько — дождёмся, дальше — просим телефон начать оттуда
IDLE = 20                        # столько секунд никто не смотрит — телефон отдыхает
WAIT = 20                        # столько ждём байты, потом обрываем: связь пропала
CHUNK = 1 << 18
FREE_LEFT = 1 << 30              # столько на диске не занимаем
TYPES = {".mp4": "video/mp4", ".mov": "video/quicktime", ".mkv": "video/x-matroska", ".webm": "video/webm", ".3gp": "video/3gpp"}


def player(ext=".mp4"):
    """Программа Windows для таких файлов, если она умеет играть по адресу, иначе ""."""
    size = ctypes.c_ulong(1024)
    out = ctypes.create_unicode_buffer(size.value)
    if ctypes.windll.shlwapi.AssocQueryStringW(0, 2, ext, "open", out, ctypes.byref(size)):
        return ""
    return out.value if os.path.basename(out.value).lower() in PLAYERS and os.path.isfile(out.value) else ""


def sparse(f):
    """Файл с дырами: иначе запись в конец заставила бы Windows сначала заполнить нулями всё до него."""
    got = ctypes.c_ulong()
    ctypes.windll.kernel32.DeviceIoControl(ctypes.c_void_p(msvcrt.get_osfhandle(f.fileno())), 0x900C4, None, 0, None, 0, ctypes.byref(got), None)


class Film:
    """Одно видео. ask(номер просьбы, с какого места) → bool — попросить телефон."""

    def __init__(self, shot, ask, stop, done=lambda film: None):
        self.shot, self.size, self.ask, self.stop_phone, self.done = shot, shot.size, ask, stop, done
        self.token = secrets.token_hex(16)
        self.dir = os.path.join(gallerycore.WORK, self.token)
        os.makedirs(self.dir, exist_ok=True)
        self.path = os.path.join(self.dir, shot.name)
        self.file = open(self.path, "w+b", buffering=0)      # открыт, пока качаем: открывать на каждый кусок — в десятки раз медленнее
        sparse(self.file)
        self.file.truncate(self.size)
        self.disk = threading.Lock()
        self.cond = threading.Condition()
        self.parts = []                  # что уже есть: [(от, до)], по порядку, без стыков
        self.job, self.at = "", 0        # нынешняя просьба и до какого места по ней доехало
        self.readers, self.seen, self.turn = 0, time.monotonic(), 0
        self.told = False                # сказали, что собрался весь
        self.bad = False                 # телефон сказал, что не отдаст

    # ---------- что есть

    def _end(self, pos):
        """До какого места подряд есть байты, начиная с pos."""
        return next((b for a, b in self.parts if a <= pos < b), pos)

    def _hole(self, pos=0):
        """Первое место не раньше pos, которого нет; всё есть — size."""
        while pos < self.size and self._end(pos) > pos:
            pos = self._end(pos)
        return pos

    @property
    def whole(self):
        return self.parts == [(0, self.size)]

    def _add(self, a, b):
        keep = []
        for x, y in self.parts:
            if y < a or x > b:
                keep.append((x, y))
            else:
                a, b = min(a, x), max(b, y)
        self.parts = sorted(keep + [(a, b)])

    # ---------- телефон (поток сервера приёма)

    def _call(self, pos):
        self.job, self.at = secrets.token_hex(8), pos
        if not self.ask(self, self.job, pos):
            self.job = ""

    def accept(self, job, pos, size):
        with self.cond:
            return bool(job) and job == self.job and pos == self.at and pos + size == self.size

    def write(self, job, pos, data):
        """Кусок от телефона. False — дальше по этой просьбе не нужно."""
        with self.cond:
            if job != self.job:
                return False
        with self.disk:
            if self.file.closed:
                return False
            self.file.seek(pos)
            self.file.write(data)
        with self.cond:
            self._add(pos, pos + len(data))
            if job != self.job:
                self.cond.notify_all()
                return False
            self.at = pos + len(data)
            self.cond.notify_all()
            whole = self.whole and not self.told
            if self.whole:
                self.job, self.told = "", True
            elif not self.readers and time.monotonic() - self.seen > IDLE:
                self.job = ""
                log.info("Видео с телефона: закрыли, приехало %d из %d МБ", sum(b - a for a, b in self.parts) >> 20, self.size >> 20)
                return False
            else:
                end = self._end(self.at - 1)
                if self.at < self.size and end - self.at < NEAR:
                    return True
                hole = self._hole(end)                   # дальше уже есть (или файл кончился) — за следующей дырой
                self._call(hole if hole < self.size else self._hole())
                return False
        if whole:
            self.shut()
            self.done(self)
        return True

    def refused(self, job):
        with self.cond:
            if job == self.job:
                self.job, self.bad = "", True
                self.cond.notify_all()

    def lost(self, job):
        """Соединение оборвалось само: проигрыватель попросит снова, а не ждёт до упора."""
        with self.cond:
            if job == self.job:
                self.job = ""
                self.cond.notify_all()

    def shut(self):
        with self.disk:
            self.file.close()

    def stop(self):
        with self.cond:
            going, self.job = bool(self.job), ""
            self.cond.notify_all()
        if going:
            self.stop_phone()

    # ---------- проигрыватель (поток своего сервера)

    def read(self, f, pos, turn):
        """Сколько есть с этого места, не больше CHUNK; нет — ждём. b"" — не дождались."""
        until = time.monotonic() + WAIT
        with self.cond:
            while True:
                end = min(self._end(pos), pos + CHUNK)
                if end > pos:
                    break
                if self.bad or time.monotonic() > until or turn != self.turn:      # проигрыватель уже просит другое место
                    return b""
                if not self.job or not self.at <= pos < self.at + NEAR:
                    self._call(pos)
                self.cond.wait(.25)
            self.seen = time.monotonic()
        f.seek(pos)
        return f.read(end - pos)


class Films:
    """Все открытые видео и сервер для проигрывателя. Телефон шлёт одно за раз — то, которое просили последним."""

    def __init__(self, say, done=lambda film: None):
        self.say, self.done, self.films, self.now, self.server = say, done, {}, None, None
        self.lock = threading.Lock()

    def url(self, shot):
        """Адрес для проигрывателя; "" — на диске мало места."""
        old = next((f for f in self.films.values() if (f.shot.id, f.size, f.shot.mtime) == (shot.id, shot.size, shot.mtime) and os.path.isfile(f.path)), None)
        if old is None:
            os.makedirs(gallerycore.WORK, exist_ok=True)
            if shutil.disk_usage(gallerycore.WORK).free - FREE_LEFT < shot.size:
                return ""
            old = Film(shot, self._ask, lambda: self.say({"do": "filmstop"}), self.done)
            self.films[old.token] = old
        old.bad, old.seen = False, time.monotonic()
        if self.server is None:
            self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _handler(self))
            self.server.daemon_threads = True
            threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return f"http://127.0.0.1:{self.server.server_address[1]}/{old.token}/{quote(shot.name)}"

    def _ask(self, film, job, pos):
        with self.lock:
            old, self.now = self.now, film
        if old is not None and old is not film:
            old.job = ""                                 # два окна сразу: шлём тому, где только что мотали
        return self.say({"do": "film", "job": job, "ids": [film.shot.id], "from": pos})

    def stop(self):
        if self.now is not None:
            self.now.stop()

    def close(self):
        self.stop()
        for f in self.films.values():
            with f.cond:
                f.bad = True                             # кто ждёт байты — не ждёт: иначе файл занят и не сотрётся
                f.cond.notify_all()
            f.shut()
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
            self.server = None


def _handler(films):
    class Handler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def do_HEAD(self):
            self._go(False)

        def do_GET(self):
            self._go(True)

        def _go(self, body):
            film = films.films.get(self.path.split("/")[1]) if self.path.count("/") == 2 else None
            m = re.fullmatch(r"bytes=(\d{1,15})-(\d{0,15})", self.headers.get("Range", ""))
            a = int(m[1]) if m else 0
            if film is None or a >= film.size:
                self.send_response(404 if film is None else 416)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            b = min(int(m[2]), film.size - 1) if m and m[2] else film.size - 1
            self.send_response(206 if m else 200)
            self.send_header("Content-Type", TYPES.get(os.path.splitext(film.path)[1].lower(), "application/octet-stream"))
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(b - a + 1))
            if m:
                self.send_header("Content-Range", f"bytes {a}-{b}/{film.size}")
            self.end_headers()
            if body:
                self._send(film, a, b + 1)

        def _send(self, film, at, end):
            with film.cond:
                film.turn += 1
                turn = film.turn
                film.readers += 1
                film.cond.notify_all()
            try:
                with open(film.path, "rb", buffering=0) as f:
                    while at < end:
                        data = film.read(f, at, turn)[:end - at]
                        if not data:
                            self.close_connection = True     # обещали больше, чем отдали, — соединение рвём
                            return
                        self.wfile.write(data)
                        at += len(data)
            except OSError:
                self.close_connection = True             # закрыли или перемотали
            finally:
                with film.cond:
                    film.readers -= 1
                    film.seen = time.monotonic()

    return Handler
