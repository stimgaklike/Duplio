"""Сжатие фото и видео: логика без окна, чтобы её можно было проверять тестами.

Два шага. «Подготовить» — сжатые копии складываются в рабочую папку, оригиналы не трогаются;
каждая копия проверена: в строгом режиме пиксели совпадают байт в байт, в режиме «без видимых
потерь» — числом (фото — SSIM, видео — VMAF). «Заменить» — оригинал уходит в Корзину, на его место встаёт сжатый файл
с теми же датами. Расширение не меняется — кроме MOV: AV1 в MOV не записывается, ролик становится .mp4
(Job.target), метаданные переносятся блоками оригинала (convcore.carry_meta).
"""

import ctypes
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from ctypes import wintypes
from dataclasses import dataclass, field

import dupcore
from dupcore import Cancelled, _check
from i18n import tr

JPEG_EXT = {".jpg", ".jpeg", ".jfif"}
PNG_EXT = {".png"}
PHOTO_EXT = JPEG_EXT | PNG_EXT
# Контейнеры, где звук копируется как есть. MOV — с новым расширением: AV1 кладётся только в MP4.
VIDEO_EXT = {".mp4", ".m4v", ".mov", ".mkv", ".webm"}
MOV_EXT = {".mov", ".qt"}
# Видео «живого фото» iPhone: связано со снимком этим ключом; Фото Apple ищут пару по нему и по имени —
# после смены имени и формата пара распалась бы.
LIVE_KEY = "com.apple.quicktime.content.identifier"
LIVE = "видео «живого фото» — после конвертации оно отвяжется от своего снимка"

MODES = {"lossless": "Строго без потерь", "visual": "Без видимых потерь"}
KINDS = {"photo": "Фото", "video": "Видео"}
MODE_KINDS = {"lossless": {"photo"}, "visual": {"photo", "video"}}

# Меньше этого не заменяем: менять файл ради пары процентов — не стоит того.
MIN_GAIN = {"lossless": 0.02, "visual": 0.10}

# «Без видимых потерь» для фото: качество JPEG по очереди, берётся первое, что прошло проверку.
PHOTO_QUALITIES = (85, 90)
# Проверка фото — SSIM яркости блоками 8×8 на кадре, уменьшенном вдвое (так фото смотрят: целиком на экране):
# среднее и худший 1 % блоков (испорченное место — видно здесь). Плюс «пол» на полном размере против сильной
# местной порчи. На полном размере SSIM считает потерей пропажу шумового зерна сенсора: 107 снимков
# Galaxy S24 Ultra (качество 96–97) при качестве 85 — медиана 0,959, хотя при 150 % разница еле заметна;
# вдвое — минимум 0,986 / 0,964, при 100 % худший 1 % — минимум 0,833 (калибровка 6.10.2026).
PHOTO_SSIM_MEAN = 0.985
PHOTO_SSIM_LOW = 0.96
PHOTO_SSIM_FLOOR = 0.80
# Видео: AV1 (SVT-AV1). CRF — качество (меньше — лучше), preset — скорость (больше — быстрее).
# «Лестница»: CRF по очереди, берётся первый, что прошёл проверку VMAF (оценка «видно ли разницу» от Netflix;
# для 4K — модель vmaf_4k). Средний SSIM у видео почти не меняется (0,975–0,985 от CRF 24 до 36), а VMAF и
# глаз видят разницу — по SSIM не отсечь. Калибровка 7.10.2026 на роликах владельца (Galaxy S24 Ultra 4K60,
# H.264 4K, iPhone 720p), куски по 8 с: день — CRF 36 проходит (VMAF 95,3, худший 1 % 92,9, ≈ 11 % размера);
# трудная ночь — только CRF 24 (95,4 / 88,9; ≈ 78 %); владелец разницы CRF 36 с оригиналом не увидел даже
# на вырезках 100 %, при 200 % — едва (шерсть, ночное зерно чуть мягче).
VIDEO_CRFS = (36, 32, 28, 24)
VIDEO_PRESET = 8
VIDEO_VMAF_MEAN = 93.0
VIDEO_VMAF_LOW = 88.0             # худший 1 % кадров
VIDEO_VMAF_SUBSAMPLE = 4          # каждый 4-й кадр: целый 4K-ролик 23 с — 45 с вместо 100, среднее то же (94,66 / 94,69)

WORK = os.path.join(os.environ.get("LOCALAPPDATA") or tempfile.gettempdir(), "Duplio", "work")
RESERVE = 2 * 1024 ** 3          # столько места оставляем свободным на диске рабочей папки

CREATE_NO_WINDOW = 0x08000000
BELOW_NORMAL_PRIORITY_CLASS = 0x00004000
IDLE_PRIORITY_CLASS = 0x00000040


class Skip(Exception):
    """Файл не сжимаем — с понятной причиной (русский шаблон для tr)."""


# ---------------------------------------------------------------- программы-помощники

def _base():
    return getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))


def tool(name):
    """Путь к jpegtran / oxipng / ffmpeg / ffprobe из third_party или None, если их нет."""
    folder = "ffmpeg" if name in ("ffmpeg", "ffprobe") else name
    path = os.path.join(_base(), "third_party", folder, name + ".exe")
    return path if os.path.exists(path) else None


def _env():
    # jpegtran и oxipng нужна VCRUNTIME140.dll — в собранной программе она лежит в _internal.
    env = dict(os.environ)
    env["PATH"] = _base() + os.pathsep + env.get("PATH", "")
    return env


