"""Вкладка «С телефона» целиком: включить приём, QR-код, приём пачки, список, уведомление из трея, передача
в «Сжатие», новый код, смена адреса, выход посреди приёма, окно минимального размера.

Запуск: python tests/e2e_phone.py [папка_для_снимков] [light|dark]
Телефон — сам тест (запросы на 127.0.0.1). Настройки и все папки — временные, рабочий стол не трогается.
"""

import atexit
import http.client
import json
import ssl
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

from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QLineEdit, QPushButton  # noqa: E402

qapp = QApplication(sys.argv)

from PySide6.QtCore import QPointF, QTimer  # noqa: E402
import app  # noqa: E402
from pair_dialog import PairArt  # noqa: E402
import e2e_isolate  # noqa: E402,F401  — рабочие папки всех вкладок временные
import phone_page  # noqa: E402
import phonecore  # noqa: E402
import qrcore  # noqa: E402
import securecore  # noqa: E402
from PySide6.QtGui import QColor, QImage, QMouseEvent  # noqa: E402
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
w.setMinimumSize(1040 + app.Rail.W, 700)      # как на обычном экране: у offscreen он всего 800 точек
w.resize(1420, 880)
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


linked = {}                       # номер и ключ телефона, как их помнит приложение


def tls():
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
    return http.client.HTTPSConnection(d.rc.ip, d.rc.port, timeout=20, context=ctx)


def pair_ask(key, phone, name, text, **more):
    c, n = tls(), "0f" * 16
    c.request("POST", "/pair", json.dumps({"id": phone, "n": n, "name": name, "v": 2, "m": securecore.seal(key, f"{text} {d.rc.cert}")} | more))
    r = c.getresponse()
    got = json.loads(r.read())
    c.close()
    return r.status, got


def link(phone="00112233445566ff", name="Galaxy S24 Ultra", yes=True, look=lambda dlg: None):
    """Телефон отсканировал код с экрана — ровно то, что в нём написано; человек сверил шесть цифр и ответил."""
    n, key = "0f" * 16, d.address.text().split("#")[1]
    code, got = pair_ask(key, phone, name, f"phone {phone} {n} 1", join=True)
    shown = []

    def press():
        if d.pairing is None or not d.pairing.isVisible():
            QTimer.singleShot(30, press)
            return
        shown.append(d.pairing.code.text())
        look(d.pairing)
        next(b for b in d.pairing.findChildren(QPushButton) if b.text() == ("Код совпадает" if yes else "Отмена")).click()
    QTimer.singleShot(30, press)
    wait(lambda: shown and d.pairing is None)
    if shown != [phonecore.pair_code(got["r"], phone, n, d.rc.cert)]:
        return 0
    code, got = pair_ask(key, phone, name, f"wait {phone} {n} 1", wait=True, ok=True)
    linked["X-Duplio"] = phone + "." + got.get("secret", "")
    return code if got.get("state") == ("yes" if yes else "no") else 0


def put(name, body, batch, total):
    c = tls()
    c.request("PUT", "/app", body, linked | {"X-Name": quote(name), "X-Batch": batch, "X-Total": str(total)})
    code = c.getresponse().status
    c.close()
    return code


def phone(names, batch, total=None):
    t = threading.Thread(target=lambda: [put(n, os.urandom(200_000), batch, total or len(names)) for n in names])
    t.start()
    return t


def half():
    c = tls()
    c.connect()
    s = c.sock
    s.sendall(f"PUT /app HTTP/1.1\r\nX-Duplio: {linked['X-Duplio']}\r\nContent-Length: 999999\r\nX-Name: cut.jpg\r\nX-Batch: h\r\n\r\n".encode() + b"x" * 500)
    return s


