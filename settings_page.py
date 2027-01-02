"""Вкладка «Настройки»: карточки «Вид», «Сила работы», «Окно и запуск», «Обновления», «Если что-то сломалось».

Карточки стоят в два столбца, в узком окне — в один (resizeEvent).
"""

import os

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QAbstractButton, QBoxLayout, QButtonGroup, QCheckBox, QFrame, QHBoxLayout, QPushButton,
                               QScrollArea, QSizePolicy, QVBoxLayout, QWidget)

import compcore
import i18n
import logs
import reportcore
import settings
import startup
import theme
import ui_util as U
from glyphs import pixmap
from i18n import tr
from version import VERSION

LOAD_OPTIONS = [
    ("gentle", "Бережно", "Уступает другим программам: можно работать и играть. Пока компьютер занят, идёт медленнее."),
    ("normal", "Обычно", "Читает файлы по одному. Лучший выбор для обычных жёстких дисков и флешек."),
    ("fast", "Быстро", "Читает четыре файла сразу. Хорошо для SSD, а обычный диск может стать даже медленнее."),
]

THEME_OPTIONS = [("system", "Как в Windows"), ("light", "Светлая"), ("dark", "Тёмная")]
TWO = 860                        # уже — карточки в один столбец
WIDE = 1240                      # шире карточки не тянем


def short(path):
    """Путь через %APPDATA% и %LOCALAPPDATA%: короче, открывается в Проводнике так же, и имени человека в нём нет."""
    for name in ("LOCALAPPDATA", "APPDATA"):
        root = os.environ.get(name, "")
        if root and os.path.normcase(path).startswith(os.path.normcase(root) + os.sep):
            return f"%{name}%" + path[len(root):]
    return path


class Badge(QWidget):
    """Значок карточки на цветной подложке."""

    def __init__(self, colors, glyph):
        super().__init__()
        self.colors, self.glyph = colors, glyph
        self.setFixedSize(38, 38)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(self.colors["selection"]))
        p.drawRoundedRect(QRectF(self.rect()), 10, 10)
        p.drawPixmap(8, 8, pixmap(self.glyph, self.colors["ink"], 22, self.devicePixelRatioF(), 1.9))


class Switch(QCheckBox):
    """Выключатель. Подпись стоит слева отдельно — здесь она только для программ чтения с экрана."""

    def __init__(self, colors, name):
        super().__init__()
        self.colors = colors
        self.setAccessibleName(name)
        self.setFixedSize(48, 28)

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def paintEvent(self, _e):
        p, c, on = QPainter(self), self.colors, self.isChecked()
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        back = (c["accent_hover"] if on else c["muted"]) if self.underMouse() else (c["accent"] if on else c["border_hover"])
        p.setPen(QPen(QColor(c["ink"]), 1.6) if self.hasFocus() else Qt.NoPen)
        p.setBrush(QColor(back))
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#ffffff"))
        d = r.height() - 6
        p.drawEllipse(QRectF(r.right() - 3 - d if on else r.left() + 3, r.top() + 3, d, d))

    def enterEvent(self, e):
        super().enterEvent(e)
        self.update()

    def leaveEvent(self, e):
        super().leaveEvent(e)
        self.update()


class ThemePick(QAbstractButton):
    """Тема — маленьким окошком в её же цветах и подписью под ним."""

    def __init__(self, colors, key, name):
        super().__init__(checkable=True)
        self.colors, self.key = colors, key
        self.setText(name)
        self.setAccessibleName(name)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def sizeHint(self):
        return QSize(140, 116)

    minimumSizeHint = sizeHint

    def _window(self, p, r, c):
        p.fillRect(r, QColor(c["bg"]))
        x, w = r.left() + 12, r.width() - 24
        p.setPen(Qt.NoPen)
        for y, part, h, color in ((12, .62, 8, "text"), (28, .85, 8, "border"), (44, .34, 16, "accent")):
            p.setBrush(QColor(c[color]))
            p.drawRoundedRect(QRectF(x, r.top() + y, w * part, h), 4, 4)

    def paintEvent(self, _e):
        p, c, on = QPainter(self), self.colors, self.isChecked()
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(2, 2, self.width() - 4, 76)
        shape = QPainterPath()
        shape.addRoundedRect(r, 10, 10)
        p.save()
        p.setClipPath(shape)
        if self.key == "system":
            half = r.width() / 2
            self._window(p, QRectF(r.left(), r.top(), half, r.height()), theme.PALETTES["light"])
            self._window(p, QRectF(r.left() + half, r.top(), half, r.height()), theme.PALETTES["dark"])
        else:
            self._window(p, r, theme.PALETTES[self.key])
        p.restore()
        p.setPen(QPen(QColor(c["ink"] if on else c["border_hover"]), 3 if on else 2 if self.underMouse() or self.hasFocus() else 1))
        p.setBrush(Qt.NoBrush)
        p.drawPath(shape)
        font = QFont(self.font())
        font.setBold(on)
        p.setFont(font)
        p.setPen(QColor(c["text"]))
        p.drawText(self.rect().adjusted(0, 84, 0, 0), Qt.AlignHCenter | Qt.AlignVCenter, self.text())

    def enterEvent(self, e):
        super().enterEvent(e)
        self.update()

    def leaveEvent(self, e):
        super().leaveEvent(e)
        self.update()


