"""Вкладка «С телефона» целиком: включить приём, QR-код, приём пачки, список, уведомление из трея, передача
в «Сжатие», новый код, смена адреса, выход посреди приёма, окно минимального размера.

Запуск: python tests/e2e_phone.py [папка_для_снимков] [light|dark]
Телефон — сам тест (запросы на 127.0.0.1). Настройки и все папки — временные, рабочий стол не трогается.
"""

import atexit
import http.client
import os
import shutil
import socket
import sys
import tempfile
import threading
import time
from urllib.parse import quote

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import settings  # noqa: E402

tmp_cfg = tempfile.mkdtemp(prefix="dup_cfg_")
atexit.register(shutil.rmtree, tmp_cfg, True)
settings.DIR, settings.PATH = tmp_cfg, os.path.join(tmp_cfg, "settings.json")

from PySide6.QtWidgets import QApplication, QLabel, QLineEdit, QPushButton  # noqa: E402

qapp = QApplication(sys.argv)

import app  # noqa: E402
import e2e_isolate  # noqa: E402,F401  — рабочие папки всех вкладок временные
import phone_page  # noqa: E402
import phonecore  # noqa: E402
import qrcore  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402
import ui_util  # noqa: E402

shots = sys.argv[1] if len(sys.argv) > 1 else tempfile.gettempdir()
mode = sys.argv[2] if len(sys.argv) > 2 else "system"
root = tempfile.mkdtemp(prefix="dup_phone_e2e_")
atexit.register(shutil.rmtree, root, True)
phonecore.PORT = 18765                         # не мешать настоящему приёму владельца
phonecore.Receiver.start.__defaults__ = (18765,)
address = ["127.0.0.1"]
phone_page.lan_address = lambda: address[0]
answers, opened, yes = [], [], [True]
ui_util.ask_yes_no = lambda parent, text, **k: answers.append(text) or yes[0]
ui_util.warn = lambda parent, text: answers.append(text)
ui_util.open_file = opened.append
slot_errors = []
sys.excepthook = lambda *exc: (slot_errors.append(exc), sys.__excepthook__(*exc))

cfg = settings.load()
cfg["theme"] = mode
to = os.path.join(root, "С телефона")
cfg["phone_folder"] = to
w = app.MainWindow(cfg)
w.show()
d = w.phone
w.tabs.setCurrentWidget(d)
notes = []
w.tray.showMessage = lambda title, text, *a: notes.append((title, text))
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


def wait(cond, sec=15):
    t = time.time()
    while not cond() and time.time() - t < sec:
        pump(0.05)
    return cond()


def shot(name):
    pump(0.4)
    w.grab().save(os.path.join(shots, name))


def put(name, body, batch, total):
    c = http.client.HTTPConnection("127.0.0.1", d.rc.port, timeout=20)
    c.request("PUT", "/" + d.rc.token, body, {"X-Name": quote(name), "X-Batch": batch, "X-Total": str(total)})
    code = c.getresponse().status
    c.close()
    return code


def phone(names, batch, total=None):
    t = threading.Thread(target=lambda: [put(n, os.urandom(200_000), batch, total or len(names)) for n in names])
    t.start()
    return t


def half():
    s = socket.create_connection(("127.0.0.1", d.rc.port))
    s.sendall(f"PUT /{d.rc.token} HTTP/1.1\r\nContent-Length: 999999\r\nX-Name: cut.jpg\r\nX-Batch: h\r\n\r\n".encode() + b"x" * 500)
    return s


def problems():
    bad = []
    if d.minimumSizeHint().height() > d.height():
        bad.append(f"вкладка просит {d.minimumSizeHint().height()} из {d.height()}")
    for x in d.findChildren(QLabel):
        if x.isVisible() and x.text() and x.wordWrap() and x.height() + 1 < x.heightForWidth(x.width()):
            bad.append(f"обрезан текст «{x.text()[:25]}»")
    for x in d.findChildren(QPushButton) + d.findChildren(QLineEdit):
        if x.isVisible():
            hint = x.sizeHint() if isinstance(x, QPushButton) else x.minimumSizeHint()
            if x.height() + 1 < hint.height() or isinstance(x, QPushButton) and x.width() + 1 < hint.width():
                bad.append(f"сжата «{x.text()[:25]}»")
    return bad


def closed():
    with socket.socket() as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", 18765)) != 0


