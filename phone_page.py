"""Вкладка «С телефона»: приём фото, видео и любых файлов с телефона по домашней сети.

Логика — в phonecore.py. Здесь: включить приём, папка, QR-код для подключения, список принятого и что с ним
дальше. Приём работает, пока открыта программа, — и когда она свёрнута в трей.
"""

import os
import threading
import time

from PySide6.QtCore import QFileInfo, QMimeData, QObject, QRect, QSize, QStandardPaths, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QGuiApplication, QIcon, QKeySequence, QPainter, QPixmap, QShortcut
from PySide6.QtNetwork import QAbstractSocket, QNetworkInterface
from PySide6.QtWidgets import (QAbstractItemView, QFileDialog, QFileIconProvider, QGridLayout, QHBoxLayout, QHeaderView,
                               QLineEdit, QMenu, QProgressBar, QPushButton, QStackedWidget, QTreeWidget, QTreeWidgetItem,
                               QVBoxLayout, QWidget)

import dupcore
import i18n
import phonecore
import qrcore
import ui_util as U
from compress_page import WrapLabel
from dups_page import RowTint
from i18n import num, tr
from logs import log
from thumbs import Thumbs

PATH_ROLE = Qt.UserRole
TICK_MS = 400
NET_MS = 5000                # не сменился ли адрес компьютера в сети
PIC = 44                     # превью в строке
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


class FilesTree(QTreeWidget):
    """Список, из которого файлы можно тащить мышкой наружу: в папку, письмо, чат. Всегда копия, не перенос."""

    def __init__(self):
        super().__init__()
        self.setDragEnabled(True)
        self.setDragDropMode(QAbstractItemView.DragOnly)

    def mimeTypes(self):
        return ["text/uri-list"]

    def mimeData(self, items):
        return files_mime([p for p in (it.data(0, PATH_ROLE) for it in items) if os.path.exists(p)])

    def supportedDropActions(self):
        return Qt.CopyAction

    def startDrag(self, _actions):
        super().startDrag(Qt.CopyAction)


class PhoneBridge(QObject):
    phone = Signal()
    folder = Signal(str)


