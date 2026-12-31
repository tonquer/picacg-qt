from collections import OrderedDict
import html
import math
import weakref

from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QRectF, QSize, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QImage,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRegion,
    QStaticText,
    QTextOption,
)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication, QStyle, QStyledItemDelegate, QToolTip

try:
    from shiboken6 import isValid as _isQtObjectValid
except Exception:
    def _isQtObjectValid(_obj) -> bool:
        return True

from component.list.comic_row_cache import ComicRowCache, RowTile, draw_card
from config import config
from config.setting import Setting
from tools.str import Str

COMIC_CARD_ROLE = Qt.ItemDataRole.UserRole + 101

_SELECT_SVG_TEMPLATE = (
    '<?xml version="1.0" standalone="no"?>'
    '<!DOCTYPE svg PUBLIC "-//W3C//DTD SVG 1.1//EN" '
    '"http://www.w3.org/Graphics/SVG/1.1/DTD/svg11.dtd">'
    '<svg t="1788426398229" class="icon" viewBox="0 0 1024 1024" version="1.1" '
    'xmlns="http://www.w3.org/2000/svg" width="200" height="200">'
    '<path d="M512 512m-512 0a512 512 0 1 0 1024 0 512 512 0 1 0-1024 0Z" '
    'fill="{color}"></path>'
    '<path d="M732.48 351.712a48 48 0 0 1 74.144 60.8l-3.104 3.776-320 352'
    'a48 48 0 0 1-68.48 2.592l-3.488-3.648-192-224a48 48 0 0 1 69.504-66.048'
    'l3.392 3.584 156.608 182.688 283.424-311.744z" fill="#FFFFFF"></path>'
    '</svg>'
)

_CARD_MARGIN = 8
_CARD_SPACING = 4
_CATEGORY_TOP_MARGIN = 2
_CATEGORY_ICON_SIZE = 20
_CATEGORY_ICON_GAP = 6
_META_ROW_HEIGHT = 20
_STAR_ICON_SIZE = 16
_STAR_TEXT_GAP = 4
_COVER_CORNER_RADIUS = 8.0
_CARD_CORNER_RADIUS = 10.0


def BakeRoundedCoverImage(source, coverW: int, coverH: int, radius: float = _COVER_CORNER_RADIUS):
    """Thread-safe QImage-only rounded-corner cover baker (safe on background worker threads).

    Returns (QImage | None, offsetX, offsetY, drawW, drawH) in integer logical pixels.
    """
    if source is None or coverW <= 0 or coverH <= 0:
        return None, 0, 0, 0, 0

    if isinstance(source, QImage):
        if source.isNull():
            return None, 0, 0, 0, 0
        dpr = source.devicePixelRatio() or 1.0
        srcW = source.width() / dpr
        srcH = source.height() / dpr
    elif isinstance(source, QPixmap):
        if source.isNull():
            return None, 0, 0, 0, 0
        dpr = source.devicePixelRatio() or 1.0
        srcW = source.width() / dpr
        srcH = source.height() / dpr
    else:
        return None, 0, 0, 0, 0

    if srcW <= 0 or srcH <= 0:
        return None, 0, 0, 0, 0

    scale = min(coverW / srcW, coverH / srcH)
    drawW = max(1, int(round(srcW * scale)))
    drawH = max(1, int(round(srcH * scale)))
    offsetX = (coverW - drawW) // 2
    offsetY = (coverH - drawH) // 2

    physW = max(1, int(round(drawW * dpr)))
    physH = max(1, int(round(drawH * dpr)))
    canvas = QImage(physW, physH, QImage.Format.Format_ARGB32_Premultiplied)
    canvas.fill(Qt.GlobalColor.transparent)
    canvas.setDevicePixelRatio(dpr)

    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    clipPath = QPainterPath()
    clipPath.addRoundedRect(QRectF(0.0, 0.0, float(drawW), float(drawH)), radius, radius)
    painter.setClipPath(clipPath)
    if isinstance(source, QImage):
        painter.drawImage(QRectF(0.0, 0.0, float(drawW), float(drawH)), source, QRectF(source.rect()))
    else:
        painter.drawPixmap(QRectF(0.0, 0.0, float(drawW), float(drawH)), source, QRectF(source.rect()))
    painter.end()
    canvas.setText("bika_rounded", "1")
    return canvas, offsetX, offsetY, drawW, drawH


def BakeRoundedCoverPixmap(source, coverW: int, coverH: int, radius: float = _COVER_CORNER_RADIUS):
    """Pre-render an aspect-fitted, rounded-corner cover pixmap once at load time.

    Returns (QPixmap | None, offsetX, offsetY, drawW, drawH) in integer logical pixels,
    so paint() can blit directly without per-frame QPainterPath clipping or resampling.
    """
    canvas, offsetX, offsetY, drawW, drawH = BakeRoundedCoverImage(source, coverW, coverH, radius)
    if canvas is None or canvas.isNull():
        return None, 0, 0, 0, 0
    dpr = canvas.devicePixelRatio() or 1.0
    pm = QPixmap.fromImage(canvas)
    pm.setDevicePixelRatio(dpr)
    return pm, offsetX, offsetY, drawW, drawH


class _FieldProxy:
    """Lightweight non-QWidget facade preserving legacy widget.<child> property calls."""

    __slots__ = ("_card", "_kind")

    def __init__(self, card, kind: str):
        self._card = card
        self._kind = kind

    def text(self) -> str:
        c = self._card
        if self._kind == "category":
            return c.categoryText
        if self._kind == "name":
            return c.titleDisplayPlain
        if self._kind == "time":
            return c.timeText
        if self._kind == "star":
            return c.starText
        if self._kind == "pic":
            return c.picText
        return ""

    def setText(self, text: str) -> None:
        c = self._card
        text = "" if text is None else str(text)
        if self._kind == "category":
            c.categoryText = text
        elif self._kind == "name":
            c.SetTitle(text, "")
            return
        elif self._kind == "time":
            c.timeText = text
        elif self._kind == "star":
            c.starText = text
        elif self._kind == "pic":
            c.picText = text
        c._NotifyChanged(layoutChanged=False)

    def toolTip(self) -> str:
        if self._kind == "category":
            return self._card.categoryToolTip
        if self._kind == "name":
            return self._card.titleToolTip
        return ""

    def setToolTip(self, tip: str) -> None:
        tip = "" if tip is None else str(tip)
        if self._kind == "category":
            self._card.categoryToolTip = tip
        elif self._kind == "name":
            self._card.titleToolTip = tip

    def setVisible(self, visible: bool) -> None:
        c = self._card
        visible = bool(visible)
        changed = False
        if self._kind == "category":
            changed = c.categoryVisible != visible
            c.categoryVisible = visible
        elif self._kind == "tool":
            changed = c.showToolButton != visible
            c.showToolButton = visible
        elif self._kind == "time":
            changed = c.timeVisible != visible
            c.timeVisible = visible
        elif self._kind == "star":
            changed = c.starVisible != visible
            c.starVisible = visible
        elif self._kind == "name":
            changed = c.titleVisible != visible
            c.titleVisible = visible
        if changed:
            c._NotifyChanged(layoutChanged=True)

    def hide(self) -> None:
        self.setVisible(False)

    def show(self) -> None:
        self.setVisible(True)

    def isVisible(self) -> bool:
        c = self._card
        if self._kind == "category":
            return c.categoryVisible
        if self._kind == "tool":
            return c.showToolButton
        if self._kind == "time":
            return c.timeVisible
        if self._kind == "star":
            return c.starVisible
        if self._kind == "name":
            return c.titleVisible
        return True

    def setAlignment(self, alignment) -> None:
        if self._kind == "name":
            self._card.titleAlignCenter = bool(alignment & Qt.AlignmentFlag.AlignHCenter)
            self._card._InvalidateTitleCache()
            self._card._NotifyChanged(layoutChanged=True)

    def width(self) -> int:
        if self._kind == "pic":
            return self._card.coverW
        return self._card.coverW

    def height(self) -> int:
        if self._kind == "pic":
            return self._card.coverH
        return _META_ROW_HEIGHT