def problems():
    bad = []
    if d.minimumSizeHint().height() > d.height():
        bad.append(f"вкладка просит {d.minimumSizeHint().height()} из {d.height()}")
    for x in d.findChildren(QLabel):
        if x.isVisible() and x.text() and x.wordWrap() and x.height() + 1 < x.heightForWidth(x.width()):
            bad.append(f"обрезан текст «{x.text()[:25]}»")
    for x in d.findChildren(QLabel):
        if x.isVisible() and x.text() and not x.wordWrap() and x.width() + 1 < x.sizeHint().width():
            bad.append(f"обрезана строка «{x.text()[:25]}»")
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
check(not d.qr.isVisible() and d.btn_on.isVisible() and d.btn_on.text() == "Включить приём", "видно, что приём выключен")
check(not any(x.isVisible() for x in (d.btn_send, d.btn_link, d.btn_phones, d.btn_unsend)), "и лишних кнопок нет")
check(not problems(), f"раскладка до включения {problems()}")
shot("phone_1_off.png")
d.btn_on.click()
pump()
check(d.rc.on and not closed(), "кнопка включила приём")
check(not d.side.isVisible(), "телефона ещё нет — пустого столбца слева тоже")
check(phonecore.TOKEN.fullmatch(settings.load()["phone_token"]) and settings.load()["phone_on"], "код и включение сохранены")
check(qr_on_screen() == qrcore.matrix(d.rc.url), "QR-код на экране — ровно адрес приёма")
check(not d.btn_phones.isVisible(), "телефонов ещё нет — и списка нет")
check(d.stack.currentIndex() == 0 and d.qr.isVisible() and not d.btn_on.isVisible(), "телефона нет — на экране код")
check(not problems(), f"раскладка с QR-кодом {problems()}")
shot("phone_2_qr.png")
def look_(dlg):
    pump(0.2)
    check(dlg.title.text() == "Подключить «Galaxy S24 Ultra»?" and dlg.code.isVisible() and not dlg.findChild(ui_util.Sign).isVisible(), f"вопрос с именем и кодом плитками: {dlg.code.text()}")
    check(next(b for b in dlg.findChildren(QPushButton) if b.isDefault()).text() == "Отмена", "Enter не подключает")
    mid_, both_ = dlg.width() / 2, [b for b in dlg.findChildren(QPushButton) if b.isVisible()]
    check(all(abs(x.mapTo(dlg, x.rect().center()).x() - mid_) < 2 for x in (dlg.code, dlg.title, dlg.findChild(PairArt))) and abs(both_[0].width() - both_[1].width()) < 2, "всё по центру, кнопки одной ширины")
    check(all(dlg.rect().contains(x.geometry()) for x in both_), "кнопки внутри окна")
    dlg.grab().save(os.path.join(shots, "phone_2_pair.png"))


old_key = d.rc.key
check(link(yes=False) == 200 and not d.rc.phones and d.rc.key != old_key, "«Отмена» — телефона нет, а ключ в коде уже новый")
check(link(look=look_) == 200 and wait(lambda: d.btn_phones.isVisible()), "код сверили — телефон подключился")
check(d.btn_phones.text() == "Galaxy S24 Ultra" and d.btn_send.isVisible() and d.side.isVisible(), "слева — имя телефона, можно отправлять ему")
check(d.stack.currentIndex() == 2 and d.idle.isVisible() and not d.qr.isVisible(), "код больше не нужен — вместо него подсказка")
check(not problems(), f"раскладка с подключённым телефоном {problems()}")
shot("phone_2_idle.png")
check(not d.btn_link.isVisible(), "ссылка «Подключить» на виду не нужна — она в меню телефона")
next(a for a in d.phones_menu().actions() if a.text() == "Подключить ещё телефон").trigger()
check(d.qr.isVisible() and d.btn_link.text() == "Назад", "«Подключить ещё телефон» — снова код")
check(d.step_text.text() == "Телефон подключён" and [p["name"] for p in settings.load()["phones"]] == ["Galaxy S24 Ultra"],
      "имя видно, связка сохранена")
check(qr_on_screen() == qrcore.matrix(d.rc.url) and d.address.text() == d.rc.url, "на экране сразу новый ключ")
d.btn_link.click()
check(d.idle.isVisible(), "«Назад» — обратно к подсказке")
d.btn_more.click()
pump()
check(d.more.isVisible() and d.btn_off.isVisible() and not d.sort.isChecked(), "«⋯» — раскладка по папкам, страница, выключить")
d.more.grab().save(os.path.join(shots, "phone_6_more.png"))
d.more.hide()

