from PySide6.QtCore import QByteArray
from PySide6.QtGui import QImage, QMovie, QPixmap, Qt
from PySide6.QtWidgets import QLabel


class GifGroupLabel(QLabel):
    def __init__(self, parent):
        QLabel.__init__(self, parent)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowFlags(self.windowFlags() | Qt.FramelessWindowHint)
        self.images = []
        self.index = 0
        self.movie = None
        self.useMovie = False

    def Init(self):
        self.movie = QMovie(":/png/icon/loading_bika.webp", QByteArray(b"webp"), self)
        if self.movie.isValid():
            self.movie.setCacheMode(QMovie.CacheMode.CacheAll)
            self.movie.frameChanged.connect(self._UpdateMovieFrame)
            self.useMovie = True
            self.movie.jumpToFrame(0)
            self._UpdateMovieFrame()
            return
        self.useMovie = False
        for i in range(10):
            image = QImage(":/png/icon/loading/loading_{}.png".format(i + 1))
            self.images.append(image)

    def _UpdateMovieFrame(self, _frameIndex=0):
        if not self.movie:
            return
        pm = self.movie.currentPixmap()
        if pm.isNull():
            return
        pm.setDevicePixelRatio(2.0)
        self.setPixmap(pm)

    def Start(self):
        if self.useMovie and self.movie:
            self.movie.jumpToFrame(0)
            self._UpdateMovieFrame()
            self.movie.start()
        else:
            self.index = 0
            self.ShowNextPixMap()

    def Stop(self):
        if self.useMovie and self.movie:
            self.movie.stop()

    def ShowNextPixMap(self):
        if self.useMovie:
            return
        if not self.images:
            return
        if self.index >= len(self.images):
            self.index = 0
        image = self.images[self.index]
        p = QPixmap(image)
        radio = self.devicePixelRatio()
        p.setDevicePixelRatio(radio)
        self.setPixmap(p)
        self.index += 1
