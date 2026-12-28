"""Вкладка «Метаданные»: что фото и видео рассказывают о человеке, и как это убрать без пересжатия."""

import os
import threading
import time

from PySide6.QtCore import QObject, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QFileDialog, QFrame, QHBoxLayout, QHeaderView,
                               QLineEdit, QMenu, QProgressBar, QPushButton, QSizePolicy, QSplitter, QStackedWidget,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

import compcore
import dupcore
import metacore
import start_page
import ui_util as U
from compress_page import Picture, Previews, WrapLabel
from dups_page import RowTint, StepClock, _problems_text
from glyphs import GlyphButton
from i18n import num, plural, tr
from logs import log
from thumbs import TreePics

FILE_ROLE = Qt.UserRole
PRESETS = {"all": "Всё", "place": "Только место", "custom": "Свой набор"}
SHORT = {"place": "место", "camera": "камера", "time": "время", "author": "автор", "thumb": "превью",
         "other": "прочее"}
OUTPUTS = {"replace": "Заменить оригиналы", "copies": "Копии в папку"}
PIC = 40                    # картинка в строке списка


def EMPTY_TEXT():
    return tr("Здесь появятся фото и видео, в которых есть что убрать: место съёмки, камера, время, автор.\n\n"
              "Сами фото и видео не меняются — только служебные записи внутри файла.")


def what_text(item, groups):
    """Что уберётся из файла: (короткая строка для списка — до трёх групп и «+N», полная — для подсказки)."""
    names = [tr(SHORT[g]) for g in metacore.GROUPS
             if g in groups and any(f.group == g for f in item.to_remove(groups))]
    short = ", ".join(names[:3]) + (f" +{len(names) - 3}" if len(names) > 3 else "")
    return short, ", ".join(names)


class Bridge(QObject):
    """Сигналы из рабочего потока в окно. object — чтобы большие числа не обрезались."""
    progress = Signal(str, object, object, str)       # шаг, сделано, всего, имя
    item = Signal(object)
    scanned = Signal(object)
    cleaned = Signal(object)
    failed = Signal(str)