def _run(args, cancel=None, gentle=False, on_line=None, ok_codes=(0,), src=None, dst=None, cwd=None):
    """Запустить программу без окна; cancel — остановить её. Возвращает stderr; ошибка — Skip.

    src / dst — файлы, которые программа читает со входа и пишет на выход: так ей не нужно знать их
    имена (старые программы на C открывают файлы по ANSI-имени и не видят иероглифы, эмодзи, а на
    английской Windows — и кириллицу).
    """
    flags = CREATE_NO_WINDOW | (IDLE_PRIORITY_CLASS if gentle else BELOW_NORMAL_PRIORITY_CLASS)
    err_file = tempfile.TemporaryFile()
    fin = open(src, "rb") if src else None
    fout = open(dst, "wb") if dst else None
    p = None
    try:
        p = subprocess.Popen(args, stdin=fin or subprocess.DEVNULL,
                             stdout=fout or (subprocess.PIPE if on_line else subprocess.DEVNULL),
                             stderr=err_file, creationflags=flags, env=_env(), cwd=cwd)
        reader = None
        if on_line:
            def pump():
                for raw in p.stdout:
                    on_line(raw.decode("utf-8", "replace").strip())
            reader = threading.Thread(target=pump, daemon=True)
            reader.start()
        while True:
            try:
                p.wait(0.2)
                break
            except subprocess.TimeoutExpired:
                if cancel is not None and cancel.is_set():
                    p.kill()
                    p.wait()
                    if reader:
                        reader.join(5)         # поток дочитает до конца — потом его канал закроется
                    raise Cancelled
        if reader:
            reader.join(5)
        err_file.seek(0)
        err = err_file.read().decode("utf-8", "replace")
    finally:
        err_file.close()
        for f in (fin, fout, p and p.stdout):
            if f:
                f.close()
    if p.returncode not in ok_codes:
        last = err.strip().splitlines()[-1] if err.strip() else tr("код {n}", n=p.returncode)
        raise Skip(f"{os.path.basename(args[0])}: {last[:200]}")
    return err


# ---------------------------------------------------------------- файлы и задания

@dataclass(slots=True)
class Job:
    path: str
    size: int
    mtime: float
    out: str = ""             # готовый уменьшенный файл в рабочей папке
    new_size: int = 0
    how: str = ""             # что сделано: «перепаковка», «качество 85», «AV1»
    check: str = ""           # чем проверено: "pixels" — пиксели совпали; "ssim" — по числу score
    score: float = 0.0
    skip: str = ""            # почему не сжали
    target: str = ""          # новое имя после замены (конвертация: .MOV → .MP4); "" — имя прежнее
    note: str = ""            # что не перенеслось (служебные дорожки и т. п.)
    detail: str = ""          # подробнее, чем how (под превью): чем кодировалось, что со звуком
    warn: bool = False        # стоит обратить внимание (уже пересжимали, кадр уменьшен, стал больше) — жёлтым
    poorer: bool = False      # часть снимка (HDR-яркость, глубина) есть только в оригинале
    resized: bool = False     # кадр уменьшен — оригинал в полном размере стоит сохранить
    keep: bool = False        # новый файл — рядом, оригинал остаётся («Оставить оригиналы», «Только звук»)

    @property
    def kind(self):
        ext = os.path.splitext(self.path)[1].lower()
        return "video" if ext in dupcore.VIDEO_EXT else "png" if ext in PNG_EXT else "jpeg"

    @property
    def is_video(self):
        return self.kind == "video"

    @property
    def is_image(self):
        return not self.is_video

    @property
    def saved(self):
        return self.size - self.new_size if self.out else 0


@dataclass
class PrepResult:
    jobs: list = field(default_factory=list)       # все найденные файлы
    files_seen: int = 0
    bytes_seen: int = 0
    cloud_skipped: int = 0
    errors: list = field(default_factory=list)     # (путь, текст) — папки и файлы, которые не прочитались
    cancelled: bool = False
    no_space: bool = False
    unsupported: int = 0                           # перетащенные файлы, которые программа не сжимает


def wanted_ext(kinds):
    exts = set()
    if "photo" in kinds:
        exts |= PHOTO_EXT
    if "video" in kinds:
        exts |= VIDEO_EXT
    return exts


def missing_tools(kinds, mode):
    """Каких программ не хватает для выбранного (в сборке есть все; из исходников — после fetch_tools)."""
    need = []
    if "photo" in kinds:
        need += ["jpegtran", "oxipng"] if mode == "lossless" else ["oxipng"]
    if "video" in kinds and mode == "visual":
        need += ["ffmpeg", "ffprobe"]
    return [n for n in need if not tool(n)]


def target_for(path, ext, taken=()):
    """Имя нового файла рядом с оригиналом: то же имя, новое расширение (регистр — как у старого);
    занято на диске или другим файлом этой же подготовки — «имя (2).mp4»."""
    stem, old = os.path.splitext(path)
    ext = ext.upper() if old.isupper() else ext
    cand, n = stem + ext, 2
    while os.path.lexists(cand) or os.path.normcase(cand) in taken:
        cand, n = f"{stem} ({n}){ext}", n + 1
    return cand


def _work_name(path, work=None, name=None):
    h = hashlib.blake2b(os.path.normcase(os.path.abspath(path)).encode("utf-8"), digest_size=6).hexdigest()
    return os.path.join(work or WORK, f"{h}_{name or os.path.basename(path)}")


def clean_work():
    shutil.rmtree(WORK, ignore_errors=True)


def free_space(path):
    try:
        return shutil.disk_usage(path).free
    except OSError:
        return None


# ---------------------------------------------------------------- проверка: пиксели и SSIM

def _decode(path):
    from PySide6.QtGui import QImage

    import pictures
    r = pictures.reader(path)
    if r is None:
        return QImage()
    r.setAutoTransform(False)            # сравниваем данные файла, а не то, как его повернёт просмотрщик
    img = r.read()
    return img if not img.isNull() else QImage()


def _wide_formats():
    from PySide6.QtGui import QImage
    names = ("Format_Grayscale16", "Format_RGBX64", "Format_RGBA64", "Format_RGBA64_Premultiplied",
             "Format_BGR30", "Format_A2BGR30_Premultiplied", "Format_RGB30", "Format_A2RGB30_Premultiplied",
             "Format_RGBX16FPx4", "Format_RGBA16FPx4", "Format_RGBA16FPx4_Premultiplied",
             "Format_RGBX32FPx4", "Format_RGBA32FPx4", "Format_RGBA32FPx4_Premultiplied")
    return {getattr(QImage, n) for n in names if hasattr(QImage, n)}


