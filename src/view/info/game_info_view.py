import json

from PySide6 import QtCore, QtGui, QtWidgets
from PySide6.QtCore import QEvent, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QGraphicsDropShadowEffect,
    QLabel,
    QListView,
    QListWidgetItem,
    QScroller,
)

from config.setting import Setting
from interface.ui_game_info import Ui_GameInfo
from qt_owner import QtOwner
from server import Log, Status, ToolUtil, config, req
from task.qt_task import QtTaskBase
from tools.str import Str
from tools.svg_icon import RenderSvgIcon


class GameScreenshotCard(QLabel):
    """Rounded, HiDPI-crisp screenshot preview tile for GameInfoView."""

    PORTRAIT_HEIGHT = 310
    LANDSCAPE_HEIGHT = 250
    PLACEHOLDER_SIZE = QSize(184, 310)

    def __init__(self, placeholderText: str = "", parent=None):
        super().__init__(parent)
        self._rawPixmap = None
        self._statusText = placeholderText
        self._hovered = False
        self._cornerRadius = 10.0
        self.setCursor(Qt.PointingHandCursor)
        self.setAlignment(Qt.AlignCenter)
        self.setAttribute(Qt.WA_Hover, True)
        self.setFixedSize(self.PLACEHOLDER_SIZE)

    def SetStatusText(self, text: str):
        self._rawPixmap = None
        self._statusText = text or ""
        self.setFixedSize(self.PLACEHOLDER_SIZE)
        self.update()

    def SetRawPixmap(self, pixmap: QPixmap) -> QSize:
        if pixmap is None or pixmap.isNull():
            self.SetStatusText(Str.GetStr(Str.Error))
            return self.size()
        self._rawPixmap = pixmap
        self._statusText = ""
        w = max(1, pixmap.width())
        h = max(1, pixmap.height())
        aspect = w / float(h)
        if aspect < 1.0:
            targetH = self.PORTRAIT_HEIGHT
            targetW = max(164, min(260, int(round(targetH * aspect))))
        else:
            targetH = self.LANDSCAPE_HEIGHT
            targetW = max(250, min(460, int(round(targetH * aspect))))
        self.setFixedSize(targetW, targetH)
        self.update()
        return self.size()

    def enterEvent(self, event):
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)

        isDark = Setting.ThemeIndex.autoValue == 1
        rect = QRectF(1.0, 1.0, self.width() - 2.0, self.height() - 2.0)
        clipPath = QPainterPath()
        clipPath.addRoundedRect(rect, self._cornerRadius, self._cornerRadius)

        bgColor = QColor("#22252D") if isDark else QColor("#EEF1F5")
        painter.fillPath(clipPath, bgColor)

        if self._rawPixmap is not None and not self._rawPixmap.isNull():
            dpr = max(1.0, float(self.devicePixelRatioF()))
            physW = max(1, int(round(rect.width() * dpr)))
            physH = max(1, int(round(rect.height() * dpr)))
            scaled = self._rawPixmap.scaled(
                physW,
                physH,
                Qt.KeepAspectRatioByExpanding,
                Qt.SmoothTransformation,
            )
            scaled.setDevicePixelRatio(dpr)
            srcX = max(0.0, (scaled.width() / dpr - rect.width()) / 2.0)
            srcY = max(0.0, (scaled.height() / dpr - rect.height()) / 2.0)
            painter.save()
            painter.setClipPath(clipPath)
            painter.drawPixmap(QRectF(rect.x() - srcX, rect.y() - srcY, scaled.width() / dpr, scaled.height() / dpr), scaled, QRectF(scaled.rect()))
            painter.restore()
        elif self._statusText:
            painter.save()
            painter.setClipPath(clipPath)
            painter.setPen(QColor("#94A3B8") if isDark else QColor("#64748B"))
            painter.drawText(rect, Qt.AlignCenter | Qt.TextWordWrap, self._statusText)
            painter.restore()

        if self._hovered:
            borderColor = QColor(QtOwner().GetThemeColorList(0))
            penWidth = 2.0
        else:
            borderColor = QColor("#2E333E") if isDark else QColor("#E2E8F0")
            penWidth = 1.0
        painter.setPen(QPen(borderColor, penWidth))
        painter.setBrush(Qt.NoBrush)
        painter.drawPath(clipPath)
        painter.end()


