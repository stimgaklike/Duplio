"""Вкладка «С телефона»: приём фото, видео и любых файлов с телефона по домашней сети.

Логика — в phonecore.py. Здесь: включить приём, папка, QR-код для подключения, список принятого и что с ним
дальше. Приём работает, пока открыта программа, — и когда она свёрнута в трей.
"""

import os
import re
import threading
import time

from PySide6.QtCore import (QEvent, QFileInfo, QItemSelection, QItemSelectionModel, QMimeData, QObject, QPoint, QRect, QRectF, QSize, QStandardPaths, Qt, QTimer, QUrl,
                            Signal)
from PySide6.QtGui import QColor, QDrag, QFont, QMouseEvent, QFontMetrics, QKeySequence, QPainter, QPainterPath, QPen, QShortcut
from PySide6.QtNetwork import QAbstractSocket, QNetworkInterface
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QFileDialog, QFileIconProvider, QFrame, QHBoxLayout, QLabel, QListWidget, QProgressBar,
                               QListView, QListWidgetItem, QMenu, QPushButton, QSizePolicy, QStackedWidget, QStyle,
                               QStyledItemDelegate, QVBoxLayout, QWidget)

import clashcore
import dupcore
import explorercore
import gallery_view
import i18n
import logs
import phonecore
import qrcore
import settings
import ui_util as U
from compress_page import WrapLabel
from glyphs import GlyphButton, Ring, pixmap
from i18n import num, plural, tr
from pair_dialog import PairDialog
from logs import log
from thumbs import Thumbs

PATH_ROLE = Qt.UserRole
TIP_W, SPEED_SEC = 300, 6           # подсказка о ходе: ширина; за сколько секунд считаем скорость
NEAR = 10                     # сдвиг мыши меньше — это ещё щелчок, а не рамка
TICK_MS = 400
REST_MS = 60_000             # столько под именем телефона виден итог приёма, потом снова — есть ли связь
NET_MS = 5000                # не сменился ли адрес компьютера в сети
CELL_W, PIC_H = 176, 132     # клетка: не уже, картинка
SIZES = {"small": .66, "medium": 1, "big": 1.6}      # карточки: во сколько раз от обычных
NAME_H = 40                  # место для имени под картинкой
GAP = 14
DAY_H, SHOT_H, SHOT_GAP = 34, 138, 8      # в галерее: место для дня над первым рядом, картинка, промежуток
SIDE_W = 256                 # левый столбец: телефон, альбомы, отправка
RING = 52                    # кольцо в нём
HOW_W = 300                  # текст рядом с QR-кодом
SEND = {"compress": "Сжать", "convert": "Конвертировать", "meta": "Убрать метаданные"}
RECENT = 8                   # сколько папок помним
MAX_ROWS = 5000              # старые строки списка уходят; файлы остаются


def default_folder():
    desk = QStandardPaths.writableLocation(QStandardPaths.DesktopLocation) or os.path.expanduser("~")
    return os.path.normpath(os.path.join(desk, tr("С телефона")))


def lan_address():
    """Адрес компьютера в домашней сети или "". Только Wi-Fi и кабель: у VPN другой вид карты.

    Карт бывает несколько (Hyper-V, VirtualBox) — берём ту, у которой есть роутер в её же сети.
    """
    gates = phonecore.gateways()
    best = (9, "")
    for card in QNetworkInterface.allInterfaces():
        f = card.flags()
        if card.type() not in (QNetworkInterface.Ethernet, QNetworkInterface.Wifi) or not (
                f & QNetworkInterface.IsUp and f & QNetworkInterface.IsRunning):
            continue
        for e in card.addressEntries():
            ip = e.ip()
            if ip.protocol() != QAbstractSocket.IPv4Protocol or not ip.isPrivateUse():
                continue
            routed = any(i == card.index() and _same_net(g, ip.toString(), e.prefixLength()) for i, g in gates)
            best = min(best, (0 if routed else 1, ip.toString()))
    return best[1]


def short_name(name):
    """«S24 Ultra пользователя Константин» → «S24 Ultra»: чей телефон, и так ясно, а места мало. Целиком — в подсказке."""
    m = re.fullmatch(r"(.+?)\s+(?:пользователя|владельца)\s+.+", name) or re.fullmatch(r".+?['’]s\s+(.+)", name)
    return m[1] if m else name


def _same_net(a, b, bits):
    na, nb = (int.from_bytes(bytes(map(int, x.split("."))), "big") for x in (a, b))
    return bits > 0 and na >> (32 - bits) == nb >> (32 - bits)


class QrView(QWidget):
    """QR-код: точки целого размера на белом поле — и в тёмной теме (светлое на тёмном читают не все камеры)."""

    def __init__(self):
        super().__init__()
        self.rows = []
        side = (qrcore.N + 8) * 7
        self.setFixedSize(side, side)

    def set_text(self, text):
        self.rows = qrcore.matrix(text) if text else []
        self.update()

    def paintEvent(self, _e):
        if not self.rows:
            return
        p = QPainter(self)
        dpr = self.devicePixelRatioF()
        p.scale(1 / dpr, 1 / dpr)                       # рисуем настоящими точками экрана: при 125 % без щелей
        side = int(self.width() * dpr)
        px = side // (qrcore.N + 8)
        off = (side - px * qrcore.N) // 2
        p.fillRect(QRect(0, 0, side, side), QColor("#ffffff"))
        for y, row in enumerate(self.rows):
            for x, c in enumerate(row):
                if c == "1":
                    p.fillRect(QRect(off + x * px, off + y * px, px, px), QColor("#000000"))


def files_mime(paths):
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(p) for p in paths])
    return mime


def grid_setup(view):
    """Список — сеткой клеток."""
    view.setObjectName("grid")
    view.setFlow(QListView.LeftToRight)
    view.setWrapping(True)
    view.setResizeMode(QListView.Adjust)
    view.setUniformItemSizes(True)
    view.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
    view.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    view.setSelectionMode(QAbstractItemView.ExtendedSelection)
    view.setSelectionRectVisible(False)   # выделяется подряд, а не прямоугольником, — см. Sweep


