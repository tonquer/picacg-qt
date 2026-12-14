import re
import time

from PySide6.QtCore import Property, QPropertyAnimation, QRect, QEasingCurve, QFile, QEvent, QSize, QTimer
from PySide6.QtGui import QPixmap, Qt, QIcon
from PySide6.QtWidgets import QWidget, QScroller, QScrollerProperties, QToolButton
from PySide6.QtCore import QCoreApplication

from config import config
from config.setting import Setting
from interface.ui_navigation import Ui_Navigation
from qt_owner import QtOwner
from server import req
from task.qt_task import QtTaskBase, TaskBase
from tools.log import Log
from tools.status import Status
from tools.str import Str
from tools.svg_icon import RenderStatefulSvgIcon
from tools.tool import ToolUtil
from tools.user import User
from tools.langconv import Converter


class NavigationWidget(QWidget, Ui_Navigation, QtTaskBase):
    EXPANDED_WIDTH = 252
    COLLAPSED_WIDTH = 58

    def __init__(self, parent=None):
        super().__init__(parent)
        QtTaskBase.__init__(self)
        self.allFilterStr = set()
        self._isCollapsed = False
        self._isUserLoggedIn = False
        self._avatarBytes = None
        self._navIconSpecs = ()
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setupUi(self)
        self.setMinimumWidth(self.EXPANDED_WIDTH)
        self.setMaximumWidth(self.EXPANDED_WIDTH)
        self.resize(self.EXPANDED_WIDTH, 800)
        self._InitAuthorUpdateButton()
        self.timer = QTimer(self)
        # 取余数
        second = 3600 - int(time.time()) % 3600
        self.timer.setInterval(1000*(second+10))
        self.timer.timeout.connect(self.HourTimeOut)
        self.timer.start()
        self.__ani = QPropertyAnimation(self, b"navWidth", self)
        self.__ani.setEasingCurve(QEasingCurve.OutCubic)
        self.__ani.setDuration(160)
        self.__ani.finished.connect(self._OnWidthAniFinished)
        self.__connect = None
        self.pictureData = ""
        f = QFile(u":/png/icon/placeholder_avatar.png")
        f.open(QFile.ReadOnly)
        self._avatarBytes = f.readAll()
        self.picLabel.SetPicture(self._avatarBytes)
        f.close()
        self.picLabel.setCursor(Qt.PointingHandCursor)
        self.titleLabel.setMinimumWidth(0)
        # if Setting.IsGrabGesture.value:
        #     QScroller.grabGesture(self.scrollArea, QScroller.LeftMouseButtonGesture)
        self.loginButton.clicked.connect(self.OpenLoginView)
        self.signButton.clicked.connect(self.Sign)
        self.picLabel.installEventFilter(self)
        self.picData = None
        self.offlineButton.SetState(False)
        self.offlineButton.Switch.connect(self.SwitchOffline)
        
        if Setting.IsGrabGesture.value:
            QScroller.grabGesture(self.scrollArea, QScroller.LeftMouseButtonGesture)
            propertiesOne = QScroller.scroller(self).scrollerProperties()
            propertiesOne.setScrollMetric(QScrollerProperties.MousePressEventDelay, 0)
            propertiesOne.setScrollMetric(QScrollerProperties.VerticalOvershootPolicy, QScrollerProperties.OvershootAlwaysOff)
            propertiesOne.setScrollMetric(QScrollerProperties.HorizontalOvershootPolicy, QScrollerProperties.OvershootAlwaysOff)
            QScroller.scroller(self.scrollArea).setScrollerProperties(propertiesOne)
        self.proxyImgName.clicked.connect(self.OpenProxy)
        self.proxyName.clicked.connect(self.OpenProxy)
        self.hideButton.clicked.connect(self.OpenForbidWords)
        TaskBase.taskObj.statuImgBack.connect(self.StatusImgBack)
        TaskBase.taskObj.statuApiBack.connect(self.StatusApiBack)
        self.refresh_timer = QTimer(self)
        self.refresh_timer.timeout.connect(self.RefreshDisplay)
        self.refresh_timer.start(2000)

        self._hasNewUpdate = False
        self._navIconSpecs = (
            (self.localFavoriteButton, "bookmark"),
            (self.collectButton, "star"),
            (self.authorUpdateButton, "user_bell"),
            (self.myCommentButton, "message_square"),
            (self.lookButton, "history"),
            (self.indexButton, "home"),
            (self.searchButton, "search"),
            (self.msgButton, "forum"),
            (self.categoryButton, "grid"),
            (self.rankButton, "rank"),
            (self.chatButton, "chat"),
            (self.chatNewButton, "chat"),
            (self.gameButton, "game"),
            (self.friedButton, "fried"),
            (self.downloadButton, "download"),
            (self.nasButton, "cloud"),
            (self.localReadButton, "folder"),
            (self.waifu2xButton, "sparkles"),
            (self.batchSrButton, "layers"),
            (self.helpButton, "help"),
            (self.settingButton, "settings"),
        )
        for btn, _ in self._navIconSpecs:
            btn.setMinimumWidth(0)
            btn.setIconSize(QSize(18, 18))
            btn.setCursor(Qt.PointingHandCursor)
        self._sectionLabels = (self.label, self.label_2, self.label_3)
        self._topActionWidgets = (
            self.loginButton,
            self.signButton,
            self.label_4,
            self.label_5,
            self.label_6,
            self.label_7,
            self.proxyName,
            self.proxyImgName,
            self.offlineButton,
            self.hideButton,
        )
        self._userInfoWidgets = (
            self.nameLabel,
            self.titleLabel,
            self.expLabel,
            self.levelLabel,
        )
        self.setProperty("collapsed", False)
        self._RefreshNavIcons()
        self._SetUserInfoVisible(False)

    def _getNavWidth(self):
        return self.width()

    def _setNavWidth(self, w):
        w = int(w)
        self.setMinimumWidth(w)
        self.setMaximumWidth(w)

    navWidth = Property(int, _getNavWidth, _setNavWidth)

    @property
    def isCollapsed(self) -> bool:
        return self._isCollapsed

    def _SetUserInfoVisible(self, visible: bool):
        self._isUserLoggedIn = bool(visible)
        show = self._isUserLoggedIn and not self._isCollapsed
        for w in self._userInfoWidgets:
            w.setVisible(show)

    def _RenderAvatarForSize(self, size: int):
        self.picLabel.setFixedSize(size, size)
        if self._avatarBytes:
            self.picLabel.SetPicture(self._avatarBytes)

    def _ApplyCollapsedLayout(self, collapsed: bool):
        self.setProperty("collapsed", collapsed)
        self.style().unpolish(self)
        self.style().polish(self)

        for lbl in self._sectionLabels:
            lbl.setVisible(not collapsed)
        for w in self._topActionWidgets:
            w.setVisible(not collapsed)
        for w in self._userInfoWidgets:
            w.setVisible((not collapsed) and self._isUserLoggedIn)

        if collapsed:
            self.verticalLayout_2.setContentsMargins(0, 6, 0, 6)
            self.verticalLayout.setContentsMargins(0, 4, 0, 4)
            self.verticalLayout_3.setContentsMargins(0, 4, 0, 6)
            self._RenderAvatarForSize(36)
            tip = self.nameLabel.text() if self._isUserLoggedIn and self.nameLabel.text() else Str.GetStr(Str.Login)
            self.picLabel.setToolTip(tip)
        else:
            self.verticalLayout_2.setContentsMargins(6, 6, 6, 6)
            self.verticalLayout.setContentsMargins(9, 9, 9, 9)
            self.verticalLayout_3.setContentsMargins(4, 4, 4, 6)
            self._RenderAvatarForSize(72)
            self.picLabel.setToolTip("")

        iconPx = 20 if collapsed else 18
        btnStyle = Qt.ToolButtonStyle.ToolButtonIconOnly if collapsed else Qt.ToolButtonStyle.ToolButtonTextBesideIcon
        for btn, _ in self._navIconSpecs:
            btn.setToolButtonStyle(btnStyle)
            btn.setIconSize(QSize(iconPx, iconPx))
            btn.setToolTip(btn.text() if collapsed else "")
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        self._RefreshNavIcons()

    def _OnWidthAniFinished(self):
        if not self._isCollapsed:
            self._ApplyCollapsedLayout(False)

    def ToggleCollapsed(self):
        self.SetCollapsed(not self._isCollapsed, animate=True)

    def SetCollapsed(self, collapsed: bool, animate: bool = True):
        collapsed = bool(collapsed)
        targetWidth = self.COLLAPSED_WIDTH if collapsed else self.EXPANDED_WIDTH
        if self._isCollapsed == collapsed and not self.isHidden() and self.minimumWidth() == targetWidth and self.maximumWidth() == targetWidth:
            return
        super().show()
        self._isCollapsed = collapsed

        if collapsed:
            self._ApplyCollapsedLayout(True)

        self.__ani.stop()
        if animate:
            self.__ani.setStartValue(self.width())
            self.__ani.setEndValue(targetWidth)
            self.__ani.start()
        else:
            self._setNavWidth(targetWidth)
            if not collapsed:
                self._ApplyCollapsedLayout(False)

    def _RefreshNavIcons(self):
        isDark = Setting.ThemeIndex.autoValue == 1
        normalColor = "#94A3B8" if isDark else "#64748B"
        activeColor = QtOwner().GetThemeColorList(0)
        iconPx = 20 if self._isCollapsed else 18
        for btn, iconName in self._navIconSpecs:
            if btn is self.helpButton and self._hasNewUpdate:
                btn.setIcon(QtOwner().globalNewIcon)
            else:
                btn.setIcon(RenderStatefulSvgIcon(iconName, normalColor, activeColor, iconPx))

    def RefreshDisplay(self):
        self.proxyName.refresh_display()
        self.proxyImgName.refresh_display()

    def StatusImgBack(self, tick, st, status_code, size):
        if st != Status.Ok and status_code != 200:
            self.proxyImgName.update_result(-1)
        else:
            self.proxyImgName.update_result(int(tick*1000))
            self.proxyImgName.add_traffic(size)
        return

    def StatusApiBack(self, tick, st, status_code, size):
        if st != Status.Ok and status_code != 200:
            self.proxyName.update_result(-1)
        else:
            self.proxyName.update_result(int(tick*1000))
            self.proxyName.add_traffic(size)
        return

    def IsInFilter(self, categoryList, tagList, title):
        if not self.allFilterStr:
            return False
        conv = getattr(self, "_zhHansConv", None)
        if conv is None:
            conv = Converter('zh-hans')
            self._zhHansConv = conv
        if Setting.IsForbidCategory.value and categoryList:
            categoryList2 = conv.convert(categoryList)
            for v in re.split(r"[,，]", categoryList2):
                if v in self.allFilterStr:
                    return True

        if Setting.IsForbidTag.value and tagList:
            tagList2 = conv.convert(tagList)
            for v in re.split(r"[,，]", tagList2):
                if v in self.allFilterStr:
                    return True

        if Setting.IsForbidTitle.value and title:
            title2 = conv.convert(title)
            for v in self.allFilterStr:
                if v in title2:
                    return True
        return False

    def _InitAuthorUpdateButton(self):
        # 作者更新：插在"我的收藏"下面，样式与"我的收藏"一致
        src = self.collectButton
        btn = QToolButton(self.scrollAreaWidgetContents)
        btn.setObjectName("authorUpdateButton")
        btn.setSizePolicy(src.sizePolicy())
        btn.setMinimumSize(src.minimumSize())
        btn.setFocusPolicy(src.focusPolicy())
        btn.setIconSize(src.iconSize())
        btn.setCheckable(True)
        btn.setToolButtonStyle(src.toolButtonStyle())
        self.buttonGroup.addButton(btn)
        index = self.verticalLayout_3.indexOf(src)
        self.verticalLayout_3.insertWidget(index + 1, btn)
        self.authorUpdateButton = btn
        btn.setText(QCoreApplication.translate("Navigation", "作者更新", None))

    def retranslateUi(self, View):
        Ui_Navigation.retranslateUi(self, self)
        if hasattr(self, "authorUpdateButton"):
            self.authorUpdateButton.setText(QCoreApplication.translate("Navigation", "作者更新", None))
        self.UpdateFilterStr()
        if self._isCollapsed:
            for btn, _ in self._navIconSpecs:
                btn.setToolTip(btn.text())

    def RefrshTheme(self):
        self.proxyName.update_theme()
        self.proxyImgName.update_theme()
        self.offlineButton.update()
        self._RefreshNavIcons()

    def UpdateFilterStr(self):
        self.allFilterStr.clear()
        num = 0
        for v in Setting.ForbidWords.value:
            v2 = Converter('zh-hans').convert(v)
            self.allFilterStr.add(v2)
            num += 1
        self.hideButton.setText("已选{}个".format(num))

    def OpenProxy(self):
        QtOwner().OpenProxy()
        self.UpdateProxyName()

    def SwitchOffline(self, state):
        QtOwner().isOfflineModel = state
        return

    def OpenLoginView(self):
        QtOwner().OpenLogin()
        # isAutoLogin = Setting.AutoLogin.value
        # if User().isLogin:
        #     self.Logout()
        #     isAutoLogin = 0
        #
        # loginView = LoginView(QtOwner().owner, isAutoLogin)
        # loginView.show()
        # loginView.closed.connect(self.LoginSucBack)
        return

    def Logout(self):
        User().Logout()
        return

    def LoginSucBack(self):
        self.UpdateProxyName()
        if not User().isLogin:
            self.loginButton.setText(Str.GetStr(Str.Login))
            self._SetUserInfoVisible(False)
            return
        QtOwner().owner.LoginSucBack()
        self.loginButton.setText(Str.GetStr(Str.LoginOut))
        self.AddHttpTask(req.GetUserInfo(), self.UpdateUserBack)

    def UpdateProxyName(self):
        if Setting.ProxySelectIndex.value == 4:
            name = QtOwner().loginNewView.proxyWidget.GetProxyName()
            self.proxyName.setText(name)
        elif Setting.ProxySelectIndex.value == 5:
            self.proxyName.setText(Str.GetStr(Str.JPProxyRoute))
        elif Setting.ProxySelectIndex.value == 6:
            self.proxyName.setText(Str.GetStr(Str.UsProxyRoute))
        else:
            self.proxyName.setText(Str.GetStr(Str.Route).format(Setting.ProxySelectIndex.value))

        if Setting.ProxyImgSelectIndex.value == 4:
            name = QtOwner().loginNewView.proxyWidget.GetProxyName()
            self.proxyImgName.setText(name)
        elif Setting.ProxyImgSelectIndex.value == 5:
            self.proxyImgName.setText(Str.GetStr(Str.JPProxyRoute))
        elif Setting.ProxyImgSelectIndex.value == 6:
            self.proxyImgName.setText(Str.GetStr(Str.UsProxyRoute))
        else:
            self.proxyImgName.setText(Str.GetStr(Str.Route).format(Setting.ProxyImgSelectIndex.value))

    def HourTimeOut(self):
        Log.Info("check_next_sign")
        self.timer.setInterval(1000*3600)
        if not User().isLogin:
            return
        self.AddHttpTask(req.GetUserInfo(), self.UpdateUserBack)

    def UpdateUserBack(self, raw):
        self.levelLabel.setText("LV" + str(User().level))
        self.expLabel.setText("Exp: " + str(User().exp))
        self.titleLabel.setText(str(User().title))
        self.nameLabel.setText(str(User().name))
        self._SetUserInfoVisible(True)
        if User().isPunched:
            self.signButton.setText(Str.GetStr(Str.AlreadySign))
            self.signButton.setVisible(False)
        else:
            self.signButton.setText(Str.GetStr(Str.Sign))
            self.signButton.setVisible(True)
            if Setting.AutoSign.value:
                QtOwner().ShowMsg("已自动打卡")
                self.signButton.click()

        if not User().avatar:
            return
        url = User().avatar.get("fileServer")
        path = User().avatar.get("path")
        if url and path and config.IsLoadingPicture:
            url = ToolUtil.GetRealUrl(url, path)
            path = ToolUtil.GetMd5RealPath(url, "user")
            self.AddDownloadTask(url, path, completeCallBack=self.ShowUserImg)

    def ShowUserImg(self, data, st):
        if st == Status.Ok:
            self.picData = data
            self.SetPicture(data)
        return

    def Sign(self):
        QtOwner().ShowLoading()
        self.AddHttpTask(req.PunchIn(), self.SignBack)

        return

    def SignBack(self, raw):
        QtOwner().CloseLoading()
        st = raw["st"]
        if st == Status.Ok:
            self.signButton.setVisible(False)
            self.signButton.setText(Str.GetStr(Str.AlreadySign))
            # self.signButton.setHidden(True)
            self.AddHttpTask(req.GetUserInfo(), self.UpdateUserBack)
        return

    def SetPicture(self, data):
        self.pictureData = data
        self._avatarBytes = data
        self.picLabel.SetPicture(data)
        return

    def UpdatePictureData(self, data):
        if not data:
            return
        self.picLabel.setPixmap(QPixmap())
        self.picLabel.setText(Str.GetStr(Str.HeadUpload))
        self.AddHttpTask(req.SetAvatarInfoReq(data), self.UpdatePictureDataBack)
        return

    def UpdatePictureDataBack(self, data):
        st = data["st"]
        if st == Status.Ok:
            self.AddHttpTask(req.GetUserInfo(), self.UpdateUserBack)
        else:
            QtOwner().ShowError(Str.GetStr(st))

    def aniShow(self):
        """ 展开侧边栏 """
        self.SetCollapsed(False, animate=True)

    def aniHide(self):
        """ 折叠为紧凑图标栏 """
        self.SetCollapsed(True, animate=True)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.MouseButtonPress:
            if event.button() == Qt.LeftButton:
                if obj == self.picLabel:
                    if self._isCollapsed:
                        self.SetCollapsed(False, animate=True)
                        return True
                    if self.picData:
                        QtOwner().OpenWaifu2xTool(self.picData)
                        return True
                return False
            else:
                return False
        else:
            return super(self.__class__, self).eventFilter(obj, event)

    def SetNewUpdate(self):
        self._hasNewUpdate = True
        self.helpButton.setIcon(QtOwner().globalNewIcon)
        return

    def OpenForbidWords(self, bookId=""):
        from view.tool.forbid_words_view import ForbidWordsView
        w = ForbidWordsView(QtOwner().owner, self, bookId)

        w.show()
        w.AddFold.connect(self.AddCategory)
        w.DelFold.connect(self.DelCategory)
        w.MoveOkBack.connect(self.MoveCategory)

    def AddCategory(self, words):
        if words in Setting.AddForbidWords.value:
            return
        newList = Setting.AddForbidWords.value[::]
        newList.append(words)
        Setting.AddForbidWords.SetValue(newList)
        self.UpdateFilterStr()
        return

    def DelCategory(self, words):
        if words not in Setting.AddForbidWords.value:
            return
        newList = Setting.AddForbidWords.value[::]
        newList.remove(words)
        Setting.AddForbidWords.SetValue(newList)

        words2 = Converter('zh-hans').convert(words)
        if words2 not in Setting.ForbidWords.value:
            return
        newList = Setting.ForbidWords.value[::]
        newList.remove(words2)
        Setting.ForbidWords.SetValue(newList)
        self.UpdateFilterStr()
        return

    def MoveCategory(self, words, list):
        self.UpdateFilterStr()
        return

    def Stop(self):
        self.timer.stop()
        self.refresh_timer.stop()
