# coding:utf-8
from PySide6.QtCore import QEasingCurve, QEvent, QPropertyAnimation, Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QDialog, QGraphicsDropShadowEffect,
                               QGraphicsOpacityEffect, QLabel, QWidget, QSpacerItem, QSizePolicy, QVBoxLayout, QApplication)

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

    def _updateMaskStyle(self):
        isDark = Setting.ThemeIndex.autoValue == 1
        maskBg = 'rgba(0, 0, 0, 0.58)' if isDark else 'rgba(15, 23, 42, 0.32)'
        self.windowMask.setStyleSheet(f'background: {maskBg};')

    def reject(self):
        self.close()

    def closeEvent(self, arg__1) -> None:
        self.closed.emit()
        arg__1.accept()

    def __setShadowEffect(self):
        """ 添加阴影 """
        shadowEffect = QGraphicsDropShadowEffect(self.widget)
        shadowEffect.setBlurRadius(36)
        shadowEffect.setOffset(0, 8)
        self.widget.setGraphicsEffect(shadowEffect)

    def showEvent(self, e):
        """ 淡入 """
        self._updateMaskStyle()
        self._syncHostGeometry()
        opacityEffect = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(opacityEffect)
        opacityAni = QPropertyAnimation(opacityEffect, b'opacity', self)
        opacityAni.setStartValue(0)
        opacityAni.setEndValue(1)
        opacityAni.setDuration(180)
        opacityAni.setEasingCurve(QEasingCurve.OutCubic)
        opacityAni.finished.connect(opacityEffect.deleteLater)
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
