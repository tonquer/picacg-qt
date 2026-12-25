from PySide6.QtCore import QByteArray, QBuffer, Qt, QSize
from PySide6.QtGui import QMovie, QPixmap
from PySide6.QtWidgets import QLabel

from tools.anim_player import CreateAnimPlayer
from tools.image_codec import DecodeBytesToQPixmap
from tools.tool import ToolUtil


class AutoPictureLabel(QLabel):
    def __init__(self, parent=None):
        QLabel.__init__(self, parent)
        self.movie = None
        self.byteArray = None
        self.bBuffer = None
        self.gifWidth = 0
        self.gifHeight = 0

    def realW(self):
        return self.pixmap().width() / max(1, self.pixmap().devicePixelRatioF())

    def realH(self):
        return self.pixmap().height() / max(1, self.pixmap().devicePixelRatioF())

    def paintEvent(self, ev):
        if self.movie and self.movie.state() == QMovie.NotRunning:
            self.movie.start()
        return QLabel.paintEvent(self, ev)

    def _StopMovie(self):
        if not self.movie:
            return
        mv = self.movie
        self.movie = None
        mv.stop()
        if hasattr(mv, "close"):
            mv.close()
        else:
            self.setMovie(None)
            mv.setDevice(None)
        mv.deleteLater()
        if self.bBuffer is not None:
            self.bBuffer.close()
            self.bBuffer = None
        self.byteArray = None

    def _OnAnimFrameChanged(self, _frameIndex=0):
        if not self.movie:
            return
        pm = self.movie.currentPixmap()
        if pm is not None and not pm.isNull():
            self.setPixmap(pm)

    def SetGifData(self, data, width, height):
        self._StopMovie()
        animationFormat = ToolUtil.GetAnimationFormat(data)
        if animationFormat:
            self.gifWidth = width
            self.gifHeight = height
            self.setFixedWidth(width)
            self.setFixedHeight(height)
            radio = max(1.0, self.devicePixelRatioF())
            target_sz = QSize(max(1, int(round(width * radio))), max(1, int(round(height * radio))))
            player = CreateAnimPlayer(data, parent=self, target_size=target_sz)
            if player is not None:
                self.movie = player
                player.frameChanged.connect(self._OnAnimFrameChanged)
                self.setScaledContents(True)
                player.start()
                return
            self.movie = QMovie(self)
            self.byteArray = QByteArray(data)
            self.bBuffer = QBuffer(self.byteArray)
            self.movie.setFormat(QByteArray(animationFormat.encode("utf-8")))
            self.movie.setCacheMode(QMovie.CacheMode.CacheAll)
            self.movie.setDevice(self.bBuffer)
            self.movie.setScaledSize(QSize(self.width(), self.height()))
            self.setMovie(self.movie)
            self.setScaledContents(True)
        else:
            pic = DecodeBytesToQPixmap(data)
            radio = max(1.0, self.devicePixelRatioF())
            pic.setDevicePixelRatio(radio)
            newPic = pic.scaled(int(width * radio), int(height * radio), Qt.KeepAspectRatio, Qt.SmoothTransformation)
            self.setPixmap(newPic)
            self.setScaledContents(True)
            if not newPic.isNull():
                w = int(newPic.width() // max(1.0, newPic.devicePixelRatioF()))
                h = int(newPic.height() // max(1.0, newPic.devicePixelRatioF()))
                self.setFixedWidth(max(1, w))
                self.setFixedHeight(max(1, h))

    # def FrameChange(self):
    #     currentPixmap = self.movie.currentPixmap()
    #     size = currentPixmap.size()
    #     radioF = self.widget().devicePixelRatioF()
    #     currentPixmap.setDevicePixelRatio(radioF)
    #     newData = currentPixmap.scaled(self.gifWidth * radioF, self.gifHeight * radioF, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    #     self.widget().setPixmap(newData)
    #     return