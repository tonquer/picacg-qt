import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from PySide6.QtCore import QEventLoop, QPointF, QTimer
from PySide6.QtWidgets import (
    QApplication,
    QMainWindow,
    QScrollBar,
    QScroller,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

import images_rc  # noqa: F401
from component.list.comic_list_widget import ComicListWidget
from component.widget.animation_stack_widget import AnimationStackWidget
from config.setting import Setting, SettingValue


def _wait(ms: int):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


class _DummyPage(QWidget):
    def SwitchCurrent(self, **kwargs):
        pass


class _ListPage(QWidget):
    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.bookList = ComicListWidget(self)
        layout.addWidget(self.bookList)

    def SwitchCurrent(self, **kwargs):
        pass


class ComicListScrollSyncTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self._saved_settings = {}
        for name in dir(Setting):
            val = getattr(Setting, name)
            if isinstance(val, SettingValue):
                self._saved_settings[name] = dict(val.__dict__)
        save_patch = patch.object(Setting, "SaveSettingV", return_value=None)
        save_patch.start()
        self.addCleanup(save_patch.stop)
        self.addCleanup(self._restore_settings)

    def _restore_settings(self):
        for name, state in self._saved_settings.items():
            val = getattr(Setting, name)
            val.__dict__.clear()
            val.__dict__.update(state)

    def _build_window(self, item_count=30):
        win = QMainWindow()
        total = QStackedWidget()
        sub = AnimationStackWidget()
        list_page = _ListPage()
        detail_page = _DummyPage()
        read_page = _DummyPage()
        sub.addWidget(list_page)
        sub.addWidget(detail_page)
        sub.subStackList = [0, 1]
        total.addWidget(sub)
        total.addWidget(read_page)
        win.setCentralWidget(total)
        win.resize(1200, 700)
        win.show()
        _wait(30)

        lst = list_page.bookList
        for i in range(item_count):
            lst.AddBookItem(f"id_{i}", f"Book {i}", "Cat", "", "", "100", "", "20", False)
        _wait(30)
        self.addCleanup(win.close)
        return win, total, sub, lst

    def _assert_items_aligned(self, lst: ComicListWidget):
        for row in range(lst.count()):
            item = lst.item(row)
            if item.isHidden():
                continue
            widget = lst.itemWidget(item)
            vr = lst.visualRect(lst.indexFromItem(item))
            wg = widget.geometry()
            self.assertEqual(
                wg,
                vr,
                f"row {row} geometry mismatch: widget={wg} visualRect={vr} scroll={lst.verticalScrollBar().value()}",
            )

    def test_mid_scroll_down_and_return_keeps_items_aligned(self):
        _, _, sub, lst = self._build_window()

        lst.vScrollBar.ScrollValue(500)
        _wait(40)
        sub.SwitchWidgetByIndex(1)
        _wait(350)
        sub.SwitchWidgetByIndex(0)
        _wait(350)

        self._assert_items_aligned(lst)
        lst.vScrollBar.ScrollTo(0)
        _wait(600)
        self._assert_items_aligned(lst)
        self.assertEqual(lst.itemWidget(lst.item(0)).geometry().y(), 0)
        self.assertEqual(lst.indexAt(lst.itemWidget(lst.item(0)).geometry().center()).row(), 0)

    def test_mid_scroll_up_and_return_does_not_clip_first_row(self):
        _, _, sub, lst = self._build_window()

        lst.vScrollBar.ScrollTo(500)
        _wait(600)
        lst.vScrollBar.ScrollValue(-500)
        _wait(40)
        sub.SwitchWidgetByIndex(1)
        _wait(350)
        sub.SwitchWidgetByIndex(0)
        _wait(350)

        self._assert_items_aligned(lst)
        lst.vScrollBar.ScrollTo(0)
        _wait(600)
        self._assert_items_aligned(lst)
        self.assertEqual(lst.itemWidget(lst.item(0)).geometry().y(), 0)
        self.assertEqual(lst.indexAt(lst.itemWidget(lst.item(5)).geometry().center()).row(), 5)

    def test_mid_scroll_enter_read_view_and_return_keeps_items_aligned(self):
        _, total, _, lst = self._build_window()

        lst.vScrollBar.ScrollValue(400)
        _wait(40)
        total.setCurrentIndex(1)
        _wait(600)
        total.setCurrentIndex(0)
        _wait(50)

        self._assert_items_aligned(lst)

    def test_direct_scrollbar_change_while_hidden_stays_aligned(self):
        _, total, _, lst = self._build_window()

        total.setCurrentIndex(1)
        _wait(20)
        QScrollBar.setValue(lst.verticalScrollBar(), 320)
        _wait(20)
        # Even while still hidden (e.g. during AnimationStackWidget.render()), items stay synced
        self._assert_items_aligned(lst)

        total.setCurrentIndex(0)
        _wait(30)
        self._assert_items_aligned(lst)

    def test_clear_stops_running_smooth_scroll_animation(self):
        _, _, _, lst = self._build_window()

        lst.vScrollBar.ScrollValue(600)
        _wait(40)
        lst.clear()
        for i in range(30):
            lst.AddBookItem(f"new_{i}", f"New Book {i}", "Cat", "", "", "100", "", "20", False)
        _wait(600)

        self.assertEqual(lst.verticalScrollBar().value(), 0)
        self._assert_items_aligned(lst)

    def test_smooth_scroll_syncs_after_external_value_change(self):
        _, _, _, lst = self._build_window()

        lst.vScrollBar.ScrollTo(1200)
        _wait(600)
        QScrollBar.setValue(lst.verticalScrollBar(), 0)
        _wait(20)
        lst.vScrollBar.ScrollValue(120)
        _wait(600)

        self.assertEqual(lst.verticalScrollBar().value(), 120)
        self._assert_items_aligned(lst)

    def test_qscroller_mid_flick_hide_and_show_keeps_items_aligned(self):
        Setting.IsGrabGesture._value = 1
        lst = ComicListWidget(None)
        lst.resize(1000, 600)
        lst.show()
        self.addCleanup(lst.close)
        _wait(30)
        for i in range(30):
            lst.AddBookItem(f"g_{i}", f"Book {i}", "Cat", "", "", "100", "", "20", False)
        _wait(30)

        scroller = QScroller.scroller(lst)
        scroller.scrollTo(QPointF(0, 600), 400)
        _wait(40)
        lst.hide()
        _wait(500)
        lst.show()
        _wait(30)

        self._assert_items_aligned(lst)


if __name__ == "__main__":
    unittest.main()
