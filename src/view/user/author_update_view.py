import json
import time
from datetime import datetime

from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QComboBox, QCheckBox, QPushButton, QLabel

from component.list.comic_list_widget import ComicListWidget
from config.setting import Setting
from qt_owner import QtOwner
from server import req, Log
from server.book_query import FavoriteQuery
from task.qt_task import QtTaskBase
from tools.book import Book
from tools.langconv import Converter
from tools.str import Str
from tools.tool import ToolUtil
from tools.user import User


def _Tr(text):
    return QCoreApplication.translate("AuthorUpdate", text, None)


def _NormAuthor(name):
    """作者名归一化：去空白、转简体、小写，用于去重和匹配搜索结果。"""
    if not isinstance(name, str):
        return ""
    name = name.strip()
    if not name:
        return ""
    try:
        name = Converter('zh-hans').convert(name)
    except Exception:
        pass
    return name.lower()


def _ParseTick(v):
    """哔咔时间格式 2024-01-02T03:04:05.678Z -> unix 时间戳；解析失败返回 0。"""
    if not v or not isinstance(v, str):
        return 0
    try:
        return int(datetime.fromisoformat(v.replace("Z", "+00:00")).timestamp())
    except Exception:
        return 0


class AuthorUpdateView(QWidget, QtTaskBase):
    """关注作者更新：收集收藏（云端 + 本地收藏）里的作者，按作者搜索最新作品，合并后按更新时间排序。"""

    MAX_CONCURRENT = 4          # 同时在飞的请求数
    MAX_FAVORITE_PAGES = 200    # 云端收藏最多读多少页
    AUTO_REFRESH_SECOND = 30 * 60   # 切回本页时，距上次刷新超过这个时间才自动重新检查
    RANGE_DAYS = [7, 30, 90, 0]     # 0 = 全部

    def __init__(self):
        QWidget.__init__(self)
        QtTaskBase.__init__(self)
        self.setObjectName("authorUpdateView")

        layout = QVBoxLayout(self)
        bar = QHBoxLayout()
        self.rangeBox = QComboBox(self)
        for _ in self.RANGE_DAYS:
            self.rangeBox.addItem("")
        self.rangeBox.setCurrentIndex(1)
        self.hideFavoriteBox = QCheckBox(self)
        self.refreshButton = QPushButton(self)
        self.msgLabel = QLabel(self)
        bar.addWidget(self.rangeBox)
        bar.addWidget(self.hideFavoriteBox)
        bar.addWidget(self.refreshButton)
        bar.addStretch(1)
        bar.addWidget(self.msgLabel)
        layout.addLayout(bar)
        self.bookList = ComicListWidget(self)
        layout.addWidget(self.bookList)

        self.rangeBox.currentIndexChanged.connect(self.Render)
        self.hideFavoriteBox.stateChanged.connect(self.Render)
        self.refreshButton.clicked.connect(self.Refresh)

        self._gen = 0               # 每次刷新 +1，丢弃旧一轮的回调
        self._running = False
        self._lastRefresh = 0
        self._queue = []            # 待发请求 [(kind, arg)]
        self._inflight = 0
        self._authors = {}          # 归一化作者名 -> 原始作者名
        self._authorTotal = 0
        self._reqDone = 0           # 已完成的作者请求数（每位作者 2 个）
        self._favoriteIds = set()
        self._books = {}            # bookId -> Book
        self._bookTick = {}         # bookId -> 更新时间戳
        self._bookAuthor = {}       # bookId -> 命中的作者原名
        self._newSince = 0
        self.retranslateUi(self)

    def retranslateUi(self, w):
        self.setWindowTitle(_Tr("作者更新"))
        names = [_Tr("最近7天"), _Tr("最近30天"), _Tr("最近90天"), _Tr("全部")]
        for i, name in enumerate(names):
            self.rangeBox.setItemText(i, name)
        self.hideFavoriteBox.setText(_Tr("隐藏已收藏"))
        self.refreshButton.setText(_Tr("刷新"))

    def SwitchCurrent(self, **kwargs):
        if not User().isLogin:
            QtOwner().ShowError(Str.GetStr(Str.NotLogin))
            return
        if self._running:
            return
        if not self._lastRefresh or time.time() - self._lastRefresh > self.AUTO_REFRESH_SECOND:
            self.Refresh()

    # ---------------- 刷新流程 ----------------

    def Refresh(self):
        if not User().isLogin:
            QtOwner().ShowError(Str.GetStr(Str.NotLogin))
            return
        self._gen += 1
        self._running = True
        self._queue = []
        self._inflight = 0
        self._authors = {}
        self._authorTotal = 0
        self._reqDone = 0
        self._favoriteIds = set()
        self._books = {}
        self._bookTick = {}
        self._bookAuthor = {}
        self.refreshButton.setEnabled(False)
        self.bookList.clear()
        self._LoadLocalFavorites()
        self.msgLabel.setText(_Tr("正在读取收藏…"))
        self._queue.append(("fav", 1))
        self._Pump()

    def _LoadLocalFavorites(self):
        try:
            books = QtOwner().owner.localFavoriteView.db.QueryFavorites(FavoriteQuery())
        except Exception as es:
            Log.Error(es)
            return
        for book in books:
            self._AddFavorite(book.id, book.author)

    def _AddFavorite(self, bookId, author):
        if bookId:
            self._favoriteIds.add(str(bookId))
        key = _NormAuthor(author)
        if key and key not in self._authors:
            self._authors[key] = author.strip()

    def _Pump(self):
        while self._queue and self._inflight < self.MAX_CONCURRENT:
            kind, arg = self._queue.pop(0)
            self._inflight += 1
            if kind == "fav":
                self.AddHttpTask(req.FavoritesReq(arg, "dd"), self._FavoriteBack, (self._gen, arg))
            elif kind == "author":
                self.AddHttpTask(req.AuthorSearchReq(arg, 1, "dd"), self._AuthorBack, (self._gen, arg, False))
            else:
                self.AddHttpTask(req.AdvancedSearchReq(1, [], arg, "dd"), self._AuthorBack, (self._gen, arg, True))
        if self._inflight == 0 and not self._queue:
            self._Finish()

    @staticmethod
    def _ParseComics(raw):
        data = json.loads(raw["data"])
        return data.get("data", {}).get("comics", {})

    def _FavoriteBack(self, raw, v):
        gen, page = v
        if gen != self._gen:
            return
        self._inflight -= 1
        try:
            if raw.get("st") == Str.Ok:
                info = self._ParseComics(raw)
                for doc in info.get("docs", []):
                    self._AddFavorite(doc.get("_id"), doc.get("author"))
                if page == 1:
                    pages = min(self.MAX_FAVORITE_PAGES, max(1, int(info.get("pages", 1))))
                    for p in range(2, pages + 1):
                        self._queue.append(("fav", p))
            else:
                Log.Warn("author update, load favorite fail, page:{}, st:{}".format(page, raw.get("st")))
                if page == 1:
                    QtOwner().ShowError(Str.GetStr(raw.get("st")))
        except Exception as es:
            Log.Error(es)
        # 收藏页全部返回后（队列里没有收藏页、也没有在飞的请求）进入作者阶段
        if self._inflight == 0 and not any(k == "fav" for k, _ in self._queue):
            self._StartAuthors()
        self._Pump()

    def _StartAuthors(self):
        if self._authorTotal:
            return
        self._authorTotal = len(self._authors)
        # 每位作者两个请求：comics?a= 拿到准确的作品列表（但不带时间），
        # 高级搜索（关键字=作者名，新到旧）带 updated_at，用来补时间
        for name in self._authors.values():
            self._queue.append(("author", name))
            self._queue.append(("adv", name))
        if self._authorTotal:
            self._UpdateProgress()

    def _AuthorBack(self, raw, v):
        gen, author, isAdvanced = v
        if gen != self._gen:
            return
        self._inflight -= 1
        self._reqDone += 1
        try:
            if raw.get("st") == Str.Ok:
                key = _NormAuthor(author)
                for doc in self._ParseComics(raw).get("docs", []):
                    bAuthor = _NormAuthor(doc.get("author"))
                    # 只保留作者名对得上的：高级搜索按关键字会匹配到标题、标签，必须有作者名；
                    # 按作者接口偶尔也会返回作者名包含关键字的其他作者
                    if isAdvanced and not bAuthor:
                        continue
                    if bAuthor and key not in bAuthor and bAuthor not in key:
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
                    # 两个接口字段互补：按作者接口有页数等完整字段但没有时间，高级搜索有时间
                    # 只用非空值覆盖，避免一边的空字段把另一边的有效值冲掉
                    ToolUtil.ParseFromData(book, {k: val for k, val in doc.items() if val})
                    if not book.pagesCount:
                        book.pagesCount = ""
                    if tick:
                        self._bookTick[bookId] = max(tick, self._bookTick.get(bookId, 0))
            else:
                Log.Warn("author update, search fail, author:{}, st:{}".format(author, raw.get("st")))
        except Exception as es:
            Log.Error(es)
        self._UpdateProgress()
        self._Pump()

    def _UpdateProgress(self):
        self.msgLabel.setText(_Tr("正在检查作者 {}/{}").format(self._reqDone // 2, self._authorTotal))

    def _Finish(self):
        if not self._running:
            return
        self._running = False
        self.refreshButton.setEnabled(True)
        now = int(time.time())
        # "新"标记：比上一次刷新完成时间更新的作品
        self._newSince = Setting.AuthorUpdateLastTick.value
        Setting.AuthorUpdateLastTick.SetValue(now)
        self._lastRefresh = now
        self.Render()

    # ---------------- 显示 ----------------

    def Render(self):
        if self._running:
            return
        if not self._authorTotal:
            self.bookList.clear()
            self.msgLabel.setText(_Tr("收藏里没有找到作者信息"))
            return
        days = self.RANGE_DAYS[max(0, self.rangeBox.currentIndex())]
        minTick = int(time.time()) - days * 24 * 3600 if days else 0
        hideFavorite = self.hideFavoriteBox.isChecked()
        ids = []
        for bookId in self._books:
            tick = self._bookTick.get(bookId, 0)
            if minTick and tick < minTick:
                continue
            if hideFavorite and bookId in self._favoriteIds:
                continue
            ids.append(bookId)
        ids.sort(key=lambda i: self._bookTick.get(i, 0), reverse=True)

        self.bookList.clear()
        newCount = 0
        for bookId in ids:
            book = self._books[bookId]
            self.bookList.AddBookItemByBook(book)
            item = self.bookList.item(self.bookList.count() - 1)
            widget = self.bookList.itemWidget(item) if item else None
            if not widget:
                continue
            parts = [self._bookAuthor.get(bookId, "")]
            if bookId in self._favoriteIds:
                parts.append(_Tr("已收藏"))
            if isinstance(book.categories, list) and book.categories:
                parts.append("，".join(book.categories))
            widget.categoryLabel.setText(" · ".join(p for p in parts if p))
            if self._newSince and self._bookTick.get(bookId, 0) > self._newSince:
                newCount += 1
                # 走 SetTitle，保留原有的页数标记和标题省略逻辑
                fontColor = ""
                if book.pagesCount:
                    fontColor += "<font color=#d5577c>({}P)</font>".format(book.pagesCount)
                fontColor += "<font color=#d5577c> ({})</font>".format(_Tr("新"))
                widget.SetTitle(widget.GetTitle(), fontColor)
        self.bookList.UpdatePage(1, 1)
        self.bookList.UpdateState()
        msg = _Tr("{} 位作者，{} 部作品").format(self._authorTotal, len(ids))
        if newCount:
            msg += _Tr("，{} 部新更新").format(newCount)
        self.msgLabel.setText(msg)
