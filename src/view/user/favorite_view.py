import json

from PySide6 import QtWidgets

from config.setting import Setting
from interface.ui_favorite import Ui_Favorite
from qt_owner import QtOwner
from server import req, User, Log
from server.book_query import BookQuery, SORT_FIELDS, FAVORITE_SORT_FIELDS, SqlStatement
from server.sql_server import SqlServer
from task.qt_task import QtTaskBase
from tools.book import BookMgr
from tools.status import Status
from tools.str import Str
from tools.page_result import PageResult, PageRequest


class FavoriteView(QtWidgets.QWidget, Ui_Favorite, QtTaskBase):
    def __init__(self):
        super(self.__class__, self).__init__()
        Ui_Favorite.__init__(self)
        QtTaskBase.__init__(self)
        self.setupUi(self)

        self.dealCount = 0
        self.dirty = False

        # self.bookList.InitBook(self.LoadNextPage)

        self.sortList = ["dd", "da", "ld", "vd"]
        # self.bookList.InstallDel()

        self.sortId = 1
        self.reupdateBookIds = set()
        self.allFavoriteIds = dict()
        self.maxSortId = 0
        self._syncSeq = 0
        self._syncMode = "full"
        self._syncReprobed = False
        self._syncOrderedIds = []
        self._syncSeenIds = set()
        self._syncRemoteTotal = None
        self._syncExpectedTotal = None
        self._appendNewIds = []
        self._appendSeenIds = set()
        self._syncedRemoteTotal = None
        self._syncedLocalCount = None
        self._pageLimit = 20
        self.bookList.isFavorite = True
        self.bookList.isDelMenu = True
        self.bookList.LoadCallBack = self.LoadNextPage
        self.bookList.DelCallBack = self.DelCallBack
        self.bookList.BatchDelCallBack = self.BatchDelCallBack
        self.resetCnt = 5
        self.sortCombox.currentIndexChanged.connect(self.RefreshDataFocus)

        # self.someDownButton.clicked.connect(self.bookList.OpenBookDownloadAll)
        self.searchText = ""
        self.isLocal = False
        self.isLocal = Setting.IsOpenLocalFavorite.value
        self.SetLocal(self.isLocal)

        self.sortIdCombox.currentIndexChanged.connect(self.RefreshDataFocus)
        self.sortKeyCombox.currentIndexChanged.connect(self.RefreshDataFocus)
        self.lineEdit.textChanged.connect(self.SearchTextChange)
        self.localWidget.SetState(self.isLocal)
        self.localWidget.Switch.connect(self.SwitchLocalButton)

    def SwitchCurrent(self, **kwargs):
        refresh = kwargs.get("refresh")
        if not QtOwner().IsCanUseDb():
            self.isLocal = False
            self.SetLocal(False)
            self.localWidget.SetState(False)

        if refresh or self.bookList.count() <= 0:
            self.RefreshDataFocus()

    def SearchTextChange(self, text):
        self.searchText = text
        self.bookList.clear()
        self.RefreshData()

    # def SearchTextChangeBack(self, bookList, bakKey):
    #     if bakKey == self.searchText:
    #         self.bookList.UpdatePage(1, 1)
    #         self.bookList.UpdateState()
    #         self.bookList.clear()
    #         for info in bookList:
    #             self.bookList.AddBookItemByBook(info, isShowHistory=True)
    #         self.UpdatePageNum()
    #         return

    def SwitchLocalButton(self, isLocal):
        if isLocal and not Setting.IsOpenLocal.value:
            QtOwner().ShowError(Str.GetStr(Str.NotOpenLocal))
        Setting.IsOpenLocalFavorite.SetValue(isLocal)
        self.SetLocal(Setting.IsOpenLocalFavorite.value)
        if isLocal:
            self.InitFavorite()
        else:
            self._syncSeq += 1

    def SetLocal(self, isLocal):
        self.isLocal = isLocal
        self.sortCombox.setVisible(not isLocal)
        self.sortIdCombox.setVisible(isLocal)
        self.sortKeyCombox.setVisible(isLocal)
        self.label.setEnabled(isLocal)
        self.lineEdit.setEnabled(isLocal)
        return

    def UpdatePageNum(self, maxNum=0):
        if not self.isLocal:
            maxFovorite = maxNum
        else:
            maxFovorite = len(self.allFavoriteIds)
        # self.bookList.pages = max(0, (maxFovorite-1)) // 20 + 1
        self.pages.setText("{}/{}".format(self.bookList.page, self.bookList.pages) + Str.GetStr(Str.Page))
        self.nums.setText(Str.GetStr(Str.FavoriteNum) + ": {}".format(maxFovorite))
        self.spinBox.setMaximum(self.bookList.pages)
        self.spinBox.setValue(self.bookList.page)
        self.bookList.UpdateState()

    def _ResetSyncBuffers(self):
        self._syncOrderedIds = []
        self._syncSeenIds = set()
        self._syncRemoteTotal = None
        self._syncExpectedTotal = None
        self._appendNewIds = []
        self._appendSeenIds = set()
        self._syncReprobed = False

    def InitFavorite(self):
        self._syncSeq += 1
        if not QtOwner().IsCanUseDb():
            self.SetLocal(False)
            # self.localWidget.setVisible(False)
            return
        if not Setting.IsOpenLocalFavorite.value:
            self.SetLocal(False)
            return

        self.SetLocal(True)
        self.resetCnt = 5
        self.reupdateBookIds.clear()
        self._ResetSyncBuffers()
        self.AddSqlTask("book", "", SqlServer.TaskTypeSelectFavorite, self.LoadAllFavoriteBack, self._syncSeq)
        return

    def LoadAllFavoriteBack(self, data, syncSeq=None):
        if syncSeq is not None and syncSeq != self._syncSeq:
            return
        if data is None:
            return
        if isinstance(data, dict):
            rows = data.get("items") or []
            meta = data.get("meta")
        else:
            rows = data
            meta = None
        if not rows and not QtOwner().IsCanUseDb():
            return
        self.allFavoriteIds.clear()
        for _id, sortId in rows:
            self.allFavoriteIds[_id] = sortId
        self.maxSortId = max(self.allFavoriteIds.values()) if self.allFavoriteIds else 0
        if meta is not None:
            self._syncedRemoteTotal, self._syncedLocalCount = int(meta[0]), int(meta[1])
        else:
            self._syncedRemoteTotal = None
            self._syncedLocalCount = None
        self.UpdatePageNum()
        if self.allFavoriteIds:
            expectedTotal = self._GetExpectedRemoteTotal()
            self._syncExpectedTotal = expectedTotal
            self._syncMode = "probe"
            self._syncReprobed = False
            probePage = max(1, (expectedTotal - 1) // self._pageLimit + 1)
            self.LoadPage(probePage, self._syncSeq)
        else:
            self._syncMode = "full"
            self.LoadPage(1, self._syncSeq)
        return

    def _GetSyncMetaTuple(self):
        if self._syncedRemoteTotal is None:
            return None
        return (self._syncedRemoteTotal, self._syncedLocalCount)

    def _GetExpectedRemoteTotal(self):
        if self._syncedRemoteTotal is not None and self._syncedLocalCount == len(self.allFavoriteIds):
            return self._syncedRemoteTotal
        return len(self.allFavoriteIds)

    def UpdateSortId(self, bookId):
        self.maxSortId += 1
        self.allFavoriteIds[bookId] = self.maxSortId
        return self.maxSortId

    def RefreshDataFocus(self):
        User().category.clear()
        self.bookList.UpdatePage(1, 1)
        self.bookList.UpdateState()
        self.bookList.clear()
        self.RefreshData()

    def DelCallBack(self, bookId):
        QtOwner().ShowLoading()
        self.AddHttpTask(req.FavoritesAdd(bookId), self.DelAndFavoritesBack, bookId)
        pass

    def BatchDelCallBack(self, bookIds):
        QtOwner().ShowLoading()
        for bookId in bookIds:
            self.AddHttpTask(req.FavoritesAdd(bookId), self.DelAndFavoritesBack, bookId)

    def DelAndFavoritesBack(self, raw, bookId):
        QtOwner().CloseLoading()
        st = raw["st"]
        if st == Status.Ok:
            info = BookMgr().GetBook(bookId)
            if info:
                info.isFavourite = False
            if bookId in self.allFavoriteIds:
                self.allFavoriteIds.pop(bookId)
                if self._syncedRemoteTotal is not None:
                    self._syncedRemoteTotal = max(0, self._syncedRemoteTotal - 1)
                    self._syncedLocalCount = len(self.allFavoriteIds)
            if self.isLocal:
                payload = {
                    "delete_ids": [bookId],
                    "sync_meta": self._GetSyncMetaTuple(),
                }
                self.AddSqlTask("book", payload, SqlServer.TaskTypeUpdateFavorite)
            self.bookList.DelBookID(bookId)
            # self.RefreshDataFocus()

    def AddFavorites(self, bookId):
        if bookId in self.allFavoriteIds:
            sortId = self.allFavoriteIds[bookId]
        else:
            sortId = self.UpdateSortId(bookId)
            if self._syncedRemoteTotal is not None:
                self._syncedRemoteTotal += 1
                self._syncedLocalCount = len(self.allFavoriteIds)
        if self.isLocal:
            payload = {
                "rows": [(bookId, sortId)],
                "sync_meta": self._GetSyncMetaTuple(),
            }
            self.AddSqlTask("book", payload, SqlServer.TaskTypeUpdateFavorite)

    def LoadNextPage(self):
        if self.bookList.page >= self.bookList.pages:
            self.bookList.UpdateState()
            return
        self.RefreshData(self.bookList.page + 1)

    def LoadPage(self, page, syncSeq=None):
        if not Setting.UserId.value:
            return
        if syncSeq is None:
            syncSeq = self._syncSeq
        elif syncSeq != self._syncSeq:
            return
        Log.Info("load favorite page:{}".format(page))
        self.SetTipText(Str.GetStr(Str.Update)+f":{page}")
        self.AddHttpTask(req.FavoritesReq(page, "da"), self.UpdatePagesBack, (page, syncSeq))
        # QtOwner().ShowLoading()

    def _GetLocalTailIds(self, count):
        if count <= 0:
            return []
        return [
            bookId for bookId, _ in sorted(
                self.allFavoriteIds.items(),
                key=lambda item: item[1],
                reverse=True,
            )[:count]
        ]

    def _StartFullSync(self, syncSeq, firstPageIds=None, total=None, pages=None):
        self._syncMode = "full"
        self._syncOrderedIds = []
        self._syncSeenIds = set()
        self._appendNewIds = []
        self._appendSeenIds = set()
        self._syncRemoteTotal = None
        if firstPageIds is not None:
            self._syncRemoteTotal = total
            for bookId in firstPageIds:
                if bookId not in self._syncSeenIds:
                    self._syncSeenIds.add(bookId)
                    self._syncOrderedIds.append(bookId)
            self.SetTipText(Str.GetStr(Str.FavoriteLoading) + "{}/{}".format(1, pages))
            if pages > 1:
                self.LoadPage(2, syncSeq)
            else:
                self.LoadPageComplete(True)
            return
        self.LoadPage(1, syncSeq)

    def _CompleteAppendSync(self, remoteTotal):
        self.SetLocal(True)
        self.SetTipText(Str.GetStr(Str.Updated))
        addedRows = []
        for bookId in self._appendNewIds:
            sortId = self.UpdateSortId(bookId)
            addedRows.append((bookId, sortId))
        totalCount = len(self.allFavoriteIds)
        self._syncedRemoteTotal = remoteTotal
        self._syncedLocalCount = totalCount
        payload = {
            "rows": addedRows,
            "delete_ids": [],
            "sync_meta": (remoteTotal, totalCount),
        }
        self.AddSqlTask("book", payload, SqlServer.TaskTypeUpdateFavorite)
        Log.Info(
            "favorite sync incremental append complete: local={}, remote_total={}, added={}".format(
                totalCount, remoteTotal, len(addedRows)
            )
        )
        self.UpdatePageNum()
        self._ResetSyncBuffers()

    def SetTipText(self, str):
        self.msgLabel.setProperty("role", "danger")
        self.msgLabel.setStyleSheet("background-color:transparent;color:{}".format(QtOwner().GetSemanticColor("danger")))
        self.msgLabel.setText(str)

    def JumpPage(self):
        page = self.spinBox.value()
        if self.bookList.isLoadingPage or not 1 <= page <= self.bookList.pages:
            return
        self.RefreshData(page, replace=True)

    def RefreshData(self, page=1, replace=False):
        QtOwner().ShowLoading()
        if self.isLocal:
            if not Setting.UserId.value:
                self.SetPageLoading(False)
                QtOwner().CloseLoading()
                self.bookList.clear()
                return
            query = self.BuildBookQuery()
            self.AddSqlTask("book", (query, PageRequest(page)), SqlServer.TaskTypeSelectBookPage,
                            self.ReceiveLocalPage, (page, self.searchText, replace))
        else:
            sort = self.sortList[self.sortCombox.currentIndex()]
            self.AddHttpTask(req.FavoritesReq(page, sort), self.SearchBack, (page, replace))

    def BuildBookQuery(self):
        text = self.lineEdit.text()
        enabled = {"title": True, "author": True,
                   "description": True, "tags":True,
                   "categories": True, "creator": True}
        fields = tuple(field for field, selected in enabled.items() if selected)
        return BookQuery(text=text, fields=fields,
                         sort_field=FAVORITE_SORT_FIELDS[self.sortKeyCombox.currentIndex()],
                         descending=self.sortIdCombox.currentIndex() == 0, link_favorite_user=Setting.UserId.value)

    def ReceiveLocalPage(self, result, v):
        requestedPage, bakKey, isClear = v
        if bakKey == self.searchText:
            if result is None:
                self.SetPageLoading(False)
                QtOwner().CloseLoading()
                QtOwner().ShowError(Str.GetStr(Str.Error))
                return
            if result.page != requestedPage:
                self.bookList.clear()
            if isClear:
                self.bookList.clear()
            self.ApplyPageResult(result)

    def ApplyPageResult(self, result):
        QtOwner().CloseLoading()
        self.bookList.UpdatePage(result.page, result.pages)
        self.SetPageLoading(True)
        self.spinBox.setMaximum(result.pages)
        self.spinBox.setValue(result.page)
        self.pages.setText(self.bookList.GetPageStr())
        self.nums.setText(Str.GetStr(Str.FavoriteNum) + ": {}".format(len(self.allFavoriteIds)))
        try:
            for item in result.items:
                self.bookList.AddBookItemByDbBook(item, isShowHistory=True)
        finally:
            self.SetPageLoading(False)

    def SetPageLoading(self, loading):
        self.bookList.UpdateState(loading)
        self.spinBox.setEnabled(not loading)
        self.jumpButton.setEnabled(not loading)

    # def SearchLocalBack(self, bookList):
    #     QtOwner().CloseLoading()
    #     for info in bookList:
    #         self.bookList.AddBookItemByBook(info, isShowHistory=True)
    #     self.UpdatePageNum()
    #     return

    def SearchBack(self, raw, pending):
        QtOwner().CloseLoading()
        try:
            st = raw.get("st")
            if st == Str.Ok:
                data = raw["data"]
                data = json.loads(data)
                info = data.get("data", {}).get("comics", {})
                result = PageResult.from_remote(info)
                if pending[1]:
                    self.bookList.clear()
                self.bookList.UpdatePage(result.page, result.pages)
                self.bookList.UpdateState(True)
                self.nums.setText(Str.GetStr(Str.FavoriteNum) + ": {}".format(result.total))
                for bookInfo in result.items:
                    self.bookList.AddBookByDict(bookInfo)
                self.UpdatePageNum(result.total)
            else:
                QtOwner().ShowError(Str.GetStr(st))
        except Exception as es:
            Log.Error(es)
        finally:
            self.bookList.UpdateState()
            self.spinBox.setEnabled(True)
            self.jumpButton.setEnabled(True)

    def UpdatePagesBack(self, raw, backParam):
        if isinstance(backParam, tuple):
            reqPage, syncSeq = backParam
        else:
            reqPage, syncSeq = backParam, self._syncSeq
        if syncSeq != self._syncSeq:
            return

        loadPage = 0
        try:
            if raw.get("st", Status.Ok) != Status.Ok:
                raise RuntimeError("favorite sync failed: {}".format(raw.get("st")))
            data = raw["data"]
            data = json.loads(data)
            info = data.get("data", {}).get("comics", {})
            total = int(info["total"])
            page = int(info["page"])
            pages = int(info["pages"])
            limit = max(1, int(info.get("limit") or self._pageLimit or 20))
            self._pageLimit = limit
            pageBookIds = [bookInfo.get("_id") for bookInfo in info.get("docs", []) if bookInfo.get("_id")]
            uniquePageIds = list(dict.fromkeys(pageBookIds))

            if self._syncMode == "probe":
                expectedTotal = (
                    self._syncExpectedTotal
                    if self._syncExpectedTotal is not None
                    else self._GetExpectedRemoteTotal()
                )
                if total == 0:
                    if not self.allFavoriteIds:
                        self.LoadPageComplete(False)
                    else:
                        self._syncOrderedIds = []
                        self._syncRemoteTotal = 0
                        self.LoadPageComplete(True)
                    return

                expectedLastPage = max(1, (expectedTotal - 1) // limit + 1) if expectedTotal > 0 else 1
                if not self._syncReprobed and expectedLastPage != reqPage:
                    self._syncReprobed = True
                    self.LoadPage(expectedLastPage, syncSeq)
                    return

                # 情况 1：总数一致且仍在最后一页，校验末尾页集合与本地最新 N 条一致即直接跳过
                if total == expectedTotal and page == pages and uniquePageIds:
                    localTailIds = self._GetLocalTailIds(len(uniquePageIds))
                    if set(localTailIds) == set(uniquePageIds):
                        Log.Info(
                            "favorite sync skipped on last page {}: local={}, expected_total={}, remote_total={}".format(
                                page, len(self.allFavoriteIds), expectedTotal, total
                            )
                        )
                        self.LoadPageComplete(False)
                        return

                # 情况 2：总数增加且当前页仍处于合法范围内，尝试只增量追加尾部新增页
                if total > expectedTotal and page <= pages and uniquePageIds:
                    splitIdx = 0
                    while splitIdx < len(uniquePageIds) and uniquePageIds[splitIdx] in self.allFavoriteIds:
                        splitIdx += 1
                    existingPrefix = uniquePageIds[:splitIdx]
                    newSuffix = uniquePageIds[splitIdx:]
                    if (
                        splitIdx > 0
                        and all(bid not in self.allFavoriteIds for bid in newSuffix)
                        and set(self._GetLocalTailIds(splitIdx)) == set(existingPrefix)
                    ):
                        self._syncRemoteTotal = total
                        self._appendNewIds = list(newSuffix)
                        self._appendSeenIds = set(newSuffix)
                        if pages > page:
                            self._syncMode = "append"
                            self.SetTipText(Str.GetStr(Str.FavoriteLoading) + "{}/{}".format(page, pages))
                            self.LoadPage(page + 1, syncSeq)
                            return
                        if len(self._appendNewIds) == total - expectedTotal:
                            self._CompleteAppendSync(total)
                            return

                Log.Info(
                    "favorite sync fallback to full from page {}: local={}, expected_total={}, remote_total={}, pages={}".format(
                        page, len(self.allFavoriteIds), expectedTotal, total, pages
                    )
                )
                if page == 1:
                    self._StartFullSync(syncSeq, firstPageIds=uniquePageIds, total=total, pages=pages)
                else:
                    self._StartFullSync(syncSeq)
                return

            if self._syncMode == "append":
                expectedTotal = (
                    self._syncExpectedTotal
                    if self._syncExpectedTotal is not None
                    else self._GetExpectedRemoteTotal()
                )
                remoteTotal = self._syncRemoteTotal if self._syncRemoteTotal is not None else total
                if any(bid in self.allFavoriteIds for bid in uniquePageIds):
                    Log.Info(
                        "favorite sync append overlap on page {}, fallback to full".format(page)
                    )
                    self._StartFullSync(syncSeq)
                    return
                for bookId in uniquePageIds:
                    if bookId not in self._appendSeenIds:
                        self._appendSeenIds.add(bookId)
                        self._appendNewIds.append(bookId)
                self.SetTipText(Str.GetStr(Str.FavoriteLoading) + "{}/{}".format(page, pages))
                if pages > page:
                    self.LoadPage(page + 1, syncSeq)
                    return
                if len(self._appendNewIds) == remoteTotal - expectedTotal:
                    self._CompleteAppendSync(remoteTotal)
                else:
                    Log.Info(
                        "favorite sync append delta mismatch: added={}, expected_delta={}, fallback to full".format(
                            len(self._appendNewIds), remoteTotal - expectedTotal
                        )
                    )
                    self._StartFullSync(syncSeq)
                return

            # full 模式：按 da（旧到新）完整扫描第 1..pages 页
            if page == 1 or self._syncRemoteTotal is None:
                self._syncRemoteTotal = total
            for bookId in pageBookIds:
                if bookId not in self._syncSeenIds:
                    self._syncSeenIds.add(bookId)
                    self._syncOrderedIds.append(bookId)

            if pages > page:
                loadPage = page + 1
            self.SetTipText(Str.GetStr(Str.FavoriteLoading) + "{}/{}".format(page, pages))
        except Exception as es:
            Log.Error(es)
            loadPage = reqPage
            self.resetCnt -= 1
        if self.resetCnt <= 0:
            self._ResetSyncBuffers()
            self.SetTipText(Str.GetStr(Str.Error))
            self.SetLocal(False)
        else:
            if loadPage > 0:
                self.LoadPage(loadPage, syncSeq)
            else:
                self.LoadPageComplete()

    def LoadPageComplete(self, isUpdate=True):
        self.SetLocal(True)
        self.SetTipText(Str.GetStr(Str.Updated))
        if isUpdate:
            oldFavoriteIds = dict(self.allFavoriteIds)
            totalCount = len(self._syncOrderedIds)
            newFavoriteIds = {}
            changedRows = []
            for idx, bookId in enumerate(self._syncOrderedIds):
                sortId = idx + 1
                newFavoriteIds[bookId] = sortId
                if oldFavoriteIds.get(bookId) != sortId:
                    changedRows.append((bookId, sortId))

            delBookIds = list(set(oldFavoriteIds.keys()) - set(newFavoriteIds.keys()))
            self.allFavoriteIds = newFavoriteIds
            self.maxSortId = totalCount
            self.reupdateBookIds = set(newFavoriteIds.keys())
            remoteTotal = self._syncRemoteTotal if self._syncRemoteTotal is not None else totalCount
            self._syncedRemoteTotal = remoteTotal
            self._syncedLocalCount = totalCount

            payload = {
                "rows": changedRows,
                "delete_ids": delBookIds,
                "sync_meta": (remoteTotal, totalCount),
            }
            self.AddSqlTask("book", payload, SqlServer.TaskTypeUpdateFavorite)
            Log.Info(
                "favorite sync complete: local={}, remote_total={}, changed={}, deleted={}".format(
                    totalCount, remoteTotal, len(changedRows), len(delBookIds)
                )
            )
            self.UpdatePageNum()
        self._ResetSyncBuffers()