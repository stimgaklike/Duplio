"""Значки и кольцо — тот же рисунок, что в приложении на телефоне: линии одной толщины, цвет — от темы."""

import functools
import math

from PySide6.QtCore import QRect, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QPushButton, QSizePolicy, QStyle, QStyleOptionButton, QStylePainter, QTabBar, QWidget

PATHS = {
    "copies": "M9 9h11v11H9zM5 15H4V4h11v1", "squeeze": "M20 4l-6 6M14 5v5h5M4 20l6-6M10 19v-5H5",
    "swap": "M4 8h15M15 4l4 4-4 4M20 16H5M9 12l-4 4 4 4", "tag": "M4 4h8l8 8-8 8-8-8zM8 8h.01",
    "up": "M12 20V5M6 11l6-6 6 6", "down": "M12 4v11M7 11l5 5 5-5M5 20h14", "phone": "M7 3h10v18H7zM11 18h2",
    "user": "M12 4a4 4 0 1 0 .01 0M4 20c.8-4 4-6 8-6s7.2 2 8 6",
    "folder": "M3 6h6l2 2h10v11H3z", "file": "M6 3h8l5 5v13H6zM14 3v5h5",
    "link": "M10 14a4 4 0 0 0 6 .5l3-3a4 4 0 0 0-6-6l-1 1M14 10a4 4 0 0 0-6-.5l-3 3a4 4 0 0 0 6 6l1-1", "chevron": "M6 9l6 6 6-6", "go": "M9 5l7 7-7 7", "more": "M5 12h.01M12 12h.01M19 12h.01",
    "left": "M20 12H5M11 6l-6 6 6 6", "right": "M4 12h15M13 6l6 6-6 6",
    "zoom": "M10.5 4a6.5 6.5 0 1 0 .01 0M15.5 15.5L20 20M10.5 8v5M8 10.5h5", "paste": "M8 5H5v16h14V5h-3M9 3h6v4H9zM9 12h6M9 16h4",
    "broom": "M4 20h16M6 20l2-8h8l2 8M12 12V4",
    "trash": "M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13",
    "grid": "M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z", "rows": "M4 6h16M4 12h16M4 18h16",
    "photo": "M4 5h16v14H4zM4 16l5-5 4 4 3-3 4 4M15 9h.01",
    "pc": "M3 4h18v12H3zM8 20h8M12 16v4", "x": "M6 6l12 12M18 6L6 18", "play": "M8 5l11 7-11 7z",
    "sun": "M12 8a4 4 0 1 0 .01 0M12 3v1M12 20v1M3 12h1M20 12h1M5.6 5.6l.7.7M17.7 17.7l.7.7M18.4 5.6l-.7.7M6.3 17.7l-.7.7",
    "shield": "M12 3l8 3v6c0 5-4 8-8 9-4-1-8-4-8-9V6z", "speed": "M4 17a8 8 0 1 1 16 0M12 17l4-5",
    "window": "M4 5h16v14H4zM4 15h16", "refresh": "M20 12a8 8 0 1 1-2.4-5.7L20 8.5M20 4v4.5h-4.5",
    "ask": "M9 9.5a3 3 0 1 1 4.4 2.6c-.9.5-1.4 1-1.4 2M12 18h.01", "info": "M12 11v6M12 7h.01",
    "warn": "M12 5v9M12 18.5h.01", "note": "M9 18V5l11-2v13M9 18a3 3 0 1 1-6 0 3 3 0 0 1 6 0zM20 16a3 3 0 1 1-6 0 3 3 0 0 1 6 0z",
    "gear": "M4 7h10M18 7h2M4 17h2M10 17h10M16 5v4M8 15v4", "check": "M5 12.5l4.5 4.5L19 7.5",
}


def load_image_plugins():
    """Подключить все форматы картинок Qt сейчас, пока поток один. Зовётся до первого окна."""
    QImage.fromData(b"?" * 64)                           # не картинка: чтобы это понять, Qt спросит каждый формат


@functools.lru_cache(maxsize=512)
def pixmap(name, color, size, dpr=1.0, width=2.0):
    """Значок цвета темы в настоящих точках экрана: при 125 % и 150 % не мылится.

    Нарочно без QImageReader с QBuffer: буфер из Python Qt читает под замком форматов и зовёт для этого Python, а его в тот же
    миг держит поток, читающий фото, — и ждёт того же замка. Окно зависало насовсем (28.12.2026, 8 прогонов из 14).
    """
    side = round(size * dpr)
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="{side}" height="{side}"><path d="{PATHS[name]}" '
           f'fill="none" stroke="{color}" stroke-width="{width}" stroke-linecap="round" stroke-linejoin="round"/></svg>')
    pix = QPixmap.fromImage(QImage.fromData(svg.encode()))
    pix.setDevicePixelRatio(dpr)
    return pix


