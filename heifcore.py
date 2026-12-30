"""HEIC → JPEG: без окна. Снимок распаковывает наш FFmpeg (плитки складывает и поворачивает сам), JPEG пишет Pillow.

Что в файле кроме картинки, читаем здесь: EXIF, XMP и цветовой профиль переходят в JPEG байт в байт — меняется одна отметка поворота:
снимок в JPEG уже повёрнут. Чего JPEG не хранит (HDR-яркость, карта глубины, другие снимки в том же файле), то называем в Job.note.
"""

import io
import os
import re
import struct
import subprocess
from dataclasses import dataclass, field

import compcore
from compcore import Skip
from i18n import tr

EXT = {".heic", ".heif"}
QUALITIES = (92, 95)               # что первым прошло проверку «на глаз так же» (compcore.photo_check)
META_MAX = 64 << 20                # служебная часть и блоки метаданных: у телефонов — мегабайты
PIXELS_MAX = 250_000_000           # больше снимков не бывает (200 Мп — у Samsung), а память кончится
EXIF, XMP = b"Exif\0\0", b"http://ns.adobe.com/xap/1.0/\0"
APP_MAX = 65533                    # столько вмещает блок JPEG
BAD = "испорченный HEIC"


@dataclass
class Heif:
    width: int = 0                 # как показывать — уже с поворотом
    height: int = 0
    exif: bytes = b""              # TIFF без «Exif\0\0»
    xmp: bytes = b""
    icc: bytes = b""
    nclx: tuple = ()               # (первичные цвета, кривая, матрица) — цвет числами вместо профиля
    extras: set = field(default_factory=set)      # hdr, depth, alpha
    others: int = 0                # других снимков в файле


def _boxes(b, i=0, end=None):
    """(вид, начало содержимого, конец) по порядку."""
    end = len(b) if end is None else end
    while i + 8 <= end:
        n, typ, head = *struct.unpack_from(">I4s", b, i), 8
        if n == 1 and i + 16 <= end:
            n, head = struct.unpack_from(">Q", b, i + 8)[0], 16
        elif n == 0:
            n = end - i
        if n < head or i + n > end:
            raise Skip(BAD)
        yield typ, i + head, i + n
        i += n


def _meta(f, size):
    """Содержимое коробки meta верхнего уровня."""
    at, first = 0, True
    while at + 8 <= size:
        f.seek(at)
        head = f.read(16)
        n, typ = struct.unpack_from(">I4s", head)
        skip = 8
        if n == 1 and len(head) == 16:
            n, skip = struct.unpack_from(">Q", head, 8)[0], 16
        elif n == 0:
            n = size - at
        if n < skip or at + n > size or first and typ != b"ftyp":
            break
        first = False
        if typ == b"meta":
            if n > META_MAX:
                break
            f.seek(at + skip)
            return f.read(n - skip)
        at += n
    raise Skip("файл не похож на HEIC")


def read(path):
    """Что лежит в файле. Чужим числам не верим: всё, что выходит за край, — «испорченный»."""
    try:
        with open(path, "rb") as f:
            return _read(f, os.fstat(f.fileno()).st_size)
    except (struct.error, IndexError, KeyError) as e:
        raise Skip(BAD) from e


def _read(f, size):
    b = _meta(f, size)
    top = {t: (s, e) for t, s, e in _boxes(b, 4)}
    s, _e = top[b"pitm"]
    main = struct.unpack_from(">I" if b[s] else ">H", b, s + 4)[0]
    kinds, hidden = _items(b, *top[b"iinf"])
    places = _places(b, *top[b"iloc"])
    refs = _refs(b, *top[b"iref"]) if b"iref" in top else []
    props = _props(b, *top[b"iprp"])

    def data(item):
        out, (inside, parts) = b"", places[item]
        base = top[b"idat"][0] if inside else 0
        for at, n in parts:
            if n > META_MAX or len(out) + n > META_MAX:
                raise Skip(BAD)
            if inside:
                got = b[base + at:base + at + n]
            else:
                f.seek(at)
                got = f.read(n)
            if len(got) != n:
                raise Skip(BAD)
            out += got
        return out
    h, turn = Heif(), 0
    for typ, body in props.get(main, []):
        if typ == b"ispe":
            h.width, h.height = struct.unpack_from(">II", body, 4)
        elif typ == b"irot":
            turn = body[0] & 3
        elif typ == b"colr" and body[:4] in (b"prof", b"rICC"):
            h.icc = body[4:]
        elif typ == b"colr" and body[:4] == b"nclx":
            h.nclx = struct.unpack_from(">HHH", body, 4)
    if turn & 1:
        h.width, h.height = h.height, h.width
    if not h.width or not h.height or h.width * h.height > PIXELS_MAX:
        raise Skip(BAD)
    about = {a for kind, a, to in refs if kind == b"cdsc" and main in to}
    for item in about:
        kind, mime = kinds.get(item, (b"", b""))
        if kind == b"Exif":
            raw = data(item)
            h.exif = raw[4 + struct.unpack_from(">I", raw)[0]:]        # впереди — сколько байт пропустить до TIFF
            h.exif = h.exif[6:] if h.exif.startswith(EXIF) else h.exif
        elif kind == b"mime" and b"rdf+xml" in mime:
            h.xmp = data(item)
    aux = {a for kind, a, to in refs if kind == b"auxl" and main in to}
    for item in aux:
        name = b" ".join(body for typ, body in props.get(item, []) if typ == b"auxC").lower()
        if b"gainmap" in name:
            h.extras.add("hdr")
        elif b"depth" in name or b"disparity" in name or b"auxid:2" in name:
            h.extras.add("depth")
        elif b"alpha" in name or b"auxid:1" in name:
            h.extras.add("alpha")
    if any(kind == b"tmap" for kind, _m in kinds.values()):            # HDR по-новому (ISO 21496): снимок и карта — вместе
        h.extras.add("hdr")
    small = {a for kind, a, _to in refs if kind in (b"thmb", b"auxl")} | {x for kind, _a, to in refs if kind == b"dimg" for x in to}
    h.others = sum(kind in (b"hvc1", b"grid", b"iden", b"iovl", b"av01") and i != main and i not in hidden | small for i, (kind, _m) in kinds.items())
    return h