class ComicCardData:
    """Pure-Python data model for a single comic/category card rendered by ComicItemDelegate."""

    _titleFontCache = None
    _metaFontCache = None
    _nextUid = 0

    def __init__(self, isCategory: bool = False, isShiled: bool = False, ownerList=None):
        ComicCardData._nextUid += 1
        self._uid = ComicCardData._nextUid
        self._cacheVersion = 0
        self._ownerList = ownerList
        self._item = None

        self.isCategory = bool(isCategory)
        self.isShiled = bool(isShiled)
        self.picData = None
        self.id = ""
        self.title = ""
        self.picNum = 0
        self.category = ""
        self.tags = ""
        self.rawBook = None
        self.cacheImageTaskId = 0
        self._coverGeneration = 0
        self._coverDpr = 0.0
        self._enhancedCover = None
        self.index = 0
        self.url = ""
        self.path = ""

        self.isWaifu2x = False
        self.isWaifu2xLoading = False
        self.isLoadPicture = False
        self.isSelect = None

        if not self.isCategory:
            rate = Setting.CoverSize.value
            baseW, baseH = 250, 340
        else:
            rate = Setting.CategorySize.value
            baseW, baseH = 300, 300
        self.coverW = max(1, int(baseW * rate / 100))
        self.coverH = max(1, int(baseH * rate / 100))

        self.picText = ""
        self.showToolButton = False
        self.categoryText = ""
        self.categoryToolTip = ""
        self.categoryVisible = not self.isCategory
        self.starText = ""
        self.starVisible = not self.isCategory
        self.timeText = ""
        self.timeVisible = not self.isCategory
        self.titleVisible = True
        self.titleAlignCenter = self.isCategory
        self.titleDisplayPlain = ""
        self.titleRichHtml = ""
        self.titleToolTip = ""

        self._roundedPixmap = None
        self._drawOffsetX = 0
        self._drawOffsetY = 0
        self._drawW = 0
        self._drawH = 0

        self._staticText = None
        self._titleHeight = 0
        self._cachedSizeHint = None

        self.categoryLabel = _FieldProxy(self, "category")
        self.nameLable = _FieldProxy(self, "name")
        self.timeLabel = _FieldProxy(self, "time")
        self.starButton = _FieldProxy(self, "star")
        self.picLabel = _FieldProxy(self, "pic")
        self.toolButton = _FieldProxy(self, "tool")

    @classmethod
    def GetTitleFont(cls) -> QFont:
        if cls._titleFontCache is None:
            font = QFont()
            font.setPointSize(11)
            font.setWeight(QFont.Weight.DemiBold)
            cls._titleFontCache = font
        return cls._titleFontCache

    @classmethod
    def GetMetaFont(cls) -> QFont:
        if cls._metaFontCache is None:
            font = QFont()
            font.setPixelSize(12)
            cls._metaFontCache = font
        return cls._metaFontCache

    @classmethod
    def ResetFontCache(cls) -> None:
        cls._titleFontCache = None
        cls._metaFontCache = None

    def _InvalidateTitleCache(self) -> None:
        self._staticText = None
        self._titleHeight = 0
        self._cachedSizeHint = None

    def _NotifyChanged(self, layoutChanged: bool = False) -> None:
        self._cacheVersion += 1
        if layoutChanged:
            self._cachedSizeHint = None
        owner = self._ownerList
        item = self._item
        if owner is not None and _isQtObjectValid(owner):
            delegate = owner.itemDelegate() if hasattr(owner, "itemDelegate") else None
            if delegate is not None and _isQtObjectValid(delegate) and hasattr(delegate, "PurgeCardCacheVersions"):
                delegate.PurgeCardCacheVersions(self._uid, self._cacheVersion)
                if item is not None and hasattr(delegate, "rowCache"):
                    delegate.rowCache.invalidate(self._uid)
            if item is not None:
                if layoutChanged:
                    newHint = self.sizeHint()
                    if item.sizeHint() != newHint:
                        item.setSizeHint(newHint)
                owner._UpdateCardItem(item)

    def _BuildStaticText(self) -> QStaticText:
        if self._staticText is not None:
            return self._staticText

        st = QStaticText(self.titleRichHtml)
        st.setTextFormat(Qt.TextFormat.RichText)
        opt = QTextOption(
            (Qt.AlignmentFlag.AlignHCenter if self.titleAlignCenter else Qt.AlignmentFlag.AlignLeft)
            | Qt.AlignmentFlag.AlignTop
        )
        if not self.isCategory and Setting.TitleLine.value == 1:
            opt.setWrapMode(QTextOption.WrapMode.NoWrap)
        else:
            opt.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        st.setTextOption(opt)
        st.setTextWidth(float(self.coverW))
        font = self.GetTitleFont()
        st.prepare(font=font)
        h = int(math.ceil(st.size().height()))
        if h <= 0 and self.titleRichHtml:
            h = QFontMetrics(font).height()
        self._titleHeight = h
        self._staticText = st
        return st

    def sizeHint(self) -> QSize:
        if self._cachedSizeHint is not None:
            return self._cachedSizeHint

        w = self.coverW + _CARD_MARGIN * 2
        h = _CARD_MARGIN * 2 + self.coverH

        if not self.isCategory and (self.showToolButton or self.categoryVisible):
            h += _CARD_SPACING + _CATEGORY_TOP_MARGIN + _META_ROW_HEIGHT

        if not self.isCategory and (self.starVisible or self.timeVisible):
            h += _CARD_SPACING + _META_ROW_HEIGHT

        if self.titleVisible:
            self._BuildStaticText()
            titleH = max(self._titleHeight, QFontMetrics(self.GetTitleFont()).height())
            h += _CARD_SPACING + titleH

        self._cachedSizeHint = QSize(w, h)
        return self._cachedSizeHint

    def SetTitle(self, title: str, fontColor: str = "") -> None:
        self.title = "" if title is None else str(title)
        fontColor = "" if fontColor is None else str(fontColor)

        if self.isCategory:
            self.titleVisible = True
            self.titleDisplayPlain = self.title
            self.titleRichHtml = html.escape(self.title) + fontColor
            self._InvalidateTitleCache()
            self._NotifyChanged(layoutChanged=True)
            return

        if Setting.NotCategoryShow.value:
            self.categoryVisible = False

        lineMode = Setting.TitleLine.value
        if lineMode == 0:
            self.titleVisible = False
            self.timeVisible = False
            self.titleDisplayPlain = ""
            self.titleRichHtml = ""
        elif lineMode == 1:
            self.titleVisible = True
            fm = QFontMetrics(self.GetTitleFont())
            plain = fm.elidedText(self.title, Qt.TextElideMode.ElideRight, self.coverW)
            self.titleDisplayPlain = plain
            self.titleRichHtml = html.escape(self.title) + fontColor
        elif lineMode > 3:
            self.titleVisible = True
            self.titleDisplayPlain = self.title
            self.titleRichHtml = html.escape(self.title) + fontColor
        else:
            self.titleVisible = True
            plainPart, richHtml = self._ElidedLineText(fontColor)
            self.titleDisplayPlain = plainPart
            self.titleRichHtml = richHtml

        self._InvalidateTitleCache()
        self._NotifyChanged(layoutChanged=True)

    def _ElidedLineText(self, fontColor: str):
        line = Setting.TitleLine.value
        if line <= 0:
            line = 2
        fm = QFontMetrics(self.GetTitleFont())
        maxW = self.coverW
        if line == 1:
            plain = fm.elidedText(self.title, Qt.TextElideMode.ElideRight, maxW)
            return plain, html.escape(plain) + fontColor

        strList = []
        start = 0
        isEnd = False
        for i in range(1, len(self.title)):
            if fm.boundingRect(self.title[start:i]).width() >= maxW - 10:
                strList.append(self.title[start:i])
                if len(strList) >= line:
                    isEnd = True
                    break
                start = i

        if not isEnd:
            strList.append(self.title[start:])

        if not strList:
            strList.append(self.title)

        endIndex = len(strList) - 1
        endString = strList[endIndex]
        if fm.boundingRect(endString).width() < maxW - 10:
            plainJoined = "".join(strList)
            return plainJoined, html.escape(plainJoined) + fontColor

        if len(endString) > 8:
            strList[endIndex] = endString[: len(endString) - 8] + "..."
        plainJoined = "".join(strList)
        return plainJoined, html.escape(plainJoined) + fontColor

    def GetTitle(self) -> str:
        return self.title

    def SetPicture(self, data) -> None:
        self._coverGeneration += 1
        self._coverDpr = 0.0
        self._enhancedCover = None
        self.picData = data
        self.isWaifu2x = False
        self.isWaifu2xLoading = False
        if not data:
            self._roundedPixmap = None
            self._drawOffsetX = 0
            self._drawOffsetY = 0
            self._drawW = 0
            self._drawH = 0
            self._NotifyChanged(layoutChanged=False)

    def SetQImage(self, image) -> None:
        if isinstance(image, QImage) and not image.isNull() and image.text("bika_rounded") == "1":
            dpr = image.devicePixelRatio() or 1.0
            dw = max(1, int(round(image.width() / dpr)))
            dh = max(1, int(round(image.height() / dpr)))
            pm = QPixmap.fromImage(image)
            pm.setDevicePixelRatio(dpr)
            self._roundedPixmap = pm
            self._drawOffsetX = (self.coverW - dw) // 2
            self._drawOffsetY = (self.coverH - dh) // 2
            self._drawW = dw
            self._drawH = dh
        else:
            pm, ox, oy, dw, dh = BakeRoundedCoverPixmap(image, self.coverW, self.coverH, _COVER_CORNER_RADIUS)
            self._roundedPixmap = pm
            self._drawOffsetX = ox
            self._drawOffsetY = oy
            self._drawW = dw
            self._drawH = dh
        self._NotifyChanged(layoutChanged=False)

    def SetWaifu2xData(self, data) -> None:
        if not data:
            return
        self._enhancedCover = data
        self.isWaifu2x = True
        self.isWaifu2xLoading = False

    def SetPictureErr(self, status) -> None:
        self._roundedPixmap = None
        self.picText = Str.GetStr(status)
        self._NotifyChanged(layoutChanged=False)

    def SetSelect(self, select) -> None:
        self.isSelect = select
        self._NotifyChanged(layoutChanged=False)

    def SwitchSelect(self) -> None:
        self.SetSelect(not self.isSelect)


