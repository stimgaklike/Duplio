"""Приложение для телефона в сборке: берётся точно тот файл, что закреплён; своя сборка не затирается."""

import contextlib
import hashlib
import io
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))
import fetch_tools as ft  # noqa: E402


class FetchApk(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="fetch_apk_")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.web, body = os.path.join(self.dir, "Duplio-9.apk"), b"apk" * 1000
        with open(self.web, "wb") as f:
            f.write(body)
        for name, value in (("PHONE", os.path.join(self.dir, "phone")), ("CACHE", os.path.join(self.dir, "cache")),
                            ("APK", dict(name="app", url="file:///" + self.web.replace("\\", "/"), code=77, size=len(body),
                                         sha256=hashlib.sha256(body).hexdigest()))):
            self.addCleanup(setattr, ft, name, getattr(ft, name))
            setattr(ft, name, value)
        os.makedirs(ft.PHONE)
        self.apk, self.body = os.path.join(ft.PHONE, "Duplio.apk"), body

    def fetch(self):
        with contextlib.redirect_stdout(io.StringIO()):
            ft.fetch_apk()

    def read(self, path):
        with open(path, "rb") as f:
            return f.read()

    def test_puts_the_app_and_its_number(self):
        self.fetch()
        self.assertEqual((self.read(self.apk), self.read(self.apk + ".version")), (self.body, b"77"))

    def test_foreign_file_is_refused(self):
        with open(self.web, "wb") as f:
            f.write(b"xyz" * 1000)                       # размер тот же
        with self.assertRaises(SystemExit):
            self.fetch()
        self.assertEqual(os.listdir(ft.PHONE), [])

    def test_own_build_stays(self):
        for path, body in ((self.apk, b"mine"), (self.apk + ".version", b"99")):
            with open(path, "wb") as f:
                f.write(body)
        self.fetch()
        self.assertEqual((self.read(self.apk), self.read(self.apk + ".version")), (b"mine", b"99"))


if __name__ == "__main__":
    unittest.main()
