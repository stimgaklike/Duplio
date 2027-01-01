"""Английский интерфейс: ни одной строки с русскими буквами нигде в окне, диалогах и подсказках.

Запуск: python tests/e2e_english.py [папка_для_снимков]
"""

import atexit
import os
import re
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import i18n  # noqa: E402
import settings  # noqa: E402

i18n.set_lang("en")
tmp_cfg = tempfile.mkdtemp(prefix="dup_cfg_")
atexit.register(shutil.rmtree, tmp_cfg, True)          # убрать и при обрыве прогона
settings.DIR, settings.PATH = tmp_cfg, os.path.join(tmp_cfg, "settings.json")

from PySide6.QtWidgets import (QAbstractButton, QApplication, QComboBox, QLabel, QLineEdit, QMenu,  # noqa: E402
                               QPlainTextEdit, QTabBar, QTreeWidget, QWidget)

import app  # noqa: E402
from PySide6.QtWidgets import QTextBrowser  # noqa: E402
import e2e_isolate  # noqa: E402,F401  — рабочие папки всех вкладок временные
import dlcore  # noqa: E402
import dups_page  # noqa: E402
import phone_page  # noqa: E402
import phonecore  # noqa: E402
import ui_util  # noqa: E402
import updater  # noqa: E402

CYR = re.compile("[А-Яа-яЁё]")
ALLOWED = {"Русский"}       # название языка пишут на нём самом — чтобы найти свой язык в чужом интерфейсе
# названия роликов с «сайта» (fake_ytdlp.py) — данные, а не надписи программы
ALLOWED |= {"Первое", "Второе"} | {"Клип " + k for k in ("ok", "playlist", "js", "forbid_always")}
shots = sys.argv[1] if len(sys.argv) > 1 else tempfile.gettempdir()
root = tempfile.mkdtemp(prefix="dup_en_")
atexit.register(shutil.rmtree, root, True)          # убрать и при обрыве прогона
said = []
ui_util.ask_yes_no = lambda parent, text, **k: said.append(text) or True
ui_util.ask_agree = lambda parent, title, text, check, yes: said.extend([title, text, check, yes]) or True
ui_util.info = lambda parent, text: said.append(text)
ui_util.warn = lambda parent, text: said.append(text)
ui_util.reveal = lambda path: None                        # не открывать настоящий Проводник
ui_util.open_file = lambda path: None


def put(rel, data):
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(data)
    return p


data = os.urandom(300_000)
put("a/photo.jpg", data)
put("b/photo copy.jpg", data)
put("c/clip.mp4", data[:200_000])
put("d/clip2.mp4", data[:200_000])

qapp = QApplication(sys.argv)
cfg = settings.load()
cfg["lang"] = "en"
w = app.MainWindow(cfg)
w.setMinimumSize(1040 + app.Rail.W, 700)      # как на обычном экране: у offscreen он всего 800 точек
w.resize(1420, 880)
w.show()
p = w.dups
found = {}


def pump(sec=0.3):
    t = time.time()
    while time.time() - t < sec:
        qapp.processEvents()
        time.sleep(0.01)


def scan_widgets(where):
    for wd in [w] + w.findChildren(QWidget) + [x for x in QApplication.topLevelWidgets() if x is not w]:
        texts = [wd.toolTip(), wd.windowTitle() if wd.isWindow() else ""]
        if isinstance(wd, (QLabel, QAbstractButton)):
            texts.append(wd.text())
        if isinstance(wd, QAbstractButton) and re.search(r"&(?!&)", wd.text()):
            found.setdefault(wd.text() + "  ← одиночный & на кнопке Qt съест", where)
        if isinstance(wd, (QLineEdit, QPlainTextEdit)):
            texts.append(wd.placeholderText())
        texts.append(wd.property(ui_util.WHY) or "")       # почему недоступно — тоже видно человеку
        if isinstance(wd, QComboBox):
            texts += [wd.itemText(i) for i in range(wd.count())]
        if isinstance(wd, QMenu):
            texts += [a.text() for a in wd.actions()]
        if isinstance(wd, QTabBar):
            texts += [wd.tabText(i) for i in range(wd.count())]
        if isinstance(wd, QTreeWidget):
            texts += [wd.headerItem().text(i) for i in range(wd.columnCount())]
            for i in range(wd.topLevelItemCount()):
                top = wd.topLevelItem(i)
                texts += [top.text(c) for c in range(wd.columnCount())] + \
                    [top.toolTip(c) for c in range(wd.columnCount())]
                for j in range(top.childCount()):
                    ch = top.child(j)
                    texts += [ch.text(c) for c in range(wd.columnCount())] + [ch.toolTip(0)]
        for t in texts:
            if t and CYR.search(t) and t not in ALLOWED:
                found.setdefault(t, where)


