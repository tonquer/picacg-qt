import weakref

from PySide6.QtCore import QElapsedTimer, QEvent, QObject, QPointF, Qt
from PySide6.QtWidgets import QScrollBar, QScroller, QScrollerProperties

_TOUCH_DRAG_THRESHOLD_PX = 10.0
_SCROLL_DELTA_THRESHOLD_PX = 4
_POST_SCROLL_SUPPRESS_MS = 320


def _GetTouchTarget(area):
    if area is None:
        return None
    if hasattr(area, "viewport"):
        vp = area.viewport()
        if vp is not None:
            return vp
    return area


def _GetScrollValues(area):
    if area is None:
        return 0, 0
    hBar = area.horizontalScrollBar() if hasattr(area, "horizontalScrollBar") else None
    vBar = area.verticalScrollBar() if hasattr(area, "verticalScrollBar") else None
    return (hBar.value() if hBar is not None else 0), (vBar.value() if vBar is not None else 0)


class _TouchScrollGuard(QObject):
    """Prevents touch swipes / kinetic flick stops from triggering accidental item clicks.

    On Windows touchscreens and Microsoft Remote Desktop (Windows App) touch mode,
    touch swipes on tall cards often also deliver system/Qt-synthesized mouse press/release
    events on the same item that moved under the finger. This filter tracks real touch
    movement, scroll offset deltas, and QScroller state so:
      - Any swipe, drag, or flick-stopping tap suppresses click release;
      - Clean finger taps and normal mouse clicks pass through immediately.
    """

    def __init__(self, area, target, scroller, scrollBars=(), onTouchSettled=None):
        super().__init__(target)
        self._areaRef = weakref.ref(area) if area is not None else None
        self._targetRef = weakref.ref(target) if target is not None else None
        self._scroller = scroller
        self._scrollBarRefs = tuple(weakref.ref(sb) for sb in scrollBars if sb is not None)
        self._onTouchSettled = onTouchSettled

        self._prevState = QScroller.State.Inactive
        self._didScroll = False
        self._touchActive = False
        self._touchMoved = False
        self._touchStartPos = QPointF()
        self._touchStartScroll = (0, 0)

        self._mousePressed = False
        self._mousePressPos = QPointF()
        self._mousePressScroll = (0, 0)
        self._mousePressWasScrolling = False

        self._suppressClock = QElapsedTimer()
        self._scroller.stateChanged.connect(self._OnScrollerStateChanged)

    def _GetArea(self):
        ref = getattr(self, "_areaRef", None)
        return ref() if ref is not None else None

    def _GetTarget(self):
        ref = getattr(self, "_targetRef", None)
        return ref() if ref is not None else None

    def _IsInSuppressWindow(self) -> bool:
        return self._suppressClock.isValid() and self._suppressClock.elapsed() < _POST_SCROLL_SUPPRESS_MS

    def _ArmSuppressWindow(self) -> None:
        self._suppressClock.start()

    def _ScrollMoved(self, startScroll) -> bool:
        curH, curV = _GetScrollValues(self._GetArea())
        return (
            abs(curH - startScroll[0]) >= _SCROLL_DELTA_THRESHOLD_PX
            or abs(curV - startScroll[1]) >= _SCROLL_DELTA_THRESHOLD_PX
        )

    def _StopScrollBars(self) -> None:
        for sbRef in self._scrollBarRefs:
            sb = sbRef()
            if sb is not None and hasattr(sb, "Stop"):
                try:
                    sb.Stop()
                except RuntimeError:
                    pass

    def _OnScrollerStateChanged(self, newState) -> None:
        prevState = self._prevState
        self._prevState = newState

        if newState != QScroller.State.Inactive:
            self._StopScrollBars()
            if newState in (QScroller.State.Dragging, QScroller.State.Scrolling):
                self._didScroll = True
                self._touchMoved = True
            elif newState == QScroller.State.Pressed and prevState == QScroller.State.Scrolling:
                # Finger tapped to stop an active kinetic flick: must not open an item
                self._didScroll = True
                self._touchMoved = True
        else:
            self._StopScrollBars()
            if self._didScroll or self._touchMoved:
                self._ArmSuppressWindow()
            self._didScroll = False
            self._touchMoved = False
            if self._onTouchSettled is not None:
                self._onTouchSettled()

    def eventFilter(self, obj, event) -> bool:
        target = self._GetTarget()
        if target is None or obj is not target:
            return False

        etype = event.type()

        if etype == QEvent.Type.TouchBegin:
            self._touchActive = True
            self._touchStartScroll = _GetScrollValues(self._GetArea())
            pts = event.points() if hasattr(event, "points") else ()
            if pts:
                self._touchStartPos = pts[0].position()
            self._touchMoved = self._scroller.state() in (QScroller.State.Dragging, QScroller.State.Scrolling)
            if self._touchMoved:
                self._didScroll = True
            return False

        if etype == QEvent.Type.TouchUpdate:
            if not self._touchMoved:
                pts = event.points() if hasattr(event, "points") else ()
                if pts:
                    delta = pts[0].position() - self._touchStartPos
                    if abs(delta.x()) >= _TOUCH_DRAG_THRESHOLD_PX or abs(delta.y()) >= _TOUCH_DRAG_THRESHOLD_PX:
                        self._touchMoved = True
                        self._didScroll = True
                if not self._touchMoved and self._ScrollMoved(self._touchStartScroll):
                    self._touchMoved = True
                    self._didScroll = True
            return False

        if etype in (QEvent.Type.TouchEnd, QEvent.Type.TouchCancel):
            if self._touchMoved or self._didScroll or self._ScrollMoved(self._touchStartScroll):
                self._ArmSuppressWindow()
            self._touchActive = False
            self._touchMoved = False
            return False

        if etype in (
            QEvent.Type.MouseButtonPress,
            QEvent.Type.MouseMove,
            QEvent.Type.MouseButtonRelease,
            QEvent.Type.MouseButtonDblClick,
        ):
            isSynthesized = (
                hasattr(event, "source")
                and event.source() != Qt.MouseEventSource.MouseEventNotSynthesized
            )
            scrollerMoving = self._scroller.state() in (QScroller.State.Dragging, QScroller.State.Scrolling)

            if isSynthesized:
                if (
                    self._touchMoved
                    or self._didScroll
                    or scrollerMoving
                    or self._IsInSuppressWindow()
                    or (self._touchActive and self._ScrollMoved(self._touchStartScroll))
                ):
                    if etype == QEvent.Type.MouseButtonRelease:
                        self._mousePressed = False
                    event.accept()
                    return True

            if etype == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
                if scrollerMoving or self._didScroll or self._touchMoved or (isSynthesized and self._IsInSuppressWindow()):
                    self._mousePressed = False
                    self._mousePressWasScrolling = True
                    self._ArmSuppressWindow()
                    event.accept()
                    return True
                self._mousePressed = True
                self._mousePressWasScrolling = False
                self._mousePressPos = event.position()
                self._mousePressScroll = _GetScrollValues(self._GetArea())
                return False

            if etype == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
                # Only use scroll-offset / drag-distance checks for touch-synthesized events;
                # real mouse clicks (MouseEventNotSynthesized) must always work even while
                # mouse-wheel SmoothScrollBar inertia is still gliding.
                movedFar = False
                touchScrollMoved = False
                if self._mousePressed and (isSynthesized or self._touchActive):
                    delta = event.position() - self._mousePressPos
                    movedFar = abs(delta.x()) >= _TOUCH_DRAG_THRESHOLD_PX or abs(delta.y()) >= _TOUCH_DRAG_THRESHOLD_PX
                    touchScrollMoved = self._ScrollMoved(self._mousePressScroll)
                shouldSuppress = (
                    self._mousePressWasScrolling
                    or self._touchMoved
                    or self._didScroll
                    or scrollerMoving
                    or movedFar
                    or touchScrollMoved
                    or (isSynthesized and self._IsInSuppressWindow())
                )
                self._mousePressed = False
                self._mousePressWasScrolling = False
                if shouldSuppress:
                    self._ArmSuppressWindow()
                    event.accept()
                    return True
                return False

            if etype == QEvent.Type.MouseButtonDblClick and event.button() == Qt.MouseButton.LeftButton:
                if self._touchMoved or self._didScroll or scrollerMoving or self._IsInSuppressWindow():
                    event.accept()
                    return True

        return False


