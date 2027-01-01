"""Приём файлов с телефона по домашней сети — без окна.

На одном порту два разговора. Приложение ходит по TLS (securecore.py): путь /app…, в заголовке X-Duplio — номер
телефона и его ключ. Ключ телефон получает один раз, по одноразовому ключу из QR-кода (/pair), и связан, пока его не
отключат здесь или в нём самом. Без шифрования отдаётся только страница phone/page.html с установкой приложения, а если
человек разрешил (browser) — принимаются и файлы с этой страницы: браузер свой сертификат компьютера не примет.

Файлы идут по одному: PUT с именем, датой и размером в заголовках. Слушаем только адрес домашней сети, а не все сразу
(на VPN приёма нет). Файл пишется под временным именем и получает своё, только когда пришёл целиком; занятое имя не
затирается — «(2)».

Адрес компьютера сменился — телефон ищет его сам: рассылает по сети «duplio?3 …» (UDP, тот же порт), отвечает только
тот, кто выдал этому телефону ключ. Сам ключ по сети при этом не ходит: и вопрос, и ответ подписаны им (HMAC), а адрес —
внутри подписи, поэтому чужое устройство не может увести телефон к себе.

Что ещё спрашивает приложение: /have — что из списка похоже на уже лежащее (имя, размер, дата — быстро); /same — что
лежит точно такое же (SHA-256 всего файла): только после этого ответа телефон предлагает убрать снимки у себя;
/out — файлы, которые человек на компьютере выбрал для телефона; /live — постоянная связь (livecore.py).
"""

import collections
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
import ssl
import struct
import sys
import threading
import time
from urllib.parse import unquote

import livecore
import securecore
from logs import log

PORT = 8765                      # постоянный: телефон запоминает адрес вместе с портом
PORT_TRIES = 10
PART = re.compile(r"\.duplio-[0-9a-f]{16}\.part")
TOKEN = re.compile(r"[A-Za-z0-9_-]{7}")           # код страницы: с ключом подключения помещается в QR-код
PHONE = re.compile(r"[0-9a-f]{16}")               # номер телефона
HELLO = 10                       # столько секунд ждём первых слов от того, кто подключился
FREE_LEFT = 2 ** 30              # столько на диске не занимаем
QUIET = 20                       # телефон пропал: столько секунд без файлов — приём пачки закончен
CHUNK = 1 << 20
BODY_MAX = 16 << 20            # список файлов от телефона: 40 000 имён — около 3 МБ; пачка картинок — до 1 МБ
APK_TYPE = "application/vnd.android.package-archive"
CLOUD = 0x1000 | 0x40000 | 0x400000      # файл только в облаке (OneDrive): чтение начало бы его скачивать
CALLS = (0, 2, 10, 60)           # включились — зовём телефоны, которые держат связь: на этих секундах, потом раз в CALL_EVERY
CALL_EVERY = 300
SELF_CHECK = 30                  # раз в столько секунд проверяем, слышит ли нас сеть
NUDGE = 5                        # телефон виден, а связи нет: зовём не чаще раза в столько секунд
SLEPT = 30                       # поток ответов молчал столько секунд — компьютер спал: зовём, как при включении
KEY_LIFE = 15 * 60               # столько секунд годен ключ из QR-кода; дальше на экране новый
ASK_LIFE = 120                   # столько ждём, пока человек сверит код на обоих экранах
ASK_SILENT = 12                  # телефон перестал спрашивать — ушёл
GUESTS, GUESTS_IP = 64, 16       # незнакомых соединений одновременно: всего и с одного адреса
GUEST_LIFE = 15                  # столько секунд незнакомый может молчать или тянуть
AWAKE_EVERY = 20                 # так часто напоминаем Windows, что компьютер занят


KINDS = {                        # «Раскладывать по папкам»: ключ → (названия папок, расширения)
    "photo": (("Фото", "Photos"), "jpg jpeg jpe png gif webp heic heif avif bmp tif tiff dng raw arw cr2 cr3 nef orf rw2 "
              "raf svg jxl"),
    "video": (("Видео", "Videos"), "mp4 mov m4v 3gp 3g2 mkv webm avi wmv mts m2ts mpg mpeg ts flv"),
    "music": (("Музыка", "Music"), "mp3 m4a aac flac wav ogg oga opus wma amr mid midi aiff m4b"),
    "docs": (("Документы", "Documents"), "pdf doc docx docm odt rtf txt md xls xlsx xlsm ods csv ppt pptx odp epub fb2 "
             "djvu mobi html htm xml json vcf ics pages numbers key"),
    "archive": (("Архивы", "Archives"), "zip rar 7z tar gz tgz bz2 xz zst iso"),
    "app": (("Приложения", "Apps"), "apk apks xapk aab exe msi"),
    "other": (("Другое", "Other"), ""),
}
KIND_OF = {ext: kind for kind, (_names, exts) in KINDS.items() for ext in exts.split()}
KIND_FOLDERS = [n for names, _exts in KINDS.values() for n in names]


def new_token():
    """Код страницы установки."""
    return secrets.token_urlsafe(6)[:7]


def new_key():
    """Одноразовый ключ подключения: 96 бит."""
    return secrets.token_urlsafe(12)


def commit(r):
    """Обещание: число r уже выбрано. Само r телефон узнает позже — подогнать код под чужой после этого нельзя."""
    return securecore.seal("commit", r)


