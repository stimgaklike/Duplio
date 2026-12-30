"""Картинки из чужих файлов: Qt узнаёт формат по содержимому, а не по имени. SVG под видом «фото.jpg» умеет подтягивать другие файлы,
в том числе с чужих компьютеров в сети, — поэтому рисунки-программы не открываем вовсе. Свои значки (glyphs, start_page) сюда не ходят."""

import os

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QImage, QImageReader, QTransform

import heifcore
import rawcore

NEVER = {"svg", "svgz", "pdf"}
RAW_SIDE = 16384
SIDE_MAX = 4096                    # картинки с телефона мельче; снимки из файлов держит предел самой Qt — 256 МБ на картинку


def reader(path):
    """QImageReader для файла или None, если это не снимок. Поворот по EXIF, размер и прочее — дело того, кто зовёт."""
    r = QImageReader(path)
    kind = bytes(r.format()).decode("ascii", "replace").lower()      # только узнаёт формат, ничего не рисуя
    return None if not kind or kind in NEVER else r


def load(path, box=None):
    """Снимок целиком или вписанный в квадрат box, уже повёрнутый; не открылся — пустая картинка. HEIC, которого Qt не знает, распаковывает FFmpeg."""
    if os.path.splitext(path)[1].lower() in heifcore.EXT:
        img = QImage.fromData(heifcore.preview(path), "PPM")
        return img.scaled(box, box, Qt.KeepAspectRatio, Qt.SmoothTransformation) if box and max(img.width(), img.height()) > box else img
    if os.path.splitext(path)[1].lower() in rawcore.EXT:                 # RAW не проявляем: показываем снимок, который камера положила рядом
        data, turn = rawcore.preview(path)
        img = QImage.fromData(data, "JPEG") if 0 < max(_jpeg_size(data)) <= RAW_SIDE else QImage()
        if box and max(img.width(), img.height()) > box:
            img = img.scaled(box, box, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        return img.transformed(QTransform().rotate({3: 180, 6: 90, 8: 270}.get(turn, 0))) if turn in (3, 6, 8) else img
    r = reader(path)
    if r is None:
        return QImage()
    r.setAutoTransform(True)               # поворот по EXIF, как снимал телефон
    full = r.size()
    if box and full.isValid():
        r.setScaledSize(full.scaled(box, box, Qt.KeepAspectRatio))      # JPEG декодируется сразу мелким
    return r.read()


def size(r):
    return r.size() if r else QSize()


def _jpeg_size(data):
    """(ширина, высота) из заголовка, ничего не распаковывая; не нашли — (0, 0)."""
    i = 2
    while i + 9 <= len(data) and data[i] == 0xFF:
        kind = data[i + 1]
        if kind == 0xFF:                                             # заполнитель
            i += 1
        elif 0xC0 <= kind <= 0xCF and kind not in (0xC4, 0xC8, 0xCC):
            return int.from_bytes(data[i + 7:i + 9], "big"), int.from_bytes(data[i + 5:i + 7], "big")
        else:
            i += 2 + int.from_bytes(data[i + 2:i + 4], "big")
    return 0, 0


def jpeg(data):
    """Мелкая картинка с телефона: он шлёт только JPEG, остальное — не картинка. Огромную не распаковываем: байт мало, а памяти — сотни мегабайт."""
    return QImage.fromData(data, "JPEG") if data[:3] == b"\xff\xd8\xff" and 0 < max(_jpeg_size(data)) <= SIDE_MAX else QImage()
