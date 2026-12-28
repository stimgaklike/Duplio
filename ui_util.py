"""Общие мелочи окна: диалоги по-русски, карточки, вспомогательные функции. Тесты подменяют диалоги."""

import os
import subprocess
import time

from PySide6.QtCore import QEvent, QObject, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QAbstractButton, QButtonGroup, QCheckBox, QComboBox, QFrame, QLabel, QMenu, QMessageBox, QRadioButton,
                               QTabBar, QToolTip,
                               QVBoxLayout, QWidget)

CLICKABLE = (QAbstractButton, QComboBox, QTabBar)

APP_TITLE = "Duplio"

from i18n import tr  # noqa: E402


def ask_yes_no(parent, text, yes=None, no=None, danger=False):
    """danger — действие опасное: кнопка «да» красная, а Enter нажимает «Отмена»."""
    box = QMessageBox(QMessageBox.Warning if danger else QMessageBox.Question, APP_TITLE, text, parent=parent)
    b_yes = box.addButton(yes or tr("Да"), QMessageBox.AcceptRole)
    b_no = box.addButton(no or tr("Отмена"), QMessageBox.RejectRole)
    if danger:
        b_yes.setObjectName("danger")
        repolish(b_yes)                                  # окно уже одело кнопку в обычный стиль
    box.setDefaultButton(b_no if danger else b_yes)
    box.exec()
    return box.clickedButton() is b_yes


def ask_close(parent, busy=False):
    """Крестик: свернуть в трей или закрыть? Возвращает (выбор: "tray" / "quit" / None — отмена, «больше не спрашивать»)."""
    from PySide6.QtWidgets import QCheckBox, QDialog, QHBoxLayout, QPushButton
    dlg = QDialog(parent)
    dlg.setWindowTitle(APP_TITLE)
    lay = QVBoxLayout(dlg)
    lay.setContentsMargins(22, 18, 22, 18)
    lay.setSpacing(12)
    lay.addWidget(label(tr("Свернуть Duplio в трей или закрыть?"), "h2"))
    text = tr("В трее программа продолжает работать: значок у часов, поиск и сжатие не прерываются.")
    if busy:                 # True — идёт поиск; строка — своё предупреждение (например, про сжатие)
        text += "\n" + (busy if isinstance(busy, str)
                        else tr("Сейчас идёт поиск — если закрыть программу, он остановится."))
    lay.addWidget(label(text, "muted", wrap=True))
    remember = QCheckBox(tr("Больше не спрашивать (можно поменять в «Настройках»)"))
    lay.addWidget(remember)
    row = QHBoxLayout()
    row.addStretch()
    choice = {"v": None}
    for key, title, name in ((None, tr("Отмена"), None), ("quit", tr("Закрыть программу"), None),
                             ("tray", tr("Свернуть в трей"), "accent")):
        b = QPushButton(title)
        if name:
            b.setObjectName(name)
            b.setDefault(True)
        b.clicked.connect(lambda _=False, k=key: (choice.__setitem__("v", k), dlg.accept()))
        row.addWidget(b)
    lay.addLayout(row)
    dlg.exec()
    return choice["v"], remember.isChecked() and choice["v"] is not None


def agree_dialog(parent, title, text, check, yes):
    """Окно с условием: кнопка yes доступна, только когда стоит галочка. Возвращает (окно, галочка, кнопка)."""
    from PySide6.QtWidgets import QCheckBox, QDialog, QHBoxLayout, QPushButton
    dlg = QDialog(parent)
    dlg.setWindowTitle(APP_TITLE)
    lay = QVBoxLayout(dlg)
    lay.setContentsMargins(22, 18, 22, 18)
    lay.setSpacing(12)
    lay.addWidget(label(title, "h2"))
    body = label(text, wrap=True)
    body.setFixedWidth(460)
    body.setMinimumHeight(body.heightForWidth(460))
    lay.addWidget(body)
    box = QCheckBox(check)
    lay.addWidget(box)
    row = QHBoxLayout()
    row.addStretch()
    b_no = QPushButton(tr("Отмена"))
    b_no.clicked.connect(dlg.reject)
    b_yes = QPushButton(yes, objectName="accent")
    b_yes.setDefault(True)
    b_yes.clicked.connect(dlg.accept)
    row.addWidget(b_no)
    row.addWidget(b_yes)
    lay.addLayout(row)

    def sync(on):
        b_yes.setEnabled(on)
        why(b_yes, "" if on else tr("Сначала поставь галочку."))
    box.toggled.connect(sync)
    sync(False)
    return dlg, box, b_yes


