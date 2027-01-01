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
import shiboken6  # noqa: E402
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


# «сейчас» — всегда 02:05 сегодняшнего дня: от часа зависит, сколько снимков в каждом дне, и днём проверка колеса краснела
NOW = int(time.mktime((*time.localtime()[:3], 2, 5, 0, 0, 0, -1)) * 1000)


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


lends, slow_, no_file, job_, gets_, films_ = [True], [0.0], set(), [""], [0], []
quiet, answer, trashed = [False], ["done"], []


class FakePhone:
    """Отвечает, как Shelf.java."""

    def __init__(self, me=ME, key=KEY, own=None):
        self.me, self.key, self.lib = me, key, lib if own is None else own
        self.said, self.asked, self.mute, self.turn, self.listed = [], [], False, threading.Lock(), 0
        self.ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        self.ctx.check_hostname, self.ctx.verify_mode = False, ssl.CERT_NONE
        raw = socket.create_connection(("127.0.0.1", w.phone.rc.port), 10)
        raw.settimeout(None)
        self.sock = self.ctx.wrap_socket(raw)
        self.sock.sendall(f"GET /app/live HTTP/1.1\r\nX-Duplio: {me}.{key}\r\n\r\n".encode())
        self.f = self.sock.makefile("rb")
        while self.f.readline().strip():
            pass
        self.say(about={"can": ["gallery", "trash", "getstop", "film", "read"] + ["lend"] * lends[0], "quiet": quiet[0]})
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
        c.request(method, path, body, {"X-Duplio": f"{self.me}.{self.key}"} | {k.replace("_", "-"): str(v) for k, v in head.items()})
        code = c.getresponse().status
        c.close()
        return code

    def do(self, m):
        if m["do"] == "list":
            with self.turn:                               # как настоящий телефон: списки — по одному, по очереди
                self.send("POST", "/app/gallery", json.dumps({"access": 2, "all": [v[0] for v in list(self.lib.values())]}))
                self.listed += 1
        elif m["do"] == "read":
            i = m["ids"][0]
            self.send("PUT", "/app/lend", lib[i][1], X_Job=m["job"], X_Id=i)
        elif m["do"] == "thumbs":
            self.asked += m["ids"]
            body = b"".join(struct.pack(">QI", i, len(j)) + j for i in m["ids"] for j in [jpeg(i if self.me == ME else i + 7, m["side"]) if i != 2999 else b""])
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
        elif m["do"] == "film":
            films_.append(m["from"])
            data = lib[m["ids"][0]][1][m["from"]:]
            try:
                self.send("PUT", "/app/lend", data, X_Job=m["job"], X_Id=m["ids"][0], X_From=m["from"])
            except OSError:
                pass                                       # компьютер попросил другое место
        elif m["do"] == "getstop":
            gets_[0] += 1
        elif m["do"] == "get":
            mine = gets_[0]
            for i in m["ids"]:
                time.sleep(slow_[0])
                if mine != gets_[0]:
                    return
                r, data = self.lib[i]
                self.send("PUT", "/app", data, X_Name=r[5], X_Batch=f"g{id(m)}", X_Total=len(m["ids"]), X_Mtime=r[4], X_Bytes=sum(len(self.lib[x][1]) for x in m["ids"]))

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
d.rc.phones[0]["at"] = ["127.0.0.1", 9]
d._linked("")
check(d.idle.isVisible() and d.idle.text().startswith("Телефон пока не на связи") and d.step_text.text() == "Не на связи" and not problems(),
      f"телефон держал связь, но её нет — так и сказано: {d.step_text.text()} {problems()}")
d._phone_seen()                                  # приложение открыли, оно нас видит, а постоянной связи ещё нет
check(not d.grid.count() and d.step_text.text() == "Не на связи", f"слева — то же, что в галерее: связи нет ({d.step_text.text()})")
shot("gallery_0_away.png")
del d.rc.phones[0]["at"]
d._linked("")
check(d.idle.text().startswith("Телефон подключён") and d.step_text.text() == "Жду файлы", "без постоянной связи — прежняя подсказка")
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
    QTest.mouseClick(g.view.viewport(), Qt.LeftButton, Qt.ControlModifier, rect(row).center())
want = [s.id for s in g.selected()]
check(len(want) == 2 and g.note.text().startswith("выбрано: 2 · "), f"щёлкнул два: {g.note.text()}")
shot("gallery_2_chosen.png")
check(g.btn_none.isVisible(), "выбрано — рядом «×», чтобы снять")
g.btn_none.click()
check(not g.selected() and not g.btn_none.isVisible(), "«×» — выделения нет")
# как в Проводнике: щелчок выделяет один, Ctrl и Shift добавляют, двойной открывает
def tap(p, mod=Qt.NoModifier):
    QTest.mouseClick(g.view.viewport(), Qt.LeftButton, mod, p)


def ids(*rows):
    return [g.model.items[k].id for k in rows]