pump(0.5)
scan_widgets("старт")
p.chips["other"].setChecked(True)          # подсказка про «остальные файлы»
pump()
scan_widgets("подсказка «остальные»")
p.chips["other"].setChecked(False)
p.folder.setText(root)
p.start_scan()
t0 = time.time()
while p.busy and time.time() - t0 < 30:
    pump(0.05)
pump(1.5)
scan_widgets("после поиска")
w.grab().save(os.path.join(shots, "en_dups.png"))
p.tree.setCurrentItem(p.items[p.groups[0][0].path])
pump(1)
scan_widgets("сравнение")
ql = dups_page.QuickLook(p, p.groups[0], 0)
ql.show()
pump(0.4)
scan_widgets("быстрый просмотр")
ql.close()
first = p.groups[0]
p.toggle_file(first[1])
p.toggle_file(first[0])
p.toggle_file(first[1])                    # последняя копия — предупреждение
p._show_progress(1, "Ищу файлы", 10, 0, "files")
p.busy = True
p._show_progress(3, "Сверяю содержимое целиком", 5, 10, "bytes")
p.busy = False
scan_widgets("ход поиска")
p.delete_marked()
pump()
scan_widgets("после удаления")
# ---- «Сжатие»: оба режима, сравнение крупно, несжатые, замена, трей, выход
import compcore  # noqa: E402
import compress_page  # noqa: E402
from test_compcore import make_video, photo, save_jpeg  # noqa: E402

compcore.WORK = tempfile.mkdtemp(prefix="dup_en_work_")

atexit.register(shutil.rmtree, compcore.WORK, True)          # убрать и при обрыве прогона
croot = tempfile.mkdtemp(prefix="dup_en_cmp_")
atexit.register(shutil.rmtree, croot, True)          # убрать и при обрыве прогона
save_jpeg(photo(noise=0), os.path.join(croot, "a.jpg"), quality=97)
save_jpeg(photo(400, 300, seed=3), os.path.join(croot, "low.jpg"), quality=80)
make_video(os.path.join(croot, "v.mp4"), seconds=1, extra=("-b:v", "6M"))
c = w.compress
w.tabs.setCurrentWidget(c)
tray_said = []
w.tray.showMessage = lambda title, text, *a: tray_said.extend([title, text])
for mode in ("lossless", "visual"):
    c.mode_btns[mode].click()
    pump(0.2)
    scan_widgets(f"сжатие: режим {mode}")
    c.folder.setText(croot)
    c.start()
    c.busy = True
    c._show_progress(0, 0, 0, 3, "")
    scan_widgets("сжатие: обход папок")
    t0 = time.time()
    while c.busy and time.time() - t0 < 60:
        pump(0.05)
    pump(1.5)
    scan_widgets(f"сжатие: готово ({mode})")
    if c.ready:
        c.tree.setCurrentItem(c.items[c.ready[-1].path])
        pump(1)
        scan_widgets("сжатие: было → стало")
        dlg = compress_page.CompareDialog(c, c.ready, len(c.ready) - 1)
        dlg.show()
        pump(0.4)
        scan_widgets("сжатие: сравнение крупно")
        dlg.close()
    if c.skipped:
        c.show_skipped()
    c.busy = True
    c._show_progress(50, 100, 1, 3, "v.mp4")
    c._update_summary()
    scan_widgets("сжатие: ход")
    c.busy = False
    for note in filter(None, [w.busy_note()]):
        said.extend(x for x in note if isinstance(x, str))
# Перетаскивание: подсказки поверх окна и «Выбрано: …» во «Сжатии».
for tab, items in ((c, [os.path.join(croot, "a.jpg"), os.path.join(croot, "v.mp4")]), (c, [croot]),
                   (w.dups, [os.path.join(croot, "a.jpg")]), (w.settings, [croot, os.path.join(croot, "a.jpg")])):
    w.tabs.setCurrentWidget(tab)
    page, title, sub = w.drop_plan(items)
    said.extend([title, sub])