def same_pixels(a, b):
    """Пиксели двух картинок совпадают байт в байт (после приведения к одному формату).

    Формат — без предумножения альфы: иначе цвет под полностью прозрачными точками не сравнивался бы.
    Больше 8 бит на канал — сравниваем в 16 битах, чтобы не потерять разницу при приведении.
    """
    import numpy as np
    from PySide6.QtGui import QImage
    ia, ib = _decode(a), _decode(b)
    if ia.isNull() or ib.isNull() or ia.size() != ib.size():
        return False
    wide = _wide_formats()
    fmt = QImage.Format_RGBA64 if ia.format() in wide or ib.format() in wide else QImage.Format_ARGB32
    ia, ib = ia.convertToFormat(fmt), ib.convertToFormat(fmt)
    row = ia.width() * (8 if fmt == QImage.Format_RGBA64 else 4)
    va = np.frombuffer(ia.constBits(), np.uint8).reshape(ia.height(), ia.bytesPerLine())[:, :row]
    vb = np.frombuffer(ib.constBits(), np.uint8).reshape(ib.height(), ib.bytesPerLine())[:, :row]
    return bool(np.array_equal(va, vb))


PIL_ONLY = ("JPEG",)                 # MPO он из JPEG сделает сам. Pillow узнаёт формат по содержимому: EPS под видом «фото.jpg» он отдал бы посторонней программе


def _luma(path):
    import numpy as np
    from PIL import Image
    with Image.open(path, formats=PIL_ONLY) as im:
        return np.asarray(im.convert("L"), dtype=np.float32)


