from enum import Enum

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QPaintEvent, QPainter, QPixmap
from PySide6.QtWidgets import QStackedWidget

from component.scroll.vsync_pacer import VsyncEasingAnimation


class AnimationEnum(Enum):
    LeftToRight = 1
    RightToLeft = 2
    Top = 3


class AnimationStackWidget(QStackedWidget):
    def __init__(self, parent=None):
        QStackedWidget.__init__(self, parent)
        self._value = 0.0
        self.animation = VsyncEasingAnimation(widget=self, parent=self)
        self.animation.setDuration(220)
        self.animation.valueChanged.connect(self.ValueChanged)
        self.animation.finished.connect(self.Finished)
        self.currentValue = 0.0
        self.nextIndex = 0
        self.subStackList = [0]
        self.animationType = AnimationEnum.LeftToRight
        self.switchArg = {}
        self._prevPixmap = None
        self._nextPixmap = None
        self._animPrevIndex = -1

    def ValueChanged(self, value):
        self._value = float(value)
        self.currentValue = self._value
        self.update()

    def _ClearSnapshots(self):
        self._prevPixmap = None
        self._nextPixmap = None
        self._animPrevIndex = -1

    def _CaptureSnapshot(self, index: int):
        w = self.widget(index)
        if w is None:
            return None
        r = self.rect()
        if r.width() <= 0 or r.height() <= 0:
            return None
        if w.size() != r.size():
            w.resize(r.size())
        dpr = max(1.0, float(self.devicePixelRatioF()))
        physSize = QSize(
            max(1, int(round(r.width() * dpr))),
            max(1, int(round(r.height() * dpr))),
        )
        pixmap = QPixmap(physSize)
        pixmap.fill(Qt.GlobalColor.transparent)
        pixmap.setDevicePixelRatio(dpr)
        w.render(pixmap)
        return pixmap

    def _FinishPendingAnimation(self):
        if not self.animation.isRunning():
            return
        self.animation.stop()
        self._ClearSnapshots()
        curW = self.widget(self.currentIndex())
        if curW is not None:
            curW.show()
        self.setCurrentIndex(self.nextIndex)
        targetW = self.widget(self.currentIndex())
        if targetW is not None:
            targetW.show()

    def Finished(self):
        self._ClearSnapshots()
        curW = self.widget(self.currentIndex())
        if curW is not None:
            curW.show()
        self.setCurrentIndex(self.nextIndex)
        args = self.switchArg
        self.switchArg = {}
        targetW = self.widget(self.currentIndex())
        if targetW is not None:
            targetW.show()
            if hasattr(targetW, "SwitchCurrent"):
                targetW.SwitchCurrent(**args)

    def _DrawSnapshotSlice(self, paint: QPainter, pixmap: QPixmap, dstRect: QRectF, srcLogicalX: float):
        if pixmap is None or pixmap.isNull() or dstRect.width() <= 0 or dstRect.height() <= 0:
            return
        dpr = max(1.0, float(pixmap.devicePixelRatio()))
        srcRect = QRectF(
            srcLogicalX * dpr,
            0.0,
            dstRect.width() * dpr,
            dstRect.height() * dpr,
        )
        paint.drawPixmap(dstRect, pixmap, srcRect)

    def SwitchWidgetByIndex(self, index, **kwargs):
        if self.animation.isRunning():
            self._FinishPendingAnimation()

        self.nextIndex = index
        self.switchArg = kwargs

        g = self.geometry()
        if not self.isVisible() or g.width() <= 0 or g.height() <= 0 or index == self.currentIndex():
            self.Finished()
            return

        # 判断是在左边还是右边 用不同动画
        oldIndex = 0
        if self.currentIndex() in self.subStackList:
            oldIndex = self.subStackList.index(self.currentIndex())

        newIndex = 0
        if index in self.subStackList:
            newIndex = self.subStackList.index(index)

        curIdx = self.currentIndex()
        if oldIndex <= newIndex:
            self.animationType = AnimationEnum.LeftToRight
            self._prevPixmap = self._CaptureSnapshot(curIdx)
            self._nextPixmap = self._CaptureSnapshot(index)
            self.currentValue = float(g.width())
            self.animation.setStartValue(float(g.width()))
            self.animation.setEndValue(0.0)
        else:
            self.animationType = AnimationEnum.RightToLeft
            self._prevPixmap = self._CaptureSnapshot(index)
            self._nextPixmap = self._CaptureSnapshot(curIdx)
            self.currentValue = 0.0
            self.animation.setStartValue(0.0)
            self.animation.setEndValue(float(g.width()))

        self._animPrevIndex = curIdx
        curW = self.widget(curIdx)
        if curW is not None:
            curW.hide()
        self.animation.setDuration(220)
        self.animation.start()

    def hideEvent(self, event) -> None:
        if self.animation.isRunning():
            self.Finished()
        super().hideEvent(event)

    def paintEvent(self, event: QPaintEvent) -> None:
        if self.animation.isRunning():
            paint = QPainter(self)
            paint.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
            w = float(self.width())
            h = float(self.height())
            split = max(0.0, min(w, float(self.currentValue)))
            if split > 0.0 and self._prevPixmap is not None:
                self._DrawSnapshotSlice(paint, self._prevPixmap, QRectF(0.0, 0.0, split, h), w - split)
            if split < w and self._nextPixmap is not None:
                self._DrawSnapshotSlice(paint, self._nextPixmap, QRectF(split, 0.0, w - split, h), 0.0)