def chosen_ids():
    return [s.id for s in g.selected()]


opened.clear()
tap(rect(0).center())
check(chosen_ids() == ids(0) and g.btn_none.isVisible(), "щелчок — выделен")
tap(rect(2).center())
check(chosen_ids() == ids(2), "щёлкнул другой — выделен только он")
tap(rect(2).center())
check(chosen_ids() == ids(2), "ещё раз по нему же — остаётся: это может быть начало двойного")
tap(rect(4).center(), Qt.ControlModifier)
tap(rect(0).center(), Qt.ControlModifier)
check(chosen_ids() == ids(0, 2, 4), "с Ctrl — добавляются")
tap(rect(2).center(), Qt.ControlModifier)
check(chosen_ids() == ids(0, 4), "с Ctrl по выделенному — снят только он")
tap(rect(1).center())
tap(rect(4).center(), Qt.ShiftModifier)
check(chosen_ids() == ids(1, 2, 3, 4), "с Shift — всё от одного до другого")
tap(rect(3).center())
check(chosen_ids() == ids(3), "щелчок по одному из выделенных — остался он один")
gap_ = next(n for n, (s, _d) in enumerate(g.model.cells) if s is None)
g.view.scrollTo(g.model.index(gap_))
tap(g.view.visualRect(g.model.index(gap_)).center())
check(not g.selected() and not g.btn_none.isVisible(), "щелчок по пустому месту — выделения нет")
g.view.scrollToTop()
w.activateWindow()
g.view.setFocus()
tap(rect(0).center())
QTest.keyClick(g.view, Qt.Key_Escape)
check(not g.selected(), "Esc — выделения нет")
QTest.mouseClick(g.view.viewport(), Qt.RightButton, Qt.NoModifier, rect(1).center())
check(chosen_ids() == ids(1), "правая кнопка выделяет тот, по которому щёлкнули")
tap(rect(3).center(), Qt.ControlModifier)
QTest.mouseClick(g.view.viewport(), Qt.RightButton, Qt.NoModifier, rect(1).center())
check(chosen_ids() == ids(1, 3), "а выделенные вместе не сбрасывает")
pump(0.4)
check(not opened and g.fetching is None, "и ничего из этого не открывает")
g.view.clearSelection()
g.view.scrollToTop()
for row in (0, 2):
    QTest.mouseClick(g.view.viewport(), Qt.LeftButton, Qt.ControlModifier, rect(row).center())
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
pump(0.1)
check(places()[-1] == "Принятое 2" and not problems(), f"и слева счёт: {places()[-1]} {problems()}")
place("all")
check(wait(lambda: "rest" in ph.said and "list" in ph.said[ph.said.index("rest"):]), "вернулся — список свежий")

# рамка мышью: всё подряд до курсора, а не прямоугольник
from PySide6.QtCore import QEvent, QPointF  # noqa: E402
from PySide6.QtGui import QKeySequence, QMouseEvent, QWheelEvent  # noqa: E402
LAST = {}


def move(view, p):
    """Движение с нажатой кнопкой."""
    p = QPointF(p)
    LAST[view] = p
    qapp.sendEvent(view.viewport(), QMouseEvent(QEvent.MouseMove, p, view.viewport().mapToGlobal(p), Qt.NoButton, Qt.LeftButton, Qt.NoModifier))


def sweep(view, a, b, mod=Qt.NoModifier):
    QTest.mousePress(view.viewport(), Qt.LeftButton, mod, a)
    for k in range(1, 9):
        move(view, a + (b - a) * k / 8)


def drop(view):
    QTest.mouseRelease(view.viewport(), Qt.LeftButton, Qt.NoModifier, LAST[view].toPoint())


one_ = [s for s in g.all][:8] + [next(s for s in g.all if day_name(s.when) != day_name(g.all[0].when) and day_name(s.when) != day_name(g.all[8].when))]
older_ = [s for s in g.all if day_name(s.when) == day_name(one_[-1].when)][0]
few_ = [s for s in g.all if s.when > older_.when] + [older_]           # последний день — из одного снимка
g._shown = lambda: few_                                   # телефон может прислать список посреди проверки
g._refresh(top=True)
g.view.scrollToBottom()
pump(0.3)
n_ = len(g.model.items)
low_ = [k for k in range(n_) if rect(k).top() >= 0]
top_ = next(k for k in low_ if rect(k).left() == rect(low_[0]).left())
check(sum(bool(day) for _s, day in g.model.cells[g.model.rows[g.model.items[n_ - 1].id]:]) == 1 and rect(n_ - 1).left() == rect(top_).left(), "внизу — день из одного снимка")
sweep(g.view, rect(top_).center(), rect(n_ - 1).center())
got_ = [s.id for s in g.selected()]
check(got_ == [s.id for s in g.model.items[top_:]], f"рамка до одинокого снимка — выделено всё подряд ({len(got_)} из {n_ - top_}), а не первый столбик")
shot("gallery_15_sweep.png")
drop(g.view)
check([s.id for s in g.selected()] == got_, "отпустил — выделение на месте")
g.view.clearSelection()
back_ = next(k for k in low_ if k > top_ and rect(k).top() > rect(top_).top())
QTest.mousePress(g.view.viewport(), Qt.LeftButton, Qt.NoModifier, rect(top_).center())
for k in (n_ - 1, back_):
    move(g.view, rect(k).center())