def grid_fit(view):
    """Клетки делят ширину поровну — справа не остаётся пустой полосы. """
    room = view.viewport().width() - 1
    cols = max(1, room // int(CELL_W * view.scale))
    view.setGridSize(QSize(room // cols, view.pic + NAME_H + GAP))


class Sweep:
    """Ведёшь мышкой — выделяется всё подряд от места, где нажали, до курсора, как в телефоне. Обычная рамка берёт прямоугольник:
    довёл её до одинокого снимка в последнем ряду — и выделенным оставался один первый столбик."""

    picking = by_hand = False             # «Выбор»: щелчок отмечает, а не открывает; включён кнопкой, а не сам
    last_open = (None, 0.0)
    start = spot = done = None            # где нажали (от начала списка), последнее движение, что уже выделено
    kept = None                           # с Ctrl — прежнее выделение остаётся

    def _cell_at(self, x, y):
        """Номер клетки под точкой; ниже последней — сколько их всего."""
        first, n = self.visualRect(self.model().index(0, 0)), self.model().rowCount()
        if not n or y < first.top():
            return 0
        wide = first.width() * max(1, (self.viewport().width() - 1) // max(1, first.width()))
        at = self.indexAt(QPoint(max(first.left(), min(x, first.left() + wide - 1)), y))
        return at.row() if at.isValid() else n

    def _sweep(self):
        y = self.verticalScrollBar().value()
        a, b = sorted((self._cell_at(self.start.x(), self.start.y() - y), self._cell_at(self.spot.x(), self.spot.y())))
        b = min(b, self.model().rowCount() - 1)
        if (a, b) == self.done:
            return
        self.done, chosen = (a, b), QItemSelection(self.kept)
        if a <= b:
            chosen.merge(QItemSelection(self.model().index(a, 0), self.model().index(b, 0)), QItemSelectionModel.Select)
        self.selectionModel().select(chosen, QItemSelectionModel.ClearAndSelect)

    def _sweeping(self):
        return self.start is not None and self.spot is not None and self.state() == QAbstractItemView.DragSelectingState

    # ---------- «Выбор»

    def start_picking(self):
        self.by_hand = True
        self.settle()
        self.picked_mode.emit()

    def leave(self):
        """Выйти из «Выбора»: ничего не отмечено, щелчок снова открывает."""
        self.by_hand = False
        self.clearSelection()
        self.settle()
        self.picked_mode.emit()

    def settle(self):
        """Отметили хоть что-то (рамкой, с Ctrl, «Выделить все») — режим включается сам; сняли всё — сам уходит."""
        self.picking = self.by_hand or self.selectionModel().hasSelection()

    def selectionCommand(self, index, event=None):
        if isinstance(event, QMouseEvent) and not event.modifiers() & (Qt.ControlModifier | Qt.ShiftModifier):
            toggle = self.picking and event.type() == QEvent.MouseButtonPress and event.button() == Qt.LeftButton and index.isValid()
            return QItemSelectionModel.Toggle if toggle else QItemSelectionModel.NoUpdate
        return super().selectionCommand(index, event)

    def mouseReleaseEvent(self, e):
        """Щелчок без «Выбора» — открыть. Привычный двойной щелчок не открывает дважды."""
        at, plain = self.indexAt(e.position().toPoint()), e.button() == Qt.LeftButton and e.modifiers() == Qt.NoModifier
        near = self.start is not None and (e.position().toPoint() + QPoint(0, self.verticalScrollBar().value()) - self.start).manhattanLength() < NEAR
        was, now = self.was_picking, time.monotonic()
        super().mouseReleaseEvent(e)
        if plain and near and not was and not self.picking and at.isValid():
            if self.last_open[0] != at.row() or now - self.last_open[1] > 1:
                self.last_open = at.row(), now
                self.opened.emit(at)

    def setSelection(self, rect, command):
        if self._sweeping():
            if self.done is not None or (self.spot + QPoint(0, self.verticalScrollBar().value()) - self.start).manhattanLength() >= NEAR:
                self._sweep()
        else:
            super().setSelection(rect, command)

    def mousePressEvent(self, e):
        self.start, self.spot, self.done = e.position().toPoint() + QPoint(0, self.verticalScrollBar().value()), None, None
        self.kept = QItemSelection(self.selectionModel().selection()) if self.picking or e.modifiers() & Qt.ControlModifier else QItemSelection()
        self.was_picking = self.picking
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        self.spot = e.position().toPoint()
        super().mouseMoveEvent(e)                        # отсюда Qt и зовёт setSelection

    def wheelEvent(self, e):
        super().wheelEvent(e)
        if self._sweeping():                             # крутят колесо, не отпуская кнопку, — мышь стоит, а снимки едут
            self._sweep()


class ShotsView(Sweep, QListView):
    """Галерея телефона: файлы — на телефоне, тащить отсюда нечего. Ряды с днём сверху выше остальных."""

    fitted = Signal(int)                  # сколько клеток в ряду
    opened = Signal(object)               # щёлкнули, чтобы открыть
    picked_mode = Signal()                # «Выбор» включили или выключили

    def __init__(self):
        super().__init__()
        grid_setup(self)
        self.setUniformItemSizes(False)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)     # появись она потом — ширина и число клеток в ряду сменились бы
        self.scale, self.pic, self.names = 1, SHOT_H, False
        self._fit()

    def _fit(self):
        room = self.viewport().width() - 1
        self.cols = max(1, room // int(CELL_W * self.scale))
        self.cell = QSize(room // self.cols, self.pic + SHOT_GAP + (NAME_H - 12 if self.names else 0))
        self.tall = QSize(self.cell.width(), self.cell.height() + DAY_H)

    def set_look(self, scale, names):
        self.scale, self.pic, self.names = scale, int(SHOT_H * scale), names
        self._fit()

    def resizeEvent(self, e):
        self._fit()
        super().resizeEvent(e)
        self.fitted.emit(self.cols)


class FilesGrid(Sweep, QListWidget):
    """Принятое картинками. Файлы можно тащить мышкой наружу: в папку, письмо, чат. Всегда копия, не перенос."""

    opened = Signal(object)
    picked_mode = Signal()

    def __init__(self):
        super().__init__()
        self.scale, self.pic = 1, PIC_H
        grid_setup(self)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)     # иначе Qt бережёт под неё место, и последний столбец уходит вниз
        self.setDragEnabled(True)
        self.setDragDropMode(QAbstractItemView.DragOnly)

    def set_look(self, scale):
        self.scale, self.pic = scale, int(PIC_H * scale)
        grid_fit(self)

    def resizeEvent(self, e):
        grid_fit(self)
        super().resizeEvent(e)

    def mimeTypes(self):
        return ["text/uri-list"]

    def mimeData(self, items):
        return files_mime([p for p in (it.data(PATH_ROLE) for it in items) if os.path.exists(p)])

    def supportedDropActions(self):
        return Qt.CopyAction

    def settle(self):
        super().settle()
        self.setDragEnabled(not self.by_hand)            # включили «Выбор» — мышь отмечает; иначе тащит файлы наружу

    def startDrag(self, _actions):
        if self.selectedItems():
            super().startDrag(Qt.CopyAction)
            return
        it = self.itemAt(self.start - QPoint(0, self.verticalScrollBar().value()))      # тянут неотмеченный — его одного
        if it:
            drag = QDrag(self)
            drag.setMimeData(self.mimeData([it]))
            drag.exec(Qt.CopyAction)


class Cell(QStyledItemDelegate):
    """Клетка: снимок, кадр видео или значок файла и имя под ним; выбранная — в рамке и с галочкой."""

    def __init__(self, page):
        super().__init__(page)
        self.page, self.thumbs, self.icons, self.kinds = page, None, QFileIconProvider(), {}
        self.font = QFont(page.font())
        self.font.setPixelSize(14)

    def sizeHint(self, _option, _index):
        return self.page.grid.gridSize()

    def picture(self, path):
        """Превью или None. Рисуются только видимые клетки — лишнего не читаем."""
        if os.path.splitext(path)[1].lower() not in dupcore.MEDIA_EXT:
            return None
        if self.thumbs is None:                          # с первым фото: проигрыватель для кадров видео не бесплатный
            self.thumbs = Thumbs(320)
            self.thumbs.ready.connect(lambda *_: (self.page.grid.viewport().update(), self.page.places.viewport().update()))
        img = self.thumbs.get(path)
        return img if img is not None and not img.isNull() else None

    def file_icon(self, path):
        ext = os.path.splitext(path)[1].lower()
        if ext not in self.kinds:
            self.kinds[ext] = self.icons.icon(QFileInfo(path))
        return self.kinds[ext]

    def box(self, rect, _index=None):
        """Где в клетке картинка."""
        return QRect(rect.left() + 2, rect.top() + 2, rect.width() - GAP - 2, self.page.grid.pic)

    def look(self, index):
        """Что рисовать: (картинка или None, значок или None, видео ли, длина видео, имя, стоит ли «уже здесь»)."""
        path = index.data(PATH_ROLE)
        return self.picture(path), self.file_icon(path), os.path.splitext(path)[1].lower() in dupcore.VIDEO_EXT, "", \
            os.path.basename(path), False

    def paint(self, p, option, index):
        (img, icon, video, dur, name, here), c = self.look(index), self.page.colors
        box, dpr = self.box(option.rect, index), p.device().devicePixelRatioF()
        chosen = bool(option.state & QStyle.State_Selected)
        p.save()
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        shape = QPainterPath()
        shape.addRoundedRect(QRectF(box), 8, 8)
        p.save()
        p.setClipPath(shape)
        p.fillRect(box, QColor(c["surface2"]))
        if img is not None:                              # заполняет клетку, лишнее по краям — за кадром
            k = max(box.width() / img.width(), box.height() / img.height())
            w, h = box.width() / k, box.height() / k
            p.drawImage(QRectF(box), img, QRectF((img.width() - w) / 2, (img.height() - h) / 2, w, h))
        elif isinstance(icon, str):
            p.drawPixmap(QRect(box.center().x() - 13, box.center().y() - 13, 28, 28), pixmap(icon, c["muted"], 28, dpr, 1.8))
        elif icon is not None:
            icon.paint(p, QRect(box.center().x() - 23, box.center().y() - 23, 48, 48))
        if video and dur:
            p.setFont(self.font)
            wide = p.fontMetrics().horizontalAdvance(dur)
            plate = QRect(box.left() + 8, box.bottom() - 31, wide + 32, 24)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 170))
            p.drawRoundedRect(plate, 6, 6)
            p.drawPixmap(QRect(plate.left() + 6, plate.top() + 5, 14, 14), pixmap("play", "#ffffff", 14, dpr, 2.6))
            p.setPen(QColor("#ffffff"))
            p.drawText(plate.adjusted(23, 0, 0, 0), Qt.AlignVCenter | Qt.AlignLeft, dur)
        elif video:
            self._badge(p, QRect(box.left() + 8, box.bottom() - 33, 26, 26), "play", "#000000", "#ffffff", dpr)
        if here:
            self._badge(p, QRect(box.right() - 33, box.bottom() - 33, 26, 26), "pc", "#000000", "#ffffff", dpr)
        p.restore()
        if chosen:
            p.setPen(QPen(QColor(c["ink"]), 3))
            p.drawPath(shape)
            self._badge(p, QRect(box.right() - 33, box.top() + 8, 26, 26), "check", c["accent"], c["accent_text"], dpr)
        elif option.state & QStyle.State_MouseOver:
            p.setPen(QPen(QColor(c["border_hover"]), 2))
            p.drawPath(shape)
        if not name:
            p.restore()
            return
        p.setFont(self.font)
        p.setPen(QColor(c["text"]))
        line = QRect(box.left(), box.bottom() + 6, box.width(), 22)
        p.drawText(line, Qt.AlignVCenter | Qt.AlignLeft | Qt.TextSingleLine,
                   p.fontMetrics().elidedText(name, Qt.ElideMiddle, line.width()))
        p.restore()

    @staticmethod
    def _badge(p, r, glyph, back, ink, dpr):
        p.save()
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(back))
        p.drawEllipse(r)
        p.drawPixmap(QRect(r.left() + 5, r.top() + 5, 16, 16), pixmap(glyph, ink, 16, dpr, 2.6))
        p.restore()


class ShotCell(Cell):
    """Клетка галереи: картинка — с телефона; значок компьютера — файл уже здесь."""

    def sizeHint(self, _option, index):
        return self.page.view.tall if index.data(gallery_view.TALL_ROLE) else self.page.view.cell

    def box(self, rect, index=None):
        top = DAY_H if index is not None and index.data(gallery_view.TALL_ROLE) else 0
        return QRect(rect.left(), rect.top() + top, rect.width() - SHOT_GAP, self.page.view.pic)

    def paint(self, p, option, index):
        if index.data(gallery_view.SHOT_ROLE) is None:   # пустая клетка в конце дня
            return
        super().paint(p, option, index)
        head = index.data(gallery_view.DAY_ROLE)
        if head:
            day, n = head
            font = QFont(self.font)
            font.setPixelSize(17)
            font.setBold(True)
            p.save()
            p.setFont(font)
            p.setPen(QColor(self.page.colors["text"]))
            line = QRect(option.rect.left(), option.rect.top(), option.rect.width() - SHOT_GAP, DAY_H - 6)
            day = p.fontMetrics().elidedText(day, Qt.ElideRight, line.width())
            p.drawText(line, Qt.AlignVCenter | Qt.AlignLeft, day)
            wide = p.fontMetrics().horizontalAdvance(day) + 10
            p.setFont(self.font)
            p.setPen(QColor(self.page.colors["muted"]))
            count = gallery_view.count_text(n)
            if p.fontMetrics().horizontalAdvance(count) <= line.width() - wide:
                p.drawText(line.adjusted(wide, 2, 0, 2), Qt.AlignVCenter | Qt.AlignLeft, count)
            p.restore()

    def look(self, index):
        s = index.data(gallery_view.SHOT_ROLE)
        img = self.page.image(s.id)
        icon = ("play" if s.video else "photo") if img is None and self.page.broken(s.id) else None
        return img, icon, s.video, gallery_view.dur_text(s.dur) if s.dur else "", s.name if self.page.view.names else "", s.id in self.page.here


class SideText(WrapLabel):
    """Под именем телефона: высота — ровно по строкам, иначе под короткой надписью остаётся дыра."""

    def __init__(self, text, name, width):
        super().__init__(text, name)
        self.setContentsMargins(6, 0, 0, 0)
        self.setFixedWidth(width)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)

    def shown(self):
        """Не влезло в строку — делим по точке: «Принимаю 136 из 138» и ниже «1,0 ГБ»."""
        text, room = super().shown(), self.contentsRect().width()
        self.ensurePolished()
        if " · " in text and self.fontMetrics().horizontalAdvance(text) > room:
            text = text.replace(" · ", "\n")
        return text

    def sizeHint(self):
        return QSize(self.width(), self.heightForWidth(self.width()))


