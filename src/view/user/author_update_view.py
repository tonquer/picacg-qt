import json
import time
from datetime import datetime

from PySide6.QtCore import QCoreApplication, Qt, QTimer
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import QCheckBox, QLabel, QWidget

from component.layout.flow_layout import FlowLayout
from config.setting import Setting
from interface.ui_author_update import Ui_AuthorUpdate
from qt_owner import QtOwner
from server import req, Log
from server.book_mapping import DbBook
from server.book_query import FavoriteQuery, normalize_author
from server.sql_server import SqlServer
from task.qt_task import QtTaskBase
from tools.book import Book
from tools.langconv import ToZhHans
from tools.str import Str
from tools.tool import ToolUtil
from tools.user import User


def _Tr(text):
    return QCoreApplication.translate("AuthorUpdate", text, None)


def _NormAuthor(name):
    """作者名归一化：去空白、转简体、小写，过滤无效占位作者。"""
    return normalize_author(name)


def _NormSearchText(text):
    """搜索文本归一化：转简体并小写，便于简繁与大小写无关匹配。"""
    if not isinstance(text, str):
        return ""
    text = text.strip()
    if not text:
        return ""
    try:
        text = ToZhHans(text)
    except Exception:
        pass
    return text.lower()


def _ParseTick(v):
    """哔咔时间格式 2024-01-02T03:04:05.678Z -> unix 时间戳；解析失败返回 0。"""
    if not v or not isinstance(v, str):
        return 0
    try:
        return int(datetime.fromisoformat(v.replace("Z", "+00:00")).timestamp())
    except Exception:
        return 0


def _TickToIso(ts):
    """unix 时间戳 -> UTC ISO-8601 字符串，用于 SQLite 字符串范围过滤。"""
    if not ts or ts <= 0:
        return ""
    return time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(int(ts)))


def _TickToIso19(ts):
    """unix 时间戳 -> 精确到秒的 UTC ISO 前缀（19 字符），用于判定是否晚于上次刷新。"""
    if not ts or ts <= 0:
        return ""
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(int(ts)))


