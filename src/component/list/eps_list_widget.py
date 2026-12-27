from PySide6.QtCore import Qt

from component.list.base_list_widget import BaseListWidget
from component.scroll.touch_scroll import HandleWheelScroll
from task.qt_task import QtTaskBase


class EpsListWidget(BaseListWidget, QtTaskBase):
    def __init__(self, parent):
        BaseListWidget.__init__(self, parent)
        QtTaskBase.__init__(self)

    def wheelEvent(self, arg__1) -> None:
        if not self.wheelStatus:
            return
        delta = -arg__1.pixelDelta().y() if not arg__1.pixelDelta().isNull() and arg__1.pixelDelta().y() != 0 else -arg__1.angleDelta().y()
        if delta > 0 and abs(self.verticalScrollBar().value() - self.verticalScrollBar().maximum()) <= 2:
            arg__1.ignore()
            return
        elif delta < 0 and abs(self.verticalScrollBar().value() - self.verticalScrollBar().minimum()) <= 2:
            arg__1.ignore()
            return

        HandleWheelScroll(arg__1, self.vScrollBar, area=self, orientation=Qt.Orientation.Vertical)