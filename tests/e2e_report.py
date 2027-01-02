"""«Сообщить о проблеме» целиком: кнопка в «Настройках», окно, «Что уйдёт?», отправка на поддельный сервер, отказ, после падения.

Запуск: python tests/e2e_report.py [папка_для_снимков] [light|dark] [ru|en]. Сервер — на этом же компьютере, в интернет не ходит.
"""

import atexit
import gzip
import http.server
import json
import os
import shutil
import sys
import tempfile
import threading
import time
from collections import Counter

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import settings  # noqa: E402

tmp = tempfile.mkdtemp(prefix="dup_report_")
atexit.register(shutil.rmtree, tmp, True)
settings.DIR, settings.PATH = tmp, os.path.join(tmp, "settings.json")

from PySide6.QtCore import Qt, QTimer  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QPlainTextEdit, QPushButton  # noqa: E402

qapp = QApplication(sys.argv)
import app  # noqa: E402
import e2e_isolate  # noqa: E402,F401
import i18n  # noqa: E402
import logs  # noqa: E402
import report_dialog  # noqa: E402
import reportcore  # noqa: E402
import ui_util as U  # noqa: E402

shots, mode, lang = (sys.argv[1:] + [tempfile.gettempdir(), "dark", "ru"][len(sys.argv) - 1:])[:3]
i18n.set_lang(lang)
tr = i18n.tr
logs.DIR = os.path.join(tmp, "logs")
os.makedirs(logs.DIR)
SECRET = "Тайна"
with open(os.path.join(logs.DIR, logs.FILE), "w", encoding="utf-8") as f:
    f.write(f"2027-01-02 03:04:05,678 INFO    MainThread: Поиск: D:\\{SECRET} · типы photo · нагрузка normal\n" * 30)
got, code = [], [200]


