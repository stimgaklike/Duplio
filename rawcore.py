"""Canon RAW (CR2, CR3) для «Метаданных»: что снимок рассказывает о человеке, и как это убрать, не испортив проявку.

CR2 — это TIFF, CR3 — коробки MP4 с такими же TIFF внутри (CMT1–CMT4). Правится всё на месте, размер файла не меняется, данные снимка те же.
В отличие от JPEG модель камеры, настройки съёмки и запись Canon (баланс белого, цвет) остаются: без них программы не проявят снимок. Из записи
Canon стираются только серийные номера, имя владельца и часовой пояс — и их повторы в местах, которые Canon не описывает.
Проверено 02.01.2027 на настоящих снимках: 22 CR3 (EOS 250D, R3, R8) и 4 CR2 (350D, 600D, 70D, 7D); проявленное Windows до и после совпадает точка в точку.
Настоящего снимка с геометкой ещё не было.
"""

import mmap
import struct
from collections import namedtuple

import metacore as M
from compcore import Skip
from i18n import tr

EXT = {".cr2", ".cr3"}
CANON = bytes.fromhex("85C0B687820F11E08111F4CE462B6A48")          # в moov: CMT1–CMT4, THMB
PREVIEW = bytes.fromhex("EAF42B5E1C984B88B9FBB7DC406E4D16")        # PRVW — снимок для показа
NEEDED = "нужно программам, чтобы проявить RAW, — не трогаю"
KNOWN = set(M.EXIF_TAGS) | M.SHOOTING | M.TECH | M.POINTERS
KEEP = {0x010F, 0x0110, 0x927C, 0xA432, 0xA433, 0xA434} | M.SHOOTING       # модель, запись Canon, объектив (коррекция), настройки съёмки
PLACES = {0x0111, 0x0116, 0x0117, 0x0201, 0x0202}                  # где в файле картинки — не о человеке
XMP_TAG, MAKER_TAG = 0x02BC, 0x927C
Part = namedtuple("Part", "group name start end")                  # что стирать в значении: с какого байта по какой
MAKER = {
    0x0009: Part("author", "Владелец камеры", 0, None),
    0x000C: Part("camera", "Серийный номер камеры", 0, None),
    0x0028: Part("camera", "Номер снимка", 0, None),
    0x0035: Part("time", "Часовой пояс и город", 4, None),         # первое число — длина записи
    0x0096: Part("camera", "Внутренний серийный номер", 0, None),
    0x4019: Part("camera", "Серийный номер объектива", 0, 5),      # дальше — данные самого объектива
}


class Raw(M.Tiff):
    def group(self, tag):
        return None if tag == XMP_TAG or tag in PLACES else M._tag_group(tag)

    def locked(self, tag):
        return tr(NEEDED) if tag in KEEP or tag not in KNOWN else ""      # и «ifd1»: за таблицей превью в цепочке — сам RAW

    def only(self, name):
        """Отдельный TIFF из CR3: единственная таблица — не «ifd0», а name."""
        self.ifds = {name: self.ifds["ifd0"]}
        return self


class Bare(Raw):
    """Таблицы в дорожке CTMD: указателя на следующую у них нет — у самой маленькой файл на этом и кончается."""

    TAIL = 0


def _blank(buf, a, b):
    buf[a:b] = bytes(b - a)


