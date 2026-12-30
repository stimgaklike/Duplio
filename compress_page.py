"""Вкладка «Сжатие»: подготовка сжатых копий, список «было → стало», сравнение рядом, замена оригиналов."""

import os
import re
import subprocess
import threading
import time

from PySide6.QtCore import QObject, QPointF, QRectF, QRunnable, QSize, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QImage, QKeySequence, QPainter, QPainterPath, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QDialog, QFileDialog, QFrame,
                               QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMenu, QProgressBar, QPushButton,
                               QScrollArea, QSizePolicy, QSplitter, QStackedWidget, QTreeWidget, QTreeWidgetItem,
                               QVBoxLayout, QWidget)

import compcore
import dupcore
import i18n
import pictures
import start_page
import ui_util as U
from dups_page import RowTint, StepClock, _problems_text
from glyphs import GlyphButton
from i18n import num, plural, tr
from logs import log
from thumbs import TreePics

MODE_TEXT = {
    "lossless": ("Строго без потерь",
                 "Фото JPEG и PNG пересобираются без изменения пикселей — каждый файл сверяется байт в байт. "
                 "Экономия: обычно 5–20 %."),
    "visual": ("Без видимых потерь",
               "Фото JPEG — качество 85–90, видео — AV1, PNG — без потерь. На глаз разницы нет, и это "
               "проверяется числом. Экономия: обычно 30–70 %."),
}
FILE_ROLE = Qt.UserRole
PIC = 40                    # картинка в строке списка
COLS = 7


def EMPTY_TEXT():
    return tr("Здесь появятся сжатые копии: было → стало.\n\nПрограмма уменьшает файлы, не меняя их тип. "
              "Сначала готовит и проверяет сжатые копии — оригиналы не трогает, пока ты не нажмёшь «Заменить».")


def pct(part, whole):
    if not whole:
        return "—"
    v = round(100 * part / whole)
    return f"{v}\u00a0%" if i18n.LANG == "ru" else f"{v}%"      # по-русски — через неразрывный пробел


def score_text(v, digits=3):
    s = f"{v:.{digits}f}"
    return s.replace(".", ",") if i18n.LANG == "ru" else s


UNIT = re.compile(r"(?<=\d) (?=(?:Б|КБ|МБ|ГБ|ТБ|B|KB|MB|GB|TB|%|с|мин|ч|s|min|h)(?!\w))")


class WrapLabel(QLabel):
    """Надпись с переносом, которая просит себе столько высоты, сколько нужно при её ширине.

    Обычная QLabel с переносом в окне без прокрутки получает высоту «на глаз» и обрезает последние строки.
    Число от единицы («1,0 ГБ») при переносе не отрывается.
    """

    def __init__(self, text="", name=None):
        self.said = text
        super().__init__()
        self.setTextFormat(Qt.PlainText)
        super().setText(UNIT.sub("\u00a0", text))
        if name:
            self.setObjectName(name)
        self.setWordWrap(True)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._fit()

    def text(self):
        """Как дали — без неразрывных пробелов и своих переносов."""
        return self.said

    def shown(self):
        return UNIT.sub("\u00a0", self.said)

    def setText(self, text):
        self.said = text
        super().setText(self.shown())
        self._fit()

    def _fit(self):
        # Нужную высоту QLabel считает не меньше уже заданной — сначала снимаем её, иначе надпись только растёт.
        was = self.minimumHeight()
        self.blockSignals(True)
        self.setMinimumHeight(0)
        need = max(0, self.heightForWidth(self.width())) if self.width() > 0 else 0
        self.setMinimumHeight(need)
        self.blockSignals(False)
        if need != was:
            self.updateGeometry()


def check_text(job):
    if job.check == "pixels":
        return tr("байт в байт")
    if job.check == "ssim":
        return tr("SSIM {v}", v=score_text(job.score))
    if job.check == "vmaf":
        return tr("VMAF {v}", v=score_text(job.score, 1))
    return ""


# ---------------------------------------------------------------- превью: фото и кадр видео

def video_frame(path, at, box=None):
    """Кадр видео в момент at (секунды) через ffmpeg — один и тот же кадр у оригинала и сжатого."""
    ff = compcore.tool("ffmpeg")
    if not ff:
        return QImage()
    args = [ff, "-v", "error", "-nostdin", "-ss", f"{at:.3f}", "-i", path, "-frames:v", "1"]
    if box:
        args += ["-vf", f"scale={box}:{box}:force_original_aspect_ratio=decrease"]
    args += ["-f", "image2pipe", "-c:v", "png", "-"]
    try:
        out = subprocess.run(args, capture_output=True, timeout=60, creationflags=compcore.CREATE_NO_WINDOW,
                             env=compcore._env())
    except (OSError, subprocess.TimeoutExpired):
        return QImage()
    img = QImage()
    img.loadFromData(out.stdout)
    return img


def image(path, box=None):
    reader = pictures.reader(path)
    if reader is None:
        return QImage()
    reader.setAutoTransform(True)              # поворот по EXIF, как снимал телефон
    size = reader.size()
    if box and size.isValid():
        reader.setScaledSize(size.scaled(box, box, Qt.KeepAspectRatio))
    return reader.read()


class _Relay(QObject):
    ready = Signal(str, QImage)


class _Load(QRunnable):
    def __init__(self, key, path, at, box, done):
        super().__init__()
        self.key, self.path, self.at, self.box, self.done = key, path, at, box, done

    def run(self):
        img = video_frame(self.path, self.at, self.box) if self.at is not None else image(self.path, self.box)
        self.done(self.key, img)


class Previews(QObject):
    """Маленькие превью «было» и «стало» в фоне. Готовое приходит сигналом ready(ключ, QImage)."""

    ready = Signal(str, QImage)

    def __init__(self, box=420):
        super().__init__()
        self.box = box
        self.cache = {}
        self.waiting = set()
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(2)
        self.relay = _Relay()
        self.relay.ready.connect(self._got)

    def get(self, path, at=None):
        key = f"{path}|{at}"
        if key in self.cache:
            return self.cache[key]
        if key not in self.waiting:
            self.waiting.add(key)
            self.pool.start(_Load(key, path, at, self.box, self.relay.ready.emit))
        return None

    def _got(self, key, img):
        self.waiting.discard(key)
        self.cache[key] = img
        if len(self.cache) > 200:
            self.cache.pop(next(iter(self.cache)))
        self.ready.emit(key, img)

    def clear(self):
        self.cache.clear()


def _badge(p, text, colors, x=8, y=8, right=None):
    """Подпись на картинке; right — прижать к этому правому краю."""
    f = QFont(p.font())
    f.setBold(True)
    p.setFont(f)
    fm = p.fontMetrics()
    w, h = fm.horizontalAdvance(text) + 14, fm.height() + 6
    if right is not None:
        x = right - w
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(colors["surface"]))
    p.drawRoundedRect(QRectF(x, y, w, h), 6, 6)
    p.setPen(QColor(colors["text"]))
    p.drawText(QRectF(x, y, w, h), Qt.AlignCenter, text)


class Picture(QWidget):
    """Картинка, вписанная в свой прямоугольник целиком; подпись «Было»/«Стало» сверху слева."""

    def __init__(self, caption, colors):
        super().__init__()
        self.caption, self.colors = caption, colors
        self.img = None
        self.text = ""
        self.setMinimumSize(140, 110)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def set_image(self, img, text=""):
        self.img = img if img is not None and not img.isNull() else None
        self.text = text
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = QRectF(self.rect())
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(self.colors["surface2"]))
        p.drawRoundedRect(r, 6, 6)
        if self.img is not None:
            s = self.img.size().scaled(self.size() - QSize(8, 8), Qt.KeepAspectRatio)
            target = QRectF((self.width() - s.width()) / 2, (self.height() - s.height()) / 2, s.width(), s.height())
            p.drawImage(target, self.img)
        else:
            p.setPen(QColor(self.colors["muted"]))
            p.drawText(r, Qt.AlignCenter, self.text)
        if self.caption:
            _badge(p, self.caption, self.colors)