check([s.id for s in g.selected()] == [s.id for s in g.model.items[top_:back_ + 1]], f"повёл назад — лишнее снялось {len(g.selected())} из {back_ + 1 - top_}")
drop(g.view)
pads_ = [k for k, (s, _d) in enumerate(g.model.cells) if s is None and g.view.visualRect(g.model.index(k)).top() > 0]
g.view.clearSelection()
sweep(g.view, rect(top_).center(), rect(top_ + 1).center())
move(g.view, g.view.visualRect(g.model.index(pads_[-1])).center())
upto_ = sum(top_ <= k and g.model.rows[s.id] < pads_[-1] for k, s in enumerate(g.model.items))
check(len(g.selected()) == upto_ > 2, f"мышь над пустым местом в конце дня — выделено всё до него {len(g.selected())} из {upto_}")
drop(g.view)
g.view.clearSelection()
sweep(g.view, rect(n_ - 1).center(), rect(top_).center())
check(len(g.selected()) == n_ - top_, "снизу вверх — так же")
drop(g.view)
g.view.clearSelection()
g.view.scrollToTop()
pump(0.2)
QTest.mouseClick(g.view.viewport(), Qt.LeftButton, Qt.ControlModifier, rect(0).center())
sweep(g.view, rect(3).center(), rect(4).center(), Qt.ControlModifier)
drop(g.view)
check([s.id for s in g.selected()] == [g.model.items[k].id for k in (0, 3, 4)], "с Ctrl — прежнее остаётся")
g.view.clearSelection()
sweep(g.view, rect(0).center(), rect(1).center())
drop(g.view)
sweep(g.view, rect(3).center(), rect(4).center())
drop(g.view)
check([s.id for s in g.selected()] == [g.model.items[k].id for k in (3, 4)], "вторая рамка без Ctrl — начинает заново")
g.view.clearSelection()
opened.clear()
QTest.mousePress(g.view.viewport(), Qt.LeftButton, Qt.NoModifier, rect(2).center())
move(g.view, rect(2).center() + QPoint(4, 3))
drop(g.view)
check(chosen_ids() == ids(2) and not opened, "рука дрогнула на пару точек — это щелчок, а не рамка")
sweep(g.view, rect(2).center(), rect(4).center())
drop(g.view)
check(chosen_ids() == ids(2, 3, 4), "рамку можно вести и с выделенного снимка")
g.view.clearSelection()
g.cancel()
bar_ = g.view.verticalScrollBar()
sweep(g.view, rect(1).center(), rect(2).center())
spot_ = LAST[g.view]
for _ in range(40):                                        # крутит колесо, не отпуская кнопку
    qapp.sendEvent(g.view.viewport(), QWheelEvent(spot_, g.view.viewport().mapToGlobal(spot_), QPoint(0, 0), QPoint(0, -120), Qt.LeftButton, Qt.NoModifier, Qt.NoScrollPhase, False))
at_ = g.view.indexAt(spot_.toPoint())
sel_ = g.selected()
check(bar_.value() > 300 and len(sel_) > g.model.cols * 3 and sel_ == g.model.items[1:1 + len(sel_)] and (at_.data(phone_page.gallery_view.SHOT_ROLE) in sel_ or at_.data(phone_page.gallery_view.SHOT_ROLE) is None),
      f"нажал наверху и крутил колесом — выделено всё пройденное: {len(sel_)}")
drop(g.view)
g.view.clearSelection()
del g._shown
g._refresh(top=True)
pump(0.2)
n_ = len(g.model.items)

# выделить все
check(g.btn_all.isVisible() and "Выделить все" in g.btn_all.toolTip() and not problems(), f"кнопка «Выделить все» на месте {problems()}")
t_ = time.perf_counter()
g.btn_all.click()
took_ = time.perf_counter() - t_
check(len(g.selected()) == n_ and not g.btn_all.isVisible() and g.btn_none.isVisible(), f"нажал — выделены все {len(g.selected())}, рядом «×» ({took_:.2f} с)")
g.filters["video"].click()
pump(0.2)
g.view.clearSelection()
g.btn_all.click()
check(g.selected() and all(s.video for s in g.selected()) and len(g.selected()) == len(g.model.items), "в «Только видео» — все видео, и только они")
g.filters["all"].click()
g.view.clearSelection()
w.activateWindow()
g.view.setFocus()
pump(0.2)
QTest.keySequence(g.view, QKeySequence(QKeySequence.SelectAll))
check(len(g.selected()) == len(g.model.items) == 3000, "Ctrl+A — тоже все")
g.view.clearSelection()

