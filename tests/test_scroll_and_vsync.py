# -*- coding: utf-8 -*-
import time
import unittest
from unittest.mock import patch

from PySide6.QtCore import QEvent, QFile, QObject, QPoint, QPointF, QRect, QSize, QSizeF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QMouseEvent, QPainter, QPixmap, QWheelEvent
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QLabel,
    QListWidget,
    QMainWindow,
    QPlainTextEdit,
    QScrollBar,
    QStackedWidget,
    QStyleOptionViewItem,
    QTableWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from tests._helpers import SettingsGuardMixin, ensure_qapp, wait_ms
from component.button.switch_button import SwitchButton
from component.dialog.base_mask_dialog import BaseMaskDialog
from component.label.msg_label import MsgLabel
from component.list.comic_item_delegate import ComicCardData, ComicItemDelegate
from component.list.comic_list_widget import ComicListWidget
from component.scroll.smooth_scroll_bar import SmoothScrollBar
from component.scroll.touch_scroll import InstallSmoothScroll
from component.scroll.vsync_pacer import (
    DwmVsyncPacer,
    GetTargetRefreshRate,
    GetWidgetRefreshRate,
    ResolveTargetRefreshRate,
    VsyncEasingAnimation,
    VsyncTicker,
)
from component.scroll_area.smooth_scroll_area import SmoothScrollArea
from component.tab.base_table_widget import BaseTableWidget
from component.widget.animation_stack_widget import AnimationStackWidget
from config import config
from config.setting import Setting
from task.task_download import FileData
from tools.status import Status
from tools.str import Str
from view.download.download_all_item import DownloadAllItem
from view.read.read_enum import ReadMode
from view.read.read_new_graphics import ReadNewGraphics
from view.read.read_new_graphics_item import ReadNewGraphicsItem
from view.read.read_new_scroller import ReadNewScroller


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


class _FakeStripView(QObject):
    autoScrollChanged = Signal(bool)

    def __init__(self, total=4000.0, viewport_len=800.0, mode=ReadMode.UpDown):
        super().__init__()
        self._total = float(total)
        self._vp_len = float(viewport_len)
        self._mode = mode
        self._pos = 0.0
        self.snap_calls = 0

    def _viewport_len(self) -> float:
        return self._vp_len

    def _scroll_min_s(self) -> float:
        return self._pos

    def _set_scroll_min_s(self, s: float):
        hi = max(0.0, self._total - self._vp_len)
        self._pos = max(0.0, min(hi, float(s)))

    def _scroll_by_s(self, d: float):
        self._set_scroll_min_s(self._pos + d)

    def _pan_cross(self, dx: float, dy: float):
        pass

    def _snap_rest(self):
        self.snap_calls += 1


