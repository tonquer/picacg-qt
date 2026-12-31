from functools import partial

from PySide6 import QtWidgets
from PySide6.QtCore import QEvent, Qt, QPersistentModelIndex, QRect, QTimer
from PySide6.QtGui import QCursor, QPainter, QPalette, QPixmap
from PySide6.QtWidgets import QAbstractItemView, QListWidgetItem, QMenu, QApplication, QListView
from unicodedata import category

from component.dialog.bika_message_dialog import BikaMessageDialog

from component.list.base_list_widget import BaseListWidget
from component.list.comic_item_delegate import (
    COMIC_CARD_ROLE,
    ComicCardData,
    ComicItemDelegate,
)
from config import config
from config.setting import Setting
from qt_owner import QtOwner
from server.sql_server import DbBook
from tools.book import Book
from tools.status import Status
from tools.str import Str
from tools.tool import ToolUtil


class ComicListWidget(BaseListWidget):
    _emptyPixmap = None

    def __init__(self, parent):
        BaseListWidget.__init__(self, parent)
        self.resize(800, 600)
        # self.setMinimumHeight(400)
        self.setFrameShape(QListView.NoFrame)  # 无边框
        self.setFlow(QListView.LeftToRight)  # 从左到右
        self.setWrapping(True)
        self.setResizeMode(QListView.Adjust)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self.SelectMenuBook)
        # self.doubleClicked.connect(self.OpenBookInfo)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.itemClicked.connect(self.SelectItem)
        self.setItemDelegate(ComicItemDelegate(self))
        self._hiddenCacheTimer = QTimer(self)
        self._hiddenCacheTimer.setSingleShot(True)
        self._hiddenCacheTimer.timeout.connect(self._ReleaseHiddenCache)
        self.model().rowsRemoved.connect(self._InvalidateRowLayout)
        self.model().rowsMoved.connect(self._InvalidateRowLayout)
        self.model().layoutChanged.connect(self._InvalidateRowLayout)
        if self.vScrollBar is not None and hasattr(self.vScrollBar, "SetSubPixelViewport"):
            self.vScrollBar.SetSubPixelViewport(self.viewport())
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)
        self.viewport().setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self._hoveredRow = -1
        self._pointerInViewport = False
        self._lastScrollSubOffset = 0.0
        self._paintPassId = 0
        self._pendingLazyLoads = []
        self._lazyLoadScheduled = False
        self._coverRefresh = {}
        self._coverTimer = QTimer(self)
        self._coverTimer.setSingleShot(True)
        self._coverTimer.timeout.connect(self._RefreshVisibleCovers)
        self._ApplyViewportBackground()
        self.isDelMenu = False
        self.isGame = False
        self.isLocal = False
        self.isLocalEps = False
        self.isMoveMenu = False
        self.openMenu = False
        self.isLocalFavorite = False
        self.isFavorite = False
        self.isHistory = False

        self.isOpen2 = False
        self.isCanBatch = True
        self.isOpenBatch = False

    @classmethod
    def _GetEmptyPixmap(cls):
        if cls._emptyPixmap is None:
            pm = QPixmap(":/png/icon/bika_empty_state.png")
            if not pm.isNull():
                pm.setDevicePixelRatio(2.0)
            cls._emptyPixmap = pm
        return cls._emptyPixmap

    def _HasVisibleItems(self) -> bool:
        for row in range(self.count()):
            item = self.item(row)
            if item is not None and not item.isHidden():
                return True
        return False

    def _ShouldShowEmptyState(self) -> bool:
        return not self.isLoadingPage and not self._HasVisibleItems()

    def _ApplyViewportBackground(self):
        vp = self.viewport()
        if vp is None:
            return
        bg = ComicItemDelegate._GetPalette()["bg_base"]
        pal = vp.palette()
        pal.setColor(QPalette.ColorRole.Base, bg)
        pal.setColor(QPalette.ColorRole.Window, bg)
        vp.setPalette(pal)
        vp.setAutoFillBackground(False)
        vp.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)

    def _UpdateCardItem(self, item):
        if item is None:
            return
        idx = self.indexFromItem(item)
        if idx.isValid():
            self.viewport().update(self.visualRect(idx))

    def _ScheduleLazyLoad(self, index):
        if index is None or not index.isValid():
            return
        self._pendingLazyLoads.append(QPersistentModelIndex(index))
        if not self._lazyLoadScheduled:
            self._lazyLoadScheduled = True
            QTimer.singleShot(0, self._FlushLazyLoads)

    def _FlushLazyLoads(self):
        self._lazyLoadScheduled = False
        pending = self._pendingLazyLoads
        self._pendingLazyLoads = []
        for pIdx in pending:
            if pIdx.isValid():
                self.LoadingPicture(pIdx.row())

    def GetCardData(self, itemOrIndex):
        if itemOrIndex is None:
            return None
        if isinstance(itemOrIndex, QListWidgetItem):
            card = itemOrIndex.data(COMIC_CARD_ROLE)
            return card if isinstance(card, ComicCardData) else None
        if hasattr(itemOrIndex, "isValid") and itemOrIndex.isValid():
            card = itemOrIndex.data(COMIC_CARD_ROLE)
            return card if isinstance(card, ComicCardData) else None
        return None

    def itemWidget(self, item):
        card = self.GetCardData(item)
        if card is not None:
            return card
        return BaseListWidget.itemWidget(self, item)

    def indexWidget(self, index):
        card = self.GetCardData(index)
        if card is not None:
            return card
        return BaseListWidget.indexWidget(self, index)

    def changeEvent(self, event):
        BaseListWidget.changeEvent(self, event)
        if event.type() in (QEvent.Type.StyleChange, QEvent.Type.PaletteChange):
            ComicItemDelegate.ResetThemeCache()
            self._ApplyViewportBackground()
            self.viewport().update()

    def _UpdateHoverRow(self, newRow: int) -> None:
        if newRow == self._hoveredRow:
            return
        oldRow = self._hoveredRow
        self._hoveredRow = newRow
        vp = self.viewport()
        if vp is None:
            return
        model = self.model()
        if model is not None:
            vpRect = vp.rect()
            if 0 <= oldRow < self.count():
                oldIdx = model.index(oldRow, 0)
                if oldIdx.isValid():
                    r = self.visualRect(oldIdx)
                    if r.isValid() and vpRect.intersects(r):
                        vp.update(r)
            if 0 <= newRow < self.count():
                newIdx = model.index(newRow, 0)
                if newIdx.isValid():
                    r = self.visualRect(newIdx)
                    if r.isValid() and vpRect.intersects(r):
                        vp.update(r)
        if newRow >= 0:
            vp.setCursor(Qt.CursorShape.PointingHandCursor)
        else:
            vp.unsetCursor()

    def event(self, event):
        dprEvt = getattr(QEvent.Type, "DevicePixelRatioChange", None)
        res = BaseListWidget.event(self, event)
        if dprEvt is not None and event is not None and event.type() == dprEvt:
            vp = self.viewport()
            delegate = self.itemDelegate()
            if vp is not None:
                if hasattr(delegate, "PurgeStaleDprCache"):
                    delegate.PurgeStaleDprCache(vp.devicePixelRatioF() or 1.0)
                vp.update()
        return res

    def mouseMoveEvent(self, event):
        self._pointerInViewport = True
        idx = self.indexAt(event.position().toPoint())
        row = idx.row() if idx.isValid() else -1
        self._UpdateHoverRow(row)
        BaseListWidget.mouseMoveEvent(self, event)

    def scrollContentsBy(self, dx: int, dy: int) -> None:
        vp = self.viewport()
        delegate = self.itemDelegate()
        if dy and isinstance(delegate, ComicItemDelegate):
            delegate.rowCache.scroll(dy)
        needFull = False
        if (dx != 0 or dy != 0) and vp is not None:
            dpr = vp.devicePixelRatioF() or 1.0
            subOffset = float(getattr(self.vScrollBar, "subOffset", 0.0) or 0.0) if self.vScrollBar is not None else 0.0
            subChanged = abs(subOffset - self._lastScrollSubOffset) > 1e-9
            self._lastScrollSubOffset = subOffset
            if (
                subChanged
                or abs(dy * dpr - round(dy * dpr)) > 1e-3
                or abs(dx * dpr - round(dx * dpr)) > 1e-3
            ):
                needFull = True

        # 确定本帧需要整视口重绘且处于普通按像素滚动态时，跳过 QListView::scrollContentsBy 内的
        # viewport().scroll(dx, dy) 软件后备缓冲整屏搬运，仅更新编辑器几何与悬停状态并请求整视口重绘；
        # 其余局部滚动帧与拖拽/编辑态仍走基类局部搬运路径。
        skipBackingScroll = (
            needFull
            and vp is not None
            and (dy == 0 or self.verticalScrollMode() == QAbstractItemView.ScrollPerPixel)
            and (dx == 0 or self.horizontalScrollMode() == QAbstractItemView.ScrollPerPixel)
            and self.state() == QAbstractItemView.NoState
        )
        if skipBackingScroll:
            self.updateEditorGeometries()
        else:
            BaseListWidget.scrollContentsBy(self, dx, dy)

        if dx != 0 or dy != 0:
            if vp is not None:
                if self._hoveredRow >= 0 or self._pointerInViewport:
                    pos = vp.mapFromGlobal(QCursor.pos())
                    if vp.rect().contains(pos):
                        idx = self.indexAt(pos)
                        newRow = idx.row() if idx.isValid() else -1
                    else:
                        newRow = -1
                    self._UpdateHoverRow(newRow)
                if needFull:
                    vp.update()

    def leaveEvent(self, event):
        self._pointerInViewport = False
        self._UpdateHoverRow(-1)
        BaseListWidget.leaveEvent(self, event)

    def _InvalidateRowLayout(self):
        delegate = self.itemDelegate()
        if isinstance(delegate, ComicItemDelegate):
            delegate.rowCache.invalidateLayout()

    def _ReleaseHiddenCache(self):
        delegate = self.itemDelegate()
        if not self.isVisible() and isinstance(delegate, ComicItemDelegate):
            delegate.ClearCardCache()

    def showEvent(self, event):
        self._hiddenCacheTimer.stop()
        BaseListWidget.showEvent(self, event)

    def hideEvent(self, event):
        self._pointerInViewport = False
        self._hoveredRow = -1
        self._InvalidateRowLayout()
        # 短暂切页可复用现有像素；其他列表有内存压力时仍可立即回收。
        self._hiddenCacheTimer.start(750)
        BaseListWidget.hideEvent(self, event)
        delegate = self.itemDelegate()
        if isinstance(delegate, ComicItemDelegate):
            delegate.RetryVisibleRows()

    def UpdateState(self, isLoading=False):
        BaseListWidget.UpdateState(self, isLoading)
        self.viewport().update()

    def clear(self) -> None:
        self._coverTimer.stop()
        self._coverRefresh.clear()
        self._pendingLazyLoads.clear()
        self._pointerInViewport = False
        self._hoveredRow = -1
        delegate = self.itemDelegate()
        if hasattr(delegate, "ClearCardCache"):
            delegate.ClearCardCache()
        if self.viewport() is not None:
            self.viewport().unsetCursor()
        BaseListWidget.clear(self)
        self.viewport().update()

    def closeEvent(self, event):
        delegate = self.itemDelegate()
        if hasattr(delegate, "ClearCardCache"):
            delegate.ClearCardCache()
        BaseListWidget.closeEvent(self, event)

    def resizeEvent(self, event):
        self._InvalidateRowLayout()
        BaseListWidget.resizeEvent(self, event)
        delegate = self.itemDelegate()
        if isinstance(delegate, ComicItemDelegate) and not delegate.rowCache.eligible(self, self.viewport()):
            delegate.rowCache.clear()
        if self._ShouldShowEmptyState():
            self.viewport().update()

    def paintEvent(self, event):
        if self.vScrollBar is not None:
            self._lastScrollSubOffset = float(getattr(self.vScrollBar, "subOffset", 0.0) or 0.0)
        vp = self.viewport()
        delegate = self.itemDelegate()
        passActive = False
        try:
            if vp is not None:
                self._paintPassId += 1
                region = event.region()
                bgRegion = region
                if isinstance(delegate, ComicItemDelegate):
                    passActive = True
                    bgRegion = delegate.BeginPaintPass(self, vp, region, self._paintPassId)
                if not bgRegion.isEmpty() or passActive:
                    bgColor = ComicItemDelegate._GetPalette()["bg_base"]
                    bgPainter = QPainter(vp)
                    try:
                        for rc in bgRegion:
                            bgPainter.fillRect(rc, bgColor)
                        if passActive:
                            delegate.PaintCachedRows(self, vp, bgPainter, region)
                    finally:
                        bgPainter.end()
            BaseListWidget.paintEvent(self, event)
        finally:
            if passActive:
                delegate.EndPaintPass()
        if not self._ShouldShowEmptyState():
            return
        pm = self._GetEmptyPixmap()
        if pm is None or pm.isNull():
            return
        vpRect = self.viewport().rect()
        if vpRect.width() < 40 or vpRect.height() < 40:
            return
        dpr = pm.devicePixelRatio() or 1.0
        targetW = int(round(pm.width() / dpr))
        targetH = int(round(pm.height() / dpr))
        maxW = max(1, vpRect.width() - 24)
        maxH = max(1, vpRect.height() - 24)
        if targetW > maxW or targetH > maxH:
            scale = min(maxW / targetW, maxH / targetH)
            targetW = max(1, int(round(targetW * scale)))
            targetH = max(1, int(round(targetH * scale)))
        x = vpRect.x() + (vpRect.width() - targetW) // 2
        y = vpRect.y() + max(12, int(round((vpRect.height() - targetH) * 0.46)))
        painter = QPainter(self.viewport())
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.drawPixmap(QRect(x, y, targetW, targetH), pm)
        painter.end()

    def OpenBatch(self):
        self.isOpenBatch = True
        for row in range(0, self.count()):
            item = self.item(row)
            w = self.itemWidget(item)
            if w:
                w.SetSelect(False)
        return

    def CloseBatch(self):
        self.isOpenBatch = False
        for row in range(0, self.count()):
            item = self.item(row)
            w = self.itemWidget(item)
            if w:
                w.SetSelect(None)
        return

    def BatchAll(self):
        for row in range(0, self.count()):
            item = self.item(row)
            w = self.itemWidget(item)
            if not w:
                continue
            if w.rawBook:
                if isinstance(w.rawBook.tags, list):
                    tags = ",".join(w.rawBook.tags)
                else:
                    tags = w.rawBook.tags

                if isinstance(w.rawBook.categories, list):
                    category = ",".join(w.rawBook.categories)
                else:
                    category = w.rawBook.categories
                if QtOwner().IsInFilter(category, tags, w.rawBook.title):
                    isFilter = True
                else:
                    isFilter = False
            else:
                isFilter = False
            if not isFilter:
                w.SetSelect(True)
        return

    def GetAllSelectNum(self):
        num = 0
        for row in range(0, self.count()):
            item = self.item(row)
            w = self.itemWidget(item)
            if w and w.isSelect:
                num += 1
        return num

    def SelectMenuBook(self, pos):
        index = self.indexAt(pos)
        widget = self.indexWidget(index)
        if index.isValid() and widget:
            popMenu = QMenu(self)
            if not self.isOpenBatch:
                if not self.isLocal:
                    action = popMenu.addAction(Str.GetStr(Str.Open))
                    action.triggered.connect(partial(self.OpenBookInfoHandler, index))
                    nas = QMenu(Str.GetStr(Str.NetNas))
                    nasDict = QtOwner().owner.nasView.nasDict
                    if not nasDict:
                        action = nas.addAction(Str.GetStr(Str.CvSpace))
                        action.setEnabled(False)
                    else:
                        for k, v in nasDict.items():
                            action = nas.addAction(v.showTitle)
                            if QtOwner().nasView.IsInUpload(k, widget.id):
                                action.setEnabled(False)
                            action.triggered.connect(partial(self.NasUploadHandler, k, index))
                    popMenu.addMenu(nas)

                cover = QMenu(Str.GetStr(Str.Cover))
                action = cover.addAction(Str.GetStr(Str.LookCover))
                action.triggered.connect(partial(self.OpenPicture, index))
                action = cover.addAction(Str.GetStr(Str.ReDownloadCover))
                action.triggered.connect(partial(self.ReDownloadPicture, index))
                if config.CanWaifu2x and widget.picData:
                    if not widget.isWaifu2x:
                        action = cover.addAction(Str.GetStr(Str.Waifu2xConvert))
                        action.triggered.connect(partial(self.Waifu2xPicture, index))
                        if widget.isWaifu2xLoading or not config.CanWaifu2x:
                            action.setEnabled(False)
                    else:
                        action = cover.addAction(Str.GetStr(Str.DelWaifu2xConvert))
                        action.triggered.connect(partial(self.CancleWaifu2xPicture, index))
                popMenu.addMenu(cover)

                action = popMenu.addAction(Str.GetStr(Str.CopyTitle))
                action.triggered.connect(partial(self.CopyHandler, index))

                if not self.isLocal and not self.isGame:
                    action = popMenu.addAction(Str.GetStr(Str.Download))
                    action.triggered.connect(partial(self.DownloadHandler, index))

                if self.isDelMenu and not self.isLocalFavorite and not self.isLocal:
                    action = popMenu.addAction(Str.GetStr(Str.Delete))
                    action.triggered.connect(partial(self.DelHandler, index))
                if self.isMoveMenu and not self.isLocalFavorite and not self.isLocal:
                    action = popMenu.addAction(Str.GetStr(Str.Move))
                    action.triggered.connect(partial(self.MoveHandler, index))
                if self.openMenu:
                    action = popMenu.addAction(Str.GetStr(Str.OpenDir))
                    action.triggered.connect(partial(self.OpenDirHandler, index))

                if not self.isFavorite and not self.isLocalFavorite and not self.isLocal and not self.isGame and not self.isHistory:
                    if QtOwner().localFavoriteView.IsHave(widget.id):
                        action = popMenu.addAction(Str.GetStr(Str.DelLocalFavorite))
                        action.triggered.connect(partial(self.DelFavoriteHandler, index))
                    else:
                        action = popMenu.addAction(Str.GetStr(Str.LocalFavorite))
                        action.triggered.connect(partial(self.LocalFavoriteHandler, index))

                if self.isCanBatch and not self.isGame:
                    action = popMenu.addAction(Str.GetStr(Str.BatchModel))
                    action.triggered.connect(self.OpenBatch)
            else:
                num = self.GetAllSelectNum()
                if num > 0:
                    action = popMenu.addAction(Str.GetStr(Str.SelectAll)+ f"({num})")
                else:
                    action = popMenu.addAction(Str.GetStr(Str.SelectAll))
                action.triggered.connect(self.BatchAll)

                if not self.isLocal and not self.isGame and not self.isHistory:
                    nas = QMenu(Str.GetStr(Str.NetNas))
                    nasDict = QtOwner().owner.nasView.nasDict
                    if not nasDict:
                        action = nas.addAction(Str.GetStr(Str.CvSpace))
                        action.setEnabled(False)
                    else:
                        for k, v in nasDict.items():
                            action = nas.addAction(v.showTitle)
                            action.triggered.connect(partial(self.BatchNasUploadHandler, k))
                    popMenu.addMenu(nas)

                    if not self.isGame and not self.isHistory:
                        action = popMenu.addAction(Str.GetStr(Str.DownloadAll))
                        action.triggered.connect(self.OpenBookDownloadAll)

                if self.isDelMenu :
                    action = popMenu.addAction(Str.GetStr(Str.BatchDelete))
                    action.triggered.connect(self.BatchDelHandler)
                if self.isMoveMenu:
                    action = popMenu.addAction(Str.GetStr(Str.BatchMove))
                    action.triggered.connect(self.BatchMoveHandler)
                if not self.isLocalFavorite and not self.isLocal and not self.isGame and not self.isHistory:
                    action = popMenu.addAction(Str.GetStr(Str.BatchLocalFavorite))
                    action.triggered.connect(self.BatchLocalFavoriteHandler)

                action = popMenu.addAction(Str.GetStr(Str.CloseBatchModel))
                action.triggered.connect(self.CloseBatch)
            popMenu.exec_(QCursor.pos())
        return

    def AddBookByDict(self, v):
        if self.isGame:
            _id = v.get("_id")
            title = v.get("title")
            categories = v.get("categories", [])
            if "thumb" in v:
                url = v.get("thumb", {}).get("fileServer")
                path = v.get("thumb", {}).get("path")
            elif "icon" in v:
                url = v.get("icon", {}).get("fileServer")
                path = v.get("icon", {}).get("path")
            else:
                url = ""
                path = ""
            categoryStr = "，".join(categories)
            likesCount = str(v.get("totalLikes", ""))
            finished = v.get("finished")
            pagesCount = v.get("pagesCount")
            isShiled = QtOwner().IsInFilter(categoryStr, "", title)
            self.AddBookItem(_id, title, categoryStr, url, path, likesCount, "", pagesCount, finished, isShiled=isShiled)
        else:
            book = Book()
            ToolUtil.ParseFromData(book, v)
            self.AddBookItemByBook(book, False)

    def AddBookByLocal(self, v, category=""):
        from task.task_local import LocalData
        assert isinstance(v, LocalData)
        index = self.count()
        card = ComicCardData(ownerList=self)
        card.id = v.id
        title = v.title
        card.index = index
        card.title = v.title
        card.picNum = v.picCnt
        card.url = v.file
        accent = QtOwner().GetSemanticColor("accent")
        if len(v.eps) > 0:
            fontColor = "<font color={}>{}</font>".format(accent, "(" + str(len(v.eps)) + "E)")
        else:
            fontColor = "<font color={}>{}</font>".format(accent, "(" + str(v.picCnt) + "P)")
        if v.lastReadTime:
            categories = "{} {}".format(ToolUtil.GetUpdateStrByTick(v.lastReadTime), Str.GetStr(Str.Looked))

            card.timeLabel.setText(categories)
            card.starButton.setVisible(False)
        else:
            card.timeLabel.setVisible(False)
            card.starButton.setVisible(False)

        card.categoryLabel.setVisible(False)
        if category:
            card.categoryLabel.setText(category)
            card.categoryLabel.setVisible(True)

        card.toolButton.setVisible(False)
        card.SetTitle(title, fontColor)
        card.picLabel.setText(Str.GetStr(Str.LoadingPicture))

        item = QListWidgetItem(self)
        card._item = item
        item.setFlags(item.flags() & ~Qt.ItemIsSelectable)
        item.setData(COMIC_CARD_ROLE, card)
        item.setSizeHint(card.sizeHint())

    def AddBookItemByBook(self, v, isShowHistory=False):
        assert isinstance(v, Book)
        title = v.title
        if v.thumb:
            url = v.thumb.get("fileServer")
            path = v.thumb.get("path")
        else:
            url = ""
            path = ""
        _id = v.id
        finished = v.finished
        pagesCount = str(v.pagesCount)
        likesCount = str(v.totalLikes) if v.totalLikes else ""
        if isinstance(v.categories, list):
            rawCategories = "，".join(v.categories)
        elif isinstance(v.categories, str):
            rawCategories = v.categories
        else:
            rawCategories = ""
        categories = rawCategories

        updated_at = v.updated_at
        isShowToolButton = False
        if isShowHistory:
            info = QtOwner().owner.historyView.GetHistory(_id)
            if info:
                if v.epsCount-1 > info.epsId:
                    isShowToolButton = True
                categories = Str.GetStr(Str.LastLook) + str(info.epsId + 1) + Str.GetStr(Str.Chapter) + "/" + str(v.epsCount) + Str.GetStr(Str.Chapter)
        if isinstance(v.tags, list):
            tags = ",".join(v.tags)
        elif isinstance(v.tags, str):
            tags = v.tags
        else:
            tags = ""
        isShiled = QtOwner().IsInFilter(rawCategories, tags, title)
        self.AddBookItem(_id, title, categories, url, path, likesCount, updated_at, pagesCount, finished, isShowToolButton=isShowToolButton, isShiled=isShiled, tags=tags, rawBook=v)

    def AddBookItemByDbBook(self, v, isShowHistory=False, isShowToolButton=False):
        title = v.title
        url = v.fileServer
        path = v.path
        _id = v.id
        finished = v.finished
        pagesCount = v.pages
        likesCount = str(v.likesCount) if v.likesCount else ""
        updated_at = v.updated_at
        rawCategories = v.categories or ""
        categories = rawCategories
        if isShowHistory:
            info = QtOwner().owner.historyView.GetHistory(_id)
            if info:
                if v.epsCount-1 > info.epsId:
                    isShowToolButton = True

                categories = Str.GetStr(Str.LastLook) + str(info.epsId + 1) + Str.GetStr(Str.Chapter) + "/" + str(v.epsCount) + Str.GetStr(Str.Chapter)
        if hasattr(v, "tags") and isinstance(v.tags, list):
            tags = ",".join(v.tags)
        elif hasattr(v, "tags") and isinstance(v.tags, str):
            tags = v.tags
        else:
            tags = ""
        isShiled = QtOwner().IsInFilter(rawCategories, tags, title)
        self.AddBookItem(_id, title, categories, url, path, likesCount, updated_at, pagesCount, finished, isShowToolButton=isShowToolButton, isShiled=isShiled, tags=tags, rawBook=v)

    def AddBookItemByHistory(self, v, info=None, title=None):
        _id = v.bookId
        title = title or v.name
        path = v.path
        url = v.url
        categories = "{} {}".format(ToolUtil.GetUpdateStrByTick(v.tick), Str.GetStr(Str.Looked))
        if not info:
            self.AddBookItem(_id, title, categories, url, path)
            return
        # info 为本地书库中的这本书：封面以书库为准，并显示阅读进度和是否有新章节
        # 这一行与“NEW”标记共用，宽度只有封面宽，进度用短格式，完整内容放到提示里
        progress = ""
        if info.epsCount and info.epsCount > 1:
            categories += " {}/{}{}".format(v.epsId + 1, info.epsCount, Str.GetStr(Str.Chapter))
            progress = Str.GetStr(Str.LastLook) + str(v.epsId + 1) + Str.GetStr(Str.Chapter) + "/" + str(info.epsCount) + Str.GetStr(Str.Chapter)
        likesCount = str(info.totalLikes or info.likesCount or "")
        self.AddBookItem(_id, title, categories, info.fileServer or url, info.path or path, likesCount,
                         info.updated_at, info.pages, info.finished,
                         isShowToolButton=bool(info.epsCount) and info.epsCount - 1 > v.epsId, rawBook=info)
        if progress:
            self.itemWidget(self.item(self.count() - 1)).categoryLabel.setToolTip(progress)

    def AddBookItem(self, _id, title, categoryStr="", url="", path="", likesCount="", updated_at="", pagesCount="", finished="", isShowToolButton=False, isShiled=False, tags="", rawBook=None):
        index = self.count()
        card = ComicCardData(isShiled=isShiled, ownerList=self)
        card.id = _id
        card.title = title
        card.picNum = pagesCount
        card.category = categoryStr
        card.tags = tags
        card.rawBook = rawBook

        card.url = ToolUtil.GetRealUrl(url, path)
        if self.isGame:
            card.path = ToolUtil.GetRealPath(_id, "game/cover")
        else:
            card.path = ToolUtil.GetRealPath(_id, "cover")

        card.index = index
        card.toolButton.setVisible(bool(isShowToolButton))
        card.categoryLabel.setText(categoryStr)
        if updated_at:
            dayStr = ToolUtil.GetUpdateStr(updated_at)
            updateStr = dayStr + Str.GetStr(Str.Update)
            card.timeLabel.setText(updateStr)
            card.timeLabel.setVisible(True)
        else:
            card.timeLabel.setVisible(False)

        if likesCount:
            card.starButton.setText(str(likesCount))
            card.starButton.setVisible(True)
        else:
            card.starButton.setVisible(False)
        fontColor = ""
        if pagesCount:
            fontColor += "<font color={}>{}</font>".format(QtOwner().GetSemanticColor("accent"), "("+str(pagesCount)+"P)")

        card.SetTitle(title, fontColor)
        if not isShiled:
            card.picLabel.setText(Str.GetStr(Str.LoadingPicture))

        item = QListWidgetItem(self)
        card._item = item
        item.setFlags(item.flags() & ~Qt.ItemIsSelectable)
        item.setData(COMIC_CARD_ROLE, card)
        item.setSizeHint(card.sizeHint())

    def DelBookID(self, bookID):
        for row in range(0, self.count()):
            item = self.item(row)
            w = self.itemWidget(item)
            if w and w.id == bookID:
                item.setHidden(True)
                self._InvalidateRowLayout()
                break
        self.viewport().update()

    def LoadingPicture(self, index):
        item = self.item(index)
        widget = self.itemWidget(item)
        if not widget:
            return
        otherParams = {"bookId": widget.id, "type": "cover"}
        self.AddDownloadTask(widget.url, widget.path, completeCallBack=self.LoadingPictureComplete, backParam=index, otherParams=otherParams)

    def LoadingPictureComplete(self, data, status, index):
        if status == Status.Ok:
            item = self.item(index)
            widget = self.itemWidget(item)
            if not widget:
                return
            widget.SetPicture(data)
            indexModel = self.indexFromItem(item)
            self.ConvertQImage(widget, data, indexModel)
            if Setting.CoverIsOpenWaifu.value:
                self.Waifu2xPicture(indexModel, True)
            pass
        else:
            item = self.item(index)
            widget = self.itemWidget(item)
            if not widget:
                return
            widget.SetPictureErr(status)
        return

    def _ScheduleCoverRefresh(self, index, card):
        if card._uid not in self._coverRefresh:
            self._coverRefresh[card._uid] = QPersistentModelIndex(index)
        if not self._coverTimer.isActive():
            self._coverTimer.start(0)

    def _RefreshVisibleCovers(self):
        # 仅派发当前可见项。离屏封面再次进入绘制时会按最新 DPR 补解。
        if not self.isVisible():
            self._coverRefresh.clear()
            return
        dpr = self.viewport().devicePixelRatioF()
        for _ in range(min(4, len(self._coverRefresh))):
            uid, index = self._coverRefresh.popitem()
            if not index.isValid() or not self.visualRect(index).intersects(self.viewport().rect()):
                continue
            card = self.GetCardData(index)
            if not card or card._uid != uid or not card.picData or card.isShiled:
                continue
            if abs(card._coverDpr - dpr) > 1e-3:
                self.ConvertQImage(card, card._enhancedCover or card.picData, index)
        if self._coverRefresh:
            self._coverTimer.start(0)

    def ConvertQImage(self, widget, data, indexModel):
        toW = widget.picLabel.width()
        toH = widget.picLabel.height()
        if widget.cacheImageTaskId:
            self.ClearQImageTaskById(widget.cacheImageTaskId)
        widget._coverGeneration += 1
        widget._coverDpr = self.viewport().devicePixelRatioF()
        request = (QPersistentModelIndex(indexModel), widget._uid, widget._coverGeneration)
        widget.cacheImageTaskId = self.AddQImageTask(
            data, widget._coverDpr, toW, toH, 0,
            self.ConvertQImageBack, request, roundRadius=8.0
        )

    def ConvertQImageBack(self, data, request):
        indexModel, uid, generation = request
        if not indexModel.isValid():
            return
        widget = self.indexWidget(indexModel)
        if not widget or widget._uid != uid or widget._coverGeneration != generation:
            return
        widget.cacheImageTaskId = 0
        if abs(widget._coverDpr - self.viewport().devicePixelRatioF()) > 1e-3:
            # 旧任务返回时可能已离屏且尚无首张位图，下次可见仍须补解。
            widget._coverDpr = -1.0
            self._ScheduleCoverRefresh(indexModel, widget)
            return
        widget.SetQImage(data)
        return

    def SelectItem(self, item):
        if not self.isOpenBatch:
            assert isinstance(item, QListWidgetItem)
            widget = self.itemWidget(item)
            if not widget:
                return
            if widget.isShiled:
                QtOwner().ShowError(Str.GetStr(Str.Hidden))
                return
            if self.isGame:
                QtOwner().OpenGameInfo(widget.id)
            elif self.isLocalEps:
                QtOwner().OpenLocalEpsBook(widget.id)
            elif self.isLocal:
                QtOwner().OpenLocalBook(widget.id)
            else:
                if self.isOpen2:
                    QtOwner().OpenBookInfo2(widget.id)
                else:
                    QtOwner().OpenBookInfo(widget.id)
        else:
            assert isinstance(item, QListWidgetItem)
            widget = self.itemWidget(item)
            if widget:
                widget.SwitchSelect()
        return

    def OpenBookInfoHandler(self, index):
        widget = self.indexWidget(index)
        if widget:
            if self.isOpen2:
                QtOwner().OpenBookInfo2(widget.id)
            else:
                QtOwner().OpenBookInfo(widget.id)
            return

    def OpenPicture(self, index):
        widget = self.indexWidget(index)
        if widget:
            QtOwner().OpenWaifu2xTool(widget.picData)
            return

    def ReDownloadPicture(self, index):
        widget = self.indexWidget(index)
        if widget:
            if widget.url and config.IsLoadingPicture:
                widget.SetPicture("")
                item = self.itemFromIndex(index)
                count = self.row(item)
                widget.picLabel.setText(Str.GetStr(Str.LoadingPicture))
                otherParams = {"bookId": widget.id, "type": "cover"}
                self.AddDownloadTask(widget.url, widget.path, completeCallBack=self.LoadingPictureComplete, backParam=count, isReload=True, otherParams=otherParams)
                pass

    def Waifu2xPicture(self, index, isIfSize=False):
        widget = self.indexWidget(index)
        if widget and widget.picData:
            w, h, mat,_ = ToolUtil.GetPictureSize(widget.picData)
            if max(w, h) <= Setting.CoverMaxNum.value or not isIfSize:
                model = ToolUtil.GetCoverScaleModel(Setting.CoverLookScale.value, mat)
                widget.isWaifu2xLoading = True

                otherParams = {"bookId": widget.id, "type": "cover"}
                if self.isLocal:
                    self.AddConvertTask(widget.path, widget.picData, model, self.Waifu2xPictureBack, QPersistentModelIndex(index), noSaveCache=True, otherParams=otherParams)
                else:
                    self.AddConvertTask(widget.path, widget.picData, model, self.Waifu2xPictureBack, QPersistentModelIndex(index), otherParams=otherParams)

    def CancleWaifu2xPicture(self, indexModel):
        widget = self.indexWidget(indexModel)
        if widget and widget.isWaifu2x and widget.picData:
            widget.SetPicture(widget.picData)
            self.ConvertQImage(widget, widget.picData, indexModel)

    def Waifu2xPictureBack(self, data, waifuId, indexModel, tick, modelIndex=0):
        if not indexModel.isValid():
            return
        widget = self.indexWidget(indexModel)
        if data and widget:
            widget.SetWaifu2xData(data)
            self.ConvertQImage(widget, data, indexModel)
        return

    def CopyHandler(self, index):
        widget = self.indexWidget(index)
        if widget:
            data = widget.GetTitle() + str("\r\n")
            clipboard = QApplication.clipboard()
            data = data.strip("\r\n")
            clipboard.setText(data)
        pass

    def BatchMoveHandler(self):
        allIds = []
        for row in range(0, self.count()):
            item = self.item(row)
            w = self.itemWidget(item)
            if w and w.isSelect and not item.isHidden():
                allIds.append(w.id)

        if allIds and hasattr(self, "BatchMoveCallBack"):
            self.BatchMoveCallBack(allIds)

    def MoveHandler(self, index):
        widget = self.indexWidget(index)
        if widget:
            self.MoveCallBack(widget.id)

    def OpenBookDownloadAll(self):
        allBooks = []
        for row in range(0, self.count()):
            item = self.item(row)
            w = self.itemWidget(item)
            if w and w.isSelect and w.rawBook and not item.isHidden():
                allBooks.append(w.rawBook)
        QtOwner().OpenDownloadAll(allBooks)

    def BatchDelHandler(self):
        allIds = []
        for row in range(0, self.count()):
            item = self.item(row)
            w = self.itemWidget(item)
            if w and w.isSelect and not item.isHidden():
                allIds.append(w.id)

        if allIds:
            if not BikaMessageDialog.Confirm(self, Str.GetStr(Str.BatchDelete), Str.GetStr(Str.BatchDeleteNotice)):
                return

        if allIds and hasattr(self, "BatchDelCallBack"):
            self.BatchDelCallBack(allIds)

    def DelFavoriteHandler(self, index):
        widget = self.indexWidget(index)
        if widget and widget.id:
            QtOwner().localFavoriteView.DelFavorites(widget.id)
            QtOwner().ShowMsg(Str.GetStr(Str.DelFavoriteSuc))

    def LocalFavoriteHandler(self, index):
        widget = self.indexWidget(index)
        if widget and widget.rawBook:
            QtOwner().localFavoriteView.AddFavorites(widget.rawBook)
            QtOwner().OpenLocalFavoriteFold(widget.id)

    def BatchLocalFavoriteHandler(self):
        allBooks = []
        for row in range(0, self.count()):
            item = self.item(row)
            w = self.itemWidget(item)
            if w and w.isSelect and w.rawBook and not item.isHidden():
                allBooks.append(w.rawBook)

        if allBooks:
            allIds = []
            for book in allBooks:
                QtOwner().localFavoriteView.AddFavorites(book)
                allIds.append(book.id)
            QtOwner().OpenLocalFavoriteFold(allIds)


    def DelHandler(self, index):
        widget = self.indexWidget(index)
        if widget:
            self.DelCallBack(widget.id)

    def DelCallBack(self, cfgId):
        return

    def MoveCallBack(self, cfgId):
        return

    def DownloadHandler(self, index):
        widget = self.indexWidget(index)
        if widget:
            QtOwner().OpenEpsInfo(widget.id)
        pass

    def BatchNasUploadHandler(self, nasId):
        for row in range(0, self.count()):
            item = self.item(row)
            w = self.itemWidget(item)
            if w and w.isSelect and w.rawBook and not item.isHidden():
                QtOwner().nasView.AddNasUploadCacheByBook(nasId, w.rawBook)
        pass

    def NasUploadHandler(self, nasId, index):
        widget = self.indexWidget(index)
        if widget and widget.rawBook:
            QtOwner().nasView.AddNasUploadCacheByBook(nasId, widget.rawBook)
        pass
    
    def OpenDirHandler(self, index):
        return

