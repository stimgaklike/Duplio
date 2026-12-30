"""Снимок HEIC «как с телефона» для проверок: плитки HEVC, поворот, цветовой профиль, EXIF, XMP, HDR-карта. Кодирует наш ffmpeg, коробки — здесь."""

import os
import struct
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import compcore  # noqa: E402


def box(typ, *parts):
    body = b"".join(parts)
    return struct.pack(">I4s", len(body) + 8, typ) + body


def full(typ, version, flags, *parts):
    return box(typ, struct.pack(">I", version << 24 | flags), *parts)


def hevc(im, vui=True, pix="yuvj420p"):
    """Картинка Pillow → (hvcC, кадр с длинами вместо стартовых кодов). Цвет — полный диапазон, как у телефонов."""
    args = [compcore.tool("ffmpeg"), "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{im.width}x{im.height}", "-i", "-",
            "-vf", "scale=out_range=full:out_color_matrix=bt601,format=yuv420p", "-frames:v", "1", "-c:v", "libkvazaar",
            "-kvazaar-params", "qp=10,preset=fast,threads=1" + (",range=pc,colormatrix=smpte170m,colorprim=bt709,transfer=bt709" if vui else ""), "-f", "hevc", "-"]
    data = subprocess.run(args, input=im.convert("RGB").tobytes(), capture_output=True, check=True, env=compcore._env()).stdout
    nals = [n.rstrip(b"\0") for n in data.replace(b"\0\0\0\1", b"\0\0\1").split(b"\0\0\1") if n]
    head = {t: [n for n in nals if n[0] >> 1 & 63 == t] for t in (32, 33, 34)}
    sps = head[33][0].replace(b"\0\0\3", b"\0\0")
    conf = b"\1" + sps[3:15] + b"\xf0\0\xfc\xfd\xf8\xf8\0\0\x0f" + bytes([3])
    for t, items in head.items():
        conf += bytes([0x80 | t]) + struct.pack(">H", len(items)) + b"".join(struct.pack(">H", len(n)) + n for n in items)
    return box(b"hvcC", conf), b"".join(struct.pack(">I", len(n)) + n for n in nals if n[0] >> 1 & 63 < 32)


def make(path, im, tile=0, rotate=0, mirror=None, icc=None, exif=None, xmp=None, gain=None, vui=True, brand=b"heic"):
    """im — как лежит в файле; rotate — четверти против часовой (irot), показывать надо повёрнутым. tile — сторона плитки, 0 — одним куском."""
    items, refs, props = [], [], []                  # [номер, вид, данные, где: 0 — mdat, 1 — idat, свойства, скрыт ли], связи

    def prop(p):
        if p not in props:
            props.append(p)
        return props.index(p) + 1

    def add(kind, data, ps=(), hidden=False, extra=b"", where=0):
        items.append((len(items) + 1, kind, data, where, list(ps), hidden, extra))
        return len(items)

    def size(w, h):
        return prop(full(b"ispe", 0, 0, struct.pack(">II", w, h)))
    look = [prop(box(b"colr", b"prof", icc))] if icc else []
    look += [prop(box(b"irot", bytes([rotate])))] if rotate else []
    look += [prop(box(b"imir", bytes([mirror])))] if mirror is not None else []
    if tile:
        cols, rows, parts = -(-im.width // tile), -(-im.height // tile), []
        for r in range(rows):
            for c in range(cols):
                conf, data = hevc(im.crop((c * tile, r * tile, (c + 1) * tile, (r + 1) * tile)), vui)
                parts.append(add(b"hvc1", data, [prop(conf), size(tile, tile)], True))
        main = add(b"grid", struct.pack(">BBBBHH", 0, 0, rows - 1, cols - 1, im.width, im.height), [size(im.width, im.height), *look], where=1)
        refs.append((b"dimg", main, parts))
    else:
        conf, data = hevc(im, vui)
        main = add(b"hvc1", data, [prop(conf), size(im.width, im.height), *look])
    if gain is not None:
        conf, data = hevc(gain, vui)
        aux = full(b"auxC", 0, 0, b"urn:com:apple:photo:2020:aux:hdrgainmap\0")
        refs.append((b"auxl", add(b"hvc1", data, [prop(conf), size(gain.width, gain.height), prop(aux)], True), [main]))
    if exif:
        refs.append((b"cdsc", add(b"Exif", struct.pack(">I", 0) + exif, hidden=True), [main]))
    if xmp:
        refs.append((b"cdsc", add(b"mime", xmp, hidden=True, extra=b"application/rdf+xml\0"), [main]))
    idat = b"".join(d for _n, _k, d, w, *_r in items if w)

    def meta(base):
        locs, at = b"", [base, 0]
        for n, _k, d, w, *_r in items:
            locs += struct.pack(">HHHHII", n, w, 0, 1, at[w], len(d))
            at[w] += len(d)
        infe = [full(b"infe", 2, int(h), struct.pack(">HH4s", n, 0, k), b"\0", x) for n, k, _d, _w, _p, h, x in items]
        ipma = [struct.pack(">HB", n, len(p)) + bytes(0x80 | i if props[i - 1][4:8] in (b"hvcC", b"irot", b"imir") else i for i in p) for n, _k, _d, _w, p, *_r in items if p]
        return full(b"meta", 0, 0, full(b"hdlr", 0, 0, b"\0\0\0\0pict" + b"\0" * 13), full(b"pitm", 0, 0, struct.pack(">H", main)),
                    full(b"iinf", 0, 0, struct.pack(">H", len(infe)), *infe),
                    full(b"iref", 0, 0, *[box(t, struct.pack(">HH", a, len(b)), *[struct.pack(">H", x) for x in b]) for t, a, b in refs]) if refs else b"",
                    box(b"iprp", box(b"ipco", *props), full(b"ipma", 0, 0, struct.pack(">I", len(ipma)), *ipma)),
                    box(b"idat", idat) if idat else b"", full(b"iloc", 1, 0, b"\x44\0", struct.pack(">H", len(items)), locs))
    head = box(b"ftyp", brand, b"\0\0\0\0mif1", brand)
    with open(path, "wb") as f:
        f.write(head + meta(len(head) + len(meta(0)) + 8) + box(b"mdat", *[d for _n, _k, d, w, *_r in items if not w]))
    return path


def picture(w=640, h=400):
    """Разные углы — видно поворот; плавные цвета — видно ошибку диапазона или матрицы."""
    from PIL import Image, ImageDraw
    im = Image.merge("RGB", [Image.linear_gradient("L").resize((w, h)), Image.linear_gradient("L").rotate(90).resize((w, h)), Image.new("L", (w, h), 90)])
    d = ImageDraw.Draw(im)
    for k, (x, y) in {"red": (0, 0), "lime": (w - 60, 0), "blue": (0, h - 60), "white": (w - 60, h - 60)}.items():
        d.rectangle((x, y, x + 60, y + 60), fill=k)
    return im
