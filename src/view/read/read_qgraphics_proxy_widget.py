from PySide6.QtCore import QByteArray, QBuffer, Qt, QSize, QRectF
from PySide6.QtGui import QPixmap, QMovie, QPainter, QColor
from PySide6.QtWidgets import QGraphicsProxyWidget, QLabel, QGraphicsItem, QStyleOptionGraphicsItem

from tools.anim_player import CreateAnimPlayer
from tools.image_codec import DecodeBytesToQPixmap
from tools.tool import ToolUtil


class ReadQGraphicsProxyWidget(QGraphicsProxyWidget):
    def __init__(self):
        QGraphicsProxyWidget.__init__(self)
        self.movie = None
        self.byteArray = None
        self.bBuffer = None
        self.gifWidth = 0
        self.gifHeight = 0
        self.label = QLabel()
        self.setWidget(self.label)

    def pixmap(self):
        if self.widget().pixmap() is not None:
            return self.widget().pixmap()
        return QPixmap()

    def width(self):
        return self.widget().width()

    def height(self):
        return self.widget().height()

    def devicePixelRatio(self):
        return self.widget().devicePixelRatio()

    def realW(self):
        return self.pixmap().width() / max(1, self.pixmap().devicePixelRatioF())

    def realH(self):
        return self.pixmap().height() / max(1, self.pixmap().devicePixelRatioF())

    def _StopMovie(self):
        if self.movie:
            mv = self.movie
            self.movie = None
            mv.stop()
            if hasattr(mv, "close"):
                mv.close()
            else:
                self.widget().setMovie(None)
                mv.setDevice(None)
            mv.deleteLater()
            self.bBuffer = None
            self.byteArray = None

    def _OnAnimFrame(self, _frameIndex=0):
        if not self.movie:
            return
        pm = self.movie.currentPixmap()
        if pm is not None and not pm.isNull():
            self.widget().setPixmap(pm)

    def setPixmap(self, data):
        self._StopMovie()
        # self.widget().setText("")
        widget = data.width() // max(1, data.devicePixelRatioF())
        height = data.height()//max(1, data.devicePixelRatioF())
        self.widget().setFixedWidth(widget)
        self.widget().setFixedHeight(height)
        # self.widget().setStyleSheet("border:2px solid rgb(177,177,177);")
        return self.widget().setPixmap(data)

    def paint(self, p, option, parent):
        # print("paint")
        if self.movie and self.movie.state() == QMovie.NotRunning:
            self.movie.start()
        # if self.movie and self.movie.state == QMovie.Running:
        #     bound = self.boundingRect().adjused(10, 10, -5, -5)
        #     p.drawImage(bound, self.movie.currentImage)
        return QGraphicsProxyWidget.paint(self, p, option, parent)

    def SetGifData(self, data, width, height):
        self._StopMovie()
        animationFormat = ToolUtil.GetAnimationFormat(data)
        if animationFormat:
            self.gifWidth = width
            self.gifHeight = height
            self.widget().setFixedWidth(width/max(1, self.widget().devicePixelRatioF()))
            self.widget().setFixedHeight(height/max(1, self.widget().devicePixelRatioF()))
            player = CreateAnimPlayer(data, parent=self, target_size=QSize(int(width), int(height)))
            if player is not None:
                self.movie = player
                player.frameChanged.connect(self._OnAnimFrame)
                self.widget().setScaledContents(True)
                player.start()
                return
            self.movie = QMovie(self)
            self.byteArray = QByteArray(data)
            self.bBuffer = QBuffer(self.byteArray)
            # self.movie.frameChanged.connect(self.FrameChange)
            self.movie.setFormat(QByteArray(animationFormat.encode("utf-8")))
            self.movie.setCacheMode(QMovie.CacheMode.CacheAll)
            self.movie.setDevice(self.bBuffer)
            self.movie.setScaledSize(QSize(self.width(), self.height()))
            self.widget().setMovie(self.movie)
            # self.widget().setScaledContents(True)
        else:
            pic = DecodeBytesToQPixmap(data)
            radio = self.widget().devicePixelRatio()
            pic.setDevicePixelRatio(radio)
            newPic = pic.scaled(width*radio, height*radio, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            self.setPixmap(newPic)
            # self.widget().setScaledContents(True)

    # def FrameChange(self):
    #     currentPixmap = self.movie.currentPixmap()
    #     size = currentPixmap.size()
    #     radioF = self.widget().devicePixelRatioF()
    #     currentPixmap.setDevicePixelRatio(radioF)
    #     newData = currentPixmap.scaled(self.gifWidth * radioF, self.gifHeight * radioF, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    #     self.widget().setPixmap(newData)
    #     return