class Tip(QFrame):
    """Подсказка у строки «Принимаю…»: полоска, скорость, сколько осталось. Живая: обычная подсказка Qt застывает и сама гаснет."""

    def __init__(self, parent, colors):
        super().__init__(parent, Qt.ToolTip | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
        self.colors, self.seen = colors, []              # seen — (когда, сколько байт) за последние секунды
        for flag in (Qt.WA_TranslucentBackground, Qt.WA_ShowWithoutActivating, Qt.WA_TransparentForMouseEvents):
            self.setAttribute(flag)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(8)
        top = QHBoxLayout()
        self.head, self.speed, self.left = U.label("", "strong"), U.label("", "muted"), U.label("", "muted")
        top.addWidget(self.head)
        top.addStretch()
        top.addWidget(self.speed)
        lay.addLayout(top)
        self.bar = QProgressBar(textVisible=False, maximum=1000)
        lay.addWidget(self.bar)
        lay.addWidget(self.left)
        self.setMinimumWidth(TIP_W)

    paintEvent = U.Popup.paintEvent                      # подложка та же, что у списков

    def rate(self, size):
        """Байт в секунду за последние SPEED_SEC секунд; ещё рано — 0."""
        now = time.monotonic()
        if self.seen and size < self.seen[-1][1]:        # файл пошёл заново
            self.seen = []
        self.seen = [x for x in self.seen if now - x[0] < SPEED_SEC] + [(now, size)]
        took = now - self.seen[0][0]
        return (size - self.seen[0][1]) / took if took > .7 else 0

    def tell(self, done, total, size, plan):
        """plan — сколько байт всего; 0 — телефон не сказал, прикидываем по принятым."""
        rate = self.rate(size)
        rest = max(0, plan - size) if plan else (total - done) * size / done if done else None
        self.head.setText(tr("Принимаю {n} из {total}", n=num(min(done + 1, total)), total=num(total)))
        self.speed.setText(tr("{speed}/с", speed=dupcore.human_size(int(rate))) if rate else "")
        got = tr("{a} из {b}", a=dupcore.human_size(size), b=dupcore.human_size(max(plan, size))) if plan else dupcore.human_size(size)
        self.left.setText(got + " · " + (tr("осталось ≈ {t}", t=dupcore.human_time(max(1, rest / rate))) if rate and rest is not None
                                         else tr("считаю, сколько осталось…")))
        self.bar.setValue(share(done, total, size, plan))


def share(done, total, size, plan):
    """Ход от 0 до 1000: по байтам, если телефон сказал, сколько их всего, иначе по файлам."""
    return int(1000 * min(1, size / plan if plan else done / max(1, total)))


class PhoneBridge(QObject):
    settled = Signal(object)              # {новый файл: где он теперь} — ответили в окне Windows
    phone = Signal()
    folder = Signal(str)
    taken = Signal()
    paired = Signal()
    linked = Signal(str)
    names = Signal(object)                # папки телефонов в Проводнике
    ask = Signal()                        # телефон просится — сверить код


class PhonePage(QWidget):
    outcome = ""                      # чем кончилась последняя работа: ok, warn (не всё вышло), fail; "" — нечего сказать
    title_changed = Signal(str)
    settings_changed = Signal()
    send = Signal(str, object)            # ("compress" / "convert" / "meta", пути)
    finished = Signal(int, object, str)   # сколько, байт, папка — для уведомления

    def __init__(self, cfg, colors, page, apk, icon=""):
        super().__init__(objectName="page")
        self.cfg, self.colors, self.icon = cfg, colors, icon
        self.rc = phonecore.Receiver(self.folder_from_cfg(), page, apk, i18n.LANG,
                                     os.path.join(os.path.dirname(settings.PATH), "phone.pem"))
        self.rc.phones = list(cfg.get("phones", []))
        self.rc.sort, self.rc.browser = bool(cfg.get("phone_sort")), bool(cfg.get("phone_browser"))
        self.rc.on_file = self._got
        self.clashes, self.asking = [], False            # имя было занято: [(прежний файл, новый)]; окно Windows открыто
        self.rc.on_clash = lambda old, new: self.clashes.append((old, new))
        self.bridge = PhoneBridge()
        self.bridge.phone.connect(self._phone_seen)
        self.bridge.settled.connect(self._settled)
        self.rc.on_phone = self.bridge.phone.emit
        self.bridge.folder.connect(self._folder_from_phone)
        self.rc.on_folder = self.bridge.folder.emit
        self.rc.folders = self.recent
        self.bridge.taken.connect(self._taken)
        self.bridge.paired.connect(self._paired)
        self.rc.on_pair = self.bridge.paired.emit
        self.pairing = None               # открытое окно «Подключить …?»
        self.bridge.ask.connect(self._ask_pair, Qt.QueuedConnection)
        self.rc.on_ask = self.bridge.ask.emit
        self.view = "files"               # что справа: принятое (files) или галерея телефона (gallery)
        self.bridge.linked.connect(self._linked)
        self.rc.live.on_change = self.bridge.linked.emit
        self.rc.on_log = lambda phone, text: logs.phone(next((p["name"] for p in self.rc.phones if p["id"] == phone), "?"), text)
        self.rc.on_taken = lambda _path: self.bridge.taken.emit()
        try:
            with open(apk + ".version", encoding="ascii") as f:
                self.rc.apk_version = int(f.read())
        except (OSError, ValueError):
            pass
        self.new = []                     # пришло, но в списке ещё нет: [(путь, размер, время)]
        self.lock = threading.Lock()
        self.linking = False              # человек сам открыл QR-код: подключает ещё телефон
        self.problem = ""                 # почему приём не включился
        self._build()
        self._apply_look()
        self.ticker = QTimer(self, interval=TICK_MS)
        self.ticker.timeout.connect(self._tick)
        self.net = QTimer(self, interval=NET_MS)
        self.net.timeout.connect(self._check_net)
        self.calm = QTimer(self, singleShot=True, interval=REST_MS)
        self.calm.timeout.connect(lambda: self.gallery.phone and self._rest(sure=True))
        self._show_state()
        clashcore.restore(self.recent())
        if cfg.get("phone_on"):
            self.turn_on()
        self._explore()

    @property
    def busy(self):
        return self.rc.on and self.rc.state()[3]

    # ---------- раскладка

    def _build(self):
        self.setProperty("roomy", True)                  # шрифт крупнее
        root = QHBoxLayout(self)
        root.setContentsMargins(20, 20, 24, 16)
        root.setSpacing(24)
        self._build_more()
        self._build_look()
        # слева — телефон, его альбомы и отправка; справа — снимки, принятое, QR-код или что делать дальше
        self.side = QWidget()
        self.side.setFixedWidth(SIDE_W)
        side = QVBoxLayout(self.side)
        side.setContentsMargins(0, 0, 0, 0)
        side.setSpacing(8)
        head = QHBoxLayout()
        head.setSpacing(8)
        self.bar = Ring(self.colors, RING)
        head.addWidget(self.bar, 0, Qt.AlignVCenter)
        words = QVBoxLayout()
        words.setSpacing(0)
        self.btn_phones = GlyphButton(self.colors, "chevron", " ", right=True, name="phone")
        self.btn_phones.clicked.connect(lambda: U.drop(self.phones_menu(), self.btn_phones))
        words.addStretch()
        words.addWidget(self.btn_phones, 0, Qt.AlignLeft)
        self.step_text = SideText("", "muted", SIDE_W - RING - 8)
        words.addWidget(self.step_text)
        self.tip, self.over = Tip(self, self.colors), False
        for x in (self.bar, self.step_text):
            x.installEventFilter(self)
        words.addStretch()
        head.addLayout(words, 1)
        side.addLayout(head)
        side.addSpacing(8)
        self.places = gallery_view.Places(self.colors, self._cover)
        self.places.picked.connect(self.open_place)
        side.addWidget(self.places, 1)
        self.gap = QWidget()                             # вместо списка, когда его нет
        side.addWidget(self.gap, 1)
        self.btn_unsend = QPushButton(objectName="link")
        self.btn_unsend.setToolTip(tr("Открой Duplio на телефоне: там можно сохранить эти файлы. Щёлкни здесь, чтобы передумать."))
        self.btn_unsend.clicked.connect(self.unsend)
        side.addWidget(self.btn_unsend, 0, Qt.AlignHCenter)
        self.btn_link = QPushButton(objectName="link")
        self.btn_link.clicked.connect(self.link)
        side.addWidget(self.btn_link, 0, Qt.AlignHCenter)
        self.btn_send = GlyphButton(self.colors, "up", tr("Отправить на телефон"))
        self.btn_send.clicked.connect(self.send_to_phone)
        side.addWidget(self.btn_send)
        self.btn_on_side = QPushButton(tr("Включить приём"), objectName="accent")
        self.btn_on_side.clicked.connect(self.toggle)
        side.addWidget(self.btn_on_side)
        root.addWidget(self.side)

        self.stack = QStackedWidget()
        root.addWidget(self.stack, 1)
        self._build_code()
        self._build_files()
        self.idle_text = tr("Телефон подключён — снимки и файлы появятся здесь.\n\nНа телефоне открой Duplio и нажми "
                            "«Отправить» или выбери снимки в Галерее: «Поделиться» → Duplio.")
        self.idle = U.label(self.idle_text, "empty", wrap=True)
        self.idle.setAlignment(Qt.AlignCenter)
        self._page(self.idle)
        self.gallery = gallery_view.Gallery(self.colors, self._tell, self.recent, ShotsView(), ShotCell, self._look_button(True), self._more_button())
        self.rc.live.on_trash = lambda phone, what: phone == self.gallery.phone and self.gallery.bridge.trash.emit(what)
        self.gallery.enough = self.rc.enough
        self.gallery.where_to = self._where_to
        self.gallery.quiet = lambda: bool((self.rc.live.about(self.gallery.phone) or {}).get("quiet"))
        self.rc.loans = self.gallery.loans
        self.explorer = explorercore.Service(self.rc, self.icon, gallery_view.album_name, self._phone_name, lambda names: self.bridge.names.emit(names))
        self.bridge.names.connect(lambda names: self._save("phone_explorer_names", names))
        self.rc.live.on_lend = lambda job, i: (self.gallery.lend_refused(job, i), self.explorer.refused(job))
        self.rc.films = self.gallery.films
        self.rc.on_gallery = lambda phone, data: (self.gallery.on_gallery(phone, data), self.explorer.gallery(phone, data))
        self.rc.on_thumbs = lambda phone, side, got: (self.gallery.on_thumbs(phone, side, got), self.explorer.got_thumbs(phone, side, got))
        self.gallery.changed.connect(self._show_places)
        self.stack.addWidget(self.gallery)
        self._build_off()
        self._show_folder()

    def _build_look(self):
        """«Вид»: карточки в галерее и в принятом. Дни и имена — только для галереи: в принятом имена есть всегда."""
        self.looks = U.Popup(self, self.colors)
        self.sizes, group = {}, QButtonGroup(self)
        for key, name in (("small", tr("Мелкие")), ("medium", tr("Средние")), ("big", tr("Крупные"))):
            row = self.sizes[key] = U.PopupPick(name)
            group.addButton(row)
            row.setChecked(key == self.cfg["phone_size"])
            row.clicked.connect(lambda _=False, k=key: self._look("phone_size", k))
            self.looks.lay.addWidget(row)
        self.look_line = QFrame(objectName="line")
        self.look_line.setFixedHeight(1)
        self.looks.lay.addWidget(self.look_line)
        self.look_days, self.look_names = U.PopupRow(tr("По дням")), U.PopupRow(tr("Имена файлов"))
        for row, key in ((self.look_days, "phone_days"), (self.look_names, "phone_names")):
            row.setChecked(self.cfg[key])
            row.clicked.connect(lambda on, k=key: self._look(k, on))
            self.looks.lay.addWidget(row)

    def _look_button(self, gallery=False):
        def show():
            for x in (self.look_line, self.look_days, self.look_names):
                x.setVisible(gallery)
            self.looks.toggle_at(b)
        b = U.icon_button(self.colors, "grid", tr("Вид карточек"), show)
        return b

    def _look(self, key, value):
        self._save(key, value)
        self._apply_look()

    def _apply_look(self):
        k = SIZES[self.cfg["phone_size"]]
        self.gallery.view.set_look(k, self.cfg["phone_names"])
        self.gallery.set_look(self.cfg["phone_days"])
        self.gallery.view.doItemsLayout()
        self.grid.set_look(k)

    def _more_button(self):
        """«⋯» — справа сверху на каждой странице, список у них один."""
        b = GlyphButton(self.colors, "more")
        b.setToolTip(tr("Настройки приёма"))
        b.setAccessibleName(tr("Настройки приёма"))
        b.clicked.connect(lambda: self.more.toggle_at(b))
        self.more_btns.append(b)
        return b

    @property
    def btn_more(self):
        return next((b for b in self.more_btns if b.isVisible()), self.more_btns[0])

    def _page(self, *widgets):
        """Страница справа: сверху только «⋯», остальное — по центру."""
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        lay.addWidget(self._more_button(), 0, Qt.AlignRight)
        lay.addStretch()
        for w in widgets:
            if isinstance(w, QWidget):
                lay.addWidget(w)
            else:
                lay.addLayout(w)
        lay.addStretch()
        self.stack.addWidget(page)

    def _build_off(self):
        """Приём выключен (или сети нет): кольцо, слова и одна кнопка."""
        self.off_ring = Ring(self.colors)
        self.off_title = U.label("", "start", wrap=True)
        self.off_text = U.label("", "muted", wrap=True)
        for w in (self.off_title, self.off_text):
            w.setAlignment(Qt.AlignCenter)
        self.btn_on = QPushButton(tr("Включить приём"), objectName="big")
        self.btn_on.clicked.connect(self.toggle)
        ring, row = QHBoxLayout(), QHBoxLayout()
        ring.addWidget(self.off_ring)
        row.addWidget(self.btn_on, 0, Qt.AlignCenter)
        self._page(ring, self.off_title, self.off_text, row)

    def _build_more(self):
        """«⋯» — настройки приёма: нужны редко, на виду не держим."""
        self.more, self.more_btns = U.Popup(self, self.colors), []
        self.folder_btn = GlyphButton(self.colors, "folder", " ")
        self.folder_btn.clicked.connect(self._pick_folder)
        where = QWidget()
        wl = QHBoxLayout(where)
        wl.setContentsMargins(10, 6, 10, 6)
        wl.setSpacing(12)
        wl.addWidget(U.label(tr("Папка")))
        wl.addStretch()
        wl.addWidget(self.folder_btn)
        self.sort = U.PopupRow(tr("Раскладывать по видам"))
        self.sort.setChecked(self.rc.sort)
        self.sort.toggled.connect(self._sort)
        self.sort.setToolTip(tr("В папки «Фото», «Видео», «Документы» и другие"))
        self.ask = U.PopupRow(tr("Каждый раз спрашивать, куда"))
        self.ask.setChecked(bool(self.cfg.get("phone_ask")))
        self.ask.toggled.connect(lambda on: self._save("phone_ask", on))
        self.ask.setToolTip(tr("Когда забираешь снимки отсюда. Отправленное с телефона ложится в папку выше."))
        self.shelf = U.PopupRow(tr("Телефон в Проводнике"))
        self.shelf.setChecked(bool(self.cfg.get("phone_explorer")))
        self.shelf.toggled.connect(self._shelf)
        self.shelf.setToolTip(tr("Слева в Проводнике появится «Duplio»: внутри — снимки телефона. Места они не занимают, приезжает только то, что откроешь. "
                                 "Отсюда на телефоне ничего не удалить. Нужно «Держать связь» в приложении."))
        self.shelf.setVisible(explorercore.possible())
        self.browser = U.PopupRow(tr("Без приложения, со страницы"))
        self.browser.setChecked(self.rc.browser)
        self.browser.toggled.connect(self._browser)
        self.browser.setToolTip(tr("Файлы отправляют прямо из браузера телефона. Такая передача не шифруется."))
        line = QFrame(objectName="line")
        line.setFixedHeight(1)
        self.btn_off = QPushButton(tr("Выключить приём"))
        self.btn_off.clicked.connect(lambda: (self.more.hide(), self.toggle()))
        self.btn_off.setToolTip(tr("Приём работает и из трея. В чужом Wi\u2011Fi его лучше выключить."))
        for w in (where, self.ask, self.sort, self.shelf, self.browser, line, self.btn_off):
            self.more.lay.addWidget(w)

    def _phone_name(self, phone):
        return short_name(next((p["name"] for p in self.rc.phones if p["id"] == phone), tr("Телефон")))

    def _shelf(self, on):
        """Галочка «Телефон в Проводнике»: включил — папка сразу открывается."""
        self._save("phone_explorer", on)
        self.more.hide()
        if on:
            if self._explore():
                U.open_file(self.cfg["phone_explorer_root"])
        else:
            self.explorer.remove()
            self._save("phone_explorer_root", "")
            self._save("phone_explorer_names", {})

    def _explore(self):
        """Включить папку, если просили."""
        if not self.cfg.get("phone_explorer") or self.explorer.on or not explorercore.possible():
            return self.explorer.on
        if not self.cfg.get("phone_explorer_root"):
            self._save("phone_explorer_root", explorercore.default_root())
        try:
            self.explorer.start(self.cfg["phone_explorer_root"], self.cfg.get("phone_explorer_names"))
            self.explorer.phones([p["id"] for p in self.rc.phones])
        except OSError as e:
            log.warning("Проводник: папка не включилась: %s", e)
            U.warn(self, tr("Папка в Проводнике не включилась.\n\n{err}", err=e)) if self.window().isVisible() else None
        return self.explorer.on

    def _pick_folder(self):
        self.more.hide()
        U.drop(self.folder_menu(), self.btn_more)

    def _build_code(self):
        row = QHBoxLayout()
        row.setSpacing(24)
        row.addStretch()
        self.qr = QrView()
        row.addWidget(self.qr, 0, Qt.AlignVCenter)
        col = QVBoxLayout()
        col.setSpacing(10)
        col.addStretch()
        self.how_title = WrapLabel("", "h2")
        self.how_title.setFixedWidth(HOW_W)
        col.addWidget(self.how_title)
        self.how = WrapLabel("")
        self.how.setFixedWidth(HOW_W)
        col.addWidget(self.how)
        self.address = U.label("", "muted")
        self.address.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.net_hint = WrapLabel(tr("Не открывается? Разреши Duplio доступ к сети, когда спросит Windows, и проверь, что "
                                     "телефон в той же сети Wi-Fi."), "muted")
        self.net_hint.setFixedWidth(HOW_W)
        col.addWidget(self.net_hint)
        col.addStretch()
        row.addLayout(col)
        row.addStretch()
        self.address.setAlignment(Qt.AlignCenter)
        self._page(row, self.address)

    def _build_files(self):
        box = QWidget()
        bl = QVBoxLayout(box)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(12)
        head = QHBoxLayout()
        head.setSpacing(8)
        self.count = U.label("", "h2")
        head.addWidget(self.count)
        self.chosen = U.label("", "muted")
        head.addWidget(self.chosen)
        self.btn_none = U.clear_button(self.colors, lambda: self.grid.leave())
        head.addWidget(self.btn_none)
        self.grid = FilesGrid()
        self.btn_pick = U.pick_button(self.colors, self.grid)
        head.addWidget(self.btn_pick)
        self.btn_all = U.icon_button(self.colors, "check", tr("Выделить все"), lambda: (self.grid.selectAll(), self.grid.setFocus()),
                                     tip=tr("Выделить все") + " (Ctrl+A)")
        head.addWidget(self.btn_all)
        head.addStretch()
        self.btn_do = GlyphButton(self.colors, "chevron", " ", right=True)
        self.btn_do.setToolTip(tr("Сжать, конвертировать, убрать метаданные"))
        self.btn_do.clicked.connect(lambda: U.drop(self.do_menu(), self.btn_do))
        head.addWidget(self.btn_do)
        self.btn_clear = U.icon_button(self.colors, "broom", tr("Очистить"), self.clear_list, tip=tr("Убрать всё из списка. Файлы останутся в папке."))
        head.addWidget(self.btn_clear)
        open_btn = GlyphButton(self.colors, "folder")
        open_btn.setToolTip(tr("Открыть папку"))
        open_btn.setAccessibleName(tr("Открыть папку"))
        open_btn.clicked.connect(self.open_folder)
        head.addWidget(open_btn)
        head.addWidget(self._look_button())
        head.addWidget(self._more_button())
        bl.addLayout(head)
        self.cell = Cell(self)
        self.grid.setItemDelegate(self.cell)
        self.grid.setContextMenuPolicy(Qt.CustomContextMenu)
        self.grid.customContextMenuRequested.connect(self._menu)
        QShortcut(QKeySequence.Copy, self.grid, self.copy, context=Qt.WidgetShortcut)
        self.grid.itemSelectionChanged.connect(self._update_buttons)
        U.Deselect(self.grid)
        self.grid.opened.connect(lambda i: os.path.exists(i.data(PATH_ROLE)) and U.open_file(i.data(PATH_ROLE)))
        self.grid.picked_mode.connect(self._update_buttons)
        bl.addWidget(self.grid, 1)
        self.stack.addWidget(box)

    # ---------- папка

    def recent(self):
        """Папки на выбор, нынешняя первой; пропавшие не предлагаем. Зовёт и поток сервера."""
        out, seen = [], set()
        for p in [self.rc.folder, *self.cfg.get("phone_folders", []), default_folder()]:
            if os.path.normcase(p) not in seen and (p in (self.rc.folder, default_folder()) or os.path.isdir(p)):
                seen.add(os.path.normcase(p))
                out.append(p)
        return out[:RECENT]

    def folder_menu(self):
        menu = QMenu(self)
        for p in self.recent():
            act = menu.addAction(p.replace("&", "&&"), lambda path=p: self.set_folder(path))
            act.setCheckable(True)
            act.setChecked(p == self.rc.folder)
        menu.addSeparator()
        menu.addAction(tr("Выбрать другую"), self.choose)
        return menu

    def _show_folder(self):
        U.show_folder(self.folder_btn, self.rc.folder, tr("Куда класть файлы с телефона"))

    def set_folder(self, path):
        path = os.path.normpath(path)
        if path != self.rc.folder:
            old, self.rc.folder = self.rc.folder, path       # следующий файл ляжет уже сюда
            self._remember(old)
            self._save("phone_folder", path)
        self._show_folder()

    def _remember(self, old):
        """Прежняя папка остаётся среди недавних, нынешняя — первая."""
        rest = [p for p in [old, *self.cfg.get("phone_folders", [])]
                if os.path.normcase(p) != os.path.normcase(self.rc.folder)]
        self.cfg["phone_folders"] = list(dict.fromkeys([self.rc.folder, *rest]))[:RECENT]

    def _folder_from_phone(self, path):
        old = self.folder_from_cfg()
        self._show_folder()
        if os.path.normcase(path) != os.path.normcase(old):
            log.info("С телефона: папку сменили на телефоне")
            self._remember(old)
            self._save("phone_folder", path)

    def folder_from_cfg(self):
        return os.path.normpath(self.cfg.get("phone_folder") or default_folder())

    def choose(self):
        start = self.rc.folder if os.path.isdir(self.rc.folder) else os.path.expanduser("~")
        d = QFileDialog.getExistingDirectory(self, tr("Куда класть файлы с телефона"), start)
        if d:
            self.set_folder(d)

    def _where_to(self, shots):
        """«Забрать на ПК»: в заранее выбранную папку или спросить. False — человек передумал."""
        if not self.cfg.get("phone_ask"):
            return True
        last = self.cfg.get("phone_ask_dir") or self.rc.folder
        start = last if os.path.isdir(last) else os.path.expanduser("~")
        d = QFileDialog.getExistingDirectory(self, tr("Куда сохранить: {n} {files}", n=num(len(shots)), files=plural(len(shots), "файл|файла|файлов", "file|files")), start)
        if not d:
            return False
        d = os.path.normpath(d)
        self._save("phone_ask_dir", d)
        self._remember(d)                                # среди недавних: галерея узнает там забранное
        self._save("phone_folders", self.cfg["phone_folders"])
        self.rc.want([(s.name, s.size, s.mtime) for s in shots], d)
        return True

    def open_folder(self):
        try:
            os.makedirs(self.rc.folder, exist_ok=True)
        except OSError:
            pass
        U.open_file(self.rc.folder)

    def _save(self, key, value):
        self.cfg[key] = value
        self.settings_changed.emit()

    # ---------- включить, выключить, подключить

    def toggle(self):
        if not self.cfg.get("phone_on"):
            self._save("phone_on", True)
            self.turn_on()
            return
        if self.busy and not U.ask_yes_no(self, tr("Файлы ещё идут. Выключить приём? Принятое останется в папке."),
                                          yes=tr("Выключить"), no=tr("Продолжить приём")):
            return
        self._save("phone_on", False)
        self.turn_off()

    def turn_on(self):
        self.net.start()                              # сеть может появиться и позже
        if not phonecore.TOKEN.fullmatch(self.cfg.get("phone_token", "")):
            self._save("phone_token", phonecore.new_token())
        self.rc.token = self.cfg["phone_token"]
        ip = lan_address()
        self.problem = "" if ip else tr("Нет домашней сети. Подключи компьютер к Wi-Fi или кабелю.")
        if ip:
            try:
                self.rc.start(ip)
                self.ticker.start()
            except OSError as e:
                log.warning("С телефона: приём не включился: %s", e)
                self.problem = tr("Приём не включился: {err}", err=e.strerror or e)
        self._show_state()

    def target(self):
        """Кому отправлять файлы: телефону, который сейчас показан; "" — их несколько, и ни один не выбран."""
        ids = [p["id"] for p in self.rc.phones]
        return self.gallery.phone if self.gallery.phone in ids else ids[0] if len(ids) == 1 else ""

    def send_to_phone(self):
        if not self.target():                            # сначала — какому: выбранный так и останется выбранным
            menu = U.Menu(self, self.colors)
            for p in self.rc.phones:
                menu.addAction(short_name(p["name"]).replace("&", "&&"), lambda q=p["id"]: (self.pick_phone(q), self.send_to_phone()))
            U.drop(menu, self.btn_send)
            return
        to = self.target()                               # пока выбирают файлы, показать могли и другой телефон
        paths, _ = QFileDialog.getOpenFileNames(self, tr("Что отправить на «{name}»", name=self._phone_name(to)))
        if paths and self.rc.on:
            self.rc.send_out(paths, to)
            self._ring(0, "wait")
            self.step_text.setText(tr("Открой Duplio на телефоне и нажми «Сохранить»."))
            self._show_out()

    def unsend(self):
        self.rc.clear_out(self.target())
        self._ring(0, "wait")
        self.step_text.setText(self._waiting())
        self._show_out()

    def _away(self):
        """Телефон держит постоянную связь, но сейчас её нет: компьютер только включился или телефон не дома."""
        return not self.gallery.online and any(p.get("at") for p in self.rc.phones)

    def _waiting(self):
        if self._away():
            return tr("Не на связи")
        if self.rc.phones and self.gallery.phone:
            return tr("На связи") if self.gallery.online else tr("Не на связи")
        return tr("Жду файлы") if self.rc.phones or self.rc.browser else tr("Жду телефон")

    def _rest(self, sure=False):
        """Ничего не идёт и сказать нечего — под именем снова, есть ли связь. sure — и вместо итога."""
        if sure and self.rc.on and not self.busy and not self.rc.out(self.target()):
            self._ring(0, "wait")
            self.step_text.setText(self._waiting())
        elif self.step_text.text() in (tr("Жду файлы"), tr("Жду телефон"), tr("На связи"), tr("Не на связи"), tr("Телефон подключён"),
                                     tr("Телефон на связи")) and self.rc.on and not self.busy:
            self.step_text.setText(self._waiting())

    def _ring(self, value, kind):
        """Кольцо — о том же, что и надпись под ним; идёт приём — его ход важнее."""
        if not self.busy:
            self.bar.setValue(value)
            self.bar.look(kind)

    def _taken(self):
        if not self.rc.out(self.target()):
            self._ring(1000, "done")
            self.step_text.setText(tr("Телефон всё забрал"))
        self._show_out()

    def _show_out(self):
        """Кнопка отправки и сколько файлов телефон ещё не забрал."""
        n, many = len(self.rc.out(self.target())), len(self.rc.phones) > 1 and self.target()
        self.btn_unsend.setText(tr("Ждут телефон: {n} · Отменить", n=num(n)))
        self.btn_unsend.setVisible(self.rc.on and n > 0)
        self.btn_send.setVisible(self.rc.on and bool(self.rc.phones))
        name = self._phone_name(self.target()) if many else ""
        fm = QFontMetrics(self.btn_send.font())
        self.btn_send.setText(tr("На «{name}»", name=fm.elidedText(name, Qt.ElideRight, SIDE_W - 64 - fm.horizontalAdvance(tr("На «{name}»", name="")))) if many
                              else tr("Отправить на телефон"))
        self.btn_send.setToolTip(U.tip(tr("Файлы уйдут на «{name}»", name=name)) if many else "")

    def turn_off(self):
        self.net.stop()
        self.rc.stop()
        self.ticker.stop()
        self._flush()
        self.problem, self.linking = "", False
        self._show_state()
        self.title_changed.emit(U.APP_TITLE)

    def _check_net(self):
        """Компьютер сменил адрес (другая сеть, роутер выдал новый) — переезжаем; посреди приёма — нет."""
        ip = lan_address()
        if self.busy or (self.rc.on and ip == self.rc.ip) or not (ip or self.rc.on):
            return
        self.rc.stop()
        self.turn_on()

    def _sort(self, on):
        self.rc.sort = on                             # следующий файл — уже по-новому; прежние не трогаем
        self._save("phone_sort", on)

    def _browser(self, on):
        self.rc.browser = on
        self._save("phone_browser", on)

    def _paired(self):
        """Телефон подключился или отключился сам."""
        new = {p["id"] for p in self.rc.phones} - {p["id"] for p in self.cfg.get("phones", [])}
        self._save("phones", list(self.rc.phones))
        if new:
            self.linking = False                      # подключился — код больше не нужен
        self._show_code()
        self._show_out()
        self.explorer.phones([p["id"] for p in self.rc.phones])
        self._linked("")                              # отключённого телефона галерея больше не касается
        if new and not self.busy:
            self.step_text.setText(tr("Телефон подключён"))

    def _ask_pair(self):
        """Окно с кодом. Телефон ушёл или вышло время — закроется само (_tick)."""
        if self.pairing is not None:                     # попросился другой: прежний вопрос уже ни о чём
            self.pairing.finish(None)
            QTimer.singleShot(0, self._ask_pair)
            return
        got = self.rc.asking()
        self._show_code()                                # ключ сгорел — на экране новый
        if not got:
            return
        top = self.window()
        if (not top.isVisible() or top.isMinimized()) and hasattr(top, "bring_back"):
            top.bring_back()
        self.pairing = PairDialog(self, short_name(got[0]), got[1])
        yes = self.pairing.ask()
        self.pairing = None
        if self.rc.asking() == got:                      # не чужой вопрос, появившийся следом
            self.rc.answer(yes is True)

    def link(self):
        """Показать QR-код, чтобы подключить ещё телефон, — и обратно."""
        self.linking = not self.linking
        self._show()

    def phones_menu(self):
        menu = U.Menu(self, self.colors)
        if len(self.rc.phones) > 1:                      # чьи снимки показывать
            for p in self.rc.phones:
                on = (self.rc.live.about(p["id"]) or {}).get("on")
                act = menu.addAction((short_name(p["name"]) if on else tr("{name} · не на связи", name=short_name(p["name"]))).replace("&", "&&"),
                                     lambda q=p["id"]: self.pick_phone(q))
                act.setCheckable(True)
                act.setChecked(p["id"] == self.gallery.phone)
            menu.addSeparator()
        menu.addAction(tr("Подключить ещё телефон"), lambda: self.linking or self.link())
        menu.addSeparator()
        for p in self.rc.phones:
            menu.danger(tr("Отключить: {name}", name=short_name(p["name"])).replace("&", "&&"), lambda q=p: self.drop_phone(q))
        if len(self.rc.phones) > 1:
            menu.addSeparator()
            menu.danger(tr("Отключить все телефоны"), self.forget)
        return menu

    def pick_phone(self, phone):
        """Показать снимки другого телефона. Выбор помним."""
        self._save("phone_gallery", phone)
        self.linking = False
        self.gallery.choose(phone)
        self._linked(phone)
        self.show_view("gallery")
        self._show_code()
        self._show_out()
        if self.rc.out(phone):
            self.step_text.setText(tr("Открой Duplio на телефоне и нажми «Сохранить»."))

    def drop_phone(self, phone):
        if self.busy:
            U.warn(self, tr("Файлы ещё идут — дождись конца."))
            return
        if U.ask_yes_no(self, tr("Отключить {name}? Чтобы снова отправлять файлы, QR-код придётся отсканировать ещё раз.",
                                 name=phone["name"]), yes=tr("Отключить"), danger=True):
            if len(self.rc.phones) == 1:
                self._drop_all()                      # последний: и ждущие его файлы, и прежний код — прочь
            else:
                self.rc.unpair(phone["id"])

    def forget(self):
        if self.busy:
            U.warn(self, tr("Файлы ещё идут — дождись конца."))
            return
        if not U.ask_yes_no(self, tr("Отключить все телефоны? Чтобы снова отправлять файлы, QR-код придётся "
                                     "отсканировать ещё раз."), yes=tr("Отключить"), danger=True):
            return
        self._drop_all()

    def _drop_all(self):
        self._save("phone_token", phonecore.new_token())
        self.rc.unpair()
        self.rc.answer(False)
        self.rc.key = ""                              # и снятый кем-то QR-код больше не годится
        self.rc.clear_out()                           # новый телефон чужих файлов не увидит
        self.rc.stop()
        self.turn_on()

    def shutdown(self):
        """Выход из программы: порт отпустить, недопринятое убрать."""
        self.net.stop()
        self.ticker.stop()
        if self.pairing is not None:
            self.pairing.finish(None)
        self.gallery.cancel()
        self.explorer.stop()
        self.rc.live.on_change = lambda _phone: None     # связь рвётся уже после окна — говорить некому
        self.rc.stop()

    # ---------- что на экране

    def _show(self):
        """Что на экране: приём выключен, QR-код, снимки телефона, принятое или подсказка «телефон подключён»."""
        on, has, phones = self.rc.on, bool(self.grid.count()), bool(self.rc.phones)
        self.linking = self.linking and on
        can = on and phones and bool(self.gallery.phone)
        page = 0 if self.linking else 3 if can and self.view != "files" else 1 if has else 4 if not on else 2 if phones else 0
        self.stack.setCurrentIndex(page)
        self.idle.setText(tr("Телефон пока не на связи.\n\nОткрой на нём Duplio — и снимки появятся здесь.") if self._away() else self.idle_text)
        self.side.setVisible(on and phones or has)
        self.places.setVisible(can)
        self.gap.setVisible(not can)
        self.btn_link.setText(tr("Назад") if self.linking else tr("Подключить телефон"))
        self.btn_link.setVisible(self.linking or on and has and not phones)
        self.btn_on_side.setVisible(has and not self.cfg.get("phone_on"))
        self._show_places()
        self._update_buttons()

    def _show_places(self):
        g = self.gallery
        if not self.places.isHidden():
            n = self.grid.count()
            self.places.set_rows([("all", tr("Все снимки"), len(g.all), g.all[0] if g.all else None),
                                  *((("album", a), gallery_view.album_name(a), k, s) for a, k, s in g.albums), None,
                                  ("files", tr("Принятое"), n, self.grid.item(0).data(PATH_ROLE) if n else None)],
                                 "" if self.linking else "files" if self.view == "files" else
                                 "all" if g.album is None else ("album", g.album))
            self.places.viewport().update()

    def _cover(self, key, what):
        """Обложка строки слева или None."""
        return None if what is None else self.cell.picture(what) if key == "files" else self.gallery.image(what.id)

    def open_place(self, key):
        self.linking = False
        if key != "files":
            self.gallery.open_album(None if key == "all" else key[1])
        self.show_view("files" if key == "files" else "gallery")

    # ---------- галерея телефона

    def _tell(self, msg):
        if msg.get("do") == "rest" and self.explorer.on:      # галерею закрыли, а перемены нужны ещё и папке в Проводнике
            return True
        return self.rc.live.say(self.gallery.phone, msg)

    def show_view(self, key):
        self.view = key
        self._show()
        self._watch()

    def _linked(self, phone):
        self.explorer.linked(phone)
        self._link_gallery(phone)

    def _link_gallery(self, phone):
        """Телефон, который держит связь, появился или пропал. Галерея — у того, кто на связи."""
        ready = [p["id"] for p in self.rc.phones if "gallery" in ((s := self.rc.live.about(p["id"])) or {}).get("can", ())
                 and s["on"]]
        first = not self.gallery.phone
        mine, chosen = {p["id"] for p in self.rc.phones}, self.cfg.get("phone_gallery")
        want = self.gallery.phone if self.gallery.phone in mine else chosen if chosen in mine else ""      # сам на другой телефон не перескакивает
        if want and want != self.gallery.phone:
            self.gallery.choose(want)
        now = want if want in ready else ready[0] if ready and not want else ""
        if not now and self.gallery.phone and not any(p["id"] == self.gallery.phone for p in self.rc.phones):
            self.gallery.set_online(True, "")            # телефон отключили совсем — и его снимки со вкладки долой
        if now and phone == now:
            self.gallery.set_online(False)               # связь новая: список спросить заново
        self.gallery.can_trash = "trash" in ((self.rc.live.about(now) or {}).get("can") or ()) if now else False
        self.gallery.can_stop = "getstop" in ((self.rc.live.about(now) or {}).get("can") or ()) if now else False
        self.gallery.can_film = "film" in ((self.rc.live.about(now) or {}).get("can") or ()) if now else False
        self.gallery.can_lend = "lend" in ((self.rc.live.about(now) or {}).get("can") or ()) if now else False
        self.gallery.set_online(bool(now), now)
        for p in set(self.gallery.saved) - mine:         # отключённых не помним
            self.gallery.forget_phone(p)
        if first and now and not self.grid.count():
            self.view = "gallery"
        self._name_phone()
        self._rest(sure=bool(self.gallery.phone) and not now)      # связь пропала — это важнее старого итога
        self._show()
        self._watch()

    def _watch(self):
        """Телефон досылает снимки, только пока на галерею и правда смотрят."""
        self.gallery.watch(self.gallery.isVisible() and not self.window().isMinimized())

    def _show_state(self):
        on = self.rc.on
        want = bool(self.cfg.get("phone_on"))
        self.btn_on.setVisible(not want)
        self.off_title.setText(tr("Приём выключен") if not want else tr("Приём не работает"))
        self.off_text.setText(self.problem or tr("Включи — и фото, видео и файлы с телефона будут приходить по домашнему Wi-Fi."))
        self.btn_off.setVisible(want)
        self.how_title.setText(tr("Подключи телефон — один раз"))
        self.how.setText(tr("1. Наведи камеру телефона на код и открой ссылку.\n"
                            "2. Поставь приложение и нажми «Открыть в приложении».\n"
                            "3. Готово: телефон связан, пока не отключишь. Всё идёт зашифрованным."))
        self.step_text.setText(self._waiting() if on else tr("Приём выключен") if not want else self.problem)
        self.bar.setValue(0)
        self.bar.look("wait" if on else "off")
        self._show_code()
        self._show_out()

    def _show_code(self):
        """Код на экране — всегда годный: подключился телефон — ключ в нём уже новый."""
        self.qr.set_text(self.rc.url)
        self.address.setText(self.rc.url)
        self._name_phone()
        self._show()

    def _name_phone(self):
        """Имя слева — того телефона, чьи снимки показаны."""
        n = len(self.rc.phones)
        shown = next((p["name"] for p in self.rc.phones if p["id"] == self.gallery.phone or n == 1), "")
        name = shown or tr("Телефонов: {n}", n=num(n))
        font = QFont(self.btn_phones.font())             # до показа стиль ещё не надет — меряем тем, что в нём записано
        font.setPixelSize(17)
        font.setBold(True)
        self.btn_phones.setText(QFontMetrics(font).elidedText(short_name(name), Qt.ElideRight, SIDE_W - RING - 8 - 12 - 24 - 12))
        self.btn_phones.setToolTip(U.tip(name + "\n" + (tr("Выбрать телефон, подключить ещё или отключить") if n > 1 else tr("Подключить ещё или отключить"))))
        self.btn_phones.updateGeometry()
        self.btn_phones.setVisible(self.rc.on and n > 0)

    def _phone_seen(self):
        if self.rc.on and not self.busy and not self.grid.count():
            self.step_text.setText(tr("Телефон на связи"))

    def _got(self, path, size):                       # из потока сервера
        with self.lock:
            self.new.append((path, size, time.time()))

    def _flush(self):
        """Пришедшее — в список одной пачкой, свежее — первым."""
        with self.lock:
            new, self.new = self.new, []
        if not new:
            return
        self.grid.setUpdatesEnabled(False)
        for path, size, when in new:
            it = QListWidgetItem(os.path.basename(path))
            it.setData(PATH_ROLE, path)
            it.setToolTip(f"{path}\n{dupcore.human_size(size)} · {time.strftime('%H:%M', time.localtime(when))}")
            self.grid.insertItem(0, it)
        while self.grid.count() > MAX_ROWS:
            self.grid.takeItem(self.grid.count() - 1)
        self.grid.setUpdatesEnabled(True)
        self.gallery.files_came()
        self._show()

    def eventFilter(self, obj, ev):
        if ev.type() in (QEvent.Enter, QEvent.Leave, QEvent.Hide):
            self.over = ev.type() == QEvent.Enter
            self._show_tip()
        return False

    def _show_tip(self):
        """Подсказка видна, пока мышь на кольце или строке под именем и файлы идут."""
        if not (self.over and self.busy):
            self.tip.hide()
            return
        if not self.tip.isVisible():
            self.tip.ensurePolished()
            self.tip.adjustSize()
            self.tip.move(U.under(self.step_text, self.tip.size()))
            self.tip.show()

    def _ask_clashes(self):
        """Имена совпали, а файлы разные — спрашивает сама Windows. Окно спрятано или идёт приём — потом."""
        if self.asking or not self.clashes or self.busy or not self.window().isVisible() or self.window().isMinimized():
            return
        pairs, self.clashes = self.clashes, []
        self.asking, hwnd = True, int(self.window().winId())

        def work():
            try:
                got = clashcore.resolve(pairs, tr("Новые с телефона"), hwnd)
            except Exception:                            # файлы целы: либо на месте, либо вернёт restore
                log.exception("Одинаковые имена: ошибка")
                got = {}
            self.bridge.settled.emit(got)
        threading.Thread(target=work, daemon=True).start()

    def _settled(self, got):
        self.asking = False
        for n in range(self.grid.count() - 1, -1, -1):
            it = self.grid.item(n)
            now = got.get(it.data(PATH_ROLE))
            if now == "":
                self.grid.takeItem(n)
            elif now:
                it.setData(PATH_ROLE, now)
                it.setText(os.path.basename(now))
        self.gallery.files_came()
        self._show()

    def _tick(self):
        done, total, size, going = self.rc.state()
        self._watch()
        if self.pairing is not None and self.rc.asking() is None:
            self.pairing.finish(None)
        if self.rc.key_old():
            self.rc.new_key()
            self._show_code()
        end = self.rc.take_finished()                 # до _flush: всё принятое к этому моменту уже в self.new
        self._flush()
        if end:
            self._done(*end)
        elif going:
            plan = self.rc.plan()
            part = share(done, total, size, plan)
            self.tip.tell(done, total, size, plan)
            self.bar.setValue(part)
            self.bar.look("go")
            self.step_text.setText(tr("Принимаю {n} из {total} · {size}", n=num(min(done + 1, total)), total=num(total),
                                      size=dupcore.human_size(size)))
            self.title_changed.emit(tr("{app} — принимаю, {pct}%", app=U.APP_TITLE, pct=part // 10))
        else:
            self.tip.seen = []
            self._ask_clashes()
        self._show_tip()

    def _done(self, n, size, total):
        self.title_changed.emit(U.APP_TITLE)
        if not total:                                    # отменили раньше, чем дошёл хоть один
            self._rest(sure=True)
            return
        log.info("С телефона: принято %d из %d, %s", n, total, dupcore.human_size(size))
        self.bar.setValue(int(1000 * n / max(1, total)))
        self.bar.look("done" if n >= total else "wait")
        self.calm.start()
        self.outcome = "ok" if n >= total else "warn"
        self.step_text.setText(tr("Принято: {n} · {size}", n=num(n), size=dupcore.human_size(size)) if n >= total else
                               tr("Принято {n} из {total} — остальное телефон не прислал", n=num(n), total=num(total)))
        if n:
            self.finished.emit(n, size, self.rc.last_folder)

    # ---------- список

    def copy(self):
        if self.selected():
            gallery_view.to_clipboard(self.selected())

    def _menu(self, pos):
        paths = self.selected()
        if self.grid.itemAt(pos) is None or not paths:
            return
        menu = QMenu(self)
        menu.addAction(tr("Открыть"), lambda: U.open_file(paths[0]))
        menu.addAction(tr("Показать в папке"), lambda: U.reveal(paths[0]))
        menu.addAction(tr("Копировать"), self.copy)
        menu.addSeparator()
        self.do_menu(menu)
        menu.exec(self.grid.viewport().mapToGlobal(pos))

    def _paths(self, items):
        return [p for p in (it.data(PATH_ROLE) for it in items) if os.path.exists(p)]

    def selected(self):
        return self._paths(sorted(self.grid.selectedItems(), key=self.grid.row))

    def do_menu(self, menu=None):
        """Дальше с файлами: с выбранными, а если ничего не выбрано — со всеми."""
        menu = menu or QMenu(self)
        for key, name in SEND.items():
            menu.addAction(tr(name), lambda k=key: self.send.emit(k, self.selected() or self._paths(
                [self.grid.item(i) for i in range(self.grid.count())])))
        return menu

    def _update_buttons(self):
        n, some = self.grid.count(), len(self.grid.selectedItems())
        self.count.setText(tr("Принято: {n} {files}", n=num(n), files=plural(n, "файл|файла|файлов", "file|files")))
        self.chosen.setText(tr("выбрано: {n}", n=num(some)) if some else "")
        self.grid.settle()
        self.btn_none.setVisible(self.grid.picking)
        self.btn_pick.setVisible(bool(n) and not self.grid.picking)
        self.btn_all.setVisible(some < n)
        self.btn_do.setText(tr("Что сделать с выбранными") if some else tr("Что сделать со всеми"))
        self.btn_do.updateGeometry()

    def clear_list(self):
        self.grid.clear()
        self._show()
        if not self.busy:
            self._show_state()
