"""Общие мелочи окна: диалоги по-русски, карточки, вспомогательные функции. Тесты подменяют диалоги."""

import html
import os
import re
import subprocess
import time

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QAbstractButton, QButtonGroup, QCheckBox, QComboBox, QDialog, QFrame, QHBoxLayout, QLabel, QMenu, QProgressBar,
                               QPushButton, QRadioButton, QScrollArea, QTabBar, QToolTip, QVBoxLayout, QWidget)

CLICKABLE = (QAbstractButton, QComboBox, QTabBar)

APP_TITLE = "Duplio"

from dupcore import windows_exe  # noqa: E402
from i18n import tr  # noqa: E402


def colors_of(widget):
    """Цвета темы — у ближайшего родителя, который их знает."""
    while widget is not None:
        if isinstance(getattr(widget, "colors", None), dict):
            return widget.colors
        widget = widget.parentWidget()
    import theme
    return theme.PALETTES[theme.system_theme()]


def split_text(text):
    """Текст окна → (заголовок, [абзацы]): заголовок — первая фраза, остальное — под ним."""
    head, *rest = text.strip().split("\n\n")
    first, _nl, more = head.partition("\n")
    cut = re.match(r"(.+?[.?!])\s+(?=[^\s])", first)
    if cut:
        first, more = cut[1], first[cut.end():] + ("\n" + more if more else "")
    return first.strip().removesuffix(".").removesuffix(":"), [x for x in [more, *rest] if x.strip()]


class Sign(QWidget):
    """Знак окна в круге: ask — вопрос, info, warn, danger или имя значка."""

    LOOK = {"ask": ("selection", "ink"), "info": ("selection", "ink"), "warn": ("tab_warn", "text"), "danger": ("danger_bg", "danger_text")}

    def __init__(self, colors, kind):
        super().__init__()
        self.colors, self.kind = colors, kind
        self.setFixedSize(44, 44)

    def paintEvent(self, _e):
        from glyphs import pixmap
        back, ink = self.LOOK.get(self.kind, ("selection", "ink"))
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(self.colors[back]))
        p.drawEllipse(self.rect())
        p.drawPixmap(10, 10, pixmap("warn" if self.kind == "danger" else self.kind, self.colors[ink], 24, self.devicePixelRatioF(), 2))


class Shade(QWidget):
    """Окно под вопросом темнеет: видно, что оно ждёт ответа."""

    def paintEvent(self, _e):
        QPainter(self).fillRect(self.rect(), QColor(0, 0, 0, 120))


