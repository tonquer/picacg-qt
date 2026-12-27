import weakref

from PySide6.QtCore import Signal, QSize, Qt
from PySide6.QtWidgets import QWidget, QListWidgetItem, QHBoxLayout, QLineEdit, QPushButton, QLabel, QCheckBox

from component.dialog.base_mask_dialog import BaseMaskDialog
from component.scroll.touch_scroll import InstallSmoothScroll
from config.setting import Setting
from interface.ui_forbid_words import Ui_ForbidWords
from interface.ui_local_fold import Ui_LocalFold
from qt_owner import QtOwner
from server import req, Status
from task.qt_task import QtTaskBase
from PySide6.QtCore import Signal

from tools.category import CateGoryMgr
from tools.langconv import Converter
from tools.str import Str


class ForbidWordsItem(QWidget):
    itemDeleted = Signal(QListWidgetItem)

    def __init__(self, text, item, isDel, *args, **kwargs):
        super(ForbidWordsItem, self).__init__(*args, **kwargs)
        self._item = item  # 保留list item的对象引用
        self.fid = ""
        self.text = text
        self.isDef = False
        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 2, 6, 2)
        layout.setSpacing(8)
        if isDel:
            self.lineEdit = QLabel(text, self)
            self.pushButton = QPushButton(Str.GetStr(Str.Delete), self, clicked=self._DoDeleteItem)
            self.pushButton.setProperty("variant", "danger")
            self.pushButton.setMinimumWidth(58)
            self.pushButton.setFixedHeight(28)
            self.SetEditEnable(False)
        else:
            self.lineEdit = QLineEdit(text, self)
            self.lineEdit.setPlaceholderText("输入自定义屏蔽词...")
            self.lineEdit.setMinimumHeight(34)
            self.lineEdit.returnPressed.connect(self._DoDeleteItem)
            self.pushButton = QPushButton(Str.GetStr(Str.Save), self, clicked=self._DoDeleteItem)
            self.pushButton.setProperty("variant", "primary")
            self.pushButton.setMinimumWidth(68)
            self.pushButton.setFixedHeight(32)
            self.SetEditEnable(True)

        layout.addWidget(self.lineEdit, 1)
        layout.addWidget(self.pushButton)

    def SetCheckedStyle(self, checked: bool):
        if isinstance(self.lineEdit, QLabel):
            font = self.lineEdit.font()
            font.setBold(bool(checked))
            self.lineEdit.setFont(font)

    def SetEditEnable(self, isEnable):
        if isEnable:
            # self.lineEdit.setEnabled(True)
            # self.lineEdit.setFocusPolicy(Qt.ClickFocus)
            self.pushButton.setVisible(True)
        else:
            # self.lineEdit.setEnabled(False)
            # self.lineEdit.setFocusPolicy(Qt.NoFocus)
            self.pushButton.setVisible(False)

    def _DoDeleteItem(self):
        self.itemDeleted.emit(self._item)

    def sizeHint(self):
        # 决定item的高度
        return QSize(200, 40)


