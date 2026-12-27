import html
import math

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
    QStaticText,
    QTextOption,
)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication, QStyle, QStyledItemDelegate, QToolTip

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

    def __init__(self, isCategory: bool = False, isShiled: bool = False, ownerList=None):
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
        if layoutChanged:
            self._cachedSizeHint = None
        owner = self._ownerList
        item = self._item
        if owner is not None and item is not None:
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
    _paletteCache = None
    _metaFmCache = None

    @classmethod
    def ResetThemeCache(cls) -> None:
        cls._selectPixmapCache.clear()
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

    def paint(self, painter: QPainter, option, index) -> None:
        card = index.data(COMIC_CARD_ROLE)
        if not isinstance(card, ComicCardData):
            super().paint(painter, option, index)
            return

        owner = self.parent()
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

        pal = self._GetPalette()
        rect = option.rect
        dpr = painter.device().devicePixelRatioF() if painter.device() is not None else 1.0
        if dpr <= 0:
            dpr = 1.0

        painter.save()

        # 1. Hover card container
        isHover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        if not isHover and owner is not None and getattr(owner, "_hoveredRow", -1) == index.row():
            isHover = True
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
                    math.floor((coverX + ox) * dpr + 0.5) / dpr,
                    math.floor((coverY + oy) * dpr + 0.5) / dpr,
                )
                painter.drawPixmap(drawPos, pm)
                drawnCover = True
        elif card._roundedPixmap is not None and not card._roundedPixmap.isNull():
            # Align to Qt's qRound (half-away-from-zero) physical pixel grid so covers
            # stay locked to card/text coordinates without banker's-rounding +-1px jiggle
            drawX = math.floor((coverX + card._drawOffsetX) * dpr + 0.5) / dpr
            drawY = math.floor((coverY + card._drawOffsetY) * dpr + 0.5) / dpr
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
                sx = math.floor((drawX + card._drawW - 22 - 8) * dpr + 0.5) / dpr
                sy = math.floor((drawY + 8) * dpr + 0.5) / dpr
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
                    painter.drawPixmap(rowX, iconY, newPm)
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
                    painter.drawPixmap(sx, iconY, starPm)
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