def _items(b, s, e):
    """Что за предметы: {номер: (вид, тип содержимого)} и какие скрыты."""
    kinds, hidden = {}, set()
    for typ, i, end in _boxes(b, s + (8 if b[s] else 6), e):
        if typ != b"infe" or b[i] < 2:
            continue
        n, at = (struct.unpack_from(">H", b, i + 4)[0], i + 8) if b[i] == 2 else (struct.unpack_from(">I", b, i + 4)[0], i + 10)
        kind = b[at:at + 4]
        rest = b[at + 4:end].split(b"\0")
        kinds[n] = kind, rest[1] if kind == b"mime" and len(rest) > 1 else b""
        if b[i + 3] & 1:
            hidden.add(n)
    return kinds, hidden


def _places(b, s, e):
    """Где лежит каждый: {номер: (внутри idat?, [(место, сколько)])}."""
    ver, sizes, at = b[s], struct.unpack_from(">H", b, s + 4)[0], s + 6
    off, length, base, index = (sizes >> k & 15 for k in (12, 8, 4, 0))

    def num(n):
        nonlocal at
        if at + n > e:
            raise Skip(BAD)
        at += n
        return int.from_bytes(b[at - n:at], "big")
    out = {}
    for _ in range(num(4 if ver == 2 else 2)):
        item = num(4 if ver == 2 else 2)
        how = num(2) & 15 if ver else 0
        num(2)
        start, parts = num(base), []
        for _k in range(num(2)):
            if ver:
                num(index)
            a = num(off)
            parts.append((start + a, num(length)))
        if how < 2:                                      # 2 — «внутри другого предмета», такого телефоны не пишут
            out[item] = bool(how), parts
    return out


def _refs(b, s, e):
    out, w = [], 4 if b[s] else 2
    for typ, i, end in _boxes(b, s + 4, e):
        a, n = int.from_bytes(b[i:i + w], "big"), struct.unpack_from(">H", b, i + w)[0]
        i += w + 2
        if i + n * w > end:
            raise Skip(BAD)
        out.append((typ, a, [int.from_bytes(b[i + k * w:i + k * w + w], "big") for k in range(n)]))
    return out


def _props(b, s, e):
    """Свойства каждого: {номер: [(вид, содержимое)]}."""
    inside, out = {t: (i, j) for t, i, j in _boxes(b, s, e)}, {}
    every = [(t, b[i:j]) for t, i, j in _boxes(b, *inside[b"ipco"])]
    i, end = inside[b"ipma"]
    ver, wide = b[i], b[i + 3] & 1
    count, i = struct.unpack_from(">I", b, i + 4)[0], i + 8
    for _ in range(count):
        if i >= end:
            raise Skip(BAD)
        item = struct.unpack_from(">H" if ver < 1 else ">I", b, i)[0]
        i += 2 if ver < 1 else 4
        n, i = b[i], i + 1
        for _k in range(n):
            k = struct.unpack_from(">H", b, i)[0] & 0x7fff if wide else b[i] & 0x7f
            i += 2 if wide else 1
            if 0 < k <= len(every):
                out.setdefault(item, []).append(every[k - 1])
    return out


# ---------------------------------------------------------------- картинка

def _args(path):
    """Только разборщик MP4/HEIF и только этот файл: чужой «снимок» со списком адресов внутри FFmpeg никуда не поведёт."""
    return [compcore.tool("ffmpeg"), "-v", "error", "-nostdin", "-protocol_whitelist", "file,pipe", "-f", "mov", "-i", path, "-frames:v", "1"]


OUT = ["-sws_flags", "bicubic+accurate_rnd+full_chroma_int", "-pix_fmt", "rgb24", "-c:v", "ppm", "-f", "image2pipe", "-"]


