import base64
import time

from PySide6 import QtWidgets
from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtGui import QPixmap

from component.dialog.base_mask_dialog import BaseMaskDialog
from component.label.gif_label import GifLabel
from config.global_config import GlobalConfig
from config.setting import Setting
from interface.ui_login_new import Ui_LoginNew
from qt_owner import QtOwner
from server import req
from task.qt_task import QtTaskBase
from tools.log import Log
from tools.str import Str
from view.user.login_new_widget import LoginNewWidget
from view.user.login_proxy_new_widget import LoginProxyNewWidget
from view.user.register_new_widget import RegisterNewWidget
from view.user.change_password_new_widget import UserChangePasswordWidget


class LoginNewView(QtWidgets.QWidget, Ui_LoginNew, QtTaskBase):

    def __init__(self):
        super(self.__class__, self).__init__()
        Ui_LoginNew.__init__(self)
        QtTaskBase.__init__(self)
        self.setupUi(self)
        self.widget.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.widget.setMinimumWidth(340)
        self.widget.setMaximumWidth(400)
        self._InitLoginMascot()
        self._InitRegisterCard()
        self._InitChangePasswordCard()
        self.tabWidget.setCurrentIndex(0)
        self.tabWidget.currentChanged.connect(self.CheckInit)
        self.loginWidget = LoginNewWidget(self)
        self.proxyWidget = LoginProxyNewWidget(self)
        self.registerWidget = RegisterNewWidget(self)
        self.userManagerWidget = UserChangePasswordWidget(self)
        self.isInit = False
        self.echConfigIndex = 0
        self.dohDomainList = []
        # 每30分钟更新echconfig
        self.timer = QTimer(self)
        self.timer.setInterval(1000*(30*60))
        self.timer.timeout.connect(self.HourTimeOut)

    def retranslateUi(self, Nas):
        self.tab_4.setStyleSheet("")
        Ui_LoginNew.retranslateUi(self, self)
        if hasattr(self, "proxyWidget") and self.proxyWidget:
            self.proxyWidget.RefreshRouteBaseTexts()

    def SwitchCurrent(self, **kwargs):
        if not self.isInit:
            self.isInit = True
            self.Init()
        refresh = kwargs.get("refresh")
        index = kwargs.get("page")
        if not refresh:
            return
        if index != None:
            self.tabWidget.setCurrentIndex(index)
        self.CheckInit()
        pass

    def CheckInit(self):
        if self.tabWidget.currentIndex() == 3:
            self.proxyWidget.Init()
        elif self.tabWidget.currentIndex() == 1:
            self.registerWidget.Init()
        elif self.tabWidget.currentIndex() == 0:
            self.loginWidget.Init()

    def Init(self):
        self.timer.start()
        self.InitEchConfig()
        self.proxyWidget.InitDohDns(force=True)

    def HourTimeOut(self):
        self.InitEchConfig()
        self.proxyWidget.InitDohDns(force=True)

    def InitEchConfig(self):
        # self.echConfigIndex = 0
        self.dohDomainList = GlobalConfig.DohUrlList.value[:]
        if Setting.DohAddress.value and Setting.DohAddress.value in self.dohDomainList:
            self.dohDomainList.remove(Setting.DohAddress.value)
        if Setting.DohAddress.value:
            self.dohDomainList.insert(0, Setting.DohAddress.value)
        if not self.dohDomainList:
            return
        request = req.GetEchConfigReq(GlobalConfig.EchDomain.value, self.dohDomainList)
        self.AddHttpTask(request, self.InitEchConfigBack)

    def InitEchConfigBack(self, raw):
        try:
            st = raw.get("st")
            data = raw.get('data')
            if st != Str.Ok or not data:
                self.echTick.setText("error")
                self._echTickRole = "danger"
                self.echTick.setStyleSheet("background-color:transparent;color:{}".format(QtOwner().GetSemanticColor("danger")))
                Log.Warn("not fetch ech config")
                self.timer.stop()
                self.timer.setInterval(1000*(1*60))
                self.timer.start()
            else:
                QtOwner().echConfig = data
                day = time.strftime(Str.GetStr(Str.UpdateTime)+'：%Y-%m-%d-%H:%M:%S', time.localtime(time.time()))
                self.echTick.setText(day),
                self._echTickRole = "primary"
                self.echTick.setStyleSheet("background-color:transparent;color:{}".format(QtOwner().GetSemanticColor("primary")))
                Log.Info(f"update ech config, {data}")
                self.timer.stop()
                self.timer.setInterval(1000 * (30 * 60))
                self.timer.start()
        except Exception as es:
            Log.Error(es)

    def RefreshTheme(self):
        role = getattr(self, "_echTickRole", None)
        if role:
            self.echTick.setStyleSheet("background-color:transparent;color:{}".format(QtOwner().GetSemanticColor(role)))

    def Stop(self):
        self.timer.stop()

    def _LoadMascotPixmap(self, resourcePath: str, dpr: float = 2.0):
        pixmap = QPixmap(resourcePath)
        if pixmap.isNull():
            Log.Warn(f"mascot pixmap missing: {resourcePath}")
            return None
        pixmap.setDevicePixelRatio(dpr)
        return pixmap

    def _WrapCardWithMascot(self, parent, cardWidget, containerName: str, spacerName: str, labelName: str, pixmap, overlap: int):
        container = QtWidgets.QWidget(parent)
        container.setObjectName(containerName)
        container.setStyleSheet(f"QWidget#{containerName} {{ background-color: transparent; border: none; }}")
        containerLayout = QtWidgets.QVBoxLayout(container)
        containerLayout.setSpacing(0)
        containerLayout.setContentsMargins(0, 0, 0, 0)

        spacer = None
        label = None
        if pixmap is not None:
            dpr = pixmap.devicePixelRatio() or 1.0
            mascotWidth = int(round(pixmap.width() / dpr))
            mascotHeight = int(round(pixmap.height() / dpr))

            spacer = QtWidgets.QWidget(container)
            spacer.setObjectName(spacerName)
            spacer.setStyleSheet(f"QWidget#{spacerName} {{ background-color: transparent; border: none; }}")
            spacer.setFixedHeight(max(0, mascotHeight - overlap))
            containerLayout.addWidget(spacer)

        cardWidget.setParent(container)
        containerLayout.addWidget(cardWidget)

        if pixmap is not None:
            label = QtWidgets.QLabel(container)
            label.setObjectName(labelName)
            label.setStyleSheet(f"QLabel#{labelName} {{ background-color: transparent; border: none; }}")
            label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            label.setFixedSize(mascotWidth, mascotHeight)
            label.setPixmap(pixmap)
            label.raise_()

            container.installEventFilter(self)
            cardWidget.installEventFilter(self)

        return container, spacer, label

    def _UpdateCardMascotGeometry(self, label, card, overlap: int):
        if label is None or card is None:
            return
        x = card.x() + (card.width() - label.width()) // 2
        y = card.y() - (label.height() - overlap)
        label.move(x, y)
        label.raise_()

    def _DeleteLayoutTree(self, layout):
        if layout is None:
            return
        while layout.count():
            item = layout.takeAt(0)
            childLayout = item.layout()
            if childLayout is not None:
                self._DeleteLayoutTree(childLayout)
        layout.deleteLater()

    def _InitLoginMascot(self):
        """Place the Bika-chan mascot flush above the login card and react to password focus."""
        self._mascotOverlap = 5
        self._mascotIsHiding = False
        normalPixmap = self._LoadMascotPixmap(":/png/icon/bika_login_normal.png")
        hidePixmap = self._LoadMascotPixmap(":/png/icon/bika_login_hide.png")
        if normalPixmap is None or hidePixmap is None:
            return

        self._mascotNormalPixmap = normalPixmap
        self._mascotHidePixmap = hidePixmap

        idx = self.horizontalLayout.indexOf(self.widget)
        if idx >= 0:
            self.horizontalLayout.removeWidget(self.widget)

        self.loginCardContainer, self.loginMascotSpacer, self.loginMascotLabel = self._WrapCardWithMascot(
            self.tab,
            self.widget,
            "loginCardContainer",
            "loginMascotSpacer",
            "loginMascotLabel",
            self._mascotNormalPixmap,
            self._mascotOverlap,
        )
        if idx >= 0:
            self.horizontalLayout.insertWidget(idx, self.loginCardContainer)

        self.passwdEdit_2.installEventFilter(self)
        self._UpdateLoginMascotGeometry()

    def _InitRegisterCard(self):
        """Rebuild the registration tab as a 2-column card with a welcoming Bika-chan mascot."""
        self._registerMascotOverlap = 5
        self._registerMascotPixmap = self._LoadMascotPixmap(":/png/icon/bika_register_mascot.png")

        self.verticalLayout_4.setContentsMargins(0, 0, 0, 0)
        self.horizontalLayout_4.setContentsMargins(0, 0, 0, 0)
        self.horizontalLayout_4.removeItem(self.horizontalSpacer_3)
        self.horizontalLayout_4.removeItem(self.horizontalSpacer_4)

        self.scrollArea_4.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.scrollArea_4.setStyleSheet("QScrollArea#scrollArea_4 { background-color: transparent; border: none; }")
        self.scrollAreaWidgetContents_4.setStyleSheet(
            "QWidget#scrollAreaWidgetContents_4 { background-color: transparent; border: none; }"
        )

        for lbl in (
            self.user, self.name, self.passwd, self.birthday,
            self.question1, self.answer1, self.question2, self.answer2,
            self.question3, self.answer3,
        ):
            lbl.setMinimumSize(0, 0)
            lbl.setMaximumSize(16777215, 16777215)
        self.userEdit.setMinimumSize(0, 0)
        self.birthdayEdit.setCalendarPopup(True)
        self.birthdayEdit.setDisplayFormat("yyyy-MM-dd")
        calendar = self.birthdayEdit.calendarWidget()
        if calendar is not None:
            calendar.setMinimumSize(320, 270)
            calendar.setGridVisible(False)
            calendar.setVerticalHeaderFormat(QtWidgets.QCalendarWidget.VerticalHeaderFormat.NoVerticalHeader)
            calendar.setHorizontalHeaderFormat(QtWidgets.QCalendarWidget.HorizontalHeaderFormat.ShortDayNames)

        self.registerCard = QtWidgets.QWidget(self.scrollAreaWidgetContents_4)
        self.registerCard.setObjectName("registerCard")
        self.registerCard.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.registerCard.setMinimumWidth(520)
        self.registerCard.setMaximumWidth(600)

        cardLayout = QtWidgets.QVBoxLayout(self.registerCard)
        cardLayout.setContentsMargins(28, 22, 28, 22)
        cardLayout.setSpacing(10)

        def makeFieldBox(labelWidget, inputWidget):
            box = QtWidgets.QVBoxLayout()
            box.setContentsMargins(0, 0, 0, 0)
            box.setSpacing(4)
            labelWidget.setParent(self.registerCard)
            inputWidget.setParent(self.registerCard)
            box.addWidget(labelWidget)
            box.addWidget(inputWidget)
            return box

        basicGrid = QtWidgets.QGridLayout()
        basicGrid.setHorizontalSpacing(16)
        basicGrid.setVerticalSpacing(8)
        basicGrid.setColumnStretch(0, 1)
        basicGrid.setColumnStretch(1, 1)
        basicGrid.addLayout(makeFieldBox(self.user, self.userEdit), 0, 0)
        basicGrid.addLayout(makeFieldBox(self.name, self.nameEdit), 0, 1)
        basicGrid.addLayout(makeFieldBox(self.passwd, self.passwdEdit), 1, 0)
        basicGrid.addLayout(makeFieldBox(self.birthday, self.birthdayEdit), 1, 1)
        cardLayout.addLayout(basicGrid)

        genderLayout = QtWidgets.QHBoxLayout()
        genderLayout.setContentsMargins(0, 0, 0, 0)
        genderLayout.setSpacing(20)
        for radio in (self.gender_m, self.gender_f, self.gender_bot):
            radio.setParent(self.registerCard)
            genderLayout.addWidget(radio)
        genderLayout.addStretch(1)
        cardLayout.addLayout(genderLayout)

        cardLayout.addSpacing(2)
        divider = QtWidgets.QFrame(self.registerCard)
        divider.setObjectName("registerDivider")
        divider.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        divider.setFixedHeight(1)
        cardLayout.addWidget(divider)
        cardLayout.addSpacing(2)

        qaGrid = QtWidgets.QGridLayout()
        qaGrid.setHorizontalSpacing(16)
        qaGrid.setVerticalSpacing(8)
        qaGrid.setColumnStretch(0, 1)
        qaGrid.setColumnStretch(1, 1)
        qaGrid.addLayout(makeFieldBox(self.question1, self.question1Edit), 0, 0)
        qaGrid.addLayout(makeFieldBox(self.answer1, self.answer1Edit), 0, 1)
        qaGrid.addLayout(makeFieldBox(self.question2, self.question2Edit), 1, 0)
        qaGrid.addLayout(makeFieldBox(self.answer2, self.answer2Edit), 1, 1)
        qaGrid.addLayout(makeFieldBox(self.question3, self.question3Edit), 2, 0)
        qaGrid.addLayout(makeFieldBox(self.answer3, self.answer3Edit), 2, 1)
        cardLayout.addLayout(qaGrid)

        cardLayout.addSpacing(4)
        self.registerButton.setParent(self.registerCard)
        cardLayout.addWidget(self.registerButton)

        self.verticalLayout_5.removeItem(self.gridLayout_3)
        self._DeleteLayoutTree(self.gridLayout_3)

        self.registerCardContainer, self.registerMascotSpacer, self.registerMascotLabel = self._WrapCardWithMascot(
            self.scrollAreaWidgetContents_4,
            self.registerCard,
            "registerCardContainer",
            "registerMascotSpacer",
            "registerMascotLabel",
            self._registerMascotPixmap,
            self._registerMascotOverlap,
        )

        self.verticalLayout_5.setContentsMargins(24, 14, 24, 24)
        self.verticalLayout_5.setSpacing(0)
        self.verticalLayout_5.addStretch(1)
        centerRow = QtWidgets.QHBoxLayout()
        centerRow.setContentsMargins(0, 0, 0, 0)
        centerRow.setSpacing(0)
        centerRow.addStretch(1)
        centerRow.addWidget(self.registerCardContainer)
        centerRow.addStretch(1)
        self.verticalLayout_5.addLayout(centerRow)
        self.verticalLayout_5.addStretch(1)

        tabOrderWidgets = [
            self.userEdit, self.nameEdit, self.passwdEdit, self.birthdayEdit,
            self.gender_m, self.gender_f, self.gender_bot,
            self.question1Edit, self.answer1Edit,
            self.question2Edit, self.answer2Edit,
            self.question3Edit, self.answer3Edit,
            self.registerButton,
        ]
        for first, second in zip(tabOrderWidgets, tabOrderWidgets[1:]):
            QtWidgets.QWidget.setTabOrder(first, second)

        self._UpdateRegisterMascotGeometry()

    def _InitChangePasswordCard(self):
        """Rebuild the change-password tab as a styled card with a winking key-holding Bika-chan mascot."""
        self._changePwdMascotOverlap = 5
        self._changePwdMascotPixmap = self._LoadMascotPixmap(":/png/icon/bika_change_pwd.png")

        self.changePwdCard = QtWidgets.QWidget(self.tab_3)
        self.changePwdCard.setObjectName("changePwdCard")
        self.changePwdCard.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.changePwdCard.setMinimumWidth(360)
        self.changePwdCard.setMaximumWidth(420)

        cardLayout = QtWidgets.QVBoxLayout(self.changePwdCard)
        cardLayout.setContentsMargins(28, 24, 28, 24)
        cardLayout.setSpacing(12)

        for lbl, edit in (
            (self.label_3, self.userChangeEdit),
            (self.label_9, self.passwordChangeEdit),
            (self.label, self.newPasswordEdit),
        ):
            lbl.setMinimumSize(0, 0)
            lbl.setMaximumSize(16777215, 16777215)
            lbl.setParent(self.changePwdCard)
            edit.setParent(self.changePwdCard)
            fieldBox = QtWidgets.QVBoxLayout()
            fieldBox.setContentsMargins(0, 0, 0, 0)
            fieldBox.setSpacing(4)
            fieldBox.addWidget(lbl)
            fieldBox.addWidget(edit)
            cardLayout.addLayout(fieldBox)

        cardLayout.addSpacing(4)
        self.verfyButton.setParent(self.changePwdCard)
        self.verfyButton.setProperty("variant", "primary")
        self.verfyButton.setMinimumHeight(36)
        cardLayout.addWidget(self.verfyButton)

        oldIdx = self.horizontalLayout_8.indexOf(self.verticalLayout_6)
        if oldIdx >= 0:
            self.horizontalLayout_8.removeItem(self.verticalLayout_6)
        self._DeleteLayoutTree(self.verticalLayout_6)

        self.changePwdCardContainer, self.changePwdMascotSpacer, self.changePwdMascotLabel = self._WrapCardWithMascot(
            self.tab_3,
            self.changePwdCard,
            "changePwdCardContainer",
            "changePwdMascotSpacer",
            "changePwdMascotLabel",
            self._changePwdMascotPixmap,
            self._changePwdMascotOverlap,
        )

        centerCol = QtWidgets.QVBoxLayout()
        centerCol.setContentsMargins(0, 0, 0, 0)
        centerCol.setSpacing(0)
        centerCol.addStretch(1)
        centerCol.addWidget(self.changePwdCardContainer)
        centerCol.addStretch(1)
        if oldIdx >= 0:
            self.horizontalLayout_8.insertLayout(oldIdx, centerCol)
        else:
            self.horizontalLayout_8.addLayout(centerCol)

        tabOrderWidgets = [
            self.userChangeEdit,
            self.passwordChangeEdit,
            self.newPasswordEdit,
            self.verfyButton,
        ]
        for first, second in zip(tabOrderWidgets, tabOrderWidgets[1:]):
            QtWidgets.QWidget.setTabOrder(first, second)

        self._UpdateChangePwdMascotGeometry()

    def _UpdateLoginMascotGeometry(self):
        self._UpdateCardMascotGeometry(
            getattr(self, "loginMascotLabel", None),
            getattr(self, "widget", None),
            getattr(self, "_mascotOverlap", 0),
        )

    def _UpdateRegisterMascotGeometry(self):
        self._UpdateCardMascotGeometry(
            getattr(self, "registerMascotLabel", None),
            getattr(self, "registerCard", None),
            getattr(self, "_registerMascotOverlap", 0),
        )

    def _UpdateChangePwdMascotGeometry(self):
        self._UpdateCardMascotGeometry(
            getattr(self, "changePwdMascotLabel", None),
            getattr(self, "changePwdCard", None),
            getattr(self, "_changePwdMascotOverlap", 0),
        )

    def _SetLoginMascotHide(self, isHide: bool):
        if not hasattr(self, "loginMascotLabel") or self.loginMascotLabel is None or self._mascotIsHiding == isHide:
            return
        self._mascotIsHiding = isHide
        self.loginMascotLabel.setPixmap(self._mascotHidePixmap if isHide else self._mascotNormalPixmap)

    def eventFilter(self, watched, event):
        if watched is getattr(self, "passwdEdit_2", None):
            if event.type() == QEvent.Type.FocusIn:
                self._SetLoginMascotHide(True)
            elif event.type() == QEvent.Type.FocusOut:
                self._SetLoginMascotHide(False)
        elif event.type() in (
            QEvent.Type.Resize,
            QEvent.Type.Move,
            QEvent.Type.Show,
            QEvent.Type.LayoutRequest,
        ):
            if watched in (getattr(self, "loginCardContainer", None), getattr(self, "widget", None)):
                self._UpdateLoginMascotGeometry()
            elif watched in (getattr(self, "registerCardContainer", None), getattr(self, "registerCard", None)):
                self._UpdateRegisterMascotGeometry()
            elif watched in (getattr(self, "changePwdCardContainer", None), getattr(self, "changePwdCard", None)):
                self._UpdateChangePwdMascotGeometry()
        return super().eventFilter(watched, event)
