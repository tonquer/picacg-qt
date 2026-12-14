import re

from PySide6 import QtGui, QtWidgets
from PySide6.QtCore import QEvent, QSize, Qt, Signal
from PySide6.QtGui import QFont, QIcon, QPixmap, QTextDocument, QTextOption

from component.label.head_label import HeadLabel
from config import config
from qt_owner import QtOwner
from tools.str import Str
from tools.tool import ToolUtil


def MeasureLabelHeight(label: QtWidgets.QLabel, width: int) -> int:
    text = label.text() or ""
    if not text:
        return 0
    width = max(120, int(width))
    prevMinH = label.minimumHeight()
    if prevMinH > 0:
        label.setMinimumHeight(0)
    try:
        hfw = label.heightForWidth(width) if label.hasHeightForWidth() else 0
    finally:
        if prevMinH > 0:
            label.setMinimumHeight(prevMinH)

    doc = QTextDocument()
    doc.setDefaultFont(label.font())
    doc.setDocumentMargin(0)
    opt = QTextOption()
    opt.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
    doc.setDefaultTextOption(opt)
    if label.textFormat() == Qt.TextFormat.PlainText:
        doc.setPlainText(text)
    elif label.textFormat() == Qt.TextFormat.RichText or QtGui.Qt.mightBeRichText(text):
        doc.setHtml(text)
    else:
        doc.setPlainText(text)
    doc.setTextWidth(float(width))
    docH = int(round(doc.size().height()))
    # Emoji glyphs / HiDPI line metrics can exceed standard ascent slightly; keep a small buffer.
    return max(hfw, docH, label.fontMetrics().lineSpacing()) + 8