class ComicItemDelegate(QStyledItemDelegate):
    """Pure QPainter delegate for ComicListWidget and CategoryListWidget (zero child QWidgets)."""

    _selectPixmapCache = {}
    _shieldPixmapCache = {}
    _newPixmapCache = {}
    _starPixmapCache = {}
    _CARD_CACHE_MAX = 64
    _CARD_CACHE_MIN_BYTES = 36 * 1024 * 1024
    _CARD_CACHE_MAX_BYTES = 64 * 1024 * 1024
    _GLOBAL_CACHE_MAX_BYTES = 80 * 1024 * 1024
    _activeDelegates = weakref.WeakSet()
    _themeGeneration = 0
    _paletteCache = None
    _metaFmCache = None

    def __init__(self, parent=None):
        super().__init__(parent)
        self._cardPixmapCache = OrderedDict()
        self._cardCacheBytes = 0
        self._cardCacheThemeGen = ComicItemDelegate._themeGeneration
        self._lastViewportDpr = 0.0
        self._hasForeignDprEntries = False
        self._activePassId = -1
        self._activePassVp = None
        self._passCacheHits = {}
        self._drawnRows = set()
        self.rowCache = ComicRowCache(self)
        ComicItemDelegate._activeDelegates.add(self)
        selfRef = weakref.ref(self)

        def _onDestroyed(_obj=None, _ref=selfRef):
            d = _ref()
            if d is not None:
                d.ClearCardCache()
                ComicItemDelegate._activeDelegates.discard(d)

        self.destroyed.connect(_onDestroyed)

    def ClearCardCache(self) -> None:
        self.rowCache.clear()
        self._drawnRows.clear()
        self._cardPixmapCache.clear()
        self._cardCacheBytes = 0
        self._hasForeignDprEntries = False
        self._passCacheHits.clear()

    def PurgeStaleDprCache(self, targetDpr: float) -> int:
        """批量释放与当前视口 DPR 不匹配的旧尺寸缓存并同步字节计数。"""
        self.rowCache.clear()
        cache = self._cardPixmapCache
        targetKey = round(max(1.0, float(targetDpr or 1.0)), 3)
        self._lastViewportDpr = targetKey
        self._hasForeignDprEntries = False
        if not cache:
            return 0
        staleKeys = [k for k in cache if abs(float(k[4]) - targetKey) > 1e-3]
        freed = 0
        for k in staleKeys:
            entry = cache.pop(k, None)
            if entry is not None:
                freed += entry[1]
        if freed:
            self._cardCacheBytes = max(0, self._cardCacheBytes - freed)
        return freed

    def PurgeCardCacheVersions(self, cardUid: int, validVersion: int) -> int:
        """移除指定卡片已过期的缓存条目，保留当前有效版本的必要绘制状态（如 hover/非 hover）。"""
        cache = self._cardPixmapCache
        if not cache:
            return 0
        staleKeys = [k for k in cache if k[0] == cardUid and k[1] != validVersion]
        freed = 0
        for k in staleKeys:
            entry = cache.pop(k, None)
            if entry is not None:
                freed += entry[1]
        if freed:
            self._cardCacheBytes = max(0, self._cardCacheBytes - freed)
        return freed

    def _EffectiveCacheBudget(self, owner, dpr: float) -> int:
        # 若调用方/测试在实例上显式覆写了预算上限，直接按该值生效
        if "_CARD_CACHE_MAX_BYTES" in self.__dict__:
            return max(0, int(self._CARD_CACHE_MAX_BYTES))
        budget = self._CARD_CACHE_MIN_BYTES
        if owner is not None:
            vp = owner.viewport() if hasattr(owner, "viewport") else None
            if vp is not None:
                vpPhysBytes = (
                    max(0, int(round(vp.width() * dpr)))
                    * max(0, int(round(vp.height() * dpr)))
                    * 4
                )
                # 1.6x 视口物理像素缓冲：大窗口多露出一行时容纳完整可见集，小窗口维持 36 MiB
                budget = max(budget, int(vpPhysBytes * 1.6))
        return min(self._CARD_CACHE_MAX_BYTES, budget)

    @classmethod
    def _TotalGlobalCacheBytes(cls) -> int:
        total = 0
        for d in list(cls._activeDelegates):
            if not _isQtObjectValid(d):
                d.ClearCardCache()
                cls._activeDelegates.discard(d)
                continue
            total += d._cardCacheBytes + d.rowCache.bytes
        return total

    def ReclaimHiddenCaches(self, neededBytes: int) -> None:
        # 行合成也有临时空间需求。仅在全局预算不足时回收隐藏列表，
        # 不为整排预热抢占别的可见窗口的卡片。
        excess = self._TotalGlobalCacheBytes() + neededBytes - self._GLOBAL_CACHE_MAX_BYTES
        if excess <= 0:
            return
        for other in list(self._activeDelegates):
            if other is self:
                continue
            owner = other.parent()
            if owner is not None and owner.isVisible():
                continue
            excess -= other._cardCacheBytes + other.rowCache.bytes
            other.ClearCardCache()
            if excess <= 0:
                break

    def RetryVisibleRows(self):
        for other in list(self._activeDelegates):
            if other is self or not _isQtObjectValid(other) or not other.rowCache.waitingForBudget:
                continue
            owner = other.parent()
            if owner is not None and other.rowCache.eligible(owner, owner.viewport()):
                other.rowCache.schedule(owner, owner.viewport(), force=True)

    def _EvictOtherDelegates(self, neededBytes: int) -> None:
        globalCap = self._GLOBAL_CACHE_MAX_BYTES
        total = self._TotalGlobalCacheBytes()
        if total + neededBytes <= globalCap:
            return
        # 逐卡缓存优先于预合成行。先退还其他列表和本列表的额外行预算，
        # 不让预加载挤掉原本可以命中的可见卡片。
        for delegate in sorted(list(self._activeDelegates), key=lambda d: d is self):
            rows = delegate.rowCache
            if not rows.bytes:
                continue
            before = rows.bytes
            rows.release(delegate.parent(), total + neededBytes - globalCap)
            total -= before - rows.bytes
            if total + neededBytes <= globalCap:
                return
        others = []
        for d in list(self._activeDelegates):
            if d is self:
                continue
            if not _isQtObjectValid(d):
                d.ClearCardCache()
                self._activeDelegates.discard(d)
                continue
            if d._cardPixmapCache:
                others.append(d)
        hiddenOthers = []
        visibleOthers = []
        for other in others:
            try:
                p = other.parent()
            except RuntimeError:
                other.ClearCardCache()
                self._activeDelegates.discard(other)
                continue
            if p is not None and _isQtObjectValid(p) and hasattr(p, "isVisible") and p.isVisible():
                visibleOthers.append((other, p))
            else:
                hiddenOthers.append(other)

        # 1) 优先回收不可见/隐藏列表的全部缓存
        hiddenOthers.sort(key=lambda d: -d._cardCacheBytes)
        for other in hiddenOthers:
            while other._cardPixmapCache and total + neededBytes > globalCap:
                _, entry = other._cardPixmapCache.popitem(last=False)
                freed = entry[1]
                other._cardCacheBytes = max(0, other._cardCacheBytes - freed)
                total = max(0, total - freed)
            if total + neededBytes <= globalCap:
                return

        # 2) 对同样处于可见状态的其他列表，优先回收过期版本与已离开悬停图，再回收已离屏条目，不淘汰其在屏有效卡片
        visibleOthers.sort(key=lambda pair: -pair[0]._cardCacheBytes)
        for other, otherOwner in visibleOthers:
            if not _isQtObjectValid(other) or not _isQtObjectValid(otherOwner):
                other.ClearCardCache()
                self._activeDelegates.discard(other)
                continue
            otherVp = otherOwner.viewport() if hasattr(otherOwner, "viewport") else None
            otherVpRect = otherVp.rect() if (otherVp is not None and _isQtObjectValid(otherVp)) else None
            otherHoveredRow = getattr(otherOwner, "_hoveredRow", -1)
            staleKeys = []
            inactiveHoverKeys = []
            offscreenKeys = []
            for k, entry in other._cardPixmapCache.items():
                oldUid, oldVer = k[0], k[1]
                oldDpr = k[4]
                oldIsHover = bool(k[6])
                oldRow = entry[3]
                if other._IsEntryStale(otherOwner, oldRow, oldUid, oldVer, cachedDpr=oldDpr):
                    staleKeys.append((k, entry[1]))
                elif oldIsHover and oldRow != otherHoveredRow:
                    inactiveHoverKeys.append((k, entry[1]))
                elif not other._IsRowVisible(otherOwner, otherVpRect, oldRow, oldUid, oldVer):
                    offscreenKeys.append((k, entry[1]))
            for ek, freed in staleKeys + inactiveHoverKeys + offscreenKeys:
                if total + neededBytes <= globalCap:
                    return
                if other._cardPixmapCache.pop(ek, None) is not None:
                    other._cardCacheBytes = max(0, other._cardCacheBytes - freed)
                    total = max(0, total - freed)

    def _IsEntryStale(self, owner, row: int, uid: int, version: int, cachedDpr: float = None) -> bool:
        """判断缓存条目是否已明确过期（卡片版本递增、DPR 失效、被隐藏或对应行已变更）。"""
        if owner is None or row < 0:
            return False
        try:
            if cachedDpr is not None and hasattr(owner, "viewport"):
                vp = owner.viewport()
                if vp is not None and _isQtObjectValid(vp):
                    vpDpr = round(max(1.0, float(vp.devicePixelRatioF() or 1.0)), 3)
                    if abs(float(cachedDpr) - vpDpr) > 1e-3:
                        return True
            model = owner.model()
            if model is None or row >= model.rowCount():
                return True
            if hasattr(owner, "item"):
                item = owner.item(row)
                if item is not None and item.isHidden():
                    return True
            idx = model.index(row, 0)
            if not idx.isValid():
                return True
            card = idx.data(COMIC_CARD_ROLE)
            if isinstance(card, ComicCardData):
                return card._uid != uid or card._cacheVersion != version
            return False
        except Exception:
            return False

    def _IsRowVisible(
        self,
        owner,
        vpRect: QRect,
        row: int,
        uid: int = None,
        version: int = None,
    ) -> bool:
        if owner is None or vpRect is None or row < 0:
            return False
        try:
            model = owner.model()
            if model is None or row >= model.rowCount():
                return False
            if hasattr(owner, "item"):
                item = owner.item(row)
                if item is not None and item.isHidden():
                    return False
            idx = model.index(row, 0)
            if not idx.isValid():
                return False
            if uid is not None or version is not None:
                card = idx.data(COMIC_CARD_ROLE)
                if isinstance(card, ComicCardData):
                    if uid is not None and card._uid != uid:
                        return False
                    if version is not None and card._cacheVersion != version:
                        return False
            return vpRect.intersects(owner.visualRect(idx))
        except Exception:
            return False

    def _TryMakeRoomForCard(
        self,
        estBytes: int,
        budget: int,
        cardUid: int,
        cardVersion: int,
        paintPass: int,
        owner,
        vpRect,
    ) -> bool:
        """在预算与全局上限内尝试腾出空间。

        严禁淘汰本轮已绘制或仍在视口内可见的有效卡片；若预算无法同时容纳全部可见卡片，
        返回 False 让超出部分直接绘制，彻底避免大窗口顺序扫描引起的 LRU 反复淘汰抖动。
        """
        if estBytes > budget or estBytes > self._GLOBAL_CACHE_MAX_BYTES:
            return False

        self._EvictOtherDelegates(estBytes)
        budget = min(budget, self._CARD_CACHE_MAX_BYTES - self.rowCache.bytes)
        cache = self._cardPixmapCache
        globalCap = self._GLOBAL_CACHE_MAX_BYTES
        totalGlobal = self._TotalGlobalCacheBytes()

        if (
            len(cache) < self._CARD_CACHE_MAX
            and self._cardCacheBytes + estBytes <= budget
            and totalGlobal + estBytes <= globalCap
        ):
            return True

        # 分优先级收集可安全淘汰的条目：
        # 1) 明确过期版本（包括版本递增、隐藏或删除），立即释放
        # 2) 鼠标已离开的悬停图（非本轮绘制且非当前悬停行），优先让位给新露出的可见卡片
        # 3) 已滚出视口且非本轮绘制的有效卡片
        # 4) 备用状态（同一张卡同版本的其他绘制态，或当前悬停行的非悬停备用图），仅在仍不足时回收
        staleCandidates = []
        inactiveHoverCandidates = []
        offscreenCandidates = []
        spareStateCandidates = []
        hoveredRow = getattr(owner, "_hoveredRow", -1) if owner is not None else -1
        for k, entry in cache.items():
            oldUid, oldVer = k[0], k[1]
            oldDpr = k[4]
            oldIsHover = bool(k[6])
            oldBytes, oldPass, oldRow = entry[1], entry[2], entry[3]
            if (oldUid == cardUid and oldVer != cardVersion) or self._IsEntryStale(
                owner, oldRow, oldUid, oldVer, cachedDpr=oldDpr
            ):
                staleCandidates.append((k, oldBytes))
            elif paintPass > 0 and oldPass == paintPass:
                continue
            elif oldIsHover and oldRow != hoveredRow:
                inactiveHoverCandidates.append((k, oldBytes))
            elif oldUid == cardUid:
                spareStateCandidates.append((k, oldBytes))
            elif not self._IsRowVisible(owner, vpRect, oldRow, oldUid, oldVer):
                offscreenCandidates.append((k, oldBytes))
            elif (not oldIsHover) and oldRow == hoveredRow:
                spareStateCandidates.append((k, oldBytes))

        if staleCandidates:
            for ek, eb in staleCandidates:
                if cache.pop(ek, None) is not None:
                    self._cardCacheBytes = max(0, self._cardCacheBytes - eb)
                    totalGlobal = max(0, totalGlobal - eb)
            if (
                len(cache) < self._CARD_CACHE_MAX
                and self._cardCacheBytes + estBytes <= budget
                and totalGlobal + estBytes <= globalCap
            ):
                return True

        toEvict = []
        freedBytes = 0
        for ek, eb in inactiveHoverCandidates + offscreenCandidates + spareStateCandidates:
            toEvict.append((ek, eb))
            freedBytes += eb
            if (
                (len(cache) - len(toEvict)) < self._CARD_CACHE_MAX
                and (self._cardCacheBytes - freedBytes + estBytes) <= budget
                and (totalGlobal - freedBytes + estBytes) <= globalCap
            ):
                for key, size in toEvict:
                    if cache.pop(key, None) is not None:
                        self._cardCacheBytes = max(0, self._cardCacheBytes - size)
                return True
        return False

    @classmethod
    def ResetThemeCache(cls) -> None:
        cls._selectPixmapCache.clear()
        cls._themeGeneration += 1
        cls._paletteCache = None
        cls._metaFmCache = None
        ComicCardData.ResetFontCache()

    @classmethod
    def _GetMetaFontMetrics(cls) -> QFontMetrics:
        if cls._metaFmCache is None:
            cls._metaFmCache = QFontMetrics(ComicCardData.GetMetaFont())
        return cls._metaFmCache

    @classmethod
    def _GetPalette(cls):
        isDark = Setting.ThemeIndex.autoValue == 1
        if cls._paletteCache is not None and cls._paletteCache[0] == isDark:
            return cls._paletteCache[1]

        if isDark:
            pal = {
                "bg_base": QColor("#181A1F"),
                "bg_surface": QColor("#22252D"),
                "border_strong": QColor("#3D4452"),
                "text": QColor("#E8ECF2"),
                "text_muted": QColor("#94A3B8"),
                "placeholder_bg": QColor("#22252D"),
                "placeholder_text": QColor("#94A3B8"),
            }
        else:
            pal = {
                "bg_base": QColor("#F8F9FB"),
                "bg_surface": QColor("#FFFFFF"),
                "border_strong": QColor("#CBD5E1"),
                "text": QColor("#1E293B"),
                "text_muted": QColor("#64748B"),
                "placeholder_bg": QColor("#EEF1F5"),
                "placeholder_text": QColor("#64748B"),
            }
        cls._paletteCache = (isDark, pal)
        return pal

    @classmethod
    def _GetSelectPixmap(cls, dpr: float) -> QPixmap:
        from qt_owner import QtOwner

        try:
            color = QtOwner().GetThemeColorList(0)
        except Exception:
            color = "#F45B93"
        key = (color, round(dpr, 2))
        cached = cls._selectPixmapCache.get(key)
        if cached is not None:
            return cached

        size = 22
        phys = max(1, int(round(size * dpr)))
        img = QImage(phys, phys, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(Qt.GlobalColor.transparent)
        img.setDevicePixelRatio(dpr)
        renderer = QSvgRenderer(_SELECT_SVG_TEMPLATE.format(color=color).encode())
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        renderer.render(p, QRectF(0.0, 0.0, float(size), float(size)))
        p.end()
        pm = QPixmap.fromImage(img)
        pm.setDevicePixelRatio(dpr)
        cls._selectPixmapCache[key] = pm
        return pm

    @classmethod
    def _GetShieldPixmap(cls, coverW: int, coverH: int, dpr: float):
        key = (coverW, coverH, round(dpr, 2))
        cached = cls._shieldPixmapCache.get(key)
        if cached is not None:
            return cached

        from qt_owner import QtOwner

        shieldImg = QtOwner().globalShieldImage
        if shieldImg is None or shieldImg.isNull():
            return None, 0, 0, 0, 0
        scaled = shieldImg.scaled(
            int(round(coverW * dpr)),
            int(round(coverH * dpr)),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        scaled.setDevicePixelRatio(dpr)
        baked = BakeRoundedCoverPixmap(scaled, coverW, coverH, _COVER_CORNER_RADIUS)
        cls._shieldPixmapCache[key] = baked
        return baked

    @classmethod
    def _GetNewPixmap(cls, dpr: float) -> QPixmap:
        key = round(dpr, 2)
        cached = cls._newPixmapCache.get(key)
        if cached is not None:
            return cached
        from qt_owner import QtOwner

        icon = QtOwner().globalNewIcon
        pm = icon.pixmap(QSize(_CATEGORY_ICON_SIZE, _CATEGORY_ICON_SIZE), dpr) if icon and not icon.isNull() else QPixmap()
        cls._newPixmapCache[key] = pm
        return pm

    @classmethod
    def _GetStarPixmap(cls, dpr: float) -> QPixmap:
        key = round(dpr, 2)
        cached = cls._starPixmapCache.get(key)
        if cached is not None:
            return cached
        from qt_owner import QtOwner

        icon = QtOwner().globalStarIcon
        pm = icon.pixmap(QSize(_STAR_ICON_SIZE, _STAR_ICON_SIZE), dpr) if icon and not icon.isNull() else QPixmap()
        cls._starPixmapCache[key] = pm
        return pm

    def sizeHint(self, option, index) -> QSize:
        card = index.data(COMIC_CARD_ROLE)
        if isinstance(card, ComicCardData):
            return card.sizeHint()
        return super().sizeHint(option, index)

    @staticmethod
    def NormalCardKey(card, width, height):
        return ComicItemDelegate._BuildCardKey(
            card, width, height, 2.0, Setting.ThemeIndex.autoValue == 1, False
        )

    @staticmethod
    def _BuildCardKey(card: ComicCardData, rectW: int, rectH: int, dprKey: float, isDark: bool, isHover: bool):
        pm = card._roundedPixmap
        pmKey = pm.cacheKey() if (pm is not None and not pm.isNull()) else 0
        return (
            card._uid,
            card._cacheVersion,
            rectW,
            rectH,
            dprKey,
            isDark,
            isHover,
            card.isSelect,
            card.isShiled,
            pmKey,
            card._drawOffsetX,
            card._drawOffsetY,
            card.picText,
            card.showToolButton,
            card.categoryVisible,
            card.categoryText,
            card.starVisible,
            card.starText,
            card.timeVisible,
            card.timeText,
            card.titleVisible,
            card.titleRichHtml,
        )

    @staticmethod
    def _ComputeSnapDelta(rect: QRect, dpr: float, hasVBar: bool, scrollVal: int, subOffset: float):
        if dpr > 1.0 + 1e-6 or abs(subOffset) > 1e-9:
            snapDx = math.floor(rect.x() * dpr + 0.5) / dpr - rect.x()
            if hasVBar:
                contentPhysY = math.floor((rect.y() + scrollVal) * dpr + 0.5)
                scrollPhysY = -math.floor(-(scrollVal + subOffset) * dpr + 0.5)
                snapDy = (contentPhysY - scrollPhysY) / dpr - rect.y()
            else:
                snapDy = math.floor((rect.y() - subOffset) * dpr + 0.5) / dpr - rect.y()
            return snapDx, snapDy
        return 0.0, 0.0

    def BeginPaintPass(self, owner, vp, eventRegion: QRegion, paintPass: int) -> QRegion:
        """单帧绘制预处理：清理过期主题/DPR 缓存，识别当前脏区中已命中的不透明缓存卡片，
        返回剔除不透明卡片内区后的背景填充区域，避免大窗口整视口先填背景再被卡片全量覆盖。"""
        self._activePassId = paintPass
        self._activePassVp = vp
        hits = self._passCacheHits
        hits.clear()

        if self._cardCacheThemeGen != ComicItemDelegate._themeGeneration:
            self.ClearCardCache()
            self._cardCacheThemeGen = ComicItemDelegate._themeGeneration

        dpr = float(vp.devicePixelRatioF() or 1.0)
        if dpr <= 0:
            dpr = 1.0
        dprKey = round(dpr, 3)
        if self._hasForeignDprEntries or (self._lastViewportDpr > 0.0 and abs(self._lastViewportDpr - dprKey) > 1e-3):
            self.PurgeStaleDprCache(dprKey)
        else:
            self._lastViewportDpr = dprKey

        cache = self._cardPixmapCache
        if not cache or owner is None or eventRegion.isEmpty():
            return eventRegion

        eventRect = eventRegion.boundingRect()
        # 小步滚动只露出一条窄带。直接填这一条，再由委托按需取切片，
        # 省掉扫描整屏缓存、逐卡查询布局和构造背景差集的开销。
        if (self.rowCache.bytes and eventRect.width() == vp.width()
                and eventRect.height() <= vp.height() // 6):
            return eventRegion

        model = owner.model()
        if model is None:
            return eventRegion
        rowCount = model.rowCount()
        if rowCount <= 0:
            return eventRegion

        hasVBar = hasattr(owner, "vScrollBar") and owner.vScrollBar is not None
        subOffset = float(getattr(owner.vScrollBar, "subOffset", 0.0) or 0.0) if hasVBar else 0.0
        scrollVal = int(owner.vScrollBar.value()) if hasVBar else 0
        hoveredRow = int(getattr(owner, "_hoveredRow", -1))
        isDark = Setting.ThemeIndex.autoValue == 1
        bgRegion = QRegion(eventRegion)

        # 仅扫描缓存条目中记录的可见行（通常 20~60 项，O(cache)），兼容隐藏项与万级列表
        seenRows = set()
        for cachedKey, entry in cache.items():
            row = entry[3]
            if row < 0 or row >= rowCount or row in seenRows:
                continue
            seenRows.add(row)
            item = owner.item(row) if hasattr(owner, "item") else None
            if item is not None and item.isHidden():
                continue
            idx = model.index(row, 0)
            if not idx.isValid():
                continue
            vr = owner.visualRect(idx)
            if not vr.isValid() or not vr.intersects(eventRect):
                continue
            card = idx.data(COMIC_CARD_ROLE)
            if not isinstance(card, ComicCardData):
                continue
            isHover = (hoveredRow == row)
            cardKey = self._BuildCardKey(card, vr.width(), vr.height(), dprKey, isDark, isHover)
            hitEntry = cache.get(cardKey)
            if hitEntry is None:
                continue
            cached = hitEntry[0]
            if not isinstance(cached, RowTile) and cached.hasAlpha():
                continue
            snapDx, snapDy = self._ComputeSnapDelta(vr, dpr, hasVBar, scrollVal, subOffset)
            hits[row] = (vr, card._uid, card._cacheVersion, cardKey, cached, snapDx, snapDy)
            # 按实际绘制位置向内缩 1 个逻辑像素，保证任意分数 DPR / subOffset 下均严格位于不透明缓存内
            ol = math.ceil(vr.x() + snapDx) + 1
            ot = math.ceil(vr.y() + snapDy) + 1
            size = cached.source if isinstance(cached, RowTile) else cached
            or_ = math.floor(vr.x() + snapDx + size.width() / dpr) - 1
            ob = math.floor(vr.y() + snapDy + size.height() / dpr) - 1
            if or_ > ol and ob > ot:
                bgRegion -= QRegion(QRect(ol, ot, or_ - ol, ob - ot))
        return bgRegion

    def PaintCachedRows(self, owner, vp, painter, region):
        if not self.rowCache.eligible(owner, vp):
            return
        if region.rectCount() == 1 and region.boundingRect() == vp.rect():
            self._drawnRows = self.rowCache.draw(painter, self._passCacheHits)
        self.rowCache.schedule(owner, vp)

    def EndPaintPass(self) -> None:
        self._activePassId = -1
        self._activePassVp = None
        self._passCacheHits.clear()
        self._drawnRows.clear()

    @staticmethod
    def ScheduleCover(owner, index, card):
        if (
            not card.isShiled
            and card.url
            and not card.isLoadPicture
            and config.IsLoadingPicture
            and owner is not None
            and hasattr(owner, "_ScheduleLazyLoad")
        ):
            card.isLoadPicture = True
            owner._ScheduleLazyLoad(index)

    def paint(self, painter: QPainter, option, index) -> None:
        card = index.data(COMIC_CARD_ROLE)
        if not isinstance(card, ComicCardData):
            super().paint(painter, option, index)
            return

        owner = self.parent()
        self.ScheduleCover(owner, index, card)
        if card.picData and not card.isShiled and painter.device() is self._activePassVp:
            current = card._coverDpr
            if not current and card._roundedPixmap is not None:
                current = card._roundedPixmap.devicePixelRatio()
            if current and abs(current - self._lastViewportDpr) > 1e-3:
                owner._ScheduleCoverRefresh(index, card)

        rect = option.rect
        if rect.width() <= 0 or rect.height() <= 0:
            return

        # 热路径：命中本帧 BeginPaintPass 预检的不透明视口卡片缓存时直接拷屏，免去逐卡重复构键与状态查询
        dev = painter.device()
        if owner is not None and dev is self._activePassVp and self._activePassId == int(getattr(owner, "_paintPassId", -2)):
            row = index.row()
            hit = self._passCacheHits.get(row)
            if hit is not None and hit[0] == rect and hit[1] == card._uid and hit[2] == card._cacheVersion:
                cardKey = hit[3]
                cache = self._cardPixmapCache
                entry = cache.get(cardKey)
                if entry is not None:
                    cached = entry[0]
                    paintPass = self._activePassId
                    if entry[2] != paintPass or entry[3] != row:
                        cache[cardKey] = (cached, entry[1], paintPass, row, card._uid)
                    cache.move_to_end(cardKey)
                    if row not in self._drawnRows:
                        draw_card(painter, QPointF(rect.x() + hit[5], rect.y() + hit[6]), cached)
                    return

        pal = self._GetPalette()
        dpr = dev.devicePixelRatioF() if dev is not None else 1.0
        if dpr <= 0:
            dpr = 1.0

        subOffset = 0.0
        scrollVal = 0
        hasVBar = owner is not None and hasattr(owner, "vScrollBar") and owner.vScrollBar is not None
        if hasVBar:
            subOffset = float(getattr(owner.vScrollBar, "subOffset", 0.0) or 0.0)
            scrollVal = int(owner.vScrollBar.value())
        snapDx, snapDy = self._ComputeSnapDelta(rect, dpr, hasVBar, scrollVal, subOffset)

        if owner is not None and hasattr(owner, "_hoveredRow"):
            # 维护 _hoveredRow 的列表以该状态作为唯一悬停来源，避免滚动跨行后 Qt 旧 State_MouseOver
            # 与新 _hoveredRow 同时生效导致两张卡片双重悬停高亮。
            isHover = (owner._hoveredRow == index.row())
        else:
            isHover = bool(option.state & QStyle.StateFlag.State_MouseOver)

        # 整卡不透明物理像素缓存：高 DPI 整视口重绘时退化为单次 1:1 RGB32 位图拷贝，
        # 避免每帧重复进行圆角封面 Alpha 混合、省略文本排版与富文本光栅化。
        isDark = Setting.ThemeIndex.autoValue == 1
        dprKey = round(dpr, 3)
        cardKey = self._BuildCardKey(card, rect.width(), rect.height(), dprKey, isDark, isHover)
        if self._cardCacheThemeGen != ComicItemDelegate._themeGeneration:
            self.ClearCardCache()
            self._cardCacheThemeGen = ComicItemDelegate._themeGeneration
        vp = owner.viewport() if (owner is not None and hasattr(owner, "viewport")) else None
        vpValid = vp is not None and _isQtObjectValid(vp)
        vpDpr = float(vp.devicePixelRatioF() or 1.0) if vpValid else dpr
        if vpDpr <= 0:
            vpDpr = 1.0
        vpDprKey = round(vpDpr, 3)
        isViewportPaint = (not vpValid) or (dev is vp) or (abs(dprKey - vpDprKey) <= 1e-3)
        cache = self._cardPixmapCache
        if isViewportPaint:
            if self._hasForeignDprEntries or (self._lastViewportDpr > 0.0 and abs(self._lastViewportDpr - dprKey) > 1e-3):
                self.PurgeStaleDprCache(dprKey)
            else:
                self._lastViewportDpr = dprKey
        else:
            # 离屏导出/截图使用不同于当前视口的 DPR 时，若屏幕缓存已有视口 DPR 条目，直接绘制而不污染或清空屏幕缓存
            if any(abs(float(k[4]) - vpDprKey) <= 1e-3 for k in cache):
                painter.save()
                if abs(snapDx) > 1e-9 or abs(snapDy) > 1e-9:
                    painter.translate(snapDx, snapDy)
                self._RenderCardContent(painter, rect, card, pal, dpr, isHover)
                painter.restore()
                return

        paintPass = int(getattr(owner, "_paintPassId", 0)) if owner is not None else 0
        vpRect = vp.rect() if vpValid else None
        row = index.row()
        entry = cache.get(cardKey)
        if entry is not None:
            cached = entry[0]
            if entry[2] != paintPass or entry[3] != row:
                cache[cardKey] = (cached, entry[1], paintPass, row, card._uid)
            cache.move_to_end(cardKey)
            draw_card(painter, QPointF(rect.x() + snapDx, rect.y() + snapDy), cached)
            return

        physW = max(1, int(round(rect.width() * dpr)))
        physH = max(1, int(round(rect.height() * dpr)))
        estBytes = physW * physH * 4
        budget = self._EffectiveCacheBudget(owner, dpr)
        # 超大视口第一次整画时避免单卡填满硬上限，使首段合成永远无法启动。
        if (dprKey == 2.0 and vpValid and not self.rowCache.bytes and self.rowCache.eligible(owner, vp)
                and "_CARD_CACHE_MAX_BYTES" not in self.__dict__):
            cols = vp.width() // rect.width()
            if cols >= 2:
                reserve = self.rowCache.blockSize(cols, rect.height(), vp.height(),
                                                   self._CARD_CACHE_MAX_BYTES // estBytes)
                budget = min(budget, self._CARD_CACHE_MAX_BYTES - reserve * estBytes)
        # 防御性清理同一卡片的过期版本，避免版本未经过 owner.itemDelegate() 时占用缓存空间
        self.PurgeCardCacheVersions(card._uid, card._cacheVersion)
        if not self._TryMakeRoomForCard(estBytes, budget, card._uid, card._cacheVersion, paintPass, owner, vpRect):
            # 可见卡片总大小超出当前预算：保留已缓存的连续可见卡片，超出部分直接绘制，避免 LRU 抖动淘汰
            painter.save()
            if abs(snapDx) > 1e-9 or abs(snapDy) > 1e-9:
                painter.translate(snapDx, snapDy)
            self._RenderCardContent(painter, rect, card, pal, dpr, isHover)
            painter.restore()
            return

        cached = QPixmap(physW, physH)
        cached.fill(pal["bg_base"])
        cached.setDevicePixelRatio(dpr)
        cardPainter = QPainter(cached)
        self._RenderCardContent(
            cardPainter,
            QRect(0, 0, rect.width(), rect.height()),
            card,
            pal,
            dpr,
            isHover,
        )
        cardPainter.end()
        actualBytes = physW * physH * max(1, cached.depth() // 8)
        cache[cardKey] = (cached, actualBytes, paintPass, row, card._uid)
        self._cardCacheBytes += actualBytes
        if not isViewportPaint:
            self._hasForeignDprEntries = True
        painter.drawPixmap(QPointF(rect.x() + snapDx, rect.y() + snapDy), cached)

    def _RenderCardContent(self, painter: QPainter, rect: QRect, card: ComicCardData, pal, dpr: float, isHover: bool):
        # 1. Hover card container
        if isHover:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            cardRect = QRectF(rect.x() + 0.5, rect.y() + 0.5, rect.width() - 1.0, rect.height() - 1.0)
            painter.setBrush(pal["bg_surface"])
            painter.setPen(QPen(pal["border_strong"], 1.0))
            painter.drawRoundedRect(cardRect, _CARD_CORNER_RADIUS, _CARD_CORNER_RADIUS)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)

        contentX = rect.x() + _CARD_MARGIN
        contentW = max(1, rect.width() - _CARD_MARGIN * 2)
        y = rect.y() + _CARD_MARGIN

        # 2. Cover area
        coverX = contentX + (contentW - card.coverW) // 2
        coverY = y
        drawnCover = False

        if card.isShiled:
            pm, ox, oy, _, _ = self._GetShieldPixmap(card.coverW, card.coverH, dpr)
            if pm is not None and not pm.isNull():
                drawPos = QPointF(
                    rect.x() + math.floor((coverX - rect.x() + ox) * dpr + 0.5) / dpr,
                    rect.y() + math.floor((coverY - rect.y() + oy) * dpr + 0.5) / dpr,
                )
                painter.drawPixmap(drawPos, pm)
                drawnCover = True
        elif card._roundedPixmap is not None and not card._roundedPixmap.isNull():
            # 基于卡片局部偏移对齐到物理像素网格（配合整卡 painter.translate），
            # 封面与文字/边框的物理间距在任意滚动位置恒定不变，彻底消除相对跳动。
            drawX = rect.x() + math.floor((coverX - rect.x() + card._drawOffsetX) * dpr + 0.5) / dpr
            drawY = rect.y() + math.floor((coverY - rect.y() + card._drawOffsetY) * dpr + 0.5) / dpr
            drawPos = QPointF(drawX, drawY)
            if card.isSelect is not None:
                painter.save()
                painter.setOpacity(0.55)
                painter.drawPixmap(drawPos, card._roundedPixmap)
                painter.restore()
            else:
                painter.drawPixmap(drawPos, card._roundedPixmap)

            if card.isSelect:
                selectPm = self._GetSelectPixmap(dpr)
                sx = rect.x() + math.floor((drawX - rect.x() + card._drawW - 22 - 8) * dpr + 0.5) / dpr
                sy = rect.y() + math.floor((drawY - rect.y() + 8) * dpr + 0.5) / dpr
                painter.drawPixmap(QPointF(sx, sy), selectPm)
            drawnCover = True

        if not drawnCover:
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            coverRectF = QRectF(float(coverX), float(coverY), float(card.coverW), float(card.coverH))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(pal["placeholder_bg"])
            painter.drawRoundedRect(coverRectF, _COVER_CORNER_RADIUS, _COVER_CORNER_RADIUS)
            if card.picText:
                painter.setPen(pal["placeholder_text"])
                painter.setFont(card.GetMetaFont())
                painter.drawText(
                    QRect(coverX + 6, coverY + 6, max(1, card.coverW - 12), max(1, card.coverH - 12)),
                    Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                    card.picText,
                )
            painter.restore()

        y += card.coverH

        metaFont = card.GetMetaFont()
        metaFm = self._GetMetaFontMetrics()

        # 3. Category / NEW badge row
        if not card.isCategory and (card.showToolButton or card.categoryVisible):
            y += _CARD_SPACING + _CATEGORY_TOP_MARGIN
            rowX = contentX
            availW = contentW
            if card.showToolButton:
                newPm = self._GetNewPixmap(dpr)
                if not newPm.isNull():
                    iconY = y + (_META_ROW_HEIGHT - _CATEGORY_ICON_SIZE) // 2
                    nx = rect.x() + math.floor((rowX - rect.x()) * dpr + 0.5) / dpr
                    ny = rect.y() + math.floor((iconY - rect.y()) * dpr + 0.5) / dpr
                    painter.drawPixmap(QPointF(nx, ny), newPm)
                rowX += _CATEGORY_ICON_SIZE + _CATEGORY_ICON_GAP
                availW = max(0, availW - (_CATEGORY_ICON_SIZE + _CATEGORY_ICON_GAP))
            if card.categoryVisible and card.categoryText and availW > 0:
                painter.setFont(metaFont)
                painter.setPen(pal["text_muted"])
                elided = metaFm.elidedText(card.categoryText, Qt.TextElideMode.ElideRight, availW)
                painter.drawText(
                    QRect(rowX, y, availW, _META_ROW_HEIGHT),
                    Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                    elided,
                )
            y += _META_ROW_HEIGHT

        # 4. Star likes & update time row
        if not card.isCategory and (card.starVisible or card.timeVisible):
            y += _CARD_SPACING
            painter.setFont(metaFont)
            painter.setPen(pal["text_muted"])
            if card.starVisible:
                starMaxW = int(contentW * 0.45)
                starPm = self._GetStarPixmap(dpr)
                sx = contentX
                if not starPm.isNull():
                    iconY = y + (_META_ROW_HEIGHT - _STAR_ICON_SIZE) // 2
                    stx = rect.x() + math.floor((sx - rect.x()) * dpr + 0.5) / dpr
                    sty = rect.y() + math.floor((iconY - rect.y()) * dpr + 0.5) / dpr
                    painter.drawPixmap(QPointF(stx, sty), starPm)
                    sx += _STAR_ICON_SIZE + _STAR_TEXT_GAP
                    textW = max(0, starMaxW - (_STAR_ICON_SIZE + _STAR_TEXT_GAP))
                else:
                    textW = starMaxW
                if card.starText and textW > 0:
                    elidedStar = metaFm.elidedText(card.starText, Qt.TextElideMode.ElideRight, textW)
                    painter.drawText(
                        QRect(sx, y, textW, _META_ROW_HEIGHT),
                        Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                        elidedStar,
                    )

            if card.timeVisible and card.timeText:
                timeMaxW = int(contentW * 0.55)
                elidedTime = metaFm.elidedText(card.timeText, Qt.TextElideMode.ElideRight, timeMaxW)
                painter.drawText(
                    QRect(contentX + contentW - timeMaxW, y, timeMaxW, _META_ROW_HEIGHT),
                    Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                    elidedTime,
                )
            y += _META_ROW_HEIGHT

        # 5. Title
        if card.titleVisible and card.titleRichHtml:
            y += _CARD_SPACING
            st = card._BuildStaticText()
            painter.setFont(card.GetTitleFont())
            painter.setPen(pal["text"])
            painter.save()
            painter.setClipRect(QRect(contentX, y, contentW, max(1, rect.bottom() - y + 1)))
            painter.drawStaticText(QPoint(contentX, y), st)
            painter.restore()

    def helpEvent(self, event, view, option, index) -> bool:
        if event is not None and event.type() == QEvent.Type.ToolTip:
            card = index.data(COMIC_CARD_ROLE)
            if isinstance(card, ComicCardData) and card.categoryToolTip:
                QToolTip.showText(event.globalPos(), card.categoryToolTip, view)
                return True
            QToolTip.hideText()
            return True
        return super().helpEvent(event, view, option, index)