class Half:
    """Одна из двух картинок Slide: сама картинка или слова вместо неё."""

    def __init__(self, slide):
        self.slide, self.img, self.text = slide, None, ""

    def set_image(self, img, text=""):
        self.img = img if img is not None and not img.isNull() else None
        self.text = text
        self.slide.fit()
        self.slide.update()


class Slide(QWidget):
    """«Было» и «стало» одной картинкой: слева от черты — оригинал, справа — новый файл. Черту двигают мышью."""

    opened = Signal()

    def __init__(self, colors):
        super().__init__()
        self.colors, self.part = colors, .5
        self.old, self.new = Half(self), Half(self)
        self.setMinimumSize(280, 150)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setCursor(Qt.SplitHCursor)
        self.setToolTip(tr("Двигай черту мышкой. Двойной щелчок — сравнить крупно"))

    def fit(self):
        """Не выше самой картинки при этой ширине — иначе под широким кадром пустота до подписи."""
        img = self.old.img or self.new.img
        most = 16777215 if img is None else max(self.minimumHeight(), round(self.width() * img.height() / img.width()))
        if most != self.maximumHeight():
            self.setMaximumHeight(most)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.fit()

    def target(self):
        """Где на виджете лежит картинка."""
        img = self.old.img or self.new.img
        if img is None:
            return QRectF(self.rect())
        s = img.size().scaled(self.size(), Qt.KeepAspectRatio)
        return QRectF((self.width() - s.width()) / 2, 0, s.width(), s.height())

    def line(self):
        r = self.target()
        return r.left() + r.width() * self.part

    def _move(self, x):
        r = self.target()
        self.part = min(1.0, max(0.0, (x - r.left()) / max(1, r.width())))
        self.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._move(e.position().x())

    def mouseMoveEvent(self, e):
        if e.buttons() & Qt.LeftButton:
            self._move(e.position().x())

    def mouseDoubleClickEvent(self, _e):
        self.opened.emit()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHints(QPainter.SmoothPixmapTransform | QPainter.Antialiasing)
        r, x = self.target(), self.line()
        shape = QPainterPath()
        shape.addRoundedRect(r, 8, 8)
        p.setClipPath(shape)
        p.fillRect(r, QColor(self.colors["surface2"]))
        for half, side in ((self.old, QRectF(r.left(), r.top(), x - r.left(), r.height())),
                           (self.new, QRectF(x, r.top(), r.right() - x, r.height()))):
            if side.width() < 1:
                continue
            p.save()
            p.setClipRect(side, Qt.IntersectClip)
            if half.img is not None:
                p.drawImage(r, half.img)
            else:
                p.setPen(QColor(self.colors["muted"]))
                p.drawText(side, Qt.AlignCenter | Qt.TextWordWrap, half.text)
            p.restore()
        p.fillRect(QRectF(x - 1, r.top(), 2, r.height()), QColor("#ffffff"))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#ffffff"))
        p.drawEllipse(QRectF(x - 7, r.center().y() - 7, 14, 14))
        if x - r.left() > 70:
            _badge(p, tr("Было"), self.colors, r.left() + 8, r.top() + 8)
        if r.right() - x > 76:
            _badge(p, tr("Стало"), self.colors, 0, r.top() + 8, right=r.right() - 8)


# ---------------------------------------------------------------- сравнение крупно

ZOOMS = [0, 1.0, 2.0, 4.0]         # 0 — вписать целиком


class PairView(QWidget):
    """«Было» и «стало» рядом с одинаковым увеличением: тянешь одну половину — двигаются обе."""

    zoom_changed = Signal()

    def __init__(self, colors):
        super().__init__()
        self.colors = colors
        self.a = self.b = None
        self.zoom = 0
        self.center = QPointF()
        self.drag = None
        self.setMinimumSize(600, 360)
        self.setCursor(Qt.OpenHandCursor)

    def set_images(self, a, b):
        self.a, self.b = a, b
        if a is not None and not a.isNull():
            self.center = QPointF(a.width() / 2, a.height() / 2)
        self.update()

    def set_zoom(self, z):
        self.zoom = z
        self._clamp()
        self.zoom_changed.emit()
        self.update()

    def _clamp(self):
        """Видимое окно — внутри картинки; если картинка меньше окна — она посередине."""
        if self.a is None or self.a.isNull() or self.zoom == 0:
            return
        s = self.scale()
        r = self.halves()[0]
        w, h = r.width() / s, r.height() / s
        iw, ih = self.a.width(), self.a.height()
        x = iw / 2 if w >= iw else min(max(self.center.x(), w / 2), iw - w / 2)
        y = ih / 2 if h >= ih else min(max(self.center.y(), h / 2), ih - h / 2)
        self.center = QPointF(x, y)

    def halves(self):
        gap = 10
        half = (self.width() - gap) / 2
        return QRectF(0, 0, half, self.height()), QRectF(half + gap, 0, half, self.height())

    def scale(self):
        if self.a is None or self.a.isNull():
            return 1.0
        if self.zoom == 0:
            r = self.halves()[0]
            return min(r.width() / self.a.width(), r.height() / self.a.height())
        return self.zoom / self.devicePixelRatioF()         # 100 % — пиксель картинки на пиксель экрана

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform, self.zoom == 0)
        s = self.scale()
        for rect, img, caption in zip(self.halves(), (self.a, self.b), (tr("Было"), tr("Стало"))):
            p.save()
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(self.colors["surface2"]))
            p.drawRoundedRect(rect, 6, 6)
            p.setClipRect(rect)
            if img is not None and not img.isNull() and self.a is not None and not self.a.isNull():
                k = img.width() / self.a.width()          # если размеры вдруг разные — по долям кадра
                if self.zoom == 0:
                    tw, th = self.a.width() * s, self.a.height() * s
                    target = QRectF(rect.center().x() - tw / 2, rect.center().y() - th / 2, tw, th)
                    src = QRectF(0, 0, img.width(), img.height())
                else:
                    w, h = rect.width() / s, rect.height() / s
                    src = QRectF((self.center.x() - w / 2) * k, (self.center.y() - h / 2) * k, w * k, h * k)
                    target = rect
                p.drawImage(target, img, src)
            p.restore()
            _badge(p, caption, self.colors, rect.x() + 8, 8)

    def mousePressEvent(self, e):
        self.drag = e.position()
        self.setCursor(Qt.ClosedHandCursor)

    def mouseMoveEvent(self, e):
        if self.drag is None or self.zoom == 0:
            return
        d = e.position() - self.drag
        self.drag = e.position()
        s = self.scale()
        self.center -= QPointF(d.x() / s, d.y() / s)
        self._clamp()
        self.update()

    def mouseReleaseEvent(self, e):
        self.drag = None
        self.setCursor(Qt.OpenHandCursor)

    def wheelEvent(self, e):
        i = ZOOMS.index(self.zoom) + (1 if e.angleDelta().y() > 0 else -1)
        if not 0 <= i < len(ZOOMS):
            return
        if self.zoom == 0 and self.a is not None and not self.a.isNull():   # приблизить туда, где курсор
            pos = e.position()
            rect = next((r for r in self.halves() if r.contains(pos)), self.halves()[0])
            s = self.scale()
            x0 = rect.center().x() - self.a.width() * s / 2
            y0 = rect.center().y() - self.a.height() * s / 2
            self.center = QPointF((pos.x() - x0) / s, (pos.y() - y0) / s)
        self.set_zoom(ZOOMS[i])


