"""Прогон окна целиком на тестовой папке: поиск → отметки → сравнение → удаление в Корзину.

Запуск: python tests/e2e_app.py [папка_для_снимков] [light|dark]
Окно появится на экране на несколько секунд. Диалоги подменены автоответом «да».
Настройки пишутся во временную папку, а не в настоящие настройки программы.
"""

import glob
import atexit
import os
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import settings  # noqa: E402

tmp_cfg = tempfile.mkdtemp(prefix="dup_cfg_")

atexit.register(shutil.rmtree, tmp_cfg, True)          # убрать и при обрыве прогона
settings.DIR, settings.PATH = tmp_cfg, os.path.join(tmp_cfg, "settings.json")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402

import app  # noqa: E402
import e2e_isolate  # noqa: E402,F401  — рабочие папки всех вкладок временные
import dupcore  # noqa: E402
import dups_page  # noqa: E402
import ui_util  # noqa: E402

shots = sys.argv[1] if len(sys.argv) > 1 else tempfile.gettempdir()
mode = sys.argv[2] if len(sys.argv) > 2 else "system"
root = tempfile.mkdtemp(prefix="dup_e2e_")
atexit.register(shutil.rmtree, root, True)          # убрать и при обрыве прогона


def put(rel, data):
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(data)
    return p


qapp = QApplication(sys.argv)


def jpeg(text, c1, c2, w_=900, h_=1400):
    """Своя картинка для теста: градиент и надпись, сохранённые в JPEG."""
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    from PySide6.QtGui import QColor, QFont, QImage, QLinearGradient, QPainter
    img = QImage(w_, h_, QImage.Format_RGB32)
    pnt = QPainter(img)
    g = QLinearGradient(0, 0, w_, h_)
    g.setColorAt(0, QColor(c1))
    g.setColorAt(1, QColor(c2))
    pnt.fillRect(img.rect(), g)
    f = QFont("Segoe UI")
    f.setPixelSize(120)
    f.setBold(True)
    pnt.setFont(f)
    pnt.setPen(QColor("white"))
    pnt.drawText(img.rect(), Qt.AlignCenter, text)
    pnt.end()
    buf = QByteArray()
    dev = QBuffer(buf)
    dev.open(QIODevice.WriteOnly)
    img.save(dev, "JPG", 90)
    return bytes(buf)


photo1 = jpeg("IMG 1", "#0066ff", "#08bf78")
photo2 = jpeg("IMG 2", "#ff7a00", "#ffd000")
video = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "sample.mp4"), "rb").read()

now = time.time()
old = put(r"Телефон\2024\IMG_0001.jpg", photo1)
os.utime(old, (now - 86400 * 400, now - 86400 * 400))
put(r"Бэкап\Фото\IMG_0001.jpg", photo1)
put(r"Скачанное\photo (1).jpg", photo1)
put(r"Телефон\2024\IMG_0002.jpg", photo2)
put(r"Бэкап\Фото\IMG_0002 копия.jpg", photo2)
put(r"Видео\отпуск.mp4", video)
put(r"Бэкап\Видео\VID_2024.mp4", video)
put(r"Разное\уникальное.jpg", os.urandom(90_000))
put(r"Разное\заметки.txt", photo2)

answers = []
ui_util.ask_yes_no = lambda parent, text, **k: answers.append(("yesno", text)) or True
ui_util.info = lambda parent, text: answers.append(("info", text))
ui_util.warn = lambda parent, text: answers.append(("warn", text))

slot_errors = []
_hook = sys.excepthook
sys.excepthook = lambda *exc: (slot_errors.append(exc), _hook(*exc))
cfg = settings.load()
cfg["theme"] = mode
cfg["dup_view"] = "rows"                                  # старые проверки — про строки; крупный вид ниже отдельно
w = app.MainWindow(cfg)
w.setMinimumSize(1040 + app.Rail.W, 700)      # как на обычном экране: у offscreen он всего 800 точек
w.resize(1420, 880)
w.show()
p = w.dups
fails = []


def check(cond, what):
    print(("OK   " if cond else "FAIL ") + what)
    if not cond:
        fails.append(what)


def pump(sec=0.3):
    t = time.time()
    while time.time() - t < sec:
        qapp.processEvents()
        time.sleep(0.01)


def shot(name):
    pump(0.4)
    w.grab().save(os.path.join(shots, name))


pump(0.5)
check([w.tabs.tabText(i) for i in range(w.tabs.count())] == ["Дубликаты", "Сжатие", "Конвертация", "Метаданные",
                                                             "Скачать", "С телефона", "Настройки"], "семь вкладок")
shot("qt_start.png")

# Столбец слева: кроме знака и вкладок — ровный фон, справа одна линия; знак по одной оси с вкладками.
hdr = w.tabs.rail
himg = hdr.grab().toImage()
brand = hdr.layout().itemAt(0).widget()
odd = {himg.pixelColor(x, y).name() for x in (1, himg.width() - 4) for y in range(himg.height())}
check(odd == {w.colors["rail"]}, f"в столбце вкладок нет лишних рамок и полос (цвета: {sorted(odd)})")
bar = w.tabs.tabBar()
mid_brand = brand.mapTo(w, brand.rect().center()).x()
mid_tab = bar.mapTo(w, bar.tabRect(0).center()).x()
check(abs(mid_brand - mid_tab) <= 2, f"знак по одной оси с вкладками ({mid_brand} и {mid_tab})")
mark_ = brand.mark
still_ = mark_.grab().toImage()
QTest.mouseClick(brand, Qt.LeftButton, Qt.NoModifier, brand.rect().center()) if "QTest" in globals() else mark_.play()
frames_ = []
for _i in range(12):
    pump(0.12)
    f_ = mark_.grab().toImage()
    frames_.append(sum(f_.pixelColor(x, y).saturation() > 150 and f_.pixelColor(x, y).value() > 150 for x in range(0, f_.width(), 2) for y in range(0, f_.height(), 2)))
