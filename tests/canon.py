"""Снимки Canon для проверок: CR2 и CR3 «как у камеры» — таблицы, запись Canon со смещениями от начала файла, превью, RAW, дорожка CTMD.
Собраны по описаниям форматов (ExifTool, LibRaw); на настоящих снимках проверяется отдельно."""

import io
import struct

SERIAL, OWNER, INNER, LENS = 1234567890, "Ivan Petrov", "ZA0123456", bytes.fromhex("0000a1b2c3")
DATE = "2024:05:06 07:08:09"
MODEL = "Canon EOS R5"
SIZE = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 7: 1, 9: 4}


def val(typ, v):
    if isinstance(v, bytes):
        return v, len(v) // SIZE[typ]
    if isinstance(v, str):
        return v.encode() + b"\0", len(v.encode()) + 1
    v = v if isinstance(v, list) else [v]
    if typ == 5:
        return b"".join(struct.pack("<II", *x) for x in v), len(v)
    return struct.pack("<" + {1: "B", 3: "H", 4: "I", 9: "i"}[typ] * len(v), *v), len(v)


def ifd(rows, at, nxt=0, last=True):
    """Таблица и её значения, если она ложится на место at. rows: [(тег, вид, значение)] по порядку тегов. last — есть ли в конце
    указатель на следующую таблицу: в дорожке CTMD у настоящих камер (EOS 250D) его нет."""
    table, tail, free = struct.pack("<H", len(rows)), b"", at + 2 + 12 * len(rows) + 4 * last
    for tag, typ, v in rows:
        raw, n = val(typ, v)
        if len(raw) <= 4:
            table += struct.pack("<HHI", tag, typ, n) + raw.ljust(4, b"\0")
        else:
            table += struct.pack("<HHII", tag, typ, n, free + len(tail))
            tail += raw + b"\0" * (len(raw) % 2)
    return table + struct.pack("<I", nxt)[:4 * last] + tail


def maker(at, echo=True, last=True):
    """Запись Canon: настройки, цвет, серийные номера — и повтор номера с владельцем там, где Canon их не описывает."""
    info = b"\x11" * 40 + (struct.pack("<I", SERIAL) + OWNER.encode() if echo else b"") + b"\x22" * 40
    return ifd([(0x0001, 3, list(range(1, 50))), (0x0006, 2, MODEL), (0x0007, 2, "Firmware Version 1.8.1"), (0x0009, 2, OWNER.ljust(31, "\0")), (0x000C, 4, SERIAL),
                (0x000D, 7, info), (0x0010, 4, 0x80000421), (0x0028, 1, bytes(range(1, 17))), (0x0035, 9, [16, 180, 17, 0]), (0x0095, 2, "RF24-70mm F2.8 L IS USM"),
                (0x0096, 2, INNER), (0x4001, 3, [500 + k for k in range(200)]), (0x4019, 7, LENS + bytes(range(100, 125)))], at, last=last)


def ifd0(turn, extra=()):
    return sorted([(0x0100, 3, 6000), (0x0101, 3, 4000), (0x010F, 2, "Canon"), (0x0110, 2, MODEL), (0x0112, 3, turn), (0x0132, 2, DATE), (0x013B, 2, "Ivan P."),
                   (0x8298, 2, "(c) Ivan"), *extra])


def exif(extra=()):
    return sorted([(0x829A, 5, (1, 250)), (0x829D, 5, (28, 10)), (0x8827, 3, 400), (0x9003, 2, DATE), (0x9004, 2, DATE), (0x9011, 2, "+03:00"), (0x920A, 5, (50, 1)),
                   (0x9291, 2, "42"), (0x9286, 7, bytes(264)), (0xA430, 2, OWNER), (0xA431, 2, "012345678901"), (0xA434, 2, "RF24-70mm F2.8 L IS USM"), (0xA435, 2, "9988776655"), *extra])


GPS = [(0, 1, [2, 3, 0, 0]), (1, 2, "N"), (2, 5, [(55, 1), (45, 1), (0, 1)]), (3, 2, "E"), (4, 5, [(37, 1), (37, 1), (0, 1)])]


def jpg(im, q=90):
    f = io.BytesIO()
    im.save(f, "JPEG", quality=q)
    return f.getvalue()


