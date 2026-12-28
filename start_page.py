"""Начало вкладки: картинка, крупный вопрос, «Выбрать папку» и «Выбрать файлы», списки и «Недавние» — по центру окна.

Общее для «Дубликатов», «Сжатия», «Конвертации» и «Метаданных». Выбрал — открывается рабочий вид; сама работа — по кнопке там.
Списки те же, что в рабочем виде: здесь их двойники (GlyphButton.twin), выпадающая панель у них одна.
"""

import os
import time

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QHBoxLayout, QMenu, QPushButton, QStackedWidget, QVBoxLayout, QWidget

import dupcore
import ui_util as U
from glyphs import GlyphButton, pixmap
from i18n import tr

RECENT = 3                       # столько недавних на виду
KEEP = 5                         # столько помним
WIDE = 640
LOW = 640                        # окно ниже — без картинки: важнее, чтобы всё остальное поместилось

SEA = ('<rect width="400" height="400" fill="#f2b98a"/><rect y="150" width="400" height="120" fill="#2f7f97"/>'
       '<rect y="190" width="400" height="14" fill="#5aa6b5"/><circle cx="290" cy="120" r="38" fill="#fff0cf"/>'
       '<path d="M0 262q100-24 200 0t200-6v144H0z" fill="#e6cfa4"/><path d="M96 330l54-120 54 120z" fill="#c8452f"/>'
       '<path d="M150 210l22 120h-44z" fill="#f6ead8"/>')
HILL = ('<rect width="400" height="400" fill="#a9cfe0"/><path d="M0 230l110-120 90 90 70-60 130 130v130H0z" fill="#6c8794"/>'
        '<path d="M110 110l34 36-30 14-34-16z" fill="#fff"/><path d="M0 290q120-60 230-10t170-20v140H0z" fill="#4d7d4a"/>'
        '<path d="M0 350q160-50 400 0v50H0z" fill="#2f5a35"/>')


DOG = ('<rect width="400" height="400" fill="#9cc3b5"/><path d="M120 400V220q0-90 84-90t84 90v180z" fill="#c78a4e"/>'
       '<path d="M128 160q-46 10-40 96 34 8 52-30zM280 160q46 10 40 96-34 8-52-30z" fill="#7b4c28"/>'
       '<ellipse cx="204" cy="250" rx="44" ry="36" fill="#f1dcc0"/><circle cx="178" cy="196" r="9" fill="#231a14"/>'
       '<circle cx="232" cy="196" r="9" fill="#231a14"/><ellipse cx="204" cy="234" rx="15" ry="11" fill="#231a14"/>')


