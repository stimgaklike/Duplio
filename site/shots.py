"""Снимки настоящего окна Duplio и настоящее сжатие — для сайта. Запуск: python site/shots.py (экран не нужен).

Показываем свои нарисованные «фото» (scenes.py), папка — на временном диске P:, чтобы в окне не было имени человека.
"""

import atexit
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

os.environ.update(QT_QPA_PLATFORM="offscreen", QT_QPA_FONTDIR=r"C:\Windows\Fonts", QT_SCALE_FACTOR="1.5")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, ".."), os.path.join(HERE, "..", "tests"), HERE]
import settings  # noqa: E402

LANG, MODE = (sys.argv[1:] + ["ru", "dark"])[:2]
tmp = tempfile.mkdtemp(prefix="dup_site_")
atexit.register(shutil.rmtree, tmp, True)
settings.DIR, settings.PATH = tmp, os.path.join(tmp, "settings.json")
settings.OLD_PATH = os.path.join(tmp, "нет")

from PySide6.QtWidgets import QApplication  # noqa: E402

q = QApplication(sys.argv)
import app  # noqa: E402
import e2e_isolate  # noqa: E402,F401
import i18n  # noqa: E402
import scenes  # noqa: E402

DRIVE = {"ru": "P:", "en": "Q:"}[LANG]
if os.path.exists(DRIVE + "\\"):
    sys.exit(f"диск {DRIVE} занят")
disk = os.path.join(tmp, "disk")
os.makedirs(disk)
subprocess.run(["subst", DRIVE, disk], check=True)
atexit.register(subprocess.run, ["subst", DRIVE, "/D"])

NAMES = {"ru": ("Фото", "Отпуск", "С телефона", "Загрузки", "Разобрать", "копия"), "en": ("Photos", "Holiday", "From phone", "Downloads", "To sort", "copy")}[LANG]
root = f"{DRIVE}\\{NAMES[0]}"


def pump(sec):
    t = time.time()
    while time.time() - t < sec:
        q.processEvents()
        time.sleep(.01)


cache = os.path.join(tempfile.gettempdir(), "duplio_site_full")
os.makedirs(cache, exist_ok=True)
now = time.time()
for n, name in enumerate(("lake", "aurora", "peak", "dunes", "sea", "field", "forest", "city")):
    src = os.path.join(cache, name + ".jpg")
    if not os.path.exists(src):
        im = scenes.draw(name)
        im.resize((2700 - 150 * n, 1800 - 100 * n)).save(src, quality=96)
    for k, place in enumerate((NAMES[1], NAMES[2], NAMES[3], NAMES[4])[:3 if n < 3 else 2]):
        d = os.path.join(root, place)
        os.makedirs(d, exist_ok=True)
        to = os.path.join(d, f"IMG_{2041 + n * 7}{f' ({k})' if k == 2 else f' {NAMES[5]}' if k == 3 else ''}.jpg")
        shutil.copy(src, to)
        when = now - 86400 * (200 - 30 * k + 11 * n)
        os.utime(to, (when, when))

cfg = settings.load()
cfg.update(theme=MODE, lang=LANG, dup_view="big", check_updates=False)
i18n.set_lang(LANG)
w = app.MainWindow(cfg)
w.setMinimumSize(900, 600)
w.resize(1480, 925)
w.show()
pump(.5)
w.dups.set_folder(root)
w.dups.start_scan()
end = time.time() + 40
while time.time() < end and (w.dups.cancel is None or getattr(w.dups, "scanning", False) or len(w.dups.groups) < 8):
    pump(.2)
pump(1.5)
w.dups.show_group(w.dups.groups[0])
pump(3)
out = os.path.join(HERE, "img", f"app-{LANG}.webp")
img = w.grab().toImage()
png = os.path.join(tmp, "a.png")
img.save(png)
from PIL import Image  # noqa: E402

Image.open(png).convert("RGB").save(out, quality=86)
print(out, img.width(), img.height(), os.path.getsize(out) // 1024, "КБ")

if LANG == "ru":                                   # настоящее сжатие тем же кодом, что в программе
    import compcore
    one = os.path.join(tmp, "one")
    os.makedirs(one)
    shutil.copy(os.path.join(cache, "peak.jpg"), one)
    res = compcore.prepare(one, {"photo"}, "visual")
    job = res.jobs[0]
    print("сжатие:", job.skip or "готово", job.size, job.new_size)
    a, b = Image.open(job.path).convert("RGB"), Image.open(job.out).convert("RGB")
    for im, n in ((a, "before"), (b, "after")):
        im.resize((1600, round(1600 * im.height / im.width)), Image.LANCZOS).save(os.path.join(HERE, "img", n + ".webp"), quality=84)
    with open(os.path.join(HERE, "img", "sizes.json"), "w") as f:
        json.dump([job.size, job.new_size], f)
w.quitting = True
w.close()
