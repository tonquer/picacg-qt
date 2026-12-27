import os

from PySide6.QtCore import Signal
from PySide6.QtGui import Qt
from PySide6.QtWidgets import QFileDialog, QHeaderView, QAbstractItemView

from component.dialog.base_mask_dialog import BaseMaskDialog
from config import config
from config.setting import Setting
from interface.ui_nas_add import Ui_NasAdd
from qt_owner import QtOwner
from task.qt_task import QtTaskBase
from task.task_upload import QtUpTask
from tools.str import Str
from view.nas.nas_item import NasInfoItem


class NasAddView(BaseMaskDialog, Ui_NasAdd, QtTaskBase):
    SaveLogin = Signal(NasInfoItem)

    def __init__(self, parent=None, nextID=1):
        BaseMaskDialog.__init__(self, parent)
        Ui_NasAdd.__init__(self)
        QtTaskBase.__init__(self)
        self.setupUi(self.widget)
        self.widget.setMinimumWidth(560)
        self.widget.setMaximumWidth(640)

        self.dialogTitleLabel, self.dialogSubtitleLabel, divider = self.BuildDialogHeader(
            "添加网络存储", "支持 WebDAV、SMB / SMBv3 与本地目录备份"
        )
        self.verticalLayout.insertWidget(0, self.dialogTitleLabel)
        self.verticalLayout.insertWidget(1, self.dialogSubtitleLabel)
        self.verticalLayout.insertWidget(2, divider)
        self.label_7.hide()

        self.closeButton.clicked.connect(self.close)
        self.testButton.clicked.connect(self.TestLink)
        self.saveButton.clicked.connect(self.Save)
        self.ConfigureFooterButtons(
            self.horizontalLayout_3,
            confirmButton=self.saveButton,
            cancelButton=self.closeButton,
            leadingWidgets=[self.testButton],
            minButtonWidth=92,
            buttonHeight=34,
        )
        self.nextId = nextID
        self.buttonGroup.setId(self.dir1Radio, 0)
        self.buttonGroup.setId(self.dir2Radio, 1)
        self.buttonGroup.setId(self.dir3Radio, 2)
        self.compressGroup.setId(self.compress1Radio, 0)
        self.compressGroup.setId(self.compress2Radio, 1)
        self.compressGroup.setId(self.compress3Radio, 2)

        self.dirButton.clicked.connect(self.SelectSavePath)
        self.comboBox.currentIndexChanged.connect(self.SwitchTips)
        self.nasInfo = None
        self.SwitchTips()
        self.widget.adjustSize()

    def SelectSavePath(self):
        url = QFileDialog.getExistingDirectory(self, Str.GetStr(Str.SelectFold))
        if url:
            self.pathEdit.setText(url)

    def SwitchTips(self):
        isLocal = self.comboBox.currentIndex() == 2
        for w in (
            self.label_user,
            self.userEdit,
            self.label_pass,
            self.passEdit,
            self.label_address,
            self.addressEdit,
            self.label_port,
            self.portEdit,
        ):
            w.setVisible(not isLocal)
        self.dirButton.setVisible(isLocal)
        self.label_select.setVisible(isLocal)

        if self.comboBox.currentIndex() == 0:
            self.addressEdit.setText("http://192.168.31.28")
            self.portEdit.setText("5005")
        elif self.comboBox.currentIndex() == 1 or self.comboBox.currentIndex() == 3:
            self.addressEdit.setText("192.168.31.28")
            self.portEdit.setText("0")
        else:
            self.addressEdit.setText("")
            self.portEdit.setText("")
        if self.nasInfo:
            self.UpdateText(self.nasInfo)
        self.widget.adjustSize()

    def Init(self, nasInfo):
        self.nasInfo = nasInfo
        self.dialogTitleLabel.setText("编辑网络存储")
        assert isinstance(nasInfo, NasInfoItem)
        self.addressEdit.setText(nasInfo.address)
        self.titleEdit.setText(nasInfo.title)
        self.pathEdit.setText(nasInfo.path)
        self.passEdit.setText(nasInfo.passwd)
        self.userEdit.setText(nasInfo.user)
        self.isWaifu2x.setChecked(bool(nasInfo.is_waifu2x))
        self.comboBox.setCurrentIndex(nasInfo.type)
        self.portEdit.setText(str(nasInfo.port))

        compressBtn = self.compressGroup.button(nasInfo.compress_index) or self.compress1Radio
        compressBtn.setChecked(True)
        dirBtn = self.buttonGroup.button(nasInfo.dir_index) or self.dir1Radio
        dirBtn.setChecked(True)
        return

    def UpdateText(self, nasInfo):
        if not nasInfo:
            nasInfo = NasInfoItem()
        assert isinstance(nasInfo, NasInfoItem)
        self.addressEdit.setText(nasInfo.address)
        self.titleEdit.setText(nasInfo.title)
        self.pathEdit.setText(nasInfo.path)
        self.passEdit.setText(nasInfo.passwd)
        self.userEdit.setText(nasInfo.user)
        self.isWaifu2x.setChecked(bool(nasInfo.is_waifu2x))
        self.portEdit.setText(str(nasInfo.port))
        compressBtn = self.compressGroup.button(nasInfo.compress_index) or self.compress1Radio
        compressBtn.setChecked(True)
        dirBtn = self.buttonGroup.button(nasInfo.dir_index) or self.dir1Radio
        dirBtn.setChecked(True)
        return

    def GetNasInfo(self):
        nasInfo = NasInfoItem()
        nasInfo.nasId = self.nextId
        address = self.addressEdit.text()
        title = self.titleEdit.text()
        path = self.pathEdit.text()
        user = self.userEdit.text()
        password = self.passEdit.text()
        isWaifu2x = self.isWaifu2x.isChecked()
        index = self.buttonGroup.checkedId()
        compressId = self.compressGroup.checkedId()
        type = int(self.comboBox.currentIndex())
        if type != 2:
            if not address or not title or not path or not user or not password :
                return None
        else:
            if not title or not path:
                return None
        nasInfo.address = address
        nasInfo.title = title
        nasInfo.passwd = password
        nasInfo.user = user
        nasInfo.path = path
        nasInfo.is_waifu2x = isWaifu2x
        nasInfo.dir_index = index
        nasInfo.compress_index = compressId
        nasInfo.type = int(self.comboBox.currentIndex())
        if self.portEdit.text():
            nasInfo.port = int(self.portEdit.text())
        return nasInfo

    def Save(self):
        nasInfo = self.GetNasInfo()
        if not nasInfo:
            QtOwner().ShowError(Str.GetStr(Str.NotSpace))
            return
        self.SaveLogin.emit(nasInfo)
        self.close()
        return

    def TestLink(self):
        nasInfo = self.GetNasInfo()
        if not nasInfo:
            QtOwner().ShowError(Str.GetStr(Str.NotSpace))
            return
        QtOwner().ShowLoading()
        self.AddUploadTask(nasInfo, QtUpTask.Check, "", "", "","","", backParam=self.nextId, callBack=self.TestLinkCallBack)
        return

    def TestLinkCallBack(self, st, back, msg):
        QtOwner().CloseLoading()
        if msg:
            QtOwner().ShowError(msg)
        else:
            QtOwner().ShowError(Str.GetStr(st))
        return