check(frames_[0] < frames_[-1] / 2 and frames_[-1] == max(frames_[-3:]) and mark_.grab().toImage() == still_, f"щёлкнул по знаку — рисуется и становится прежним: {frames_}")
from ui_util import Modal, split_text  # noqa: E402
long_ = "Не получается создать папку C:\\Users\\Имя\\AppData\\Roaming\\Очень длинная папка без переносов_" + "x" * 90 + ": нет доступа"
box_ = Modal(w, "warn", *split_text(long_ + "\n\n" + long_))
out_ = [(lb.width(), max(lb.fontMetrics().horizontalAdvance(x) for x in lb.text().replace("\u200b", " ").split())) for lb in box_.findChildren(QLabel)]
check(len(out_) == 2 and all(b <= a for a, b in out_), f"длинный путь переносится, а не уходит за край окна {out_}")
box_.deleteLater()
from PySide6.QtGui import QFont, QFontMetrics  # noqa: E402
bold = QFont(bar.font())
bold.setPixelSize(13)
bold.setBold(True)
tight = [bar.tabText(i) for i in range(bar.count())
         if QFontMetrics(bold).horizontalAdvance(bar.tabText(i)) > bar.tabRect(i).width() - 12]
check(not tight, f"у подписей вкладок есть поля: {tight}")
bimg = bar.grab().toImage()
inks = [sum(bimg.pixelColor(x, y).name() == w.colors["ink"] for x in range(0, bimg.width())
            for y in range(bar.tabRect(i).top(), bar.tabRect(i).bottom())) for i in range(bar.count())]
check(inks[0] > 100 and not any(inks[1:]), f"зелёная только открытая вкладка {inks}")


