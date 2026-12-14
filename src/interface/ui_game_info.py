# -*- coding: utf-8 -*-

################################################################################
## Form generated from reading UI file 'ui_game_info.ui'
##
## Created by: Qt User Interface Compiler version 6.9.3
##
## WARNING! All changes made in this file will be lost when recompiling UI file!
################################################################################

from PySide6.QtCore import (QCoreApplication, QDate, QDateTime, QLocale,
    QMetaObject, QObject, QPoint, QRect,
    QSize, QTime, QUrl, Qt)
from PySide6.QtGui import (QBrush, QColor, QConicalGradient, QCursor,
    QFont, QFontDatabase, QGradient, QIcon,
    QImage, QKeySequence, QLinearGradient, QPainter,
    QPalette, QPixmap, QRadialGradient, QTransform)
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QFrame, QHBoxLayout,
    QLabel, QListWidgetItem, QPlainTextEdit, QPushButton,
    QSizePolicy, QSpacerItem, QToolButton, QVBoxLayout,
    QWidget)

from component.list.base_list_widget import BaseListWidget
import images_rc

class Ui_GameInfo(object):
    def setupUi(self, GameInfo):
        if not GameInfo.objectName():
            GameInfo.setObjectName(u"GameInfo")
        GameInfo.resize(960, 760)
        self.gridLayout_2 = QVBoxLayout(GameInfo)
        self.gridLayout_2.setSpacing(14)
        self.gridLayout_2.setObjectName(u"gridLayout_2")
        self.gridLayout_2.setContentsMargins(20, 16, 20, 16)
        self.infoCard = QFrame(GameInfo)
        self.infoCard.setObjectName(u"infoCard")
        self.infoCard.setProperty(u"role", u"card")
        self.infoCard.setFrameShape(QFrame.NoFrame)
        self.horizontalLayout = QHBoxLayout(self.infoCard)
        self.horizontalLayout.setSpacing(20)
        self.horizontalLayout.setObjectName(u"horizontalLayout")
        self.horizontalLayout.setContentsMargins(20, 18, 20, 18)
        self.picture = QLabel(self.infoCard)
        self.picture.setObjectName(u"picture")
        self.picture.setMinimumSize(QSize(216, 216))
        self.picture.setMaximumSize(QSize(216, 216))
        self.picture.setAlignment(Qt.AlignCenter)

        self.horizontalLayout.addWidget(self.picture, 0, Qt.AlignTop)

        self.verticalLayout_2 = QVBoxLayout()
        self.verticalLayout_2.setSpacing(10)
        self.verticalLayout_2.setObjectName(u"verticalLayout_2")
        self.title = QLabel(self.infoCard)
        self.title.setObjectName(u"title")
        self.title.setProperty(u"role", u"pageTitle")
        self.title.setWordWrap(True)

        self.verticalLayout_2.addWidget(self.title)

        self.horizontalLayout_4 = QHBoxLayout()
        self.horizontalLayout_4.setSpacing(8)
        self.horizontalLayout_4.setObjectName(u"horizontalLayout_4")
        self.icon_1 = QLabel(self.infoCard)
        self.icon_1.setObjectName(u"icon_1")
        self.icon_1.setMinimumSize(QSize(28, 28))
        self.icon_1.setMaximumSize(QSize(28, 28))
        self.icon_1.setPixmap(QPixmap(u":/png/icon/icon_game_recommend.png"))
        self.icon_1.setScaledContents(True)

        self.horizontalLayout_4.addWidget(self.icon_1)

        self.icon_2 = QLabel(self.infoCard)
        self.icon_2.setObjectName(u"icon_2")
        self.icon_2.setMinimumSize(QSize(28, 28))
        self.icon_2.setMaximumSize(QSize(28, 28))
        self.icon_2.setPixmap(QPixmap(u":/png/icon/icon_adult.png"))
        self.icon_2.setScaledContents(True)

        self.horizontalLayout_4.addWidget(self.icon_2)

        self.icon_3 = QLabel(self.infoCard)
        self.icon_3.setObjectName(u"icon_3")
        self.icon_3.setMinimumSize(QSize(28, 28))
        self.icon_3.setMaximumSize(QSize(28, 28))
        self.icon_3.setPixmap(QPixmap(u":/png/icon/icon_game_android.png"))
        self.icon_3.setScaledContents(True)

        self.horizontalLayout_4.addWidget(self.icon_3)

        self.icon_4 = QLabel(self.infoCard)
        self.icon_4.setObjectName(u"icon_4")
        self.icon_4.setMinimumSize(QSize(28, 28))
        self.icon_4.setMaximumSize(QSize(28, 28))
        self.icon_4.setPixmap(QPixmap(u":/png/icon/icon_game_ios.png"))
        self.icon_4.setScaledContents(True)

        self.horizontalLayout_4.addWidget(self.icon_4)

        self.updateTick = QLabel(self.infoCard)
        self.updateTick.setObjectName(u"updateTick")
        self.updateTick.setProperty(u"role", u"muted")

        self.horizontalLayout_4.addWidget(self.updateTick)

        self.horizontalSpacer_2 = QSpacerItem(40, 20, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        self.horizontalLayout_4.addItem(self.horizontalSpacer_2)


        self.verticalLayout_2.addLayout(self.horizontalLayout_4)

        self.description = QPlainTextEdit(self.infoCard)
        self.description.setObjectName(u"description")
        self.description.setMinimumSize(QSize(0, 104))
        self.description.setMaximumSize(QSize(16777215, 156))
        self.description.setReadOnly(True)

        self.verticalLayout_2.addWidget(self.description)

        self.horizontalLayout_2 = QHBoxLayout()
        self.horizontalLayout_2.setSpacing(10)
        self.horizontalLayout_2.setObjectName(u"horizontalLayout_2")
        self.androidButton = QPushButton(self.infoCard)
        self.androidButton.setObjectName(u"androidButton")
        self.androidButton.setProperty(u"variant", u"primary")

        self.horizontalLayout_2.addWidget(self.androidButton)

        self.iosButton = QPushButton(self.infoCard)
        self.iosButton.setObjectName(u"iosButton")

        self.horizontalLayout_2.addWidget(self.iosButton)

        self.commentButton = QToolButton(self.infoCard)
        self.commentButton.setObjectName(u"commentButton")

        self.horizontalLayout_2.addWidget(self.commentButton)

        self.horizontalSpacer = QSpacerItem(40, 20, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        self.horizontalLayout_2.addItem(self.horizontalSpacer)


        self.verticalLayout_2.addLayout(self.horizontalLayout_2)


        self.horizontalLayout.addLayout(self.verticalLayout_2)


        self.gridLayout_2.addWidget(self.infoCard)

        self.galleryHeaderLayout = QHBoxLayout()
        self.galleryHeaderLayout.setSpacing(10)
        self.galleryHeaderLayout.setObjectName(u"galleryHeaderLayout")
        self.galleryTitle = QLabel(GameInfo)
        self.galleryTitle.setObjectName(u"galleryTitle")
        self.galleryTitle.setProperty(u"role", u"sectionTitle")

        self.galleryHeaderLayout.addWidget(self.galleryTitle)

        self.galleryHint = QLabel(GameInfo)
        self.galleryHint.setObjectName(u"galleryHint")
        self.galleryHint.setProperty(u"role", u"muted")

        self.galleryHeaderLayout.addWidget(self.galleryHint)

        self.galleryHeaderSpacer = QSpacerItem(40, 20, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        self.galleryHeaderLayout.addItem(self.galleryHeaderSpacer)


        self.gridLayout_2.addLayout(self.galleryHeaderLayout)

        self.epsListWidget = BaseListWidget(GameInfo)
        self.epsListWidget.setObjectName(u"epsListWidget")
        self.epsListWidget.setTextElideMode(Qt.ElideRight)
        self.epsListWidget.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.epsListWidget.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.epsListWidget.setSpacing(12)

        self.gridLayout_2.addWidget(self.epsListWidget)


        self.retranslateUi(GameInfo)
        self.iosButton.clicked.connect(GameInfo.CopyIos)
        self.androidButton.clicked.connect(GameInfo.CopyAndroid)

        QMetaObject.connectSlotsByName(GameInfo)
    # setupUi

    def retranslateUi(self, GameInfo):
        GameInfo.setWindowTitle(QCoreApplication.translate("GameInfo", u"\u6e38\u620f\u8be6\u60c5", None))
        self.picture.setText("")
        self.title.setText("")
#if QT_CONFIG(tooltip)
        self.icon_1.setToolTip(QCoreApplication.translate("GameInfo", u"\u7f16\u8f91\u63a8\u8350", None))
#endif // QT_CONFIG(tooltip)
        self.icon_1.setText("")
#if QT_CONFIG(tooltip)
        self.icon_2.setToolTip(QCoreApplication.translate("GameInfo", u"\u6210\u4eba\u5185\u5bb9", None))
#endif // QT_CONFIG(tooltip)
        self.icon_2.setText("")
#if QT_CONFIG(tooltip)
        self.icon_3.setToolTip(QCoreApplication.translate("GameInfo", u"\u652f\u6301 Android", None))
#endif // QT_CONFIG(tooltip)
        self.icon_3.setText("")
#if QT_CONFIG(tooltip)
        self.icon_4.setToolTip(QCoreApplication.translate("GameInfo", u"\u652f\u6301 iOS", None))
#endif // QT_CONFIG(tooltip)
        self.icon_4.setText("")
        self.updateTick.setText("")
        self.androidButton.setText(QCoreApplication.translate("GameInfo", u"\u590d\u5236\u5b89\u5353\u4e0b\u8f7d\u5730\u5740", None))
        self.iosButton.setText(QCoreApplication.translate("GameInfo", u"\u590d\u5236 iOS \u4e0b\u8f7d\u5730\u5740", None))
        self.commentButton.setText(QCoreApplication.translate("GameInfo", u"\u8bc4\u8bba", None))
        self.galleryTitle.setText(QCoreApplication.translate("GameInfo", u"\u6e38\u620f\u622a\u56fe", None))
        self.galleryHint.setText(QCoreApplication.translate("GameInfo", u"\u70b9\u51fb\u622a\u56fe\u53ef\u67e5\u770b\u5927\u56fe / \u8d85\u5206", None))
    # retranslateUi

