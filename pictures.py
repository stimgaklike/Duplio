"""Картинки из чужих файлов: Qt узнаёт формат по содержимому, а не по имени. SVG под видом «фото.jpg» умеет подтягивать другие файлы,
в том числе с чужих компьютеров в сети, — поэтому рисунки-программы не открываем вовсе. Свои значки (glyphs, start_page) сюда не ходят."""

from PySide6.QtCore import QSize
from PySide6.QtGui import QImage, QImageReader

NEVER = {"svg", "svgz", "pdf"}


def reader(path):
    """QImageReader для файла или None, если это не снимок. Поворот по EXIF, размер и прочее — дело того, кто зовёт."""
    r = QImageReader(path)
    kind = bytes(r.format()).decode("ascii", "replace").lower()      # только узнаёт формат, ничего не рисуя
    return None if not kind or kind in NEVER else r


def size(r):
    return r.size() if r else QSize()


def jpeg(data):
    """Картинка с телефона: он шлёт только JPEG, остальное — не картинка."""
    return QImage.fromData(data, "JPEG") if data[:3] == b"\xff\xd8\xff" else QImage()
