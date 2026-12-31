import json
import os
import shutil
import sys
from functools import partial

from PySide6 import QtWidgets, QtCore, QtGui
from PySide6.QtCore import Qt, QSize, QEvent, Signal
from PySide6.QtGui import QColor, QFont, QPixmap, QIcon, QCursor
from PySide6.QtWidgets import QListWidgetItem, QLabel, QApplication, QPushButton, QButtonGroup, \
    QListView, QWidget, QMenu
from datetime import datetime

from component.dialog.bika_message_dialog import BikaMessageDialog

from component.layout.flow_layout import FlowLayout
from config.setting import Setting
from interface.ui_book_info import Ui_BookInfo
from interface.ui_book_right import Ui_BookRight
from qt_owner import QtOwner
from server import req, ToolUtil, config, Status, Log
from server.sql_server import SqlServer
from task.qt_task import QtTaskBase
from task.task_cache import TaskCache
from tools.book import BookMgr, Book, BookEps
from tools.str import Str
from tools.svg_icon import RenderSvgIcon
import time


class BookInfoView(QtWidgets.QWidget, Ui_BookInfo, QtTaskBase):
    ReloadHistory = Signal()

    def __init__(self):
        super(self.__class__, self).__init__()
        Ui_BookInfo.__init__(self)
        QtTaskBase.__init__(self)
        self.bookId = ""
        self.shareId = 0
        self.fileServer = ""
        self.filePath = ""
        self.path = ""
        self.bookName = ""
        self.lastEpsId = -1
        self.lastIndex = 0
        self.pictureData = None
        self._rawCoverPixmap = None
        self._coverShadow = None
        self.isFavorite = False
        self.isLike = False
        self.setupUi(self)
        self.picture.installEventFilter(self)
        self.picture.setCursor(Qt.PointingHandCursor)
        self.picture.setAlignment(Qt.AlignCenter)
        self._coverShadow = QtWidgets.QGraphicsDropShadowEffect(self.picture)
        self._coverShadow.setBlurRadius(20)
        self._coverShadow.setOffset(0, 4)
        self.picture.setGraphicsEffect(self._coverShadow)
        self._SetCoverEmptyState(True)
        self.label.setVisible(False)

        for actionBtn in (
            self.starButton,
            self.favoriteButton,
            self.localButton,
            self.commentButton,
            self.downloadButton,
            self.uploadButton,
            self.clearButton,
        ):
            actionBtn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
            actionBtn.setIconSize(QSize(20, 20))
            actionBtn.setCursor(Qt.PointingHandCursor)

        # self.tagsList.clicked.connect(self.ClickTagsItem)
        # self.tagsList.setContextMenuPolicy(Qt.CustomContextMenu)
        # self.tagsList.customContextMenuRequested.connect(self.CopyClickTagsItem)

        self.epsListWidget.setFlow(QListView.LeftToRight)
        self.epsListWidget.setWrapping(True)
        self.epsListWidget.setFrameShape(QListView.NoFrame)
        self.epsListWidget.setResizeMode(QListView.Adjust)

        self.epsListWidget.clicked.connect(self.OpenReadImg)

        self.listWidget.setFlow(QListView.LeftToRight)
        self.listWidget.setWrapping(True)
        self.listWidget.setFrameShape(QListView.NoFrame)
        self.listWidget.setResizeMode(QListView.Adjust)

        self.listWidget.clicked.connect(self.OpenReadImg2)

        # self.epsListWidget.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        # self.epsListWidget.verticalScrollBar().setStyleSheet(QssDataMgr().GetData('qt_list_scrollbar'))
        # self.epsListWidget.verticalScrollBar().setSingleStep(30)
        self.user_name.setCursor(Qt.PointingHandCursor)
        self.user_icon.setCursor(Qt.PointingHandCursor)
        self.user_name.setTextInteractionFlags(Qt.TextBrowserInteraction)
        self.user_icon.radius = 50
        self.userIconData = None
        self.user_name.installEventFilter(self)
        self.user_icon.installEventFilter(self)

        self.commentButton.clicked.connect(self.OpenComment)
        self.localButton.clicked.connect(self.AddLocalFavorite)
        # self.epsListWidget.verticalScrollBar().rangeChanged.connect(self.ChageMaxNum)
        self.epsListWidget.setMinimumHeight(300)

        self.title.setWordWrap(True)
        self.title.setTextInteractionFlags(Qt.TextBrowserInteraction)
        self.autorList.setSpacing(0)
        self.autorList.setCursor(Qt.PointingHandCursor)
        self.autorList.clicked.connect(self.ClickAutorItem)
        self.autorList.setContextMenuPolicy(Qt.CustomContextMenu)
        self.autorList.customContextMenuRequested.connect(self.CopyClickAutorItem)

        self.idLabel.setTextInteractionFlags(Qt.TextBrowserInteraction)
        self.shareIdLabel.setTextInteractionFlags(Qt.TextBrowserInteraction)
        self.description.setTextInteractionFlags(Qt.TextBrowserInteraction)

        self.description.adjustSize()
        self.title.adjustSize()

        self.categoriesList.setSpacing(0)
        self.categoriesList.setCursor(Qt.PointingHandCursor)
        self.categoriesList.clicked.connect(self.ClickCategoriesItem)
        self.categoriesList.setContextMenuPolicy(Qt.CustomContextMenu)
        self.categoriesList.customContextMenuRequested.connect(self.CopyClickCategoriesItem)

        self.ReloadHistory.connect(self.LoadHistory)

        self.pageBox.currentIndexChanged.connect(self.UpdateEpsPageData)
        self.tabWidget.currentChanged.connect(self.SwitchPage)
        self.commandLinkButton.clicked.connect(self.OpenRecommend)
        self.commandLinkButton2.clicked.connect(self.OpenRecommend2)
        self.readOffline.clicked.connect(self.StartRead2)
        self.flowLayout = FlowLayout(self.tagList)
        self.uploadButton.clicked.connect(self.ShowMenu)
        self.RefreshTheme()

    def retranslateUi(self, view):
        Ui_BookInfo.retranslateUi(self, view)
        self.RefreshTheme()

    def RefreshTheme(self):
        isDark = Setting.ThemeIndex.autoValue == 1
        primary = QtOwner().GetThemeColorList(0)
        softBg = QtOwner().GetThemeColorList(1)
        accentText = QtOwner().GetThemeColorList(2)
        cardBg = "#22252D" if isDark else "#FFFFFF"
        cardBorder = "#2E333E" if isDark else "#E2E8F0"
        textColor = "#E8ECF2" if isDark else "#1E293B"
        if Setting.ThemeColorIndex.value == 0:
            hoverBg = "rgba(255, 138, 31, 0.26)" if isDark else "rgba(249, 115, 22, 0.16)"
            tagBorder = "rgba(255, 138, 31, 0.40)" if isDark else "rgba(249, 115, 22, 0.35)"
        else:
            hoverBg = "rgba(244, 91, 147, 0.26)" if isDark else "rgba(236, 72, 153, 0.16)"
            tagBorder = "rgba(244, 91, 147, 0.40)" if isDark else "rgba(236, 72, 153, 0.35)"

        pillQss = f"""
            QListWidget {{
                background-color: transparent;
                border: none;
                padding: 0px;
                margin: 0px;
            }}
            QListWidget::item {{
                background-color: {softBg};
                color: {accentText};
                border: 1px solid {tagBorder};
                border-radius: 8px;
                min-height: 0px;
                padding: 0px;
                margin: 0px 4px;
            }}
            QListWidget::item:hover {{
                background-color: {hoverBg};
                border: 1px solid {primary};
                border-radius: 8px;
                color: {accentText};
            }}
        """
        self.autorList.setStyleSheet(pillQss)
        self.autorList.UpdateItemStyles()
        self.categoriesList.setStyleSheet(pillQss)
        self.categoriesList.UpdateItemStyles()

        self.tagList.setStyleSheet(
            f"""
            QPushButton {{
                background-color: {softBg};
                color: {accentText};
                border: 1px solid transparent;
                border-radius: 12px;
                padding: 0px 12px;
                height: 24px;
                min-height: 24px;
                max-height: 24px;
                font-weight: 500;
            }}
            QPushButton:hover {{
                background-color: {primary};
                border: 1px solid {primary};
                border-radius: 12px;
                color: #FFFFFF;
            }}
            """
        )
        itemQss = f"""
            QListWidget {{
                background-color: transparent;
                border: none;
            }}
            QListWidget::item {{
                background-color: {cardBg};
                color: {textColor};
                border: 1px solid {cardBorder};
                border-radius: 8px;
                padding: 4px 10px;
            }}
            QListWidget::item:hover,
            QListWidget::item:selected {{
                background-color: {primary};
                border: 1px solid {primary};
                border-radius: 8px;
                color: #FFFFFF;
            }}
        """
        self.epsListWidget.setStyleSheet(itemQss)
        self.listWidget.setStyleSheet(itemQss)
        self._RefreshActionButtons()
        self._UpdateCoverShadow()
        if self._rawCoverPixmap is not None and not self._rawCoverPixmap.isNull():
            self._SetRoundedCoverPixmap(self._rawCoverPixmap)

    def _UpdateCoverShadow(self):
        if self._coverShadow is None:
            return
        isDark = Setting.ThemeIndex.autoValue == 1
        if self.picture.property("empty"):
            self._coverShadow.setColor(QColor(0, 0, 0, 0))
        else:
            self._coverShadow.setColor(QColor(0, 0, 0, 115) if isDark else QColor(15, 23, 42, 42))

    def _SetCoverEmptyState(self, isEmpty: bool):
        if self.picture.property("empty") != isEmpty:
            self.picture.setProperty("empty", isEmpty)
            self.picture.style().unpolish(self.picture)
            self.picture.style().polish(self.picture)
        self._UpdateCoverShadow()

    def _RefreshActionButtons(self):
        isDark = Setting.ThemeIndex.autoValue == 1
        iconColor = "#CBD5E1" if isDark else "#475569"
        hoverBg = "#2F3440" if isDark else "#EEF1F5"
        pressedBg = "#232731" if isDark else "#E2E8F0"
        textColor = "#E8ECF2" if isDark else "#1E293B"

        actionBtnQss = f"""
            QToolButton {{
                background-color: transparent;
                color: {textColor};
                border: none;
                border-radius: 8px;
                padding: 6px 12px;
                height: 36px;
                min-height: 36px;
            }}
            QToolButton:hover {{
                background-color: {hoverBg};
            }}
            QToolButton:pressed {{
                background-color: {pressedBg};
            }}
        """
        for btn in (
            self.starButton,
            self.favoriteButton,
            self.localButton,
            self.commentButton,
            self.downloadButton,
            self.uploadButton,
            self.clearButton,
        ):
            btn.setStyleSheet(actionBtnQss)

        self.commentButton.setIcon(RenderSvgIcon("comment", iconColor, 20))
        self.downloadButton.setIcon(RenderSvgIcon("download", iconColor, 20))
        self.uploadButton.setIcon(RenderSvgIcon("cloud_upload", iconColor, 20))
        self.UpdateFavoriteIcon()
        self.UpdateLikeIcon()

    def GetBookUrl(self):
        return self.fileServer

    def GetBookUrlPath(self):
        return self.filePath

    def UpdateFavoriteIcon(self):
        isDark = Setting.ThemeIndex.autoValue == 1
        primary = QtOwner().GetThemeColorList(0)
        iconColor = "#CBD5E1" if isDark else "#475569"
        mutedColor = "#64748B" if isDark else "#94A3B8"
        dangerColor = "#EF4444" if isDark else "#DC2626"

        if getattr(self, "isFavorite", False):
            self.favoriteButton.setIcon(RenderSvgIcon("star_filled", primary, 20))
        else:
            self.favoriteButton.setIcon(RenderSvgIcon("star", iconColor, 20))

        bookId = getattr(self, "bookId", "")
        owner = QtOwner().owner if getattr(QtOwner(), "_owner", None) else None
        localFavView = getattr(owner, "localFavoriteView", None) if owner is not None else None
        if bookId and localFavView is not None and localFavView.IsHave(bookId):
            self.localButton.setIcon(RenderSvgIcon("bookmark_filled", primary, 20))
        else:
            self.localButton.setIcon(RenderSvgIcon("bookmark", iconColor, 20))

        hasCache = False
        if bookId:
            cachePaths = self._GetBookCachePaths(bookId)
            hasDiskRoot = bool(Setting.SavePath.value) if sys.platform == "win32" else bool(Setting.GetCachePath())
            hasDiskCache = hasDiskRoot and any(os.path.isdir(p) for p in cachePaths)
            hasCache = hasDiskCache or TaskCache().HasMemData(bookId)
        if hasCache:
            self.clearButton.setIcon(RenderSvgIcon("trash", dangerColor, 20))
        else:
            self.clearButton.setIcon(RenderSvgIcon("trash", mutedColor, 20))

    def UpdateLikeIcon(self):
        isDark = Setting.ThemeIndex.autoValue == 1
        primary = QtOwner().GetThemeColorList(0)
        iconColor = "#CBD5E1" if isDark else "#475569"
        if getattr(self, "isLike", False):
            self.starButton.setIcon(RenderSvgIcon("heart_filled", primary, 20))
        else:
            self.starButton.setIcon(RenderSvgIcon("heart", iconColor, 20))

    def Clear(self):
        self.ClearTask()
        self.epsListWidget.clear()

    def SwitchCurrent(self, **kwargs):
        bookId = kwargs.get("bookId")
        shareId = kwargs.get("shareId")
        if bookId:
            self.OpenBook(bookId)
        elif shareId:
            self.OpenBookByShare(shareId)

        pass

    def ResetBookInfo(self):
        # 详情加载失败时不能残留上一本书的书名和封面
        self.bookName = ""
        self.fileServer = ""
        self.filePath = ""
        self.path = ""
        self._rawCoverPixmap = None
        self.picture.setPixmap(QPixmap())
        self._SetCoverEmptyState(True)

    def OpenBookByShare(self, shareId):
        self.shareId = shareId
        self.bookId = ""
        self.ResetBookInfo()
        if QtOwner().isOfflineModel:
            self.tabWidget.setCurrentIndex(1)
        else:
            self.tabWidget.setCurrentIndex(0)
        self.setFocus()
        self.Clear()
        self.show()
        QtOwner().ShowLoading()
        self.OpenLocalBackByShare()

    def OpenBook(self, bookId):
        self.bookId = bookId
        self.ResetBookInfo()
        if QtOwner().isOfflineModel:
            self.tabWidget.setCurrentIndex(1)
        else:
            self.tabWidget.setCurrentIndex(0)
        self.setFocus()
        self.Clear()
        self.show()
        QtOwner().ShowLoading()
        self.OpenLocalBack()

    def OpenRecommend(self):
        QtOwner().OpenRecomment(self.bookId)

    def OpenRecommend2(self):
        QtOwner().OpenRecomment2(self.bookId)

    def SwitchPage(self, page):
        pass

    def OpenComment(self):
        if self.bookId:
            QtOwner().OpenComment(self.bookId)

    def OpenLocalBack(self):
        self.AddSqlTask("book", self.bookId, SqlServer.TaskTypeCacheBook, callBack=self.SendLocalBack)

    def OpenLocalBackByShare(self):
        self.AddSqlTask("book", self.shareId, SqlServer.TaskTypeCacheBook, callBack=self.SendLocalBack)

    def SendLocalBack(self, books):
        if not QtOwner().isOfflineModel:
            if not self.bookId and self.shareId:
                self.AddHttpTask(req.GetIdByShareIdReq(self.shareId), self.GetBookIdBack)
            else:
                self.AddHttpTask(req.GetComicsBookReq(self.bookId), self.OpenBookBack)
        else:
            self.OpenBookBack({"st": Status.Ok})
        self.UpdateDownloadEps()
        self.LoadHistory()

    def GetBookIdBack(self, raw):
        st = raw["st"]
        QtOwner().CloseLoading()
        if st == Status.Ok:
            if raw.get('data', ""):
                v = json.loads(raw.get('data'))
                if v.get('cid'):
                    self.bookId = v.get('cid')
                    QtOwner().ShowLoading()
                    self.AddHttpTask(req.GetComicsBookReq(self.bookId), self.OpenBookBack)
                else:
                    QtOwner().ShowError(Str.GetStr(Str.NotFoundBook))
            else:
                QtOwner().ShowError(Str.GetStr(Str.NotFoundBook))
        else:
            QtOwner().ShowError(Str.GetStr(st))
        pass

    def GetShareIdBack(self, raw):
        st = raw["st"]
        if st == Status.Ok:
            info = BookMgr().GetBook(self.bookId)
            if info and info.shareId:
                self.shareIdLabel.setText("pica" + str(info.shareId))
                pass
        else:
            pass
        pass

    def UpdateDownloadEps(self):
        info = QtOwner().downloadView.GetDownloadInfo(self.bookId)
        self.listWidget.clear()
        if info and info.epsIds:
            from view.download.download_item import DownloadItem
            from view.download.download_item import DownloadEpsItem
            assert isinstance(info, DownloadItem)
            maxEpsId = max(info.epsIds)
            for i in range(0, maxEpsId+1):
                epsInfo = info.epsInfo.get(i)

                item = QListWidgetItem(self.listWidget)
                if not epsInfo:
                    label = QLabel(str(i + 1) + "-" + "未下载")
                    item.setToolTip("未下载")
                else:
                    assert isinstance(epsInfo, DownloadEpsItem)
                    label = QLabel(str(i + 1) + "-" + epsInfo.epsTitle)
                    item.setToolTip(epsInfo.epsTitle)

                label.setAlignment(Qt.AlignCenter)
                font = QFont()
                font.setPointSize(11)
                font.setWeight(QFont.Weight.DemiBold)
                label.setFont(font)
                # label.setWordWrap(True)
                # label.setContentsMargins(20, 10, 20, 10)
                # if index in downloadIds:
                #     item.setBackground(QColor(18, 161, 130))
                # else:
                #     item.setBackground(QColor(0, 0, 0, 0))
                item.setSizeHint(label.sizeHint() + QSize(20, 20))
                self.listWidget.setItemWidget(item, label)
        return

    def ClearTags(self):
        while 1:
            child = self.flowLayout.takeAt(0)
            if not child:
                break
            if child.widget():
                child.widget().setParent(None)
            del child
        return

    def AddTags(self, name):
        text = str(name).strip().strip("\u200b\u200c\u200d\ufeff").strip() if name is not None else ""
        if not text:
            return
        box = QPushButton(text)
        box.setCursor(Qt.PointingHandCursor)
        # box.setMinimumWidth(160)
        # self.allBox[text] = box
        box.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        box.customContextMenuRequested.connect(self.CopyClickTagsItem)
        box.clicked.connect(self.ClickTagsItem)
        self.flowLayout.addWidget(box)
        return

    def OpenBookBack(self, raw):
        QtOwner().CloseLoading()
        self.categoriesList.clear()
        self.autorList.clear()
        self.ClearTags()
        info = BookMgr().GetBook(self.bookId)
        st = raw["st"]
        if info:
            author = str(info.author).strip().strip("\u200b\u200c\u200d\ufeff").strip() if info.author is not None else ""
            if author:
                self.autorList.AddItem(author)
            chineseTeam = getattr(info, "chineseTeam", "")
            chineseTeam = str(chineseTeam).strip().strip("\u200b\u200c\u200d\ufeff").strip() if chineseTeam is not None else ""
            if chineseTeam and chineseTeam != author:
                self.autorList.AddItem(chineseTeam)
            self.bookId = info.id
            title = info.title
            accent = QtOwner().GetThemeColorList(2)
            if info.pagesCount:
                title += f"<font color={accent}>" + "({}P)</font>".format(info.pagesCount)
            if info.finished:
                title += f"<font color={accent}>" + "(完)</font>"
            self.title.setText(title)
            font = QFont()
            font.setPointSize(12)
            font.setBold(True)
            self.title.setFont(font)
            self.idLabel.setText(info.id)
            if info.shareId:
                self.shareIdLabel.setText("pica"+str(info.shareId))
            else:
                self.shareIdLabel.setText("")
                # self.AddHttpTask(req.GetShareIdReq(self.bookId), self.GetShareIdBack)
            self.bookName = info.title
            self.description.setPlainText(info.description)

            for name in info.categories or ():
                self.categoriesList.AddItem(name)
            for name in info.tags or ():
                self.AddTags(name)
            self.starButton.setText(str(info.totalLikes))
            self.views.setText(str(info.totalViews))
            self.commentButton.setText(str(getattr(info, "commentsCount", 0)))
            self.isFavorite = info.isFavourite
            self.isLike = info.isLiked
            self.UpdateFavoriteIcon()
            self.UpdateLikeIcon()
            self._rawCoverPixmap = None
            self.picture.setPixmap(QPixmap())
            self._SetCoverEmptyState(True)
            self.picture.setText(Str.GetStr(Str.LoadingPicture))
            thumb = info.thumb or {}
            fileServer = thumb.get("fileServer")
            path = thumb.get("path")
            name = thumb.get("originalName")
            self.fileServer = fileServer
            self.filePath = path
            dayStr = ToolUtil.GetUpdateStr(info.updated_at)
            self.updateTick.setText(str(dayStr) + Str.GetStr(Str.Update))

            def _fmtIsoTime(rawStr):
                for fmt in ("%Y-%m-%dT%H:%M:%S.%f%z", "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%d %H:%M:%S"):
                    try:
                        dt = datetime.strptime(rawStr, fmt)
                        if dt.tzinfo is not None:
                            dt = dt.astimezone()
                        return f"{dt.year}-{dt.month}-{dt.day} {dt.hour}:{dt.minute}:{dt.second}"
                    except ValueError:
                        continue
                return str(rawStr)

            if info.created_at:
                self.upTime.setText(_fmtIsoTime(info.created_at))
            if info.updated_at:
                self.lastUpTime.setText(_fmtIsoTime(info.updated_at))
            if config.IsLoadingPicture:
                url = ToolUtil.GetRealUrl(fileServer, path)
                self.path = ToolUtil.GetRealPath(self.bookId, "cover")
                otherParams = {"bookId": self.bookId, "type": "cover"}
                self.AddDownloadTask(url, self.path, completeCallBack=self.UpdatePicture, otherParams=otherParams)
            if not QtOwner().isOfflineModel:
                self.AddHttpTask(req.GetComicsBookEpsReq(self.bookId), self.GetEpsBack)
            self.startRead.setEnabled(False)
            creator = getattr(info, "_creator", None) or {}
            if isinstance(creator, dict) and creator:
                self.user_name.setText(creator.get("name") or "")
                avatar = creator.get("avatar") or {}
                url2 = avatar.get("fileServer")
                path2 = avatar.get("path")
                if url2:
                    url2 = ToolUtil.GetRealUrl(url2, path2)
                    path2 = ToolUtil.GetMd5RealPath(url2, "user")
                    self.AddDownloadTask(url2, path2, completeCallBack=self.LoadingPictureComplete)
        else:
            # QtWidgets.QMessageBox.information(self, '加载失败', msg, QtWidgets.QMessageBox.Yes)
            QtOwner().ShowError(Str.GetStr(st))

        # if st == Status.UnderReviewBook:
        #     QtOwner().ShowError(Str.GetStr(st))

        return

    def LoadingPictureComplete(self, data, status):
        if status == Status.Ok:
            self.userIconData = data
            self.user_icon.SetPicture(data)

    def _SetRoundedCoverPixmap(self, rawPixmap: QtGui.QPixmap):
        self._rawCoverPixmap = rawPixmap
        if rawPixmap.isNull():
            self.picture.setPixmap(QPixmap())
            self._SetCoverEmptyState(True)
            return
        isDark = Setting.ThemeIndex.autoValue == 1
        radio = self.devicePixelRatio()
        maxW = max(120, min(self.picture.width(), self.picture.maximumWidth()) - 12)
        maxH = max(120, min(self.picture.height(), self.picture.maximumHeight()) - 12)
        scaled = rawPixmap.scaled(
            int(maxW * radio),
            int(maxH * radio),
            QtCore.Qt.KeepAspectRatio,
            Qt.SmoothTransformation,
        )
        scaled.setDevicePixelRatio(radio)
        w = max(1, int(round(scaled.width() / radio)))
        h = max(1, int(round(scaled.height() / radio)))
        rounded = QtGui.QPixmap(int(w * radio), int(h * radio))
        rounded.setDevicePixelRatio(radio)
        rounded.fill(Qt.transparent)
        painter = QtGui.QPainter(rounded)
        painter.setRenderHint(QtGui.QPainter.Antialiasing, True)
        painter.setRenderHint(QtGui.QPainter.SmoothPixmapTransform, True)

        clipPath = QtGui.QPainterPath()
        clipPath.addRoundedRect(QtCore.QRectF(0, 0, w, h), 10.0, 10.0)
        painter.save()
        painter.setClipPath(clipPath)
        painter.drawPixmap(0, 0, scaled)
        painter.restore()

        borderColor = QColor(255, 255, 255, 32) if isDark else QColor(15, 23, 42, 26)
        painter.setPen(QtGui.QPen(borderColor, 1.0))
        painter.setBrush(Qt.NoBrush)
        painter.drawRoundedRect(QtCore.QRectF(0.5, 0.5, w - 1.0, h - 1.0), 9.5, 9.5)
        painter.end()

        self._SetCoverEmptyState(False)
        self.picture.setPixmap(rounded)

    def UpdatePicture(self, data, status):
        if status == Status.Ok:
            self.pictureData = data
            from tools.image_codec import DecodeBytesToQPixmap
            pic = DecodeBytesToQPixmap(data)
            self._SetRoundedCoverPixmap(pic)
            if Setting.CoverIsOpenWaifu.value:
                w, h, mat,_ = ToolUtil.GetPictureSize(self.pictureData)
                if max(w, h) <= Setting.CoverMaxNum.value:
                    model = ToolUtil.GetCoverScaleModel(Setting.CoverLookScale.value, mat)
                    otherParams = {"bookId": self.bookId, "type": "cover"}
                    self.AddConvertTask(self.path, self.pictureData, model, self.Waifu2xPictureBack, otherParams=otherParams)
        else:
            self._rawCoverPixmap = None
            self.picture.setPixmap(QPixmap())
            self._SetCoverEmptyState(True)
            self.picture.setText(Str.GetStr(status))
        return

    def Waifu2xPictureBack(self, data, waifuId, index, tick, modelIndex=0):
        if data:
            from tools.image_codec import DecodeBytesToQPixmap
            pic = DecodeBytesToQPixmap(data)
            self._SetRoundedCoverPixmap(pic)
        return

    def GetEpsBack(self, raw):
        st = raw["st"]
        if st == Status.Ok:
            self.UpdateEpsData()
            self.lastEpsId = -1
            self.LoadHistory()
            return
        else:
            QtOwner().ShowError(Str.GetStr(Str.ChapterLoadFail) + ", {}".format(Str.GetStr(st)))
            # # 从下载中导入章节
            # info = QtOwner().downloadView.downloadDict.get(self.bookId)
            # if info:
            #     from view.download.download_item import DownloadItem, DownloadEpsItem
            #     from tools.book import BookEps
            #     assert isinstance(info, DownloadItem)
            #     for v in info.epsInfo:
            #         assert isinstance(v, DownloadEpsItem)
            #         epsInfo = BookEps()
            #         epsInfo.maxPics = v.picCnt
            #         epsInfo.title = v.epsTitle
            #         epsInfo.id = v.epsId
            #         info.epsDict[epsInfo.id] = epsInfo
        return

    def UpdateEpsData(self):
        self.epsListWidget.clear()
        info = BookMgr().GetBook(self.bookId)
        if not info:
            return
        assert isinstance(info, Book)
        self.pageBox.clear()

        texts = []
        for i in range(0, info.maxLoadEps):
            start = info.epsCount - i*info.epsLimit*1
            end = max(1, info.epsCount - (i+1)*info.epsLimit + 1)
            texts.append("{}-{}".format(start, end))

        self.pageBox.addItems(texts)

        if info.epsCount == 1:
            self.pageLabel.setVisible(False)
            self.pageBox.setVisible(False)
        else:
            self.pageLabel.setVisible(False)
            self.pageBox.setVisible(True)

    def UpdateEpsPageData(self, index):
        info = BookMgr().GetBook(self.bookId)
        if not info:
            return
        if index < 0:
            return
        assert isinstance(info, Book)
        if index + 1 in info.curLoadEps:
            self.UpdateEpsPageDataBack({"st": Status.Ok}, index)
        else:
            QtOwner().ShowLoading()
            self.startRead.setEnabled(False)
            self.AddHttpTask(req.GetComicsBookEpsReq(info.id, index+1), self.UpdateEpsPageDataBack, index)

    def UpdateEpsPageDataBack(self, raw, index):
        QtOwner().CloseLoading()
        self.epsListWidget.clear()
        self.startRead.setEnabled(True)
        st = raw["st"]
        if st == Status.Ok:
            # downloadIds = QtOwner().owner.downloadForm.GetDownloadCompleteEpsId(self.bookId)
            info = BookMgr().GetBook(self.bookId)
            if not info:
                return
            assert isinstance(info, Book)

            for i in range(0, info.epsLimit):

                epsId = (info.epsCount - index*info.epsLimit) - 1-i
                epsInfo = info.epsDict.get(epsId)
                if not epsInfo:
                    return
                label = QLabel(str(epsId + 1) + "-" + epsInfo.title)
                label.setAlignment(Qt.AlignCenter)
                font = QFont()
                font.setPointSize(11)
                font.setWeight(QFont.Weight.DemiBold)
                label.setFont(font)
                # label.setWordWrap(True)
                # label.setContentsMargins(20, 10, 20, 10)
                item = QListWidgetItem(self.epsListWidget)
                # if index in downloadIds:
                #     item.setBackground(QColor(18, 161, 130))
                # else:
                #     item.setBackground(QColor(0, 0, 0, 0))
                item.setSizeHint(label.sizeHint() + QSize(20, 20))
                item.setToolTip(epsInfo.title)
                self.epsListWidget.setItemWidget(item, label)
        else:
            QtOwner().ShowError(Str.GetStr(Str.ChapterLoadFail) + ", {}".format(Str.GetStr(st)))
        return

    # def ChageMaxNum(self):
    #     maxHeight = self.epsListWidget.verticalScrollBar().maximum()
    #     print(maxHeight)
    #     self.epsListWidget.setMinimumHeight(maxHeight)

    def AddDownload(self):
        QtOwner().OpenEpsInfo(self.bookId)
        return

    def AddBookLike(self):
        if not self.bookId:
            return
        self.AddHttpTask(req.BookLikeReq(self.bookId))
        self.isLike = not self.isLike
        try:
            likes = int(self.starButton.text())
        except (ValueError, TypeError):
            likes = 0
        if self.isLike:
            self.starButton.setText(str(likes + 1))
        else:
            self.starButton.setText(str(max(0, likes - 1)))
        self.UpdateLikeIcon()

    def AddFavorite(self):
        QtOwner().ShowLoading()
        self.AddHttpTask(req.FavoritesAdd(self.bookId), callBack=self.AddFavoriteBack)

    def AddFavoriteBack(self, raw):
        QtOwner().CloseLoading()
        st = raw.get('st')
        if st != Str.Ok:
            QtOwner().ShowError(Str.GetStr(st))
            return
        data = json.loads(raw.get('data'))
        if data.get("code") != 200:
            QtOwner().CheckShowMsg(data)
            return
        if data.get('data').get('action') == "un_favourite":
            self.isFavorite = False
        elif data.get('data').get('action') == "favourite":
            self.isFavorite = True
        else:
            self.isFavorite = not self.isFavorite
        self.UpdateFavoriteIcon()
        if self.isFavorite:
            QtOwner().ShowMsg(Str.GetStr(Str.AddFavoriteSuc))
            QtOwner().favorityView.AddFavorites(self.bookId)
        else:
            QtOwner().favorityView.DelAndFavoritesBack({"st": Status.Ok}, self.bookId)

    def AddLocalFavorite(self):
        if QtOwner().localFavoriteView.IsHave(self.bookId):
            QtOwner().localFavoriteView.DelFavorites(self.bookId)
            QtOwner().ShowMsg(Str.GetStr(Str.DelFavoriteSuc))
            self.UpdateFavoriteIcon()
        else:
            bookInfo = BookMgr().GetBook(self.bookId)
            if bookInfo:
                QtOwner().localFavoriteView.AddFavorites(bookInfo)
                self.UpdateFavoriteIcon()
                QtOwner().OpenLocalFavoriteFold(self.bookId)

    @staticmethod
    def _GetBookCachePaths(bookId):
        cacheRoot = Setting.GetCachePath()
        bid = str(bookId)
        imgPath = os.path.join(cacheRoot, "book", bid)
        waifuPath = os.path.join(cacheRoot, "waifu2x", "book", bid)
        return imgPath, waifuPath

    def ClearCache(self):
        if not self.bookId:
            return
        imgPath, waifuPath = self._GetBookCachePaths(self.bookId)
        if BikaMessageDialog.Confirm(
            self,
            Str.GetStr(Str.ClearCache),
            Str.GetStr(Str.ConfirmClearBookCache).format(imgPath, waifuPath),
        ):
            hasDiskRoot = bool(Setting.SavePath.value) if sys.platform == "win32" else bool(Setting.GetCachePath())
            if hasDiskRoot:
                allPaths = [imgPath, waifuPath]
                for cacheDir in allPaths:
                    if os.path.isdir(cacheDir):
                        shutil.rmtree(cacheDir, True)
                TaskCache().RemoveCacheDiskByPrefixes(allPaths)
            TaskCache().ClearMemData(self.bookId)
        self.UpdateFavoriteIcon()

    def OpenReadImg(self, modelIndex):
        index = modelIndex.row()
        item = self.epsListWidget.item(index)
        if not item:
            return
        book = BookMgr().GetBook(self.bookId)
        if not book:
            return
        assert isinstance(book, Book)
        loadIndex = self.pageBox.currentIndex()
        epsId = (book.epsCount - loadIndex*book.epsLimit) - index - 1
        self.OpenReadIndex(epsId)

    def OpenReadImg2(self, modelIndex):
        index = modelIndex.row()
        item = self.listWidget.item(index)
        if not item:
            return
        book = BookMgr().GetBook(self.bookId)
        if not book:
            return
        assert isinstance(book, Book)
        if not QtOwner().downloadView.IsDownloadEpsId(self.bookId, index):
            QtOwner().ShowError(Str.GetStr(Str.NotDownload))
            return
        self.OpenReadIndex(index, isOffline=True)

    def OpenReadIndex(self, epsId, pageIndex=-1, isOffline=False):
        QtOwner().OpenReadView(self.bookId, epsId, pageIndex=pageIndex, isOffline=isOffline)
        # self.stackedWidget.setCurrentIndex(1)

    def StartRead(self):
        if self.lastEpsId >= 0:
            self.OpenReadIndex(self.lastEpsId, self.lastIndex)
        else:
            self.OpenReadIndex(0)
        return

    def StartRead2(self):
        if self.lastEpsId >= 0:
            if not QtOwner().downloadView.IsDownloadEpsId(self.bookId, self.lastEpsId):
                QtOwner().ShowError(Str.GetStr(Str.NotDownload))
                return
            self.OpenReadIndex(self.lastEpsId, self.lastIndex, isOffline=True)
        else:
            if not QtOwner().downloadView.IsDownloadEpsId(self.bookId, 0):
                QtOwner().ShowError(Str.GetStr(Str.NotDownload))
                return
            self.OpenReadIndex(0, isOffline=True)
        return

    def LoadHistory(self):
        info = QtOwner().historyView.GetHistory(self.bookId)
        if not info:
            self.lastEpsId = -1
            self.lastIndex = 0
            self.startRead.setText(Str.GetStr(Str.LookFirst))
            return
        if self.lastEpsId == info.epsId:
            self.lastIndex = info.picIndex
            self.startRead.setText(Str.GetStr(Str.LastLook) + str(self.lastEpsId + 1) + Str.GetStr(Str.Chapter) + str(info.picIndex + 1) + Str.GetStr(Str.Page))
            self.readOffline.setText(Str.GetStr(Str.LastLook) + str(self.lastEpsId + 1) + Str.GetStr(Str.Chapter) + str(info.picIndex + 1) + Str.GetStr(Str.Page))
            return

        # if self.lastEpsId >= 0:
        #     item = self.epsListWidget.item(self.lastEpsId)
        #     if item:
        #         downloadIds = QtOwner().downloadView.GetDownloadCompleteEpsId(self.bookId)
        #         if self.lastEpsId in downloadIds:
        #             item.setBackground(QColor(18, 161, 130))
        #         else:
        #             item.setBackground(QColor(0, 0, 0, 0))

        # item = self.epsListWidget.item(info.epsId)
        # if not item:
        #     return
        # item.setBackground(QColor(238, 162, 164))
        self.lastEpsId = info.epsId
        self.lastIndex = info.picIndex
        self.startRead.setText(Str.GetStr(Str.LastLook) + str(self.lastEpsId + 1) + Str.GetStr(Str.Chapter) + str(info.picIndex + 1) + Str.GetStr(Str.Page))
        self.readOffline.setText(Str.GetStr(Str.LastLook) + str(self.lastEpsId + 1) + Str.GetStr(Str.Chapter) + str(info.picIndex + 1) + Str.GetStr(Str.Page))

    def ClickCategoriesItem(self, modelIndex):
        index = modelIndex.row()
        item = self.categoriesList.item(index)
        if not item:
            return
        widget = self.categoriesList.itemWidget(item)
        text = widget.text()
        # QtOwner().owner.searchForm.SearchCategories(text)
        QtOwner().OpenSearchByCategory2(text)
        return

    def ClickAutorItem(self, modelIndex):
        index = modelIndex.row()
        item = self.autorList.item(index)
        if not item:
            return
        widget = self.autorList.itemWidget(item)
        text = widget.text()
        # QtOwner().owner.searchForm.SearchAutor(text)
        QtOwner().OpenSearch2(text, True, False, False, False, False, True, False)
        return
    #

    def ClickTagsItem(self):
        text = self.sender().text()
        # QtOwner().owner.searchForm.SearchTags(text)
        QtOwner().OpenSearch2(text, True, False, False, False, True, False, False)
        return

    def CopyClickTagsItem(self):
        text = self.sender().text()
        QtOwner().CopyText(text)

    def CopyClickCategoriesItem(self, pos):
        index = self.categoriesList.indexAt(pos)
        item = self.categoriesList.itemFromIndex(index)
        if item:
            widget = self.categoriesList.itemWidget(item)
            text = widget.text()
            QtOwner().CopyText(text)

    def CopyClickAutorItem(self, pos):
        index = self.autorList.indexAt(pos)
        item = self.autorList.itemFromIndex(index)
        if index.isValid() and item:
            widget = self.autorList.itemWidget(item)
            text = widget.text()
            QtOwner().CopyText(text)

    def ShowMenu(self):
        if not self.bookName:
            return
        if not self.bookId:
            return
        toolMenu = QMenu(self.uploadButton)
        toolMenu.clear()
        title = self.bookName
        if not title:
            return
        nasDict = QtOwner().owner.nasView.nasDict
        action = toolMenu.addAction(Str.GetStr(Str.NetNas))
        action.setEnabled(False)

        if not nasDict:
            action = toolMenu.addAction(Str.GetStr(Str.CvSpace))
            action.setEnabled(False)
        else:
            for k, v in nasDict.items():
                action = toolMenu.addAction(v.showTitle)
                if QtOwner().nasView.IsInUpload(k, self.bookId):
                    action.setEnabled(False)
                action.triggered.connect(partial(self.NasUploadHandler, k, self.bookId))
        toolMenu.exec(QCursor().pos())

    def NasUploadHandler(self, nasId, bookId):
        book = BookMgr().GetBook(bookId)
        if book:
            QtOwner().nasView.AddNasUploadCacheByBook(nasId, book)
        return
    
    def eventFilter(self, obj, event):
        if event.type() == QEvent.MouseButtonPress:
            if event.button() == Qt.LeftButton:
                if obj == self.picture:
                    if self.pictureData:
                        QtOwner().OpenWaifu2xTool(self.pictureData)
                elif obj == self.user_icon:
                    if self.userIconData:
                        QtOwner().OpenWaifu2xTool(self.userIconData)
                elif obj == self.user_name:
                    QtOwner().OpenSearchByCreate(self.user_name.text())
                return True
            else:
                return False
        else:
            return super(self.__class__, self).eventFilter(obj, event)

    def keyPressEvent(self, ev):
        key = ev.key()
        if Qt.Key_Escape == key:
            self.close()
        return super(self.__class__, self).keyPressEvent(ev)