def InstallTouchScroll(area, scrollBars=None, onTouchSettled=None):
    """Enable zero-conflict touch scrolling (QScroller.TouchGesture) on any scroll area.

    Unlike LeftMouseButtonGesture, TouchGesture responds exclusively to real touchscreen
    input and never hijacks mouse clicks, drags, text selection, or wheel events.
    Automatically stops any attached SmoothScrollBar animation when a touch gesture begins
    and suppresses accidental item clicks caused by touch swipes or RDP touch synthesis.
    """
    target = _GetTouchTarget(area)
    if target is None:
        return None

    target.setAttribute(Qt.WidgetAttribute.WA_AcceptTouchEvents, True)
    QScroller.grabGesture(target, QScroller.ScrollerGestureType.TouchGesture)

    scroller = QScroller.scroller(target)
    props = scroller.scrollerProperties()
    # Delay touch-synthesized press slightly so touch drags cancel clicks;
    # real mouse clicks bypass QScroller(TouchGesture) and remain 0ms instant.
    props.setScrollMetric(QScrollerProperties.ScrollMetric.MousePressEventDelay, 0.1)
    props.setScrollMetric(
        QScrollerProperties.ScrollMetric.VerticalOvershootPolicy,
        QScrollerProperties.OvershootPolicy.OvershootAlwaysOff,
    )
    props.setScrollMetric(
        QScrollerProperties.ScrollMetric.HorizontalOvershootPolicy,
        QScrollerProperties.OvershootPolicy.OvershootAlwaysOff,
    )
    props.setScrollMetric(QScrollerProperties.ScrollMetric.DragStartDistance, 0.004)
    scroller.setScrollerProperties(props)

    prevGuard = getattr(target, "_bikaTouchGuard", None)
    if prevGuard is not None:
        target.removeEventFilter(prevGuard)
        try:
            scroller.stateChanged.disconnect(prevGuard._OnScrollerStateChanged)
        except Exception:
            pass
        prevGuard.deleteLater()

    bars = tuple(sb for sb in (scrollBars or ()) if sb is not None)
    guard = _TouchScrollGuard(area, target, scroller, scrollBars=bars, onTouchSettled=onTouchSettled)
    target._bikaTouchGuard = guard
    target.installEventFilter(guard)

    return scroller


