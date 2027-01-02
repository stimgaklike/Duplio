"""Вкладка «Скачать»: видео и звук по ссылке — очередь, ход, готовое — сразу в «Сжатие», «Конвертацию», «Метаданные».

Логика — в dlcore.py (yt-dlp). Здесь: поле ссылок, что и куда, очередь (по одному видео), разрешение скачать
сам yt-dlp. Защищённое от копирования (DRM) не скачивается — в строке видна причина.
"""

import os
import threading
import time

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QGuiApplication, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QAbstractItemView, QFileDialog, QFrame, QHBoxLayout, QHeaderView, QMenu, QPlainTextEdit,
                               QProgressBar, QPushButton, QStyle, QStyledItemDelegate, QToolTip,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

import dlcore
import dupcore
import sitecore
import ui_util as U
from glyphs import GlyphButton, pixmap
from start_page import LOW, Art
from i18n import num, plural, tr
from logs import log
from thumbs import TreePics

ITEM_ROLE = Qt.UserRole
TICK_MS = 500                # ход скачивания окно перечитывает дважды в секунду
BOX_W = 720                  # ширина поля ссылок, пока вкладка пустая
PIC = (104, 60)              # картинка в строке
WHAT = {"video:best": "Видео, лучшее качество", "video:1080": "Видео до 1080p", "video:720": "Видео до 720p",
        "video:480": "Видео до 480p", "audio:mp3": "Только звук, MP3", "audio:m4a": "Только звук, M4A"}
SEND = {"compress": "Сжать", "convert": "Конвертировать", "meta": "Убрать метаданные"}


class GlyphLabel(QWidget):
    """Значок цвета приглушённого текста — вместе с темой."""

    def __init__(self, colors, glyph):
        super().__init__()
        self.colors, self.glyph = colors, glyph
        self.setFixedSize(22, 36)

    def paintEvent(self, _e):
        QPainter(self).drawPixmap(0, 7, pixmap(self.glyph, self.colors["muted"], 22, self.devicePixelRatioF(), 1.9))


class SiteMark(QWidget):
    """Вошёл — галочка в цветном кружке, нет — пустой кружок."""

    def __init__(self, colors, on):
        super().__init__()
        self.colors, self.on = colors, on
        self.setFixedSize(26, 26)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if self.on:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(self.colors["accent"]))
            p.drawEllipse(self.rect())
            p.drawPixmap(4, 4, pixmap("check", self.colors["accent_text"], 18, self.devicePixelRatioF(), 2.6))
        else:
            p.setPen(QPen(QColor(self.colors["border_hover"]), 1.5))
            p.drawEllipse(QRectF(self.rect()).adjusted(1, 1, -1, -1))


class LinksEdit(QPlainTextEdit):
    """Поле ссылок: одна строка, растёт с текстом до MAX_LINES строк (с переносом длинных ссылок), дальше — прокрутка."""

    MAX_LINES = 4

    def __init__(self):
        super().__init__()
        self.textChanged.connect(self.fit)

    def lines(self):
        """Сколько строк сейчас на экране — вместе с перенесёнными длинными ссылками."""
        return max(1, int(round(self.document().documentLayout().documentSize().height())))

    def fit(self):
        lines = self.lines()
        n = min(lines, self.MAX_LINES)
        chrome = self.height() - self.viewport().height()          # рамка и поля из стиля
        h = n * self.fontMetrics().lineSpacing() + int(2 * self.document().documentMargin()) + chrome
        if h != self.height():
            self.setFixedHeight(h)
        # QPlainTextEdit считает прокрутку строками и даёт её даже при одной строке, которая влезает целиком —
        # поле могло сдвинуться и спрятать первую ссылку. Пока всё видно, прокрутки нет вовсе.
        fits = lines <= self.MAX_LINES
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff if fits else Qt.ScrollBarAsNeeded)
        if fits:
            self.verticalScrollBar().setValue(0)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.fit()                       # ширина другая — длинные ссылки переносятся иначе

    def showEvent(self, e):
        super().showEvent(e)
        self.fit()


class Either:
    """Остановка для одного видео: остановили всё или убрали именно его."""

    def __init__(self, everything, dropped, item):
        self.everything, self.dropped, self.key = everything, dropped, id(item)

    def is_set(self):
        return self.everything.is_set() or self.key in self.dropped


