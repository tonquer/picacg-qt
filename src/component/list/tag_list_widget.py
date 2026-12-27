from PySide6.QtCore import Qt, QSize
from PySide6.QtGui import QFont, QFontMetrics
from PySide6.QtWidgets import QApplication, QListWidgetItem, QLabel, QAbstractItemView, QListWidget

from component.list.base_list_widget import BaseListWidget
from component.scroll.smooth_scroll_bar import SmoothScrollBar
from component.scroll.touch_scroll import HandleWheelScroll, InstallTouchScroll
from qt_owner import QtOwner


class TagListWidget(BaseListWidget):
    def __init__(self, parent):
        BaseListWidget.__init__(self, parent)

        self.setViewMode(QListWidget.ListMode)
        self.setFlow(QListWidget.LeftToRight)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setSpacing(0)
        self.setMaximumHeight(44)
        self.setFocusPolicy(Qt.NoFocus)
        self.hScrollBar = SmoothScrollBar()
        self.hScrollBar.setOrientation(Qt.Horizontal)
        self.setHorizontalScrollBar(self.hScrollBar)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.horizontalScrollBar().setSingleStep(30)
        InstallTouchScroll(self, [self.vScrollBar, self.hScrollBar])
        self.itemSelectionChanged.connect(self.UpdateItemStyles)

    def wheelEvent(self, arg__1) -> None:
        if not self.wheelStatus:
            return
        px = arg__1.pixelDelta()
        if not px.isNull() and (px.x() != 0 or px.y() != 0):
            delta = -(px.x() if px.x() != 0 else px.y())
        else:
            delta = -(arg__1.angleDelta().x() if arg__1.angleDelta().x() != 0 else arg__1.angleDelta().y())
        if delta > 0 and abs(self.horizontalScrollBar().value() - self.horizontalScrollBar().maximum()) <= 2:
            arg__1.ignore()
            return
        elif delta < 0 and abs(self.horizontalScrollBar().value() - self.horizontalScrollBar().minimum()) <= 2:
            arg__1.ignore()
            return
        HandleWheelScroll(arg__1, self.hScrollBar, area=self, orientation=Qt.Orientation.Horizontal)

    def _CalcItemSize(self, label: QLabel) -> QSize:
        label.ensurePolished()
        fm = label.fontMetrics()
        text_w = max(fm.horizontalAdvance(label.text()), label.sizeHint().width())
        item_h = max(30, fm.height() + 12)
        return QSize(max(44, text_w + 32), item_h)

    def UpdateItemStyles(self):
        accentText = QtOwner().GetThemeColorList(2)
        default_fm = QFontMetrics(QApplication.font())
        max_h = max(30, default_fm.height() + 12)
        for i in range(self.count()):
            item = self.item(i)
            if not item:
                continue
            label = self.itemWidget(item)
            if label is None:
                continue
            if item.isSelected():
                label.setStyleSheet("color: #FFFFFF; font-weight: 600; background: transparent; padding: 0px;")
            else:
                label.setStyleSheet(f"color: {accentText}; background: transparent; padding: 0px;")
            size = self._CalcItemSize(label)
            max_h = max(max_h, size.height())
            item.setSizeHint(size)
        self.setFixedHeight(max_h + 4)

    def AddItem(self, name, isSelectable=False):
        text = str(name).strip().strip("\u200b\u200c\u200d\ufeff").strip() if name is not None else ""
        if not text:
            return None
        label = QLabel(text)
        label.setAlignment(Qt.AlignCenter)
        label.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        label.setStyleSheet(f"color: {QtOwner().GetThemeColorList(2)}; background: transparent; padding: 0px;")

        item = QListWidgetItem(self)
        item.setTextAlignment(Qt.AlignCenter)
        self.setItemWidget(item, label)

        size = self._CalcItemSize(label)
        self.setFixedHeight(size.height() + 4)
        item.setSizeHint(size)
        if not isSelectable:
            item.setFlags(item.flags() & (~Qt.ItemIsSelectable))

        self.addItem(item)
        return item