class CompareDialog(QDialog):
    """Крупное сравнение «было / стало»; стрелки — соседние файлы списка, пробел или Esc — закрыть."""

    def __init__(self, page, jobs, index):
        super().__init__(page)
        self.page, self.jobs, self.i = page, jobs, index
        self.setWindowTitle(tr("Сравнение «было / стало»"))
        self.resize(1200, 820)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 16, 20, 16)
        lay.setSpacing(10)
        top = QHBoxLayout()
        self.title = U.label("", "h2")
        top.addWidget(self.title)
        top.addStretch()
        self.counter = U.label("", "muted")
        top.addWidget(self.counter)
        lay.addLayout(top)
        self.info = U.label("", "muted", wrap=True)
        lay.addWidget(self.info)
        zoom_row = QHBoxLayout()
        zoom_row.setSpacing(8)
        self.zoom_btns = []
        group = QButtonGroup(self)
        for z in ZOOMS:
            b = QPushButton(tr("Вписать") if z == 0 else f"{int(z * 100)} %", objectName="chip", checkable=True)
            group.addButton(b)
            b.clicked.connect(lambda _=False, z=z: self.view.set_zoom(z))
            zoom_row.addWidget(b)
            self.zoom_btns.append(b)
        zoom_row.addSpacing(12)
        zoom_row.addWidget(U.label(tr("Колёсико — масштаб, мышью — двигать: обе половины двигаются вместе."),
                                   "muted"))
        zoom_row.addStretch()
        lay.addLayout(zoom_row)
        self.view = PairView(page.colors)
        self.view.zoom_changed.connect(self._sync_zoom)
        lay.addWidget(self.view, 1)
        bottom = QHBoxLayout()
        self.prev = U.icon_button(page.colors, "left", tr("Предыдущий"), lambda: self.go(-1), tip=tr("Предыдущий") + " (←)")
        self.next = U.icon_button(page.colors, "right", tr("Следующий"), lambda: self.go(1), tip=tr("Следующий") + " (→)")
        bottom.addWidget(self.prev)
        bottom.addWidget(self.next)
        bottom.addStretch()
        open_old = QPushButton(tr("Открыть оригинал"))
        open_old.clicked.connect(lambda: U.open_file(self.jobs[self.i].path))
        open_new = QPushButton(page.T["open_new"])
        open_new.clicked.connect(lambda: U.open_file(self.jobs[self.i].out))
        bottom.addWidget(open_old)
        bottom.addWidget(open_new)
        lay.addLayout(bottom)
        for key, fn in ((Qt.Key_Left, lambda: self.go(-1)), (Qt.Key_Right, lambda: self.go(1)),
                        (Qt.Key_Space, self.close)):
            QShortcut(QKeySequence(key), self, activated=fn)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.show_current()

    def _sync_zoom(self):
        for b, z in zip(self.zoom_btns, ZOOMS):
            b.setChecked(z == self.view.zoom)

    def go(self, d):
        self.i = (self.i + d) % len(self.jobs)
        self.show_current()

    def show_current(self):
        j = self.jobs[self.i]
        self.title.setText(os.path.basename(j.path))
        self.counter.setText(tr("{i} из {n}", i=self.i + 1, n=len(self.jobs)))
        line = self.page.big_line(j)
        if j.is_video:
            line += "\n" + tr("Показан один кадр из видео. Посмотреть целиком — «{button}».", button=self.page.T["open_new"])
        self.info.setText(line)
        if j.is_video:
            at = self.page.frame_time(j)
            a, b = video_frame(j.path, at), video_frame(j.out, at)
        else:
            a, b = image(j.path), image(j.out)
        self.view.set_images(a, b)
        self.view.set_zoom(0)


# ---------------------------------------------------------------- вкладка

class Bridge(QObject):
    """Сигналы из потока подготовки в окно. object — чтобы байты больше 2 ГБ не обрезались."""
    progress = Signal(object, object, int, int, str)
    job = Signal(object)
    done = Signal(object)
    failed = Signal(str)


