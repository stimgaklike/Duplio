"""Canon RAW: место, серийные номера, владелец и время уходят без следа, а снимок и всё нужное для проявки — те же байт в байт. Файлы собирает canon.py."""

import os
import shutil
import struct
import sys
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))
from PIL import Image  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402

import canon  # noqa: E402
import heic  # noqa: E402
import i18n  # noqa: E402
import metacore as M  # noqa: E402
import pictures  # noqa: E402
import rawcore as W  # noqa: E402
from test_metacore import XMP  # noqa: E402

ALL = tuple(M.GROUPS)
TRACES = {"серийный номер": struct.pack("<I", canon.SERIAL), "владелец": canon.OWNER.encode(), "внутренний номер": canon.INNER.encode(), "номер камеры": b"012345678901",
          "номер объектива": b"9988776655", "он же у Canon": canon.LENS[2:], "дата": canon.DATE.encode(), "автор": b"Ivan P.", "город": b"Moscow"}


class Raws(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QGuiApplication.instance() or QGuiApplication([])
        cls.im = heic.picture(1200, 800)

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="raw_")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.addCleanup(setattr, M, "WORK", M.WORK)
        M.WORK = os.path.join(self.dir, "work")

    def both(self, **kw):
        kw.setdefault("xmp", XMP)
        return [(kind, getattr(canon, kind)(os.path.join(self.dir, f"Снимок {kind}.{kind.upper()}"), self.im, **kw)) for kind in ("cr2", "cr3")]

    def clean(self, path, groups):
        it = M.read(path)
        self.assertEqual(it.skip, "")
        M.clean_one(it, groups)
        self.assertEqual(it.skip, "")
        with open(path, "rb") as f, open(it.out, "rb") as g:
            return it, f.read(), g.read()

    def test_no_trace_left(self):
        for _kind, path in self.both():
            it, old, new = self.clean(path, ALL)
            for what, raw in TRACES.items():
                self.assertIn(raw, old, what)
                self.assertNotIn(raw, new, what)
            self.assertEqual(len(new), len(old))
            self.assertFalse([f.name for f in M.read(it.out).fields if not f.locked])

    def test_needed_to_develop_stays(self):
        """Модель, настройки, баланс белого, объектив и сам RAW — те же."""
        for kind, path in self.both():
            _it, old, new = self.clean(path, ALL)
            colors = struct.pack("<200H", *range(500, 700))
            for raw in (b"Canon EOS R5\0", colors, b"RF24-70mm F2.8 L IS USM", bytes(range(100, 125)), bytes(range(256)) * 400):
                self.assertEqual(new.count(raw), old.count(raw))
            parts = W._cr2_images(old) if kind == "cr2" else W._cr3_images(old)
            self.assertGreaterEqual(len(parts), 3)
            self.assertTrue(all(old[a:b] == new[a:b] for a, b in parts))
            locked = {f.name for f in M.read(path).fields if f.locked}
            self.assertLessEqual({"Модель камеры", "Служебная запись производителя", "Параметры съёмки", "Модель объектива"}, locked)

    def test_only_place(self):
        for _kind, path in self.both():
            it, _old, new = self.clean(path, ("place",))
            left = M.read(it.out).fields
            self.assertNotIn("place", {f.group for f in left})
            self.assertLessEqual({"camera", "time", "author"}, {f.group for f in left if not f.locked})
            self.assertIn(struct.pack("<I", canon.SERIAL), new, "просили только место")

    def test_other_eyes(self):
        """CR2 читает и Pillow (как TIFF): геометки и номера нет, модель и поворот на месте."""
        path = canon.cr2(os.path.join(self.dir, "a.cr2"), self.im, turn=6)
        it, _old, _new = self.clean(path, ALL)
        for p, gps, serial in ((path, True, "012345678901"), (it.out, False, None)):
            e = Image.Exif()
            with open(p, "rb") as f:
                e.load(f.read())
            self.assertEqual((e[0x0110], e[0x0112], bool(e.get_ifd(0x8825)), e.get_ifd(0x8769).get(0xA431)), ("Canon EOS R5", 6, gps, serial))

    def test_nothing_to_remove(self):
        for _kind, path in self.both(xmp=None):
            it = M.read(path)
            M.clean_one(it, ("other",))
            self.assertEqual(it.skip, "убирать нечего")
            it, _old, _new = self.clean(path, ALL)
            again = M.read(it.out)
            M.clean_one(again, ALL)
            self.assertEqual(again.skip, "убирать нечего", "второй раз убирать нечего")

    def test_owner_like_the_brand(self):
        """Владелец «Canon EOS» — кусок названия модели: повторы не стираем, модель цела."""
        was, canon.OWNER = canon.OWNER, "Canon EOS"
        self.addCleanup(setattr, canon, "OWNER", was)
        for _kind, path in self.both():
            _it, old, new = self.clean(path, ALL)
            self.assertEqual(new.count(b"Canon EOS R5"), old.count(b"Canon EOS R5"))

    def test_second_copy_is_one_row(self):
        """CR3 держит второй экземпляр в дорожке CTMD (что он тоже чистится — test_no_trace_left): в списке — без повторов."""
        path = canon.cr3(os.path.join(self.dir, "a.cr3"), self.im)
        names = [(f.group, f.name, f.value, f.where) for f in M.read(path).fields]
        self.assertEqual(len(names), len(set(names)), "в списке — без повторов")

    def test_empty_fields_are_not_a_find(self):
        """Камера держит пустое место под комментарий — это не «есть что убрать»."""
        for _kind, path in self.both():
            self.assertNotIn("Комментарий", [f.name for f in M.read(path).fields])

    def test_pictures_on_screen(self):
        for _kind, path in self.both(turn=6):
            img = pictures.load(path)
            self.assertEqual((img.width(), img.height()), (800, 1200), "стоя, как снимали")
            small = pictures.load(path, 150)
            self.assertEqual((small.width(), small.height()), (100, 150))
            self.assertGreater(img.pixelColor(780, 20).red(), 200, "красный угол — справа вверху")

    def test_broken(self):
        """Испорченный файл — причина, а не падение; и никогда — изменённый снимок."""
        for kind, path in self.both():
            with open(path, "rb") as f:
                good = f.read()
            for bad in (good[:100], good[:3000], b"II*\0" + bytes(60), b"\0\0\0\x18ftypisom" + bytes(40), b"text" * 50):
                with open(path, "wb") as f:
                    f.write(bad)
                it = M.read(path)
                self.assertTrue(it.skip or it.fields is not None)
                self.assertEqual(pictures.load(path).isNull(), True)
            for k in range(0, 4200, 7):
                bad = bytearray(good)
                bad[k] ^= 0xFF
                try:
                    _f, new = W.parse(kind, bytes(bad), ALL)
                    if new is not None:
                        W.same(kind, bytes(bad), new)
                except (W.Skip, struct.error, IndexError, KeyError, ValueError, MemoryError):
                    continue
                self.assertEqual(len(new or bad), len(bad))

    def test_words_have_english(self):
        for part in W.MAKER.values():
            self.assertIn(part.name, i18n.EN)
        self.assertIn(W.NEEDED, i18n.EN)

    def test_scan_finds_them(self):
        self.both()
        self.assertEqual([it.kind for it in M.scan(self.dir).items], ["cr2", "cr3"])


if __name__ == "__main__":
    unittest.main()