# вид: размер карточек, без дней, имена
def look(row):
    """Как человек: «Вид» → строка."""
    g.btn_look.click()
    pump(0.1)
    ok_ = d.looks.isVisible() and row.isVisible()
    QTest.mouseClick(row, Qt.LeftButton, Qt.NoModifier, row.rect().center())
    d.looks.hide()
    pump(0.4)
    return ok_


g.view.scrollToTop()
cols_, pic_ = g.model.cols, g.view.itemDelegate().box(rect(0), g.model.index(0)).height()
choose_ = g.model.items[40].id
g.view.selectionModel().select(g.model.index_of(choose_), g.view.selectionModel().SelectionFlag.Select)
check(look(d.sizes["small"]) and g.model.cols > cols_ and rows_ok(), f"мелкие — в ряду больше: {cols_} → {g.model.cols}")
check(g.view.itemDelegate().box(rect(0), g.model.index(0)).height() < pic_ and spaces()[0][1] == phone_page.SHOT_GAP + phone_page.DAY_H, f"и ниже, просветы прежние: {spaces()}")
shot("gallery_18_small.png")
check(look(d.sizes["big"]) and g.model.cols < cols_ and rows_ok(), f"крупные — меньше: {g.model.cols}")
shot("gallery_19_big.png")
check([s.id for s in g.selected()] == [choose_], "выбранное осталось выбранным")
look(d.sizes["medium"])
check(g.model.cols == cols_ and rows_ok(), "средние — как было")
check(look(d.look_days) and len(g.model.cells) == len(g.model.items) and not any(day for _s, day in g.model.cells) and rows_ok(), "без дней — все подряд, без пустых мест")
top_px = g.view.visualRect(g.model.index(0)).height()
check(top_px == g.view.cell.height(), "и место под название дня не занято")
shot("gallery_20_flat.png")
name_h = g.view.cell.height()
check(look(d.look_names) and g.view.cell.height() > name_h and g.view.itemDelegate().look(g.model.index(0))[4] == g.model.items[0].name, "имена — под снимками")
shot("gallery_21_names.png")
check(cfg["phone_days"] is False and cfg["phone_names"] is True and cfg["phone_size"] == "medium", "выбор запомнен")
look(d.look_names)
look(d.look_days)
check(spaces() == [("день", phone_page.SHOT_GAP + phone_page.DAY_H), ("ряд", phone_page.SHOT_GAP)], f"дни вернулись: {spaces()}")
g.view.clearSelection()
icons_ = [g.btn_all, g.btn_trash, g.btn_take, g.btn_look, d.btn_clear, d.btn_all]
check(all(not b.text() and b.toolTip() and b.accessibleName() for b in icons_), "кнопки — значками, слова — в подсказке")

# «Каждый раз спрашивать, куда»
pick_ = [s for s in g.model.items if s.id not in g.here and not s.video][40:42]
picked_, asked_dirs, real_ask = os.path.join(to, "..", "Отпуск-" + os.path.basename(to)), [], phone_page.QFileDialog.getExistingDirectory
picked_ = os.path.normpath(picked_)
os.makedirs(picked_)
atexit.register(shutil.rmtree, picked_, True)
answer_ = [""]
phone_page.QFileDialog.getExistingDirectory = lambda _w, title, start: (asked_dirs.append((title, start)), answer_[0])[1]
d.ask.click()
check(cfg["phone_ask"] and d.ask.isChecked(), "включил «Каждый раз спрашивать, куда»")
n = ph.said.count("get")
g.take(pick_)
pump(0.2)
check(asked_dirs == [("Куда сохранить: 2 файла", d.rc.folder)] and ph.said.count("get") == n and not g.asked, f"спросил; «Отмена» — ничего не едет: {asked_dirs}")
answer_[0], main_ = picked_, d.rc.folder
g.take(pick_)
check(wait(lambda: all(s.id in g.here for s in pick_)), "выбрал папку — забрал, и галерея это знает")
check(sorted(os.listdir(picked_)) == sorted(s.name for s in pick_) and d.rc.folder == main_ == d.folder_from_cfg(), "лежат в выбранной, а общая папка прежняя")
d.ask.click()
n = len(asked_dirs)
rest_ = [s for s in g.model.items if s.id not in g.here and not s.video][50:51]
g.take(rest_)
check(wait(lambda: rest_[0].id in g.here) and len(asked_dirs) == n and os.path.dirname(g.here[rest_[0].id]) == main_, "выключил — сразу в общую, без вопроса")
phone_page.QFileDialog.getExistingDirectory = real_ask
wait(lambda: not d.busy)