s = half()
check(wait(lambda: d.busy and "Принимаю 1 из 1" in d.step_text.text()), "ход виден")
check("приём с телефона" in w.busy_note()[1], "при выходе посреди приёма программа спросит")
yes[0] = False
d.btn_off.click()
check(d.rc.on and cfg["phone_on"], "«Продолжить приём» — ничего не выключено")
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
check(wait(lambda: d.grid.count() == 30 and not d.busy), "30 файлов в списке")
check(not d.clashes and not d.asking, "имена разные — Windows не спрашивает")
t.join()
check(sorted(os.listdir(to)) == names, "и в папке, без лишнего")
check(d.step_text.text().startswith("Принято: 30"), d.step_text.text())
long_text, d_text = d.step_text.text(), d.step_text
d_text.setText("Принимаю 12 из 30 · очень длинная строка на две строчки")
pump()
two = d_text.height()
one_ = d_text.fontMetrics().height()
for text_, lines_ in (("Принимаю 136 из 138 · 1,0 ГБ", ["Принимаю 136 из 138", "1,0\u00a0ГБ"]), ("Принято: 3 · 5 МБ", ["Принято: 3 · 5\u00a0МБ"])):
    d_text.setText(text_)
    pump(0.1)
    check(phone_page.QLabel.text(d_text).split("\n") == lines_ and d_text.text() == text_ and abs(d_text.height() - one_ * len(lines_)) <= 4,
          f"под именем — строк {len(lines_)}, единица не оторвана: {phone_page.QLabel.text(d_text)!r}, высота {d_text.height()} при строке {one_}")
    d.side.grab().save(os.path.join(shots, f"phone_7_side_{len(lines_)}.png"))
d_text.setText(long_text)
pump()
check(d_text.height() < two, f"под короткой надписью нет дыры от длинной ({two} → {d_text.height()})")
check(d.bar.kind == "done" and d.bar.value() == 1000, "кольцо полное, с галочкой")
check(d.stack.currentIndex() == 1 and d.count.text() == "Принято: 30 файлов" and not d.selected()
      and d.btn_do.text() == "Что сделать со всеми", f"принятое на экране: {d.count.text()}, «{d.btn_do.text()}»")
check(not notes, "окно на виду — уведомления нет")
check(not problems(), f"раскладка со списком {problems()}")
shot("phone_3_list.png")
# имя занято другим файлом — спрашивает Windows (здесь за неё отвечает тест)
import clashcore  # noqa: E402
answers_ = []


def windows(paths, folder, hwnd):
    """Первый — «Заменить», второй — «Пропустить»."""
    answers_.append([os.path.basename(p) for p in paths] + [bool(hwnd)])
    os.replace(paths[0], os.path.join(folder, os.path.basename(paths[0])))
    return True


asked_was, clashcore.shell_move = clashcore.shell_move, windows
binned_, clashcore.resolve.__defaults__ = [], (None, None, lambda p: (binned_.extend(p), [os.remove(x) for x in p], (p, []))[2])
w.hide()
t = threading.Thread(target=lambda: [put(n, b"another " + n.encode(), "clash", 3) for n in names[:3]])
t.start()
wait(lambda: len(d.clashes) == 3 and not d.busy)
pump(0.6)
check(not answers_ and os.path.exists(os.path.join(to, "IMG_000 (2).jpg")), "окно спрятано — не спрашиваем, новый лежит рядом")
three_ = os.path.join(to, "IMG_002 (2).jpg")
with open(os.path.join(to, "IMG_002.jpg"), "rb") as a_, open(three_, "wb") as b_:
    b_.write(a_.read())                                    # третий — такой же байт в байт
w.show()
d.ticker.start()
check(wait(lambda: answers_ and not d.asking), "открыл Duplio — спросили")
check(answers_ == [["IMG_000.jpg", "IMG_001.jpg", True]], f"одним окном, о двух: третий такой же, о нём не спросили {answers_}")
with open(os.path.join(to, "IMG_000.jpg"), "rb") as f_:
    check(f_.read() == b"another IMG_000.jpg", "«Заменить» — теперь там новый")