class SettingsPage(QScrollArea):
    load_changed = Signal()
    theme_changed = Signal()
    close_changed = Signal()
    restart_requested = Signal()
    open_logs_requested = Signal()
    report_requested = Signal()
    check_updates_requested = Signal()

    def __init__(self, cfg, colors):
        super().__init__(objectName="page", widgetResizable=True)
        self.cfg, self.colors, self.filling = cfg, colors, True
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget(objectName="pageBody")
        body.setProperty("roomy", True)                  # шрифт крупнее
        self.setWidget(body)
        outer = QHBoxLayout(body)
        outer.setContentsMargins(28, 22, 28, 24)
        inside = QWidget()
        inside.setMaximumWidth(WIDE)
        outer.addStretch(1)
        outer.addWidget(inside, 1000)                    # всю ширину — карточкам, пока не упрутся в WIDE
        outer.addStretch(1)
        root = QVBoxLayout(inside)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(18)
        root.addWidget(U.label(tr("Настройки"), "title"))
        self.cols = QBoxLayout(QBoxLayout.LeftToRight)
        self.cols.setSpacing(16)
        root.addLayout(self.cols)
        root.addStretch(1)
        left, right = QVBoxLayout(), QVBoxLayout()
        for col in (left, right):
            col.setSpacing(16)
            self.cols.addLayout(col, 1)
        self._build_look(left)
        self._build_load(left)
        self._build_window(right)
        self._build_updates(right)
        self._build_help(right)
        left.addStretch()
        right.addStretch()
        self._lang_at_start = cfg.get("lang", "auto")
        self.filling = False

    # ---------- карточки

    def _card(self, col, glyph, title):
        frame = QFrame(objectName="panel")
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(20, 18, 20, 20)
        lay.setSpacing(14)
        head = QHBoxLayout()
        head.setSpacing(12)
        head.addWidget(Badge(self.colors, glyph))
        head.addWidget(U.label(title, "h2"), 1)
        lay.addLayout(head)
        col.addWidget(frame)
        return lay

    @staticmethod
    def _row(lay, title, note, control):
        """Строка карточки: слева — что это и пояснение, справа — выбор. Возвращает (строка, пояснение)."""
        box = QWidget()
        row = QHBoxLayout(box)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(16)
        words = QVBoxLayout()
        words.setSpacing(1)
        words.addWidget(U.label(title, "strong", wrap=True))
        small = U.label(note, "muted", wrap=True)
        small.setVisible(bool(note))
        words.addWidget(small)
        row.addLayout(words, 1)
        row.addWidget(control, 0, Qt.AlignVCenter)
        lay.addWidget(box)
        return box, small

    def _build_look(self, col):
        lay = self._card(col, "sun", tr("Вид"))
        row = QHBoxLayout()
        row.setSpacing(12)
        group = QButtonGroup(self)
        self.theme_btns = {}
        for key, name in THEME_OPTIONS:
            b = ThemePick(self.colors, key, tr(name))
            group.addButton(b)
            b.setChecked(self.cfg.get("theme") == key)
            b.toggled.connect(lambda on, k=key: on and self._set("theme", k, self.theme_changed))
            row.addWidget(b)
            self.theme_btns[key] = b
        lay.addLayout(row)
        self.lang_btn, self.lang_radios = U.choice(self, self.colors, [(k, tr(t)) for k, t in i18n.LANGS.items()],
                                                   self._lang_picked, tr("Язык"))
        self.lang_hint = U.label(tr("Язык сменится после перезапуска программы."), "warn", wrap=True)
        self.lang_restart = QPushButton(tr("Перезапустить сейчас"))
        self.lang_restart.clicked.connect(self.restart_requested.emit)
        self._row(lay, tr("Язык"), "", self.lang_btn)
        lay.addWidget(self.lang_hint)
        lay.addWidget(self.lang_restart, 0, Qt.AlignLeft)
        self._show_lang_note(False)
        lang = self.cfg.get("lang", "auto")
        self.lang_radios[lang if lang in self.lang_radios else "auto"].setChecked(True)

    def _build_load(self, col):
        lay = self._card(col, "speed", tr("Сила работы"))
        seg = QFrame(objectName="segments")
        row = QHBoxLayout(seg)
        row.setContentsMargins(4, 4, 4, 4)
        row.setSpacing(4)
        group = QButtonGroup(self)
        self.load_btns, self.load_text = {}, U.label("", "muted", wrap=True)
        for key, name, _text in LOAD_OPTIONS:
            b = QPushButton(tr(name), checkable=True)
            b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            group.addButton(b)
            b.toggled.connect(lambda on, k=key: on and self._load_picked(k))
            row.addWidget(b, 1)
            self.load_btns[key] = b
        lay.addWidget(seg)
        lay.addWidget(self.load_text)
        load = self.cfg.get("load", "gentle")
        self.load_btns[load if load in self.load_btns else "gentle"].setChecked(True)

    def _load_picked(self, key):
        self.load_text.setText(tr(next(text for k, _name, text in LOAD_OPTIONS if k == key)))
        self._set("load", key, self.load_changed)

    def _build_window(self, col):
        lay = self._card(col, "window", tr("Окно и запуск"))
        self.close_btn, self.close_radios = U.choice(
            self, self.colors, [("ask", tr("Спрашивать")), ("tray", tr("Сворачивать в трей")), ("quit", tr("Закрывать программу"))],
            lambda k: self._set("close_action", k, self.close_changed), tr("Когда закрываешь окно"))
        self._row(lay, tr("Когда закрываешь окно"), tr("В трее поиск и приём с телефона продолжаются"), self.close_btn)
        self.show_close_action()
        self.autostart = Switch(self.colors, tr("Запускать вместе с Windows"))
        self.autostart.setChecked(startup.enabled())
        self.autostart.toggled.connect(self._autostart)
        row, _note = self._row(lay, tr("Запускать вместе с Windows"), tr("Значком у часов"), self.autostart)
        row.setVisible(startup.available())              # из исходников запускать нечего

    def _build_updates(self, col):
        lay = self._card(col, "refresh", tr("Обновления"))
        self.btn_check = QPushButton(tr("Проверить"))
        self.btn_check.clicked.connect(self.check_updates_requested.emit)
        _row, self.update_status = self._row(lay, tr("Версия {v}", v=VERSION), "", self.btn_check)
        self.auto_check = Switch(self.colors, tr("Проверять при запуске"))
        self.auto_check.setChecked(bool(self.cfg.get("check_updates", True)))
        self.auto_check.toggled.connect(lambda on: self._set("check_updates", on, None))
        self._row(lay, tr("Проверять при запуске"), tr("На GitHub. О тебе и твоих файлах ничего не отправляется"), self.auto_check)

    def _build_help(self, col):
        lay = self._card(col, "shield", tr("Если что-то сломалось"))
        self.btn_report = QPushButton(tr("Сообщить о проблеме"))
        self.btn_report.clicked.connect(self.report_requested.emit)
        row, _note = self._row(lay, tr("Что-то не работает?"), tr("Мы получим только то, что ты отправишь сам"), self.btn_report)
        row.setVisible(reportcore.on())                  # отправлять некуда — и кнопки нет
        open_logs = U.icon_button(self.colors, "folder", tr("Открыть папку"), self.open_logs_requested.emit)
        self._row(lay, tr("Журнал"), tr("Что программа делала и какие были ошибки. Сам никуда не уходит, до 3\u00a0МБ"), open_logs)
        self.btn_stored = QPushButton(tr("Что программа хранит на компьютере"), objectName="link")
        self.btn_stored.clicked.connect(lambda: U.info(self, self.stored_text(), title=tr("Что хранится на компьютере")))
        lay.addWidget(self.btn_stored, 0, Qt.AlignLeft)

    @staticmethod
    def stored_text():
        return tr("Настройки: {cfg}\n\nЖурнал: {logs}\n\nВременные копии: {work}. При выходе они стираются."
                  "\n\nУдалённое и заменённое — в Корзине, пока ты её не очистишь.",
                  cfg=short(settings.PATH), logs=short(logs.DIR), work=short(os.path.dirname(compcore.WORK)))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        want = QBoxLayout.LeftToRight if self.viewport().width() >= TWO else QBoxLayout.TopToBottom
        if self.cols.direction() != want:
            self.cols.setDirection(want)

    # ---------- выбор

    def _show_lang_note(self, on):
        self.lang_hint.setVisible(on)
        self.lang_restart.setVisible(on)

    def _lang_picked(self, key):
        if self.filling:
            return
        self._set("lang", key, None)
        self._show_lang_note(key != self._lang_at_start)

    def _autostart(self, on):
        try:
            startup.set_enabled(on)
        except OSError as e:
            U.warn(self, tr("Не получилось: {err}", err=e.strerror or e))
            self.autostart.blockSignals(True)
            self.autostart.setChecked(startup.enabled())
            self.autostart.blockSignals(False)

    def show_close_action(self):
        """Обновить переключатель после «Больше не спрашивать» в окне закрытия."""
        was, self.filling = self.filling, True
        action = self.cfg.get("close_action", "ask")
        self.close_radios[action if action in self.close_radios else "ask"].setChecked(True)
        self.filling = was

    def set_update_status(self, text):
        self.update_status.setText(text)
        self.update_status.setVisible(bool(text))

    def _set(self, key, value, signal):
        if self.filling:
            return
        self.cfg[key] = value
        settings.save(self.cfg)
        if signal is not None:
            signal.emit()
