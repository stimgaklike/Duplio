"""Галерея телефона на компьютере — без окна: список снимков, мелкие картинки, что уже лежит здесь.

Всё по просьбе компьютера, командами по постоянной связи (livecore): list — весь список (телефон шлёт его POST /gallery,
потом сам досылает перемены), rest — больше не смотрим, thumbs — картинки по номерам (POST /thumbs), get — забрать сами
файлы: они приходят обычным приёмом. Картинки живут только в памяти.
"""

import os
import shutil
import struct
import tempfile
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass

import phonecore

KEEP = 96 << 20                  # столько байт мелких картинок держим
ITEMS_MAX = 200_000
BATCH = 12                       # картинок в одной просьбе: первые видны сразу
FLYING = 5                       # просьб одновременно
WAIT = 15.0                      # столько секунд ждём картинку, потом просим снова
BIG = 1600                       # сторона картинки для крупного просмотра и «Копировать»
WORK = os.path.join(os.environ.get("LOCALAPPDATA") or tempfile.gettempdir(), "Duplio", "clip")     # скопированное, пока его вставляют
SMALL = 320


@dataclass(frozen=True, slots=True)
class Shot:
    id: int
    video: bool
    when: int                    # снято, мс
    size: int
    mtime: int                   # изменено, мс
    name: str
    dur: int                     # у видео, мс
    album: str = ""


def shot(row):
    """Строка списка с телефона → Shot или None. Телефону не верим: числа, имя без пути."""
    try:
        i, video, when, size, mtime, name, dur, *rest = row
        s = Shot(int(i), bool(video), int(when), int(size), int(mtime), phonecore.clean_name(str(name)), int(dur),
                 "".join(ch for ch in str(rest[0]) if ch.isprintable())[:80] if rest and rest[0] else "")
    except (TypeError, ValueError, OverflowError):
        return None
    return s if 0 < s.id < 2 ** 63 and s.size >= 0 and 0 <= s.when < 2 ** 53 and 0 <= s.mtime < 2 ** 53 and s.dur >= 0 else None


def order(s):
    return -s.when, -s.id


def merge(items, data):
    """Список и ответ телефона → новый список, свежие первыми. all — весь заново, add и gone — перемены."""
    rows = {} if "all" in data else {s.id: s for s in items}
    for i in data.get("gone") or []:
        rows.pop(i, None)
    for row in (data.get("all") or data.get("add") or [])[:ITEMS_MAX]:
        s = shot(row)
        if s:
            rows[s.id] = s
    return sorted(rows.values(), key=order)


def by_day(items, cols, day_of):
    """Сетка по дням: каждый день — с новой строки. [(снимок или None — пустая клетка, заголовок дня или "")]."""
    out, last = [], None
    for s in items:
        day = day_of(s.when)
        first = day != last
        if first:
            out += [(None, "")] * (-len(out) % cols)
            last = day
        out.append((s, day if first else ""))
    return out


def albums(items):
    """[(название, сколько, самый свежий снимок)]: камера первой, дальше — где свежее."""
    got = {}
    for s in items:                                      # свежие первыми — первый и есть обложка
        n, cover = got.get(s.album, (0, s))
        got[s.album] = n + 1, cover
    return sorted(((a, n, c) for a, (n, c) in got.items()), key=lambda x: (x[0] != "Camera", order(x[2])))


def frames(body):
    """Тело /thumbs: номер (8 байт), длина (4), JPEG. Длина 0 — телефон картинку не отдал. Кривое — ValueError."""
    out, at = {}, 0
    while at < len(body):
        if at + 12 > len(body):
            raise ValueError("обрезано")
        i, n = struct.unpack_from(">QI", body, at)
        at += 12
        if at + n > len(body):
            raise ValueError("обрезано")
        out[i] = body[at:at + n]
        at += n
    return out


def clean_work():
    shutil.rmtree(WORK, ignore_errors=True)


def for_clipboard(got):
    """[(имя снимка, JPEG)] → пути файлов для вставки. Прежнее скопированное стирается: в буфере его уже нет."""
    clean_work()
    os.makedirs(WORK, exist_ok=True)
    out = []
    for name, jpeg in got:
        stem, n = os.path.splitext(name)[0] or "photo", 1
        path = os.path.join(WORK, stem + ".jpg")
        while os.path.exists(path):
            n += 1
            path = os.path.join(WORK, f"{stem} ({n}).jpg")
        with open(path, "wb") as f:
            f.write(jpeg)
        out.append(path)
    return out


def at_home(folders, items):
    """Что из снимков уже лежит в папках: номер → путь. Как phonecore.already: то же имя, размер и дата."""
    have = {}
    for path, name, st in phonecore._entries(folders):
        have.setdefault((phonecore._key(name), st.st_size), []).append((st.st_mtime, path))
    out = {}
    for s in items:
        path = next((p for t, p in have.get((phonecore._key(s.name), s.size), ()) if abs(t - s.mtime / 1000) <= 2), None)
        if path:
            out[s.id] = path
    return out


class Pics:
    """Мелкие картинки: что есть, что попросили, что просить дальше. Только из потока окна — кроме put."""

    def __init__(self, ask):
        self.ask = ask                   # ask([номера]) — попросить телефон; False — связи нет
        self.lock = threading.Lock()
        self.data, self.bytes = OrderedDict(), 0
        self.flying = {}                 # номер → когда просили

    def get(self, i):
        with self.lock:
            got = self.data.get(i)
            if got is not None:
                self.data.move_to_end(i)
            return got

    def put(self, got):
        with self.lock:
            for i, jpeg in got.items():
                self.flying.pop(i, None)
                self.bytes += len(jpeg) - len(self.data.pop(i, b""))
                self.data[i] = jpeg
            while self.bytes > KEEP and len(self.data) > 1:
                self.bytes -= len(self.data.popitem(last=False)[1])

    def forget(self, ids):
        with self.lock:
            for i in ids:
                self.bytes -= len(self.data.pop(i, b""))
                self.flying.pop(i, None)

    def reset(self):
        """Связь пропала: ответов на прежние просьбы не будет."""
        with self.lock:
            self.flying.clear()

    def want(self, ids):
        """Эти сейчас нужны, по порядку: попросить недостающие, не больше FLYING просьб сразу."""
        now = time.monotonic()
        with self.lock:
            self.flying = {i: t for i, t in self.flying.items() if now - t < WAIT}
            room = FLYING * BATCH - len(self.flying)
            need = [i for i in ids if i not in self.data and i not in self.flying][:max(0, room)]
            for i in need:
                self.flying[i] = now
        for at in range(0, len(need), BATCH):
            if not self.ask(need[at:at + BATCH]):
                self.reset()
                return

