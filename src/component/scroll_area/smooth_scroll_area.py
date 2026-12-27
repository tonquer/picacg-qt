from PySide6.QtCore import Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QScrollArea

from component.scroll.smooth_scroll_bar import SmoothScrollBar
from component.scroll.touch_scroll import HandleWheelScroll, InstallTouchScroll, StopTouchScroll


class SmoothScrollArea(QScrollArea):
    """ 一个可以平滑滚动的区域 """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.count = 0
        self.vScrollBar = SmoothScrollBar()
        self.vScrollBar.setOrientation(Qt.Vertical)
        self.setVerticalScrollBar(self.vScrollBar)
        self.hScrollBar = SmoothScrollBar()
        self.hScrollBar.setOrientation(Qt.Horizontal)
        self.setHorizontalScrollBar(self.hScrollBar)
        InstallTouchScroll(self, [self.vScrollBar, self.hScrollBar])

    def hideEvent(self, event) -> None:
        self.vScrollBar.Stop()
        self.hScrollBar.Stop()
        StopTouchScroll(self)
        super().hideEvent(event)

    def wheelEvent(self, arg__1: QWheelEvent) -> None:
        px = arg__1.pixelDelta()
        ad = arg__1.angleDelta()
        dx = px.x() if not px.isNull() and px.x() != 0 else ad.x()
        dy = px.y() if not px.isNull() and px.y() != 0 else ad.y()
        shiftHeld = bool(arg__1.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        if (shiftHeld and dy != 0) or (abs(dx) > abs(dy) and dx != 0):
            if self.hScrollBar.maximum() > self.hScrollBar.minimum():
                HandleWheelScroll(arg__1, self.hScrollBar, area=self, orientation=Qt.Orientation.Horizontal)
                return
        HandleWheelScroll(arg__1, self.vScrollBar, area=self, orientation=Qt.Orientation.Vertical)
