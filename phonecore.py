"""Приём файлов с телефона по домашней сети — без окна.

Телефон открывает адрес из QR-кода (страница phone/page.html или приложение) и отправляет файлы по одному: PUT с именем,
датой и размером в заголовках. В адресе — код: без него сервер отвечает 404 на всё. Слушаем только адрес домашней
сети, а не все сразу (на VPN приёма нет). Файл пишется под временным именем и получает своё, только когда пришёл
целиком; занятое имя не затирается — «(2)».

Адрес компьютера сменился — телефон ищет его сам: рассылает по сети «duplio?1 …» (UDP, тот же порт), отвечает только
тот, у кого тот же код. Сам код по сети при этом не ходит: и вопрос, и ответ подписаны им (HMAC), а адрес — внутри
подписи, поэтому чужое устройство не может увести телефон к себе.
"""

import ctypes
import hashlib
import hmac
import http.server
import json
import os
import re
import secrets
import select
import shutil
import socket
import socketserver
import struct
import threading
import time
from urllib.parse import unquote

from logs import log

PORT = 8765                      # постоянный: телефон запоминает адрес вместе с портом
PORT_TRIES = 10
PART = re.compile(r"\.duplio-[0-9a-f]{16}\.part")
TOKEN = re.compile(r"[A-Za-z0-9_-]{16,24}")
FREE_LEFT = 2 ** 30              # столько на диске не занимаем
QUIET = 20                       # телефон пропал: столько секунд без файлов — приём пачки закончен
CHUNK = 1 << 20
BODY_MAX = 8 << 20             # список файлов от телефона: 40 000 имён — около 3 МБ
APK_TYPE = "application/vnd.android.package-archive"


def new_token():
    return secrets.token_urlsafe(12)


def clean_name(name):
    """Имя с телефона → имя, которое Windows примет, и точно в нашей папке."""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", re.split(r"[/\\]", name)[-1]).rstrip(". ") or "файл"
    stem, ext = os.path.splitext(name)
    if re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)", stem.split(".")[0].strip()):
        stem = "_" + stem
    return stem[:150] + ext[:20]


def seal(token, text):
    return hmac.new(token.encode(), text.encode(), hashlib.sha256).hexdigest()[:32]


def folder_id(path):
    """Как телефон называет папку: сам путь по сети не ходит."""
    return hashlib.sha256(os.path.normcase(path).encode("utf-8", "surrogatepass")).hexdigest()[:12]


def _key(name):
    """Имя без «(2)» и без разницы в регистре — чтобы узнать файл, который лёг под занятым именем."""
    stem, ext = os.path.splitext(clean_name(name))
    return re.sub(r" \(\d+\)$", "", stem).casefold() + ext.casefold()


def already(folder, files):
    """Номера файлов телефона [(имя, размер, время в мс)], которые в папке уже лежат: то же имя, размер и дата."""
    have = {}
    try:
        with os.scandir(folder) as it:
            for e in it:
                if e.is_file() and not PART.fullmatch(e.name):
                    st = e.stat()
                    have.setdefault((_key(e.name), st.st_size), []).append(st.st_mtime)
    except OSError:
        return []
    return [i for i, (name, size, ms) in enumerate(files)
            if any(abs(t - ms / 1000) <= 2 for t in have.get((_key(name), size), ()))]


def place(part, folder, name):
    """Готовому файлу — его имя; занято — «имя (2)». Прежний файл не трогается никогда."""
    stem, ext = os.path.splitext(name)
    n = 1
    while True:
        path = os.path.join(folder, name if n == 1 else f"{stem} ({n}){ext}")
        try:
            os.rename(part, path)            # в Windows занятое имя — ошибка, а не замена
            return path
        except FileExistsError:
            n += 1


def clean_parts(folder):
    """Недопринятое от прошлого запуска (если программа упала). Только файлы с нашим временным именем."""
    try:
        names = [n for n in os.listdir(folder) if PART.fullmatch(n)]
    except OSError:
        return
    for n in names:
        try:
            os.remove(os.path.join(folder, n))
        except OSError:
            pass


def gateways():
    """Адреса роутеров из таблицы маршрутов Windows: [(номер сетевой карты, адрес)]."""
    size = ctypes.c_ulong(0)
    api = ctypes.windll.iphlpapi.GetIpForwardTable
    api(None, ctypes.byref(size), False)
    buf = ctypes.create_string_buffer(size.value)
    if not size.value or api(buf, ctypes.byref(size), False):
        return []
    out = []
    for i in range(struct.unpack_from("<I", buf, 0)[0]):
        row = struct.unpack_from("<14I", buf, 4 + 56 * i)       # MIB_IPFORWARDROW: куда, маска, …, роутер, карта
        if row[0] == 0 and row[1] == 0:
            out.append((row[4], ".".join(str(b) for b in struct.pack("<I", row[3]))))
    return out


class _Server(socketserver.ThreadingMixIn, socketserver.TCPServer):
    daemon_threads = True
    allow_reuse_address = False          # в Windows иначе на занятый порт сели бы двое
    request_queue_size = 32

    def handle_error(self, request, client_address):
        log.debug("С телефона: соединение оборвалось", exc_info=True)


