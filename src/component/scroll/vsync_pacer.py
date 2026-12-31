from collections import deque
import ctypes
import math
import sys
import threading
import time
import weakref

from PySide6.QtCore import QElapsedTimer, QObject, QTimer, Qt, Signal
from PySide6.QtWidgets import QApplication

try:
    from shiboken6 import isValid as _isQtObjectValid
except Exception:
    _isQtObjectValid = None


def _IsSubscriberAlive(sub) -> bool:
    if sub is None:
        return False
    if isinstance(sub, QObject) and _isQtObjectValid is not None:
        try:
            return bool(_isQtObjectValid(sub))
        except Exception:
            return False
    return True


AUTO_MAX_REFRESH_RATE = 144.0
REFRESH_RATE_MODES = ("auto", "screen", "60", "120", "144", "180", "240", "480")


def GetWidgetRefreshRate(widget=None) -> float:
    """Return the physical monitor refresh rate (clamped to [60, 480] Hz) for widget or primary screen."""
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


def GetConfiguredRefreshRateMode() -> str:
    """Return the configured refresh-rate mode key (default 'auto')."""
    try:
        from config.setting import Setting

        mode = Setting.RefreshRateMode.GetIndexV()
        if isinstance(mode, str) and mode:
            return mode.strip().lower()
    except Exception:
        pass
    return "auto"


def ResolveTargetRefreshRate(screenHz: float, mode=None) -> float:
    """Resolve effective target refresh rate from physical screenHz and mode.

    - 'screen': native physical refresh rate (clamped to [60, 480] Hz).
    - 'auto': native rate up to 144 Hz; above 144 Hz picks the smallest integer divisor
      that lands <= 144.5 Hz (e.g. 165->82.5, 180->90, 240->120, 280->140, 360->120, 480->120)
      so high-refresh displays run judder-free without excessive CPU load.
    - numeric cap ('60', '120', '144', '180', '240', '480'): min(screenHz, cap).
    """
    try:
        hz = float(screenHz)
    except Exception:
        hz = 60.0
    if hz < 60.0:
        hz = 60.0
    elif hz > 480.0:
        hz = 480.0

    resolvedMode = GetConfiguredRefreshRateMode() if mode is None else str(mode).strip().lower()
    if resolvedMode == "screen":
        return hz
    if resolvedMode == "auto":
        if hz <= AUTO_MAX_REFRESH_RATE + 0.5:
            return hz
        div = max(2, int(math.ceil(hz / (AUTO_MAX_REFRESH_RATE + 0.5))))
        return max(60.0, hz / div)
    try:
        cap = float(resolvedMode)
    except ValueError:
        if hz <= AUTO_MAX_REFRESH_RATE + 0.5:
            return hz
        div = max(2, int(math.ceil(hz / (AUTO_MAX_REFRESH_RATE + 0.5))))
        return max(60.0, hz / div)
    if cap < 60.0:
        cap = 60.0
    elif cap > 480.0:
        cap = 480.0
    return min(hz, cap)


def GetTargetRefreshRate(widget=None, mode=None) -> float:
    """Return the effective target refresh rate for widget under the active refresh-rate mode."""
    return ResolveTargetRefreshRate(GetWidgetRefreshRate(widget), mode=mode)


def ComputeWheelMinSpeed(hz: float, dpr: float = 1.0) -> float:
    """Return logical px/s wheel deceleration floor for the given refresh rate and DPR.

    At 60..144 Hz locks to an integer physical-pixel step per frame (120..144 phys px/s).
    Above 144 Hz uses an integer sub-divisor of hz landing in (72, 144.5] phys px/s
    (e.g. 180->90, 240->120, 360->120, 480->120 phys px/s) so wheel deceleration stays
    smooth instead of braking abruptly at 240..480 phys px/s.
    """
    try:
        rate = float(hz)
    except Exception:
        rate = 60.0
    if rate < 60.0:
        rate = 60.0
    try:
        scale = float(dpr or 1.0)
    except Exception:
        scale = 1.0
    if scale < 1.0:
        scale = 1.0
    if rate <= AUTO_MAX_REFRESH_RATE + 0.5:
        physStepPerFrame = max(1, int(round(120.0 / rate)))
        physSpeed = physStepPerFrame * rate
    else:
        div = max(2, int(math.ceil(rate / (AUTO_MAX_REFRESH_RATE + 0.5))))
        physSpeed = rate / div
    return physSpeed / scale


