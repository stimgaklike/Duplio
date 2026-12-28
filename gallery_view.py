"""«Галерея телефона» на вкладке «С телефона»: снимки по дням, альбомы, забрать и убрать в корзину. Логика — в gallerycore.py.

Картинки просим только для того, что на экране (и на экран вперёд); сами файлы — по «Забрать на компьютер».
"""

import os
import threading
import time

from PySide6.QtCore import QAbstractListModel, QItemSelection, QItemSelectionModel, QModelIndex, QMimeData, QObject, QPoint, QRect, QRectF, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (QColor, QFont, QGuiApplication, QImage, QImageReader, QKeySequence, QPainter, QPainterPath, QPixmap, QShortcut, QStandardItem,
                           QStandardItemModel)
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QListView, QMenu, QPushButton, QSizePolicy, QStackedWidget, QStyle,
                               QStyledItemDelegate, QVBoxLayout, QWidget)

import dupcore
import gallerycore
import ui_util as U
from glyphs import GlyphButton, pixmap
from i18n import num, plural, tr
from logs import log

SHOT_ROLE, DAY_ROLE, TALL_ROLE = Qt.UserRole, Qt.UserRole + 1, Qt.UserRole + 2
IMAGES = 400                     # раскрытых картинок держим
COPY_MAX = 50                    # больше за раз не копируем: картинки едут с телефона


def day_text(ms):
    """«Сегодня», «Вчера» или дата; год — только если он не нынешний."""
    t, now = time.localtime(ms / 1000), time.localtime()
    if t[:3] == now[:3]:
        return tr("Сегодня")
    if t[:3] == time.localtime(time.time() - 86400)[:3]:
        return tr("Вчера")
    months = tr("января|февраля|марта|апреля|мая|июня|июля|августа|сентября|октября|ноября|декабря").split("|")
    if t.tm_year == now.tm_year:
        return tr("{d} {month}", d=t.tm_mday, month=months[t.tm_mon - 1])
    return tr("{d} {month} {y}", d=t.tm_mday, month=months[t.tm_mon - 1], y=t.tm_year)


def dur_text(ms):
    s = ms // 1000
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


def album_name(album):
    """Как альбом зовётся у людей: Android называет папку камеры Camera."""
    known = {"": tr("Без альбома"), "Camera": tr("Камера"), "Screenshots": tr("Скриншоты")}
    return known.get(album, album)


def count_text(n):
    return f"{num(n)} {plural(n, 'снимок|снимка|снимков', 'item|items')}"


def to_clipboard(paths):
    """Файлы — в буфер обмена; один снимок — ещё и самой картинкой: её берут и те, кто файлы вставлять не умеет."""
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(p) for p in paths])
    if len(paths) == 1 and os.path.splitext(paths[0])[1].lower() not in dupcore.VIDEO_EXT:
        reader = QImageReader(paths[0])
        reader.setAutoTransform(True)
        img = reader.read()
        if not img.isNull():
            mime.setImageData(img)
    QGuiApplication.clipboard().setMimeData(mime)


def forget_copied():
    """Выход: скопированное стереть, если его уже никто не вставит. Ещё в буфере — оставить: снесём при следующем запуске."""
    mime = QGuiApplication.clipboard().mimeData()        # None — буфер пуст
    if not any(os.path.normcase(os.path.normpath(u.toLocalFile())).startswith(os.path.normcase(gallerycore.WORK))
               for u in (mime.urls() if mime else [])):
        gallerycore.clean_work()