class GlyphButton(QPushButton):
    """Кнопка со значком цвета темы: слева, справа (список: «Фото и видео ⌄») или одна, без подписи."""

    def __init__(self, colors, glyph, text="", right=False, name=None):
        super().__init__(text)
        self.colors, self.glyph, self.right, self.twins = colors, glyph, right, []
        if name:
            self.setObjectName(name)

    def setText(self, text):
        super().setText(text)
        for b in self.twins:
            b.setText(text)
            b.updateGeometry()

    def twin(self):
        """Такая же кнопка на другой странице: подпись — следом за этой, список — тот же (self.popup)."""
        b = GlyphButton(self.colors, self.glyph, self.text(), self.right)
        b.setToolTip(self.toolTip())
        b.clicked.connect(lambda: self.popup.toggle_at(b))
        self.twins.append(b)
        return b

    def _pad(self):
        return 0 if not self.text() else 24

    def sizeHint(self):
        s = super().sizeHint()
        return QSize(s.width() + self._pad(), s.height()) if self.text() else QSize(s.height() + 4, s.height())

    minimumSizeHint = sizeHint

    def paintEvent(self, e):
        text = self.text()
        if not text:
            super().paintEvent(e)
        else:                                            # подпись сдвигаем, чтобы вместе со значком стояла посередине
            opt = QStyleOptionButton()
            self.initStyleOption(opt)
            opt.text = ""
            p = QStylePainter(self)
            p.drawControl(QStyle.CE_PushButton, opt)
            color = QColor(self.colors["muted"]) if not self.isEnabled() else self.palette().buttonText().color()
            p.setPen(color)
            p.setFont(self.font())
            shift = -self._pad() if self.right else self._pad()
            p.drawText(self.rect().adjusted(max(0, shift), 0, min(0, shift), 0), Qt.AlignCenter, text)
            p.end()
        p = QPainter(self)
        size = 14 if self.glyph == "chevron" else 18
        width = self.fontMetrics().horizontalAdvance(text)
        mid = self.width() / 2
        x = mid - size / 2 if not text else mid + width / 2 - 2 if self.right else mid - width / 2 - size + 4
        key = "muted" if self.glyph == "chevron" or not self.isEnabled() else \
            "accent_text" if self.objectName() in ("accent", "big") else "danger_text" if self.objectName() == "danger" or \
            self.objectName() == "dangerPlain" and self.underMouse() else "danger" if self.objectName() == "dangerPlain" else "text"
        w = 3 if self.glyph == "more" else 2
        p.drawPixmap(round(x), round((self.height() - size) / 2),
                     pixmap(self.glyph, self.colors[key], size, self.devicePixelRatioF(), w))