def StopTouchScroll(area) -> None:
    if area is None:
        return
    target = _GetTouchTarget(area)
    if target is not None and QScroller.hasScroller(target):
        QScroller.scroller(target).stop()
    if target is not area and QScroller.hasScroller(area):
        QScroller.scroller(area).stop()


def HandleWheelScroll(event, scrollBar, area=None, orientation=Qt.Orientation.Vertical) -> bool:
    """Handle mouse wheel and precision trackpad scrolling seamlessly.

    - Precision touchpads/trackpads with non-zero pixelDelta scroll 1:1 immediately
      without double inertia lag.
    - Standard mouse wheels use SmoothScrollBar's VSync-paced exponential smoothing.
    Returns True if a non-zero delta was applied.
    """
    if scrollBar is None or event is None:
        return False

    StopTouchScroll(area)

    pixelDelta = event.pixelDelta()
    if not pixelDelta.isNull():
        px = pixelDelta.y() if orientation == Qt.Orientation.Vertical else pixelDelta.x()
        if px == 0 and orientation == Qt.Orientation.Horizontal:
            px = pixelDelta.y()
        if px != 0:
            if hasattr(scrollBar, "Stop"):
                scrollBar.Stop()
            target = max(scrollBar.minimum(), min(scrollBar.maximum(), scrollBar.value() - px))
            QScrollBar.setValue(scrollBar, target)
            if hasattr(scrollBar, "Stop"):
                scrollBar.Stop()
            if hasattr(scrollBar, "MoveEvent") and (
                (px < 0 and target == scrollBar.maximum())
                or (px > 0 and target == scrollBar.minimum() and scrollBar.minimum() < scrollBar.maximum())
            ):
                scrollBar.MoveEvent.emit()
            event.accept()
            return True

    angleDelta = event.angleDelta()
    delta = angleDelta.y() if orientation == Qt.Orientation.Vertical else angleDelta.x()
    if delta == 0 and orientation == Qt.Orientation.Horizontal:
        delta = angleDelta.y()
    if delta != 0:
        if hasattr(scrollBar, "ScrollValue"):
            scrollBar.ScrollValue(-delta)
        else:
            target = max(scrollBar.minimum(), min(scrollBar.maximum(), scrollBar.value() - delta))
            QScrollBar.setValue(scrollBar, target)
        event.accept()
        return True

    return False


