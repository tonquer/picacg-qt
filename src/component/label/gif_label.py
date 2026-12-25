from PySide6.QtCore import QByteArray, QBuffer, QIODevice, QSize
from PySide6.QtGui import QMovie, Qt, QPixmap
from PySide6.QtWidgets import QLabel

from tools.anim_player import CreateAnimPlayer


class GifLabel(QLabel):
    def __init__(self, parent):
        QLabel.__init__(self, parent)
        self.movie = QMovie(self)
        self.srPlayer = None
        self.byteArray = None
        self.bBuffer = None
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowFlags(self.windowFlags() | Qt.FramelessWindowHint)

    def _StopSrPlayer(self):
        if self.srPlayer is not None:
            p = self.srPlayer
            self.srPlayer = None
            p.stop()
            p.close()
            p.deleteLater()

    def _OnSrFrame(self, _frameIndex=0):
        if self.srPlayer is None:
            return
        pm = self.srPlayer.currentPixmap()
        if pm is not None and not pm.isNull():
            self.setPixmap(pm)

    def Show(self):
        self.move(self.parent().width()//2-self.width()//2, self.parent().height()//2-self.height()//2)
        return self.show()

    def Init(self, data, size=124):
        self.resize(size, size)
        self._StopSrPlayer()
        self.movie.stop()
        self.movie.setDevice(None)
        if self.bBuffer is not None:
            self.bBuffer.close()
            self.bBuffer.deleteLater()
            self.bBuffer = None

        radio = max(1.0, self.devicePixelRatioF())
        target_sz = QSize(max(1, int(round(size * radio))), max(1, int(round(size * radio))))
        player = CreateAnimPlayer(data, parent=self, target_size=target_sz)
        if player is not None:
            self.setMovie(None)
            self.srPlayer = player
            player.frameChanged.connect(self._OnSrFrame)
            self.setScaledContents(True)
            player.start()
            return

        self.byteArray = QByteArray(data)
        self.bBuffer = QBuffer(self.movie)
        self.bBuffer.setData(self.byteArray)
        self.bBuffer.open(QIODevice.ReadOnly)

        self.movie.setCacheMode(QMovie.CacheNone)
        self.movie.setDevice(self.bBuffer)
        self.setMovie(self.movie)

        self.movie.start()
        self.setScaledContents(True)

    def InitByFileName(self, name):
        self.resize(300, 300)
        self._StopSrPlayer()
        self.movie.stop()
        self.movie.setDevice(None)
        self.movie.deleteLater()
        self.movie = QMovie(name, QByteArray(b"GIF"), self)
        self.setMovie(self.movie)
        self.movie.start()
        return