class DlRow(QStyledItemDelegate):
    """Строка очереди: картинка, название, как идёт, полоска хода и кнопки справа."""

    H, BTN = 84, 36

    def __init__(self, page):
        super().__init__(page)
        self.page = page
        self.hot = (0, "")                    # над какой кнопкой мышь: (id строки, кнопка)
        self.font, self.bold, self.small = (QFont(page.font()) for _ in range(3))
        for font, size in ((self.font, 15), (self.bold, 15), (self.small, 14)):
            font.setPixelSize(size)
        self.bold.setBold(True)

    def sizeHint(self, _option, _index):
        return QSize(300, self.H)

    @staticmethod
    def buttons(item):
        """Кнопки строки слева направо: (что делает, надпись или "", значок или "", подсказка)."""
        if item.state in ("work", "look"):
            return [("drop", "", "x", tr("Остановить"))]
        if item.state == "wait":
            return [("drop", "", "x", tr("Убрать из очереди"))]
        if item.state in ("done", "had"):
            return [("show", tr("Показать"), "", tr("Показать в папке")),
                    ("more", "", "more", tr("Сжать, конвертировать, убрать метаданные"))]
        if item.state == "failed" and item.need in sitecore.SITES:
            if item.signed:
                return [("login", tr("Войти снова"), "", tr("Войти ещё раз или другим аккаунтом и повторить"))]
            return [("login", tr("Войти и повторить"), "", tr("Откроется окно сайта; войдёшь — скачивание продолжится само"))]
        return [("again", tr("Ещё раз"), "", tr("Скачать ещё раз"))]

    def places(self, rect, item):
        """Где кнопки в строке rect: [(кнопка, QRect)]."""
        out, x = [], rect.right() - 8
        for b in reversed(self.buttons(item)):
            w = QFontMetrics(self.font).horizontalAdvance(b[1]) + 32 if b[1] else self.BTN + 6
            out.insert(0, (b, QRect(x - w, rect.center().y() - self.BTN // 2, w, self.BTN)))
            x -= w + 8
        return out

    def button_at(self, rect, item, pos):
        return next((b for b, r in self.places(rect, item) if r.contains(pos)), None)

    def state_rect(self, rect, item):
        """Строка «как идёт»: от картинки до кнопок."""
        x = rect.left() + 8 + PIC[0] + 16
        return QRect(x, rect.top() + 39, self.places(rect, item)[0][1].left() - 16 - x, 20)

    def paint(self, p, option, index):
        item = index.data(ITEM_ROLE)
        if item is None:
            return
        c, r = self.page.colors, option.rect
        p.save()
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        p.fillRect(r, QColor(c["selection" if option.state & QStyle.State_Selected else
                               "hover" if option.state & QStyle.State_MouseOver else "bg"]))
        p.fillRect(QRect(r.left(), r.bottom(), r.width(), 1), QColor(c["border"]))
        box = QRect(r.left() + 8, r.top() + (self.H - PIC[1]) // 2, *PIC)
        icon, dpr = index.data(Qt.DecorationRole), p.device().devicePixelRatioF()
        if icon is not None and not icon.isNull():
            p.drawPixmap(box, icon.pixmap(QSize(*PIC) * 2))
        else:
            self._plate(p, box, c["surface2"])
            glyph = pixmap("note" if item.kind == "audio" else "play", c["muted"], 24, dpr, 1.8)
            p.drawPixmap(QRect(box.center().x() - 11, box.center().y() - 11, 24, 24), glyph)
        line = self.state_rect(r, item)
        busy = item.state == "work"
        up = 6 if busy else 0                    # под строкой хода — полоска
        p.setFont(self.bold)
        p.setPen(QColor(c["text"]))
        self._text(p, QRect(line.left(), r.top() + 15 - up, line.width(), 22), item.title or item.url)
        line.translate(0, -up)
        color = {"failed": "danger", "done": "keep"}.get(item.state, "muted")
        p.setFont(self.small)
        p.setPen(QColor(c[color]))
        used = self._text(p, line, index.sibling(index.row(), 3).data())
        if item.state != "failed" and used < line.width() - 40:
            p.setPen(QColor(c["muted"]))
            about = [index.sibling(index.row(), i).data() for i in (1, 2)]
            self._text(p, line.adjusted(used, 0, 0, 0), "".join("  ·  " + a for a in about if a))
        if busy:
            bar = QRect(line.left(), line.bottom() + 8, line.width(), 4)
            self._plate(p, bar, c["border"], 2)
            done = QRect(bar)
            done.setWidth(max(4, int(bar.width() * item.percent / 100)))
            self._plate(p, done, c["ink"], 2)
        for (key, text, glyph, _tip), b in self.places(r, item):
            hot = self.hot == (id(item), key)
            self._plate(p, b, c["btn_hover" if hot else "surface2"], 8)
            if glyph:
                pic = pixmap(glyph, c["text"], 18, dpr, 3 if glyph == "more" else 2)
                p.drawPixmap(QRect(b.center().x() - 8, b.center().y() - 8, 18, 18), pic)
            else:
                p.setFont(self.font)
                p.setPen(QColor(c["text"]))
                p.drawText(b, Qt.AlignCenter, text)
        p.restore()

    @staticmethod
    def _plate(p, rect, color, radius=6):
        shape = QPainterPath()
        shape.addRoundedRect(QRectF(rect), radius, radius)
        p.fillPath(shape, QColor(color))

    @staticmethod
    def _text(p, rect, text):
        """Одной строкой, лишнее — многоточием; возвращает, сколько места занято."""
        text = p.fontMetrics().elidedText(text or "", Qt.ElideRight, rect.width())
        p.drawText(rect, Qt.AlignVCenter | Qt.AlignLeft | Qt.TextSingleLine, text)
        return p.fontMetrics().horizontalAdvance(text)


class DlBridge(QObject):
    changed = Signal(object)              # dlcore.Item
    expanded = Signal(object, object)     # ссылка на плейлист → видео из него
    step = Signal(str)                    # что сейчас с самим yt-dlp
    done = Signal()
    signed = Signal(object, str)          # sitecore.Window, чем кончилось


class DownloadPage(QWidget):
    outcome = ""                      # чем кончилась последняя работа: ok, warn (не всё вышло), fail; "" — нечего сказать
    title_changed = Signal(str)
    settings_changed = Signal()
    send = Signal(str, object)            # ("compress" / "convert" / "meta", пути готовых файлов)

    def __init__(self, cfg, colors):
        super().__init__(objectName="page")
        self.cfg, self.colors = cfg, colors
        self.busy = False
        self.cancel = None
        self.queue = []                   # все строки списка по порядку
        self.lock = threading.Lock()
        self.rows = {}                    # id(item) → QTreeWidgetItem
        self.dropped = set()              # id(item) — что остановили по одному
        self._last_emit = {}
        self.bridge = DlBridge()
        self.bridge.changed.connect(self._changed)
        self.bridge.expanded.connect(self._expanded)
        self.bridge.step.connect(self._step)
        self.bridge.done.connect(self._finished)
        self.bridge.signed.connect(self._signed)
        self.login = None                 # открытое окно входа (sitecore.Window)
        self.ticker = QTimer(self, interval=TICK_MS)
        self.ticker.timeout.connect(self._tick)
        self._build()
        self._set_busy(False)

    # ---------- раскладка

    def _build(self):
        self.setProperty("roomy", True)                  # шрифт крупнее
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 22, 28, 20)
        root.setSpacing(12)
        # Пока качать нечего, верх вкладки стоит посередине окна и с картинкой; пошла очередь — уходит наверх (_place).
        root.addStretch(0)
        self.art = Art(self.colors, "download")
        self.title = U.label(tr("Скачать по ссылке"), "start")
        self.about = U.label(tr("Видео, песня или целый плейлист"), "muted")
        for w in (self.art, self.title, self.about):
            root.addWidget(w, 0, Qt.AlignHCenter)
        self.box = QWidget()
        root.addWidget(self.box, 0, Qt.AlignHCenter)
        box = QVBoxLayout(self.box)
        box.setContentsMargins(0, 8, 0, 0)
        box.setSpacing(12)
        plate = QFrame(objectName="plate")
        top = QHBoxLayout(plate)
        top.setContentsMargins(16, 7, 7, 7)
        top.setSpacing(8)
        top.addWidget(GlyphLabel(self.colors, "link"), 0, Qt.AlignTop)
        self.links = LinksEdit()
        self.links.setPlaceholderText(tr("Вставь сюда ссылку — можно несколько"))
        self.links.setTabChangesFocus(True)
        self.links.setAcceptDrops(False)          # файлы бросают на окно целиком — поле их не перехватывает
        self.links.viewport().setAcceptDrops(False)
        self.links.textChanged.connect(self._update_buttons)
        top.addWidget(self.links, 1, Qt.AlignTop)
        self.btn_paste = U.icon_button(self.colors, "paste", tr("Вставить ссылки из буфера обмена"), self.paste)
        top.addWidget(self.btn_paste, 0, Qt.AlignTop)
        self.btn_start = QPushButton(tr("Скачать"), objectName="accent")
        self.btn_start.clicked.connect(self.start)
        top.addWidget(self.btn_start, 0, Qt.AlignTop)
        box.addWidget(plate)

        opts = QHBoxLayout()
        opts.setSpacing(8)
        self.opts_left = QWidget()                       # распорка: по центру — в начале, ни к чему — в работе
        opts.addWidget(self.opts_left, 1)
        self.what_btn, self.what_btns = U.choice(self, self.colors, [(k, tr(v)) for k, v in WHAT.items()],
                                                 self._what_picked, tr("Что скачать"))
        self.what_btns["audio:mp3"].setToolTip(tr("MP3 откроется везде. M4A — чуть меньше при том же звуке."))
        self.what_btns["audio:m4a"].setToolTip(tr("MP3 откроется везде. M4A — чуть меньше при том же звуке."))
        opts.addWidget(self.what_btn)
        self.folder_btn = GlyphButton(self.colors, "folder", " ")
        self.folder_btn.clicked.connect(self._folder_menu)
        opts.addWidget(self.folder_btn)
        self.sites_btn = GlyphButton(self.colors, "user", tr("Вход на сайты"))
        self.sites_btn.setToolTip(tr("Для видео, которые сайт показывает только после входа"))
        self.sites_popup, self.site_btns = U.Popup(self, self.colors), {}
        self.sites_btn.clicked.connect(self._sites_open)
        opts.addWidget(self.sites_btn)
        opts.addStretch(1)
        self.rights = U.label(tr("Скачивай только то, на что у тебя есть право."), "muted")
        opts.addWidget(self.rights)
        box.addLayout(opts)
        self.rights_low = U.label(self.rights.text(), "muted")
        box.addWidget(self.rights_low, 0, Qt.AlignHCenter)

        self.head = QWidget()                            # итог и общие кнопки — только когда список не пуст
        head = QHBoxLayout(self.head)
        head.setContentsMargins(0, 8, 0, 0)
        head.setSpacing(8)
        self.step_text = U.label("", "h2")
        head.addWidget(self.step_text)
        head.addStretch()
        self.btn_all = GlyphButton(self.colors, "chevron", tr("Всё скачанное"), right=True)
        self.btn_all.setToolTip(tr("Сжать, конвертировать, убрать метаданные"))
        self.btn_all.clicked.connect(self._all_menu)
        head.addWidget(self.btn_all)
        self.btn_clear = U.icon_button(self.colors, "broom", tr("Очистить список"), self.clear_list, tip=tr(
            "Убрать из списка всё, кроме того, что ещё скачивается. Файлы останутся в папке."))
        head.addWidget(self.btn_clear)
        self.btn_stop = QPushButton(tr("Остановить всё"))
        self.btn_stop.clicked.connect(self.stop)
        head.addWidget(self.btn_stop)
        root.addWidget(self.head)
        self.bar = QProgressBar(textVisible=False, maximum=1000)
        root.addWidget(self.bar)

        # Видно один столбец — его целиком рисует DlRow; тексты «что», «размер» и «как идёт» лежат в скрытых.
        self.tree = QTreeWidget()
        self.tree.setColumnCount(4)
        self.tree.setHeaderHidden(True)
        self.tree.setRootIsDecorated(False)
        self.tree.setIndentation(0)
        self.tree.setUniformRowHeights(True)
        self.tree.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.tree.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        U.Deselect(self.tree)
        self.row_look = DlRow(self)
        self.tree.setItemDelegate(self.row_look)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._menu)
        self.tree.itemDoubleClicked.connect(lambda it, _c: self._open(it.data(0, ITEM_ROLE)))
        self.tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        for col in (1, 2, 3):
            self.tree.setColumnHidden(col, True)
        self.tree.viewport().setMouseTracking(True)
        self.tree.viewport().installEventFilter(self)
        self.row_pics = TreePics(self.tree, PIC, 0, self._pic_path, self._rows_of)
        root.addWidget(self.tree, 1)
        root.addStretch(0)
        self.root = root
        self._place(True)

        kind = self.cfg.get("dl_kind", "video")
        key = f"{kind}:{self.cfg.get('dl_audio' if kind == 'audio' else 'dl_quality')}"
        self.what_btns[key if key in WHAT else "video:best"].setChecked(True)
        self._show_folder()

    def _place(self, start):
        """start — вкладка пустая: всё посередине. Иначе верх прижат, ниже — очередь."""
        self.at_start = start
        self.tree.setVisible(not start)
        self.title.setObjectName("start" if start else "title")
        U.repolish(self.title)
        self.root.setAlignment(self.title, Qt.AlignHCenter if start else Qt.AlignLeft)
        self.root.setAlignment(self.box, Qt.AlignHCenter if start else Qt.Alignment())
        for w in (self.about, self.opts_left, self.rights_low):
            w.setVisible(start)
        self.root.setStretch(0, 2 if start else 0)
        self.root.setStretch(self.root.count() - 1, 3 if start else 0)
        self._fit()

    def _fit(self):
        self.art.setVisible(self.at_start and self.height() >= LOW)
        if self.at_start:
            self.box.setFixedWidth(max(300, min(BOX_W, self.width() - 56)))
        else:
            self.box.setMinimumWidth(0)
            self.box.setMaximumWidth(16777215)
        # Рядом с кнопками строке о правах нужно место целиком: в узком окне она обрезалась на полуслове.
        need = sum(w.sizeHint().width() + 8 for w in (self.what_btn, self.folder_btn, self.sites_btn, self.rights))
        self.rights.setVisible(not self.at_start and need <= self.width() - 56)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._fit()

    def _save(self, key, value):
        self.cfg[key] = value
        self.settings_changed.emit()

    def _what_picked(self, key):
        kind, how = key.split(":")
        self.cfg["dl_kind"] = kind
        self._save("dl_audio" if kind == "audio" else "dl_quality", how)

    # ---------- папка и ссылки

    def folder_path(self):
        return os.path.normpath(self.cfg.get("dl_folder") or dlcore.default_folder())

    def set_folder(self, path):
        self._save("dl_folder", os.path.normpath(path))
        self._show_folder()

    def _show_folder(self):
        U.show_folder(self.folder_btn, self.folder_path(), tr("Куда класть скачанное"))
        self._fit()                                      # имя папки длиннее — соседям меньше места

    def _folder_menu(self):
        menu = QMenu(self)
        menu.addAction(tr("Открыть папку"), self.open_folder)
        menu.addAction(tr("Выбрать другую"), self.choose)
        U.drop(menu, self.folder_btn)

    def choose(self):
        start = self.folder_path() if os.path.isdir(self.folder_path()) else os.path.expanduser("~")
        d = QFileDialog.getExistingDirectory(self, tr("Куда класть скачанное"), start)
        if d:
            self.set_folder(d)

    def open_folder(self):
        folder = self.folder_path()
        try:
            os.makedirs(folder, exist_ok=True)
        except OSError:
            pass
        U.open_file(folder)

    def paste(self):
        text = QGuiApplication.clipboard().text().strip()
        if not dlcore.links(text):
            U.warn(self, tr("В буфере обмена нет ссылки. Скопируй её в браузере и нажми «Вставить» ещё раз."))
            return
        old = self.links.toPlainText().strip()
        self.links.setPlainText((old + "\n" if old else "") + "\n".join(dlcore.links(text)))

    # ---------- вход на сайты

    def _sites_open(self):
        """Кнопка «Вход на сайты»: сначала — зачем это (пока не попросят не показывать), потом список."""
        if self.sites_popup.isVisible() or self._login_told():
            self._fill_sites()
            self.sites_popup.toggle_at(self.sites_btn)

    def _fill_sites(self):
        lay = self.sites_popup.lay
        while lay.count():
            w = lay.takeAt(0).widget()
            if w is not None:
                w.hide()
                w.deleteLater()
        self.site_btns = {}
        for site in sitecore.SITES.values():
            signed = sitecore.have(site)
            row = QWidget()
            box = QHBoxLayout(row)
            box.setContentsMargins(10, 8, 8, 8)
            box.setSpacing(12)
            box.addWidget(SiteMark(self.colors, signed))
            words = QVBoxLayout()
            words.setSpacing(1)
            words.addWidget(U.label(site.name, "siteName"))
            words.addWidget(U.label(tr("Вход выполнен") if signed else tr("Вход не выполнен"), "siteOn" if signed else "siteOff"))
            box.addLayout(words, 1)
            b = QPushButton(tr("Выйти") if signed else tr("Войти"), objectName="dangerPlain" if signed else "accent")
            b.setMinimumWidth(88)                        # «Войти» и «Выйти» — одной ширины
            b.clicked.connect(lambda _c=False, s=site, on=signed: self._site_clicked(s, on))
            box.addSpacing(24)
            box.addWidget(b)
            self.site_btns[site.key] = b
            lay.addWidget(row)

    def _site_clicked(self, site, signed):
        self.sites_popup.hide()
        if signed:
            self.sign_out(site)
        else:
            self.sign_in(site, told=True)                # зачем это — только что показали

    def _login_told(self):
        """Зачем вход и чем он грозит. «Больше не показывать» — запоминаем. False — передумал."""
        if self.cfg.get("dl_login_hide"):
            return True
        ok, hide = U.ask_told(self, "user", tr("Вход на сайты — по желанию"), [
            tr("Почти всё скачивается и без него. Вход нужен только для видео, которые твой аккаунт видит на сайте, а без входа они "
               "не открываются: 18+, закрытые, для участников группы."),
            tr("Пароль Duplio не видит. Вход хранится только на этом компьютере, зашифрованным. «Выйти» его стирает."),
            "⚠ " + tr("Правила сайта могут запрещать скачивание. Тогда он может ограничить твой аккаунт.")],
            check=tr("Больше не показывать"), yes=tr("Понятно"))
        if ok and hide:
            self._save("dl_login_hide", True)
        return ok

    def sign_in(self, site, told=False):
        """Открыть окно входа; войдут — всё, что ждало этого сайта, пойдёт ещё раз."""
        if self.login is not None:
            U.info(self, tr("Окно входа уже открыто."))
            return
        if not told and not self._login_told():
            return
        self.login = sitecore.Window(site, tr("Вход: {site} — Duplio", site=site.name),
                                     tr("Войди как обычно — окно закроется само. Перед паролем проверь адрес сайта сверху."), self.colors)
        threading.Thread(target=self._login_worker, args=(self.login,), daemon=True).start()

    def _login_worker(self, window):
        try:
            state = window.run()
        except Exception:                            # иначе «Окно входа уже открыто» осталось бы навсегда
            log.exception("Вход упал")
            state = "fail"
        self.bridge.signed.emit(window, state)

    def _signed(self, window, state):
        self.login = None
        if window.shut:
            return
        if state == "ok":
            with self.lock:
                items = [i for i in self.queue if i.state == "failed" and i.need == window.site.key]
            for i in items:
                i.signed = True                      # без входа уже отказали — второй раз не спрашиваем
            self.retry(items)
            if not items:
                U.info(self, tr("Вход в {site} выполнен. Видео, которым он нужен, скачаются с ним.", site=window.site.name))
        elif state == "engine":
            U.warn(self, tr(sitecore.ENGINE_WHY))
        elif state == "fail":
            U.warn(self, tr("Войти не получилось. Попробуй ещё раз."))

    def sign_out(self, site):
        try:
            sitecore.forget(site)
        except OSError as e:
            U.warn(self, tr("Не получилось: {err}", err=e.strerror or e))
            return
        log.info("Вход %s стёрт", site.key)
        U.info(self, tr("Вход в {site} стёрт с этого компьютера. На самом сайте сеанс может остаться — закрыть его можно в "
                        "настройках аккаунта.", site=site.name))

    def close_login(self):
        if self.login is not None:
            self.login.close()

    # ---------- очередь

    def start(self):
        urls = dlcore.links(self.links.toPlainText())
        if not urls:
            U.warn(self, tr("Вставь ссылку на видео — она начинается с https://"))
            return
        if not self._agreed():
            return
        folder = self.folder_path()
        try:
            os.makedirs(folder, exist_ok=True)
        except OSError as e:
            U.warn(self, tr("Не получается создать папку {folder}: {err}", folder=folder, err=e.strerror or e))
            return
        if dlcore.command() is None and not self._allow_tool():
            return
        kind = self.cfg["dl_kind"]
        items = [dlcore.Item(u, kind=kind, quality=self.cfg["dl_quality"], audio=self.cfg["dl_audio"]) for u in urls]
        self.links.clear()
        self._add(items)
        log.info("Скачать: %d %s · %s · %s", len(items), "ссылок", kind, folder)
        if not self.busy:
            self._run(folder)

    def _agreed(self):
        """Перед самым первым скачиванием — что можно скачивать; с галочкой, один раз."""
        if self.cfg.get("dl_agreed"):
            return True
        ok = U.ask_agree(self, tr("Что можно скачивать"),
                         tr("Скачивай только то, на что у тебя есть право: свои видео, видео со свободной лицензией "
                            "или с разрешения автора.\n\nСайт может запрещать скачивание в своих правилах. Duplio "
                            "не снимает защиту от копирования (DRM) и не связан с этими сайтами."),
                         check=tr("Понимаю и сам отвечаю за то, что скачиваю"), yes=tr("Продолжить"))
        if ok:
            self._save("dl_agreed", True)
        return ok

    def _allow_tool(self):
        """yt-dlp ещё нет — спросить разрешения скачать его (один раз)."""
        if self.cfg.get("dl_allowed"):
            return True
        ok = U.ask_yes_no(self, tr("Чтобы скачивать по ссылке, нужна программа yt-dlp. Она бесплатная, её делают "
                                   "отдельно от Duplio.\n\nСкачать её с github.com/yt-dlp/yt-dlp (около 25 МБ)? "
                                   "Duplio проверит файл и дальше будет обновлять его сам."),
                          yes=tr("Скачать yt-dlp"), no=tr("Отмена"))
        if ok:
            self._save("dl_allowed", True)
        return ok

    def _add(self, items, at=None):
        rows = [self._make_row(i) for i in items]
        with self.lock:
            pos = len(self.queue) if at is None else at
            self.queue[pos:pos] = items
        if at is None:
            self.tree.addTopLevelItems(rows)
        else:
            self.tree.insertTopLevelItems(at, rows)
        self._place(False)
        self._update_buttons()

    def _make_row(self, item):
        row = QTreeWidgetItem()
        row.setData(0, ITEM_ROLE, item)
        self.rows[id(item)] = row
        self._fill(row, item)
        return row

    def _run(self, folder):
        self.cancel = threading.Event()
        self._set_busy(True)
        threading.Thread(target=self._worker, args=(folder, self.cancel), daemon=True).start()

    def _worker(self, folder, cancel):
        try:
            self._ensure_tool(cancel)
            while not cancel.is_set():
                with self.lock:
                    item = next((i for i in self.queue if i.state == "wait"), None)
                    if item is not None:             # занято — теперь крестик его остановит, а не уберёт
                        item.state = "work" if item.looked else "look"
                if item is None:
                    break
                either = Either(cancel, self.dropped, item)
                try:
                    if not item.looked:
                        self._look(item, either)
                        continue
                    sitecore.download(item, folder, self._emit, either)
                except dlcore.Cancelled:
                    if cancel.is_set():
                        raise
                    item.state = "stopped"           # остановили только это — дальше по очереди
                    self.bridge.changed.emit(item)
                    continue
                if item.state == "failed":
                    log.info("Скачать: не вышло %s — %s", item.url, item.tech)
                else:
                    log.info("Скачать: %s %s", "уже было" if item.state == "had" else "скачано", item.path)
        except dlcore.Cancelled:
            pass
        except dlcore.Failed as e:
            self._fail_waiting(str(e))
        except Exception as e:                       # окно не должно зависнуть в «скачиваю» навсегда
            log.exception("Скачать упало")
            self._fail_waiting(tr("Не получилось: {err}", err=e))
        finally:
            if cancel.is_set():
                with self.lock:
                    waiting = [i for i in self.queue if i.state in ("wait", "look", "work")]
                for i in waiting:
                    i.state = "stopped"
                    self.bridge.changed.emit(i)
            self.bridge.done.emit()

    def _fail_waiting(self, why):
        with self.lock:
            waiting = [i for i in self.queue if i.state in ("wait", "look", "work")]
        for i in waiting:
            i.state, i.error = "failed", why
            self.bridge.changed.emit(i)

    def _ensure_tool(self, cancel):
        """yt-dlp: нет — скачать; давно не проверяли — обновить. Без сети старый остаётся рабочим."""
        have = dlcore.command() is not None
        if have and not dlcore.update_due(self.cfg.get("dl_checked", 0)):
            return
        self.bridge.step.emit(tr("Проверяю, свежий ли yt-dlp…") if have else tr("Скачиваю yt-dlp…"))
        try:
            v = dlcore.refresh(lambda d, t: self.bridge.step.emit(
                tr("Скачиваю yt-dlp: {done} из {total}", done=dupcore.human_size(d),
                   total=dupcore.human_size(t or d))), cancel)
            self.cfg["dl_checked"] = time.time()
            self.settings_changed.emit()
            log.info("yt-dlp %s", v)
        except dlcore.Cancelled:
            raise
        except Exception as e:
            log.warning("yt-dlp: обновить не вышло: %s", e)
            if not have:
                raise dlcore.Failed(tr("Не удалось скачать yt-dlp. Проверь интернет и попробуй ещё раз."))

    def _look(self, item, cancel):
        self.bridge.changed.emit(item)
        try:
            found = sitecore.probe(item, self._emit, cancel)
        except dlcore.Failed as e:
            item.state, item.stage, item.error = "failed", "", str(e)
            log.info("Скачать: ссылка %s — %s", item.url, e)
            self.bridge.changed.emit(item)
            return
        entries = [dlcore.Item(url, kind=item.kind, quality=item.quality, audio=item.audio, title=title,
                               index=index, looked=True) for url, title, index in found]
        if len(entries) == 1:
            item.url, item.title, item.index = entries[0].url, entries[0].title, entries[0].index
            item.looked, item.state = True, "wait"
            self.bridge.changed.emit(item)
            return
        with self.lock:
            at = next(n for n, i in enumerate(self.queue) if i is item)
            self.queue[at:at + 1] = entries
        log.info("Скачать: плейлист %s — %d видео", item.url, len(entries))
        self.bridge.expanded.emit(item, entries)

    def _emit(self, item):
        """Из потока в окно — только смена состояния; проценты и скорость окно перечитывает само (_tick).

        Раньше ход шёл сигналом не чаще раза в 0,25 с — и последнее число перед паузой терялось: строка
        стояла на 0 %, пока видео качалось.
        """
        key = (item.state, item.stage)
        if self._last_emit.get(id(item)) != key:
            self._last_emit[id(item)] = key
            self.bridge.changed.emit(item)

    def _tick(self):
        with self.lock:
            moving = [i for i in self.queue if i.state in ("work", "look")]
        for item in moving:
            row = self.rows.get(id(item))
            if row is not None:
                self._fill(row, item)
        self._update_progress()

    def stop(self):
        if self.cancel:
            self.cancel.set()
            self.step_text.setText(tr("Останавливаю…"))

    # ---------- окно

    def _step(self, text):
        self.step_text.setText(text)

    def _changed(self, item):
        row = self.rows.get(id(item))
        if row is not None:
            self._fill(row, item)
        if item.state in ("done", "had"):
            self.row_pics.done.discard(item.path)        # тот же файл мог уже быть в другой строке
            self.row_pics.timer.start()
        self._update_progress()
        self._update_buttons()

    def _expanded(self, link, entries):
        row = self.rows.pop(id(link), None)
        at = self.tree.indexOfTopLevelItem(row) if row is not None else self.tree.topLevelItemCount()
        if row is not None:
            self.tree.takeTopLevelItem(at)
        self.tree.insertTopLevelItems(at, [self._make_row(i) for i in entries])
        self._update_progress()

    def _fill(self, row, item):
        what = tr(dlcore.KINDS["video"]) if item.kind == "video" else dlcore.AUDIO_FORMATS[item.audio]
        if item.kind == "video" and item.quality != "best":
            what += " · " + tr("до {h}p", h=item.quality)
        row.setText(0, item.title or item.url)
        row.setToolTip(0, U.tip(tr(item.error or "Не получилось скачать.") + ("\n" + item.tech if item.tech else "")
                                if item.state == "failed" else item.url))
        row.setText(1, what)
        row.setText(2, dupcore.human_size(item.total) if item.total else "")
        row.setText(3, self.state_text(item))
        if row.treeWidget() is not None:                 # тексты — в скрытых столбцах: сама строка не перерисуется
            self.tree.viewport().update(self.tree.visualItemRect(row))

    @staticmethod
    def state_text(item):
        if item.state == "wait":
            return tr("В очереди")
        if item.stage == "pause" and item.state in ("look", "work"):
            return tr("Пауза, чтобы не нагружать сайт…")
        if item.state == "look":
            return tr("Смотрю, что по ссылке…")
        if item.state == "work":
            if item.stage == "process":
                return tr("Собираю файл…")
            parts = [tr("{pct} %", pct=int(item.percent))]
            if item.speed:
                parts.append(tr("{speed}/с", speed=dupcore.human_size(item.speed)))
            if item.eta >= 0:
                parts.append(tr("осталось {t}", t=dupcore.human_time(item.eta)))
            return " · ".join(parts)
        if item.state == "done":
            return tr("Готово")
        if item.state == "had":
            return tr("Уже есть в папке")
        if item.state == "stopped":
            return tr("Остановлено")
        return tr(item.error or "Не получилось скачать.")

    def _update_progress(self):
        with self.lock:
            items = list(self.queue)
        total = len(items)
        finished = [i for i in items if i.state in ("done", "had", "failed", "stopped")]
        current = next((i for i in items if i.state in ("work", "look")), None)
        if not total:
            self.bar.setValue(0)
            return
        part = current.percent / 100 if current and current.state == "work" else 0
        self.bar.setValue(int(1000 * (len(finished) + part) / total))
        if self.busy and current is not None:
            self.step_text.setText(tr("Скачиваю {n} из {total}", n=num(len(finished) + 1), total=num(total)))
            self.title_changed.emit(tr("{app} — скачиваю, {pct}%", app=U.APP_TITLE,
                                       pct=int(100 * (len(finished) + part) / total)))

    def _finished(self):
        self._set_busy(False)
        self.title_changed.emit(U.APP_TITLE)
        with self.lock:
            items = list(self.queue)
        got = sum(i.state == "done" for i in items)
        had = sum(i.state == "had" for i in items)
        bad = sum(i.state == "failed" for i in items)
        stopped = any(i.state == "stopped" for i in items)
        self.outcome = "" if stopped else "ok" if not bad else "warn" if got or had else "fail"
        parts = [tr("Скачано: {n}", n=num(got))]
        if had:
            parts.append(tr("уже было: {n}", n=num(had)))
        if bad:
            parts.append(tr("не получилось: {n}", n=num(bad)))
        self.step_text.setText((tr("Остановлено.") + " " if stopped else "") + " · ".join(parts))
        self.bar.setValue(1000 if not stopped else self.bar.value())
        self._update_buttons()

    def _set_busy(self, busy):
        self.busy = busy
        if busy:
            self.outcome = ""
            self.ticker.start()
        else:
            self.ticker.stop()
        self.btn_stop.setVisible(busy)
        self.bar.setVisible(busy)
        self._update_buttons()

    def _done(self, items=None):
        """У кого файл на месте (скачан или уже был): из items или из всего списка."""
        if items is None:
            with self.lock:
                items = list(self.queue)
        return [i for i in items if i.state in ("done", "had") and i.path and os.path.exists(i.path)]

    def _selected(self):
        return [r.data(0, ITEM_ROLE) for r in self.tree.selectedItems()]

    def _update_buttons(self):
        has_links = bool(self.links.toPlainText().strip())
        self.btn_start.setEnabled(has_links)
        U.why(self.btn_start, "" if has_links else tr("Сначала вставь ссылку."))
        self.btn_start.setText(tr("Добавить в очередь") if self.busy else tr("Скачать"))
        with self.lock:
            idle = [i for i in self.queue if i.state not in ("wait", "look", "work")]
            some = bool(self.queue)
        self.head.setVisible(some or self.busy)
        self.btn_clear.setVisible(bool(idle))
        self.btn_all.setVisible(bool(self._done(idle)))

    def clear_list(self):
        self.remove(list(self.queue))

    def _forget(self, items):
        """Строки этих видео — из списка (из очереди их уже убрали)."""
        for i in items:
            row = self.rows.pop(id(i), None)
            self.dropped.discard(id(i))
            self._last_emit.pop(id(i), None)
            if row is not None:
                self.tree.takeTopLevelItem(self.tree.indexOfTopLevelItem(row))
        if not self.queue:
            self._place(True)
            self.step_text.setText("")
        self._update_buttons()

    def refresh(self):
        """Тема сменилась — перекрасить строки."""
        for row in self.rows.values():
            self._fill(row, row.data(0, ITEM_ROLE))

    def _open(self, item):
        if item and item.state in ("done", "had") and os.path.exists(item.path):
            U.open_file(item.path)

    # ---------- картинки и кнопки в строках

    @staticmethod
    def _pic_path(row):
        item = row.data(0, ITEM_ROLE)
        return item.path if item.kind == "video" and item.state in ("done", "had") else ""

    def _rows_of(self, path):
        return [row for row in self.rows.values() if self._pic_path(row) == path]

    def _hit(self, pos):
        """(видео, кнопка строки) под мышью; None — не над строкой или не над кнопкой."""
        row = self.tree.itemAt(pos)
        if row is None:
            return None, None
        item = row.data(0, ITEM_ROLE)
        return item, self.row_look.button_at(self.tree.visualItemRect(row), item, pos)

    def eventFilter(self, obj, ev):
        kind = ev.type()
        if kind in (QEvent.MouseMove, QEvent.Leave):
            item, b = self._hit(ev.position().toPoint()) if kind == QEvent.MouseMove else (None, None)
            hot = (id(item), b[0]) if b else (0, "")
            if hot != self.row_look.hot:
                self.row_look.hot = hot
                obj.setCursor(Qt.PointingHandCursor if b else Qt.ArrowCursor)
                obj.update()
        elif kind in (QEvent.MouseButtonPress, QEvent.MouseButtonDblClick) and ev.button() == Qt.LeftButton:
            item, b = self._hit(ev.position().toPoint())
            self._pressed = (id(item), b[0]) if b else None
            return b is not None                         # кнопка строки: выделение не меняем
        elif kind == QEvent.MouseButtonRelease and ev.button() == Qt.LeftButton and getattr(self, "_pressed", None):
            item, b = self._hit(ev.position().toPoint())
            was, self._pressed = self._pressed, None
            if b and was == (id(item), b[0]):
                self.act(b[0], item, ev.globalPosition().toPoint())
            return True
        elif kind == QEvent.ToolTip:
            _item, b = self._hit(ev.pos())
            if b:
                QToolTip.showText(ev.globalPos(), b[3], obj)
                return True
        return False

    def act(self, key, item, at=None):
        """Кнопка строки: drop / show / more / again / login."""
        if key == "drop":
            self.drop(item)
        elif key == "show":
            U.reveal(item.path)
        elif key == "again":
            self.retry([item])
        elif key == "login":
            self.sign_in(sitecore.SITES[item.need])
        else:
            self.row_menu(item).exec(at)

    def drop(self, item):
        """Крестик: ждёт очереди — убрать из списка, уже скачивается — остановить только его."""
        with self.lock:
            waiting = item.state == "wait"
            if waiting:
                self.queue[:] = [i for i in self.queue if i is not item]     # одинаковые ссылки — разные строки
        if waiting:
            self._forget([item])
            self._update_progress()
            self._update_buttons()
        elif item.state in ("work", "look"):
            self.dropped.add(id(item))

    def remove(self, items):
        """Из списка; файлы остаются."""
        with self.lock:
            gone = [i for i in items if i.state not in ("wait", "look", "work")]
            self.queue[:] = [i for i in self.queue if not any(i is g for g in gone)]
        self._forget(gone)
        self._update_buttons()

    def _send_menu(self, menu, items):
        for key, name in SEND.items():
            menu.addAction(tr(name), lambda k=key: self.send.emit(k, [i.path for i in self._done(items)]))

    def _all_menu(self):
        menu = QMenu(self)
        self._send_menu(menu, None)
        U.drop(menu, self.btn_all)

    def row_menu(self, item):
        """Что можно сделать со строкой; строка среди выделенных — со всеми выделенными."""
        items = self._selected()
        if not any(i is item for i in items):
            items = [item]
        menu = QMenu(self)
        if self._done([item]):
            menu.addAction(tr("Открыть"), lambda: self._open(item))
            menu.addAction(tr("Показать в папке"), lambda: U.reveal(item.path))
        if self._done(items):
            menu.addSeparator()
            self._send_menu(menu, items)
            menu.addSeparator()
        if item.state in ("failed", "stopped"):
            menu.addAction(tr("Скачать ещё раз"), lambda: self.retry(items))
        if item.state in ("wait", "look", "work"):
            menu.addAction(self.row_look.buttons(item)[0][3], lambda: self.drop(item))
        else:
            menu.addAction(tr("Убрать из списка"), lambda: self.remove(items))
        menu.addAction(tr("Скопировать ссылку"), lambda: QGuiApplication.clipboard().setText(item.url))
        return menu

    def _menu(self, pos):
        row = self.tree.itemAt(pos)
        if row is not None:
            self.row_menu(row.data(0, ITEM_ROLE)).exec(self.tree.viewport().mapToGlobal(pos))

    def retry(self, items):
        again = [i for i in items if i.state in ("failed", "stopped")]
        for i in again:
            self.dropped.discard(id(i))
            i.state, i.stage, i.error, i.tech, i.percent, i.speed, i.eta = "wait", "", "", "", 0.0, 0.0, -1
            self._changed(i)
        if again and not self.busy:
            self._run(self.folder_path())