c.use_files([os.path.join(croot, "a.jpg"), croot])
w.tabs.setCurrentWidget(c)
pump(0.2)
scan_widgets("сжатие: перетащенные файлы")
c.busy = True
said.extend(w.drop_plan([croot])[1:])
c.busy = False
c.use_files(None)
w.hide()                                   # уведомление в трее — только когда окна не видно
w._compress_finished(2, 1000)
w._compress_finished(0, 0)
w.show()
check_tray = len(tray_said) == 4
c.replace_marked()
pump()
scan_widgets("сжатие: после замены")
if not check_tray:
    found.setdefault(f"уведомления трея не пришли: {tray_said}", "трей")
for t in tray_said:
    if CYR.search(t):
        found.setdefault(t, "трей")
# ---- «Метаданные»: проверка, наборы, «было → стало», копии, замена, ход, перетаскивание
import dupcore  # noqa: E402
import metacore  # noqa: E402
from test_metacore import make_video as meta_video, phone_jpeg  # noqa: E402

metacore.WORK = tempfile.mkdtemp(prefix="dup_en_meta_work_")
atexit.register(shutil.rmtree, metacore.WORK, True)
mroot = tempfile.mkdtemp(prefix="dup_en_meta_")
atexit.register(shutil.rmtree, mroot, True)
atexit.register(shutil.rmtree, mroot + " — without metadata", True)     # сюда «Метаданные» кладут копии
os.makedirs(os.path.join(mroot, "trip"))
phone_jpeg(os.path.join(mroot, "trip", "a.jpg"))
phone_jpeg(os.path.join(mroot, "b.jpg"))
meta_video(os.path.join(mroot, "trip", "v.mp4"), "-movflags", "use_metadata_tags")
with open(os.path.join(mroot, "broken.jpg"), "wb") as f:
    f.write(b"\xff\xd8\xff\xe0 not a picture")
mbin = tempfile.mkdtemp(prefix="dup_en_meta_bin_")
atexit.register(shutil.rmtree, mbin, True)
dupcore.to_recycle_bin = lambda paths, hwnd=None, **k: ([shutil.move(x, mbin) and x for x in paths], [])
mp = w.meta
w.tabs.setCurrentWidget(mp)
pump(0.2)
scan_widgets("метаданные: старт")
for key in ("place", "custom", "all"):
    mp.preset_btns[key].click()
    pump(0.1)
    scan_widgets(f"метаданные: набор {key}")
mp.folder.setText(mroot)
mp.start()
mp._show_progress("scan", 0, 3, "")
scan_widgets("метаданные: обход папок")
t0 = time.time()
while mp.busy and time.time() - t0 < 60:
    pump(0.05)
pump(0.5)
scan_widgets("метаданные: прочитано")
for key in ("place", "all"):
    for c in mp.checks.values():
        c.isChecked() and c.click()
    pump(0.1)
    scan_widgets("метаданные: ничего не выбрано")
    mp.preset_btns[key].click()
for it in mp.shown:
    mp.tree.setCurrentItem(mp.tree_items[it.path])
    pump(0.3)
    scan_widgets("метаданные: было → стало")
mp.show_skipped()
mp.busy = True
for step in ("scan", "clean", "replace", "copies"):
    mp._show_progress(step, 1, 3, "a.jpg")
    scan_widgets(f"метаданные: ход {step}")
for note in filter(None, [w.busy_note()]):
    said.extend(x for x in note if isinstance(x, str))
said.extend(w.drop_plan([mroot])[1:])
mp.busy = False
for items in ([mroot], [os.path.join(mroot, "b.jpg"), mroot]):
    page, title, sub = w.drop_plan(items)
    said.extend([title, sub])
mp.preset_btns["place"].click()
mp.output_btns["copies"].click()
pump(0.2)
scan_widgets("метаданные: копии")
mp.run_marked()
t0 = time.time()
while mp.busy and time.time() - t0 < 60:
    pump(0.05)
pump(0.3)
mp.output_btns["replace"].click()
mp.preset_btns["all"].click()
mp.run_marked()
t0 = time.time()
while mp.busy and time.time() - t0 < 60:
    pump(0.05)