def pair_code(r, phone, nonce, cert):
    """Шесть цифр, одинаковых на обоих экранах, только если между ними никого: сертификат видели один и тот же."""
    n = int(securecore.seal(r, f"code {phone} {nonce} {cert}")[:12], 16) % 1_000_000
    return f"{n // 1000:03} {n % 1000:03}"


def kind_folder(name, lang="ru"):
    """Папка для файла по его расширению."""
    names = KINDS[KIND_OF.get(os.path.splitext(name)[1][1:].lower(), "other")][0]
    return names[lang == "en"]


def clean_name(name):
    """Имя с телефона → имя, которое Windows примет, и точно в нашей папке."""
    name = re.sub("[\u200e\u200f\u202a-\u202e\u2066-\u2069]", "", name)       # знаки «пиши наоборот»: «фотоgpj.exe» выглядело бы как jpg
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", re.split(r"[/\\]", name)[-1]).rstrip(". ") or "файл"
    stem, ext = os.path.splitext(name)
    if re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)", stem.split(".")[0].strip()):
        stem = "_" + stem
    return stem[:150] + ext[:20]


def folder_id(path):
    """Как телефон называет папку: сам путь по сети не ходит."""
    return hashlib.sha256(os.path.normcase(path).encode("utf-8", "surrogatepass")).hexdigest()[:12]


def pc_id():
    """Узнать тот же компьютер после смены кода: по нему телефон ведёт список отправленного."""
    return hashlib.sha256(f"duplio {socket.gethostname()} {os.path.expanduser('~')}".encode(
        "utf-8", "surrogatepass")).hexdigest()[:12]


def stay_awake():
    """Отложить сон Windows по бездействию. Только отсчёт заново — снимать ничего не нужно."""
    ctypes.windll.kernel32.SetThreadExecutionState(1)            # ES_SYSTEM_REQUIRED


def _key(name):
    """Имя без «(2)» и без разницы в регистре — чтобы узнать файл, который лёг под занятым именем."""
    stem, ext = os.path.splitext(clean_name(name))
    return re.sub(r" \(\d+\)$", "", stem).casefold() + ext.casefold()


def _entries(folders):
    """Файлы папок и папок по видам внутри них («Фото», «Видео»…): (путь, имя, stat). Остальные вложенные и
    недопринятое — мимо. По видам смотрим всегда: раскладку могли включать раньше или на другом языке."""
    for folder in (os.path.join(f, sub) if sub else f for f in folders for sub in ("", *KIND_FOLDERS)):
        try:
            with os.scandir(folder) as it:
                for e in it:
                    if e.is_file() and not PART.fullmatch(e.name):
                        yield e.path, e.name, e.stat()
        except OSError:
            continue


def already(folders, files):
    """Номера файлов телефона [(имя, размер, время в мс)], которые в папках уже лежат: то же имя, размер и дата."""
    have = {}
    for _path, name, st in _entries(folders):
        have.setdefault((_key(name), st.st_size), []).append(st.st_mtime)
    return [i for i, (name, size, ms) in enumerate(files)
            if any(abs(t - ms / 1000) <= 2 for t in have.get((_key(name), size), ()))]


def same(folders, files, step=lambda: None):
    """Номера файлов телефона [(размер, SHA-256)], которые в папках лежат точно такими же.

    Каждый подходящий по размеру файл читается целиком и заново: по этому ответу с телефона убирают снимки.
    """
    want = {size for size, _ in files}
    have = set()
    for path, _name, st in _entries(folders):
        if st.st_size not in want or st.st_file_attributes & CLOUD:
            continue
        h, n = hashlib.sha256(), 0
        try:
            with open(path, "rb") as f:
                while data := f.read(CHUNK):
                    h.update(data)
                    n += len(data)
                    step()
        except OSError:
            continue
        if n == st.st_size:
            have.add((n, h.hexdigest()))
    return [i for i, f in enumerate(files) if f in have]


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

    def __init__(self, *a):
        self.guests, self.door = {}, threading.Lock()    # соединение → [адрес, чем закрыть, когда пришёл]: кто ещё не показал ключ или код
        super().__init__(*a)

    def process_request(self, request, client_address):
        """Незнакомых — не больше предела: переполнилось — закрываем самого давнего у того, у кого их больше всех. Свой телефон пройдёт и в толпе."""
        ip, out = client_address[0], None
        with self.door:
            count = collections.Counter(g[0] for g in self.guests.values())
            if count[ip] >= GUESTS_IP or len(self.guests) >= GUESTS:
                loud = ip if count[ip] >= GUESTS_IP else count.most_common(1)[0][0]
                out = self.guests.pop(min((r for r, g in self.guests.items() if g[0] == loud), key=lambda r: self.guests[r][2]))
            self.guests[request] = [ip, request, time.monotonic()]
        self._close([out] if out else [])
        super().process_request(request, client_address)

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.known(request)

    def known(self, request):
        """Показал ключ телефона или код страницы — дальше сколько нужно; или уже ушёл."""
        with self.door:
            self.guests.pop(request, None)

    def now_as(self, request, sock):
        """Соединение обернулось в TLS: закрывать теперь его."""
        with self.door:
            if request in self.guests:
                self.guests[request][1] = sock

    def service_actions(self):
        """Раз в 0,3 с: засидевшихся — за дверь."""
        with self.door:
            old = [r for r, g in self.guests.items() if time.monotonic() - g[2] > GUEST_LIFE]
            old = [self.guests.pop(r) for r in old]
        self._close(old)

    @staticmethod
    def _close(guests):
        for g in guests:
            try:
                socket.socket.shutdown(g[1], socket.SHUT_RDWR)
            except OSError:
                pass

    def handle_error(self, request, client_address):
        """Обрыв связи — дело обычное; всё остальное — наша ошибка, и в журнале она должна быть."""
        e = sys.exc_info()[1]
        if not isinstance(e, OSError):                   # сюда входят и TLS, и таймауты
            log.error("С телефона: ошибка при ответе телефону", exc_info=True)