def ask_agree(parent, title, text, check, yes):
    return bool(agree_dialog(parent, title, text, check, yes)[0].exec())


def info(parent, text):
    box = QMessageBox(QMessageBox.Information, APP_TITLE, text, parent=parent)
    box.addButton(tr("Понятно"), QMessageBox.AcceptRole)
    box.exec()


def warn(parent, text):
    box = QMessageBox(QMessageBox.Warning, APP_TITLE, text, parent=parent)
    box.addButton(tr("Понятно"), QMessageBox.AcceptRole)
    box.exec()


WHY = "why"          # свойство виджета: почему он сейчас недоступен


def why(widget, text):
    """Почему widget сейчас недоступен — покажется при наведении и при щелчке по нему ("" — не объяснять).

    Владелец жал на серые кнопки и выключенные списки, и ничего не происходило — непонятно, что не так.
    """
    widget.setProperty(WHY, text or "")


class HandCursor(QObject):
    """Фильтр событий приложения: у кнопок, вкладок, переключателей и списков — курсор-«пальчик»,
    у неактивных — обычная стрелка; у неактивного с причиной (why) — причина при наведении и при щелчке.
    Ставится один раз на всё приложение."""

    def eventFilter(self, obj, ev):
        kind = ev.type()
        if kind in (QEvent.Polish, QEvent.EnabledChange) and isinstance(obj, CLICKABLE):
            if obj.isEnabled():
                obj.setCursor(Qt.PointingHandCursor)
            else:
                obj.unsetCursor()
        elif (kind in (QEvent.MouseButtonPress, QEvent.ToolTip) and isinstance(obj, QWidget)
              and not obj.isEnabled() and obj.property(WHY)):
            pos = ev.globalPosition().toPoint() if kind == QEvent.MouseButtonPress else ev.globalPos()
            QToolTip.showText(pos, obj.property(WHY), obj)
            return True
        return False


def install_hand_cursor(app):
    if not getattr(app, "_hand_cursor", None):
        app._hand_cursor = HandCursor(app)
        app.installEventFilter(app._hand_cursor)


def card(parent=None, margins=(0, 16, 0, 0), spacing=12):
    """Часть вкладки: тонкая линия сверху и вертикальная раскладка под ней — без плашки и рамки."""
    frame = QFrame(parent, objectName="card")
    lay = QVBoxLayout(frame)
    lay.setContentsMargins(*margins)
    lay.setSpacing(spacing)
    return frame, lay


class PopupRow(QCheckBox):
    """Строка выпадающего списка: щелчок считается по всей ширине, а не только по галочке и словам."""

    def hitButton(self, pos):
        return self.rect().contains(pos)


class Popup(QFrame):
    """Выпадающая панель под кнопкой. Щелчок мимо, Esc или та же кнопка закрывают.

    Подложку рисуем сами: у отдельного окна с прозрачными углами Qt фон из стиля не рисует — сквозь список было
    видно страницу.
    """
    closed = Signal()

    def __init__(self, parent, colors):
        super().__init__(parent, Qt.Popup | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint, objectName="popup")
        self.colors, self.shut = colors, 0.0
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(6, 6, 6, 6)
        self.lay.setSpacing(2)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor(self.colors["border_hover"]), 1))
        p.setBrush(QColor(self.colors["surface2"]))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 10, 10)

    def hideEvent(self, e):
        super().hideEvent(e)
        self.shut = time.monotonic()
        self.closed.emit()

    def toggle_at(self, button):
        # Нажатие по кнопке уже закрыло список (он закрывается от любого щелчка мимо) — второй раз не открываем.
        if self.isVisible() or time.monotonic() - self.shut < .25:
            self.hide()
            return
        self.ensurePolished()
        self.setMinimumWidth(button.width())
        self.adjustSize()
        at = button.mapToGlobal(button.rect().bottomLeft())
        room = button.screen().availableGeometry()
        self.move(max(room.left(), min(at.x(), room.right() - self.width())), at.y() + 6)
        self.show()