class PhonePage(QWidget):
    title_changed = Signal(str)
    settings_changed = Signal()
    send = Signal(str, object)            # ("compress" / "convert" / "meta", пути)
    finished = Signal(int, object, str)   # сколько, байт, папка — для уведомления

    def __init__(self, cfg, colors, page, apk):
        super().__init__(objectName="page")
        self.cfg, self.colors = cfg, colors
        self.rc = phonecore.Receiver(self.folder_from_cfg(), page, apk, i18n.LANG)
        self.rc.on_file = self._got
        self.bridge = PhoneBridge()
        self.bridge.phone.connect(self._phone_seen)
        self.rc.on_phone = self.bridge.phone.emit
        self.bridge.folder.connect(self._folder_from_phone)
        self.rc.on_folder = self.bridge.folder.emit
        self.rc.folders = self.recent
        try:
            with open(apk + ".version", encoding="ascii") as f:
                self.rc.apk_version = int(f.read())
        except (OSError, ValueError):
            pass
        self.thumbs = None                # создаётся с первым фото: проигрыватель для кадров видео не бесплатный
        self.icons = QFileIconProvider()
        blank = QPixmap(PIC, PIC)
        blank.fill(Qt.transparent)
        self.blank = QIcon(blank)
        self.by_path = {}                 # путь → строка, которой ещё нужно превью
        self.new = []                     # пришло, но в списке ещё нет: [(путь, размер, время)]
        self.lock = threading.Lock()
        self.pack = []                    # строки нынешней пачки — после неё выделяются
        self.auto = set()                 # что выделили сами, а не человек
        self.problem = ""                 # почему приём не включился
        self._build()
        self.ticker = QTimer(self, interval=TICK_MS)
        self.ticker.timeout.connect(self._tick)
        self.net = QTimer(self, interval=NET_MS)
        self.net.timeout.connect(self._check_net)
        self._show_state()
        if cfg.get("phone_on"):
            self.turn_on()

    @property
    def busy(self):
        return self.rc.on and self.rc.state()[3]

    # ---------- раскладка

    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 20, 28, 20)
        root.setSpacing(16)
        root.addWidget(U.label(tr("С телефона"), "title"))

        card, cl = U.card()
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setColumnMinimumWidth(0, 96)
        grid.addWidget(U.label(tr("Куда"), "strong"), 0, 0)
        frow = QHBoxLayout()
        frow.setSpacing(8)
        self.folder = QLineEdit(self.rc.folder)
        self.folder.setAcceptDrops(False)
        self.folder.editingFinished.connect(self._folder_edited)
        frow.addWidget(self.folder, 1)
        choose = QPushButton(tr("Выбрать…"))
        choose.clicked.connect(self.choose)
        frow.addWidget(choose)
        self.btn_recent = QPushButton(tr("Недавние"))
        self.recent_menu = QMenu(self.btn_recent)
        self.recent_menu.aboutToShow.connect(self._fill_recent)
        self.btn_recent.setMenu(self.recent_menu)
        frow.addWidget(self.btn_recent)
        open_btn = QPushButton(tr("Открыть папку"), objectName="link")
        open_btn.clicked.connect(self.open_folder)
        frow.addWidget(open_btn)
        grid.addLayout(frow, 0, 1)
        cl.addLayout(grid)
        act = QHBoxLayout()
        act.setSpacing(8)
        act.addWidget(U.label(tr("Работает и когда Duplio свёрнут в трей. В чужом Wi-Fi лучше выключить."), "muted"))
        act.addStretch()
        self.btn_view = QPushButton()
        self.btn_view.clicked.connect(lambda: self._show(1 - self.stack.currentIndex()))
        act.addWidget(self.btn_view)
        self.btn_on = QPushButton()
        self.btn_on.clicked.connect(self.toggle)
        act.addWidget(self.btn_on)
        cl.addLayout(act)
        root.addWidget(card)

        prog = QVBoxLayout()
        prog.setSpacing(6)
        self.step_text = U.label("", "strong")
        prog.addWidget(self.step_text)
        self.bar = QProgressBar(textVisible=False, maximum=1000)
        prog.addWidget(self.bar)
        root.addLayout(prog)

        self.stack = QStackedWidget()
        box, bl = U.card()
        row = QHBoxLayout()
        row.setSpacing(32)
        row.addStretch()
        self.qr = QrView()
        row.addWidget(self.qr, 0, Qt.AlignVCenter)
        col = QVBoxLayout()
        col.setSpacing(10)
        col.addStretch()
        self.how_title = U.label("", "h2")
        col.addWidget(self.how_title)
        self.how = WrapLabel("")
        self.how.setFixedWidth(460)
        col.addWidget(self.how)
        self.address = U.label("", "muted")
        self.address.setTextInteractionFlags(Qt.TextSelectableByMouse)
        col.addWidget(self.address)
        self.net_hint = WrapLabel(tr("Не открывается? Разреши Duplio доступ к сети, когда спросит Windows, и проверь, что "
                                     "телефон в той же сети Wi-Fi."), "muted")
        self.net_hint.setFixedWidth(460)
        col.addWidget(self.net_hint)
        self.btn_forget = QPushButton(tr("Отключить все телефоны"), objectName="link")
        self.btn_forget.clicked.connect(self.forget)
        col.addWidget(self.btn_forget, 0, Qt.AlignLeft)
        col.addStretch()
        row.addLayout(col)
        row.addStretch()
        bl.addLayout(row)
        self.stack.addWidget(box)
        self.tree = FilesTree()
        self.tree.setIconSize(QSize(PIC, PIC))
        self.tree.setToolTip(tr("Файлы можно тащить мышкой: в другую папку, письмо или чат."))
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._menu)
        QShortcut(QKeySequence.Copy, self.tree, self.copy, context=Qt.WidgetShortcut)
        self.pic_timer = QTimer(self, singleShot=True, interval=60)
        self.pic_timer.timeout.connect(self._pictures)
        self.tree.verticalScrollBar().valueChanged.connect(lambda _v: self.pic_timer.start())
        self.tree.setColumnCount(3)
        self.tree.setHeaderLabels([tr("Название"), tr("Размер"), tr("Принято")])
        self.tree.setRootIsDecorated(False)
        self.tree.setIndentation(0)
        self.tree.setUniformRowHeights(True)
        self.tree.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.tree.setItemDelegate(RowTint(self.tree))
        self.tree.itemSelectionChanged.connect(self._update_buttons)
        self.tree.itemDoubleClicked.connect(lambda it, _c: os.path.exists(it.data(0, PATH_ROLE))
                                            and U.open_file(it.data(0, PATH_ROLE)))
        hdr = self.tree.header()
        hdr.setStretchLastSection(False)
        hdr.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        hdr.setSectionResizeMode(0, QHeaderView.Stretch)
        for c, w in ((1, 120), (2, 120)):
            hdr.setSectionResizeMode(c, QHeaderView.Interactive)
            self.tree.setColumnWidth(c, w)
        self.stack.addWidget(self.tree)
        root.addWidget(self.stack, 1)

        bottom = QHBoxLayout()
        bottom.setSpacing(10)
        self.btn_show = QPushButton(tr("Показать в папке"))
        self.btn_show.clicked.connect(lambda: self.selected() and U.reveal(self.selected()[0]))
        bottom.addWidget(self.btn_show)
        bottom.addSpacing(12)
        self.btn_to = {}
        for key, name in (("compress", tr("Сжать")), ("convert", tr("Конвертировать")),
                          ("meta", tr("Убрать метаданные"))):
            b = QPushButton(name)
            b.clicked.connect(lambda _=False, k=key: self.send.emit(k, self.selected()))
            bottom.addWidget(b)
            self.btn_to[key] = b
        bottom.addStretch()
        self.btn_clear = QPushButton(tr("Очистить список"))
        self.btn_clear.setToolTip(tr("Файлы останутся в папке."))
        self.btn_clear.clicked.connect(self.clear_list)
        bottom.addWidget(self.btn_clear)
        root.addLayout(bottom)
        self._show(0)

    # ---------- папка

    def recent(self):
        """Папки на выбор, нынешняя первой; пропавшие не предлагаем. Зовёт и поток сервера."""
        out, seen = [], set()
        for p in [self.rc.folder, *self.cfg.get("phone_folders", []), default_folder()]:
            if os.path.normcase(p) not in seen and (p in (self.rc.folder, default_folder()) or os.path.isdir(p)):
                seen.add(os.path.normcase(p))
                out.append(p)
        return out[:RECENT]

    def _fill_recent(self):
        self.recent_menu.clear()
        for p in self.recent():
            act = self.recent_menu.addAction(p.replace("&", "&&"), lambda path=p: self._use(path))
            act.setCheckable(True)
            act.setChecked(p == self.rc.folder)

    def _use(self, path):
        self.folder.setText(path)
        self._folder_edited()

    def _remember(self, old):
        """Прежняя папка остаётся среди недавних, нынешняя — первая."""
        rest = [p for p in [old, *self.cfg.get("phone_folders", [])]
                if os.path.normcase(p) != os.path.normcase(self.rc.folder)]
        self.cfg["phone_folders"] = list(dict.fromkeys([self.rc.folder, *rest]))[:RECENT]

    def _folder_from_phone(self, path):
        old = self.folder.text()
        self.folder.setText(path)
        if os.path.normcase(path) != os.path.normcase(self.folder_from_cfg()):
            log.info("С телефона: папку сменили на телефоне")
            self._remember(old)
            self._save("phone_folder", path)

    def folder_from_cfg(self):
        return os.path.normpath(self.cfg.get("phone_folder") or default_folder())

    def _folder_edited(self):
        text = self.folder.text().strip().strip('"')
        if text and not os.path.isabs(text):
            U.warn(self, tr("Впиши путь к папке целиком или нажми «Выбрать…»."))
            self.folder.setText(self.rc.folder)
            return
        path = os.path.normpath(text or default_folder())
        self.folder.setText(path)
        if path != self.rc.folder:
            old, self.rc.folder = self.rc.folder, path       # следующий файл ляжет уже сюда
            self._remember(old)
            self._save("phone_folder", path if text else "")

    def choose(self):
        start = self.rc.folder if os.path.isdir(self.rc.folder) else os.path.expanduser("~")
        d = QFileDialog.getExistingDirectory(self, tr("Куда класть файлы с телефона"), start)
        if d:
            self.folder.setText(os.path.normpath(d))
            self._folder_edited()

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

    def turn_off(self):
        self.net.stop()
        self.rc.stop()
        self.ticker.stop()
        self._flush()
        self.problem = ""
        self._show_state()
        self.title_changed.emit(U.APP_TITLE)

    def _check_net(self):
        """Компьютер сменил адрес (другая сеть, роутер выдал новый) — переезжаем; посреди приёма — нет."""
        ip = lan_address()
        if self.busy or (self.rc.on and ip == self.rc.ip) or not (ip or self.rc.on):
            return
        self.rc.stop()
        self.turn_on()

    def forget(self):
        if self.busy:
            U.warn(self, tr("Файлы ещё идут — дождись конца."))
            return
        if not U.ask_yes_no(self, tr("Отключить все телефоны? Чтобы снова отправлять файлы, QR-код придётся "
                                     "отсканировать ещё раз."), yes=tr("Отключить")):
            return
        self._save("phone_token", phonecore.new_token())
        self.rc.stop()
        self.turn_on()

    def shutdown(self):
        """Выход из программы: порт отпустить, недопринятое убрать."""
        self.net.stop()
        self.ticker.stop()
        self.rc.stop()

    # ---------- что на экране

    def _show(self, index):
        self.stack.setCurrentIndex(index)
        self.btn_view.setText(tr("QR-код") if index else tr("Список"))
        self._update_buttons()

    def _show_state(self):
        on = self.rc.on
        want = bool(self.cfg.get("phone_on"))
        self.btn_on.setText(tr("Выключить приём") if want else tr("Включить приём"))
        self.btn_on.setObjectName("" if want else "accent")
        U.repolish(self.btn_on)
        self.qr.set_text(self.rc.url)
        self.qr.setVisible(on)
        self.address.setText(self.rc.url)
        for w in (self.address, self.net_hint, self.btn_forget):
            w.setVisible(on)
        if on:
            self.how_title.setText(tr("Подключи телефон — один раз"))
            self.how.setText(tr("1. Наведи камеру телефона на код и открой ссылку.\n"
                                "2. Поставь приложение или отправляй прямо со страницы.\n"
                                "3. Дальше — из Галереи: «Поделиться» → Duplio."))
        else:
            self.how_title.setText(self.problem or tr("Приём выключен"))
            self.how.setText("" if self.problem else tr("Включи приём — появится QR-код для телефона."))
        self.how.setVisible(bool(self.how.text()))
        self.step_text.setText(tr("Жду файлы") if on else tr("Приём выключен") if not want else self.problem)
        self.bar.setValue(0)
        self._update_buttons()

    def _phone_seen(self):
        if self.rc.on and not self.busy and not self.tree.topLevelItemCount():
            self.step_text.setText(tr("Телефон на связи"))

    def _got(self, path, size):                       # из потока сервера
        with self.lock:
            self.new.append((path, size, time.time()))

    def _flush(self):
        """Пришедшее — в список одной пачкой: по строке на файл дерево добавляет медленно."""
        with self.lock:
            new, self.new = self.new, []
        if not new:
            return
        rows = []
        for path, size, when in reversed(new):        # свежее — сверху
            it = QTreeWidgetItem([os.path.basename(path), dupcore.human_size(size),
                                  time.strftime("%H:%M", time.localtime(when))])
            it.setData(0, PATH_ROLE, path)
            it.setSizeHint(0, QSize(0, PIC + 8))
            it.setIcon(0, self.blank)                 # место под превью сразу: иначе имя прыгнет вправо
            self.by_path[path] = it
            it.setToolTip(0, path)
            rows.append(it)
        first = not self.tree.topLevelItemCount()
        self.tree.insertTopLevelItems(0, rows)
        self.pack = rows + self.pack
        extra = self.tree.topLevelItemCount() - MAX_ROWS
        if extra > 0:
            gone = [self.tree.takeTopLevelItem(MAX_ROWS) for _ in range(extra)]
            for r in gone:
                self.by_path.pop(r.data(0, PATH_ROLE), None)
            gone = {id(r) for r in gone}
            self.pack = [r for r in self.pack if id(r) not in gone]
        if first:
            self._show(1)
        self.pic_timer.start()
        self._update_buttons()

    def _tick(self):
        done, total, size, going = self.rc.state()
        end = self.rc.take_finished()                 # до _flush: всё принятое к этому моменту уже в self.new
        self._flush()
        if end:
            self._done(*end)
        elif going:
            self.bar.setValue(int(1000 * done / max(1, total)))
            self.step_text.setText(tr("Принимаю {n} из {total} · {size}", n=num(min(done + 1, total)), total=num(total),
                                      size=dupcore.human_size(size)))
            self.title_changed.emit(tr("{app} — принимаю, {pct}%", app=U.APP_TITLE, pct=int(100 * done / max(1, total))))

    def _done(self, n, size, total):
        self.title_changed.emit(U.APP_TITLE)
        log.info("С телефона: принято %d из %d, %s", n, total, dupcore.human_size(size))
        self.bar.setValue(int(1000 * n / max(1, total)))
        self.step_text.setText(tr("Принято: {n} · {size}", n=num(n), size=dupcore.human_size(size)) if n >= total else
                               tr("Принято {n} из {total} — остальное телефон не прислал", n=num(n), total=num(total)))
        pack, self.pack = self.pack, []
        # Готовое сразу выделено: осталось нажать «Сжать» и т. п. Выбранное человеком не сбиваем.
        if {id(it) for it in self.tree.selectedItems()} <= self.auto:
            self.tree.blockSignals(True)
            self.tree.clearSelection()
            self.auto = {id(it) for it in pack}
            for it in pack:
                it.setSelected(True)
            self.tree.blockSignals(False)
        self._update_buttons()
        if n:
            self.finished.emit(n, size, self.rc.folder)

    # ---------- список

    def _pictures(self):
        """Превью — только тем строкам, что на экране: из тысячи принятых фото видно двадцать."""
        view = self.tree.viewport()
        it = self.tree.itemAt(4, 4)
        while it is not None and self.tree.visualItemRect(it).top() < view.height():
            path = it.data(0, PATH_ROLE)
            if self.by_path.get(path) is it and os.path.exists(path):
                if os.path.splitext(path)[1].lower() in dupcore.MEDIA_EXT:
                    if self.thumbs is None:
                        self.thumbs = Thumbs(PIC * 2)
                        self.thumbs.ready.connect(self._picture)
                    img = self.thumbs.get(path)
                    if img is not None:
                        self._picture(path, img)
                else:
                    del self.by_path[path]
                    it.setIcon(0, self.icons.icon(QFileInfo(path)))
            it = self.tree.itemBelow(it)

    def _picture(self, path, img):
        it = self.by_path.pop(path, None)
        if it is None:
            return
        if img.isNull():                              # формат, который Qt не читает, — значок файла
            it.setIcon(0, self.icons.icon(QFileInfo(path)))
            return
        side = PIC * 2
        pix = QPixmap(side, side)
        pix.fill(Qt.transparent)
        p = QPainter(pix)
        small = img.scaled(side, side, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        p.drawImage((side - small.width()) // 2, (side - small.height()) // 2, small)
        p.end()
        icon = QIcon(pix)
        icon.addPixmap(pix, QIcon.Selected)           # выделенное фото — своими цветами, а не синим
        it.setIcon(0, icon)

    def copy(self):
        if self.selected():
            QGuiApplication.clipboard().setMimeData(files_mime(self.selected()))

    def _menu(self, pos):
        paths = self.selected()
        if self.tree.itemAt(pos) is None or not paths:
            return
        menu = QMenu(self)
        menu.addAction(tr("Открыть"), lambda: U.open_file(paths[0]))
        menu.addAction(tr("Показать в папке"), lambda: U.reveal(paths[0]))
        menu.addAction(tr("Копировать"), self.copy)
        menu.exec(self.tree.viewport().mapToGlobal(pos))

    def selected(self):
        return [p for p in (it.data(0, PATH_ROLE) for it in self.tree.selectedItems()) if os.path.exists(p)]

    def _update_buttons(self):
        has = bool(self.tree.topLevelItemCount())
        listed = self.stack.currentIndex() == 1
        ready = listed and any(os.path.exists(it.data(0, PATH_ROLE)) for it in self.tree.selectedItems())
        for b in [self.btn_show, *self.btn_to.values()]:
            b.setEnabled(ready)
            U.why(b, "" if ready else tr("Выбери файлы в списке."))
        self.btn_view.setVisible(has)
        self.btn_clear.setEnabled(has)
        U.why(self.btn_clear, "" if has else tr("Список и так пуст."))

    def clear_list(self):
        self.pack = []
        self.by_path.clear()
        self.tree.clear()
        self._show(0)
        if not self.busy:
            self._show_state()