pump(0.3)
scan_widgets("метаданные: после замены")
mp.copies.setText("")
mp.output_btns["copies"].click()
mp.copies.setText("")
mp.run_marked()                              # без папки — предупреждение
w.grab().save(os.path.join(shots, "en_meta.png"))
# ---- «Конвертация»: подготовка, было → станет, пропущенные, сравнение крупно, замена, перетаскивание, трей
import convcore  # noqa: E402
from test_convcore import iphone_mov  # noqa: E402

convcore.WORK = tempfile.mkdtemp(prefix="dup_en_conv_work_")
atexit.register(shutil.rmtree, convcore.WORK, True)
vroot = tempfile.mkdtemp(prefix="dup_en_conv_")
atexit.register(shutil.rmtree, vroot, True)
iphone_mov(os.path.join(vroot, "IMG_1.MOV"))
iphone_mov(os.path.join(vroot, "live.MOV"), keys=[(convcore.LIVE_KEY, "1")])
iphone_mov(os.path.join(vroot, "mj.mov"), video=("-c:v", "mjpeg"))
cv = w.convert
w.tabs.setCurrentWidget(cv)
pump(0.2)
scan_widgets("конвертация: старт")
cv.use_folder(vroot)                         # «Подобрать для каждого» — группы
t0 = time.time()
while cv.surveying and time.time() - t0 < 30:
    pump(0.05)
pump(0.5)
scan_widgets("конвертация: группы")
cv.group_boxes[cv.survey.groups[0].kind][0].setCurrentIndex(1)
pump(0.1)
scan_widgets("конвертация: группы, другой выбор")
cv.preset_btns["keep"].click()               # дальше — набор «Как есть»
cv.start()
cv._show_progress(0, 0, 0, 3, "")
scan_widgets("конвертация: обход папок")
for note in filter(None, [w.busy_note()]):
    said.extend(x for x in note if isinstance(x, str))
t0 = time.time()
while cv.busy and time.time() - t0 < 60:
    pump(0.05)
pump(1)
scan_widgets("конвертация: готово")
cv.tree.setCurrentItem(cv.items[cv.ready[0].path])
pump(1)
scan_widgets("конвертация: было → станет")
dlg = compress_page.CompareDialog(cv, cv.ready, 0)
dlg.show()
pump(0.4)
scan_widgets("конвертация: сравнение крупно")
dlg.close()
cv.show_skipped()
cv.busy = True
cv._show_progress(50, 100, 1, 3, "IMG_1.MOV")
cv._update_summary()
scan_widgets("конвертация: ход")
said.extend(w.drop_plan([vroot])[1:])
cv.busy = False
for note in filter(None, [w.busy_note()]):
    said.extend(x for x in note if isinstance(x, str))
for items in ([vroot], [os.path.join(vroot, "IMG_1.MOV"), vroot]):
    said.extend(w.drop_plan(items)[1:])
w.hide()
w._convert_finished(1, 0)
w._convert_finished(0, 0)
w.show()
cv.replace_marked()
pump()
scan_widgets("конвертация: после замены")
w.grab().save(os.path.join(shots, "en_convert.png"))
for t in tray_said:
    if CYR.search(t):
        found.setdefault(t, "трей")
# «Скачать»: поддельный yt-dlp, строки во всех состояниях, итог, причины, «идёт скачивание» при выходе
dlcore.COMMAND = [sys.executable, os.path.join(os.path.dirname(__file__), "fake_ytdlp.py")]
dlcore.TOOLS = os.path.join(root, "tools")
dl = w.download
dl.set_folder(os.path.join(root, "dl"))
cfg["dl_checked"] = time.time()
agree = ui_util.agree_dialog(w, "", "", "", "")          # подсказка у недоступной кнопки — тоже перевод
said.append(agree[2].property(ui_util.WHY))
agree[0].deleteLater()
w.tabs.setCurrentWidget(dl)
dl.links.setPlainText("https://example.com/v/ok\nhttps://example.com/v/playlist\nhttps://example.com/v/drm\n"
                      "https://example.com/v/js\nhttps://example.com/v/forbid_always")
dl.start()
pump(0.2)
scan_widgets("скачать: идёт")
said.extend(x for x in (w.busy_note() or ()) if isinstance(x, str))
t0 = time.time()
while dl.busy and time.time() - t0 < 60:
    pump(0.1)
for st in ("wait", "look", "work", "had", "stopped"):
    said.append(dl.state_text(dlcore.Item("https://x", state=st, stage="process" if st == "work" else "")))
