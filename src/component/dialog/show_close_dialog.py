from PySide6.QtWidgets import QApplication, QFrame, QLabel, QPushButton

from component.dialog.base_mask_dialog import BaseMaskDialog
from config.setting import Setting
from interface.ui_exit import Ui_Exit
from qt_owner import QtOwner


class ShowCloseDialog(BaseMaskDialog, Ui_Exit):

    def __init__(self, parent=None):
        BaseMaskDialog.__init__(self, parent)
        dialogCard = self.widget
        Ui_Exit.__init__(self)
        dialogCard.adjustSize()
        self.setupUi(dialogCard)
        # Ui_Exit creates an inner child widget named `widget`; restore BaseMaskDialog's card reference.
        self.optionsContainer = self.widget
        self.widget = dialogCard

        self.optionsContainer.setObjectName("exitOptionsContainer")
        self.optionsContainer.setStyleSheet(
            "QWidget#exitOptionsContainer { background-color: transparent; border: none; }"
        )
        self.SetDialogMascot(":/png/icon/bika_exit.png", overlap=6)

        self.widget.setMinimumWidth(380)
        self.widget.setMaximumWidth(420)
        self.verticalLayout.setContentsMargins(24, 22, 24, 20)
        self.verticalLayout.setSpacing(12)
        self.verticalLayout_2.setContentsMargins(0, 4, 0, 4)
        self.verticalLayout_2.setSpacing(10)

        self.titleLabel = QLabel("要离开哔咔了吗？", self.widget)
        self.titleLabel.setObjectName("exitDialogTitle")
        self.subtitleLabel = QLabel("请选择关闭主窗口时的操作", self.widget)
        self.subtitleLabel.setObjectName("exitDialogSubtitle")
        divider = QFrame(self.widget)
        divider.setObjectName("bikaDialogDivider")
        divider.setFrameShape(QFrame.Shape.NoFrame)
        divider.setFixedHeight(1)

        self.verticalLayout.insertWidget(0, self.titleLabel)
        self.verticalLayout.insertWidget(1, self.subtitleLabel)
        self.verticalLayout.insertWidget(2, divider)

        self.cancelButton = QPushButton("取消", self.widget)
        self.cancelButton.setObjectName("cancelButton")
        self.cancelButton.clicked.connect(self.close)

        self.ConfigureFooterButtons(
            self.horizontalLayout_3,
            confirmButton=self.button,
            cancelButton=self.cancelButton,
            minButtonWidth=96,
            buttonHeight=34,
        )

        self.buttonGroup.setId(self.radioButton1, 0)
        self.buttonGroup.setId(self.radioButton2, 1)
        self.button.clicked.connect(self.Click)
        self.checkBox.clicked.connect(self.SwitchCheckBox)
        self.widget.adjustSize()

    def _SyncSettingView(self):
        owner = QtOwner().owner
        settingView = getattr(owner, "settingView", None) if owner is not None else None
        if settingView is not None and hasattr(settingView, "InitSetting"):
            settingView.InitSetting()

    def SwitchCheckBox(self, check):
        Setting.IsNotShowCloseTip.SetValue(int(self.checkBox.isChecked()))
        self._SyncSettingView()

    def Click(self):
        if self.radioButton1.isChecked():
            Setting.ShowCloseType.SetValue(0)
            self._SyncSettingView()
            self.close()
            QtOwner().closeType = 2
            QApplication.quit()
        else:
            QtOwner().app.setQuitOnLastWindowClosed(False)
            QtOwner().owner.myTrayIcon.show()
            Setting.ShowCloseType.SetValue(1)
            self._SyncSettingView()
            self.close()
            QtOwner().owner.hide()
        return

    def LoadSetting(self):
        self.checkBox.setChecked(bool(Setting.IsNotShowCloseTip.value))
        button = self.radioButton1 if int(Setting.ShowCloseType.value) == 0 else self.radioButton2
        button.setChecked(True)
        return