def GetAllScreensInfo(mode=None) -> list:
    """Return metadata and effective refresh rates for all connected displays."""
    screens = []
    primary = None
    try:
        primary = QApplication.primaryScreen()
    except Exception:
        primary = None
    try:
        rawScreens = list(QApplication.screens() or [])
    except Exception:
        rawScreens = []
    if not rawScreens and primary is not None:
        rawScreens = [primary]

    for idx, screen in enumerate(rawScreens):
        if screen is None:
            continue
        try:
            rawHz = float(screen.refreshRate())
        except Exception:
            rawHz = 60.0
        clampedHz = min(480.0, max(60.0, rawHz if rawHz > 0.0 else 60.0))
        try:
            name = str(screen.name() or "").strip()
        except Exception:
            name = ""
        try:
            model = str(screen.model() or "").strip()
        except Exception:
            model = ""
        try:
            manufacturer = str(screen.manufacturer() or "").strip()
        except Exception:
            manufacturer = ""
        try:
            size = screen.size()
            width, height = int(size.width()), int(size.height())
        except Exception:
            width, height = 0, 0
        try:
            dpr = float(screen.devicePixelRatio() or 1.0)
        except Exception:
            dpr = 1.0
        screens.append({
            "index": idx,
            "name": name or f"Display {idx + 1}",
            "model": model,
            "manufacturer": manufacturer,
            "raw_refresh_rate": rawHz,
            "refresh_rate": clampedHz,
            "effective_rate": ResolveTargetRefreshRate(clampedHz, mode=mode),
            "is_primary": bool(primary is not None and screen is primary),
            "width": width,
            "height": height,
            "dpr": dpr,
        })
    return screens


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
        self._errorLogState = {}  # subKey -> [sig, lastLogNs, suppressedCount]
        self._activeEvent = threading.Event()
        self._stop = False
        self._pending = False
        self._pendingTickNs = 0
        self._coalescedTicks = 0
        self._lastCoalescedTicks = 0
        self._totalCoalescedTicks = 0
        self._fallbackReason = ""
        self._thread = None
        self._dwm = None
        self._available = False

        if sys.platform != "win32":
            self._fallbackReason = "non-windows"
        else:
            app = QApplication.instance()
            plat = app.platformName().lower() if app is not None else ""
            if plat == "offscreen":
                self._fallbackReason = "offscreen"
            else:
                try:
                    dwm = ctypes.windll.dwmapi
                    _ = dwm.DwmFlush
                    self._dwm = dwm
                    self._available = True
                    if app is not None:
                        app.aboutToQuit.connect(self.Shutdown)
                except Exception:
                    self._available = False
                    self._fallbackReason = "dwm-unavailable"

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
            self._errorLogState.pop(subKey, None)
            if not self._subscribers:
                self._activeEvent.clear()

    def Unsubscribe(self, subscriber) -> None:
        subKey = id(subscriber)
        with self._lock:
            self._subscribers.pop(subKey, None)
            self._errorLogState.pop(subKey, None)
            if not self._subscribers:
                self._activeEvent.clear()

    def Shutdown(self) -> None:
        self._stop = True
        self._available = False
        with self._lock:
            self._subscribers.clear()
            self._errorLogState.clear()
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
                self._fallbackReason = f"dwm-flush-failed:{hr}"
                self._activeEvent.clear()
                self.dwmFailed.emit()
                break
            tickNs = time.perf_counter_ns()
            emit = False
            with self._lock:
                if not self._subscribers:
                    continue
                self._pendingTickNs = tickNs
                if self._pending:
                    self._coalescedTicks += 1
                    self._totalCoalescedTicks += 1
                else:
                    self._pending = True
                    emit = True
            if not emit:
                continue
            try:
                self.vsyncTick.emit()
            except Exception:
                self._available = False
                self._fallbackReason = "emit-failed"
                self._activeEvent.clear()
                self.dwmFailed.emit()
                break

    def _DispatchTick(self) -> None:
        with self._lock:
            self._pending = False
            nowNs = self._pendingTickNs or time.perf_counter_ns()
            self._pendingTickNs = 0
            self._lastCoalescedTicks = self._coalescedTicks
            self._coalescedTicks = 0
            items = list(self._subscribers.items())
        dead = []
        for subKey, ref in items:
            sub = ref()
            if not _IsSubscriberAlive(sub):
                dead.append(subKey)
                continue
            try:
                sub._OnVsyncTick(nowNs)
                self._errorLogState.pop(subKey, None)
            except Exception as err:
                if not _IsSubscriberAlive(sub):
                    dead.append(subKey)
                else:
                    sig = (type(err), str(err))
                    state = self._errorLogState.get(subKey)
                    shouldLog = (
                        state is None
                        or state[0] != sig
                        or (nowNs - state[1]) >= 1_000_000_000
                    )
                    if shouldLog:
                        suppressed = state[2] if (state is not None and state[0] == sig) else 0
                        self._errorLogState[subKey] = [sig, nowNs, 0]
                        try:
                            from tools.log import Log
                            if suppressed > 0:
                                Log.Error(f"{err} (suppressed {suppressed} repeated VSync callback errors)")
                            else:
                                Log.Error(err)
                        except Exception:
                            pass
                    else:
                        state[2] += 1
        if dead:
            with self._lock:
                for subKey in dead:
                    self._subscribers.pop(subKey, None)
                    self._errorLogState.pop(subKey, None)
                if not self._subscribers:
                    self._activeEvent.clear()

    def _OnDwmFailed(self) -> None:
        with self._lock:
            self._pending = False
            self._pendingTickNs = 0
            self._coalescedTicks = 0
            items = list(self._subscribers.items())
            self._subscribers.clear()
        for _, ref in items:
            sub = ref()
            if not _IsSubscriberAlive(sub):
                continue
            try:
                sub._FallbackToTimer()
            except Exception as err:
                if _IsSubscriberAlive(sub):
                    try:
                        from tools.log import Log
                        Log.Error(err)
                    except Exception:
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
        self._startNs = 0
        self._lastPeriod = 0.0
        self._snapResidual = 0.0
        self._carryResidual = 0.0
        self._snapUnlocked = False
        self._mismatchStreak = 0
        self._mismatchSign = 0
        self._unlockedSameSignStreak = 0
        self._biasStreak = 0
        self._biasSign = 0
        self._matchStreak = 0
        self._matchErrSum = 0.0
        self._errWindow = deque(maxlen=16)
        self._gateNextNs = 0
        self._lastRawTickNs = 0
        self._rawTickPeriod = 0.0
        self._slowDwmStreak = 0
        self._allowSlowDwmFallback = False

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

    def _GetScreenRefreshRate(self) -> float:
        return GetWidgetRefreshRate(self._GetWidget())

    def _GetRefreshRate(self) -> float:
        w = self._GetWidget()
        if w is not None and hasattr(w, "_GetRefreshRate"):
            try:
                return float(w._GetRefreshRate())
            except RuntimeError:
                pass
        return GetTargetRefreshRate(w)

    def _UpdateTimerInterval(self) -> int:
        hz = self._GetRefreshRate()
        intervalMs = max(2, int(round(1000.0 / hz)))
        if self._timer.interval() != intervalMs:
            self._timer.setInterval(intervalMs)
        return intervalMs

    def _ResetSnapState(self) -> None:
        self._lastPeriod = 0.0
        self._snapResidual = 0.0
        self._carryResidual = 0.0
        self._snapUnlocked = False
        self._mismatchStreak = 0
        self._mismatchSign = 0
        self._unlockedSameSignStreak = 0
        self._biasStreak = 0
        self._biasSign = 0
        self._matchStreak = 0
        self._matchErrSum = 0.0
        self._errWindow.clear()
        self._gateNextNs = 0
        self._lastRawTickNs = 0
        self._rawTickPeriod = 0.0
        self._slowDwmStreak = 0

    def _BleedResidual(self, maxBleed: float) -> float:
        if abs(self._snapResidual) <= maxBleed:
            bleed = self._snapResidual
            self._snapResidual = 0.0
        else:
            bleed = math.copysign(maxBleed, self._snapResidual)
            self._snapResidual -= bleed
        return bleed

    def _BleedSigned(
        self,
        residualAttr: str,
        rawErr: float,
        period: float,
        maxBleed: float,
        allowSustainedFloor: bool = False,
    ) -> float:
        """带方向约束的余差释放：反向误差优先抵扣，同向误差限制总偏移不超过 8% 周期，
        防止 240Hz 成对延迟叠加同向余差后放大单步抖动，同时保留持续频偏下的长期时间精度。"""
        residual = getattr(self, residualAttr)
        if abs(residual) <= 1e-12:
            setattr(self, residualAttr, 0.0)
            return 0.0
        if rawErr * residual < 0.0:
            allow = min(abs(residual), max(maxBleed, abs(rawErr)))
        else:
            headroom = max(0.0, 0.08 * period - abs(rawErr))
            if headroom > 0.0:
                allow = min(maxBleed, headroom)
            elif allowSustainedFloor and self._unlockedSameSignStreak >= 4:
                allow = min(maxBleed, 0.015 * period)
            else:
                allow = 0.0
        if allow <= 0.0:
            return 0.0
        if abs(residual) <= allow:
            bleed = residual
            setattr(self, residualAttr, 0.0)
        else:
            bleed = math.copysign(allow, residual)
            setattr(self, residualAttr, residual - bleed)
        return bleed

    def start(self) -> None:
        if self._active:
            return
        self._active = True
        self._ResetSnapState()
        pacer = DwmVsyncPacer.Instance()
        if pacer.Subscribe(self):
            self._usingVsync = True
            try:
                self._allowSlowDwmFallback = len(QApplication.screens() or []) > 1
            except Exception:
                self._allowSlowDwmFallback = False
            # 首帧置 0，让第一次 VBlank 使用标准单帧周期 1/Hz，避免滚轮触发与 VBlank 相位随机导致的极小首步；
            # 同时记录 _startNs，跳过早于本次 start() 积压在队列里的旧时间戳。
            self._lastNs = 0
            self._startNs = time.perf_counter_ns()
        else:
            self._usingVsync = False
            self._allowSlowDwmFallback = False
            self._clock.start()
            self._lastNs = 0
            self._startNs = 0
            self._UpdateTimerInterval()
            self._timer.start()

    def stop(self) -> None:
        self._active = False
        self._lastNs = 0
        self._startNs = 0
        self._allowSlowDwmFallback = False
        self._ResetSnapState()
        if self._usingVsync:
            DwmVsyncPacer.Instance().Unsubscribe(self)
            self._usingVsync = False
        if self._timer.isActive():
            self._timer.stop()

    def _FallbackToTimer(self) -> None:
        if self._usingVsync:
            DwmVsyncPacer.Instance().Unsubscribe(self)
        self._usingVsync = False
        self._allowSlowDwmFallback = False
        self._startNs = 0
        self._ResetSnapState()
        if self._active:
            self._clock.start()
            self._lastNs = 0
            self._UpdateTimerInterval()
            if not self._timer.isActive():
                self._timer.start()

    def _OnVsyncTick(self, nowNs: int) -> None:
        if not self._active or not self._usingVsync:
            return
        targetHz = self._GetRefreshRate()
        period = 1.0 / targetHz
        screenHz = self._GetScreenRefreshRate()

        prevRawNs = self._lastRawTickNs
        if prevRawNs > 0 and nowNs > prevRawNs:
            stepS = (nowNs - prevRawNs) / 1_000_000_000.0
            if 0.001 <= stepS <= self._dtMax:
                if self._rawTickPeriod <= 0.0:
                    self._rawTickPeriod = stepS
                else:
                    self._rawTickPeriod = 0.7 * self._rawTickPeriod + 0.3 * stepS
        self._lastRawTickNs = nowNs

        if self._lastNs == 0:
            if self._startNs > 0 and nowNs < self._startNs:
                return
            dt = min(self._dtMax, period)
            self._lastNs = nowNs
            self._ResetSnapState()
            self._lastRawTickNs = nowNs
            self._lastPeriod = period
            self._gateNextNs = nowNs + int(round(period * 1_000_000_000.0))
            self._InvokeCallback(dt)
            return

        rawDelta = (nowNs - self._lastNs) / 1_000_000_000.0
        if rawDelta <= 0.0:
            return

        # VSync 整数分频与最小帧间隔门控：
        # 1) 目标上限低于当前屏幕刷新率（如 240/480Hz 屏在自动模式下分频到 120Hz，或手动 60/120/144/180Hz）
        # 2) 多屏混刷下 DWM 以高刷主屏唤醒，而窗口位于低刷副屏（实测 DWM 节拍显著快于目标周期）
        explicitCap = screenHz > targetHz + 0.5
        fasterDwm = (
            (self._rawTickPeriod > 0.0 and self._rawTickPeriod < 0.70 * period)
            or (self._rawTickPeriod <= 0.0 and rawDelta < 0.70 * period)
        )
        if explicitCap or fasterDwm:
            periodNs = int(round(period * 1_000_000_000.0))
            nominalSourcePeriod = 1.0 / max(screenHz, targetHz)
            if explicitCap and (self._rawTickPeriod <= 0.0 or self._rawTickPeriod >= 0.85 * nominalSourcePeriod):
                sourcePeriod = nominalSourcePeriod
            else:
                sourcePeriod = self._rawTickPeriod if self._rawTickPeriod > 0.0 else rawDelta
            ratio = period / sourcePeriod if sourcePeriod > 1e-6 else 1.0
            nearestDiv = int(round(ratio))
            isIntegerDiv = nearestDiv >= 2 and abs(ratio - nearestDiv) <= 0.03 * nearestDiv
            if isIntegerDiv:
                tolNs = int(round(min(0.45 * sourcePeriod, 0.22 * period) * 1_000_000_000.0))
            else:
                tolNs = int(round(min(0.10 * sourcePeriod, 0.05 * period) * 1_000_000_000.0))

            if self._gateNextNs <= 0 or (
                self._lastPeriod > 0.0 and abs(period - self._lastPeriod) > 0.01 * self._lastPeriod
            ):
                self._gateNextNs = self._lastNs + periodNs

            if nowNs + tolNs < self._gateNextNs:
                return

            reanchorNs = max(periodNs, int(round(1.5 * sourcePeriod * 1_000_000_000.0)))
            if abs(nowNs - self._gateNextNs) > reanchorNs:
                self._gateNextNs = nowNs + periodNs
            else:
                self._gateNextNs += periodNs
        else:
            self._gateNextNs = 0

        rawDt = max(0.001, rawDelta)
        self._lastNs = nowNs

        # 多屏混刷兜底：主屏 60Hz 锁住 DwmFlush 但窗口在高刷副屏（如 144/240Hz）时，
        # 连续 6 帧无合并积压且 DWM 节拍显著慢于目标帧周期，则切到高精度定时器以跑出副屏高刷。
        if self._allowSlowDwmFallback and targetHz > 65.0:
            coalesced = getattr(DwmVsyncPacer.Instance(), "_lastCoalescedTicks", 0)
            if coalesced == 0 and rawDt >= 1.35 * period:
                self._slowDwmStreak += 1
                if self._slowDwmStreak >= 6:
                    self._InvokeCallback(min(self._dtMax, rawDt))
                    if self._active and self._usingVsync:
                        self._FallbackToTimer()
                    return
            else:
                self._slowDwmStreak = 0

        if rawDt >= self._dtMax:
            self._ResetSnapState()
            self._lastRawTickNs = nowNs
            self._lastPeriod = period
            self._gateNextNs = nowNs + int(round(period * 1_000_000_000.0))
            self._InvokeCallback(self._dtMax)
            return

        if self._lastPeriod > 0.0 and abs(period - self._lastPeriod) > 0.01 * self._lastPeriod:
            # 跨屏/刷新率切换：清空旧周期误差统计，将旧周期遗留余差转入限速消化通道，
            # 防止旧余差参与新周期的帧数判定而把高刷首步放大到近两倍。
            self._carryResidual = max(
                -self._dtMax,
                min(self._dtMax, self._carryResidual + self._snapResidual),
            )
            self._snapResidual = 0.0
            self._snapUnlocked = False
            self._mismatchStreak = 0
            self._mismatchSign = 0
            self._unlockedSameSignStreak = 0
            self._biasStreak = 0
            self._biasSign = 0
            self._matchStreak = 0
            self._matchErrSum = 0.0
            self._errWindow.clear()
            self._lastPeriod = period
        elif self._lastPeriod <= 0.0:
            self._lastPeriod = period

        nearestFrames = max(1, int(round(rawDt / period)))
        rawErr = rawDt - nearestFrames * period
        self._errWindow.append(rawErr / nearestFrames)

        if self._snapUnlocked:
            if abs(rawErr) > 0.08 * period:
                uSign = 1 if rawErr > 0 else -1
                if uSign == self._mismatchSign:
                    self._unlockedSameSignStreak += 1
                else:
                    self._mismatchSign = uSign
                    self._unlockedSameSignStreak = 1
            else:
                self._unlockedSameSignStreak = 0
            # 逐步平滑释放解锁前累积的余差，避免单步出现大幅跳变，同时保持长期累计时间精确
            bleed = self._BleedSigned("_snapResidual", rawErr, period, 0.05 * period, allowSustainedFloor=True)
            dt = min(self._dtMax, max(0.001, rawDt + bleed))
            if abs(self._carryResidual) > 1e-12:
                carryBleed = self._BleedSigned(
                    "_carryResidual",
                    dt - nearestFrames * period,
                    period,
                    0.05 * period,
                    allowSustainedFloor=True,
                )
                dt = min(self._dtMax, max(0.001, dt + carryBleed))
            if abs(rawErr) <= 0.08 * period:
                self._matchStreak += 1
                if self._matchStreak >= 16 and len(self._errWindow) >= 16:
                    meanErr = sum(self._errWindow) / len(self._errWindow)
                    if abs(meanErr) <= 0.003 * period:
                        self._snapUnlocked = False
                        self._mismatchStreak = 0
                        self._mismatchSign = 0
                        self._unlockedSameSignStreak = 0
                        self._biasStreak = 0
                        self._biasSign = 0
                        self._matchStreak = 0
                        self._matchErrSum = 0.0
                        self._errWindow.clear()
                    else:
                        # 存在持续小幅频率失配（含叠加唤醒抖动），保持解锁避免周期性重锁抖动
                        self._matchStreak = 0
            else:
                self._matchStreak = 0
            self._InvokeCallback(dt)
            return

        # 吸收 DwmFlush 线程唤醒 ±0.5ms 系统调度抖动并保留余差：
        # 零均值抖动下锁定精确刷新周期倍，防止收尾阶段 1px 步长撕成 0/2px 颤抖；
        # 若出现持续单向失配（含大幅跨屏、小幅失配叠加交替抖动、极小频偏如 119.88Hz），
        # 通过短窗口均值识别并全分支限制单步余差释放上限，杜绝周期性大步长跳变。
        effectiveDt = rawDt + self._snapResidual
        frames = int(round(effectiveDt / period))
        effErr = effectiveDt - frames * period

        if abs(rawErr) > 0.08 * period:
            sign = 1 if rawErr > 0 else -1
            if sign == self._mismatchSign:
                self._mismatchStreak += 1
            else:
                self._mismatchSign = sign
                self._mismatchStreak = 1
        else:
            self._mismatchStreak = 0
            self._mismatchSign = 0

        if abs(rawErr) > 0.004 * period:
            bSign = 1 if rawErr > 0 else -1
            if bSign == self._biasSign:
                self._biasStreak += 1
            else:
                self._biasSign = bSign
                self._biasStreak = 1
        else:
            self._biasStreak = 0
            self._biasSign = 0

        windowBias = False
        if len(self._errWindow) >= 16:
            winMean = sum(self._errWindow) / len(self._errWindow)
            if (
                abs(winMean) > 0.004 * period
                and abs(self._snapResidual) >= 0.08 * period
                and (winMean * self._snapResidual > 0.0)
            ):
                windowBias = True

        if self._mismatchStreak >= 2 or self._biasStreak >= 6 or windowBias:
            self._snapUnlocked = True
            self._unlockedSameSignStreak = self._mismatchStreak
            self._matchStreak = 0
            self._matchErrSum = 0.0
            bleed = self._BleedSigned("_snapResidual", rawErr, period, 0.05 * period, allowSustainedFloor=True)
            dt = min(self._dtMax, max(0.001, rawDt + bleed))
        elif frames >= 1 and abs(effErr) <= 0.18 * period:
            snapped = frames * period
            if snapped > self._dtMax:
                dt = self._dtMax
                self._snapResidual = 0.0
            else:
                dt = snapped
                self._snapResidual = effErr
        elif frames >= 1 and abs(rawErr) <= 0.08 * period:
            # 极小频偏（如 120 vs 119.88Hz）或窗口尚未满时的缓慢余差漂移：
            # 分次释放 <=4% 周期的余差，保持长期时间准确且不出现 >10% 异常步长
            bleed = math.copysign(min(abs(effErr), 0.04 * period), effErr)
            dt = min(self._dtMax, max(0.001, frames * period + bleed))
            self._snapResidual = effErr - bleed
        else:
            bleed = self._BleedSigned("_snapResidual", rawErr, period, 0.05 * period, allowSustainedFloor=False)
            dt = min(self._dtMax, max(0.001, rawDt + bleed))

        if abs(self._carryResidual) > 1e-12:
            carryBleed = self._BleedSigned(
                "_carryResidual",
                dt - nearestFrames * period,
                period,
                0.05 * period,
                allowSustainedFloor=True,
            )
            dt = min(self._dtMax, max(0.001, dt + carryBleed))

        self._InvokeCallback(dt)

    def _OnTimerTick(self) -> None:
        if not self._active or self._usingVsync:
            self._timer.stop()
            return
        self._UpdateTimerInterval()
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
