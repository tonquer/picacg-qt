import os
import shutil
import time
from functools import partial

from PySide6 import QtWidgets
from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QCursor, QDesktopServices, QAction
from PySide6.QtWidgets import QHeaderView, QAbstractItemView, QMenu, QTableWidgetItem, QListWidgetItem

from component.dialog.bika_message_dialog import BikaMessageDialog
from component.scroll.touch_scroll import InstallSmoothScroll

from component.widget.nas_item_widget import NasItemWidget
from config import config
from config.setting import Setting
from interface.ui_download import Ui_Download
from interface.ui_nas import Ui_Nas
from qt_owner import QtOwner
from server import req
from server.sql_server import SqlServer
from task.qt_task import QtTaskBase
from tools.book import BookMgr
from tools.log import Log
from tools.status import Status
from tools.str import Str
from tools.tool import ToolUtil
from view.nas.nas_add_view import NasAddView
from view.nas.nas_db import NasDb
from view.nas.nas_item import NasInfoItem, NasUploadItem
from view.nas.nas_status import NasStatus


class NasView(QtWidgets.QWidget, Ui_Nas, NasStatus):
    def __init__(self):
        super(self.__class__, self).__init__()
        Ui_Nas.__init__(self)
        NasStatus.__init__(self)
        self.setupUi(self)
        InstallSmoothScroll(self.tableWidget, vertical=True, horizontal=True)
        InstallSmoothScroll(self.listWidget, vertical=True)

        self.tableWidget.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tableWidget.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tableWidget.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tableWidget.setAlternatingRowColors(True)
        self.tableWidget.verticalHeader().setVisible(False)
        self.tableWidget.setShowGrid(False)
        self.tableWidget.customContextMenuRequested.connect(self.SelectMenu)
        # self.tableWidget.setColumnCount(11)
        # self.tableWidget.setHorizontalHeaderLabels(HorizontalHeaderLabels)
        self.timer = QTimer(self.tableWidget)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self.TimeOutHandler)

        # self.settings = QSettings('download.ini', QSettings.IniFormat)
        # self.InitSetting()

        # self.tableWidget.customContextMenuRequested.connect(self.SelectMenu)
        self.tableWidget.doubleClicked.connect(self.OpenBookInfo)
        # self.tableWidget.horizontalHeader().sectionClicked.connect(self.Sort)
        self.order = {}
        self.nasDict = {}
        self._dbLoaded = False
        self._pendingDelNasIds = set()
        self._pendingDelUploadKeys = set()
        self.db = NasDb()

        self.tableWidget.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        # self.tableWidget.horizontalHeader().setMinimumSectionSize(120)
        self.tableWidget.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        # self.tableWidget.setColumnWidth(0, 40)
        self.tableWidget.setColumnWidth(1, 200)
        self.tableWidget.setColumnWidth(2, 300)
        self.addButton.clicked.connect(self.OpenAddView)
        self.isInt = False
        self.db.LoadAllAsync(self._OnNasLoaded)

    def _OnNasLoaded(self, data):
        nasDict, uploadDict = data
        self._dbLoaded = True
        for nid, info in (nasDict or {}).items():
            if nid in self._pendingDelNasIds or nid in self.nasDict:
                continue
            self.nasDict[nid] = info
        self.tableWidget.setUpdatesEnabled(False)
        try:
            for task in (uploadDict or {}).values():
                if task.key in self._pendingDelUploadKeys or task.key in self.downloadDict:
                    continue
                self.downloadDict[task.key] = task
                rowCont = self.tableWidget.rowCount()
                task.tableRow = rowCont
                self.tableWidget.insertRow(rowCont)
                if task.status != task.Success:
                    task.status = task.Pause
                self.UpdateTableItem(task)
        finally:
            self.tableWidget.setUpdatesEnabled(True)
        if self.isInt:
            self.LoadNasInfo()

    def retranslateUi(self, Nas):
        self.listWidget.setStyleSheet("")
        Ui_Nas.retranslateUi(self, self)

    def SwitchCurrent(self, **kwargs):
        if not self.isInt:
            self.LoadData()
            self.isInt = True

        self.LoadNasInfo()
        self.tabWidget.setCurrentIndex(0)
        self.CheckSuc()
        pass

    def CheckSuc(self):
        for task in self.downloadDict.values():
            if task.status != task.Success:
                continue
            if task.completeNum < task.maxDownloadPic:
                self.SetNewStatus(task, task.Waiting)

    def LoadData(self):
        for task in self.downloadDict.values():
            self.UpdateTableItem(task)

    def OpenAddView(self):
        if not self.nasDict:
            maxId = 1001
        else:
            maxId = max(self.nasDict.keys()) + 1
        view = NasAddView(QtOwner().owner, maxId)
        view.SaveLogin.connect(self.AddNasInfo)

        view.show()

    def OpenNasInfo(self, nasId):
        nasInfo = self.nasDict.get(nasId)
        if not nasInfo:
            return
        view = NasAddView(QtOwner().owner, nasId)
        view.Init(nasInfo)
        view.SaveLogin.connect(self.AddNasInfo)
        view.show()
        pass

    def DelNasInfo(self, nasId):
        if nasId not in self.nasDict:
            return
        nasInfo = self.nasDict[nasId]
        if not BikaMessageDialog.Confirm(self, '删除网络存储', "是否删除网络存储， {}".format(nasInfo.title)):
            return

        self.nasDict.pop(nasId)
        self._pendingDelNasIds.add(nasId)
        self.db.DelNasDBAsync(nasId)
        QtOwner().ShowMsg(Str.GetStr(Str.Ok))

        self.LoadNasInfo()
        pass

    def AddNasInfo(self, nasInfo):
        self._pendingDelNasIds.discard(nasInfo.nasId)
        self.nasDict[nasInfo.nasId] = nasInfo
        self.db.AddNasDBAsync(nasInfo)
        self.LoadNasInfo()
        return

    def LoadNasInfo(self):
        self.listWidget.clear()
        allList = self.nasDict.values()
        for v in sorted(list(allList), key=lambda v:v.nasId, reverse=True):
            self.AddNasInfoItem(v)
        return

    def UpdateTableItem(self, info):
        assert isinstance(info, NasUploadItem)
        localTime = time.localtime(info.tick)
        strTime = time.strftime("%Y-%m-%d %H:%M:%S", localTime)

        self.tableWidget.setItem(info.tableRow, 0, QTableWidgetItem(info.key))
        self.tableWidget.setItem(info.tableRow, 1, QTableWidgetItem(strTime))
        item = QTableWidgetItem(info.title)
        item.setToolTip(info.title)
        self.tableWidget.setItem(info.tableRow, 2, item)
        self.tableWidget.setItem(info.tableRow, 3, QTableWidgetItem(info.nasTitle))
        self.tableWidget.setItem(info.tableRow, 4,
                                 QTableWidgetItem("{}/{}".format(str(info.completeNum), str(info.maxDownloadPic))))

        self.tableWidget.setItem(info.tableRow, 5, QTableWidgetItem(Str.GetStr(info.status)))
        self.tableWidget.setItem(info.tableRow, 6, QTableWidgetItem(info.GetStatusMsg()))
        return

    def IsInUpload(self, nasId, bookId):
        key = "{}-{}".format(nasId, bookId)
        return key in self.downloadDict

    def AddNasInfoItem(self, v):
        assert isinstance(v, NasInfoItem)
        index = self.listWidget.count()
        widget = NasItemWidget()
        widget.title.setText(v.title)
        if v.type == 2:
            widget.address.setText("")
        elif v.type == 0:
            widget.address.setText("webdav:/" + v.address + ":" + str(v.port))
        elif v.type == 1:
            widget.address.setText("smb:/" + v.address + ":" + str(v.port))
        elif v.type == 3:
            widget.address.setText("smb3:/" + v.address + ":" + str(v.port))
        widget.waifu2x.setEnabled(bool(v.is_waifu2x))
        widget.user.setText(v.user)
        widget.compress.setText(v.GetCompressName())
        widget.editButton.clicked.connect(partial(self.OpenNasInfo, v.nasId))
        widget.delButton.clicked.connect(partial(self.DelNasInfo, v.nasId))
        item = QListWidgetItem(self.listWidget)
        # item.setFlags(item.flags() & ~Qt.ItemIsSelectable)
        item.setSizeHint(widget.sizeHint())

        self.listWidget.setItemWidget(item, widget)

    # def AddNasUpload(self, nasId, bookId):
    #     bookId = str(bookId)
    #     QtOwner().ShowLoading()
    #     self.AddSqlTask("book", bookId, SqlServer.TaskTypeCacheBook, callBack=self.SendLocalBack, backParam=(nasId, bookId))
    #
    #     # self.AddHttpTask(req.GetComicsBookReq(bookId), self.OpenEpsInfoBack, (nasId, bookId))
    #     # self.AddNasUploadCache(nasId, bookId)
    #     return True

    def SendLocalBack(self, books, v):
        nasId, bookId = v
        self.AddNasUploadCache(nasId, bookId)

    def AddNasUpload2(self, title, nasId, bookId, isShowMsg=True):
        bookId = str(bookId)
        key = "{}-{}".format(nasId, bookId)
        if key not in self.downloadDict:
            task = NasUploadItem()
            task.bookId = bookId
            task.nasId = nasId
            task.title = title

            self.downloadDict[key] = task
            rowCont = self.tableWidget.rowCount()
            task.tableRow = rowCont
            self.tableWidget.insertRow(rowCont)
            self.SetNewStatus(task, task.Waiting)
            isShowMsg and QtOwner().ShowError(Str.GetStr(Str.CvAddUpload))
        else:
            task = self.downloadDict.get(key)
            if task.status == task.Success:
                self.SetNewStatus(task, task.Waiting)

        return

    def AddNasUploadCache(self, nasId, bookId):
        bookId = str(bookId)
        nasInfo = self.nasDict.get(nasId)
        QtOwner().CloseLoading()
        info = BookMgr().GetBook(bookId)
        if not info or not nasInfo:
            QtOwner().ShowError(Str.GetStr(Str.NotFoundBook))
            return
        self.AddNasUploadCacheByBook(nasId, info)

    def AddNasUploadCacheByBook(self, nasId, info):
        nasInfo = self.nasDict.get(nasId)
        if not nasInfo:
            QtOwner().ShowError(Str.GetStr(Str.NotFoundBook))
            return
        if info.epsCount <= 0:
            QtOwner().ShowError(Str.GetStr(Str.SpaceEps))
            return
        epsIds = list(range(info.epsCount))
        QtOwner().downloadView.AddDownload(info.id, epsIds, nasInfo.is_waifu2x)
        self.AddNasUpload2(info.title, nasId, info.id, True)

    # def OpenEpsInfoBack(self, raw, v):
    #     QtOwner().CloseLoading()
    #     nasId, bookId = v
    #     nasInfo = self.nasDict.get(nasId)
    #     QtOwner().CloseLoading()
    #     self.listWidget.clear()
    #     st = raw["st"]
    #     if st == Status.Ok:
    #         info = BookMgr().GetBook(bookId)
    #         if not info:
    #             QtOwner().ShowError(Str.GetStr(Str.Error))
    #             return
    #         if not info.pageInfo.epsInfo:
    #             QtOwner().ShowError(Str.GetStr(Str.SpaceEps))
    #             return
    #         epsIds = list(info.pageInfo.epsInfo.keys())
    #         QtOwner().downloadView.AddDownload(bookId, epsIds, nasInfo.is_waifu2x)
    #         self.AddNasUpload2(info.baseInfo.title, nasId, bookId)
    #     else:
    #         QtOwner().ShowError(Str.GetStr(st))
    #     return

    # 右键菜单
    def SelectMenu(self, pos):
        index = self.tableWidget.indexAt(pos)
        pauseAction = QAction(Str.GetStr(Str.Pause), self)
        pauseAction.triggered.connect(self.ClickPause)

        removeAction = QAction(Str.GetStr(Str.DeleteRecord), self)
        removeAction.triggered.connect(self.DelRecording)

        startAction = QAction(Str.GetStr(Str.Start), self)
        startAction.triggered.connect(self.ClickStart)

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
                key = self.tableWidget.item(row, col).text()
                title = self.tableWidget.item(row, 2).text()
                task = self.downloadDict.get(key)
                if not task:
                    return

                menu = QMenu(self.tableWidget)

                assert isinstance(task, NasUploadItem)
                if task.status in [task.Success, task.Pause, task.Error, task.SpaceEps]:
                    menu.addAction(startAction)
                elif task.status in [task.WaitXmlInfo, task.Uploading, task.Waiting, task.WaitWaifu2x]:
                    menu.addAction(pauseAction)

            else:
                menu = QMenu(self.tableWidget)
                menu.addAction(startAction)
                menu.addAction(pauseAction)

            menu.addAction(removeAction)
            menu.exec_(QCursor.pos())
        pass

    def ClickStart(self):
        selected = self.tableWidget.selectedIndexes()
        selectRows = set()
        for index in selected:
            selectRows.add(index.row())
        if not selectRows:
            return
        for row in selectRows:
            col = 0
            key = self.tableWidget.item(row, col).text()
            task = self.downloadDict.get(key)
            if not task:
                continue
            if task.status not in [task.Success, task.Pause, task.Error, task.SpaceEps]:
                continue
            self.SetNewStatus(task, task.Waiting)

    def ClickPause(self):
        selected = self.tableWidget.selectedIndexes()
        selectRows = set()
        for index in selected:
            selectRows.add(index.row())
        if not selectRows:
            return
        for row in selectRows:
            col = 0
            key = self.tableWidget.item(row, col).text()
            task = self.downloadDict.get(key)
            if not task:
                continue
            if task.status in [task.Success]:
                continue
            self.SetNewStatus(task, task.Pause)
        return

    def DelRecording(self):
        if not BikaMessageDialog.Confirm(self, '删除记录', "是否删除记录"):
            return
        selected = self.tableWidget.selectedIndexes()
        selectRows = set()
        for index in selected:
            selectRows.add(index.row())
        if not selectRows:
            return
        delPairs = []
        for row in sorted(selectRows, reverse=True):
            col = 0
            key = self.tableWidget.item(row, col).text()
            pair = self.RemoveRecord(key, syncDb=False)
            if pair:
                delPairs.append(pair)
        if delPairs:
            self.db.DelUploadsBatchAsync(delPairs)
        self.UpdateTableRow()

    def UpdateTableRow(self):
        count = self.tableWidget.rowCount()
        for i in range(count):
            key = self.tableWidget.item(i, 0).text()
            info = self.downloadDict.get(key)
            if info:
                info.tableRow = i

    def RemoveRecord(self, key, syncDb=True):
        task = self.downloadDict.get(key)
        if not task:
            return None
        assert isinstance(task, NasUploadItem)
        from task.task_upload import TaskUpload
        TaskUpload().Cancel(task.cleanFlag)
        if task in self.downloadingList:
            self.downloadingList.remove(task)
        if task in self.downloadList:
            self.downloadList.remove(task)
        self._pendingDelUploadKeys.add(key)
        self.downloadDict.pop(key)
        self.tableWidget.removeRow(task.tableRow)
        if syncDb:
            self.db.DelUploadDBAsync(task.nasId, task.bookId)
        return (task.nasId, task.bookId)

    def Close(self):
        self.timer.stop()

    def Init(self):
        self.timer.start()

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
        key = self.tableWidget.item(row, col).text()
        info = self.downloadDict.get(key)
        if not info:
            return
        QtOwner().OpenBookInfo(info.bookId)