"""HEIC → JPEG: снимки собирает heic.py (плитки, поворот, профиль, HDR-карта — как у телефонов), проверяем чужими глазами: Pillow и Windows."""

import io
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))
from PIL import Image, ImageCms  # noqa: E402

import compcore  # noqa: E402
import convcore  # noqa: E402
import heic  # noqa: E402
import heifcore as H  # noqa: E402
import metacore  # noqa: E402
import pictures  # noqa: E402

ICC = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
XMP = b'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF><rdf:Description tiff:Orientation="6" xmp:Rating="5"/></rdf:RDF></x:xmpmeta>'


def exif(turn=6):
    e = Image.Exif()
    e[0x010F], e[0x0110], e[0x0112] = "Apple", "iPhone 15", turn
    e.get_ifd(0x8769)[0x9003] = "2024:05:06 07:08:09"
    e.get_ifd(0x8769)[0x927C] = b"Apple iOS\0\0\1MM" + bytes(range(64))
    e.get_ifd(0x8825).update({1: "N", 2: (55.0, 45.0, 0.0), 3: "E", 4: (37.0, 37.0, 0.0)})
    return e.tobytes()[6:]


@unittest.skipUnless(compcore.tool("ffmpeg"), "нужен ffmpeg")
class Heic(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.im, cls.exif = heic.picture(), exif()

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="heic_")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.addCleanup(setattr, convcore, "WORK", convcore.WORK)
        convcore.WORK = os.path.join(self.dir, "work")
        self.src = os.path.join(self.dir, "照片 фото 😀.HEIC")

    def make(self, **kw):
        return heic.make(self.src, kw.pop("im", self.im), **kw)

    def convert(self, **kw):
        res = convcore.prepare([self.src], convcore.Photo(), **kw)
        self.assertEqual(len(res.jobs), 1)
        return res.jobs[0]

    def near(self, a, b, d=6):
        self.assertTrue(all(abs(x - y) <= d for x, y in zip(a, b)), f"{a} и {b}")

    def corners(self, im):
        w, h = im.size
        return [im.convert("RGB").getpixel(p) for p in ((20, 20), (w - 20, 20), (20, h - 20), (w - 20, h - 20), (w // 2, h // 2))]

    def test_like_an_iphone(self):
        """Плитки, повёрнут, профиль, EXIF, XMP, HDR-карта."""
        self.make(tile=256, rotate=3, icc=ICC, exif=self.exif, xmp=XMP, gain=Image.new("RGB", (160, 96), "gray"))
        j = self.convert()
        self.assertEqual((j.skip, j.check, os.path.basename(j.target)), ("", "ssim", "照片 фото 😀.JPG"))
        with Image.open(j.out) as out:
            self.assertEqual((out.format, out.size), ("JPEG", (400, 640)))
            for a, b in zip(self.corners(out), self.corners(self.im.rotate(-90, expand=True))):
                self.near(a, b)
            self.assertEqual(out.info["icc_profile"], ICC)
            e = out.getexif()
            self.assertEqual((e[0x0112], e[0x0110], e.get_ifd(0x8769)[0x9003]), (1, "iPhone 15", "2024:05:06 07:08:09"))
            self.assertEqual(e.get_ifd(0x8769)[0x927C], b"Apple iOS\0\0\1MM" + bytes(range(64)))
        with open(j.out, "rb") as f:
            data = f.read()
        diff = [k for k, (a, b) in enumerate(zip(self.exif, data[data.index(H.EXIF) + 6:])) if a != b]
        self.assertEqual(len(diff), 1, "в EXIF поменялся один байт — поворот")
        self.assertIn(XMP.replace(b'Orientation="6"', b'Orientation="1"'), data)
        self.assertIn("HDR", j.note)
        self.assertTrue(j.poorer)
        groups = {f.group for f in metacore.read(j.out).fields}
        self.assertLessEqual({"place", "camera", "time"}, groups, "«Метаданные» всё это видят")

    def test_every_turn_and_mirror(self):
        """Повороты и отражения — как их понимает Windows; где её декодера нет, хотя бы повороты."""
        for kw, want in (({"rotate": 0}, self.im), ({"rotate": 1}, self.im.rotate(90, expand=True)), ({"rotate": 2}, self.im.rotate(180)),
                         ({"mirror": 0}, self.im.transpose(Image.FLIP_TOP_BOTTOM)), ({"mirror": 1}, self.im.transpose(Image.FLIP_LEFT_RIGHT)),
                         ({"rotate": 1, "mirror": 1}, self.im.rotate(90, expand=True).transpose(Image.FLIP_LEFT_RIGHT))):
            for tile in (0, 256):
                self.make(tile=tile, **kw)
                with Image.open(io.BytesIO(H.preview(self.src))) as out:
                    self.assertEqual(out.size, want.size, kw)
                    for a, b in zip(self.corners(out), self.corners(want)):
                        self.near(a, b, 8)

    def test_plain_one(self):
        self.make()
        j = self.convert()
        self.assertEqual((j.skip, j.note, j.poorer), ("", "", False))
        self.assertEqual(j.how, "JPEG 92")

    def test_colors_without_marks(self):
        """Диапазон в потоке не указан — у HEIC он полный: серое не темнеет."""
        self.make(vui=False, tile=256)
        with Image.open(io.BytesIO(H.preview(self.src))) as out:
            for a, b in zip(self.corners(out), self.corners(self.im)):
                self.near(a, b)

    def test_what_jpeg_cannot_keep(self):
        self.make()
        real = H.read
        self.addCleanup(setattr, H, "read", real)
        for change, words in (({"nclx": (9, 16, 9)}, "HDR"), ({"nclx": (12, 13, 6)}, "необычные цвета"), ({"extras": {"alpha"}}, "прозрачный")):
            def fake(path, change=change):
                h = real(path)
                for k, v in change.items():
                    setattr(h, k, v)
                return h
            H.read = fake
            j = self.convert()
            self.assertIn(words, j.skip)
            self.assertEqual((j.out, os.listdir(convcore.WORK)), ("", []), "и следов не осталось")

    def test_broken_files(self):
        """Оборванный, пустой внутри, чужой — причина, а не падение; и ничего не съедает память."""
        self.make(tile=256, exif=self.exif)
        with open(self.src, "rb") as f:
            good = f.read()
        for name, bad in (("обрыв", good[:len(good) // 2]), ("начало", good[:300]), ("текст", b"#EXTM3U\nhttp://127.0.0.1/x\n" * 20), ("ftyp", good[:24]),
                          ("размер", good.replace(struct.pack(">II", 640, 400), struct.pack(">II", 60000, 60000)))):
            with open(self.src, "wb") as f:
                f.write(bad)
            j = self.convert()
            self.assertTrue(j.skip and not j.out, name)
            self.assertNotIn("Error", j.skip, name)
        with open(self.src, "wb") as f:
            f.write(good.replace(struct.pack(">II", 640, 400), struct.pack(">II", 60000, 60000)))
        with self.assertRaises(H.Skip):                          # отказ — до распаковки
            H.read(self.src)
        for k in range(good.index(b"mdat")):                     # каждый байт служебной части по очереди испорчен — разбор не падает и не зависает
            with open(self.src, "wb") as f:
                f.write(good[:k] + bytes([good[k] ^ 0xFF]) + good[k + 1:])
            try:
                H.read(self.src)
            except H.Skip:
                pass

    def test_only_its_own_file(self):
        """FFmpeg читает только этот файл и только как HEIC."""
        args = " ".join(H._args("x"))
        self.assertIn("-protocol_whitelist file,pipe -f mov -i x", args)

    def test_groups_and_replace(self):
        self.make(tile=256, exif=self.exif)
        os.utime(self.src, (1_600_000_000, 1_600_000_000))
        with open(os.path.join(self.dir, "битый.heic"), "wb") as f:
            f.write(b"x" * 500)
        s = convcore.survey(self.dir)
        self.assertEqual([(g.kind, len(g.files), g.action) for g in s.groups], [("heic", 1, "jpeg")])
        self.assertEqual([os.path.basename(p) for p, _why in s.unreadable], ["битый.heic"])
        res = convcore.prepare_groups(s.groups)
        gone = []

        def bin_(paths):
            gone.extend(paths)
            for p in paths:
                os.remove(p)
            return paths, []
        done, bad = compcore.replace([j for j in res.jobs if j.out], recycle=bin_)
        new = os.path.splitext(self.src)[0] + ".jpg"
        self.assertEqual((len(done), bad, gone), (1, [], [self.src]))
        self.assertEqual(os.stat(new).st_mtime, 1_600_000_000)

    def test_name_taken_and_beside(self):
        self.make()
        taken = os.path.splitext(self.src)[0] + ".jpg"
        with open(taken, "wb") as f:
            f.write(b"mine")
        j = self.convert(beside=True)
        self.assertEqual((os.path.basename(j.target), j.keep), ("照片 фото 😀 (2).JPG", True))

    def test_stop(self):
        self.make()
        ev = threading.Event()
        ev.set()
        self.assertTrue(convcore.prepare([self.src], convcore.Photo(), cancel=ev).cancelled)

    def test_seen_on_screen(self):
        self.make(tile=256, rotate=3)
        img = pictures.load(self.src, 100)
        self.assertEqual((max(img.width(), img.height()), img.width() < img.height()), (100, True))

    def test_windows_opens_the_same(self):
        """Наш поддельный HEIC — настоящий: его открывает декодер Windows, и видит то же самое."""
        kinds = [{"tile": 256, "rotate": 3, "icc": ICC, "exif": self.exif}, {"mirror": 0}, {"mirror": 1}, {"rotate": 1, "mirror": 1}]
        for k, kw in enumerate(kinds):
            heic.make(os.path.join(self.dir, f"{k}.heic"), self.im, **kw)
        script = ("Add-Type -AssemblyName PresentationCore; foreach($k in 0..%d){ $n='%s\\'+$k; $s=[IO.File]::OpenRead($n+'.heic'); $f=[Windows.Media.Imaging.BitmapDecoder]"
                  "::Create($s,'PreservePixelFormat','OnLoad').Frames[0]; $e=New-Object Windows.Media.Imaging.PngBitmapEncoder; $e.Frames.Add($f); $o=[IO.File]::Create($n+'.png');"
                  " $e.Save($o); $o.Close() }") % (len(kinds) - 1, self.dir)
        subprocess.run([os.path.join(os.environ["SystemRoot"], r"System32\WindowsPowerShell\v1.0\powershell.exe"), "-NoProfile", "-Command", script], capture_output=True, timeout=60)
        for k, kw in enumerate(kinds):
            png = os.path.join(self.dir, f"{k}.png")
            if not os.path.exists(png) or not os.path.getsize(png):
                self.skipTest("в этой Windows нет декодера HEIC")
            with Image.open(png) as win, Image.open(io.BytesIO(H.preview(os.path.join(self.dir, f"{k}.heic")))) as mine:
                self.assertEqual(win.size, mine.size)
                seen = [[tuple(v > 127 for v in c) for c in self.corners(x)[:4]] for x in (win, mine)]
                self.assertEqual(*seen, "углы — разных цветов и стоят там же; оттенки у Windows свои: матрицу цвета из потока она не читает")


if __name__ == "__main__":
    unittest.main()
