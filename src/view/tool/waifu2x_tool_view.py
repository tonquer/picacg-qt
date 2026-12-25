from collections import deque
from dataclasses import dataclass
import hashlib
import io
import os
import sys
import time

from PySide6 import QtWidgets, QtCore
from PySide6.QtCore import Qt, QRectF, QPointF, QSizeF, QSize, QEvent, QPoint, QByteArray, QBuffer, QIODevice, QTimer, QSignalBlocker
from PySide6.QtGui import QPainter, QPainterPath, QPixmap, QIcon, QDoubleValidator, \
    QIntValidator, QMouseEvent, QImage, QMovie, QImageReader
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsItem,
    QGraphicsScene,
    QApplication,
    QFileDialog,
    QGraphicsView,
    QListWidgetItem,
    QMenu,
)

from config import config
from config.setting import Setting
from interface.ui_waifu2x_tool import Ui_Waifu2xTool
from qt_owner import QtOwner
from task.qt_task import QtTaskBase
from task.task_qimage import _decode_bytes_to_qimage
from tools.log import Log
from tools.str import Str
from tools.tool import ToolUtil


@dataclass
class Waifu2xHistoryEntry:
    entry_id: int
    source_id: int
    is_original: bool
    data: bytes
    source_data: bytes
    model_name: str
    display_name: str
    param_summary: str
    tick: float
    width: int
    height: int
    fmt: str
    size_bytes: int
    thumb: QIcon
    actual_model_index: int = 0
    actual_model_name: str = ""
    actual_display_name: str = ""


