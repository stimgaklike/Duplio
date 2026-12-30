"""Защита от чужих файлов и чужих рук: ключи на диске, огромные картинки, разметка в именах, программы Windows по полному пути."""

import io
import json
import os
import shutil
import struct
import sys
import tempfile
import unittest
import zlib

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from PIL import Image, UnidentifiedImageError  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QImage, QImageReader, QTextDocument  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import compcore  # noqa: E402
import compress_page  # noqa: E402
import dlcore  # noqa: E402
import dupcore  # noqa: E402
import metacore  # noqa: E402
import pictures  # noqa: E402
import securecore  # noqa: E402
import settings  # noqa: E402
import ui_util as U  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KEY = "ab" * 32


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="hard_")
        self.addCleanup(shutil.rmtree, self.dir, True)


class Keys(Base):
    def setUp(self):
        super().setUp()
        for name in ("DIR", "PATH", "OLD_PATH"):
            self.addCleanup(setattr, settings, name, getattr(settings, name))
        settings.DIR, settings.PATH, settings.OLD_PATH = self.dir, os.path.join(self.dir, "settings.json"), os.path.join(self.dir, "нет")
        self.phone = {"id": "0123456789abcdef", "name": "S24", "secret": KEY, "added": 1}

    def raw(self):
        with open(settings.PATH, encoding="utf-8") as f:
            return f.read()

    def test_phone_keys_are_locked_on_disk(self):
        data = dict(settings.DEFAULTS, phones=[self.phone])
        settings.save(data)
        self.assertNotIn(KEY, self.raw())
        self.assertEqual(settings.load()["phones"], [self.phone])
        self.assertEqual(data["phones"][0]["secret"], KEY, "сами настройки в памяти не тронуты")

    def test_old_open_keys_are_locked_at_once(self):
        with open(settings.PATH, "w", encoding="utf-8") as f:
            json.dump({"phones": [self.phone], "theme": "dark"}, f)
        got = settings.load()
        self.assertEqual((got["phones"], got["theme"]), ([self.phone], "dark"))
        self.assertNotIn(KEY, self.raw())
        self.assertEqual(settings.load()["phones"], [self.phone])

    def test_foreign_file_does_not_break_settings(self):
        with open(settings.PATH, "w", encoding="utf-8") as f:
            json.dump({"phones": [dict(self.phone, secret=x) for x in ("dpapi:AAAA", "dpapi:!", "", 5)], "theme": "dark"}, f)
        got = settings.load()
        self.assertEqual((got["phones"], got["theme"]), ([], "dark"))

    def test_certificate_is_locked_on_disk(self):
        path = os.path.join(self.dir, "phone.pem")
        first = securecore.identity(path)[1]
        with open(path, "rb") as f:
            self.assertNotIn(b"PRIVATE", f.read())
        self.assertEqual(securecore.identity(path)[1], first)
        self.assertEqual(os.listdir(self.dir), ["phone.pem"], "открытого ключа рядом не осталось")

    def test_old_certificate_stays_the_same(self):
        """Обновились с 1.4.0: отпечаток прежний — телефоны заново подключать не надо."""
        path, text = os.path.join(self.dir, "phone.pem"), securecore.new_identity()
        with open(path, "w", encoding="ascii") as f:
            f.write(text)
        want = securecore._open(path)[1]
        self.assertEqual([securecore.identity(path)[1] for _ in range(2)], [want, want])
        with open(path, "rb") as f:
            self.assertNotIn(b"PRIVATE", f.read())


