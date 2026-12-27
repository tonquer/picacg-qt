import os
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from PySide6.QtCore import QElapsedTimer, QEventLoop, QObject, QPoint, QPointF, QRectF, QSizeF, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap
from PySide6.QtWidgets import QApplication

import images_rc  # noqa: F401
from component.scroll.vsync_pacer import DwmVsyncPacer, VsyncEasingAnimation
from task.task_download import FileData
from tools.status import Status
from tools.str import Str
from view.read.read_enum import ReadMode
from view.read.read_new_graphics import ReadNewGraphics
from view.read.read_new_graphics_item import ReadNewGraphicsItem
from view.read.read_new_scroller import ReadNewScroller


def _wait(ms: int):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


class _FakeStripView(QObject):
    autoScrollChanged = Signal(bool)

    def __init__(self, total=4000.0, viewport_len=800.0, mode=ReadMode.UpDown):
        super().__init__()
        self._total = float(total)
        self._vp_len = float(viewport_len)
        self._mode = mode
        self._pos = 0.0
        self.snap_calls = 0
        self.history = []

    def _viewport_len(self) -> float:
        return self._vp_len

    def _scroll_min_s(self) -> float:
        return self._pos

    def _set_scroll_min_s(self, s: float):
        hi = max(0.0, self._total - self._vp_len)
        self._pos = max(0.0, min(hi, float(s)))
        self.history.append(self._pos)

    def _scroll_by_s(self, d: float):
        self._set_scroll_min_s(self._pos + d)

    def _pan_cross(self, dx: float, dy: float):
        pass

    def _snap_rest(self):
        self.snap_calls += 1


class ReadScrollerVsyncTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_wheel_scroll_accumulates_smoothly_and_lands_exact(self):
        view = _FakeStripView()
        scroller = ReadNewScroller(view)

        scroller.scroll_by(150.0)
        _wait(40)
        mid = view._scroll_min_s()
        self.assertGreater(mid, 0.0)
        self.assertLess(mid, 150.0)

        # Second wheel tick accumulates onto target without resetting backwards
        scroller.scroll_by(150.0)
        _wait(50)
        self.assertGreaterEqual(view._scroll_min_s(), mid)

        _wait(650)
        self.assertAlmostEqual(view._scroll_min_s(), 300.0, places=2)
        self.assertFalse(scroller._wheel_ticker.isActive())
        self.assertGreaterEqual(view.snap_calls, 1)

    def test_viewport_shift_during_wheel_scroll_preserves_compensation(self):
        view = _FakeStripView()
        scroller = ReadNewScroller(view)

        scroller.scroll_by(200.0)
        _wait(40)
        # Simulate upstream image height correction shifting viewport +80px
        view._set_scroll_min_s(view._scroll_min_s() + 80.0)
        scroller.on_viewport_shifted(80.0)
        _wait(650)

        self.assertAlmostEqual(view._scroll_min_s(), 280.0, places=2)

    def test_end_tracking_retargets_when_content_grows(self):
        view = _FakeStripView(total=1200.0, viewport_len=800.0)
        scroller = ReadNewScroller(view)

        scroller.scroll_by(500.0)
        self.assertTrue(scroller.is_end_tracking())
        view._total = 1500.0
        scroller.retarget_end()
        _wait(750)

        self.assertAlmostEqual(view._scroll_min_s(), 700.0, places=2)

    def test_auto_scroll_advances_and_stops_at_end(self):
        view = _FakeStripView(total=1000.0, viewport_len=800.0)
        scroller = ReadNewScroller(view)
        states = []
        view.autoScrollChanged.connect(states.append)

        scroller.start_auto(1200.0)
        self.assertTrue(scroller.is_auto_scrolling())
        _wait(300)

        self.assertAlmostEqual(view._scroll_min_s(), 200.0, places=2)
        self.assertFalse(scroller.is_auto_scrolling())
        self.assertEqual(states, [True, False])

    def test_kinetic_flick_decelerates_and_stops(self):
        view = _FakeStripView()
        scroller = ReadNewScroller(view)
        scroller._vel = 0.8  # 800 px/s
        scroller._kinetic.start()
        _wait(120)
        self.assertGreater(view._scroll_min_s(), 40.0)
        scroller.stop()
        self.assertFalse(scroller._kinetic.isActive())

    def test_vsync_easing_animation_driven_by_dwm_pacer_and_fallback(self):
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

        pacer = DwmVsyncPacer()
        pacer._dwm = _FakeDwm()
        pacer._available = True
        self.addCleanup(pacer.Shutdown)

        vals = []
        done = []
        anim = VsyncEasingAnimation()
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setDuration(100)
        anim.valueChanged.connect(vals.append)
        anim.finished.connect(lambda: done.append(True))

        with patch.object(DwmVsyncPacer, "Instance", return_value=pacer):
            anim.start()
            _wait(250)

        self.assertEqual(done, [True])
        self.assertGreater(len(vals), 3)
        self.assertAlmostEqual(vals[-1], 1.0, places=4)
        self.assertGreater(pacer._dwm.calls, 2)

        # Fallback to QTimer if DwmFlush errors out mid-animation
        pacer2 = DwmVsyncPacer()
        pacer2._dwm = _FakeDwm(fail_after=1)
        pacer2._available = True
        self.addCleanup(pacer2.Shutdown)

        done2 = []
        anim2 = VsyncEasingAnimation()
        anim2.setStartValue(0.0)
        anim2.setEndValue(1.0)
        anim2.setDuration(80)
        anim2.finished.connect(lambda: done2.append(True))

        with patch.object(DwmVsyncPacer, "Instance", return_value=pacer2):
            anim2.start()
            _wait(250)

        self.assertEqual(done2, [True])
        self.assertFalse(pacer2.IsAvailable())

    def test_graphics_item_bounding_rect_covers_1to1_tolerance_and_seam_pad(self):
        item = ReadNewGraphicsItem(0)
        item.set_geometry(100.0, 200.0)
        item.set_seam_pad((0.0, 0.0, 0.0, 1.0))

        # 1 device pixel larger than logical _w/_h at dpr=1.5
        dpr = 1.5
        img = QImage(151, 301, QImage.Format_ARGB32_Premultiplied)
        img.setDevicePixelRatio(dpr)
        pm = QPixmap.fromImage(img)

        draw_rect = item._pixmap_draw_rect(pm)
        self.assertAlmostEqual(draw_rect.width(), 151 / dpr, places=5)
        self.assertAlmostEqual(draw_rect.height(), 301 / dpr, places=5)

        bounds = item.boundingRect()
        # Main pixmap + bottom seam pad must stay inside boundingRect()
        seam_bottom = draw_rect.y() + draw_rect.height() + 1.0
        self.assertLessEqual(bounds.left(), draw_rect.left())
        self.assertLessEqual(bounds.top(), draw_rect.top())
        self.assertGreaterEqual(bounds.right(), draw_rect.right())
        self.assertGreaterEqual(bounds.bottom(), seam_bottom)

    def test_graphics_item_fallback_movie_frame_restores_hidpi_1to1_dpr(self):
        class _FakeQMovie:
            def __init__(self, pm):
                self._pm = pm

            def currentPixmap(self):
                return QPixmap(self._pm)

        dpr = 1.5
        item = ReadNewGraphicsItem(0)
        item.set_geometry(100.0, 100.0)
        # Simulates QMovie.setScaledSize(150x150) producing a dpr=1.0 QPixmap
        frame = QPixmap(150, 150)
        frame.fill(QColor(255, 0, 0))
        item._movie = _FakeQMovie(frame)

        recorded = []
        orig_draw = item._draw_padded_pixmap

        def _capture(painter, pm, sr, rect):
            recorded.append((pm.devicePixelRatio(), rect))
            return orig_draw(painter, pm, sr, rect)

        canvas = QPixmap(200, 200)
        canvas.setDevicePixelRatio(dpr)
        canvas.fill(QColor(0, 0, 0))
        painter = QPainter(canvas)
        try:
            with patch.object(item, "_draw_padded_pixmap", side_effect=_capture):
                item.paint(painter, None, None)
        finally:
            painter.end()

        self.assertEqual(len(recorded), 1)
        self.assertAlmostEqual(recorded[0][0], dpr, places=5)
        self.assertAlmostEqual(recorded[0][1].width(), 100.0, places=5)
        self.assertAlmostEqual(recorded[0][1].height(), 100.0, places=5)

    def test_get_decode_to_size_handles_single_axis_clamped_aspect(self):
        view = ReadNewGraphics.__new__(ReadNewGraphics)
        view.devicePixelRatioF = lambda: 1.0

        # Width matches 1.0x exactly, height clamped from 400 -> 480 (1.2x): must resize
        fd_clamped = FileData(b"")
        fd_clamped.w = 1200
        fd_clamped.h = 400
        self.assertEqual(
            view._get_decode_to_size(QSizeF(1200.0, 480.0), fd_clamped),
            (1200.0, 480.0),
        )

        # Exact physical match: skip resize
        fd_exact = FileData(b"")
        fd_exact.w = 1200
        fd_exact.h = 1800
        self.assertEqual(
            view._get_decode_to_size(QSizeF(1200.0, 1800.0), fd_exact),
            (0, 0),
        )

        # Tiny source exceeding DECODE_UPSCALE_MAX_SCALE (4x): skip upscale
        fd_tiny = FileData(b"")
        fd_tiny.w = 100
        fd_tiny.h = 100
        self.assertEqual(
            view._get_decode_to_size(QSizeF(1000.0, 1000.0), fd_tiny),
            (0, 0),
        )

    def test_scroll_contents_by_repaints_viewport_on_fractional_dpi_steps(self):
        class _DummyViewport:
            def __init__(self):
                self.updates = 0

            def update(self):
                self.updates += 1

        view = ReadNewGraphics.__new__(ReadNewGraphics)
        vp = _DummyViewport()
        view._opengl = False
        view._correcting_len = True
        view.viewport = lambda: vp
        view.devicePixelRatioF = lambda: 1.5

        with patch("PySide6.QtWidgets.QGraphicsView.scrollContentsBy", return_value=None):
            # dy=-1 at dpr=1.5 -> -1.5 physical px (fractional) -> full viewport update
            ReadNewGraphics.scrollContentsBy(view, 0, -1)
            self.assertEqual(vp.updates, 1)

            # dy=-2 at dpr=1.5 -> -3.0 physical px (integer) -> no extra update
            ReadNewGraphics.scrollContentsBy(view, 0, -2)
            self.assertEqual(vp.updates, 1)

            # OpenGL mode already uses FullViewportUpdate -> no extra update
            view._opengl = True
            ReadNewGraphics.scrollContentsBy(view, 0, -1)
            self.assertEqual(vp.updates, 1)

    def test_download_and_waifu_callbacks_guard_session_gen_and_active_counters(self):
        view = ReadNewGraphics.__new__(ReadNewGraphics)
        item = ReadNewGraphicsItem(0)
        item._reply = 101
        item._waifu_reply = 202
        view._items = [item]
        view._session_gen = 2
        view._active_downloads = 1
        view._active_waifu2x = 1
        down_calls = []
        view._download_around_current = lambda: down_calls.append(True)

        # Stale session callbacks must be ignored completely
        fd = FileData(b"old")
        ReadNewGraphics._on_finished(view, fd, Str.Ok, 0, gen=1)
        ReadNewGraphics._on_waifu_finished(view, fd, Status.Ok, 0, 1.0, gen=1)
        self.assertEqual(view._active_downloads, 1)
        self.assertEqual(view._active_waifu2x, 1)
        self.assertEqual(item._reply, 101)
        self.assertEqual(item._waifu_reply, 202)
        self.assertIsNone(item.file_data)

        # Duplicate callback when reply is already None must not decrement other active tasks
        item._reply = None
        item._waifu_reply = None
        ReadNewGraphics._on_finished(view, fd, Str.Ok, 0, gen=2)
        ReadNewGraphics._on_waifu_finished(view, fd, Status.Ok, 0, 1.0, gen=2)
        self.assertEqual(view._active_downloads, 1)
        self.assertEqual(view._active_waifu2x, 1)

    def test_start_waifu2x_does_not_leak_counter_when_enqueue_fails(self):
        class _DummyTask:
            def AddCovertData(self, *args, **kwargs):
                return 0

        class _DummyView:
            category = []
            tags = []

        class _DummyTool:
            def GetManualSrOverride(self):
                return None

        view = ReadNewGraphics.__new__(ReadNewGraphics)
        view._first_show = False
        view._active_waifu2x = 0
        view._session_gen = 1
        view.update_tool_label = lambda idx: None
        item = ReadNewGraphicsItem(0)
        item.file_data = FileData(b"img")

        with patch.object(ReadNewGraphics, "MAX_CONCURRENT_WAIFU2X", 2), \
             patch.object(ReadNewGraphics, "read_view", _DummyView()), \
             patch.object(ReadNewGraphics, "qtTool", _DummyTool()), \
             patch.object(ReadNewGraphics, "read_task", _DummyTask()), \
             patch("view.read.read_new_graphics.ToolUtil.GetLookScaleModel", return_value={"model_name": "m", "scale": 2}):
            ok = ReadNewGraphics._start_waifu2x(view, item)

        self.assertFalse(ok)
        self.assertEqual(view._active_waifu2x, 0)
        self.assertIsNone(item._waifu_reply)

    def test_wheel_event_accumulates_hires_page_turns_and_throttles_trackpad_edge(self):
        class _FakeWheelEv:
            def __init__(self, ax=0, ay=0, px=0, py=0):
                self._ad = QPoint(ax, ay)
                self._pd = QPoint(px, py)
                self.accepted = False

            def pixelDelta(self):
                return self._pd

            def angleDelta(self):
                return self._ad

            def modifiers(self):
                return Qt.NoModifier

            def position(self):
                return QPointF(10, 10)

            def accept(self):
                self.accepted = True

        class _DummyTool:
            def CloseScrollAndTurn(self):
                pass

        # 1) Page mode: 4 small hi-res wheel steps of -30 each -> 1 page flip
        view = ReadNewGraphics.__new__(ReadNewGraphics)
        view._mode = ReadMode.LeftRight
        view._page_dragging = False
        view._page_wheel_accum = 0.0
        view._page_wheel_clock = QElapsedTimer()
        view._edge_px_accum = 0.0
        view._edge_px_clock = QElapsedTimer()
        view._edge_scroll_trigger = 3
        view._edge_start = 0
        view._edge_end = 0
        view._release_initial_hold = lambda: None
        view._at_content_start = lambda: False
        view._at_content_end = lambda: False
        flips = []
        view._flip_page = lambda n: flips.append(n)
        view._note_edge_scroll = lambda *a, **k: None

        with patch.object(ReadNewGraphics, "qtTool", _DummyTool()):
            for _ in range(3):
                ev = _FakeWheelEv(ay=-30)
                ReadNewGraphics.wheelEvent(view, ev)
                self.assertTrue(ev.accepted)
            self.assertEqual(flips, [])
            ev4 = _FakeWheelEv(ay=-30)
            ReadNewGraphics.wheelEvent(view, ev4)
            self.assertTrue(ev4.accepted)
            self.assertEqual(flips, [1])

        # 2) Continuous mode: 5 tiny 10px trackpad events at end must NOT trigger chapter switch
        view._mode = ReadMode.UpDown
        view._at_content_end = lambda: True
        view._scroller = type("_S", (), {"stop": lambda self: None})()
        view._scroll_by_s = lambda d: None
        edge_hits = []
        view._note_edge_scroll = lambda fwd, s, e: edge_hits.append((fwd, s, e))
        view._reset_edge_counts = lambda: None

        with patch.object(ReadNewGraphics, "qtTool", _DummyTool()):
            for _ in range(5):
                ev = _FakeWheelEv(py=-10)
                ReadNewGraphics.wheelEvent(view, ev)
                self.assertTrue(ev.accepted)
            self.assertEqual(edge_hits, [])
            # Crossing 120px accumulated overscroll counts as 1 edge tick
            ev_big = _FakeWheelEv(py=-80)
            ReadNewGraphics.wheelEvent(view, ev_big)
            self.assertEqual(len(edge_hits), 1)

    def test_flip_page_multi_step_slides_by_one_viewport_and_loads_immediately(self):
        view = ReadNewGraphics.__new__(ReadNewGraphics)
        view._mode = ReadMode.LeftRight
        view._items = [ReadNewGraphicsItem(i) for i in range(5)]
        view._page = 1
        view._page_anim_enabled = True
        view._page_pan = QPointF(5.0, 5.0)
        view._page_scroll = 20.0
        view._stop_page_anim = lambda commit=True: None
        view._max_page = lambda: 4
        view._page_axis_len = lambda: 800.0
        slides = []
        loads = []
        view._start_page_slide = lambda *args: slides.append(args)
        view._load_visible = lambda: loads.append(True)

        ReadNewGraphics._flip_page(view, 3)
        self.assertEqual(view._page, 4)
        # Slides from +L (800.0) adjacent to old_page=1 at -L (-800.0), not 3*L (2400.0)
        self.assertEqual(slides, [(800.0, 0.0, 0, 1, -800.0)])
        self.assertEqual(loads, [True])

    def test_stop_page_anim_without_commit_skips_show_page(self):
        class _DummyAnim:
            def __init__(self):
                self.stopped = False

            def isRunning(self):
                return True

            def stop(self):
                self.stopped = True

        view = ReadNewGraphics.__new__(ReadNewGraphics)
        view._page_anim = _DummyAnim()
        view._page_anim_mode = "slide"
        view._page_anim_nb = 2
        view._page_anim_shift = 1
        view._page = 1
        view._max_page = lambda: 5
        shows = []
        view._show_page = lambda *args: shows.append(args)

        ReadNewGraphics._stop_page_anim(view, commit=False)
        self.assertTrue(view._page_anim.stopped)
        self.assertEqual(shows, [])
        self.assertIsNone(view._page_anim_mode)
        self.assertEqual(view._page, 2)


if __name__ == "__main__":
    unittest.main()
