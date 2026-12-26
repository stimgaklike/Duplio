"""«Запускать вместе с Windows»: запись и удаление — в своём ключе реестра, настоящий автозапуск не трогается."""

import os
import sys
import unittest
import winreg

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import startup  # noqa: E402

ISS = os.path.join(os.path.dirname(__file__), "..", "installer.iss")


class Startup(unittest.TestCase):
    def setUp(self):
        self.real, startup.KEY = startup.KEY, rf"Software\DuplioTest{os.getpid()}"

    def tearDown(self):
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, startup.KEY)
        except FileNotFoundError:
            pass                                      # этот тест ключа не создавал
        startup.KEY = self.real

    def test_on_and_off(self):
        startup.set_enabled(False)                    # выключить невключённое — не ошибка
        self.assertFalse(startup.enabled())
        startup.set_enabled(True)
        self.assertTrue(startup.enabled())
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, startup.KEY) as k:
            value = winreg.QueryValueEx(k, startup.NAME)[0]
        self.assertEqual(value, f'"{sys.executable}" --tray')        # путь с пробелами — в кавычках
        startup.set_enabled(False)
        self.assertFalse(startup.enabled())

    def test_uninstaller_removes_the_same_value(self):
        with open(ISS, encoding="utf-8-sig") as f:
            line = next(x for x in f if x.startswith("Root: HKCU"))
        self.assertIn(f'Subkey: "{self.real}"', line)
        self.assertIn(f'ValueName: "{startup.NAME}"', line)
        self.assertIn("uninsdeletevalue", line)


if __name__ == "__main__":
    unittest.main()