check([os.path.basename(x) for x in binned_] == ["IMG_001.jpg"] and sorted(os.listdir(to)) == names, "«Пропустить» — прежний на месте, новый в Корзине, лишнего в папке нет")
check(d.grid.count() == 31 and all(os.path.exists(d.grid.item(i).data(phone_page.PATH_ROLE)) for i in range(d.grid.count())), f"и в списке нет пропавших: {d.grid.count()}")
clashcore.shell_move = asked_was
notes.clear()
for i_ in range(d.grid.count()):
    if d.grid.item(i_).text() == "IMG_000.jpg":
        d.grid.takeItem(i_)
        break
pic = QImage(400, 300, QImage.Format_RGB32)
pic.fill(QColor("#d02020"))
pic.save(os.path.join(root, "red.jpg"))
with open(os.path.join(root, "red.jpg"), "rb") as f:
    red = f.read()
t = threading.Thread(target=lambda: (put("красная.jpg", red, "pic", 2), put("текст.txt", b"abc", "pic", 2)))
t.start()
wait(lambda: d.grid.count() == 32 and not d.busy)
t.join()


def cell(name):
    it = next(x for x in (d.grid.item(i) for i in range(d.grid.count())) if x.text() == name)
    return it, d.grid.visualItemRect(it)


def spot(name, dx=0, dy=0):
    """Цвет точки картинки: середина и сдвиг от неё."""
    box = d.cell.box(cell(name)[1])
    img = d.grid.viewport().grab().toImage()
    k = img.devicePixelRatio()
    return img.pixelColor(int((box.center().x() + dx) * k), int((box.center().y() + dy) * k))


def red_at(dx=0, dy=0):
    c = spot("красная.jpg", dx, dy)
    return c.red() > 180 and c.green() < 80


d.grid.scrollToTop()
check(wait(red_at), "превью фото — в клетке")
half_w, half_h = d.cell.box(cell("красная.jpg")[1]).width() // 2 - 8, phone_page.PIC_H // 2 - 8
check(all(red_at(x, y) for x in (-half_w, half_w) for y in (-half_h, half_h)), "и заполняет её до краёв")
check(d.cell.picture(os.path.join(to, "текст.txt")) is None and not d.cell.file_icon("текст.txt").isNull(), "у прочих файлов — значок")


def grid_problems():
    """Клетки одинаковые, ряд занимает всю ширину, вбок не прокручивается, подпись помещается."""
    bad, wide = [], d.grid.viewport().width()
    rects = [d.grid.visualItemRect(d.grid.item(i)) for i in range(min(d.grid.count(), 24))]
    row = [r for r in rects if r.top() == rects[0].top()]
    if len({(r.width(), r.height()) for r in rects}) != 1:
        bad.append("клетки разные")
    if row[-1].right() >= wide or len(rects) > len(row) and wide - row[-1].right() > phone_page.CELL_W * d.grid.scale / 2:
        bad.append(f"ряд {row[-1].right()} из {wide}")
    if rects[0].width() < int(phone_page.CELL_W * d.grid.scale):
        bad.append(f"клетка уже положенного: {rects[0].width()}")
    if d.cell.box(rects[0]).bottom() + 28 > rects[0].bottom():
        bad.append("подпись не помещается")
    return bad


def name_ink():
    """Фон под подписью клетки и самый заметный на нём цвет — имя должно читаться."""
    r = cell("красная.jpg")[1]
    img, k = d.grid.viewport().grab().toImage(), d.grid.devicePixelRatioF()
    box = d.cell.box(r)
    pts = [img.pixelColor(int(x * k), int(y * k)) for x in range(box.left(), box.left() + 60) for y in range(box.bottom() + 6, box.bottom() + 28)]
    back = img.pixelColor(int((box.right() - 2) * k), int((box.bottom() + 16) * k))
    return back.name(), max(abs(c.lightness() - back.lightness()) for c in pts)