class SubCommentRowWidget(QtWidgets.QFrame):
    PicLoad = Signal(object)
    LikeClicked = Signal(str)

    AVATAR_SIZE = 44

    def __init__(self, info: dict, floor, parent=None):
        super().__init__(parent)
        self.setObjectName("subCommentItem")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFocusPolicy(Qt.NoFocus)

        user = info.get("_user") or {}
        uid = user.get("_id", "")
        name = user.get("name", "")
        avatar = user.get("avatar") or {}
        title = user.get("title", "")
        level = user.get("level", 1)
        character = user.get("character", "")
        slogan = user.get("slogan", "")

        content = info.get("content") or info.get("description") or ""
        createdTime = info.get("created_at", "")
        commentId = info.get("_id", "") or info.get("url", "")
        likesCount = info.get("likesCount", 0)

        if not avatar:
            url = ""
            path = ""
        elif isinstance(avatar, str):
            url = avatar
            path = ""
        else:
            url = avatar.get("fileServer", "")
            path = avatar.get("path", "")

        self.id = commentId
        self.url = ToolUtil.GetRealUrl(url, path)
        self.path = ToolUtil.GetRealPath(uid, "user")
        self.character = character
        self.pictureData = None
        self.headData = None
        self.isLoadPicture = False
        self.isLiked = bool(info.get("isLiked"))

        self.setToolTip(slogan)

        rootLayout = QtWidgets.QHBoxLayout(self)
        rootLayout.setContentsMargins(0, 6, 0, 8)
        rootLayout.setSpacing(10)

        # Left column: compact avatar pinned to top
        leftCol = QtWidgets.QVBoxLayout()
        leftCol.setContentsMargins(0, 2, 0, 0)
        leftCol.setSpacing(0)

        self.picIcon = HeadLabel(self)
        self.picIcon.setObjectName("subPicIcon")
        self.picIcon.setFixedSize(self.AVATAR_SIZE, self.AVATAR_SIZE)
        self.picIcon.setAlignment(Qt.AlignCenter)
        self.picIcon.setCursor(Qt.PointingHandCursor)
        self.picIcon.setScaledContents(True)
        self.picIcon.SetPicture(QtOwner().globalPlaceholderImage)
        self.picIcon.installEventFilter(self)
        leftCol.addWidget(self.picIcon, 0, Qt.AlignTop | Qt.AlignHCenter)
        leftCol.addStretch(1)
        rootLayout.addLayout(leftCol)

        # Right column: meta + body + actions
        rightCol = QtWidgets.QVBoxLayout()
        rightCol.setContentsMargins(0, 0, 0, 0)
        rightCol.setSpacing(4)

        metaRow = QtWidgets.QHBoxLayout()
        metaRow.setContentsMargins(0, 0, 0, 0)
        metaRow.setSpacing(6)

        metaFont = QFont()
        metaFont.setPointSize(10)

        self.nameLabel = QtWidgets.QLabel(name, self)
        self.nameLabel.setObjectName("subNameLabel")
        self.nameLabel.setFont(metaFont)
        self.nameLabel.setCursor(Qt.PointingHandCursor)
        self.nameLabel.setTextInteractionFlags(Qt.TextBrowserInteraction)
        self.nameLabel.installEventFilter(self)
        metaRow.addWidget(self.nameLabel)

        self.levelLabel = QtWidgets.QLabel(f" LV{level} ", self)
        self.levelLabel.setObjectName("subLevelLabel")
        self.levelLabel.setFont(metaFont)
        metaRow.addWidget(self.levelLabel)

        self.titleLabel = QtWidgets.QLabel(f" {title} " if title else "", self)
        self.titleLabel.setObjectName("subTitleLabel")
        self.titleLabel.setFont(metaFont)
        if not title:
            self.titleLabel.hide()
        metaRow.addWidget(self.titleLabel)

        metaRow.addStretch(1)

        floorText = f"{floor}{Str.GetStr(Str.Floor)}"
        dayStr = ToolUtil.GetUpdateStr(createdTime)
        metaText = f"{floorText} · {dayStr}" if dayStr else floorText
        self.metaLabel = QtWidgets.QLabel(metaText, self)
        self.metaLabel.setObjectName("subMetaLabel")
        self.metaLabel.setProperty("role", "muted")
        self.metaLabel.setFont(metaFont)
        metaRow.addWidget(self.metaLabel)

        rightCol.addLayout(metaRow)

        self.commentLabel = QtWidgets.QLabel(content, self)
        self.commentLabel.setObjectName("subCommentLabel")
        bodyFont = QFont()
        bodyFont.setPointSize(11)
        self.commentLabel.setFont(bodyFont)
        self.commentLabel.setWordWrap(True)
        self.commentLabel.setAlignment(Qt.AlignLeading | Qt.AlignLeft | Qt.AlignTop)
        self.commentLabel.setTextInteractionFlags(Qt.TextBrowserInteraction)
        sp = QtWidgets.QSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Preferred)
        sp.setHeightForWidth(True)
        self.commentLabel.setSizePolicy(sp)
        rightCol.addWidget(self.commentLabel)

        actionRow = QtWidgets.QHBoxLayout()
        actionRow.setContentsMargins(0, 0, 0, 0)
        actionRow.setSpacing(8)

        self.starButton = QtWidgets.QToolButton(self)
        self.starButton.setObjectName("subStarButton")
        self.starButton.setCursor(Qt.PointingHandCursor)
        self.starButton.setIcon(QtOwner().globalCommentLikeIcon)
        self.starButton.setIconSize(QSize(20, 20))
        self.starButton.setMinimumHeight(24)
        self.starButton.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.starButton.setText(f"({likesCount})")
        self.starButton.clicked.connect(self._OnLikeClicked)
        if self.isLiked:
            self._ApplyLikeVisual(True)
        if likesCount == "":
            self.starButton.hide()
        actionRow.addWidget(self.starButton)
        actionRow.addStretch(1)

        rightCol.addLayout(actionRow)
        rootLayout.addLayout(rightCol, 1)

        self._rootLayout = rootLayout

    def _OnLikeClicked(self):
        if self.id:
            self.LikeClicked.emit(self.id)

    def _ApplyLikeVisual(self, isLike: bool):
        if isLike:
            p = QPixmap(QtOwner().globalCommentLikedImage)
        else:
            p = QPixmap(QtOwner().globalCommentLikeImage)
        self.starButton.setIcon(QIcon(p.scaled(40, 40, Qt.KeepAspectRatio, Qt.SmoothTransformation)))
        self.starButton.setChecked(isLike)
        self.isLiked = isLike

    def SetLike(self, isLike: bool = True):
        nums = re.findall(r"\d+", self.starButton.text())
        if nums:
            num = int(nums[0]) + 1 if isLike else max(0, int(nums[0]) - 1)
            self.starButton.setText(f"({num})")
        self._ApplyLikeVisual(isLike)

    def SetPicture(self, data):
        self.pictureData = data
        self.picIcon.SetPicture(self.pictureData, self.headData)

    def SetPictureErr(self, status):
        self.picIcon.setText(Str.GetStr(status))

    def SetHeadData(self, data):
        self.headData = data
        self.picIcon.SetPicture(self.pictureData or QtOwner().globalPlaceholderImage, self.headData)

    def SetIsLast(self, isLast: bool):
        val = "true" if isLast else "false"
        if self.property("last") != val:
            self.setProperty("last", val)
            style = self.style()
            if style is not None:
                style.unpolish(self)
                style.polish(self)

    def UpdateContentWidth(self, availableWidth: int) -> int:
        margins = self._rootLayout.contentsMargins()
        spacing = max(0, self._rootLayout.spacing())
        textW = max(120, int(availableWidth) - self.AVATAR_SIZE - margins.left() - margins.right() - spacing - 6)
        commentH = MeasureLabelHeight(self.commentLabel, textW)
        self.commentLabel.setMinimumHeight(commentH)
        if self.layout() is not None:
            self.layout().invalidate()
            self.layout().activate()
        hint = self.layout().sizeHint() if self.layout() is not None else self.sizeHint()
        height = max(hint.height(), self.AVATAR_SIZE + margins.top() + margins.bottom() + 4)
        self.setMinimumHeight(height)
        return height

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.MouseButtonPress and event.button() == Qt.LeftButton:
            if obj == self.picIcon:
                if self.pictureData:
                    QtOwner().OpenWaifu2xTool(self.pictureData)
                return True
            if obj == self.nameLabel:
                QtOwner().OpenSearchByCreate(self.nameLabel.text())
                return True
        return super().eventFilter(obj, event)

    def paintEvent(self, event) -> None:
        if self.url and not self.isLoadPicture and config.IsLoadingPicture:
            self.isLoadPicture = True
            self.PicLoad.emit(self)
        super().paintEvent(event)