class ForbidWordsView(BaseMaskDialog, Ui_ForbidWords, QtTaskBase):
    MoveOkBack = Signal(str, list)
    FoldChange = Signal()
    AddFold = Signal(str)
    DelFold = Signal(str)
    InitBack = Signal()

    def __init__(self, parent, owner, bookId=""):
        BaseMaskDialog.__init__(self, parent)
        QtTaskBase.__init__(self)
        self.owner = weakref.ref(owner)
        self.setupUi(self.widget)
        InstallSmoothScroll(self.listWidget, vertical=True)
        self.widget.setMinimumSize(460, 500)
        self.widget.setMaximumWidth(560)
        titleLabel, subtitleLabel, divider = self.BuildDialogHeader(
            "屏蔽词设置", "勾选生效范围与需要过滤的关键词"
        )
        self.verticalLayout.insertWidget(0, titleLabel)
        self.verticalLayout.insertWidget(1, subtitleLabel)
        self.verticalLayout.insertWidget(2, divider)
        self.listWidget.setSelectionMode(self.listWidget.SelectionMode.MultiSelection)
        self.listWidget.itemClicked.connect(self.SelectItem)
        self.listWidget.itemSelectionChanged.connect(self._SyncAllCheckStates)
        self.closeButton.clicked.connect(self.close)
        self.saveButton.clicked.connect(self._MoveBookToFold)
        self.editButton.clicked.connect(self.SwitchEdit)
        self.ConfigureFooterButtons(
            self.horizontalLayout_2,
            confirmButton=self.saveButton,
            cancelButton=self.closeButton,
            minButtonWidth=92,
            buttonHeight=34,
        )
        self.InitBack.connect(self.Init)
        self.isEditMode = False
        self.bookId = bookId
        self.isFoldChange = False

        self.Init()
        self.widget.adjustSize()
        self.listWidget.setFocus()
        self.categoryBox.setChecked(Setting.IsForbidCategory.value)
        self.tagBox.setChecked(Setting.IsForbidTag.value)
        self.titleBox.setChecked(Setting.IsForbidTitle.value)

    def _SyncActionTexts(self):
        self.editButton.setText("完成编辑" if self.isEditMode else "编辑")
        self.closeButton.setText("关闭" if self.saveButton.isHidden() else "取消")

    def Init(self):
        self.isEditMode = False
        self.saveButton.setVisible(True)
        self.listWidget.clear()
        # self.AddAllItem()

        for name in CateGoryMgr().allCategorise:
            self.AddItem(name, isDef=True)
        for name in Setting.AddForbidWords.value:
            self.AddItem(name, isDef=False)
        self._SyncActionTexts()
        return

    def SelectItem(self, item):
        assert isinstance(item, QListWidgetItem)
        self._SyncItemVisual(item)
        return

    def _SyncItemVisual(self, item):
        if item is None:
            return
        selected = item.isSelected()
        item.setCheckState(Qt.Checked if selected else Qt.Unchecked)
        w = self.listWidget.itemWidget(item)
        if w is not None and hasattr(w, "SetCheckedStyle"):
            w.SetCheckedStyle(selected)

    def _SyncAllCheckStates(self):
        for i in range(self.listWidget.count()):
            item = self.listWidget.item(i)
            w = self.listWidget.itemWidget(item)
            if w is not None and isinstance(getattr(w, "lineEdit", None), QLineEdit):
                continue
            self._SyncItemVisual(item)

    def SwitchEdit(self):
        self.isEditMode = not self.isEditMode
        self.listWidget.scrollToBottom()
        self._SwitchEdit()

    def _SwitchEdit(self):
        if self.isEditMode:
            self.saveButton.hide()
            self.AddEditItem("")
            for i in range(self.listWidget.count()):
                item = self.listWidget.item(i)
                w = self.listWidget.itemWidget(item)
                # if i <= 0:
                #     continue
                if w.isDef :
                    continue
                w.SetEditEnable(True)
                # item.setFlags(item.flags() & ~Qt.ItemIsSelectable)
        else:
            self.saveButton.setVisible(True)

            # 删除最后一个
            row = self.listWidget.count() - 1
            item = self.listWidget.takeItem(row)
            # 删除widget
            self.listWidget.removeItemWidget(item)
            del item
            for i in range(self.listWidget.count()):
                item = self.listWidget.item(i)
                w = self.listWidget.itemWidget(item)
                w.SetEditEnable(False)
                # item.setFlags(item.flags() & Qt.ItemIsSelectable)

                # if w.fid == self.fid:
                #     item.setSelected(True)

        self._SyncActionTexts()
        return

    def AddItem(self, name, isDef=False):
        item = QListWidgetItem(self.listWidget)
        widget = ForbidWordsItem(name, item, True, self.listWidget)
        # 绑定删除信号
        widget.isDef = isDef
        widget.itemDeleted.connect(self._DoDeleteItem)
        # item.setCheckState(Qt.Checked)

        # item.setData(Qt.DisplayRole, "text")
        # item.setData(Qt.CheckStateRole, Qt.Checked)
        # item.setCheckable(True)
        # item.setFlags(item.flags() & Qt.ItemIsSelectable)
        item.setSizeHint(widget.sizeHint())
        self.listWidget.setItemWidget(item, widget)
        if Converter('zh-hans').convert(name) in Setting.ForbidWords.value:
            item.setCheckState(Qt.Checked)
            item.setSelected(True)
            widget.SetCheckedStyle(True)
        else:
            item.setCheckState(Qt.Unchecked)
            item.setSelected(False)
            widget.SetCheckedStyle(False)

        # if widget.fid == self.fid:
        #     item.setSelected(True)
        return

    def AddEditItem(self, name):

        item = QListWidgetItem(self.listWidget)
        widget = ForbidWordsItem(name, item, False, self.listWidget)
        # 绑定删除信号
        item.setSizeHint(widget.sizeHint()+QSize(0, 20))
        widget.itemDeleted.connect(self._DoAddItem)
        self.listWidget.setItemWidget(item, widget)
        return

    def AddAllItem(self):
        item = QListWidgetItem(self.listWidget)
        widget = ForbidWordsItem(Str.GetStr(Str.All), item, True, self.listWidget)
        item.setSizeHint(widget.sizeHint())
        self.listWidget.setItemWidget(item, widget)
        # if widget.fid == self.fid:
        #     item.setSelected(True)

    def _DoAddItem(self, item):

        # 根据item得到它对应的行数
        row = self.listWidget.indexFromItem(item).row()
        w = self.listWidget.itemWidget(item)
        name = w.lineEdit.text()
        if not name:
            return
        if name in Setting.AddForbidWords.value:
            QtOwner().ShowError(Str.GetStr(Str.AlreadyHave))
            return

        self.isEditMode = False
        self.AddFold.emit(w.lineEdit.text())
        self.InitBack.emit()
        # QtOwner().ShowLoading()
        # self.AddHttpTask(req.AddFavoritesFoldReq2(w.lineEdit.text()), self._DoAddItemBack, row)

    def _DoAddItemBack(self, raw, row):
        QtOwner().CloseLoading()
        if raw["st"] == Status.Ok:
            self.Init()
            self.isFoldChange = True
        QtOwner().CheckShowMsg(raw)

    def _DoDeleteItem(self, item):
        # 根据item得到它对应的行数
        row = self.listWidget.indexFromItem(item).row()
        w = self.listWidget.itemWidget(item)
        item = self.listWidget.takeItem(row)
        self.listWidget.removeItemWidget(item)
        self.DelFold.emit(w.lineEdit.text())
        del item
        self.isEditMode = False
        self.InitBack.emit()

    def _MoveBookToFold(self):
        fid = ""
        allcategory = []
        for i in range(self.listWidget.count()):
            item = self.listWidget.item(i)
            w = self.listWidget.itemWidget(item)
            if item.isSelected() and w.lineEdit.text():
                allcategory.append(Converter('zh-hans').convert(w.lineEdit.text()))
        Setting.ForbidWords.SetValue(allcategory)
        Setting.IsForbidTag.SetValue(self.tagBox.isChecked())
        Setting.IsForbidCategory.SetValue(self.categoryBox.isChecked())
        Setting.IsForbidTitle.SetValue(self.titleBox.isChecked())
        self.MoveOkBack.emit(self.bookId, allcategory)
        self.close()

    # def _MoveBookToFoldBack(self, raw):
    #     QtOwner().CloseLoading()
    #     QtOwner().CheckShowMsg(raw)
    #     if raw["st"] == Status.Ok:
    #         self.close()
    #         self.MoveOkBack.emit()

    def closeEvent(self, arg__1) -> None:
        self.closed.emit()
        self.Close()
        arg__1.accept()

    def Close(self):
        if self.isFoldChange:
            self.FoldChange.emit()
