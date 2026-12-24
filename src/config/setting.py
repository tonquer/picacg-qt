import os
import shutil
import sys

from config import config


class SettingValue:
    def __init__(self, tag, defaultV, isNeedReset, des=None):
        self.tag = tag                 # 分类
        self._value = defaultV          # 生效值
        self.setV = defaultV           # 设置的值
        self.defaultV = defaultV       # 默认值
        self.isNeedReset = isNeedReset       # 是否重启生效
        self.des = des          # 描述
        self.autoValue = 0      # 选自动时，自动生效的值
        self.name = ""

    def __lt__(self, other):
        raise OverflowError

    def __gt__(self, other):
        raise OverflowError

    def __eq__(self, other):
        if isinstance(other, SettingValue):
            return id(self) == id(other)
        raise OverflowError

    @property
    def value(self):
        return self._value

    def InitValue(self, value, name):
        value = self.GetSettingV(value, self.defaultV)
        self._value = value
        self.setV = value
        self.name = name
        return

    @staticmethod
    def GetSettingV(v, defV=None):
        try:
            if v is not None:
                if isinstance(defV, bool):
                    if isinstance(v, bool):
                        return v
                    if isinstance(v, str):
                        low = v.strip().lower()
                        if low in ("true", "1"):
                            return True
                        if low in ("false", "0"):
                            return False
                        return defV
                    return bool(v)
                elif isinstance(defV, int):
                    if isinstance(v, bool):
                        return 1 if v else 0
                    if isinstance(v, str):
                        if v == "":
                            return defV
                        if v == "true" or v == "True":
                            return 1
                        elif v == "false" or v == "False":
                            return 0
                    return int(v)
                elif isinstance(defV, float):
                    if v == "":
                        return defV
                    return float(v)
                elif isinstance(defV, list) and isinstance(v, str):
                    return [v] if v else defV
                elif isinstance(defV, str) and isinstance(v, list):
                    return ",".join(str(x) for x in v)
                else:
                    return v
            return defV
        except Exception as es:
            from tools.log import Log
            Log.Error(es)
        return defV

    def GetIndexV(self):
        if not isinstance(self.des, list):
            return ""
        if self._value >= len(self.des):
            return ""
        return self.des[self._value]

    def SetValue(self, value):
        if self.setV == value and self._value == value:
            return

        self.setV = value
        if not self.isNeedReset:
            self._value = value
            self.autoValue = 0
        Setting.SaveSettingV(self)


