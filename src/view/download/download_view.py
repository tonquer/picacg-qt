import os
import shutil
import time
from functools import partial

from PySide6 import QtWidgets
from PySide6.QtCore import Qt, QTimer, QUrl, QSize
from PySide6.QtGui import QCursor, QDesktopServices, QAction, QIcon
from PySide6.QtWidgets import QHeaderView, QAbstractItemView, QMenu, QTableWidgetItem

from component.dialog.bika_message_dialog import BikaMessageDialog
from component.scroll.touch_scroll import InstallSmoothScroll

from config import config
from config.setting import Setting
from interface.ui_download import Ui_Download
from qt_owner import QtOwner
from server.sql_server import SqlServer
from task.qt_task import QtTaskBase
from tools.langconv import ToZhHans
from tools.book import BookMgr, Book
from tools.log import Log
from tools.status import Status
from tools.str import Str
from tools.tool import ToolUtil
from view.download.download_db import DownloadDb
from view.download.download_format_widget import DownloadFormatWidget
from view.download.download_item import DownloadItem
from view.download.download_status import DownloadStatus


class DownloadView(QtWidgets.QWidget, Ui_Download, DownloadStatus):
    def __init__(self):
        super(self.__class__, self).__init__()
        Ui_Download.__init__(self)
        DownloadStatus.__init__(self)
        self.setupUi(self)
        InstallSmoothScroll(self.tableWidget, vertical=True, horizontal=True)

        # if config.Language == "English":
        #     HorizontalHeaderLabels = ["id", "Title", "Download Status", "Download Progress", "Download Chapters", "Download Speed", "Convert Progress", "Covert Chapters", "Covert Time", "Convert Status"]
        # else:
        #     HorizontalHeaderLabels = ["id", "标题", "下载状态", "下载进度", "下载章节", "下载速度", "转换进度", "转换章节", "转换耗时", "转换状态"]

        # self.tableWidget.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.tableWidget.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tableWidget.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tableWidget.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tableWidget.setAlternatingRowColors(True)
        self.tableWidget.verticalHeader().setVisible(False)
        self.tableWidget.verticalHeader().setDefaultSectionSize(34)
        self.tableWidget.setShowGrid(False)
        self.tableWidget.setColumnCount(11)
        # self.tableWidget.setHorizontalHeaderLabels(HorizontalHeaderLabels)
        self.timer = QTimer(self.tableWidget)
        self.timer.setInterval(2000)
        self.timer.timeout.connect(self.TimeOutHandler)

        self.failTimer = QTimer(self.tableWidget)
        self.failTimer.setInterval(60*1000)
        self.failTimer.timeout.connect(self.CheckFailReDownload)

        self._dbFlushTimer = QTimer(self.tableWidget)
        self._dbFlushTimer.setSingleShot(True)
        self._dbFlushTimer.setInterval(500)
        self._dbFlushTimer.timeout.connect(self.FlushDirtyTasksToDB)

        self._searchTimer = QTimer(self.tableWidget)
        self._searchTimer.setSingleShot(True)
        self._searchTimer.setInterval(150)
        self._searchTimer.timeout.connect(self._FlushSearchText)

        # self.settings = QSettings('download.ini', QSettings.IniFormat)
        # self.InitSetting()

        self.tableWidget.customContextMenuRequested.connect(self.SelectMenu)

        self.tableWidget.doubleClicked.connect(self.OpenBookInfo)

        self.tableWidget.horizontalHeader().sectionClicked.connect(self.Sort)
        self.allNewBookIds = set()
        self.updateNew.clicked.connect(self.UpdateAllNewBook)
        self.order = {}
        self.radioButton.setChecked(Setting.DownloadAuto.value)
        self.redownloadRadio.clicked.connect(self.SwitchReDownload)
        self.skipSpaceRadio.clicked.connect(self.SwitchSkipSpace)
        self.skipPic.clicked.connect(self.SwitchSkipPic)
        self.needLoadBookID = []
        self._dbLoaded = False
        self._pendingDelIds = set()
        self.tableWidget.setColumnHidden(0, True)
        header = self.tableWidget.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.Interactive)
        header.setStretchLastSection(True)
        self.tableWidget.setColumnWidth(0, 72)
        self.tableWidget.setColumnWidth(1, 140)
        self.tableWidget.setColumnWidth(2, 220)
        self.tableWidget.setColumnWidth(3, 78)
        self.tableWidget.setColumnWidth(4, 78)
        self.tableWidget.setColumnWidth(5, 82)
        self.tableWidget.setColumnWidth(6, 86)
        self.tableWidget.setColumnWidth(7, 78)
        self.tableWidget.setColumnWidth(8, 78)
        self.tableWidget.setColumnWidth(9, 78)
        self.comboBox.currentIndexChanged.connect(self.CheckHideItem)
        self.lineEdit.textChanged.connect(self._OnSearchTextEdited)
        self.searchText = ""
        self.formatButton.clicked.connect(self.OpenFormatWidget)
        self.db.LoadDownloadAsync(self._OnDownloadLoaded)

    def _OnSearchTextEdited(self, _text):
        self._searchTimer.start()

    def _FlushSearchText(self):
        self.SearchTextChange(self.lineEdit.text())

    def _OnDownloadLoaded(self, datas):
        self._dbLoaded = True
        if not datas:
            return
        self.tableWidget.setUpdatesEnabled(False)
        try:
            for task in datas.values():
                if task.bookId in self._pendingDelIds or task.bookId in self.downloadDict:
                    continue
                self.downloadDict[task.bookId] = task
                if not task.epsIds:
                    Log.Warn("not fond task, epsIds, bookId:{}, title:{}".format(task.bookId, task.title))
                    continue
                self.needLoadBookID.append(task.bookId)

                rowCont = self.tableWidget.rowCount()
                task.tableRow = rowCont
                self.tableWidget.insertRow(rowCont)
                self.RepairData(task)
                self.UpdateTableItem(task)
        finally:
            self.tableWidget.setUpdatesEnabled(True)
        if self.searchText or self.comboBox.currentIndex() != 0:
            self.CheckHideItem()

    def OpenFormatWidget(self):
        widget = DownloadFormatWidget(QtOwner().owner)
        widget.exec()

    # 修复下数据
    def RepairData(self, task):
        assert isinstance(task, DownloadItem)
        task.status = self.GetNewStatus(task.status)
        task.convertStatus = self.GetNewStatus(task.convertStatus)
        if task.status != task.Success:
            task.status = task.Pause
        if task.convertStatus != task.ConvertSuccess:
            task.convertStatus = task.Pause

        for info in task.epsInfo.values():
            # 如果下载完成了，要修改下 curPreDownloadIndex和 curPreConvertId
            if task.status == task.Success:
                info.curPreDownloadIndex = info.picCnt
            if task.convertStatus == task.ConvertSuccess:
                info.curPreConvertId = info.picCnt
        return

    def GetNewStatus(self, status):
        if isinstance(status, int):
            return status
        text = str(status or "")
        if text.isnumeric():
            return int(text)
        # 兼容老數據
        infos = [DownloadItem.Success, DownloadItem.Downloading, DownloadItem.Waiting, Str.ReadingPicture, Str.Reading, Str.ReadingEps, Str.NotFound,
         DownloadItem.Pause, DownloadItem.Error, DownloadItem.ConvertSuccess, DownloadItem.Converting]
        for i in infos:
            if Str.GetStr(i) == text:
                return i
        return DownloadItem.Pause

    def Close(self):
        self.timer.stop()
        self.failTimer.stop()
        self.FlushDirtyTasksToDB()

    def Init(self):
        self.timer.start()
        self.failTimer.start()
        self.redownloadRadio.setCheckable(True)
        self.redownloadRadio.setChecked(bool(Setting.IsReDownload.value))
        self.skipSpaceRadio.setCheckable(True)
        self.skipSpaceRadio.setChecked(bool(Setting.IsSkipSpace.value))
        self.skipPic.setCheckable(True)
        self.skipPic.setChecked(bool(Setting.IsSkipPic.value))

    def GetDownloadEpsInfo(self, bookId, epsId):
        info = self.GetDownloadInfo(bookId)
        if not info:
            return False
        return info.epsInfo.get(epsId)

    def GetDownloadInfo(self, bookId):
        return self.downloadDict.get(bookId)

    def IsDownloadEpsId(self, bookId, epsId):
        info = self.GetDownloadInfo(bookId)
        if not info:
            return False
        return epsId in info.epsIds

    def GetDownloadEpsId(self, bookId):
        if bookId not in self.downloadDict:
            return []
        return self.downloadDict[bookId].epsIds

    # def GetDownloadCompleteEpsId(self, bookId):
    #     if bookId not in self.downloadDict:
    #         return []
    #     return self.downloadDict[bookId].GetDownloadCompleteEpsId()

    def GetDownloadWaifu2xFilePath(self, bookId, epsId, index):
        if bookId not in self.downloadDict:
            return ""
        task = self.downloadDict[bookId]
        if epsId not in task.epsInfo:
            return ""
        epsTitle = task.epsInfo[epsId].epsTitle
        convertPath = os.path.join(task.convertPath, ToolUtil.GetCanSaveName(epsTitle))
        return os.path.join(convertPath, "{:04}".format(index + 1))

    def GetDownloadFilePath(self, bookId, epsId, index):
        if bookId not in self.downloadDict:
            return ""
        task = self.downloadDict[bookId]
        if epsId not in task.epsInfo:
            return ""
        epsTitle = task.epsInfo[epsId].epsTitle
        savePath = os.path.join(task.savePath, ToolUtil.GetCanSaveName(epsTitle))
        return os.path.join(savePath, "{:04}".format(index + 1))

    def SwitchCurrent(self, **kwargs):
        self.OpenLocalBack()
        pass

    def OpenLocalBack(self):
        if len(self.needLoadBookID) <= 0:
            return
        bookId = self.needLoadBookID.pop(0)
        self.AddSqlTask("book", bookId, SqlServer.TaskTypeCacheBook, callBack=self.SendLocalBack, backParam=bookId)

    def SendLocalBack(self, books, bookID):
        task = self.downloadDict.get(bookID)
        if task:
            self.UpdateTableItem(task)
        self.OpenLocalBack()

    def AddDownload(self, bookId, downloadIds, isWaifu2x=False):
        if not downloadIds:
            return
        Log.Info("add download, book_id={}, eps={}".format(bookId, downloadIds))
        if bookId not in self.downloadDict:
            task = DownloadItem()
            task.bookId = bookId
            self.downloadDict[task.bookId] = task
            downloadIds.sort()
            for epsId in downloadIds:
                if epsId in task.epsIds:
                    continue
                task.epsIds.append(epsId)

            rowCont = self.tableWidget.rowCount()
            task.tableRow = rowCont
            self.tableWidget.insertRow(rowCont)
            self.SetNewStatus(task, task.Waiting)
            if Setting.DownloadAuto.value or isWaifu2x:
                self.SetNewCovertStatus(task, task.Waiting)
        else:
            task = self.downloadDict.get(bookId)
            downloadIds.sort()
            for epsId in downloadIds:
                if epsId in task.epsIds:
                    continue
                task.epsIds.append(epsId)

            if task.status == task.Success:
                self.SetNewStatus(task, task.Waiting)
            if task.convertStatus == task.ConvertSuccess:
                if Setting.DownloadAuto.value or isWaifu2x:
                    self.SetNewCovertStatus(task, task.Waiting)
                else:
                    self.SetNewCovertStatus(task, task.Pause)

        bookInfo = BookMgr().GetBook(bookId)
        if bookInfo is not None:
            if getattr(bookInfo, "categories", None):
                task.categories = list(bookInfo.categories)
            if getattr(bookInfo, "tags", None):
                task.tags = list(bookInfo.tags)

        self._pendingDelIds.discard(bookId)
        self.UpdateTableItem(task)
        task.dirty = False
        self.db.AddDownloadDBAsync(task)
        return True

    def UpdateAllNewBook(self):
        if not self.allNewBookIds:
            QtOwner().ShowError(Str.GetStr(Str.NotUpdateEps))
            return

        downloadIds = {}
        for bookId in self.allNewBookIds:
            task = self.downloadDict.get(bookId)
            if not task:
                continue
            bookInfo = BookMgr().GetBook(bookId)
            if not bookInfo:
                continue

            if len(task.epsIds) >= bookInfo.epsCount:
                continue
            laveEpsId = set(range(0, bookInfo.epsCount)) - set(task.epsIds)
            if not laveEpsId:
                continue
            downloadIds[bookId] = laveEpsId
        if not downloadIds:
            QtOwner().ShowError(Str.GetStr(Str.NotUpdateEps))
            return
        bookNum = len(downloadIds)
        epsNum = sum([len(i) for i in downloadIds.values()])
        if BikaMessageDialog.Confirm(self, '更新章节', "共更新{}本{}章节".format(bookNum, epsNum)):
            for k, v in downloadIds.items():
                self.AddDownload(k, list(v))

    def UpdateTableItem(self, info):
        assert isinstance(info, DownloadItem)
        if info.tableRow < 0:
            return
        localTime = time.localtime(info.tick)

        strTime = time.strftime("%Y-%m-%d %H:%M:%S", localTime)
        self.tableWidget.setItem(info.tableRow, 0, QTableWidgetItem(info.bookId))
        self.tableWidget.setItem(info.tableRow, 1, QTableWidgetItem(strTime))
        item = QTableWidgetItem(info.title)
        item.setToolTip(info.title)
        self.tableWidget.setItem(info.tableRow, 2, item)

        self.tableWidget.setItem(info.tableRow, 6, QTableWidgetItem(info.GetStatusMsg()))

        self.tableWidget.setItem(info.tableRow, 3, QTableWidgetItem("{}/{}".format(str(info.curDownloadPic), str(info.maxDownloadPic))))
        bookInfo = BookMgr().GetBook(info.bookId)
        self.allNewBookIds.discard(info.bookId)
        item2 = QTableWidgetItem("{}/{}".format(str(info.curDownloadEps), str(info.epsCount)))
        if isinstance(bookInfo, Book):
            if len(info.epsIds) < bookInfo.epsCount:
                item2.setIcon(QtOwner().globalNewIcon)
                self.allNewBookIds.add(info.bookId)
        self.tableWidget.setItem(info.tableRow, 4, item2)
        self.tableWidget.setItem(info.tableRow, 5, QTableWidgetItem(info.speedStr))
        self.tableWidget.setItem(info.tableRow, 7, QTableWidgetItem("{}/{}".format(str(info.curConvertCnt), str(info.convertCnt))))
        self.tableWidget.setItem(info.tableRow, 8, QTableWidgetItem("{}/{}".format(str(info.curConvertEps), str(info.convertEpsCnt))))
        self.tableWidget.setItem(info.tableRow, 9, QTableWidgetItem("{}".format(str(info.convertTick))))
        self.tableWidget.setItem(info.tableRow, 10, QTableWidgetItem(info.GetConvertStatusMsg()))
        return
    
    def UpdateSpeed(self, info):
        assert isinstance(info, DownloadItem)
        self.tableWidget.setItem(info.tableRow, 5, QTableWidgetItem(info.speedStr))
        return
    
    def RemoveRecord(self, bookId, syncDb=True):
        task = self.downloadDict.get(bookId)
        if not task:
            return False
        assert isinstance(task, DownloadItem)
        from task.task_download import TaskDownload
        from task.task_waifu2x import TaskWaifu2x
        TaskDownload().Cancel(task.cleanFlag)
        TaskWaifu2x().Cancel(task.cleanFlag)
        if task in self.downloadingList:
            self.downloadingList.remove(task)
        if task in self.downloadList:
            self.downloadList.remove(task)
        if task in self.convertList:
            self.convertList.remove(task)
        if task in self.convertingList:
            self.convertingList.remove(task)
        self._dirtyTasks.discard(task)
        self._pendingDelIds.add(bookId)
        self.downloadDict.pop(bookId)
        if task.tableRow >= 0:
            self.tableWidget.removeRow(task.tableRow)
        if syncDb:
            self.db.DelDownloadDBAsync(bookId)
        return True

    def UpdateTableRow(self):
        count = self.tableWidget.rowCount()
        for i in range(count):
            bookId = self.tableWidget.item(i, 0).text()
            info = self.downloadDict.get(bookId)
            if info:
                info.tableRow = i

    # 右键菜单
    def SelectMenu(self, pos):
        index = self.tableWidget.indexAt(pos)
        openDirAction = QAction(Str.GetStr(Str.OpenDir), self)
        openDirAction.triggered.connect(self.ClickOpenFilePath)

        pauseAction = QAction(Str.GetStr(Str.Pause), self)
        pauseAction.triggered.connect(self.ClickPause)

        removeAction = QAction(Str.GetStr(Str.DeleteRecord), self)
        removeAction.triggered.connect(self.DelRecording)

        removeFileAction = QAction(Str.GetStr(Str.DeleteRecordFile), self)
        removeFileAction.triggered.connect(self.DelRecordingAndFile)

        # self.openDirAction = QAction("打开目录", self)
        # self.openDirAction.triggered.connect(self.ClickOpenFilePath)

        selectEpsAction = QAction(Str.GetStr(Str.SelectEps), self)
        selectEpsAction.triggered.connect(self.ClickDownloadEps)

        startAction = QAction(Str.GetStr(Str.Start), self)
        startAction.triggered.connect(self.ClickStart)

        startConvertAction = QAction(Str.GetStr(Str.StartConvert), self)
        startConvertAction.triggered.connect(self.ClickConvertStart)

        pauseConvertAction = QAction(Str.GetStr(Str.PauseConvert), self)
        pauseConvertAction.triggered.connect(self.ClickConvertPause)

        addLocalAction = QAction(Str.GetStr(Str.ImportLocal), self)
        addLocalAction.triggered.connect(self.ClickAddLocalBook)

        nas = QMenu(Str.GetStr(Str.NetNas))
        nasDict = QtOwner().owner.nasView.nasDict
        if not nasDict:
            action = nas.addAction(Str.GetStr(Str.CvSpace))
            action.setEnabled(False)
        else:
            for k, v in nasDict.items():
                action = nas.addAction(v.showTitle)
                action.triggered.connect(partial(self.NasUploadHandler, k))

        if index.isValid():
            selected = self.tableWidget.selectedIndexes()
            selectRows = set()
            for index in selected:
                selectRows.add(index.row())
            if not selectRows:
                return
            if len(selectRows) == 1:
                # 单选
                row = selectRows.pop()
                col = 0
                bookId = self.tableWidget.item(row, col).text()
                title = self.tableWidget.item(row, 2).text()
                task = self.downloadDict.get(bookId)
                if not task:
                    return

                menu = QMenu(self.tableWidget)

                menu.addAction(openDirAction)
                menu.addAction(selectEpsAction)
                assert isinstance(task, DownloadItem)
                if task.status in [task.Pause, task.Error, task.SpaceEps, task.UnderReviewBook]:
                    menu.addAction(startAction)
                elif task.status in [task.Downloading, task.Waiting]:
                    menu.addAction(pauseAction)

                if task.convertStatus in [task.Converting, task.Waiting]:
                    menu.addAction(pauseConvertAction)
                elif task.convertStatus in [task.Pause, task.Error, task.SpaceEps, task.UnderReviewBook]:
                    menu.addAction(startConvertAction)


            else:
                menu = QMenu(self.tableWidget)
                menu.addAction(startAction)
                menu.addAction(pauseAction)
                menu.addAction(startConvertAction)
                menu.addAction(pauseConvertAction)

            menu.addMenu(nas)
            menu.addAction(addLocalAction)
            menu.addAction(removeAction)
            menu.addAction(removeFileAction)
            menu.exec_(QCursor.pos())
        pass
    
    # def NasUploadHandler(self, title, nasId, bookId):
    #     QtOwner().nasView.AddNasUpload2(title, nasId, bookId)
    #     return

    def NasUploadHandler(self, nasId):
        selected = self.tableWidget.selectedIndexes()
        selectRows = set()
        for index in selected:
            selectRows.add(index.row())
        if not selectRows:
            return
        for row in selectRows:
            col = 0
            bookId = self.tableWidget.item(row, col).text()
            task = self.downloadDict.get(bookId)
            if not task:
                continue
            QtOwner().nasView.AddNasUpload2(task.title, nasId, bookId)

    def ClickOpenFilePath(self):
        selected = self.tableWidget.selectedIndexes()
        selectRows = set()
        for index in selected:
            selectRows.add(index.row())
        if not selectRows:
            return
        # 只去第一个
        row = selectRows.pop()
        col = 0
        bookId = self.tableWidget.item(row, col).text()
        task = self.downloadDict.get(bookId)
        assert isinstance(task, DownloadItem)
        QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(task.savePath)))
        return

    def ClickPause(self):
        selected = self.tableWidget.selectedIndexes()
        selectRows = set()
        for index in selected:
            selectRows.add(index.row())
        if not selectRows:
            return
        for row in selectRows:
            col = 0
            bookId = self.tableWidget.item(row, col).text()
            task = self.downloadDict.get(bookId)
            if not task:
                continue
            if task.status in [task.Success]:
                continue
            self.SetNewStatus(task, task.Pause)
        return

    def ClickConvertPause(self):
        selected = self.tableWidget.selectedIndexes()
        selectRows = set()
        for index in selected:
            selectRows.add(index.row())
        if not selectRows:
            return
        for row in selectRows:
            col = 0
            bookId = self.tableWidget.item(row, col).text()
            task = self.downloadDict.get(bookId)
            if not task:
                continue
            if task.convertStatus in [task.ConvertSuccess]:
                continue
            self.SetNewCovertStatus(task, task.Pause)
        return

    def ClickAddLocalBook(self):
        selected = self.tableWidget.selectedIndexes()
        selectRows = set()
        for index in selected:
            selectRows.add(index.row())
        if not selectRows:
            return
        allFilePath = []
        for row in selectRows:
            col = 0
            bookId = self.tableWidget.item(row, col).text()
            task = self.downloadDict.get(bookId)
            if not task:
                continue
            assert isinstance(task, DownloadItem)
            if task.savePath:
                allFilePath.append(os.path.dirname(task.savePath))
        QtOwner().localReadView.ImportDownloadDirs(allFilePath)
        return
    
    def ClickDownloadEps(self):
        selected = self.tableWidget.selectedIndexes()
        selectRows = set()
        for index in selected:
            selectRows.add(index.row())
        if not selectRows:
            return
        for row in selectRows:
            col = 0
            bookId = self.tableWidget.item(row, col).text()
            task = self.downloadDict.get(bookId)
            if not task:
                continue
            QtOwner().OpenEpsInfo(task.bookId)

        return

    def ClickStart(self):
        selected = self.tableWidget.selectedIndexes()
        selectRows = set()
        for index in selected:
            selectRows.add(index.row())
        if not selectRows:
            return
        for row in selectRows:
            col = 0
            bookId = self.tableWidget.item(row, col).text()
            task = self.downloadDict.get(bookId)
            if not task:
                continue
            if task.status not in [task.Pause, task.Error, task.SpaceEps]:
                continue
            self.SetNewStatus(task, task.Waiting)

            if Setting.DownloadAuto.value:
                if task.convertStatus not in [task.Pause, task.Error, task.SpaceEps]:
                    continue
                self.SetNewCovertStatus(task, task.Waiting)

    def ClickConvertStart(self):
        selected = self.tableWidget.selectedIndexes()
        selectRows = set()
        for index in selected:
            selectRows.add(index.row())
        if not selectRows:
            return
        for row in selectRows:
            col = 0
            bookId = self.tableWidget.item(row, col).text()
            task = self.downloadDict.get(bookId)
            if not task:
                continue
            if task.convertStatus not in [task.Pause, task.Error, task.SpaceEps]:
                continue
            self.SetNewCovertStatus(task, task.Waiting)

    def DelRecording(self):
        selected = self.tableWidget.selectedIndexes()
        selectRows = set()
        for index in selected:
            selectRows.add(index.row())
        if not selectRows:
            return
        if not BikaMessageDialog.Confirm(self, '删除', "是否删除记录"):
            return
        delBookIds = []
        for row in sorted(selectRows, reverse=True):
            col = 0
            bookId = self.tableWidget.item(row, col).text()
            if self.RemoveRecord(bookId, syncDb=False):
                delBookIds.append(bookId)
        if delBookIds:
            self.db.DelDownloadsBatchAsync(delBookIds)
        self.UpdateTableRow()

    def DelRecordingAndFile(self):
        if not BikaMessageDialog.Confirm(self, '删除记录', "是否删除记录和文件"):
            return
        selected = self.tableWidget.selectedIndexes()
        selectRows = set()
        for index in selected:
            selectRows.add(index.row())
        if not selectRows:
            return
        delBookIds = []
        try:
            saveRoot = os.path.abspath(os.path.join(Setting.SavePath.value, config.SavePathDir)) if Setting.SavePath.value else ""
            for row in sorted(selectRows, reverse=True):
                col = 0
                bookId = self.tableWidget.item(row, col).text()
                bookInfo = self.downloadDict.get(bookId)
                if not bookInfo:
                    continue
                if self.RemoveRecord(bookId, syncDb=False):
                    delBookIds.append(bookId)
                if not bookInfo.savePath or not saveRoot:
                    continue
                path = os.path.abspath(os.path.dirname(bookInfo.savePath))
                try:
                    isSafeSubdir = os.path.commonpath([saveRoot, path]) == saveRoot and path != saveRoot
                except ValueError:
                    isSafeSubdir = False
                if isSafeSubdir and os.path.isdir(path):
                    shutil.rmtree(path, True)

        except Exception as es:
            Log.Error(es)
        if delBookIds:
            self.db.DelDownloadsBatchAsync(delBookIds)
        self.UpdateTableRow()

    def OpenBookInfo(self):
        selected = self.tableWidget.selectedIndexes()
        selectRows = set()
        for index in selected:
            selectRows.add(index.row())
        if len(selectRows) > 1:
            return
        if len(selectRows) <= 0:
            return
        row = list(selectRows)[0]
        col = 0
        bookId = self.tableWidget.item(row, col).text()
        if not bookId:
            return
        QtOwner().OpenBookInfo(bookId)

    def StartAll(self):
        for row in range(self.tableWidget.rowCount()):
            col = 0
            bookId = self.tableWidget.item(row, col).text()
            task = self.downloadDict.get(bookId)
            if not task:
                continue
            if task.status not in [task.Pause, task.Error, task.SpaceEps]:
                continue
            self.SetNewStatus(task, task.Waiting)
            if Setting.DownloadAuto.value:
                if task.convertStatus not in [task.Pause, task.Error, task.SpaceEps]:
                    continue
                self.SetNewCovertStatus(task, task.Waiting)

    def StopAll(self):
        for row in range(self.tableWidget.rowCount()):
            col = 0
            bookId = self.tableWidget.item(row, col).text()
            task = self.downloadDict.get(bookId)
            if not task:
                continue
            if task.status in [task.Success]:
                continue
            self.SetNewStatus(task, task.Pause)

    def StartConvertAll(self):
        for row in range(self.tableWidget.rowCount()):
            col = 0
            bookId = self.tableWidget.item(row, col).text()
            task = self.downloadDict.get(bookId)
            if not task:
                continue
            if task.convertStatus not in [task.Pause, task.Error, task.SpaceEps]:
                continue
            self.SetNewCovertStatus(task, task.Waiting)

    def StopConvertAll(self):
        for row in range(self.tableWidget.rowCount()):
            col = 0
            bookId = self.tableWidget.item(row, col).text()
            task = self.downloadDict.get(bookId)
            if not task:
                continue
            if task.convertStatus in [task.ConvertSuccess]:
                continue
            self.SetNewCovertStatus(task, task.Pause)

    def SetAutoConvert(self):
        Setting.DownloadAuto.SetValue(int(self.radioButton.isChecked()))

    def Sort(self, col):
        order = self.order.get(col, 1)
        if order == 1:
            self.tableWidget.sortItems(col, Qt.AscendingOrder)
            self.order[col] = 0
        else:
            self.tableWidget.sortItems(col, Qt.DescendingOrder)
            self.order[col] = 1
        self.UpdateTableRow()

    def SwitchReDownload(self):
        Setting.IsReDownload.SetValue(int(self.redownloadRadio.isChecked()))

    def SwitchSkipSpace(self):
        Setting.IsSkipSpace.SetValue(int(self.skipSpaceRadio.isChecked()))

    def SwitchSkipPic(self):
        Setting.IsSkipPic.SetValue(int(self.skipPic.isChecked()))

    def CheckFailReDownload(self):
        if not Setting.IsReDownload.value:
            return
        reDownload = []
        for download in self.downloadDict.values():
            assert isinstance(download, DownloadItem)
            if download.status == download.Error:
                reDownload.append(download)
        for download in reDownload:
            self.SetNewStatus(download, DownloadItem.Waiting)

    def SearchTextChange(self, text):
        if self._searchTimer.isActive():
            self._searchTimer.stop()
        self.searchText = ToZhHans(text)
        self.CheckHideItem()

    def CheckHideItem(self):
        sortId = self.comboBox.currentIndex()
        count = self.tableWidget.rowCount()
        for i in range(count):
            bookId = self.tableWidget.item(i, 0).text()
            info = self.downloadDict.get(bookId)
            if info:
                assert isinstance(info, DownloadItem)
                isFind = False
                if self.searchText:
                    if self.searchText in str(info.bookId):
                        isFind = True
                    elif self.searchText in ToZhHans(info.title):
                        isFind = True
                    elif self.searchText in ToZhHans(info.author):
                        isFind = True
                else:
                    isFind = True

                if sortId == 0:
                    if isFind:
                        self.tableWidget.setRowHidden(i, False)
                    else:
                        self.tableWidget.setRowHidden(i, True)
                elif sortId == 1:
                    if info.status == DownloadItem.Success or not isFind:
                        self.tableWidget.setRowHidden(i, True)
                    else:
                        self.tableWidget.setRowHidden(i, False)
                elif sortId == 2:
                    if info.status == DownloadItem.Success and isFind:
                        self.tableWidget.setRowHidden(i, False)
                    else:
                        self.tableWidget.setRowHidden(i, True)