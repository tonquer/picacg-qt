import weakref

from PySide6.QtCore import Signal, QSize, Qt
from PySide6.QtWidgets import QWidget, QListWidgetItem, QHBoxLayout, QLineEdit, QPushButton, QLabel

from component.dialog.base_mask_dialog import BaseMaskDialog
from component.scroll.touch_scroll import InstallSmoothScroll
from interface.ui_local_fold import Ui_LocalFold
from qt_owner import QtOwner
from server import req, Status
from task.qt_task import QtTaskBase
from PySide6.QtCore import Signal

from tools.str import Str


class FavoriteFoldItem(QWidget):
    itemDeleted = Signal(QListWidgetItem)

    def __init__(self, text, item, isDel, *args, **kwargs):
        super(FavoriteFoldItem, self).__init__(*args, **kwargs)
        self._item = item  # 保留list item的对象引用
        self.fid = ""
        self.text = text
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
            self.lineEdit.setPlaceholderText("输入新分类名...")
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


class LocalFoldView(BaseMaskDialog, Ui_LocalFold, QtTaskBase):
    MoveOkBack = Signal(list, list)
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
        self.widget.setMinimumSize(420, 460)
        self.widget.setMaximumWidth(500)
        _, _, divider = self.BuildDialogHeader("")
        self.verticalLayout.insertWidget(1, divider)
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
        self.bookIds = []
        if isinstance(bookId, list):
            self.bookIds = [v for v in bookId if v]
        elif bookId:
            self.bookIds = [bookId]
        self.isFoldChange = False
        if not self.bookIds:
            self.saveButton.hide()

        self.Init()
        self._SyncActionTexts()
        self.widget.adjustSize()
        self.listWidget.setFocus()

    def _SyncActionTexts(self):
        self.editButton.setText("完成编辑" if self.isEditMode else "编辑")
        self.closeButton.setText("关闭" if self.saveButton.isHidden() else "取消")

    @property
    def categoryBook(self):
        return self.owner().categoryBook

    @property
    def bookCategory(self):
        return self.owner().bookCategory

    def Init(self):
        self.listWidget.clear()
        # self.AddAllItem()
        for name in self.categoryBook.keys():
            self.AddItem(name)
        if self.bookIds and not self.isEditMode:
            self.saveButton.setVisible(True)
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
        self._SwitchEdit()

    def _SwitchEdit(self):
        if self.isEditMode:
            self.saveButton.hide()
            self.AddEditItem("")
            for i in range(self.listWidget.count()):
                item = self.listWidget.item(i)
                w = self.listWidget.itemWidget(item)
                w.SetEditEnable(True)
                # item.setFlags(item.flags() & ~Qt.ItemIsSelectable)
        else:
            if self.bookIds:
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

    def AddItem(self, name):
        item = QListWidgetItem(self.listWidget)
        widget = FavoriteFoldItem(name, item, True, self.listWidget)
        # 绑定删除信号
        widget.itemDeleted.connect(self._DoDeleteItem)
        # item.setCheckState(Qt.Checked)

        # item.setData(Qt.DisplayRole, "text")
        # item.setData(Qt.CheckStateRole, Qt.Checked)
        # item.setCheckable(True)
        item.setCheckState(Qt.Unchecked)
        isChecked = False
        if self.bookIds:
            if len(self.bookIds) == 1:
                allCategory = self.bookCategory.get(self.bookIds[0], [])
                if name in allCategory:
                    item.setCheckState(Qt.Checked)
                    item.setSelected(True)
                    isChecked = True

        widget.SetCheckedStyle(isChecked)
        item.setSizeHint(widget.sizeHint())
        self.listWidget.setItemWidget(item, widget)
        # if widget.fid == self.fid:
        #     item.setSelected(True)
        return

    def AddEditItem(self, name):

        item = QListWidgetItem(self.listWidget)
        widget = FavoriteFoldItem(name, item, False, self.listWidget)
        # 绑定删除信号
        item.setSizeHint(widget.sizeHint()+QSize(0, 20))
        widget.itemDeleted.connect(self._DoAddItem)
        self.listWidget.setItemWidget(item, widget)
        return

    def AddAllItem(self):
        item = QListWidgetItem(self.listWidget)
        widget = FavoriteFoldItem(Str.GetStr(Str.All), item, True, self.listWidget)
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
        if name == Str.GetStr(Str.All):
            QtOwner().ShowError(Str.GetStr(Str.AlreadyHave))
            return
        if name == Str.GetStr(Str.CurRead):
            QtOwner().ShowError(Str.GetStr(Str.AlreadyHave))
            return

        if name in self.categoryBook:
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
            if item.isSelected():
                allcategory.append(w.lineEdit.text())
        self.MoveOkBack.emit(self.bookIds, allcategory)
        self.close()

    def _MoveBookToFoldBack(self, raw):
        QtOwner().CloseLoading()
        QtOwner().CheckShowMsg(raw)
        if raw["st"] == Status.Ok:
            self.close()
            self.MoveOkBack.emit()

    def closeEvent(self, arg__1) -> None:
        self.closed.emit()
        self.Close()
        arg__1.accept()

    def Close(self):
        if self.isFoldChange:
            self.FoldChange.emit()