def cr2(path, im, turn=1, xmp=None, gps=True, raw=b"\xff\xd8RAW" + bytes(range(256)) * 400):
    """Порядок как у камеры: IFD0 → EXIF → запись Canon → GPS → IFD1 → IFD2 → IFD3, потом картинки."""
    big, small = jpg(im), jpg(im.resize((160, 120)))
    extra = ([(0x02BC, 1, xmp)] if xmp else []) + [(0x0103, 3, 6), (0x0111, 4, 0), (0x0117, 4, len(big)), (0x8769, 4, 0)] + ([(0x8825, 4, 0)] if gps else [])

    def build(p):
        out = bytearray(b"II*\0" + struct.pack("<I", 16) + b"CR\2\0" + struct.pack("<I", p["ifd3"]))

        def put(name, make):
            while len(out) % 2:
                out.append(0)
            new[name] = len(out)
            out.extend(make(len(out)))
        new = {}
        fill = {0x0111: p["big"], 0x8769: p["exif"], 0x8825: p["gps"]}
        put("ifd0", lambda at: ifd(ifd0(turn, [(t, k, fill.get(t, v)) for t, k, v in extra]), at, p["ifd1"]))
        note = maker(p["note"])
        put("exif", lambda at: ifd(exif([(0x927C, 7, note)]), at))
        new["note"] = out.index(note, new["exif"])
        put("gps", lambda at: ifd(GPS, at) if gps else b"")
        put("ifd1", lambda at: ifd([(0x0201, 4, p["small"]), (0x0202, 4, len(small))], at, p["ifd2"]))
        put("ifd2", lambda at: ifd([(0x0100, 3, 40), (0x0101, 3, 30), (0x0111, 4, p["rgb"]), (0x0117, 4, 3600)], at, p["ifd3"]))
        put("ifd3", lambda at: ifd([(0x0103, 3, 6), (0x0111, 4, p["raw"]), (0x0117, 4, len(raw)), (0xC640, 3, [1, 2, 3])], at))
        for name, data in (("small", small), ("big", big), ("rgb", b"\x77" * 3600), ("raw", raw)):
            put(name, lambda _at, d=data: d)
        return bytes(out), new
    p = dict.fromkeys(("ifd1", "ifd2", "ifd3", "exif", "gps", "note", "small", "big", "rgb", "raw"), 0)
    for _ in range(4):
        data, new = build(p)
        if all(new[k] == p[k] for k in p):
            break
        p = {k: new[k] for k in p}
    with open(path, "wb") as f:
        f.write(data)
    return path


def box(typ, *parts):
    b = b"".join(parts)
    return struct.pack(">I4s", len(b) + 8, typ) + b


def tiff(rows, last=True):
    return b"II*\0" + struct.pack("<I", 8) + (rows(8, last=last) if callable(rows) else ifd(rows, 8, last=last))


def cr3(path, im, turn=1, xmp=None, raw=b"CRAW" + bytes(range(256)) * 400, ctmd=True):
    import rawcore
    big, small = jpg(im), jpg(im.resize((160, 120)))

    def record(kind, body):
        return struct.pack("<IHBBHH", len(body) + 12, kind, 0, 0, 1, 0xFFFF) + body

    def piece(tag, t):
        return struct.pack("<II", len(t) + 8, tag) + t
    track = record(1, struct.pack("<HHBBBBBB", 0, 2024, 5, 6, 7, 8, 9, 42)) + record(4, b"\x32\0\1\0") + record(7, piece(0x8769, tiff([(0xA406, 3, 1)], False)) + piece(0x8769, tiff(exif(), False)) + piece(0x927C, tiff(maker, False)))
    when = 3_800_000_000

    def trak(kind, at, n):
        stbl = box(b"stbl", box(b"stsd", struct.pack(">II", 0, 1), box(kind, bytes(8))), box(b"stsz", struct.pack(">III", 0, n, 1)), box(b"co64", struct.pack(">IIQ", 0, 1, at)))
        return box(b"trak", box(b"tkhd", struct.pack(">IIII", 0, when, when, 1), bytes(68)), box(b"mdia", box(b"mdhd", struct.pack(">IIIII", 0, when, when, 1, 1), bytes(4)), box(b"minf", stbl)))

    def head(at):
        canon = box(b"uuid", rawcore.CANON, box(b"CNCV", b"CanonCR3_001/00.09.00/00.00.00"), box(b"CMT1", tiff(ifd0(turn))), box(b"CMT2", tiff(exif())), box(b"CMT3", tiff(maker)),
                    box(b"CMT4", tiff(GPS)), box(b"THMB", struct.pack(">IHHIHH", 0, 160, 120, len(small), 1, 0), small))
        tracks = trak(b"CRAW", at, len(raw)) + (trak(b"CTMD", at + len(raw), len(track)) if ctmd else b"")
        return (box(b"ftyp", b"crx \0\0\0\1crx isom") + box(b"moov", canon, box(b"mvhd", struct.pack(">IIIII", 0, when, when, 1, 1), bytes(80)), tracks) +
                (box(b"uuid", bytes.fromhex("BE7ACFCB97A942E89C71999491E3AFAC"), xmp) if xmp else b"") +
                box(b"uuid", rawcore.PREVIEW, bytes(8), box(b"PRVW", struct.pack(">IHHHHI", 0, 1, im.width, im.height, 1, len(big)), big)))
    data = head(len(head(0)) + 8) + box(b"mdat", raw, track if ctmd else b"")
    with open(path, "wb") as f:
        f.write(data)
    return path