def preview(path, timeout=60):
    """Снимок для экрана — байты PPM, уже повёрнутый; не вышло — b""."""
    if not compcore.tool("ffmpeg"):
        return b""
    try:
        read(path)                                       # размер — до распаковки
        out = subprocess.run(_args(path) + OUT, capture_output=True, timeout=timeout, creationflags=compcore.CREATE_NO_WINDOW, env=compcore._env())
    except (OSError, Skip, subprocess.TimeoutExpired):
        return b""
    return out.stdout if out.returncode == 0 else b""


def upright(exif):
    """EXIF с отметкой «поворачивать не надо». Меняются два байта на месте: смещения записи производителя целы."""
    if exif[:4] not in (b"II*\0", b"MM\0*"):
        return exif
    end, out = "<" if exif[:2] == b"II" else ">", bytearray(exif)
    try:
        at = struct.unpack_from(end + "I", exif, 4)[0]
        for k in range(struct.unpack_from(end + "H", exif, at)[0]):
            tag, typ, n = struct.unpack_from(end + "HHI", exif, at + 2 + k * 12)
            if (tag, typ, n) == (0x0112, 3, 1):
                struct.pack_into(end + "H", out, at + 2 + k * 12 + 8, 1)
    except struct.error:
        return exif
    return bytes(out)


def _xmp_upright(xmp):
    return re.sub(rb"(tiff:Orientation(?:=[\"']|>))[2-8]", rb"\g<1>1", xmp)


def to_jpeg(job, dst, cancel=None, gentle=False, threads=1):
    """Снимок job.path → JPEG в dst, проверенный. Нельзя — Skip."""
    import numpy as np
    from PIL import Image
    h = read(job.path)
    if "alpha" in h.extras:
        raise Skip("у снимка прозрачный фон — в JPEG он пропадёт")
    if h.nclx and h.nclx[1] in (16, 18):
        raise Skip("HDR-снимок — в JPEG цвета выцветут")
    if h.nclx and not h.icc and h.nclx[0] not in (1, 2, 5, 6):          # без профиля JPEG покажут как обычный sRGB
        raise Skip("необычные цвета — в JPEG они исказятся")
    raw = dst + ".0"
    args = _args(job.path)
    compcore._run(args[:1] + ["-threads", str(threads)] + args[1:] + OUT, cancel, gentle, dst=raw)
    with Image.open(raw, formats=("PPM",)) as im:
        if im.size != (h.width, h.height):
            raise Skip("снимок распаковался не того размера — файл не трогаю")
        im.load()
    os.remove(raw)
    ref, notes = np.asarray(im.convert("L"), dtype="float32"), []
    exif, xmp = upright(h.exif), _xmp_upright(h.xmp)
    for name, block, head in (("EXIF", exif, EXIF), ("XMP", xmp, XMP)):
        if len(block) + len(head) > APP_MAX:
            notes.append(tr("{what} не поместились", what=name))
    exif = exif if len(exif) + len(EXIF) <= APP_MAX else b""
    xmp = xmp if len(xmp) + len(XMP) <= APP_MAX else b""
    for q in QUALITIES:
        out = io.BytesIO()
        im.save(out, "JPEG", quality=q, subsampling="4:2:0", optimize=True, icc_profile=h.icc or None, exif=EXIF + exif if exif else b"")
        data = out.getvalue()
        if xmp:
            data = _add(data, 0xE1, XMP + xmp)
        with open(dst, "wb") as f:
            f.write(data)
        ok, job.score = compcore.photo_check(ref, compcore._luma(dst))
        if ok:
            break
    else:
        raise Skip("без видимых потерь не получается")
    have = [s[4:] for _m, s in compcore.jpeg_segments(data)[0]]
    if exif and EXIF + exif not in have or xmp and XMP + xmp not in have or h.icc and h.icc != _icc(have):
        raise Skip("метаданные не перенеслись — файл не трогаю")
    job.how = f"JPEG {q}"
    job.detail, job.check = tr("JPEG, качество {q}", q=q), "ssim"
    job.poorer = bool(h.extras or h.others)
    if "hdr" in h.extras:
        notes.append(tr("HDR-яркость осталась только в HEIC"))
    if "depth" in h.extras:
        notes.append(tr("карта глубины осталась только в HEIC"))
    if h.others:
        job.warn = True
        notes.append(tr("в файле есть и другие снимки: {n} — они остались в HEIC", n=h.others))
    job.note = "; ".join(notes)


def _add(data, marker, body):
    """Блок — следом за JFIF и EXIF."""
    i = 2
    while data[i] == 0xFF and data[i + 1] in (0xE0, 0xE1):
        i += 2 + int.from_bytes(data[i + 2:i + 4], "big")
    return data[:i] + bytes((0xFF, marker)) + struct.pack(">H", len(body) + 2) + body + data[i:]


def _icc(blocks):
    head = b"ICC_PROFILE\0"
    return b"".join(b[14:] for b in sorted((b for b in blocks if b.startswith(head)), key=lambda b: b[12]))