class Receiver:
    """Приём: start(адрес) / stop(); что пришло — on_file(путь, размер), на сколько — state()."""

    def __init__(self, folder, page, apk=None, lang="ru"):
        self.folder = folder             # менять можно на ходу: следующий файл — уже туда
        self.page, self.apk, self.lang = page, apk, lang
        self.token = ""
        self.on_file = lambda path, size: None
        self.on_phone = lambda: None     # телефон открыл страницу или приложение
        self.folders = lambda: [self.folder]     # из чего телефон может выбрать
        self.on_folder = lambda path: None       # телефон выбрал другую папку
        self.apk_version = 0             # что лежит в apk — приложение предложит обновиться
        self.ip, self.port = "", 0
        self._server = None
        self._lock = threading.Lock()
        self._socks = set()
        self._forget()

    def _forget(self):
        self._seen, self._total, self._done, self._bytes = set(), 0, 0, 0
        self._now = {}                   # принимаются прямо сейчас: ключ → сколько байт пришло
        self._last = 0.0

    @property
    def on(self):
        return self._server is not None

    @property
    def url(self):
        return f"http://{self.ip}:{self.port}/{self.token}" if self.on else ""

    def start(self, ip, port=PORT):
        self.stop()
        for p in range(port, port + PORT_TRIES) if port else (0,):
            try:
                server = _Server((ip, p), _handler(self))
                break
            except OSError as e:
                err = e
        else:
            raise err
        self.ip, self.port, self._server = ip, server.server_address[1], server
        threading.Thread(target=server.serve_forever, args=(0.1,), daemon=True).start()
        self._finder = threading.Thread(target=self._answer, args=(server,), daemon=True)
        self._finder.start()
        clean_parts(self.folder)
        log.info("С телефона: приём включён, порт %d", self.port)

    def stop(self):
        server, self._server = self._server, None
        if server is None:
            return
        server.shutdown()
        server.server_close()
        self._finder.join(2)             # порт поиска свободен — иначе после «выкл → вкл» телефон нас не найдёт
        with self._lock:
            socks = list(self._socks)
        for s in socks:                  # начатые файлы обрываем: их временные копии уберёт обработчик
            try:
                s.shutdown(2)
            except OSError:
                pass
        end = time.monotonic() + 3
        while time.monotonic() < end:
            with self._lock:
                if not self._now:
                    break
            time.sleep(0.02)
        with self._lock:
            self._forget()
        log.info("С телефона: приём выключен")

    def _answer(self, server):
        """Телефон ищет компьютер по сети: ответить, если код у него наш."""
        ip, port, token = self.ip, self.port, self.token
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            try:
                s.bind((ip, port))
            except OSError as e:
                log.warning("С телефона: поиск по сети не включился: %s", e)
                return
            s.settimeout(0.3)
            while self._server is server:
                try:
                    data, who = s.recvfrom(512)
                    m = re.fullmatch(rb"duplio\?1 ([0-9a-f]{16}) ([0-9a-f]{32})", data)
                    if m and hmac.compare_digest(m[2].decode(), seal(token, "find " + m[1].decode())):
                        here = f"{m[1].decode()} {ip} {port}"
                        s.sendto(f"duplio!1 {here} {seal(token, 'here ' + here)}".encode(), who)
                except OSError:              # тишина (timeout) или Windows сообщила о чужой закрытой двери
                    pass

    # ---------- ход

    def state(self):
        """(сколько принято, сколько всего, байт принято, идёт ли приём)."""
        with self._lock:
            return self._done, max(self._total, self._done), self._bytes + sum(self._now.values()), bool(self._seen)

    def take_finished(self):
        """Пачка закончилась — (сколько, байт, сколько ждали), и счёт с нуля; ещё идёт или не начиналась — None."""
        with self._lock:
            if not self._seen or self._now:
                return None
            if self._done < self._total and time.monotonic() - self._last < QUIET:
                return None
            got = self._done, self._bytes, max(self._total, self._done)
            self._forget()
            return got

    def _begin(self, key, batch, total):
        with self._lock:
            if batch not in self._seen:          # вторая пачка поверх первой — считаем вместе
                self._seen.add(batch)
                self._total = (self._total if self._now else self._done) + total    # прошлую бросили — не ждём
            self._now[key] = 0

    def _step(self, key, n):
        with self._lock:
            self._now[key] += n

    def _end(self, key, size=None):
        with self._lock:
            self._now.pop(key, None)
            self._last = time.monotonic()
            if size is not None:
                self._done += 1
                self._bytes += size