class SubCommentPanel(QtWidgets.QFrame):
    LoadMoreRequested = Signal()
    RefreshRequested = Signal()
    CollapseRequested = Signal()
    SendReplyRequested = Signal(str)
    LikeSubCommentRequested = Signal(str)
    AvatarLoadRequested = Signal(object)
    LayoutChanged = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("subCommentPanel")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Preferred)

        self.page = 0
        self.pages = 0
        self.total = 0
        self.isLoaded = False
        self.isLoading = False
        self.isSending = False
        self.rows: list[SubCommentRowWidget] = []

        self._mainLayout = QtWidgets.QVBoxLayout(self)
        self._mainLayout.setContentsMargins(12, 10, 12, 10)
        self._mainLayout.setSpacing(8)

        self._listContainer = QtWidgets.QWidget(self)
        self._listContainer.setObjectName("subCommentListContainer")
        self._listLayout = QtWidgets.QVBoxLayout(self._listContainer)
        self._listLayout.setContentsMargins(0, 0, 0, 0)
        self._listLayout.setSpacing(2)
        self._mainLayout.addWidget(self._listContainer)

        self.statusLabel = QtWidgets.QLabel(self)
        self.statusLabel.setObjectName("subCommentStatusLabel")
        self.statusLabel.setProperty("role", "muted")
        self.statusLabel.setWordWrap(True)
        self.statusLabel.hide()
        self._mainLayout.addWidget(self.statusLabel)

        # Footer row: load more + refresh + collapse
        self._footerLayout = QtWidgets.QHBoxLayout()
        self._footerLayout.setContentsMargins(0, 2, 0, 0)
        self._footerLayout.setSpacing(8)

        self.loadMoreButton = QtWidgets.QPushButton(self)
        self.loadMoreButton.setObjectName("subLoadMoreButton")
        self.loadMoreButton.setProperty("variant", "secondary")
        self.loadMoreButton.setCursor(Qt.PointingHandCursor)
        self.loadMoreButton.setMinimumHeight(28)
        self.loadMoreButton.clicked.connect(self._OnLoadMoreClicked)
        self.loadMoreButton.hide()
        self._footerLayout.addWidget(self.loadMoreButton)

        self._footerLayout.addStretch(1)

        self.refreshButton = QtWidgets.QPushButton(Str.GetStr(Str.SubCommentRefresh), self)
        self.refreshButton.setObjectName("subRefreshButton")
        self.refreshButton.setProperty("variant", "secondary")
        self.refreshButton.setCursor(Qt.PointingHandCursor)
        self.refreshButton.setMinimumHeight(28)
        self.refreshButton.clicked.connect(self._OnRefreshClicked)
        self._footerLayout.addWidget(self.refreshButton)

        self.collapseButton = QtWidgets.QPushButton(Str.GetStr(Str.SubCommentCollapse), self)
        self.collapseButton.setObjectName("subCollapseButton")
        self.collapseButton.setProperty("variant", "secondary")
        self.collapseButton.setCursor(Qt.PointingHandCursor)
        self.collapseButton.setMinimumHeight(28)
        self.collapseButton.clicked.connect(self.CollapseRequested.emit)
        self._footerLayout.addWidget(self.collapseButton)

        self._mainLayout.addLayout(self._footerLayout)

        # Inline reply bar
        self._replyLayout = QtWidgets.QHBoxLayout()
        self._replyLayout.setContentsMargins(0, 2, 0, 0)
        self._replyLayout.setSpacing(8)

        self.replyInput = QtWidgets.QLineEdit(self)
        self.replyInput.setObjectName("subReplyInput")
        self.replyInput.setPlaceholderText(Str.GetStr(Str.SubCommentReplyPlaceholder))
        self.replyInput.setMinimumHeight(32)
        self.replyInput.returnPressed.connect(self._OnSendReplyClicked)
        self.replyInput.installEventFilter(self)
        self._replyLayout.addWidget(self.replyInput, 1)

        self.replyButton = QtWidgets.QPushButton(Str.GetStr(Str.SubCommentReply), self)
        self.replyButton.setObjectName("subReplyButton")
        self.replyButton.setProperty("variant", "primary")
        self.replyButton.setCursor(Qt.PointingHandCursor)
        self.replyButton.setMinimumHeight(32)
        self.replyButton.setMinimumWidth(68)
        self.replyButton.clicked.connect(self._OnSendReplyClicked)
        self._replyLayout.addWidget(self.replyButton)

        self._mainLayout.addLayout(self._replyLayout)

    def eventFilter(self, obj, event):
        # Prevent CommentWidget's Return shortcut on outer pushButton from hijacking Enter inside replyInput.
        if obj == self.replyInput and event.type() == QEvent.Type.ShortcutOverride:
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                event.accept()
                return True
        return super().eventFilter(obj, event)

    def _OnLoadMoreClicked(self):
        if not self.isLoading and self.page < self.pages:
            self.LoadMoreRequested.emit()

    def _OnRefreshClicked(self):
        if not self.isLoading:
            self.RefreshRequested.emit()

    def _OnSendReplyClicked(self):
        if self.isSending:
            return
        text = self.replyInput.text().strip()
        if not text:
            return
        self.SendReplyRequested.emit(text)

    def ClearRows(self):
        while self._listLayout.count():
            item = self._listLayout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        self.rows.clear()
        self._listContainer.hide()

    def SetLoading(self, append: bool = False):
        self.isLoading = True
        self.refreshButton.setEnabled(False)
        if append:
            self.loadMoreButton.setEnabled(False)
            self.loadMoreButton.setText(Str.GetStr(Str.SubCommentLoading))
            self.loadMoreButton.show()
        else:
            if not self.rows:
                self._listContainer.hide()
                self.statusLabel.setText(Str.GetStr(Str.SubCommentLoading))
                self.statusLabel.show()
            self.loadMoreButton.hide()
        self.LayoutChanged.emit()

    def SetError(self, message: str):
        self.isLoading = False
        self.refreshButton.setEnabled(True)
        if not self.rows:
            self.statusLabel.setText(message)
            self.statusLabel.show()
        self._UpdateLoadMoreButton()
        self.LayoutChanged.emit()

    def SetSubComments(self, docs: list, page: int, pages: int, total: int, limit: int, append: bool = False):
        self.isLoading = False
        self.isLoaded = True
        self.refreshButton.setEnabled(True)
        self.page = max(1, int(page))
        self.pages = max(1, int(pages))
        self.total = max(0, int(total))
        limit = max(1, int(limit))

        if not append:
            self.ClearRows()

        existingIds = {row.id for row in self.rows if row.id}
        for idx, info in enumerate(docs or []):
            cid = info.get("_id", "")
            if cid and cid in existingIds:
                continue
            floor = max(1, self.total - ((self.page - 1) * limit + idx))
            row = SubCommentRowWidget(info, floor, self._listContainer)
            row.PicLoad.connect(self.AvatarLoadRequested.emit)
            row.LikeClicked.connect(self.LikeSubCommentRequested.emit)
            self._listLayout.addWidget(row)
            self.rows.append(row)
            if cid:
                existingIds.add(cid)

        for i, row in enumerate(self.rows):
            row.SetIsLast(i == len(self.rows) - 1)

        if self.rows:
            self._listContainer.show()
            self.statusLabel.hide()
        else:
            self._listContainer.hide()
            self.statusLabel.setText(Str.GetStr(Str.SubCommentEmpty))
            self.statusLabel.show()

        self._UpdateLoadMoreButton()
        self.LayoutChanged.emit()

    def _UpdateLoadMoreButton(self):
        if self.page < self.pages:
            self.loadMoreButton.setEnabled(not self.isLoading)
            self.loadMoreButton.setText(Str.GetStr(Str.SubCommentLoadMore).format(self.page, self.pages))
            self.loadMoreButton.show()
        else:
            self.loadMoreButton.hide()

    def SetSending(self, isSending: bool):
        self.isSending = isSending
        self.replyButton.setEnabled(not isSending)
        self.replyInput.setEnabled(not isSending)

    def ClearInput(self):
        self.replyInput.clear()

    def SetSubCommentLike(self, subCommentId: str, isLike: bool) -> bool:
        updated = False
        for row in self.rows:
            if row.id == subCommentId:
                row.SetLike(isLike)
                updated = True
        return updated

    def UpdateContentWidth(self, availableWidth: int) -> int:
        margins = self._mainLayout.contentsMargins()
        spacing = max(0, self._mainLayout.spacing())
        innerW = max(160, int(availableWidth) - margins.left() - margins.right() - 4)

        rowsTotalH = 0
        if self.rows and not self._listContainer.isHidden():
            rowSpacing = max(0, self._listLayout.spacing())
            for i, row in enumerate(self.rows):
                rowsTotalH += row.UpdateContentWidth(innerW)
                if i > 0:
                    rowsTotalH += rowSpacing
            self._listContainer.setMinimumHeight(rowsTotalH)
        else:
            self._listContainer.setMinimumHeight(0)

        if not self.statusLabel.isHidden():
            statusH = MeasureLabelHeight(self.statusLabel, innerW)
            self.statusLabel.setMinimumHeight(statusH)
        else:
            self.statusLabel.setMinimumHeight(0)

        self._mainLayout.invalidate()
        self._mainLayout.activate()
        hint = self._mainLayout.sizeHint()

        # Explicit lower bound so freshly shown widgets before a polish pass never clip
        visibleBlocks = []
        if rowsTotalH > 0:
            visibleBlocks.append(rowsTotalH)
        if not self.statusLabel.isHidden():
            visibleBlocks.append(max(self.statusLabel.minimumHeight(), 22))
        visibleBlocks.append(30)  # footer row
        visibleBlocks.append(34)  # reply input row
        explicitH = margins.top() + margins.bottom() + sum(visibleBlocks) + spacing * max(0, len(visibleBlocks) - 1) + 4

        height = max(hint.height(), explicitH)
        self.setMinimumHeight(height)
        return height