check(name_ink()[0] == w.colors["bg"] and name_ink()[1] > 120, f"фон сетки — цвет окна, имена читаются ({name_ink()})")
check(not grid_problems(), f"сетка ровная: {grid_problems()}")
shot("phone_5_thumbs.png")
QTest.mouseClick(d.grid.viewport(), phone_page.Qt.LeftButton, phone_page.Qt.ControlModifier, cell("красная.jpg")[1].center())
QTest.mouseClick(d.grid.viewport(), phone_page.Qt.LeftButton, phone_page.Qt.ControlModifier, cell("текст.txt")[1].center())
check(d.chosen.text() == "выбрано: 2" and d.btn_do.text() == "Что сделать с выбранными", f"щёлкнул — выбрано: {d.chosen.text()}")
frame = spot("красная.jpg", 0, -(phone_page.PIC_H // 2))
want = QColor(w.colors["ink"])
check(abs(frame.red() - want.red()) + abs(frame.green() - want.green()) + abs(frame.blue() - want.blue()) < 60,
      f"выбранное — в рамке ({frame.name()}, ждали {want.name()})")
shot("phone_5_chosen.png")
urls = {os.path.normpath(u.toLocalFile()) for u in d.grid.mimeData(d.grid.selectedItems()).urls()}
check(urls == {os.path.join(to, "красная.jpg"), os.path.join(to, "текст.txt")}, "мышкой наружу уходят сами файлы")
check(d.grid.supportedDropActions() == phone_page.Qt.CopyAction, "только копия: перетаскивание не уносит файл")
opened.clear()
at_ = cell("красная.jpg")[1].center()
QTest.mouseClick(d.grid.viewport(), phone_page.Qt.LeftButton, phone_page.Qt.NoModifier, at_)
pump(0.3)
check(not opened and [x.text() for x in d.grid.selectedItems()] == ["красная.jpg"], "в принятом щелчок — только выделяет")
QTest.mouseDClick(d.grid.viewport(), phone_page.Qt.LeftButton, phone_page.Qt.NoModifier, at_)
check([os.path.normpath(p) for p in opened] == [os.path.join(to, "красная.jpg")], f"двойной — открывает, один раз: {opened}")
opened.clear()
drags_, real_drag = [], phone_page.QListWidget.startDrag
phone_page.QListWidget.startDrag = lambda self, a: drags_.append([x.text() for x in self.selectedItems()])
other_ = cell("текст.txt")[1].center()
QTest.mousePress(d.grid.viewport(), phone_page.Qt.LeftButton, phone_page.Qt.NoModifier, other_)
for k_ in (15, 30, 45):
    p_ = phone_page.QPoint(other_.x() + k_, other_.y())
    qapp.sendEvent(d.grid.viewport(), QMouseEvent(phone_page.QEvent.MouseMove, QPointF(p_), d.grid.viewport().mapToGlobal(QPointF(p_)), phone_page.Qt.NoButton, phone_page.Qt.LeftButton, phone_page.Qt.NoModifier))
QTest.mouseRelease(d.grid.viewport(), phone_page.Qt.LeftButton, phone_page.Qt.NoModifier, other_)
phone_page.QListWidget.startDrag = real_drag
check(drags_ and drags_[0] == ["текст.txt"], f"тянут невыделенный — едет он один: {drags_}")
d.grid.clearSelection()
d.sizes["small"].click()
pump(0.2)
check(d.grid.visualItemRect(d.grid.item(0)).height() < phone_page.PIC_H + phone_page.NAME_H + phone_page.GAP and not grid_problems(), f"мелкие карточки — и в принятом {grid_problems()}")
d.sizes["medium"].click()
pump(0.2)
check(d.btn_all.isVisible(), "«Выделить все» есть и в принятом")
d.btn_all.click()
check(len(d.grid.selectedItems()) == d.grid.count() and not d.btn_all.isVisible(), "нажал — выделено всё принятое")
d.grid.clearSelection()
d.grid.scrollToBottom()
pump(0.2)
last_ = d.grid.visualItemRect(d.grid.item(d.grid.count() - 1))
from_, to_ = phone_page.QPoint(last_.center().x(), last_.bottom() + 6), d.grid.visualItemRect(d.grid.item(d.grid.count() - 8)).center()
if d.grid.indexAt(from_).isValid() or from_.y() >= d.grid.viewport().height():
    from_ = phone_page.QPoint(d.grid.viewport().width() - 4, last_.center().y())
QTest.mousePress(d.grid.viewport(), phone_page.Qt.LeftButton, phone_page.Qt.NoModifier, from_)
for k_ in range(1, 6):
    QTest.mouseMove(d.grid.viewport(), from_ + (to_ - from_) * k_ / 5)
QTest.mouseRelease(d.grid.viewport(), phone_page.Qt.LeftButton, phone_page.Qt.NoModifier, to_)
check([d.grid.row(x) for x in d.grid.selectedItems()] and sorted(d.grid.row(x) for x in d.grid.selectedItems()) == list(range(d.grid.count() - 8, d.grid.count())),
      f"рамкой в принятом — всё подряд: {sorted(d.grid.row(x) for x in d.grid.selectedItems())} из {d.grid.count()}")
d.grid.scrollToTop()
d.grid.clearSelection()
for it in d.grid.findItems("IMG_", phone_page.Qt.MatchStartsWith):
    it.setSelected(True)
next(a for a in d.do_menu().actions() if a.text() == "Сжать").trigger()
check(w.tabs.currentWidget() is w.compress and len(w.compress.drop_files or []) == 30, "«Сжать» — эти 30 файлов во вкладке «Сжатие»")
d.grid.clearSelection()
next(a for a in d.do_menu().actions() if a.text() == "Сжать").trigger()
check(len(w.compress.drop_files or []) == 32, "ничего не выбрано — уходит всё принятое")
w.tabs.setCurrentWidget(d)

w.hide()
phone(["ночь.jpg"], "two").join()
check(wait(lambda: notes) and "Файлов: 1" in notes[-1][1], f"из трея — уведомление {notes}")
w._tray_clicked()
check(opened == [to], "щелчок по уведомлению открывает папку")
w._scan_finished(0, 0)
w._tray_clicked()
check(opened == [to] and w.isVisible(), "щелчок по другому уведомлению открывает окно, а не папку")

w.tray_menu.aboutToShow.emit()
check(w.act_phone.isChecked(), "в меню трея приём отмечен")
check([a.text() for a in d.phones_menu().actions() if a.text()] == ["Подключить ещё телефон", "Отключить: Galaxy S24 Ultra"], "меню телефона")
d.link()
check(d.qr.isVisible(), "подключаем второй — код на экране")
link("aabbccddeeff0011", "Второй")
check(wait(lambda: d.btn_phones.text() == "Телефонов: 2") and not d.qr.isVisible(), "второй подключился — код ушёл сам")
menu = d.phones_menu()
check([a.text() for a in menu.actions() if a.text()][-1] == "Отключить все телефоны", "телефонов два — можно отключить все")
next(a for a in menu.actions() if a.text() == "Отключить: Второй").trigger()
check(wait(lambda: [p["name"] for p in settings.load()["phones"]] == ["Galaxy S24 Ultra"]), "отключили один — второй остался")
link()
old, key = d.rc.token, d.rc.key
d.forget()
check(d.rc.key != key and wait(lambda: not settings.load()["phones"]), "отключили все — ни одного, ключ в коде новый")
check(d.rc.on and d.rc.token != old and settings.load()["phone_token"] == d.rc.token, "«Отключить все телефоны» — новый код")
c = tls()
c.request("GET", "/app/info", headers=linked)
check(c.getresponse().status == 404, "старый телефон больше не подключён")
link()
wait(lambda: d.btn_phones.isVisible())

d.link()
address[0] = "127.0.0.2"
d._check_net()
check(d.rc.on and d.rc.ip == "127.0.0.2" and "127.0.0.2" in d.address.text(), "адрес сменился — приём переехал, код новый")
address[0] = ""
d._check_net()
pump()
check(not d.rc.on and "Нет домашней сети" in d.step_text.text() + d.off_text.text(), "нет сети — сказано на вкладке")
address[0] = "127.0.0.1"
d._check_net()
check(d.rc.on, "сеть вернулась — приём включился сам")

d.sort.click()
put("док.pdf", b"1", "sort", 1)
check(os.path.exists(os.path.join(to, "Документы", "док.pdf")) and settings.load()["phone_sort"], "«Раскладывать» — документ в «Документах»")
d.sort.click()
wait(lambda: not d.busy)
d.browser.click()
check(d.rc.browser and settings.load()["phone_browser"], "приём со страницы — только по галочке")
d.browser.click()
other = os.path.join(root, "другая")
d.set_folder(other)
phone(["n.jpg"], "three").join()
check(os.listdir(other) == ["n.jpg"] and settings.load()["phone_folder"] == other, "новая папка — следующий файл уже там")
wait(lambda: not d.busy)
check([a.text() for a in d.folder_menu().actions()][:2] == [other, to], "«Недавние»: нынешняя и прежняя папка")
c = tls()
c.request("POST", "/app/dest", '{"id": "%s"}' % phonecore.folder_id(to), linked)
check(c.getresponse().status == 200 and wait(lambda: d.folder_btn.toolTip().endswith(to)), "папку сменили на телефоне — видно и здесь")
check(settings.load()["phone_folder"] == to and settings.load()["phone_folders"][:2] == [to, other], "и запомнилось")
next(a for a in d.folder_menu().actions() if a.text() == other).trigger()
check(d.rc.folder == other and d.folder_btn.toolTip().endswith(other) and d.folder_btn.text().endswith("другая"), "папка из «Недавних» — одним щелчком")

give = []
for name in ("отчёт.pdf", "песня.mp3"):
    give.append(os.path.join(root, name))
    with open(give[-1], "wb") as f:
        f.write(os.urandom(50_000))
phone_page.QFileDialog.getOpenFileNames = staticmethod(lambda *a, **k: (give, ""))
check(d.btn_send.isEnabled() and not d.btn_unsend.isVisible(), "отправлять ещё нечего — «Ждут телефон» не видно")
d.btn_send.click()
check(d.btn_unsend.isVisible() and "2" in d.btn_unsend.text(), "два файла ждут телефон")
check(d.bar.kind == "wait" and d.bar.value() == 0, "и кольцо не говорит «готово»")


def fetch(key):
    c = tls()
    c.request("GET", f"/app/out/{key}", headers=linked)
    body = c.getresponse().read()
    c.request("POST", "/app/taken", '{"id": "%s"}' % key, linked)
    c.getresponse().read()
    c.close()
    return body


keys = [x[0] for x in d.rc.out(d.target())]
check(fetch(keys[0]) == open(give[0], "rb").read(), "телефон забрал файл байт в байт")
check(wait(lambda: "1" in d.btn_unsend.text()), "остался один")
w.resize(w.minimumSize())
pump()
check(not problems(), f"окно минимального размера, файлы ждут телефон {problems()}")
shot("phone_5_out.png")
fetch(keys[1])
check(wait(lambda: not d.btn_unsend.isVisible()) and "забрал" in d.step_text.text(), "забрал всё — строка ушла")
check(d.bar.kind == "done", "и кольцо с галочкой")
d.btn_send.click()
d.btn_unsend.click()
check(not d.rc.out(d.target()) and not d.btn_unsend.isVisible() and all(os.path.exists(p) for p in give), "«Отменить»: не ждут, файлы на месте")
d.btn_send.click()
wait(lambda: not d.busy)
d.forget()
check(not d.rc._out, "отключили телефоны — новый чужих файлов не увидит")

w.resize(w.minimumSize())
d.linking = False
d._show()
pump()
check(not problems() and not grid_problems(), f"окно минимального размера, принятое {problems()} {grid_problems()}")
shot("phone_4_min.png")
d.link()
pump()
check(d.qr.isVisible() and not problems(), f"окно минимального размера, код {problems()}")
shot("phone_4_min_qr.png")
d.link()
start = time.perf_counter()
d.new = [(os.path.join(to, "IMG_000.jpg"), 1, 0)] * 2000
d._flush()
pump(0.05)
check(time.perf_counter() - start < 1.5 and d.grid.count() > 2000, f"2000 файлов сразу — {time.perf_counter() - start:.2f} с")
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
