"""Вкладка «Скачать» целиком: разрешение скачать yt-dlp, очередь, плейлист, ход, «уже есть», причины,
«Только звук», передача скачанного в «Сжатие», окно минимального размера.

Запуск: python tests/e2e_download.py [папка_для_снимков] [light|dark]
Окно появится на экране. yt-dlp подменён поддельным (fake_ytdlp.py) — сеть не нужна. Диалоги подменены
автоответом «да». Настройки, рабочие папки и папка загрузок — временные.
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

from PySide6.QtCore import QPoint, Qt, QTimer  # noqa: E402
from PySide6.QtGui import QColor, QGuiApplication  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QCheckBox, QLabel, QLineEdit, QPushButton  # noqa: E402

qapp = QApplication(sys.argv)

import app  # noqa: E402
import e2e_isolate  # noqa: E402,F401  — рабочие папки всех вкладок временные
import dlcore  # noqa: E402
import download_page  # noqa: E402
import ui_util  # noqa: E402

shots = sys.argv[1] if len(sys.argv) > 1 else tempfile.gettempdir()
mode = sys.argv[2] if len(sys.argv) > 2 else "system"
root = tempfile.mkdtemp(prefix="dup_dl_e2e_")
atexit.register(shutil.rmtree, root, True)
dlcore.TOOLS = os.path.join(root, "tools")             # yt-dlp «ещё не скачан»
FAKE = [sys.executable, os.path.join(os.path.dirname(__file__), "fake_ytdlp.py")]
installed = []
from test_metacore import make_video  # noqa: E402

os.environ["FAKE_VIDEO"] = make_video(os.path.join(root, "настоящее.mp4"))


def fake_refresh(progress=None, cancel=None):
    progress and progress(10, 20)
    dlcore.COMMAND = FAKE
    installed.append(True)
    return "2099.01.01"


dlcore.refresh = fake_refresh
answers = []
ui_util.ask_yes_no = lambda parent, text, **k: answers.append(("yesno", text)) or True
ui_util.info = lambda parent, text: answers.append(("info", text))
ui_util.warn = lambda parent, text: answers.append(("warn", text))
revealed = []
ui_util.reveal = lambda path: revealed.append(path)          # не открывать настоящий Проводник
slot_errors = []
_hook = sys.excepthook
sys.excepthook = lambda *exc: (slot_errors.append(exc), _hook(*exc))

cfg = settings.load()
cfg["theme"] = mode
cfg["dl_folder"] = os.path.join(root, "Загрузки")
w = app.MainWindow(cfg)
w.setMinimumSize(1040 + app.Rail.W, 700)      # как на обычном экране: у offscreen он всего 800 точек
w.resize(1420, 880)
w.show()
d = w.download
w.tabs.setCurrentWidget(d)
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


def item_of(row):
    return row.data(0, download_page.ITEM_ROLE)


def state_ink(row):
    """Самый частый цвет точек букв в начале строки «как идёт» (края букв сглажены — берём частый, а не любой)."""
    d.tree.scrollToItem(row)
    pump(0.1)
    rect = d.row_look.state_rect(d.tree.visualItemRect(row), item_of(row))
    img = d.tree.viewport().grab().toImage()
    dpr = img.devicePixelRatio()
    bg = img.pixelColor(int((rect.left() - 6) * dpr), int(rect.top() * dpr))
    inks = Counter()
    for y in range(int(rect.top() * dpr), int(rect.bottom() * dpr)):
        for x in range(int(rect.left() * dpr), int((rect.left() + 48) * dpr)):
            px = img.pixelColor(x, y)
            if abs(px.lightness() - bg.lightness()) > 60:
                inks[px.name()] += 1
    return inks.most_common(1)[0][0] if inks else None


def press(row, key):
    """Настоящий щелчок мышью по кнопке строки."""
    d.tree.scrollToItem(row)
    pump(0.1)
    spot = next(r.center() for b, r in d.row_look.places(d.tree.visualItemRect(row), item_of(row)) if b[0] == key)
    QTest.mouseMove(d.tree.viewport(), spot)
    pump(0.05)
    hot = d.row_look.hot
    QTest.mouseClick(d.tree.viewport(), Qt.LeftButton, Qt.NoModifier, spot)
    return hot


def row_problems():
    """Кнопки строк — внутри строки, не друг на друге, надписи с полями; подписи не заезжают под кнопки."""
    bad = []
    for r in rows():
        rect, item = d.tree.visualItemRect(r), item_of(r)
        spots = d.row_look.places(rect, item)
        for (b, place), nxt in zip(spots, spots[1:] + [None]):
            if not rect.contains(place) or place.right() > d.tree.viewport().width():
                bad.append(f"{b[0]} вне строки")
            if nxt and place.right() >= nxt[1].left():
                bad.append(f"{b[0]} налезла на {nxt[0][0]}")
            if b[1] and place.width() - d.row_look_font.horizontalAdvance(b[1]) < 24:
                bad.append(f"{b[0]}: мало полей")
        if d.row_look.state_rect(rect, item).width() < 200:
            bad.append("тексту мало места")
    if d.tree.horizontalScrollBar().maximum() > 0:
        bad.append("список прокручивается вбок")
    return bad


def near(a, b, tol=40):
    qa, qb = QColor(a), QColor(b)
    return max(abs(qa.red() - qb.red()), abs(qa.green() - qb.green()), abs(qa.blue() - qb.blue())) <= tol


from PySide6.QtGui import QFontMetrics  # noqa: E402

d.row_look_font = QFontMetrics(d.row_look.font)


def rows():
    return [d.tree.topLevelItem(i) for i in range(d.tree.topLevelItemCount())]


def layout_problems():
    bad = []
    for wd in d.findChildren(QLabel):
        if wd.isVisible() and wd.wordWrap() and wd.text() and wd.height() + 1 < wd.heightForWidth(wd.width()):
            bad.append(f"перенос «{wd.text()[:25]}» {wd.height()} из {wd.heightForWidth(wd.width())}")
    for wd in d.findChildren(QPushButton) + d.findChildren(QLineEdit):
        if not wd.isVisible():
            continue
        hint = wd.sizeHint() if isinstance(wd, QPushButton) else wd.minimumSizeHint()
        name = wd.text()[:25] if hasattr(wd, "text") else type(wd).__name__
        if isinstance(wd, QPushButton) and wd.text() and wd.width() + 1 < hint.width():
            bad.append(f"кнопка «{name}» {wd.width()} из {hint.width()}")
        if wd.height() + 1 < hint.height():
            bad.append(f"{type(wd).__name__} «{name}» сплющен: {wd.height()} из {hint.height()}")
    return sorted(set(bad))


pump(0.5)
tabs = [w.tabs.tabText(i) for i in range(w.tabs.count())]
check("Скачать" in tabs and tabs[-1] == "Настройки", f"вкладка «Скачать» есть, «Настройки» последние ({tabs})")
mid = d.box.geometry().center().x()
check(d.at_start and d.art.isVisible() and not d.tree.isVisible() and abs(mid - d.width() / 2) <= 2 and d.box.width() == download_page.BOX_W,
      f"качать нечего — поле посередине, с картинкой (середина {mid} из {d.width()})")
check(not d.btn_start.isEnabled() and d.btn_start.property(ui_util.WHY), "«Скачать» без ссылки недоступна и "
      "объясняет почему")
check(not d.head.isVisible() and not d.bar.isVisible(), "пока качать нечего, кнопок списка и полосы нет")
check(d.what_btn.text() == "Видео, лучшее качество", f"что скачается — одним списком: {d.what_btn.text()}")
check(d.folder_btn.text().endswith("Загрузки") and cfg["dl_folder"] in d.folder_btn.toolTip(),
      f"папка — на кнопке, целиком в подсказке ({d.folder_btn.text()})")
at = d.links.mapTo(d, d.links.rect().topLeft())          # поле прозрачное: цвет — подложки, поэтому снимок всей вкладки
img = d.grab().toImage()
field = Counter(img.pixelColor(at.x() + x, at.y() + y).name() for y in range(4, d.links.height() - 4, 3)
                for x in range(d.links.width() - 40, d.links.width() - 4, 3)).most_common(1)[0][0]
check(near(field, w.colors["surface2"], 6), f"поле ссылок — цвета полей темы ({field}; "
      f"тема {w.colors['bg']})")
shot("qt_dl_empty.png")


# поле ссылок: одна строка, растёт до четырёх, дальше — прокрутка
ls = d.links.fontMetrics().lineSpacing()
h1 = d.links.height()
check(d.links.lines() == 1 and not d.links.verticalScrollBar().isVisible(), f"пустое поле — одна строка ({h1} px)")
check(abs(h1 - d.btn_paste.height()) <= 2, f"в одну строку поле ссылок — как кнопки рядом ({h1} и {d.btn_paste.height()})")
heights = {}
for n in (2, 3, 4, 6):
    d.links.setPlainText("\n".join(f"https://example.com/v/{i}" for i in range(n)))
    d.links.moveCursor(d.links.textCursor().MoveOperation.End)     # курсор в конце — как после вставки
    pump(0.15)
    heights[n] = d.links.height()
    if n <= 4:
        first = d.links.firstVisibleBlock().blockNumber()
        check(first == 0 and not d.links.verticalScrollBar().isVisible(),
              f"{n} строки видны целиком, первая не уехала (первая видимая — {first})")
check([heights[n] - h1 for n in (2, 3, 4)] == [ls, 2 * ls, 3 * ls],
      f"растёт ровно на строку: {[heights[n] - h1 for n in (2, 3, 4)]} при строке {ls}")
check(heights[6] == heights[4] and d.links.verticalScrollBar().isVisible(),
      f"после четырёх строк — не растёт, а прокручивается ({heights[6]} = {heights[4]})")
d.links.setPlainText("https://example.com/" + "очень-длинная-ссылка-" * 12)
pump(0.15)
check(d.links.lines() >= 2 and d.links.height() == h1 + (min(d.links.lines(), 4) - 1) * ls,
      f"длинная ссылка переносится — поле растёт под неё ({d.links.lines()} строк)")
shot("qt_dl_links_long.png")
d.links.clear()
pump(0.15)
check(d.links.height() == h1, "очистили — снова одна строка")

# папка: выбранная остаётся и после перезапуска
other = os.path.join(root, "Видео с сайтов")
d.set_folder(other)
settings.save(cfg)
again = download_page.DownloadPage(settings.load(), w.colors)
check(again.folder_path() == other, f"папка после «перезапуска» та же ({again.folder_path()})")
again.deleteLater()
d.set_folder(os.path.join(root, "Загрузки"))

# «Вставить»: в буфере текст со ссылками вперемешку
QGuiApplication.clipboard().setText("Смотри https://example.com/v/ok и https://example.com/v/playlist")
d.paste()
check(d.links.toPlainText() == "https://example.com/v/ok\nhttps://example.com/v/playlist",
      f"«Вставить» берёт из буфера только ссылки ({d.links.toPlainText()!r})")
check(d.btn_start.isEnabled(), "со ссылкой «Скачать» доступна")
d.links.appendPlainText("https://example.com/v/forbid_always\nhttps://example.com/v/drm")


def in_agree(action):
    """Нажать «Скачать» и в открывшемся настоящем окне условия сделать action(окно, галочка, кнопка)."""
    seen = []

    def act():
        dlg = QApplication.activeModalWidget()
        if dlg is None:
            return
        yes = next(b for b in dlg.findChildren(QPushButton) if b.objectName() == "accent")
        seen.append(True)
        try:
            action(dlg, dlg.findChild(QCheckBox), yes)
        finally:
            if dlg.isVisible():
                dlg.reject()
    QTimer.singleShot(300, act)
    d.start()
    return bool(seen)


def refuse(dlg, box, yes):
    check(not box.isChecked() and not yes.isEnabled() and yes.property(ui_util.WHY),
          "условие: галочка не стоит, «Продолжить» недоступна и объясняет почему")
    bad = [x.text()[:25] for x in dlg.findChildren(QLabel) if x.wordWrap() and x.height() < x.heightForWidth(x.width())]
    check(not bad and box.width() >= box.sizeHint().width(), f"условие: текст виден целиком {bad}")
    dlg.grab().save(os.path.join(shots, "qt_dl_agree.png"))
    yes.click()
    check(dlg.isVisible(), "условие: без галочки не пройти")


def accept(dlg, box, yes):
    box.click()
    check(yes.isEnabled(), "условие: с галочкой «Продолжить» доступна")
    dlg.grab().save(os.path.join(shots, "qt_dl_agree_on.png"))
    yes.click()


links_before = d.links.toPlainText()
check(in_agree(refuse), "перед первым скачиванием — окно «Что можно скачивать»")
check(not d.busy and not answers and not cfg.get("dl_agreed") and d.links.toPlainText() == links_before,
      "отказался — ничего не качается, ссылки на месте, согласие не записано")
check(in_agree(accept), "в следующий раз спрошено снова")
check(settings.load()["dl_agreed"] is True, "согласие записано в настройки")
ui_util.ask_agree = lambda *a, **k: answers.append(("agree", "")) or False      # спросит ещё раз — не скачается
check(any("yt-dlp" in t and "github.com/yt-dlp" in t for k, t in answers), "перед первым скачиванием спрошено "
      "разрешение скачать yt-dlp, и сказано откуда")
check(cfg.get("dl_allowed") is True, "разрешение запомнено")
check(d.busy and d.btn_start.text() == "Добавить в очередь" and d.btn_stop.isVisible() and d.bar.isVisible(), "во время загрузки кнопка добавляет в очередь")
check(wait(lambda: not d.busy, 60), "очередь закончилась")
check(installed == [True], "yt-dlp «скачан» один раз")
texts = [(r.text(0), r.text(3)) for r in rows()]
print("   строки:", texts)
check(len(texts) == 5, f"плейлист раскрылся в две строки — всего 5 ({len(texts)})")
check(texts[0] == ("Клип ok", "Готово"), "обычное видео — «Готово», название с сайта")
check([t[0] for t in texts[1:3]] == ["Клип ok", "Клип playlist"] and texts[1][1] == "Уже есть в папке",
      f"видео из плейлиста: первое уже скачано («Уже есть в папке»), второе скачалось ({texts[1:3]})")
check(texts[3][1] == "Сайт не отдал видео. Проверь, что оно открывается в браузере.", "403 — понятная причина")
check(texts[4][1].startswith("Видео защищено от копирования"), "DRM — не качаем и говорим почему")
check(near(state_ink(rows()[0]), w.colors["keep"]), f"«Готово» — зелёным ({state_ink(rows()[0])})")
check(near(state_ink(rows()[3]), w.colors["danger"]), f"причина — красным ({state_ink(rows()[3])})")
check("Скачано: 2" in d.step_text.text() and "не получилось: 2" in d.step_text.text(),
      f"итог: сколько скачано и сколько нет ({d.step_text.text()})")
files = sorted(os.listdir(cfg["dl_folder"]))
check(files == ["Клип ok [ok].mp4", "Клип playlist [playlist].mp4"], f"в папке ровно скачанное ({files})")
shot("qt_dl_done.png")

# картинки, кнопки в строках, меню
check(wait(lambda: all(not rows()[i].icon(0).isNull() for i in (0, 1, 2)), 20),
      "у скачанного видео — кадр в строке, и у второй строки с тем же файлом тоже")
check(rows()[3].icon(0).isNull(), "у не скачанного — просто значок")
box = d.tree.visualItemRect(rows()[0])
img = d.tree.viewport().grab(box).toImage()
seen_colors = {img.pixelColor(x, y).name() for x in range(12, 108, 6) for y in range(16, 68, 6)}
check(len(seen_colors) > 6, f"кадр и правда нарисован ({len(seen_colors)} цветов)")
check(not row_problems(), f"кнопки строк на месте: {row_problems()}")
shot("qt_dl_rows.png")
hot = press(rows()[0], "show")
check(revealed == [os.path.join(cfg["dl_folder"], "Клип ok [ok].mp4")] and hot[1] == "show",
      f"«Показать» — файл в папке, кнопка под мышью подсвечена ({revealed}, {hot})")
check(not rows()[0].isSelected(), "щелчок по кнопке строку не выделяет")
press(rows()[3], "again")
check(wait(lambda: not d.busy and rows()[3].text(3).startswith("Сайт не отдал"), 30), "«Ещё раз» — попробовали снова")
check(not d.btn_stop.isVisible() and not d.bar.isVisible() and d.btn_all.isVisible() and d.btn_clear.isVisible(),
      "закончилось — вместо «Остановить всё» «Всё скачанное» и «Очистить список»")
menu = [a.text() for a in d.row_menu(item_of(rows()[0])).actions() if a.text()]
check(menu == ["Открыть", "Показать в папке", "Сжать", "Конвертировать", "Убрать метаданные", "Убрать из списка",
               "Скопировать ссылку"], f"под «⋯» — что сделать с файлом: {menu}")
check("Сжать" not in [a.text() for a in d.row_menu(item_of(rows()[3])).actions()], "у не скачанного сжимать не предлагаем")
rows()[0].setSelected(True)
rows()[3].setSelected(True)                     # не скачанное — не уходит
pump(0.1)
next(a for a in d.row_menu(item_of(rows()[0])).actions() if a.text() == "Сжать").trigger()
pump(0.3)
check(w.tabs.currentWidget() is w.compress, "«Сжать» открывает вкладку «Сжатие»")
check(list(w.compress.drop_files or []) == [os.path.join(cfg["dl_folder"], "Клип ok [ok].mp4")],
      f"туда ушёл только скачанный файл ({w.compress.drop_files})")
w.tabs.setCurrentWidget(d)

# «Только звук»: качество кадра прячется, видео рядом не пропадает
d.what_btns["audio:mp3"].click()
pump(0.1)
check(d.what_btn.text() == "Только звук, MP3" and (cfg["dl_kind"], cfg["dl_audio"]) == ("audio", "mp3"),
      f"звук — тем же списком ({d.what_btn.text()})")
d.links.setPlainText("https://example.com/v/ok")
d.start()
check(wait(lambda: not d.busy, 60), "звук скачался")
check(rows()[-1].text(1) == "MP3" and rows()[-1].text(3) == "Готово", f"строка звука ({rows()[-1].text(1)}, "
      f"{rows()[-1].text(3)})")
files = sorted(os.listdir(cfg["dl_folder"]))
check("Клип ok [ok].mp4" in files and "Клип ok [ok].mp3" in files, f"видео осталось рядом со звуком ({files})")
check(rows()[-1].icon(0).isNull(), "у песни — нотка вместо кадра")
d.what_btns["video:best"].click()

# остановка: строка «Остановлено», процесс не висит
os.environ["FAKE_CHILD_PID"] = os.path.join(root, "child.pid")
d.links.setPlainText("https://example.com/v/slow\nhttps://example.com/v/ok")
d.start()
check(wait(lambda: any(r.text(3).startswith("10 %") for r in rows()), 30), "ход видно в строке («10 % · …»)")
slow = next(r for r in rows() if r.text(3).startswith("10 %"))
check("осталось" in slow.text(3) and "/с" in slow.text(3), f"в ходе — скорость и сколько осталось ({slow.text(3)})")
shot("qt_dl_work.png")
press(rows()[-1], "drop")                        # крестик у ждущего — из очереди
check(len(d.queue) == len(rows()) and rows()[-1] is slow and d.busy, "крестик у ждущего убрал его, остальное идёт")
d.links.setPlainText("https://example.com/v/ok")
d.start()
press(slow, "drop")                              # крестик у того, что скачивается, — остановить только его
check(wait(lambda: not d.busy, 30) and slow.text(3) == "Остановлено" and rows()[-1].text(3) == "Уже есть в папке",
      f"остановлено только оно, следующее дошло ({slow.text(3)}, {rows()[-1].text(3)})")
d.links.setPlainText("https://example.com/v/slow\nhttps://example.com/v/ok")
d.start()
check(wait(lambda: any(r.text(3).startswith("10 %") for r in rows()), 30), "снова идёт")
d.stop()
check(wait(lambda: not d.busy, 30), "«Остановить» останавливает")
check(rows()[-2].text(3) == "Остановлено" and rows()[-1].text(3) == "Остановлено",
      f"и текущее, и ждавшее — «Остановлено» ({rows()[-2].text(3)}, {rows()[-1].text(3)})")
d.retry([rows()[-1].data(0, download_page.ITEM_ROLE)])
check(wait(lambda: not d.busy and rows()[-1].text(3) == "Уже есть в папке", 30), "«Скачать ещё раз» — снова в работу")

# «Очистить список» — уходит всё, файлы остаются
d.clear_list()
check(d.tree.topLevelItemCount() == 0 and d.at_start and d.art.isVisible(), "список очищен — снова начало")
check(len(os.listdir(cfg["dl_folder"])) == 3, "файлы в папке остались")

check(not any(k == "agree" for k, t in answers), "условие показано один раз")

# окно минимального размера
w.resize(w.minimumWidth(), w.minimumHeight())
pump(0.6)
check(d.minimumSizeHint().height() <= d.height(), f"вкладка влезает в окно минимального размера "
      f"({d.minimumSizeHint().height()} ≤ {d.height()})")
d.links.setPlainText("https://example.com/v/ok\nhttps://example.com/v/forbid_always\nhttps://example.com/v/drm")
d.start()
check(wait(lambda: not d.busy, 30), "в малом окне качается")
pump(0.3)
check(not row_problems(), f"и в малом окне кнопки строк на месте: {row_problems()}")
probs = layout_problems()
check(not probs, f"в окне минимального размера ничего не сплющено и не обрезано {probs}")
shot("qt_dl_min.png")

check(not slot_errors, f"ошибок в обработчиках нет ({len(slot_errors)})")
print("\nИТОГ:", "всё хорошо" if not fails else f"проблем: {len(fails)}")
for f in fails:
    print("  -", f)
w.quitting = True
w.close()
sys.exit(1 if fails else 0)