def green_(s):
    """Сколько зелёных точек отметки «На ПК» в клетке снимка s."""
    at = g.model.index_of(s.id)
    g.view.scrollTo(at)
    pump(0.2)
    im = g.view.viewport().grab(g.view.visualRect(at)).toImage()
    return sum(im.pixelColor(x, y).name() == phone_page.HERE for x in range(im.width()) for y in range(im.height()))


one_ = rest_[0]
check(green_(one_) > 300, f"скачал — на снимке видно «На ПК» ({green_(one_)})")
g.view.viewport().grab().save(os.path.join(shots, "gallery_here.png"))
os.remove(g.here[one_.id])                                # удалили в Проводнике: программе никто не сказал
check(wait(lambda: one_.id not in g.here, 8) and green_(one_) == 0, "файл с компьютера удалили — отметка пропала сама")
for s in pick_:                                           # дальше — с чистого листа
    os.remove(g.here[s.id])
cfg["phone_folders"] = []
d.clear_list()
g.files_came()
wait(lambda: not any(s.id in g.here for s in pick_ + rest_))

# «Забрать» можно остановить
slow_[0] = 0.4
no_ = g.count_no
for _ in range(15):                                       # файлы идут один за другим
    g.files_came()
    pump(0.1)
check(g.count_no >= no_ + 2, f"файлы идут подряд — отметки ставятся по ходу, а не в конце ({g.count_no - no_})")
some_ = [s for s in g.model.items if s.id not in g.here and not s.video][20:30]
g.take(some_)
pump(0.1)
check(g.btn_cancel.isVisible() and g.btn_cancel.isEnabled() and not problems(), f"забираю — рядом «Отменить» {problems()}")
shot("gallery_16_take.png")
wait(lambda: d.rc.state()[0] >= 2)
qapp.sendEvent(d.step_text, QEvent(QEvent.Enter))
pump(0.9)
check(d.tip.isVisible() and d.tip.head.text() == d.step_text.text().split(" · ")[0].replace(chr(160), " ") and 0 < d.tip.bar.value() < 1000, f"навёл на «Принимаю» — подсказка с ходом: {d.tip.head.text()}, {d.tip.bar.value()}")
was_tip = d.tip.bar.value(), d.tip.speed.text()
check("/с" in was_tip[1] and "осталось" in d.tip.left.text() and " из " in d.tip.left.text(), f"скорость и сколько осталось: {was_tip[1]} | {d.tip.left.text()}")
d.tip.grab().save(os.path.join(shots, "gallery_17_tip.png"))
pump(1)
check(d.tip.bar.value() > was_tip[0], f"и живая: {was_tip[0]} → {d.tip.bar.value()}")
qapp.sendEvent(d.step_text, QEvent(QEvent.Leave))
check(d.tip.isHidden(), "увёл мышь — подсказки нет")
qapp.sendEvent(d.bar, QEvent(QEvent.Enter))
pump(0.1)
check(d.tip.isVisible(), "и на кольце она же")
wait(lambda: any(s.id in g.here for s in some_))
check(g.note.text() == f"забираю: {len(g.asked)}" and 0 < len(g.asked) < 10, f"счёт убывает по ходу: {g.note.text()}")
g.btn_cancel.click()
check(ph.said and wait(lambda: "getstop" in ph.said) and not g.asked and not g.btn_cancel.isVisible() and g.note.text() == "Остановлено", f"«Отменить» — телефон остановлен: {g.note.text()}")
pump(1.5)
kept_ = sum(s.id in g.here for s in some_)
check(0 < kept_ < 10 and all(open(g.here[s.id], "rb").read() == lib[s.id][1] for s in some_ if s.id in g.here), f"что успело — осталось целым ({kept_} из 10), остальное не едет")
check(d.tip.isHidden(), "приём кончился — подсказки о ходе нет")
check(wait(lambda: not d.busy) and "не прислал" not in d.step_text.text(), f"и счёт закончен, а не ждёт: {d.step_text.text()}")
g.take(some_[-1:])
slow_[0] = 0
check(wait(lambda: some_[-1].id in g.here), "после отмены «Забрать» работает снова")
slow_[0] = 0.5
g.take(some_[-3:-1])
g.btn_cancel.click()
pump(1)
check(not d.busy and d.step_text.text() != "Принято: 0 · 0 Б", f"отменил раньше первого файла — без «Принято: 0»: {d.step_text.text()}")
slow_[0], g.can_stop = 0, False
g.asked = {1}
g._sync()
check(not g.btn_cancel.isEnabled() and "Обнови Duplio" in g.btn_cancel.property(ui_util.WHY), "прежнее приложение останавливаться не умеет — сказано")
g.asked, g.can_stop = set(), True
g._say("")
for s in some_:                                           # дальше счёт забранного — с чистого листа
    if s.id in g.here:
        os.remove(g.here[s.id])
d.clear_list()
g.files_came()
check(wait(lambda: not any(s.id in g.here for s in some_)), "файлы стёрли — галерея это видит")