class _File:
    """Общее для CR2 и CR3: поля, что стёрто и что искать в повторах."""

    def __init__(self, buf, groups):
        self.buf, self.groups, self.fields, self.changed = buf, frozenset(groups), [], False
        self.secrets, self.stay = set(), set()

    def exif(self, t):
        self.fields += t.fields()
        for name in ("ifd0", "exif"):
            for e in t.entries(name):
                raw = t.raw(e).strip(b"\0 ")
                if t.group(e.tag) in self.groups and not t.locked(e.tag):
                    self.secret(raw if e.type == 2 else b"")
                elif e.type == 2 and raw:
                    self.stay.add(raw)
        e = t.find("ifd0", XMP_TAG)
        if e is not None and e.vpos is not None and e.vlen > 4:
            self.xmp(e.vpos, e.vpos + e.vlen)
        if self.groups and t.strip(self.groups, compact=False) is not None:
            self.changed = True

    def xmp(self, a, b):
        fs, new = M._xmp(bytes(self.buf[a:b]), self.groups, size=b - a)
        self.fields += fs
        if new is not None:
            self.buf[a:b], self.changed = new, True

    def secret(self, raw):
        if len(raw) >= 6:
            self.secrets.add(raw)

    def gps(self, t):
        """CMT4 из CR3: таблица GPS целиком."""
        self.fields += t.fields()
        gone = {e.tag for e in t.entries("gps") if e.tag}
        if "place" in self.groups and gone:
            t._in_place({"gps": gone}, set(), {"gps": [e for e in t.entries("gps") if not e.tag]})
            self.changed = True

    def maker(self, t):
        for e in t.entries("maker"):
            part = MAKER.get(e.tag)
            if part is None or e.vpos is None:
                continue
            a, b = e.vpos + part.start, e.vpos + min(e.vlen, part.end or e.vlen)
            raw = bytes(self.buf[a:b])
            if not raw.strip(b"\0 "):
                continue
            self.fields.append(M.Field(part.group, tr(part.name), self._text(t, e, raw), tr("запись Canon")))
            if part.group in self.groups:
                self.secret(raw.strip(b"\0 ") if e.type == 2 else raw if e.tag == 0x0028 else b"")
                if e.tag == 0x000C and len(raw) == 4:
                    self.secrets.add(raw)                # число: случайно встретить те же четыре байта — один шанс на десятки тысяч снимков
                _blank(self.buf, a, b)
                self.changed = True

    @staticmethod
    def _text(t, e, raw):
        if e.tag == 0x0035:
            return tr("UTC{v} мин", v=f"{struct.unpack_from(t.e + 'i', raw)[0]:+}") if len(raw) >= 4 else ""
        return raw[:8].hex() + "…" if e.tag == 0x0028 else raw.hex() if e.tag == 0x4019 else t.text(e)

    def echoes(self, a, b):
        """Повторы стёртого в buf[a:b]: Canon пишет серийный номер и владельца ещё и туда, где их никто не описал."""
        for s in self.secrets:
            if any(s in x for x in self.stay):           # имя владельца «Canon» — а модель «Canon EOS R5» нужна
                continue
            at = self.buf.find(s, a, b)
            while at >= 0:
                _blank(self.buf, at, at + len(s))
                self.changed = True
                at = self.buf.find(s, at + len(s), b)


# ---------------------------------------------------------------- CR2

def _cr2_open(buf):
    if bytes(buf[:4]) != b"II*\0" or bytes(buf[8:10]) != b"CR":
        raise Skip("файл не похож на CR2")
    t = Raw(buf, 0, len(buf))
    e = t.find("exif", MAKER_TAG)
    if e is not None and e.vpos is not None and e.vlen > 4:
        t._read("maker", e.vpos, set(), False)           # смещения внутри — от начала файла
    return t, e


def _cr2(buf, groups):
    t, e = _cr2_open(buf)
    f = _File(buf, groups)
    f.maker(t)
    f.exif(t)
    if e is not None and e.vpos is not None:
        f.echoes(e.vpos, e.vpos + e.vlen)
    return f


def _cr2_images(buf):
    """Где лежат картинки всех таблиц подряд — для сверки: превью, миниатюры и сам RAW."""
    out, seen, off = [], set(), struct.unpack_from("<I", buf, 4)[0]
    while off and off not in seen and len(seen) < 16:
        seen.add(off)
        t = object.__new__(Raw)
        t.buf, t.start, t.end, t.e, t.ifds = buf, 0, len(buf), "<", {}
        t._read("ifd", off, set(), False)
        for a, n in ((0x0111, 0x0117), (0x0201, 0x0202)):
            at, size = t.find("ifd", a), t.find("ifd", n)
            if at is not None and size is not None:
                out += [(x, x + y) for x, y in zip(t.value(at) or [], t.value(size) or [])]
        off = t.u32(t.ifds["ifd"][2])
    if not out or any(b > len(buf) for _a, b in out):
        raise Skip("испорченный CR2")
    return out