class Server(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        got.append(json.loads(gzip.decompress(self.rfile.read(int(self.headers["Content-Length"])))))
        time.sleep(.3)
        self.send_response(code[0])
        self.end_headers()

    def log_message(self, *a):
        pass


srv = http.server.HTTPServer(("127.0.0.1", 0), Server)
threading.Thread(target=srv.serve_forever, daemon=True).start()
fails = []


def check(cond, what):
    print(("OK   " if cond else "FAIL ") + what)
    if not cond:
        fails.append(what)


def pump(sec=.2):
    t = time.time()
    while time.time() - t < sec:
        qapp.processEvents()
        time.sleep(.01)


def window():
    cfg = settings.load()
    cfg.update(theme=mode, lang=lang)
    w = app.MainWindow(cfg)
    w.setMinimumSize(1040 + app.Rail.W, 700)
    w.resize(1420, 880)
    w.show()
    w.tabs.setCurrentWidget(w.settings)
    pump(.4)
    return w


def modal(steps):
    """Выполнить шаги, пока окно открыто: каждый шаг — функция от окна; None в ответ — к следующему."""
    def go(i=0):
        dlg = QApplication.activeModalWidget()
        try:
            steps[i](dlg)
        except Exception as e:                           # окно не должно остаться открытым навсегда
            check(False, f"шаг {i}: {type(e).__name__} {e}")
            while QApplication.activeModalWidget():
                QApplication.activeModalWidget().reject()
            return
        if i + 1 < len(steps):
            QTimer.singleShot(700, lambda: go(i + 1))
    QTimer.singleShot(400, go)


reportcore.URL = ""
w = window()
check(not w.settings.btn_report.isVisible(), "отправлять некуда — кнопки нет")
w.quitting = True
w.tray.hide()
w.hide()
reportcore.URL = f"http://127.0.0.1:{srv.server_port}/r"
w = window()
b = w.settings.btn_report
check(b.isVisible() and b.width() >= b.sizeHint().width(), "есть куда — кнопка в «Настройках», целиком")
w.grab().save(os.path.join(shots, "report_settings.png"))


def empty(d):
    check(isinstance(d, report_dialog.ReportDialog) and not d.btn_send.isEnabled() and bool(d.btn_send.property(U.WHY)) and not d.tick.isChecked(),
          "пусто — отправить нельзя, и сказано почему; журнал сам не добавлен")
    cut = [x.text()[:30] for x in d.findChildren(QLabel) if x.isVisible() and x.wordWrap() and x.height() < x.heightForWidth(x.width())]
    tight = [x.text() for x in d.findChildren(QPushButton) if x.isVisible() and x.width() < x.sizeHint().width()]
    check(not cut and not tight, f"слова целиком {cut} {tight}")
    img = d.what.grab().toImage()
    back = Counter(img.pixelColor(x, img.height() - 8).name() for x in range(10, img.width() - 10, 5)).most_common(1)[0][0]
    check(back == w.colors["bg"], f"поле — цвета темы ({back})")
    d.grab().save(os.path.join(shots, "report_empty.png"))
    QTest.keyClicks(d.what, "Search hangs")
    d.mail.setText("me@example.com")


def without(d):
    check(d.btn_send.isEnabled() and "log" not in d.report() and d.report()["reply"] == "me@example.com", "без галочки журнала в отчёте нет")
    QTest.mouseClick(d.tick, Qt.LeftButton, pos=d.tick.rect().center())
    if not d.tick.isChecked():
        d.tick.setChecked(True)

    def look():
        box = QApplication.activeModalWidget()
        text = box.findChild(QPlainTextEdit).toPlainText()
        check("Search hangs" in text and "‹папка›" in text and "me@example.com" in text and SECRET not in text, "«Что уйдёт?» — всё видно, и личного нет")
        box.grab().save(os.path.join(shots, "report_what.png"))
        box.finish(True)
    QTimer.singleShot(500, look)
    d.show_all()
    d.shown = json.dumps(d.report(), ensure_ascii=False)


def refuse(d):
    code[0] = 500
    QTest.mouseClick(d.btn_send, Qt.LeftButton)
    check(d.btn_send.text() == tr("Отправляю…") and not d.what.isEnabled(), "идёт отправка — видно")


def refused(d):
    check(d.bad.isVisible() and d.bad.text() == tr("Сервер не принял сообщение. Попробуй позже.") and d.btn_send.isEnabled() and "Search hangs" in d.what.toPlainText(),
          f"не принял — сказано, текст на месте ({d.bad.text()})")
    d.grab().save(os.path.join(shots, "report_refused.png"))
    code[0] = 200
    QTest.mouseClick(d.btn_send, Qt.LeftButton)


def thanks(d):
    texts = " ".join(x.text() for x in d.findChildren(QLabel))
    check(tr("Спасибо, получили") in texts and got[-1]["id"] in texts, f"спасибо и номер: {texts[:90]}")
    d.grab().save(os.path.join(shots, "report_thanks.png"))
    d.finish(True)


shown = []
modal([empty, without, refuse, refused, thanks])
real = reportcore.send
reportcore.send = lambda r: (shown.append(json.loads(json.dumps(r))), real(r))[1]
QTest.mouseClick(b, Qt.LeftButton)
pump(.3)
check(len(got) == 2 and got[0] == got[1] == shown[0], "ушло ровно то, что показывали, и при повторе тоже")
check(SECRET not in json.dumps(got, ensure_ascii=False) and "log" in got[1], "журнал ушёл, личного в нём нет")


def after(d):
    texts = " ".join(x.text() for x in d.findChildren(QLabel))
    check(tr("Похоже, в прошлый раз Duplio упал") in texts, "упал в прошлый раз — предлагает рассказать")
    d.grab().save(os.path.join(shots, "report_fell.png"))
    d.reject()


modal([after])
w.report(fell=True)
pump(.2)
check(len(got) == 2, "отказался — ничего не ушло")
print("\nИТОГ:", "всё хорошо" if not fails else f"провалов {len(fails)}")
w.quitting = True
w.close()
sys.exit(1 if fails else 0)
