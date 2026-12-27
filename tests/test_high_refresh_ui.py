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

from PySide6.QtCore import QEventLoop, QPoint, QPointF, QTimer, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import (
    QApplication,
    QLabel,
    QListWidget,
    QPlainTextEdit,
    QTableWidget,
    QTextBrowser,
    QWidget,
)

import images_rc  # noqa: F401
from component.button.switch_button import SwitchButton
from component.dialog.base_mask_dialog import BaseMaskDialog
from component.label.msg_label import MsgLabel
from component.scroll.smooth_scroll_bar import SmoothScrollBar
from component.scroll.touch_scroll import InstallSmoothScroll
from component.scroll.vsync_pacer import (
    GetWidgetRefreshRate,
    VsyncEasingAnimation,
    VsyncTicker,
)
from component.scroll_area.smooth_scroll_area import SmoothScrollArea
from component.tab.base_table_widget import BaseTableWidget
from component.widget.animation_stack_widget import AnimationStackWidget
from view.read.read_new_graphics import ReadNewGraphics
from view.read.read_new_graphics_item import ReadNewGraphicsItem


def _wait(ms: int):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


class _DummyPage(QWidget):
    def __init__(self, text="page"):
        super().__init__()
        self.label = QLabel(text, self)
        self.switched = []
        self.renderCalls = 0

    def SwitchCurrent(self, **kwargs):
        self.switched.append(kwargs)

    def render(self, *args, **kwargs):
        self.renderCalls += 1
        return super().render(*args, **kwargs)


class HighRefreshRateUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_refresh_rate_supports_up_to_480hz_and_ticker_interval(self):
        class _FakeScreen:
            def __init__(self, hz):
                self._hz = hz

            def refreshRate(self):
                return self._hz

        with patch.object(QApplication, "primaryScreen", return_value=_FakeScreen(360.0)):
            self.assertEqual(GetWidgetRefreshRate(), 360.0)
            ticker = VsyncTicker(lambda dt: None)
            self.assertEqual(ticker._UpdateTimerInterval(), 3)

        with patch.object(QApplication, "primaryScreen", return_value=_FakeScreen(480.0)):
            self.assertEqual(GetWidgetRefreshRate(), 480.0)
            ticker = VsyncTicker(lambda dt: None)
            self.assertEqual(ticker._UpdateTimerInterval(), 2)

        with patch.object(QApplication, "primaryScreen", return_value=_FakeScreen(900.0)):
            self.assertEqual(GetWidgetRefreshRate(), 480.0)

        with patch.object(QApplication, "primaryScreen", return_value=_FakeScreen(30.0)):
            self.assertEqual(GetWidgetRefreshRate(), 60.0)

    def test_vsync_easing_animation_custom_easing_and_progress(self):
        progress = []
        values = []
        done = []

        anim = VsyncEasingAnimation(easing=lambda t: t * t)
        anim.setStartValue(10.0)
        anim.setEndValue(20.0)
        anim.setDuration(60)
        anim.progressChanged.connect(progress.append)
        anim.valueChanged.connect(values.append)
        anim.finished.connect(lambda: done.append(True))

        anim.start()
        _wait(200)

        self.assertEqual(done, [True])
        self.assertGreaterEqual(len(progress), 2)
        self.assertAlmostEqual(progress[-1], 1.0, places=4)
        self.assertAlmostEqual(values[-1], 20.0, places=4)

    def test_animation_stack_caches_snapshots_and_handles_reentry(self):
        stack = AnimationStackWidget()
        stack.resize(400, 300)
        p0 = _DummyPage("p0")
        p1 = _DummyPage("p1")
        p2 = _DummyPage("p2")
        stack.addWidget(p0)
        stack.addWidget(p1)
        stack.addWidget(p2)
        stack.subStackList = [0, 1, 2]
        stack.show()
        QApplication.processEvents()

        stack.SwitchWidgetByIndex(1, from_page=0)
        self.assertIsInstance(stack.animation, VsyncEasingAnimation)
        self.assertTrue(stack.animation.isRunning())
        self.assertIsNotNone(stack._prevPixmap)
        self.assertIsNotNone(stack._nextPixmap)
        # Snapshots captured once at start, not per repaint
        self.assertEqual(p0.renderCalls, 1)
        self.assertEqual(p1.renderCalls, 1)

        stack.repaint()
        stack.repaint()
        self.assertEqual(p0.renderCalls, 1)
        self.assertEqual(p1.renderCalls, 1)

        # Re-enter mid-animation: smoothly settle and switch to page 2
        stack.SwitchWidgetByIndex(2, from_page=1)
        _wait(350)

        self.assertFalse(stack.animation.isRunning())
        self.assertEqual(stack.currentIndex(), 2)
        self.assertEqual(p2.switched, [{"from_page": 1}])
        self.assertIsNone(stack._prevPixmap)
        self.assertIsNone(stack._nextPixmap)
        stack.close()

    def test_switch_button_uses_vsync_animation(self):
        btn = SwitchButton(state=False)
        btn.show()
        QApplication.processEvents()

        self.assertIsInstance(btn._ani, VsyncEasingAnimation)
        btn.SetState(True, animate=True)
        self.assertTrue(btn._ani.isRunning())
        _wait(260)

        self.assertFalse(btn._ani.isRunning())
        self.assertAlmostEqual(btn._knobPos, 1.0, places=4)
        btn.close()

    def test_base_mask_dialog_fade_uses_vsync_and_cleans_up(self):
        host = QWidget()
        host.resize(600, 400)
        host.show()
        dlg = BaseMaskDialog(host)
        dlg.show()
        self.assertIsInstance(dlg._opacityAni, VsyncEasingAnimation)
        _wait(280)
        self.assertIsNone(dlg._opacityAni)
        self.assertIsNone(dlg.graphicsEffect())

        # Closing mid-fade must also clean up cleanly
        dlg.hide()
        dlg.show()
        self.assertIsNotNone(dlg._opacityAni)
        dlg.close()
        self.assertIsNone(dlg._opacityAni)
        host.close()

    def test_msg_label_toast_progress_and_stop(self):
        host = QWidget()
        host.resize(600, 400)
        toast = MsgLabel(host)
        self.assertIsInstance(toast._anim, VsyncEasingAnimation)

        toast._startPos = QPoint(100, 64)
        toast._endPos = QPoint(100, 40)
        toast._OnAnimProgress(0.0)
        self.assertAlmostEqual(toast.windowOpacity(), 0.98, places=2)
        toast._OnAnimProgress(0.5)
        self.assertAlmostEqual(toast.windowOpacity(), 0.98, places=2)
        toast._OnAnimProgress(1.0)
        self.assertAlmostEqual(toast.windowOpacity(), 0.0, places=2)
        self.assertEqual(toast.y(), 40)

        toast.initAnimation(QPoint(100, 64), QPoint(100, 40))
        self.assertTrue(toast._anim.isRunning())
        toast.stop()
        self.assertFalse(toast._anim.isRunning())
        host.close()

    def test_reader_spinner_uses_vsync_ticker_and_advances_by_dt(self):
        view = ReadNewGraphics()
        self.assertIsInstance(view._spin_timer, VsyncTicker)
        ReadNewGraphicsItem.SPIN_PHASE = 0.0

        # Without active downloading/upscaling items, _on_spin stops the ticker
        view._spin_timer.start()
        view._on_spin(0.1)
        self.assertAlmostEqual(ReadNewGraphicsItem.SPIN_PHASE, 0.1 * ReadNewGraphicsItem.SPIN_SPEED, places=5)
        self.assertFalse(view._spin_timer.isActive())

        # With an active downloading item (unknown size), ticker stays active
        item = ReadNewGraphicsItem(0)
        item._reply = object()
        item._progress = None
        view._items = [item]
        view._spin_timer.start()
        view._on_spin(0.2)
        self.assertTrue(view._spin_timer.isActive())
        view._spin_timer.stop()
        view.close()

    def test_install_smooth_scroll_and_containers(self):
        # BaseTableWidget gets both vertical & horizontal SmoothScrollBar
        tbl = BaseTableWidget(None)
        tbl.setRowCount(40)
        tbl.setColumnCount(8)
        tbl.resize(300, 200)
        tbl.show()
        self.assertIsInstance(tbl.verticalScrollBar(), SmoothScrollBar)
        self.assertIsInstance(tbl.horizontalScrollBar(), SmoothScrollBar)

        ev = QWheelEvent(
            QPointF(50, 50),
            QPointF(50, 50),
            QPoint(0, 0),
            QPoint(0, -120),
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.NoScrollPhase,
            False,
        )
        QApplication.sendEvent(tbl.viewport(), ev)
        _wait(250)
        self.assertGreater(tbl.verticalScrollBar().value(), 0)
        tbl.close()

        # SmoothScrollArea supports both vScrollBar & hScrollBar
        area = SmoothScrollArea()
        content = QWidget()
        content.setFixedSize(800, 800)
        area.setWidget(content)
        area.resize(200, 200)
        area.show()
        self.assertIsInstance(area.verticalScrollBar(), SmoothScrollBar)
        self.assertIsInstance(area.horizontalScrollBar(), SmoothScrollBar)
        shiftWheel = QWheelEvent(
            QPointF(50, 50),
            QPointF(50, 50),
            QPoint(0, 0),
            QPoint(0, -120),
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.ShiftModifier,
            Qt.ScrollPhase.NoScrollPhase,
            False,
        )
        area.wheelEvent(shiftWheel)
        _wait(250)
        self.assertGreater(area.horizontalScrollBar().value(), 0)
        area.close()

        # Generic InstallSmoothScroll on QTableWidget, QListWidget, QTextBrowser, and skips QPlainTextEdit
        rawTable = QTableWidget(20, 4)
        vBar, hBar = InstallSmoothScroll(rawTable, vertical=True, horizontal=True)
        self.assertIsInstance(vBar, SmoothScrollBar)
        self.assertIsInstance(hBar, SmoothScrollBar)

        rawList = QListWidget()
        vBar2, _ = InstallSmoothScroll(rawList, vertical=True)
        self.assertIsInstance(vBar2, SmoothScrollBar)

        browser = QTextBrowser()
        vBar3, _ = InstallSmoothScroll(browser, vertical=True)
        self.assertIsInstance(vBar3, SmoothScrollBar)

        plain = QPlainTextEdit()
        vBar4, hBar4 = InstallSmoothScroll(plain, vertical=True)
        self.assertIsNone(vBar4)
        self.assertIsNone(hBar4)


if __name__ == "__main__":
    unittest.main()
