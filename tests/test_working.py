"""Окно хода: Esc и крестик его не прячут, а кончилась работа — оно уходит вместе с затемнением. Настоящее: дольше полусекунды, на экране."""

import os
import sys
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

import ui_util as U  # noqa: E402


class Working(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        self.win = QWidget()
        self.win.resize(600, 400)
        self.win.show()
        self.addCleanup(self.win.close)

    def shown(self):
        dlg = U.Working(self.win, "Работаю", 10)
        dlg.born = time.monotonic() - 1                  # прошло больше полусекунды
        dlg.step(3, "3 из 10")
        self.app.processEvents()
        self.assertTrue(dlg.isVisible())
        return dlg

    def shades(self):
        return [x for x in self.win.findChildren(U.Shade) if x.isVisible()]

    def test_goes_away_when_done(self):
        dlg = self.shown()
        self.assertEqual(len(self.shades()), 1)
        dlg.finished_now()
        self.app.processEvents()
        self.assertFalse(dlg.isVisible(), "работа кончилась — окна нет")
        self.assertEqual(self.shades(), [])
        self.assertIsNone(QApplication.activeModalWidget(), "и программа снова отвечает")

    def test_stays_until_done(self):
        dlg = self.shown()
        QTest.keyClick(dlg, Qt.Key_Escape)
        dlg.close()
        self.app.processEvents()
        self.assertTrue(dlg.isVisible(), "работу на середине не бросаем")
        dlg.finished_now()

    def test_quick_work_shows_nothing(self):
        dlg = U.Working(self.win, "Работаю", 10)
        dlg.step(1, "1 из 10")
        self.assertFalse(dlg.isVisible())
        dlg.finished_now()
        self.assertFalse(dlg.isVisible())


if __name__ == "__main__":
    unittest.main()
