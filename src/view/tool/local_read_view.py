import os

from PySide6.QtCore import Signal, QTimer, QUrl
from PySide6.QtGui import QAction, QDesktopServices
from PySide6.QtWidgets import QWidget, QMenu, QFileDialog
from natsort import natsorted

from interface.ui_local import Ui_Local
from qt_owner import QtOwner
from server import Status, time
from task.qt_task import QtTaskBase
from task.task_local import LocalData
from tools.str import Str
from tools.tool import time_me
from tools.pagination import LOCAL_BOOK_PAGE_SIZE
from tools.page_result import PageRequest, PageResult
from view.tool.local_read_db import LocalReadDb


class LocalReadView(QWidget, Ui_Local, QtTaskBase):
    ReloadHistory = Signal(int)

    def __init__(self, parent=None):
        QWidget.__init__(self, parent)
        Ui_Local.__init__(self)
        QtTaskBase.__init__(self)
        self.setupUi(self)
        self.isInit = False
        # self.tabWidget.setCurrentIndex(0)
        # self.toolButton.clicked.connect(self.AddBookByDir)
        self.toolMenu = QMenu(self.toolButton)

        self.action1 = QAction(Str.GetStr(Str.ImportSimple), self.toolMenu, triggered=self.CheckAction1)
        self.action2 = QAction(Str.GetStr(Str.ImportSimpleZip), self.toolMenu, triggered=self.CheckAction2)
        self.action4 = QAction(Str.GetStr(Str.ImportDouble), self.toolMenu, triggered=self.CheckAction3)
        self.action3 = QAction(Str.GetStr(Str.SupportDrop), self.toolMenu)
        self.action3.setEnabled(False)
        # self.action3 = QAction(Str.GetStr(Str.ImportSimpleDir), self.toolMenu, triggered=self.CheckAction3)
        # self.action4 = QAction(Str.GetStr(Str.ImportChipDir), self.toolMenu, triggered=self.CheckAction4)

        self.toolMenu.addAction(self.action1)
        self.toolMenu.addAction(self.action2)
        self.toolMenu.addAction(self.action4)
        self.toolMenu.addAction(self.action3)
        # self.toolMenu.addAction(self.action3)
        # self.toolMenu.addAction(self.action4)

        self.toolButton.setMenu(self.toolMenu)
        self.db = LocalReadDb()
        self.bookList.isLocal = True
        # self.randomList.InitBook()

        # self.godList.InitBook()

        # self.magicList.InitBook()
        self.allBookInfos = {}
        self.isInit = False
        self._dbLoaded = False
        self._loadSeq = 0

        self.bookList.isDelMenu = True
        self.bookList.DelCallBack = self.DelLocalRead
        self.bookList.BatchDelCallBack = self.BatchDelCallBack
        self.bookList.LoadingPicture = self.LoadingPicture
        self.bookList.ReDownloadPicture = self.LoadingPicture
        self.bookList.LoadCallBack = self.LoadNextPage
        self.lastPath = ""
        self.sortKeyCombox.setCurrentIndex(1)
        self.sortIdCombox.currentIndexChanged.connect(self._OnSortChanged)
        self.sortKeyCombox.currentIndexChanged.connect(self._OnSortChanged)

        self.setAcceptDrops(True)
        self.categoryBook = {}
        self.bookCategory = {}
        self.tagsList.clicked.connect(self.ClickTagsItem)
        self.curSelectCategory = ""
        self.isCurRead = False
        self.bookList.isMoveMenu = True
        self.bookList.MoveHandler = self.MoveCallBack
        self.bookList.BatchMoveCallBack = self.BatchMoveCallBack
        self.bookList.openMenu = True
        self.bookList.OpenDirHandler = self.OpenDirCallBack
        self._searchTimer = QTimer(self)
        self._searchTimer.setSingleShot(True)
        self._searchTimer.setInterval(150)
        self._searchTimer.timeout.connect(self._FlushSearchText)
        self.lineEdit.textChanged.connect(self._OnSearchTextEdited)
        self.delAll.clicked.connect(self.ShowDelAll)
        self.searchText = ""

        self.sortAllBookIds = []
        self.RefreshTheme()

    def _OnSearchTextEdited(self, _text):
        self._searchTimer.start()

    def _FlushSearchText(self):
        self.SearchTextChange(self.lineEdit.text())

    def _OnSortChanged(self, *_args):
        if not self._dbLoaded:
            self.Init(forceReload=True)
            return
        self.bookList.clear()
        self.ResetSortBookIds()
        self.ShowPages()

    def retranslateUi(self, SettingNew):
        Ui_Local.retranslateUi(self, SettingNew)
        self.RefreshTheme()

    def RefreshTheme(self):
        primary = QtOwner().GetThemeColorList(0)
        softBg = QtOwner().GetThemeColorList(1)
        accentText = QtOwner().GetThemeColorList(2)
        from config.setting import Setting
        isDark = Setting.ThemeIndex.autoValue == 1
        if Setting.ThemeColorIndex.value == 0:
            hoverBg = "rgba(255, 138, 31, 0.26)" if isDark else "rgba(249, 115, 22, 0.16)"
            borderColor = "rgba(255, 138, 31, 0.40)" if isDark else "rgba(249, 115, 22, 0.35)"
        else:
            hoverBg = "rgba(244, 91, 147, 0.26)" if isDark else "rgba(236, 72, 153, 0.16)"
            borderColor = "rgba(244, 91, 147, 0.40)" if isDark else "rgba(236, 72, 153, 0.35)"

        self.tagsList.setStyleSheet(
            f"""
            QListWidget {{
                background-color: transparent;
                border: none;
                padding: 0px;
                margin: 0px;
            }}
            QListWidget::item {{
                background-color: {softBg};
                color: {accentText};
                border: 1px solid {borderColor};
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
            QListWidget::item:selected,
            QListWidget::item:selected:hover,
            QListWidget::item:selected:focus {{
                background-color: {primary};
                border: 1px solid {primary};
                border-radius: 8px;
                color: #FFFFFF;
            }}
            """
        )
        self.tagsList.UpdateItemStyles()
        self.toolButton.setStyleSheet(
            """
            QPushButton#toolButton {
                padding: 0px 26px 0px 14px;
            }
            QPushButton#toolButton::menu-indicator {
                subcontrol-origin: padding;
                subcontrol-position: right center;
                right: 8px;
                width: 10px;
                height: 10px;
            }
            """
        )

    def SearchTextChange(self, text):
        if self._searchTimer.isActive():
            self._searchTimer.stop()
        self.searchText = text
        self.bookList.clear()
        if not self._dbLoaded and not self.allBookInfos:
            self.Init(forceReload=True)
            return
        self.ResetSortBookIds()
        self.ShowPages()

    def Init(self, forceReload=False):
        if not forceReload and self._dbLoaded:
            self._RefreshViewFromMemory()
            return
        self._loadSeq += 1
        seq = self._loadSeq
        self.db.LoadAllAsync(lambda data, s=seq: self._OnDbLoaded(data, s))

    def _OnDbLoaded(self, data, seq):
        if seq != self._loadSeq:
            return
        categoryBook, bookCategory, books = data
        self._dbLoaded = True
        self.categoryBook = categoryBook
        self.bookCategory = bookCategory
        oldDict = dict(self.allBookInfos)
        self.allBookInfos.clear()
        for v in books.values():
            self.allBookInfos[v.id] = v
            oldV = oldDict.get(v.id)
            if oldV:
                v.CopyData(oldV)
        self._RefreshViewFromMemory()

    def _RefreshViewFromMemory(self):
        self.tagsList.clear()
        allItem = self.tagsList.AddItem(Str.GetStr(Str.All), True)
        if not self.curSelectCategory and not self.isCurRead:
            allItem.setSelected(True)
        item = self.tagsList.AddItem(Str.GetStr(Str.CurRead), True)
        if self.isCurRead:
            item.setSelected(True)

        for category in self.categoryBook.keys():
            item = self.tagsList.AddItem(category, True)

            if item and category == self.curSelectCategory:
                item.setSelected(True)
        self.tagsList.AddItem("+")
        self.tagsList.UpdateItemStyles()
        self.bookList.clear()
        self.ResetSortBookIds()
        self.ShowPages()

    def InitBook(self):
        self.Init(forceReload=True)

    def ResetSortBookIds(self):
        if self.curSelectCategory:
            allBookId = self.categoryBook.get(self.curSelectCategory, [])
        else:
            allBookId = self.allBookInfos.keys()
        if self.searchText:
            needle = self.searchText.lower()
            showIds = {bid for bid in allBookId if bid in self.allBookInfos and needle in (self.allBookInfos[bid].title or "").lower()}
        else:
            showIds = set(allBookId)
        self.sortAllBookIds = []
        allBookInfos = []
        for i in showIds:
            v = self.allBookInfos.get(i)
            if v:
                if self.isCurRead:
                    if v.lastReadTime > 0:
                        allBookInfos.append(v)
                else:
                    allBookInfos.append(v)

        for v in self.ToSortData(allBookInfos):
            if v.id in showIds:
                self.sortAllBookIds.append(v.id)

    @time_me
    def ShowPages(self, page=1):
        request = PageRequest(page, LOCAL_BOOK_PAGE_SIZE).clamp(len(self.sortAllBookIds))
        items = self.sortAllBookIds[request.offset:request.offset + request.page_size]
        result = PageResult.from_total(items, request, len(self.sortAllBookIds))
        self.spinBox.setMaximum(result.pages)
        self.spinBox.setValue(result.page)
        self.bookList.UpdatePage(result.page, result.pages)
        self.bookList.UpdateState(True)
        self.pages.setText(self.bookList.GetPageStr())
        self.nums.setText("{}：{} ".format(Str.GetStr(Str.FavoriteNum), result.total))

        for id in result.items:
            v = self.allBookInfos.get(id)
            if v:
                categoryList = self.bookCategory.get(v.id, [])
                categoryStr = ",".join(categoryList)
                self.bookList.AddBookByLocal(v, categoryStr)
        self.bookList.UpdateState()
        return

    def LoadNextPage(self):
        if self.bookList.page >= self.bookList.pages:
            self.bookList.UpdateState()
            return
        self.ShowPages(self.bookList.page + 1)

    def JumpPage(self):
        page = int(self.spinBox.text())
        if page > self.bookList.pages:
            return
        self.bookList.clear()
        self.ShowPages(page)
        return

    def ClickTagsItem(self, modelIndex):
        index = modelIndex.row()
        item = self.tagsList.item(index)
        if not item:
            return
        widget = self.tagsList.itemWidget(item)
        text = widget.text()
        # print(text)
        self.isCurRead = False
        if text == "+":
            self.OpenFavoriteFold()
        elif index == 0:
            self.curSelectCategory = ""
            b1 = self.sortIdCombox.blockSignals(True)
            b2 = self.sortKeyCombox.blockSignals(True)
            self.sortIdCombox.setCurrentIndex(0)
            self.sortKeyCombox.setCurrentIndex(1)
            self.sortIdCombox.blockSignals(b1)
            self.sortKeyCombox.blockSignals(b2)
            self.Init()
        elif index == 1:
            self.curSelectCategory = ""
            self.isCurRead = True
            b1 = self.sortIdCombox.blockSignals(True)
            b2 = self.sortKeyCombox.blockSignals(True)
            self.sortIdCombox.setCurrentIndex(0)
            self.sortKeyCombox.setCurrentIndex(0)
            self.sortIdCombox.blockSignals(b1)
            self.sortKeyCombox.blockSignals(b2)
            self.Init()
        else:
            self.curSelectCategory = text
            self.Init()

    def ShowDelAll(self):
        QtOwner().OpenLocalDelAll()

    def ToSortData(self, value):
        datas = list(value)
        sortId = self.sortIdCombox.currentIndex()
        sortKeyID = self.sortKeyCombox.currentIndex()
        isRevert = (sortId == 0)
        if sortKeyID == 0:
            datas.sort(key=lambda a: a.lastReadTime, reverse=isRevert)
        elif sortKeyID == 2:
            datas = natsorted(datas, key=lambda a: a.title, reverse=isRevert)
        else:
            datas.sort(key=lambda a: a.addTime, reverse=isRevert)
        return datas

    def SwitchCurrent(self, **kwargs):
        refresh = kwargs.get("refresh")
        if refresh:
            self.Init()
        return

    def InitData(self):
        return

    def HandlerTask(self, st, books, url):
        alreadyNum = 0
        addNum = 0
        for v in books:
            if v.id in self.allBookInfos:
                alreadyNum += 1
            else:
                self.allBookInfos[v.id] = v
                addNum += 1
                self.bookList.AddBookByLocal(v)
        QtOwner().ShowMsg("已添加{}本到书架, {}本存在已忽略".format(addNum, alreadyNum))
        return

    def LoadingPicture(self, index):
        if isinstance(index, int):
            item = self.bookList.item(index)
            widget = self.bookList.itemWidget(item)
            count = index
        else:
            widget = self.bookList.indexWidget(index)
            item = self.bookList.itemFromIndex(index)
            count = self.bookList.row(item)
        if not widget:
            return
        bookId = widget.id
        if bookId not in self.allBookInfos:
            return
        v = self.allBookInfos[bookId]
        self.AddLocalTaskLoadPicture(v, -1, count, self.bookList.LoadingPictureComplete)

    def _RemoveBookFromCategoriesInMemory(self, bookId):
        cats = self.bookCategory.pop(bookId, [])
        for cat in cats:
            ids = self.categoryBook.get(cat)
            if ids and bookId in ids:
                ids.remove(bookId)

    def DelLocalRead(self, bookId, syncDb=True):
        if bookId not in self.allBookInfos:
            return False
        del self.allBookInfos[bookId]
        self._RemoveBookFromCategoriesInMemory(bookId)
        if syncDb:
            self.db.DelDownloadDBAsync(bookId)
        self.bookList.DelBookID(bookId)
        return True

    def BatchDelCallBack(self, bookIds):
        delIds = []
        for bookId in bookIds:
            if self.DelLocalRead(bookId, syncDb=False):
                delIds.append(bookId)
        if delIds:
            self.db.DelBooksBatchAsync(delIds)
        return

    def DelLocalReadAll(self, bookIds):
        delIds = []
        for bookId in bookIds:
            if bookId not in self.allBookInfos:
                continue
            del self.allBookInfos[bookId]
            self._RemoveBookFromCategoriesInMemory(bookId)
            delIds.append(bookId)
        if delIds:
            self.db.DelBooksBatchAsync(delIds)
        self.Init()

    def OpenLocalBook(self, bookId):
        if bookId not in self.allBookInfos:
            return
        v = self.allBookInfos[bookId]
        assert isinstance(v, LocalData)
        if v.eps != []:
            type = LocalData.Type3
        elif v.isZipFile:
            type = LocalData.Type2
        else:
            type = LocalData.Type1

        QtOwner().ShowLoading()
        self.AddLocalTaskLoad(type, v.file, bookId, callBack=self.OpenLocalBookBack)
        return

    def OpenLocalBookBack(self, st, books, bookId):
        QtOwner().CloseLoading()
        if st != Status.Ok:
            QtOwner().ShowError(Str.GetStr(st))
            return
        if books == []:
            QtOwner().ShowError(Str.GetStr(Str.NotPictureFile))
            return
        if bookId not in self.allBookInfos:
            return
        v = self.allBookInfos[bookId]
        assert isinstance(v, LocalData)
        newV = books[0]
        v.CopyData(newV)
        self.db.AddLoadLocalBookAsync(v)
        if v.eps != []:
            QtOwner().OpenLocalEpsView(v.id)
            return

        if v.picCnt <= 0:
            QtOwner().ShowError(Str.GetStr(Str.NotPictureFile))
            return
        QtOwner().OpenLocalReadView(v)
        return

    def AddDataToDB(self, taskId):
        if taskId not in self.allBookInfos:
            return
        v = self.allBookInfos[taskId]
        self.db.AddLoadLocalBookAsync(v)
        return

    def UpdateLastTick(self, taskId):
        if taskId not in self.allBookInfos:
            return
        v = self.allBookInfos[taskId]
        v.lastReadTime = int(time.time())
        self.db.AddLoadLocalBookAsync(v)
        return

    def AddEpsDataToDB(self, taskId, subId):
        if taskId not in self.allBookInfos:
            return
        for v in self.allBookInfos[taskId].eps:
            if v.id == subId:
                self.db.AddLoadLocalEpsBookAsync(v)
        return

    def AddBookByDir(self):
        return

    # 导入单本目录
    def CheckAction1(self):
        if self.lastPath:
            url = QFileDialog.getExistingDirectory(self, Str.GetStr(Str.SelectFold), dir=self.lastPath)
        else:
            url = QFileDialog.getExistingDirectory(self, Str.GetStr(Str.SelectFold))
        if url:
            QtOwner().ShowLoading()
            self.AddLocalTaskLoad(LocalData.Type1, url, os.path.dirname(url), self.CheckAction1LoadBack)
        return

    def CheckAction1LoadBack(self, st, books, url):
        QtOwner().CloseLoading()
        if st != Status.Ok:
            QtOwner().ShowError(Str.GetStr(st))
            return
        alreadyNum = 0
        addNum = 0
        if url:
            self.lastPath = url
        saveBooks = []
        categoryLinks = []
        for v in books:
            if v.id in self.allBookInfos:
                # 已存在则更新
                alreadyNum += 1
                self.allBookInfos[v.id].CopyData(v)
                saveBooks.append(self.allBookInfos[v.id])
            else:
                self.allBookInfos[v.id] = v
                addNum += 1
                if self.curSelectCategory:
                    category = self.curSelectCategory
                    categoryLinks.append((category, v.id))
                    self.categoryBook.setdefault(category, [])
                    if v.id not in self.categoryBook[category]:
                        self.categoryBook[category].append(v.id)
                    self.bookCategory.setdefault(v.id, [])
                    if category not in self.bookCategory[v.id]:
                        self.bookCategory[v.id].append(category)
                saveBooks.append(v)
        if saveBooks or categoryLinks:
            self.db.SaveImportedBooksAsync(saveBooks, categoryLinks)
        QtOwner().ShowMsg("已添加{}本到书架, {}本存在已忽略".format(addNum, alreadyNum))
        b0 = self.lineEdit.blockSignals(True)
        b1 = self.sortIdCombox.blockSignals(True)
        b2 = self.sortKeyCombox.blockSignals(True)
        self.lineEdit.setText("")
        self.searchText = ""
        self.isCurRead = False
        self.sortIdCombox.setCurrentIndex(0)
        self.sortKeyCombox.setCurrentIndex(1)
        self.lineEdit.blockSignals(b0)
        self.sortIdCombox.blockSignals(b1)
        self.sortKeyCombox.blockSignals(b2)
        if self._dbLoaded:
            self._RefreshViewFromMemory()
        else:
            self.Init(forceReload=True)
        return

    # 导入单本Zip/CBZ/PDF
    def CheckAction2(self):
        fileFilter = "Comic Files(*.zip *.cbz *.pdf)"
        if self.lastPath:
            filename = QFileDialog.getOpenFileName(self, "Open Comic File", self.lastPath, fileFilter)
        else:
            filename = QFileDialog.getOpenFileName(self, "Open Comic File", ".", fileFilter)
        if filename and len(filename) >= 1:
            name = filename[0]
            if os.path.isfile(name):
                QtOwner().ShowLoading()
                path = os.path.dirname(name)
                self.AddLocalTaskLoad(LocalData.Type2, name, path, self.CheckAction1LoadBack)
        return

    # 导入单本目录
    def CheckAction3(self):
        if self.lastPath:
            url = QFileDialog.getExistingDirectory(self, Str.GetStr(Str.SelectFold), dir=self.lastPath)
        else:
            url = QFileDialog.getExistingDirectory(self, Str.GetStr(Str.SelectFold))
        if url:
            QtOwner().ShowLoading()
            self.AddLocalTaskLoad(LocalData.Type3, url, os.path.dirname(url), self.CheckAction1LoadBack)
        return

    # 批量导入带章节的目录
    def CheckAction4(self):
        return

    # 批量导入下载目录
    def ImportDownloadDirs(self, dirs):
        self.curSelectCategory = ""
        self.AddLocalTaskLoad(LocalData.Type6, dirs, "", self.CheckAction1LoadBack)
        return

    def dragEnterEvent(self, event):
        if (event.mimeData().hasUrls()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, evemt):
        return

    def dropEvent(self, event):
        mimeData = event.mimeData()
        if (mimeData.hasUrls()):
            urls = mimeData.urls()
            QtOwner().ShowLoading()
            fileNames = [str(i.toLocalFile()) for i in urls]
            self.AddLocalTaskLoad(LocalData.Type5, fileNames, "", self.CheckAction1LoadBack)

    def MoveCallBack(self, index):
        widget = self.bookList.indexWidget(index)
        if widget:
            self.OpenFavoriteFold(widget.id)

    def BatchMoveCallBack(self, allIds):
        self.OpenFavoriteFold(allIds)
        return

    def OpenDirCallBack(self, index):
        widget = self.bookList.indexWidget(index)
        if widget:
            info = self.allBookInfos.get(widget.id)
            if not info:
                return
            assert isinstance(info, LocalData)
            if info.isZipFile:
                QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(info.file)))
            else:
                QDesktopServices.openUrl(QUrl.fromLocalFile(info.file))

    def OpenFavoriteFold(self, bookId=""):
        from view.tool.local_fold_view import LocalFoldView
        w = LocalFoldView(QtOwner().owner, self, bookId)
        w.show()
        w.AddFold.connect(self.AddCategory)
        w.DelFold.connect(self.DelCategory)
        w.MoveOkBack.connect(self.MoveCategory)

    def AddCategory(self, name):
        if name in self.categoryBook:
            return
        self.categoryBook[name] = []
        self.db.AddCategoryAsync(name)
        self.Init()

    def DelCategory(self, name):
        if name not in self.categoryBook:
            return
        removedIds = self.categoryBook.pop(name, [])
        for bid in removedIds:
            cats = self.bookCategory.get(bid)
            if cats and name in cats:
                cats.remove(name)
        self.db.DelCategoryAsync(name)
        self.curSelectCategory = ""
        self.Init()

    def GetBookCategories(self, bookId):
        if not bookId:
            return []
        return list(self.bookCategory.get(bookId, []))

    def MoveCategory(self, bookIds, categoryList):
        cats = list(dict.fromkeys(categoryList))
        for bookId in bookIds:
            self._RemoveBookFromCategoriesInMemory(bookId)
            self.bookCategory[bookId] = list(cats)
            for cat in cats:
                self.categoryBook.setdefault(cat, [])
                if bookId not in self.categoryBook[cat]:
                    self.categoryBook[cat].append(bookId)
        self.db.MoveBooksCategoryAsync(bookIds, cats)
        self.Init()