class Menu(QMenu):
    """Меню, в котором опасные пункты красные (danger); что именно случится, потом ещё спросит окно."""

    def __init__(self, parent, colors):
        super().__init__(parent)
        self.colors, self.dangers = colors, []

    def danger(self, text, slot):
        act = self.addAction(text, slot)
        self.dangers.append(act)
        return act

    def paintEvent(self, e):
        super().paintEvent(e)
        p, c = QPainter(self), self.colors
        p.setRenderHint(QPainter.Antialiasing)
        for act in self.dangers:                         # стиль Qt красит все пункты одинаково — эти рисуем поверх сами
            r, on = self.actionGeometry(act), self.activeAction() is act
            p.fillRect(r, QColor(c["surface"]))
            if on:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(c["danger_bg"]))
                p.drawRoundedRect(QRectF(r), 4, 4)
            p.setPen(QColor(c["danger_text"] if on else c["danger"]))
            p.setFont(self.font())
            p.drawText(r.adjusted(18, 0, -18, 0), Qt.AlignVCenter | Qt.AlignLeft | Qt.TextHideMnemonic, act.text())


class PopupPick(QRadioButton):
    """Строка списка, где выбирают одно. Щелчок — по всей ширине."""

    def hitButton(self, pos):
        return self.rect().contains(pos)


def choice(parent, colors, options, on_pick, tip=""):
    """Кнопка-список с одним выбором: (кнопка, {ключ: строка}). Кнопка говорит, что выбрано; on_pick(ключ) — при выборе."""
    from glyphs import GlyphButton
    popup, group, rows = Popup(parent, colors), QButtonGroup(parent), {}
    button = GlyphButton(colors, "chevron", " ", right=True)
    button.setToolTip(tip)
    button.clicked.connect(lambda: popup.toggle_at(button))

    def picked(on, key):
        if on:
            button.setText(rows[key].text())
            button.updateGeometry()
            on_pick(key)
    for key, title in options:
        row = PopupPick(title)
        group.addButton(row)
        popup.lay.addWidget(row)
        rows[key] = row
        row.toggled.connect(lambda on, k=key: picked(on, k))
        row.clicked.connect(popup.hide)
    button.popup = popup
    return button, rows


def pick_files(parent, title, folder, exts=None):
    """Окно выбора файлов — сразу нескольких. exts — какие показывать; остальные видны по «Все файлы»."""
    from PySide6.QtWidgets import QFileDialog
    every = tr("Все файлы") + " (*)"
    kinds = every if not exts else tr("Подходящие файлы") + " (" + " ".join("*" + e for e in sorted(exts)) + ");;" + every
    return [os.path.normpath(p) for p in QFileDialog.getOpenFileNames(parent, title, folder, kinds)[0]]


def show_folder(button, path, tip):
    """Папка на кнопке — конец пути: «Загрузки › Duplio»; целиком — в подсказке."""
    drive, rest = os.path.splitdrive(path)
    text = " › ".join([x for x in rest.split(os.sep) if x][-2:]) or drive + os.sep
    button.setText(button.fontMetrics().elidedText(text, Qt.ElideMiddle, 260))
    button.updateGeometry()
    button.setToolTip(tip + ":\n" + path)


def picked_text(paths):
    """Что выбрано: один файл — по имени, несколько — числом."""
    if len(paths) == 1:
        return tr("Выбрано: {what}", what=os.path.basename(paths[0]) or paths[0])
    dirs = sum(os.path.isdir(p) for p in paths)
    files, parts = len(paths) - dirs, []
    if files:
        parts.append(f"{num(files)} {plural(files, 'файл|файла|файлов', 'file|files')}")
    if dirs:
        parts.append(f"{num(dirs)} {plural(dirs, 'папка|папки|папок', 'folder|folders')}")
    return tr("Выбрано: {what}", what=", ".join(parts))


def label(text="", name=None, wrap=False):
    lbl = QLabel(text)
    if name:
        lbl.setObjectName(name)
    lbl.setWordWrap(wrap)
    return lbl


def open_file(path):
    if os.path.exists(path):
        os.startfile(path)


def reveal(path):
    subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])


from i18n import num, plural  # noqa: E402,F401  (для старых вызовов U.num / U.plural)


def repolish(widget):
    """Перечитать стиль после смены свойства (например, current/marked у карточки)."""
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.update()
