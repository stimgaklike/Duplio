import hashlib
import os
import shutil
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import signature  # noqa: E402
import updater  # noqa: E402


def release(tag, assets=None, **kw):
    data = dict(tag_name=tag, body="Что нового", html_url="https://example/r", draft=False, prerelease=False,
                assets=assets if assets is not None else [
                    {"name": f"Duplio-Setup-{tag.lstrip('v')}.exe", "browser_download_url": "https://example/x.exe",
                     "size": 10, "digest": "sha256:ABC"}])
    data.update(kw)
    return data


class Versions(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(updater.parse_version("v1.10.2"), (1, 10, 2))
        self.assertEqual(updater.parse_version("2.0"), (2, 0, 0))
        self.assertGreater(updater.parse_version("v1.10.0"), updater.parse_version("1.9.9"))   # не строками

    def test_newer_release_is_offered(self):
        u = updater.from_release(release("v1.2.0"), current="1.0.0")
        self.assertEqual((u.version, u.size, u.sha256), ("1.2.0", 10, "abc"))

    def test_same_or_older_is_not_offered(self):
        self.assertIsNone(updater.from_release(release("v1.0.0"), current="1.0.0"))
        self.assertIsNone(updater.from_release(release("v0.9.0"), current="1.0.0"))

    def test_drafts_prereleases_and_no_installer_are_skipped(self):
        self.assertIsNone(updater.from_release(release("v2.0.0", prerelease=True), current="1.0.0"))
        self.assertIsNone(updater.from_release(release("v2.0.0", assets=[{"name": "notes.txt"}]), current="1.0.0"))


class Notes(unittest.TestCase):
    BOTH = "## Что нового в 1.3.0\r\n\r\n- Телефон --- и ПК\r\n\r\n---\r\n\r\n**What's new in 1.3.0:** phone"

    def test_only_own_language(self):
        self.assertEqual(updater.notes_for(self.BOTH, "ru"), "## Что нового в 1.3.0\r\n\r\n- Телефон --- и ПК")
        self.assertEqual(updater.notes_for(self.BOTH, "en"), "**What's new in 1.3.0:** phone")

    def test_one_language_is_shown_to_all(self):
        for text in ("Что нового", "What's new", ""):
            self.assertEqual([updater.notes_for(text, x) for x in ("ru", "en")], [text, text])


class Signed(unittest.TestCase):
    """Без подписи автора обновление не предлагается, с чужой — ошибка."""

    def setUp(self):
        self.key, self.sha = signature.new_key(), "ab" * 32
        for mod, name in ((signature, "KEYS"), (updater, "_get_json"), (updater, "_get_text")):
            self.addCleanup(setattr, mod, name, getattr(mod, name))
        signature.KEYS = (self.key[:64].hex(),)
        self.text = signature.sign(self.key, signature.message("2.0.0", 10, self.sha))
        updater._get_text = lambda url: self.text if url == "https://example/x.exe.sig" else ""
        self.assets = [{"name": "Duplio-Setup-2.0.0.exe", "browser_download_url": "https://example/x.exe", "size": 10, "digest": "sha256:" + self.sha},
                       {"name": "Duplio-Setup-2.0.0.exe.sig", "browser_download_url": "https://example/x.exe.sig"}]
        updater._get_json = lambda url: release("v2.0.0", assets=self.assets)

    def test_signed_is_offered(self):
        self.assertEqual(updater.check("1.0.0").sha256, self.sha)

    def test_not_signed_yet(self):
        del self.assets[1]
        self.assertIsNone(updater.check("1.0.0"))

    def test_forged(self):
        for spoil in (lambda: self.assets[0].update(digest="sha256:" + "cd" * 32), lambda: self.assets[0].update(size=11),
                      lambda: setattr(self, "text", signature.sign(signature.new_key(), signature.message("2.0.0", 10, self.sha))),
                      lambda: setattr(updater, "_get_json", lambda url: release("v3.0.0", assets=[dict(a, name=a["name"].replace("2.0.0", "3.0.0")) for a in self.assets]))):
            self.setUp()
            spoil()
            with self.assertRaises(updater.Forged):
                updater.check("1.0.0")

    def test_no_digest_no_update(self):
        del self.assets[0]["digest"]
        self.assertIsNone(updater.check("1.0.0"))


class Check(unittest.TestCase):
    def test_no_releases_yet_means_no_update(self):
        import urllib.error

        def boom(url):
            raise urllib.error.HTTPError(url, 404, "Not Found", None, None)
        saved = updater._get_json
        updater._get_json = boom
        try:
            self.assertIsNone(updater.check())
        finally:
            updater._get_json = saved

    def test_other_errors_are_reported(self):
        import urllib.error

        def boom(url):
            raise urllib.error.HTTPError(url, 500, "Server Error", None, None)
        saved = updater._get_json
        updater._get_json = boom
        try:
            with self.assertRaises(urllib.error.HTTPError):
                updater.check()
        finally:
            updater._get_json = saved


class Download(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="upd_")
        self.src = os.path.join(self.dir, "src.exe")
        self.data = os.urandom(700_000)
        with open(self.src, "wb") as f:
            f.write(self.data)
        self.out = os.path.join(self.dir, "out")
        os.makedirs(self.out)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def upd(self, sha=None, size=None):
        return updater.Update("9.9.9", "", Path(self.src).as_uri(), size if size is not None else len(self.data),
                              sha if sha is not None else hashlib.sha256(self.data).hexdigest(), "")

    def test_good_download(self):
        seen = []
        p = updater.download(self.upd(), progress=lambda d, t: seen.append((d, t)), folder=self.out)
        self.assertEqual(open(p, "rb").read(), self.data)
        self.assertEqual(seen[-1], (len(self.data), len(self.data)))
        self.assertEqual(os.listdir(self.out), ["Duplio-Setup-9.9.9.exe"])

    def test_wrong_checksum_leaves_nothing(self):
        with self.assertRaises(ValueError):
            updater.download(self.upd(sha="0" * 64), folder=self.out)
        self.assertEqual(os.listdir(self.out), [])          # ни готового файла, ни .part

    def test_wrong_size_leaves_nothing(self):
        with self.assertRaises(IOError):
            updater.download(self.upd(size=123), folder=self.out)
        self.assertEqual(os.listdir(self.out), [])

    def test_swapped_before_install(self):
        """Скачанный файл полежал, и его подменили — не запускаем."""
        started = []
        self.addCleanup(setattr, updater.subprocess, "Popen", updater.subprocess.Popen)
        updater.subprocess.Popen = lambda cmd, **kw: started.append(cmd[0])
        p, sha = updater.download(self.upd(), folder=self.out), hashlib.sha256(self.data).hexdigest()
        updater.install(p, sha)
        with open(p, "ab") as f:
            f.write(b"1")
        with self.assertRaises(ValueError):
            updater.install(p, sha)
        self.assertEqual(started, [p])

    def test_cancel(self):
        ev = threading.Event()
        ev.set()
        with self.assertRaises(updater.Cancelled):
            updater.download(self.upd(), cancel=ev, folder=self.out)
        self.assertEqual(os.listdir(self.out), [])

    def test_cleanup_removes_old_installers_only(self):
        for n in ("Duplio-Setup-1.0.0.exe", "Duplio-Setup-1.1.0.exe.part", "other.exe"):
            open(os.path.join(self.out, n), "wb").close()
        updater.cleanup(self.out)
        self.assertEqual(os.listdir(self.out), ["other.exe"])


if __name__ == "__main__":
    unittest.main()