class ShotsModel(QAbstractListModel):
    """Снимки по дням: каждый день — с новой строки, поэтому клеток больше, чем снимков (пустые — в конце дня)."""

    def __init__(self):
        super().__init__()
        self.items, self.cells, self.rows, self.cols = [], [], {}, 1
        self.days, self.tall = {}, bytearray()           # строка → сколько снимков в этот день; 1 — ряд с днём сверху

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.cells)

    def flags(self, index):
        if index.isValid() and self.cells[index.row()][0] is not None:
            return Qt.ItemIsEnabled | Qt.ItemIsSelectable
        return Qt.NoItemFlags

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid() or index.row() >= len(self.cells):
            return None
        s, day = self.cells[index.row()]
        if role == SHOT_ROLE:
            return s
        if role == DAY_ROLE:
            return (day, self.days[index.row()]) if day else None
        if role == TALL_ROLE:
            return self.tall[index.row()]
        if s is None:
            return None
        if role in (Qt.DisplayRole, Qt.AccessibleTextRole):
            return s.name
        if role == Qt.ToolTipRole:
            when = time.strftime("%H:%M", time.localtime(s.when / 1000))
            return f"{s.name}\n{day_text(s.when)}, {when} · {dupcore.human_size(s.size)}\n{album_name(s.album)}"
        return None

    def set_items(self, items, cols):
        self.beginResetModel()
        self.items, self.cols = items, cols
        days = {}                                        # localtime на каждый снимок — долго: один ответ на четверть часа

        def day(ms):
            key = ms // 900_000
            if key not in days:
                days[key] = day_text(ms)
            return days[key]
        self.cells = gallerycore.by_day(items, cols, day)
        self.rows = {s.id: n for n, (s, _d) in enumerate(self.cells) if s is not None}
        self.days, self.tall, last = {}, bytearray(len(self.cells) + cols), 0
        for n, (s, head) in enumerate(self.cells):
            if head:
                self.days[n], last = 0, n
                self.tall[n:n + cols] = b"\1" * cols
            if s is not None:
                self.days[last] += 1
        self.endResetModel()

    def index_of(self, shot_id):
        return self.index(self.rows[shot_id]) if shot_id in self.rows else QModelIndex()


class Places(QListView):
    """Столбец слева: все снимки, альбомы и принятое — обложка, название, сколько. Открывает и щелчок, и стрелки."""

    picked = Signal(object)               # "all", "files" или ("album", название)
    ROW, GAP_ROW, PIC = 54, 17, 40

    def __init__(self, colors, cover):
        super().__init__()
        self.colors, self.cover, self.rows, self.quiet = colors, cover, [], False
        self.setObjectName("places")
        self.setModel(QStandardItemModel(self))
        self.setItemDelegate(PlaceRow(self))
        self.setMouseTracking(True)
        self.setEditTriggers(QListView.NoEditTriggers)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QListView.ScrollPerPixel)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Expanding)
        self.selectionModel().currentChanged.connect(self._current)

    def _current(self, index, _old):
        if not self.quiet and index.isValid() and self.rows[index.row()]:
            self.picked.emit(self.rows[index.row()][0])

    def set_rows(self, rows, current):
        """rows: (ключ, название, сколько, обложка) или None — черта."""
        self.quiet = True
        if rows != self.rows:
            at = self.verticalScrollBar().value()
            self.rows = rows
            self.model().clear()
            for r in rows:
                it = QStandardItem(r[1] if r else "")
                it.setData(f"{r[1]}, {num(r[2])}" if r else "", Qt.AccessibleTextRole)
                it.setToolTip(r[1] if r else "")
                it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable if r else Qt.NoItemFlags)
                self.model().appendRow(it)
            self.verticalScrollBar().setValue(at)
        n = next((n for n, r in enumerate(rows) if r and r[0] == current), -1)
        if n != self.currentIndex().row():
            self.setCurrentIndex(self.model().index(n, 0))
        self.quiet = False

    def index_of(self, key):
        return self.model().index(next(n for n, r in enumerate(self.rows) if r and r[0] == key), 0)