said.append(dl.state_text(dlcore.Item("https://x", state="work", stage="download", percent=40, speed=1e6, eta=70)))
dl.tree.topLevelItem(0).setSelected(True)
for st in ("wait", "work", "done", "failed"):
    it = dlcore.Item("https://x", state=st, path=sys.executable)
    for signed in (False, True):
        ask = dlcore.Item("https://x", state="failed", need="vk", signed=signed)
        said.extend(x for b in dl.row_look.buttons(ask) for x in (b[1], b[3]))
    said.append(dl.state_text(dlcore.Item("https://x", state="work", stage="pause")))
    dl._fill_sites()
    said.extend(x.text() for x in dl.sites_popup.findChildren(QLabel) + dl.sites_popup.findChildren(QAbstractButton))
    said.extend(x for b in dl.row_look.buttons(it) for x in (b[1], b[3]))
    said.extend(a.text() for a in dl.row_menu(it).actions())
said.append(dl.folder_btn.toolTip().split("\n")[0])
dl.what_btns["audio:mp3"].click()
pump(0.2)
scan_widgets("скачать: готово")
w.grab().save(os.path.join(shots, "en_download.png"))
dl.what_btns["video:best"].click()
# «С телефона»: выключен, включён, нет сети, ход, итог, вопросы
ph = w.phone
w.tabs.setCurrentWidget(ph)
pump(0.2)
scan_widgets("с телефона: выключен")
ph.set_folder(os.path.join(root, "phone"))
ph.btn_more.click()
pump(0.2)
scan_widgets("с телефона: настройки приёма")
ph.more.hide()
phonecore.Receiver.start.__defaults__ = (18785,)         # не порт настоящего приёма
phone_page.lan_address = lambda: ""
ph.toggle()
scan_widgets("с телефона: нет сети")
phone_page.lan_address = lambda: "127.0.0.1"
ph.turn_on()
pump(0.2)
scan_widgets("с телефона: код")
w.grab().save(os.path.join(shots, "en_phone.png"))
ph._phone_seen()
scan_widgets("с телефона: на связи")
ph.rc._begin("k", "b", 2)
ph._tick()
scan_widgets("с телефона: ход")
said.extend(x for x in (w.busy_note() or ()) if isinstance(x, str))
for some in ([{"id": "a", "name": "S24", "key": "k"}], [{"id": "a", "name": "S24", "key": "k"}, {"id": "b", "name": "S25", "key": "k"}]):
    ph.rc.phones = list(some)
    ph._show_code()
    said.extend(a.text() for a in ph.phones_menu().actions())
    said.append(ph.btn_phones.toolTip())
    scan_widgets("с телефона: телефон подключён")
    ph.link()
    scan_widgets("с телефона: ещё телефон")
    ph.link()
said.extend(a.text() for a in ph.folder_menu().actions()[-1:])
said.append(ph.folder_btn.toolTip().split("\n")[0])
ph.forget()
ph.toggle()
ph._got(put("phone/photo.jpg", b"1"), 1)
ph._flush()
ph._done(1, 1, 2)
scan_widgets("с телефона: список")
ph._done(1, 1, 1)
# галерея телефона: пусто, снимки, выбрано, крупно, без связи
gal, now_ms = ph.gallery, int(time.time() * 1000)
ph.rc.phones = [{"id": "00112233445566ff", "name": "S24", "secret": "ab" * 32}]
ph._tell = gal.say = lambda msg: True
ph.rc.live.about = lambda p: {"can": ["gallery"], "on": True}
ph._linked("00112233445566ff")
ph.show_view("gallery")
pump(0.2)
scan_widgets("галерея: спрашиваю")
gal._listed((gal.phone, {"access": 0, "all": []}))
scan_widgets("галерея: нет доступа")
gal._listed((gal.phone, {"access": 2, "all": []}))
scan_widgets("галерея: пусто")
for access in (1, 2):
    gal._listed((gal.phone, {"access": access, "all": [[i, i % 2, now_ms - i * 86_400_000, 5, now_ms, f"{i}.jpg", 5000, ["Camera", "Screenshots", ""][i % 3]] for i in range(1, 9)]}))
    scan_widgets("галерея: снимки")