class Art(QWidget):
    """Картинка о том, что делает вкладка: dups, compress, convert, meta или download. Цвета плашек — от темы."""

    SIZES = {"dups": (330, 168), "compress": (300, 168), "convert": (360, 168), "meta": (420, 168), "download": (104, 104)}

    def __init__(self, colors, kind):
        super().__init__()
        self.colors, self.kind, self.scenes = colors, kind, {}
        self.setFixedSize(*self.SIZES[kind])

    def _scene(self, p, svg, r):
        """Рисованный снимок со скруглёнными углами; лишнее сверху и снизу — за кадром."""
        side = round(r.width() * self.devicePixelRatioF())
        if side not in self.scenes:
            self.scenes = {side: QImage.fromData(
                f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 400" width="{side}" height="{side}">{svg}</svg>'.encode())}
        img, k = self.scenes[side], side / r.width()
        shape = QPainterPath()
        shape.addRoundedRect(r, 14, 14)
        p.save()
        p.setClipPath(shape)
        p.drawImage(r, img, QRectF(0, (img.height() - r.height() * k) / 2, img.width(), r.height() * k))
        p.restore()

    def _font(self, p, size):
        font = QFont(self.font())
        font.setPixelSize(size)
        font.setBold(True)
        p.setFont(font)

    def _plate(self, p, text, back, ink, x=0.0, y=0.0, right=False, strike=False, edge=None):
        """Плашка с текстом; right — x считается от правого края."""
        self._font(p, 15)
        w = p.fontMetrics().horizontalAdvance(text) + 22
        r = QRectF(self.width() - x - w if right else x, y, w, 30)
        if edge:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(edge))
            p.drawRoundedRect(r.adjusted(-2, -2, 2, 2), 10, 10)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(back))
        p.drawRoundedRect(r, 8, 8)
        p.setPen(QColor(ink))
        p.drawText(r, Qt.AlignCenter, text)
        if strike:
            p.setPen(QPen(QColor(ink), 1.5))
            p.drawLine(QPointF(r.left() + 9, r.center().y() + 1), QPointF(r.right() - 9, r.center().y() + 1))

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        getattr(self, "_" + self.kind)(p, self.colors)

    def _dups(self, p, c):
        """Три одинаковых снимка: средний остаётся, крайние — лишние."""
        mid, dpr = QPointF(self.width() / 2, self.height() / 2), self.devicePixelRatioF()
        for dx, turn, side, back, glyph, ink in ((-92, -9, 116, "danger_bg", "x", "danger_text"), (92, 9, 116, "danger_bg", "x", "danger_text"),
                                                 (0, 0, 148, "accent", "check", "accent_text")):
            p.save()
            p.translate(mid.x() + dx, mid.y() + (6 if dx else 0))
            p.rotate(turn)
            r = QRectF(-side / 2, -side / 2, side, side)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(c["bg"]))
            p.drawRoundedRect(r.adjusted(-5, -5, 5, 5), 18, 18)
            p.setOpacity(.45 if dx else 1)
            self._scene(p, DOG, r)
            p.setOpacity(1)
            x = r.left() + 20 if dx < 0 else r.right() - 20      # отметка — у открытого края, её не закрывает средний снимок
            p.setBrush(QColor(c[back]))
            p.drawEllipse(QPointF(x, r.top() + 20), 14, 14)
            p.drawPixmap(QPointF(x - 8, r.top() + 12), pixmap(glyph, c[ink], 16, dpr, 2.6))
            p.restore()

    def _compress(self, p, c):
        r = QRectF(self.rect())
        self._scene(p, SEA, r)
        x = r.width() * .62
        p.fillRect(QRectF(x - 1.5, 0, 3, r.height()), QColor("#ffffff"))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#ffffff"))
        p.drawEllipse(QPointF(x, r.height() / 2), 14, 14)
        before, after = dupcore.human_size(8_808_038), dupcore.human_size(6_186_598)
        self._plate(p, before, "#1f1e1b", "#ffffff", 12, r.height() - 42)
        self._plate(p, after, c["accent"], c["accent_text"], 12, r.height() - 42, right=True)

    def _convert(self, p, c):
        dpr = self.devicePixelRatioF()
        for x, name, turn, back, ink in ((58, "AVI", -8, c["surface2"], c["text"]), (136, "MOV", 4, c["border"], c["text"]),
                                         (306, "MP4", 0, c["accent"], c["accent_text"])):
            p.save()
            p.translate(x, self.height() / 2)
            p.rotate(turn)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(back))
            p.drawRoundedRect(QRectF(-44, -56, 88, 112), 14, 14)
            p.drawPixmap(QPointF(-14, -34), pixmap("play", ink, 28, dpr, 2))
            self._font(p, 17)
            p.setPen(QColor(ink))
            p.drawText(QRectF(-44, 4, 88, 30), Qt.AlignCenter, name)
            p.restore()
        p.drawPixmap(QPointF(206, self.height() / 2 - 16), pixmap("go", c["ink"], 32, dpr, 2.4))

    def _meta(self, p, c):
        self._scene(p, HILL, QRectF(95, 0, 230, 168))
        for text, x, y, right in (("55.75, 37.61", 14, 18, False), ("Galaxy S24", 8, 48, True), ("12.08.2024", 26, 112, False)):
            self._plate(p, text, c["surface2"], c["muted"], x, y, right, strike=True, edge=c["bg"])

    def _download(self, p, c):
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(c["selection"]))
        p.drawEllipse(self.rect())
        p.drawPixmap(QPointF(28, 27), pixmap("down", c["ink"], 48, self.devicePixelRatioF(), 1.8))


def wrap(page):
    """Делает во вкладке две страницы: 0 — начало, 1 — работа. Возвращает раскладку рабочей."""
    outer = QVBoxLayout(page)
    outer.setContentsMargins(0, 0, 0, 0)
    page.pages = QStackedWidget()
    outer.addWidget(page.pages)
    work = QWidget()
    root = QVBoxLayout(work)
    root.setContentsMargins(28, 22, 28, 20)
    root.setSpacing(12)
    page.pages.addWidget(work)
    return root


class RecentRow(QPushButton):
    """Недавняя папка: щелчок — открыть её."""

    def __init__(self, colors, path, note):
        super().__init__(objectName="recentRow")
        self.colors, self.path, self.note = colors, path, note
        self.setToolTip(path)
        self.setAccessibleName(f"{path}, {note}" if note else path)

    def paintEvent(self, e):
        super().paintEvent(e)
        p, c, dpr, r = QPainter(self), self.colors, self.devicePixelRatioF(), self.rect()
        mid = r.center().y()
        p.drawPixmap(6, mid - 10, pixmap("folder", c["muted"], 21, dpr, 1.7))
        p.drawPixmap(r.right() - 22, mid - 7, pixmap("go", c["muted"], 16, dpr, 2))
        font = QFont(self.font())
        p.setFont(font)
        p.setPen(QColor(c["muted"]))
        wide = p.fontMetrics().horizontalAdvance(self.note)
        p.drawText(r.adjusted(0, 0, -36, 0), Qt.AlignVCenter | Qt.AlignRight, self.note)
        font.setBold(True)
        p.setFont(font)
        p.setPen(QColor(c["text"]))
        line = r.adjusted(42, 0, -36 - wide - 16, 0)
        p.drawText(line, Qt.AlignVCenter | Qt.AlignLeft, p.fontMetrics().elidedText(self.path, Qt.ElideMiddle, line.width()))