class Modal(QDialog):
    """Своё окно вопроса или сообщения: скруглённое, посередине программы. Без рамки Windows — её заголовок повторял имя программы."""

    WIDTH, BODY = 420, 320                # ширина текста; выше этого текст листается

    def __init__(self, parent, kind, title, parts=()):
        super().__init__(parent, Qt.Dialog | Qt.FramelessWindowHint)
        self.colors, self.shade, self.answer = colors_of(parent), None, None
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowTitle(APP_TITLE)
        self.setProperty("roomy", True)
        self.setObjectName("modal")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(26, 24, 26, 22)
        lay.setSpacing(16)
        top = QHBoxLayout()
        top.setSpacing(16)
        top.addWidget(Sign(self.colors, kind), 0, Qt.AlignTop)
        self.col = QVBoxLayout()                         # заголовок, текст и что добавит окно
        self.col.setSpacing(12)
        top.addLayout(self.col, 1)
        lay.addLayout(top, 1)
        self.title = self._text(title, "modalTitle")
        self.title.setMinimumHeight(max(44, self.title.minimumHeight()))
        self.title.setAlignment(Qt.AlignVCenter | Qt.AlignLeft)
        self.col.addWidget(self.title)
        self._body(parts)
        self.buttons = QHBoxLayout()
        self.buttons.setSpacing(10)
        self.buttons.addStretch()
        lay.addLayout(self.buttons)

    def _text(self, text, name=None, width=None):
        width = width or self.WIDTH
        w = label(text, name, wrap=True)
        w.setTextFormat(Qt.PlainText)
        w.setParent(self)
        w.ensurePolished()                               # высота считается уже своим шрифтом
        fm = w.fontMetrics()
        if any(fm.horizontalAdvance(x) > width for x in text.split()):      # длинный путь: переносить можно после «\\», «_» и «-»
            w.setText(re.sub(r"(\S{%d})(?=\S)" % max(8, width // fm.averageCharWidth() // 2), "\\1\u200b", re.sub(r"([\\\\/_-])(?=\S)", "\\1\u200b", text)))
        w.setFixedWidth(width)
        w.setMinimumHeight(w.heightForWidth(width))
        return w

    def _body(self, parts):
        if not parts:
            return
        inside = QWidget()
        col = QVBoxLayout(inside)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(10)
        high = -10
        for part in parts:
            if part.startswith("⚠"):                     # главное — отдельной плашкой
                w = QFrame(objectName="modalWarn")
                row = QHBoxLayout(w)
                row.setContentsMargins(14, 10, 14, 10)
                text = self._text(part.lstrip("⚠ "), None, self.WIDTH - 28)
                row.addWidget(text)
                high += text.minimumHeight() + 20
            else:
                w = self._text(part, "muted")
                w.setTextInteractionFlags(Qt.TextSelectableByMouse)
                high += w.minimumHeight()
            high += 10
            col.addWidget(w)
        if high <= self.BODY:
            self.col.addWidget(inside)
            return
        area = QScrollArea(widgetResizable=True)
        area.setFrameShape(QFrame.NoFrame)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        area.setWidget(inside)
        area.setFixedSize(self.WIDTH + 20, self.BODY)
        self.col.addWidget(area)

    def button(self, text, value, name=None, default=False):
        b = QPushButton(text)
        if name:
            b.setObjectName(name)
        b.setMinimumWidth(96)
        b.setAutoDefault(default)
        b.setDefault(default)
        b.clicked.connect(lambda: self.finish(value))
        self.buttons.addWidget(b)
        if default:
            b.setFocus()
        return b

    def finish(self, value):
        self.answer = value
        self.accept()

    def ask(self):
        """Показать и дождаться: что нажали; закрыли — None."""
        self.exec()
        return self.answer

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor(self.colors["border"]), 1))
        p.setBrush(QColor(self.colors["surface"]))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 16, 16)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and self.windowHandle():
            self.windowHandle().startSystemMove()        # заголовка нет — тянуть можно за любое пустое место

    def showEvent(self, e):
        super().showEvent(e)
        self.adjustSize()
        top = self.parentWidget().window() if self.parentWidget() else None
        if top is not None and top.isVisible() and not top.isMinimized():
            self.shade = Shade(top)
            self.shade.setGeometry(top.rect())
            self.shade.show()
            self.shade.raise_()
            mid = top.mapToGlobal(top.rect().center())
        else:
            mid = self.screen().availableGeometry().center()
        room = self.screen().availableGeometry()
        self.move(max(room.left(), min(mid.x() - self.width() // 2, room.right() - self.width())),
                  max(room.top(), min(mid.y() - self.height() // 2, room.bottom() - self.height())))

    def hideEvent(self, e):
        super().hideEvent(e)
        if self.shade is not None:
            self.shade.hide()
            self.shade.deleteLater()
            self.shade = None


class Working(Modal):
    """Окно хода: само появляется, если работа дольше полсекунды. Закрыть его нельзя — работу не бросаем на середине."""

    def __init__(self, parent, text, total):
        super().__init__(parent, "refresh", text)
        self.setWindowModality(Qt.WindowModal)
        self.bar, self.born, self.over = QProgressBar(textVisible=False, maximum=max(1, total)), time.monotonic(), False
        self.col.addWidget(self.bar)

    def labelText(self):
        return self.title.text()

    def step(self, value, text):
        self.bar.setValue(value)
        self.title.setText(text)
        if not self.isVisible() and time.monotonic() - self.born > .4:
            self.show()

    def finished_now(self):
        self.over = True
        self.close()
        self.deleteLater()

    def closeEvent(self, e):
        super().closeEvent(e) if self.over else e.ignore()

    def reject(self):
        """Esc не прячет ход. Но закрывает окно Qt тоже через reject: глухой — и показавшееся окно не уйдёт никогда."""
        if self.over:
            super().reject()


def ask_yes_no(parent, text, yes=None, no=None, danger=False):
    """danger — действие опасное: кнопка «да» красная, а Enter нажимает «Отмена»."""
    title, parts = split_text(text)
    dlg = Modal(parent, "danger" if danger else "ask", title, parts)
    dlg.button(no or tr("Отмена"), False, default=danger)
    dlg.button(yes or tr("Да"), True, "danger" if danger else "accent", default=not danger)
    return bool(dlg.ask())


def ask_close(parent, busy=False):
    """Крестик: свернуть в трей или закрыть? Возвращает (выбор: "tray" / "quit" / None — отмена, «больше не спрашивать»)."""
    parts = [tr("В трее поиск, сжатие и приём с телефона продолжаются.")]
    if busy:                 # True — идёт поиск; строка — своё предупреждение (например, про сжатие)
        parts.append("⚠ " + (busy if isinstance(busy, str) else tr("Сейчас идёт поиск — если закрыть программу, он остановится.")))
    dlg = Modal(parent, "ask", tr("Свернуть Duplio в трей или закрыть?"), parts)
    remember = QCheckBox(tr("Больше не спрашивать"))
    remember.setToolTip(tr("Поменять можно в «Настройках»"))
    dlg.col.addWidget(remember)
    dlg.button(tr("Отмена"), None)
    dlg.button(tr("Закрыть программу"), "quit")
    dlg.button(tr("Свернуть в трей"), "tray", "accent", default=True)
    choice = dlg.ask()
    return choice, remember.isChecked() and choice is not None


def agree_dialog(parent, title, text, check, yes):
    """Окно с условием: кнопка yes доступна, только когда стоит галочка. Возвращает (окно, галочка, кнопка)."""
    dlg = Modal(parent, "info", title, [x for x in text.split("\n\n") if x])
    box = QCheckBox(check)
    dlg.col.addWidget(box)
    dlg.button(tr("Отмена"), False)
    b_yes = dlg.button(yes, True, "accent", default=True)

    def sync(on):
        b_yes.setEnabled(on)
        why(b_yes, "" if on else tr("Сначала поставь галочку."))
    box.toggled.connect(sync)
    sync(False)
    return dlg, box, b_yes


def ask_agree(parent, title, text, check, yes):
    return bool(agree_dialog(parent, title, text, check, yes)[0].ask())


def ask_told(parent, kind, title, parts, check, yes):
    """Пояснение с галочкой check («Больше не показывать»): (продолжать?, стоит ли галочка)."""
    dlg = Modal(parent, kind, title, parts)
    box = QCheckBox(check)
    dlg.col.addWidget(box)
    dlg.button(tr("Отмена"), False)
    dlg.button(yes, True, "accent", default=True)
    ok = bool(dlg.ask())
    return ok, box.isChecked()


def info(parent, text, kind="info", title=None):
    dlg = Modal(parent, kind, *((title, text.split("\n\n")) if title else split_text(text)))
    dlg.button(tr("Понятно"), True, "accent", default=True)
    dlg.ask()


def warn(parent, text):
    info(parent, text, "warn")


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


def under(button, size):
    """Куда поставить список под кнопкой: не вылезая за край окна программы; не помещается снизу — над кнопкой."""
    win, screen = button.window(), button.screen().availableGeometry()
    room = QRect(win.mapToGlobal(QPoint(0, 0)), win.size()).adjusted(8, 8, -8, -8).intersected(screen)
    at, foot = button.mapToGlobal(QPoint(0, 0)), button.mapToGlobal(QPoint(0, button.height()))
    x = at.x() if at.x() + size.width() <= room.right() + 1 else at.x() + button.width() - size.width()
    y = foot.y() + 6 if foot.y() + 6 + size.height() <= max(room.bottom(), foot.y() + 200) else at.y() - 6 - size.height()
    return QPoint(max(room.left(), min(x, room.right() + 1 - size.width())), max(screen.top(), y))


def drop(menu, button):
    """Открыть меню под кнопкой."""
    menu.ensurePolished()
    menu.exec(under(button, menu.sizeHint()))


class Deselect(QObject):
    """Снять выделение: ещё один щелчок по единственному выбранному, щелчок по пустому месту или Esc."""

    MINE = (QEvent.KeyPress, QEvent.MouseButtonPress, QEvent.MouseButtonDblClick, QEvent.MouseButtonRelease)

    def __init__(self, view):
        super().__init__(view)
        self.view, self.down = view, None
        view.installEventFilter(self)
        view.viewport().installEventFilter(self)

    def _chosen(self):
        rows = {}
        for i in self.view.selectionModel().selectedIndexes():
            rows[i.row()] = i
        return rows

    def eventFilter(self, obj, ev):
        kind = ev.type()
        if kind not in self.MINE:                        # при закрытии окна списка уже может не быть — чужих событий не трогаем
            return False
        view = self.view
        if kind == QEvent.KeyPress and ev.key() == Qt.Key_Escape and self._chosen():
            view.clearSelection()
            return True
        if hasattr(view, "opened"):                      # снимки ведут себя как в Проводнике: второй щелчок открывает, а не снимает
            return False
        if obj is not view.viewport():
            return False
        if kind == QEvent.MouseButtonPress and ev.button() == Qt.LeftButton and ev.modifiers() == Qt.NoModifier:
            at, chosen = view.indexAt(ev.position().toPoint()), self._chosen()
            self.down = None
            if not at.isValid() or not at.flags() & Qt.ItemIsSelectable:
                view.clearSelection()
            elif len(chosen) == 1 and at.row() in chosen:
                self.down = at.row(), ev.position()
        elif kind == QEvent.MouseButtonDblClick:
            self.down = None
        elif kind == QEvent.MouseButtonRelease and self.down:
            row, spot = self.down
            self.down = None
            if (ev.position() - spot).manhattanLength() < 8 and set(self._chosen()) == {row}:
                view.clearSelection()
                return True
        return False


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
        self.move(under(button, self.size()))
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


def icon_button(colors, glyph, text, slot, name=None, tip=""):
    """Кнопка-значок: слова — в подсказке и для чтения с экрана."""
    from glyphs import GlyphButton
    b = GlyphButton(colors, glyph, name=name)
    b.setToolTip(tip or text)
    b.setAccessibleName(text)
    b.clicked.connect(lambda: slot())
    return b


def clear_button(colors, slot):
    """«×» у слов «выбрано: 3» — снять выделение."""
    from glyphs import GlyphButton
    b = GlyphButton(colors, "x", name="view")
    b.setToolTip(tr("Снять выделение") + " (Esc)")
    b.setAccessibleName(tr("Снять выделение"))
    b.clicked.connect(slot)
    b.hide()
    return b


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


def tip(text):
    """Подсказка с чужим текстом (из файла, с телефона, из сети). Похожее на разметку Qt исполнил бы: «<img src=…>» сходил бы по сети за картинкой."""
    return "<qt>" + html.escape(text).replace("\n", "<br>") + "</qt>" if "<" in text or "&" in text else text


def label(text="", name=None, wrap=False):
    lbl = QLabel()
    lbl.setTextFormat(Qt.PlainText)                      # имена и ошибки — чужой текст: разметкой он не станет
    lbl.setText(text)
    if name:
        lbl.setObjectName(name)
    lbl.setWordWrap(wrap)
    return lbl


def open_file(path):
    if os.path.exists(path):
        os.startfile(path)


def play(exe, url):
    """Проигрывателю — адрес вместо файла."""
    try:
        subprocess.Popen([exe, url], close_fds=True)
        return True
    except OSError as e:
        from logs import log
        log.warning("Проигрыватель не открылся: %s", e)
        return False


def reveal(path):
    subprocess.Popen([windows_exe("explorer.exe"), "/select,", os.path.normpath(path)])


from i18n import num, plural  # noqa: E402,F401  (для старых вызовов U.num / U.plural)


def repolish(widget):
    """Перечитать стиль после смены свойства (например, current/marked у карточки)."""
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.update()