def text_width(img):
    """Ширина надписи на снимке кнопки.

    Фон — самый частый цвет средней полосы (заливка кнопки); надпись — пиксели, заметно отличные
    от него по яркости. Края кнопки (рамка, скругления) не учитываем.
    """
    from collections import Counter
    h, w_ = img.height(), img.width()
    band = [(x, y) for y in range(h // 3, 2 * h // 3) for x in range(6, w_ - 6)]
    fill = Counter(img.pixelColor(x, y).name() for x, y in band).most_common(1)[0][0]
    from PySide6.QtGui import QColor
    fl = QColor(fill).lightness()
    cols = [x for x, y in band if abs(img.pixelColor(x, y).lightness() - fl) > 60]
    return (max(cols) - min(cols)) if cols else 0


# Начало: один вопрос, прежних папок ещё нет; галочки типов — в списке, кнопка говорит, что выбрано.
from e2e_isolate import start_problems  # noqa: E402
check(not start_problems(p), f"начало — по центру: {start_problems(p)}")
w.resize(w.minimumSize())
pump(0.3)
check(not start_problems(p), f"и в окне минимального размера: {start_problems(p)}")
w.resize(1420, 880)
pump(0.2)
kinds_ = p.kinds_btn.twins[0]
check(p.pages.currentIndex() == 0 and not p.start_page.recent_title.isVisible(), "сразу — «Где искать дубликаты?», недавних ещё нет")
was = {k: b.isChecked() for k, b in p.chips.items()}
said = []
for on in (("photo", "video"), ("audio",), ("photo", "video", "docs"), tuple(p.chips), ()):
    for k, b in p.chips.items():
        b.setChecked(k in on)
    said.append(kinds_.text())
check(said == ["Фото и видео", "Музыка", "Типов: 3", "Все типы", "Что искать"], f"кнопка типов говорит, что выбрано: {said}")
for k, b in p.chips.items():
    b.setChecked(was[k])
kinds_.click()
pump(0.3)
check(p.kinds_popup.isVisible() and all(b.isVisible() for b in p.chips.values()), "список типов открылся")
p.kinds_popup.grab().save(os.path.join(shots, "qt_kinds.png"))
from collections import Counter as _C  # noqa: E402
from PySide6.QtCore import QPoint as _P  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
pi = p.kinds_popup.grab().toImage()
solid = _C((pi.pixelColor(x, y).name(), pi.pixelColor(x, y).alpha()) for x in range(12, pi.width() - 12, 3)
           for y in range(12, pi.height() - 12, 3)).most_common(1)[0]
check(solid[0] == (w.colors["surface2"], 255), f"у списка своя непрозрачная подложка: {solid}")
r_ = p.chips["audio"]
was_on = r_.isChecked()
QTest.mouseClick(r_, Qt.LeftButton, pos=_P(r_.width() - 4, r_.height() // 2))
check(r_.isChecked() != was_on and p.kinds_popup.isVisible(), "щелчок по пустому краю строки переключает, список остаётся")
QTest.mouseClick(r_, Qt.LeftButton, pos=_P(r_.width() - 4, r_.height() // 2))
p.kinds_popup.hide()                                        # так список закрывает нажатие по его же кнопке…
kinds_.click()                                      # …и тут же приходит щелчок
check(not p.kinds_popup.isVisible(), "второй щелчок по кнопке закрывает список, а не открывает заново")
pump(0.3)
kinds_.click()
check(p.kinds_popup.isVisible(), "следующий — открывает")
p.kinds_popup.hide()

import dups_page as _dp
_dp.QFileDialog.getExistingDirectory = staticmethod(lambda *a, **k: root)
p.choose()
pump(0.3)
# С начального экрана — ту же папку, что уже стоит в поле (так у всех, кто открыл программу второй раз).
one_ = next(os.path.join(d0, f) for d0, _s, fs in os.walk(root) for f in fs if f == "IMG_0002.jpg")
stuck, old_pick = [], ui_util.pick_files
ui_util.pick_files = lambda *a, **k: [one_]
for how, go in (("выбор", p.choose), ("бросили папку", lambda: p.use_drop([root])), ("бросили файл", lambda: p.use_drop([one_])),
                ("из второго запуска", lambda: w.open_folder(root)), ("копии файла", p.choose_files),
                ("недавняя", lambda: p.use_folder(os.path.normpath(root)))):
    p.folder.setText(os.path.dirname(one_) if how == "бросили файл" else os.path.normpath(root))
    p.pages.setCurrentIndex(0)
    go()
    if p.pages.currentIndex() != 1:
        stuck.append(how)
ui_util.pick_files = old_pick
p.use_only(None)
p.set_folder(os.path.normpath(root))
check(not stuck, f"папку выбрали — начальный экран ушёл, даже если она та же (застряло: {stuck})")
check(p.folder.text() == os.path.normpath(root) and not p.busy, "выбор папки подставляет её, но поиск сам не начинается")
check(p.pages.currentIndex() == 1 and p.btn_scan.isVisible() and not p.btn_stop.isVisible(), "папка выбрана — вид поиска, одна главная кнопка")
check(p.btn_scan.text() == "Начать поиск", "кнопка «Начать поиск»")

# Метки на вкладках: идёт (доля или бег), готово, не всё вышло, ошибка; открыл вкладку — метки нет.
rail, kinds_seen = w.tabs.tabBar(), []


def mark_colors(i):
    from collections import Counter
    r, img = bar.tabRect(i), rail.grab().toImage()
    return Counter(img.pixelColor(x, y).name() for x in range(r.left(), r.right()) for y in range(r.top(), r.bottom()))


w.tabs.setCurrentWidget(w.settings)
clean = mark_colors(0)
p._set_busy(True)
p.bar.setRange(0, 0)
w._show_marks()
check(rail.marks[0] == ("work", None) and rail.spinner.isActive(), "идёт, сколько осталось неизвестно — метка бежит")
a0 = mark_colors(0)
p.bar.setRange(0, 1000)
p.bar.setValue(250)
w._show_marks()
quarter = mark_colors(0)[w.colors["tab_work"]]
p.bar.setValue(750)
w._show_marks()
check(rail.marks[0] == ("work", .75) and not rail.spinner.isActive() and mark_colors(0)[w.colors["tab_work"]] > quarter * 2
      and a0 != clean, f"идёт — вкладка заполняется вместе с работой ({quarter} → {mark_colors(0)[w.colors['tab_work']]} точек)")
shot("qt_mark_work.png")
for kind, color in (("ok", "tab_work"), ("warn", "tab_warn"), ("fail", "tab_fail")):
    p._set_busy(False)
    p.outcome = kind
    w._show_marks()
    check(mark_colors(0)[w.colors[color]] > 2500 and rail.tabToolTip(0), f"метка «{kind}» видна, подсказка: {rail.tabToolTip(0)!r}")
    shot(f"qt_mark_{kind}.png")
w.tabs.setCurrentWidget(p)
pump(0.1)
check(not rail.marks[0] and not p.outcome and mark_colors(0)[w.colors["tab_fail"]] == 0, "открыл вкладку — метки больше нет")
said_fail = []
real_warn, ui_util.warn = ui_util.warn, lambda _p, text: said_fail.append(text)
w.tabs.setCurrentWidget(w.settings)
p._set_busy(True)
p._failed("проверка")
pump(0.5)
check(len(said_fail) == 1 and "проверка" in said_fail[0], f"и причина показана: {said_fail}")
check(rail.marks[0] == ("fail", None), "поиск упал, пока открыта другая вкладка, — метка ошибки сама")
ui_util.warn = real_warn
w.tabs.setCurrentWidget(p)
p.bar.setValue(0)
pump(0.1)

# Копии одного файла: выбрали — ищется только он, остальных групп в списке нет.
from PySide6.QtWidgets import QPushButton  # noqa: E402
real_pick, one = ui_util.pick_files, None
for d0, _s, fs in os.walk(root):
    one = one or next((os.path.join(d0, f) for f in fs if f == "IMG_0002.jpg"), None)
ui_util.pick_files = lambda *a, **k: [one]
next(b for b in p.findChildren(QPushButton) if b.text() == "Найти копии файла").click()
pump(0.3)
check(p.only_row.isVisible() and p.only_note.text() == "Ищу копии: IMG_0002.jpg" and not p.busy
      and p.folder.text() == os.path.normpath(root), f"выбран файл: {p.only_note.text()!r}, папка поиска прежняя")
shot("qt_only.png")
p.start_scan()
t0 = time.time()
while p.busy and time.time() - t0 < 30:
    pump(0.05)
pump(0.6)
check(len(p.groups) == 1 and one in [m.path for m in p.groups[0]], f"нашлась только его группа ({len(p.groups)})")
next(b for b in p.findChildren(QPushButton) if b.text() == "Искать все копии").click()
check(not p.only_row.isVisible() and p.only is None, "«Искать все копии» — снова вся папка")
ui_util.pick_files = real_pick
p.start_scan()
t0 = time.time()
while p.busy and time.time() - t0 < 30:
    pump(0.05)
pump(1.5)                       # дать прийти превью

check(w.windowTitle() == "Duplio", "после поиска заголовок обычный: " + w.windowTitle())
check(len(p.groups) == 3, f"групп 3 (найдено {len(p.groups)})")
check(sorted(len(g) for g in p.groups) == [2, 2, 3], "размеры групп 2, 2, 3")
check(len(p.marked) == 4, f"отмечено по умолчанию 4 лишних (отмечено {len(p.marked)})")
check(old not in p.marked, "самый старый IMG_0001 не отмечен")
freed = [g[0].size * (len(g) - 1) for g in p.groups]
check(freed == sorted(freed, reverse=True), "группы по убыванию освобождаемого места")
vgroup = next(g for g in p.groups if g[0].is_video)
check(p.stack.currentIndex() == 1, "список виден вместо заглушки")
size4 = sum(m.size for g in p.groups for m in g if m.path in p.marked)
check(p.btn_delete.text() == f"Удалить 4 файла в Корзину  ·  освободится {dupcore.human_size(size4)}"
      and p.btn_delete.isEnabled(), "на кнопке удаления — сколько файлов и сколько места: " + p.btn_delete.text())
some_marked = next(path for path in p.marked)
some_kept = old
pump(0.3)


def pixel_of(item):
    """Цвет пикселя на экране в строке элемента — в колонке «Изменён», правее текста."""
    rect = p.tree.visualItemRect(item)
    x = p.tree.header().sectionViewportPosition(3) + p.tree.header().sectionSize(3) - 6
    img = p.tree.viewport().grab().toImage()
    return img.pixelColor(x, rect.center().y()).name()


p.tree.setCurrentItem(None)
pump(0.2)
tint, plain = pixel_of(p.items[some_marked]), pixel_of(p.items[some_kept])
check(tint == w.colors["row_del"] and plain != w.colors["row_del"],
      f"на экране отмеченная строка подкрашена ({tint}), оставляемая — нет ({plain})")
head_px = pixel_of(p.items[old].parent())
check(head_px == w.colors["group"], f"заголовок группы на экране со своим фоном ({head_px})")

# Шрифты: выделенные надписи — настоящим жирным начертанием, а не дорисованным и не «полужирным»,
# которое на деле рисуется обычным. Меряем «чернила»: та же надпись тем же шрифтом, но обычным весом.
from PySide6.QtGui import QFont, QFontInfo, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QAbstractButton, QLabel  # noqa: E402


def widget_ink(wd):
    """«Чернила» надписи на снимке самого элемента: сколько пикселей отличаются от фона и насколько."""
    from collections import Counter
    img = wd.grab().toImage()
    pts = [(x, y) for y in range(0, img.height(), 1) for x in range(0, img.width(), 1)]
    bg = Counter(img.pixelColor(x, y).lightness() for x, y in pts).most_common(1)[0][0]
    return sum(abs(img.pixelColor(x, y).lightness() - bg) for x, y in pts)


bad_fonts = []
for wd in w.findChildren(QLabel):
    text = wd.text()
    f = wd.font()
    if not text or not wd.isVisible() or f.weight() <= 400:
        continue
    fi = QFontInfo(f)
    twin = QLabel(text)                      # та же надпись тем же стилем, но обычным весом
    twin.setObjectName(wd.objectName())
    twin.setStyleSheet("font-weight: 400;")
    twin.resize(wd.size())
    twin.ensurePolished()
    gain = widget_ink(wd) / max(1, widget_ink(twin))
    if fi.weight() != f.weight() or fi.family() != "Segoe UI" or gain < 1.12:
        bad_fonts.append(f"{text[:30]!r}: {fi.family()} {fi.styleName()} {fi.weight()} (просили {f.weight()}), "
                         f"чернил ×{gain:.2f}")
check(not bad_fonts, f"выделенный текст — настоящим жирным, без подмены шрифта: {bad_fonts[:4]}")

# Курсор и отклик: «пальчик» на всём нажимаемом; наведение и нажатие заметно меняют цвет.
from PySide6.QtCore import QPoint  # noqa: E402
from PySide6.QtWidgets import QComboBox, QPushButton, QTabBar  # noqa: E402

no_hand = [getattr(x, "text", lambda: x.__class__.__name__)() or x.__class__.__name__
           for x in w.findChildren(QAbstractButton) + w.findChildren(QComboBox) + w.findChildren(QTabBar)
           if x.isVisible() and x.isEnabled() and x.cursor().shape() != Qt.PointingHandCursor]
check(not no_hand, f"курсор-«пальчик» на всех активных кнопках и списках (без него: {no_hand[:5]})")
disabled_hand = [x.text() for x in w.findChildren(QPushButton)
                 if x.isVisible() and not x.isEnabled() and x.cursor().shape() == Qt.PointingHandCursor]
check(not disabled_hand, f"на неактивных кнопках обычная стрелка (с «пальчиком»: {disabled_hand[:5]})")


def face(btn):
    """Средний цвет заливки кнопки (без текста): самый частый цвет во внутренней полосе."""
    from collections import Counter
    btn.style().unpolish(btn)
    btn.style().polish(btn)
    img = btn.grab().toImage()
    pts = [(x, img.height() // 2 + dy) for x in range(6, img.width() - 6) for dy in (-6, 6)]
    return Counter(img.pixelColor(x, y).name() for x, y in pts).most_common(1)[0][0]


def lightness_gap(a, b):
    from PySide6.QtGui import QColor
    return abs(QColor(a).lightness() - QColor(b).lightness())


# Нажатие — по пикселям (setDown даёт то же состояние, что и нажатая мышь).
# Наведение в снимке элемента Qt не рисует (underMouse=True, а grab() — обычный цвет), поэтому его
# заметность проверяем по цветам темы: наведённое отличается от обычного на ≥ 12 по яркости.
weak = []
from glyphs import GlyphButton  # noqa: E402
mute = [(type(b.parent()).__name__, b.glyph) for b in w.findChildren(GlyphButton) if not b.text().strip() and b.glyph != "chevron" and not (b.toolTip() and b.accessibleName())]
check(not mute, f"у каждой кнопки-значка есть подпись при наведении и имя для чтения с экрана: {mute}")
for name, btn in (("обычная", w.dups.btn_folder),
                  ("главная", p.btn_scan), ("чип", w.meta.preset_btns["place"])):
    normal = face(btn)
    btn.setDown(True)
    pressed = face(btn)
    btn.setDown(False)
    face(btn)
    if lightness_gap(normal, pressed) < 12:
        weak.append(f"нажатие {name}: {normal} → {pressed}")
c = w.colors
for name, a_, b_ in (("кнопка", "surface2", "btn_hover"), ("главная", "accent", "accent_hover"),
                     ("удаление", "danger_bg", "danger_bg_hover"), ("рамка", "border", "border_hover")):
    if lightness_gap(c[a_], c[b_]) < 12:
        weak.append(f"наведение {name}: {c[a_]} → {c[b_]}")
check(not weak, f"наведение и нажатие заметны (разница яркости ≥ 12): {weak}")

# Отметки галочками в списке — тот же путь, что щелчок мышью по флажку.
vid_items = [p.items[m.path] for m in vgroup]
vid_items[1].setCheckState(0, Qt.Unchecked)           # снять отметку с лишней копии
vid_items[0].setCheckState(0, Qt.Checked)             # отметить ту, что оставлялась
vid_items[1].setCheckState(0, Qt.Checked)             # отметить и вторую — должно не дать
pump()
check(sum(m.path in p.marked for m in vgroup) == 1, "вторая копия видео не отмечается")
check(any("последняя" in a[1] for a in answers), "показано предупреждение про последнюю копию")
shown = {path: it.checkState(0) == Qt.Checked for path, it in p.items.items()}
check(all(shown[path] == (path in p.marked) for path in shown), "галочки на экране совпадают с тем, что удалится")
check(p.items[vgroup[0].path].text(4) in ("Видео", r"Бэкап\Видео"), "папка показана относительно выбранной")

# Сравнение: выбрать фото — справа карточки всей группы, с превью и состояниями.
p.tree.setCurrentItem(p.items[old])
pump(1.5)
group = p.group_of(old)
check(set(p.cards) == {m.path for m in group}, f"в сравнении все {len(group)} копии группы")
check(all(c.thumb.pixmap() is not None and not c.thumb.pixmap().isNull() for c in p.cards.values()),
      "у всех карточек есть превью")
check(p.cards[old].property("current") == "true", "выбранная копия подсвечена")
check(p.cards[old].pill.text() == "Останется" and
      all(p.cards[m.path].pill.text() == "В Корзину" for m in group if m.path != old), "подписи «Останется / В Корзину»")
other = next(m for m in group if m.path != old)
p.cards[other.path].btn.click()
pump()
check(other.path not in p.marked and p.items[other.path].checkState(0) == Qt.Unchecked,
      "кнопка на карточке снимает отметку и в списке")
p.cards[other.path].btn.click()
pump()
shot("qt_compare.png")

# Крупный вид: те же группы и отметки, выбор общий с видом «строками».
p.view_btns["big"].click()
pump(1.2)
check(p.stack.currentIndex() == 2 and p.model.rowCount() == len(p.groups) and p.cfg["dup_view"] == "big", "крупный вид: групп столько же, выбор запомнен")
check(p.groups[p.big.currentIndex().row()] is group and set(p.cards) == {m.path for m in group}, "выбрана та же группа")
row2 = next(i for i, g in enumerate(p.groups) if g is not group)
p.big.setCurrentIndex(p.model.index(row2))
pump(0.8)
check(p.current_group is p.groups[row2] and p.current_path == p.groups[row2][0].path, "выбор в крупном виде меняет сравнение")
check(p.cards and all(c.width() >= dups_page.CARD_W and c.geometry().right() <= p.cmp_scroll.viewport().width() + 1 for c in p.cards.values()), "карточки помещаются по ширине")
from collections import Counter  # noqa: E402
pic = p.big.viewport().grab(p.big.visualRect(p.model.index(row2))).toImage()
check(len(Counter(pic.pixelColor(x, y).name() for x in range(10, 60, 2) for y in range(14, 60, 2))) > 3, "у группы — картинка")
shot("qt_big.png")
keep = next(m for m in p.groups[row2] if m.path in p.marked)
p.cards[keep.path].only.emit(keep)
pump(0.2)
check(keep.path not in p.marked and all(m.path in p.marked for m in p.groups[row2] if m is not keep), "«Оставить только этот» с карточки")
p.keep_only(p.groups[row2][0])
p.view_btns["rows"].click()
p.tree.setCurrentItem(p.items[old])
pump(0.4)

# Быстрый просмотр: большая картинка, листание стрелками, переключение отметки.
ql = dups_page.QuickLook(p, group, 0)
ql.show()
pump(0.6)
check(ql.view.pixmap() is not None and not ql.view.pixmap().isNull() and max(ql.view.pixmap().width(), ql.view.pixmap().height()) > 500,
      "быстрый просмотр показывает большую картинку")
ql.go(1)
pump(0.2)
check(ql.counter.text() == f"копия 2 из {len(group)}", "листание: " + ql.counter.text())
before = group[1].path in p.marked
ql._toggle()
check((group[1].path in p.marked) != before and ql.toggle_btn.text() in ("Оставить эту копию", "Удалить эту копию"),
      "кнопка в просмотре меняет отметку")
ql._toggle()
pump(0.3)
ql.grab().save(os.path.join(shots, "qt_quicklook.png"))
ql.close()
pump(0.2)

# Видео: превью-кадр тоже есть.
p.tree.setCurrentItem(p.items[vgroup[0].path])
pump(2.5)
check(all(c.thumb.pixmap() is not None and not c.thumb.pixmap().isNull() for c in p.cards.values()),
      "у видео в сравнении есть кадр")
shot("qt_compare_video.png")


def inside(widget):
    tl = widget.mapTo(w, widget.rect().topLeft())
    return widget.isVisible() and tl.x() >= 0 and tl.y() >= 0 and \
        tl.x() + widget.width() <= w.width() and tl.y() + widget.height() <= w.height()


w.resize(w.minimumSize())
pump(0.5)
check(w.height() <= w.minimumHeight() + 2, f"окно сжато до минимума ({w.width()}x{w.height()})")
for name, wdg in [("Удалить отмеченные", p.btn_delete), ("Найти дубликаты", p.btn_scan)]:
    check(inside(wdg), f"кнопка «{name}» видна в окне минимального размера")
check(p.tree.width() > 300, f"список не сжался ({p.tree.width()} px)")
check(p.summary.width() >= p.summary.sizeHint().width(),
      f"строка итогов влезает целиком ({p.summary.width()} из {p.summary.sizeHint().width()} px)")
shot("qt_min.png")
w.resize(1420, 880)
pump(0.3)

# Зазор между списком и сравнением; полоса прокрутки на длинном списке видна и заметна.
gap = p.split.widget(1).geometry().left() - p.split.widget(0).geometry().right()
check(gap >= 12, f"между списком и сравнением есть зазор ({gap} px)")
saved = (p.groups, set(p.marked))
p.groups = [[dupcore.MediaFile(os.path.join(root, f"g{g}", f"f{i}.jpg"), 1000 + g, now - i) for i in range(2)]
            for g in range(300)]
p.apply_rule()
pump(0.4)
sb = p.tree.verticalScrollBar()
check(sb.isVisible() and sb.maximum() > 0, "на длинном списке есть полоса прокрутки")
img = sb.grab().toImage()
track = img.pixelColor(img.width() // 2, img.height() - 3)
handle = img.pixelColor(img.width() // 2, 30)
check(abs(handle.lightness() - track.lightness()) > 40,
      f"ползунок заметен на дорожке (яркость {handle.lightness()} против {track.lightness()})")
p.groups, p.marked = saved
p.refresh()
pump(0.2)

p.tree.setCurrentItem(p.items[old])                     # в сравнении — группа, которая сейчас исчезнет
pump(0.3)
cards_before = len(p.cards)
marked_before = set(p.marked)
p.delete_marked()
pump()


def visible_cards():
    return [c for c in p.cmp_body.findChildren(dups_page.FileCard) if c.isVisible()]


check(cards_before > 0 and not p.cards and not visible_cards() and not p.side.isVisible(),
      f"после удаления в сравнении нет карточек удалённой группы (было {cards_before}, "
      f"видно {len(visible_cards())}, в словаре {len(p.cards)})")
left = [f for f in glob.glob(os.path.join(root, "**", "*"), recursive=True) if os.path.isfile(f)]
check(all(not os.path.exists(x) for x in marked_before), "все отмеченные ушли с диска")
r0 = p.cfg["dup_recent"][0]
check(r0["path"] == os.path.abspath(root) and r0["gone"] == len(marked_before) and r0["extra"] == 4
      and settings.load()["dup_recent"] == p.cfg["dup_recent"], f"папка в недавних: нашлось и удалено ({r0['extra']}, {r0['gone']})")
p.pages.setCurrentIndex(0)
shot("qt_recent.png")
rows_ = [b for b in p.start_page.rows if b.isVisible()]
check(len(rows_) == len(p.cfg["dup_recent"]) and all(b.height() >= 48 for b in rows_) and rows_[0].note.startswith("Сегодня, удалено копий:")
      and rows_[0].mapTo(w, rows_[0].rect().topLeft()).y() > p.start_page.recent_title.mapTo(w, p.start_page.recent_title.rect().bottomLeft()).y(),
      f"недавние: строк столько, сколько папок, не сплющены и под заголовком ({[b.height() for b in rows_]})")
rows_[0].click()
pump(0.2)
check(p.pages.currentIndex() == 1 and p.folder.text() == r0["path"] and not p.busy, "щелчок по недавней — папка подставлена, поиск сам не начался")
check(len(left) == 9 - len(marked_before), f"на диске осталось {len(left)}")
check(os.path.exists(old), "оставленный IMG_0001 на месте")
check(p.groups == [] and p.stack.currentIndex() == 0, "после удаления групп нет, показана заглушка")
check(any(a[0] == "yesno" and "Корзину" in a[1] for a in answers), "было подтверждение перед удалением")


def progress_texts(run):
    """Тексты окна хода (ui_util.Working), пока идёт run(): опрос раз в 50 мс из цикла окна."""
    from PySide6.QtCore import QTimer
    seen = []

    def sample():
        for d in QApplication.topLevelWidgets():
            if isinstance(d, ui_util.Working) and d.isVisible():
                seen.append(d.labelText())
    timer = QTimer()
    timer.timeout.connect(sample)
    timer.start(50)
    try:
        run()
    finally:
        timer.stop()
    return seen


def slow(n_total, result):
    """Заглушка долгой операции: прогресс по одному, 0,15 с на шаг (окно хода появляется после 0,4 с)."""
    def run(items, hwnd=None, progress=None, **kw):
        for i in range(1, len(items) + 1):
            time.sleep(0.15)
            progress(i)
        return result(items)
    return run


# Окно удаления: счётчик «N из M» идёт, а не стоит на месте.
real_bin = dupcore.to_recycle_bin
dupcore.to_recycle_bin = slow(8, lambda items: (list(items), []))
try:
    texts = progress_texts(lambda: p._delete_with_progress([f"x{i}.jpg" for i in range(8)]))
finally:
    dupcore.to_recycle_bin = real_bin
counts = sorted({t for t in texts if t.startswith("Отправляю в Корзину: ") and t.endswith(" из 8")})
check(len(counts) >= 3, f"в окне удаления идёт счётчик «N из 8»: {counts}")
check(not [d for d in QApplication.topLevelWidgets() if isinstance(d, ui_util.Working) and d.isVisible()] and QApplication.activeModalWidget() is None
      and not [x for x in w.findChildren(ui_util.Shade) if x.isVisible()], "удалил — окно хода ушло, программа снова отвечает")

# Ход поиска на большой папке: шаг 3, 40 из 100 ГБ за 400 секунд.
GB = 1024 ** 3
p.busy = True
p.clock = dups_page.StepClock()
p._show_progress(3, "Сверяю содержимое целиком", 0, 100 * GB, "bytes")
p.clock.start -= 400
p._show_progress(3, "Сверяю содержимое целиком", 40 * GB, 100 * GB, "bytes")
p.elapsed.setText("прошло 7 мин")
check(p.step_text.text() == "Шаг 3 из 3 · Сверяю содержимое целиком", "номер шага: " + p.step_text.text())
check("осталось ≈ 10 мин" in p.status.text() and "102,4 МБ/с" in p.status.text(),
      "время и скорость: " + p.status.text())
check(w.windowTitle() == "Duplio — шаг 3 из 3, 40%", "ход в заголовке: " + w.windowTitle())
shot("qt_progress.png")
p.busy = False

# Находки во время поиска: группа появляется сразу, её можно удалить, не дожидаясь конца.
sx = put("Поток/a.jpg", os.urandom(50_000))
sy = put("Поток/b.jpg", open(sx, "rb").read())
os.utime(sx, (now - 999, now - 999))
p._set_busy(True)
stream_group = [dupcore.MediaFile(x, os.path.getsize(x), os.path.getmtime(x)) for x in (sx, sy)]
p.bridge.group.emit(stream_group)
pump(0.6)                                   # таймер добавления раз в 0,4 с
check(any(m.path == sy for g in p.groups for m in g) and sy in p.items, "группа, найденная во время поиска, сразу в списке")
check(sy in p.marked and p.btn_delete.isEnabled(), "её можно удалить во время поиска")
check("поиск продолжается" in p.summary.text(), "в итоге видно, что поиск ещё идёт: " + p.summary.text())
p.delete_marked()
pump()
check(not os.path.exists(sy) and os.path.exists(sx), "удаление во время поиска: копия в Корзине, оригинал на месте")
p._set_busy(False)

# Дата до 1970 года (камеры со сбитыми часами): строка показывает «—», список и отметки не расходятся.
dx = put("Старьё/a.jpg", os.urandom(30_000))
dy = put("Старьё/b.jpg", open(dx, "rb").read())
p._set_busy(True)
p.bridge.group.emit([dupcore.MediaFile(dx, os.path.getsize(dx), -100.0),
                     dupcore.MediaFile(dy, os.path.getsize(dy), -50.0)])
pump(0.6)
check(dx in p.items and dy in p.items and p.items[dy].text(3) == "—", "файл с датой до 1970 года виден, дата «—»")
consistent = all((path in p.marked) == (it.checkState(0) == Qt.Checked) for path, it in p.items.items())
orphans = [x for x in p.marked if x not in p.items]
check(consistent and not orphans, f"отметки совпадают со списком, невидимых отмеченных нет ({orphans[:2]})")

# «Снять все отметки» во время поиска: новые находки тоже не помечаются сами.
p.unmark_all()
ex = put("Новое/a.jpg", os.urandom(20_000))
ey = put("Новое/b.jpg", open(ex, "rb").read())
os.utime(ex, (now - 50, now - 50))             # настоящие даты: старший ex — оставляемый


def real(path):
    return dupcore.MediaFile(path, os.path.getsize(path), os.path.getmtime(path))


p.bridge.group.emit([real(ex), real(ey)])
pump(0.6)
check(ey in p.items and not p.marked, "после «Снять все отметки» новые группы не помечаются без тебя")
p._set_busy(False)

# Смена правила после ручных отметок — с вопросом; «Нет» оставляет всё как было.
p.toggle_file(next(m for g in p.groups for m in g if m.path == ey))
before_marks, before_rule = set(p.marked), p.rule.currentIndex()
answers.clear()
ui_util.ask_yes_no = lambda parent, text, **k: answers.append(("yesno", text)) or False
p.rule.setCurrentIndex((before_rule + 1) % p.rule.count())
pump()
check(any("сбросятся" in a[1] for a in answers) and p.rule.currentIndex() == before_rule
      and p.marked == before_marks, "смена правила спрашивает и при «Нет» ничего не трогает")

# Повторная проверка после подтверждения: пока окно было открыто, оставляемая копия пропала — удалять нельзя.
def confirm_and_remove_kept(parent, text, **k):
    answers.append(("yesno", text))
    os.remove(ex)                      # «другая программа» удалила оставляемую копию
    return True


ui_util.ask_yes_no = confirm_and_remove_kept
p.delete_marked()
pump()
check(os.path.exists(ey), "если оставляемая копия пропала во время подтверждения — вторая не удаляется")

# Диск без Корзины: честное предупреждение «навсегда».
fx = put("Флешка/a.jpg", os.urandom(20_000))
fy = put("Флешка/b.jpg", open(fx, "rb").read())
os.utime(fx, (now - 50, now - 50))
p._set_busy(True)
p.automark = True
p.bridge.group.emit([real(fx), real(fy)])
pump(0.6)
p._set_busy(False)
answers.clear()
asked = {}
ui_util.ask_yes_no = lambda parent, text, **k: asked.update(text=text, yes=k.get("yes")) or False
saved_bin = dupcore.has_recycle_bin
dupcore.has_recycle_bin = lambda d: False
p.delete_marked()
dupcore.has_recycle_bin = saved_bin
check("НАВСЕГДА" in asked.get("text", "") and asked.get("yes") == "Удалить навсегда",
      "на диске без Корзины предупреждение «удалятся навсегда» и кнопка «Удалить навсегда»")
ui_util.ask_yes_no = lambda parent, text, **k: answers.append(("yesno", text)) or True

w.tabs.setCurrentWidget(w.settings)
shot("qt_settings.png")
st = w.settings
check(st.theme_btns[mode if mode in st.theme_btns else "system"].isChecked() and st.load_text.text().startswith("Уступает"), "выбранное отмечено, под «Силой работы» — пояснение")
st.load_btns["fast"].click()
check("SSD" in st.load_text.text(), "выбрал другое — пояснение другое")


def settings_problems():
    """Карточки: в широком окне рядом, в узком друг под другом; ничего не обрезано."""
    from PySide6.QtWidgets import QAbstractButton, QFrame, QLabel
    bad, cards = [], [x for x in st.findChildren(QFrame) if x.objectName() == "panel"]
    lefts = {x.mapTo(st.widget(), x.rect().topLeft()).x() for x in cards}
    if len(lefts) != (2 if st.viewport().width() >= 860 else 1):
        bad.append(f"столбцов {len(lefts)} при ширине {st.viewport().width()}")
    if st.widget().width() > st.viewport().width():
        bad.append("шире окна")
    for x in st.findChildren(QLabel):
        if x.isVisible() and x.text() and x.wordWrap() and x.height() + 1 < x.heightForWidth(x.width()):
            bad.append(f"обрезано «{x.text()[:20]}»")
    for x in st.findChildren(QAbstractButton):
        if x.isVisible() and x.width() + 1 < x.sizeHint().width():
            bad.append(f"сжата «{x.text()}»")
    return bad


check(not settings_problems(), f"раскладка настроек {settings_problems()}")
size, low = w.size(), w.minimumSize()
w.setMinimumSize(700, 600)
for page_ in range(w.tabs.stack.count()):
    w.tabs.stack.widget(page_).setMinimumWidth(1)
w.resize(860, 800)
pump(0.3)
check(st.viewport().width() < 860 and not settings_problems(), f"узкое окно — один столбец {settings_problems()}")
shot("qt_settings_narrow.png")
w.setMinimumSize(low)
w.resize(size)
pump(0.2)
last = rail.count() - 1
plate = rail.plate_of(last)
check(rail.height() - plate.bottom() <= rail.FOOT + 2, f"«Настройки» — внизу столбца ({plate.bottom()} из {rail.height()})")
w.tabs.setCurrentWidget(p)
from PySide6.QtCore import QPoint  # noqa: E402
from PySide6.QtTest import QTest as Q  # noqa: E402
Q.mouseClick(rail, Qt.LeftButton, Qt.NoModifier, QPoint(50, plate.top() - 20))
check(w.tabs.currentWidget() is p, "щелчок по пустоте над ними ничего не открывает")
Q.mouseClick(rail, Qt.LeftButton, Qt.NoModifier, plate.center())
check(w.tabs.currentWidget() is st, "щелчок по «Настройкам» — открывает")
pump()
check(cfg["load"] == "fast", "выбор нагрузки сохранён — поиск берёт его оттуда")
check(os.path.exists(settings.PATH), "настройки сохранены (во временную папку теста)")
w.tabs.setCurrentWidget(w.compress)
shot("qt_compress.png")

# Крестик: спрашивает «в трей или закрыть»; «Отмена» — окно остаётся; «Больше не спрашивать» запоминается.
quit_called = []
qapp.quit = lambda: quit_called.append(True)
asked_close = []
cfg["close_action"] = "ask"
ui_util.ask_close = lambda parent, busy=False: asked_close.append(busy) or (None, False)
w.close()
pump(0.3)
check(asked_close and w.isVisible() and not quit_called, "крестик спрашивает; «Отмена» оставляет окно")
ui_util.ask_close = lambda parent, busy=False: ("tray", True)
w.close()
pump(0.3)
check(not w.isVisible() and w.tray.isVisible() and not quit_called and cfg["close_action"] == "tray"
      and w.settings.close_radios["tray"].isChecked(),
      "«Свернуть в трей» + «Больше не спрашивать»: окно в трее, выбор запомнен и виден в настройках")
check(cfg["tray_hint_shown"], "подсказка про трей показана один раз")
asked_close.clear()
w.bring_back()
pump(0.3)
w.close()                                   # теперь без вопроса — сразу в трей
pump(0.3)
check(not asked_close and not w.isVisible(), "после «Больше не спрашивать» вопрос не появляется")
w.bring_back()
pump(0.3)
check(w.isVisible(), "щелчок по значку возвращает окно")
# Закрытие во время поиска: предупреждение; «Продолжить поиск» — программа остаётся.
p.busy = True
warned_texts = []
ui_util.ask_yes_no = lambda parent, text, **k: warned_texts.append(text) or False
w.quit_app()
pump(0.3)
check(any("Идёт поиск" in t for t in warned_texts) and not quit_called and w.isVisible(),
      "«Выход» во время поиска предупреждает; «Продолжить поиск» оставляет программу")
cfg["close_action"] = "ask"
warned_texts.clear()
ui_util.ask_close = lambda parent, busy=False: asked_close.append(busy) or ("quit", False)
asked_close.clear()
w.close()
pump(0.3)
check(asked_close == [True] and not warned_texts and quit_called,
      "выбор «Закрыть» в окне вопроса (где сказано про поиск) не переспрашивает")
p.busy = False
quit_called.clear()
w.show()
pump(0.3)
w.quit_app()
pump(0.3)
check(quit_called and not w.tray.isVisible(), "«Выход» закрывает программу и убирает значок")
check(not slot_errors, f"ни одной ошибки в обработчиках окна (было {len(slot_errors)})")
shutil.rmtree(root, ignore_errors=True)
shutil.rmtree(tmp_cfg, ignore_errors=True)
print("\nИТОГ:", "всё прошло" if not fails else f"провалов {len(fails)}")
sys.exit(1 if fails else 0)