said.extend(gal.model.data(gal.model.index_of(i), 3) for i in (1, 2, 6))        # 3 — подсказка
gal.view.selectionModel().select(gal.model.index_of(2), gal.view.selectionModel().SelectionFlag.Select)
scan_widgets("галерея: выбрано")
gal.here = {2: sys.executable}
said.extend(a.text() for row in (0, 1) for a in gal.row_menu(row).actions())
gal._sync()
scan_widgets("галерея: уже здесь")
gal.can_trash = True
for q in (False, True):
    gal.quiet = lambda q=q: q
    said.extend(gal.trash_text(x) for x in (gal.model.items[:1], gal.model.items[1:2], gal.model.items[:3]))
said.extend(a.text() for a in gal.row_menu(0).actions())
gal.trashing = 2
for what in ("asked", "no", "never", "done"):
    gal._trash_said(what)
    gal.trashing = 2
    said.append(gal.said)
gal._say("")
for key in ("video", "new", "all"):
    gal.filters[key].click()
    scan_widgets("галерея: " + key)
said.extend(b.text() for b in gal.filters.values())
said.extend(r[1] for r in ph.places.rows if r)
ph.open_place(("album", "Screenshots"))
scan_widgets("галерея: альбом")
ph.open_place("files")
scan_widgets("галерея: принятое")
ph.open_place("all")
gal.can_trash = False
said.append(gal.why_no_trash())
gal.asked = {1}
for gal.can_stop in (True, False):
    gal._sync()
    scan_widgets("галерея: забираю")
    said.append(gal.btn_cancel.property(ui_util.WHY) or "")
gal.asked = set()
gal.set_online(False)
scan_widgets("галерея: телефон не на связи")
del ph.rc.live.about
ph.show_view("files")
ph.grid.item(0).setSelected(True)
said.extend(a.text() for a in ph.do_menu().actions())
scan_widgets("с телефона: выбрано")
ph.clear_list()
scan_widgets("с телефона: итог")
w.hide()
w._phone_finished(1, 1, root)
w.show()
for t in tray_said:
    if CYR.search(t):
        found.setdefault(t, "трей")
said.append(phone_page.default_folder().rsplit(os.sep, 1)[1])
for page in (w.compress, w.convert, w.meta, w.settings):
    w.tabs.setCurrentWidget(page)
    pump(0.3)
    scan_widgets(page.__class__.__name__)
said.append(w.settings.stored_text().replace(os.path.expanduser("~"), ""))
for key in w.settings.load_btns:
    w.settings.load_btns[key].click()
    said.append(w.settings.load_text.text())
for pg in (w.compress, w.convert, w.meta):
    for done in (0, 1):
        said.extend(pg.recent_text({"path": "x", "when": 1, "n": n, "size": 5, "done": done}) for n in (0, 3))
    w.tabs.setCurrentWidget(pg)
    pg.pages.setCurrentIndex(0)
    pump(0.2)
    scan_widgets(f"начало: {type(pg).__name__}")
    w.grab().save(os.path.join(shots, f"en_begin_{type(pg).__name__}.png"))
w.tabs.setCurrentWidget(w.settings)
w.settings._lang_picked("ru")
w.settings.set_update_status(i18n.tr("Установлена последняя версия."))
pump()
scan_widgets("настройки: язык и обновления")
w.grab().save(os.path.join(shots, "en_settings.png"))
fake = updater.Update("9.9.9", "- Faster scan", "file:///nonexistent", 1, "", "")
w._update_found(fake)
fake.notes = "Что нового\n\n---\n\nWhat is new"            # текст выпуска на двух языках — показать только свой
dlg = app.UpdateDialog(w, fake)
shown = dlg.findChild(QTextBrowser, "notes").toPlainText().strip()
if shown != "What is new":
    found.setdefault(shown, "что нового")
dlg.show()
dlg._progress(5, 10)
dlg._downloaded("x")
pump(0.3)
scan_widgets("обновление")
dlg.close()
w._scan_finished(3, 1000)
for t in said:
    if CYR.search(t):
        found.setdefault(t, "диалог")

w.quit_app()
shutil.rmtree(root, ignore_errors=True)
shutil.rmtree(croot, ignore_errors=True)
shutil.rmtree(tmp_cfg, ignore_errors=True)
if found:
    print(f"FAIL русские строки в английском интерфейсе: {len(found)}")
    for t, where in found.items():
        print(f"   [{where}] {t!r}")
else:
    print("OK   в английском интерфейсе нет ни одной русской строки")
print("ИТОГ:", "всё прошло" if not found else "провалов 1")
sys.exit(1 if found else 0)
