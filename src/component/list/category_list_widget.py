from functools import partial

from PySide6.QtCore import QEvent, QPersistentModelIndex, Qt, QTimer
from PySide6.QtGui import QColor, QCursor, QPainter, QPalette
from PySide6.QtWidgets import QListWidgetItem, QMenu, QListView

from component.list.base_list_widget import BaseListWidget
from component.list.comic_item_delegate import (
    COMIC_CARD_ROLE,
    ComicCardData,
    ComicItemDelegate,
)
from config import config
from config.setting import Setting
from qt_owner import QtOwner
from tools.book import Book
from tools.status import Status
from tools.str import Str
from tools.tool import ToolUtil


class CategoryListWidget(BaseListWidget):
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
        self.setItemDelegate(ComicItemDelegate(self))
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)
        self.viewport().setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self._hoveredRow = -1
        self._pendingLazyLoads = []
        self._lazyLoadScheduled = False
        self._ApplyViewportBackground()

    def _ApplyViewportBackground(self):
        vp = self.viewport()
        if vp is None:
            return
        bg = ComicItemDelegate._GetPalette()["bg_base"]
        pal = vp.palette()
        pal.setColor(QPalette.ColorRole.Base, bg)
        pal.setColor(QPalette.ColorRole.Window, bg)
        vp.setPalette(pal)
        vp.setAutoFillBackground(True)
        vp.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)

    def paintEvent(self, event):
        vp = self.viewport()
        if vp is not None:
            bgPainter = QPainter(vp)
            bgPainter.fillRect(event.rect(), ComicItemDelegate._GetPalette()["bg_base"])
            bgPainter.end()
        BaseListWidget.paintEvent(self, event)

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

    def clear(self) -> None:
        self._pendingLazyLoads.clear()
        self._hoveredRow = -1
        if self.viewport() is not None:
            self.viewport().unsetCursor()
        BaseListWidget.clear(self)
        self.viewport().update()

    def changeEvent(self, event):
        BaseListWidget.changeEvent(self, event)
        if event.type() in (QEvent.Type.StyleChange, QEvent.Type.PaletteChange):
            ComicItemDelegate.ResetThemeCache()
            self._ApplyViewportBackground()
            self.viewport().update()

    def mouseMoveEvent(self, event):
        idx = self.indexAt(event.position().toPoint())
        row = idx.row() if idx.isValid() else -1
        if row != self._hoveredRow:
            oldRow = self._hoveredRow
            self._hoveredRow = row
            if oldRow >= 0 and oldRow < self.count():
                oldIdx = self.model().index(oldRow, 0)
                if oldIdx.isValid():
                    self.viewport().update(self.visualRect(oldIdx))
            if row >= 0:
                self.viewport().update(self.visualRect(idx))
                self.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
            else:
                self.viewport().unsetCursor()
        BaseListWidget.mouseMoveEvent(self, event)

    def scrollContentsBy(self, dx: int, dy: int) -> None:
        BaseListWidget.scrollContentsBy(self, dx, dy)
        if dx != 0 or dy != 0:
            vp = self.viewport()
            if vp is not None:
                if self._hoveredRow >= 0:
                    pos = vp.mapFromGlobal(QCursor.pos())
                    if vp.rect().contains(pos):
                        idx = self.indexAt(pos)
                        self._hoveredRow = idx.row() if idx.isValid() else -1
                    else:
                        self._hoveredRow = -1
                dpr = vp.devicePixelRatioF() or 1.0
                if abs(dy * dpr - round(dy * dpr)) > 1e-3 or abs(dx * dpr - round(dx * dpr)) > 1e-3:
                    vp.update()

    def leaveEvent(self, event):
        if self._hoveredRow >= 0:
            oldRow = self._hoveredRow
            self._hoveredRow = -1
            if oldRow < self.count():
                oldIdx = self.model().index(oldRow, 0)
                if oldIdx.isValid():
                    self.viewport().update(self.visualRect(oldIdx))
            self.viewport().unsetCursor()
        BaseListWidget.leaveEvent(self, event)

    def SelectMenuBook(self, pos):
        index = self.indexAt(pos)
        widget = self.indexWidget(index)
        if index.isValid() and widget:
            popMenu = QMenu(self)
            action = popMenu.addAction(Str.GetStr(Str.LookCover))
            action.triggered.connect(partial(self.OpenPicture, index))
            action = popMenu.addAction(Str.GetStr(Str.ReDownloadCover))
            action.triggered.connect(partial(self.ReDownloadPicture, index))
            if config.CanWaifu2x and widget.picData:
                if not widget.isWaifu2x:
                    action = popMenu.addAction(Str.GetStr(Str.Waifu2xConvert))
                    action.triggered.connect(partial(self.Waifu2xPicture, index))
                    if widget.isWaifu2xLoading or not config.CanWaifu2x:
                        action.setEnabled(False)
                else:
                    action = popMenu.addAction(Str.GetStr(Str.DelWaifu2xConvert))
                    action.triggered.connect(partial(self.CancleWaifu2xPicture, index))
            popMenu.exec_(QCursor.pos())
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
                self.AddDownloadTask(widget.url, widget.path, completeCallBack=self.LoadingPictureComplete, backParam=count, isReload=True)
                pass

    def AddBookItem(self, _id, title, url="", path=""):
        index = self.count()
        card = ComicCardData(isCategory=True, ownerList=self)
        card.id = _id
        card.url = ToolUtil.GetRealUrl(url, path)
        card.path = ToolUtil.GetRealPath(path, "category")
        card.index = index
        card.toolButton.setVisible(False)
        card.categoryLabel.hide()
        card.starButton.hide()
        card.timeLabel.hide()
        card.nameLable.setAlignment(Qt.AlignHCenter)
        card.SetTitle(title)
        card.picLabel.setText(Str.GetStr(Str.LoadingPicture))

        item = QListWidgetItem(self)
        card._item = item
        item.setFlags(item.flags() & ~Qt.ItemIsSelectable)
        item.setData(COMIC_CARD_ROLE, card)
        item.setSizeHint(card.sizeHint())

    def LoadingPicture(self, index):
        item = self.item(index)
        widget = self.itemWidget(item)
        if not widget:
            return
        self.AddDownloadTask(widget.url, widget.path, completeCallBack=self.LoadingPictureComplete, backParam=index)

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
        else:
            item = self.item(index)
            widget = self.itemWidget(item)
            if not widget:
                return
            widget.SetPictureErr(status)
        return

    def Waifu2xPicture(self, index, isIfSize=False):
        widget = self.indexWidget(index)
        if widget and widget.picData:
            w, h, mat, _ = ToolUtil.GetPictureSize(widget.picData)
            if max(w, h) <= Setting.CoverMaxNum.value or not isIfSize:
                model = ToolUtil.GetModelByIndex(Setting.CoverLookModelName.value, Setting.CoverLookScale.value, mat)
                widget.isWaifu2xLoading = True
                self.AddConvertTask(widget.path, widget.picData, model, self.Waifu2xPictureBack, QPersistentModelIndex(index))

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

    def ConvertQImage(self, widget, data, indexModel):
        toW = widget.picLabel.width()
        toH = widget.picLabel.height()
        widget.cacheImageTaskId = self.AddQImageTask(data, self.devicePixelRatio(), toW, toH, 0,
                                                self.ConvertQImageBack, QPersistentModelIndex(indexModel), roundRadius=8.0)

    def ConvertQImageBack(self, data, indexModel):
        if not indexModel.isValid():
            return
        widget = self.indexWidget(indexModel)
        if not widget:
            return
        widget.cacheImageTaskId = 0
        widget.SetQImage(data)
        return

    def GetAllSelectItem(self):
        data = set()
        for i in range(self.count()):
            item = self.item(i)
            if item.background().color() == QColor(87, 195, 194):
                data.add(item.text())
        return data