# ---------------------------------------------------------------- CR3

def _cr3_boxes(buf):
    """(коробки верхнего уровня, коробки записи Canon {вид: (начало, конец)}, moov)."""
    tops = list(M._boxes(buf, 0, len(buf)))
    moov = next(((c, e) for typ, _s, c, e in tops if typ == b"moov"), None)
    if not tops or tops[0][0] != b"ftyp" or bytes(buf[tops[0][2]:tops[0][2] + 4]) != b"crx " or moov is None:
        raise Skip("файл не похож на CR3")
    inside = {}
    for typ, _s, c, e in M._boxes(buf, *moov):
        if typ == b"uuid" and bytes(buf[c:c + 16]) == CANON:
            inside = {t: (a, b) for t, _q, a, b in M._boxes(buf, c + 16, e)}
    if b"CMT1" not in inside:
        raise Skip("файл не похож на CR3")
    return tops, inside, moov


def _cr3(buf, groups):
    _tops, inside, moov = _cr3_boxes(buf)
    f = _File(buf, groups)
    m = M._Mp4(buf, f.groups, "")
    before = bytes(buf[moov[0]:moov[1]])
    m.walk(0, len(buf))                                  # XMP и время в заголовках
    f.fields += m.finish()
    f.changed = bool(groups) and (bytes(buf[moov[0]:moov[1]]) != before or any(x.name.startswith("XMP") and x.group in groups and not x.locked for x in m.fields))
    if b"CMT3" in inside:
        f.maker(Raw(buf, *inside[b"CMT3"], follow=False).only("maker"))
        f.fields.append(M.Field("camera", tr("Служебная запись производителя"), M._size(inside[b"CMT3"][1] - inside[b"CMT3"][0]), "", tr(NEEDED)))
    for name in (b"CMT1", b"CMT2"):
        if name in inside:
            f.exif(Raw(buf, *inside[name], follow=False))
    if b"CMT4" in inside:
        f.gps(Raw(buf, *inside[b"CMT4"], follow=False).only("gps"))
    if b"CMT3" in inside:
        f.echoes(*inside[b"CMT3"])
    main, f.fields = f.fields, []
    for a, b in _ctmd(buf, moov):
        _records(f, a, b)
    seen = {(x.group, x.name, x.value) for x in main}    # второй экземпляр того же — не второй строкой; остался один — после очистки он виден
    f.fields = main + [x for x in f.fields if (x.group, x.name, x.value) not in seen]
    return f


def _ctmd(buf, moov):
    """Где в mdat лежат записи дорожки CTMD: время съёмки и второй экземпляр записи Canon."""
    out = []
    for typ, _s, c, e in M._boxes(buf, *moov):
        if typ != b"trak":
            continue
        t = {}

        def walk(a, b, t=t):
            for kind, _q, x, y in M._boxes(buf, a, b):
                if kind in (b"mdia", b"minf", b"stbl"):
                    walk(x, y)
                else:
                    t[kind] = x, y
        walk(c, e)
        if b"stsd" not in t or bytes(buf[t[b"stsd"][0] + 12:t[b"stsd"][0] + 16]) != b"CTMD":
            continue
        z = t[b"stsz"][0]
        one, n = struct.unpack_from(">II", buf, z + 4)
        wide = b"co64" in t
        k = t[b"co64" if wide else b"stco"][0]
        chunks = struct.unpack_from(">I", buf, k + 4)[0]
        if n != chunks or n > 1000:                      # в снимке один кусок; иначе раскладку не знаем
            raise Skip("необычный CR3")
        for i in range(n):
            at = struct.unpack_from(">Q" if wide else ">I", buf, k + 8 + i * (8 if wide else 4))[0]
            size = one or struct.unpack_from(">I", buf, z + 12 + i * 4)[0]
            if at + size > len(buf):
                raise Skip("испорченный CR3")
            out.append((at, at + size))
    return out


