import json

from PySide6 import QtWidgets
from PySide6.QtCore import QTimer

from component.dialog.bika_message_dialog import BikaMessageDialog

from interface.ui_local_favorite import Ui_LocalFavorite
from qt_owner import QtOwner
from server import req, Log
from server.sql_server import SqlServer
from server.book_query import FavoriteQuery, LOCAL_FAVORITE_SORT_FIELDS, DATE_SORT_FIELDS
from task.qt_task import QtTaskBase
from tools.book import Book
from tools.status import Status
from tools.str import Str
from tools.tool import ToolUtil
from tools.pagination import FAVORITE_PAGE_SIZE
from tools.page_result import PageRequest, PageResult
from view.user.local_favorite_db import LocalFavoriteDb


class LocalFavoriteView(QtWidgets.QWidget, Ui_LocalFavorite, QtTaskBase):
    def __init__(self):
        super(self.__class__, self).__init__()
        Ui_LocalFavorite.__init__(self)
        QtTaskBase.__init__(self)
        self.setupUi(self)

        self.dealCount = 0
        self.dirty = False

        # self.bookList.InitBook(self.LoadNextPage)

        self.sortList = ["dd", "da"]
        # self.bookList.InstallDel()

        self.sortId = 1
        self.reupdateBookIds = set()
        self.maxSortId = 0
        self.bookList.isDelMenu = True
        self.bookList.isMoveMenu = True
        self.bookList.isCanBatch = True

        self.bookList.isLocalFavorite = True
        self.bookList.LoadCallBack = self.LoadNextPage
        self.bookList.DelCallBack = self.DelCallBack
        self.bookList.MoveCallBack = self.MoveCallBack

        self.bookList.BatchDelCallBack = self.BatchDelCallBack
        self.bookList.BatchMoveCallBack = self.BatchMoveCallBack

        self.resetCnt = 5
        self.sortIdCombox.currentIndexChanged.connect(self.RefreshDataFocus)
        self.sortKeyCombox.currentIndexChanged.connect(self.RefreshDataFocus)
        self.lastMoveBookIds = []
        # TODO 判断是否使用本地
        # self.widget.hide()
        self._searchTimer = QTimer(self)
        self._searchTimer.setSingleShot(True)
        self._searchTimer.setInterval(180)
        self._searchTimer.timeout.connect(self._FlushSearchText)
        self.lineEdit.textChanged.connect(self._OnSearchTextEdited)
        self.searchText = ""
        self._snapshot = None
        self._snapshotKey = None
        self._querySeq = 0
        self._metaLoaded = False
        self._folderMutated = False
        self._pendingAddIds = set()
        self._pendingDelIds = set()
        self._nextFid = 1
        self.allBookIds = set()
        self.folderDict = {}
        self.fidBookList = {}
        self.db = LocalFavoriteDb()
        self.db.LoadMetaAsync(self._OnMetaLoaded)
        # self.allDownButton.clicked.connect(self.OpenSomeBook)
        self.importButton.clicked.connect(self.ImportFavorite)
        self.loadPage = 1
        self.maxPage = 1
        self.loadFidNum = 0
        self.loadFid = []
        self.folderBox.currentIndexChanged.connect(self.RefreshDataFocus)
        self.updateEpsIds = []
        self.updateFailIds = []
        self.updateTick = 0
        self.updateEpsIndex = 0

    def _OnMetaLoaded(self, meta):
        allBookIds, folderDict, fidBookList, nextFid = meta
        self._metaLoaded = True
        self.allBookIds = (set(allBookIds) | self._pendingAddIds) - self._pendingDelIds
        self._nextFid = max(self._nextFid, int(nextFid))
        if not self._folderMutated:
            self.folderDict = dict(folderDict)
            self.fidBookList = {k: set(v) for k, v in fidBookList.items()}
            self.InitFolder(preserveSelection=True)
        else:
            for fid, name in folderDict.items():
                if fid not in self.folderDict and name not in self.folderDict.values():
                    self.folderDict[fid] = name
            for fid, ids in fidBookList.items():
                if fid in self.folderDict:
                    self.fidBookList.setdefault(fid, set()).update(ids - self._pendingDelIds)

    def _OnSearchTextEdited(self, _text):
        self._searchTimer.start()

    def _FlushSearchText(self):
        self.SearchTextChange(self.lineEdit.text())

    def GetFidByName(self, name):
        for k, v in self.folderDict.items():
            if v == name:
                return k
        return 0

    # def OpenSomeBook(self):
    #     name = self.folderBox.currentText()
    #     fid = self.GetFidByName(name)
    #     if fid > 0:
    #         books = list(self.fidBookList.get(fid, []))
    #     else:
    #         books = list(self.allBookIds)
    #     QtOwner().OpenSomeDownload(books)
    #     return

    def SwitchCurrent(self, **kwargs):
        refresh = kwargs.get("refresh")
        if refresh or self.bookList.count() <= 0:
            self.InitFolder()
            self.RefreshDataFocus()

    def ImportFavorite(self):
        if not BikaMessageDialog.Confirm(self, Str.GetStr(Str.ImportFavorite), Str.GetStr(Str.ImportFavoriteNotice)):
            return
        self.SetEnable(False)
        QtOwner().ShowLoading()
        self.loadPage = 1
        self.maxPage = 1
        self.loadFidNum = 0
        self.loadFid = []

        self.AddHttpTask(req.FavoritesReq(self.loadPage, "da"), self.ImportFavoriteBack, self.loadPage)
        return

    def ImportFavoriteBack(self, raw, v):
        page = v
        try:
            st = raw["st"]
            if st == Status.Ok:
                data = raw["data"]
                data = json.loads(data)
                info = data.get("data", {}).get("comics", {})
                total = info["total"]
                # page = info["page"]
                pages = info["pages"]
                pageBooks = []
                for bookInfo in info.get("docs", []):
                    bookObj = Book()
                    ToolUtil.ParseFromData(bookObj, bookInfo)
                    pageBooks.append(bookObj)
                    self.allBookIds.add(str(bookObj.id))
                    self._pendingAddIds.add(str(bookObj.id))
                    self._pendingDelIds.discard(str(bookObj.id))
                if pageBooks:
                    self._snapshot = None
                    self.db.AddBooksBatchAsync(pageBooks)
                if page == 1:
                    self.maxPage = pages
                self.SetTipText(f"{Str.GetStr(Str.ImportFavorite)}:{page}/{self.maxPage}")

            else:
                QtOwner().CloseLoading()
                QtOwner().CheckShowMsg(raw)
        except Exception as es:
            Log.Error(es)
        finally:
            self.ImportNextFidFavorite()

    def ImportNextFidFavorite(self):
        if self.loadPage >= self.maxPage:
            QtOwner().CloseLoading()
            QtOwner().ShowMsg(Str.GetStr(Str.Ok))
            self.SetEnable(True)
            self.SetTipText("")
            self.RefreshData()
            return
        else:
            self.loadPage += 1
            self.AddHttpTask(req.FavoritesReq(self.loadPage, "da"), self.ImportFavoriteBack, self.loadPage)

    def SearchTextChange(self, text):
        if self._searchTimer.isActive():
            self._searchTimer.stop()
        self.searchText = text
        self.RefreshDataFocus()

    def UpdateSortAvailability(self):
        canUseDb = QtOwner().IsCanUseDb()
        for index in (3, 4):
            self.sortKeyCombox.model().item(index).setEnabled(canUseDb)
        if not canUseDb and self.sortKeyCombox.currentIndex() in (3, 4):
            blocked = self.sortKeyCombox.blockSignals(True)
            self.sortKeyCombox.setCurrentIndex(0)
            self.sortKeyCombox.blockSignals(blocked)

    def SetPageLoading(self, loading):
        self.bookList.UpdateState(loading)
        self.spinBox.setEnabled(not loading)
        self.jumpButton.setEnabled(not loading)

    def _OnFavoriteQueryError(self, seq):
        if seq != self._querySeq:
            return
        self.SetPageLoading(False)
        QtOwner().CloseLoading()

    def LoadBookList(self, page=None, replace=False):
        self.UpdateSortAvailability()
        page = self.bookList.page if page is None else page
        self.SetPageLoading(True)
        self._querySeq += 1
        seq = self._querySeq
        sortId = self.sortIdCombox.currentIndex()
        sortKey = self.sortKeyCombox.currentIndex()
        name = self.folderBox.currentText()
        fid = self.GetFidByName(name)
        criteria = FavoriteQuery(text=self.searchText, folder_id=fid,
                                 sort_field=LOCAL_FAVORITE_SORT_FIELDS[sortKey], descending=sortId == 0)
        canUseDb = QtOwner().IsCanUseDb()
        key = (criteria, canUseDb)
        if self._snapshot is not None and key == self._snapshotKey:
            self.LoadSnapshotPage(page, replace, seq)
            return
        # sortKey==0为收藏时间，或离线未启用book.db时，直接后台SQL分页，避免全表拉取
        if sortKey == 0 or not canUseDb:
            request = PageRequest(page, FAVORITE_PAGE_SIZE)
            self.db.QueryFavoritePageAsync(
                criteria,
                request,
                callback=lambda result, s=seq, r=replace: self._OnFavoritePageLoaded(result, s, r),
                errorCallback=lambda _es, s=seq: self._OnFavoriteQueryError(s),
            )
            return
        # sortKey>0且启用book.db时，后台拉取匹配ID再关联book.db做全局指标排序并缓存快照
        self.db.QueryFavoritesAsync(
            criteria,
            callback=lambda books, s=seq, k=key, p=page, r=replace: self._OnFavoritesForMetricSort(books, s, k, p, r),
            errorCallback=lambda _es, s=seq: self._OnFavoriteQueryError(s),
        )

    def _OnFavoritePageLoaded(self, result, seq, replace):
        if seq != self._querySeq:
            return
        pending = (result, replace, seq)
        if QtOwner().IsCanUseDb() and result.items:
            sql = SqlServer.GetBookByIds([book.id for book in result.items])
            self.AddSqlTask("book", sql, SqlServer.TaskTypeSelectBook, self.SearchLocalBack, pending)
        else:
            self.SearchLocalBack(result.items, pending)

    def _OnFavoritesForMetricSort(self, books, seq, key, page, replace):
        if seq != self._querySeq:
            return
        if books and QtOwner().IsCanUseDb():
            sql = SqlServer.GetBookMetrics([book.id for book in books])
            self.AddSqlTask("book", sql, SqlServer.TaskTypeSelectBook, self.ReceiveSortMetrics,
                            (books, key, page, replace, seq))
            return
        self._snapshot = books
        self._snapshotKey = key
        self.LoadSnapshotPage(page, replace, seq)

    def ReceiveSortMetrics(self, metrics, pending):
        if len(pending) == 5:
            books, key, page, replace, seq = pending
            if seq != getattr(self, "_querySeq", seq):
                return
        else:
            books, key, page, replace = pending
            seq = getattr(self, "_querySeq", 0)
        if not isinstance(metrics, list):
            self.SetPageLoading(False)
            QtOwner().CloseLoading()
            return
        criteria = key[0]
        field = criteria.sort_field

        def _norm(val):
            if val is None:
                return None
            if field in DATE_SORT_FIELDS:
                return str(val)[:19] if val else None
            try:
                return int(val)
            except (TypeError, ValueError):
                return None

        values = {book.id: _norm(getattr(book, field, None)) for book in metrics}
        known = [book for book in books if values.get(book.id) is not None]
        missing = [book for book in books if values.get(book.id) is None]
        known.sort(key=lambda book: book.id)
        known.sort(key=lambda book: values[book.id], reverse=criteria.descending)
        missing.sort(key=lambda book: book.id)
        self._snapshot = known + missing
        self._snapshotKey = key
        self.LoadSnapshotPage(page, replace, seq)

    def LoadSnapshotPage(self, page, replace, seq=None):
        if seq is None:
            seq = getattr(self, "_querySeq", 0)
        request = PageRequest(page, FAVORITE_PAGE_SIZE).clamp(len(self._snapshot))
        books = self._snapshot[request.offset:request.offset + request.page_size]
        result = PageResult.from_total(books, request, len(self._snapshot))
        pending = (result, replace, seq)
        if QtOwner().IsCanUseDb() and books:
            sql = SqlServer.GetBookByIds([book.id for book in books])
            self.AddSqlTask("book", sql, SqlServer.TaskTypeSelectBook, self.SearchLocalBack, pending)
        else:
            self.SearchLocalBack(books, pending)

    def SearchLocalBack(self, bookList, pending):
        if len(pending) == 3:
            result, replace, seq = pending
            if seq != getattr(self, "_querySeq", seq):
                return
        else:
            result, replace = pending
        QtOwner().CloseLoading()
        if replace:
            self.bookList.clear()
        bookDict = {book.id: book for book in bookList} if isinstance(bookList, list) else {}
        for info in result.items:
            self.bookList.AddBookItemByDbBook(bookDict.get(info.id, info), isShowHistory=True)
        self.bookList.UpdatePage(result.page, result.pages)
        self.UpdatePageNum(result)
        self.SetPageLoading(False)
        return

    def UpdatePageNum(self, result):
        self.pages.setText("{}/{}".format(self.bookList.page, self.bookList.pages) + Str.GetStr(Str.Page))
        self.nums.setText(Str.GetStr(Str.FavoriteNum) + ": {}".format(result.total))
        self.spinBox.setMaximum(self.bookList.pages)
        self.spinBox.setValue(self.bookList.page)
        self.bookList.UpdateState()

    def RefreshDataFocus(self):
        self._snapshot = None
        self.bookList.UpdatePage(1, 1)
        self.bookList.UpdateState()
        self.bookList.clear()
        self.RefreshData()

    def DelCallBack(self, bookId):
        self.DelFavorites(bookId)
        self.RefreshData()
        pass

    def BatchDelCallBack(self, bookIds):
        ids = [str(bid) for bid in bookIds]
        if ids:
            for bid in ids:
                self.allBookIds.discard(bid)
                self._pendingDelIds.add(bid)
                self._pendingAddIds.discard(bid)
                for idSet in self.fidBookList.values():
                    idSet.discard(bid)
            self.db.DelFavoritesBatchAsync(ids)
        self._snapshot = None
        self.RefreshData()
        pass

    def IsHave(self, bookId):
        return str(bookId) in self.allBookIds

    def AddFavorites(self, bookInfo):
        bid = str(bookInfo.id)
        self.allBookIds.add(bid)
        self._pendingAddIds.add(bid)
        self._pendingDelIds.discard(bid)
        self._snapshot = None
        self.db.AddBookToDBAsync(bookInfo)
        QtOwner().ShowMsg(Str.GetStr(Str.AddFavoriteSuc))

    def AddFavoritesAndFidName(self, bookInfo):
        bid = str(bookInfo.id)
        self.allBookIds.add(bid)
        self._pendingAddIds.add(bid)
        self._pendingDelIds.discard(bid)
        self._snapshot = None
        self.db.AddBookToDBAsync(bookInfo)

    def DelFavorites(self, bookId):
        bid = str(bookId)
        self.allBookIds.discard(bid)
        self._pendingDelIds.add(bid)
        self._pendingAddIds.discard(bid)
        for idSet in self.fidBookList.values():
            idSet.discard(bid)
        self._snapshot = None
        self.db.DelFavoriteDBAsync(bid)

    def AddFidByName(self, name):
        if not name:
            return False
        for v in self.folderDict.values():
            if v == name:
                return False
        newFid = max(self._nextFid, max(self.folderDict.keys(), default=0) + 1)
        self._nextFid = newFid + 1
        self._folderMutated = True
        self.folderDict[newFid] = name
        self.fidBookList.setdefault(newFid, set())
        self.db.AddFavoriteFidAsync(name, fid=newFid)
        self.InitFolder(preserveSelection=True)
        return True

    def DelFidByName(self, name):
        fid = 0
        for k, v in self.folderDict.items():
            if v == name:
                fid = k
                break
        if not fid:
            return False
        self._folderMutated = True
        self.folderDict.pop(fid, None)
        self.fidBookList.pop(fid, None)
        self._snapshot = None
        self.db.DelFavoriteFidAsync(fid)
        self.InitFolder()
        return True

    def UpdateBookFid(self, bookList, fids):
        ids = [str(bid) for bid in bookList]
        validFids = {int(f) for f in fids if int(f) != 0}
        self._folderMutated = True
        for bid in ids:
            for idSet in self.fidBookList.values():
                idSet.discard(bid)
            for fid in validFids:
                self.fidBookList.setdefault(fid, set()).add(bid)
        self._snapshot = None
        self.db.UpdateBooksFavoriteFidAsync(ids, validFids)
        return True

    def LoadNextPage(self):
        if self.bookList.page >= self.bookList.pages:
            self.SetPageLoading(False)
            return
        self.LoadBookList(self.bookList.page + 1)

    def JumpPage(self):
        page = self.spinBox.value()
        if self.bookList.isLoadingPage or not 1 <= page <= self.bookList.pages:
            return
        self.LoadBookList(page, replace=True)

    def RefreshData(self):
        QtOwner().ShowLoading()
        self.LoadBookList(replace=True)

    def InitFolder(self, preserveSelection=False):
        prevName = self.folderBox.currentText() if preserveSelection else ""
        blocked = self.folderBox.blockSignals(True)
        try:
            self.folderBox.clear()
            self.folderBox.addItem(Str.GetStr(Str.All))
            items = list(self.folderDict.values())
            self.folderBox.addItems(items)
            if prevName:
                idx = self.folderBox.findText(prevName)
                self.folderBox.setCurrentIndex(idx if idx >= 0 else 0)
            else:
                self.folderBox.setCurrentIndex(0)
        finally:
            self.folderBox.blockSignals(blocked)
        return

    def ClearFolder(self):
        blocked = self.folderBox.blockSignals(True)
        try:
            self.folderBox.clear()
            self.folderBox.addItem(Str.GetStr(Str.All))
            self.folderBox.setCurrentIndex(0)
        finally:
            self.folderBox.blockSignals(blocked)
        return

    def MoveCallBack(self, bookId):
        self.lastMoveBookIds = [bookId]
        QtOwner().OpenLocalFavoriteFold(bookId, self.MoveOkBack, self.FoldChangeBack)
        return

    def BatchMoveCallBack(self, bookIds):
        self.lastMoveBookIds = bookIds[:]
        QtOwner().OpenLocalFavoriteFold(bookIds, self.MoveOkBack, self.FoldChangeBack)
        return

    def MoveOkBack(self):
        ## 如果检查移动的不在,则hidden book
        # self.RefreshDataFocus()
        self._snapshot = None
        self.RefreshData()
        QtOwner().ShowMsg(Str.GetStr(Str.Ok))
        return

    def FoldChangeBack(self):
        # self.RefreshDataFocus()
        return

    def SetTipText(self, str):
        self.tipText.setProperty("role", "danger")
        self.tipText.setStyleSheet("background-color:transparent;color:{}".format(QtOwner().GetSemanticColor("danger")))
        self.tipText.setText(str)

    def SetEnable(self, enable):
        self.importButton.setEnabled(enable)
        # self.allDownButton.setEnabled(enable)
        self.sortIdCombox.setEnabled(enable)
        self.sortKeyCombox.setEnabled(enable)
        self.folderBox.setEnabled(enable)


