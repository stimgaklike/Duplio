"""Импорт в начале каждого e2e: рабочие папки всех вкладок («Сжатие», «Конвертация», «Метаданные») — временные.

Окно при выходе чистит рабочие папки всех трёх вкладок. Тест, подменивший только свою, при закрытии стирал
настоящие %LOCALAPPDATA%\\Duplio\\work, convert и meta — и копии, которые владелец в это время готовил
в установленном Duplio. Тест может после этого поставить свою папку — эта подмена её не трогает.
"""

import atexit
import os
import shutil
import tempfile

import compcore
import convcore
import dlcore
import gallerycore
import metacore
import sitecore

REAL = {m: m.WORK for m in (compcore, convcore, metacore, dlcore, gallerycore)}
for _mod in REAL:
    _mod.WORK = tempfile.mkdtemp(prefix=f"dup_e2e_{_mod.__name__}_")
    atexit.register(shutil.rmtree, _mod.WORK, True)


sitecore.DATA = tempfile.mkdtemp(prefix="dup_e2e_login_")
atexit.register(shutil.rmtree, sitecore.DATA, True)


def start_problems(page):
    """Начало вкладки: всё по центру, влезает, картинка есть, если хватает высоты."""
    from PySide6.QtWidgets import QPushButton
    s, bad = page.start_page, []
    if not s.isVisible():
        return ["начала не видно"]
    if s.minimumSizeHint().height() > s.height():
        bad.append(f"просит {s.minimumSizeHint().height()} из {s.height()}")
    mid = s.width() / 2
    a, b = s.btn_folder, s.btn_files
    x0, x1 = a.mapTo(s, a.rect().topLeft()).x(), b.mapTo(s, b.rect().topRight()).x()
    if abs((x0 + x1) / 2 - mid) > 2 or a.height() != b.height():
        bad.append(f"кнопки не по центру: {(x0 + x1) / 2:.0f}, середина {mid:.0f}, высота {a.height()} и {b.height()}")
    if s.art.isVisible() != (s.height() >= 640):
        bad.append("картинка")
    for w_ in s.findChildren(QPushButton):
        if w_.isVisible() and (w_.width() < w_.sizeHint().width() or w_.height() < w_.sizeHint().height()):
            bad.append(f"сжата «{w_.text()}»")
    return bad

import clashcore  # noqa: E402

clashcore.shell_move = lambda paths, folder, hwnd=None: False      # окно Windows о совпавших именах на экран владельца не выпускать

import explorercore  # noqa: E402


class _NoEntry(explorercore.Entry):
    """Записи для Проводника — не настоящие: у владельца стоит свой Duplio."""

    written = []

    def write(self):
        self.written.append(self.root)

    def remove(self):
        self.written.append("")


class _NoPictures(explorercore.Pictures):
    def start(self):
        return True


explorercore.Service.__init__.__defaults__ = (_NoEntry, _NoPictures)
_home = tempfile.mkdtemp(prefix="dup_e2e_explorer_")
atexit.register(shutil.rmtree, _home, True)
explorercore.default_root = lambda: os.path.join(_home, "Duplio")