def qr_on_screen():
    """Код с настоящих точек экрана."""
    img = d.qr.grab().toImage()
    n = qrcore.N + 8
    step = img.width() / n
    return ["".join("1" if img.pixelColor(int((x + 4.5) * step), int((y + 4.5) * step)).lightness() < 128 else "0"
                    for x in range(qrcore.N)) for y in range(qrcore.N)]


pump()
check(not d.rc.on and closed(), "сразу приём выключен: порт закрыт")
check(not os.path.exists(to), "папка без спроса не создаётся")
check(not d.qr.isVisible() and d.btn_on.text() == "Включить приём", "видно, что приём выключен")
check(not problems(), f"раскладка до включения {problems()}")
shot("phone_1_off.png")
d.btn_on.click()
pump()
check(d.rc.on and not closed(), "кнопка включила приём")
check(phonecore.TOKEN.fullmatch(settings.load()["phone_token"]) and settings.load()["phone_on"], "код и включение сохранены")
check(qr_on_screen() == qrcore.matrix(d.rc.url), "QR-код на экране — ровно адрес приёма")
check(not problems(), f"раскладка с QR-кодом {problems()}")
shot("phone_2_qr.png")

s = half()
check(wait(lambda: d.busy and "Принимаю 1 из 1" in d.step_text.text()), "ход виден")
check("приём с телефона" in w.busy_note()[1], "при выходе посреди приёма программа спросит")
yes[0] = False
d.btn_on.click()
check(d.rc.on and cfg["phone_on"], "«Продолжить приём» — ничего не выключено")
d._folder_edited()
address[0] = "127.0.0.2"
d._check_net()
check(d.rc.ip == "127.0.0.1", "посреди приёма адрес не меняется")
address[0] = "127.0.0.1"
yes[0] = True
s.close()
wait(lambda: not d.rc.state()[2])
d.rc._last -= 100
check(wait(lambda: not d.busy), "телефон пропал — приём пачки закончен")

names = [f"IMG_{i:03}.jpg" for i in range(30)]
t = phone(names, "one")
check(wait(lambda: d.tree.topLevelItemCount() == 30 and not d.busy), "30 файлов в списке")
t.join()
check(sorted(os.listdir(to)) == names, "и в папке, без лишнего")
check(d.step_text.text().startswith("Принято: 30"), d.step_text.text())
check(d.stack.currentIndex() == 1 and len(d.selected()) == 30, "список открыт, пришедшее выделено")
check(not notes, "окно на виду — уведомления нет")
check(not problems(), f"раскладка со списком {problems()}")
shot("phone_3_list.png")
pic = QImage(400, 300, QImage.Format_RGB32)
pic.fill(QColor("#d02020"))
pic.save(os.path.join(root, "red.jpg"))
with open(os.path.join(root, "red.jpg"), "rb") as f:
    red = f.read()
t = threading.Thread(target=lambda: (put("красная.jpg", red, "pic", 2), put("текст.txt", b"abc", "pic", 2)))
t.start()
wait(lambda: d.tree.topLevelItemCount() == 32 and not d.busy)
t.join()
check(wait(lambda: len(d.selected()) == 2), "новая пачка сменила прежнее выделение")


def icon_color(name):
    it = next(x for x in (d.tree.topLevelItem(i) for i in range(d.tree.topLevelItemCount())) if x.text(0) == name)
    r = d.tree.visualItemRect(it)
    img = d.tree.viewport().grab().toImage()
    k = img.devicePixelRatio()
    return img.pixelColor(int((r.left() + 4 + phone_page.PIC / 2) * k), int(r.center().y() * k))


d.tree.scrollToTop()
d.tree.clearSelection()
check(wait(lambda: icon_color("красная.jpg").red() > 180 and icon_color("красная.jpg").green() < 80), "превью фото — в строке")
check(wait(lambda: "текст" not in str([k for k in d.by_path])), "у прочих файлов — значок")
check(all(not d.tree.topLevelItem(i).icon(0).isNull() for i in range(32)), "место под превью есть у всех строк")
check({d.tree.visualItemRect(d.tree.topLevelItem(i)).height() for i in range(32)} == {phone_page.PIC + 8}, "строки одной высоты, превью влезает целиком")
shot("phone_5_thumbs.png")
d.tree.topLevelItem(0).setSelected(True)
d.tree.topLevelItem(1).setSelected(True)
urls = {os.path.normpath(u.toLocalFile()) for u in d.tree.mimeData(d.tree.selectedItems()).urls()}
check(urls == {os.path.join(to, "красная.jpg"), os.path.join(to, "текст.txt")}, "мышкой наружу уходят сами файлы")
check(d.tree.supportedDropActions() == phone_page.Qt.CopyAction, "только копия: перетаскивание не уносит файл")
for it in d.tree.findItems("IMG_", phone_page.Qt.MatchStartsWith):
    it.setSelected(True)
