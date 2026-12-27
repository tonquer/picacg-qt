# coding:utf-8
import sys
from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import QKeySequence, QPixmap
from PySide6.QtWidgets import (QApplication, QDialog, QDialogButtonBox, QFrame,
                               QGraphicsDropShadowEffect, QGraphicsOpacityEffect,
                               QLabel, QPushButton, QSizePolicy, QSpacerItem,
                               QStyle, QVBoxLayout, QWidget)

from component.scroll.vsync_pacer import VsyncEasingAnimation

from config.setting import Setting


class BaseMaskDialog(QDialog):
    """ 带遮罩的对话框抽象基类 """
    closed = Signal()

    def __init__(self, parent):
        #QDialog.__init__(self, parent=parent)
        super().__init__(parent)
        self.vBoxLayout = QVBoxLayout(self)
        self.windowMask = QWidget(self)
        # 蒙版中间的对话框，所有小部件以他为父级窗口
        self.widget = QWidget(self, objectName='centerWidget')
        self.widget.setAttribute(Qt.WA_StyledBackground, True)
        self.setWindowFlags(Qt.FramelessWindowHint|Qt.Window)
        self.setAttribute(Qt.WA_TranslucentBackground)

        self.setAttribute(Qt.WA_QuitOnClose, False)
        self._mascotLabel = None
        self._mascotOverlap = 6
        self._footerConfig = None
        self._syncHostGeometry()

        self._updateMaskStyle()
        self.vBoxLayout.setContentsMargins(16, 16, 16, 16)
        self.verticalSpacer = QSpacerItem(20, 40, QSizePolicy.Minimum, QSizePolicy.Expanding)
        self.vBoxLayout.addItem(self.verticalSpacer)
        self.vBoxLayout.addWidget(self.widget, 0, Qt.AlignHCenter)
        self.verticalSpacer2 = QSpacerItem(20, 40, QSizePolicy.Minimum, QSizePolicy.Expanding)
        self.vBoxLayout.addItem(self.verticalSpacer2)

        self.widget.installEventFilter(self)
        self.__setShadowEffect()
        self.SetDialogMascot(":/png/icon/bika_dialog_mini.png", overlap=6)

    def _resolveHostWindow(self):
        parent = self.parent()
        if parent is not None:
            return parent.window()
        return None

    def _syncHostGeometry(self):
        host = self._resolveHostWindow()
        if host is not None:
            self.setGeometry(host.geometry())
        else:
            screen = QApplication.primaryScreen()
            if screen is not None:
                self.setGeometry(screen.availableGeometry())
        self.windowMask.resize(self.size())

    def SetDialogMascot(self, resourcePath, overlap: int = 6, dpr: float = 2.0):
        """Mount or clear a Bika-chan mascot perched on top of centerWidget."""
        self._mascotOverlap = overlap
        if self._mascotLabel is None:
            self._mascotLabel = QLabel(self)
            self._mascotLabel.setObjectName("dialogMascotLabel")
            self._mascotLabel.setStyleSheet(
                "QLabel#dialogMascotLabel { background-color: transparent; border: none; }"
            )
            self._mascotLabel.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        if not resourcePath:
            self._mascotLabel.hide()
            self._mascotLabel.clear()
            self.vBoxLayout.setContentsMargins(16, 16, 16, 16)
            return

        pixmap = QPixmap(resourcePath)
        if pixmap.isNull():
            self._mascotLabel.hide()
            self.vBoxLayout.setContentsMargins(16, 16, 16, 16)
            return

        pixmap.setDevicePixelRatio(dpr)
        mascotW = max(1, int(round(pixmap.width() / dpr)))
        mascotH = max(1, int(round(pixmap.height() / dpr)))
        self._mascotLabel.setFixedSize(mascotW, mascotH)
        self._mascotLabel.setPixmap(pixmap)
        self._mascotLabel.show()
        self.vBoxLayout.setContentsMargins(16, max(16, mascotH - overlap + 6), 16, 16)
        self._updateDialogMascotGeometry()

    def _updateDialogMascotGeometry(self):
        label = getattr(self, "_mascotLabel", None)
        card = getattr(self, "widget", None)
        if label is None or not label.isVisible() or card is None:
            return
        x = card.x() + (card.width() - label.width()) // 2
        y = max(2, card.y() - (label.height() - getattr(self, "_mascotOverlap", 6)))
        label.move(x, y)
        label.raise_()

    @staticmethod
    def IsConfirmOnLeft() -> bool:
        """Return True for Windows layout (Confirm left, Cancel right), False for macOS layout."""
        mode = int(getattr(Setting.DialogButtonStyle, "value", 0) or 0)
        if mode == 1:
            return True
        if mode == 2:
            return False
        if sys.platform == "win32":
            return True
        if sys.platform == "darwin":
            return False
        app = QApplication.instance()
        if app is not None and app.style() is not None:
            layoutPolicy = app.style().styleHint(QStyle.StyleHint.SH_DialogButtonLayout)
            layoutValue = getattr(layoutPolicy, "value", layoutPolicy)
            return layoutValue in (
                QDialogButtonBox.ButtonLayout.WinLayout.value,
                QDialogButtonBox.ButtonLayout.KdeLayout.value,
            )
        return False

    def BuildDialogHeader(self, title: str, subtitle: str = ""):
        """Create standardized dialog title, optional muted subtitle, and divider."""
        titleLabel = QLabel(title, self.widget)
        titleLabel.setObjectName("bikaMsgTitle")
        titleLabel.setProperty("role", "pageTitle")
        titleLabel.setWordWrap(True)

        subtitleLabel = None
        if subtitle:
            subtitleLabel = QLabel(subtitle, self.widget)
            subtitleLabel.setObjectName("exitDialogSubtitle")
            subtitleLabel.setProperty("role", "muted")
            subtitleLabel.setWordWrap(True)

        divider = QFrame(self.widget)
        divider.setObjectName("bikaDialogDivider")
        divider.setFrameShape(QFrame.Shape.NoFrame)
        divider.setFixedHeight(1)
        return titleLabel, subtitleLabel, divider

    def ConfigureFooterButtons(
        self,
        layout,
        confirmButton=None,
        cancelButton=None,
        leadingWidgets=None,
        minButtonWidth: int = 92,
        buttonHeight: int = 34,
        confirmVariant: str = "primary",
    ):
        """Standardize dialog footer button sizes, styling, shortcuts, and Win/Mac ordering."""
        leading = [w for w in (leadingWidgets or []) if w is not None]
        self._footerConfig = (layout, confirmButton, cancelButton, leading, minButtonWidth, buttonHeight)

        layout.setContentsMargins(0, 4, 0, 0)
        layout.setSpacing(10)

        def _repolish(btn):
            if btn.style() is not None:
                btn.style().unpolish(btn)
                btn.style().polish(btn)

        for widget in leading:
            if isinstance(widget, QPushButton):
                widget.setMinimumWidth(minButtonWidth)
                widget.setMaximumSize(16777215, buttonHeight)
                widget.setFixedHeight(buttonHeight)
                widget.setShortcut(QKeySequence())
                widget.setDefault(False)
                widget.setAutoDefault(True)

        if cancelButton is not None:
            cancelButton.setMinimumWidth(minButtonWidth)
            cancelButton.setMaximumSize(16777215, buttonHeight)
            cancelButton.setFixedHeight(buttonHeight)
            cancelButton.setShortcut(QKeySequence())
            cancelButton.setDefault(False)
            cancelButton.setAutoDefault(True)

        if confirmButton is not None:
            if confirmVariant:
                confirmButton.setProperty("variant", confirmVariant)
            confirmButton.setMinimumWidth(minButtonWidth)
            confirmButton.setMaximumSize(16777215, buttonHeight)
            confirmButton.setFixedHeight(buttonHeight)
            confirmButton.setShortcut(QKeySequence())
            confirmButton.setAutoDefault(True)
            confirmButton.setDefault(True)
            _repolish(confirmButton)

        self.SyncFooterButtonOrder()

    def SyncFooterButtonOrder(self):
        """Reorder configured footer buttons according to Setting.DialogButtonStyle."""
        if not self._footerConfig:
            return
        layout, confirmButton, cancelButton, leading, _, _ = self._footerConfig
        while layout.count():
            layout.takeAt(0)

        for widget in leading:
            layout.addWidget(widget)
        layout.addStretch(1)

        ordered = (
            [confirmButton, cancelButton]
            if self.IsConfirmOnLeft()
            else [cancelButton, confirmButton]
        )
        ordered = [btn for btn in ordered if btn is not None]
        for btn in ordered:
            layout.addWidget(btn)

        tabChain = [w for w in leading if isinstance(w, QPushButton)] + ordered
        for first, second in zip(tabChain, tabChain[1:]):
            QWidget.setTabOrder(first, second)

    def _updateMaskStyle(self):
        isDark = Setting.ThemeIndex.autoValue == 1
        maskBg = 'rgba(0, 0, 0, 0.58)' if isDark else 'rgba(15, 23, 42, 0.32)'
        self.windowMask.setStyleSheet(f'background: {maskBg};')

    def reject(self):
        self.close()

    def _stopFadeAnimation(self):
        ani = getattr(self, "_opacityAni", None)
        if ani is not None:
            ani.stop()
            ani.deleteLater()
            self._opacityAni = None
        effect = getattr(self, "_opacityEffect", None)
        if effect is not None:
            if self.graphicsEffect() is effect:
                self.setGraphicsEffect(None)
            else:
                effect.deleteLater()
            self._opacityEffect = None

    def closeEvent(self, arg__1) -> None:
        self._stopFadeAnimation()
        self.closed.emit()
        arg__1.accept()

    def hideEvent(self, e) -> None:
        self._stopFadeAnimation()
        super().hideEvent(e)

    def __setShadowEffect(self):
        """ 添加阴影 """
        shadowEffect = QGraphicsDropShadowEffect(self.widget)
        shadowEffect.setBlurRadius(36)
        shadowEffect.setOffset(0, 8)
        self.widget.setGraphicsEffect(shadowEffect)

    def showEvent(self, e):
        """ 淡入 """
        self._updateMaskStyle()
        self.SyncFooterButtonOrder()
        self._syncHostGeometry()
        self._stopFadeAnimation()
        opacityEffect = QGraphicsOpacityEffect(self)
        opacityEffect.setOpacity(0.0)
        self.setGraphicsEffect(opacityEffect)
        opacityAni = VsyncEasingAnimation(widget=self, parent=self)
        opacityAni.setStartValue(0.0)
        opacityAni.setEndValue(1.0)
        opacityAni.setDuration(180)
        opacityAni.valueChanged.connect(opacityEffect.setOpacity)
        opacityAni.finished.connect(self._stopFadeAnimation)
        self._opacityEffect = opacityEffect
        self._opacityAni = opacityAni
        opacityAni.start()
        super().showEvent(e)
        self._updateDialogMascotGeometry()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.windowMask.resize(self.size())
        self._updateDialogMascotGeometry()

    def eventFilter(self, watched, event):
        if watched is getattr(self, "widget", None) and event.type() in (
            QEvent.Type.Resize,
            QEvent.Type.Move,
            QEvent.Type.Show,
            QEvent.Type.LayoutRequest,
        ):
            self._updateDialogMascotGeometry()
        return super().eventFilter(watched, event)

    # def closeEvent(self, e):
    #     """ 淡出 """
    #     self.widget.setGraphicsEffect(None)
    #     opacityEffect = QGraphicsOpacityEffect(self)
    #     self.setGraphicsEffect(opacityEffect)
    #     opacityAni = QPropertyAnimation(opacityEffect, b'opacity', self)
    #     opacityAni.setStartValue(1)
    #     opacityAni.setEndValue(0)
    #     opacityAni.setDuration(100)
    #     opacityAni.setEasingCurve(QEasingCurve.OutCubic)
    #     opacityAni.finished.connect(self.deleteLater)
    #     opacityAni.start()
    #     e.ignore()
