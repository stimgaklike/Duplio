"""Картинки из чужих файлов: рисунок-программа (SVG) под видом фото не открывается и за другими файлами не ходит."""

import io
import os
import shutil
import sys
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from PIL import Image  # noqa: E402
from PySide6.QtGui import QGuiApplication, QImage  # noqa: E402

import compcore  # noqa: E402
import compress_page  # noqa: E402
import pictures  # noqa: E402
import thumbs  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Pictures(unittest.TestCase):
    def setUp(self):
        self.app = QGuiApplication.instance() or QGuiApplication([])
        self.dir = tempfile.mkdtemp(prefix="pictures_")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.svg = os.path.join(self.dir, "IMG_1.jpg")
        with open(self.svg, "w", encoding="utf-8") as f:
            f.write('<svg xmlns="http://www.w3.org/2000/svg" width="40" height="40"><rect width="40" height="40" fill="red"/></svg>')

    def preview(self, path):
        got = []
        thumbs._ImageJob(path, 64, lambda p, img: got.append(img)).run()
        return got[0]

    def test_drawing_pretending_to_be_a_photo(self):
        self.assertFalse(QImage(self.svg).isNull(), "сам Qt её открывает — значит, проверка о деле")
        self.assertIsNone(pictures.reader(self.svg))
        self.assertTrue(self.preview(self.svg).isNull())
        self.assertTrue(compcore._decode(self.svg).isNull())
        self.assertTrue(compress_page.image(self.svg).isNull())
        with open(self.svg, "rb") as f:
            self.assertTrue(pictures.jpeg(f.read()).isNull())

    def test_real_photos_still_open(self):
        for kind, name in (("JPEG", "a.jpg"), ("PNG", "b.png"), ("PNG", "это на деле png.jpg"), ("GIF", "c.gif"), ("BMP", "d.bmp"), ("WEBP", "e.webp"),
                           ("TIFF", "f.tif")):
            path = os.path.join(self.dir, name)
            Image.new("RGB", (40, 20), "red").save(path, kind)
            self.assertFalse(self.preview(path).isNull(), name)
        out = io.BytesIO()
        Image.new("RGB", (40, 20), "red").save(out, "JPEG")
        self.assertEqual(pictures.jpeg(out.getvalue()).width(), 40)

    def test_nobody_reads_pictures_around_it(self):
        """Новое место, где читают картинку из файла, — тоже через pictures."""
        for name in os.listdir(ROOT):
            if name.endswith(".py") and name != "pictures.py":
                with open(os.path.join(ROOT, name), encoding="utf-8") as f:
                    self.assertNotIn("QImageReader(", f.read(), name)


if __name__ == "__main__":
    unittest.main()
