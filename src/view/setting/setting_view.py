import os
import re
import sys
from contextlib import contextmanager, ExitStack
from functools import partial

from PySide6 import QtWidgets
from PySide6.QtCore import QSettings, Qt, QUrl, QFile, QTranslator, QLocale, QEvent, QObject, QSignalBlocker
from PySide6.QtGui import QDesktopServices, QFontDatabase
from PySide6.QtWidgets import QApplication, QFileDialog, QToolTip

from component.box.wheel_combo_box import WheelComboBox
from component.scroll.vsync_pacer import (
    GetAllScreensInfo,
    GetTargetRefreshRate,
    GetWidgetRefreshRate,
)

from config import config
from config.setting import Setting, SettingValue
from interface.ui_setting_new import Ui_SettingNew
from qt_owner import QtOwner
from tools.log import Log
from tools.str import Str
from view.setting.setting_binding import BindCheck, BindRadio, BindLine, BindIndex, BindValue, BindSpin


class SettingView(QtWidgets.QWidget, Ui_SettingNew):
    def __init__(self, parent=None):
        super(self.__class__, self).__init__(parent)
        Ui_SettingNew.__init__(self)
        self._settingControlsReady = False
        self._settingBindingsConnected = False
        self._appliedTheme = None
        self._screenSignalsConnected = False
        self._windowScreenHandle = None
        self.setupUi(self)
        self.InitRefreshRateSection()

        self.mainSize = None
        self.bookSize = None
        self.readSize = None
        self.userId = ""
        self.passwd = ""
        self.gpuInfos = []
        self.translate = QTranslator()
        self.fontBox.setItemData(0, "")
        for name in QFontDatabase.families():
            self.fontBox.addItem(name, name)
        self.fontSize.setItemData(0, "")
        for index in range(1, self.fontSize.count()):
            self.fontSize.setItemData(index, self.fontSize.itemText(index))

        self._settingBindings = self._CreateSettingBindings()
        self._modelBindings = (
            (Setting.CoverLookModelName, self.coverModelName),
        )
        self._ConnectSettingBindings()
        for setting, button in self._modelBindings:
            button.setText(setting.setV)
            button.setToolTip(self._FormatModelButtonTooltip(setting.setV))

        self.generalButton.clicked.connect(partial(self.MoveToLabel, self.generalLabel))
        self.prefetchButton.clicked.connect(partial(self.MoveToLabel, self.prefetchLabel))
        # self.readButton.clicked.connect(partial(self.MoveToLabel, self.readLabel))
        self.proxyButton.clicked.connect(partial(self.MoveToLabel, self.proxyLabel))
        self.waifu2xButton.clicked.connect(partial(self.MoveToLabel, self.waifu2xLabel))
        self.downloadButton.clicked.connect(partial(self.MoveToLabel, self.downloadLabel))

        self.setDirButton.clicked.connect(self.SelectSavePath)
        self.setLogDirButton.clicked.connect(self.SelectSaveLogPath)
        self.setModelPathButton.clicked.connect(self.SelectSrModelPath)
        self.openModelPathButton.clicked.connect(self.OpenSrModelPath)
        self.downloadModelButton.clicked.connect(self.OpenSrModelDownloadUrl)
        self.downloadModelButton.setToolTip(config.SrModelDownloadUrl)
        self.editReadRulesButton.clicked.connect(partial(self.OpenSrRuleEditor, "look"))
        self.editDownRulesButton.clicked.connect(partial(self.OpenSrRuleEditor, "download"))
        self.openDownloadDir.clicked.connect(partial(self.OpenDir, self.downloadDir))
        self.openCacheDir.clicked.connect(partial(self.OpenDir, self.cacheDir))
        self.openWaifu2xDir.clicked.connect(partial(self.OpenDir, self.waifu2xDir))
        self.openLogDir.clicked.connect(partial(self.OpenDir, self.logLabel))

        self.openProxy.clicked.connect(QtOwner().OpenProxy)
        # TODO
        # self.languageButton3.setVisible(False)

        self.msgLabel.setVisible(False)

        self.prefetchHelpLabels = (
            self.prefetchCountHelp,
            self.crossChapterPrefetchHelp,
            self.prefetchWholeChapterHelp,
            self.showCountHelp
        )
        for label in self.prefetchHelpLabels:
            label.setMouseTracking(True)
            label.setAttribute(Qt.WA_Hover, True)
            label.installEventFilter(self)

        self._settingControlsReady = True
        self.diskRefreshButton.clicked.connect(self.StartUpdateDiskCache)
        self.InitBackupSection()
        self._ConnectScreenSignals()
        self.UpdateRefreshRateInfo()
        #     QScroller.grabGesture(self.scrollArea, QScroller.LeftMouseButtonGesture)

    def InitRefreshRateSection(self):
        """在通用设置「显示缩放」卡片之后插入「界面刷新率」设置区块。"""
        frame = QtWidgets.QFrame(self.scrollAreaWidgetContents)
        frame.setObjectName("refreshRateFrame")
        if hasattr(self, "frame_18"):
            frame.setFont(self.frame_18.font())
        vLayout = QtWidgets.QVBoxLayout(frame)

        self.refreshRateTitleLabel = QtWidgets.QLabel("界面刷新率", frame)
        self.refreshRateTitleLabel.setObjectName("refreshRateTitleLabel")
        if hasattr(self, "label_13"):
            self.refreshRateTitleLabel.setFont(self.label_13.font())
        vLayout.addWidget(self.refreshRateTitleLabel)

        hLayout = QtWidgets.QHBoxLayout()
        self.refreshRateModeLabel = QtWidgets.QLabel("刷新率上限", frame)
        self.refreshRateModeLabel.setObjectName("refreshRateModeLabel")
        hLayout.addWidget(self.refreshRateModeLabel)

        self.refreshRateBox = WheelComboBox(frame)
        self.refreshRateBox.setObjectName("refreshRateBox")
        self.refreshRateBox.setMinimumWidth(220)
        self.refreshRateBox.addItems([
            "自动（上限 144Hz，高刷自动分频）",
            "跟随屏幕刷新率（原生满刷）",
            "60 Hz",
            "120 Hz",
            "144 Hz",
            "180 Hz",
            "240 Hz",
            "480 Hz",
        ])
        self.refreshRateBox.setToolTip(
            "控制滚动与界面动画的目标刷新率上限（不会超过当前窗口所在屏幕的物理刷新率）：\n"
            "• 自动：≤144Hz 屏幕使用原生刷新率，>144Hz（如 240/360/480Hz）自动按整数分频至 ≤144Hz，兼顾丝滑与低占用\n"
            "• 跟随屏幕刷新率：不封顶，按当前窗口所在屏幕的物理刷新率运行（最高 480Hz）\n"
            "• 固定档位：设置目标上限，高刷屏下优先按 VSync 整除分频以减少掉帧与功耗"
        )
        hLayout.addWidget(self.refreshRateBox)
        hLayout.addStretch(1)
        vLayout.addLayout(hLayout)

        self.refreshRateScreenInfoLabel = QtWidgets.QLabel("", frame)
        self.refreshRateScreenInfoLabel.setObjectName("refreshRateScreenInfoLabel")
        self.refreshRateScreenInfoLabel.setWordWrap(True)
        vLayout.addWidget(self.refreshRateScreenInfoLabel)

        self.refreshRateFrame = frame
        insertIdx = self.verticalLayout_4.indexOf(self.frame_18) if hasattr(self, "frame_18") else -1
        if insertIdx >= 0:
            self.verticalLayout_4.insertWidget(insertIdx + 1, frame)
        else:
            self.verticalLayout_4.addWidget(frame)

    @staticmethod
    def _FormatRefreshRateHz(hz: float) -> str:
        val = float(hz)
        if abs(val - round(val)) < 0.05:
            return "{}Hz".format(int(round(val)))
        return "{:.1f}Hz".format(val)

    def _ConnectScreenSignals(self):
        if self._screenSignalsConnected:
            return
        app = QApplication.instance()
        if app is None:
            return
        self._screenSignalsConnected = True
        try:
            app.screenAdded.connect(self._OnScreensChanged)
            app.screenRemoved.connect(self._OnScreensChanged)
            for screen in app.screens():
                try:
                    screen.refreshRateChanged.connect(self._OnScreenRateChanged)
                except Exception:
                    pass
        except Exception:
            pass

    def _BindWindowScreenChanged(self):
        try:
            win = self.window()
            handle = win.windowHandle() if win is not None else None
        except Exception:
            handle = None
        if handle is None or handle is self._windowScreenHandle:
            return
        if self._windowScreenHandle is not None:
            try:
                self._windowScreenHandle.screenChanged.disconnect(self._OnScreenRateChanged)
            except Exception:
                pass
        self._windowScreenHandle = handle
        try:
            handle.screenChanged.connect(self._OnScreenRateChanged)
        except Exception:
            pass

    def _OnScreensChanged(self, screen=None):
        if screen is not None:
            try:
                screen.refreshRateChanged.connect(self._OnScreenRateChanged)
            except Exception:
                pass
        self.UpdateRefreshRateInfo()

    def _OnScreenRateChanged(self, *_):
        self.UpdateRefreshRateInfo()

    def _OnRefreshRateModeChanged(self):
        self.UpdateRefreshRateInfo()

    def UpdateRefreshRateInfo(self):
        if not hasattr(self, "refreshRateScreenInfoLabel"):
            return
        self._BindWindowScreenChanged()
        screens = GetAllScreensInfo()
        parts = []
        for idx, info in enumerate(screens):
            tag = "主屏" if info.get("is_primary") else "屏幕{}".format(idx + 1)
            hzStr = self._FormatRefreshRateHz(info.get("refresh_rate", 60.0))
            model = info.get("model") or ""
            if model and len(screens) > 1:
                parts.append("{}({}) {}".format(tag, model, hzStr))
            else:
                parts.append("{} {}".format(tag, hzStr))
        curScreenHz = GetWidgetRefreshRate(self)
        curTargetHz = GetTargetRefreshRate(self)
        curScreenStr = self._FormatRefreshRateHz(curScreenHz)
        curTargetStr = self._FormatRefreshRateHz(curTargetHz)

        detail = "当前窗口：{} → 实际生效 {}".format(curScreenStr, curTargetStr)
        if curScreenHz > curTargetHz + 0.5:
            ratio = curScreenHz / curTargetHz
            nearestDiv = int(round(ratio))
            if nearestDiv >= 2 and abs(ratio - nearestDiv) <= 0.03 * nearestDiv:
                detail += "（{} 分频）".format(nearestDiv)
        if parts:
            text = "已检测屏幕：{} ｜ {}".format(" / ".join(parts), detail)
        else:
            text = detail
        self.refreshRateScreenInfoLabel.setText(text)

    def showEvent(self, event):
        super(self.__class__, self).showEvent(event)
        self.UpdateRefreshRateInfo()

    def InitBackupSection(self):
        """在设置页末尾追加「配置备份」区块"""
        frame = QtWidgets.QFrame(self.scrollAreaWidgetContents)
        frame.setObjectName("backupFrame")
        hLayout = QtWidgets.QHBoxLayout(frame)
        hLayout.setContentsMargins(14, 12, 14, 12)
        hLayout.setSpacing(10)

        self.backupLabel = QtWidgets.QLabel("配置备份", frame)
        self.exportConfigButton = QtWidgets.QPushButton("导出配置", frame)
        self.importConfigButton = QtWidgets.QPushButton("导入配置", frame)
        self.exportConfigButton.setToolTip("把配置、搜索历史和下载记录打包成一个 zip 文件（内含账号登录凭据，请妥善保管）")
        self.importConfigButton.setToolTip("从导出的 zip 文件恢复配置，恢复后需要重启程序")

        self.exportConfigButton.clicked.connect(self.ExportConfig)
        self.importConfigButton.clicked.connect(self.ImportConfig)

        hLayout.addWidget(self.backupLabel)
        hLayout.addWidget(self.exportConfigButton)
        hLayout.addWidget(self.importConfigButton)
        hLayout.addStretch(1)
        self.verticalLayout_4.addWidget(frame)

    @staticmethod
    def GetBackupFileMap():
        """配置备份包含的文件：{归档内路径: 实际路径}"""
        fileMap = {
            "config/config.ini": os.path.join(Setting.GetConfigPath(), "config.ini"),
            "state/cache_word": os.path.join(Setting.GetStatePath(), "cache_word"),
        }
        for name in ("download.db", "favorite.db", "history.db",
                     "local_read.db", "nas.db", "batch_sr_tool.db"):
            fileMap["state/" + name] = os.path.join(Setting.GetStatePath(), name)
        return fileMap

    def ExportConfig(self):
        path, _ = QFileDialog.getSaveFileName(self, "导出配置", "picacg-config.zip", "Zip(*.zip)")
        if not path:
            return
        try:
            count = self.WriteBackupTo(path)
            QtOwner().ShowMsgOne("已导出 {} 个配置文件到：\n{}\n\n注意：文件内含账号和代理设置，请妥善保管".format(count, path))
        except Exception as es:
            Log.Error(es)
            QtOwner().ShowErrOne("导出配置失败：{}".format(es))

    def WriteBackupTo(self, path):
        """把配置打包写到 path，返回打包的文件数。"""
        import zipfile
        from server.state_db import StateDbWorker
        owner = QtOwner().owner
        if owner is not None and getattr(owner, "downloadView", None) is not None:
            try:
                owner.downloadView.FlushDirtyTasksToDB()
            except Exception as es:
                Log.Warn(f"flush download db before backup failed: {es}")
        StateDbWorker().CheckpointAll()
        tmpPath = path + ".tmp"
        count = 0
        try:
            with zipfile.ZipFile(tmpPath, "w", zipfile.ZIP_DEFLATED) as zf:
                for name, srcPath in self.GetBackupFileMap().items():
                    if not os.path.isfile(srcPath):
                        continue
                    if name.endswith(".db"):
                        snapPath = self.SnapshotSqlite(srcPath)
                        if snapPath:
                            try:
                                zf.write(snapPath, name)
                            finally:
                                if os.path.isfile(snapPath):
                                    os.remove(snapPath)
                            count += 1
                            continue
                    zf.write(srcPath, name)
                    count += 1
            os.replace(tmpPath, path)
        finally:
            if os.path.isfile(tmpPath):
                os.remove(tmpPath)
        return count

    @staticmethod
    def SnapshotSqlite(srcPath):
        """对 SQLite 文件取快照，失败返回 None（由调用方退回普通复制）"""
        import sqlite3
        import tempfile
        snapPath = None
        src = dst = None
        ok = False
        try:
            fd, snapPath = tempfile.mkstemp(suffix=".db")
            os.close(fd)
            src = sqlite3.connect(srcPath)
            dst = sqlite3.connect(snapPath)
            src.backup(dst)
            ok = True
            return snapPath
        except Exception as es:
            Log.Warn("sqlite snapshot failed, fallback to raw copy, {}: {}".format(srcPath, es))
            return None
        finally:
            for con in (dst, src):
                if con is not None:
                    try:
                        con.close()
                    except Exception:
                        pass
            if not ok and snapPath and os.path.isfile(snapPath):
                try:
                    os.remove(snapPath)
                except Exception:
                    pass

    def ReadBackupFrom(self, path):
        """解压并校验备份文件，返回 ({归档内路径: 临时文件路径}, 临时目录)。"""
        import zipfile
        import tempfile
        fileMap = self.GetBackupFileMap()
        tmpDir = tempfile.mkdtemp(prefix="picacg-import-")
        extracted = {}
        try:
            with zipfile.ZipFile(path, "r") as zf:
                for name in zf.namelist():
                    if name not in fileMap:
                        continue
                    data = zf.read(name)
                    if name.endswith(".db") and data[:16] != b"SQLite format 3\x00":
                        raise ValueError("{} 不是有效的数据库文件".format(name))
                    dest = os.path.join(tmpDir, name.replace("/", "_"))
                    with open(dest, "wb") as f:
                        f.write(data)
                    extracted[name] = dest
            if not extracted:
                raise ValueError("压缩包里没有可导入的配置文件")
            return extracted, tmpDir
        except Exception:
            import shutil
            shutil.rmtree(tmpDir, ignore_errors=True)
            raise

    def RestoreConfig(self, extracted):
        """把解压好的文件替换到位；任一步失败，回滚所有已替换的文件"""
        import shutil
        import sqlite3
        from server.state_db import StateDbWorker
        owner = QtOwner().owner
        if owner is not None and getattr(owner, "downloadView", None) is not None:
            try:
                owner.downloadView.FlushDirtyTasksToDB()
            except Exception as es:
                Log.Warn(f"flush download db before restore failed: {es}")
        StateDbWorker().PauseAndCloseAll()
        fileMap = self.GetBackupFileMap()
        backups = {}
        created = []
        try:
            for name, tmpPath in extracted.items():
                destPath = fileMap[name]
                os.makedirs(os.path.dirname(destPath), exist_ok=True)
                existed = os.path.isfile(destPath)
                if existed:
                    if name.endswith(".db"):
                        snap = self.SnapshotSqlite(destPath)
                        if snap:
                            try:
                                with open(snap, "rb") as f:
                                    backups[destPath] = f.read()
                            finally:
                                if os.path.isfile(snap):
                                    os.remove(snap)
                        else:
                            with open(destPath, "rb") as f:
                                backups[destPath] = f.read()
                    else:
                        with open(destPath, "rb") as f:
                            backups[destPath] = f.read()
                else:
                    created.append(destPath)
                if name.endswith(".db") and existed:
                    src = dst = None
                    try:
                        src = sqlite3.connect(tmpPath)
                        dst = sqlite3.connect(destPath)
                        src.backup(dst)
                    finally:
                        for con in (dst, src):
                            if con is not None:
                                try:
                                    con.close()
                                except Exception:
                                    pass
                else:
                    if name.endswith(".db"):
                        for suffix in ("-wal", "-shm"):
                            sidecar = destPath + suffix
                            if os.path.isfile(sidecar):
                                try:
                                    os.remove(sidecar)
                                except Exception:
                                    pass
                    shutil.copyfile(tmpPath, destPath)
        except Exception:
            for destPath in created:
                try:
                    if os.path.isfile(destPath):
                        os.remove(destPath)
                except Exception as es:
                    Log.Error(es)
            for destPath, data in backups.items():
                try:
                    if destPath.endswith(".db") and os.path.isfile(destPath):
                        import tempfile
                        fd, rTmp = tempfile.mkstemp(suffix=".db")
                        os.close(fd)
                        src = dst = None
                        try:
                            with open(rTmp, "wb") as f:
                                f.write(data)
                            src = sqlite3.connect(rTmp)
                            dst = sqlite3.connect(destPath)
                            src.backup(dst)
                        finally:
                            for con in (dst, src):
                                if con is not None:
                                    try:
                                        con.close()
                                    except Exception:
                                        pass
                            if os.path.isfile(rTmp):
                                try:
                                    os.remove(rTmp)
                                except Exception:
                                    pass
                    else:
                        with open(destPath, "wb") as f:
                            f.write(data)
                except Exception as es:
                    Log.Error(es)
            raise

    def ImportConfig(self):
        path, _ = QFileDialog.getOpenFileName(self, "导入配置", "", "Zip(*.zip)")
        if not path:
            return
        try:
            extracted, tmpDir = self.ReadBackupFrom(path)
        except Exception as es:
            Log.Error(es)
            QtOwner().ShowErrOne("导入配置失败：{}".format(es))
            return
        try:
            from component.dialog.bika_message_dialog import BikaMessageDialog
            if not BikaMessageDialog.Confirm(
                self, "导入配置",
                "导入会覆盖当前配置，程序需要重启。\n\n"
                "注意：压缩包只含配置和记录（账号、收藏、下载清单等），"
                "不含漫画文件本身；如果原来的下载目录在这台电脑上不存在，"
                "导入后请到「下载与缓存」里重新选择。\n\n是否继续？",
            ):
                return
            self.RestoreConfig(extracted)
            QtOwner().ShowMsgOne("已导入 {} 个配置文件，请重启程序后生效".format(len(extracted)))
        except Exception as es:
            Log.Error(es)
            QtOwner().ShowErrOne("导入配置失败，已保留原配置：{}".format(es))
        finally:
            import shutil
            shutil.rmtree(tmpDir, ignore_errors=True)
        #     QScroller.grabGesture(self.scrollArea, QScroller.LeftMouseButtonGesture)
    #     self.grabGestureBox.installEventFilter(self)
    #
    def eventFilter(self, watched, event) -> bool:
        if watched in getattr(self, "prefetchHelpLabels", ()):
            if event.type() in (QEvent.Enter, QEvent.HoverEnter, QEvent.ToolTip):
                position = watched.mapToGlobal(watched.rect().bottomLeft())
                QToolTip.showText(position, watched.toolTip(), watched)
                return event.type() == QEvent.ToolTip
            if event.type() in (QEvent.Leave, QEvent.HoverLeave):
                QToolTip.hideText()
        return super(self.__class__, self).eventFilter(watched, event)

    def MoveToLabel(self, label):
        p = label.pos()
        self.scrollArea.vScrollBar.ScrollTo(p.y())
        return

    def CheckMsgLabel(self, notify=True):
        isNeed = False
        for name in dir(Setting):
            setItem = getattr(Setting, name)
            if isinstance(setItem, SettingValue):
                if setItem.isNeedReset:
                    if setItem.value != setItem.setV:
                        isNeed = True
        if isNeed:
            self.msgLabel.setVisible(True)
            if notify:
                QtOwner().ShowErrOne(Str.GetStr(Str.NeedResetSave))
        else:
            self.msgLabel.setVisible(False)
        return

    def _CreateSettingBindings(self):
        return (
            BindRadio(Setting.ThemeIndex, self.themeGroup,
                      (self.themeButton0, self.themeButton1, self.themeButton2),
                      lambda: self.SetTheme()),
            BindIndex(Setting.ThemeColorIndex, self.colorBox, after_save=lambda: self.SetTheme()),
            BindIndex(Setting.RefreshRateMode, self.refreshRateBox, after_save=self._OnRefreshRateModeChanged),
            BindIndex(Setting.DialogButtonStyle, self.dialogButtonStyleBox),
            BindRadio(Setting.Language, self.languageGroup,
                      (self.languageButton0, self.languageButton1, self.languageButton2, self.languageButton3),
                      lambda: self.SetLanguage()),
            BindRadio(Setting.LogIndex, self.logGroup,
                      (self.logutton0, self.logutton1, self.logutton2),
                      lambda: Log.UpdateLoggingLevel()),
            BindRadio(Setting.IsHttpProxy, self.proxyGroup, (self.proxy0, self.proxy1, self.proxy2, self.proxy3)),
            BindRadio(Setting.SaveNameType, self.saveNameGroup,
                      (self.saveNameButton0, self.saveNameButton1, self.saveNameButton2)),
            BindRadio(Setting.ShowCloseType, self.showCloseButtonGroup, (self.showCloseButton0, self.showCloseButton1)),
            BindCheck(Setting.IsNotShowCloseTip, self.notShowCloseTipBox),
            BindCheck(Setting.IsUseScaleFactor, self.mainScaleBox),
            BindCheck(Setting.IsUpdate, self.checkBox_IsUpdate),
            BindCheck(Setting.IsOpenWaifu, self.readCheckBox),
            BindCheck(Setting.PreDownWaifu2x, self.preDownWaifu2x),
            BindCheck(Setting.CoverIsOpenWaifu, self.coverCheckBox),
            BindCheck(Setting.DownloadAuto, self.downAuto),
            BindCheck(Setting.IsOpenOpenGL, self.openglBox),
            BindCheck(Setting.CrossChapterPrefetch, self.crossChapterPrefetch),
            BindCheck(Setting.PrefetchWholeChapter, self.prefetchWholeChapter),
            BindCheck(Setting.IsOpenMemCache, self.openMemBox, self._UpdateCacheSetting),
            BindCheck(Setting.IsOpenDiskCache, self.openDiskBox, self._UpdateCacheSetting),
            BindLine(Setting.HttpProxy, self.httpEdit),
            BindLine(Setting.Sock5Proxy, self.sockEdit),
            BindLine(Setting.Waifu2xModelPath, self.waifu2xModelPathEdit, after_save=self._OnSrModelPathChanged),
            BindIndex(Setting.DownloadCoverLv, self.coverLvBox),
            BindIndex(Setting.Waifu2xCpuCore, self.threadSelect,
                      lambda value: self._SetIndexChoice(self.threadSelect, value, config.UseCpuNum)),
            BindIndex(Setting.TitleLine, self.titleLineBox),
            BindIndex(Setting.NotCategoryShow, self.categoryBox),
            BindIndex(Setting.FontStyle, self.fontStyle, lambda value: self.fontStyle.setCurrentIndex(int(value))),
            BindIndex(Setting.Waifu2xTileSize, self.tileComboBox),
            BindIndex(Setting.ProcThreadNum, self.procThreadNum),
            BindValue(Setting.SelectEncodeGpu, self.encodeSelect,
                      lambda value: self._SetTextChoice(self.encodeSelect, value, config.EncodeGpu)),
            BindValue(Setting.FontName, self.fontBox,
                      lambda value: self._SetTextChoice(self.fontBox, self._FontChoiceValue(value))),
            BindValue(Setting.FontSize, self.fontSize,
                      lambda value: self._SetTextChoice(self.fontSize, self._FontChoiceValue(value))),
            BindSpin(Setting.ScaleFactor, self.scaleBox),
            BindSpin(Setting.CoverSize, self.coverSize),
            BindSpin(Setting.CategorySize, self.categorySize),
            BindSpin(Setting.CoverMaxNum, self.coverMaxBox),
            BindSpin(Setting.PicturePrefetchCount, self.prefetchCount),
            BindSpin(Setting.PicturePrefetchFrontCount, self.prefetchFrontCount),
            BindSpin(Setting.PictureShowCount, self.showCount),
            BindSpin(Setting.PictureShowFrontCount, self.showFrontCount),
            BindSpin(Setting.MemCacheSize, self.memBox, after_save=self._UpdateCacheSetting),
            BindSpin(Setting.DiskCacheSize, self.diskBox, after_save=self._UpdateCacheSetting),
            BindSpin(Setting.DiskCacheDay, self.diskDayBox, after_save=self._UpdateCacheSetting),
            BindSpin(Setting.CoverLookScale, self.coverScale, float),
        )

    def _ConnectSettingBindings(self):
        if self._settingBindingsConnected:
            return
        for binding in self._settingBindings:
            binding.signal.connect(partial(self._SaveSettingBinding, binding))
        for setting, button in self._modelBindings:
            button.clicked.connect(partial(self._OpenModelSelection, setting, button))
        self._settingBindingsConnected = True

    def _SaveSettingBinding(self, binding, *_):
        value = binding.read()
        if value is None:
            return
        self._SaveSettingValue(binding.setting, value, binding.after_save)

    def _SaveSettingValue(self, setting, value, after_save=None):
        setting.SetValue(value)
        if after_save is not None:
            after_save()
        QtOwner().ShowMsgOne(Str.GetStr(Str.SaveSuc))
        self.CheckMsgLabel()

    # 登录代理页仍复用这三个入口，保留兼容并共用保存逻辑。
    def ButtonClickEvent(self, setItem, button):
        match = re.search(r"\d+", button.objectName())
        if match is None:
            self.CheckMsgLabel()
            return
        after_save = next((binding.after_save for binding in self._settingBindings
                           if binding.setting is setItem), None)
        self._SaveSettingValue(setItem, int(match.group()), after_save)

    def CheckButtonEvent(self, setItem, button):
        self._SaveSettingValue(setItem, int(button.isChecked()))

    def LineEditEvent(self, setItem, lineEdit):
        self._SaveSettingValue(setItem, lineEdit.text())

    def _OpenModelSelection(self, setting, button, *_):
        QtOwner().OpenSrSelectModel(setting.value, partial(self._SaveModelSelection, setting, button))

    def _SaveModelSelection(self, setting, button, modelName):
        setting.SetValue(modelName)
        button.setText(modelName)
        button.setToolTip(self._FormatModelButtonTooltip(modelName))
        return modelName

    @staticmethod
    def _FormatModelButtonTooltip(modelName):
        from tools.sr_models import SrModelManager
        meta = SrModelManager.GetModelMeta(modelName)
        if meta is None:
            return modelName or ""
        avail = SrModelManager.IsModelFilesAvailable(meta)
        status = "本地权重已就绪" if avail else "未检测到本地权重文件"
        return "{} ({}, {}x, {}, {})\n{}\n{}".format(
            meta.display_name, meta.series, meta.scale, meta.denoise, meta.speed, status, meta.description
        )

    def _UpdateModelButtonTooltips(self):
        for setting, button in self._modelBindings:
            button.setToolTip(self._FormatModelButtonTooltip(setting.setV))

    def _OnSrModelPathChanged(self):
        from tools.sr_models import SrModelManager
        SrModelManager.ApplyModelPath()
        self.UpdateSrModelPathStatus()
        self._UpdateModelButtonTooltips()
        self.UpdateSrRuleSummary()

    def OpenSrRuleEditor(self, scene="look"):
        QtOwner().OpenSrRuleEditor(scene=scene, callBack=self._OnSrRulesSaved)

    def _OnSrRulesSaved(self, scene="look"):
        self.UpdateSrRuleSummary()
        QtOwner().ShowMsgOne(Str.GetStr(Str.SaveSuc))

    def UpdateSrRuleSummary(self):
        if not hasattr(self, "editReadRulesButton"):
            return
        from tools.sr_rules import SrRuleEngine
        self.editReadRulesButton.setEnabled(True)
        self.editReadRulesButton.setToolTip(SrRuleEngine.FormatSummary(scene="look"))
        self.editDownRulesButton.setEnabled(True)
        self.editDownRulesButton.setToolTip(SrRuleEngine.FormatSummary(scene="download"))
        owner = QtOwner().owner
        if owner is not None and getattr(owner, "readView", None) is not None:
            qt_tool = getattr(owner.readView, "qtTool", None)
            if qt_tool is not None and hasattr(qt_tool, "SyncSrRuleModeUi"):
                qt_tool.SyncSrRuleModeUi()

    def SelectSrModelPath(self):
        from tools.sr_models import SrModelManager
        start_dir = SrModelManager.GetEffectiveModelPath()
        if start_dir and not os.path.isdir(start_dir):
            start_dir = os.path.dirname(start_dir) or ""
        url = QFileDialog.getExistingDirectory(self, Str.GetStr(Str.SelectFold), start_dir)
        if url:
            url = os.path.normpath(url)
            with self._BlockSettingSignals():
                self.waifu2xModelPathEdit.setText(url)
            self._SaveSettingValue(Setting.Waifu2xModelPath, url, self._OnSrModelPathChanged)

    def OpenSrModelPath(self):
        from tools.sr_models import SrModelManager
        target = SrModelManager.GetEffectiveModelPath()
        if target and os.path.isdir(target):
            QDesktopServices.openUrl(QUrl.fromLocalFile(target))
        else:
            QtOwner().ShowErrOne("模型目录不存在：{}".format(target))

    def OpenSrModelDownloadUrl(self):
        QDesktopServices.openUrl(QUrl(config.SrModelDownloadUrl))

    def UpdateSrModelPathStatus(self):
        if not hasattr(self, "modelPathStatusLabel"):
            return
        from tools.sr_models import SrModelManager
        configured = (Setting.Waifu2xModelPath.value or "").strip()
        effective = SrModelManager.GetEffectiveModelPath()
        avail, total = SrModelManager.CountAvailableModels(effective)
        if not os.path.isdir(effective):
            if configured:
                text = "目录不存在：{}".format(effective)
                role = "danger"
            else:
                text = "默认模型目录尚未创建，请下载模型包并放到默认目录（{}）".format(effective)
                role = "warning"
        elif avail > 0:
            label = "目录" if configured else "默认目录"
            text = "已检测到 {}/{} 个可用模型（{}：{}）".format(avail, total, label, effective)
            role = "success"
        else:
            text = "未在目录中检测到有效模型文件（需包含 waifu2x / janai 等子目录）：{}".format(effective)
            role = "warning"
        self.modelPathStatusLabel.setText(text)
        if self.modelPathStatusLabel.property("role") != role:
            self.modelPathStatusLabel.setProperty("role", role)
            style = self.modelPathStatusLabel.style()
            if style is not None:
                style.unpolish(self.modelPathStatusLabel)
                style.polish(self.modelPathStatusLabel)

    def SwitchCurrent(self, **kwargs):
        self.InitSetting()
        self.UpdateCacheLabe()
        self.UpdateRefreshRateInfo()
        return

    def StartUpdateDiskCache(self):
        self.diskRefreshButton.setEnabled(False)
        self.diskLabel.setText(str(-1))
        from task.task_cache import TaskCache
        TaskCache().InitDiskCache()

    def _UpdateCacheSetting(self):
        from task.task_cache import TaskCache
        TaskCache().UpdateSetting()
        self.UpdateCacheLabe()

    def UpdateCacheLabe(self):
        self.diskRefreshButton.setEnabled(True)
        from task.task_cache import TaskCache
        self.memLabel.setText(str(TaskCache().GetMemSize()))
        self.diskLabel.setText(str(TaskCache().GetDiskSize()))

    def LoadSetting(self):
        self.InitSetting()
        self.SetTheme()
        self.SetLanguage()
        # from server.server import Server
        # Server().UpdateProxy()
        # self.SetSock5Proxy()
        return

    def ExitSaveSetting(self, mainQsize):
        return

    @contextmanager
    def _BlockSettingSignals(self):
        controlTypes = (QtWidgets.QAbstractButton, QtWidgets.QButtonGroup,
                        QtWidgets.QComboBox, QtWidgets.QAbstractSpinBox,
                        QtWidgets.QLineEdit)
        with ExitStack() as stack:
            for control in self.findChildren(QObject):
                if isinstance(control, controlTypes):
                    stack.enter_context(QSignalBlocker(control))
            yield

    @staticmethod
    def _FontChoiceValue(value):
        if value in ("", "默认", "默認", "Default"):
            return ""
        return str(value)

    @staticmethod
    def _SetTextChoice(comboBox, value, fallback=""):
        index = comboBox.findData(value)
        if index < 0:
            index = comboBox.findData(fallback)
        if index >= 0:
            comboBox.setCurrentIndex(index)

    @staticmethod
    def _SetIndexChoice(comboBox, value, fallback=0):
        index = value if 0 <= value < comboBox.count() else fallback
        if 0 <= index < comboBox.count():
            comboBox.setCurrentIndex(index)

    def InitSetting(self):
        self._LoadSettingBindings()
        self.SetDownloadLabel()
        self.UpdateRefreshRateInfo()
        self.UpdateSrModelPathStatus()
        self.UpdateSrRuleSummary()
        self.CheckMsgLabel(notify=False)

    def _LoadSettingBindings(self, controls=None):
        # 回填展示待生效值，不能通过控件信号覆盖用户已经保存的设置。
        with self._BlockSettingSignals():
            for binding in self._settingBindings:
                if controls is None or binding.control in controls:
                    binding.write(binding.setting.setV)
            for setting, button in self._modelBindings:
                if controls is None or button in controls:
                    button.setText(setting.setV)
                    button.setToolTip(self._FormatModelButtonTooltip(setting.setV))

    def retranslateUi(self, SettingNew):
        with self._BlockSettingSignals():
            Ui_SettingNew.retranslateUi(self, SettingNew)
        if self._settingControlsReady:
            self.InitSetting()
        else:
            self.SetDownloadLabel()

    # def SetSock5Proxy(self):
    #     try:
    #         import socket
    #         if not QtOwner().backSock:
    #             QtOwner().backSock = socket.socket
    #         if Setting.IsHttpProxy.value == 2 and Setting.Sock5Proxy.value:
    #             data = Setting.Sock5Proxy.value.replace("http://", "").replace("https://", "").replace("sock5://", "").replace("socks5://", "")
    #             data = data.split(":")
    #             if len(data) == 2:
    #                 host = data[0]
    #                 port = data[1]
    #                 socks.set_default_proxy(socks.SOCKS5, host, int(port))
    #                 socket.socket = socks.socksocket
    #             else:
    #                 QtOwner().ShowMsg(Str.GetStr(Str.Sock5Error))
    #         else:
    #             socks.set_default_proxy()
    #             socket.socket = QtOwner().backSock
    #     except Exception as es:
    #         Log.Error(es)
    #         QtOwner().ShowMsg(Str.GetStr(Str.Sock5Error))

    def SetLanguage(self):
        language = Setting.Language.value

        # Auto
        if language == 0:
            locale = QLocale.system().name()
            Log.Info("Init translate {}".format(locale))
            if locale[:3].lower() == "zh_":
                if locale.lower() == "zh_cn":
                    language = 1
                else:
                    language = 2
            else:
                # TODO
                language = 3
                # language = 2

        if language == Setting.Language.autoValue:
            return

        Setting.Language.autoValue = language

        if language == 1:
            QtOwner().app.removeTranslator(self.translate)
        elif language == 2:
            self.translate.load(":/file/tr/tr_hk.qm")
            QtOwner().app.installTranslator(self.translate)
        else:
            self.translate.load(":/file/tr/tr_en.qm")
            QtOwner().app.installTranslator(self.translate)
        Str.Reload()
        QtOwner().owner.RetranslateUi()

    def SetTheme(self):
        themeId = Setting.ThemeIndex.value
        if themeId == 0:
            themeId = self.GetSysColor()

        colorId = Setting.ThemeColorIndex.value
        if self._appliedTheme == (themeId, colorId):
            return

        self._appliedTheme = (themeId, colorId)
        Setting.ThemeIndex.autoValue = themeId

        if themeId == 1:
            if colorId == 0:
                f = QFile(":/file/theme/dark_orange.qss")
            else:
                f = QFile(":/file/theme/dark_pink.qss")
        else:
            if colorId == 0:
                f = QFile(":/file/theme/light_orange.qss")
            else:
                f = QFile(":/file/theme/light_pink.qss")
        f.open(QFile.ReadOnly)
        data = str(f.readAll(), encoding='utf-8')
        f.close()
        if Setting.FontName.value:
            data = data.replace("/*replace*/", "font-family: {};".format(Setting.FontName.value))
        app = QtOwner().app
        if app is not None:
            app.setStyleSheet(data)
        self.SetSettingTheme(themeId)
        owner = QtOwner().owner if getattr(QtOwner(), "_owner", None) is not None else None
        if owner is not None:
            for attr, method in (
                ("navigationWidget", "RefrshTheme"),
                ("localReadView", "RefreshTheme"),
                ("bookInfoView", "RefreshTheme"),
                ("bookInfoView2", "RefreshTheme"),
                ("gameInfoView", "RefreshTheme"),
                ("loginNewView", "RefreshTheme"),
                ("helpView", "RefreshTheme"),
                ("batchSrView", "RefreshTheme"),
            ):
                view = getattr(owner, attr, None)
                if view is not None and hasattr(view, method):
                    getattr(view, method)()
            readView = getattr(owner, "readView", None)
            if readView is not None:
                scrollArea = getattr(readView, "scrollArea", None)
                if scrollArea is not None and hasattr(scrollArea, "update_backgroud"):
                    scrollArea.update_backgroud()
            from component.label.comic_label import ComicLabel
            ComicLabel.ResetThemeCache()
            from component.list.comic_item_delegate import ComicItemDelegate
            ComicItemDelegate.ResetThemeCache()
            if hasattr(owner, "RefreshTheme"):
                owner.RefreshTheme()

    def SetSettingTheme(self, themId):
        self.scrollArea.setStyleSheet("")

    def GetSysColor(self):
        # TODO KDE如何获取系统颜色
        if sys.platform == "win32":
            return self.GetWinSysColor() + 1
        elif sys.platform == "darwin":
            return self.GetMacOsSysColor()
        return 1

    def GetWinSysColor(self):
        try:
            path = "HKEY_CURRENT_USER\SOFTWARE\Microsoft\Windows\CurrentVersion\Themes\Personalize"
            key = "AppsUseLightTheme"
            settings = QSettings(path, QSettings.NativeFormat)
            value = settings.value(key, 0)
            return value
        except Exception as es:
            Log.Error(es)
        return 1

    def GetMacOsSysColor(self):
        try:
            import subprocess
            cmd = "defaults read -g AppleInterfaceStyle"
            results = subprocess.getoutput(cmd)
            if results == "Dark":
                return 1
            else:
                return 2
        except Exception as es:
            Log.Error(es)
        return 1

    def SaveSetting(self):
        return

    def SelectSavePath(self):
        url = QFileDialog.getExistingDirectory(self, Str.GetStr(Str.SelectFold))
        if url:
            Setting.SavePath.SetValue(url)
        self.SetDownloadLabel()

    def SelectSaveLogPath(self):
        url = QFileDialog.getExistingDirectory(self, Str.GetStr(Str.SelectFold))
        if url:
            Setting.LogDirPath.SetValue(url)
            Log.Init()

        self.SetDownloadLabel()

    def SetDownloadLabel(self):
        url = Setting.SavePath.value
        if not url:
            url = "./"
        self.downloadDir.setText(os.path.join(url, config.SavePathDir))
        self.cacheDir.setText(Setting.GetCachePath())
        self.waifu2xDir.setText(os.path.join(Setting.GetCachePath(), config.Waifu2xPath))

        self.logLabel.setText(Setting.GetLogPath())

    def OpenDir(self, label):
        QDesktopServices.openUrl(QUrl.fromLocalFile(label.text()))
        return

    def SetGpuInfos(self, gpuInfo, cpuNum):
        self.gpuInfos = gpuInfo
        config.EncodeGpu = Setting.SelectEncodeGpu.value
        if not self.gpuInfos:
            config.EncodeGpu = "CPU"
        elif not config.EncodeGpu or (config.EncodeGpu != "CPU" and config.EncodeGpu not in self.gpuInfos):
            config.EncodeGpu = self.gpuInfos[0]
        config.Encode = -1 if config.EncodeGpu == "CPU" else self.gpuInfos.index(config.EncodeGpu)
        config.UseCpuNum = Setting.Waifu2xCpuCore.value
        if config.UseCpuNum > cpuNum:
            config.UseCpuNum = cpuNum

        # 硬件变化只调整本次运行的选择，不改写用户的待生效偏好。
        with self._BlockSettingSignals():
            self.encodeSelect.clear()
            for info in self.gpuInfos:
                self.encodeSelect.addItem(info, info)
            self.encodeSelect.addItem("CPU", "CPU")

            autoText = self.threadSelect.itemText(0)
            self.threadSelect.clear()
            self.threadSelect.addItem(autoText)
            for i in range(cpuNum):
                self.threadSelect.addItem(str(i + 1))
            self._LoadSettingBindings((self.encodeSelect, self.threadSelect))

        Log.Warn("waifu2x GPU: " + str(self.gpuInfos) + ",select: " + str(config.EncodeGpu) + ",use cpu num: " + str(config.UseCpuNum))
        return

    def GetGpuName(self):
        return config.EncodeGpu
        # index = config.Encode
        # if index >= len(self.gpuInfos) or index < 0:
        #     return "GPU"
        # return self.gpuInfos[index]

    def OpenWaifu2xHelp(self):
        QDesktopServices.openUrl(QUrl(config.Waifu2xUrl))
