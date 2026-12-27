import ctypes
import sys
import threading
import time
import weakref

from PySide6.QtCore import QElapsedTimer, QObject, QTimer, Qt, Signal
from PySide6.QtWidgets import QApplication


def GetWidgetRefreshRate(widget=None) -> float:
    """Return the monitor refresh rate (clamped to [60, 480] Hz) for widget or primary screen."""
    rate = 0.0
    try:
        win = widget.window() if widget is not None and hasattr(widget, "window") else None
        if win is not None:
            handle = win.windowHandle()
            if handle is not None and handle.screen() is not None:
                rate = float(handle.screen().refreshRate())
    except Exception:
        rate = 0.0
    if rate <= 0.0:
        try:
            screen = QApplication.primaryScreen()
            if screen is not None:
                rate = float(screen.refreshRate())
        except Exception:
            rate = 0.0
    if rate < 60.0:
        return 60.0
    if rate > 480.0:
        return 480.0
    return rate


class DwmVsyncPacer(QObject):
    """Windows DWM VSync pacer backed by a single idle-parked daemon thread calling DwmFlush().

    Eliminates integer-millisecond QTimer vs monitor refresh-rate beat drift (e.g. 8ms/125Hz
    against a 120Hz monitor) without requiring OpenGL or GPU driver support. Automatically
    falls back to QTimer on non-Windows platforms, offscreen tests, or if DwmFlush fails.
    """

    vsyncTick = Signal()
    dwmFailed = Signal()

    _instance = None

    @classmethod
    def Instance(cls):
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    def __init__(self):
        super().__init__()
        self._lock = threading.Lock()
        self._subscribers = {}  # id(sub) -> weakref.ref(sub)
        self._activeEvent = threading.Event()
        self._stop = False
        self._pending = False
        self._thread = None
        self._dwm = None
        self._available = False

        if sys.platform == "win32":
            app = QApplication.instance()
            plat = app.platformName().lower() if app is not None else ""
            if plat != "offscreen":
                try:
                    dwm = ctypes.windll.dwmapi
                    _ = dwm.DwmFlush
                    self._dwm = dwm
                    self._available = True
                    if app is not None:
                        app.aboutToQuit.connect(self.Shutdown)
                except Exception:
                    self._available = False

        self.vsyncTick.connect(self._DispatchTick, Qt.ConnectionType.QueuedConnection)
        self.dwmFailed.connect(self._OnDwmFailed, Qt.ConnectionType.QueuedConnection)

    def IsAvailable(self) -> bool:
        return self._available and not self._stop

    def Subscribe(self, subscriber) -> bool:
        if not self.IsAvailable():
            return False
        subKey = id(subscriber)
        try:
            ref = weakref.ref(subscriber, lambda _r, k=subKey: self._OnSubscriberGone(k))
        except TypeError:
            ref = lambda s=subscriber: s
        with self._lock:
            self._subscribers[subKey] = ref
            if self._thread is None:
                self._thread = threading.Thread(
                    target=self._Loop,
                    name="SmoothScroll-VSync",
                    daemon=True,
                )
                self._thread.start()
            self._activeEvent.set()
        return True

    def _OnSubscriberGone(self, subKey: int) -> None:
        with self._lock:
            self._subscribers.pop(subKey, None)
            if not self._subscribers:
                self._activeEvent.clear()

    def Unsubscribe(self, subscriber) -> None:
        subKey = id(subscriber)
        with self._lock:
            self._subscribers.pop(subKey, None)
            if not self._subscribers:
                self._activeEvent.clear()

    def Shutdown(self) -> None:
        self._stop = True
        self._available = False
        with self._lock:
            self._subscribers.clear()
        self._activeEvent.set()

    def _Loop(self) -> None:
        while not self._stop:
            self._activeEvent.wait()
            if self._stop:
                break
            try:
                hr = self._dwm.DwmFlush()
            except Exception:
                hr = -1
            if self._stop:
                break
            if hr != 0:
                self._available = False
                self._activeEvent.clear()
                self.dwmFailed.emit()
                break
            with self._lock:
                if not self._subscribers or self._pending:
                    continue
                self._pending = True
            try:
                self.vsyncTick.emit()
            except Exception:
                self._available = False
                self._activeEvent.clear()
                self.dwmFailed.emit()
                break

    def _DispatchTick(self) -> None:
        nowNs = time.perf_counter_ns()
        with self._lock:
            self._pending = False
            items = list(self._subscribers.items())
        dead = []
        for subKey, ref in items:
            sub = ref()
            if sub is None:
                dead.append(subKey)
                continue
            try:
                sub._OnVsyncTick(nowNs)
            except RuntimeError:
                dead.append(subKey)
        if dead:
            with self._lock:
                for subKey in dead:
                    self._subscribers.pop(subKey, None)
                if not self._subscribers:
                    self._activeEvent.clear()

    def _OnDwmFailed(self) -> None:
        with self._lock:
            self._pending = False
            items = list(self._subscribers.items())
            self._subscribers.clear()
        for _, ref in items:
            sub = ref()
            if sub is None:
                continue
            try:
                sub._FallbackToTimer()
            except RuntimeError:
                pass


