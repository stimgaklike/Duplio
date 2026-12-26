"""Общие мелочи окна: диалоги по-русски, карточки, вспомогательные функции. Тесты подменяют диалоги."""

import os
import subprocess

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import (QAbstractButton, QComboBox, QFrame, QLabel, QMessageBox, QTabBar, QToolTip,
                               QVBoxLayout, QWidget)

CLICKABLE = (QAbstractButton, QComboBox, QTabBar)

APP_TITLE = "Duplio"

from i18n import tr  # noqa: E402


def ask_yes_no(parent, text, yes=None, no=None):
    box = QMessageBox(QMessageBox.Question, APP_TITLE, text, parent=parent)
    b_yes = box.addButton(yes or tr("Да"), QMessageBox.AcceptRole)
    box.addButton(no or tr("Отмена"), QMessageBox.RejectRole)
    box.setDefaultButton(b_yes)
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


def card(parent=None, margins=(18, 16, 18, 16), spacing=12):
    """Белая (или тёмная) карточка со скруглёнными углами и вертикальной раскладкой внутри."""
    frame = QFrame(parent, objectName="card")
    lay = QVBoxLayout(frame)
    lay.setContentsMargins(*margins)
    lay.setSpacing(spacing)
    return frame, lay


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