class StartPage(QWidget):
    """page — вкладка: choose, choose_files, use_folder, recent_text(строка), RECENT_KEY и FOLDER_KEY настроек.
    files — вторая кнопка: (значок, подпись, подсказка)."""

    def __init__(self, page, art, title, sub, options, files=None):
        super().__init__()
        self.page = page
        row = QHBoxLayout(self)
        row.setContentsMargins(24, 16, 24, 16)
        row.addStretch(1)
        box = QWidget()
        box.setFixedWidth(WIDE)
        row.addWidget(box)
        row.addStretch(1)
        col = QVBoxLayout(box)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        col.addStretch(1)
        self.art = Art(page.colors, art)
        col.addWidget(self.art, 0, Qt.AlignHCenter)
        col.addSpacing(22)
        for text, name in ((title, "start"), (sub, "muted")):
            w = U.label(text, name, wrap=True)
            w.setAlignment(Qt.AlignCenter)
            col.addWidget(w)
            col.addSpacing(4 if name == "start" else 22)
        act = QHBoxLayout()
        act.setSpacing(12)
        act.addStretch()
        self.btn_folder = GlyphButton(page.colors, "folder", tr("Выбрать папку"), name="big")
        self.btn_folder.clicked.connect(page.choose)
        glyph, text, tip = files or ("file", tr("Выбрать файлы"), "")
        self.btn_files = GlyphButton(page.colors, glyph, text, name="bigPlain")
        self.btn_files.setToolTip(tip)
        self.btn_files.clicked.connect(page.choose_files)
        act.addWidget(self.btn_folder)
        act.addWidget(self.btn_files)
        act.addStretch()
        col.addLayout(act)
        col.addSpacing(14)
        opts = QHBoxLayout()
        opts.setSpacing(10)
        opts.addStretch()
        for b in options:
            opts.addWidget(b.twin())
        opts.addStretch()
        col.addLayout(opts)
        col.addSpacing(24)
        self.recent_title = U.label(tr("Недавние"), "strong")
        col.addWidget(self.recent_title)
        col.addSpacing(6)
        self.recent_box = QVBoxLayout()
        self.recent_box.setSpacing(0)
        col.addLayout(self.recent_box)
        col.addStretch(1)
        self.fill()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.art.setVisible(self.height() >= LOW)

    def fill(self):
        while self.recent_box.count():
            old = self.recent_box.takeAt(0).widget()
            old.hide()                                   # удалится позже, а висеть поверх не должна
            old.deleteLater()
        rows = recent(self.page)[:RECENT]
        self.recent_title.setVisible(bool(rows))
        self.rows = []
        for r in rows:
            b = RecentRow(self.page.colors, r["path"], self.page.recent_text(r) if r["when"] else "")
            b.clicked.connect(lambda _=False, path=r["path"]: self.page.use_folder(path))
            self.recent_box.addWidget(b)
            self.rows.append(b)


def recent(page):
    """Недавние папки вкладки; пока их нет — та, что была в поле раньше."""
    rows = page.cfg.get(page.RECENT_KEY) or []
    old = page.cfg.get(page.FOLDER_KEY)
    return rows or ([{"path": old, "when": 0, "n": 0, "size": 0, "done": 0}] if old else [])


def remember(page, path, n=0, size=0, done=False):
    """Папка — в недавние, первой: сколько файлов и байт, сделано (done) или только найдено."""
    if not path:
        return
    old = page.cfg.get(page.RECENT_KEY) or []
    same = [r for r in old if os.path.normcase(r["path"]) == os.path.normcase(path)]
    if done and same and same[0]["done"]:                # заменяли частями — складываем
        n, size = n + same[0]["n"], size + same[0]["size"]
    row = {"path": path, "when": int(time.time()), "n": n, "size": size, "done": int(done)}
    page.cfg[page.RECENT_KEY] = [row, *(r for r in old if r not in same)][:KEEP]
    page.settings_changed.emit()
    page.start_page.fill()


def recent_button(page):
    """«⌄» у поля папки: недавние — и когда начало уже позади."""
    b = GlyphButton(page.colors, "chevron")
    b.setToolTip(tr("Недавние папки"))
    b.setAccessibleName(tr("Недавние папки"))

    def show():
        menu = QMenu(page)
        for r in recent(page):
            menu.addAction(r["path"].replace("&", "&&"), lambda path=r["path"]: page.use_folder(path))
        if menu.isEmpty():
            menu.addAction(tr("Пока пусто")).setEnabled(False)
        menu.exec(b.mapToGlobal(b.rect().bottomLeft()))
    b.clicked.connect(show)
    return b
