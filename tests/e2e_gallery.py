"""«Галерея телефона» в окне: телефон — сам тест (держит связь, отвечает на просьбы настоящими картинками).

Запуск: python tests/e2e_gallery.py [папка_для_снимков] [light|dark]. Настройки и все папки — временные.
"""

import atexit
import http.client
import io
import json
import os
import random
import shutil
import socket
import ssl
import struct
import sys
import tempfile
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import settings  # noqa: E402

tmp_cfg = tempfile.mkdtemp(prefix="dup_cfg_")
atexit.register(shutil.rmtree, tmp_cfg, True)
settings.DIR, settings.PATH = tmp_cfg, os.path.join(tmp_cfg, "settings.json")

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtGui import QColor  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QPushButton  # noqa: E402

qapp = QApplication(sys.argv)

import app  # noqa: E402
import e2e_isolate  # noqa: E402,F401  — рабочие папки всех вкладок временные
import logs  # noqa: E402
import phone_page  # noqa: E402
import phonecore  # noqa: E402
import ui_util  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

shots = sys.argv[1] if len(sys.argv) > 1 else tempfile.gettempdir()
mode = sys.argv[2] if len(sys.argv) > 2 else "system"
root = tempfile.mkdtemp(prefix="dup_gallery_e2e_")
atexit.register(shutil.rmtree, root, True)
logs.DIR = os.path.join(root, "logs")
os.makedirs(logs.DIR)
phonecore.Receiver.start.__defaults__ = (18775,)
phone_page.lan_address = lambda: "127.0.0.1"
opened, slot_errors, fails = [], [], []
shown = []
ui_util.open_file, ui_util.reveal = opened.append, shown.append
sys.excepthook = lambda *exc: (slot_errors.append(exc), sys.__excepthook__(*exc))
ME, KEY = "00112233445566ff", "ab" * 32
to = os.path.join(root, "С телефона")
cfg = settings.load()
cfg.update(theme=mode, phone_folder=to, phone_on=True, phones=[{"id": ME, "name": "S24 Ultra пользователя Константин", "secret": KEY, "added": 0}])


def check(cond, what):
    print(("OK   " if cond else "FAIL ") + what, flush=True)
    if not cond:
        fails.append(what)


def pump(sec=0.3):
    t = time.time()
    while time.time() - t < sec:
        qapp.processEvents()
        time.sleep(0.005)


def wait(cond, sec=15):
    t = time.time()
    while not cond() and time.time() - t < sec:
        pump(0.03)
    return cond()


NOW = int(time.time() * 1000)


def day_name(ms):
    return phone_page.gallery_view.day_text(ms)


def download_day(ms):
    return time.localtime(ms / 1000)[:3]


rnd = random.Random(5)
lib = {}                                                  # снимки «телефона»: номер → [строка списка, байты файла]