class GameInfoView(QtWidgets.QWidget, Ui_GameInfo, QtTaskBase):
    def __init__(self):
        super(self.__class__, self).__init__()
        Ui_GameInfo.__init__(self)
        QtTaskBase.__init__(self)
        self.setupUi(self)
        self.gameId = ""
        self.url = ""
        self.path = ""
        self.bookName = ""
        self.lastEpsId = -1
        self.pictureData = None
        self._rawCoverPixmap = None

        self.picture.setCursor(Qt.PointingHandCursor)
        self.picture.installEventFilter(self)
        self._coverShadow = QGraphicsDropShadowEffect(self.picture)
        self._coverShadow.setBlurRadius(20)
        self._coverShadow.setOffset(0, 6)
        self.picture.setGraphicsEffect(self._coverShadow)
        self._SetCoverEmptyState(True)

        self.title.setWordWrap(True)
        self.title.setTextInteractionFlags(Qt.TextBrowserInteraction)
        self.description.setReadOnly(True)
        self.description.setTextInteractionFlags(Qt.TextBrowserInteraction)

        # Horizontal responsive wrapping gallery for game screenshots
        self.epsListWidget.setFlow(QListView.LeftToRight)
        self.epsListWidget.setWrapping(True)
        self.epsListWidget.setFrameShape(QListView.NoFrame)
        self.epsListWidget.setResizeMode(QListView.Adjust)
        self.epsListWidget.setMovement(QListView.Static)
        self.epsListWidget.setSpacing(12)
        self.epsListWidget.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.epsListWidget.setFocusPolicy(Qt.NoFocus)
        if Setting.IsGrabGesture.value:
            QScroller.grabGesture(self.epsListWidget, QScroller.LeftMouseButtonGesture)

        self.androidLink = ""
        self.iosLink = ""
        self.listPictureInfo = {}
        self.lastClick = 0
        self.lastIndex = -1
        self.epsListWidget.itemClicked.connect(self.ShowPicture)

        self.commentButton.setCursor(Qt.PointingHandCursor)
        self.commentButton.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.commentButton.setIconSize(QSize(18, 18))
        self.commentButton.clicked.connect(self.OpenComment)
        self.RefreshTheme()

    def _SetCoverEmptyState(self, isEmpty: bool):
        if self.picture.property("empty") != isEmpty:
            self.picture.setProperty("empty", isEmpty)
            self.picture.style().unpolish(self.picture)
            self.picture.style().polish(self.picture)
        self._UpdateCoverShadow()

    def _UpdateCoverShadow(self):
        if self._coverShadow is None:
            return
        isDark = Setting.ThemeIndex.autoValue == 1
        if self.picture.property("empty"):
            self._coverShadow.setColor(QColor(0, 0, 0, 0))
        else:
            self._coverShadow.setColor(QColor(0, 0, 0, 115) if isDark else QColor(15, 23, 42, 42))

    def _SetRoundedCoverPixmap(self, rawPixmap: QPixmap):
        dpr = max(1.0, float(self.devicePixelRatioF()))
        contentW = max(1, self.picture.width() - 8)
        contentH = max(1, self.picture.height() - 8)
        scaled = rawPixmap.scaled(
            int(contentW * dpr),
            int(contentH * dpr),
            Qt.KeepAspectRatioByExpanding,
            Qt.SmoothTransformation,
        )
        scaled.setDevicePixelRatio(dpr)

        target = QPixmap(int(contentW * dpr), int(contentH * dpr))
        target.setDevicePixelRatio(dpr)
        target.fill(Qt.transparent)
        painter = QPainter(target)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
        path = QPainterPath()
        path.addRoundedRect(QRectF(0, 0, contentW, contentH), 14.0, 14.0)
        painter.setClipPath(path)
        srcX = max(0.0, (scaled.width() / dpr - contentW) / 2.0)
        srcY = max(0.0, (scaled.height() / dpr - contentH) / 2.0)
        painter.drawPixmap(QRectF(-srcX, -srcY, scaled.width() / dpr, scaled.height() / dpr), scaled, QRectF(scaled.rect()))
        painter.end()
        self.picture.setPixmap(target)

    def RefreshTheme(self):
        isDark = Setting.ThemeIndex.autoValue == 1
        iconColor = "#CBD5E1" if isDark else "#475569"
        self.commentButton.setIcon(RenderSvgIcon("comment", iconColor, 18))
        self._UpdateCoverShadow()
        if self._rawCoverPixmap is not None and not self._rawCoverPixmap.isNull():
            self._SetRoundedCoverPixmap(self._rawCoverPixmap)
        for row in range(self.epsListWidget.count()):
            item = self.epsListWidget.item(row)
            w = self.epsListWidget.itemWidget(item)
            if w is not None:
                w.update()

    def ShowPicture(self, item):
        index = self.epsListWidget.row(item)
        data = self.listPictureInfo.get(index)
        if not data:
            return
        QtOwner().OpenWaifu2xTool(data)

    def OpenComment(self):
        if self.gameId:
            QtOwner().OpenGameComment(self.gameId)

    def CopyIos(self):
        clipboard = QApplication.clipboard()
        clipboard.setText(self.iosLink)
        QtOwner().ShowMsg(Str.GetStr(Str.CopyIos))
        return

    def CopyAndroid(self):
        clipboard = QApplication.clipboard()
        clipboard.setText(self.androidLink)
        QtOwner().ShowMsg(Str.GetStr(Str.CopyAndroid))
        return

    def Clear(self):
        self.ClearTask()
        self.epsListWidget.clear()
        self.listPictureInfo.clear()
        self.pictureData = None
        self._rawCoverPixmap = None
        self.picture.clear()
        self._SetCoverEmptyState(True)
        self.icon_1.setVisible(False)
        self.icon_2.setVisible(False)
        self.icon_3.setVisible(False)
        self.icon_4.setVisible(False)
        self.galleryTitle.setVisible(False)
        self.galleryHint.setVisible(False)

    def SwitchCurrent(self, **kwargs):
        bookId = kwargs.get("bookId")
        if bookId:
            self.OpenBook(bookId)
        pass

    def OpenBook(self, gameId):
        self.gameId = gameId
        self.setFocus()

        self.Clear()
        self.show()
        QtOwner().ShowLoading()
        self.AddHttpTask(req.GetGameInfoReq(gameId), self.OpenBookBack)

    def OpenBookBack(self, raw):
        QtOwner().CloseLoading()
        try:
            st = raw["st"]
            if st == Status.Ok:
                data = json.loads(raw["data"])
                game = data.get("data", {}).get("game", {})
                title = game.get("title", "")
                description = game.get("description", "")
                self.title.setText(title)

                if game.get("suggest"):
                    self.icon_1.setVisible(True)
                if game.get("adult"):
                    self.icon_2.setVisible(True)
                if game.get("android"):
                    self.icon_3.setVisible(True)
                if game.get("ios"):
                    self.icon_4.setVisible(True)
                self.description.setPlainText(description)
                self.picture.setText(Str.GetStr(Str.LoadingPicture))
                iconInfo = game.get("icon", {})
                fileServer = iconInfo.get("fileServer", "")
                path = iconInfo.get("path", "")
                self.url = fileServer
                self.path = path

                androidLinks = game.get("androidLinks")
                if not androidLinks:
                    self.androidButton.setEnabled(False)
                else:
                    self.androidButton.setEnabled(True)
                    self.androidLink = androidLinks[0]

                iosLinks = game.get("iosLinks")
                if not iosLinks:
                    self.iosButton.setEnabled(False)
                else:
                    self.iosButton.setEnabled(True)
                    self.iosLink = iosLinks[0]

                dayStr = ToolUtil.GetUpdateStr(game.get("updated_at"))
                self.updateTick.setText(dayStr + Str.GetStr(Str.Update))
                if config.IsLoadingPicture:
                    url = ToolUtil.GetRealUrl(fileServer, path)
                    localPath = ToolUtil.GetRealPath(self.gameId, "game/{}".format(self.gameId))
                    self.AddDownloadTask(url, localPath, completeCallBack=self.UpdatePicture)

                screenshots = game.get("screenshots", []) or []
                hasShots = len(screenshots) > 0
                self.galleryTitle.setVisible(hasShots)
                self.galleryHint.setVisible(hasShots)
                for index, pic in enumerate(screenshots):
                    item = QListWidgetItem(self.epsListWidget)
                    item.setFlags(item.flags() & ~Qt.ItemIsSelectable)
                    card = GameScreenshotCard(Str.GetStr(Str.LoadingPicture), self.epsListWidget)
                    item.setSizeHint(card.size())
                    self.epsListWidget.setItemWidget(item, card)
                    url = ToolUtil.GetRealUrl(pic.get("fileServer"), pic.get("path"))
                    shotPath = ToolUtil.GetMd5RealPath(url, "game/{}".format(self.gameId))
                    self.AddDownloadTask(url, shotPath, completeCallBack=self.UpdateListPicture, backParam=index)
            else:
                QtOwner().ShowError(Str.GetStr(st))
        except Exception as es:
            Log.Error(es)
        return

    def UpdatePicture(self, data, status):
        if status == Status.Ok:
            self.pictureData = data
            from tools.image_codec import DecodeBytesToQPixmap
            pic = DecodeBytesToQPixmap(data)
            if not pic.isNull():
                self._rawCoverPixmap = pic
                self._SetCoverEmptyState(False)
                self._SetRoundedCoverPixmap(pic)
                return
        self._rawCoverPixmap = None
        self._SetCoverEmptyState(True)
        self.picture.setText(Str.GetStr(status))
        return

    def UpdateListPicture(self, data, status, backId):
        item = self.epsListWidget.item(backId)
        if not item:
            return
        widget = self.epsListWidget.itemWidget(item)
        if not widget:
            return

        if status == Status.Ok:
            self.listPictureInfo[backId] = data
            from tools.image_codec import DecodeBytesToQPixmap
            pic = DecodeBytesToQPixmap(data)
            if isinstance(widget, GameScreenshotCard):
                newSize = widget.SetRawPixmap(pic)
                item.setSizeHint(newSize)
            else:
                radio = self.devicePixelRatio()
                newPic = pic.scaled(QSize(int(360 * radio), int(300 * radio)), QtCore.Qt.KeepAspectRatio, Qt.SmoothTransformation)
                newPic.setDevicePixelRatio(radio)
                widget.setPixmap(newPic)
                item.setSizeHint(widget.sizeHint())
        else:
            if isinstance(widget, GameScreenshotCard):
                widget.SetStatusText(Str.GetStr(status))
                item.setSizeHint(widget.size())
            else:
                widget.setText(Str.GetStr(status))
        return

    def eventFilter(self, obj, event):
        if event.type() == QEvent.MouseButtonPress:
            if event.button() == Qt.LeftButton:
                if obj is self.picture and self.pictureData:
                    QtOwner().OpenWaifu2xTool(self.pictureData)
                return True
            else:
                return False
        else:
            return super(self.__class__, self).eventFilter(obj, event)
