# coding:utf-8
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from component.dialog.base_mask_dialog import BaseMaskDialog


class BikaMessageDialog(BaseMaskDialog):
    """Beautified modal confirmation / notification dialog with Bika-chan mascot."""

    def __init__(self, parent, title: str, text: str, confirmText: str = "确定", cancelText: str | None = "取消"):
        super().__init__(parent)
        self._accepted = False
        self.SetDialogMascot(":/png/icon/bika_confirm.png", overlap=6)

        self.widget.setMinimumWidth(360)
        self.widget.setMaximumWidth(460)

        layout = QVBoxLayout(self.widget)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(12)

        self.titleLabel = QLabel(title or "提示", self.widget)
        self.titleLabel.setObjectName("bikaMsgTitle")
        self.titleLabel.setWordWrap(True)
        layout.addWidget(self.titleLabel)

        divider = QFrame(self.widget)
        divider.setObjectName("bikaDialogDivider")
        divider.setFrameShape(QFrame.Shape.NoFrame)
        divider.setFixedHeight(1)
        layout.addWidget(divider)

        self.bodyLabel = QLabel(text or "", self.widget)
        self.bodyLabel.setObjectName("bikaMsgBody")
        self.bodyLabel.setWordWrap(True)
        self.bodyLabel.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.bodyLabel.setMinimumHeight(36)
        layout.addWidget(self.bodyLabel)

        layout.addSpacing(4)

        btnLayout = QHBoxLayout()
        btnLayout.setContentsMargins(0, 0, 0, 0)
        btnLayout.setSpacing(10)
        btnLayout.addStretch(1)

        self.cancelButton = None
        if cancelText:
            self.cancelButton = QPushButton(cancelText, self.widget)
            self.cancelButton.setObjectName("cancelButton")
            self.cancelButton.setMinimumWidth(88)
            self.cancelButton.setFixedHeight(34)
            self.cancelButton.clicked.connect(self.reject)
            btnLayout.addWidget(self.cancelButton)

        self.confirmButton = QPushButton(confirmText or "确定", self.widget)
        self.confirmButton.setObjectName("confirmButton")
        self.confirmButton.setProperty("variant", "primary")
        self.confirmButton.setMinimumWidth(88)
        self.confirmButton.setFixedHeight(34)
        self.confirmButton.setDefault(True)
        self.confirmButton.clicked.connect(self._onConfirm)
        btnLayout.addWidget(self.confirmButton)

        layout.addLayout(btnLayout)
        self.widget.adjustSize()

    def _onConfirm(self):
        self._accepted = True
        self.accept()

    @classmethod
    def Confirm(
        cls,
        parent,
        title: str,
        text: str,
        confirmText: str = "确定",
        cancelText: str = "取消",
    ) -> bool:
        dlg = cls(parent, title, text, confirmText=confirmText, cancelText=cancelText)
        dlg.exec()
        accepted = bool(dlg._accepted)
        dlg.deleteLater()
        return accepted

    @classmethod
    def ShowInfo(
        cls,
        parent,
        title: str,
        text: str,
        confirmText: str = "知道了",
    ) -> bool:
        dlg = cls(parent, title, text, confirmText=confirmText, cancelText=None)
        dlg.exec()
        accepted = bool(dlg._accepted)
        dlg.deleteLater()
        return accepted
