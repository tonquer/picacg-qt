import math

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QScrollBar

from component.scroll.vsync_pacer import (
    DwmVsyncPacer as _DwmVsyncPacer,
    GetWidgetRefreshRate,
    VsyncTicker,
)


class SmoothScrollBar(QScrollBar):
    MoveEvent = Signal()
    # Exponential smoothing with a minimum-speed finish floor so scrolling glides
    # smoothly across consecutive wheel ticks and stops crisply without late 1px twitches.
    SMOOTHING_RATE = 10.5
    MIN_FINISH_SPEED = 95.0
    SNAP_EPSILON = 0.5

    def __init__(self, parent=None):
        QScrollBar.__init__(self, parent)
        self.__ticker = VsyncTicker(
            self._Advance,
            widget=self,
            parent=self,
            dtMax=0.05,
        )
        self.__smoothingRate = self.SMOOTHING_RATE
        self.__currentPos = float(self.value())
        self.__endValue = float(self.value())
        self.__value = self.value()

    def _GetRefreshRate(self) -> float:
        return GetWidgetRefreshRate(self)

    def _UpdateTimerInterval(self) -> int:
        return self.__ticker._UpdateTimerInterval()

    def _StopDriver(self):
        self.__ticker.stop()

    def _Advance(self, dt: float):
        clampedTarget = max(self.minimum(), min(self.maximum(), int(round(self.__endValue))))
        if not self.isVisible():
            self._StopDriver()
            QScrollBar.setValue(self, clampedTarget)
            self.__value = self.value()
            self.__currentPos = float(self.__value)
            self.MoveEvent.emit()
            return

        diff = clampedTarget - self.__currentPos
        if abs(diff) <= self.SNAP_EPSILON:
            self.__currentPos = float(clampedTarget)
        else:
            step = diff * (1.0 - math.exp(-self.__smoothingRate * dt))
            minStep = self.MIN_FINISH_SPEED * dt
            if abs(step) < minStep:
                step = math.copysign(min(abs(diff), minStep), diff)
            self.__currentPos += step
            if abs(clampedTarget - self.__currentPos) <= self.SNAP_EPSILON:
                self.__currentPos = float(clampedTarget)

        nextVal = max(self.minimum(), min(self.maximum(), int(math.floor(self.__currentPos + 0.5))))
        if nextVal != self.value():
            QScrollBar.setValue(self, nextVal)

        if abs(clampedTarget - self.__currentPos) <= self.SNAP_EPSILON:
            if self.value() != clampedTarget:
                QScrollBar.setValue(self, clampedTarget)
            self._StopDriver()
            self.__value = self.value()
            self.__currentPos = float(self.__value)
            self.MoveEvent.emit()

    def setValue(self, value):
        target = max(self.minimum(), min(self.maximum(), int(round(value))))
        isAnimating = self.__ticker.isActive()
        if target == self.value() and (not isAnimating or abs(self.__currentPos - target) <= self.SNAP_EPSILON):
            self._StopDriver()
            self.__value = target
            self.__currentPos = float(target)
            return
        if not self.isVisible():
            self._StopDriver()
            QScrollBar.setValue(self, target)
            self.__value = self.value()
            self.__currentPos = float(self.__value)
            self.MoveEvent.emit()
            return
        self.MoveEvent.emit()
        self.__endValue = float(target)
        self.__value = target
        if not isAnimating:
            self.__currentPos = float(self.value())
            self.__ticker.start()

    def ScrollValue(self, value):
        if not self.__ticker.isActive():
            self.__value = self.value()
        self.__value += value
        self.__value = max(self.minimum(), self.__value)
        self.__value = min(self.maximum(), self.__value)
        self.setValue(self.__value)

    def ScrollTo(self, value):
        self.__value = value
        self.__value = max(self.minimum(), self.__value)
        self.__value = min(self.maximum(), self.__value)
        self.setValue(self.__value)

    def Stop(self):
        self._StopDriver()
        self.__value = self.value()
        self.__currentPos = float(self.__value)

    def ResetValue(self, value):
        self._StopDriver()
        target = max(self.minimum(), min(self.maximum(), int(round(value))))
        QScrollBar.setValue(self, target)
        self.__value = self.value()
        self.__currentPos = float(self.__value)

    def hideEvent(self, event):
        self.Stop()
        QScrollBar.hideEvent(self, event)

    def mousePressEvent(self, event):
        self._StopDriver()
        QScrollBar.mousePressEvent(self, event)
        self.__value = self.value()
        self.__currentPos = float(self.__value)

    def mouseReleaseEvent(self, event):
        self._StopDriver()
        QScrollBar.mouseReleaseEvent(self, event)
        self.__value = self.value()
        self.__currentPos = float(self.__value)

    def mouseMoveEvent(self, event):
        self._StopDriver()
        QScrollBar.mouseMoveEvent(self, event)
        self.__value = self.value()
        self.__currentPos = float(self.__value)
