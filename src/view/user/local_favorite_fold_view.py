from PySide6.QtCore import Signal, QSize, Qt
from PySide6.QtWidgets import QWidget, QListWidgetItem, QHBoxLayout, QLineEdit, QPushButton, QLabel

from component.dialog.base_mask_dialog import BaseMaskDialog
from component.scroll.touch_scroll import InstallSmoothScroll
from interface.ui_favorite_fold import Ui_FavoriteFold
from qt_owner import QtOwner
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


class LocalFavoriteFoldView(BaseMaskDialog, Ui_FavoriteFold, QtTaskBase):
    MoveOkBack = Signal()
    FoldChange = Signal()

    def __init__(self, parent=None, bookIds=""):
        BaseMaskDialog.__init__(self, parent)
        QtTaskBase.__init__(self)
        self.setupUi(self.widget)
        InstallSmoothScroll(self.listWidget, vertical=True)
        self.widget.setMinimumSize(420, 460)
        self.widget.setMaximumWidth(500)
        _, _, divider = self.BuildDialogHeader("")
        self.verticalLayout.insertWidget(1, divider)
        self.listWidget.setSelectionMode(self.listWidget.SelectionMode.MultiSelection)
        self.listWidget.itemClicked.connect(self._SyncItemVisual)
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
        self.isEditMode = False
        self.bookList = []
        if isinstance(bookIds, list):
            self.bookList = bookIds[:]
        else:
            if bookIds:
                self.bookList = [bookIds]
        # self.bookId = bookId
        self.isFoldChange = False
        if not self.bookList:
            self.saveButton.hide()

        self.fids = set()
        self.Init()
        self._SyncActionTexts()
        self.widget.adjustSize()
        self.listWidget.setFocus()

    def _SyncActionTexts(self):
        self.editButton.setText("完成编辑" if self.isEditMode else "编辑")
        self.closeButton.setText("关闭" if self.saveButton.isHidden() else "取消")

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

    def Init(self):
        self.fids.clear()
        for k, v in QtOwner().localFavoriteView.fidBookList.items():
            isAllIn = True
            for bookId in self.bookList:
                if bookId not in v:
                    isAllIn = False
                    break
            if isAllIn and self.bookList:
                self.fids.add(k)

        self.listWidget.clear()
        self.AddAllItem()
        for fid, name in QtOwner().localFavoriteView.folderDict.items():
            self.AddItem(name, fid)

        if self.isEditMode:
            self._SwitchEdit()
        else:
            self._SyncActionTexts()
        return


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
                if i == 0:
                    continue
                w.SetEditEnable(True)
                # item.setFlags(item.flags() & ~Qt.ItemIsSelectable)
        else:
            if self.bookList:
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

                if w.fid in self.fids:
                    item.setSelected(True)

        self._SyncActionTexts()
        return

    def AddItem(self, name, fid):
        item = QListWidgetItem(self.listWidget)
        widget = FavoriteFoldItem(name, item, True, self.listWidget)
        # 绑定删除信号
        widget.itemDeleted.connect(self._DoDeleteItem)
        widget.fid = fid
        item.setSizeHint(widget.sizeHint())
        self.listWidget.setItemWidget(item, widget)
        isChecked = widget.fid in self.fids
        item.setCheckState(Qt.Checked if isChecked else Qt.Unchecked)
        item.setSelected(isChecked)
        widget.SetCheckedStyle(isChecked)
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
        isChecked = widget.fid in self.fids
        item.setCheckState(Qt.Checked if isChecked else Qt.Unchecked)
        item.setSelected(isChecked)
        widget.SetCheckedStyle(isChecked)

    def _DoAddItem(self, item):
        # 根据item得到它对应的行数
        row = self.listWidget.indexFromItem(item).row()
        w = self.listWidget.itemWidget(item)
        # QtOwner().ShowLoading()
        # self.AddHttpTask(req.AddFavoritesFoldReq2(w.lineEdit.text()), self._DoAddItemBack, row)
        text = w.lineEdit.text()
        QtOwner().localFavoriteView.AddFidByName(text)
        self.Init()
        self.isFoldChange = True

    # def _DoAddItemBack(self, raw, row):
    #     QtOwner().CloseLoading()
    #     if raw["st"] == Status.Ok:
    #         self.Init()
    #         self.isFoldChange = True
    #     QtOwner().CheckShowMsg(raw)

    def _DoDeleteItem(self, item):
        # 根据item得到它对应的行数
        row = self.listWidget.indexFromItem(item).row()
        w = self.listWidget.itemWidget(item)
        item = self.listWidget.takeItem(row)
        text = w.lineEdit.text()
        # 删除widget
        self.listWidget.removeItemWidget(item)
        del item
        QtOwner().localFavoriteView.DelFidByName(text)
        self.isFoldChange = True
        self.Init()

    def _MoveBookToFold(self):
        fids = set()
        for i in range(self.listWidget.count()):
            item = self.listWidget.item(i)
            w = self.listWidget.itemWidget(item)
            if item.isSelected():
                if w.fid:
                    fids.add(w.fid)

        QtOwner().localFavoriteView.UpdateBookFid(self.bookList, fids)
        self.close()
        self.MoveOkBack.emit()

    def closeEvent(self, arg__1) -> None:
        self.closed.emit()
        self.Close()
        arg__1.accept()

    def Close(self):
        if self.isFoldChange:
            self.FoldChange.emit()
