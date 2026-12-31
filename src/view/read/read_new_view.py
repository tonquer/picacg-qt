from __future__ import annotations
from typing import TYPE_CHECKING

from view.read.read_new_frame import ReadNewFrame
from view.read.read_new_graphics import ReadNewGraphics
from view.read.read_new_task import ReadNewTask
from view.read.read_new_tool import ReadNewTool
from view.setting.setting_binding import BindSpin


import os
import time
from functools import partial

from PySide6 import QtWidgets
from PySide6.QtCore import Qt, QSize, QEvent, QMimeData
from PySide6.QtGui import QPixmap, QImage, QCursor
from PySide6.QtWidgets import QMenu, QApplication, QFileDialog

from config import config
from config.setting import Setting
from qt_owner import QtOwner
from server import req, Status, Log
from task.qt_task import QtTaskBase
from task.task_local import LocalData
from tools.book import BookMgr
from tools.str import Str
from tools.tool import time_me, ToolUtil
from view.download.download_item import DownloadItem, DownloadEpsItem

# 每个图片预取队列最多同时下载 5 张，避免较大的预取范围占满下载线程和网络连接池。
PICTURE_PREFETCH_CONCURRENCY = 5


class ReadNewView(QtWidgets.QWidget):

    def __init__(self):
        super(self.__class__, self).__init__()
        self.readTask = ReadNewTask(self)

        self.bookId = ""
        self.token = ""
        self.epsId = 0
        self.resetCnt = config.ResetCnt

        # self.pictureData: dict[int, QtFileData] = {}
        self.maxPic = 0
        # desktop = QGuiApplication.primaryScreen().geometry()
        # self.resize(desktop.width() // 4 * 3, desktop.height() - 100)
        # self.move(desktop.width() // 8, 0)

        self.gridLayout = QtWidgets.QGridLayout(self)
        self.gridLayout.setSpacing(0)
        self.gridLayout.setContentsMargins(0, 0, 0, 0)
        self.frame = ReadNewFrame(self)
        self.qtTool.comboBox.currentIndexChanged.connect(self.qtTool.ChangeReadMode2)
        # self.gridLayout.addWidget(self.scrollArea)
        self.gridLayout.addWidget(self.frame)
        self.setMinimumSize(300, 300)
        self.category = []
        self.tags = []
        self.isInit = False
        self.epsName = ""

        # self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        # self.customContextMenuRequested.connect(self.SelectMenu)
        self.isShowMenu = False

        # self.stripModel = ReadMode(Setting.LookReadMode.value)
        # self.frame.scrollArea.initReadMode = self.stripModel

        # self.ChangeReadMode(Setting.LookReadMode.value)
        self.qtTool.ChangeReadMode(self.scrollArea._mode.value)
        self.qtTool.turnSpeed.setValue(Setting.TurnSpeed.value / 1000)
        self.qtTool.turnSpeed.valueChanged.connect(self.SwitchTurnSpeed)
        self.qtTool.scrollSpeed.setValue(Setting.ScrollSpeed.value)
        self.qtTool.scrollInitSpeed.setValue(Setting.ScrollInitSpeed.value)

        for binding in (BindSpin(Setting.ScrollInitSpeed, self.qtTool.scrollInitSpeed),
        BindSpin(Setting.ScrollSpeed, self.qtTool.scrollSpeed)):
            binding.signal.connect(partial(QtOwner().settingView._SaveSettingBinding, binding))
        # self.qtTool.scrollTime.setValue(Setting.ScrollTime.value)
        self.pageIndex = -1
        self.isOffline = False
        self.isLocal = False
        self._cacheBook = None
        self.lastPath = ""
        self._prefetchChapter = None
        self._prefetchCount = 0
        self._prefetchNextIndex = 0
        self._prefetchActive = 0
        self._prefetchReady = False
        self._prefetchChapterMax = 0
        # QtOwner().owner.WindowsSizeChange.connect(self.qtTool.ClearQImage)
        self.menuPos = None

    def mousePressEvent(self, event):
        if event.button() in (Qt.BackButton, Qt.ForwardButton):
            self.scrollArea.handle_side_button(event.button() == Qt.ForwardButton)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() in (Qt.BackButton, Qt.ForwardButton):
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def SwitchTurnSpeed(self):
        Setting.TurnSpeed.SetValue(int(self.qtTool.turnSpeed.value() * 1000))

    @property
    def curIndex(self):
        return self.scrollArea._cur_idx

    @property
    def cacheBook(self):
        if self._cacheBook:
            if self._cacheBook.eps:
                if self.epsId >= 0 and self.epsId < len(self._cacheBook.eps):
                    return self._cacheBook.eps[self.epsId]
        return self._cacheBook

    @property
    def scrollArea(self) -> ReadNewGraphics:
        return self.frame.scrollArea

    def retranslateUi(self, View):
        self.qtTool.retranslateUi(self.qtTool)

    def SelectMenu(self, view):
        self.menuPos = QCursor.pos()
        # TODO bug: 现在opengl全屏模式下无法显示右键菜单
        if view:
            popMenu = QMenu(view)
            # popMenu.setWindowFlag(popMenu.windowFlags() | Qt.SubWindow)
        else:
            popMenu = QMenu(self)
        # popMenu.setWindowFlags(popMenu.windowFlags() | Qt.ToolTip | Qt.FramelessWindowHint)

        action = popMenu.addAction(Str.GetStr(Str.Menu) + "(F12)")
        action.triggered.connect(self.ShowAndCloseTool)

        action = popMenu.addAction(Str.GetStr(Str.FullSwitch) + "(F11)")
        action.triggered.connect(self.qtTool.FullScreen)

        if config.CanWaifu2x:
            if Setting.IsOpenWaifu.value:
                action = popMenu.addAction(Str.GetStr(Str.CloseAutoWaifu2x))
            else:
                action = popMenu.addAction(Str.GetStr(Str.OpenAutoWaifu2x))
            action.triggered.connect(self.qtTool.checkBox.click)

        item = self.scrollArea.get_cur_pos_item(self.menuPos)
        if item:
            if not item.is_cur_is_waifu2x:
                action = popMenu.addAction(Str.GetStr(Str.OpenCurWaifu2x) + "(F2)")
                action.triggered.connect(partial(self.scrollArea.open_waifu2x_state, item.index))
            else:
                action = popMenu.addAction(Str.GetStr(Str.CloseCurWaifu2x) + "(F2)")
                action.triggered.connect(partial(self.scrollArea.close_waifu2x_state, item.index))

        action = popMenu.addAction(Str.GetStr(Str.ToggleDoublePageAlign) + "(F10)")
        action.triggered.connect(self.scrollArea.change_double_page)

        menu2 = popMenu.addMenu(Str.GetStr(Str.ReadMode))

        def AddReadMode(name, value):
            action = menu2.addAction(name)
            action.triggered.connect(partial(self.qtTool.ChangeReadMode, value))
            if self.scrollArea._mode.value == value:
                action.setCheckable(True)
                action.setChecked(True)

        AddReadMode(Str.GetStr(Str.UpDownScroll), 0)
        AddReadMode(Str.GetStr(Str.Default), 1)
        AddReadMode(Str.GetStr(Str.LeftRightDouble), 2)
        AddReadMode(Str.GetStr(Str.RightLeftDouble), 3)
        AddReadMode(Str.GetStr(Str.LeftRightScroll), 4)
        AddReadMode(Str.GetStr(Str.RightLeftScroll), 5)
        # AddReadMode(Str.GetStr(Str.RightLeftDouble2), 6)
        AddReadMode(Str.GetStr(Str.SameWight), 6)
        # AddReadMode(Str.GetStr(Str.RightLeftScroll2), 8)

        menu3 = popMenu.addMenu(Str.GetStr(Str.Scale) + "(- +)")

        def AddScaleMode(name, value):
            action = menu3.addAction(name)
            action.triggered.connect(partial(self.qtTool.ScalePicture2, value))
            if round(self.scrollArea._zoom * 100) == value:
                action.setCheckable(True)
                action.setChecked(True)

        AddScaleMode("50%", 50)
        AddScaleMode("60%", 60)
        AddScaleMode("70%", 70)
        AddScaleMode("80%", 80)
        AddScaleMode("90%", 90)
        AddScaleMode("100%", 100)
        AddScaleMode("120%", 120)
        AddScaleMode("140%", 140)
        AddScaleMode("160%", 160)
        AddScaleMode("180%", 180)
        AddScaleMode("200%", 200)

        menu3 = popMenu.addMenu(Str.GetStr(Str.SwitchPage) + "(← →)")
        action = menu3.addAction(Str.GetStr(Str.LastChapter))
        action.triggered.connect(self.qtTool.OpenLastEps)
        action = menu3.addAction(Str.GetStr(Str.NextChapter))
        action.triggered.connect(self.qtTool.OpenNextEps)

        menu4 = popMenu.addMenu(Str.GetStr(Str.Copy))
        action = menu4.addAction(Str.GetStr(Str.CopyPicture) + "(F1)")
        action.triggered.connect(self.CopyPicture)

        action = menu4.addAction(Str.GetStr(Str.CopyFile) + "(F3)")
        action.triggered.connect(self.CopyFile)

        action = menu4.addAction(Str.GetStr(Str.CopyFileLast) + "(F4)")
        action.triggered.connect(self.CopyLastFile)

        action = popMenu.addAction(Str.GetStr(Str.AutoScroll) + "(F5)")
        action.triggered.connect(self.qtTool.SwitchScrollAndTurn)

        action = popMenu.addAction(Str.GetStr(Str.Exit) + "(Esc)")
        action.triggered.connect(self.Close)

        index = self.scrollArea.index_at_by_global_pos(self.menuPos)
        if index < 0:
            index = self.scrollArea._cur_idx
        if index >= 0:
            action = popMenu.addAction(f"{index+1}/{self.maxPic}")
            action.setEnabled(False)

        self.isShowMenu = True
        popMenu.exec_(QCursor.pos())
        self.isShowMenu = False
        self.menuPos = None

    @property
    def qtTool(self) -> ReadNewTool:
        return self.frame.qtTool

    def Close(self):
        self.ReturnPage()
        # self.frame.scrollArea.ClearPixItem()
        self.Clear()
        if QtOwner().owner.windowState() == Qt.WindowFullScreen:
            self.qtTool.FullScreen(True)
        QtOwner().CloseReadView()
        self.scrollArea.clear_all_item()

    def Stop(self):
        self.frame.process.timer.stop()
        self.frame.process2.timer.stop()

    def Clear(self):
        Setting.TurnSpeed.SetValue(int(self.qtTool.turnSpeed.value() * 1000))
        Setting.ScrollSpeed.SetValue(int(self.qtTool.scrollSpeed.value()))
        Setting.ScrollInitSpeed.SetValue(int(self.qtTool.scrollInitSpeed.value()))
        # Setting.ScrollTime.SetValue(int(self.qtTool.scrollTime.value()))
        self.qtTool.UpdateText("")
        self.frame.UpdateProcessBar(None)
        self.frame.UpdateProcessBar2(None)
        # self.qtTool.CloseScrollAndTurn()
        self.bookId = ""
        self.epsId = 0
        self.maxPic = 0
        self.frame.oldValue = 0
        self._prefetchChapter = None
        self._prefetchCount = 0
        self._prefetchNextIndex = 0
        self._prefetchActive = 0
        self._prefetchReady = False
        self._prefetchChapterMax = 0
        QtOwner().SetSubTitle("")
        self.scrollArea.clear_all_item()
        self.readTask.ClearTask()
        self.readTask.ClearDownload()
        self.readTask.ClearQImageTask()

    def OpenPage(self, bookId, epsId, pageIndex=-1, isOffline=False):
        if not bookId:
            return
        self.scrollArea.update_backgroud()
        self.isOffline = isOffline
        self.isLocal = False
        self._cacheBook = None
        self.Clear()
        info = BookMgr().GetBook(bookId)
        if info:
            self.category = list(info.categories or [])
            self.tags = list(info.tags or [])
        else:
            self.category = []
            self.tags = []
        self.qtTool.ClearManualSrOverride()

        self.qtTool.checkBox.setChecked(Setting.IsOpenWaifu.value)
        self.qtTool.preDownWaifu2x.setChecked(Setting.PreDownWaifu2x.value)
        self.qtTool.curWaifu2x.setChecked(Setting.IsOpenWaifu.value)
        self.qtTool.SetData(isInit=True)
        self.qtTool.SetData()

        # self.qtTool.show()
        self.bookId = bookId
        self.epsId = epsId
        self.pageIndex = pageIndex

        self.qtTool.isMaxFull = self.window().isMaximized()
        if Setting.LookReadFull.value:
            QtOwner().owner.showFullScreen()
            self.qtTool.fullButton.setText(Str.GetStr(Str.ExitFullScreen))

        QtOwner().ShowLoading()

        # 开始加载
        self.InitDownload()

        if config.IsTips:
            config.IsTips = 0
            self.frame.InitHelp()

    def _GetLocalBookCategories(self, v):
        categories = []
        seen = set()

        def _append(raw):
            if not raw:
                return
            if isinstance(raw, str):
                items = [part.strip() for part in raw.replace("，", ",").split(",")]
            elif isinstance(raw, (list, tuple, set)):
                items = [str(part).strip() for part in raw if part is not None]
            else:
                items = [str(raw).strip()]
            for item in items:
                if item and item not in seen:
                    seen.add(item)
                    categories.append(item)

        if v is not None:
            owner = QtOwner().owner
            localView = getattr(owner, "localReadView", None) if owner is not None else None
            if localView is not None:
                candidateIds = []
                for bid in (getattr(v, "id", ""), getattr(v, "main_id", "")):
                    if bid and bid not in candidateIds:
                        candidateIds.append(bid)
                getCats = getattr(localView, "GetBookCategories", None)
                bookCatMap = getattr(localView, "bookCategory", None)
                for bid in candidateIds:
                    if callable(getCats):
                        _append(getCats(bid))
                    elif isinstance(bookCatMap, dict):
                        _append(bookCatMap.get(bid, []))

            _append(getattr(v, "category", ""))
            curBook = self.cacheBook
            if curBook is not None and curBook is not v:
                _append(getattr(curBook, "category", ""))

        return categories

    def OpenLocalPage(self, v, epsId=0, pageIndex=-1):
        if not v:
            return
        self.Clear()
        self.scrollArea.update_backgroud()

        assert isinstance(v, LocalData)
        self.epsId = epsId
        self._cacheBook = v
        self.pageIndex = self.cacheBook.lastIndex
        if pageIndex >= 0:
            self.pageIndex = pageIndex

        self.isOffline = False
        self.isLocal = True
        self.category = self._GetLocalBookCategories(v)
        self.tags = []
        self.qtTool.ClearManualSrOverride()

        self.qtTool.checkBox.setChecked(Setting.IsOpenWaifu.value)
        self.qtTool.preDownWaifu2x.setChecked(Setting.PreDownWaifu2x.value)
        self.qtTool.curWaifu2x.setChecked(Setting.IsOpenWaifu.value)
        self.qtTool.SetData(isInit=True)
        self.qtTool.SetData()

        # self.qtTool.show()
        self.bookId = self.cacheBook.id

        self.qtTool.isMaxFull = self.window().isMaximized()
        if Setting.LookReadFull.value:
            QtOwner().owner.showFullScreen()
            self.qtTool.fullButton.setText(Str.GetStr(Str.ExitFullScreen))

        QtOwner().ShowLoading()

        # 开始加载
        self.InitDownload()

        if config.IsTips:
            config.IsTips = 0
            self.frame.InitHelp()

    def ReturnPage(self):
        self.AddHistory()
        # QtOwner().owner.bookInfoForm.LoadHistory()
        return

    def StartLoadPicUrlBack(self, raw, v):
        st = raw["st"]
        QtOwner().CloseLoading()
        if st == Status.Error or st == Str.SpaceEps:
            QtOwner().ShowError(Str.GetStr(st))
            return

        maxPic = raw.get("maxPic")
        if not maxPic or self.maxPic > 0:
            return
        self.maxPic = maxPic
        title = raw.get("title", "")
        self.epsName = title
        self.qtTool.InitSlider(self.maxPic)
        self.scrollArea.init_all_image(self.maxPic, self.pageIndex)
        self.qtTool.UpdateSlider()
        self.AddHistory()
        return

    def AddHistory(self):
        if self.maxPic <= 0 or self.curIndex < 0:
            return
        if self.isLocal:
            if not self.cacheBook:
                return
            assert isinstance(self.cacheBook, LocalData)
            self.cacheBook.lastIndex = self.curIndex
            self.cacheBook.lastReadTime = int(time.time())
            if self._cacheBook.eps:
                self._cacheBook.lastReadTime = int(time.time())
                QtOwner().localReadView.UpdateLastTick(self._cacheBook.id)
                QtOwner().localReadView.AddEpsDataToDB(self._cacheBook.id, self.cacheBook.id)
            else:
                QtOwner().localReadView.AddDataToDB(self.cacheBook.id)
        else:
            if not self.bookId:
                return
            bookName, url, path = self.GetHistoryBookInfo()
            QtOwner().historyView.AddHistory(self.bookId, bookName, self.epsId, self.curIndex, url, path)
        return

    def GetHistoryBookInfo(self):
        # 按正在阅读的 bookId 取书名和封面，不能读 bookInfoView：
        # 从“漫画详情2”打开时，bookInfoView 还停留在另一本书上
        info = BookMgr().GetBook(self.bookId)
        if info:
            thumb = info.thumb or {}
            return info.title, thumb.get("fileServer", ""), thumb.get("path", "")
        old = QtOwner().historyView.GetHistory(self.bookId)
        if old:
            return old.name, old.url, old.path
        return "", "", ""

    def ShowAndCloseTool(self):
        if self.qtTool.isHidden():
            self.qtTool.show()
        else:
            self.qtTool.hide()

    def InitDownload(self):
        if self.isLocal:
            assert isinstance(self.cacheBook, LocalData)
            raw = {"st": Status.Ok, "maxPic": self.cacheBook.picCnt, "title": self.cacheBook.title}
            self.StartLoadPicUrlBack(raw, "")
        elif not self.isOffline:
            self.readTask.AddDownloadBook(self.bookId, self.epsId, 0, statusBack=self.StartLoadPicUrlBack, backParam=0,
                                 isInit=True)
        else:
            bookInfo = BookMgr().GetBook(self.bookId)
            downInfo = QtOwner().downloadView.GetDownloadEpsInfo(self.bookId, self.epsId)
            if not bookInfo or not downInfo:
                QtOwner().CloseLoading()
                QtOwner().ShowError(Str.GetStr(Str.FileError))
            else:
                assert isinstance(downInfo, DownloadEpsItem)
                raw = {"st": Status.Ok, "maxPic": downInfo.picCnt, "title": downInfo.epsTitle}
                self.StartLoadPicUrlBack(raw, "")

    def CopyFile(self):
        if self.menuPos:
            info = self.scrollArea.get_cur_pos_item(self.menuPos)
        else:
            info = self.scrollArea.get_cur_item()
        if not info:
            return
        raw_buf = info.get_raw_bytes()
        if not raw_buf and not info._waifu_buf and info.pixmap is None:
            return

        if info._waifu_buf:
            _, _, mat, _ = ToolUtil.GetPictureSize(info._waifu_buf)
            mat = mat or info.fmt or "png"
            path = "{}_{}_waifu2x.{}".format(self.bookId, info.index + 1, mat)
            data = info._waifu_buf
        elif raw_buf:
            _, _, mat, _ = ToolUtil.GetPictureSize(raw_buf)
            mat = mat or info.fmt or "jpg"
            path = "{}_{}.{}".format(self.bookId, info.index + 1, mat)
            data = raw_buf
        else:
            from PySide6.QtCore import QBuffer, QByteArray, QIODevice
            ba = QByteArray()
            buf = QBuffer(ba)
            buf.open(QIODevice.WriteOnly)
            info.pixmap.save(buf, "PNG")
            buf.close()
            data = bytes(ba)
            path = "{}_{}.png".format(self.bookId, info.index + 1)
        if not data:
            return
        try:
            if self.lastPath:
                path = os.path.join(self.lastPath, path)
            filepath = QFileDialog.getSaveFileName(self, Str.GetStr(Str.Save), path, "Image Files(*.jpg *.png *.webp *.gif *.jxl *.avif *.heif *.heic *.tiff *.jp2 *.tga);;All Files(*)")
            if filepath and len(filepath) >= 1:
                name = filepath[0]
                if not name:
                    return
                self.lastPath = os.path.dirname(name)
                with open(name, "wb") as f:
                    f.write(data)
                QtOwner().ShowMsg(Str.GetStr(Str.SaveSuc))
        except Exception as es:
            Log.Error(es)

    def CopyLastFile(self):
        if self.menuPos:
            info = self.scrollArea.get_cur_pos_item(self.menuPos)
        else:
            info = self.scrollArea.get_cur_item()
        if not info:
            return
        raw_buf = info.get_raw_bytes()
        if not raw_buf and not info._waifu_buf and info.pixmap is None:
            return

        if info._waifu_buf:
            _, _, mat, _ = ToolUtil.GetPictureSize(info._waifu_buf)
            mat = mat or info.fmt or "png"
            path = "{}_{}_waifu2x.{}".format(self.bookId, info.index + 1, mat)
            data = info._waifu_buf
        elif raw_buf:
            _, _, mat, _ = ToolUtil.GetPictureSize(raw_buf)
            mat = mat or info.fmt or "jpg"
            path = "{}_{}.{}".format(self.bookId, info.index + 1, mat)
            data = raw_buf
        else:
            from PySide6.QtCore import QBuffer, QByteArray, QIODevice
            ba = QByteArray()
            buf = QBuffer(ba)
            buf.open(QIODevice.WriteOnly)
            info.pixmap.save(buf, "PNG")
            buf.close()
            data = bytes(ba)
            path = "{}_{}.png".format(self.bookId, info.index + 1)
        if not data:
            return
        try:
            if self.lastPath:
                name = os.path.join(self.lastPath, path)
            else:
                filepath = QFileDialog.getSaveFileName(self, Str.GetStr(Str.Save), path, "Image Files(*.jpg *.png *.webp *.gif *.jxl *.avif *.heif *.heic *.tiff *.jp2 *.tga);;All Files(*)")
                if filepath and len(filepath) >= 1:
                    name = filepath[0]
                    if not name:
                        return
                    self.lastPath = os.path.dirname(name)
                else:
                    return

            with open(name, "wb") as f:
                f.write(data)
            QtOwner().ShowMsg(Str.GetStr(Str.SaveSuc))
        except Exception as es:
            Log.Error(es)

    def CopyPicture(self):
        if self.menuPos:
            info = self.scrollArea.get_cur_pos_item(self.menuPos)
        else:
            info = self.scrollArea.get_cur_item()
        if not info:
            return
        raw_buf = info.get_raw_bytes()
        if not raw_buf and not info._waifu_buf:
            if info.pixmap is not None and not info.pixmap.isNull():
                QApplication.clipboard().setPixmap(info.pixmap)
                QtOwner().ShowMsg(Str.GetStr(Str.CopySuc))
            return
        if info._waifu_buf:
            data = info._waifu_buf
        else:
            data = raw_buf
        from tools.image_codec import DecodeBytesToQImage
        p = DecodeBytesToQImage(data)
        if p.isNull() and info.pixmap is not None and not info.pixmap.isNull():
            QApplication.clipboard().setPixmap(info.pixmap)
        else:
            clipboard = QApplication.clipboard()
            clipboard.setImage(p)
        QtOwner().ShowMsg(Str.GetStr(Str.CopySuc))
        return