def _handler(rc):
    class Handler(http.server.BaseHTTPRequestHandler):
        timeout = 60
        rbufsize = 0                      # тело читаем прямо из соединения — см. _more
        server_version, sys_version = "Duplio", ""

        def setup(self):
            super().setup()
            with rc._lock:
                rc._socks.add(self.connection)

        def finish(self):
            with rc._lock:
                rc._socks.discard(self.connection)
            super().finish()

        def log_message(self, *a):
            pass

        def _is(self, tail=""):
            return hmac.compare_digest(self.path.encode("latin-1", "replace"), f"/{rc.token}{tail}".encode())

        def _reply(self, code, body=b"", kind="text/plain; charset=utf-8"):
            self.send_response(code)
            for k, v in (("Content-Type", kind), ("Content-Length", str(len(body))), ("Cache-Control", "no-store"),
                         ("Referrer-Policy", "no-referrer"), ("X-Content-Type-Options", "nosniff"),
                         ("Connection", "close")):
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)
            self.close_connection = True

        def _more(self, n):
            """Следующий кусок файла. Ждём понемногу: в Windows shutdown() не будит чтение, если телефон молчит."""
            end = time.monotonic() + self.timeout
            while rc.on and time.monotonic() < end:
                if select.select([self.connection], [], [], 0.2)[0]:
                    data = self.connection.recv(n)
                    if data:
                        return data
                    break
            raise ConnectionError("телефон пропал или приём выключили")

        def do_GET(self):
            has_apk = bool(rc.apk) and os.path.exists(rc.apk)
            if self._is("/info"):
                rc.on_phone()
                info = {"dest": os.path.basename(rc.folder) or rc.folder, "id": folder_id(rc.folder),
                        "folders": [{"id": folder_id(p), "name": os.path.basename(p) or p} for p in rc.folders()],
                        "app": rc.apk_version if has_apk else 0}
                self._reply(200, json.dumps(info).encode(), "application/json")
            elif self._is("/Duplio.apk") and has_apk:
                with open(rc.apk, "rb") as f:
                    self._reply(200, f.read(), APK_TYPE)
            elif self._is():
                rc.on_phone()
                with open(rc.page, encoding="utf-8") as f:
                    page = f.read().replace("{{lang}}", rc.lang).replace("{{apk}}", "1" if has_apk else "")
                self._reply(200, page.encode(), "text/html; charset=utf-8")
            else:
                self._reply(404)

        def do_POST(self):
            """/have — что из списка телефона уже в папке; /dest — складывать в другую папку из известных."""
            if not (self._is("/have") or self._is("/dest")):
                self._reply(404)
                return
            size = self.headers.get("Content-Length", "")
            if not re.fullmatch(r"\d{1,8}", size) or int(size) > BODY_MAX:
                self._reply(413)
                return
            left, parts = int(size), []
            try:
                while left:
                    parts.append(self._more(min(left, CHUNK)))
                    left -= len(parts[-1])
                data = json.loads(b"".join(parts))
                if self._is("/have"):
                    files = [(str(n), int(s), int(t)) for n, s, t in data["files"]]
                    self._reply(200, json.dumps({"have": already(rc.folder, files)}).encode(), "application/json")
                    return
                path = next((p for p in rc.folders() if folder_id(p) == data["id"]), None)
            except ConnectionError:
                return
            except (ValueError, KeyError, TypeError):
                self._reply(400)
                return
            if path is None:
                self._reply(404)
                return
            rc.folder = path                          # сразу: следующий файл может прийти раньше, чем проснётся окно
            rc.on_folder(path)
            self._reply(200, b"ok")

        def do_PUT(self):
            if not self._is():
                self._reply(404)
                return
            size = self.headers.get("Content-Length", "")
            if not re.fullmatch(r"\d{1,15}", size):
                self._reply(411)
                return
            size, folder = int(size), rc.folder
            total = self.headers.get("X-Total", "")
            total = int(total) if re.fullmatch(r"\d{1,6}", total) else 1
            name = clean_name(unquote(self.headers.get("X-Name", "")))
            key = object()
            part = os.path.join(folder, f".duplio-{secrets.token_hex(8)}.part")
            rc._begin(key, self.headers.get("X-Batch", "")[:40], total)
            got = None
            try:
                os.makedirs(folder, exist_ok=True)
                if size > shutil.disk_usage(folder).free - FREE_LEFT:
                    log.info("С телефона: на диске мало места")
                    self._reply(507, "на диске мало места".encode())
                    return
                left = size
                with open(part, "xb") as f:
                    while left:
                        data = self._more(min(left, CHUNK))
                        f.write(data)
                        left -= len(data)
                        rc._step(key, len(data))
                try:
                    ms = int(self.headers.get("X-Mtime", ""))
                    os.utime(part, (ms / 1000, ms / 1000))
                except (ValueError, OSError, OverflowError):
                    pass                                   # без даты файл всё равно целый
                path = place(part, folder, name)
                rc.on_file(path, size)               # раньше _end: пачка не закончится без этого файла
                got = size
            except OSError as e:
                log.info("С телефона: файл не принят (%s)", type(e).__name__)
                try:
                    os.remove(part)
                except OSError:
                    pass
                if not isinstance(e, (ConnectionError, TimeoutError)):
                    self._reply(500, "не записалось".encode())
                return
            finally:
                rc._end(key, got)
            self._reply(200, b"ok")

    return Handler