class PlaceRow(QStyledItemDelegate):
    def sizeHint(self, _option, index):
        box = self.parent()
        return QSize(10, box.ROW if box.rows[index.row()] else box.GAP_ROW)

    def paint(self, p, option, index):
        box, r = self.parent(), option.rect
        row, c, dpr = box.rows[index.row()], box.colors, p.device().devicePixelRatioF()
        if row is None:
            p.fillRect(QRect(r.left() + 10, r.center().y(), r.width() - 20, 1), QColor(c["border"]))
            return
        key, name, n, cover = row
        on = bool(option.state & QStyle.State_Selected)
        p.save()
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        p.setPen(Qt.NoPen)
        if on or option.state & QStyle.State_MouseOver:
            p.setBrush(QColor(c["selection"] if on else c["surface2"]))
            p.drawRoundedRect(QRectF(r).adjusted(0, 1, 0, -1), 10, 10)
        pic = QRect(r.left() + 8, r.top() + (r.height() - box.PIC) // 2, box.PIC, box.PIC)
        shape = QPainterPath()
        shape.addRoundedRect(QRectF(pic), 8, 8)
        img = box.cover(key, cover)
        p.save()
        p.setClipPath(shape)
        p.fillRect(pic, QColor(c["surface2"] if not on else c["bg"]))
        if img is not None:
            side = min(img.width(), img.height())
            p.drawImage(QRectF(pic), img, QRectF((img.width() - side) / 2, (img.height() - side) / 2, side, side))
        else:
            p.drawPixmap(pic.left() + 10, pic.top() + 10, pixmap("down" if key == "files" else "photo", c["muted"], 20, dpr, 1.8))
        p.restore()
        font = QFont(box.font())
        font.setPixelSize(14)
        p.setFont(font)
        p.setPen(QColor(c["muted"]))
        count = num(n)
        wide = p.fontMetrics().horizontalAdvance(count)
        p.drawText(r.adjusted(0, 0, -10, 0), Qt.AlignVCenter | Qt.AlignRight, count)
        font.setPixelSize(15)
        font.setBold(on)
        p.setFont(font)
        p.setPen(QColor(c["text"]))
        line = QRect(pic.right() + 12, r.top(), r.right() - pic.right() - wide - 32, r.height())
        p.drawText(line, Qt.AlignVCenter | Qt.AlignLeft | Qt.TextSingleLine, p.fontMetrics().elidedText(name, Qt.ElideRight, line.width()))
        p.restore()


class BigView(QDialog):
    """Снимок крупно: стрелки — соседние, пробел или Esc — закрыть. Сам файл при этом остаётся на телефоне."""

    def __init__(self, box, row):
        super().__init__(box.window())
        self.box, self.row, self.img = box, row, None
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setWindowTitle(tr("Галерея телефона"))
        self.resize(1100, 780)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 16, 20, 16)
        lay.setSpacing(10)
        top = QHBoxLayout()
        self.title = U.label("", "h2")
        top.addWidget(self.title)
        top.addStretch()
        self.about = U.label("", "muted")
        top.addWidget(self.about)
        lay.addLayout(top)
        self.view = QLabel(objectName="thumb", alignment=Qt.AlignCenter)
        self.view.setMinimumSize(400, 300)
        self.view.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self.view.setContextMenuPolicy(Qt.CustomContextMenu)
        self.view.customContextMenuRequested.connect(lambda pos: self.shot() and self.box.row_menu(
            self.box.model.items.index(self.shot()), big=self).exec(self.view.mapToGlobal(pos)))
        lay.addWidget(self.view, 1)
        low = QHBoxLayout()
        low.setSpacing(8)
        for text, d in ((tr("← Новее"), -1), (tr("Старее →"), 1)):
            b = QPushButton(text)
            b.clicked.connect(lambda _=False, d=d: self.go(d))
            low.addWidget(b)
        self.note = U.label("", "muted")
        low.addWidget(self.note)
        low.addStretch()
        self.btn_copy = QPushButton(tr("Копировать"))
        self.btn_copy.clicked.connect(lambda: self.shot() and self.box.copy([self.shot()]))
        low.addWidget(self.btn_copy)
        self.btn_trash = GlyphButton(box.colors, "trash", tr("Удалить…"), name="dangerPlain")
        self.btn_trash.clicked.connect(lambda: self.shot() and self.box.trash([self.shot()]))
        low.addWidget(self.btn_trash)
        self.btn = QPushButton(objectName="accent")
        self.btn.clicked.connect(self.act)
        low.addWidget(self.btn)
        lay.addLayout(low)
        for key, fn in ((Qt.Key_Left, lambda: self.go(-1)), (Qt.Key_Right, lambda: self.go(1)), (Qt.Key_Space, self.close),
                        (Qt.Key_Delete, self.btn_trash.click), (QKeySequence.Copy, self.btn_copy.click)):
            QShortcut(QKeySequence(key), self, activated=fn)
        self.show_current()

    def shot(self):
        items = self.box.model.items
        return items[min(self.row, len(items) - 1)] if items else None

    def go(self, d):
        self.row = max(0, min(len(self.box.model.items) - 1, self.row + d))
        self.show_current()

    def act(self):
        s = self.shot()
        if s is None:
            return
        if s.id in self.box.here:
            U.open_file(self.box.here[s.id])
        else:
            self.box.take([s])
            self.sync()

    def show_current(self):
        s = self.shot()
        if s is None:
            self.close()
            return
        self.id = s.id
        self.title.setText(self.title.fontMetrics().elidedText(s.name, Qt.ElideMiddle, 520))
        self.about.setText(f"{day_text(s.when)}, {time.strftime('%H:%M', time.localtime(s.when / 1000))} · {dupcore.human_size(s.size)}")
        self.img = self.box.image(s.id)                  # пока едет крупная — мелкая
        self.box.ask_big(s.id)
        self.sync()
        self.draw()

    def big(self, i, jpeg):
        if i == getattr(self, "id", None) and jpeg:
            img = QImage.fromData(jpeg)
            if not img.isNull():
                self.img = img
                self.draw()

    def sync(self):
        s = self.shot()
        if s is None:
            return
        if s.id != getattr(self, "id", s.id):            # этот снимок убрали — показываем тот, что встал на его место
            self.show_current()
            return
        here, asked = s.id in self.box.here, s.id in self.box.asked
        self.btn_trash.setEnabled(self.box.online and self.box.can_trash)
        U.why(self.btn_trash, self.box.why_no_trash())
        self.btn_copy.setEnabled(not self.box.why_no_copy([s]))
        U.why(self.btn_copy, self.box.why_no_copy([s]))
        self.btn.setText(tr("Открыть файл") if here else tr("Забираю…") if asked else tr("Забрать на компьютер"))
        self.btn.setEnabled(here or not asked and self.box.online)
        U.why(self.btn, "" if self.btn.isEnabled() else tr("Уже едет — подожди.") if asked else tr("Телефон не на связи."))
        self.note.setText(self.box.said or (tr("Это кадр. Чтобы посмотреть видео, забери его.") if s.video and not here else ""))

    def draw(self):
        if self.img is None:
            self.view.setPixmap(QPixmap())
            self.view.setText(tr("Загружаю…"))
            return
        dpr = self.devicePixelRatioF()
        pix = QPixmap.fromImage(self.img.scaled(self.view.size() * dpr, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        pix.setDevicePixelRatio(dpr)
        self.view.setPixmap(pix)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.img is not None:
            self.draw()


class Bridge(QObject):
    listed = Signal(object)              # (телефон, ответ)
    pics = Signal(int, object)           # сторона, картинки
    homes = Signal(int, object)          # номер подсчёта, {номер: путь}
    trash = Signal(str)                  # что телефон ответил на просьбу убрать


class Gallery(QWidget):
    """say(команда) → bool — сказать телефону; folders() — где искать уже лежащее."""

    changed = Signal()                    # снимки, альбомы или картинки другие — столбцу слева

    def __init__(self, colors, say, folders, view, cell, more):
        super().__init__()
        self.all = []                     # все снимки телефона, свежие первыми; на экране — model.items
        self.album = None                                # None — все снимки, иначе — только этого альбома
        self.albums = []                                 # [(альбом, сколько, обложка)]
        self.can_trash, self.quiet = False, lambda: False
        self.trashing, self.said = 0, ""                 # сколько попросили убрать и что об этом написать
        self.colors, self.say, self.folders = colors, say, folders
        self.online, self.watching, self.phone, self.access = False, False, "", 2
        self.here, self.asked, self.images, self.count_no = {}, set(), {}, 0
        self.big = None
        self.loaded = False
        self.lock = threading.Lock()
        self.pics = gallerycore.Pics(lambda ids: self.say({"do": "thumbs", "ids": ids, "side": gallerycore.SMALL}))
        self.bridge = Bridge()
        self.bridge.listed.connect(self._listed)
        self.bridge.pics.connect(self._arrived)
        self.bridge.homes.connect(self._homes)
        self.bridge.trash.connect(self._trash_said)
        self._build(view, cell, more)
        self.asker = QTimer(self, singleShot=True, interval=40)
        self.asker.timeout.connect(self._ask)
        self.lost = QTimer(self, singleShot=True, interval=2000)
        self.lost.timeout.connect(self._ask)
        self.counter = QTimer(self, singleShot=True, interval=600)
        self.counter.timeout.connect(self._count_homes)
        self.hush = QTimer(self, singleShot=True, interval=6000)     # итог удаления — на несколько секунд
        self.hush.timeout.connect(lambda: self._say(""))
        self.copying = None                              # {"shots": что копируем, "need": чего ждём, "got": что приехало}
        self.slow = QTimer(self, singleShot=True, interval=20_000)
        self.slow.timeout.connect(self._copy_lost)
        self.filters["all"].setChecked(True)
        self._sync()

    def _build(self, view, cell, more):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        head = QHBoxLayout()
        head.setSpacing(8)
        self.title = U.label("", "h2")
        head.addWidget(self.title)
        self.note = U.label("", "muted")
        head.addWidget(self.note)
        head.addStretch()
        self.btn_filter, self.filters = U.choice(self, self.colors, [("all", tr("Все")), ("video", tr("Только видео")), (
            "new", tr("Нет на компьютере"))], lambda _k: self._refresh(), tr("Что показывать"))
        head.addWidget(self.btn_filter)
        self.btn_trash = GlyphButton(self.colors, "trash", tr("Удалить…"), name="dangerPlain")
        self.btn_trash.clicked.connect(lambda: self.trash(self.selected()))
        head.addWidget(self.btn_trash)
        self.btn_take = QPushButton(tr("Забрать на ПК"), objectName="accent")
        self.btn_take.clicked.connect(lambda: self.take(self.selected()))
        head.addWidget(self.btn_take)
        self.btn_more = more
        head.addWidget(more)
        lay.addLayout(head)
        self.stack = QStackedWidget()
        self.empty = U.label("", "empty", wrap=True)
        self.empty.setAlignment(Qt.AlignCenter)
        self.stack.addWidget(self.empty)
        self.model, self.view = ShotsModel(), view
        view.setModel(self.model)
        view.setItemDelegate(cell(self))
        view.verticalScrollBar().valueChanged.connect(lambda _v: self.asker.start())
        self.stack.addWidget(view)
        view.setContextMenuPolicy(Qt.CustomContextMenu)
        view.customContextMenuRequested.connect(self._menu)
        view.doubleClicked.connect(lambda i: i.data(SHOT_ROLE) and self.open_big(self.model.items.index(i.data(SHOT_ROLE))))
        view.selectionModel().selectionChanged.connect(lambda *_: self._sync())
        view.fitted.connect(lambda _c: self._refit())
        QShortcut(QKeySequence.Copy, view, lambda: self.copy(self.selected()), context=Qt.WidgetShortcut)
        QShortcut(QKeySequence.Delete, view, lambda: self.trash(self.selected()), context=Qt.WidgetShortcut)
        lay.addWidget(self.stack, 1)

    # ---------- снимки, альбомы, что показывать

    def open_album(self, album):
        """Альбом или None — все снимки."""
        if album != self.album:
            self.album = album
            self._refresh(top=True)

    def _filter(self):
        return next((k for k, b in self.filters.items() if b.isChecked()), "all")

    def _shown(self):
        """Что сейчас на экране — по альбому и списку «Что показывать»."""
        what = self._filter()
        return [s for s in self.all if (self.album is None or s.album == self.album) and (
            what == "all" or (s.video if what == "video" else s.id not in self.here))]

    def _cols(self):
        return self.view.cols

    def _refit(self):
        """Ширина другая — клеток в ряду другое число, дни разложить заново."""
        if self._cols() != self.model.cols and self.model.items:
            self._refresh()

    def _refresh(self, top=False):
        """Показать заново; выбранное и место в списке остаются (top — с начала)."""
        self.albums = gallerycore.albums(self.all)
        new, cols = self._shown(), self._cols()
        if new != self.model.items or cols != self.model.cols:
            keep = {s.id for s in self.selected()}
            first = next((s for s in (self.view.indexAt(QPoint(8 + n * 40, 40)).data(SHOT_ROLE) for n in range(3)) if s), None)
            shift = self.view.visualRect(self.model.index_of(first.id)).top() if first else 0
            at_top = self.view.verticalScrollBar().value() == 0
            self.model.set_items(new, cols)
            chosen = QItemSelection()
            for i in keep:
                index = self.model.index_of(i)
                if index.isValid():
                    chosen.select(index, index)
            self.view.selectionModel().select(chosen, QItemSelectionModel.Select)
            if first and not at_top and not top and self.model.index_of(first.id).isValid():
                self.view.scrollTo(self.model.index_of(first.id), self.view.ScrollHint.PositionAtTop)
                bar = self.view.verticalScrollBar()
                bar.setValue(bar.value() - shift)
        if top:
            self.view.scrollToTop()
        self.asker.start()
        self._sync()
        self.changed.emit()

    # ---------- связь: show/hide решает вкладка

    def set_online(self, on, phone=""):
        if on == self.online and phone == self.phone:
            return
        if on and phone != self.phone:                    # другой телефон — другая галерея
            self.all, self.album, self.albums = [], None, []
            self.model.set_items([], 1)
            self.here, self.asked, self.images, self.loaded = {}, set(), {}, False
            self.pics.forget(list(self.pics.data))
        self.online, self.phone = on, phone if on else self.phone
        if not on:
            self.watching, self.trashing, self.said = False, 0, ""
            self.asked.clear()
            self.pics.reset()
        self._sync()

    def watch(self, on):
        """Смотрят на галерею или нет: телефон досылает перемены, только пока смотрят."""
        if on != self.watching and self.online and self.say({"do": "list" if on else "rest"}):
            self.watching = on

    def on_gallery(self, phone, data):                   # из потока сервера
        self.bridge.listed.emit((phone, data))

    def on_thumbs(self, _phone, side, got):              # из потока сервера
        if side == gallerycore.SMALL:
            self.pics.put(got)
        self.bridge.pics.emit(side, got)

    def _listed(self, what):
        phone, data = what
        if phone != self.phone:
            return
        old = {s.id: s for s in self.all}
        new = gallerycore.merge(self.all, data)
        stale = [s.id for s in new if old.get(s.id, s) != s]
        self.pics.forget(stale)                          # снимок правили на телефоне — картинка другая
        for i in stale:
            self.images.pop(i, None)
        self.access = data.get("access", 2)
        self.loaded = True
        self.all = new
        if self.album is not None and not any(s.album == self.album for s in new):      # альбом опустел
            self.album = None
        if "all" in data:
            log.info("Галерея телефона: снимков %d", len(new))
        self.counter.start()
        self._refresh()

    def _arrived(self, side, got):
        if side != gallerycore.SMALL:
            for i, jpeg in got.items():
                if self.big is not None:
                    self.big.big(i, jpeg)
                if self.copying and i in self.copying["need"]:
                    self.copying["need"].discard(i)
                    self.copying["got"][i] = jpeg
            if self.copying and not self.copying["need"]:
                self._copied()
            return
        self.view.viewport().update()
        self.changed.emit()
        self.asker.start()

    # ---------- картинки

    def visible_ids(self):
        """Обложки альбомов, то, что на экране, и ещё на экран вниз."""
        area, size, cells = self.view.viewport().rect(), self.view.cell, self.model.cells
        get = next((i.row() for i in (self.view.indexAt(QPoint(8, y)) for y in (4, 40, 80)) if i.isValid()), 0)
        lines = area.height() // max(1, size.height()) + 2
        covers = [c.id for _a, _n, c in self.albums[:40]]
        return list(dict.fromkeys(covers + [s.id for s, _d in cells[get:get + self.view.cols * lines * 2] if s]))

    def _ask(self):
        if self.online and self.watching:
            self.pics.want(self.visible_ids())
            if self.pics.flying:
                self.lost.start()                        # ответ потерялся — попросим снова

    def image(self, i):
        """Раскрытая картинка или None."""
        img = self.images.get(i)
        if img is None:
            jpeg = self.pics.get(i)
            if not jpeg:
                return None
            img = QImage.fromData(jpeg)
            if img.isNull():
                return None
            if len(self.images) >= IMAGES:
                self.images.pop(next(iter(self.images)))
            self.images[i] = img
        return img

    def broken(self, i):
        """Телефон ответил, но картинки нет."""
        return self.pics.get(i) == b""

    def ask_big(self, i):
        if self.online:
            self.say({"do": "thumbs", "ids": [i], "side": gallerycore.BIG})

    def open_big(self, row):
        self.big = BigView(self, row)
        self.big.destroyed.connect(lambda *_: setattr(self, "big", None))
        self.big.show()

    # ---------- что уже на компьютере

    def files_came(self):
        self.counter.start()

    def _count_homes(self):
        """Диск читаем в своём потоке: папка бывает большой."""
        self.count_no += 1
        n, items, folders = self.count_no, list(self.all), list(self.folders())

        def work():
            try:
                got = gallerycore.at_home(folders, items)
            except OSError:
                got = {}
            self.bridge.homes.emit(n, got)
        threading.Thread(target=work, daemon=True).start()

    def _homes(self, n, got):
        if n != self.count_no:
            return
        self.here = got
        self.asked -= set(got)
        self.view.viewport().update()
        self._refresh()                                  # «Нет на компьютере» — уже другой список

    # ---------- выбранное

    def selected(self):
        return [s for s in (i.data(SHOT_ROLE) for i in sorted(self.view.selectionModel().selectedIndexes(), key=QModelIndex.row)) if s]

    def take(self, shots):
        """Забрать сами файлы: телефон пришлёт их обычной отправкой, уже лежащее — не повторит."""
        want = [s.id for s in shots if s.id not in self.here and s.id not in self.asked]
        if want and self.say({"do": "get", "ids": want}):
            self.asked |= set(want)
            log.info("Галерея телефона: забираю %d", len(want))
            self.view.selectionModel().clearSelection()
        self._sync()

    # ---------- копировать: вставить в чат или письмо

    def why_no_copy(self, shots):
        """Почему нельзя скопировать или ""."""
        away = [s for s in shots if s.id not in self.here]
        return tr("Видео сначала забери на компьютер.") if shots and all(s.video for s in away) and len(away) == len(shots) else \
            tr("Телефон не на связи.") if away and not self.online else \
            tr("За раз — не больше {n}.", n=num(COPY_MAX)) if len(away) > COPY_MAX else ""

    def copy(self, shots):
        """Что лежит на компьютере — само; остальное — картинкой в хорошем размере, сам файл с телефона не едет."""
        why = self.why_no_copy(shots)
        if not shots or why:
            self._say(why, True)
            return
        shots = [s for s in shots if s.id in self.here or not s.video]
        need = [s.id for s in shots if s.id not in self.here]
        self.copying = {"shots": shots, "need": set(need), "got": {}}
        for at in range(0, len(need), 4):
            if not self.say({"do": "thumbs", "ids": need[at:at + 4], "side": gallerycore.BIG}):
                self._copy_lost()
                return
        if not need:
            self._copied()
            return
        self.slow.start()
        self._say(tr("Копирую…"))

    def _copy_lost(self):
        self.copying = None
        self.slow.stop()
        self._say(tr("Не скопировалось: телефон не ответил."), True)

    def _copied(self):
        job, self.copying = self.copying, None
        self.slow.stop()
        away = [s for s in job["shots"] if job["got"].get(s.id)]
        try:
            fresh = dict(zip((s.id for s in away), gallerycore.for_clipboard([(s.name, job["got"][s.id]) for s in away])))
        except OSError as e:
            log.warning("Галерея телефона: не скопировалось: %s", e)
            fresh = {}
        paths = [p for p in (fresh.get(s.id) or self.here.get(s.id) for s in job["shots"]) if p and os.path.isfile(p)]
        if not paths:
            self._say(tr("Не скопировалось: телефон не ответил."), True)
            return
        to_clipboard(paths)
        log.info("Галерея телефона: скопировано %d", len(paths))
        self._say(tr("Скопировано: {n}. Вставь, куда нужно: Ctrl+V", n=num(len(paths))), True)

    # ---------- убрать с телефона

    def why_no_trash(self):
        return tr("Телефон не на связи.") if not self.online else "" if self.can_trash else \
            tr("Обнови Duplio на телефоне — прежний так не умеет.")

    def trash_text(self, shots):
        """Вопрос перед удалением: сколько, что можно вернуть и чего нет на компьютере."""
        n = len(shots)
        here = sum(os.path.isfile(self.here.get(s.id, "")) for s in shots)       # файл мог уйти с диска только что
        text = tr("Убрать {n} {items} в корзину телефона?\n\nИз корзины можно вернуть 30 дней.", n=num(n),
                  items=plural(n, "снимок|снимка|снимков", "item|items"))
        if here == n:
            text += " " + tr("На компьютере копии останутся.")
        else:
            text += "\n\n" + (tr("⚠ Этого нет на компьютере: других копий Duplio не видит.") if not here else
                              tr("⚠ Нет на компьютере: {n}. Других их копий Duplio не видит.", n=num(n - here)))
        text += "\n\n" + tr("Если телефон синхронизирует снимки с облаком, они могут пропасть и там.")
        return text if self.quiet() else text + "\n\n" + tr("Телефон спросит ещё раз — ответь и на нём.")

    def trash(self, shots):
        if not shots or self.why_no_trash():
            return
        if not U.ask_yes_no(self.big or self, self.trash_text(shots), yes=tr("Убрать в корзину"), danger=True):
            return
        if self.say({"do": "trash", "ids": [s.id for s in shots]}):
            self.trashing = len(shots)
            log.info("Галерея телефона: прошу убрать в корзину %d", len(shots))
            self._say(tr("Прошу телефон…"))
        else:
            self._say(tr("Телефон не на связи."), True)

    def _say(self, text, soon=False):
        self.said = text
        self.hush.start(6000 if soon else 900_000)       # не ответили на телефоне — уведомление там живёт четверть часа
        self._sync()

    def _trash_said(self, what):
        n = num(self.trashing)
        text = {"asked": tr("Ответь на телефоне: убрать {n}?", n=n), "done": tr("В корзине телефона: {n}", n=n),
                "no": tr("На телефоне ответили «не убирать»"),
                "never": tr("Телефон не может: нужен Android 11 и доступ к фото")}.get(what)
        if text and self.trashing:
            log.info("Галерея телефона: корзина — %s", what)
            self._say(text, what != "asked")
            if what != "asked":
                self.trashing = 0

    def _menu(self, pos):
        s = self.view.indexAt(pos).data(SHOT_ROLE)
        if s:
            self.row_menu(self.model.items.index(s)).exec(self.view.viewport().mapToGlobal(pos))

    def open(self, s):
        """Видео, которое уже здесь, — проигрывателем; остальное — крупно."""
        if s.video and s.id in self.here:
            U.open_file(self.here[s.id])
        else:
            self.open_big(self.model.items.index(s))

    def row_menu(self, row, big=None):
        """big — меню открыли на крупном снимке: там он уже открыт, и речь только о нём."""
        s, shots = self.model.items[row], self.selected()
        if s not in shots or big:
            shots = [s]
        menu = U.Menu(big or self, self.colors)
        if not big:
            menu.addAction(tr("Открыть"), lambda: self.open(s))
        act, why = menu.addAction(tr("Копировать"), lambda: self.copy(shots)), self.why_no_copy(shots)
        if why:
            act.setText(tr("Копировать") + " — " + why[0].lower() + why[1:].rstrip("."))
            act.setEnabled(False)
        if s.id in self.here:
            menu.addAction(tr("Показать в папке"), lambda: U.reveal(self.here[s.id]))
        if self.online and any(x.id not in self.here for x in shots):
            menu.addAction(tr("Забрать на компьютер"), lambda: self.take(shots))
        if not self.why_no_trash():
            menu.addSeparator()
            menu.danger(tr("Удалить с телефона…"), lambda: self.trash(shots))
        return menu

    # ---------- слова

    def _sync(self):
        n, shots = len(self.model.items), self.selected()
        fresh = [s for s in shots if s.id not in self.here and s.id not in self.asked]
        self.stack.setCurrentIndex(1 if n else 0)
        if not self.all:
            self.empty.setText(tr("Телефон не на связи. Снимки появятся, когда он будет дома, в этом же Wi-Fi.") if not self.online
                               else tr("Спрашиваю телефон…") if not self.loaded else
                               tr("Телефон не разрешил показывать снимки. Открой на нём Duplio и разреши доступ к фото.")
                               if not self.access else tr("На телефоне пока нет снимков."))
        elif not n:
            self.empty.setText(tr("Таких снимков здесь нет."))
        name = tr("Все снимки") if self.album is None else album_name(self.album)
        total = count_text(n)
        size = dupcore.human_size(sum(s.size for s in shots))
        self.note.setText("" if not self.all else self.said if self.said else
                          tr("выбрано: {n}", n=num(len(shots))) + " · " + size if shots else
                          tr("{all} · не на связи", all=total) if not self.online else
                          tr("забираю: {n}", n=num(len(self.asked))) if self.asked else
                          tr("{all} · видны не все", all=total) if self.access == 1 else
                          total if self._filter() != "all" else "")      # сколько всего — уже в столбце слева
        self.btn_filter.setVisible(bool(self.all))
        for b in (self.btn_take, self.btn_trash):
            b.setVisible(bool(self.all))
        pick = tr("Выбери снимки: щелчок — один, с Ctrl — несколько.")
        self.btn_take.setEnabled(bool(fresh) and self.online)
        U.why(self.btn_take, "" if self.btn_take.isEnabled() else tr("Телефон не на связи.") if not self.online else
              tr("Это уже на компьютере.") if shots else pick)
        self.btn_trash.setEnabled(bool(shots) and not self.why_no_trash())
        U.why(self.btn_trash, self.why_no_trash() or ("" if shots else pick))
        self.name = name
        self._fit_title()
        if self.big is not None:
            self.big.sync()

    def _fit_title(self):
        """Названию альбома — сколько осталось от остального; длинное — с многоточием."""
        row = [self.note, self.btn_filter, self.btn_trash, self.btn_take, self.btn_more]
        room = self.width() - sum(x.sizeHint().width() + 8 for x in row if not x.isHidden()) - 16
        self.title.setText(self.title.fontMetrics().elidedText(self.name, Qt.ElideRight, max(60, min(320, room))))
        self.title.setToolTip(self.name)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._fit_title()
