import os
import time

from PySide6.QtCore import Qt, QPoint, QRectF, Property
from PySide6.QtGui import QPen, QPainterPath, QPainter, QColor
from PySide6.QtWidgets import QWidget, QVBoxLayout, QLabel, QFileDialog

from component.scroll.vsync_pacer import VsyncEasingAnimation
from config.setting import Setting
from tools.log import Log


class MsgLabel(QWidget):
    ShowMsgTick = {}

    def __init__(self, *args, **kwargs):
        super(MsgLabel, self).__init__(*args, **kwargs)
        self.setWindowFlags(
            Qt.Window | Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.X11BypassWindowManagerHint)
        self.setMinimumWidth(0)
        self.setMinimumHeight(40)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self._isError = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 10, 18, 10)
        self.label = QLabel(self)
        self.label.setAlignment(Qt.AlignCenter)
        self.label.setMaximumWidth(420)
        layout.addWidget(self.label)
        self._anim = VsyncEasingAnimation(widget=self, parent=self)
        self._anim.setDuration(2600)
        self._anim.progressChanged.connect(self._OnAnimProgress)
        self._anim.finished.connect(self.close)  # 动画结束时关闭窗口
        self._startPos = QPoint()
        self._endPos = QPoint()

    def _applyToastStyle(self, isError: bool):
        self._isError = isError
        isDark = Setting.ThemeIndex.autoValue == 1
        if isError:
            textColor = "#FCA5A5" if isDark else "#B91C1C"
        else:
            textColor = "#E8ECF2" if isDark else "#1E293B"
        self.label.setStyleSheet(f"color: {textColor}; background: transparent; font-weight: 500;")
        self.update()

    def setText(self, text):
        text = "" if text is None else str(text)
        fm = self.label.fontMetrics()
        hasNewline = ("\n" in text) or ("<br" in text.lower())
        needWrap = hasNewline or fm.horizontalAdvance(text) > 420
        self.label.setWordWrap(needWrap)
        self.label.setText(text)
        self.label.adjustSize()
        self.adjustSize()

    def text(self):
        return self.label.text()

    def stop(self):
        self._anim.stop()
        self.hide()
        self.close()

    def closeEvent(self, event):
        self._anim.stop()
        super(MsgLabel, self).closeEvent(event)

    def show(self):
        self.adjustSize()
        super(MsgLabel, self).show()
        if self.parent():
            x = self.parent().geometry().x()
            y = self.parent().geometry().y()
            x2 = self.parent().size().width()
            startPos = QPoint(x + int((x2 - self.width()) / 2), y + 64)
            endPos = QPoint(x + int((x2 - self.width()) / 2), y + 40)
            self.move(startPos)
            self.initAnimation(startPos, endPos)

    def _OnAnimProgress(self, t: float):
        # 轻柔上浮（OutCubic）
        moveEased = 1.0 - (1.0 - t) ** 3
        nx = int(round(self._startPos.x() + (self._endPos.x() - self._startPos.x()) * moveEased))
        ny = int(round(self._startPos.y() + (self._endPos.y() - self._startPos.y()) * moveEased))
        if nx != self.x() or ny != self.y():
            self.move(nx, ny)
        # 透明度：前 70% 保持 0.98，后 30% 按 InQuad 淡出到 0
        if t <= 0.7:
            op = 0.98
        else:
            u = min(1.0, (t - 0.7) / 0.3)
            op = 0.98 * (1.0 - u * u)
        self.setWindowOpacity(op)

    def initAnimation(self, startPos, endPos):
        self._anim.stop()
        self._startPos = QPoint(startPos)
        self._endPos = QPoint(endPos)
        self.setWindowOpacity(0.98)
        self._anim.setDuration(2600)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.start()

    def paintEvent(self, event):
        super(MsgLabel, self).paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        isDark = Setting.ThemeIndex.autoValue == 1
        bgColor = QColor("#272B35") if isDark else QColor("#FFFFFF")
        if self._isError:
            borderColor = QColor("#991B1B") if isDark else QColor("#FCA5A5")
        else:
            borderColor = QColor("#3D4452") if isDark else QColor("#CBD5E1")

        rect = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        rectPath = QPainterPath()
        rectPath.addRoundedRect(rect, 10, 10)

        painter.setPen(QPen(borderColor, 1, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.setBrush(bgColor)
        painter.drawPath(rectPath)

    def windowOpacity(self):
        return super(MsgLabel, self).windowOpacity()

    def setWindowOpacity(self, opacity):
        super(MsgLabel, self).setWindowOpacity(opacity)

    opacity = Property(float, windowOpacity, setWindowOpacity)

    def ShowMsg(self, text):
        self.stop()
        self.setText(text)
        self._applyToastStyle(False)
        self.show()

    @staticmethod
    def ShowMsgEx(owner, text):
        msgTick = MsgLabel.ShowMsgTick.get(owner.__class__.__name__, 0)
        CurTick = int(time.time())
        if msgTick >= CurTick:
            return
        data = MsgLabel(owner)
        data.setAttribute(Qt.WA_DeleteOnClose, True)
        data.setText(text)
        data._applyToastStyle(False)
        data.show()
        MsgLabel.ShowMsgTick[owner.__class__.__name__] = CurTick

    def ShowError(self, text):
        self.stop()
        self.setText(text)
        self._applyToastStyle(True)
        self.show()

    @staticmethod
    def ShowErrorEx(owner, text):
        msgTick = MsgLabel.ShowMsgTick.get(owner.__class__.__name__, 0)
        CurTick = int(time.time())
        if msgTick >= CurTick:
            return
        data = MsgLabel(owner)
        data.setAttribute(Qt.WA_DeleteOnClose, True)
        data.setText(text)
        data._applyToastStyle(True)
        data.show()
        MsgLabel.ShowMsgTick[owner.__class__.__name__] = CurTick

    @staticmethod
    def OpenPicture(self, path="."):
        try:
            filename = QFileDialog.getOpenFileName(self, "Open Image", path, "Image Files(*.jpg *.png)")
            if filename and len(filename) > 1:
                name = filename[0]
                picFormat = filename[1]
                baseName = os.path.basename(name)
                if baseName[-3:] == "png":
                    picFormat = "png"
                elif baseName[-3:] == "jpg":
                    picFormat = "jpeg"
                elif baseName[-3:] == "gif":
                    picFormat = "gif"
                else:
                    return None, None, None

                if os.path.isfile(name):
                    self.cachePath = os.path.dirname(name)

                    f = open(name, "rb")
                    data = f.read()
                    f.close()
                    return data, name, picFormat
                return None, None, None
        except Exception as ex:
            Log.Error(ex)
            return None, None, None