# двойной щелчок — сразу в программе Windows
pump(0.4)
photo_ = next(s for s in g.model.items[3:] if not s.video and s.id not in g.here)
g.view.scrollTo(g.model.index_of(photo_.id))
pump(0.2)
spot = rect(g.model.items.index(photo_)).center()
opened.clear()
def dbl(p, mod=Qt.NoModifier):
    """Настоящий двойной щелчок: нажал-отпустил и нажал-отпустил ещё раз."""
    tap(p, mod)
    QTest.mouseDClick(g.view.viewport(), Qt.LeftButton, mod, p)


tap(spot)
pump(0.8)
check(not opened and g.fetching is None and chosen_ids() == [photo_.id], "один щелчок по фото — только выделил")
dbl(spot)
check(wait(lambda: len(opened) == 1) and open(opened[0], "rb").read() == lib[photo_.id][1], "двойной — в программе Windows, оригинал")
pump(0.4)
check(len(opened) == 1 and chosen_ids() == [photo_.id], f"открылось один раз, снимок остался выделен ({len(opened)})")
dbl(spot, Qt.ControlModifier)
pump(0.3)
check(len(opened) == 1, "двойной с Ctrl — это выделение, не открываем")
g.view.setFocus()
tap(spot)
QTest.keyClick(g.view, Qt.Key_Return)
check(wait(lambda: len(opened) == 2), "Enter — тоже открывает")
opened.clear()
g.view.clearSelection()
g.view.scrollToTop()

# большое видео — проигрывателю по адресу, не дожидаясь всего файла
import urllib.request  # noqa: E402
import streamcore  # noqa: E402
played = []
ui_util.play = lambda exe, url: played.append((exe, url)) or True
streamcore.player, player_was = lambda ext: "C:/player.exe", streamcore.player
add(5000, 1, video=1, name="Большое видео.mp4")
lib[5000][1] = rnd.randbytes(streamcore.SMALL + 5_000_000)
lib[5000][0][3] = len(lib[5000][1])
ph.send("POST", "/app/gallery", json.dumps({"access": 2, "add": [lib[5000][0]], "gone": []}))
wait(lambda: 5000 in g.model.rows)
bigv = next(s for s in g.model.items if s.id == 5000)
lends_n = ph.said.count("lend")
g.view.scrollToTop()
pump(0.2)
opened.clear()
dbl(rect(g.model.items.index(bigv)).center())
check(wait(lambda: len(played) == 1) and not opened and ph.said.count("lend") == lends_n and g.fetching is None and played[0][1].startswith("http://127.0.0.1:"), f"большое видео — сразу проигрывателю, файл целиком не ждём: {played}")
check("Играет" in g.said, f"и сказано: {g.said}")
got_v = []


def view(a, b):
    q = urllib.request.Request(played[0][1], headers={"Range": f"bytes={a}-{b}"})
    got_v.append(urllib.request.build_opener(urllib.request.ProxyHandler({})).open(q, timeout=15).read())


for a_, b_ in ((0, 999), (30_000_000, 30_000_999)):
    t = threading.Thread(target=view, args=(a_, b_))
    t.start()
    wait(lambda: not t.is_alive())
check(got_v == [lib[5000][1][:1000], lib[5000][1][30_000_000:30_001_000]], f"начало и середина — байт в байт, телефон слал с {films_[:4]}")
check(wait(lambda: g.loans.ready(bigv)), "досмотрели — файл собрался целиком")
with open(g.loans.ready(bigv), "rb") as f_:
    check(f_.read() == lib[5000][1], "и он точно такой же")
g.open_outside(bigv)
check(len(played) == 1 and wait(lambda: len(opened) == 1), "второй раз — обычный файл")
opened.clear()
streamcore.player = lambda ext: ""
add(5001, 1, video=1, name="Другое.mp4")
lib[5001][1] = rnd.randbytes(streamcore.SMALL + 1000)
lib[5001][0][3] = len(lib[5001][1])
ph.send("POST", "/app/gallery", json.dumps({"access": 2, "add": [lib[5001][0]], "gone": [5000]}))
wait(lambda: 5001 in g.model.rows)
g.open_outside(next(s for s in g.model.items if s.id == 5001))
check(wait(lambda: len(opened) == 1) and len(played) == 1, "проигрыватель по адресу не умеет — привозим файл, как раньше")
streamcore.player = player_was
del lib[5000], lib[5001]
ph.send("POST", "/app/gallery", json.dumps({"access": 2, "add": [], "gone": [5001]}))
wait(lambda: 5001 not in g.model.rows)
g._say("")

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
g.trashing = 5
ph.say(trash="part", left=2)
check(wait(lambda: "В корзине телефона: 3. Не поддались: 2" in g.said), f"часть осталась на телефоне — так и сказано: {g.said}")
check(os.path.exists(kept), "файл на компьютере не тронут")
os.remove(g.here[want[1]])
choose(want[1])
g.btn_trash.click()
check("На компьютере копии нет" in asked[-1][0], "копию с диска стёрли секунду назад — вопрос это уже знает")
wait(lambda: want[1] not in g.model.rows)
first = g.model.items[0].id
choose(first)
w.activateWindow()
g.view.setFocus()
pump(0.2)
QTest.keyClick(g.view, Qt.Key_Delete)
check(wait(lambda: first not in g.model.rows), "Delete — тот же вопрос, и снимок убран")
check(trashed == [home, want[1], first], "и просили ровно о них")