d.tree.topLevelItem(0).setSelected(False)
d.tree.topLevelItem(1).setSelected(False)
d.btn_to["compress"].click()
check(w.tabs.currentWidget() is w.compress and len(w.compress.drop_files or []) == 30, "«Сжать» — эти 30 файлов во вкладке «Сжатие»")
w.tabs.setCurrentWidget(d)

w.hide()
phone(["ночь.jpg"], "two").join()
check(wait(lambda: notes) and len(d.selected()) == 30 and "Файлов: 1" in notes[-1][1], f"из трея — уведомление {notes}")
w._tray_clicked()
check(opened == [to], "щелчок по уведомлению открывает папку")
w._scan_finished(0, 0)
w._tray_clicked()
check(opened == [to] and w.isVisible(), "щелчок по другому уведомлению открывает окно, а не папку")

w.tray_menu.aboutToShow.emit()
check(w.act_phone.isChecked(), "в меню трея приём отмечен")
old = d.rc.token
d.forget()
check(d.rc.on and d.rc.token != old and settings.load()["phone_token"] == d.rc.token, "«Отключить все телефоны» — новый код")
c = http.client.HTTPConnection("127.0.0.1", d.rc.port)
c.request("GET", f"/{old}/info")
check(c.getresponse().status == 404, "старый телефон больше не подключён")

d._show(0)
address[0] = "127.0.0.2"
d._check_net()
check(d.rc.on and d.rc.ip == "127.0.0.2" and "127.0.0.2" in d.address.text(), "адрес сменился — приём переехал, код новый")
address[0] = ""
d._check_net()
pump()
check(not d.rc.on and "Нет домашней сети" in d.how_title.text(), "нет сети — сказано на вкладке")
address[0] = "127.0.0.1"
d._check_net()
check(d.rc.on, "сеть вернулась — приём включился сам")

d.folder.setText("просто слово")
d._folder_edited()
check(d.rc.folder == to and "целиком" in answers[-1], "неполный путь не принимается")
other = os.path.join(root, "другая")
d.folder.setText(other)
d._folder_edited()
phone(["n.jpg"], "three").join()
check(os.listdir(other) == ["n.jpg"] and settings.load()["phone_folder"] == other, "новая папка — следующий файл уже там")
wait(lambda: not d.busy)
d._fill_recent()
check([a.text() for a in d.recent_menu.actions()][:2] == [other, to], "«Недавние»: нынешняя и прежняя папка")
c = http.client.HTTPConnection("127.0.0.1", d.rc.port)
c.request("POST", f"/{d.rc.token}/dest", '{"id": "%s"}' % phonecore.folder_id(to))
check(c.getresponse().status == 200 and wait(lambda: d.folder.text() == to), "папку сменили на телефоне — видно и здесь")
check(settings.load()["phone_folder"] == to and settings.load()["phone_folders"][:2] == [to, other], "и запомнилось")
d.recent_menu.actions()[0].trigger()
check(d.rc.folder == other == d.folder.text(), "папка из «Недавних» — одним щелчком")

w.resize(w.minimumSize())
for i in (0, 1):
    d._show(i)
    pump()
    check(not problems(), f"окно минимального размера, вид {i} {problems()}")
shot("phone_4_min.png")
start = time.perf_counter()
phone_page.phonecore.gateways()
check(time.perf_counter() - start < 0.05, "проверка сети не тормозит окно")
s = half()
wait(lambda: d.busy)
w.quit_app()
check(closed() and os.listdir(other) == ["n.jpg"], "выход: порт закрыт, недопринятое убрано")
check(not slot_errors, f"ошибок в окне нет {slot_errors}")
print("ИТОГ:", "всё хорошо" if not fails else f"провалов {len(fails)}")
sys.exit(1 if fails else 0)