class VsyncTicker(QObject):
    """Per-frame callback driver locked to Windows DWM VSync with automatic QTimer fallback."""

    def __init__(self, callback, widget=None, parent=None, dtMax: float = 0.05):
        super().__init__(parent)
        try:
            self._callbackRef = weakref.WeakMethod(callback)
            self._callbackStrong = None
        except TypeError:
            self._callbackRef = None
            self._callbackStrong = callback
        self._widgetRef = weakref.ref(widget) if widget is not None else None
        self._dtMax = float(dtMax)
        self._active = False
        self._usingVsync = False
        self._lastNs = 0

        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self._OnTimerTick)
        self._clock = QElapsedTimer()

    def _InvokeCallback(self, dt: float) -> None:
        cb = self._callbackRef() if self._callbackRef is not None else self._callbackStrong
        if cb is None:
            self.stop()
            return
        cb(dt)

    def isActive(self) -> bool:
        return self._active

    def _GetWidget(self):
        return self._widgetRef() if self._widgetRef is not None else None

    def _GetRefreshRate(self) -> float:
        w = self._GetWidget()
        if w is not None and hasattr(w, "_GetRefreshRate"):
            try:
                return float(w._GetRefreshRate())
            except RuntimeError:
                pass
        return GetWidgetRefreshRate(w)

    def _UpdateTimerInterval(self) -> int:
        hz = self._GetRefreshRate()
        intervalMs = max(2, int(round(1000.0 / hz)))
        if self._timer.interval() != intervalMs:
            self._timer.setInterval(intervalMs)
        return intervalMs

    def start(self) -> None:
        if self._active:
            return
        self._active = True
        pacer = DwmVsyncPacer.Instance()
        if pacer.Subscribe(self):
            self._usingVsync = True
            self._lastNs = time.perf_counter_ns()
        else:
            self._usingVsync = False
            self._clock.start()
            self._lastNs = 0
            self._UpdateTimerInterval()
            self._timer.start()

    def stop(self) -> None:
        self._active = False
        if self._usingVsync:
            DwmVsyncPacer.Instance().Unsubscribe(self)
            self._usingVsync = False
        if self._timer.isActive():
            self._timer.stop()

    def _FallbackToTimer(self) -> None:
        self._usingVsync = False
        if self._active:
            self._clock.start()
            self._lastNs = 0
            self._UpdateTimerInterval()
            if not self._timer.isActive():
                self._timer.start()

    def _OnVsyncTick(self, nowNs: int) -> None:
        if not self._active or not self._usingVsync:
            return
        if self._lastNs == 0:
            dt = 1.0 / self._GetRefreshRate()
        else:
            dt = min(self._dtMax, max(0.001, (nowNs - self._lastNs) / 1_000_000_000.0))
        self._lastNs = nowNs
        self._InvokeCallback(dt)

    def _OnTimerTick(self) -> None:
        if not self._active or self._usingVsync:
            self._timer.stop()
            return
        nowNs = self._clock.nsecsElapsed() if self._clock.isValid() else self._lastNs + self._timer.interval() * 1_000_000
        dt = min(self._dtMax, max(0.001, (nowNs - self._lastNs) / 1_000_000_000.0))
        self._lastNs = nowNs
        self._InvokeCallback(dt)


def _EaseOutCubic(t: float) -> float:
    return 1.0 - (1.0 - t) ** 3


class VsyncEasingAnimation(QObject):
    """VSync-paced float easing animation (replaces 60Hz QVariantAnimation/QPropertyAnimation for 120Hz+ smoothness)."""

    valueChanged = Signal(float)
    progressChanged = Signal(float)
    finished = Signal()

    def __init__(self, widget=None, parent=None, easing=None):
        super().__init__(parent)
        self._startVal = 0.0
        self._endVal = 1.0
        self._durationMs = 220.0
        self._elapsedMs = 0.0
        self._easing = easing if callable(easing) else _EaseOutCubic
        self._ticker = VsyncTicker(self._OnStep, widget=widget, parent=self)

    def setStartValue(self, val: float) -> None:
        self._startVal = float(val)

    def setEndValue(self, val: float) -> None:
        self._endVal = float(val)

    def setDuration(self, ms: int) -> None:
        self._durationMs = max(1.0, float(ms))

    def setEasing(self, easing) -> None:
        self._easing = easing if callable(easing) else _EaseOutCubic

    def isRunning(self) -> bool:
        return self._ticker.isActive()

    def start(self) -> None:
        self._elapsedMs = 0.0
        self._ticker.start()

    def stop(self) -> None:
        self._ticker.stop()

    def _OnStep(self, dt: float) -> None:
        self._elapsedMs += dt * 1000.0
        t = min(1.0, self._elapsedMs / self._durationMs)
        eased = float(self._easing(t))
        val = self._startVal + (self._endVal - self._startVal) * eased
        if t >= 1.0:
            self._ticker.stop()
            self.progressChanged.emit(1.0)
            self.valueChanged.emit(self._endVal)
            self.finished.emit()
        else:
            self.progressChanged.emit(t)
            self.valueChanged.emit(val)