# правая кнопка: открыть, копировать, опасное — красным
from PySide6.QtGui import QGuiApplication  # noqa: E402
clip = QGuiApplication.clipboard()
pic = next(s for s in g.model.items if not s.video and s.id not in g.here and not g.broken(s.id))
menu = g.row_menu(g.model.items.index(pic))
names_ = [a.text() for a in menu.actions() if a.text()]
check(names_ == ["Открыть", "Копировать", "Забрать на компьютер", "Удалить с телефона"], f"меню: {names_}")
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
dbl(c_)
pump(0.3)
check(g.bar.isVisible() and g.btn_cancel.isVisible() and "Открываю" in g.note.text(), f"двойной щелчок по видео — едет, ход виден: {g.note.text()}")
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
QTest.mouseClick(g.view.viewport(), Qt.LeftButton, Qt.ControlModifier, rect(0).center())
pump(0.2)
check(not problems(), f"и с выбранным {problems()}")
place(("album", "WhatsApp Images"))
pump(0.2)
check(not problems(), f"и в альбоме {problems()}")
shot("gallery_9_min_album.png")
place("all")

# два телефона: номера снимков у них совпадают, а снимки разные
HER, HER_KEY = "aabbccddeeff0011", "cd" * 32
hers = {i: [[i, 0, NOW - i * 60_000, 4000 + i, NOW // 1000 * 1000, f"her{i}.jpg", 0, "Camera"], rnd.randbytes(4000 + i)] for i in range(2981, 3000)}
d.rc.phones.append({"id": HER, "name": "Телефон мамы", "secret": HER_KEY, "added": 0})
d._paired()
mine_ = len(g.all)
check([a.text() for a in d.phones_menu().actions()][:2] == ["S24 Ultra", "Телефон мамы · не на связи"] and d.btn_phones.text() == "S24 Ultra", "телефонов два — в меню оба, слева имя того, чьи снимки")
ph2 = FakePhone(HER, HER_KEY, hers)
check(wait(lambda: d.phones_menu().actions()[1].text() == "Телефон мамы") and g.phone == ME and len(g.all) == mine_, "второй появился — галерея сама не перескочила")
one_id = 2990
wait(lambda: g.pics.get(one_id) or not g.pics.want([one_id]))
d.phones_menu().actions()[1].trigger()
check(wait(lambda: len(g.all) == len(hers)) and g.phone == HER and g.online and d.btn_phones.text() == "Телефон мамы", f"выбрал второй — его снимки и имя: {len(g.all)}")
check(d.phones_menu().actions()[1].isChecked() and settings.load()["phone_gallery"] == HER and places()[0] == f"Все снимки {len(hers)}", "отмечен в меню и запомнен, альбомы — его")
check(wait(lambda: g.pics.get(one_id)) and g.pics.get(one_id) == jpeg(one_id + 7, 320), "картинка с тем же номером — со второго телефона")
g.on_thumbs(ME, 320, {one_id: jpeg(one_id, 320)})
check(g.pics.get(one_id) == jpeg(one_id + 7, 320), "опоздавшая картинка первого в чужую галерею не попала")
g.trashing = 1
d.rc.live.on_trash(ME, "done")
pump(0.1)
check(g.trashing == 1, "и ответ первого про корзину — тоже")
g.trashing = 0
s2_ = g.all[0]
g.take([s2_])
check(wait(lambda: s2_.id in g.here) and open(g.here[s2_.id], "rb").read() == hers[s2_.id][1], "«Забрать» — файл со второго, байт в байт")
give_ = os.path.join(root, "для мамы.txt")
with open(give_, "wb") as f_:
    f_.write(b"12")
real_pick, titles_ = phone_page.QFileDialog.getOpenFileNames, []
phone_page.QFileDialog.getOpenFileNames = lambda _w, title: (titles_.append(title), ([give_], ""))[1]
d.btn_send.click()
phone_page.QFileDialog.getOpenFileNames = real_pick
check(titles_ == ["Что отправить на «Телефон мамы»"] and len(d.rc.out(HER)) == 1 and not d.rc.out(ME), "файл уходит показанному телефону, другой его не видит")
check(d.btn_send.text() == "На «Телефон мамы»" and d.btn_unsend.isVisible() and not problems(), f"и на кнопке видно, кому: {d.btn_send.text()} {problems()}")
shot("gallery_18_two.png")
ph2.close()
check(wait(lambda: not g.online) and g.phone == HER and len(g.all) == len(hers), "второй ушёл — галерея осталась на нём, снимки видны")
d.pick_phone(ME)
check(not d.btn_unsend.isVisible(), "у первого телефона ничего не ждёт")
check(wait(lambda: g.online and len(g.all) == mine_) and d.btn_phones.text() == "S24 Ultra" and s2_.id not in g.here, f"вернулся к первому: {len(g.all)} из {mine_}")
d.pick_phone(HER)
pump(0.2)
check(len(g.all) == len(hers) and not g.online and "не на связи" in g.note.text(), "и к ушедшему — список помним")
d.rc.unpair(HER)
check(wait(lambda: g.phone == ME and g.online) and not g.saved, "отключили показанный — вернулась галерея другого, от прежнего ничего")
for f_ in os.listdir(to):
    if f_.startswith("her"):
        os.remove(os.path.join(to, f_))
d.clear_list()
place("all")
pump(0.5)
wait(lambda: ph.listed == ph.said.count("list"))

# «Телефон в Проводнике»: та же галерея папкой; файл читает чужая программа
import subprocess  # noqa: E402

import explorercore  # noqa: E402
if explorercore.possible():
    opened_, real_open = [], phone_page.U.open_file
    phone_page.U.open_file = opened_.append
    d.shelf.click()
    shelf_ = cfg["phone_explorer_root"]
    album_ = os.path.join(shelf_, "S24 Ultra", "Камера")
    want_ = [s for s in g.all if s.album == "Camera"]
    check(cfg["phone_explorer"] and opened_ == [shelf_] and e2e_isolate._NoEntry.written[-1] == shelf_, "включил — папка открылась и записана в Проводник")
    check(wait(lambda: os.path.isdir(album_) and len(os.listdir(album_)) == len(want_), 40), f"в папке телефона все снимки альбома: {len(os.listdir(album_)) if os.path.isdir(album_) else 0} из {len(want_)}")
    s_ = want_[7]
    out_ = []
    threading.Thread(target=lambda: out_.append(subprocess.run([sys.executable, "-c", "import sys;sys.stdout.buffer.write(open(sys.argv[1],'rb').read())",
                                                                os.path.join(album_, s_.name)], capture_output=True).stdout), daemon=True).start()
    check(wait(lambda: out_) and out_[0] == lib[s_.id][1], "чужая программа прочитала снимок байт в байт")
    t_ = []
    threading.Thread(target=lambda: t_.append(d.explorer._jpeg(os.path.join(album_, s_.name))), daemon=True).start()
    check(wait(lambda: t_) and t_[0][:3] == b"\xff\xd8\xff", "картинка для Проводника пришла с телефона")
    n_ = ph.said.count("rest")
    place("files")
    pump(0.3)
    check(ph.said.count("rest") == n_, "галерею закрыли, а перемены папке нужны — телефон не отпускаем")
    place("all")
    pump(0.3)
    wait(lambda: ph.listed == ph.said.count("list"))
    lib[90001] = [[90001, 0, NOW, 5, NOW // 1000 * 1000, "свежий.jpg", 0, "Camera"], b"12345"]
    del lib[s_.id]
    ph.send("POST", "/app/gallery", json.dumps({"access": 2, "add": [lib[90001][0]], "gone": [s_.id]}))
    check(wait(lambda: os.path.exists(os.path.join(album_, "свежий.jpg")) and not os.path.exists(os.path.join(album_, s_.name))), "сфотографировал — появился, удалил на телефоне — исчез")
    check(settings.load()["phone_explorer_names"] == {ME: "S24 Ultra"}, "папка телефона запомнена")
    d.shelf.click()
    check(not os.path.exists(shelf_) and not d.explorer.on and e2e_isolate._NoEntry.written[-1] == "" and not cfg["phone_explorer_root"], "выключил — папки и записи нет")
    phone_page.U.open_file = real_open
    del lib[90001]
    pump(0.6)
    wait(lambda: ph.listed == ph.said.count("list"))
    pump(0.2)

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
shiboken6.delete(d.bridge)                                # окна уже нет, а поток связи с телефоном ещё договаривает
try:
    d.rc.live.on_change(ME)
    late_ = ""
except RuntimeError as e:
    late_ = str(e)
check(not late_, f"вышли, а связь закончилась позже окна — без ошибки {late_}")
check(os.listdir(g_dir), "вышли, а скопированное ещё в буфере — вставить можно")
clip.setText("другое")
phone_page.gallery_view.forget_copied()
check(not os.path.exists(g_dir), "в буфере уже другое — копий снимков на диске нет")
clip.clear()
print("ИТОГ:", "всё хорошо" if not fails else f"провалов {len(fails)}")
sys.exit(1 if fails else 0)
