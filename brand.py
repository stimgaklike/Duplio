"""Знак Duplio над вкладками. Щёлкнул — рисуется заново одной линией, как при запуске приложения на телефоне (Logo.java)."""

import math

from PySide6.QtCore import QEasingCurve, QPointF, QRectF, Qt, QVariantAnimation
from PySide6.QtGui import QBrush, QPainter, QPainterPath, QPen, QPixmap, QPolygonF, QTransform
from PySide6.QtWidgets import QWidget

W = 118                          # ширина пера; координаты — в квадрате знака 512 × 512, те же, что в Logo.java
LINES = (((236, 242), (196, 196, 160, 160, 118, 160), (70, 160, 52, 200, 40, 262)),
         ((62, 232), (60, 262, 58, 290, 60, 312), (68, 362, 120, 372, 165, 350), (230, 315, 270, 240, 330, 205),
          (380, 176, 447, 190, 450, 250), (452, 290, 452, 300, 452, 312)),
         ((452, 312), (446, 346, 425, 385, 345, 385), (345, 385, 284, 325, 284, 325)))
TOP = ((-60, -60), (522, -60), (-60, 522))                       # лист кончается у щели: перо не должно задеть ленту за ней
TAIL = ((347, 255), (400, 255), (400, 520), (82, 520))           # и хвост — раньше времени


def _shape(points):
    p = QPainterPath()
    p.addPolygon(QPolygonF([QPointF(*x) for x in points]))
    p.closeSubpath()
    return p


class Mark(QWidget):
    SIDE = 44

    def __init__(self, picture):
        super().__init__()
        self.setFixedSize(self.SIDE, self.SIDE)
        self.pix = QPixmap(picture)
        self.part, self.lines = 1.0, []                          # part — доля нарисованного; точки каждой линии — с шагом 4
        for start, *curves in LINES:
            path = QPainterPath(QPointF(*start))
            for a, b, c, d, e, f in curves:
                path.cubicTo(a, b, c, d, e, f)
            n = max(2, int(path.length() / 4))
            self.lines.append([path.pointAtPercent(i / n) for i in range(n + 1)])
        self.total = sum(len(x) - 1 for x in self.lines)
        full = _shape(((-99, -99), (611, -99), (611, 611), (-99, 611)))
        self.clips = (_shape(TOP), full.subtracted(_shape(TAIL)), None)
        self.run = QVariantAnimation(self, startValue=0.0, endValue=1.0, duration=1100, easingCurve=QEasingCurve.InOutCubic)
        self.run.valueChanged.connect(self._step)

    def play(self):
        if self.run.state() != QVariantAnimation.Running:        # щёлкают часто — дорисовываем начатое
            self.run.start()

    def _step(self, v):
        self.part = v
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        room = QRectF(self.rect()).adjusted(4, 4, -4, -4)
        if self.part >= 1:
            p.drawPixmap(room, self.pix, QRectF(self.pix.rect()))
            return
        p.setOpacity(.16)
        p.drawPixmap(room, self.pix, QRectF(self.pix.rect()))
        p.setOpacity(1)
        k = 1 + .10 * math.sin(math.pi * max(0, (self.part - .7) / .3))      # под конец знак чуть вдыхает
        p.translate(self.width() / 2, self.height() / 2)
        p.scale(room.width() / 512 * k, room.height() / 512 * k)
        p.translate(-256, -256)
        brush = QBrush(self.pix)
        brush.setTransform(QTransform.fromScale(512 / self.pix.width(), 512 / self.pix.height()))
        pen, left = QPen(brush, W, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin), round(self.part * self.total)
        p.setPen(pen)
        for line, clip in zip(self.lines, self.clips):
            if left <= 0:
                break
            p.save()
            if clip is not None:
                p.setClipPath(clip)
            p.drawPolyline(QPolygonF(line[:left + 1]))
            p.restore()
            left -= len(line) - 1


class Brand(QWidget):
    """Знак и название: щелчок по любому из них — знак рисуется."""

    def __init__(self, picture):
        super().__init__()
        self.mark = Mark(picture)
        self.setCursor(Qt.PointingHandCursor)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.mark.play()