def _records(f, a, b):
    """Записи CTMD: длина (4), вид (2), шесть байт, содержимое. 1 — время; 7–9 — куски EXIF и записи Canon."""
    buf, begin, end = f.buf, a, b
    while a + 12 <= end:
        n, kind = struct.unpack_from("<IH", buf, a)
        if n < 12 or a + n > end:
            break
        c, e = a + 12, a + n
        if kind == 1 and any(buf[c:e]):
            y, mo, d, h, mi, s = struct.unpack_from("<HBBBBB", buf, c + 2) if e - c >= 9 else (0,) * 6
            f.fields.append(M.Field("time", tr("Дата съёмки"), f"{y:04}:{mo:02}:{d:02} {h:02}:{mi:02}:{s:02}", "CTMD"))
            if "time" in f.groups:
                _blank(buf, c, e)
                f.changed = True
        elif kind in (7, 8, 9):
            while c + 8 <= e:
                size, tag = struct.unpack_from("<II", buf, c)
                if size < 8 or c + size > e:
                    break
                if bytes(buf[c + 8:c + 12]) == b"II*\0":
                    t = Bare(buf, c + 8, c + size, follow=False)
                    f.maker(t.only("maker")) if tag == MAKER_TAG else f.exif(t)
                c += size
        a += n
    f.echoes(begin, end)


def _cr3_images(buf):
    """Всё, кроме moov, XMP и записей CTMD: сам RAW, превью."""
    tops, inside, moov = _cr3_boxes(buf)
    skip = sorted(_ctmd(buf, moov))
    out = [inside[b"THMB"]] if b"THMB" in inside else []
    for typ, _s, c, e in tops:
        if typ == b"uuid" and bytes(buf[c:c + 16]) == PREVIEW:
            out.append((c, e))
        elif typ == b"mdat":
            for a, b in skip + [(e, e)]:
                if c <= a <= e:
                    out.append((c, a))
                    c = b
    return out


# ---------------------------------------------------------------- снаружи

def parse(kind, data, groups=frozenset()):
    """(поля, новое содержимое или None, если убирать нечего)."""
    buf = bytearray(data) if groups else data
    f = (_cr2 if kind == "cr2" else _cr3)(buf, groups)
    return f.fields, bytes(buf) if f.changed else None


def fields(path, kind):
    """Поля без чтения всего файла: он бывает и в 60 МБ, а нужное — в начале."""
    with open(path, "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as m:
        return parse(kind, m)[0]


def same(kind, old, new):
    """Снимок и превью — те же байт в байт, и лежат там же."""
    where = _cr2_images if kind == "cr2" else _cr3_images
    a = where(old)
    if len(old) != len(new) or a != where(new) or any(old[x:y] != new[x:y] for x, y in a):
        raise Skip("снимок изменился бы — файл не трогаю")


def preview(path):
    """(JPEG, поворот по EXIF) — снимок для показа, который камера кладёт рядом с RAW; нет — (b"", 1)."""
    try:
        with open(path, "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as buf:
            if bytes(buf[4:8]) == b"ftyp":
                tops, inside, _moov = _cr3_boxes(buf)
                t = Raw(buf, *inside[b"CMT1"], follow=False)
                places = [(c, e) for typ, _s, c, e in tops if typ == b"uuid" and bytes(buf[c:c + 16]) == PREVIEW] + [inside[b"THMB"]] * (b"THMB" in inside)
            else:
                t, _e = _cr2_open(buf)
                at, n = t.find("ifd0", 0x0111), t.find("ifd0", 0x0117)
                places = [(x, x + y) for x, y in zip(t.value(at) or [], t.value(n) or [])] if at and n else []
                at, n = t.find("ifd1", 0x0201), t.find("ifd1", 0x0202)
                places += [(x, x + y) for x, y in zip(t.value(at) or [], t.value(n) or [])] if at and n else []
            turn = t.find("ifd0", 0x0112)
            turn = (t.value(turn) or [1])[0] if turn else 1
            for a, b in places:
                i = buf.find(b"\xff\xd8\xff", a, min(b, a + 4096))
                if 0 <= i and b <= len(buf):
                    return bytes(buf[i:b]), turn
    except (OSError, ValueError, Skip, struct.error, IndexError, KeyError):
        pass
    return b"", 1