class VsyncAndHighRefreshTests(SettingsGuardMixin, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = ensure_qapp()

    def setUp(self):
        super().setUp()
        Setting.RefreshRateMode.SetValue(0)

    def test_refresh_rate_resolution_modes_and_caps(self):
        class _FakeScreen:
            def __init__(self, hz):
                self._hz = hz

            def refreshRate(self):
                return self._hz

        # Auto mode: <=144Hz native; >144Hz integer divisor <=144.5Hz
        for native_hz, expected in ((60.0, 60.0), (120.0, 120.0), (144.0, 144.0), (165.0, 82.5), (240.0, 120.0), (360.0, 120.0), (480.0, 120.0)):
            self.assertAlmostEqual(ResolveTargetRefreshRate(native_hz, "auto"), expected, places=4)
        self.assertEqual(ResolveTargetRefreshRate(480.0, "screen"), 480.0)
        self.assertEqual(ResolveTargetRefreshRate(60.0, "240"), 60.0)
        self.assertEqual(ResolveTargetRefreshRate(240.0, "144"), 144.0)

        with patch.object(QApplication, "primaryScreen", return_value=_FakeScreen(360.0)):
            self.assertEqual((GetWidgetRefreshRate(), GetTargetRefreshRate()), (360.0, 120.0))
            self.assertEqual(VsyncTicker(lambda dt: None)._UpdateTimerInterval(), 8)

        # Native mode: uncapped up to 480Hz, floored at 60Hz
        Setting.RefreshRateMode.SetValue(1)
        with patch.object(QApplication, "primaryScreen", return_value=_FakeScreen(480.0)):
            self.assertEqual((GetWidgetRefreshRate(), GetTargetRefreshRate()), (480.0, 480.0))
            self.assertEqual(VsyncTicker(lambda dt: None)._UpdateTimerInterval(), 2)
        with patch.object(QApplication, "primaryScreen", return_value=_FakeScreen(900.0)):
            self.assertEqual(GetWidgetRefreshRate(), 480.0)
        with patch.object(QApplication, "primaryScreen", return_value=_FakeScreen(30.0)):
            self.assertEqual(GetWidgetRefreshRate(), 60.0)

    def test_dwm_vsync_pacer_drives_animation_and_falls_back_on_error(self):
        class _FakeDwm:
            def __init__(self, fail_after=None):
                self.calls = 0
                self.fail_after = fail_after

            def DwmFlush(self):
                self.calls += 1
                time.sleep(0.008)
                return -1 if (self.fail_after is not None and self.calls > self.fail_after) else 0

        pacer = DwmVsyncPacer()
        pacer._dwm = _FakeDwm()
        pacer._available = True
        self.addCleanup(pacer.Shutdown)

        vals, done = [], []
        anim = VsyncEasingAnimation()
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setDuration(80)
        anim.valueChanged.connect(vals.append)
        anim.finished.connect(lambda: done.append(True))
        with patch.object(DwmVsyncPacer, "Instance", return_value=pacer):
            anim.start()
            wait_ms(180)
        self.assertEqual(done, [True])
        self.assertAlmostEqual(vals[-1], 1.0, places=4)
        self.assertGreater(pacer._dwm.calls, 1)

        # Fallback to QTimer if DwmFlush fails mid-animation
        pacer2 = DwmVsyncPacer()
        pacer2._dwm = _FakeDwm(fail_after=1)
        pacer2._available = True
        self.addCleanup(pacer2.Shutdown)
        done2 = []
        anim2 = VsyncEasingAnimation()
        anim2.setStartValue(0.0)
        anim2.setEndValue(1.0)
        anim2.setDuration(60)
        anim2.finished.connect(lambda: done2.append(True))
        with patch.object(DwmVsyncPacer, "Instance", return_value=pacer2):
            anim2.start()
            wait_ms(180)
        self.assertEqual(done2, [True])
        self.assertFalse(pacer2.IsAvailable())

    def test_high_refresh_ui_widgets_and_smooth_scroll_containers(self):
        # AnimationStackWidget snapshots once & handles re-entry
        stack = AnimationStackWidget()
        p0, p1, p2 = _DummyPage("0"), _DummyPage("1"), _DummyPage("2")
        for p in (p0, p1, p2):
            stack.addWidget(p)
        stack.resize(300, 200)
        stack.show()
        self.addCleanup(stack.close)

        stack.SwitchWidgetByIndex(1)
        self.assertEqual((p0.renderCalls, p1.renderCalls), (1, 1))
        stack.SwitchWidgetByIndex(2, from_page=1)
        wait_ms(280)
        self.assertEqual((stack.currentIndex(), p2.switched), (2, [{"from_page": 1}]))

        # SwitchButton, BaseMaskDialog, MsgLabel use VsyncEasingAnimation
        btn = SwitchButton(state=False)
        btn.show()
        self.addCleanup(btn.close)
        self.assertIsInstance(btn._ani, VsyncEasingAnimation)
        btn.SetState(True, animate=True)
        wait_ms(220)
        self.assertAlmostEqual(btn._knobPos, 1.0, places=3)

        host = QWidget()
        host.resize(500, 300)
        host.show()
        self.addCleanup(host.close)
        dlg = BaseMaskDialog(host)
        dlg.show()
        self.assertIsInstance(dlg._opacityAni, VsyncEasingAnimation)
        dlg.close()
        self.assertIsNone(dlg._opacityAni)

        toast = MsgLabel(host)
        toast._startPos, toast._endPos = QPoint(100, 64), QPoint(100, 40)
        toast._OnAnimProgress(1.0)
        self.assertAlmostEqual(toast.windowOpacity(), 0.0, places=2)
        self.assertEqual(toast.y(), 40)

        # InstallSmoothScroll supports Table/List/TextBrowser and skips QPlainTextEdit
        self.assertIsInstance(InstallSmoothScroll(QTableWidget(5, 2), vertical=True, horizontal=True)[0], SmoothScrollBar)
        self.assertIsInstance(InstallSmoothScroll(QListWidget(), vertical=True)[0], SmoothScrollBar)
        self.assertIsInstance(InstallSmoothScroll(QTextBrowser(), vertical=True)[0], SmoothScrollBar)
        self.assertEqual(InstallSmoothScroll(QPlainTextEdit(), vertical=True), (None, None))

        # SmoothScrollArea guards child QComboBox wheel and respects transparent background
        area = SmoothScrollArea()
        self.addCleanup(area.deleteLater)
        content = QWidget()
        content.setObjectName("scrollAreaWidgetContents_2")
        lay = QVBoxLayout(content)
        combo = QComboBox(content)
        nested = QListWidget(content)
        lay.addWidget(combo)
        lay.addWidget(nested)
        area.setWidget(content)
        area.resize(300, 200)
        area.show()
        QApplication.processEvents()
        self.assertTrue(getattr(combo, "_smoothWheelGuarded", False))
        self.assertFalse(getattr(nested.verticalScrollBar(), "_smoothWheelGuarded", False))
        self.assertTrue(content.autoFillBackground())
        content.setStyleSheet("QWidget#scrollAreaWidgetContents_2 { background-color: transparent; }")
        QApplication.processEvents()
        self.assertFalse(content.autoFillBackground())
        area.close()


class ReadScrollerAndGraphicsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = ensure_qapp()

    def _make_reader_view(self, item_count=4, w=600, h=420):
        view = ReadNewGraphics()
        view._download_around_current = lambda: None
        view._waifu2x_around_current = lambda: None
        view._decode_visible = lambda vis=None: None
        try:
            view.indexChanged.disconnect(view.after_index_change)
        except Exception:
            pass
        view.after_index_change = lambda idx: None

        def _cleanup():
            for t in (view._scroller, view._spin_timer, view._sw_anim, view._sw_kinetic, view._page_anim, view._decode_refresh, view._anim_refetch, view._page_auto_timer):
                try:
                    t.stop()
                except Exception:
                    pass
            view._scene.removeEventFilter(view)
            view._scene.clear()
            view._items = []
            view.close()
            view.deleteLater()
            QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            QApplication.processEvents()

        self.addCleanup(_cleanup)
        view._mode = ReadMode.UpDown
        view._first_show = False
        view.resize(w, h)
        view.show()
        view._update_cross()
        view._items = [ReadNewGraphicsItem(i) for i in range(item_count)]
        for it in view._items:
            it._def_aspect = 1.5
            view._scene.addItem(it)
        view._relayout_all()
        view._set_scroll_min_s(0.0)
        return view

    def test_strip_scroller_wheel_shift_end_tracking_auto_and_kinetic(self):
        # Wheel accumulation + viewport shift compensation
        view = _FakeStripView()
        scroller = ReadNewScroller(view)
        scroller.scroll_by(150.0)
        for _ in range(8):
            wait_ms(20)
            mid = view._scroll_min_s()
            if mid > 0.0:
                break
        self.assertTrue(0.0 < mid < 150.0)
        scroller.scroll_by(150.0)
        view._set_scroll_min_s(view._scroll_min_s() + 80.0)
        scroller.on_viewport_shifted(80.0)
        wait_ms(620)
        self.assertAlmostEqual(view._scroll_min_s(), 380.0, places=1)
        self.assertGreaterEqual(view.snap_calls, 1)

        # End tracking retargets when content grows
        v2 = _FakeStripView(total=1200.0, viewport_len=800.0)
        s2 = ReadNewScroller(v2)
        s2.scroll_by(500.0)
        self.assertTrue(s2.is_end_tracking())
        v2._total = 1500.0
        s2.retarget_end()
        wait_ms(650)
        self.assertAlmostEqual(v2._scroll_min_s(), 700.0, places=1)

        # Auto scroll advances and stops at end
        v3 = _FakeStripView(total=1000.0, viewport_len=800.0)
        s3 = ReadNewScroller(v3)
        states = []
        v3.autoScrollChanged.connect(states.append)
        s3.start_auto(1200.0)
        wait_ms(260)
        self.assertAlmostEqual(v3._scroll_min_s(), 200.0, places=1)
        self.assertEqual(states, [True, False])

        # Kinetic flick advances and stops cleanly
        v4 = _FakeStripView()
        s4 = ReadNewScroller(v4)
        s4._vel = 0.8
        s4._kinetic.start()
        wait_ms(100)
        self.assertGreater(v4._scroll_min_s(), 30.0)
        s4.stop()
        self.assertFalse(s4._kinetic.isActive())

    def test_reader_decode_size_session_guards_and_waifu_counter(self):
        # Decode target size handles clamped aspect & skips exact / >4x upscale
        v = ReadNewGraphics.__new__(ReadNewGraphics)
        v.devicePixelRatioF = lambda: 1.0
        fd = FileData(b"")
        fd.w, fd.h = 1200, 400
        self.assertEqual(v._get_decode_to_size(QSizeF(1200.0, 480.0), fd), (1200.0, 480.0))
        fd.w, fd.h = 1200, 1800
        self.assertEqual(v._get_decode_to_size(QSizeF(1200.0, 1800.0), fd), (0, 0))
        fd.w, fd.h = 100, 100
        self.assertEqual(v._get_decode_to_size(QSizeF(1000.0, 1000.0), fd), (0, 0))

        # Session generation guards stale callbacks and prevents active counter underflow
        item = ReadNewGraphicsItem(0)
        item._reply, item._waifu_reply = 101, 202
        v._items, v._session_gen, v._active_downloads, v._active_waifu2x = [item], 2, 1, 1
        v._download_around_current = lambda: None
        ReadNewGraphics._on_finished(v, FileData(b"old"), Str.Ok, 0, gen=1)
        ReadNewGraphics._on_waifu_finished(v, FileData(b"old"), Status.Ok, 0, 1.0, gen=1)
        self.assertEqual((v._active_downloads, v._active_waifu2x, item.file_data), (1, 1, None))

        # Enqueue failure does not leak _active_waifu2x
        v._first_show, v._active_waifu2x = False, 0
        v.update_tool_label = lambda idx: None
        item.file_data = FileData(b"img")
        item._waifu_reply = None
        with patch.object(ReadNewGraphics, "MAX_CONCURRENT_WAIFU2X", 2), \
             patch.object(ReadNewGraphics, "read_view", type("_V", (), {"category": [], "tags": []})()), \
             patch.object(ReadNewGraphics, "qtTool", type("_T", (), {"GetManualSrOverride": lambda self: None})()), \
             patch.object(ReadNewGraphics, "read_task", type("_R", (), {"AddCovertData": lambda self, *a, **kw: 0})()), \
             patch("view.read.read_new_graphics.ToolUtil.GetLookScaleModel", return_value={"model_name": "m", "scale": 2}):
            self.assertFalse(ReadNewGraphics._start_waifu2x(v, item))
        self.assertEqual(v._active_waifu2x, 0)

    def test_reader_spinner_and_samewight_boundary_flip(self):
        view = self._make_reader_view(item_count=3, w=600, h=420)
        # Spinner stops when nothing is downloading, stays active when visible item is downloading
        self.assertIsInstance(view._spin_timer, VsyncTicker)
        view._spin_timer.start()
        view._on_spin(0.1)
        self.assertFalse(view._spin_timer.isActive())

        view._items[0]._reply = object()
        view._items[0]._progress = None
        view._spin_timer.start()
        view._on_spin(0.1)
        self.assertTrue(view._spin_timer.isActive())
        view._spin_timer.stop()
        view._items[0]._reply = None

        # Samewight mode clamps to page bottom before flipping to next page
        view._mode = ReadMode.Samewight
        for it in view._items:
            it._size = QSize(600, 900)
            it._size_known = True
        view._relayout_all()
        max_s = view._page_scroll_max(0)
        with patch.object(view._sw_anim, "_GetRefreshRate", return_value=120.0):
            view._sw_scroll_by(max_s + 500.0)
            view._sw_anim._timer.stop()
            self.assertEqual(view._page, 0)
            self.assertAlmostEqual(view._sw_target, max_s, places=4)
            view._page_scroll = max_s
            view._sw_scroll_by(400.0)
            self.assertEqual((view._page, view._page_scroll), (1, 0.0))
            view._sw_scroll_by(-400.0)
            self.assertEqual(view._page, 0)

    def test_reader_side_buttons_flip_pages_scroll_and_block_main_back(self):
        from PySide6.QtCore import QPointF
        from PySide6.QtGui import QMouseEvent
        from view.main.main_view import MainView

        def _send_side(widget, button):
            pos = QPointF(10.0, 10.0)
            press = QMouseEvent(QEvent.Type.MouseButtonPress, pos, pos, button, button, Qt.NoModifier)
            release = QMouseEvent(QEvent.Type.MouseButtonRelease, pos, pos, button, Qt.NoButton, Qt.NoModifier)
            widget.mousePressEvent(press)
            widget.mouseReleaseEvent(release)
            return press, release

        view = self._make_reader_view(item_count=4, w=600, h=420)
        view._page_anim_enabled = False

        # Page mode (LeftRight & RightLeftDouble): Forward -> next page, Back -> prev page, event accepted
        for mode in (ReadMode.LeftRight, ReadMode.RightLeftDouble):
            view._mode = mode
            view._page = 0
            view._relayout_all()
            ev_fwd, ev_rel = _send_side(view, Qt.ForwardButton)
            self.assertTrue(ev_fwd.isAccepted() and ev_rel.isAccepted())
            self.assertEqual(view._page, 1)
            ev_back, _ = _send_side(view, Qt.BackButton)
            self.assertTrue(ev_back.isAccepted())
            self.assertEqual(view._page, 0)

        # UpDown scroll mode: short page jumps item height (+1), tall page caps at viewport height
        view._mode = ReadMode.UpDown
        for it in view._items:
            it._size = QSize(600, 300)
            it._size_known = True
        view._relayout_all()
        view._set_scroll_min_s(0.0)
        expected_h = min(view._viewport_len(), view._items[0]._h + 1)
        _send_side(view, Qt.ForwardButton)
        self.assertAlmostEqual(view._scroller._target_s, expected_h, delta=1.5)
        view._scroller.stop()
        view._set_scroll_min_s(expected_h)
        _send_side(view, Qt.BackButton)
        self.assertAlmostEqual(view._scroller._target_s, 0.0, delta=1.5)
        view._scroller.stop()

        # LeftRightScroll & RightLeftScroll: jumps item width (capped at viewport width) along reading axis
        for mode in (ReadMode.LeftRightScroll, ReadMode.RightLeftScroll):
            view._mode = mode
            for it in view._items:
                it._size = QSize(320, 420)
                it._size_known = True
            view._relayout_all()
            view._set_scroll_min_s(0.0)
            expected_w = min(view._viewport_len(), view._items[0]._w + 1)
            _send_side(view, Qt.ForwardButton)
            self.assertAlmostEqual(view._scroller._target_s, expected_w, delta=1.5)
            view._scroller.stop()
            view._set_scroll_min_s(expected_w)
            _send_side(view, Qt.BackButton)
            self.assertAlmostEqual(view._scroller._target_s, 0.0, delta=1.5)
            view._scroller.stop()

        # MainView does not navigate background stack when reader is active (totalStackWidget index == 1)
        fake_main = MainView.__new__(MainView)
        calls = []
        fake_main.totalStackWidget = type("_S", (), {"currentIndex": lambda self: 1})()
        fake_main.readView = type("_RV", (), {"scrollArea": type("_SA", (), {"handle_side_button": lambda self, fwd: calls.append(fwd)})()})()
        fake_main.SwitchWidgetNext = lambda: calls.append("main_next")
        fake_main.SwitchWidgetLast = lambda: calls.append("main_last")
        ev_b = QMouseEvent(QEvent.Type.MouseButtonPress, QPointF(5, 5), QPointF(5, 5), Qt.BackButton, Qt.BackButton, Qt.NoModifier)
        ev_f = QMouseEvent(QEvent.Type.MouseButtonPress, QPointF(5, 5), QPointF(5, 5), Qt.ForwardButton, Qt.ForwardButton, Qt.NoModifier)
        MainView.mousePressEvent(fake_main, ev_b)
        MainView.mousePressEvent(fake_main, ev_f)
        self.assertTrue(ev_b.isAccepted() and ev_f.isAccepted())
        self.assertEqual(calls, [False, True])


class ComicListScrollTests(SettingsGuardMixin, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = ensure_qapp()

    def _build_window(self, item_count=30):
        win = QMainWindow()
        sub = AnimationStackWidget()
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lst = ComicListWidget(page)
        lay.addWidget(lst)
        page.SwitchCurrent = lambda **kw: None
        sub.addWidget(page)
        sub.addWidget(_DummyPage())
        sub.subStackList = [0, 1]
        win.setCentralWidget(sub)
        win.resize(1200, 700)
        win.show()
        wait_ms(20)
        for i in range(item_count):
            lst.AddBookItem(f"id_{i}", f"Book {i}", "Cat", "")
        wait_ms(20)

        def _cleanup():
            lst.vScrollBar.Stop()
            win.close()
            win.deleteLater()
            QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            QApplication.processEvents()

        self.addCleanup(_cleanup)
        return win, sub, lst

    def _assert_aligned(self, lst: ComicListWidget):
        self.assertEqual(lst.viewport().findChildren(QWidget), [])
        self.assertIsInstance(lst.itemDelegate(), ComicItemDelegate)
        vp_rect = lst.viewport().rect()
        for row in range(lst.count()):
            item = lst.item(row)
            if item.isHidden():
                continue
            self.assertIsInstance(lst.itemWidget(item), ComicCardData)
            vr = lst.visualRect(lst.indexFromItem(item))
            if vp_rect.contains(vr.center()):
                self.assertEqual(lst.indexAt(vr.center()).row(), row)

    def test_delegate_alignment_switch_clear_and_external_sync(self):
        _, sub, lst = self._build_window()
        lst.vScrollBar.ScrollValue(500)
        wait_ms(30)
        sub.SwitchWidgetByIndex(1)
        wait_ms(240)
        sub.SwitchWidgetByIndex(0)
        wait_ms(240)
        self._assert_aligned(lst)

        # External value change & clear() stops running smooth scroll
        lst.vScrollBar.ScrollValue(300)
        lst.clear()
        self.assertFalse(lst.vScrollBar._SmoothScrollBar__ticker.isActive())

    def test_delegate_render_lazy_load_and_paging_guard(self):
        _, _, lst = self._build_window(item_count=40)
        img = QImage(300, 420, QImage.Format.Format_RGB32)
        img.fill(QColor("#F45B93"))
        card0 = lst.itemWidget(lst.item(0))
        card0.SetQImage(img)
        self.assertFalse(card0._roundedPixmap.isNull())

        lst.OpenBatch()
        card0.SetSelect(True)
        canvas = QPixmap(lst.size())
        lst.render(canvas)
        self.assertFalse(canvas.isNull())
        self.assertEqual(len(DownloadAllItem.MakeAllItem(lst)), 40)

        # Bottom paging triggers once, reverse scroll is never swallowed
        loads = []
        lst.UpdatePage(1, 2)
        lst.LoadCallBack = lambda: loads.append(True)
        sb = lst.vScrollBar
        hi = sb.maximum()
        sb.ResetValue(hi)
        sb.ScrollValue(-120)
        self.assertEqual(len(loads), 0)
        self.assertTrue(sb._SmoothScrollBar__ticker.isActive())
        sb.ResetValue(hi)
        sb.ScrollValue(120)
        sb.ScrollValue(120)
        self.assertEqual(len(loads), 1)
        sb.ScrollValue(-120)
        self.assertTrue(sb._SmoothScrollBar__ticker.isActive())

        # DPR cache switch purges foreign DPR without invalidating screen cache on export
        delegate = lst.itemDelegate()
        vp_dpr = float(lst.viewport().devicePixelRatioF() or 1.0)
        foreign_dpr = 2.0 if abs(vp_dpr - 2.0) > 0.1 else 1.75
        delegate.ClearCardCache()
        vr0 = lst.visualRect(lst.model().index(0, 0))
        off_pm = QPixmap(round(vr0.width() * foreign_dpr), round(vr0.height() * foreign_dpr))
        off_pm.setDevicePixelRatio(foreign_dpr)
        p = QPainter(off_pm)
        opt = QStyleOptionViewItem()
        opt.rect = QRect(0, 0, vr0.width(), vr0.height())
        delegate.paint(p, opt, lst.model().index(0, 0))
        p.end()
        self.assertGreater(len(delegate._cardPixmapCache), 0)

        lst.viewport().repaint()
        QApplication.processEvents()
        self.assertTrue(all(abs(k[4] - round(vp_dpr, 3)) <= 1e-3 for k in delegate._cardPixmapCache))

    def test_category_list_uses_delegate_with_zero_child_widgets(self):
        from component.list.category_list_widget import CategoryListWidget

        cat = CategoryListWidget(None)
        cat.resize(900, 600)
        cat.show()
        self.addCleanup(cat.close)
        for i in range(6):
            cat.AddBookItem(str(i), f"Category {i}", "", "")
        wait_ms(30)

        self.assertEqual(cat.viewport().findChildren(QWidget), [])
        self.assertTrue(cat.viewport().testAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent))
        self.assertEqual(cat.itemWidget(cat.item(0)).nameLable.text(), "Category 0")
        canvas = QPixmap(cat.size())
        cat.render(canvas)
        self.assertFalse(canvas.isNull())


if __name__ == "__main__":
    unittest.main()