class _SmoothWheelFilter(QObject):
    """Intercepts mouse wheel & trackpad events on any QAbstractScrollArea viewport
    to route them through SmoothScrollBar (VSync-paced exponential smoothing) and
    stops active smooth scrolling when the area is hidden."""

    def __init__(self, area, vBar=None, hBar=None):
        super().__init__(area)
        self._areaRef = weakref.ref(area) if area is not None else None
        self._vBarRef = weakref.ref(vBar) if vBar is not None else None
        self._hBarRef = weakref.ref(hBar) if hBar is not None else None

    def _CanScroll(self, bar, forward: bool) -> bool:
        if bar is None or bar.maximum() <= bar.minimum():
            return False
        if forward:
            return bar.value() < bar.maximum()
        return bar.value() > bar.minimum()

    def eventFilter(self, obj, event) -> bool:
        areaRef = getattr(self, "_areaRef", None)
        area = areaRef() if areaRef is not None else None
        if area is None:
            return False
        vRef = getattr(self, "_vBarRef", None)
        hRef = getattr(self, "_hBarRef", None)
        vBar = vRef() if vRef is not None else None
        hBar = hRef() if hRef is not None else None
        etype = event.type()
        if etype == QEvent.Type.Hide and obj is area:
            try:
                if vBar is not None and hasattr(vBar, "Stop"):
                    vBar.Stop()
                if hBar is not None and hasattr(hBar, "Stop"):
                    hBar.Stop()
                StopTouchScroll(area)
            except RuntimeError:
                pass
            return False

        if etype == QEvent.Type.Wheel:
            if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                return False
            px = event.pixelDelta()
            ad = event.angleDelta()
            dx = px.x() if not px.isNull() and px.x() != 0 else ad.x()
            dy = px.y() if not px.isNull() and px.y() != 0 else ad.y()
            shiftHeld = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)

            useHorizontal = False
            if hBar is not None:
                if shiftHeld and dy != 0:
                    useHorizontal = True
                elif abs(dx) > abs(dy) and dx != 0:
                    useHorizontal = True
                elif vBar is None and (dx != 0 or dy != 0):
                    useHorizontal = True

            if useHorizontal:
                delta = dx if dx != 0 else dy
                if not self._CanScroll(hBar, forward=(-delta > 0)):
                    return False
                if HandleWheelScroll(event, hBar, area=area, orientation=Qt.Orientation.Horizontal):
                    return True
                return False

            if vBar is not None and dy != 0:
                if not self._CanScroll(vBar, forward=(-dy > 0)):
                    return False
                if HandleWheelScroll(event, vBar, area=area, orientation=Qt.Orientation.Vertical):
                    return True

        return False


def InstallSmoothScroll(area, vertical: bool = True, horizontal: bool = False, onTouchSettled=None):
    """Attach VSync-paced SmoothScrollBar + wheel filter + touch scrolling to any QAbstractScrollArea.

    Works uniformly on QScrollArea, QTableWidget, QListWidget, QTreeWidget, QTextBrowser, QTextEdit.
    Note: QPlainTextEdit scrolls in block (line) units rather than pixels, so it is left on
    native wheel stepping while still getting touch support.
    """
    from PySide6.QtWidgets import QAbstractItemView, QPlainTextEdit
    from component.scroll.smooth_scroll_bar import SmoothScrollBar

    if area is None:
        return None, None

    if isinstance(area, QPlainTextEdit):
        InstallTouchScroll(area, onTouchSettled=onTouchSettled)
        return None, None

    if isinstance(area, QAbstractItemView):
        if vertical:
            area.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        if horizontal:
            area.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)

    vBar = None
    hBar = None
    bars = []

    if vertical:
        curV = area.verticalScrollBar()
        if isinstance(curV, SmoothScrollBar):
            vBar = curV
        else:
            vBar = SmoothScrollBar()
            vBar.setOrientation(Qt.Orientation.Vertical)
            area.setVerticalScrollBar(vBar)
        vBar.setSingleStep(30)
        bars.append(vBar)

    if horizontal:
        curH = area.horizontalScrollBar()
        if isinstance(curH, SmoothScrollBar):
            hBar = curH
        else:
            hBar = SmoothScrollBar()
            hBar.setOrientation(Qt.Orientation.Horizontal)
            area.setHorizontalScrollBar(hBar)
        hBar.setSingleStep(30)
        bars.append(hBar)

    InstallTouchScroll(area, bars, onTouchSettled=onTouchSettled)

    prevFilter = getattr(area, "_bikaSmoothWheelFilter", None)
    vp = area.viewport() if hasattr(area, "viewport") else None
    if prevFilter is not None:
        area.removeEventFilter(prevFilter)
        if vp is not None:
            vp.removeEventFilter(prevFilter)
        prevFilter.deleteLater()

    wheelFilter = _SmoothWheelFilter(area, vBar=vBar, hBar=hBar)
    area._bikaSmoothWheelFilter = wheelFilter
    area.installEventFilter(wheelFilter)
    if vp is not None:
        vp.installEventFilter(wheelFilter)

    return vBar, hBar
