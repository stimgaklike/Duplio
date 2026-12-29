"""Одинаковые имена: файлы и Корзина настоящие, ответ человека в окне Windows — подставной."""

import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import clashcore  # noqa: E402


class Clash(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="dup_clash_")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.binned = []

    def file(self, name, body):
        path = os.path.join(self.dir, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(body)
        return path

    def files(self):
        out = {}
        for d, _s, names in os.walk(self.dir):
            for n in names:
                with open(os.path.join(d, n), "rb") as f:
                    out[os.path.relpath(os.path.join(d, n), self.dir)] = f.read()
        return out

    def bin(self, paths):
        for p in paths:
            self.binned.append(os.path.basename(p))
            os.remove(p)
        return paths, []

    def run_(self, pairs, move):
        self.asked = []

        def ask(paths, folder, hwnd):
            self.asked.append([os.path.basename(p) for p in paths])
            return move(paths, folder)
        got = clashcore.resolve(pairs, "Новые", move=ask, bin_=self.bin)
        self.assertEqual([n for n in os.listdir(self.dir) if n.startswith(".duplio")], [])
        return got

    def pair(self, name="a.jpg", old=b"old", new=b"new!"):
        stem, ext = os.path.splitext(name)
        return self.file(name, old), self.file(f"{stem} (2){ext}", new)

    def test_replace(self):
        old, new = self.pair()

        def replace(paths, folder):
            os.replace(paths[0], os.path.join(folder, "a.jpg"))
            return True
        self.assertEqual(self.run_([(old, new)], replace), {new: old})
        self.assertEqual((self.files(), self.asked), ({"a.jpg": b"new!"}, [["a.jpg"]]))

    def test_skip_keeps_the_old_and_bins_the_new(self):
        old, new = self.pair()
        self.assertEqual(self.run_([(old, new)], lambda p, f: True), {new: ""})
        self.assertEqual((self.files(), self.binned), ({"a.jpg": b"old"}, ["a.jpg"]))

    def test_cancel_changes_nothing(self):
        old, new = self.pair()
        self.assertEqual(self.run_([(old, new)], lambda p, f: False), {new: new})
        self.assertEqual((self.files(), self.binned), ({"a.jpg": b"old", "a (2).jpg": b"new!"}, []))

    def test_keep_both_under_the_name_windows_chose(self):
        old, new = self.pair()
        both = os.path.join(self.dir, "a — копия.jpg")
        self.assertEqual(self.run_([(old, new)], lambda p, f: os.rename(p[0], both) or True), {new: both})
        self.assertEqual(len(self.files()), 2)

    def test_same_bytes_are_not_asked_about(self):
        old, new = self.pair(new=b"old")
        self.assertEqual(self.run_([(old, new)], lambda p, f: self.fail("спросили")), {new: ""})
        self.assertEqual(self.files(), {"a.jpg": b"old"})

    def test_two_new_with_one_name_are_asked_one_after_another(self):
        old, new = self.pair()
        third = self.file("a (3).jpg", b"third")
        other = self.pair("Фото/b.jpg")
        self.run_([(old, new), (old, third), other], lambda p, f: False)
        self.assertEqual(sorted(self.asked), [["a.jpg"], ["a.jpg"], ["b.jpg"]])
        self.assertEqual(sorted(self.files().values()), sorted([b"old", b"new!", b"third", b"old", b"new!"]))

    def test_file_gone_while_waiting(self):
        old, new = self.pair()
        os.remove(old)
        self.assertEqual(self.run_([(old, new)], lambda p, f: self.fail("спросили")), {})
        self.assertEqual(self.files(), {"a (2).jpg": b"new!"})

    def test_restore_after_crash(self):
        self.file("Фото/a.jpg", b"old")
        self.file("Фото/.duplio-0123abcd/Новые/a.jpg", b"new!")
        self.file(".duplio-свой/мой.txt", b"mine")
        clashcore.restore([self.dir])
        self.assertEqual(self.files(), {os.path.join("Фото", "a.jpg"): b"old", os.path.join("Фото", "a (2).jpg"): b"new!",
                                        os.path.join(".duplio-свой", "мой.txt"): b"mine"})

    def test_windows_moves_for_real_when_name_is_free(self):
        path = self.file("in/c.jpg", b"c")
        self.assertTrue(clashcore.shell_move([path], self.dir))
        self.assertEqual(self.files(), {"c.jpg": b"c"})


if __name__ == "__main__":
    unittest.main()