def add(i, ago_min, video=0, name=None, album=None):
    ms = NOW - ago_min * 60_000
    lib[i] = [[i, video, ms, 0, ms // 1000 * 1000, name or f"2026{i:05}.{'mp4' if video else 'jpg'}", 83_000 if video else 0, album or ("Camera" if i % 5 else "WhatsApp Images")],
              rnd.randbytes(3000 + i)]
    lib[i][0][3] = len(lib[i][1])


for n in range(1, 3001):
    add(n, (3001 - n) * 45, video=n % 7 == 0)


def color(i):
    return (40 + i * 37 % 200, 40 + i * 91 % 200, 40 + i * 53 % 200)


def jpeg(i, side):
    w, h = (side, side * 3 // 4) if i % 3 else (side * 3 // 4, side)
    im = Image.new("RGB", (w, h), color(i))
    ImageDraw.Draw(im).ellipse((w // 4, h // 4, w * 3 // 4, h * 3 // 4), fill=tuple(255 - x for x in color(i)))
    out = io.BytesIO()
    im.save(out, "JPEG", quality=80)
    return out.getvalue()


lends, slow_, no_file, job_ = [True], [0.0], set(), [""]
quiet, answer, trashed = [False], ["done"], []


class FakePhone:
    """Отвечает, как Shelf.java."""

    def __init__(self):
        self.said, self.asked, self.mute = [], [], False
        self.ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        self.ctx.check_hostname, self.ctx.verify_mode = False, ssl.CERT_NONE
        raw = socket.create_connection(("127.0.0.1", w.phone.rc.port), 10)
        raw.settimeout(None)
        self.sock = self.ctx.wrap_socket(raw)
        self.sock.sendall(f"GET /app/live HTTP/1.1\r\nX-Duplio: {ME}.{KEY}\r\n\r\n".encode())
        self.f = self.sock.makefile("rb")
        while self.f.readline().strip():
            pass
        self.say(about={"can": ["gallery", "trash"] + ["lend"] * lends[0], "quiet": quiet[0]})
        threading.Thread(target=self.loop, daemon=True).start()

    def say(self, **m):
        self.sock.sendall(json.dumps(m).encode() + b"\n")

    def loop(self):
        try:
            for line in self.f:
                m = json.loads(line)
                if "ping" in m:
                    self.say(pong=m["ping"], screen=1)
                    continue
                self.said.append(m["do"])
                if not self.mute:
                    threading.Thread(target=self.do, args=(m,), daemon=True).start()
        except (OSError, ValueError):
            pass

    def send(self, method, path, body, **head):
        c = http.client.HTTPSConnection("127.0.0.1", w.phone.rc.port, timeout=20, context=self.ctx)
        c.request(method, path, body, {"X-Duplio": f"{ME}.{KEY}"} | {k.replace("_", "-"): str(v) for k, v in head.items()})
        code = c.getresponse().status
        c.close()
        return code

    def do(self, m):
        if m["do"] == "list":
            self.send("POST", "/app/gallery", json.dumps({"access": 2, "all": [v[0] for v in lib.values()]}))
        elif m["do"] == "thumbs":
            self.asked += m["ids"]
            body = b"".join(struct.pack(">QI", i, len(j)) + j for i in m["ids"] for j in [jpeg(i, m["side"]) if i != 2999 else b""])
            self.send("POST", "/app/thumbs", body, X_Side=m["side"])
        elif m["do"] == "trash":
            self.say(trash="now" if quiet[0] else "asked")
            time.sleep(0.5)
            if answer[0] == "done":
                trashed.extend(m["ids"])
                for i in m["ids"]:
                    del lib[i]
                self.send("POST", "/app/gallery", json.dumps({"access": 2, "add": [], "gone": m["ids"]}))
            self.say(trash=answer[0])
        elif m["do"] == "lendstop":
            job_[0] = ""
        elif m["do"] == "lend":
            job_[0] = m["job"]
            for i in m["ids"]:
                time.sleep(slow_[0])
                if job_[0] != m["job"]:
                    return
                if i in no_file:
                    self.say(lend=m["job"], id=i)
                else:
                    self.send("PUT", "/app/lend", lib[i][1], X_Job=m["job"], X_Id=i, X_Name="x", X_Mtime=1)
        elif m["do"] == "get":
            for i in m["ids"]:
                r, data = lib[i]
                self.send("PUT", "/app", data, X_Name=r[5], X_Batch="g", X_Total=len(m["ids"]), X_Mtime=r[4])

    def close(self):
        self.sock.shutdown(socket.SHUT_RDWR)
        self.sock.close()


w = app.MainWindow(cfg)
w.setMinimumSize(1040 + app.Rail.W, 700)
w.resize(1420, 880)
w.show()
d, g = w.phone, w.phone.gallery
w.tabs.setCurrentWidget(d)


def shot(name):
    pump(0.4)
    w.grab().save(os.path.join(shots, name))


def problems():
    bad = []
    if d.minimumSizeHint().height() > d.height():
        bad.append(f"вкладка просит {d.minimumSizeHint().height()} из {d.height()}")
    for x in d.findChildren(QLabel) + d.findChildren(QPushButton):
        if x.isVisible() and x.text() and not getattr(x, "wordWrap", lambda: False)() and x.width() + 1 < x.sizeHint().width():
            bad.append(f"обрезано «{x.text()[:25]}»")
    return bad


def rows_ok():
    """Ряды на экране: день начинается у левого края, в ряду столько клеток, сколько помещается, справа не пусто."""
    left = g.view.visualRect(g.model.index(0)).left()
    if any(g.view.visualRect(g.model.index(n)).left() != left for n in range(0, min(len(g.model.cells), g.model.cols * 8), g.model.cols)):
        return False
    return g.view.viewport().width() - g.view.visualRect(g.model.index(g.model.cols - 1)).right() < 12


def spaces():
    """Просветы между рядами на экране: внутри дня — узкие, перед новым днём — с местом для его названия."""
    out = set()
    for n in range(0, g.model.cols * 12, g.model.cols):
        a, b = g.model.index(n), g.model.index(n + g.model.cols)
        box = g.view.itemDelegate().box
        out.add(("день" if g.model.tall[n + g.model.cols] else "ряд", box(g.view.visualRect(b), b).top() - box(g.view.visualRect(a), a).bottom() - 1))
    return sorted(out)


def place(key):
    """Щелчок по строке слева."""
    d.places.scrollTo(d.places.index_of(key))
    QTest.mouseClick(d.places.viewport(), Qt.LeftButton, Qt.NoModifier, d.places.visualRect(d.places.index_of(key)).center())


def places():
    return [r and f"{r[1]} {r[2]}" for r in d.places.rows]


def rect(n):
    """Клетка n-го снимка на экране."""
    return g.view.visualRect(g.model.index_of(g.model.items[n].id))


def pixel(n, dx=0, dy=0):
    """Точка картинки n-го снимка: сдвиг от левого верхнего угла."""
    box = g.view.itemDelegate().box(rect(n), g.model.index_of(g.model.items[n].id))
    img = g.view.viewport().grab().toImage()
    k = img.devicePixelRatio()
    return img.pixelColor(int((box.left() + dx) * k), int((box.top() + dy) * k))


def like(c, want, tol=60):
    return abs(c.red() - want[0]) + abs(c.green() - want[1]) + abs(c.blue() - want[2]) < tol


pump()
check(d.rc.on and not d.places.isVisible() and d.step_text.text() == "Жду файлы" and d.idle.isVisible(), "телефон связь не держит — галереи на вкладке нет")
ph = FakePhone()
start = time.time()
check(wait(lambda: len(g.model.items) == 3000), "телефон на связи — список снимков пришёл сам")
check(wait(lambda: all(g.pics.get(i) is not None for i in g.visible_ids()[:20])), f"и картинки ({time.time() - start:.1f} с)")
check(d.stack.currentWidget() is g and d.places.isVisible() and d.places.rows[d.places.currentIndex().row()][0] == "all", "галерея открыта сразу")
n_cam = sum(v[0][7] == "Camera" for v in lib.values())
check(places() == ["Все снимки 3000", f"Камера {n_cam}", f"WhatsApp Images {3000 - n_cam}", None, "Принятое 0"], f"слева — альбомы и сколько в них: {places()}")
check(g.title.text() == "Все снимки" and d.step_text.text() == "На связи" and d.btn_phones.text() == "S24 Ultra" and "Константин" in d.btn_phones.toolTip(), f"телефон и связь: {d.btn_phones.text()}, {d.step_text.text()}")
check(wait(lambda: all(d._cover(r[0], r[3]) is not None or g.broken(r[3].id) for r in d.places.rows[:3])), "у альбомов — обложки")
full_ = d.rc.phones[0]["name"]
d.rc.phones[0]["name"] = "Очень длинное имя телефона без сокращений"
d._show_code()
pump(0.1)
check(d.btn_phones.text().endswith("…") and not problems(), f"длинное имя — с многоточием и не обрезано: {d.btn_phones.text()} {problems()}")
d.rc.phones[0]["name"] = full_
d._show_code()
check(spaces() == [("день", phone_page.SHOT_GAP + phone_page.DAY_H), ("ряд", phone_page.SHOT_GAP)], f"ряды одного дня — вплотную: {spaces()}")
check([s.id for s in g.model.items[:3]] == [3000, 2999, 2998], "свежие сверху")
check(like(pixel(0, 12, 12), color(3000)), f"на экране — картинка именно этого снимка ({pixel(0, 12, 12).name()})")
pump(1)
check(len(ph.asked) < 150, f"картинки просим только для видимого: {len(ph.asked)} из 3000")
spots = {pixel(1, x, y).name() for x in range(60, 110, 2) for y in range(40, 90, 2)}
check(g.broken(2999) and len(spots) > 1, "картинку не дали — в клетке значок, а не вечное ожидание")
heads = [(n, day) for n, (s, day) in enumerate(g.model.cells) if day]
per_day = [sum(day_name(s.when) == day for s in g.model.items) for _n, day in heads[:5]]
check([g.model.index(n).data(phone_page.gallery_view.DAY_ROLE)[1] for n, _d in heads[:5]] == per_day, f"у дня — сколько снимков: {per_day}")
today_ = [day_name(NOW), day_name(NOW - 86_400_000)]
check([x[1] for x in heads[:2]] == (today_ if heads[0][1] == today_[0] else [today_[1], heads[1][1]]) and all(n % g.model.cols == 0 for n, _d in heads), f"снимки по дням, каждый день — с новой строки: {heads[:3]}, в ряду {g.model.cols}")
days = [download_day(s.when) for s in g.model.items]
check(days == sorted(days, reverse=True) and len(heads) == len(set(days)), f"дней {len(heads)} — столько же заголовков")
back = pixel(0, 2, -phone_page.DAY_H + 1)
ink = max(abs(pixel(0, x, y).lightness() - back.lightness()) for x in range(0, 60, 2) for y in range(-phone_page.DAY_H + 4, -6, 2))
check(back.name() == w.colors["bg"] and ink > 120, f"день читается на фоне окна ({back.name()}, {ink})")
check(rows_ok(), f"ряды полные, дни — от левого края (в ряду {g.model.cols})")
check(g.btn_filter.text() == "Все", f"список сразу говорит, что показано: {g.btn_filter.text()!r}")
check(not problems(), f"раскладка {problems()}")
shot("gallery_1.png")

ph.asked.clear()
g.view.verticalScrollBar().setValue(g.view.verticalScrollBar().maximum() // 2)
check(wait(lambda: all(g.pics.get(i) is not None for i in g.visible_ids()[:20])), "пролистал — картинки доехали")
check(len(ph.asked) < 150, f"промежуточное не просили ({len(ph.asked)})")
g.view.scrollToTop()
pump(0.2)

# новый снимок — сразу, и список под рукой не прыгает
g.view.selectionModel().select(g.model.index_of(g.model.items[5].id), g.view.selectionModel().SelectionFlag.Select)
chosen = g.selected()[0].id
add(3001, 0)
del lib[2998]
ph.send("POST", "/app/gallery", json.dumps({"access": 2, "add": [lib[3001][0]], "gone": [2998]}))
check(wait(lambda: g.model.items[0].id == 3001 and g.pics.get(3001) is not None, 5), "сфоткал — снимок и картинка на экране")
check(len(g.model.items) == 3000 and all(s.id != 2998 for s in g.model.items), "удалил на телефоне — пропал и здесь")
check([s.id for s in g.selected()] == [chosen], "выделение осталось на своём снимке")
g.view.selectionModel().clearSelection()

# забрать
check(not g.btn_take.isEnabled() and g.btn_take.property(ui_util.WHY), "ничего не выбрано — «Забрать» объясняет почему")
for row in (0, 2):
    QTest.mouseClick(g.view.viewport(), Qt.LeftButton, Qt.ControlModifier if row else Qt.NoModifier, rect(row).center())
want = [s.id for s in g.selected()]
check(len(want) == 2 and g.note.text().startswith("выбрано: 2 · "), f"щёлкнул два: {g.note.text()}")
shot("gallery_2_chosen.png")
check(g.btn_none.isVisible(), "выбрано — рядом «×», чтобы снять")
g.btn_none.click()
check(not g.selected() and not g.btn_none.isVisible(), "«×» — выделения нет")
QTest.mouseClick(g.view.viewport(), Qt.LeftButton, Qt.NoModifier, rect(0).center())
check(len(g.selected()) == 1, "щёлкнул — выбран")
QTest.mouseClick(g.view.viewport(), Qt.LeftButton, Qt.NoModifier, rect(0).center())
check(not g.selected(), "щёлкнул ещё раз — снят")
QTest.mouseClick(g.view.viewport(), Qt.LeftButton, Qt.NoModifier, rect(0).center())
QTest.keyClick(g.view, Qt.Key_Escape)
check(not g.selected(), "Esc — снят")
QTest.mouseClick(g.view.viewport(), Qt.LeftButton, Qt.NoModifier, rect(0).center())
gap_ = next(n for n, (s, _d) in enumerate(g.model.cells) if s is None)
g.view.scrollTo(g.model.index(gap_))
QTest.mouseClick(g.view.viewport(), Qt.LeftButton, Qt.NoModifier, g.view.visualRect(g.model.index(gap_)).center())
check(not g.selected(), "щелчок по пустому месту — снят")
g.view.scrollToTop()
for row in (0, 2):
    QTest.mouseClick(g.view.viewport(), Qt.LeftButton, Qt.ControlModifier if row else Qt.NoModifier, rect(row).center())
check([s.id for s in g.selected()] == want, "а с Ctrl — снова два")
d.more_btns[0].isVisible()
d.btn_more.click()
pump(0.3)
win_ = w.rect().translated(w.mapToGlobal(QPoint(0, 0)))
pop_ = d.more.rect().translated(d.more.mapToGlobal(QPoint(0, 0)))
check(d.more.isVisible() and win_.contains(pop_), f"«⋯» открывается внутри окна: {pop_.right()} из {win_.right()}")
d.more.grab().save(os.path.join(shots, "gallery_13_more.png"))
d.more.hide()
g.btn_take.click()
check(wait(lambda: all(i in g.here for i in want)), "забрал — файлы на компьютере, и галерея это знает")
check(all(open(g.here[i], "rb").read() == lib[i][1] for i in want) and not g.asked, "байт в байт")
check(d.stack.currentWidget() is g, "пока забирали, вкладка на «Принятое» не перескочила")
n = ph.said.count("get")
g.take([s for s in g.model.items if s.id in want])
check(ph.said.count("get") == n, "что уже здесь, второй раз не просим")
place("files")
check(wait(lambda: d.grid.count() == 2 and d.grid.isVisible()), "в «Принятом» — эти два файла")
check(wait(lambda: ph.said[-1] == "rest"), "ушёл из галереи — телефон больше не шлёт")
check(places()[-1] == "Принятое 2" and not problems(), f"и слева счёт: {places()[-1]} {problems()}")
place("all")
check(wait(lambda: "rest" in ph.said and "list" in ph.said[ph.said.index("rest"):]), "вернулся — список свежий")

# крупно
pump(0.4)
spot = rect(7).center()
QTest.mouseClick(g.view.viewport(), Qt.LeftButton, Qt.NoModifier, spot)      # двойной щелчок — это и первый тоже
QTest.mouseDClick(g.view.viewport(), Qt.LeftButton, Qt.NoModifier, spot)
check(wait(lambda: g.big is not None and g.big.img is not None and g.big.img.width() + g.big.img.height() > 2000), "двойной щелчок — снимок крупно, в хорошем размере")
s7 = g.model.items[7]
check(g.big.shot() is s7 and like(g.big.img.pixelColor(20, 20), color(s7.id)), "и это тот самый снимок")
pump(0.2)
g.big.grab().save(os.path.join(shots, "gallery_3_big.png"))
QTest.keyClick(g.big, Qt.Key_Right)
check(g.big.shot() is g.model.items[8], "стрелка — следующий")
g.big.btn.click()
i8 = g.big.shot().id
check(wait(lambda: i8 in g.here and g.big.btn.text() == "Показать в папке"), "«Забрать» прямо отсюда")
g.big.btn.click()
check(shown == [g.here[i8]], "а потом «Показать в папке»")
g.big.btn_open.click()
check(opened == [g.here[i8]] and g.big.btn_open.text() == "Открыть в Windows", "«Открыть в Windows» — сам файл")
opened.clear()
g.big.close()
pump(0.2)
check(g.big is None, "закрыл")

# альбомы
place(("album", "WhatsApp Images"))
pump(0.3)
check({s.album for s in g.model.items} == {"WhatsApp Images"} and g.title.text() == "WhatsApp Images" and g.view.isVisible(),
      f"щёлкнул альбом — его снимки: {g.title.text()}, {len(g.model.items)}")
QTest.keyClick(d.places, Qt.Key_Up)
check({s.album for s in g.model.items} == {"Camera"} and g.title.text() == "Камера", "стрелкой — соседний альбом")
place(("album", "WhatsApp Images"))
shot("gallery_7_album.png")
g.filters["video"].click()
pump(0.2)
check(g.model.items and all(s.video and s.album == "WhatsApp Images" for s in g.model.items) and g.btn_filter.text() == "Только видео", f"только видео из него: {len(g.model.items)}")
check("снимк" in g.note.text() or "снимок" in g.note.text(), f"и сколько их: {g.note.text()}")
place("all")
g.filters["new"].click()
pump(0.3)
check(len(g.model.items) == len(lib) - len(g.here) and not any(s.id in g.here for s in g.model.items), "«Нет на компьютере» — без уже забранных")
g.filters["all"].click()
pump(0.3)

# удалить с телефона: вопрос, ответ на телефоне, отказ
from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QMessageBox  # noqa: E402
face_, modal_ = [], []


def press_enter():
    box = qapp.activeModalWidget()
    b = next(x for x in box.findChildren(QPushButton) if x.text() == "Убрать")
    img = b.grab().toImage()
    face_.append(img.pixelColor(8, img.height() // 2).name())
    low_ = [x.text()[:20] for x in box.findChildren(QLabel) if x.wordWrap() and x.height() < x.heightForWidth(x.width())]
    tight_ = [x.text() for x in box.findChildren(QPushButton) if x.width() < x.sizeHint().width()]
    mid_ = box.mapToGlobal(box.rect().center()) - w.mapToGlobal(w.rect().center())
    modal_.append((low_, tight_, mid_.manhattanLength() < 4 or w.width() > w.screen().size().width(), box.shade is not None and box.shade.isVisible()))
    w.grab().save(os.path.join(shots, "gallery_12_shade.png"))
    box.grab().save(os.path.join(shots, "gallery_12_ask.png"))
    QTest.keyClick(box, Qt.Key_Return)


QTimer.singleShot(400, press_enter)
said_ = ui_util.ask_yes_no(w, "Убрать 26 снимков в корзину телефона? " + "Вернуть можно 30 дней.\n\n⚠ На компьютере копии нет.\n\nЕсли включено облако, пропадёт и там. Телефон спросит ещё раз.", yes="Убрать", danger=True)
check(modal_ == [([], [], True, True)], f"окно: текст целиком, посередине программы, под ним темно {modal_}")
check(face_ == [w.colors["danger_bg"]] and said_ is False, f"опасное: кнопка красная, а Enter — это «Отмена» ({face_}, {said_})")
asked, yes = [], [False]
ui_util.ask_yes_no = lambda parent, text, **k: asked.append((text, k.get("yes"))) or yes[0]
check(not g.btn_trash.isEnabled() and g.btn_trash.property(ui_util.WHY), "ничего не выбрано — «Удалить» объясняет почему")


def choose(*ids):
    g.view.selectionModel().clearSelection()
    for i in ids:
        g.view.selectionModel().select(g.model.index_of(i), g.view.selectionModel().SelectionFlag.Select)


home = want[0]
away = next(s.id for s in g.model.items if s.id not in g.here)
choose(home, away)
g.btn_trash.click()
text, button = asked[-1]
check("Убрать 2 снимка в корзину телефона?" in text and "30 дней" in text and "Без копии на компьютере: 1" in text and "облако" in text
      and "Телефон спросит ещё раз" in text and button == "Убрать в корзину", f"вопрос говорит всё: {text!r}")
check("trash" not in ph.said and not trashed, "отказался — телефону ничего не сказано")
yes[0], answer[0] = True, "no"
g.btn_trash.click()
check(wait(lambda: g.note.text() == "Ответь на телефоне: убрать 2?"), f"телефон спрашивает — на компьютере сказано: {g.note.text()}")
shot("gallery_8_ask.png")
check(wait(lambda: "не убирать" in g.note.text()) and home in g.model.rows, "отказ на телефоне — всё на месте")
answer[0] = "done"
choose(home)
g.btn_trash.click()
check("На компьютере копии останутся" in asked[-1][0] and "⚠" not in asked[-1][0], "всё есть на компьютере — без тревоги")
kept = g.here[home]
check(wait(lambda: home not in g.model.rows and "В корзине телефона: 1" in g.note.text()), f"убрано: {g.note.text()}")
check(os.path.exists(kept), "файл на компьютере не тронут")
os.remove(g.here[want[1]])
choose(want[1])
g.btn_trash.click()
check("На компьютере копии нет" in asked[-1][0], "копию с диска стёрли секунду назад — вопрос это уже знает")
wait(lambda: want[1] not in g.model.rows)
g.open_big(0)
pump(0.3)
first, second = g.model.items[0].id, g.model.items[1].id
QTest.keyClick(g.big, Qt.Key_Delete)
check(wait(lambda: first not in g.model.rows) and wait(lambda: g.big.shot().id == second and g.big.id == second), "Delete в крупном просмотре — следующий снимок встал на место")
g.big.close()
check(trashed == [home, want[1], first], "и просили ровно о них")

# правая кнопка: открыть, копировать, опасное — красным
from PySide6.QtGui import QGuiApplication  # noqa: E402
clip = QGuiApplication.clipboard()
pic = next(s for s in g.model.items if not s.video and s.id not in g.here and not g.broken(s.id))
menu = g.row_menu(g.model.items.index(pic))
names_ = [a.text() for a in menu.actions() if a.text()]
check(names_ == ["Открыть", "Открыть в Windows", "Копировать", "Забрать на компьютер", "Удалить с телефона"], f"меню: {names_}")
check([a.text() for a in menu.dangers] == ["Удалить с телефона"], "красное — только удаление")
menu.popup(QPoint(0, 0))
pump(0.3)
mimg, act_ = menu.grab().toImage(), menu.dangers[0]
r_, plain_ = menu.actionGeometry(act_), menu.actionGeometry(menu.actions()[0])


def reds(r):
    return sum(c.red() > c.green() + 50 for x in range(r.left(), r.right()) for y in range(r.top(), r.bottom()) for c in [mimg.pixelColor(x, y)])


def left_ink(r):
    back = mimg.pixelColor(r.right() - 3, r.center().y()).lightness()
    return next(x for x in range(r.left() + 4, r.right()) for y in range(r.top() + 3, r.bottom() - 3) if abs(mimg.pixelColor(x, y).lightness() - back) > 70)


check(reds(r_) > 60 and reds(plain_) == 0, f"и это видно на экране ({reds(r_)} красных точек, у «Открыть» {reds(plain_)})")
check(abs(left_ink(r_) - left_ink(plain_)) <= 2, f"красный пункт — в один столбец с остальными ({left_ink(r_)} и {left_ink(plain_)})")
menu.grab().save(os.path.join(shots, "gallery_10_menu.png"))
menu.hide()
next(a for a in menu.actions() if a.text() == "Копировать").trigger()
check(wait(lambda: "Скопировано: 1" in g.said), f"копирую одним щелчком: {g.said}")
files_ = [u.toLocalFile() for u in clip.mimeData().urls()]
check(len(files_) == 1 and os.path.basename(files_[0]) == pic.name and open(files_[0], "rb").read() == lib[pic.id][1], "в буфере — оригинал, байт в байт")
check(abs(os.path.getmtime(files_[0]) - pic.mtime / 1000) < 2, "с датой снимка")
check(pic.id not in g.here and not any(pic.name in x for x in os.listdir(to)), "в папку приёма ничего не попало")
n_ = ph.said.count("lend")
g.copy([pic])
check(ph.said.count("lend") == n_ and "Скопировано: 1" in g.said, "второй раз с телефона не едет")
clips_ = next(s for s in g.model.items if s.video and s.id not in g.here)
g.copy([clips_, pic])
check(wait(lambda: "Скопировано: 2" in g.said) and [os.path.basename(u.toLocalFile()) for u in clip.mimeData().urls()] == [clips_.name, pic.name], "видео копируется так же")
# настоящая картинка — ещё и картинкой, огромная — уменьшенной
from PIL import Image as Im_  # noqa: E402
big_ = os.path.join(root, "big.jpg")
Im_.new("RGB", (9000, 6000), (200, 30, 30)).save(big_)
phone_page.gallery_view.to_clipboard([big_])
check(max(clip.image().width(), clip.image().height()) == 4096, f"огромный снимок в буфер — не больше 4096 точек ({clip.image().width()})")
# открыть: видео — сразу в проигрывателе, с ходом и отменой
film = next(s for s in g.model.items if s.video and s.id not in g.here and not g._path(s))
spot_ = g.model.index_of(film.id)
g.view.scrollTo(spot_)
pump(0.2)
c_ = g.view.visualRect(spot_).center()
opened.clear()
slow_[0] = 0.8
QTest.mouseClick(g.view.viewport(), Qt.LeftButton, Qt.NoModifier, c_)
QTest.mouseDClick(g.view.viewport(), Qt.LeftButton, Qt.NoModifier, c_)
pump(0.3)
check(g.big is None and g.bar.isVisible() and g.btn_cancel.isVisible() and "Открываю" in g.note.text(), f"двойной щелчок по видео — едет, ход виден: {g.note.text()}")
check(not problems(), f"раскладка с ходом {problems()}")
shot("gallery_14_pull.png")
check(wait(lambda: len(opened) == 1) and open(opened[0], "rb").read() == lib[film.id][1] and not g.bar.isVisible(), "и открылось в программе Windows")
other_ = next(s for s in g.model.items if not s.video and s.id not in g.here and not g._path(s))
g.open_outside(other_)
pump(0.2)
g.btn_cancel.click()
check(wait(lambda: ph.said[-1] == "lendstop") and g.fetching is None and not g.bar.isVisible(), "«Отменить» — телефон больше не шлёт")
pump(1)
check(len(opened) == 1 and not g._path(other_), "и отменённое не открылось")
slow_[0] = 0
no_file.add(other_.id)
g.open_outside(other_)
check(wait(lambda: "не отдал" in g.said) and len(opened) == 1, f"телефон файл не отдал — сказано: {g.said}")
g.copy([other_, pic])
check(wait(lambda: "1 из 2" in g.said) and len(clip.mimeData().urls()) == 1, f"отдал не всё — тоже: {g.said}")
no_file.clear()
ph.mute = True
phone_page.gallery_view.STALL, was_ = 0.5, phone_page.gallery_view.STALL
g.open_outside(other_)
check(wait(lambda: "не ответил" in g.said, 5) and g.fetching is None, "телефон молчит — сказано, а не вечное ожидание")
phone_page.gallery_view.STALL, ph.mute = was_, False
job_bad = ph.send("PUT", "/app/lend", b"zzz", X_Job="00" * 8, X_Id=pic.id, X_Name="x")
check(job_bad == 409, f"чужой файл без просьбы не принимаем ({job_bad})")
g.can_lend = False
check("Обнови Duplio" in g.why_no_file([other_]) and not g.why_no_file([pic]), "прежнее приложение так не умеет — сказано, а что уже здесь — можно")
g.can_lend = True
two_ = [s for s in g.model.items if not s.video and s.id not in g.here][1:3]
choose(*(s.id for s in two_))
w.activateWindow()
g.view.setFocus()
pump(0.2)
QTest.keySequence(g.view, "Ctrl+C")
check(wait(lambda: "Скопировано: 2" in g.said), "Ctrl+C — оба выбранных")
g.open_big(g.model.items.index(film))
pump(0.3)
check(g.big.btn_open.text() == "Смотреть видео", "крупно у видео — «Смотреть видео»")
g.big.grab().save(os.path.join(shots, "gallery_11_big.png"))
QTest.mouseClick(g.big.view, Qt.LeftButton, Qt.NoModifier, g.big.view.rect().center())
check(len(opened) == 2, "щелчок по кадру — тоже")
g.big.btn_copy.click()
check(wait(lambda: "Скопировано: 1" in g.big.note.text()), "«Копировать» есть и в крупном просмотре")
check([a.text() for a in g.row_menu(g.model.items.index(pic), big=g.big).actions() if a.text()][:2] == ["Открыть в Windows", "Копировать"], "и меню правой кнопки там же")
g.big.close()
g.view.selectionModel().clearSelection()
pump(0.2)
total = len(g.model.items)

# связь пропала и вернулась
d._rest(sure=True)
check(d.step_text.text() == "На связи" and d.bar.kind == "wait", "итог приёма постоял — снова видно, что телефон на связи")
ph.close()
check(wait(lambda: not g.online) and len(g.model.items) == total and "не на связи" in g.note.text() and d.step_text.text() == "Не на связи", f"связь пропала — снимки на экране, но сказано: {g.note.text()}")
check(not g.btn_take.isEnabled(), "и забрать пока нельзя")
shot("gallery_4_off.png")
add(3002, -1)
quiet[0] = True
ph = FakePhone()
check(wait(lambda: g.online and g.model.items[0].id == 3002), "вернулась — список спрошен заново, новый снимок на месте")

check("ещё раз" not in g.trash_text(g.model.items[:1]), "телефон разрешил не спрашивать — и вопрос об этом молчит")

# окно спрятали — телефон не тревожим
w.hide()
check(wait(lambda: ph.said and ph.said[-1] == "rest"), "свернули в трей — телефон отдыхает")
w.show()
w.resize(w.minimumSize())
pump(0.5)
check(not problems(), f"окно минимального размера {problems()}")
shot("gallery_5_min.png")
check(g.model.cols == g._cols() and all(n % g.model.cols == 0 for n, (_s, day) in enumerate(g.model.cells) if day), "ширина другая — дни разложены заново")
check(rows_ok(), "и ряды снова полные")
QTest.mouseClick(g.view.viewport(), Qt.LeftButton, Qt.NoModifier, rect(0).center())
pump(0.2)
check(not problems(), f"и с выбранным {problems()}")
place(("album", "WhatsApp Images"))
pump(0.2)
check(not problems(), f"и в альбоме {problems()}")
shot("gallery_9_min_album.png")
place("all")

# большая галерея
for n in range(4000, 40000):
    lib[n] = [[n, 0, NOW - 10 ** 11 - n * 60_000, 5, NOW, f"{n}.jpg", 0, "Camera"], b"12345"]
data = {"access": 2, "all": [v[0] for v in lib.values()]}
start = time.perf_counter()
g._listed((ME, data))
took = time.perf_counter() - start
pump(0.05)
check(took < 1.0 and len(g.model.items) > 38000, f"39 000 снимков окно держит {took:.2f} с")
steps = []
for n in range(20):
    t = time.perf_counter()
    g.view.verticalScrollBar().setValue(n * 900)
    qapp.processEvents()
    steps.append(time.perf_counter() - t)
check(sorted(steps)[10] < 0.05, f"листается плавно: {sorted(steps)[10] * 1000:.0f} мс на шаг")

ph.close()
wait(lambda: not g.online)
d.rc.unpair(ME)
check(wait(lambda: not g.model.items and not d.places.isVisible()), "телефон отключили — его снимков на вкладке больше нет")
check(not slot_errors, f"ошибок в окне нет {slot_errors[:1]}")
g_dir = phone_page.gallery_view.gallerycore.WORK
w.quit_app()
check(os.listdir(g_dir), "вышли, а скопированное ещё в буфере — вставить можно")
clip.setText("другое")
phone_page.gallery_view.forget_copied()
check(not os.path.exists(g_dir), "в буфере уже другое — копий снимков на диске нет")
clip.clear()
print("ИТОГ:", "всё хорошо" if not fails else f"провалов {len(fails)}")
sys.exit(1 if fails else 0)
