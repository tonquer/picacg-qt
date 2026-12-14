import os
import sys

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QFileDialog

from component.dialog.base_mask_dialog import BaseMaskDialog
from config import config
from config.setting import Setting
from interface.ui_download_dir import Ui_DownloadDir
from qt_owner import QtOwner
from task.qt_task import QtTaskBase
from tools.str import Str


class DownloadDirView(BaseMaskDialog, Ui_DownloadDir, QtTaskBase):

    def __init__(self, parent=None):
        BaseMaskDialog.__init__(self, parent)
        Ui_DownloadDir.__init__(self)
        QtTaskBase.__init__(self)
        self.setupUi(self.widget)
        self.widget.setMinimumWidth(520)
        self.widget.setMaximumWidth(620)

        titleLabel, subtitleLabel, divider = self.BuildDialogHeader(
            "存储与缓存目录", "首次使用请设置下载与缓存保存目录"
        )
        self.verticalLayout.insertWidget(0, titleLabel)
        self.verticalLayout.insertWidget(1, subtitleLabel)
        self.verticalLayout.insertWidget(2, divider)
        self.label.hide()
        for lbl in (self.label_3, self.label_5, self.label_7, self.label_4):
            lbl.setProperty("role", "muted")

        self.selectDir.clicked.connect(self.SelectSavePath)
        self.saveDir.clicked.connect(self.SavePath)
        self.closeButton.clicked.connect(self.close)
        self.ConfigureFooterButtons(
            self.horizontalLayout_4,
            confirmButton=self.saveDir,
            cancelButton=self.closeButton,
            minButtonWidth=92,
            buttonHeight=34,
        )
        self.openMemBox.setChecked(bool(Setting.IsOpenMemCache.value))
        self.openDiskBox.setChecked(bool(Setting.IsOpenDiskCache.value))
        self.memBox.setValue(Setting.MemCacheSize.value)
        self.diskBox.setValue(Setting.DiskCacheSize.value)
        self.diskDayBox.setValue(Setting.DiskCacheDay.value)
        if Setting.SavePath.value:
            self.lineEdit.setText(Setting.SavePath.value)
            self.downloadDir.setText(os.path.join(Setting.SavePath.value, config.SavePathDir))
            self.chatDir.setText(os.path.join(Setting.GetCachePath(), config.ChatSavePath))
            self.cacheDir.setText(Setting.GetCachePath())
            self.waifu2xDir.setText(os.path.join(Setting.GetCachePath(), config.Waifu2xPath))
        self.widget.adjustSize()

    def SelectSavePath(self):
        url = QFileDialog.getExistingDirectory(self, Str.GetStr(Str.SelectFold))
        if url:
            self.lineEdit.setText(url)
            self.downloadDir.setText(os.path.join(url, config.SavePathDir))
            if sys.platform == "win32":
                cacheBase = os.path.join(url, config.CachePathDir)
            else:
                cacheBase = Setting.GetCachePath()
            self.chatDir.setText(os.path.join(cacheBase, config.ChatSavePath))
            self.cacheDir.setText(cacheBase)
            self.waifu2xDir.setText(os.path.join(cacheBase, config.Waifu2xPath))

    def SavePath(self):
        path = self.lineEdit.text()
        if not path:
            QtOwner().ShowMsg(Str.GetStr(Str.SetDir))
            return
        Setting.SavePath.SetValue(path)
        Setting.IsOpenMemCache.SetValue(int(self.openMemBox.isChecked()))
        Setting.IsOpenDiskCache.SetValue(int(self.openDiskBox.isChecked()))
        Setting.MemCacheSize.SetValue(self.memBox.value())
        Setting.DiskCacheSize.SetValue(self.diskBox.value())
        Setting.DiskCacheDay.SetValue(self.diskDayBox.value())
        Setting.IsInitSave.SetValue(1)
        from task.task_cache import TaskCache
        TaskCache().UpdateSetting()
        if TaskCache().isOpenDisk:
            TaskCache().InitDiskCache()
        self.close()