class MetaPage(QWidget):
    outcome = ""                      # чем кончилась последняя работа: ok, warn (не всё вышло), fail; "" — нечего сказать
    title_changed = Signal(str)
    settings_changed = Signal()
    FOLDER_KEY, RECENT_KEY = "meta_folder", "meta_recent"

    def __init__(self, cfg, colors):
        super().__init__(objectName="page")
        self.cfg, self.colors = cfg, colors
        self.busy = False
        self.cancel = None
        self.result = None
        self.items = []             # прочитанные файлы
        self.shown = []             # в списке: те, в которых есть что убрать
        self.marked = set()
        self.tree_items = {}
        self.current = None
        self.scan_root = ""
        self.drop_files = None
        self._updating = False
        self._times = {}
        self.previews = Previews(360)
        self.previews.ready.connect(self._preview_ready)
        self.bridge = Bridge()
        self.bridge.progress.connect(self._show_progress)
        self.bridge.item.connect(lambda it: self.pending.append(it))
        self.bridge.scanned.connect(self._scan_done)
        self.bridge.cleaned.connect(self._clean_done)
        self.bridge.failed.connect(self._failed)
        self.pending = []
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
        self.folder = QLineEdit(self.cfg.get("meta_folder") or self.cfg.get("last_folder", ""))
        self.folder.setPlaceholderText(tr("Например, E:\\ или C:\\Users\\Имя\\Pictures"))
        self.folder.returnPressed.connect(self.start)
        self.folder.setAcceptDrops(False)        # файлы бросают на окно целиком — поле их не перехватывает
        self.folder.textEdited.connect(lambda _t: self.use_files(None))
        top.addWidget(self.folder, 1)
        self.files_note = U.label("", "strong")
        top.addWidget(self.files_note, 1)
        self.files_reset = QPushButton(tr("Сбросить"), objectName="link")
        self.files_reset.setToolTip(tr("Снова проверять папку из поля"))
        self.files_reset.clicked.connect(lambda: self.use_files(None))
        top.addWidget(self.files_reset)
        self.btn_recent = start_page.recent_button(self)
        top.addWidget(self.btn_recent)
        choose = GlyphButton(self.colors, "folder", tr("Папка…"))
        choose.clicked.connect(self.choose)
        top.addWidget(choose)
        self.btn_files = QPushButton(tr("Файлы…"))
        self.btn_files.clicked.connect(self.choose_files)
        top.addWidget(self.btn_files)
        self._build_what()
        top.addWidget(self.what_btn)
        self.out_btn, self.output_btns = U.choice(self, self.colors, [(k, tr(v)) for k, v in OUTPUTS.items()],
                                                  self._output_picked, tr("Что сделать с файлами"))
        top.addWidget(self.out_btn)
        self.btn_stop = QPushButton(tr("Остановить"))
        self.btn_stop.clicked.connect(self.stop)
        top.addWidget(self.btn_stop)
        self.btn_start = QPushButton(tr("Проверить файлы"), objectName="accent")
        self.btn_start.clicked.connect(self.start)
        top.addWidget(self.btn_start)
        root.addLayout(top)

        self.copies_row = QWidget()                      # только для «Копии в папку»
        crow = QHBoxLayout(self.copies_row)
        crow.setContentsMargins(0, 0, 0, 0)
        crow.setSpacing(8)
        crow.addWidget(U.label(tr("Куда сложить копии"), "muted"))
        self.copies = QLineEdit(self.cfg.get("meta_copies", ""))
        self.copies.setAcceptDrops(False)
        self.copies.setPlaceholderText(tr("Папка для очищенных копий"))
        self.copies.textEdited.connect(self._copies_edited)
        crow.addWidget(self.copies, 1)
        self.copies_choose = QPushButton(tr("Выбрать…"))
        self.copies_choose.clicked.connect(self.choose_copies)
        crow.addWidget(self.copies_choose)
        root.addWidget(self.copies_row)

        head = QHBoxLayout()
        head.setSpacing(8)
        self.step_text = U.label(tr("Выбери папку и нажми «Проверить файлы»"), "h2")
        head.addWidget(self.step_text)
        self.elapsed = U.label("", "muted")
        head.addWidget(self.elapsed)
        head.addStretch()
        self.btn_skipped = QPushButton(objectName="link")
        self.btn_skipped.clicked.connect(self.show_skipped)
        self.btn_skipped.hide()
        head.addWidget(self.btn_skipped)
        self.btn_errors = QPushButton(objectName="link")
        self.btn_errors.clicked.connect(self.show_errors)
        self.btn_errors.hide()
        head.addWidget(self.btn_errors)
        self.btn_mark_all = QPushButton(tr("Отметить все"))
        self.btn_mark_all.clicked.connect(lambda: self._mark_all(True))
        head.addWidget(self.btn_mark_all)
        self.btn_unmark = QPushButton(tr("Снять отметки"))
        self.btn_unmark.clicked.connect(lambda: self._mark_all(False))
        head.addWidget(self.btn_unmark)
        root.addLayout(head)
        self.bar = QProgressBar(textVisible=False, maximum=1000)
        root.addWidget(self.bar)
        self.status = WrapLabel("", "muted")
        self.status.hide()
        root.addWidget(self.status)

        split = QSplitter(Qt.Horizontal)
        split.setChildrenCollapsible(False)
        split.setHandleWidth(28)
        self.stack = QStackedWidget()
        self.empty = U.label(EMPTY_TEXT(), "empty")
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setWordWrap(True)
        self.stack.addWidget(self.empty)
        self.tree = QTreeWidget()
        self.tree.setColumnCount(4)
        self.tree.setHeaderLabels([tr("Убрать"), tr("Файл"), tr("Что уберётся"), tr("Где лежит")])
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
        for col, w in enumerate((76, 220, 270)):
            self.tree.setColumnWidth(col, w)
        self.tree.itemChanged.connect(self._item_changed)
        self.tree.currentItemChanged.connect(lambda cur, _p: self.show_item(cur.data(1, FILE_ROLE) if cur else None))
        self.tree.itemDoubleClicked.connect(lambda it, col: col and U.open_file(it.data(1, FILE_ROLE).path))
        self.stack.addWidget(self.tree)
        self.stack.installEventFilter(self)
        self.row_pics = TreePics(self.tree, PIC, 1, lambda it: it.data(1, FILE_ROLE).path,
                                 lambda path: self.tree_items.get(path))
        split.addWidget(self.stack)

        side = QWidget()
        body = QVBoxLayout(side)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(10)
        self.pic = Picture("", self.colors)
        self.pic.setMinimumWidth(140)
        self.pic.setFixedHeight(130)
        body.addWidget(self.pic)
        self.side_name = U.label("", "h2")
        self.side_name.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        body.addWidget(self.side_name)
        self.fields = QTreeWidget()
        self.fields.setColumnCount(3)
        self.fields.setHeaderLabels([tr("Поле"), tr("Значение"), tr("После")])
        self.fields.setRootIsDecorated(False)
        self.fields.setIndentation(0)
        self.fields.setSelectionMode(QAbstractItemView.NoSelection)
        self.fields.setFocusPolicy(Qt.NoFocus)
        self.fields.setItemDelegate(RowTint(self.fields))
        fh = self.fields.header()
        fh.setStretchLastSection(False)
        fh.setSectionResizeMode(1, QHeaderView.Stretch)
        fh.setSectionResizeMode(0, QHeaderView.Interactive)
        fh.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.fields.setColumnWidth(0, 170)
        body.addWidget(self.fields, 1)
        side.setMinimumWidth(360)
        side.installEventFilter(self)
        self.side = side
        self.stack.currentChanged.connect(lambda i: self.side.setVisible(i != 0))      # показывать нечего — прячем
        split.addWidget(side)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        split.setSizes([740, 460])
        self.split = split
        root.addWidget(split, 1)

        bottom = QHBoxLayout()
        bottom.setSpacing(16)
        self.output_note = U.label("", "muted")
        bottom.addWidget(self.output_note)
        bottom.addStretch()
        self.btn_go = QPushButton(objectName="danger")
        self.btn_go.clicked.connect(self.run_marked)
        bottom.addWidget(self.btn_go)
        root.addLayout(bottom)

        preset = self.cfg.get("meta_preset", "all")
        self.preset_btns[preset if preset in PRESETS else "all"].setChecked(True)
        out = self.cfg.get("meta_output", "replace")
        self.output_btns[out if out in OUTPUTS else "replace"].setChecked(True)
        self._show_what()
        self.show_item(None)
        self.use_files(None)
        self.side.hide()
        self.start_page = start_page.StartPage(
            self, "meta", tr("Что фото расскажут о тебе?"),
            tr("Место, время, телефон, автор. Покажу, что записано, и уберу лишнее"), (self.what_btn, self.out_btn))
        self.pages.insertWidget(0, self.start_page)
        self.pages.setCurrentIndex(0)

    def show_work(self):
        """Папку или файлы выбрали — к списку; проверка — по кнопке."""
        self.pages.setCurrentIndex(1)

    def recent_text(self, r):
        return tr("убирать нечего") if not r["n"] else \
            tr("очищено файлов: {n}", n=num(r["n"])) if r["done"] else tr("есть что убрать: {n}", n=num(r["n"]))

    def _build_what(self):
        """Список «что убрать»: два готовых набора и галочки по отдельности. Кнопка говорит, что выбрано."""
        self.what_popup = U.Popup(self, self.colors)
        lay = self.what_popup.lay
        self.preset_group = QButtonGroup(self)
        self.preset_btns = {}
        for key, title in PRESETS.items():
            b = U.PopupPick(tr(title))
            self.preset_group.addButton(b)
            b.toggled.connect(lambda on, k=key: on and self._preset_picked(k))
            b.clicked.connect(self.what_popup.hide)
            lay.addWidget(b)
            self.preset_btns[key] = b
        self.preset_btns["custom"].hide()                # свой набор получается сам, когда меняют галочки
        line = QFrame(objectName="line")
        line.setFixedHeight(1)
        lay.addWidget(line)
        self.checks = {}
        saved = set(self.cfg.get("meta_groups") or metacore.GROUPS)
        for key, title in metacore.GROUPS.items():
            c = U.PopupRow(tr(title))
            c.setChecked(key in saved)
            c.toggled.connect(self._checks_changed)
            lay.addWidget(c)
            self.checks[key] = c
        note = WrapLabel(tr("Поворот и цвет остаются всегда."), "muted")
        note.setFixedWidth(300)
        note.setContentsMargins(10, 4, 10, 8)
        lay.addWidget(note)
        self.what_btn = GlyphButton(self.colors, "chevron", " ", right=True)
        self.what_btn.setToolTip(tr("Что убрать"))
        self.what_btn.popup = self.what_popup
        self.what_btn.clicked.connect(lambda: self.what_popup.toggle_at(self.what_btn))

    def _show_what(self):
        n, preset = len(self.groups()), self.preset()
        self.what_btn.setText(tr("Что убрать") if not n else tr("Убрать всё") if preset == "all" else
                              tr("Только место") if preset == "place" else tr("Свой набор: {n}", n=n))
        self.what_btn.updateGeometry()

    DIR_ROOM = 660                     # уже этого «Где лежит» не помещается: путь — в подсказке у имени
    PIC_ROOM, PIC_BIG = 320, 520       # ниже первого превью не показываем (место — таблице), выше второго — крупнее

    def eventFilter(self, obj, ev):
        if obj is getattr(self, "side", None) and ev.type() == ev.Type.Resize:
            self.pic.setFixedHeight(220 if obj.height() >= self.PIC_BIG else 130)
            self.pic.setVisible(obj.height() >= self.PIC_ROOM)
            self.fields.setColumnWidth(0, 205 if obj.width() >= 440 else 170)
            self._show_name()
        elif obj is getattr(self, "stack", None) and ev.type() == ev.Type.Resize:
            self.tree.setColumnHidden(3, obj.width() < self.DIR_ROOM)
        return False

    def _show_name(self):
        name = os.path.basename(self.current.path) if self.current is not None else ""
        self.side_name.setText(self.side_name.fontMetrics().elidedText(name, Qt.ElideMiddle, self.side.width() - 4))
        self.side_name.setToolTip(self.current.path if self.current is not None else "")

    # ---------- что убрать и куда

    def groups(self):
        return {k for k, c in self.checks.items() if c.isChecked()}

    def preset(self):
        return next((k for k, b in self.preset_btns.items() if b.isChecked()), "all")

    def output(self):
        return next((k for k, b in self.output_btns.items() if b.isChecked()), "replace")

    def _preset_picked(self, key):
        if key in metacore.PRESETS:
            want = set(metacore.PRESETS[key])
            self._updating_checks = True
            try:
                for k, c in self.checks.items():
                    c.setChecked(k in want)
            finally:
                self._updating_checks = False
        self.cfg["meta_preset"] = key
        self._selection_changed()

    def _checks_changed(self, *_):
        if getattr(self, "_updating_checks", False):
            return
        groups = self.groups()
        match = next((k for k, v in metacore.PRESETS.items() if set(v) == groups), "custom")
        if not self.preset_btns[match].isChecked():
            self.preset_btns[match].blockSignals(True)
            self.preset_btns[match].setChecked(True)
            self.preset_btns[match].blockSignals(False)
            self.cfg["meta_preset"] = match
        self._selection_changed()

    def _selection_changed(self):
        self._show_what()
        self.cfg["meta_groups"] = sorted(self.groups())
        self.settings_changed.emit()
        self._update_counts()
        if self.items:
            self.refresh()

    def _output_picked(self, key):
        copies = key == "copies"
        self.copies_row.setVisible(copies)
        self.output_note.setText(tr("Оригиналы не изменятся.") if copies else
                                 tr("Оригиналы уйдут в Корзину; имена и даты файлов те же."))
        if copies and not self.copies.text().strip():
            self._suggest_copies()
        self.cfg["meta_output"] = key
        self.settings_changed.emit()
        self._update_summary()

    def _suggest_copies(self):
        base = self._base_folder()
        if base:
            self.copies.setText(metacore.default_copies_folder(base))

    def _copies_edited(self, text):
        self.cfg["meta_copies"] = text.strip()
        self.settings_changed.emit()

    def _base_folder(self):
        if self.drop_files:
            try:
                return os.path.commonpath([p if os.path.isdir(p) else os.path.dirname(p) for p in self.drop_files])
            except ValueError:
                return os.path.dirname(self.drop_files[0])
        text = self.folder.text().strip().strip('"')
        return text if text and os.path.isdir(text) else ""

    def choose(self):
        d = QFileDialog.getExistingDirectory(self, tr("Где проверить метаданные"), self.folder.text() or "")
        if d:
            self.use_folder(d)

    def choose_files(self):
        """Не папка, а отдельные файлы — один или несколько."""
        at = os.path.dirname(self.drop_files[0]) if self.drop_files else self.folder.text()
        paths = U.pick_files(self, tr("Какие файлы проверить"), at, metacore.EXTS)
        if paths:
            self.use_files(paths)

    def choose_copies(self):
        d = QFileDialog.getExistingDirectory(self, tr("Папка для очищенных копий"), self.copies.text() or "")
        if d:
            self.copies.setText(os.path.normpath(d))
            self._copies_edited(self.copies.text())

    def use_folder(self, path):
        self.use_files(None)
        self.folder.setText(os.path.normpath(path))
        self.show_work()
        if self.output() == "copies" and not self.cfg.get("meta_copies"):
            self._suggest_copies()
        self.btn_start.setFocus()

    def use_files(self, paths):
        """Проверить именно эти файлы и папки: выбранные или перетащенные (None — снова папку из поля)."""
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

    # ---------- проверка файлов

    def start(self):
        if self.busy:
            return
        self.show_work()
        if self.drop_files:
            root = [p for p in self.drop_files if os.path.exists(p)]
            if not root:
                U.warn(self, tr("Этих файлов больше нет на месте."))
                return
            self.scan_root = self._base_folder()
        else:
            root = self.folder.text().strip().strip('"')
            if not root or not os.path.isdir(root):
                U.warn(self, tr("Такой папки нет. Нажми «Папка…» и укажи папку."))
                return
            self.cfg["meta_folder"] = root
            self.settings_changed.emit()
            self.scan_root = os.path.abspath(root)
        if not self.groups():
            U.warn(self, tr("Отметь, что убрать."))
            return
        if not compcore.tool("ffprobe"):
            log.warning("Метаданные: нет ffprobe — видео пропускаются при очистке")
        self.items, self.shown, self.marked, self.pending = [], [], set(), []
        self.result = None
        self._times = {}
        self.previews.clear()
        self.refresh()
        self.empty.setText(tr("Читаю файлы…"))
        self.btn_skipped.hide()
        self.btn_errors.hide()
        exclude = self.copies.text().strip() if self.output() == "copies" else None
        self._begin(tr("Ищу фото и видео…"))
        load = self.cfg.get("load", "gentle")
        log.info("Метаданные: проверка %s · нагрузка %s", root, load)
        self.phase = "scan"
        self.worker = threading.Thread(target=self._scan_worker, args=(root, self.cancel, load, exclude), daemon=True)
        self.worker.start()

    def _begin(self, text):
        self.cancel = threading.Event()
        self.clock = StepClock()
        self.started = time.monotonic()
        self._last_push = 0.0
        self._set_busy(True)
        self.step_text.setText(text)
        self._set_status("")
        self.ticker.start()
        self._tick()

    def _set_status(self, text):
        """Строка под полосой: пустая — прячется и не занимает высоту."""
        self.status.setText(text)
        self.status.setVisible(bool(text))

    def _push(self, step, done, total, name=""):
        now = time.monotonic()
        if now - self._last_push > 0.15 or done >= total or done == 0:
            self._last_push = now
            self.bridge.progress.emit(step, done, total, name)

    def _scan_worker(self, root, cancel, load, exclude):
        try:
            res = metacore.scan(root, lambda d, t: self._push("scan", d, t), cancel, load, exclude=exclude)
            self.bridge.scanned.emit(res)
        except Exception as e:                     # окно не должно зависнуть в «читаю» навсегда
            log.exception("Метаданные: проверка упала")
            self.bridge.failed.emit(str(e))

    def _tick(self):
        if self.busy:
            self.elapsed.setText(tr("прошло {t}", t=dupcore.human_time(time.monotonic() - self.started)))

    def _show_progress(self, step, done, total, name):
        if not self.busy:
            return
        if step == "scan" and not done:
            self.bar.setRange(0, 0)
            self.step_text.setText(tr("Ищу фото и видео…"))
            self._set_status(tr("Найдено файлов: {n}.", n=num(total)))
            return
        self.bar.setRange(0, 1000)
        self.bar.setValue(int(1000 * done / total) if total else 0)
        if step == "scan":
            self.step_text.setText(tr("Читаю файлы · {done} из {total}", done=num(done), total=num(total)))
        elif step == "clean":
            self.step_text.setText(tr("Убираю метаданные · {done} из {total}", done=num(done), total=num(total)))
        else:
            self.step_text.setText(tr("Заменяю файлы · {done} из {total}", done=num(done), total=num(total))
                                   if step == "replace" else
                                   tr("Сохраняю копии · {done} из {total}", done=num(done), total=num(total)))
        pct = done * 100 // total if total else 0
        self.title_changed.emit(tr("{app} — метаданные, {pct}%", app=U.APP_TITLE, pct=pct))
        _rate, left = self.clock.update(step, done, total)
        parts = [tr("осталось ≈ {t}", t=dupcore.human_time(left)) if left is not None
                 else tr("считаю, сколько осталось…")]
        if name:
            parts.append(tr("сейчас: {name}", name=name))
        self._set_status(" · ".join(parts))

    def stop(self):
        if self.cancel:
            self.cancel.set()
            self.step_text.setText(tr("Останавливаю…"))

    def _failed(self, text):
        self._set_busy(False)
        self.outcome = "fail"
        self.row_pics.reset()
        self.title_changed.emit(U.APP_TITLE)
        U.warn(self, tr("Работа прервалась из-за ошибки:\n{text}", text=text))

    def _end(self):
        took = dupcore.human_time(time.monotonic() - self.started)
        self._set_busy(False)
        self.title_changed.emit(U.APP_TITLE)
        self.bar.setRange(0, 1000)
        self.elapsed.setText("")
        return took

    def _scan_done(self, res):
        took = self._end()
        self.result = res
        self.items = [i for i in res.items if not i.skip]
        self.bar.setValue(0 if res.cancelled else 1000)
        self.marked = set()
        self.refresh(mark_new=True)
        if res.cancelled:
            self.step_text.setText(tr("Проверка остановлена"))
        elif self.drop_files is None:
            start_page.remember(self, self.scan_root, len(self.shown))
        skipped = [i for i in res.items if i.skip]
        self.outcome = "" if res.cancelled else "warn" if skipped or res.errors else "ok"
        log.info("Метаданные: прочитано %d за %s, есть что убрать %d, не прочитано %d, ошибок %d",
                 res.files_seen, took, len(self.shown), len(skipped), len(res.errors))
        for i in skipped[:100]:
            log.info("   не прочитан: %s — %s", i.path, i.skip)
        seen = ""                                   # сколько прочитано — в заголовке; здесь только особое
        if res.cloud_skipped:
            seen += tr(" Пропущено файлов, которые лежат только в облаке или на телефоне: {n} — их пришлось "
                       "бы скачивать.", n=num(res.cloud_skipped))
        if res.unsupported:
            seen += tr(" Файлов другого типа: {n} — их программа не читает.", n=num(res.unsupported))
        self._set_status(seen.strip())
        if skipped:
            self.btn_skipped.setText(tr("Не прочитались: {n}", n=num(len(skipped))))
            self.btn_skipped.show()
        if res.errors:
            self.btn_errors.setText(tr("Папки с ошибками: {n}", n=num(len(res.errors))))
            self.btn_errors.show()

    def _set_busy(self, busy):
        self.busy = busy
        if busy:
            self.outcome = ""
        self.btn_start.setEnabled(not busy)
        self.btn_stop.setEnabled(busy)
        U.why(self.btn_start, tr("Уже работаю — дождись конца или нажми «Остановить».") if busy else "")
        U.why(self.btn_stop, "" if busy else tr("Сейчас ничего не идёт — останавливать нечего."))
        self.btn_start.setVisible(not busy)      # одна главная кнопка: «Проверить файлы» или «Остановить»
        self.btn_stop.setVisible(busy)
        self.bar.setVisible(busy)
        later = tr("Это можно поменять, когда работа закончится.") if busy else ""
        for b in (self.what_btn, self.out_btn, self.copies, self.copies_choose):
            b.setEnabled(not busy)
            U.why(b, later)
        if not busy:
            self.ticker.stop()
        self._update_summary()

    def has_pending(self):
        return False                     # копий, которые пропадут при выходе, здесь не бывает

    # ---------- список

    def short_dir(self, path):
        rel = os.path.relpath(os.path.dirname(path), self.scan_root) if self.scan_root else os.path.dirname(path)
        return tr("(в самой папке)") if rel == "." else rel

    def _make_item(self, it):
        groups = self.groups()
        short, full = what_text(it, groups)
        partly = any(f.locked and f.group in groups for f in it.fields)   # часть выбранного убрать нельзя
        if partly:
            short += "  ·  " + tr("не всё")
            full += "\n" + tr("Часть полей убрать нельзя — какие и почему, видно справа.")
        row = QTreeWidgetItem(["", os.path.basename(it.path), short, self.short_dir(it.path)])
        row.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable)
        row.setData(1, FILE_ROLE, it)
        row.setSizeHint(0, QSize(0, PIC + 12))
        row.setIcon(1, self.row_pics.blank)
        row.setToolTip(1, it.path)
        row.setToolTip(2, full)
        if partly:
            row.setForeground(2, QColor(self.colors["warn"]))
        row.setToolTip(0, tr("Отметка — из файла уберётся выбранное"))
        row.setCheckState(0, Qt.Checked if it.path in self.marked else Qt.Unchecked)
        self.tree_items[it.path] = row
        return row

    def refresh(self, mark_new=False):
        groups = self.groups()
        self.shown = [i for i in self.items if i.to_remove(groups)]
        if mark_new:
            self.marked = {i.path for i in self.shown}
        self._updating = True
        keep = self.current.path if self.current else None
        self.tree.setUpdatesEnabled(False)
        self.tree.blockSignals(True)
        try:
            self.tree.clear()
            self.tree_items.clear()
            self.tree.addTopLevelItems([self._make_item(i) for i in self.shown])
        finally:
            self.tree.blockSignals(False)
            self.tree.setUpdatesEnabled(True)
            self._updating = False
        self.row_pics.reset()
        self.stack.setCurrentIndex(1 if self.shown else 0)
        if keep in self.tree_items:
            self.tree.setCurrentItem(self.tree_items[keep])
        elif self.shown:
            self.tree.setCurrentItem(self.tree.topLevelItem(0))
        else:
            self.show_item(None)
        self._update_counts()
        self._update_summary()
        if self.result is not None and not self.busy:
            self._show_total()

    def _show_total(self):
        """Заголовок и слова пустого списка — по прочитанному и по тому, что сейчас выбрано убрать."""
        n = len(self.items)
        self.elapsed.setText(tr("из {n} {files}", n=num(n), files=plural(n, "файла|файлов|файлов", "file|files"))
                             if n else "")
        if not self.groups():
            self.step_text.setText(tr("Отметь, что убрать."))
            self.empty.setText(tr("Отметь, что убрать."))
        elif self.shown:
            self.step_text.setText(tr("Есть что убрать: {n}", n=num(len(self.shown))))
        else:
            self.step_text.setText(tr("Убирать нечего"))
            self.empty.setText(tr("В этих файлах нет ничего из выбранного.") if n else
                               tr("Подходящих фото и видео тут нет."))

    def _update_counts(self):
        """У галочек — в скольких файлах есть что убрать из этой группы."""
        for key, c in self.checks.items():
            n = sum(1 for i in self.items if any(f.group == key and not f.locked for f in i.fields))
            c.setText(tr(metacore.GROUPS[key]) + (f" · {num(n)}" if self.items else ""))
        if self.current is not None:
            self.show_item(self.current)

    def _item_changed(self, row, col):
        if self._updating or col != 0:
            return
        it = row.data(1, FILE_ROLE)
        (self.marked.add if row.checkState(0) == Qt.Checked else self.marked.discard)(it.path)
        self._update_summary()

    def _mark_all(self, on):
        self.marked = {i.path for i in self.shown} if on else set()
        self._updating = True
        try:
            for path, row in self.tree_items.items():
                row.setCheckState(0, Qt.Checked if path in self.marked else Qt.Unchecked)
        finally:
            self._updating = False
        self._update_summary()

    def _marked_items(self):
        return [i for i in self.shown if i.path in self.marked]

    def _update_summary(self):
        items = self._marked_items()
        n = len(items)
        files = plural(n, "файла|файлов|файлов", "file|files")
        if self.output() == "copies":
            self.btn_go.setObjectName("accent")
            self.btn_go.setText(tr("Сохранить {n} {copies}", n=num(n), copies=plural(
                n, "очищенную копию|очищенные копии|очищенных копий", "cleaned copy|cleaned copies")) if n else
                tr("Сохранить очищенные копии"))
        else:
            self.btn_go.setObjectName("danger")
            self.btn_go.setText(tr("Убрать из {n} {files}", n=num(n), files=files) if n else
                                tr("Убрать из отмеченных файлов"))
        U.repolish(self.btn_go)
        self.btn_go.setEnabled(n > 0 and not self.busy)
        if n and not self.busy:
            U.why(self.btn_go, "")
        elif self.busy:
            U.why(self.btn_go, tr("Подожди: работа ещё идёт."))
        elif not self.items:
            U.why(self.btn_go, tr("Сначала нажми «Проверить файлы» — пока убирать нечего."))
        else:
            U.why(self.btn_go, tr("Отметь галочкой хотя бы один файл в списке."))
        for b in (self.btn_go, self.output_note, self.btn_mark_all, self.btn_unmark):
            b.setVisible(bool(self.shown))

    def _menu(self, pos):
        row = self.tree.itemAt(pos)
        it = row.data(1, FILE_ROLE) if row else None
        if it is None:
            return
        menu = QMenu(self)
        menu.addAction(tr("Открыть"), lambda: U.open_file(it.path))
        menu.addAction(tr("Показать в папке"), lambda: U.reveal(it.path))
        menu.exec(self.tree.viewport().mapToGlobal(pos))

    # ---------- «было → стало»

    def frame_time(self, it):
        if it.path not in self._times:
            at = 0.0
            try:
                at = float(compcore.probe(it.path).get("format", {}).get("duration") or 0) / 3
            except (compcore.Skip, ValueError, OSError):
                pass
            self._times[it.path] = at
        return self._times[it.path]

    def show_item(self, it):
        self.current = it
        self._show_name()
        if it is None:
            self.fields.clear()
            return
        self._show_picture()
        groups = self.groups()
        bold = QFont(self.fields.font())
        bold.setBold(True)
        strike = QFont(self.fields.font())
        strike.setStrikeOut(True)
        rows, heads = [], []
        for g in metacore.GROUPS:
            fs = [f for f in it.fields if f.group == g]
            if not fs:
                continue
            head = QTreeWidgetItem([tr(metacore.GROUPS[g]), "", ""])
            head.setFont(0, bold)
            head.setBackground(0, QColor(self.colors["group"]))
            rows.append(head)
            heads.append(head)
            for f in fs:
                name = f.name + (f"  ·  {f.where}" if f.where else "")
                row = QTreeWidgetItem([name, f.value, ""])
                row.setToolTip(0, name)
                row.setToolTip(1, f.value)
                if f.locked:
                    row.setText(2, tr("не убрать"))
                    row.setForeground(2, QColor(self.colors["warn"]))
                    row.setToolTip(2, f.locked)
                elif g in groups:
                    row.setText(2, tr("уберётся"))
                    row.setForeground(2, QColor(self.colors["danger"]))
                    row.setFont(1, strike)
                    row.setForeground(1, QColor(self.colors["muted"]))
                else:
                    row.setText(2, tr("останется"))
                    row.setForeground(2, QColor(self.colors["muted"]))
                rows.append(row)
        self.fields.setUpdatesEnabled(False)
        self.fields.clear()
        self.fields.addTopLevelItems(rows)
        for r in heads:                                  # растянуть строку можно, только когда она уже в дереве
            r.setFirstColumnSpanned(True)
        self.fields.scrollToTop()                        # новый файл — с первой группы, а не с места прошлого
        self.fields.setUpdatesEnabled(True)

    def _show_picture(self):
        it = self.current
        if it is None:
            return
        at = self.frame_time(it) if it.is_video else None
        self.pic.set_image(self.previews.get(it.path, at), tr("Загружаю…"))

    def _preview_ready(self, key, img):
        if self.current is not None and key.split("|", 1)[0] == self.current.path:
            self._show_picture()

    # ---------- не прочитанные, ошибки

    def show_skipped(self):
        res = self.result
        by = {}
        for i in (res.items if res else []):
            if i.skip:
                by.setdefault(i.skip, []).append(i)
        lines = []
        for why, items in sorted(by.items(), key=lambda t: -len(t[1])):
            names = ", ".join(os.path.basename(i.path) for i in items[:3]) + (" …" if len(items) > 3 else "")
            lines.append(f"• {tr(why)} — {num(len(items))}: {names}")
        U.info(self, tr("Эти файлы не удалось прочитать — они остаются как есть:\n\n") + "\n".join(lines[:20]))

    def show_errors(self):
        errs = self.result.errors if self.result else []
        lines = [f"{p}\n    {e}" for p, e in errs[:40]]
        more = tr("\n…и ещё {n}", n=len(errs) - 40) if len(errs) > 40 else ""
        U.info(self, tr("Эти файлы или папки не удалось прочитать:\n\n") + "\n".join(lines) + more)

    # ---------- очистка

    def run_marked(self):
        items = self._marked_items()
        groups = self.groups()
        if not items or not groups:
            U.info(self, tr("Ничего не отмечено."))
            return
        what = ", ".join(tr(SHORT[g]) for g in metacore.GROUPS if g in groups)
        copies = self.output() == "copies"
        if copies:
            folder = self.copies.text().strip().strip('"')
            if not folder:
                U.warn(self, tr("Укажи папку для очищенных копий."))
                return
            folder = os.path.abspath(folder)
            if any(os.path.normcase(os.path.dirname(os.path.abspath(i.path))) == os.path.normcase(folder)
                   for i in items):
                U.warn(self, tr("Копии нельзя класть в ту же папку, где лежат оригиналы — выбери другую."))
                return
        else:
            folder = ""
            no_bin = sorted({d for d in (dupcore.drive_of(i.path) for i in items) if not dupcore.has_recycle_bin(d)})
            text = tr("Убрать ({what}) из {n} {files}?\n\nКартинка и видео не пересжимаются. Оригиналы уйдут в "
                      "Корзину — вернуть можно оттуда. Имена и даты файлов останутся прежними.", what=what,
                      n=num(len(items)), files=plural(len(items), "файла|файлов|файлов", "file|files"))
            if no_bin:
                text += tr("\n\n⚠ На дисках {drives} Корзины нет (флешка, карта памяти или сетевой диск): "
                           "оригиналы оттуда удалятся НАВСЕГДА, вернуть их будет нельзя.", drives=", ".join(no_bin))
            if not U.ask_yes_no(self, text, yes=tr("Убрать, оригиналы навсегда") if no_bin else tr("Убрать"), danger=bool(no_bin)):
                return
        self._begin(tr("Убираю метаданные…"))
        load = self.cfg.get("load", "gentle")
        hwnd = int(self.window().winId())
        log.info("Метаданные: убрать %s из %d · %s", ",".join(sorted(groups)), len(items),
                 f"копии в {folder}" if copies else "замена")
        self.phase = "clean"
        if not copies:
            self.row_pics.release()              # открытый файл Windows заменить не даст
        self.worker = threading.Thread(target=self._clean_worker, daemon=True,
                                       args=(items, groups, copies, folder, self.cancel, load, hwnd))
        self.worker.start()

    def finish_before_exit(self):
        """Выход: остановить работу; если файлы уже заменяются — дождаться конца, а не оборвать посередине."""
        if self.cancel:
            self.cancel.set()
        th = getattr(self, "worker", None)
        if th is not None and th.is_alive() and getattr(self, "phase", "") in ("replace", "copies"):
            th.join()

    def _clean_worker(self, items, groups, copies, folder, cancel, load, hwnd):
        out = {"done": [], "problems": [], "skipped": [], "cancelled": False, "copies": copies, "folder": folder}
        try:
            try:
                metacore.clean(items, groups, lambda d, t, name: self._push("clean", d, t, name), cancel, load,
                               need_writable=not copies)
            except dupcore.Cancelled:
                out["cancelled"] = True
                metacore.clean_work()
                self.bridge.cleaned.emit(out)
                return
            ready = [i for i in items if i.out]
            out["skipped"] = [i for i in items if not i.out]
            # Сначала отметка «меняю файлы», потом проверка «остановили?» — окно при выходе смотрит в обратном
            # порядке: так замена либо не начнётся, либо окно дождётся её конца (finish_before_exit).
            self.phase = "copies" if copies else "replace"
            if cancel.is_set():
                out["cancelled"] = True
                metacore.clean_work()
                self.bridge.cleaned.emit(out)
                return
            if copies:
                done, problems = metacore.save_copies(ready, folder, self.scan_root, "time" not in groups,
                                                      lambda n: self._push("copies", n, len(ready)))
            else:
                done, problems = compcore.replace(ready, hwnd=hwnd, progress=lambda n: self._push("replace", n,
                                                                                                    len(ready)))
            out["done"], out["problems"] = done, problems
            metacore.clean_work()
            self.bridge.cleaned.emit(out)
        except Exception as e:
            log.exception("Метаданные: очистка упала")
            self.bridge.failed.emit(str(e))

    def _clean_done(self, out):
        took = self._end()
        done, problems, skipped = out["done"], out["problems"], out["skipped"]
        if out["cancelled"]:
            self.row_pics.reset()
            self.step_text.setText(tr("Остановлено — ни один файл не изменён."))
            self._set_status(tr("Прошло {t}.", t=took))
            return
        self.outcome = "warn" if problems else "ok"
        log.info("Метаданные: готово %d, не тронуто %d, проблем %d за %s", len(done), len(skipped), len(problems), took)
        for i in skipped:
            log.info("   не тронут: %s — %s", i.path, i.skip)
        for path, why in problems:
            log.warning("   не сделан: %s — %s", path, why)
        if done and self.drop_files is None:
            start_page.remember(self, self.scan_root, len(done), done=True)
        if out["copies"]:
            msg = tr("Сохранено очищенных копий: {n}. Папка: {folder}", n=num(len(done)), folder=out["folder"])
            head, note = tr("Сохранено копий: {n}", n=num(len(done))), ""
        else:
            gone = {i.path for i in done}
            for i in done:                               # файл уже другой — перечитать, что в нём осталось
                fresh = metacore.read(i.path)
                i.fields, i.size, i.mtime = fresh.fields, fresh.size, fresh.mtime
            self.marked -= gone
            head = tr("Готово: убрано из {n} {files}", n=num(len(done)),
                      files=plural(len(done), "файла|файлов|файлов", "file|files"))
            note = tr("оригиналы — в Корзине") if done else ""
            # Проводник видит замену как «удалён и появился новый»: на рабочем столе значок прыгает в другое место,
            # и кажется, что файл пропал. Поэтому прямо говорим, где он, и даём его показать.
            msg = tr("Готово: метаданные убраны из {n} {files}.\n\nФайлы остались на своих местах с теми же именами "
                     "и датами. Старые версии — в Корзине: оттуда их можно вернуть.", n=num(len(done)),
                     files=plural(len(done), "файла|файлов|файлов", "file|files"))
        self._set_status(tr("Прошло {t}.", t=took))
        self.current = None
        self.refresh()
        self.step_text.setText(head)             # после списка: он пишет в заголовок своё «есть что убрать»
        self.elapsed.setText(note)
        if not self.shown:
            self.empty.setText(tr("Готово: в проверенных файлах больше нечего убирать."))
        if skipped:
            by = {}
            for i in skipped:
                by.setdefault(i.skip, []).append(i)
            lines = [f"• {tr(why)} — {num(len(v))}: " + ", ".join(os.path.basename(i.path) for i in v[:3]) +
                     (" …" if len(v) > 3 else "") for why, v in sorted(by.items(), key=lambda t: -len(t[1]))]
            msg += tr("\n\nОставлены как есть ({n}):\n", n=num(len(skipped))) + "\n".join(lines[:10])
        if problems:
            msg += tr("\n\nНе получилось ({n}):\n", n=num(len(problems))) + _problems_text(problems)
        if out["copies"] and done:
            if U.ask_yes_no(self, msg, yes=tr("Открыть папку"), no=tr("Закрыть")):
                U.open_file(out["folder"])
        elif done:
            if U.ask_yes_no(self, msg, yes=tr("Показать в папке"), no=tr("Закрыть")):
                U.reveal(done[0].path)                   # Проводник откроется с выделенным файлом
        else:
            U.info(self, msg)