class Receiver:
    """Приём: start(адрес) / stop(); что пришло — on_file(путь, размер), на сколько — state()."""

    def __init__(self, folder, page, apk=None, lang="ru", secret=None):
        self.folder = folder             # менять можно на ходу: следующий файл — уже туда
        self.page, self.apk, self.lang = page, apk, lang
        self.token = ""                  # код страницы в адресе
        self.key = ""                    # одноразовый ключ подключения; телефон попросился — уже новый
        self._r, self._key_at = "", 0.0  # тайна для кода сверки, своя у каждого ключа; когда ключ сделан
        self._ask = None                 # телефон, который ждёт ответа человека: {"id", "name", "code", …}
        self.on_ask = lambda: None       # попросился телефон — показать вопрос (asking)
        self.secret = secret             # файл с ключом и сертификатом; None — только страница
        self.cert = ""
        self.phones = []                 # подключённые: [{"id", "name", "secret", "added"}]
        self.on_pair = lambda: None      # телефон подключился или отключился сам — запомнить phones
        self.browser = False             # принимать и со страницы в браузере, без шифрования
        self.sort = False                # раскладывать по папкам: «Фото», «Видео»…
        self._tls = None
        self.on_file = lambda path, size: None
        self.on_phone = lambda: None     # телефон открыл страницу или приложение
        self.folders = lambda: [self.folder]     # из чего телефон может выбрать
        self._wanted = {}                # (имя, размер) → [(время, папка)]: куда человек просил сохранить именно эти файлы
        self.last_folder = folder        # куда лёг последний файл: её открывает уведомление
        self.on_folder = lambda path: None       # телефон выбрал другую папку
        self.on_clash = lambda old, new: None    # имя было занято: (прежний файл, как лёг новый)
        self.on_taken = lambda path: None        # телефон забрал файл, который ему отправили
        self._out = {}                   # что ждёт телефон: номер → (путь, размер, время в мс, какой телефон)
        self._awake = 0.0
        self._cut = set()                # пачки, которые отменили на компьютере
        self.apk_version = 0             # что лежит в apk — приложение предложит обновиться
        self.ip, self.port = "", 0
        self._server = None
        self._lock = threading.Lock()
        self._socks = set()
        self._noted = set()              # что уже записано в журнал: (адрес, что было)
        self.live = livecore.Live()      # телефоны, которые держат связь постоянно
        self.live.on_port = self._waits
        self._nudged = -NUDGE
        self.deaf = False                # приём включён, но не отвечает — включить заново
        self.on_gallery = lambda phone, data: None              # список снимков телефона или перемены в нём
        self.on_thumbs = lambda phone, side, got: None         # картинки: номер → JPEG
        self.loans = None                # gallerycore.Loans: файлы «посмотреть» — открыть или вставить
        self.cloud = None                # explorercore.Cloud: папка в Проводнике; её файлы просят номером «x-…»
        self.films = None                # streamcore.Films: видео, которое смотрят, не дожидаясь всего файла
        self.on_log = lambda phone, text: None                 # журнал приложения с телефона
        self._forget()

    def _forget(self):
        self._seen, self._total, self._done, self._bytes = set(), 0, 0, 0
        self._now = {}                   # принимаются прямо сейчас: ключ → сколько байт пришло
        self._last = 0.0
        self._plan, self._all_told = 0, False    # сколько байт обещали; обещали ли про каждую пачку

    @property
    def on(self):
        return self._server is not None

    @property
    def url(self):
        """Адрес для QR-кода. Ключ — после «#»: эту часть браузер по сети не отправляет."""
        return f"http://{self.ip}:{self.port}/{self.token}#{self.key}" if self.on else ""

    def start(self, ip, port=PORT):
        self.stop()
        if self.secret and self._tls is None:
            self._tls, self.cert = securecore.identity(self.secret)
        if not self.key or self.key_old():
            self.new_key()
        for p in range(port, port + PORT_TRIES) if port else (0,):
            try:
                server = _Server((ip, p), _handler(self))
                break
            except OSError as e:
                err = e
        else:
            raise err
        self.deaf = False
        self.ip, self.port, self._server = ip, server.server_address[1], server
        self._noted.clear()
        threading.Thread(target=server.serve_forever, args=(0.3,), daemon=True).start()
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
                socket.socket.shutdown(s, 2)     # мимо SSLSocket: его читает другой поток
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
        """Телефон ищет компьютер по сети: ответить, если он подключён к нам."""
        ip, port = self.ip, self.port
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            try:
                s.bind((ip, port))
            except OSError as e:
                log.warning("С телефона: поиск по сети не включился: %s", e)
                return
            s.settimeout(0.5)
            calls, began = iter(CALLS), time.monotonic()
            due, wide, seen, lost = next(calls), False, began, self._lost()
            check = began + SELF_CHECK
            while self._server is server:
                now = time.monotonic()
                if now >= check:
                    check, self.deaf = now + SELF_CHECK, not self._hears(ip, port)
                if now - seen > SLEPT or self._lost() != lost:       # спали или связь только что пропала, а мы включены
                    lost = self._lost()
                    calls, began, wide = iter(CALLS), now, False
                    due = next(calls)
                seen = now
                if now - began >= due:
                    self._call(s, wide)
                    due, wide = next(calls, due + CALL_EVERY), True
                try:
                    data, who = s.recvfrom(512)
                    if m := re.fullmatch(rb"duplio\?0 ([0-9a-f]{16})", data):     # «есть тут кто?» — только «есть»: ни имени, ни кода
                        s.sendto(f"duplio!0 {m[1].decode()}".encode(), who)
                        continue
                    key, nonce = self._who_seeks(data.decode("latin-1"))
                    if key:
                        here = f"{nonce} {ip} {port}"
                        s.sendto(f"duplio!2 {here} {securecore.seal(key, 'here ' + here)}".encode(), who)
                        self._note(who[0], "ищет по сети, наш")
                    else:
                        self._note(who[0], "ищет по сети, не подключён")
                except OSError:              # тишина (timeout) или Windows сообщила о чужой закрытой двери
                    pass

    def _who_seeks(self, text):
        """Чей это вопрос «где ты?»: (ключ телефона, случайное число) или ("", ""). «?3» номера телефона не называет — по нему в чужой сети
        узнавали бы, что это тот же телефон; подходит ключ, которым вопрос подписан. «?2», с номером, — приложение до 0.8.25."""
        if m := re.fullmatch(r"duplio\?3 ([0-9a-f]{16}) ([0-9a-f]{64})", text):
            return next((p["secret"] for p in list(self.phones) if securecore.sealed(p["secret"], "find " + m[1], m[2])), ""), m[1]
        m = re.fullmatch(r"duplio\?2 ([0-9a-f]{16}) ([0-9a-f]{16}) ([0-9a-f]{64})", text)
        key = m and self._secret_of(m[1])
        return (key, m[2]) if key and securecore.sealed(key, "find " + m[2], m[3]) else ("", "")

    def _waits(self, phone, port):
        """Телефон ждёт зова на этом порту (0 — уже нет). Помним и после перезагрузки: вместе со связкой."""
        ip = next((s.getpeername()[0] for s in [self.live.link(phone)] if s), "")
        at = [ip, port] if port and ip else None
        mine = next((p for p in self.phones if p["id"] == phone), None)
        if mine is not None and mine.get("at") != at:
            mine.pop("at", None)
            if at:
                mine["at"] = at
            self.on_pair()

    @staticmethod
    def _hears(ip, port):
        """Отвечает ли наш же приём. Сеть моргнула быстрее, чем окно успело заметить, — он мог остаться на мёртвом адресе."""
        for _ in range(2):
            try:
                socket.create_connection((ip, port), 2).close()
                return True
            except OSError:
                pass
        return False

    def _lost(self):
        """Когда последний раз пропадала связь хоть с одним телефоном."""
        return max([(self.live.about(p["id"]) or {}).get("lost") or 0 for p in list(self.phones)], default=0)

    def _nudge(self, phone):
        """Приложение на телефоне открыто и нас видит, а постоянной связи нет — позвать сразу: прежнюю он мог считать живой."""
        mine, now = next((p for p in list(self.phones) if p["id"] == phone), None), time.monotonic()
        if mine is None or not isinstance(mine.get("at"), list) or now - self._nudged < NUDGE or (self.live.about(phone) or {}).get("on"):
            return
        self._nudged = now
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.bind((self.ip, 0))
                self._call(s, only=phone)
        except OSError:
            pass

    def _call(self, sock, wide=False, only=""):
        """Мы включились (или связь пропала) — позвать телефоны, которые её держали: сами они нас не ищут, берегут батарею.
        wide — по прежнему адресу не ответил: роутер мог выдать новый, зовём по всей домашней сети. Не общим криком:
        его телефон с погашенным экраном не слышит. Чужой зов не поймёт — он подписан ключом телефона."""
        for p in list(self.phones):
            if only and p["id"] != only or not isinstance(p.get("at"), list) or (self.live.about(p["id"]) or {}).get("on"):
                continue
            here = f"{secrets.token_hex(8)} {self.ip} {self.port}"
            try:
                last, port = p["at"]
                text = f"duplio!3 {here} {securecore.seal(p['secret'], 'call ' + here)}".encode()
            except (TypeError, ValueError):
                continue
            net = self.ip.rpartition(".")[0]
            others = [f"{net}.{i}" for i in range(1, 255)] if wide else []
            for ip in [last] + [x for x in others if x not in (last, self.ip)]:
                try:
                    sock.sendto(text, (ip, port))
                except (OSError, TypeError, ValueError, OverflowError):
                    pass

    def _note(self, ip, what):
        """В журнал — кто стучался и чем кончилось; одно и то же с одного адреса — раз за включение."""
        with self._lock:
            if (ip, what) in self._noted or len(self._noted) > 200:
                return
            self._noted.add((ip, what))
        log.info("С телефона: %s — %s", ip, what)

    # ---------- подключённые телефоны

    def _secret_of(self, phone):
        return next((p["secret"] for p in self.phones if p["id"] == phone), "")

    def knows(self, head):
        """Заголовок X-Duplio «номер.ключ» — от подключённого телефона? Его номер или ""."""
        phone, _, key = (head or "").partition(".")
        mine = self._secret_of(phone)
        return phone if mine and hmac.compare_digest(mine.encode(), key.encode("latin-1", "replace")) else ""

    def new_key(self):
        self.key, self._r, self._key_at = new_key(), secrets.token_hex(16), time.monotonic()

    def key_old(self):
        return time.monotonic() - self._key_at > KEY_LIFE

    def asking(self):
        """(имя, код) телефона, который ждёт ответа на компьютере, или None: уже ответили, он ушёл или вышло время."""
        with self._lock:
            a, now = self._ask, time.monotonic()
            return (a["name"], a["code"]) if a and a["yes"] is None and now - a["at"] < ASK_LIFE and now - a["seen"] < ASK_SILENT else None

    def answer(self, yes):
        """Человек на компьютере сверил код и ответил."""
        with self._lock:
            if self._ask and self._ask["yes"] is None:
                self._ask["yes"] = bool(yes)

    def _wait(self, ask, phone, nonce):
        """Телефон спрашивает, что ответили: wait — ещё думают, no — отказ, yes — вот ключ. ok — на телефоне код тоже подтвердили:
        без этого не подключаем. Ответ мог потеряться — на тот же вопрос ответим ещё раз."""
        with self._lock:
            a, now = self._ask, time.monotonic()
            if not a or a["id"] != phone or a["nonce"] != nonce or now - a["at"] > ASK_LIFE or \
                    not securecore.sealed(a["key"], f"wait {phone} {nonce} {int(ask.get('ok') is True)} {self.cert}", ask["m"]):
                return None
            a["seen"] = now
            if ask.get("stop") is True or a["yes"] is False:
                self._ask = None
                return {"state": "no"}
            if not a["yes"] or ask.get("ok") is not True:
                return {"state": "wait"}
            first, mine = not a["secret"], a["secret"] or secrets.token_hex(32)
            if first:                                    # тот же телефон — на место прежнего
                a["secret"] = mine
                self.phones = [p for p in self.phones if p["id"] != phone] + [
                    {"id": phone, "name": a["name"], "secret": mine, "added": int(time.time())}]
        if first:
            log.info("С телефона: подключён новый телефон, всего %d", len(self.phones))
            self.on_pair()
        return {"state": "yes", "name": socket.gethostname(), "pc": pc_id(), "secret": mine,
                "m": securecore.seal(a["key"], f"pc {phone} {nonce} {mine} {self.cert}")}

    def pair(self, ask):
        """Телефон с ключом из QR-кода. Сначала спрашивает имя (join нет), потом просится (join): ключ при этом сгорает, а на обоих
        экранах появляется код. Подключаем, только когда его подтвердили и там и тут (_wait). Не сошлось — None."""
        phone, nonce, name = str(ask["id"]), str(ask["n"]), str(ask.get("name", ""))
        if not PHONE.fullmatch(phone) or not re.fullmatch(r"[0-9a-f]{32}", nonce):
            return None
        if ask.get("wait") is True:
            return self._wait(ask, phone, nonce)
        join, name = ask.get("join") is True, re.sub(r"[\x00-\x1f]", " ", name).strip()[:40] or "?"
        with self._lock:
            key, r = self.key, self._r
            if self.key_old() or not securecore.sealed(key, f"phone {phone} {nonce} {int(join)} {self.cert}", ask["m"]):
                return None
            if join:
                if ask.get("v") != 2:                    # приложение до 0.8.22 код не показывает — не подключаем вслепую
                    return {"old": True}
                self.new_key()
                now = time.monotonic()
                self._ask = {"id": phone, "name": re.sub(r"[\ud800-\udfff]", "?", name), "nonce": nonce, "key": key, "at": now, "seen": now,
                             "yes": None, "secret": "", "code": pair_code(r, phone, nonce, self.cert)}
        if join:
            self.on_ask()
            return {"r": r}
        return {"name": socket.gethostname(), "pc": pc_id(), "secret": "", "c": commit(r),
                "m": securecore.seal(key, f"pc {phone} {nonce}  {self.cert}")}

    def unpair(self, phone=None):
        """Отключить телефон, без номера — все."""
        with self._lock:
            self.phones = [p for p in self.phones if phone and p["id"] != phone]
        self.clear_out(phone or None)                    # ждал его одного — больше некому
        self.on_pair()

    def place_for(self, folder, name):
        """Куда лечь готовому файлу: сама папка или «Фото», «Видео»… внутри неё."""
        if not self.sort:
            return folder
        inner = os.path.join(folder, kind_folder(name, self.lang))
        try:
            os.makedirs(inner, exist_ok=True)
            return inner
        except OSError:                                  # имя занято файлом — кладём в саму папку
            return folder

    # ---------- папка и файлы для телефона

    def where(self, wanted):
        """Папка, которую выбрал этот телефон; не выбирал или её больше нет в списке — общая."""
        return next((p for p in self.folders() if folder_id(p) == wanted), self.folder) if wanted else self.folder

    def want(self, files, folder):
        """Эти файлы телефона [(имя, размер, время в мс)] — в свою папку: её выбрали в окне, она важнее выбора телефона."""
        with self._lock:
            for name, size, ms in files:
                self._wanted.setdefault((_key(clean_name(name)), size), []).append((ms, folder))

    def _wish(self, name, size, ms, done=False):
        """Папка, выбранная для этого файла, или None. done — лёг: просьба выполнена."""
        with self._lock:
            rows = self._wanted.get((_key(name), size), [])
            got = next((r for r in reversed(rows) if abs(r[0] - ms) <= 2000), None)
            if got and done:
                rows.remove(got)
            return got[1] if got else None

    def send_out(self, paths, phone):
        """Положить файлы для телефона. Телефон заберёт сам: постучаться к нему отсюда нельзя."""
        with self._lock:
            waiting = {os.path.normcase(p) for p, _, _, who in self._out.values() if who == phone}
            for p in paths:
                try:
                    st = os.stat(p)
                except OSError:
                    continue
                if os.path.isfile(p) and os.path.normcase(p) not in waiting:
                    waiting.add(os.path.normcase(p))
                    self._out[secrets.token_hex(8)] = p, st.st_size, int(st.st_mtime * 1000), phone

    def out(self, phone):
        """Что ждёт этот телефон: [(номер, путь, размер, время)]. Чужого он не видит. Пропавшие с диска сами уходят из списка."""
        with self._lock:
            for k in [k for k, v in self._out.items() if not os.path.isfile(v[0])]:
                del self._out[k]
            return [(k, *v[:3]) for k, v in self._out.items() if v[3] == phone]

    def clear_out(self, phone=None):
        with self._lock:
            self._out = {k: v for k, v in self._out.items() if phone is not None and v[3] != phone}

    def _taken(self, key, phone):
        with self._lock:
            got = self._out.pop(key) if self._out.get(key, (None,) * 4)[3] == phone else None
        if got:
            self.on_taken(got[0])
        return got is not None

    def _busy(self):
        """Идёт работа для телефона: компьютер не должен заснуть посреди неё."""
        now = time.monotonic()
        if now - self._awake > AWAKE_EVERY:
            self._awake = now
            stay_awake()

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

    def enough(self):
        """Остальное отменили на компьютере: недосланного не ждём, пачка кончается принятым."""
        with self._lock:
            self._total = self._done
            self._cut = set(self._seen)
            self._wanted.clear()

    def plan(self):
        """Сколько байт всего ждём; телефон не сказал (приложение до 0.8.17, страница) — 0."""
        with self._lock:
            return self._plan if self._all_told else 0

    def _begin(self, key, batch, total, size=0):
        with self._lock:
            if batch in self._cut:               # файл, начатый телефоном в миг отмены: только он, остальных не будет
                total, size = 1, 0
            if batch not in self._seen:          # вторая пачка поверх первой — считаем вместе
                self._plan = (self._plan if self._now else self._bytes) + size
                self._all_told = bool(size) and (self._all_told or not self._seen)
                self._seen.add(batch)
                self._total = (self._total if self._now else self._done) + total    # прошлую бросили — не ждём
            self._now[key] = 0

    def _step(self, key, n):
        self._busy()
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
    import gallerycore                    # он сам берёт отсюда разбор папок — поэтому не наверху

    class Handler(http.server.BaseHTTPRequestHandler):
        timeout = 60
        rbufsize = 0                      # тело читаем прямо из соединения — см. _more
        server_version, sys_version = "Duplio", ""

        def setup(self):
            """TLS или обычный HTTP — видно по первому байту. Рукопожатие — здесь, в своём потоке."""
            self.app, self.phone, self.guest = False, "", self.request
            self.request.settimeout(HELLO)
            if rc._tls and self.request.recv(1, socket.MSG_PEEK) == b"\x16":
                self.request, self.app = rc._tls.wrap_socket(self.request, server_side=True), True
            self.server.now_as(self.guest, self.request)
            super().setup()
            with rc._lock:
                rc._socks.add(self.connection)

        def finish(self):
            with rc._lock:
                rc._socks.discard(self.connection)
            super().finish()
            if self.app:                       # сам server закроет только прежнюю обёртку соединения
                try:
                    socket.socket.shutdown(self.connection, socket.SHUT_WR)
                except OSError:
                    pass
                self.connection.close()

        def parse_request(self):
            """Заголовки пришли: свой — больше не под присмотром."""
            ok = super().parse_request()
            if ok and (rc.knows(self.headers.get("X-Duplio")) if self.app else bool(rc.token) and
                       hmac.compare_digest(self.path[1:len(rc.token) + 1].encode("latin-1", "replace"), rc.token.encode())):
                self.server.known(self.guest)
            return ok

        def log_message(self, *a):
            pass

        def _is(self, tail=""):
            """Просьба приложения (TLS и подключённый телефон) или, где можно, страницы в браузере."""
            if self.app:
                return self.path == "/app" + tail and bool(rc.knows(self.headers.get("X-Duplio")))
            return (tail == "/Duplio.apk" or tail in ("", "/info") and (rc.browser or not tail and self.command == "GET")) \
                and hmac.compare_digest(self.path.encode("latin-1", "replace"), f"/{rc.token}{tail}".encode())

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
            while self.app and rc.on and time.monotonic() < end:
                self.connection.settimeout(0.2)
                try:
                    data = self.connection.recv(n)
                except (TimeoutError, ssl.SSLWantReadError):
                    continue
                finally:
                    self.connection.settimeout(self.timeout)
                if data:
                    return data
                break
            while not self.app and rc.on and time.monotonic() < end:
                if select.select([self.connection], [], [], 0.2)[0]:
                    data = self.connection.recv(n)
                    if data:
                        return data
                    break
            raise ConnectionError("телефон пропал или приём выключили")

        def do_GET(self):
            has_apk = bool(rc.apk) and os.path.exists(rc.apk)
            who = rc.knows(self.headers.get("X-Duplio")) if self.app else ""      # странице в браузере файлы не раздаём: чья она, неизвестно
            if self._is("/info"):
                rc.on_phone()
                rc._note(self.client_address[0], "на связи")
                rc._nudge(who)
                info = {"dest": os.path.basename(rc.folder) or rc.folder, "id": folder_id(rc.folder),
                        "folders": [{"id": folder_id(p), "name": os.path.basename(p) or p} for p in rc.folders()],
                        "app": rc.apk_version if has_apk else 0,
                        "v": 6, "sort": rc.sort, "pc": pc_id(), "name": socket.gethostname(),
                        "out": [{"id": k, "name": os.path.basename(p), "size": size, "ms": ms}
                                for k, p, size, ms in rc.out(who)]}
                self._reply(200, json.dumps(info).encode(), "application/json")
            elif self.app and self._is("/live"):
                server, self.close_connection = rc._server, True
                rc._note(self.client_address[0], "держит связь")
                phone = rc.knows(self.headers.get("X-Duplio"))
                key = rc._secret_of(phone)               # отключили телефон или связали заново — и эта связь кончилась
                rc.live.serve(self.connection, phone, lambda: rc._server is server and rc._secret_of(phone) == key)
            elif self._is("/Duplio.apk") and has_apk:
                with open(rc.apk, "rb") as f:
                    self._reply(200, f.read(), APK_TYPE)
            elif item := next((o for o in rc.out(who) if self._is("/out/" + o[0])), None):
                self._give(item[1])
            elif not self.app and self._is():
                rc.on_phone()
                with open(rc.page, encoding="utf-8") as f:
                    page = f.read().replace("{{lang}}", rc.lang).replace("{{apk}}", "1" if has_apk else "")\
                        .replace("{{web}}", "1" if rc.browser else "")
                self._reply(200, page.encode(), "text/html; charset=utf-8")
            else:
                if self.path != "/favicon.ico":            # значок браузер просит сам
                    rc._note(self.client_address[0], "телефон не подключён" if self.app else "код страницы чужой")
                self._reply(404)

        def _give(self, path):
            """Файл — телефону, кусками. Размер — тот, что у открытого файла: его телефон и проверит."""
            try:
                with open(path, "rb") as f:
                    size = left = os.fstat(f.fileno()).st_size
                    self.send_response(200)
                    for k, v in (("Content-Type", "application/octet-stream"), ("Content-Length", str(size)),
                                 ("Cache-Control", "no-store"), ("Connection", "close")):
                        self.send_header(k, v)
                    self.end_headers()
                    self.close_connection = True
                    while left and rc.on and (data := f.read(min(left, CHUNK))):
                        self.wfile.write(data)
                        left -= len(data)
                        rc._busy()
            except ConnectionError:
                pass
            except OSError as e:
                log.info("С телефона: файл для телефона не прочитался (%s)", type(e).__name__)
                self.close_connection = True

        def do_POST(self):
            """/gallery, /thumbs — ответы на просьбы галереи; /have — что похоже на уже принятое; /same — что лежит точно таким же; /dest — сменить общую папку
            (приложение до 0.5); /taken — телефон сохранил файл с компьютера."""
            pair = self.app and self.path == "/pair"
            if not pair and not any(self._is(t) for t in ("/have", "/same", "/dest", "/taken", "/bye", "/gallery", "/thumbs", "/log")):
                self._reply(404)
                return
            size = self.headers.get("Content-Length", "")
            if not re.fullmatch(r"\d{1,8}", size) or int(size) > (4096 if pair else BODY_MAX):
                self._reply(413)
                return
            left, parts = int(size), []
            try:
                while left:
                    parts.append(self._more(min(left, CHUNK)))
                    left -= len(parts[-1])
                if self._is("/log"):
                    rc.on_log(rc.knows(self.headers.get("X-Duplio")), b"".join(parts).decode("utf-8", "replace"))
                    self._reply(200)
                    return
                if self._is("/thumbs"):
                    side = self.headers.get("X-Side", "")
                    rc.on_thumbs(rc.knows(self.headers.get("X-Duplio")), int(side) if re.fullmatch(r"\d{2,4}", side) else 0,
                                 gallerycore.frames(b"".join(parts)))
                    self._reply(200)
                    return
                data = json.loads(b"".join(parts))
                if self._is("/gallery"):
                    if not isinstance(data, dict):
                        raise ValueError
                    rc.on_gallery(rc.knows(self.headers.get("X-Duplio")), data)
                    self._reply(200)
                    return
                if pair:
                    got = rc.pair(data)
                    if got is None:
                        rc._note(self.client_address[0], "подключается, но ключ из QR-кода не тот")
                    self._reply(404 if not got else 409 if "old" in got else 200, json.dumps(got or {}).encode(), "application/json")
                    return
                if self._is("/bye"):
                    rc.unpair(rc.knows(self.headers.get("X-Duplio")))
                    self._reply(200)
                    return
                if self._is("/have"):
                    files = [(str(n), int(s), int(t)) for n, s, t in data["files"]]
                    where = rc.folders() if data.get("all") else [rc.where(data.get("to"))]
                    self._reply(200, json.dumps({"have": already(where, files)}).encode(), "application/json")
                    return
                if self._is("/same"):
                    files = [(int(s), str(h).lower()) for s, h in data["files"]]
                    self._reply(200, json.dumps({"same": same(rc.folders(), files, rc._busy)}).encode(),
                                "application/json")
                    return
                if self._is("/taken"):
                    self._reply(200 if rc._taken(str(data["id"]), rc.knows(self.headers.get("X-Duplio"))) else 404)
                    return
                path = next((p for p in rc.folders() if folder_id(p) == data["id"]), None)
            except ConnectionError:
                return
            except (ValueError, KeyError, TypeError, AttributeError) as e:
                rc._note(self.client_address[0], f"непонятная просьба {self.path[:20]!r} ({type(e).__name__}: {str(e)[:120]})")
                self._reply(400)
                return
            if path is None:
                self._reply(404)
                return
            rc.folder = path                          # сразу: следующий файл может прийти раньше, чем проснётся окно
            rc.on_folder(path)
            self._reply(200, b"ok")

        def _lend(self):
            """Файл «посмотреть»: просили — ложится во временную папку, в приём и его счёт не попадает."""
            size, i = self.headers.get("Content-Length", ""), self.headers.get("X-Id", "")
            job = self.headers.get("X-Job", "")
            if not re.fullmatch(r"\d{1,15}", size) or not re.fullmatch(r"\d{1,19}", i) or rc.loans is None and not job.startswith("x-"):
                self._reply(400)
                return
            if job.startswith("x-"):
                self._cloud(job[2:], int(i), int(size))
                return
            if "X-From" in self.headers:
                self._film(job, int(size))
                return
            size, i, whole = int(size), int(i), False
            part = rc.loans.accept(job, i)
            if part is None:
                self._reply(409)
                return
            try:
                if size > shutil.disk_usage(os.path.dirname(part)).free - FREE_LEFT:
                    self._reply(507)
                    return
                left = size
                with open(part, "wb") as f:
                    while left:
                        data = self._more(min(left, CHUNK))
                        f.write(data)
                        left -= len(data)
                        rc._busy()
                        if not rc.loans.step(job, len(data)):
                            return                         # передумали: соединение закрывается, телефон это увидит
                whole = True
            except OSError as e:
                log.info("С телефона: «посмотреть» не дошло (%s)", type(e).__name__)
                return
            finally:
                rc.loans.end(job, i, part, whole)
            self._reply(200, b"ok")

        def _cloud(self, job, i, size):
            """Файл, который открыли в Проводнике: сразу Windows, мимо диска."""
            cloud = rc.cloud
            if cloud is None or not cloud.accept(job, i, size):
                self._reply(409)
                return
            try:
                while size:
                    data = self._more(min(size, CHUNK))
                    if not cloud.write(job, data):
                        return                             # не нужно — телефон увидит обрыв
                    size -= len(data)
                    rc._busy()
            except OSError as e:
                log.info("Проводник: файл не дошёл (%s)", type(e).__name__)
                cloud.fail(job)
                return
            self._reply(200, b"ok")

        def _film(self, job, size):
            """Видео потоком, с того места, которое просили: кусок за куском — на своё место в файле."""
            at, film = self.headers.get("X-From", ""), rc.films and rc.films.now
            if not re.fullmatch(r"\d{1,15}", at) or film is None or not film.accept(job, int(at), size):
                self._reply(409)
                return
            at = int(at)
            try:
                while size:
                    data = self._more(min(size, CHUNK))
                    if not film.write(job, at, data):
                        return                             # нужно другое место или никто не смотрит — телефон увидит обрыв
                    at, size = at + len(data), size - len(data)
                    rc._busy()
            except OSError as e:
                log.info("Видео с телефона: оборвалось (%s)", type(e).__name__)
                film.lost(job)
                return
            self._reply(200, b"ok")

        def do_PUT(self):
            if self.app and self._is("/lend"):
                self._lend()
                return
            if not self._is():
                self._reply(404)
                return
            size = self.headers.get("Content-Length", "")
            if not re.fullmatch(r"\d{1,15}", size):
                self._reply(411)
                return
            size, ms = int(size), self.headers.get("X-Mtime", "")
            ms = int(ms) if re.fullmatch(r"-?\d{1,15}", ms) else None
            total = self.headers.get("X-Total", "")
            total = int(total) if re.fullmatch(r"\d{1,6}", total) else 1
            name = clean_name(unquote(self.headers.get("X-Name", "")))
            wish = rc._wish(name, size, ms) if self.app and ms is not None else None
            folder = wish or rc.where(self.headers.get("X-To"))
            key = object()
            part = os.path.join(folder, f".duplio-{secrets.token_hex(8)}.part")
            plan = self.headers.get("X-Bytes", "")
            rc._begin(key, self.headers.get("X-Batch", "")[:40], total, int(plan) if re.fullmatch(r"\d{1,15}", plan) else 0)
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
                    if ms is not None:
                        os.utime(part, (ms / 1000, ms / 1000))
                except (ValueError, OSError, OverflowError):
                    pass                                   # без даты файл всё равно целый
                path = place(part, folder if wish else rc.place_for(folder, name), name)
                rc.last_folder = folder
                if wish:
                    rc._wish(name, size, ms, done=True)
                if os.path.basename(path) != name:       # имя занято: лёг рядом, что с ним делать — спросит окно
                    rc.on_clash(os.path.join(os.path.dirname(path), name), path)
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
