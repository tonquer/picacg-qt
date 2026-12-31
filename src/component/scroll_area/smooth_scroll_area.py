import weakref

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import (
    QAbstractScrollArea,
    QAbstractSpinBox,
    QComboBox,
    QScrollArea,
    QSlider,
)

from component.box.wheel_combo_box import WheelComboBox
from component.box.wheel_double_spin_box import WheelDoubleSpinBox
from component.box.wheel_slider import WheelSlider
from component.box.wheel_spin_box import WheelSpinBox
from component.scroll.smooth_scroll_bar import SmoothScrollBar
from component.scroll.touch_scroll import HandleWheelScroll, InstallTouchScroll, StopTouchScroll

_WHEEL_GUARD_TYPES = (QComboBox, QAbstractSpinBox, QSlider)
_ALREADY_WHEEL_SAFE_TYPES = (WheelComboBox, WheelSpinBox, WheelDoubleSpinBox, WheelSlider)


def _CanUseOpaqueScrollBlit(widget) -> bool:
    """Return True when widget has an opaque solid QSS/palette background safe for setAutoFillBackground(True)."""
    if widget is None:
        return False
    if widget.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground):
        return False
    ss = (widget.styleSheet() or "").lower()
    if "transparent" in ss:
        return False
    externallyFilled = widget.autoFillBackground() and not getattr(widget, "_smoothAutoFillApplied", False)
    if not (externallyFilled or widget.testAttribute(Qt.WidgetAttribute.WA_StyledBackground)):
        return False
    try:
        brush = widget.palette().brush(widget.backgroundRole())
        if brush.style() != Qt.BrushStyle.SolidPattern:
            return False
        return brush.color().alpha() == 255
    except Exception:
        return False


class _ContentStyleMonitor(QObject):
    """Tracks style/palette changes on the scroll content widget to keep WA_OpaquePaintEvent accurate."""

    def __init__(self, area):
        super().__init__(area)
        self._areaRef = weakref.ref(area)

    def eventFilter(self, obj, event) -> bool:
        etype = event.type()
        if etype in (
            QEvent.Type.StyleChange,
            QEvent.Type.PaletteChange,
            QEvent.Type.Polish,
            QEvent.Type.Show,
        ):
            area = self._areaRef()
            if area is not None:
                area._SyncOpaqueScrollBlit()
        elif etype == QEvent.Type.ChildAdded:
            area = self._areaRef()
            if area is not None:
                area._GuardWheelDescendants(event.child())
        return False


class _WheelPassthroughFilter(QObject):
    """Prevents plain QComboBox/QAbstractSpinBox/QSlider inside a scroll area from swallowing wheel scroll."""

    def __init__(self, area):
        super().__init__(area)
        self._areaRef = weakref.ref(area)

    def eventFilter(self, obj, event) -> bool:
        if event.type() == QEvent.Type.Wheel:
            area = self._areaRef()
            if area is not None:
                area.wheelEvent(event)
            else:
                event.ignore()
            return True
        return False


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
        self._contentMonitor = _ContentStyleMonitor(self)
        self._wheelGuard = _WheelPassthroughFilter(self)
        self._monitoredContentRef = None
        InstallTouchScroll(self, [self.vScrollBar, self.hScrollBar])

    def setWidget(self, widget) -> None:
        old = self._monitoredContentRef() if self._monitoredContentRef is not None else None
        if old is not None and old is not widget:
            try:
                old.removeEventFilter(self._contentMonitor)
            except RuntimeError:
                pass
        super().setWidget(widget)
        if widget is not None:
            self._monitoredContentRef = weakref.ref(widget)
            widget.installEventFilter(self._contentMonitor)
            self._GuardWheelDescendants(widget)
            self._SyncOpaqueScrollBlit()
        else:
            self._monitoredContentRef = None

    def _GuardWheelDescendants(self, root) -> None:
        if root is None or not isinstance(root, QObject):
            return
        stack = [root]
        while stack:
            cur = stack.pop()
            if cur is None or (cur is not root and isinstance(cur, QAbstractScrollArea)):
                continue
            if isinstance(cur, _WHEEL_GUARD_TYPES) and not isinstance(cur, _ALREADY_WHEEL_SAFE_TYPES):
                if not getattr(cur, "_smoothWheelGuarded", False):
                    cur.installEventFilter(self._wheelGuard)
                    cur._smoothWheelGuarded = True
            try:
                stack.extend(cur.children())
            except RuntimeError:
                continue

    def _SyncOpaqueScrollBlit(self) -> None:
        content = self.widget()
        if content is None:
            return
        opaque = _CanUseOpaqueScrollBlit(content)
        # Never set WA_OpaquePaintEvent on a plain QWidget (that skips paintBackground and leaves black pixels).
        # Use autoFillBackground(True) so Qt both paints the styled/palette background AND enables scroll-blit.
        if opaque:
            if not content.autoFillBackground():
                content._smoothAutoFillApplied = True
                content.setAutoFillBackground(True)
        elif getattr(content, "_smoothAutoFillApplied", False):
            content._smoothAutoFillApplied = False
            content.setAutoFillBackground(False)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        content = self.widget()
        if content is not None:
            self._GuardWheelDescendants(content)
            self._SyncOpaqueScrollBlit()

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() in (
            QEvent.Type.StyleChange,
            QEvent.Type.PaletteChange,
            QEvent.Type.Polish,
        ):
            self._SyncOpaqueScrollBlit()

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