def _make_history_thumb(data: bytes, size: int = 52) -> QIcon:
    if not data:
        return QIcon()
    img = QImage()
    img.loadFromData(data)
    if img.isNull():
        img = _decode_bytes_to_qimage(data)
    if img.isNull():
        return QIcon()
    dpr = 2.0
    px = int(size * dpr)
    scaled = img.scaled(px, px, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
    sx = max(0, (scaled.width() - px) // 2)
    sy = max(0, (scaled.height() - px) // 2)
    cropped = scaled.copy(sx, sy, px, px)

    canvas = QPixmap(px, px)
    canvas.fill(Qt.GlobalColor.transparent)
    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    path = QPainterPath()
    path.addRoundedRect(QRectF(0, 0, px, px), 10.0, 10.0)
    painter.setClipPath(path)
    painter.drawImage(0, 0, cropped)
    painter.end()
    canvas.setDevicePixelRatio(dpr)
    return QIcon(canvas)


class Waifu2xGraphicsItem(QGraphicsItem):
    """支持静态图与动图（优先 sr-vulkan AnimDecoder，回退 QMovie / Pillow 逐帧）的绘制项。"""

    def __init__(self, host_widget):
        super().__init__()
        self._host = host_widget
        self._w = 0.0
        self._h = 0.0
        self._src_w = 0
        self._src_h = 0
        self._dpr = 1.0
        self._pixmap = QPixmap()

        # QMovie 播放状态
        self._movie = None
        self._movie_buf = None

        # Pillow 逐帧播放状态（用于 Qt QMovie 不支持的动图，例如 APNG）
        self._pil_bio = None
        self._pil_img = None
        self._pil_frame = 0
        self._pil_n_frames = 0
        self._pil_timer = QTimer(host_widget)
        self._pil_timer.setSingleShot(True)
        self._pil_timer.timeout.connect(self._next_pil_frame)

        self._paused = False

    def boundingRect(self) -> QRectF:
        return QRectF(0.0, 0.0, self._w, self._h)

    def pixmap(self) -> QPixmap:
        if self._movie is not None:
            pm = self._movie.currentPixmap()
            if not pm.isNull():
                return pm
        return self._pixmap

    def _calc_movie_scaled_size(self) -> QSize:
        """物理像素目标尺寸：只缩不放，避免放大时 QMovie 解码爆内存。"""
        if self._src_w <= 0 or self._src_h <= 0:
            return QSize()
        phys_w = max(1, int(round(self._w * self._dpr)))
        phys_h = max(1, int(round(self._h * self._dpr)))
        if phys_w < self._src_w or phys_h < self._src_h:
            scale = min(phys_w / self._src_w, phys_h / self._src_h)
            return QSize(max(1, int(round(self._src_w * scale))),
                         max(1, int(round(self._src_h * scale))))
        return QSize(self._src_w, self._src_h)

    def ClearAnimation(self):
        if self._pil_timer.isActive():
            self._pil_timer.stop()
        if self._pil_img is not None:
            try:
                self._pil_img.close()
            except Exception:
                pass
            self._pil_img = None
        if self._pil_bio is not None:
            try:
                self._pil_bio.close()
            except Exception:
                pass
            self._pil_bio = None
        self._pil_frame = 0
        self._pil_n_frames = 0

        mv = self._movie
        buf = self._movie_buf
        self._movie = None
        self._movie_buf = None
        if mv is not None:
            mv.stop()
            if hasattr(mv, "close"):
                mv.close()
            else:
                mv.setDevice(None)
        if buf is not None:
            buf.close()
            buf.setData(QByteArray())
            if mv is None:
                buf.deleteLater()
        if mv is not None:
            mv.deleteLater()

    def IsAnimatedActive(self) -> bool:
        return self._movie is not None or self._pil_img is not None

    def SetStaticPixmap(self, pixmap: QPixmap, disp_w: float, disp_h: float):
        self.ClearAnimation()
        self.prepareGeometryChange()
        self._w = float(disp_w)
        self._h = float(disp_h)
        self._src_w = pixmap.width()
        self._src_h = pixmap.height()
        self._pixmap = pixmap
        self.update()

    def SetDisplaySize(self, disp_w: float, disp_h: float, dpr: float):
        self.prepareGeometryChange()
        self._w = float(disp_w)
        self._h = float(disp_h)
        self._dpr = max(1.0, float(dpr))
        if self._movie is not None:
            sz = self._calc_movie_scaled_size()
            if sz.isValid() and self._movie.scaledSize() != sz:
                self._movie.setScaledSize(sz)
        self.update()

    def SetAnimationData(self, data: bytes, src_w: int, src_h: int, disp_w: float, disp_h: float, dpr: float, fallback_pixmap: QPixmap = None):
        self.ClearAnimation()
        self.prepareGeometryChange()
        self._w = float(disp_w)
        self._h = float(disp_h)
        self._src_w = int(src_w)
        self._src_h = int(src_h)
        self._dpr = max(1.0, float(dpr))
        self._pixmap = fallback_pixmap if (fallback_pixmap is not None and not fallback_pixmap.isNull()) else QPixmap()

        if self._init_sr_anim(data):
            self.update()
            return

        if self._init_qmovie(data):
            self.update()
            return

        if self._init_pil_anim(data):
            self.update()
            return

        self.update()

    def _init_sr_anim(self, data: bytes) -> bool:
        from tools.anim_player import CreateAnimPlayer
        sz = self._calc_movie_scaled_size()
        player = CreateAnimPlayer(data, parent=self._host, target_size=sz if sz.isValid() else None)
        if player is None:
            return False
        player.frameChanged.connect(lambda _n=0, _mv=player: self._movie is _mv and self.update())
        self._movie = player
        self._movie_buf = None
        if self._paused:
            player.jumpToFrame(0)
        else:
            player.start()
        return True

    def _init_qmovie(self, data: bytes) -> bool:
        mv = QMovie(self._host)
        buf = QBuffer(mv)
        buf.setData(QByteArray(data))
        if not buf.open(QIODevice.ReadOnly):
            buf.deleteLater()
            mv.deleteLater()
            return False

        reader = QImageReader(buf)
        supports_anim = reader.supportsAnimation()
        buf.seek(0)
        if not supports_anim:
            buf.close()
            buf.setData(QByteArray())
            mv.deleteLater()
            return False

        mv.setCacheMode(QMovie.CacheNone)
        mv.setDevice(buf)
        if not mv.isValid():
            mv.setDevice(None)
            buf.close()
            buf.setData(QByteArray())
            mv.deleteLater()
            return False

        sz = self._calc_movie_scaled_size()
        if sz.isValid():
            mv.setScaledSize(sz)
        mv.frameChanged.connect(lambda _n=0, _mv=mv: self._movie is _mv and self.update())
        self._movie = mv
        self._movie_buf = buf
        if self._paused:
            mv.jumpToFrame(0)
        else:
            mv.start()
        return True

    def _init_pil_anim(self, data: bytes) -> bool:
        try:
            from PIL import Image
            bio = io.BytesIO(data)
            im = Image.open(bio)
            n_frames = getattr(im, "n_frames", 1)
            if not getattr(im, "is_animated", False) or n_frames <= 1:
                im.close()
                bio.close()
                return False
            self._pil_bio = bio
            self._pil_img = im
            self._pil_n_frames = n_frames
            self._pil_frame = 0
            self._render_pil_frame(0, schedule_next=not self._paused)
            return True
        except Exception as ex:
            Log.Error(ex)
            return False

    def _pil_frame_to_pixmap(self, im) -> QPixmap:
        im_rgba = im.convert("RGBA") if im.mode != "RGBA" else im
        w, h = im_rgba.width, im_rgba.height
        if sys.byteorder == "little":
            raw = im_rgba.tobytes("raw", "BGRA")
            qimg = QImage(raw, w, h, w * 4, QImage.Format_ARGB32).copy()
        else:
            raw = im_rgba.tobytes("raw", "RGBA")
            qimg = QImage(raw, w, h, w * 4, QImage.Format_RGBA8888).copy()
        return QPixmap.fromImage(qimg)

    def _render_pil_frame(self, idx: int, schedule_next: bool = True):
        if self._pil_img is None:
            return
        try:
            self._pil_img.seek(idx)
            self._pil_frame = idx
            pm = self._pil_frame_to_pixmap(self._pil_img)
            if not pm.isNull():
                self._pixmap = pm
            raw_dur = self._pil_img.info.get("duration", 100)
            try:
                dur = int(round(float(raw_dur)))
            except Exception:
                dur = 100
            if dur <= 0:
                dur = 100
            dur = max(16, dur)
            self.update()
            if schedule_next and not self._paused:
                self._pil_timer.start(dur)
        except Exception as ex:
            Log.Error(ex)

    def _next_pil_frame(self):
        if self._pil_img is None or self._pil_n_frames <= 1 or self._paused:
            return
        next_idx = (self._pil_frame + 1) % self._pil_n_frames
        self._render_pil_frame(next_idx, schedule_next=True)

    def SetPaused(self, paused: bool):
        self._paused = bool(paused)
        if self._movie is not None:
            if self._paused:
                if self._movie.state() == QMovie.Running:
                    self._movie.setPaused(True)
            else:
                if self._movie.state() == QMovie.NotRunning:
                    self._movie.start()
                elif self._movie.state() == QMovie.Paused:
                    self._movie.setPaused(False)
        elif self._pil_img is not None:
            if self._paused:
                if self._pil_timer.isActive():
                    self._pil_timer.stop()
            else:
                if not self._pil_timer.isActive():
                    self._pil_timer.start(16)

    def paint(self, painter: QPainter, option, widget=None):
        pm = self._movie.currentPixmap() if self._movie is not None else None
        if pm is None or pm.isNull():
            pm = self._pixmap
        if pm is not None and not pm.isNull() and self._w > 0 and self._h > 0:
            painter.drawPixmap(QRectF(0.0, 0.0, self._w, self._h), pm, QRectF(pm.rect()))


class Waifu2xToolView(QtWidgets.QWidget, Ui_Waifu2xTool, QtTaskBase):
    MAX_HISTORY = 20

    def __init__(self):
        super(self.__class__, self).__init__()
        Ui_Waifu2xTool.__init__(self)
        QtTaskBase.__init__(self)
        self.setupUi(self)
        self.bookId = ""
        self.epsId = 0
        self.curIndex = 0
        # self.resize(800, 900)
        self.checkBox.setChecked(True)
        from config.setting import Setting
        self._selectedModels = [Setting.LookModelName.value] if Setting.LookModelName.value else []
        self._UpdateModelButtonDisplay()

        # self.comboBox.setCurrentIndex(self.index)
        validator = QIntValidator(0, 9999999)
        self.heighEdit.setValidator(validator)
        self.widthEdit.setValidator(validator)
        exp = QDoubleValidator(0.1, 64, 1)
        exp.setNotation(QDoubleValidator.StandardNotation)
        self.scaleEdit.setValidator(exp)
        # self.setWindowFlags(Qt.FramelessWindowHint)

        self.setAcceptDrops(True)
        self.graphicsView.setFrameStyle(QFrame.NoFrame)
        self.graphicsView.setObjectName("graphicsView")
        self.graphicsView.setAcceptDrops(False)
        self.graphicsView.viewport().setAcceptDrops(False)
        # self.graphicsView.setBackgroundBrush(QColor(Qt.white))
        self.graphicsView.setCursor(Qt.OpenHandCursor)
        self.graphicsView.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.graphicsView.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.graphicsView.setRenderHints(QPainter.Antialiasing |
                                         QPainter.SmoothPixmapTransform)
        self.graphicsView.setCacheMode(QGraphicsView.CacheNone)
        self.graphicsView.setViewportUpdateMode(QGraphicsView.FullViewportUpdate)

        self.graphicsItem = Waifu2xGraphicsItem(self)
        self.graphicsItem.setFlags(QGraphicsItem.ItemIsFocusable |
                                   QGraphicsItem.ItemIsMovable)
        self.graphicsView.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self.CopyPicture)
        self.graphicsScene = QGraphicsScene(self)  # 场景
        self.graphicsView.setScene(self.graphicsScene)
        self.graphicsScene.addItem(self.graphicsItem)
        self.graphicsItem.setPos(QPointF(0, 0))
        self.graphicsView.setMinimumSize(10, 10)
        # self.pixMapData = None
        self.pixMap = QImage(Str.GetStr(Str.LoadingPicture))
        # self.graphicsItem.setPixmap(self.pixMap)
        # self.radioButton.setChecked(True)
        self.isStripModel = False

        # self.radioButton.installEventFilter(self)
        # self.radioButton_2.installEventFilter(self)
        # self.graphicsItem.installSceneEventFilter(self.graphicsItem)
        # self.graphicsView.installEventFilter(self)
        self.graphicsScene.installEventFilter(self)
        self.graphicsView.setWindowFlag(Qt.FramelessWindowHint)

        self._delta = 0.1
        self.scaleCnt = 0

        self.data = b""
        self.waifu2xData = b""
        self._curDisplayData = None
        self._curW = 0
        self._curH = 0
        self._curMat = ""
        self._curIsAnima = False
        self.backStatus = ""
        self._history = []
        self._historyNextId = 1
        self._sourceNextId = 1
        self._sourceKeyToId = {}
        self._curSourceId = 0
        self._activeHistoryId = 0
        self._lastSrEntryBySource = {}
        self._pendingConvertMeta = None
        self._convertQueue = deque()
        self._convertTotal = 0
        self._convertDone = 0
        self._convertSuccessCount = 0
        self._convertFailCount = 0
        self._convertBaseParams = {}
        self._convertSourceId = 0
        self._convertSourceData = b""
        self._isConverting = False

        self.historyCard.setVisible(False)
        self.historyList.currentItemChanged.connect(self._OnHistoryCurrentChanged)
        self.historyList.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.historyList.customContextMenuRequested.connect(self._OnHistoryContextMenu)
        self.historyList.installEventFilter(self)
        self.historyList.viewport().installEventFilter(self)
        self.clearHistoryButton.clicked.connect(self.ClearHistory)

        self.modelName.clicked.connect(self.OpenSrSelect)
        self.fmtComboBox.currentIndexChanged.connect(self.CheckStatus)

    def _UpdateModelButtonDisplay(self):
        from tools.sr_models import SrModelManager
        models = [m for m in getattr(self, "_selectedModels", []) if m]
        if not models:
            from config.setting import Setting
            if Setting.LookModelName.value:
                models = [Setting.LookModelName.value]
                self._selectedModels = models
        if len(models) <= 1:
            model_name = models[0] if models else ""
            SrModelManager.SetModelButtonText(self.modelName, model_name)
        else:
            summary = "已选 {} 个模型".format(len(models))
            self.modelName.setProperty("_srFullDisplayText", summary)
            self.modelName.setText(summary)
            lines = [
                "{}. {} ({})".format(i + 1, SrModelManager.GetDisplayName(m), m)
                for i, m in enumerate(models)
            ]
            self.modelName.setToolTip("\n".join(lines))

    def retranslateUi(self, SettingNew):
        Ui_Waifu2xTool.retranslateUi(self, SettingNew)
        if hasattr(self, "_selectedModels"):
            self._UpdateModelButtonDisplay()
        self._UpdateHistoryHeader()

    def OpenSrSelect(self):
        QtOwner().OpenSrSelectModelMulti(self._selectedModels, self.OpenSrSelectMultiBack)

    def OpenSrSelectBack(self, newModName):
        self.OpenSrSelectMultiBack([newModName] if newModName else [])

    def OpenSrSelectMultiBack(self, modelNames):
        cleaned = []
        seen = set()
        for m in modelNames or []:
            if m and m not in seen:
                seen.add(m)
                cleaned.append(m)
        if not cleaned:
            return
        self._selectedModels = cleaned
        self._UpdateModelButtonDisplay()
        self.CheckStatus()

    def CheckStatus(self):
        data = self.GetStatus()
        if self.backStatus != data:
            self.changeButton.setText(Str.GetStr(Str.Convert))
            self.changeButton.setEnabled(True)

    def _CancelPendingConvertQueue(self):
        self._convertQueue.clear()
        self._pendingConvertMeta = None
        self._convertTotal = 0
        self._convertDone = 0
        self._convertSuccessCount = 0
        self._convertFailCount = 0
        self._isConverting = False
        self.ClearConvert()

    def SwitchCurrent(self, **kwargs):
        data = kwargs.get("data")
        self.gpuLabel.setText(config.EncodeGpu)
        if data:
            self.data = data
            self.waifu2xData = None
            self.scaleCnt = 0
            self.tickLabel.setText("-")
            self._CancelPendingConvertQueue()
            if config.CanWaifu2x:
                self.modelName.setEnabled(True)
                self.changeButton.setEnabled(True)
            self.SetStatus(True)
            self.changeButton.setText(Str.GetStr(Str.Convert))
            self.backStatus = ""
            self.CheckScaleRadio()
            entry = self._RecordOriginalHistory(data)
            self._SelectHistoryEntry(entry.entry_id, preserve_view=False)
            return
        else:
            return

    def ShowImg(self, data, preserve_pos: bool = False):
        if not data:
            return

        old_state = self._CaptureViewState() if preserve_pos else None
        self.gpuLabel.setText(config.EncodeGpu)
        dpr = max(1.0, self.graphicsView.devicePixelRatioF())
        same_data = (data is self._curDisplayData)

        if not same_data:
            self._curDisplayData = data
            width, height, mat, isAnima = ToolUtil.GetPictureSize(data)
            if not isAnima:
                # 主线程兜底：对 Pillow 无法识别动图标志的格式（如 JXL 等），直接以 Qt 插件结果为准
                probe_buf = QBuffer()
                probe_buf.setData(QByteArray(data))
                if probe_buf.open(QIODevice.ReadOnly):
                    probe_reader = QImageReader(probe_buf)
                    if probe_reader.supportsAnimation() and probe_reader.imageCount() != 1:
                        isAnima = True
                    if (not width or not height) and probe_reader.size().isValid():
                        width = probe_reader.size().width()
                        height = probe_reader.size().height()
                    probe_buf.close()
            self._curW = width
            self._curH = height
            self._curMat = mat
            self._curIsAnima = isAnima

            self.pixMap = QImage()
            self.pixMap.loadFromData(data)
            if self.pixMap.isNull():
                self.pixMap = _decode_bytes_to_qimage(data)
            self.pixMap.setDevicePixelRatio(dpr)

            size = ToolUtil.GetDownloadSize(len(data))
            self.sizeLabel.setText(size)
            self.format.setText(mat)
            self.resolutionLabel.setText(str(width) + "x" + str(height))
        else:
            width = self._curW
            height = self._curH
            isAnima = self._curIsAnima
            self.pixMap.setDevicePixelRatio(dpr)

        srcW = width if width > 0 else self.pixMap.width()
        srcH = height if height > 0 else self.pixMap.height()

        viewW = max(1, self.graphicsView.viewport().width())
        viewH = max(1, self.graphicsView.viewport().height())
        scale = max(0.1, 1.0 + self.scaleCnt * 0.1)
        toW = max(1, int(viewW * scale))
        toH = max(1, int(viewH * scale))

        if srcW > 0 and srcH > 0:
            ratio = min(toW / srcW, toH / srcH)
            dispW = max(1, int(round(srcW * ratio)))
            dispH = max(1, int(round(srcH * ratio)))
        else:
            dispW, dispH = toW, toH

        self.graphicsScene.setSceneRect(0, 0, max(viewW, dispW), max(viewH, dispH))
        if old_state is not None:
            self._ApplyPreservedViewState(old_state, dispW, dispH, viewW, viewH)
        else:
            pos = QPointF(max(0.0, (viewW - dispW) / 2.0), max(0.0, (viewH - dispH) / 2.0))
            self.graphicsItem.setPos(pos)
            self.graphicsView.horizontalScrollBar().setValue(0)
            self.graphicsView.verticalScrollBar().setValue(0)

        if isAnima:
            if same_data and self.graphicsItem.IsAnimatedActive():
                self.graphicsItem.SetDisplaySize(dispW, dispH, dpr)
            else:
                fallback_pm = QPixmap.fromImage(self.pixMap) if not self.pixMap.isNull() else QPixmap()
                self.graphicsItem.SetPaused(not self.isVisible())
                self.graphicsItem.SetAnimationData(data, srcW, srcH, dispW, dispH, dpr, fallback_pixmap=fallback_pm)
        else:
            data2 = QPixmap.fromImage(self.pixMap)
            data2.setDevicePixelRatio(dpr)
            newData = data2.scaled(int(round(dispW * dpr)), int(round(dispH * dpr)), Qt.KeepAspectRatio, Qt.SmoothTransformation)
            newData.setDevicePixelRatio(dpr)
            self.graphicsItem.SetStaticPixmap(newData, dispW, dispH)

        self.CheckScaleRadio()
        self.graphicsView.update()

    # def ScalePicture(self, data):
    #
    #     radio = data.devicePixelRatio()
    #     toW, toH = QtFileData.GetReadScale(self.qtTool.stripModel, self.scaleCnt, self.width(), self.height(), False)
    #     data2 = QPixmap(data)
    #     newData = data2.scaled(toW * radio, toH * radio, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    #     label.setPos(pos)
    #     # print("set index, {}".format(index))
    #     label.setPixmap(newData)

        # rect = QRectF(self.graphicsItem.pos(), QSizeF(
        #     self.pixMap.size()))
        # unity = self.graphicsView.transform().mapRect(QRectF(0, 0, 1, 1))
        # width = unity.width()
        # height = unity.height()
        # if width <= 0 or height <= 0:
        #     return
        # self.graphicsView.scale(1 / width, 1 / height)
        # viewRect = self.graphicsView.viewport().rect()
        # sceneRect = self.graphicsView.transform().mapRect(rect)
        # if sceneRect.width() <= 0 or sceneRect.height() <= 0:
        #     return
        # x_ratio = viewRect.width() / sceneRect.width()
        # y_ratio = viewRect.height() / sceneRect.height()
        # x_ratio = y_ratio = min(x_ratio, y_ratio)
        #
        # self.graphicsView.scale(x_ratio, y_ratio)
        # # if self.readImg.isStripModel:
        # #     height2 = self.pixMap.size().height() / 2
        # #     height3 = self.graphicsView.size().height()/2
        # #     height3 = height3/x_ratio
        # #     p = self.graphicsItem.pos()
        # #     self.graphicsItem.setPos(p.x(), p.y()+height2-height3)
        # self.graphicsView.centerOn(rect.center())
        #
        # for _ in range(abs(self.scaleCnt)):
        #     if self.scaleCnt > 0:
        #         self.graphicsView.scale(1.1, 1.1)
        #     else:
        #         self.graphicsView.scale(1/1.1, 1/1.1)

    def keyReleaseEvent(self, ev):
        if ev.key() == Qt.Key_Escape:
            # self.hide()
            ev.ignore()
            return
        if ev.key() == Qt.Key_Plus or ev.key() == Qt.Key_Equal:
            self.zoomIn()
            return
        if ev.key() == Qt.Key_Minus:
            self.zoomOut()
            return
        focus_widget = QApplication.focusWidget()
        in_history = (
            focus_widget is self.historyList
            or (focus_widget is not None and self.historyList.isAncestorOf(focus_widget))
        )
        if not in_history and not isinstance(focus_widget, QtWidgets.QLineEdit):
            if ev.key() == Qt.Key_Left and len(self._history) >= 2:
                self._StepHistory(-1)
                return
            if ev.key() == Qt.Key_Right and len(self._history) >= 2:
                self._StepHistory(1)
                return
        super(self.__class__, self).keyReleaseEvent(ev)

    def resizeEvent(self, event) -> None:
        super(self.__class__, self).resizeEvent(event)
        self.CheckShowImg(preserve_pos=True)

    def showEvent(self, event) -> None:
        super(self.__class__, self).showEvent(event)
        self.graphicsItem.SetPaused(False)

    def hideEvent(self, event) -> None:
        super(self.__class__, self).hideEvent(event)
        self.graphicsItem.SetPaused(True)

    def closeEvent(self, event) -> None:
        self.graphicsItem.ClearAnimation()
        super(self.__class__, self).closeEvent(event)

    def eventFilter(self, obj, ev):
        history_list = getattr(self, "historyList", None)
        if history_list is not None:
            if obj is history_list:
                if ev.type() == QEvent.Type.KeyPress and len(self._history) >= 2:
                    if ev.key() == Qt.Key_Left:
                        self._StepHistory(-1)
                        return True
                    if ev.key() == Qt.Key_Right:
                        self._StepHistory(1)
                        return True
                return False
            if obj is history_list.viewport():
                if ev.type() == QEvent.Type.Wheel:
                    delta = ev.angleDelta().y() or ev.angleDelta().x()
                    if delta:
                        bar = history_list.horizontalScrollBar()
                        bar.setValue(bar.value() - delta)
                        return True
                return False
        if ev.type() == QEvent.KeyPress:

            return True
        elif ev.type() == QEvent.GraphicsSceneMousePress:
            if ev.button() == Qt.ForwardButton:
                return True
            elif ev.button() == Qt.BackButton:
                return True
            return False
        elif ev.type() == QEvent.GraphicsSceneMouseRelease:
            if ev.button() == Qt.ForwardButton:
                return True
            elif ev.button() == Qt.BackButton:
                return True
            return False
        else:
            return super(self.__class__, self).eventFilter(obj, ev)

    def mousePressEvent(self, event: QMouseEvent):
        if event.button() == Qt.ForwardButton:
            # QtOwner().SwitchWidgetNext()
            event.ignore()
        elif event.button() == Qt.BackButton:
            event.ignore()
            # QtOwner().SwitchWidgetLast()
        return super(self.__class__, self).mousePressEvent(event)

    def wheelEvent(self, event):
        if (QApplication.keyboardModifiers() == Qt.ControlModifier):
            if event.angleDelta().y() < 0:
                self.zoomOut()
                # self.Scale(1/1.1)
            #     self.qtTool.zoomSlider.setValue(self.qtTool.zoomSlider.value() - 10)
            else:
                self.zoomIn()
                # self.frame.scaleCnt += 1
                # self.Scale(1.1)
            #     self.qtTool.zoomSlider.setValue(self.qtTool.zoomSlider.value() + 10)
            # print("scale:{}".format(self.frame.scaleCnt))
            return
        # if event.angleDelta().y() > 0:
        #     self.zoomIn()
        # else:
        #     self.zoomOut()

    def zoomIn(self):
        """放大"""
        self.zoom(1.1)

    def zoomOut(self):
        """缩小"""
        self.zoom(1/1.1)

    def zoom(self, factor):
        """缩放
        :param factor: 缩放的比例因子
        """
        # _factor = self.graphicsView.transform().scale(
        #     factor, factor).mapRect(QRectF(0, 0, 1, 1)).width()
        # if _factor < 0.07 or _factor > 100:
        #     # 防止过大过小
        #     return
        if factor >= 1:
            self.scaleCnt += 1
        else:
            self.scaleCnt = max(-9, self.scaleCnt - 1)
        self.CheckShowImg(preserve_pos=True)
        # self.graphicsView.scale(factor, factor)

    def CopyPicture(self):
        clipboard = QApplication.clipboard()
        clipboard.setImage(self.pixMap)
        QtOwner().ShowMsg(Str.GetStr(Str.CopySuc))
        return

    def ReduceScalePic(self):
        self.zoom(1/1.1)
        return

    def AddScalePic(self):
        self.zoom(1.1)
        return


    def _hasSupportedDropData(self, mimeData) -> bool:
        if mimeData is None:
            return False
        if mimeData.hasUrls():
            for url in mimeData.urls():
                if url.isLocalFile() and os.path.isfile(url.toLocalFile()):
                    return True
        if mimeData.hasImage():
            return True
        return False

    def dragEnterEvent(self, event):
        if self._hasSupportedDropData(event.mimeData()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event):
        if self._hasSupportedDropData(event.mimeData()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event):
        mimeData = event.mimeData()
        try:
            if mimeData.hasUrls():
                for url in mimeData.urls():
                    if url.isLocalFile():
                        path = url.toLocalFile()
                        if os.path.isfile(path):
                            self.LoadPictureFile(path)
                            event.acceptProposedAction()
                            return
            if mimeData.hasImage():
                imgData = mimeData.imageData()
                if isinstance(imgData, QPixmap):
                    qimg = imgData.toImage()
                elif isinstance(imgData, QImage):
                    qimg = imgData
                else:
                    qimg = QImage()
                if not qimg.isNull():
                    ba = QByteArray()
                    buf = QBuffer(ba)
                    buf.open(QIODevice.WriteOnly)
                    qimg.save(buf, "PNG")
                    buf.close()
                    self.LoadPictureData(bytes(ba.data()))
                    event.acceptProposedAction()
                    return
        except Exception as ex:
            Log.Error(ex)
        event.ignore()

    def LoadPictureData(self, data: bytes) -> bool:
        try:
            if not data:
                return False
            data2 = ToolUtil.GetCanUseData(data)
            width, height, mat, isAnima = ToolUtil.GetPictureSize(data2)
            if not width or not height:
                QtOwner().ShowError(Str.GetStr(Str.NotSupportFmt))
                return False
            self.data = data2
            self.waifu2xData = None
            self.scaleCnt = 0
            self.tickLabel.setText("-")
            self._CancelPendingConvertQueue()
            self.SetStatus(True)
            self.modelName.setEnabled(bool(config.CanWaifu2x))
            self.backStatus = ""
            entry = self._RecordOriginalHistory(data2)
            self._SelectHistoryEntry(entry.entry_id, preserve_view=False)
            return True
        except Exception as ex:
            Log.Error(ex)
        return False

    def LoadPictureFile(self, filePath: str) -> bool:
        try:
            if filePath and os.path.isfile(filePath):
                with open(filePath, "rb") as f:
                    data = f.read()
                return self.LoadPictureData(data)
        except Exception as ex:
            Log.Error(ex)
        return False

    def OpenPicture(self):
        try:
            filename = QFileDialog.getOpenFileName(self, "Open Image", ".", "Image Files(*)")
            if filename and len(filename) >= 1:
                self.LoadPictureFile(filename[0])
        except Exception as ex:
            Log.Error(ex)
        return

    def StartWaifu2x(self):
        if not self.data:
            return
        if not config.CanWaifu2x or getattr(self, "_isConverting", False):
            return
        from tools.sr_models import SrModelManager
        if self.fmtComboBox.currentIndex() == 0:
            fmt = ""
        else:
            fmt = str(self.fmtComboBox.currentText()).lower()

        selectedModels = [m for m in self._selectedModels if m]
        if not selectedModels:
            fallback = self.modelName.toolTip()
            if fallback:
                selectedModels = [fallback]
        if not selectedModels:
            QtOwner().ShowError(Str.GetStr(Str.Error))
            return

        useTta = self.ttaModel.isChecked()
        validJobs = []
        invalidErrors = []
        for baseModelName in selectedModels:
            modelEnum, errMsg = SrModelManager.ValidateModelForRun(baseModelName, tta=useTta)
            if errMsg or modelEnum <= 0:
                invalidErrors.append(errMsg or "模型不可用：{}".format(baseModelName))
            else:
                modelNameFull = baseModelName + ("_TTA" if useTta else "")
                validJobs.append((modelNameFull, modelEnum))

        if not validJobs:
            QtOwner().ShowError(invalidErrors[0] if invalidErrors else Str.GetStr(Str.Error))
            return
        if invalidErrors:
            QtOwner().ShowError("已跳过 {} 个不可用模型：{}".format(len(invalidErrors), invalidErrors[0]))

        baseParams = {"format": fmt}
        try:
            if self.scaleRadio.isChecked():
                scaleVal = round(float(self.scaleEdit.text().strip()), 1)
                if scaleVal <= 0:
                    raise ValueError("scale <= 0")
                baseParams['scale'] = scaleVal
                paramSummary = "{}x".format(scaleVal)
            else:
                widthVal = int(self.widthEdit.text().strip())
                heightVal = int(self.heighEdit.text().strip())
                if widthVal <= 0 or heightVal <= 0:
                    raise ValueError("width/height <= 0")
                baseParams['width'] = widthVal
                baseParams['high'] = heightVal
                paramSummary = "{}x{}".format(widthVal, heightVal)
        except (ValueError, TypeError):
            QtOwner().ShowError(Str.GetStr(Str.Error))
            return

        if self._curSourceId <= 0:
            self._RecordOriginalHistory(self.data)

        self._convertQueue = deque(validJobs)
        self._convertTotal = len(validJobs)
        self._convertDone = 0
        self._convertSuccessCount = 0
        self._convertFailCount = 0
        self._convertBaseParams = baseParams
        self._convertParamSummary = paramSummary
        self._convertSourceId = self._curSourceId
        self._convertSourceData = self.data

        self._isConverting = True
        self.backStatus = self.GetStatus()
        self.modelName.setEnabled(False)
        self.SetStatus(False)
        self.changeButton.setEnabled(False)
        self._RunNextQueuedConvert()
        return

    def _RunNextQueuedConvert(self):
        if not self._convertQueue:
            self._FinishConvertQueue()
            return
        modelNameFull, modelEnum = self._convertQueue.popleft()
        model = dict(self._convertBaseParams)
        model["model"] = modelEnum
        model["model_name"] = modelNameFull
        self._pendingConvertMeta = {
            "source_id": self._convertSourceId,
            "source_data": self._convertSourceData,
            "model_name": modelNameFull,
            "param_summary": getattr(self, "_convertParamSummary", ""),
        }
        if self._convertTotal > 1:
            self.changeButton.setText("{} ({}/{})".format(
                Str.GetStr(Str.Converting), self._convertDone + 1, self._convertTotal
            ))
        else:
            self.changeButton.setText(Str.GetStr(Str.Converting))
        self.AddConvertTask("", self._convertSourceData, model, self.AddConvertBack)

    def _FinishConvertQueue(self):
        total = self._convertTotal
        succ = self._convertSuccessCount
        fail = self._convertFailCount
        self._isConverting = False
        self._pendingConvertMeta = None
        self._convertTotal = 0
        self._convertDone = 0
        self._convertSuccessCount = 0
        self._convertFailCount = 0
        self.SetStatus(True)
        self.modelName.setEnabled(bool(config.CanWaifu2x))
        if succ > 0:
            self.changeButton.setText(Str.GetStr(Str.ConvertSuccess))
            self.changeButton.setEnabled(False)
            if total > 1 and fail > 0:
                QtOwner().ShowError("已完成 {}/{} 个模型超分（{} 个失败）".format(succ, total, fail))
        else:
            self.backStatus = ""
            self.changeButton.setEnabled(bool(config.CanWaifu2x))
            self.changeButton.setText(Str.GetStr(Str.Convert))

    def AddConvertBack(self, data, waifuId, backParam, tick, modelIndex=0):
        meta = self._pendingConvertMeta or {}
        self._pendingConvertMeta = None
        if data:
            self._convertSuccessCount += 1
            self.waifu2xData = data
            entry = self._RecordSrHistory(
                data=data,
                source_id=meta.get("source_id", self._curSourceId),
                source_data=meta.get("source_data", self.data),
                model_name=meta.get("model_name", self._selectedModels[0] if self._selectedModels else ""),
                param_summary=meta.get("param_summary", ""),
                tick=tick,
                actual_model_index=int(modelIndex or 0),
            )
            self._lastSrEntryBySource[entry.source_id] = entry.entry_id
            self._SelectHistoryEntry(entry.entry_id, preserve_view=True)
        else:
            self._convertFailCount += 1
            if self._convertTotal <= 1:
                QtOwner().ShowError(Str.GetStr(waifuId) if waifuId else Str.GetStr(Str.Error))

        self._convertDone += 1
        if self._convertQueue:
            self._RunNextQueuedConvert()
        else:
            self._FinishConvertQueue()
        return

    def _GetActiveHistoryEntry(self):
        for entry in self._history:
            if entry.entry_id == self._activeHistoryId:
                return entry
        return None

    def _GetActiveImageData(self) -> bytes:
        entry = self._GetActiveHistoryEntry()
        if entry is not None and entry.data:
            return entry.data
        if self.checkBox.isChecked() and self.waifu2xData:
            return self.waifu2xData
        return self.data

    def _UpdateHistoryHeader(self):
        if not hasattr(self, "historyTitleLabel") or not hasattr(self, "_history"):
            return
        count = len(self._history)
        self.historyTitleLabel.setText("对比历史 ({})".format(count) if count > 0 else "对比历史")
        self.historyCard.setVisible(count > 0)

    def _FormatHistoryItemText(self, entry: Waifu2xHistoryEntry) -> str:
        if entry.is_original:
            line1 = "原图"
            line2 = "{}×{}".format(entry.width, entry.height) if entry.width and entry.height else entry.fmt.upper()
        else:
            line1 = entry.display_name
            if len(line1) > 18:
                line1 = line1[:17] + "…"
            parts = []
            if entry.param_summary:
                parts.append(entry.param_summary)
            if entry.tick > 0:
                parts.append("{}s".format(round(entry.tick, 2)))
            line2 = " · ".join(parts) if parts else "{}×{}".format(entry.width, entry.height)
        return "{}\n{}".format(line1, line2)

    def _FormatHistoryItemTooltip(self, entry: Waifu2xHistoryEntry) -> str:
        size_str = ToolUtil.GetDownloadSize(entry.size_bytes)
        res_str = "{}×{}".format(entry.width, entry.height) if entry.width and entry.height else "-"
        if entry.is_original:
            return "原图\n分辨率：{}\n格式：{}\n大小：{}".format(res_str, entry.fmt.upper(), size_str)
        actual_line = ""
        if entry.actual_model_name and entry.actual_model_name.upper() != (entry.model_name or "").upper():
            actual_line = "\n实际模型：{} ({})".format(entry.actual_display_name or entry.actual_model_name, entry.actual_model_name)
        elif entry.actual_model_index > 0:
            actual_line = "\n模型索引：{}".format(entry.actual_model_index)
        return "{}\n模型：{}\n参数：{}\n分辨率：{}\n格式：{} | 大小：{}\n耗时：{}s{}".format(
            entry.display_name,
            entry.model_name,
            entry.param_summary or "-",
            res_str,
            entry.fmt.upper(),
            size_str,
            round(entry.tick, 3),
            actual_line,
        )

    def _UpdateSrModelInfoLabel(self, entry):
        if not hasattr(self, "srModelLabel"):
            return
        if entry is None or entry.is_original:
            self.srModelLabel.setText("-")
            self.srModelLabel.setToolTip("")
            return
        actual_name = entry.actual_model_name or entry.model_name
        actual_disp = entry.actual_display_name or entry.display_name or actual_name
        if entry.actual_model_name and entry.model_name and entry.actual_model_name.upper() != entry.model_name.upper():
            # 自动路由模型：同时展示实际执行的子模型名与路由来源
            self.srModelLabel.setText("{} ({})".format(actual_disp, entry.display_name))
            tip = "实际模型：{} ({})\n选择模型：{} ({})".format(
                actual_disp, entry.actual_model_name, entry.display_name, entry.model_name
            )
        else:
            self.srModelLabel.setText(actual_disp or "-")
            tip = actual_name or ""
        if entry.actual_model_index > 0:
            tip = "{}\nmodelIndex: {}".format(tip, entry.actual_model_index) if tip else "modelIndex: {}".format(entry.actual_model_index)
        self.srModelLabel.setToolTip(tip)

    def _AddHistoryListItem(self, entry: Waifu2xHistoryEntry):
        item = QListWidgetItem(entry.thumb, self._FormatHistoryItemText(entry))
        item.setData(Qt.ItemDataRole.UserRole, entry.entry_id)
        item.setToolTip(self._FormatHistoryItemTooltip(entry))
        item.setSizeHint(QSize(196, 66))
        self.historyList.addItem(item)
        self.historyList.scrollToItem(item)

    def _TrimHistoryIfNeeded(self):
        while len(self._history) > self.MAX_HISTORY:
            # 优先淘汰最旧的非当前选中、非当前原图的记录
            victim_idx = -1
            for i, e in enumerate(self._history):
                if e.entry_id == self._activeHistoryId:
                    continue
                if e.is_original and e.source_id == self._curSourceId:
                    continue
                victim_idx = i
                break
            if victim_idx < 0:
                victim_idx = 0
            removed = self._history.pop(victim_idx)
            self._RemoveHistoryListItemById(removed.entry_id)
            if self._lastSrEntryBySource.get(removed.source_id) == removed.entry_id:
                self._lastSrEntryBySource.pop(removed.source_id, None)

    def _RemoveHistoryListItemById(self, entry_id: int):
        for row in range(self.historyList.count()):
            item = self.historyList.item(row)
            if item is not None and item.data(Qt.ItemDataRole.UserRole) == entry_id:
                self.historyList.takeItem(row)
                break

    def _RecordOriginalHistory(self, data: bytes) -> Waifu2xHistoryEntry:
        digest = hashlib.blake2b(data, digest_size=8).digest()
        source_id = self._sourceKeyToId.get(digest)
        if source_id is not None:
            for existing in self._history:
                if existing.source_id == source_id and existing.is_original:
                    self._curSourceId = source_id
                    return existing
        else:
            source_id = self._sourceNextId
            self._sourceNextId += 1
            self._sourceKeyToId[digest] = source_id

        self._curSourceId = source_id
        w, h, fmt, _ = ToolUtil.GetPictureSize(data)
        entry = Waifu2xHistoryEntry(
            entry_id=self._historyNextId,
            source_id=source_id,
            is_original=True,
            data=data,
            source_data=data,
            model_name="",
            display_name="原图",
            param_summary="",
            tick=0.0,
            width=w,
            height=h,
            fmt=fmt,
            size_bytes=len(data),
            thumb=_make_history_thumb(data),
        )
        self._historyNextId += 1
        self._history.append(entry)
        self._AddHistoryListItem(entry)
        self._TrimHistoryIfNeeded()
        self._UpdateHistoryHeader()
        return entry

    def _RecordSrHistory(
        self,
        data: bytes,
        source_id: int,
        source_data: bytes,
        model_name: str,
        param_summary: str,
        tick: float,
        actual_model_index: int = 0,
    ) -> Waifu2xHistoryEntry:
        from tools.sr_models import SrModelManager
        w, h, fmt, _ = ToolUtil.GetPictureSize(data)
        actual_name = SrModelManager.GetModelNameByIndex(actual_model_index) if actual_model_index > 0 else ""
        if not actual_name:
            actual_name = model_name
        actual_disp = SrModelManager.GetDisplayName(actual_name) if actual_name else ""
        entry = Waifu2xHistoryEntry(
            entry_id=self._historyNextId,
            source_id=source_id,
            is_original=False,
            data=data,
            source_data=source_data,
            model_name=model_name,
            display_name=SrModelManager.GetDisplayName(model_name) or model_name,
            param_summary=param_summary,
            tick=float(tick or 0.0),
            width=w,
            height=h,
            fmt=fmt,
            size_bytes=len(data),
            thumb=_make_history_thumb(data),
            actual_model_index=int(actual_model_index or 0),
            actual_model_name=actual_name,
            actual_display_name=actual_disp,
        )
        self._historyNextId += 1
        self._history.append(entry)
        self._AddHistoryListItem(entry)
        self._TrimHistoryIfNeeded()
        self._UpdateHistoryHeader()
        return entry

    def _CaptureViewState(self):
        if self._curDisplayData is None:
            return None
        rect = self.graphicsItem.boundingRect()
        old_w = float(rect.width())
        old_h = float(rect.height())
        if old_w <= 0.0 or old_h <= 0.0:
            return None
        view_w = max(1, self.graphicsView.viewport().width())
        view_h = max(1, self.graphicsView.viewport().height())
        hbar = self.graphicsView.horizontalScrollBar()
        vbar = self.graphicsView.verticalScrollBar()
        hx = (hbar.value() / hbar.maximum()) if hbar.maximum() > 0 else None
        hy = (vbar.value() / vbar.maximum()) if vbar.maximum() > 0 else None
        old_pos = QPointF(self.graphicsItem.pos())
        vp_center_x = hbar.value() + view_w / 2.0
        vp_center_y = vbar.value() + view_h / 2.0
        return {
            "pos": old_pos,
            "w": old_w,
            "h": old_h,
            "view_w": view_w,
            "view_h": view_h,
            "hbar_val": hbar.value(),
            "vbar_val": vbar.value(),
            "hx": hx,
            "hy": hy,
            "u": (vp_center_x - old_pos.x()) / old_w,
            "v": (vp_center_y - old_pos.y()) / old_h,
        }

    def _ApplyPreservedViewState(self, state, disp_w: float, disp_h: float, view_w: int, view_h: int):
        hbar = self.graphicsView.horizontalScrollBar()
        vbar = self.graphicsView.verticalScrollBar()
        same_dims = (
            abs(disp_w - state["w"]) < 0.5
            and abs(disp_h - state["h"]) < 0.5
            and view_w == state["view_w"]
            and view_h == state["view_h"]
        )
        if same_dims:
            if hbar.maximum() > 0:
                hbar.setValue(min(hbar.maximum(), max(hbar.minimum(), state["hbar_val"])))
            else:
                hbar.setValue(0)
            if vbar.maximum() > 0:
                vbar.setValue(min(vbar.maximum(), max(vbar.minimum(), state["vbar_val"])))
            else:
                vbar.setValue(0)
            self.graphicsItem.setPos(state["pos"])
            return

        if state["hx"] is not None and hbar.maximum() > 0:
            hbar.setValue(int(round(state["hx"] * hbar.maximum())))
        else:
            hbar.setValue(0)
        if state["hy"] is not None and vbar.maximum() > 0:
            vbar.setValue(int(round(state["hy"] * vbar.maximum())))
        else:
            vbar.setValue(0)

        new_center_x = hbar.value() + view_w / 2.0
        new_center_y = vbar.value() + view_h / 2.0
        self.graphicsItem.setPos(QPointF(
            new_center_x - state["u"] * disp_w,
            new_center_y - state["v"] * disp_h,
        ))

    def _FindHistoryRowById(self, entry_id: int) -> int:
        for row in range(self.historyList.count()):
            item = self.historyList.item(row)
            if item is not None and item.data(Qt.ItemDataRole.UserRole) == entry_id:
                return row
        return -1

    def _SelectHistoryEntry(self, entry_id: int, preserve_view: bool = True):
        target = None
        for e in self._history:
            if e.entry_id == entry_id:
                target = e
                break
        if target is None:
            return

        same_source = (target.source_id == self._curSourceId)
        keep_view = bool(preserve_view and same_source)

        if not same_source:
            self._curSourceId = target.source_id
            self.data = target.source_data
            self.scaleCnt = 0
            self.backStatus = ""

        self._activeHistoryId = target.entry_id
        row = self._FindHistoryRowById(target.entry_id)
        if row >= 0:
            with QSignalBlocker(self.historyList):
                self.historyList.setCurrentRow(row)
                self.historyList.scrollToItem(self.historyList.item(row))

        with QSignalBlocker(self.checkBox):
            if target.is_original:
                self.checkBox.setChecked(False)
                self.tickLabel.setText("-")
            else:
                self.waifu2xData = target.data
                self._lastSrEntryBySource[target.source_id] = target.entry_id
                self.checkBox.setChecked(True)
                self.tickLabel.setText(str(round(target.tick, 3)) + "s")
        self._UpdateSrModelInfoLabel(target)

        self.ShowImg(target.data, preserve_pos=keep_view)

    def _OnHistoryCurrentChanged(self, current, previous):
        if current is None:
            return
        entry_id = current.data(Qt.ItemDataRole.UserRole)
        if entry_id and entry_id != self._activeHistoryId:
            self._SelectHistoryEntry(entry_id, preserve_view=True)

    def _StepHistory(self, delta: int):
        count = self.historyList.count()
        if count < 2:
            return
        cur_row = self.historyList.currentRow()
        if cur_row < 0:
            cur_row = 0
        next_row = (cur_row + delta) % count
        item = self.historyList.item(next_row)
        if item is not None:
            self._SelectHistoryEntry(item.data(Qt.ItemDataRole.UserRole), preserve_view=True)

    def _OnHistoryContextMenu(self, pos):
        item = self.historyList.itemAt(pos)
        if item is None:
            return
        entry_id = item.data(Qt.ItemDataRole.UserRole)
        menu = QMenu(self)
        delete_action = menu.addAction("删除此项")
        clear_action = menu.addAction("清空超分历史")
        action = menu.exec(self.historyList.mapToGlobal(pos))
        if action == delete_action:
            self.RemoveHistoryEntry(entry_id)
        elif action == clear_action:
            self.ClearHistory()

    def RemoveHistoryEntry(self, entry_id: int):
        idx = next((i for i, e in enumerate(self._history) if e.entry_id == entry_id), -1)
        if idx < 0:
            return
        removed = self._history.pop(idx)
        self._RemoveHistoryListItemById(entry_id)
        if self._lastSrEntryBySource.get(removed.source_id) == entry_id:
            fallback_sr = next(
                (e.entry_id for e in reversed(self._history) if e.source_id == removed.source_id and not e.is_original),
                None,
            )
            if fallback_sr is not None:
                self._lastSrEntryBySource[removed.source_id] = fallback_sr
            else:
                self._lastSrEntryBySource.pop(removed.source_id, None)

        if self._activeHistoryId == entry_id:
            self._activeHistoryId = 0
            if self._history:
                next_entry = self._history[min(idx, len(self._history) - 1)]
                self._SelectHistoryEntry(next_entry.entry_id, preserve_view=True)
            else:
                self.waifu2xData = None
                self.tickLabel.setText("-")
                self._UpdateSrModelInfoLabel(None)
        self._UpdateHistoryHeader()

    def ClearHistory(self):
        keep_orig = None
        if self.data:
            for e in self._history:
                if e.source_id == self._curSourceId and e.is_original:
                    keep_orig = e
                    break
        with QSignalBlocker(self.historyList):
            self.historyList.clear()
        self._history.clear()
        self._lastSrEntryBySource.clear()
        self._sourceKeyToId.clear()
        self.waifu2xData = None
        self.backStatus = ""
        if keep_orig is not None:
            digest = hashlib.blake2b(keep_orig.data, digest_size=8).digest()
            self._sourceKeyToId[digest] = keep_orig.source_id
            self._history.append(keep_orig)
            self._AddHistoryListItem(keep_orig)
            self._SelectHistoryEntry(keep_orig.entry_id, preserve_view=True)
        else:
            self._activeHistoryId = 0
            self.tickLabel.setText("-")
            self._UpdateSrModelInfoLabel(None)
        self._UpdateHistoryHeader()
        self.CheckScaleRadio()

    def SavePicture(self):
        data = self._GetActiveImageData()
        if not data:
            return
        try:
            today = time.strftime("%Y%m%d%H%M%S", time.localtime(time.time()))
            filepath = QFileDialog.getSaveFileName(self, Str.GetStr(Str.Save), "{}.{}".format(today, self.format.text()))
            if filepath and len(filepath) >= 1:
                name = filepath[0]
                if not name:
                    return
                f = open(name, "wb")
                f.write(data)
                f.close()
        except Exception as es:
            Log.Error(es)
        return

    def SwithPicture(self):
        if self.checkBox.isChecked():
            sr_id = self._lastSrEntryBySource.get(self._curSourceId)
            if sr_id is not None and any(e.entry_id == sr_id for e in self._history):
                self._SelectHistoryEntry(sr_id, preserve_view=True)
                return
            if self.waifu2xData:
                self.ShowImg(self.waifu2xData, preserve_pos=True)
                return
        orig = next((e for e in self._history if e.source_id == self._curSourceId and e.is_original), None)
        if orig is not None:
            self._SelectHistoryEntry(orig.entry_id, preserve_view=True)
        elif self.data:
            self.ShowImg(self.data, preserve_pos=True)
        return

    def CheckShowImg(self, preserve_pos: bool = False):
        data = self._GetActiveImageData()
        if data:
            self.ShowImg(data, preserve_pos=preserve_pos)
        return

    # def ChangeModel(self, index):
    #     if self.comboBox.currentIndex() == self.index:
    #         return
    #     # self.index = self.comboBox.currentIndex()
    #     self.changeButton.setText(Str.GetStr(Str.Convert))
    #     self.changeButton.setEnabled(True)
    #     return

    def GetStatus(self):
        data = \
            str(self.buttonGroup_2.checkedId()) + \
            str(self.scaleEdit.text()) + \
            str(self.heighEdit.text()) + \
            str(int(self.ttaModel.isChecked())) + \
            str(self.widthEdit.text()) + \
            ",".join(getattr(self, "_selectedModels", [])) + str(self.fmtComboBox.currentText())
        return data

    def SetStatus(self, status):
        self.scaleRadio.setEnabled(status)
        self.heighRadio.setEnabled(status)
        self.scaleEdit.setEnabled(status)
        self.widthEdit.setEnabled(status)
        self.heighEdit.setEnabled(status)
        self.fmtComboBox.setEnabled(status)
        # self.noiseCombox.setEnabled(status)
        # self.radioButton_4.setEnabled(status)
        # self.radioButton_5.setEnabled(status)
        # self.radioButton_6.setEnabled(status)
        # self.radioButton_7.setEnabled(status)
        # self.radioButton_8.setEnabled(status)
        # self.ttaModel.setEnabled(status)
        self.CheckScaleRadio()

    def SetEnable(self):
        self.SetStatus(True)

    def SetDisEnable(self):
        self.SetStatus(False)

    def CheckScaleRadio(self):
        if self.scaleRadio.isChecked() and self.scaleRadio.isEnabled():
            self.scaleEdit.setEnabled(True)
            self.widthEdit.setEnabled(False)
            self.heighEdit.setEnabled(False)
        elif self.heighRadio.isChecked() and self.heighRadio.isEnabled():
            self.scaleEdit.setEnabled(False)
            self.widthEdit.setEnabled(True)
            self.heighEdit.setEnabled(True)
        if not config.CanWaifu2x or getattr(self, "_isConverting", False):
            self.changeButton.setEnabled(False)
            return
        data = self.GetStatus()
        if self.backStatus != data:
            self.changeButton.setEnabled(True)
            self.changeButton.setText(Str.GetStr(Str.Convert))
        else:
            self.changeButton.setEnabled(False)
            self.changeButton.setText(Str.GetStr(Str.Convert))

    def SetHead(self):
        data = self._GetActiveImageData()
        if not data:
            return
        QtOwner().owner.navigationWidget.SetPicture(data)
        QtOwner().ShowMsg(Str.GetStr(Str.HeadUpload))
        # QtImgMgr().SetHeadStatus(not self.isHeadUp)