class CompressPage(QWidget):
    outcome = ""                      # чем кончилась последняя работа: ok, warn (не всё вышло), fail; "" — нечего сказать
    title_changed = Signal(str)
    finished = Signal(int, object)            # готово к замене файлов, освободится байт — для уведомления из трея
    go_settings = Signal()
    settings_changed = Signal()

    FOLDER_KEY = "compress_folder"          # папка в настройках
    RECENT_KEY = "compress_recent"          # и недавние
    ART = "compress"                        # картинка в начале вкладки
    WHAT = "Сжатие"                         # для журнала

    def texts(self):
        """Тексты вкладки, которые у «Конвертации» свои (ConvertPage.texts)."""
        return {
            "title": tr("Сжатие фото и видео"),
            "ask": tr("Что сжать?"),
            "about": tr("Фото и видео станут легче, а на глаз разницы не будет"),
            "start": tr("Подготовить"),
            "idle": tr("Выбери папку и нажми «Подготовить»"),
            "empty": EMPTY_TEXT(),
            "preparing": tr("Готовлю… Сжатые копии появятся здесь сразу, по одной."),
            "step": lambda done, total: tr("Готовлю сжатые копии · {done} из {total}", done=done, total=total),
            "window": lambda pct: tr("{app} — сжатие, {pct}%", app=U.APP_TITLE, pct=pct),
            "nothing": lambda t: tr("Сжимать нечего"),
            "nothing_why": tr("Ни один файл не уменьшился заметно — они уже сжаты хорошо."),
            "none_found": tr("Подходящих фото и видео в папке нет."),
            "pick": tr("Какие файлы сжать"),
            "other_type": lambda n: tr(" Файлов другого типа: {n} — программа их не сжимает.", n=n),
            "skipped": lambda n: tr("Не сжаты: {n}", n=n),
            "columns": [tr("Заменить"), tr("Файл"), tr("Было"), tr("Стало"), tr("Меньше на"), tr("Проверка"),
                        tr("Где лежит")],
            "mark_tip": tr("Отметка — оригинал уйдёт в Корзину, на его место встанет сжатый файл"),
            "cmp_hint": tr("Выбери файл в списке — здесь будут оригинал и сжатая копия рядом. "
                           "Двойной щелчок или пробел — сравнить крупно, с увеличением."),
            "open_new": tr("Открыть сжатый"),
            "all_done": tr("Все отмеченные файлы заменены сжатыми."),
        }

    def __init__(self, cfg, colors):
        super().__init__(objectName="page")
        self.cfg, self.colors = cfg, colors
        self.T = self.texts()
        self.busy = False
        self.cancel = None
        self.result = None
        self.ready = []            # сжатые и проверенные — строки списка
        self.skipped = []
        self.marked = set()        # пути, которые заменить
        self.items = {}
        self.current = None
        self.scan_root = ""
        self._updating = False
        self._times = {}
        self.drop_files = None     # перетащенные файлы и папки — сжать именно их (None — папка из поля)
        self.previews = Previews()
        self.previews.ready.connect(self._preview_ready)
        self.bridge = Bridge()
        self.bridge.progress.connect(self._show_progress)
        self.bridge.job.connect(self._job_done)
        self.bridge.done.connect(self._finish)
        self.bridge.failed.connect(self._failed)
        self.pending = []
        self.flusher = QTimer(self, interval=400)       # готовые файлы — в список пачками, не по одному
        self.flusher.timeout.connect(self._flush)
        self.ticker = QTimer(self, interval=1000)
        self.ticker.timeout.connect(self._tick)
        self._build()
        self._set_busy(False)

    # ---------- раскладка

    def _build(self):
        self.setProperty("roomy", True)                  # шрифт крупнее
        root = start_page.wrap(self)
        top = QHBoxLayout()
        top.setSpacing(8)
        self.folder = QLineEdit(self.cfg.get(self.FOLDER_KEY) or self.cfg.get("last_folder", ""))
        self.folder.setPlaceholderText(tr("Например, E:\\ или C:\\Users\\Имя\\Pictures"))
        self.folder.returnPressed.connect(self.start)
        self.folder.setAcceptDrops(False)        # файлы бросают на окно целиком — поле их не перехватывает
        self.folder.textEdited.connect(lambda _t: self.use_files(None))
        top.addWidget(self.folder, 1)
        self.files_note = U.label("", "strong")
        top.addWidget(self.files_note, 1)
        self.files_reset = QPushButton(tr("Сбросить"), objectName="link")
        self.files_reset.setToolTip(tr("Снова взять папку из поля"))
        self.files_reset.clicked.connect(lambda: self.use_files(None))
        top.addWidget(self.files_reset)
        self.btn_recent = start_page.recent_button(self)
        top.addWidget(self.btn_recent)
        self.btn_folder = U.icon_button(self.colors, "folder", tr("Выбрать папку"), self.choose)
        top.addWidget(self.btn_folder)
        self.btn_files = U.icon_button(self.colors, "file", tr("Выбрать файлы"), self.choose_files)
        top.addWidget(self.btn_files)
        root.addLayout(top)
        self._build_options(top, root)
        self.btn_stop = QPushButton(tr("Остановить"))
        self.btn_stop.clicked.connect(self.stop)
        top.addWidget(self.btn_stop)
        self.btn_start = QPushButton(self.T["start"], objectName="accent")
        self.btn_start.clicked.connect(self.start)
        top.addWidget(self.btn_start)
        self._build_rest(root)
        self.start_page = start_page.StartPage(self, self.ART, self.T["ask"], self.T["about"], self.start_options())
        self.pages.insertWidget(0, self.start_page)
        self.pages.setCurrentIndex(0)

    def start_options(self):
        """Чьи списки повторить в начале вкладки."""
        return self.kinds_btn, self.mode_btn

    def show_work(self):
        """Папку или файлы выбрали — к списку; сама работа — по кнопке."""
        self.pages.setCurrentIndex(1)

    def recent_text(self, r):
        if not r["n"]:
            return tr("сжимать нечего")
        size = dupcore.human_size(r["size"])
        return tr("освобождено {size}", size=size) if r["done"] else tr("можно освободить {size}", size=size)

    def _build_options(self, top, root):
        """Списки в верхней строке и пояснения под ней: у «Сжатия» — что сжимать и как."""
        self.kinds_popup = U.Popup(self, self.colors)
        self.chips = {}
        for key, name in compcore.KINDS.items():
            b = U.PopupRow(tr(name))
            b.setChecked(key in self.cfg.get("compress_kinds", ["photo", "video"]))
            b.toggled.connect(self._kinds_changed)
            self.kinds_popup.lay.addWidget(b)
            self.chips[key] = b
        self.kinds_note = WrapLabel("", "muted")
        self.kinds_note.setFixedWidth(300)
        self.kinds_note.setContentsMargins(10, 4, 10, 8)
        self.kinds_popup.lay.addWidget(self.kinds_note)
        self.kinds_btn = GlyphButton(self.colors, "chevron", " ", right=True)
        self.kinds_btn.setToolTip(tr("Что сжимать"))
        self.kinds_btn.popup = self.kinds_popup
        self.kinds_btn.clicked.connect(lambda: self.kinds_popup.toggle_at(self.kinds_btn))
        top.addWidget(self.kinds_btn)
        self.mode_text = WrapLabel("", "muted")
        self._ready_options = False
        self.mode_btn, self.mode_btns = U.choice(self, self.colors, [(k, tr(v[0])) for k, v in MODE_TEXT.items()],
                                                 lambda k: self._ready_options and self._mode_picked(k), tr("Режим"))
        top.addWidget(self.mode_btn)
        root.addWidget(self.mode_text)
        self.hint = WrapLabel("", "warn")
        root.addWidget(self.hint)

    def _build_action_extra(self, bottom):
        """Что поставить в нижнюю строку слева (у «Конвертации» — «Оставить оригиналы»)."""

    def _finish_build(self):
        mode = self.cfg.get("compress_mode", "lossless")
        self._ready_options = True
        self.mode_btns[mode if mode in MODE_TEXT else "lossless"].setChecked(True)

    def _build_rest(self, root):
        top = QHBoxLayout()
        top.setSpacing(8)
        self.step_row = top                      # «Конвертация» ставит сюда ссылку «Показать группы»
        self.step_text = U.label(self.T["idle"], "h2")
        top.addWidget(self.step_text)
        self.elapsed = U.label("", "muted")
        top.addWidget(self.elapsed)
        top.addStretch()
        self.btn_skipped = QPushButton(objectName="link")
        self.btn_skipped.clicked.connect(self.show_skipped)
        self.btn_skipped.hide()
        top.addWidget(self.btn_skipped)
        self.btn_errors = QPushButton(objectName="link")
        self.btn_errors.clicked.connect(self.show_errors)
        self.btn_errors.hide()
        top.addWidget(self.btn_errors)
        self.btn_mark_all = U.icon_button(self.colors, "check", tr("Отметить все"), lambda: self._mark_all(True))
        top.addWidget(self.btn_mark_all)
        self.btn_unmark = U.icon_button(self.colors, "x", tr("Снять отметки"), lambda: self._mark_all(False))
        top.addWidget(self.btn_unmark)
        root.addLayout(top)
        self.bar = QProgressBar(textVisible=False, maximum=1000)
        root.addWidget(self.bar)
        self.status = WrapLabel("", "muted")
        root.addWidget(self.status)

        split = QSplitter(Qt.Horizontal)
        split.setChildrenCollapsible(False)
        split.setHandleWidth(28)          # зазор между списком и сравнением (ширину ручки стиль не задаёт)
        self.stack = QStackedWidget()
        self.empty = U.label(self.T["empty"], "empty")
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setWordWrap(True)
        self.stack.addWidget(self.empty)
        self.tree = QTreeWidget()
        self.tree.setColumnCount(COLS)
        self.tree.setHeaderLabels(self.T["columns"])
        self.tree.setRootIsDecorated(False)
        self.tree.setIndentation(0)
        self.tree.setUniformRowHeights(True)
        self.tree.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tree.setItemDelegate(RowTint(self.tree))
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._menu)
        hdr = self.tree.header()
        hdr.setStretchLastSection(True)
        hdr.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        hdr.setSectionResizeMode(0, QHeaderView.Fixed)
        for col, w in enumerate(self.WIDTHS):
            self.tree.setColumnWidth(col, w)
        self.tree.itemChanged.connect(self._item_changed)
        self.tree.currentItemChanged.connect(self._current_changed)
        self.tree.itemDoubleClicked.connect(lambda it, col: col and self.compare_big())
        QShortcut(QKeySequence(Qt.Key_Space), self.tree, activated=self.compare_big)
        self.stack.addWidget(self.tree)
        self.row_pics = TreePics(self.tree, PIC, 1, lambda it: it.data(1, FILE_ROLE).path, lambda path: self.items.get(path))
        split.addWidget(self.stack)

        cmp_card = QWidget()
        cmp = QVBoxLayout(cmp_card)
        cmp.setContentsMargins(0, 0, 0, 0)
        cmp.setSpacing(10)
        self.side = cmp_card
        self.stack.currentChanged.connect(lambda i: self.side.setVisible(i != 0))      # сравнивать нечего — не показываем
        ctop = QHBoxLayout()
        self.cmp_title = U.label(tr("Было → стало"), "h2")
        ctop.addWidget(self.cmp_title)
        ctop.addStretch()
        self.cmp_name = U.label("", "muted")
        ctop.addWidget(self.cmp_name)
        cmp.addLayout(ctop)
        self.cmp_hint = WrapLabel(self.T["cmp_hint"], "muted")
        self.cmp_hint.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        cmp.addWidget(self.cmp_hint)
        # Содержимое — в прокрутке: в низком окне карточка ужимается сама, а не сминает соседей.
        self.cmp_scroll = QScrollArea(widgetResizable=True)
        self.cmp_scroll.setFrameShape(QFrame.NoFrame)
        body = QWidget()
        inner = QVBoxLayout(body)
        inner.setContentsMargins(0, 0, 0, 0)
        inner.setSpacing(10)
        self.cmp_scroll.setWidget(body)
        cmp.addWidget(self.cmp_scroll, 1)
        # пока файл не выбран, прокрутка скрыта — пустое место уходит вниз, а не раздвигает заголовок и пояснение
        cmp.addStretch()
        self.slide = Slide(self.colors)
        self.slide.opened.connect(self.compare_big)
        self.pic_old, self.pic_new = self.slide.old, self.slide.new
        inner.addWidget(self.slide, 100)
        self.cmp_sizes = WrapLabel("", "strong")
        inner.addWidget(self.cmp_sizes)
        self.cmp_how = WrapLabel("", "muted")
        inner.addWidget(self.cmp_how)
        self.cmp_buttons = QWidget()
        crow = QHBoxLayout(self.cmp_buttons)
        crow.setContentsMargins(0, 0, 0, 0)
        crow.setSpacing(8)
        self.btn_big = U.icon_button(self.colors, "zoom", tr("Сравнить крупно"), self.compare_big, tip=tr("Сравнить крупно  (пробел)"))
        crow.addWidget(self.btn_big)
        self.btn_open = QPushButton(tr("Открыть"))
        open_menu = QMenu(self.btn_open)
        open_menu.addAction(tr("Открыть оригинал"), lambda: self.current and U.open_file(self.current.path))
        open_menu.addAction(self.T["open_new"], lambda: self.current and U.open_file(self.current.out))
        open_menu.addAction(tr("Показать в папке"), lambda: self.current and U.reveal(self.current.path))
        self.btn_open.setMenu(open_menu)
        crow.addWidget(self.btn_open)
        crow.addStretch()
        inner.addWidget(self.cmp_buttons)
        inner.addStretch(1)
        cmp_card.setMinimumWidth(330)
        split.addWidget(cmp_card)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        split.setSizes(self.SPLIT)
        self.split = split
        root.addWidget(split, 1)

        bottom = QHBoxLayout()
        bottom.setSpacing(16)
        self._build_action_extra(bottom)
        self.summary = U.label("", "muted")
        bottom.addWidget(self.summary)
        bottom.addStretch()
        self.btn_replace = QPushButton(tr("Заменить оригиналы"), objectName="accent")
        self.btn_replace.clicked.connect(self.replace_marked)
        bottom.addWidget(self.btn_replace)
        root.addLayout(bottom)
        self._finish_build()
        self.show_job(None)
        self.use_files(None)
        self.side.hide()

    # ---------- режим и типы

    def mode(self):
        return next((k for k, b in self.mode_btns.items() if b.isChecked()), "lossless")

    def kinds(self):
        return {k for k, b in self.chips.items() if b.isChecked() and b.isEnabled()}

    def _mode_picked(self, key):
        lossless = key == "lossless"
        self.chips["video"].setEnabled(not lossless)
        U.why(self.chips["video"], tr("Видео строго без потерь не сжимается — только в режиме «Без видимых потерь»")
              if lossless else "")
        self.mode_text.setText(tr(MODE_TEXT[key][1]))
        self.cfg["compress_mode"] = key
        self.settings_changed.emit()
        self._kinds_changed()

    def _kinds_changed(self, *_):
        kinds = self.kinds()
        lossless = self.mode() == "lossless"
        if lossless:
            note = tr("Фото: JPEG и PNG. Видео — только «без видимых потерь».")
        elif "video" in kinds:
            note = tr("Фото: JPEG и PNG; видео — в формат AV1 (MP4, MKV, WebM; MOV станет MP4).")
        else:
            note = tr("Фото: JPEG и PNG.")
        self.kinds_note.setText(note)
        names = [tr(name) for key, name in compcore.KINDS.items() if key in kinds]
        self.kinds_btn.setText(tr("{a} и {b}", a=names[0], b=names[1].lower()) if len(names) == 2 else
                               names[0] if names else tr("Что сжимать"))
        self.kinds_btn.updateGeometry()
        self.kinds_note.setToolTip(tr("AV1 Windows 11 показывает сразу, Windows 10 — после бесплатного расширения "
                                      "«AV1 Video Extension» из Microsoft Store.") if "AV1" in note else "")
        hint = tr("Отметь, что сжимать.") if not kinds else ""
        missing = compcore.missing_tools(kinds, self.mode())
        if missing:
            hint = tr("Не хватает программ: {names}. Запусти tools/fetch_tools.py.", names=", ".join(missing))
        self.hint.setText(hint)
        self.hint.setVisible(bool(hint))
        self.cfg["compress_kinds"] = sorted(k for k, b in self.chips.items() if b.isChecked())
        self.settings_changed.emit()

    # ---------- подготовка

    def choose(self):
        d = QFileDialog.getExistingDirectory(self, tr("Что сжимать"), self.folder.text() or "")
        if d:
            self.use_folder(d)

    def choose_files(self):
        """Не папка, а отдельные файлы — один или несколько."""
        at = os.path.dirname(self.drop_files[0]) if self.drop_files else self.folder.text()
        paths = U.pick_files(self, self.T["pick"], at, self.file_exts())
        if paths:
            self.use_files(paths)

    def file_exts(self):
        """Что показывать в окне выбора файлов."""
        return compcore.wanted_ext({"photo", "video"})

    def use_folder(self, path):
        self.use_files(None)
        self.folder.setText(os.path.normpath(path))
        self.show_work()
        self.btn_start.setFocus()             # подготовка — по кнопке, не сама

    def use_files(self, paths):
        """Сжать именно эти файлы и папки: выбранные или перетащенные (None — снова папку из поля)."""
        self.drop_files = [os.path.normpath(p) for p in paths] if paths else None
        on = self.drop_files is not None
        self.folder.setVisible(not on)
        self.files_note.setVisible(on)
        self.files_reset.setVisible(on)
        if on:
            self.files_note.setText(U.picked_text(self.drop_files))
            self.files_note.setToolTip("\n".join(self.drop_files[:30]))
            self.show_work()
            self.btn_start.setFocus()

    def start(self):
        if self.busy:
            return
        self.show_work()
        if self.drop_files:
            root = [p for p in self.drop_files if os.path.exists(p)]
            if not root:
                U.warn(self, tr("Этих файлов больше нет на месте."))
                return
        else:
            root = self.folder.text().strip().strip('"')
            if not root or not os.path.isdir(root):
                U.warn(self, tr("Такой папки нет. Нажми «Папка» и укажи папку."))
                return
        problem = self._not_ready()
        if problem:
            U.warn(self, problem)
            return
        if self.marked and not U.ask_yes_no(
                self, tr("Подготовленные копии ещё не заменили оригиналы. Начать заново? Они пропадут."),
                yes=tr("Начать заново")):
            return
        if isinstance(root, list):
            # Пути в списке — относительно общей папки перетащенного (на разных дисках — полностью).
            try:
                self.scan_root = os.path.commonpath([p if os.path.isdir(p) else os.path.dirname(p) for p in root])
            except ValueError:
                self.scan_root = ""
        else:
            self.cfg[self.FOLDER_KEY] = root
            self.settings_changed.emit()
            self.scan_root = os.path.abspath(root)
        self.ready, self.skipped, self.marked, self.pending = [], [], set(), []
        self.result = None
        self._times = {}
        self.previews.clear()
        self.refresh()
        self.empty.setText(self.T["preparing"])
        self.btn_skipped.hide()
        self.btn_errors.hide()
        self.cancel = threading.Event()
        self.clock = StepClock()
        self.started = time.monotonic()
        self._last_push = 0.0
        self._set_busy(True)
        self.step_text.setText(tr("Начинаю…"))
        self.status.setText("")
        self.ticker.start()
        self._tick()
        load = self.cfg.get("load", "gentle")
        threading.Thread(target=self._worker, args=(self._job_runner(root, load), self.cancel), daemon=True).start()

    def _not_ready(self):
        """Чего не хватает, чтобы начать (текст для окна), или None."""
        kinds, mode = self.kinds(), self.mode()
        if not kinds:
            return tr("Отметь, что сжимать: фото или видео.")
        missing = compcore.missing_tools(kinds, mode)
        if missing:
            return tr("Не хватает программ: {names}. Запусти tools/fetch_tools.py.", names=", ".join(missing))
        return None

    def _job_runner(self, root, load):
        """Что делать в потоке: run(progress, cancel, on_job) → PrepResult."""
        kinds, mode = self.kinds(), self.mode()
        log.info("Сжатие: %s · режим %s · типы %s · нагрузка %s", root, mode, ",".join(sorted(kinds)), load)
        return lambda progress, cancel, on_job: compcore.prepare(root, kinds, mode, progress, cancel, load,
                                                                 on_job=on_job)

    def _worker(self, run, cancel):
        def progress(done_b, total_b, done_f, total_f, name):
            now = time.monotonic()
            if now - self._last_push > 0.15 or (total_f and done_f >= total_f) or done_f == 0:
                self._last_push = now
                self.bridge.progress.emit(done_b, total_b, done_f, total_f, name)
        try:
            self.bridge.done.emit(run(progress, cancel, self.bridge.job.emit))
        except Exception as e:                     # окно не должно зависнуть в «готовлю» навсегда
            log.exception("%s упало", self.WHAT)
            self.bridge.failed.emit(str(e))

    def _tick(self):
        if self.busy:
            self.elapsed.setText(tr("прошло {t}", t=dupcore.human_time(time.monotonic() - self.started)))

    def _show_progress(self, done_b, total_b, done_f, total_f, name):
        if not self.busy:
            return
        if not total_b:                            # ещё обходим папки
            self.bar.setRange(0, 0)
            self.step_text.setText(tr("Ищу фото и видео…"))
            self.status.setText(tr("Найдено файлов: {n}.", n=num(total_f)))
            return
        self.bar.setRange(0, 1000)
        self.bar.setValue(int(1000 * done_b / total_b))
        self.step_text.setText(self.T["step"](num(done_f), num(total_f)))
        self.title_changed.emit(self.T["window"](done_b * 100 // total_b))
        _rate, left = self.clock.update(1, done_b, total_b)
        parts = [tr("{done} из {total}", done=dupcore.human_size(done_b), total=dupcore.human_size(total_b))]
        parts.append(tr("осталось ≈ {t}", t=dupcore.human_time(left)) if left is not None
                     else tr("считаю, сколько осталось…"))
        saved = sum(j.saved for j in self.ready) if self.SAVES else 0
        done_bytes = sum(j.size for j in self.ready) + sum(j.size for j in self.skipped)
        if saved and done_bytes:
            parts.append(tr("освободится уже {now}, по всей папке ≈ {all}", now=dupcore.human_size(saved),
                            all=dupcore.human_size(saved * total_b / done_bytes)))
        if name:
            parts.append(tr("сейчас: {name}", name=name))
        self.status.setText(" · ".join(parts))

    def stop(self):
        if self.cancel:
            self.cancel.set()
            self.step_text.setText(tr("Останавливаю…"))

    def _job_done(self, job):
        self.pending.append(job)

    def _flush(self):
        """Добавить готовые за последние доли секунды файлы в конец списка."""
        if not self.pending:
            return
        new, self.pending = self.pending, []
        rows = []
        for j in new:
            if j.out:
                self.ready.append(j)
                self.marked.add(j.path)
                rows.append(self._make_item(j))
            else:
                self.skipped.append(j)
        if rows:
            self._updating = True
            try:
                self.tree.addTopLevelItems(rows)
            finally:
                self._updating = False
            self.stack.setCurrentIndex(1)
            self.row_pics.timer.start()
            if self.tree.currentItem() is None:          # первая готовая копия — сразу в сравнение
                self.tree.setCurrentItem(rows[0])
        self._update_summary()

    def _failed(self, text):
        self._set_busy(False)
        self.outcome = "fail"
        self.title_changed.emit(U.APP_TITLE)
        U.warn(self, tr("Подготовка прервалась из-за ошибки:\n{text}", text=text))

    def _finish(self, res):
        took = dupcore.human_time(time.monotonic() - self.started)
        self.result = res
        self._set_busy(False)
        self.title_changed.emit(U.APP_TITLE)
        self.bar.setRange(0, 1000)
        self.bar.setValue(0 if res.cancelled else 1000)
        self.elapsed.setText("")
        self.outcome = "warn" if res.no_space or res.errors and not res.cancelled else "" if res.cancelled else "ok"
        saved = sum(j.saved for j in self.ready)
        log.info("%s %s за %s: файлов %d (%s), готово %d, освободится %s, не сделано %d, не прочитано %d",
                 self.WHAT, "остановлено" if res.cancelled else "подготовлено", took, res.files_seen,
                 dupcore.human_size(res.bytes_seen), len(self.ready), dupcore.human_size(saved), len(self.skipped),
                 len(res.errors))
        for j in self.skipped[:100]:
            log.info("   пропущен: %s — %s", j.path, j.skip)
        seen = tr("Проверено файлов: {n} ({size}).", n=num(res.files_seen), size=dupcore.human_size(res.bytes_seen))
        if res.cloud_skipped:
            seen += tr(" Пропущено файлов, которые лежат только в облаке или на телефоне: {n} — их пришлось "
                       "бы скачивать.", n=num(res.cloud_skipped))
        if res.unsupported:
            seen += self.T["other_type"](num(res.unsupported))
        if res.no_space:
            self.step_text.setText(tr("Место на диске кончается — подготовку остановил."))
            self.status.setText(tr("Замени готовые файлы — место освободится, и можно продолжить."))
        elif res.cancelled:
            self.step_text.setText(tr("Подготовка остановлена.") + (tr(" Готовые копии — в списке.")
                                                                    if self.ready else ""))
            self.status.setText(tr("Прошло {t}.", t=took))
            self.empty.setText(self.T["empty"])
        elif not self.ready:
            self.step_text.setText(self.T["nothing"](took))
            self.status.setText(tr("Готово за {t}. ", t=took) + seen)
            self.empty.setText(self.T["nothing_why"] if res.files_seen else self.T["none_found"])
        else:
            n = len(self.ready)
            self.step_text.setText(tr("Готово: {n} {files}", n=num(n), files=plural(n, "файл|файла|файлов", "file|files")))
            self.status.setText(tr("Готово за {t}. ", t=took) + seen)
        if self.skipped:
            self.btn_skipped.setText(self.T["skipped"](num(len(self.skipped))))
            self.btn_skipped.show()
        if res.errors:
            self.btn_errors.setText(tr("Не прочитались: {n}", n=num(len(res.errors))))
            self.btn_errors.show()
        if self.drop_files is None and not res.cancelled:
            start_page.remember(self, self.scan_root, len(self.ready), max(0, saved))
        self.finished.emit(len(self.ready), saved)

    def _set_busy(self, busy):
        self.busy = busy
        if busy:
            self.outcome = ""
        self.btn_start.setEnabled(not busy)
        self.btn_stop.setEnabled(busy)
        self.btn_start.setVisible(not busy)      # одна главная кнопка: «Подготовить» или «Остановить»
        self.btn_stop.setVisible(busy)
        self.bar.setVisible(busy)
        U.why(self.btn_start, tr("Уже работаю — дождись конца или нажми «Остановить».") if busy else "")
        U.why(self.btn_stop, "" if busy else tr("Сейчас ничего не идёт — останавливать нечего."))
        for b in self.mode_btns.values():
            b.setEnabled(not busy)
            U.why(b, tr("Режим можно сменить, когда подготовка закончится.") if busy else "")
        if busy:
            self.flusher.start()                 # готовые копии — в список, пока идёт подготовка
        else:
            self.ticker.stop()
            self.flusher.stop()
            self._flush()
        self._update_summary()

    def has_pending(self):
        """Подготовленные копии, которые ещё не заменили оригиналы (при выходе пропадут)."""
        return bool(self.marked)

    # ---------- список

    def short_dir(self, path):
        rel = os.path.relpath(os.path.dirname(path), self.scan_root) if self.scan_root else os.path.dirname(path)
        return tr("(в самой папке)") if rel == "." else rel

    WIDTHS = (82, 200, 80, 80, 92, 108)     # ширины столбцов, последний тянется
    SPLIT = [800, 420]                      # список | сравнение
    SAVES = True                # файлы уменьшаются: «освободится …» в ходе, на кнопке, в итогах
    GOOD = 4                    # столбец зелёным — «Меньше на»
    RIGHT = (2, 3, 4)           # числа — по правому краю

    def row(self, j):
        """Столбцы строки списка после отметки «Заменить». MOV станет MP4 — это видно рядом с именем."""
        name = os.path.basename(j.path) + (f" → {os.path.splitext(j.target)[1]}" if j.target else "")
        return [name, dupcore.human_size(j.size), dupcore.human_size(j.new_size),
                pct(j.saved, j.size), check_text(j), self.short_dir(j.path)]

    def _make_item(self, j):
        it = QTreeWidgetItem([""] + self.row(j))
        it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable)
        it.setData(1, FILE_ROLE, j)
        it.setToolTip(1, j.path)
        it.setToolTip(0, self.T["mark_tip"])
        it.setSizeHint(0, QSize(0, PIC + 12))
        it.setIcon(1, self.row_pics.blank)
        for col in self.RIGHT:
            it.setTextAlignment(col, Qt.AlignRight | Qt.AlignVCenter)
        it.setForeground(self.GOOD, QColor(self.colors["keep"]))
        it.setCheckState(0, Qt.Checked if j.path in self.marked else Qt.Unchecked)
        self.items[j.path] = it
        return it

    def refresh(self):
        self._updating = True
        keep = self.current.path if self.current else None
        self.tree.setUpdatesEnabled(False)
        self.tree.blockSignals(True)
        try:
            self.tree.clear()
            self.items.clear()
            self.tree.addTopLevelItems([self._make_item(j) for j in self.ready])
            self.row_pics.reset()
        finally:
            self.tree.blockSignals(False)
            self.tree.setUpdatesEnabled(True)
            self._updating = False
        self.stack.setCurrentIndex(1 if self.ready else 0)
        if keep in self.items:
            self.tree.setCurrentItem(self.items[keep])
        else:
            self.show_job(None)
        self._update_summary()

    def _item_changed(self, item, col):
        if self._updating or col != 0:
            return
        j = item.data(1, FILE_ROLE)
        if j is None:
            return
        (self.marked.add if item.checkState(0) == Qt.Checked else self.marked.discard)(j.path)
        self._update_summary()

    def _mark_all(self, on):
        self.marked = {j.path for j in self.ready} if on else set()
        self._updating = True
        try:
            for path, it in self.items.items():
                it.setCheckState(0, Qt.Checked if path in self.marked else Qt.Unchecked)
        finally:
            self._updating = False
        self._update_summary()

    def _marked_jobs(self):
        return [j for j in self.ready if j.path in self.marked]

    def _update_summary(self):
        jobs = self._marked_jobs()
        n, saved = len(jobs), sum(j.saved for j in jobs)
        self.btn_replace.setText(self.replace_label(n, saved))
        self.btn_replace.setEnabled(n > 0 and not self.busy)
        for b in (self.btn_replace, self.btn_mark_all, self.btn_unmark):
            b.setVisible(bool(self.ready))
        if n and not self.busy:
            U.why(self.btn_replace, "")
        elif self.busy:
            U.why(self.btn_replace, tr("Подожди: файлы ещё готовятся. Нажать можно, когда подготовка закончится."))
        elif not self.ready:
            # имя — с самой кнопки: у «Конвертации» до просмотра папки там «Посмотреть файлы»
            U.why(self.btn_replace, tr("Сначала нажми «{start}» — пока делать нечего.", start=self.btn_start.text()))
        else:
            U.why(self.btn_replace, tr("Отметь галочкой хотя бы один файл в списке."))
        self.summary.setVisible(bool(self.ready))
        if not self.ready:
            self.summary.setText("")
            return
        old = sum(j.size for j in jobs)
        more = tr("  ·  подготовка продолжается…") if self.busy else ""
        self.summary.setText(tr("Готово к замене: {ready}  ·  отмечено: {n}  ·  было {old} → станет {new}",
                                ready=num(len(self.ready)), n=num(n), old=dupcore.human_size(old),
                                new=dupcore.human_size(old - saved)) + more)

    def replace_label(self, n, saved):
        """Надпись на кнопке замены для n отмеченных файлов."""
        if not n:
            return tr("Заменить оригиналы")
        files = plural(n, "файл|файла|файлов", "file|files")
        if not self.SAVES:
            return tr("Заменить {n} {files}", n=num(n), files=files)
        return tr("Заменить {n} {files}  ·  освободится {size}", n=num(n), files=files, size=dupcore.human_size(saved))

    def replacing_text(self, done, total):
        return tr("Заменяю файлы: {done} из {total}", done=num(done), total=num(total))

    def replace_args(self):
        """Что ещё передать compcore.replace (у «Конвертации» — «положить рядом»)."""
        return {}

    def _current_changed(self, cur, _prev):
        self.show_job(cur.data(1, FILE_ROLE) if cur is not None else None)

    def _menu(self, pos):
        item = self.tree.itemAt(pos)
        j = item.data(1, FILE_ROLE) if item else None
        if j is None:
            return
        menu = QMenu(self)
        menu.addAction(tr("Сравнить крупно  (пробел)"), self.compare_big)
        menu.addAction(tr("Открыть оригинал"), lambda: U.open_file(j.path))
        menu.addAction(self.T["open_new"], lambda: U.open_file(j.out))
        menu.addAction(tr("Показать в папке"), lambda: U.reveal(j.path))
        menu.exec(self.tree.viewport().mapToGlobal(pos))

    # ---------- сравнение

    def frame_time(self, job):
        """Один и тот же момент видео для «было» и «стало»: треть длины (первые кадры часто чёрные)."""
        if job.path not in self._times:
            at = 0.0
            try:
                at = float(compcore.probe(job.path).get("format", {}).get("duration") or 0) / 3
            except (compcore.Skip, ValueError, OSError):
                pass
            self._times[job.path] = at
        return self._times[job.path]

    def show_job(self, job):
        self.current = job
        on = job is not None
        self.cmp_hint.setVisible(not on)
        self.cmp_scroll.setVisible(on)
        if not on:
            self.cmp_name.setText("")
            return
        self.cmp_name.setText(self.cmp_name.fontMetrics().elidedText(os.path.basename(job.path), Qt.ElideMiddle, 240))
        self.cmp_sizes.setText(self.sizes_text(job))
        self.cmp_how.setText(self.how_text(job))
        self._show_pictures()

    def sizes_text(self, job):
        return tr("{old} → {new}, меньше на {pct} ({saved})", old=dupcore.human_size(job.size),
                  new=dupcore.human_size(job.new_size), pct=pct(job.saved, job.size),
                  saved=dupcore.human_size(job.saved))

    def big_line(self, j):
        """Строка под заголовком в «Сравнить крупно»."""
        line = tr("Было {old} → стало {new}, меньше на {pct}", old=dupcore.human_size(j.size),
                  new=dupcore.human_size(j.new_size), pct=pct(j.saved, j.size))
        return line + "  ·  " + j.how + ("  ·  " + check_text(j) if j.check else "")

    def how_text(self, job):
        how = job.how
        if job.check == "pixels":
            how += " · " + tr("пиксели совпадают байт в байт — изображение то же самое")
        elif job.check == "ssim":
            how += " · " + tr("SSIM {v}: на глаз разницы нет", v=score_text(job.score))
        elif job.check == "vmaf":
            how += " · " + tr("VMAF {v}: на глаз разницы нет", v=score_text(job.score, 1))
        return how

    def _show_pictures(self):
        j = self.current
        if j is None:
            return
        at = self.frame_time(j) if j.is_video else None
        for pic, path in ((self.pic_old, j.path), (self.pic_new, j.out)):
            pic.set_image(self.previews.get(path, at), tr("Загружаю…"))

    def _preview_ready(self, key, img):
        if self.current is not None and key.split("|", 1)[0] in (self.current.path, self.current.out):
            self._show_pictures()

    def compare_big(self):
        it = self.tree.currentItem()
        j = it.data(1, FILE_ROLE) if it else None
        if j is None:
            return
        CompareDialog(self, self.ready, self.ready.index(j)).exec()

    # ---------- не сжатые, ошибки, замена

    def show_skipped(self):
        by = {}
        for j in self.skipped:
            by.setdefault(j.skip, []).append(j)
        lines = []
        for why, jobs in sorted(by.items(), key=lambda t: -len(t[1])):
            names = ", ".join(os.path.basename(j.path) for j in jobs[:3]) + (" …" if len(jobs) > 3 else "")
            lines.append(f"• {tr(why)} — {num(len(jobs))}: {names}")
        U.info(self, tr("Эти файлы оставлены как есть:\n\n") + "\n".join(lines[:20]))

    def show_errors(self):
        errs = self.result.errors if self.result else []
        lines = [f"{p}\n    {e}" for p, e in errs[:40]]
        more = tr("\n…и ещё {n}", n=len(errs) - 40) if len(errs) > 40 else ""
        U.info(self, tr("Эти файлы или папки не удалось прочитать:\n\n") + "\n".join(lines) + more)

    def _replace_with_progress(self, jobs):
        """Замена в фоне, с полосой прогресса: тысячи файлов не вешают окно."""
        self.row_pics.release()
        from PySide6.QtWidgets import QApplication
        dlg = U.Working(self, self.replacing_text(0, len(jobs)), len(jobs))
        result = {}
        hwnd = int(self.window().winId())

        def work():
            result["v"] = compcore.replace(jobs, hwnd=hwnd, progress=lambda n: result.__setitem__("n", n),
                                          **self.replace_args())
        th = threading.Thread(target=work, daemon=True)
        th.start()
        while th.is_alive():
            n = result.get("n", 0)
            dlg.step(n, self.replacing_text(n, len(jobs)))
            QApplication.processEvents()
            th.join(0.05)
        dlg.finished_now()
        if "v" in result:
            return result["v"]
        return [], [(j.path, "не удалось") for j in jobs]       # поток упал — ничего не заменено

    def replace_marked(self):
        jobs = self._marked_jobs()
        if not jobs:
            U.info(self, tr("Ничего не отмечено."))
            return
        ok, problems = compcore.check_before_replace(jobs)
        if not ok:
            U.warn(self, tr("Заменять нечего:\n\n") + _problems_text(problems))
            return
        no_bin = sorted({d for d in (dupcore.drive_of(j.path) for j in ok) if not dupcore.has_recycle_bin(d)})
        text = self.ask_text(ok)
        if no_bin:
            text += tr("\n\n⚠ На дисках {drives} Корзины нет (флешка, карта памяти или сетевой диск): "
                       "оригиналы оттуда удалятся НАВСЕГДА, вернуть их будет нельзя.", drives=", ".join(no_bin))
        if problems:
            text += tr("\n\nПропущу:\n") + _problems_text(problems)
        if not U.ask_yes_no(self, text, yes=tr("Заменить, оригиналы навсегда") if no_bin else tr("Заменить"), danger=bool(no_bin)):
            return
        # Пока было открыто окно подтверждения, файлы могли измениться — replace проверит их ещё раз сам.
        done, problems = self._replace_with_progress(self._marked_jobs())
        freed = sum(j.saved for j in done)
        log.info("%s: заменено %d (освободилось %s), не заменено %d", self.WHAT, len(done), dupcore.human_size(freed),
                 len(problems))
        for j in done:
            log.info("   заменён: %s → %s (%s → %s)", j.path, os.path.basename(compcore._final(j)),
                     dupcore.human_size(j.size), dupcore.human_size(j.new_size))
        for path, why in problems:
            log.warning("   не заменён: %s — %s", path, why)
        if done and self.drop_files is None:
            start_page.remember(self, self.scan_root, len(done), max(0, freed), True)
        gone = {j.path for j in done}
        self.ready = [j for j in self.ready if j.path not in gone]
        self.marked -= gone
        self.current = None
        self.refresh()
        if not self.ready:
            self.empty.setText(self.T["all_done"])
        msg, step = self.done_texts(done)
        if problems:
            msg += tr("\n\nНе заменены {n}:\n", n=len(problems)) + _problems_text(problems)
        U.info(self, msg)
        self.step_text.setText(step)

    def ask_text(self, ok):
        size = dupcore.human_size(sum(j.saved for j in ok))
        text = tr("Заменить {n} {files} сжатыми копиями? Освободится {size}.\n\n"
                  "Оригиналы уйдут в Корзину — вернуть можно оттуда. Имена и даты файлов останутся прежними.",
                  n=num(len(ok)), files=plural(len(ok), "файл|файла|файлов", "file|files"), size=size)
        moved = sum(bool(j.target) for j in ok)
        if moved:
            text += tr("\n\nУ роликов MOV ({n}) расширение станет .mp4: формат AV1 в MOV не записывается.",
                       n=num(moved))
        return text

    def done_texts(self, done):
        """(сообщение, строка хода) после замены."""
        n, freed = num(len(done)), dupcore.human_size(sum(j.saved for j in done))
        return (tr("Заменено файлов: {n}. Освободилось {size}. Оригиналы — в Корзине.", n=n, size=freed),
                tr("Заменено файлов: {n}, освободилось {size}. Оригиналы — в Корзине.", n=n, size=freed))