class Big(Base):
    def test_huge_picture_from_phone(self):
        out = io.BytesIO()
        Image.new("RGB", (64, 48), "red").save(out, "JPEG")
        good = out.getvalue()
        self.assertEqual((pictures._jpeg_size(good), pictures.jpeg(good).width()), ((64, 48), 64))
        at = good.index(b"\xff\xc0") + 5
        huge = good[:at] + struct.pack(">HH", 6000, 6000) + good[at + 4:]
        self.assertFalse(QImage.fromData(huge, "JPEG").isNull(), "сам Qt её распаковал бы — проверка о деле")
        self.assertTrue(pictures.jpeg(huge).isNull())
        for bad in (good[:3], good[:20], b"\xff\xd8\xff" * 9, b"\xff\xd8\xff\xe0\0\0" * 5):
            self.assertTrue(pictures.jpeg(bad).isNull())

    def test_qt_keeps_its_own_limit(self):
        self.assertTrue(0 < QImageReader.allocationLimit() <= 256)

    def test_png_text_that_unpacks_into_a_gigabyte(self):
        def chunk(typ, body):
            return metacore._chunk(typ, body)
        z = zlib.compressobj()
        bomb = b"".join(z.compress(b"\0" * (1 << 20)) for _ in range(40)) + z.flush()
        path = os.path.join(self.dir, "a.png")
        Image.new("RGB", (4, 4), "red").save(path)
        with open(path, "rb") as f:
            data = f.read()
        for body, typ in ((b"Comment\0\0" + bomb, b"zTXt"), (b"Comment\0\1\0\0\0" + bomb, b"iTXt")):
            with self.assertRaises(ValueError):
                metacore._png_text(typ, body)
            with open(path, "wb") as f:
                f.write(data[:33] + chunk(typ, body) + data[33:])
            self.assertEqual(len(metacore.read(path).fields), 1, "поле видно — просто размером")
        self.assertEqual(metacore._png_text(b"zTXt", b"Comment\0\0" + zlib.compress(b"hi"))[1], "hi")

    def test_eps_pretending_to_be_a_photo(self):
        path = os.path.join(self.dir, "a.jpg")
        with open(path, "wb") as f:
            f.write(b"%!PS-Adobe-3.0 EPSF-3.0\n%%BoundingBox: 0 0 10 10\n%%EndComments\n")
        with Image.open(path) as im:
            self.assertEqual(im.format, "EPS", "сам Pillow его открывает — проверка о деле")
        with self.assertRaises(UnidentifiedImageError):
            compcore._luma(path)


class Markup(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])

    def test_names_are_not_markup(self):
        evil = "<img src='//host/a.png'>\n<b>S24</b>"
        doc = QTextDocument()
        doc.setHtml(evil)
        self.assertNotEqual(doc.toPlainText(), evil, "без защиты это разметка — проверка о деле")
        doc.setHtml(U.tip(evil))
        self.assertEqual(doc.toPlainText(), evil)
        self.assertEqual(U.tip("S24 Ultra\nвторая"), "S24 Ultra\nвторая", "обычное — как есть")

    def test_labels_are_plain(self):
        for w in (U.label("<b>x</b>"), compress_page.WrapLabel("<b>x</b>")):
            self.assertEqual((w.textFormat(), w.text()), (Qt.PlainText, "<b>x</b>"))


class Programs(Base):
    def test_windows_programs_by_full_path(self):
        for name in ("taskkill.exe", "explorer.exe", "whoami.exe"):
            path = dupcore.windows_exe(name)
            self.assertTrue(os.path.isabs(path) and os.path.isfile(path), path)
        for name in os.listdir(ROOT):
            if name.endswith(".py"):
                with open(os.path.join(ROOT, name), encoding="utf-8") as f:
                    text = f.read()
                for bad in ('["taskkill', '["explorer', '["whoami', "shutil.which("):
                    self.assertNotIn(bad, text, name)

    def test_js_runtime_not_from_the_current_folder(self):
        here, good = os.path.join(self.dir, "загрузки"), os.path.join(self.dir, "node")
        for folder, name in ((here, "deno.exe"), (good, "node.exe")):
            os.makedirs(folder)
            open(os.path.join(folder, name), "wb").close()
        self.addCleanup(os.chdir, os.getcwd())
        self.addCleanup(os.environ.__setitem__, "PATH", os.environ["PATH"])
        os.chdir(here)
        os.environ["PATH"] = os.pathsep.join(["", ".", good])
        self.assertEqual(dlcore.js_runtime(), ("node", os.path.join(good, "node.exe")))
        os.chdir(self.dir)


if __name__ == "__main__":
    unittest.main()