class Rail(QTabBar):
    """Вкладки столбцом слева: значок и подпись под ним. Стрелки, колесо и «пальчик» — от QTabBar."""

    W, H, ICON, FOOT = 104, 66, 24, 10

    def __init__(self, colors):
        super().__init__()
        self.colors, self.names = colors, []
        self.marks, self.turn = {}, 0            # номер вкладки → (вид метки, доля)
        self.spinner = QTimer(self, interval=60)
        self.spinner.timeout.connect(self._spin)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Expanding)
        self.setShape(QTabBar.RoundedWest)
        self.setDrawBase(False)
        self.setExpanding(False)
        self.setUsesScrollButtons(False)
        self.setMouseTracking(True)
        self.hot, self.keys = -1, False         # keys — вкладки перебирают клавишами: тогда видно, где фокус

    def add(self, text, icon):
        self.names.append(icon)
        self.addTab(text)

    def set_mark(self, i, kind="", part=None, tip=""):
        """Ход и итог на самой вкладке: work — идёт (part — доля или None, если неизвестно), ok, warn, fail; "" — убрать."""
        new = (kind, part) if kind else None
        if self.marks.get(i) != new:
            self.marks[i] = new
            self.update(self.tabRect(i))
        if self.tabToolTip(i) != tip:
            self.setTabToolTip(i, tip)
        spin = any(m and m[0] == "work" and m[1] is None for m in self.marks.values())
        if spin != self.spinner.isActive():
            self.spinner.start() if spin else self.spinner.stop()

    def _spin(self):
        self.turn = (self.turn + 6) % 360
        for i, m in self.marks.items():
            if m and m[0] == "work" and m[1] is None:
                self.update(self.tabRect(i))

    def _draw_mark(self, p, r, kind, part):
        """Ход и итог — заливкой самой вкладки: идёт — подложка заполняется слева направо, кончилось — залита вся."""
        c = self.colors
        plate = QPainterPath()
        plate.addRoundedRect(QRectF(r), 10, 10)
        if kind != "work":
            p.fillPath(plate, QColor(c[{"ok": "tab_work", "warn": "tab_warn", "fail": "tab_fail"}[kind]]))
            return
        p.fillPath(plate, QColor(c["surface2"]))
        p.save()
        p.setClipPath(plate)
        w = r.width()
        if part is None:                                # сколько всего — неизвестно: полоса ходит туда-сюда
            x = r.left() + (w * .6) * (.5 - .5 * math.cos(math.radians(self.turn)))
            p.fillRect(QRectF(x, r.top(), w * .4, r.height()), QColor(c["tab_work"]))
        else:
            p.fillRect(QRectF(r.left(), r.top(), max(6, w * part), r.height()), QColor(c["tab_work"]))
        p.restore()

    def tabSizeHint(self, i):
        """Последняя вкладка («Настройки») забирает весь остаток высоты, а стоит внизу него (plate_of)."""
        spare = self.height() - self.H * self.count() - self.FOOT if i == self.count() - 1 else 0
        return QSize(self.W, self.H + max(0, spare))

    def plate_of(self, i):
        """Сама вкладка внутри её места: пустота над «Настройками» — не вкладка."""
        r = self.tabRect(i)
        return QRect(r.left(), r.bottom() + 1 - self.H, r.width(), self.H)

    def sizeHint(self):
        return QSize(self.W, self.H * self.count() + self.FOOT)

    minimumSizeHint = sizeHint

    def _on(self, pos):
        i = self.tabAt(pos)
        return i if i >= 0 and self.plate_of(i).contains(pos) else -1

    def mousePressEvent(self, e):
        if self._on(e.position().toPoint()) >= 0:
            super().mousePressEvent(e)

    def minimumTabSizeHint(self, i):
        return self.tabSizeHint(i)

    def mouseMoveEvent(self, e):
        self._hover(self._on(e.position().toPoint()))
        super().mouseMoveEvent(e)

    def leaveEvent(self, e):
        self._hover(-1)
        super().leaveEvent(e)

    def focusInEvent(self, e):
        self.keys = e.reason() in (Qt.TabFocusReason, Qt.BacktabFocusReason)
        super().focusInEvent(e)

    def _hover(self, i):
        if i != self.hot:
            self.hot = i
            self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = self.colors
        font = QFont(self.font())
        font.setPixelSize(13)
        for i in range(self.count()):
            r, on = self.plate_of(i), i == self.currentIndex()
            mark = self.marks.get(i)
            ended = mark and mark[0] != "work"
            color = c["text"] if on or i == self.hot or mark else c["muted"]
            plate = r.adjusted(6, 2, -6, -2)
            p.setPen(Qt.NoPen)
            if mark:
                self._draw_mark(p, plate, *mark)
            elif on or i == self.hot:
                p.setBrush(QColor(c["surface2"] if on else c["bg"]))
                p.drawRoundedRect(QRectF(plate), 10, 10)
            if on and (mark or self.keys and self.hasFocus()):       # под ходом работы открытую вкладку видно по рамке
                p.setPen(QPen(QColor(c["ink"]), 1.6))
                p.setBrush(Qt.NoBrush)
                p.drawRoundedRect(QRectF(plate).adjusted(.8, .8, -.8, -.8), 10, 10)
            pix = pixmap(self.names[i], c["ink"] if on or ended else color, self.ICON, self.devicePixelRatioF())
            p.drawPixmap(r.center().x() - self.ICON // 2 + 1, r.top() + 10, pix)
            font.setBold(bool(on or ended))
            p.setFont(font)
            p.setPen(QColor(color))
            p.drawText(r.adjusted(2, 36, -2, -8), Qt.AlignHCenter | Qt.AlignTop, self.tabText(i))


class Ring(QWidget):
    """Кольцо, как в приложении: ход приёма — числом внутри, в покое — значок. Значения — от 0 до 1000."""

    def __init__(self, colors, side=196):
        super().__init__()
        self.colors, self._value, self.kind = colors, 0, "off"
        self.thick = 8 if side > 100 else 4
        self.setFixedSize(side, side)

    def value(self):
        return self._value

    def setValue(self, value):
        self._value = max(0, min(1000, value))
        self.update()

    def look(self, kind):
        """off — приём выключен, wait — ждёт, go — идёт, done — всё пришло."""
        self.kind = kind
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c, half, side = self.colors, self.thick / 2 + 1, self.width()
        r = QRectF(self.rect()).adjusted(half, half, -half, -half)
        p.setPen(QPen(QColor(c["border"]), self.thick))
        p.drawEllipse(r)
        if self._value:
            p.setPen(QPen(QColor(c["ink"]), self.thick, Qt.SolidLine, Qt.RoundCap))
            p.drawArc(r, 90 * 16, -round(360 * 16 * self._value / 1000))
        if self.kind == "go":
            font = QFont(self.font())
            font.setPixelSize(48 if side > 100 else 14)
            p.setFont(font)
            p.setPen(QColor(c["text"]))
            p.drawText(self.rect(), Qt.AlignCenter, f"{self._value // 10}%")
            return
        name, color = {"off": ("phone", "muted"), "wait": ("phone", "ink"), "done": ("check", "ink")}[self.kind]
        size = round(side * .43)
        pix = pixmap(name, c[color], size, self.devicePixelRatioF(), (1.4 if side > 100 else 1.8) if name == "phone" else 2)
        p.drawPixmap((self.width() - size) // 2, (self.height() - size) // 2, pix)