class AuthorUpdateView(QWidget, Ui_AuthorUpdate, QtTaskBase):
    """关注作者更新：收集收藏（云端 + 本地收藏）里的作者，优先使用本地书库，不可用时回退在线检索。"""

    MAX_CONCURRENT = 4              # 在线模式同时在飞的请求数
    MAX_FAVORITE_PAGES = 20         # 在线拉取云端收藏最多页数（每页 20 本，避免收藏过多产生大量请求）
    MAX_ONLINE_AUTHORS = 50         # 在线模式最多查询多少位作者（优先按收藏数与近期收藏排序）
    MAX_AUTHOR_FACETS = 150         # 作者过滤面板最多展示多少位最近更新的作者
    AUTHOR_BOX_WIDTH = 196          # 作者复选框统一列宽，保证流式布局对齐不拥挤
    AUTHOR_PANEL_MAX_HEIGHT = 168   # 作者过滤滚动区最大高度
    PAGE_SIZE = 40                  # 列表每页渲染作品数，滚动到底部加载下一页
    AUTO_REFRESH_SECOND = 30 * 60   # 切回本页时，距上次刷新超过这个时间才自动重新检查
    RANGE_DAYS = [7, 30, 90, 0]     # 0 = 全部

    def __init__(self):
        QWidget.__init__(self)
        Ui_AuthorUpdate.__init__(self)
        QtTaskBase.__init__(self)
        self.setupUi(self)
        self.setObjectName("authorUpdateView")

        self.bookList.LoadCallBack = self.LoadNextPage

        self._searchTimer = QTimer(self)
        self._searchTimer.setSingleShot(True)
        self._searchTimer.setInterval(180)
        self._searchTimer.timeout.connect(self._FlushSearchText)
        self.lineEdit.textChanged.connect(self._OnSearchTextEdited)
        self.lineEdit.returnPressed.connect(self._FlushSearchText)
        self.searchText = ""

        self.rangeBox.currentIndexChanged.connect(self.Render)
        self.hideFavoriteBox.stateChanged.connect(self.Render)
        self.refreshButton.clicked.connect(self.Refresh)
        self.jumpButton.clicked.connect(self.JumpPage)

        self.authorScrollArea.hide()
        self.selectAllButton.hide()
        self.saveButton.hide()
        self.authorScrollArea.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        self.authorScrollArea.viewport().setAutoFillBackground(False)
        self.authorPanel.setStyleSheet("background: transparent;")
        self.authorPanel.setAutoFillBackground(False)
        self.authorFlowLayout = FlowLayout(self.authorPanel)
        self.authorFlowLayout.setSpacing(6)
        self.authorFlowLayout.setContentsMargins(2, 4, 2, 4)
        self.unfoldButton.clicked.connect(self.ToggleAuthorFilter)
        self.selectAllButton.clicked.connect(self.ToggleSelectAllAuthors)
        self.saveButton.clicked.connect(self.ApplyAuthorFilter)

        self._gen = 0               # 每次刷新 +1，丢弃旧一轮的回调
        self._dbPageSeq = 0         # 本地书库分页/筛选查询序号，丢弃过期分页回调
        self._running = False
        self._lastRefresh = 0
        self._lastAuthGen = -1
        self._lastUserId = ""
        self._lastCanUseDb = None
        self._lastDbFavoriteUser = ""
        self._useLocalDb = False
        self._usedLocalDb = False
        self._hasDbSnapshot = False
        self._queue = []            # 在线模式待发请求 [(kind, arg)]
        self._inflight = 0
        self._authors = {}          # 归一化作者名 -> 原始作者名
        self._authorCount = {}      # 归一化作者名 -> 收藏作品数（用于在线限流排序）
        self._authorOrder = {}      # 归一化作者名 -> 首次出现序号（越小越靠前/越新）
        self._missingAuthorIds = set()
        self._authorTotal = 0       # 收藏中去重后的总作者数
        self._authorQueryTotal = 0  # 本轮实际查询的作者数
        self._authorFacets = []     # [(normKey, displayName, count), ...] 按最近更新时间降序
        self._authorFacetTotal = 0  # 当前条件下实际有作品的作者总数
        self._authorBoxes = {}      # normKey -> QCheckBox
        self._selectedAuthors = set()
        self._isSelectAllAuthors = False
        self._authorPanelDirty = False
        self._reqDone = 0           # 在线模式已完成的作者请求数（每位作者 1 个）
        self._authorOkCount = 0
        self._authorFailCount = 0
        self._favFirstPageFailed = False
        self._favTotalPages = 0
        self._favDonePages = 0
        self._favTruncated = False
        self._authorTruncated = False
        self._triedHttpFavorites = False
        self._favoriteIds = set()
        self._books = {}            # 在线模式：bookId -> Book / DbBook
        self._bookTick = {}         # 在线模式：bookId -> 更新时间戳
        self._bookAuthor = {}       # 在线模式：bookId -> 命中的作者原名
        self._filteredIds = []      # 在线模式：当前筛选条件下的排序结果
        self._renderedCount = 0
        self._totalCount = 0        # 当前筛选条件下的总作品数
        self._newCount = 0
        self._newSince = 0
        self._InitOnlineLimitControls()
        self._lastFavLimit = self._GetMaxFavoritePages()
        self._UpdatePageControls()
        self._SyncOnlineLimitVisibility()

    def retranslateUi(self, AuthorUpdate):
        Ui_AuthorUpdate.retranslateUi(self, AuthorUpdate)
        if hasattr(self, "authorScrollArea"):
            self.unfoldButton.setText(_Tr("展开") if self.authorScrollArea.isHidden() else _Tr("收起"))
            self.selectAllButton.setText(
                Str.GetStr(Str.NotSelectAll) if getattr(self, "_isSelectAllAuthors", False) else Str.GetStr(Str.SelectAll)
            )
            self._UpdateAuthorFilterLabel()
        if not getattr(self, "_running", False):
            if hasattr(self, "bookList"):
                self._UpdatePageControls()
            if getattr(self, "_lastRefresh", 0) or getattr(self, "_authorTotal", 0):
                self._UpdateSummaryText()

    def SwitchCurrent(self, **kwargs):
        canUseDb = QtOwner().IsCanUseDb()
        accountChanged = (self._lastAuthGen != -1) and (
            self._lastAuthGen != QtOwner().requestGeneration
            or self._lastUserId != Setting.UserId.value
        )
        modeChanged = (self._lastCanUseDb is not None) and (self._lastCanUseDb != canUseDb)
        if accountChanged:
            self._selectedAuthors = set()
            self._hasDbSnapshot = False
            self._usedLocalDb = False
            self._lastRefresh = 0
            self._authorFacets = []
            self._authorFacetTotal = 0
            self._authorPanelDirty = True
            self._UpdateAuthorFilterLabel()
        elif modeChanged:
            self._hasDbSnapshot = False
            self._usedLocalDb = False
            self._lastRefresh = 0
        self._SyncOnlineLimitVisibility()
        if not User().isLogin and not canUseDb:
            if accountChanged:
                self.ClearTask()
                self._gen += 1
                self._running = False
                self.bookList.clear()
                self.bookList.UpdatePage(1, 1)
                self._UpdatePageControls()
                self.msgLabel.setText("")
            QtOwner().ShowError(Str.GetStr(Str.NotLogin))
            return
        if self._running and not accountChanged:
            return
        if not self._lastRefresh or time.time() - self._lastRefresh > self.AUTO_REFRESH_SECOND:
            self.Refresh()

    # ---------------- 非本地模式上限设置 ----------------

    def _InitOnlineLimitControls(self):
        try:
            favPages = int(Setting.AuthorUpdateMaxFavPages.value)
        except (TypeError, ValueError):
            favPages = self.MAX_FAVORITE_PAGES
        favPages = max(self.favLimitSpin.minimum(), min(self.favLimitSpin.maximum(), favPages))
        self.favLimitSpin.blockSignals(True)
        self.favLimitSpin.setValue(favPages)
        self.favLimitSpin.blockSignals(False)

        try:
            maxAuthors = int(Setting.AuthorUpdateMaxAuthors.value)
        except (TypeError, ValueError):
            maxAuthors = self.MAX_ONLINE_AUTHORS
        maxAuthors = max(self.authorLimitSpin.minimum(), min(self.authorLimitSpin.maximum(), maxAuthors))
        self.authorLimitSpin.blockSignals(True)
        self.authorLimitSpin.setValue(maxAuthors)
        self.authorLimitSpin.blockSignals(False)

        self.favLimitSpin.valueChanged.connect(self._OnFavLimitChanged)
        self.authorLimitSpin.valueChanged.connect(self._OnAuthorLimitChanged)

    def _OnFavLimitChanged(self, value):
        Setting.AuthorUpdateMaxFavPages.SetValue(int(value))

    def _OnAuthorLimitChanged(self, value):
        Setting.AuthorUpdateMaxAuthors.SetValue(int(value))

    def _GetMaxFavoritePages(self):
        self.favLimitSpin.interpretText()
        return max(1, int(self.favLimitSpin.value()))

    def _GetMaxOnlineAuthors(self):
        self.authorLimitSpin.interpretText()
        return max(1, int(self.authorLimitSpin.value()))

    def _SyncOnlineLimitVisibility(self):
        canUseDb = QtOwner().IsCanUseDb()
        isNonLocal = (
            (not canUseDb)
            or (self._running and not self._useLocalDb)
            or (bool(self._lastRefresh) and not self._usedLocalDb)
        )
        useDbFavorites = bool(canUseDb and Setting.IsOpenLocalFavorite.value and Setting.UserId.value)
        showAuthorLimit = isNonLocal
        showFavLimit = isNonLocal or (User().isLogin and (not useDbFavorites or self._triedHttpFavorites))
        self.favLimitLabel.setVisible(showFavLimit)
        self.favLimitSpin.setVisible(showFavLimit)
        self.authorLimitLabel.setVisible(showAuthorLimit)
        self.authorLimitSpin.setVisible(showAuthorLimit)
        self.onlineLimitWidget.setVisible(showFavLimit or showAuthorLimit)

    # ---------------- 搜索 ----------------

    def _OnSearchTextEdited(self, _text):
        self._searchTimer.start()

    def _FlushSearchText(self):
        self._searchTimer.stop()
        self.SearchTextChange(self.lineEdit.text())

    def SearchTextChange(self, text):
        normalized = text.strip()
        if normalized == self.searchText:
            return
        self.searchText = normalized
        if not self._running:
            self.Render()

    def _MatchesSearch(self, bookId, book, keywords):
        if not keywords:
            return True
        categories = getattr(book, "categories", "")
        if isinstance(categories, list):
            categories = " ".join(str(c) for c in categories if c)
        tags = getattr(book, "tags", "")
        if isinstance(tags, list):
            tags = " ".join(str(t) for t in tags if t)
        haystack = _NormSearchText(" ".join(
            str(part) for part in (
                self._bookAuthor.get(bookId, ""),
                getattr(book, "author", ""),
                getattr(book, "title", ""),
                getattr(book, "title2", ""),
                categories,
                tags,
            ) if part
        ))
        return all(word in haystack for word in keywords)

    # ---------------- 作者过滤 ----------------

    def ToggleAuthorFilter(self):
        if self.authorScrollArea.isHidden():
            self.authorScrollArea.setVisible(True)
            self.selectAllButton.setVisible(True)
            self.saveButton.setVisible(True)
            self.unfoldButton.setText(_Tr("收起"))
            if self._authorPanelDirty or not self._authorBoxes:
                self._RebuildAuthorPanel()
            self._SyncAuthorScrollHeight()
            QTimer.singleShot(0, self._SyncAuthorScrollHeight)
        else:
            self.authorScrollArea.setVisible(False)
            self.selectAllButton.setVisible(False)
            self.saveButton.setVisible(False)
            self.unfoldButton.setText(_Tr("展开"))
            self.widget.updateGeometry()
            self.gridLayout_2.activate()

    def resizeEvent(self, event):
        QWidget.resizeEvent(self, event)
        if hasattr(self, "authorScrollArea") and not self.authorScrollArea.isHidden():
            self._SyncAuthorScrollHeight()

    def _SyncAuthorScrollHeight(self):
        if self.authorScrollArea.isHidden():
            return
        viewportWidth = self.authorScrollArea.viewport().width()
        if viewportWidth <= 120:
            viewportWidth = max(240, self.widget.width() - 32)
        contentHeight = self.authorFlowLayout.heightForWidth(viewportWidth)
        if contentHeight <= 0:
            contentHeight = 36
        if contentHeight + 8 > self.AUTHOR_PANEL_MAX_HEIGHT:
            # 预留纵向滚动条宽度，避免最右列被滚动条遮挡
            contentHeight = self.authorFlowLayout.heightForWidth(max(200, viewportWidth - 18))
        panelHeight = max(28, contentHeight + 6)
        self.authorPanel.setMinimumHeight(panelHeight)
        targetHeight = min(self.AUTHOR_PANEL_MAX_HEIGHT, max(36, panelHeight + 2))
        self.authorScrollArea.setFixedHeight(targetHeight)
        self.authorScrollArea.updateGeometry()
        self.widget.updateGeometry()
        self.gridLayout_2.activate()

    def ToggleSelectAllAuthors(self):
        self._isSelectAllAuthors = not self._isSelectAllAuthors
        self.selectAllButton.setText(
            Str.GetStr(Str.NotSelectAll) if self._isSelectAllAuthors else Str.GetStr(Str.SelectAll)
        )
        for box in self._authorBoxes.values():
            box.setChecked(self._isSelectAllAuthors)

    def ApplyAuthorFilter(self):
        if self._running:
            return
        checked = {key for key, box in self._authorBoxes.items() if box.isChecked()}
        allChecked = bool(self._authorBoxes) and len(checked) == len(self._authorBoxes)
        self._isSelectAllAuthors = allChecked
        self.selectAllButton.setText(
            Str.GetStr(Str.NotSelectAll) if allChecked else Str.GetStr(Str.SelectAll)
        )
        if allChecked:
            self._selectedAuthors = set()
        else:
            self._selectedAuthors = checked
        self._UpdateAuthorFilterLabel()
        self.Render()

    def _SetAuthorFacets(self, facets, facetTotal):
        facets = list(facets or ())
        facetTotal = max(len(facets), int(facetTotal or 0))
        changed = (facets != self._authorFacets) or (facetTotal != self._authorFacetTotal)
        self._authorFacets = facets
        self._authorFacetTotal = facetTotal
        self._UpdateAuthorFilterLabel()
        if changed:
            self._authorPanelDirty = True
            if not self.authorScrollArea.isHidden():
                self._RebuildAuthorPanel()

    def _UpdateAuthorFilterLabel(self):
        parts = []
        selectedCount = len(getattr(self, "_selectedAuthors", ()))
        if selectedCount:
            parts.append(_Tr("已选择 {} 位作者").format(selectedCount))
        facetTotal = getattr(self, "_authorFacetTotal", 0)
        shownCount = len(getattr(self, "_authorFacets", ()))
        if facetTotal > shownCount > 0:
            parts.append(_Tr("共 {} 位（仅显示最近更新前 {} 位）").format(facetTotal, shownCount))
        elif facetTotal > 0:
            parts.append(_Tr("共 {} 位作者有更新").format(facetTotal))
        self.authorNumLabel.setText(" · ".join(parts))

    def _ClearAuthorPanel(self):
        self._authorBoxes.clear()
        while self.authorFlowLayout.count():
            item = self.authorFlowLayout.takeAt(0)
            if item is None:
                break
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()

    def _RebuildAuthorPanel(self):
        self.authorPanel.setUpdatesEnabled(False)
        try:
            self._ClearAuthorPanel()
            if not self._authorFacets:
                emptyLabel = QLabel(_Tr("当前条件下暂无可筛选的作者"), self.authorPanel)
                emptyLabel.setProperty("role", "muted")
                self.authorFlowLayout.addWidget(emptyLabel)
                self._isSelectAllAuthors = False
            else:
                metrics = QFontMetrics(self.authorPanel.font())
                for key, display, count in self._authorFacets:
                    suffix = " ({})".format(count)
                    availTextWidth = max(48, self.AUTHOR_BOX_WIDTH - 34 - metrics.horizontalAdvance(suffix))
                    elided = metrics.elidedText(display, Qt.TextElideMode.ElideRight, availTextWidth)
                    box = QCheckBox(elided + suffix, self.authorPanel)
                    box.setFixedWidth(self.AUTHOR_BOX_WIDTH)
                    box.setToolTip(display + suffix)
                    box.setChecked(key in self._selectedAuthors)
                    self._authorBoxes[key] = box
                    self.authorFlowLayout.addWidget(box)
                self._isSelectAllAuthors = bool(self._authorBoxes) and all(
                    box.isChecked() for box in self._authorBoxes.values()
                )
            self.selectAllButton.setText(
                Str.GetStr(Str.NotSelectAll) if self._isSelectAllAuthors else Str.GetStr(Str.SelectAll)
            )
            self._authorPanelDirty = False
        finally:
            self.authorPanel.setUpdatesEnabled(True)
        if not self.authorScrollArea.isHidden():
            self._SyncAuthorScrollHeight()

    # ---------------- 刷新流程 ----------------

    def _SetPageLoading(self, loading):
        self.bookList.UpdateState(loading)
        enabled = not loading and not self._running
        self.spinBox.setEnabled(enabled)
        self.jumpButton.setEnabled(enabled)
        self.saveButton.setEnabled(enabled)
        self.selectAllButton.setEnabled(not self._running)
        self.favLimitSpin.setEnabled(not self._running)
        self.authorLimitSpin.setEnabled(not self._running)

    def Refresh(self):
        canUseDb = QtOwner().IsCanUseDb()
        if not User().isLogin and not canUseDb:
            QtOwner().ShowError(Str.GetStr(Str.NotLogin))
            return
        self.ClearTask()
        self._gen += 1
        self._dbPageSeq += 1
        gen = self._gen
        self._running = True
        self._lastAuthGen = QtOwner().requestGeneration
        self._lastUserId = Setting.UserId.value
        self._lastCanUseDb = canUseDb
        self._lastDbFavoriteUser = ""
        self._useLocalDb = canUseDb
        self._usedLocalDb = False
        self._hasDbSnapshot = False
        self._queue = []
        self._inflight = 0
        self._authors = {}
        self._authorCount = {}
        self._authorOrder = {}
        self._missingAuthorIds = set()
        self._authorTotal = 0
        self._authorQueryTotal = 0
        self._authorFacets = []
        self._authorFacetTotal = 0
        self._authorPanelDirty = True
        self._reqDone = 0
        self._authorOkCount = 0
        self._authorFailCount = 0
        self._favFirstPageFailed = False
        self._favTotalPages = 0
        self._favDonePages = 0
        self._lastFavLimit = self._GetMaxFavoritePages()
        self._favTruncated = False
        self._authorTruncated = False
        self._triedHttpFavorites = False
        self._favoriteIds = set()
        self._books = {}
        self._bookTick = {}
        self._bookAuthor = {}
        self._filteredIds = []
        self._renderedCount = 0
        self._totalCount = 0
        self._newCount = 0
        self.refreshButton.setEnabled(False)
        self._SyncOnlineLimitVisibility()
        self._SetPageLoading(True)
        self.bookList.clear()
        self.bookList.UpdatePage(1, 1)
        self._UpdatePageControls()
        self._UpdateAuthorFilterLabel()
        self.msgLabel.setText(_Tr("正在读取收藏…"))
        self._LoadLocalFavorites(gen)

    def _LoadLocalFavorites(self, gen):
        try:
            owner = QtOwner().owner
            localView = getattr(owner, "localFavoriteView", None) if owner else None
            db = getattr(localView, "db", None) if localView else None
            if db is None:
                self._AfterLocalFavoritesLoaded(gen)
                return
            if hasattr(db, "LoadAuthorSummaryAsync"):
                db.LoadAuthorSummaryAsync(
                    lambda summary, g=gen: self._OnLocalSummaryLoaded(summary, g),
                    errorCallback=lambda es, g=gen: self._OnLocalFavoritesError(es, g),
                )
            elif hasattr(db, "QueryFavoritesAsync"):
                db.QueryFavoritesAsync(
                    FavoriteQuery(),
                    lambda books, g=gen: self._OnLocalFavoritesLoaded(books, g),
                    errorCallback=lambda es, g=gen: self._OnLocalFavoritesError(es, g),
                )
            else:
                books = db.QueryFavorites(FavoriteQuery())
                self._OnLocalFavoritesLoaded(books, gen)
        except Exception as es:
            Log.Error(es)
            self._AfterLocalFavoritesLoaded(gen)

    def _OnLocalSummaryLoaded(self, summary, gen):
        if gen != self._gen:
            return
        if isinstance(summary, dict):
            self._favoriteIds = set(summary.get("favorite_ids") or ())
            self._authors = dict(summary.get("authors") or {})
            self._authorCount = dict(summary.get("author_count") or {})
            self._authorOrder = dict(summary.get("author_order") or {})
            self._missingAuthorIds = set(summary.get("missing_author_ids") or ())
        self._AfterLocalFavoritesLoaded(gen)

    def _OnLocalFavoritesLoaded(self, books, gen):
        if gen != self._gen:
            return
        for book in books or ():
            bookId = getattr(book, "id", "")
            author = getattr(book, "author", "")
            key = self._AddFavorite(bookId, author)
            if bookId and not key:
                self._missingAuthorIds.add(str(bookId))
        self._AfterLocalFavoritesLoaded(gen)

    def _OnLocalFavoritesError(self, es, gen):
        if gen != self._gen:
            return
        Log.Error(es)
        self._AfterLocalFavoritesLoaded(gen)

    def _AfterLocalFavoritesLoaded(self, gen):
        if gen != self._gen:
            return
        if self._useLocalDb:
            useDbFavorites = bool(Setting.IsOpenLocalFavorite.value and Setting.UserId.value)
            if useDbFavorites or not User().isLogin:
                self._QueryLocalDb(
                    dbFavoriteUser=Setting.UserId.value if useDbFavorites else "",
                    page=1,
                    replace=True,
                    useCachedSnapshot=False,
                    isRefresh=True,
                )
                return
            self._StartHttpFavorites()
            return
        self._StartHttpFavorites()

    def _AddFavorite(self, bookId, author):
        if bookId:
            self._favoriteIds.add(str(bookId))
        key = _NormAuthor(author)
        if not key:
            return ""
        if key not in self._authors:
            self._authors[key] = author.strip()
            self._authorOrder[key] = len(self._authorOrder)
        self._authorCount[key] = self._authorCount.get(key, 0) + 1
        return key

    def _BuildDbFilterParams(self, isRefresh):
        days = self.RANGE_DAYS[max(0, self.rangeBox.currentIndex())]
        minIso = _TickToIso(int(time.time()) - days * 24 * 3600) if days else ""
        newSince = Setting.AuthorUpdateLastTick.value if isRefresh else self._newSince
        return {
            "min_iso": minIso,
            "new_since_iso": _TickToIso19(newSince),
            "hide_favorite": self.hideFavoriteBox.isChecked(),
            "search_keywords": [w for w in _NormSearchText(self.searchText).split() if w],
            "selected_authors": list(self._selectedAuthors),
            "facet_limit": self.MAX_AUTHOR_FACETS,
        }

    def _QueryLocalDb(self, dbFavoriteUser="", page=1, replace=True, useCachedSnapshot=False, isRefresh=False):
        self._dbPageSeq += 1
        seq = self._dbPageSeq
        targetPage = max(1, int(page))
        if isRefresh:
            self._lastDbFavoriteUser = dbFavoriteUser
            self.msgLabel.setText(_Tr("正在查询本地书库…"))
        payload = self._BuildDbFilterParams(isRefresh)
        payload["page"] = targetPage
        payload["page_size"] = self.PAGE_SIZE
        if useCachedSnapshot:
            payload["use_cached_snapshot"] = True
        else:
            payload["authors"] = dict(self._authors)
            payload["favorite_ids"] = list(self._favoriteIds)
            payload["db_favorite_user"] = dbFavoriteUser
            payload["missing_author_ids"] = list(self._missingAuthorIds)
        self.AddSqlTask(
            "book",
            payload,
            SqlServer.TaskTypeSelectAuthorUpdates,
            self._DbAuthorUpdatesBack,
            (self._gen, seq, dbFavoriteUser, targetPage, replace, isRefresh),
        )

    def _DbAuthorUpdatesBack(self, result, pending):
        gen, seq, requestedDbFavUser, requestedPage, replace, isRefresh = pending
        if gen != self._gen or seq != self._dbPageSeq:
            return
        if result is None:
            Log.Warn("author update, local db query fail")
            if isRefresh:
                self._useLocalDb = False
                self._authorTotal = 0
                self._SyncOnlineLimitVisibility()
                if User().isLogin:
                    if not self._triedHttpFavorites:
                        self._StartHttpFavorites()
                    else:
                        self._StartAuthors()
                else:
                    QtOwner().ShowError(Str.GetStr(Str.Error))
                    self._Finish(updateTick=False)
            else:
                self._SetPageLoading(False)
                QtOwner().ShowError(Str.GetStr(Str.Error))
            return

        if result.get("snapshot_expired"):
            # 后台书库更新清空了作者快照，静默重建并重查当前目标页
            self._hasDbSnapshot = False
            if self._lastDbFavoriteUser or self._authors or self._favoriteIds or self._missingAuthorIds:
                self._QueryLocalDb(
                    dbFavoriteUser=self._lastDbFavoriteUser,
                    page=requestedPage,
                    replace=replace,
                    useCachedSnapshot=False,
                    isRefresh=False,
                )
            else:
                self._SetPageLoading(False)
                self.Refresh()
            return

        if (
            isRefresh
            and requestedDbFavUser
            and result.get("db_favorite_count", 0) == 0
            and User().isLogin
            and not self._triedHttpFavorites
        ):
            # 本地收藏缓存尚未同步云端收藏时，回退拉取云端收藏，随后仍使用本地书库查询作者作品
            self._StartHttpFavorites()
            return

        self._usedLocalDb = True
        self._hasDbSnapshot = True
        self._authorTotal = int(result.get("author_total", 0))
        self._authorQueryTotal = self._authorTotal
        self._totalCount = int(result.get("total", 0))
        self._newCount = int(result.get("new_count", 0))

        if isRefresh and self._running:
            self._running = False
            self.refreshButton.setEnabled(True)
            now = int(time.time())
            self._newSince = Setting.AuthorUpdateLastTick.value
            Setting.AuthorUpdateLastTick.SetValue(now)
            self._lastRefresh = now

        books = result.get("books") or []
        bookAuthors = result.get("book_authors") or {}
        bookIsFav = set(result.get("book_is_fav") or ())
        bookIsNew = set(result.get("book_is_new") or ())
        page = max(1, int(result.get("page", 1)))
        pages = max(1, int(result.get("pages", 1)))
        self._SetAuthorFacets(
            result.get("author_facets") or [],
            result.get("author_facet_total", 0),
        )

        if not self._authorTotal:
            self.bookList.clear()
            self.bookList.UpdatePage(1, 1)
            self._SetPageLoading(False)
            self._SyncOnlineLimitVisibility()
            self._UpdatePageControls()
            self._UpdateSummaryText()
            return

        self.bookList.setUpdatesEnabled(False)
        try:
            if replace:
                self.bookList.clear()
            self._AppendBookList(books, bookAuthors, bookIsFav, bookIsNew)
        finally:
            self.bookList.setUpdatesEnabled(True)
        self.bookList.UpdatePage(page, pages)
        self._SetPageLoading(False)
        self._SyncOnlineLimitVisibility()
        self._UpdatePageControls()
        self._UpdateSummaryText()

    def _StartHttpFavorites(self):
        self._triedHttpFavorites = True
        self._SyncOnlineLimitVisibility()
        self._favTotalPages = 1
        self._favDonePages = 0
        self.msgLabel.setText(_Tr("正在读取收藏…"))
        self._queue.append(("fav", 1))
        self._Pump()

    def _Pump(self):
        while self._queue and self._inflight < self.MAX_CONCURRENT:
            kind, arg = self._queue.pop(0)
            self._inflight += 1
            if kind == "fav":
                self.AddHttpTask(req.FavoritesReq(arg, "dd"), self._FavoriteBack, (self._gen, arg))
            else:
                self.AddHttpTask(req.AdvancedSearchReq(1, [], arg, "dd"), self._AuthorBack, (self._gen, arg))
        if self._inflight == 0 and not self._queue:
            allAuthorFailed = self._authorFailCount > 0 and self._authorOkCount == 0
            self._Finish(updateTick=not allAuthorFailed)

    @staticmethod
    def _ParseComics(raw):
        data = json.loads(raw["data"])
        return data.get("data", {}).get("comics", {})

    def _FavoriteBack(self, raw, v):
        gen, page = v
        if gen != self._gen:
            return
        self._inflight -= 1
        self._favDonePages += 1
        try:
            if raw.get("st") == Str.Ok:
                info = self._ParseComics(raw)
                for doc in info.get("docs", []):
                    self._AddFavorite(doc.get("_id"), doc.get("author"))
                if page == 1:
                    totalPages = max(1, int(info.get("pages", 1)))
                    maxFavPages = self._GetMaxFavoritePages()
                    self._lastFavLimit = maxFavPages
                    if totalPages > maxFavPages:
                        self._favTruncated = True
                    pages = min(maxFavPages, totalPages)
                    self._favTotalPages = pages
                    for p in range(2, pages + 1):
                        self._queue.append(("fav", p))
            else:
                Log.Warn("author update, load favorite fail, page:{}, st:{}".format(page, raw.get("st")))
                if page == 1:
                    self._favFirstPageFailed = True
                    QtOwner().ShowError(Str.GetStr(raw.get("st")))
        except Exception as es:
            Log.Error(es)
        if self._favTotalPages > 1 and (self._inflight > 0 or any(k == "fav" for k, _ in self._queue)):
            self.msgLabel.setText(_Tr("正在读取收藏 {}/{}").format(self._favDonePages, self._favTotalPages))
        # 收藏页全部返回后进入作者查询阶段
        if self._inflight == 0 and not any(k == "fav" for k, _ in self._queue):
            self._StartAuthors()
            return
        self._Pump()

    def _SelectOnlineAuthorKeys(self):
        rankedKeys = sorted(
            self._authors.keys(),
            key=lambda k: (-self._authorCount.get(k, 1), self._authorOrder.get(k, 0)),
        )
        maxAuthors = self._GetMaxOnlineAuthors()
        if len(rankedKeys) > maxAuthors:
            self._authorTruncated = True
            return rankedKeys[:maxAuthors]
        return rankedKeys

    def _StartAuthors(self):
        if self._authorTotal:
            return
        self._authorTotal = len(self._authors)
        if not self._authorTotal:
            self._Finish(updateTick=not self._favFirstPageFailed)
            return
        if self._useLocalDb:
            self._QueryLocalDb(dbFavoriteUser="", page=1, replace=True, useCachedSnapshot=False, isRefresh=True)
            return
        selectedKeys = self._SelectOnlineAuthorKeys()
        self._authorQueryTotal = len(selectedKeys)
        # 在线模式每位作者仅发 1 次高级搜索（带 updated_at/created_at），大幅降低请求数
        for key in selectedKeys:
            self._queue.append(("adv", self._authors[key]))
        self._UpdateProgress()
        self._Pump()

    def _AuthorBack(self, raw, v):
        gen, author = v
        if gen != self._gen:
            return
        self._inflight -= 1
        self._reqDone += 1
        try:
            if raw.get("st") == Str.Ok:
                self._authorOkCount += 1
                key = _NormAuthor(author)
                for doc in self._ParseComics(raw).get("docs", []):
                    bAuthor = _NormAuthor(doc.get("author"))
                    if not bAuthor:
                        continue
                    if bAuthor != key and (min(len(key), len(bAuthor)) < 2 or (key not in bAuthor and bAuthor not in key)):
                        continue
                    bookId = str(doc.get("_id", ""))
                    if not bookId:
                        continue
                    tick = _ParseTick(doc.get("updated_at")) or _ParseTick(doc.get("created_at"))
                    book = self._books.get(bookId)
                    if book is None:
                        book = Book()
                        self._books[bookId] = book
                        self._bookAuthor[bookId] = author
                    ToolUtil.ParseFromData(book, {k: val for k, val in doc.items() if val})
                    if not book.pagesCount:
                        book.pagesCount = ""
                    if tick:
                        self._bookTick[bookId] = max(tick, self._bookTick.get(bookId, 0))
            else:
                self._authorFailCount += 1
                Log.Warn("author update, search fail, author:{}, st:{}".format(author, raw.get("st")))
        except Exception as es:
            self._authorFailCount += 1
            Log.Error(es)
        self._UpdateProgress()
        self._Pump()

    def _UpdateProgress(self):
        self.msgLabel.setText(_Tr("正在检查作者 {}/{}").format(self._reqDone, self._authorQueryTotal))

    def _Finish(self, updateTick=True):
        if not self._running:
            return
        self._running = False
        self.refreshButton.setEnabled(True)
        self._SetPageLoading(False)
        now = int(time.time())
        if updateTick:
            # "新"标记：比上一次刷新完成时间更新的作品
            self._newSince = Setting.AuthorUpdateLastTick.value
            Setting.AuthorUpdateLastTick.SetValue(now)
            self._lastRefresh = now
        self.Render()

    # ---------------- 显示与分页 ----------------

    def _UpdatePageControls(self):
        page = max(1, self.bookList.page)
        pages = max(1, self.bookList.pages)
        self.pages.setText("{}/{}".format(page, pages) + Str.GetStr(Str.Page))
        self.spinBox.setMaximum(pages)
        self.spinBox.setValue(min(page, pages))

    def _UpdateSummaryText(self):
        if not self._authorTotal:
            self.msgLabel.setText(_Tr("收藏里没有找到作者信息"))
            return
        if self._authorTruncated:
            msg = _Tr("已检查 {}/{} 位作者，{} 部作品").format(
                self._authorQueryTotal, self._authorTotal, self._totalCount
            )
        else:
            msg = _Tr("{} 位作者，{} 部作品").format(self._authorTotal, self._totalCount)
        if self._newCount:
            msg += _Tr("，{} 部新更新").format(self._newCount)
        hints = []
        if self._usedLocalDb:
            hints.append(_Tr("本地书库"))
        if self._favTruncated:
            hints.append(_Tr("云端收藏仅读取前{}页").format(self._lastFavLimit))
        if hints:
            msg += "（{}）".format("，".join(hints))
        self.msgLabel.setText(msg)

    def _AppendBookList(self, books, bookAuthors, bookIsFav, bookIsNew):
        accentColor = QtOwner().GetSemanticColor("accent")
        for book in books:
            bookId = str(getattr(book, "id", "") or "")
            if isinstance(book, DbBook):
                self.bookList.AddBookItemByDbBook(book)
            else:
                self.bookList.AddBookItemByBook(book)
            item = self.bookList.item(self.bookList.count() - 1)
            widget = self.bookList.itemWidget(item) if item else None
            if not widget:
                continue
            authorText = bookAuthors.get(bookId) or str(getattr(book, "author", "") or "").strip()
            parts = [authorText]
            if bookId in bookIsFav:
                parts.append(_Tr("已收藏"))
            labelText = " · ".join(p for p in parts if p)
            widget.categoryLabel.setText(labelText)
            widget.categoryLabel.setToolTip(labelText)
            if bookId in bookIsNew:
                # 走 SetTitle，保留原有的页数标记和标题省略逻辑
                fontColor = ""
                pagesCount = getattr(book, "pagesCount", "")
                if pagesCount:
                    fontColor += "<font color={}>({}P)</font>".format(accentColor, pagesCount)
                fontColor += "<font color={}> ({})</font>".format(accentColor, _Tr("新"))
                widget.SetTitle(widget.GetTitle(), fontColor)

    def _AppendBookItems(self, bookIds):
        books = [self._books[bookId] for bookId in bookIds]
        bookIsNew = {
            bookId for bookId in bookIds
            if self._newSince and self._bookTick.get(bookId, 0) > self._newSince
        }
        self._AppendBookList(books, self._bookAuthor, self._favoriteIds, bookIsNew)
        self._renderedCount += len(bookIds)

    def LoadNextPage(self):
        if self._running:
            self.bookList.UpdateState()
            return
        if self._usedLocalDb and self._hasDbSnapshot:
            if self.bookList.page >= self.bookList.pages:
                self.bookList.UpdateState()
                return
            self._SetPageLoading(True)
            self._QueryLocalDb(
                page=self.bookList.page + 1,
                replace=False,
                useCachedSnapshot=True,
                isRefresh=False,
            )
            return
        if self._renderedCount >= len(self._filteredIds):
            self.bookList.UpdateState()
            return
        nextBatch = self._filteredIds[self._renderedCount:self._renderedCount + self.PAGE_SIZE]
        self.bookList.setUpdatesEnabled(False)
        try:
            self._AppendBookItems(nextBatch)
        finally:
            self.bookList.setUpdatesEnabled(True)
        nextPage = min(self.bookList.pages, (self._renderedCount + self.PAGE_SIZE - 1) // self.PAGE_SIZE)
        self.bookList.UpdatePage(nextPage, self.bookList.pages)
        self._UpdatePageControls()

    def JumpPage(self):
        if self._running or self.bookList.isLoadingPage:
            return
        self.spinBox.interpretText()
        page = self.spinBox.value()
        if not 1 <= page <= self.bookList.pages:
            return
        if self._usedLocalDb and self._hasDbSnapshot:
            self._SetPageLoading(True)
            self._QueryLocalDb(
                page=page,
                replace=True,
                useCachedSnapshot=True,
                isRefresh=False,
            )
            return
        start = (page - 1) * self.PAGE_SIZE
        end = start + self.PAGE_SIZE
        batch = self._filteredIds[start:end]
        self.bookList.setUpdatesEnabled(False)
        try:
            self.bookList.clear()
            self._renderedCount = start
            self._AppendBookItems(batch)
        finally:
            self.bookList.setUpdatesEnabled(True)
        self.bookList.UpdatePage(page, self.bookList.pages)
        self._UpdatePageControls()

    def Render(self):
        if self._running:
            return
        if self._usedLocalDb and self._hasDbSnapshot:
            self._SetPageLoading(True)
            self._QueryLocalDb(
                page=1,
                replace=True,
                useCachedSnapshot=True,
                isRefresh=False,
            )
            return
        if not self._authorTotal:
            self.bookList.clear()
            self._filteredIds = []
            self._renderedCount = 0
            self._totalCount = 0
            self._newCount = 0
            self._SetAuthorFacets([], 0)
            self.bookList.UpdatePage(1, 1)
            self._UpdatePageControls()
            self._UpdateSummaryText()
            return
        days = self.RANGE_DAYS[max(0, self.rangeBox.currentIndex())]
        minTick = int(time.time()) - days * 24 * 3600 if days else 0
        hideFavorite = self.hideFavoriteBox.isChecked()
        keywords = [w for w in _NormSearchText(self.searchText).split() if w]
        ids = []
        newCount = 0
        facetStats = {}  # key -> [displayName, count, latestTick]
        for bookId, book in self._books.items():
            tick = self._bookTick.get(bookId, 0)
            if minTick and tick < minTick:
                continue
            if hideFavorite and bookId in self._favoriteIds:
                continue
            if keywords and not self._MatchesSearch(bookId, book, keywords):
                continue
            authorDisplay = self._bookAuthor.get(bookId) or str(getattr(book, "author", "") or "").strip()
            authorKey = _NormAuthor(authorDisplay)
            if authorKey:
                stat = facetStats.get(authorKey)
                if stat is None:
                    facetStats[authorKey] = [authorDisplay, 1, tick]
                else:
                    stat[1] += 1
                    if tick > stat[2]:
                        stat[2] = tick
            if self._selectedAuthors and authorKey not in self._selectedAuthors:
                continue
            ids.append(bookId)
            if self._newSince and tick > self._newSince:
                newCount += 1
        ids.sort(key=lambda i: self._bookTick.get(i, 0), reverse=True)

        sortedFacets = sorted(
            facetStats.items(),
            key=lambda kv: (kv[1][2], kv[1][1], kv[1][0]),
            reverse=True,
        )
        topFacets = sortedFacets[:self.MAX_AUTHOR_FACETS]
        if self._selectedAuthors:
            shownKeys = {k for k, _ in topFacets}
            for k, info in sortedFacets[self.MAX_AUTHOR_FACETS:]:
                if k in self._selectedAuthors and k not in shownKeys:
                    topFacets.append((k, info))
                    shownKeys.add(k)
        self._SetAuthorFacets(
            [(k, info[0], info[1]) for k, info in topFacets],
            len(sortedFacets),
        )

        self._filteredIds = ids
        self._totalCount = len(ids)
        self._newCount = newCount
        self._renderedCount = 0
        totalPages = max(1, (len(ids) + self.PAGE_SIZE - 1) // self.PAGE_SIZE)
        self.bookList.setUpdatesEnabled(False)
        try:
            self.bookList.clear()
            self._AppendBookItems(ids[:self.PAGE_SIZE])
        finally:
            self.bookList.setUpdatesEnabled(True)
        self.bookList.UpdatePage(1, totalPages)
        self._UpdatePageControls()
        self._UpdateSummaryText()
