"""Окно «Подключить …?»: телефон и компьютер, шесть цифр плитками — такие же на телефоне (First.java)."""

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

import ui_util as U
from glyphs import pixmap
from i18n import tr

BALL, LINE = 60, 64                      # круг со значком и линия между кругами
TILE_W, TILE_H, GAP, SPLIT = 52, 64, 8, 14        # плитка цифры; между тройками — ещё SPLIT


class PairArt(QWidget):
    """Телефон — линия точками со звеном посередине — компьютер."""

    def __init__(self, colors):
        super().__init__()
        self.colors = colors
        self.setFixedSize(BALL * 2 + LINE + 8, BALL)

    def paintEvent(self, _e):
        c, p, dpr = self.colors, QPainter(self), self.devicePixelRatioF()
        p.setRenderHint(QPainter.Antialiasing)
        y, right = BALL / 2, self.width() - BALL
        p.setPen(QPen(QColor(c["border_hover"]), 3, Qt.DotLine, Qt.RoundCap))
        p.drawLine(BALL + 8, round(y), right - 8, round(y))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(c["selection"]))
        for x, name in ((0, "phone"), (right, "pc")):
            p.drawEllipse(QRectF(x, 0, BALL, BALL))
            p.drawPixmap(round(x + (BALL - 30) / 2), (BALL - 30) // 2, pixmap(name, c["ink"], 30, dpr, 1.7))
        mid = self.width() / 2
        p.setBrush(QColor(c["surface"]))
        p.drawEllipse(QRectF(mid - 15, y - 15, 30, 30))
        p.drawPixmap(round(mid - 10), round(y - 10), pixmap("link", c["ink"], 20, dpr, 2))


class CodeTiles(QWidget):
    """«674 732» — каждая цифра в своей плитке, тройками: так проще сверить."""

    def __init__(self, colors, code):
        super().__init__()
        self.colors, self.code = colors, code
        self.setFixedSize(6 * TILE_W + 5 * GAP + SPLIT, TILE_H)
        self.setAccessibleName(code)

    def text(self):
        return self.code

    def paintEvent(self, _e):
        c, p = self.colors, QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
        f = QFont(self.font())
        f.setPixelSize(34)
        f.setBold(True)
        p.setFont(f)
        for i, d in enumerate(self.code.replace(" ", "")):
            r = QRectF(i * (TILE_W + GAP) + (SPLIT if i > 2 else 0), 0, TILE_W, TILE_H).adjusted(.5, .5, -.5, -.5)
            p.setPen(QPen(QColor(c["border"]), 1))
            p.setBrush(QColor(c["surface2"]))
            p.drawRoundedRect(r, 12, 12)
            p.setPen(QColor(c["ink"]))
            p.drawText(r, Qt.AlignCenter, d)


class PairDialog(U.Modal):
    """Телефон просится: код должен быть таким же на его экране. Enter — «Отмена»: подключать не глядя нельзя."""

    def __init__(self, parent, name, code):
        super().__init__(parent, "ask", tr("Подключить «{name}»?", name=name), [tr("Такой же код должен быть на телефоне.\nНе совпадает или телефон не твой — нажми «Отмена».")])
        self.findChild(U.Sign).hide()                    # вместо знака сбоку — рисунок сверху, всё по центру
        for w in self.findChildren(U.QLabel):
            w.setAlignment(Qt.AlignCenter)
        self.layout().setContentsMargins(30, 30, 30, 26)
        self.layout().setSpacing(24)
        self.col.setSpacing(10)
        self.col.insertWidget(0, PairArt(self.colors), 0, Qt.AlignHCenter)
        self.code = CodeTiles(self.colors, code)
        self.col.insertSpacing(2, 6)
        self.col.insertWidget(3, self.code, 0, Qt.AlignHCenter)
        self.col.insertSpacing(4, 6)
        self.buttons.takeAt(0)                           # кнопки — на всю ширину, поровну
        for b in (self.button(tr("Отмена"), False, default=True), self.button(tr("Код совпадает"), True, "accent")):
            b.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            b.setMinimumHeight(44)
            self.buttons.setStretchFactor(b, 1)
