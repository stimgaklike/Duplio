"""Постоянная связь с телефоном: по ней работает галерея (gallerycore.py).

Телефон открывает одно соединение (TLS, GET /app/live) и не закрывает его; дальше обе стороны шлют строки JSON.
Спрашивает компьютер, а телефон отвечает: пришедший пакет сам будит телефон, поэтому тому не нужно держать процессор
включённым. Экран погашен — спрашиваем реже (PING_ASLEEP), на зарядке — как обычно. Компьютер включился — зовёт телефон сам
(Receiver._call, порт телефона — из его первых слов); при VPN на телефоне зов не доходит — тогда он возвращается сам, по своему
сторожевому будильнику. «pong 0» от телефона — проверка, жива ли связь. Что было — в live.csv рядом с журналом: время, событие, подробности.
Имён снимков там нет.
"""

import json
import os
import select
import socket
import threading
import time

import logs
from logs import log

PING_EVERY = 60
PING_ASLEEP = 300                # экран телефона погашен: будим его реже — бережём батарею
DEAD = 200                       # столько секунд ждём ответа — дальше связи нет, даже если соединение не закрылось
LINE_MAX = 1 << 16
FILE = "live.csv"
FILE_MAX = 3_000_000
HELLO = (b"HTTP/1.1 101 Switching Protocols\r\nConnection: Upgrade\r\nUpgrade: duplio\r\n\r\n")


def clean(text):
    """Текст с телефона — в одну строку таблицы."""
    return "".join(ch if ch.isprintable() and ch != ";" else " " for ch in str(text))[:300]


