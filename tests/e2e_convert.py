"""Вкладка «Конвертация» целиком: MOV → MP4, список «было → станет», превью, сравнение крупно, замена,
перетаскивание, окно минимального размера.

Запуск: python tests/e2e_convert.py [папка_для_снимков] [light|dark]
Окно появится на экране. Диалоги подменены автоответом «да». Корзина подменена папкой во временной папке —
тестовые оригиналы в настоящую Корзину не попадают. Настройки — во временной папке.
"""

import atexit
import os
import shutil
import sys
import tempfile
import time
from collections import Counter

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import settings  # noqa: E402

tmp_cfg = tempfile.mkdtemp(prefix="dup_cfg_")
atexit.register(shutil.rmtree, tmp_cfg, True)          # убрать и при обрыве прогона
settings.DIR, settings.PATH = tmp_cfg, os.path.join(tmp_cfg, "settings.json")

from PySide6.QtCore import QMimeData, QPoint, QPointF, QSize, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QColor, QDragEnterEvent, QDropEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QLineEdit, QPushButton  # noqa: E402

qapp = QApplication(sys.argv)

import app  # noqa: E402
import e2e_isolate  # noqa: E402,F401  — рабочие папки всех вкладок временные
import compress_page  # noqa: E402
import convcore  # noqa: E402
import dupcore  # noqa: E402
import ui_util  # noqa: E402
from test_compcore import photo, save_jpeg  # noqa: E402
from test_convcore import iphone_mov  # noqa: E402

shots = sys.argv[1] if len(sys.argv) > 1 else tempfile.gettempdir()
mode = sys.argv[2] if len(sys.argv) > 2 else "system"
root = tempfile.mkdtemp(prefix="dup_conv_e2e_")
atexit.register(shutil.rmtree, root, True)
work = tempfile.mkdtemp(prefix="dup_conv_work_")
atexit.register(shutil.rmtree, work, True)
convcore.WORK = work
trash = tempfile.mkdtemp(prefix="dup_conv_bin_")
atexit.register(shutil.rmtree, trash, True)
dupcore.to_recycle_bin = lambda paths, hwnd=None, **k: ([shutil.move(x, trash) and x for x in paths], [])