def half(a):
    """Яркость, уменьшенная вдвое усреднением 2×2."""
    h, w = a.shape[0] // 2 * 2, a.shape[1] // 2 * 2
    return a[:h, :w].reshape(h // 2, 2, w // 2, 2).mean((1, 3))


def photo_check(ref, cur):
    """(прошло ли, SSIM вдвое — среднее) для яркости оригинала ref и сжатого cur."""
    mean, low = ssim(half(ref), half(cur))
    _, floor = ssim(ref, cur)
    return mean >= PHOTO_SSIM_MEAN and low >= PHOTO_SSIM_LOW and floor >= PHOTO_SSIM_FLOOR, mean


def ssim(a, b, block=8):
    """SSIM по яркости блоками block×block: (среднее, худший 1 % блоков). a, b — массивы одного размера."""
    import numpy as np
    if a.shape != b.shape:
        return 0.0, 0.0
    h, w = (a.shape[0] // block) * block, (a.shape[1] // block) * block
    if not h or not w:
        return (1.0, 1.0) if np.array_equal(a, b) else (0.0, 0.0)
    c1, c2 = (0.01 * 255) ** 2, (0.03 * 255) ** 2
    parts = []
    step = block * 64                         # полосами: на 50 Мп не съедаем гигабайты памяти
    for y in range(0, h, step):
        x = a[y:min(y + step, h), :w].reshape(-1, block, w // block, block).astype(np.float64)
        z = b[y:min(y + step, h), :w].reshape(-1, block, w // block, block).astype(np.float64)
        mx, mz = x.mean((1, 3)), z.mean((1, 3))
        vx = (x * x).mean((1, 3)) - mx * mx
        vz = (z * z).mean((1, 3)) - mz * mz
        cov = (x * z).mean((1, 3)) - mx * mz
        parts.append(((2 * mx * mz + c1) * (2 * cov + c2) / ((mx * mx + mz * mz + c1) * (vx + vz + c2))).ravel())
    s = np.concatenate(parts)
    return float(s.mean()), float(np.percentile(s, 1))


# ---------------------------------------------------------------- JPEG: служебные блоки

def jpeg_segments(data):
    """Блоки JPEG до начала сжатых данных: [(маркер, байты блока целиком)], и смещение SOS."""
    if data[:2] != b"\xff\xd8":
        raise Skip("файл не похож на JPEG")
    out, i = [], 2
    while i + 4 <= len(data):
        if data[i] != 0xFF:
            raise Skip("испорченный JPEG")
        marker = data[i + 1]
        if marker == 0xFF:                    # заполнитель
            i += 1
            continue
        if marker == 0xDA:                    # SOS — дальше сжатые данные
            return out, i
        n = int.from_bytes(data[i + 2:i + 4], "big")
        out.append((marker, data[i:i + 2 + n]))
        i += 2 + n
    raise Skip("испорченный JPEG")


def jpeg_tail(data):
    """Байты после конца основной картинки JPEG (после её EOI); b"", если там пусто или одни нули.

    Там телефоны хранят карту яркости Ultra HDR, второй снимок (MPO), видео «живого фото», служебную
    запись Samsung (SEF: время съёмки в UTC и т. п.). jpegtran и пересжатие хвост выбрасывают — а пиксели
    основного кадра при этом совпадают, и проверка этого не видит. Не разобрался в файле — b"": дальше
    решит проверка пикселей.
    """
    try:
        _, i = jpeg_segments(data)
    except Skip:
        return b""
    n = len(data)
    while i + 4 <= n:                         # i — на маркере после заголовков
        marker = data[i + 1]
        if marker == 0xD9:                    # EOI — конец основной картинки
            tail = data[i + 2:]
            return tail if tail.strip(b"\x00") else b""
        if 0xD0 <= marker <= 0xD7 or marker in (0x01, 0xFF):
            i += 2 if marker != 0xFF else 1
        else:
            i += 2 + int.from_bytes(data[i + 2:i + 4], "big")
        if marker == 0xDA or 0xD0 <= marker <= 0xD7:
            # сжатые данные: идём до следующего маркера (FF00 — байт данных, FFD0–FFD7 — перезапуск)
            while i + 1 < n and not (data[i] == 0xFF and data[i + 1] not in (0x00, 0xFF)):
                i += 1
        while i + 1 < n and data[i] == 0xFF and data[i + 1] == 0xFF:    # заполнители
            i += 1
    return b""


# Вторая картинка (Ultra HDR, MPO) или видео («живое фото») в хвосте: их положение записано смещениями
# от начала файла — после пересжатия основного кадра они указывали бы мимо. Такие файлы не трогаем.
FOREIGN_TAIL = (b"\xff\xd8\xff", b"ftyp")
ATTACHED = "к снимку приложены HDR-карта, второй снимок или видео «живого фото» — их бы потерять"


META = set(range(0xE0, 0xEE)) | {0xEF, 0xFE}    # APP0–APP13, APP15, COM; APP14 (Adobe) — от кодировщика


def with_meta(new, orig):
    """Новый JPEG со всеми служебными блоками оригинала (EXIF, ICC, XMP, IPTC, комментарии) — байт в байт."""
    o_segs, _ = jpeg_segments(orig)
    n_segs, sos = jpeg_segments(new)
    keep = [s for m, s in o_segs if m in META]
    rest = [s for m, s in n_segs if m not in META]
    return b"\xff\xd8" + b"".join(keep) + b"".join(rest) + new[sos:]


_STD_LUMA = [16, 11, 10, 16, 24, 40, 51, 61, 12, 12, 14, 19, 26, 58, 60, 55, 14, 13, 16, 24, 40, 57, 69, 56,
             14, 17, 22, 29, 51, 87, 80, 62, 18, 22, 37, 56, 68, 109, 103, 77, 24, 35, 55, 64, 81, 104, 113, 92,
             49, 64, 78, 87, 103, 121, 120, 101, 72, 92, 95, 98, 112, 100, 103, 99]


_STD_CHROMA = [17, 18, 24, 47, 99, 99, 99, 99, 18, 21, 26, 66, 99, 99, 99, 99, 24, 26, 56, 99, 99, 99, 99, 99,
               47, 66, 99, 99, 99, 99, 99, 99] + [99] * 32
# Качество не выше этого у стандартной таблицы — снимок уже пересохраняла программа (Duplio сам пишет 85 и 90).
SOFTWARE_MAX_Q = 90


def _ijg(table, q):
    s = 5000 // q if q < 50 else 200 - 2 * q
    return [min(255, max(1, (v * s + 50) // 100)) for v in table]


def software_quality(im):
    """Качество, если таблицы сжатия JPEG — стандартные из libjpeg (так сохраняют программы: Pillow, редакторы,
    мессенджеры и сам Duplio), иначе None (камеры телефонов пишут свои таблицы: у владельца — 102 из 102
    снимков Samsung). Без памяти о сжатых файлах: почерк программы виден в самом файле."""
    try:
        tables = [list(im.quantization[i]) for i in sorted(im.quantization)[:2]]
    except (AttributeError, KeyError, TypeError):
        return None
    if not tables or any(len(t) != 64 for t in tables):
        return None
    for q in range(1, 101):                     # Pillow отдаёт таблицы в обычном порядке (проверено поломкой)
        if tables == [_ijg(_STD_LUMA, q), _ijg(_STD_CHROMA, q)][:len(tables)]:
            return q
    return None


def jpeg_quality(im):
    """Примерное качество, с которым снят JPEG (по таблице яркости), или None."""
    try:
        table = list(im.quantization[0])
    except (AttributeError, KeyError, IndexError, TypeError):
        return None
    if len(table) != 64:
        return None
    # Порядок значений в таблице и эталоне может различаться (зигзаг), но среднее отношение от него не зависит.
    scale = 100.0 * sum(table) / sum(_STD_LUMA)
    q = (200 - scale) / 2 if scale <= 100 else 5000 / scale
    return max(1, min(100, round(q)))


# ---------------------------------------------------------------- сжатие одного файла

def _jpeg_lossless(job, dst, cancel, gentle):
    best = None
    for i, extra in enumerate((["-optimize"], ["-optimize", "-progressive"])):
        out = f"{dst}.{i}"
        # Код 2 — предупреждение («лишние байты» и т. п., частое у камер): файл всё равно собран,
        # а совпадение пикселей проверяется после.
        _run([tool("jpegtran"), "-copy", "all", *extra], cancel, gentle, ok_codes=(0, 2), src=job.path, dst=out)
        if not os.path.exists(out) or not os.path.getsize(out):
            raise Skip("jpegtran не собрал файл")
        if best is None or os.path.getsize(out) < os.path.getsize(best[0]):
            if best:
                os.remove(best[0])
            best = (out, tr("перепаковка (progressive)") if i else tr("перепаковка"))
        else:
            os.remove(out)
    os.replace(best[0], dst)
    job.how = best[1]


def _png(job, dst, cancel, gentle, threads):
    # --strip none: все служебные блоки (цветовой профиль, тексты, EXIF) остаются; -a не ставим —
    # цвет под прозрачными точками не меняется, и проверка пикселей это подтверждает.
    _run([tool("oxipng"), "-o", "2", "--strip", "none", "-t", str(threads), "-q", "--out", dst, job.path],
         cancel, gentle)
    job.how = tr("перепаковка PNG")


def _jpeg_visual(job, dst):
    from PIL import Image, JpegImagePlugin
    with open(job.path, "rb") as f:
        orig = f.read()
    with Image.open(job.path, formats=PIL_ONLY) as im:
        if im.mode not in ("RGB", "L"):                 # CMYK и прочее — редкость, а цвета легко исказить
            raise Skip("необычный JPEG — не трогаю")
        src_q = jpeg_quality(im)
        soft_q = software_quality(im)
        if soft_q is not None and soft_q <= SOFTWARE_MAX_Q and any(q < soft_q for q in PHOTO_QUALITIES):
            # Без этого снимок, сжатый до 90 (или пересохранённый мессенджером), сжимался бы ещё раз до 85 —
            # а проверка сравнивала бы с уже сжатым, и потери двух проходов складывались бы.
            raise Skip(tr("снимок уже пересохраняла программа (качество {q}) — повторное сжатие добавит потери",
                          q=soft_q))
        sampling = JpegImagePlugin.get_sampling(im)
        im.load()
        ref = __import__("numpy").asarray(im.convert("L"), dtype="float32")
        tried = False
        for q in PHOTO_QUALITIES:
            if src_q is not None and q >= src_q:       # снят с тем же качеством или хуже — выигрыша не будет
                continue
            tried = True
            tmp = dst + ".enc"
            im.save(tmp, "JPEG", quality=q, optimize=True, progressive=True,
                    subsampling=sampling if sampling in (0, 1, 2) else 2)
            with open(tmp, "rb") as f:
                data = with_meta(f.read(), orig)
            os.remove(tmp)
            with open(dst, "wb") as f:
                f.write(data)
            ok, mean = photo_check(ref, _luma(dst))
            if ok:
                job.how, job.check, job.score = tr("JPEG, качество {q}", q=q), "ssim", mean
                return
            job.score = mean
        if not tried:
            raise Skip("уже сжат сильно — дальше будут видны потери")
        os.remove(dst)
        raise Skip("без видимых потерь не сжимается")


def probe(path):
    out = subprocess.run([tool("ffprobe"), "-v", "error", "-print_format", "json", "-show_streams", "-show_format",
                          path], capture_output=True, creationflags=CREATE_NO_WINDOW, env=_env())
    if out.returncode != 0:
        raise Skip("видео не открывается")
    return json.loads(out.stdout.decode("utf-8", "replace") or "{}")


def _video_stream(info):
    for s in info.get("streams", []):
        if s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic"):
            return s
    return None


def _video(job, dst, cancel, gentle, threads, on_part):
    info = probe(job.path)
    v = _video_stream(info)
    if not v:
        raise Skip("в файле нет видео")
    if v.get("codec_name") == "av1":
        raise Skip("уже в AV1")
    if LIVE_KEY in (info.get("format", {}).get("tags") or {}):
        raise Skip(LIVE)
    if v.get("color_transfer") in ("smpte2084", "arib-std-b67") or any(
            "DOVI" in str(sd.get("side_data_type", "")).upper() for sd in v.get("side_data_list", [])):
        raise Skip("HDR-видео — не трогаю, чтобы не испортить цвета")
    try:
        duration = float(info.get("format", {}).get("duration") or v.get("duration") or 0)
    except ValueError:
        duration = 0
    deep = "10" in v.get("pix_fmt", "") or "12" in v.get("pix_fmt", "") or int(v.get("bits_per_raw_sample") or 8) > 8
    ext = os.path.splitext(job.path)[1].lower()
    n_audio = sum(s.get("codec_type") == "audio" for s in info.get("streams", []))
    four_k = int(v.get("width") or 0) * int(v.get("height") or 0) >= 0.9 * 3840 * 2160
    steps = len(VIDEO_CRFS)
    for step, crf in enumerate(VIDEO_CRFS):
        args = [tool("ffmpeg"), "-hide_banner", "-nostdin", "-y", *hwdec(), "-i", job.path,
                "-map", "0:V:0", "-map", "0:a?", "-map_metadata", "0", "-map_chapters", "0",
                "-c:v", "libsvtav1", "-crf", str(crf), "-preset", str(VIDEO_PRESET),
                "-svtav1-params", f"lp={threads}",
                "-pix_fmt", "yuv420p10le" if deep else "yuv420p", "-c:a", "copy",
                # Телефоны снимают с переменной частотой (ночью Galaxy пропускает кадры: шаг от 1/60 до 1/10 с).
                # Без этого кадры ложатся на ровную сетку 1/60: движение дёргается, звук расходится, а
                # проверка сравнивает кадры со сдвигом и бракует хороший ролик (ночной 4K60 — SSIM 0,930 вместо 0,982).
                "-fps_mode", "passthrough", "-enc_time_base", "demux"]
        if ext in MOV_EXT:
            pass            # moov — в конце: туда carry_meta кладёт метаданные оригинала, не сдвигая видео
        elif ext in (".mp4", ".m4v"):
            args += ["-movflags", "+faststart+use_metadata_tags"]
        args += ["-progress", "pipe:1", "-nostats", dst]

        def line(s, step=step):
            if s.startswith("out_time_us=") and duration > 0:
                try:
                    f = min(1.0, int(s.split("=", 1)[1]) / 1e6 / duration)
                    on_part((step + f * 0.6) / steps)
                except ValueError:
                    pass
        _run(args, cancel, gentle, on_line=line)
        new = probe(dst)
        nv = _video_stream(new)
        try:
            new_dur = float(new.get("format", {}).get("duration") or 0)
        except ValueError:
            new_dur = 0
        n_audio_new = sum(s.get("codec_type") == "audio" for s in new.get("streams", []))
        if not nv or n_audio != n_audio_new or (duration and abs(new_dur - duration) > max(0.5, duration * 0.01)):
            raise Skip("после сжатия видео не сходится с оригиналом (длина или звук)")
        if not same_timing(job.path, dst):
            raise Skip("после сжатия кадры сдвинулись по времени — файл не трогаю")
        if os.path.getsize(dst) > job.size * (1 - MIN_GAIN["visual"]):
            raise Skip("почти не уменьшился")         # ступени ниже дадут файл ещё больше — дальше не пробуем
        mean, low = video_vmaf(job.path, dst, four_k, cancel, gentle, threads)
        job.score = mean
        on_part((step + 1) / steps)
        if mean >= VIDEO_VMAF_MEAN and low >= VIDEO_VMAF_LOW:
            if ext in MOV_EXT:
                import convcore                # convcore сам опирается на compcore — берём при вызове
                convcore.carry_meta(job.path, dst)
                if convcore._tags(probe(dst)) != convcore._tags(info):
                    raise Skip("после сжатия не перенеслись метаданные")
            on_part(1.0)
            job.how, job.check = tr("AV1, качество CRF {crf}", crf=crf), "vmaf"
            return
    raise Skip("без видимых потерь не сжимается")


def frame_times(path):
    """Время показа каждого кадра видео (по пакетам — без распаковки, быстро), по порядку."""
    out = subprocess.run([tool("ffprobe"), "-v", "error", "-select_streams", "V:0", "-show_entries", "packet=pts_time",
                          "-of", "csv=p=0", path], capture_output=True, creationflags=CREATE_NO_WINDOW, env=_env())
    times = []
    for x in out.stdout.decode("utf-8", "replace").split():
        try:
            times.append(float(x.strip(",")))
        except ValueError:
            pass
    return sorted(times)


def same_timing(a, b, tolerance=0.002):
    """У сжатого столько же кадров, и каждый показывается в то же время, что в оригинале (± 2 мс)."""
    ta, tb = frame_times(a), frame_times(b)
    if not ta or len(ta) != len(tb):
        return False
    a0, b0 = ta[0], tb[0]
    return all(abs((x - a0) - (y - b0)) <= tolerance for x, y in zip(ta, tb))


_hwdec = []


def hwdec():
    """["-hwaccel", "cuda"], если есть видеокарта NVIDIA (проверка — раз за запуск), иначе [].

    Распаковку 4K HEVC делает процессор, и это узкое место: на ночном ролике Galaxy 24 с кодирование шло 26,7 с,
    сравнение VMAF — 28,9 с; с распаковкой на видеокарте — 6,0 и 8,6 с, VMAF тот же до знака (95,312345).
    Кодек, который видеокарта не распакует, ffmpeg распакует процессором сам.
    """
    if not _hwdec:
        try:
            r = subprocess.run([tool("ffmpeg"), "-v", "error", "-init_hw_device", "cuda=cu", "-f", "lavfi", "-i",
                                "nullsrc=size=64x64:duration=0.04", "-f", "null", "-"], capture_output=True, timeout=30,
                               creationflags=CREATE_NO_WINDOW, env=_env())
            _hwdec.append(["-hwaccel", "cuda"] if r.returncode == 0 else [])
        except (OSError, subprocess.TimeoutExpired):
            _hwdec.append([])
    return list(_hwdec[0])


def video_vmaf(orig, new, four_k=False, cancel=None, gentle=False, threads=4, ref_filter="", by_order=False):
    """VMAF сжатого видео против оригинала по каждому VIDEO_VMAF_SUBSAMPLE-му кадру: (среднее, худший 1 %).

    ref_filter — то же, что сделали с картинкой при кодировании (уменьшение, деинтерлейс), чтобы сравнивать
    только потери сжатия. by_order — пары кадров по порядку, а не по времени: в MKV/WebM время округлено до
    миллисекунды, и при переменной частоте кадров пары по времени съезжают на соседний кадр (худший 1 % — 17).

    Журнал libvmaf пишет по ANSI-имени (кириллица превращается в «РґРµРЅСЊ»), поэтому имя — латиницей,
    а папка задаётся рабочей (cwd).
    """
    folder = os.path.dirname(os.path.abspath(new))
    log = f"vmaf_{os.getpid()}_{threading.get_ident()}.json"
    model = "vmaf_4k_v0.6.1" if four_k else "vmaf_v0.6.1"
    pts = "settb=1,setpts=N" if by_order else "setpts=PTS-STARTPTS"     # единица времени одна у обоих
    try:
        _run([tool("ffmpeg"), "-hide_banner", "-nostdin", *hwdec(), "-i", new, *hwdec(), "-i", orig, "-lavfi",
              f"[0:V:0]{pts}[d];[1:V:0]{ref_filter + ',' if ref_filter else ''}{pts}[r];"
              f"[d][r]libvmaf=model=version={model}:n_threads={threads}:n_subsample={VIDEO_VMAF_SUBSAMPLE}:"
              f"log_fmt=json:log_path={log}", "-f", "null", "-"], cancel, gentle, cwd=folder)
        with open(os.path.join(folder, log), encoding="utf-8") as f:
            data = json.load(f)
        frames = sorted(fr["metrics"]["vmaf"] for fr in data["frames"])
        return float(data["pooled_metrics"]["vmaf"]["mean"]), frames[len(frames) // 100]
    except (OSError, ValueError, KeyError, IndexError):
        raise Skip("не удалось сравнить видео с оригиналом")
    finally:
        try:
            os.remove(os.path.join(folder, log))
        except OSError:
            pass


def prepare_one(job, mode, cancel=None, gentle=False, threads=1, on_part=lambda f: None, taken=None, lock=None):
    """Сжать один файл в рабочую папку и проверить. Успех — job.out (и job.target у MOV); нет — job.skip."""
    os.makedirs(WORK, exist_ok=True)
    target = ""
    taken = taken if taken is not None else set()
    lock = lock or threading.Lock()
    if job.is_video and os.path.splitext(job.path)[1].lower() in MOV_EXT:
        with lock:                        # два «IMG_1.mov» и «IMG_1.qt» не получат одно имя
            target = target_for(job.path, ".mp4", taken)
            taken.add(os.path.normcase(target))
    dst = _work_name(job.path, name=os.path.basename(target) if target else None)
    try:
        st = os.stat(job.path)
        if st.st_size != job.size or st.st_mtime != job.mtime:
            raise Skip("файл изменился")
        if st.st_file_attributes & 0x1:                   # «только чтение» — значит, кто-то его бережёт
            raise Skip("файл только для чтения")
        kind = job.kind
        tail = b""
        if kind == "jpeg":
            with open(job.path, "rb") as f:
                data = f.read()
            tail = jpeg_tail(data)
            # MPO и Ultra HDR тоже здесь: их вторая картинка всегда лежит в хвосте.
            if any(sig in tail for sig in FOREIGN_TAIL):
                raise Skip(ATTACHED)
        if kind == "png":
            _png(job, dst, cancel, gentle, threads)
        elif kind == "jpeg" and mode == "lossless":
            _jpeg_lossless(job, dst, cancel, gentle)
        elif kind == "jpeg":
            _jpeg_visual(job, dst)
        else:
            _video(job, dst, cancel, gentle, threads, on_part)
        if tail:
            # Служебная запись Samsung (SEF) отсчитывает свои смещения от конца файла — переносим как есть.
            with open(dst, "ab") as f:
                f.write(tail)
            with open(dst, "rb") as f:
                if jpeg_tail(f.read()) != tail:
                    raise Skip("служебные данные в конце снимка не перенеслись — файл не трогаю")
        if kind == "png" or (kind == "jpeg" and mode == "lossless"):
            if not same_pixels(job.path, dst):
                raise Skip("после пересборки пиксели не совпали — файл не трогаю")
            job.check = "pixels"
        new_size = os.path.getsize(dst)
        if new_size > job.size * (1 - MIN_GAIN[mode]):
            raise Skip("почти не уменьшился")
        job.out, job.new_size, job.target = dst, new_size, target
    except Cancelled:
        _drop(dst)
        raise
    except Skip as e:
        _drop(dst)
        job.skip = str(e)
    except OSError as e:
        _drop(dst)
        job.skip = e.strerror or str(e)
    except Exception as e:                                # чужой файл не должен ронять всю подготовку
        _drop(dst)
        job.skip = f"{type(e).__name__}: {e}"
    if job.skip and target:
        with lock:
            taken.discard(os.path.normcase(target))
    return job


def _drop(path):
    for p in (path, path + ".enc", path + ".0", path + ".1"):
        try:
            os.remove(p)
        except OSError:
            pass


# ---------------------------------------------------------------- подготовка целой папки

LOAD = {
    # уровень: (фоновый приоритет, потоков для фото, потоков кодировщика видео)
    "gentle": (True, 1, 2),
    "normal": (False, 2, max(2, (os.cpu_count() or 4) // 2)),
    "fast": (False, max(2, (os.cpu_count() or 4) // 2), os.cpu_count() or 4),
}


def gather(items, exts, cancel=None, errors=None, cloud=None, on_file=None):
    """Файлы для сжатия из перетащенного: папки обходятся целиком, файлы берутся как есть.

    Возвращает (MediaFile[], сколько файлов не того типа). Тот же файл дважды не берётся; ссылки,
    облачные заглушки и пустые файлы — как при обходе папки.
    """
    out, seen, unsupported = [], set(), 0
    for item in items:
        if os.path.isdir(item):
            found = dupcore.collect(item, cancel, errors, take=lambda e: e in exts, cloud=cloud,
                                    on_file=on_file and (lambda n, base=len(out): on_file(base + n)))
        else:
            if os.path.splitext(item)[1].lower() not in exts:
                unsupported += 1
                continue
            if dupcore._is_link(item):
                continue
            try:
                st = os.stat(item)
            except OSError as e:
                if errors is not None:
                    errors.append((item, e.strerror or str(e)))
                continue
            if dupcore.is_cloud_only(st):
                if cloud is not None:
                    cloud.append(item)
                continue
            found = [dupcore.MediaFile(item, st.st_size, st.st_mtime)]
        for m in found:
            key = os.path.normcase(os.path.abspath(m.path))
            if key not in seen:
                seen.add(key)
                out.append(m)
        if on_file:
            on_file(len(out))
    return out, unsupported


def prepare(root, kinds, mode, progress=None, cancel=None, load="normal", on_job=None):
    """Найти файлы и подготовить сжатые копии. root — папка или список перетащенных файлов и папок.

    progress(сделано_байт, всего_байт, сделано_файлов, всего_файлов, имя_текущего) — из потока подготовки.
    on_job(job) — сразу, как файл готов (сжат или пропущен).
    Фото идут первыми (они быстрые), видео — от больших к маленьким.
    """
    kinds = set(kinds) & MODE_KINDS[mode]
    clean_work()
    taken, lock = set(), threading.Lock()

    def one(job, cancel, gentle, threads, on_part):
        prepare_one(job, mode, cancel, gentle, threads, on_part, taken, lock)
    return run_jobs(root, wanted_ext(kinds), one, WORK, progress, cancel, load, on_job)


def run_jobs(root, exts, one, work, progress=None, cancel=None, load="normal", on_job=None):
    """Обойти root (папка или список перетащенного) и сделать one(job, cancel, gentle, threads, on_part)
    с каждым файлом нужного типа. Общая часть «Сжатия» и «Конвертации»; work — их рабочая папка
    (по месту на её диске подготовка останавливается сама).
    """
    progress = progress or (lambda *a: None)
    gentle, photo_workers, enc_threads = LOAD[load]
    if gentle:
        dupcore.background_mode()
    res = PrepResult()
    try:
        cloud = []
        if isinstance(root, (list, tuple)):
            files, res.unsupported = gather(root, exts, cancel, res.errors, cloud,
                                            on_file=lambda n: progress(0, 0, 0, n, ""))
        else:
            files = dupcore.collect(root, cancel, res.errors, take=lambda e: e in exts, cloud=cloud,
                                    on_file=lambda n: progress(0, 0, 0, n, ""))
        res.cloud_skipped = len(cloud)
        jobs = [Job(m.path, m.size, m.mtime) for m in files if m.size > 0]
        jobs.sort(key=lambda j: (j.is_video, -j.size if j.is_video else j.path.lower()))
        res.jobs = jobs
        res.files_seen, res.bytes_seen = len(jobs), sum(j.size for j in jobs)
        total = res.bytes_seen
        lock = threading.Lock()
        state = {"bytes": 0, "files": 0}

        def finished(job):
            with lock:
                state["bytes"] += job.size
                state["files"] += 1
                progress(state["bytes"], total, state["files"], len(jobs), "")
            if on_job:
                on_job(job)

        def room(job):
            free = free_space(os.path.dirname(work) if os.path.isdir(os.path.dirname(work)) else work)
            return free is None or free > RESERVE + job.size

        photos = [j for j in jobs if not j.is_video]
        videos = [j for j in jobs if j.is_video]
        progress(0, total, 0, len(jobs), "")

        def one_photo(job):
            _check(cancel)
            if not room(job):
                res.no_space = True
                raise Cancelled
            one(job, cancel, gentle, 1 if photo_workers > 1 else 2, lambda f: None)
            finished(job)

        if photo_workers > 1:
            init = dupcore.background_mode if gentle else None
            with ThreadPoolExecutor(photo_workers, initializer=init) as ex:
                futures = [ex.submit(one_photo, j) for j in photos]
                try:
                    for f in futures:
                        f.result()                    # Cancelled из потока поднимется здесь
                except Cancelled:
                    for f in futures:
                        f.cancel()
                    raise
        else:
            for j in photos:
                one_photo(j)

        for job in videos:
            _check(cancel)
            if not room(job):
                res.no_space = True
                raise Cancelled
            base = state["bytes"]

            def part(f, base=base, job=job):
                progress(base + int(job.size * f), total, state["files"], len(jobs), os.path.basename(job.path))
            part(0)
            one(job, cancel, gentle, enc_threads, part)
            finished(job)
    except Cancelled:
        res.cancelled = True
    return res


# ---------------------------------------------------------------- замена

def _filetime(ns):
    v = ns // 100 + 116444736000000000
    return wintypes.FILETIME(v & 0xFFFFFFFF, v >> 32)


_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.CreateFileW.restype = wintypes.HANDLE
_k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                             wintypes.DWORD, wintypes.HANDLE]
_k32.SetFileTime.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 3
_k32.CloseHandle.argtypes = [wintypes.HANDLE]
INVALID_HANDLE = wintypes.HANDLE(-1).value


def set_times(path, birth_ns, atime_ns, mtime_ns):
    """Даты создания, доступа и изменения файла — как были у оригинала."""
    # FILE_WRITE_ATTRIBUTES, общий доступ на всё, OPEN_EXISTING, FILE_FLAG_BACKUP_SEMANTICS
    h = _k32.CreateFileW(path, 0x100, 7, None, 3, 0x02000000, None)
    if h is None or h == INVALID_HANDLE:
        raise OSError(ctypes.get_last_error(), "не удалось открыть файл, чтобы поставить даты", path)
    try:
        if not _k32.SetFileTime(h, ctypes.byref(_filetime(birth_ns)), ctypes.byref(_filetime(atime_ns)),
                                ctypes.byref(_filetime(mtime_ns))):
            raise OSError(ctypes.get_last_error(), "не удалось поставить даты", path)
    finally:
        _k32.CloseHandle(h)


def _blake(path):
    h = hashlib.blake2b(digest_size=32)
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.digest()


def _final(j):
    """Куда встанет новый файл: Job.target или на место оригинала (у «Метаданных» — всегда на место)."""
    return getattr(j, "target", "") or j.path


def check_before_replace(jobs):
    """Что можно заменять прямо сейчас: оригинал не менялся, сжатая копия на месте. (можно, проблемы)."""
    ok, problems = [], []
    for j in jobs:
        try:
            st = os.stat(j.path)
        except OSError:
            problems.append((j.path, "файл пропал после подготовки"))
            continue
        if st.st_size != j.size or st.st_mtime != j.mtime:
            problems.append((j.path, "файл изменился после подготовки"))
        elif not j.out or not os.path.exists(j.out) or os.path.getsize(j.out) != j.new_size:
            problems.append((j.path, "готовая копия пропала — подготовь заново"))
        elif _final(j) != j.path and os.path.lexists(_final(j)):
            problems.append((j.path, tr("файл {name} уже есть рядом — подготовь заново",
                                        name=os.path.basename(_final(j)))))
        else:
            ok.append(j)
    return ok, problems


def replace(jobs, hwnd=None, progress=None, recycle=None, batch=None, keep=False):
    """Заменить оригиналы сжатыми копиями. Возвращает (заменённые, проблемы [(путь, причина)]).

    keep — оригинал остаётся на месте, новый файл просто встаёт рядом под своим именем (j.target):
    «Конвертация» с результатом «рядом» (например, звук из видео).

    Для каждого файла: копия кладётся рядом под временным именем и сверяется по содержимому →
    оригинал уходит в Корзину → копия получает имя оригинала (или новое — j.target) и его даты. Не ушёл оригинал
    в Корзину — временный файл удаляется, оригинал остаётся как был. В Корзину — пачками:
    одна операция на много файлов в разы быстрее.
    """
    to_bin = recycle or (lambda paths: dupcore.to_recycle_bin(paths, hwnd=hwnd))

    def recycle(paths):                                # «рядом» (keep у всех или у файла): оригинал остаётся
        stay = [p for p in paths if keep or stays.get(p)]
        moved, left = to_bin([p for p in paths if not (keep or stays.get(p))]) if len(stay) < len(paths) else ([], [])
        return list(moved) + stay, left
    stays = {j.path: getattr(j, "keep", False) for j in jobs}
    ok, problems = check_before_replace(jobs)
    near = [j for j in ok if keep or getattr(j, "keep", False)]  # рядом — значит, под другим именем
    problems += [(j.path, "новый файл встал бы на место оригинала") for j in near if _final(j) == j.path]
    ok = [j for j in ok if not (j in near and _final(j) == j.path)]
    done = []
    finals = set()                                     # новые имена, уже занятые этой заменой
    batch = batch or min(50, dupcore.step_for(len(ok)))
    for i in range(0, len(ok), batch):
        if progress:
            progress(i)
        staged = []                                    # (задание, временный файл, даты оригинала)
        for j in ok[i:i + batch]:
            final = os.path.normcase(os.path.abspath(_final(j)))
            if _final(j) != j.path and (final in finals or os.path.lexists(_final(j))):
                # Два файла с одним новым именем или имя заняли после подготовки: оригинал не трогаем —
                # иначе он ушёл бы в Корзину, а новый файл не встал бы на место.
                problems.append((j.path, tr("файл {name} уже есть рядом — подготовь заново",
                                            name=os.path.basename(_final(j)))))
                continue
            finals.add(final)
            folder, name = os.path.split(os.path.abspath(j.path))
            tmp = os.path.join(folder, f"~{name}.duplio")
            try:
                st = os.stat(j.path)
                shutil.copyfile(j.out, tmp)
                if os.path.getsize(tmp) != j.new_size or _blake(tmp) != _blake(j.out):
                    raise OSError(0, "копия легла с ошибкой")
            except OSError as e:
                _drop(tmp)
                problems.append((j.path, e.strerror or str(e)))
                continue
            staged.append((j, tmp, st))
        if not staged:
            continue
        removed, _left = recycle([j.path for j, _, _ in staged])
        gone = {os.path.abspath(p) for p in removed}
        for j, tmp, st in staged:
            if os.path.abspath(j.path) not in gone:
                _drop(tmp)
                problems.append((j.path, "оригинал не удалось убрать в Корзину — оставлен как был"))
                continue
            try:
                os.rename(tmp, _final(j))            # на Windows не перезаписывает: имя заняли — ошибка
            except OSError as e:
                problems.append((j.path, tr("оригинал в Корзине, а новый файл остался под именем {name}: {err}",
                                            name=os.path.basename(tmp), err=e.strerror or e)))
                continue
            try:
                set_times(_final(j), getattr(st, "st_birthtime_ns", st.st_ctime_ns), st.st_atime_ns, st.st_mtime_ns)
            except OSError as e:
                problems.append((j.path, tr("заменён, но даты не перенеслись: {err}", err=e.strerror or e)))
            _drop(j.out)
            done.append(j)
    if progress:
        progress(len(ok))
    return done, problems