class Live:
    """Связи со всеми телефонами: serve() — одна связь, в потоке сервера; about(номер) — для окна."""

    def __init__(self):
        self._lock = threading.Lock()
        self.running = 0                 # сколько связей ещё не закончили, вместе с последней записью
        self._links = {}                 # номер телефона → его соединение
        self._out = {}                   # соединение → (что ему сказать, чем разбудить его поток)
        self.on_trash = lambda phone, what: None     # ответ на просьбу убрать в корзину: now, asked, done, no, never, part:2 — два не поддались
        self.on_lend = lambda job, i: None                   # «посмотреть»: этот файл телефон не отдал
        self.on_change = lambda phone: None          # связь появилась, пропала или телефон сказал, что умеет
        self.on_port = lambda phone, port: None      # на каком порту телефон ждёт зова; 0 — больше не ждёт
        self._stat = {}                  # номер → {"since", "drops", "on", "lost"}

    def about(self, phone):
        """{"on", "since", "drops"} или None, если этот телефон связь не держал."""
        with self._lock:
            s = self._stat.get(phone)
            return dict(s) if s else None

    def link(self, phone):
        """Нынешнее соединение телефона или None."""
        with self._lock:
            return self._links.get(phone)

    def say(self, phone, msg):
        """Команда телефону — из любого потока. False — связи нет."""
        with self._lock:
            box = self._out.get(self._links.get(phone))
            if box is None:
                return False
            box[0].append(json.dumps(msg).encode() + b"\n")
        try:
            box[1].send(b"!")
        except OSError:
            pass
        return True

    def write(self, event, detail=""):
        path = os.path.join(logs.DIR, FILE)
        try:
            with self._lock:
                if os.path.exists(path) and os.path.getsize(path) > FILE_MAX:
                    os.replace(path, path + ".1")
                with open(path, "a", encoding="utf-8") as f:
                    f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')};{event};{detail}\n")
        except OSError as e:
            log.warning("Связь с телефоном: запись не вышла: %s", e)

    def serve(self, conn, phone, on):
        """Держать связь, пока телефон отвечает и on() — приём включён."""
        with self._lock:
            self.running += 1
        try:
            self._serve(conn, phone, on)
        finally:
            with self._lock:
                self.running -= 1

    def _serve(self, conn, phone, on):
        conn.settimeout(10)
        conn.sendall(HELLO)
        with self._lock:
            old, self._links[phone] = self._links.get(phone), conn
            bell, wake = socket.socketpair()
            self._out[conn] = [], wake
            s = self._stat.setdefault(phone, {"since": time.time(), "drops": 0, "on": True, "lost": 0.0})
            s["can"] = []
            gap, s["on"] = 0 if s["on"] else time.time() - s["lost"], True
        if old is not None:                      # телефон уже звонит заново — прежнее соединение мёртвое
            try:
                socket.socket.shutdown(old, 2)
            except OSError:
                pass
        self.write("связь есть", f"не было {gap:.0f} с" if gap else "")
        why = "телефон закрыл"
        try:
            why = self._talk(conn, phone, on, bell) or why
        except (OSError, ValueError) as e:
            why = type(e).__name__
        except Exception as e:                   # наша ошибка: записать, но связь закрыть как положено
            log.exception("Связь с телефоном: ошибка")
            why = type(e).__name__
        if not on():
            why = "приём выключен"
        with self._lock:
            self._out.pop(conn, None)
            mine = self._links.get(phone) is conn
            if mine:
                del self._links[phone]
                s["on"], s["lost"] = False, time.time()
            if why not in ("приём выключен", "выключили на телефоне"):
                s["drops"] += 1
        bell.close()
        wake.close()
        self.write("связи нет", why if mine else why + ", уже есть новая")
        self.on_change(phone)

    def _talk(self, conn, phone, on, bell):
        buf, n, asked, owed, pause = b"", 0, None, None, PING_EVERY      # owed — с какого времени нет ответа
        doubt = False                                    # телефон сомневается, что мы на месте
        conn.settimeout(1)
        while on():
            now = time.monotonic()
            if owed is not None and now - owed > DEAD:
                return "молчит"
            if asked is None or doubt or now - asked >= (pause if owed is None else PING_EVERY):
                if owed is not None:
                    self.write("нет ответа", str(n))
                n, asked, owed, doubt = n + 1, now, now if owed is None else owed, False
                conn.settimeout(10)
                conn.sendall(b'{"ping":%d}\n' % n)
                conn.settimeout(1)
            with self._lock:
                say, self._out[conn][0][:] = list(self._out[conn][0]), []
            for line in say:
                conn.sendall(line)
            if not conn.pending():                       # ждём телефон или свою команду — что раньше
                ready = select.select([conn, bell], [], [], 1)[0]
                if bell in ready:
                    bell.recv(4096)
                if conn not in ready:
                    continue
            try:
                data = conn.recv(4096)
            except TimeoutError:
                continue
            if not data:
                return None
            buf += data
            if len(buf) > LINE_MAX:
                return "лишнее в разговоре"
            *lines, buf = buf.split(b"\n")
            for line in lines:
                msg = json.loads(line)
                if not isinstance(msg, dict):
                    return "непонятный ответ"
                if msg.get("bye"):
                    self.on_port(phone, 0)
                    return "выключили на телефоне"
                if msg.get("pong") == 0:                  # телефон проверяет, жива ли связь (с v6): спросить его сейчас же
                    doubt = True
                elif "pong" in msg:
                    owed = owed if msg["pong"] != n else None
                    pause = PING_EVERY if msg.get("screen") or msg.get("charge") == 1 else max(PING_EVERY, PING_ASLEEP)
                    self.write("ответ", ";".join([f"{(time.monotonic() - asked) * 1000:.0f} мс"] + [
                        f"{k}={clean(msg.get(k, ''))}" for k in ("bat", "charge", "screen", "doze")]))
                elif "trash" in msg:
                    self.write("корзина", clean(msg["trash"]))
                    left = msg.get("left")
                    self.on_trash(phone, str(msg["trash"]) + (f":{left}" if isinstance(left, int) else ""))
                elif "lend" in msg:                       # один из файлов «посмотреть» телефон отдать не смог
                    self.on_lend(str(msg["lend"]), int(msg.get("id") or 0))
                elif "quiet" in msg:
                    with self._lock:
                        self._stat[phone]["quiet"] = msg["quiet"] is True
                elif "photo" in msg:
                    self.write("новый снимок", f"через {clean(msg['photo'])} мс")
                else:
                    about = msg.get("about") if isinstance(msg.get("about"), dict) else {}
                    if isinstance(about.get("port"), int) and 1024 < about["port"] < 65536:
                        self.on_port(phone, about["port"])
                    with self._lock:
                        self._stat[phone]["can"] = [str(x) for x in about.get("can") or []][:20]
                        self._stat[phone]["quiet"] = about.get("quiet") is True
                    self.on_change(phone)
                    self.write("телефон", clean(json.dumps(about, ensure_ascii=False)))
                    for at, what in msg.get("events") or []:
                        when = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(int(at) / 1000))
                        self.write("было на телефоне", f"{when} {clean(what)}")
        return None