def p(rel):
    path = os.path.join(root, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    return path


mov1 = iphone_mov(p(r"iPhone\IMG_0001.MOV"), seconds=3)
live = iphone_mov(p(r"iPhone\IMG_0002.MOV"), keys=[(convcore.LIVE_KEY, "8D5F0A3B-1C2D-4E5F-9A8B-7C6D5E4F3A2B")])
mjpeg = iphone_mov(p(r"Камера\MVI_0003.MOV"), video=("-c:v", "mjpeg"))
clip = iphone_mov(p(r"Камера\прогулка.mov"), seconds=2)
open(p(r"Камера\прогулка.mp4"), "wb").close()                     # имя занято — новый файл получит «(2)»
jpg = save_jpeg(photo(400, 300), p(r"iPhone\IMG_0003.jpg"))         # не MOV — вкладка его не берёт
old = time.time() - 86400 * 400
for f in (mov1, clip):
    os.utime(f, (old, old))

answers = []
ui_util.ask_yes_no = lambda parent, text, **k: answers.append(("yesno", text)) or True
ui_util.info = lambda parent, text: answers.append(("info", text))
ui_util.warn = lambda parent, text: answers.append(("warn", text))

slot_errors = []
_hook = sys.excepthook
sys.excepthook = lambda *exc: (slot_errors.append(exc), _hook(*exc))
cfg = settings.load()
cfg["theme"] = mode
cfg["load"] = "fast"
w = app.MainWindow(cfg)
w.setMinimumSize(1040 + app.Rail.W, 700)      # как на обычном экране: у offscreen он всего 800 точек
w.resize(1420, 880)
w.show()
c = w.convert
w.tabs.setCurrentWidget(c)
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


def wait(cond, sec=60):
    t = time.time()
    while not cond() and time.time() - t < sec:
        pump(0.05)
    return cond()


def shot(name):
    pump(0.4)
    w.grab().save(os.path.join(shots, name))


def ink_share(widget):
    img = widget.grab().toImage()
    bg = QColor(w.colors["surface2"])
    pts = [(x, y) for y in range(0, img.height(), 3) for x in range(0, img.width(), 3)]
    return sum(img.pixelColor(x, y) != bg for x, y in pts) / len(pts)


def cell_ink(item, col):
    """Самый частый цвет точек букв в ячейке списка (края букв сглажены — берём частый, а не любой)."""
    rect = c.tree.visualItemRect(item)
    x0 = c.tree.header().sectionViewportPosition(col)
    img = c.tree.viewport().grab().toImage()
    dpr = img.devicePixelRatio()
    bg = img.pixelColor(int((x0 + 2) * dpr), int((rect.top() + 2) * dpr))
    inks = Counter()
    for y in range(int(rect.top() * dpr), int(rect.bottom() * dpr)):
        for x in range(int((x0 + 4) * dpr), int((x0 + c.tree.columnWidth(col) - 4) * dpr)):
            px = img.pixelColor(x, y)
            if abs(px.lightness() - bg.lightness()) > 60:
                inks[px.name()] += 1
    return inks.most_common(1)[0][0] if inks else None


def near(a, b, tol=40):
    qa, qb = QColor(a), QColor(b)
    return max(abs(qa.red() - qb.red()), abs(qa.green() - qb.green()), abs(qa.blue() - qb.blue())) <= tol


def layout_problems():
    bad = []
    for wd in c.findChildren(QLabel):
        if wd.isVisible() and wd.wordWrap() and wd.text() and wd.height() + 1 < wd.heightForWidth(wd.width()):
            bad.append(f"перенос «{wd.text()[:25]}» {wd.height()} из {wd.heightForWidth(wd.width())}")
    for wd in c.findChildren(QPushButton) + c.findChildren(QLineEdit):
        if not wd.isVisible():
            continue
        hint = wd.sizeHint() if isinstance(wd, QPushButton) else wd.minimumSizeHint()
        name = wd.text()[:25] if hasattr(wd, "text") else type(wd).__name__
        if isinstance(wd, QPushButton) and wd.text() and wd.width() + 1 < hint.width():
            bad.append(f"кнопка «{name}» {wd.width()} из {hint.width()}")
        if wd.height() + 1 < hint.height():
            bad.append(f"{type(wd).__name__} «{name}» сплющен: {wd.height()} из {hint.height()}")
    for i in range(c.tree.topLevelItemCount()):
        it = c.tree.topLevelItem(i)
        for col in (1, 2, 3, 4, 5):
            need = c.tree.fontMetrics().horizontalAdvance(it.text(col)) + 12
            if need > c.tree.columnWidth(col):
                bad.append(f"ячейка «{it.text(col)}» {c.tree.columnWidth(col)} из {need}")
    return sorted(set(bad))


pump(0.6)

# ---------- начало вкладки
from e2e_isolate import start_problems  # noqa: E402
check(not start_problems(c), f"начало — по центру: {start_problems(c)}")
shot("qt_convert_begin.png")
w.resize(w.minimumSize())
pump(0.3)
check(not start_problems(c), f"и в окне минимального размера: {start_problems(c)}")
w.resize(1420, 880)
c.show_work()
pump(0.2)

# ---------- начальное состояние
tabs = [w.tabs.tabText(i) for i in range(w.tabs.count())]
check(tabs == ["Дубликаты", "Сжатие", "Конвертация", "Метаданные", "Скачать", "С телефона",
                "Настройки"], f"вкладки: {tabs}")
check(c.btn_start.text() == "Посмотреть файлы" and c.btn_replace.text() == "Заменить оригиналы"
      and not c.btn_replace.isEnabled(), "кнопки до подготовки: сначала — посмотреть файлы")
check(not c.btn_replace.isVisible(), "заменять ещё нечего — кнопки замены нет")
why_replace = c.btn_replace.property(ui_util.WHY)
check(f"«{c.btn_start.text()}»" in why_replace,
      f"причина у серой «Заменить» называет кнопку как на экране: {why_replace!r}, кнопка «{c.btn_start.text()}»")
check(c.stack.currentIndex() == 0 and c.empty.text() == "Здесь появятся новые файлы.\n\nОригиналы не изменятся, "
      "пока ты не согласишься.", "до подготовки — заглушка: " + c.empty.text())
import re  # noqa: E402
named = re.findall(r"«([^»]+)»", c.step_text.text())
shown = {b.text() for b in c.findChildren(QPushButton) if b.isVisible()}
check(not set(named) - shown, f"строка шага называет только кнопки, которые видны: «{c.step_text.text()}», "
      f"кнопка — «{c.btn_start.text()}»")
check(c.preset() == "groups" and "по группам" in c.preset_text.text() and not c.custom.isVisible()
      and not c.hint.isVisible(), "по умолчанию — «Подобрать для каждого», под ним пояснение")
check(not c.keep_box.isChecked() and "в Корзину" in c.keep_box.toolTip(), "по умолчанию оригинал заменяется")
check(not hasattr(c, "chips") and c.mode_btns == {}, "режимов и типов «Сжатия» у «Конвертации» нет")
check([tr_btn.text() for tr_btn in c.preset_btns.values()] ==
      ["Подобрать для каждого", "В MP4", "Для всех устройств", "Сжать", "Для iPhone", "Звук в MP3", "Фото в JPEG",
       "Свой"],
      "наборы")
shot("qt_convert_start.png")

# ---------- «Подобрать для каждого»: выбрал папку — группы
c.use_folder(root)
wait(lambda: not c.surveying, 30)
pump(0.4)
kinds = {g.kind: sorted(os.path.basename(f.path) for f in g.files) for g in c.survey.groups}
check(kinds == {"mov": ["IMG_0001.MOV", "прогулка.mov"], "old": ["MVI_0003.MOV"], "live": ["IMG_0002.MOV"]},
      f"группы: {kinds}")
check(c.stack.currentIndex() == 2 and c.cmp_title.text() == "Что будет" and c.btn_start.text() == "Подготовить файлы",
      "видны группы, справа — «Что будет», кнопка — «Подготовить файлы»")
check(not c.btn_replace.isVisible() and not c.btn_mark_all.isVisible(), "на шаге групп кнопок замены и отметок нет")
why_replace = c.btn_replace.property(ui_util.WHY)
check("«Подготовить файлы»" in why_replace,
      f"кнопка сменила текст — причина у «Заменить» вслед за ней: {why_replace!r}")
check("Файлы не изменятся, пока ты не согласишься" in c.cmp_hint.text(), "справа обещание: пока не согласишься")
live_box = c.group_boxes["live"][0]
check(not live_box.isEnabled() and live_box.count() == 1, "у «живых фото» выбрать нельзя — только «Не трогать»")
shot("qt_convert_groups.png")


def ink_count(widget):
    """Сколько точек букв (заметно отличаются по яркости от фона в углу)."""
    img = widget.grab().toImage()
    bg = img.pixelColor(0, 0)
    if bg.alpha() == 0:                      # фон прозрачный: буквы — по непрозрачности, иначе чёрное на «чёрном»
        return sum(img.pixelColor(x, y).alpha() > 128 for y in range(img.height()) for x in range(img.width()))
    return sum(abs(img.pixelColor(x, y).lightness() - bg.lightness()) > 60
               for y in range(img.height()) for x in range(img.width()))


result = c.group_boxes["mov"][1]
plain = ink_count(result)
result.setStyleSheet("font-weight: 700")
pump(0.1)
bold = ink_count(result)
result.setStyleSheet("")
pump(0.1)
check(result.text().startswith("→ ") and plain < bold * 0.85,
      f"строка «→» под группой — обычным шрифтом, не жирным (точек букв {plain}, жирным было бы {bold})")


def pick(kind, action):
    box = c.group_boxes[kind][0]
    box.setCurrentIndex(box.findData(action))
    pump(0.1)


check("MP3" not in c.cmp_hint.text() and "Оригиналы уйдут в Корзину." in c.cmp_hint.text(),
      "звук не выбран — про MP3 справа ни слова, оригиналы — в Корзину")
pick("old", "audio")
check("MP3 ляжет рядом с видео." in c.cmp_hint.text() and "Оригиналы уйдут в Корзину." in c.cmp_hint.text(),
      "выбран звук — справа строка «MP3 ляжет рядом»")
pick("mov", "nothing")
check("MP3 ляжет рядом с видео." in c.cmp_hint.text() and "Корзин" not in c.cmp_hint.text(),
      "только звук — про Корзину ни слова (оригиналы не уходят)")
pick("mov", "mp4")

# окно минимального размера: группы целиком — списки действий не обрезаны, вбок не прокручивается
size = w.size()
w.resize(w.minimumWidth(), w.minimumHeight())
pump(0.5)
view = c.groups_scroll.viewport()
cut = [(k, b.currentText(), b.width(), b.sizeHint().width(), b.mapTo(view, b.rect().topRight()).x(), view.width())
       for k, (b, _r) in c.group_boxes.items()
       if b.width() < b.sizeHint().width() or b.mapTo(view, b.rect().topRight()).x() >= view.width()]
check(not cut and not c.groups_scroll.horizontalScrollBar().isVisible(),
      f"в окне минимального размера группы целиком: обрезано {cut}, "
      f"прокрутка вбок {c.groups_scroll.horizontalScrollBar().isVisible()}")
check(not layout_problems(), f"на шаге групп в окне минимального размера ничего не обрезано: {layout_problems()}")
edges = {b.mapTo(view, b.rect().topLeft()).x() for b, _r in c.group_boxes.values()}
check(len(edges) == 1, f"списки действий — ровным столбцом, а не ступеньками: левые края {sorted(edges)}")
shot("qt_convert_groups_min.png")
w.resize(size)
pump(0.3)

pick("old", "nothing")
check("• Останутся как есть: 2 видео" in c.cmp_hint.text(),
      "сводка справа меняется вместе с выбором: " + c.cmp_hint.text()[:60])

# набор при показанных группах: группы уходят (готовить будут набор), вернулся — группы снова
c.preset_btns["small"].click()
pump(0.2)
check(c.stack.currentIndex() == 0 and c.cmp_title.text() == "Было → стало" and "групп" not in c.step_text.text()
      and c.step_text.text() == "Нажми «Подготовить файлы».",
      f"выбран набор — групп на экране нет (страница {c.stack.currentIndex()}, «{c.step_text.text()}»)")
shot("qt_convert_groups_to_preset.png")
c.preset_btns["groups"].click()
pump(0.2)
check(c.stack.currentIndex() == 2 and c.cmp_title.text() == "Что будет" and "с каждой группой" in c.step_text.text()
      and "• Останутся как есть: 2 видео" in c.cmp_hint.text(),
      f"вернулся к «Подобрать для каждого» — группы с прежним выбором ({c.stack.currentIndex()})")

# «Звук в MP3» ставит «Оставить оригиналы» сам — и сам снимает, когда ушёл с набора; поставленную человеком не трогает
c.preset_btns["audio"].click()
pump(0.1)
check(c.keep_box.isChecked(), "«Звук в MP3» сам поставил «Оставить оригиналы»")
c.preset_btns["groups"].click()
pump(0.1)
check(not c.keep_box.isChecked() and not c.cfg["convert_beside"],
      "ушёл со «Звука в MP3» — галочка, которую он поставил, снята")
c.keep_box.setChecked(True)
c.preset_btns["audio"].click()
c.preset_btns["groups"].click()
pump(0.1)
check(c.keep_box.isChecked(), "галочку поставил человек — уход со «Звука в MP3» её не снимает")
c.keep_box.setChecked(False)
pump(0.1)
c.start()
wait(lambda: not c.busy, 120)
pump(0.5)
done = sorted(os.path.basename(j.target) for j in c.ready)
check(done == ["IMG_0001.MP4", "прогулка (2).mp4"] and c.stack.currentIndex() == 1 and c.btn_groups.isVisible(),
      f"подготовлены только MOV, есть ссылка «Показать группы»: {done}")
c.btn_groups.click()
pump(0.2)
check(c.stack.currentIndex() == 2, "«Показать группы» возвращает к группам")
c.preset_btns["keep"].click()                    # дальше — набор «Как есть»
pump(0.2)

# ---------- подготовка
c.folder.setText(root)
c.start()
check(c.busy and c.btn_stop.isEnabled() and not c.btn_start.isEnabled(), "во время подготовки «Остановить» активна")
check(w.busy_note() is not None and "конвертация" in w.busy_note()[1], "при выходе во время конвертации — предупреждение")
wait(lambda: not c.busy, 120)
pump(0.5)
names = sorted((os.path.basename(j.path), os.path.basename(j.target)) for j in c.ready)
check(names == [("IMG_0001.MOV", "IMG_0001.MP4"), ("прогулка.mov", "прогулка (2).mp4")], f"готовы два MOV: {names}")
skipped = {os.path.basename(j.path): j.skip for j in c.skipped}
check(set(skipped) == {"IMG_0002.MOV", "MVI_0003.MOV"} and "живого фото" in skipped["IMG_0002.MOV"]
      and "mjpeg" in skipped["MVI_0003.MOV"], f"пропущены «живое фото» и MJPEG: {skipped}")
check(c.btn_skipped.isVisible() and c.btn_skipped.text() == "Не конвертированы: 2", c.btn_skipped.text())
check(c.result.files_seen == 4, f"JPEG не взят — только MOV ({c.result.files_seen})")
it = c.items[mov1]
cols = [it.text(i) for i in range(1, 7)]
check(cols[0] == "IMG_0001.MOV" and cols[1] == "IMG_0001.MP4" and cols[4] == "без пересжатия"
      and cols[5] == "iPhone", f"строка списка: {cols}")
header = [c.tree.headerItem().text(i) for i in range(c.tree.columnCount())]
check(header == ["Взять", "Файл", "Станет", "Было", "Стало", "Как", "Где лежит"], f"столбцы: {header}")
check(c.btn_replace.text() == "Заменить 2 файла" and c.btn_replace.isEnabled(),
      f"на кнопке без «освободится»: «{c.btn_replace.text()}»")
check("освободится" not in c.status.text() and c.step_text.text() == "Готово: 2 файла", c.step_text.text())
check(w.windowTitle() == "Duplio", "после подготовки заголовок обычный: " + w.windowTitle())

# Сравнение справа: кадры обоих файлов, под ними — чем проверено.
targets_now = {j.path: j.target for j in c.ready}
c.tree.setCurrentItem(it)
wait(lambda: c.pic_old.img is not None and c.pic_new.img is not None, 20)
pump(0.3)
check(c.pic_old.img is not None and c.pic_new.img is not None and c.pic_old.img.size() == c.pic_new.img.size(),
      "кадры «было» и «стало» загружены, одного размера")
check(ink_share(c.slide) > 0.3, f"на превью есть изображение ({ink_share(c.slide):.2f})")
same = c.pic_old.img.convertToFormat(c.pic_new.img.format()) == c.pic_new.img
check(same, "кадр нового файла совпадает с кадром оригинала точка в точку")
check(c.cmp_sizes.text().startswith("MOV ") and " → MP4 " in c.cmp_sizes.text(), "размеры: " + c.cmp_sizes.text())
check("те же байт в байт" in c.cmp_how.text(), "под превью: " + c.cmp_how.text())
other = c.items[clip]                                   # выделенная строка рисуется цветом выделения
ink = cell_ink(other, 5)
check(ink is not None and near(ink, w.colors["keep"]), f"«без пересжатия» — зелёным ({ink}, ждали {w.colors['keep']})")
ink1 = cell_ink(other, 2)


# Край букв сглажен к фону — точного цвета нет. Но обычный текст почти серый, а «хорошо» и «внимание» — с оттенком;
# и свой цвет столбцу не задан.
q_ = QColor(ink1)
check(ink1 is not None and max(q_.red(), q_.green(), q_.blue()) - min(q_.red(), q_.green(), q_.blue()) <= 12
      and other.data(2, Qt.ForegroundRole) is None, f"новое имя — обычным цветом ({ink1})")
check(it.toolTip(2) == targets_now[mov1], "у нового имени — подсказка с полным путём")
shot("qt_convert_ready.png")
check(not layout_problems(), f"ничего не обрезано и не сплющено: {layout_problems()}")
last = c.tree.columnCount() - 1
need = c.tree.header().fontMetrics().horizontalAdvance(header[last]) + 16
right = c.tree.header().sectionViewportPosition(last) + c.tree.columnWidth(last)
check(c.tree.columnWidth(last) >= need and right <= c.tree.viewport().width(),
      f"«{header[last]}» виден целиком без прокрутки: {c.tree.columnWidth(last)} из {need}, "
      f"правый край {right} при {c.tree.viewport().width()}")
# Длинный список: появится полоса прокрутки и отнимет ширину — «(в самой папке)» всё равно влезает.
bar = 0 if c.tree.verticalScrollBar().isVisible() else c.tree.verticalScrollBar().sizeHint().width()
room = c.tree.viewport().width() - bar - sum(c.tree.columnWidth(i) for i in range(last))
need = c.tree.fontMetrics().horizontalAdvance("(в самой папке)") + 12
check(room >= need, f"«(в самой папке)» влезает и при полосе прокрутки: {room} из {need}")

dlg = compress_page.CompareDialog(c, c.ready, c.ready.index(c.current))
dlg.show()
pump(0.6)
check(dlg.title.text() == "IMG_0001.MOV" and "IMG_0001.MOV → IMG_0001.MP4" in dlg.info.text(),
      f"крупно: {dlg.title.text()} · {dlg.info.text()[:60]}")
check("целиком — «Открыть новый»" in dlg.info.text(), "подсказка про кадр называет свою кнопку: " + dlg.info.text()[-50:])
check(dlg.view.a is not None and not dlg.view.a.isNull() and dlg.view.a.size() == dlg.view.b.size(),
      "крупно: оба кадра, одного размера")
open_btns = [b.text() for b in dlg.findChildren(QPushButton)]
check("Открыть новый" in open_btns and "Открыть сжатый" not in open_btns, f"кнопки крупно: {open_btns}")
dlg.grab().save(os.path.join(shots, "qt_convert_compare.png"))
dlg.close()

# ---------- замена
st0 = {j.path: os.stat(j.path) for j in c.ready}
targets = {j.path: j.target for j in c.ready}
check(w.busy_note() is not None and "Новые файлы ещё не заменили" in w.busy_note()[1], "выход с незаменёнными — вопрос")
answers.clear()
c.replace_marked()
pump(0.5)
ask = next((a[1] for a in answers if a[0] == "yesno"), "")
check("расширение — .mp4" in ask and "Корзину" in ask, "подтверждение: " + ask[:70])
check(all(not os.path.exists(x) for x in targets) and all(os.path.exists(t) for t in targets.values()),
      "оригиналы ушли, рядом — MP4")
check(sorted(os.listdir(trash)) == ["IMG_0001.MOV", "прогулка.mov"], f"в «Корзине»: {sorted(os.listdir(trash))}")
check(all(os.stat(t).st_mtime_ns == st0[x].st_mtime_ns and os.stat(t).st_birthtime_ns == st0[x].st_birthtime_ns
          for x, t in targets.items()), "даты файлов прежние")
check(os.path.getsize(p(r"Камера\прогулка.mp4")) == 0, "чужой «прогулка.mp4» не тронут")
check(any(a[0] == "info" and a[1].startswith("Заменено файлов: 2.") for a in answers), "итог замены показан")
check(c.tree.topLevelItemCount() == 0 and c.empty.text() == "Все отмеченные файлы готовы.",
      "список пуст: " + c.empty.text())
check(not [x for x in os.listdir(p("iPhone")) if x.startswith("~")], "временных файлов рядом не осталось")
# Кадр уменьшен (4K → 1080p), а оригиналы уходят в Корзину — окно замены предупреждает отдельно.
import compcore  # noqa: E402
fake = compcore.Job(mov1, 1, 0, target=mov1[:-4] + ".mp4", resized=True)
c.prepared = (c.target(), False)
check("⚠ У 1 ролика кадр уменьшен" in c.ask_text([fake]) and "«Оставить оригиналы»" in c.ask_text([fake]),
      "при уменьшенном кадре окно замены предупреждает: " + c.ask_text([fake])[-90:])
fake.keep = True                                   # «Оставить оригиналы» — у файла: ляжет рядом
check("⚠" not in c.ask_text([fake]), "при «Оставить оригиналы» предупреждать не о чем")

# ---------- перетаскивание
def drag(paths):
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(x) for x in paths])
    pos = QPoint(w.width() // 2, w.height() // 2)
    QApplication.sendEvent(w, QDragEnterEvent(pos, Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier))
    pump(0.1)
    text = w.drop_hint_text
    QApplication.sendEvent(w, QDropEvent(QPointF(pos), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier))
    pump(0.2)
    return text


w.tabs.setCurrentWidget(c)
said = drag([live, mjpeg])
check(said == "Отпусти — конвертирую только 2 файла" and c.drop_files == [live, mjpeg]
      and c.files_note.text() == "Выбрано: 2 файла", f"файлы на «Конвертацию»: {said!r}")
said = drag([p("Камера")])
check(said == "Отпусти — подставлю папку «Камера» в «Конвертацию»" and c.folder.text() == p("Камера")
      and c.drop_files is None, f"папка на «Конвертацию»: {said!r}")
c.busy = True
answers.clear()
drag([live])
c.busy = False
check(any(a[0] == "warn" and "идёт конвертация" in a[1] for a in answers), "во время конвертации бросок не принят")

# ---------- «Только звук»: сам предлагает «рядом», оригиналы остаются
c.folder.setText(p("iPhone"))
c.preset_btns["audio"].click()
pump(0.2)
check(c.keep_box.isChecked() and c.cfg["convert_preset"] == "audio" and c.cfg["convert_beside"],
      "«Только звук» сам поставил «Оставить оригиналы» и запомнил")
c.start()
wait(lambda: not c.busy, 60)
pump(0.5)
names = sorted(os.path.basename(j.target) for j in c.ready)
check(names == ["IMG_0001.MP3"], f"звук из MP4 готов, «живое фото» не тронуто: {names}")
check(c.btn_replace.text() == "Положить рядом 1 файл", "кнопка: " + c.btn_replace.text())
before = sorted(os.listdir(p("iPhone")))
answers.clear()
c.replace_marked()
pump(0.5)
after = sorted(os.listdir(p("iPhone")))
check(set(before) <= set(after) and len(after) == len(before) + len(names),
      f"видео на месте, звук — рядом ({before} → {after})")
check(any(a[0] == "yesno" and "Оригиналы останутся на месте" in a[1] for a in answers), "вопрос — про «рядом»")
check(os.listdir(trash) == sorted(os.listdir(trash)) and len(os.listdir(trash)) == 2, "в «Корзину» ничего не ушло")

# ---------- «Свой»: пересжатие, списки под формат, подсказка «подготовь заново»
c.preset_btns["custom"].click()
c.keep_box.setChecked(False)
pump(0.2)
check(c.custom.isVisible() and not c.preset_text.isVisible(), "у «Своего» — списки вместо пояснения")
box = c.combos["container"]
box.setCurrentIndex(box.findData("webm"))
pump(0.1)
vid = c.combos["video"]
enabled = [vid.itemData(i) for i in range(vid.count()) if vid.model().item(i).isEnabled()]
check(enabled == ["copy", "av1", "vp9"] and vid.currentData() in ("copy", "vp9"), f"WebM — только VP9 и AV1: {enabled}")
check(c.combos["audio"].currentData() in ("auto", "opus"), "звук в WebM — Opus или как есть")
box.setCurrentIndex(box.findData("mp4"))
vid.setCurrentIndex(vid.findData("av1"))
c.combos["device"].setCurrentIndex(c.combos["device"].findData("cpu"))
c.combos["size"].setCurrentIndex(c.combos["size"].findData(480))
pump(0.1)
check(c.target() == __import__("convcore").Target("mp4", "av1", "auto", 480, 0, "auto", "cpu"),
      f"«Свой» собран из списков: {c.target()}")
check(c.cfg["convert_custom"]["video"] == "av1", "и запомнен в настройках")
c.folder.setText(p("Камера"))
c.start()
wait(lambda: not c.busy, 120)
pump(0.5)
j = next((x for x in c.ready), None)
check(j is not None and j.how.startswith("AV1 · CRF ") and j.check == "vmaf", f"пересжато: {j and j.how}")
c.combos["quality"].setCurrentIndex(c.combos["quality"].findData("small"))
pump(0.1)
check(c.hint.isVisible() and "Выбор изменился" in c.hint.text(), "после смены настроек — «подготовь заново»")
c.combos["quality"].setCurrentIndex(c.combos["quality"].findData("auto"))
pump(0.1)
check(not c.hint.isVisible(), "вернул как было — подсказка ушла")

# ---------- фото HEIC: своя группа, картинки видны, рядом с видео — «файлы», замена
import heic  # noqa: E402
from PIL import Image  # noqa: E402
src_ = heic.make(p(r"Отпуск\IMG_7001.HEIC"), heic.picture(), tile=256, rotate=3, gain=Image.new("RGB", (160, 96), "gray"))
heic.make(p(r"Отпуск\IMG_7002.heic"), heic.picture())
clip7 = iphone_mov(p(r"Отпуск\IMG_7003.MOV"))
c.preset_btns["groups"].click()
c.use_folder(p("Отпуск"))
wait(lambda: not c.surveying)
pump(0.4)
by_ = {g.kind: g for g in c.survey.groups}
check({k: len(g.files) for k, g in by_.items()} == {"mov": 1, "heic": 2}, "HEIC — своей группой")
check(c.step_text.text().startswith("Нашёл 3 файла"), f"вперемешку — «файлы»: {c.step_text.text()}")
check("• Станут JPEG: 2 фото (" in c.cmp_hint.text() and "• Станут MP4: 1 видео (" in c.cmp_hint.text(), f"«Что будет»: {c.cmp_hint.text()!r}")
shot("qt_convert_heic_groups.png")
check(not layout_problems(), f"раскладка групп: {layout_problems()}")
c.start()
wait(lambda: not c.busy)
pump(0.8)
one = next(j for j in c.ready if j.path == src_)
check(sorted(os.path.basename(convcore.compcore._final(j)) for j in c.ready) == ["IMG_7001.JPG", "IMG_7002.jpg", "IMG_7003.MP4"], "готовы оба снимка и видео")
row_ = next(c.tree.topLevelItem(k) for k in range(c.tree.topLevelItemCount()) if c.tree.topLevelItem(k).text(1) == "IMG_7001.HEIC")
c.tree.setCurrentItem(row_)
check(wait(lambda: c.previews.get(one.path) is not None and c.previews.get(one.out) is not None, 10), "превью готовы")
a_, b_ = c.previews.get(one.path), c.previews.get(one.out)
check(not a_.isNull() and a_.size() == b_.size() and a_.height() > a_.width(), f"«было» и «стало» — стоя, одного размера: {a_.size()} {b_.size()}")
near_ = max(abs(x - y) for k in ((20, 20), (a_.width() - 20, 20), (a_.width() // 2, a_.height() // 2)) for x, y in zip(a_.pixelColor(*k).getRgb(), b_.pixelColor(*k).getRgb()))
check(near_ < 12, f"и одних цветов (разница {near_})")
def pic_seen():
    img = row_.icon(1).pixmap(QSize(60, 60)).toImage()
    return any(img.pixelColor(x, 30).alpha() > 200 for x in range(10, 50, 5))


check(wait(pic_seen, 10), "в строке списка — картинка снимка")
check("HDR-яркость" in c.how_text(one) and "разницы нет" in c.how_text(one), f"сказано, что проверено и что не перенеслось: {c.how_text(one)}")
shot("qt_convert_heic.png")
answers.clear()
c.btn_mark_all.click()
c.replace_marked()

pump(0.8)
check(any("⚠ У 1 фото есть то, чего JPEG не хранит" in a[1] for a in answers), f"перед заменой — предупреждение: {answers[:1]}")
check(sorted(os.listdir(p("Отпуск"))) == ["IMG_7001.JPG", "IMG_7002.jpg", "IMG_7003.MP4"], f"в папке — новые: {os.listdir(p('Отпуск'))}")
check({"IMG_7001.HEIC", "IMG_7002.heic", "IMG_7003.MOV"} <= set(os.listdir(trash)), "оригиналы — в Корзине")
c.preset_btns["jpeg"].click()
check(c.preset_text.text() == "Снимки HEIC откроются везде. На глаз такие же." and c.file_exts() == {".heic", ".heif"}, "набор «Фото в JPEG»")
c.preset_btns["custom"].click()
pump(0.2)

# ---------- окно минимального размера (со «Своим» — карточка самая высокая)
w.resize(w.minimumWidth(), w.minimumHeight())
iphone_mov(p(r"iPhone\IMG_0005.MOV"))                              # чтобы в списке была строка
c.folder.setText(root)
c.start()
wait(lambda: not c.busy, 60)
pump(0.5)


def inside(widget):
    r = widget.rect()
    tl, br = widget.mapTo(w, r.topLeft()), widget.mapTo(w, r.bottomRight())
    return widget.isVisible() and tl.x() >= 0 and tl.y() >= 0 and br.x() < w.width() and br.y() < w.height()


for name, wd in (("Подготовить", c.btn_start), ("Заменить", c.btn_replace)):
    check(inside(wd), f"кнопка «{name}» видна в окне минимального размера")
check(c.minimumSizeHint().height() <= c.height(),
      f"вкладке хватает высоты: минимум {c.minimumSizeHint().height()} при {c.height()}")
check(not layout_problems(), f"в окне минимального размера ничего не обрезано: {layout_problems()}")
narrow = [(k, b.width(), b.sizeHint().width()) for k, b in c.combos.items() if b.width() < b.sizeHint().width()]
check(not narrow, f"выпадающие списки не обрезаны: {narrow}")
check(c.tree.height() >= 110, f"список при открытом «Своём» не ниже 110 px ({c.tree.height()})")
shot("qt_convert_min_custom.png")
c.preset_btns["keep"].click()
pump(0.4)
check(c.tree.height() >= 150, f"с набором список не ниже 150 px ({c.tree.height()})")
shot("qt_convert_min.png")

check(not slot_errors, f"ошибок в обработчиках нет ({len(slot_errors)})")
w.quit_app()
check(not os.path.exists(work) or not os.listdir(work), "при выходе рабочая папка очищена")
print("ИТОГ:", "всё прошло" if not fails else f"провалов {len(fails)}")
sys.exit(1 if fails else 0)
