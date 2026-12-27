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

from PySide6.QtCore import QEventLoop, QPoint, QPointF, Qt, QTimer
from PySide6.QtGui import QColor, QImage, QMouseEvent, QPainter, QPixmap, QWheelEvent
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
from component.list.category_list_widget import CategoryListWidget
from component.list.comic_item_delegate import ComicCardData, ComicItemDelegate
from component.list.comic_list_widget import ComicListWidget
from component.widget.animation_stack_widget import AnimationStackWidget
from config import config
from config.setting import Setting, SettingValue
from view.download.download_all_item import DownloadAllItem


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
        # Pure delegate mode: zero child QWidgets inside viewport
        self.assertEqual(lst.viewport().findChildren(QWidget), [])
        self.assertIsInstance(lst.itemDelegate(), ComicItemDelegate)
        self.assertTrue(lst.viewport().testAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent))
        vp_rect = lst.viewport().rect()
        for row in range(lst.count()):
            item = lst.item(row)
            if item.isHidden():
                continue
            card = lst.itemWidget(item)
            self.assertIsInstance(card, ComicCardData)
            vr = lst.visualRect(lst.indexFromItem(item))
            self.assertTrue(vr.isValid(), f"row {row} invalid visualRect")
            if vp_rect.contains(vr.center()):
                self.assertEqual(
                    lst.indexAt(vr.center()).row(),
                    row,
                    f"row {row} hit-test mismatch: visualRect={vr} scroll={lst.verticalScrollBar().value()}",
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
        _wait(800)
        self._assert_items_aligned(lst)
        vr0 = lst.visualRect(lst.indexFromItem(lst.item(0)))
        self.assertEqual(vr0.y(), 0)
        self.assertEqual(lst.indexAt(vr0.center()).row(), 0)

    def test_mid_scroll_up_and_return_does_not_clip_first_row(self):
        _, _, sub, lst = self._build_window()

        lst.vScrollBar.ScrollTo(500)
        _wait(800)
        lst.vScrollBar.ScrollValue(-500)
        _wait(40)
        sub.SwitchWidgetByIndex(1)
        _wait(350)
        sub.SwitchWidgetByIndex(0)
        _wait(350)

        self._assert_items_aligned(lst)
        lst.vScrollBar.ScrollTo(0)
        _wait(800)
        self._assert_items_aligned(lst)
        vr0 = lst.visualRect(lst.indexFromItem(lst.item(0)))
        vr5 = lst.visualRect(lst.indexFromItem(lst.item(5)))
        self.assertEqual(vr0.y(), 0)
        self.assertEqual(lst.indexAt(vr5.center()).row(), 5)

    def test_mid_scroll_enter_read_view_and_return_keeps_items_aligned(self):
        _, total, _, lst = self._build_window()

        lst.vScrollBar.ScrollValue(400)
        _wait(40)
        total.setCurrentIndex(1)
        _wait(450)
        total.setCurrentIndex(0)
        _wait(50)

        self._assert_items_aligned(lst)

    def test_direct_scrollbar_change_while_hidden_stays_aligned(self):
        _, total, _, lst = self._build_window()

        total.setCurrentIndex(1)
        _wait(20)
        QScrollBar.setValue(lst.verticalScrollBar(), 320)
        _wait(20)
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
        _wait(450)

        self.assertEqual(lst.verticalScrollBar().value(), 0)
        self._assert_items_aligned(lst)

    def test_smooth_scroll_syncs_after_external_value_change(self):
        _, _, _, lst = self._build_window()

        lst.vScrollBar.ScrollTo(1200)
        _wait(900)
        QScrollBar.setValue(lst.verticalScrollBar(), 0)
        _wait(20)
        lst.vScrollBar.ScrollValue(120)
        _wait(700)

        self.assertEqual(lst.verticalScrollBar().value(), 120)
        self._assert_items_aligned(lst)

    def test_qscroller_mid_flick_hide_and_show_keeps_items_aligned(self):
        lst = ComicListWidget(None)
        lst.resize(1000, 600)
        lst.show()
        self.addCleanup(lst.close)
        _wait(30)
        for i in range(30):
            lst.AddBookItem(f"g_{i}", f"Book {i}", "Cat", "", "", "100", "", "20", False)
        _wait(30)

        # Always-on touch-only gesture (never hijacks mouse LeftMouseButtonGesture)
        self.assertTrue(QScroller.hasScroller(lst.viewport()))
        self.assertNotEqual(QScroller.grabbedGesture(lst.viewport()), Qt.GestureType(0))
        self.assertTrue(lst.viewport().testAttribute(Qt.WidgetAttribute.WA_AcceptTouchEvents))
        self.assertIsNotNone(lst.vScrollBar)

        scroller = QScroller.scroller(lst.viewport())
        scroller.scrollTo(QPointF(0, 600), 400)
        _wait(40)
        lst.hide()
        _wait(500)
        lst.show()
        _wait(30)

        self._assert_items_aligned(lst)

    def test_trackpad_pixel_delta_scrolls_immediately_and_coexists_with_touch(self):
        from component.scroll_area.smooth_scroll_area import SmoothScrollArea
        from component.tab.base_table_widget import BaseTableWidget

        _, _, _, lst = self._build_window()
        ev = QWheelEvent(
            QPointF(200, 200),
            QPointF(200, 200),
            QPoint(0, -45),
            QPoint(0, -45),
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.ScrollUpdate,
            False,
        )
        QApplication.sendEvent(lst.viewport(), ev)
        self.assertEqual(lst.verticalScrollBar().value(), 45)

        area = SmoothScrollArea(None)
        self.addCleanup(area.close)
        self.assertTrue(QScroller.hasScroller(area.viewport()))
        self.assertNotEqual(QScroller.grabbedGesture(area.viewport()), Qt.GestureType(0))
        self.assertTrue(area.viewport().testAttribute(Qt.WidgetAttribute.WA_AcceptTouchEvents))
        table = BaseTableWidget(None)
        self.addCleanup(table.close)
        self.assertTrue(QScroller.hasScroller(table.viewport()))
        self.assertNotEqual(QScroller.grabbedGesture(table.viewport()), Qt.GestureType(0))
        self.assertTrue(table.viewport().testAttribute(Qt.WidgetAttribute.WA_AcceptTouchEvents))

    def test_touch_swipe_suppresses_item_click_while_normal_click_works(self):
        _, _, _, lst = self._build_window()
        clicked_rows = []
        lst.itemClicked.disconnect(lst.SelectItem)
        lst.itemClicked.connect(lambda it: clicked_rows.append(lst.row(it)))

        vp = lst.viewport()
        vr0 = lst.visualRect(lst.indexFromItem(lst.item(0)))
        pt = QPointF(vr0.center())

        # 1. Normal mouse click works even while mouse-wheel SmoothScrollBar is gliding
        lst.vScrollBar.ScrollValue(300)
        _wait(30)
        vr0 = lst.visualRect(lst.indexFromItem(lst.item(0)))
        pt = QPointF(vr0.center())
        QApplication.sendEvent(
            vp,
            QMouseEvent(
                QMouseEvent.Type.MouseButtonPress,
                pt,
                pt,
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            ),
        )
        # Simulate SmoothScrollBar advancing a few pixels between mouse press and release
        QScrollBar.setValue(lst.verticalScrollBar(), lst.verticalScrollBar().value() + 12)
        QApplication.sendEvent(
            vp,
            QMouseEvent(
                QMouseEvent.Type.MouseButtonRelease,
                pt,
                pt,
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
            ),
        )
        self.assertEqual(clicked_rows, [0])
        lst.vScrollBar.Stop()
        QScrollBar.setValue(lst.verticalScrollBar(), 0)

        # 2. Touch/RDP swipe (QScroller Dragging / active touch) suppresses item click
        clicked_rows.clear()
        vr0 = lst.visualRect(lst.indexFromItem(lst.item(0)))
        pt = QPointF(vr0.center())
        guard = vp._bikaTouchGuard
        guard._touchActive = True
        QApplication.sendEvent(
            vp,
            QMouseEvent(
                QMouseEvent.Type.MouseButtonPress,
                pt,
                pt,
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            ),
        )
        guard._OnScrollerStateChanged(QScroller.State.Dragging)
        QScrollBar.setValue(lst.verticalScrollBar(), 60)
        QApplication.sendEvent(
            vp,
            QMouseEvent(
                QMouseEvent.Type.MouseButtonRelease,
                pt,
                pt,
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
            ),
        )
        guard._OnScrollerStateChanged(QScroller.State.Inactive)
        guard._touchActive = False
        self.assertEqual(clicked_rows, [])

        # 3. Real mouse click right after touch scroll settles still works immediately
        QScrollBar.setValue(lst.verticalScrollBar(), 0)
        vr0 = lst.visualRect(lst.indexFromItem(lst.item(0)))
        pt = QPointF(vr0.center())
        QApplication.sendEvent(
            vp,
            QMouseEvent(
                QMouseEvent.Type.MouseButtonPress,
                pt,
                pt,
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            ),
        )
        QApplication.sendEvent(
            vp,
            QMouseEvent(
                QMouseEvent.Type.MouseButtonRelease,
                pt,
                pt,
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
            ),
        )
        self.assertEqual(clicked_rows, [0])

    def test_delegate_render_rounded_cover_batch_hover_and_download_all_compat(self):
        _, _, _, lst = self._build_window(item_count=6)
        img = QImage(300, 420, QImage.Format.Format_RGB32)
        img.fill(QColor("#F45B93"))
        img.setDevicePixelRatio(1.5)

        card0 = lst.itemWidget(lst.item(0))
        card0.SetQImage(img)
        self.assertIsNotNone(card0._roundedPixmap)
        self.assertFalse(card0._roundedPixmap.isNull())
        self.assertIsInstance(card0._drawOffsetX, int)
        self.assertIsInstance(card0._drawOffsetY, int)

        # Batch select & hover rendering
        lst.OpenBatch()
        card0.SetSelect(True)
        vr0 = lst.visualRect(lst.indexFromItem(lst.item(0)))
        ev = QMouseEvent(
            QMouseEvent.Type.MouseMove,
            QPointF(vr0.center()),
            QPointF(vr0.center()),
            Qt.MouseButton.NoButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
        lst.mouseMoveEvent(ev)
        self.assertEqual(lst._hoveredRow, 0)

        # Render full widget to pixmap without errors
        canvas = QPixmap(lst.size())
        lst.render(canvas)
        self.assertFalse(canvas.isNull())

        # DownloadAllItem compatibility with ComicCardData
        items = DownloadAllItem.MakeAllItem(lst)
        self.assertEqual(len(items), 6)
        self.assertEqual(items[0].bookId, "id_0")
        self.assertEqual(items[0].title, "Book 0")

    def test_category_list_uses_delegate_with_zero_child_widgets(self):
        cat = CategoryListWidget(None)
        cat.resize(900, 600)
        cat.show()
        self.addCleanup(cat.close)
        for i in range(6):
            cat.AddBookItem(str(i), f"Category {i}", "", "")
        _wait(30)

        self.assertEqual(cat.viewport().findChildren(QWidget), [])
        self.assertTrue(cat.viewport().testAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent))
        self.assertEqual(cat.itemWidget(cat.item(0)).nameLable.text(), "Category 0")
        canvas = QPixmap(cat.size())
        cat.render(canvas)
        self.assertFalse(canvas.isNull())

    def test_lazy_load_fires_once_and_cancels_on_clear(self):
        loaded_rows = []
        lst = ComicListWidget(None)
        lst.resize(900, 600)
        lst.LoadingPicture = lambda row: loaded_rows.append(row)
        lst.show()
        self.addCleanup(lst.close)

        old_flag = config.IsLoadingPicture
        config.IsLoadingPicture = True
        self.addCleanup(setattr, config, "IsLoadingPicture", old_flag)

        lst.AddBookItem("b0", "Book 0", "Cat", "https://example.com", "a.jpg", "10", "", "20", False)
        lst.AddBookItem("b1", "Book 1", "Cat", "https://example.com", "b.jpg", "10", "", "20", False)
        lst.viewport().repaint()
        _wait(30)
        self.assertEqual(loaded_rows, [0, 1])

        # Repainting again must not re-trigger lazy load
        lst.viewport().repaint()
        _wait(30)
        self.assertEqual(loaded_rows, [0, 1])

        # Clearing before queued flush drops stale pending loads
        loaded_rows.clear()
        lst.clear()
        lst.AddBookItem("b2", "Book 2", "Cat", "https://example.com", "c.jpg", "10", "", "20", False)
        lst._ScheduleLazyLoad(lst.model().index(0, 0))
        lst.clear()
        _wait(30)
        self.assertEqual(loaded_rows, [])

    def test_smooth_scroll_bar_adapts_interval_to_refresh_rate(self):
        _, _, _, lst = self._build_window()
        sb = lst.vScrollBar

        with patch.object(sb, "_GetRefreshRate", return_value=60.0):
            self.assertEqual(sb._UpdateTimerInterval(), 17)
        with patch.object(sb, "_GetRefreshRate", return_value=120.0):
            self.assertEqual(sb._UpdateTimerInterval(), 8)
        with patch.object(sb, "_GetRefreshRate", return_value=144.0):
            self.assertEqual(sb._UpdateTimerInterval(), 7)
        with patch.object(sb, "_GetRefreshRate", return_value=240.0):
            self.assertEqual(sb._UpdateTimerInterval(), 4)

    def test_dwm_vsync_pacer_drives_scroll_and_falls_back_on_error(self):
        import time
        from component.scroll.smooth_scroll_bar import _DwmVsyncPacer

        _, _, _, lst = self._build_window()
        sb = lst.vScrollBar

        class _FakeDwm:
            def __init__(self, fail_after=None):
                self.calls = 0
                self.fail_after = fail_after

            def DwmFlush(self):
                self.calls += 1
                time.sleep(0.008)
                if self.fail_after is not None and self.calls > self.fail_after:
                    return -1
                return 0

        pacer = _DwmVsyncPacer()
        pacer._dwm = _FakeDwm()
        pacer._available = True
        self.addCleanup(pacer.Shutdown)

        with patch.object(_DwmVsyncPacer, "Instance", return_value=pacer):
            sb.ScrollValue(120)
            _wait(600)
        self.assertEqual(sb.value(), 120)
        self.assertGreater(pacer._dwm.calls, 2)

        # Fallback to QTimer if DwmFlush returns non-zero error code
        pacer2 = _DwmVsyncPacer()
        pacer2._dwm = _FakeDwm(fail_after=1)
        pacer2._available = True
        self.addCleanup(pacer2.Shutdown)

        with patch.object(_DwmVsyncPacer, "Instance", return_value=pacer2):
            sb.ScrollValue(120)
            _wait(600)
        self.assertEqual(sb.value(), 240)
        self.assertFalse(pacer2.IsAvailable())


if __name__ == "__main__":
    unittest.main()
