from PySide6.QtCore import Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QTableWidget

from component.scroll.touch_scroll import InstallSmoothScroll, StopTouchScroll


class BaseTableWidget(QTableWidget):
    def __init__(self, parent):
        QTableWidget.__init__(self, parent)
        self.vScrollBar, self.hScrollBar = InstallSmoothScroll(self, vertical=True, horizontal=True)

    def hideEvent(self, event):
        if self.vScrollBar:
            self.vScrollBar.Stop()
        if self.hScrollBar:
            self.hScrollBar.Stop()
        StopTouchScroll(self)
        QTableWidget.hideEvent(self, event)

    def mousePressEvent(self, event: QMouseEvent):
        if event.button() == Qt.ForwardButton:
            # QtOwner().SwitchWidgetNext()
            event.ignore()
        elif event.button() == Qt.BackButton:
            event.ignore()
            # QtOwner().SwitchWidgetLast()
        return QTableWidget.mousePressEvent(self, event)