class Setting:
    # 通用设置
    IsUpdate = SettingValue("GeneraSetting", 1, False)
    Language = SettingValue("GeneraSetting", 0, False, ["Auto", "zh", "hk", "en"])  # ch-zh ch-hk eu
    ThemeIndex = SettingValue("GeneraSetting", 0, False, ["Auto", "dark", "light"])  #
    ThemeColorIndex = SettingValue("GeneraSetting", 1, False)  # 0:橙色, 1:粉色(默认)
    DialogButtonStyle = SettingValue("GeneraSetting", 0, False, ["Auto", "win", "mac"])  # 0:跟随系统, 1:Windows(左确定右取消), 2:macOS(左取消右确定)
    LogIndex = SettingValue("GeneraSetting", 0, False, ["warn", "info", "debug"])  # Warn Info Debug

    LogDirPath = SettingValue("GeneraSetting", "", False)

    CoverSize = SettingValue("GeneraSetting", 100, False)  #
    TitleLine = SettingValue("GeneraSetting", 2, False)  #
    NotCategoryShow = SettingValue("GeneraSetting", 0, False)  #
    DownloadCoverLv = SettingValue("GeneraSetting", 0, False)  #

    CategorySize = SettingValue("GeneraSetting", 80, False)  #
    # ScaleLevel = SettingValue("GeneraSetting", 0, True, ["Auto", 100, 125, 150, 175, 200])
    IsUseScaleFactor = SettingValue("GeneraSetting", 0, True)
    ScaleFactor = SettingValue("GeneraSetting", 100, True)

    # IsUseTitleBar = SettingValue("GeneraSetting", 1, True)

    FontName = SettingValue("GeneraSetting", "", True)
    FontSize = SettingValue("GeneraSetting", "", True)
    FontStyle = SettingValue("GeneraSetting", 0, True)

    IsNotShowCloseTip = SettingValue("GeneraSetting", 0, False)
    ShowCloseType = SettingValue("GeneraSetting", 0, False)

    # 代理设置
    IsHttpProxy = SettingValue("ProxySetting", 0, False, ["", "Http", "Sock5", "system"])
    HttpProxy = SettingValue("ProxySetting", "", False)
    Sock5Proxy = SettingValue("ProxySetting", "", False)
    ChatProxy = SettingValue("ProxySetting", 0, False)
    PreferCDNIP = SettingValue("ProxySetting", "104.18.227.172", False)
    PreferCDNList = SettingValue("ProxySetting", "104.18.227.172,104.16.16.230,104.16.108.62,104.24.169.89,104.19.229.139,104.21.73.214", False)
    IsUseHttps = SettingValue("ProxySetting", 1, False)
    PreIpv6 = SettingValue("ProxySetting", 0, False)
    LastProxyResult = SettingValue("ProxySetting", {}, False)
    # IsUseSniPretend = SettingValue("ProxySetting", 1, False)
    ProxyIpLastList =  SettingValue("ProxySetting", "", False)
    BestCfIpLastList =  SettingValue("ProxySetting", "", False)
    ProxyIpValue =  SettingValue("ProxySetting", "", False)

    ProxySelectIndex = SettingValue("ProxySetting", 1, False)
    ProxyImgSelectIndex = SettingValue("ProxySetting", 1, False)
    PreferCDNIPImg = SettingValue("ProxySetting", "104.18.227.172", False)
    ApiTimeOut = SettingValue("ProxySetting", 1, False, [2, 5, 7, 10])
    ImgTimeOut = SettingValue("ProxySetting", 1, False, [2, 5, 7, 10, 15])
    IsUseApi26 = SettingValue("ProxySetting", 0, False)
    LastIpResult = SettingValue("ProxySetting", {}, False)
    ProxyIpCountry = SettingValue("ProxySetting", "", False)

    IsOpenDoh = SettingValue("ProxySetting", 0, False)
    DohAddress = SettingValue("ProxySetting", "https://parse.jpacg.cc/parse", False)
    EnableDoh = SettingValue("ProxySetting", 1, False)
    DohPreferIpv6 = SettingValue("ProxySetting", 0, False)
    EnableEch = SettingValue("ProxySetting", 1, False)
    # EchValue = SettingValue("ProxySetting", "", False)
    # IsOpenHTTP3 = SettingValue("ProxySetting", 0, False)

    NewProxySelectIndex = SettingValue("ProxySetting", 1, False)
    # 下载与缓存
    IsInitSave = SettingValue("DownloadSetting", 0, False)
    SavePath = SettingValue("DownloadSetting", "", False)
    SaveNameType = SettingValue("DownloadSetting", 0, False)
    IsOpenMemCache = SettingValue("DownloadSetting", 1, False)
    MemCacheSize = SettingValue("DownloadSetting", 512, False)
    IsOpenDiskCache = SettingValue("DownloadSetting", 0, False)
    DiskCacheSize = SettingValue("DownloadSetting", 10240, False)
    DiskCacheDay = SettingValue("DownloadSetting", 30, False)
    DownloadConvertFmt = SettingValue("DownloadSetting", "", False)

    # 超分设置
    Waifu2xModelPath = SettingValue("Waifu2xSetting", "", False)
    SelectEncodeGpu = SettingValue("Waifu2xSetting", "", True)
    Waifu2xCpuCore = SettingValue("Waifu2xSetting", 0, True)
    Waifu2xTileSize = SettingValue("Waifu2xSetting", 0, False, [0, 200, 100, 32])
    ProcThreadNum = SettingValue("Waifu2xSetting", 0, False, [0, 1, 2, 3, 4, 5, 6, 7, 8])

    # 封面超分
    CoverIsOpenWaifu = SettingValue("Waifu2xSetting", 0, False)
    CoverMaxNum = SettingValue("Waifu2xSetting", 400, False)
    CoverLookModel = SettingValue("Waifu2xSetting", 0, False)
    CoverLookModelName = SettingValue("Waifu2xSetting", "MODEL_WAIFU2X_ANIME_UP2X_DENOISE3X", False)
    # CoverLookModel = SettingValue("Waifu2xSetting", 0, False)
    # CoverLookNoise = SettingValue("Waifu2xSetting", 3, False)
    CoverLookScale = SettingValue("Waifu2xSetting", 2.0, False)

    IsOpenWaifu = SettingValue("Waifu2xSetting", 0, False)
    LookMaxNum = SettingValue("Waifu2xSetting", 4096, False)
    LookModelName = SettingValue("Waifu2xSetting", "MODEL_WAIFU2X_ANIME_UP2X_DENOISE3X", False)
    # LookModel = SettingValue("Waifu2xSetting", 0, False)
    # LookNoise = SettingValue("Waifu2xSetting", 3, False)
    LookScale = SettingValue("Waifu2xSetting", 2.0, False)
    LookUseSrRules = SettingValue("Waifu2xSetting", 1, False)
    LookSrRules = SettingValue("Waifu2xSetting", "", False)

    DownloadAuto = SettingValue("Waifu2xSetting", 0, False)
    DownloadModelName = SettingValue("Waifu2xSetting", "MODEL_WAIFU2X_CUNET_UP2X_DENOISE3X", False)
    # DownloadModel = SettingValue("Waifu2xSetting", 1, False)
    # DownloadNoise = SettingValue("Waifu2xSetting", 3, False)
    DownloadScale = SettingValue("Waifu2xSetting", 2.0, False)
    DownloadUseSrRules = SettingValue("Waifu2xSetting", 1, False)
    DownloadSrRules = SettingValue("Waifu2xSetting", "", False)

    # 看图设置
    LookReadMode = SettingValue("ReadSetting", 1, False)
    LookReadFull = SettingValue("ReadSetting", 0, False)
    ScrollSpeed = SettingValue("ReadSetting", 50, False)
    TurnSpeed = SettingValue("ReadSetting", 5000, False)
    ScrollInitSpeed = SettingValue("ReadSetting", 200, False)
    # ScrollTime = SettingValue("ReadSetting", 100, False)
    PreDownWaifu2x = SettingValue("ReadSetting", 1, False)
    PicturePrefetchFrontCount = SettingValue("ReadSetting", 3, False)
    PicturePrefetchCount = SettingValue("ReadSetting", 5, False)
    CrossChapterPrefetch = SettingValue("ReadSetting", 1, False)
    PrefetchWholeChapter = SettingValue("ReadSetting", 0, False)

    PictureShowFrontCount = SettingValue("ReadSetting", 2, False)
    PictureShowCount = SettingValue("ReadSetting", 4, False)

    IsOpenOpenGL = SettingValue("ReadSetting", 0, True)
    IsOpenReadAnime = SettingValue("ReadSetting", 1, False)

    # 批量超分
    BatchSrImportDir = SettingValue("BatchSrTool", "", False)
    BatchSrExportDir = SettingValue("BatchSrTool", "", False)
    BatchSrState = SettingValue("BatchSrTool", "", False)
    BatchSrFmt = SettingValue("BatchSrTool", "", False)

    BatchSrModelName = SettingValue("BatchSrTool", "MODEL_WAIFU2X_CUNET_UP2X_DENOISE3X", False)
    BatchSrScale = SettingValue("BatchSrTool", 2.0, False)

    # Other
    UserId = SettingValue("Other", "", False)
    Password = SettingValue("Other", "", False)
    ChatSendAction = SettingValue("Other", 0, False, ["CtrlEnter", "Enter"])
    ScreenIndex = SettingValue("Other", 0, False)
    AutoLogin = SettingValue("Other", 0, False)
    AutoSign = SettingValue("Other", 1, False)
    SavePassword = SettingValue("Other", 1, False)
    IsShowCmd = SettingValue("Other", 0, False)
    IsGrabGesture = SettingValue("Other", 0, True)
    IsShowProxy5 = SettingValue("Other", 0, False)
    IsPreUpdate = SettingValue("Other", 0, False)
    SaveCacheAddress = SettingValue("Other", "104.21.91.145", False)
    IsReDownload = SettingValue("Other", 0, False)
    GlobalConfig = SettingValue("Other", "", False)
    ForbidWords = SettingValue("Other", [], False)
    AddForbidWords = SettingValue("Other", [], False)
    IsForbidCategory =SettingValue("Other", True, False)
    IsForbidTag = SettingValue("Other", False, False)
    IsForbidTitle = SettingValue("Other", False, False)
    IsSkipSpace = SettingValue("Other", 0, False)
    IsSkipPic = SettingValue("Other", 0, False)
    IsOpenLocalFavorite = SettingValue("Other", False, False)
    AuthorUpdateLastTick = SettingValue("Other", 0, False)   # 作者更新页上次检查完成的时间
    AuthorUpdateMaxFavPages = SettingValue("Other", 20, False)  # 作者更新页非本地模式云端收藏最多读取页数
    AuthorUpdateMaxAuthors = SettingValue("Other", 50, False)   # 作者更新页非本地模式最多检测作者数
    IsOpenLocal = SettingValue("Other", True, False)

    @staticmethod
    def InitLoadSetting():
        path = os.path.join(Setting.GetConfigPath(), "config.ini")
        from PySide6.QtCore import QSettings
        settings = QSettings(path, QSettings.IniFormat)
        for name in dir(Setting):
            setItem = getattr(Setting, name)
            if isinstance(setItem, SettingValue):
                value = settings.value(setItem.tag + "/" + name, setItem.defaultV)
                setItem.InitValue(value, name)
        from tools.log import Log
        Log.UpdateLoggingLevel()
        if sys.platform == "linux" and not Setting.SavePath.value:
            Setting.SavePath.SetValue(Setting.GetDataPath())
        return

    _qsettings = None
    _qsettingsPath = None

    @staticmethod
    def _GetQSettings():
        path = os.path.join(Setting.GetConfigPath(), "config.ini")
        if Setting._qsettings is None or Setting._qsettingsPath != path:
            from PySide6.QtCore import QSettings
            Setting._qsettings = QSettings(path, QSettings.IniFormat)
            Setting._qsettingsPath = path
        return Setting._qsettings

    @staticmethod
    def SaveSetting():
        settings = Setting._GetQSettings()
        for name in dir(Setting):
            setItem = getattr(Setting, name)
            if isinstance(setItem, SettingValue):
                settings.setValue(setItem.tag + "/" + name, setItem.setV)
        settings.sync()
        return

    @staticmethod
    def SaveSettingV(setItem):
        if isinstance(setItem, SettingValue) and setItem.name:
            settings = Setting._GetQSettings()
            settings.setValue(setItem.tag + "/" + setItem.name, setItem.setV)
            settings.sync()

    @staticmethod
    def Init():
        for path in [
            Setting.GetConfigPath(),
            Setting.GetDataPath(),
            Setting.GetStatePath(),
        ]:
            os.makedirs(path, exist_ok=True)
        Setting.CheckRepair()
        if Setting.SavePath.value:
            for path in [
                Setting.GetCachePath(),
            ]:
                os.makedirs(path, exist_ok=True)
        return

    @staticmethod
    def _xdgDir(envName, default, *subdirs):
        if sys.platform == "win32":
            return "data"
        base = os.environ.get(envName) or os.path.join(os.path.expanduser("~"), default)
        return os.path.join(base, "picacg-qt", *subdirs)

    @staticmethod
    def GetConfigPath():
        return Setting._xdgDir("XDG_CONFIG_HOME", ".config")

    @staticmethod
    def GetDataPath():
        return Setting._xdgDir("XDG_DATA_HOME", ".local/share")

    @staticmethod
    def GetDBPath():
        if sys.platform == "win32":
            return "db"
        return Setting._xdgDir("XDG_STATE_HOME", ".local/state")

    @staticmethod
    def GetCachePath():
        if sys.platform == "win32":
            return os.path.join(Setting.SavePath.value, config.CachePathDir)
        return Setting._xdgDir("XDG_CACHE_HOME", ".cache")

    @staticmethod
    def GetStatePath():
        return Setting._xdgDir("XDG_STATE_HOME", ".local/state")

    @staticmethod
    def GetLogPath():
        if Setting.LogDirPath.value:
            return Setting.LogDirPath.value

        if sys.platform == "win32":
            return "logs"
        return Setting._xdgDir("XDG_STATE_HOME", ".local/state", "logs")

    @staticmethod
    def GetLegacyConfigPath():
        return os.path.join(os.path.expanduser("~"), ".picacg")

    @staticmethod
    def CheckRepair():
        if sys.platform == "win32":
            return

        legacyDir = Setting.GetLegacyConfigPath()
        if not os.path.isdir(legacyDir):
            return

        # 旧目录 -> 新目录
        moveMap = [
            (os.path.join(legacyDir, "config.ini"), Setting.GetConfigPath()),
            (os.path.join(legacyDir, "cache_word"), Setting.GetStatePath()),
            (os.path.join(legacyDir, "download.db"), Setting.GetStatePath()),
            (os.path.join(legacyDir, "favorite.db"), Setting.GetStatePath()),
            (os.path.join(legacyDir, "history.db"), Setting.GetStatePath()),
            (os.path.join(legacyDir, "local_read.db"), Setting.GetStatePath()),
            (os.path.join(legacyDir, "nas.db"), Setting.GetStatePath()),
            (os.path.join(legacyDir, "batch_sr_tool.db"), Setting.GetStatePath()),
        ]

        for src, destDir in moveMap:
            if not os.path.isfile(src):
                continue
            dest = os.path.join(destDir, os.path.basename(src))
            # 目标已存在说明用户已有新配置，不覆盖
            if os.path.isfile(dest):
                continue
            try:
                shutil.copyfile(src, dest)
            except Exception as es:
                from tools.log import Log
                Log.Error(es)
