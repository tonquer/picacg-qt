# -*- coding: utf-8 -*-

################################################################################
## Form generated from reading UI file 'ui_author_update.ui'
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
from PySide6.QtWidgets import (QApplication, QCheckBox, QFrame, QGridLayout,
    QHBoxLayout, QLabel, QLineEdit, QListWidgetItem,
    QPushButton, QSizePolicy, QSpacerItem, QVBoxLayout,
    QWidget)

from component.box.wheel_combo_box import WheelComboBox
from component.box.wheel_spin_box import WheelSpinBox
from component.list.comic_list_widget import ComicListWidget
from component.scroll_area.smooth_scroll_area import SmoothScrollArea

class Ui_AuthorUpdate(object):
    def setupUi(self, AuthorUpdate):
        if not AuthorUpdate.objectName():
            AuthorUpdate.setObjectName(u"AuthorUpdate")
        AuthorUpdate.resize(785, 404)
        self.gridLayout_2 = QGridLayout(AuthorUpdate)
        self.gridLayout_2.setSpacing(10)
        self.gridLayout_2.setObjectName(u"gridLayout_2")
        self.gridLayout_2.setContentsMargins(12, 10, 12, 10)
        self.widget = QFrame(AuthorUpdate)
        self.widget.setObjectName(u"widget")
        sizePolicy = QSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        sizePolicy.setHorizontalStretch(0)
        sizePolicy.setVerticalStretch(0)
        sizePolicy.setHeightForWidth(self.widget.sizePolicy().hasHeightForWidth())
        self.widget.setSizePolicy(sizePolicy)
        self.widget.setProperty(u"role", u"card")
        self.verticalLayout_top = QVBoxLayout(self.widget)
        self.verticalLayout_top.setSpacing(8)
        self.verticalLayout_top.setObjectName(u"verticalLayout_top")
        self.verticalLayout_top.setContentsMargins(12, 10, 12, 10)
        self.horizontalLayout_2 = QHBoxLayout()
        self.horizontalLayout_2.setSpacing(8)
        self.horizontalLayout_2.setObjectName(u"horizontalLayout_2")
        self.label = QLabel(self.widget)
        self.label.setObjectName(u"label")
        self.label.setProperty(u"role", u"muted")

        self.horizontalLayout_2.addWidget(self.label)

        self.lineEdit = QLineEdit(self.widget)
        self.lineEdit.setObjectName(u"lineEdit")
        self.lineEdit.setClearButtonEnabled(True)

        self.horizontalLayout_2.addWidget(self.lineEdit)

        self.refreshButton = QPushButton(self.widget)
        self.refreshButton.setObjectName(u"refreshButton")

        self.horizontalLayout_2.addWidget(self.refreshButton)


        self.verticalLayout_top.addLayout(self.horizontalLayout_2)

        self.authorFilterBarLayout = QHBoxLayout()
        self.authorFilterBarLayout.setSpacing(8)
        self.authorFilterBarLayout.setObjectName(u"authorFilterBarLayout")
        self.authorFilterLabel = QLabel(self.widget)
        self.authorFilterLabel.setObjectName(u"authorFilterLabel")
        self.authorFilterLabel.setProperty(u"role", u"muted")

        self.authorFilterBarLayout.addWidget(self.authorFilterLabel)

        self.unfoldButton = QPushButton(self.widget)
        self.unfoldButton.setObjectName(u"unfoldButton")

        self.authorFilterBarLayout.addWidget(self.unfoldButton)

        self.selectAllButton = QPushButton(self.widget)
        self.selectAllButton.setObjectName(u"selectAllButton")

        self.authorFilterBarLayout.addWidget(self.selectAllButton)

        self.saveButton = QPushButton(self.widget)
        self.saveButton.setObjectName(u"saveButton")
        self.saveButton.setProperty(u"variant", u"primary")

        self.authorFilterBarLayout.addWidget(self.saveButton)

        self.authorNumLabel = QLabel(self.widget)
        self.authorNumLabel.setObjectName(u"authorNumLabel")
        self.authorNumLabel.setProperty(u"role", u"muted")

        self.authorFilterBarLayout.addWidget(self.authorNumLabel)

        self.hideFavoriteBox = QCheckBox(self.widget)
        self.hideFavoriteBox.setObjectName(u"hideFavoriteBox")

        self.authorFilterBarLayout.addWidget(self.hideFavoriteBox)

        self.authorFilterSpacer = QSpacerItem(40, 20, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        self.authorFilterBarLayout.addItem(self.authorFilterSpacer)

        self.msgLabel = QLabel(self.widget)
        self.msgLabel.setObjectName(u"msgLabel")
        self.msgLabel.setProperty(u"role", u"muted")

        self.authorFilterBarLayout.addWidget(self.msgLabel)


        self.verticalLayout_top.addLayout(self.authorFilterBarLayout)

        self.authorScrollArea = SmoothScrollArea(self.widget)
        self.authorScrollArea.setObjectName(u"authorScrollArea")
        sizePolicy1 = QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        sizePolicy1.setHorizontalStretch(0)
        sizePolicy1.setVerticalStretch(0)
        sizePolicy1.setHeightForWidth(self.authorScrollArea.sizePolicy().hasHeightForWidth())
        self.authorScrollArea.setSizePolicy(sizePolicy1)
        self.authorScrollArea.setMaximumSize(QSize(16777215, 168))
        self.authorScrollArea.setFrameShape(QFrame.Shape.NoFrame)
        self.authorScrollArea.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.authorScrollArea.setWidgetResizable(True)
        self.authorPanel = QWidget()
        self.authorPanel.setObjectName(u"authorPanel")
        self.authorPanel.setGeometry(QRect(0, 0, 737, 54))
        self.authorScrollArea.setWidget(self.authorPanel)

        self.verticalLayout_top.addWidget(self.authorScrollArea)


        self.gridLayout_2.addWidget(self.widget, 0, 0, 1, 1)

        self.gridLayout_3 = QGridLayout()
        self.gridLayout_3.setObjectName(u"gridLayout_3")
        self.bookList = ComicListWidget(AuthorUpdate)
        self.bookList.setObjectName(u"bookList")
        self.bookList.setStyleSheet(u"")

        self.gridLayout_3.addWidget(self.bookList, 0, 0, 1, 1)


        self.gridLayout_2.addLayout(self.gridLayout_3, 1, 0, 1, 1)

        self.gridLayout_4 = QGridLayout()
        self.gridLayout_4.setObjectName(u"gridLayout_4")
        self.horizontalLayout = QHBoxLayout()
        self.horizontalLayout.setSpacing(8)
        self.horizontalLayout.setObjectName(u"horizontalLayout")
        self.rangeBox = WheelComboBox(AuthorUpdate)
        self.rangeBox.addItem("")
        self.rangeBox.addItem("")
        self.rangeBox.addItem("")
        self.rangeBox.addItem("")
        self.rangeBox.setObjectName(u"rangeBox")
        self.rangeBox.setMinimumSize(QSize(100, 0))

        self.horizontalLayout.addWidget(self.rangeBox)

        self.onlineLimitWidget = QWidget(AuthorUpdate)
        self.onlineLimitWidget.setObjectName(u"onlineLimitWidget")
        self.onlineLimitLayout = QHBoxLayout(self.onlineLimitWidget)
        self.onlineLimitLayout.setSpacing(8)
        self.onlineLimitLayout.setObjectName(u"onlineLimitLayout")
        self.onlineLimitLayout.setContentsMargins(0, 0, 0, 0)
        self.favLimitLabel = QLabel(self.onlineLimitWidget)
        self.favLimitLabel.setObjectName(u"favLimitLabel")
        self.favLimitLabel.setProperty(u"role", u"muted")

        self.onlineLimitLayout.addWidget(self.favLimitLabel)

        self.favLimitSpin = WheelSpinBox(self.onlineLimitWidget)
        self.favLimitSpin.setObjectName(u"favLimitSpin")
        self.favLimitSpin.setMinimumSize(QSize(84, 28))
        self.favLimitSpin.setMinimum(1)
        self.favLimitSpin.setMaximum(200)
        self.favLimitSpin.setSingleStep(5)
        self.favLimitSpin.setValue(20)

        self.onlineLimitLayout.addWidget(self.favLimitSpin)

        self.authorLimitLabel = QLabel(self.onlineLimitWidget)
        self.authorLimitLabel.setObjectName(u"authorLimitLabel")
        self.authorLimitLabel.setProperty(u"role", u"muted")

        self.onlineLimitLayout.addWidget(self.authorLimitLabel)

        self.authorLimitSpin = WheelSpinBox(self.onlineLimitWidget)
        self.authorLimitSpin.setObjectName(u"authorLimitSpin")
        self.authorLimitSpin.setMinimumSize(QSize(84, 28))
        self.authorLimitSpin.setMinimum(1)
        self.authorLimitSpin.setMaximum(500)
        self.authorLimitSpin.setSingleStep(10)
        self.authorLimitSpin.setValue(50)

        self.onlineLimitLayout.addWidget(self.authorLimitSpin)


        self.horizontalLayout.addWidget(self.onlineLimitWidget)

        self.horizontalSpacer = QSpacerItem(40, 20, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        self.horizontalLayout.addItem(self.horizontalSpacer)

        self.pages = QLabel(AuthorUpdate)
        self.pages.setObjectName(u"pages")
        self.pages.setMinimumSize(QSize(0, 30))

        self.horizontalLayout.addWidget(self.pages)

        self.line = QFrame(AuthorUpdate)
        self.line.setObjectName(u"line")
        self.line.setFrameShape(QFrame.Shape.VLine)
        self.line.setFrameShadow(QFrame.Shadow.Sunken)

        self.horizontalLayout.addWidget(self.line)

        self.spinBox = WheelSpinBox(AuthorUpdate)
        self.spinBox.setObjectName(u"spinBox")
        self.spinBox.setMinimumSize(QSize(50, 30))
        self.spinBox.setMinimum(1)
        self.spinBox.setMaximum(1)

        self.horizontalLayout.addWidget(self.spinBox)

        self.line_3 = QFrame(AuthorUpdate)
        self.line_3.setObjectName(u"line_3")
        self.line_3.setFrameShape(QFrame.Shape.VLine)
        self.line_3.setFrameShadow(QFrame.Shadow.Sunken)

        self.horizontalLayout.addWidget(self.line_3)

        self.jumpButton = QPushButton(AuthorUpdate)
        self.jumpButton.setObjectName(u"jumpButton")
        self.jumpButton.setMinimumSize(QSize(0, 30))

        self.horizontalLayout.addWidget(self.jumpButton)


        self.gridLayout_4.addLayout(self.horizontalLayout, 0, 0, 1, 1)


        self.gridLayout_2.addLayout(self.gridLayout_4, 2, 0, 1, 1)

        self.gridLayout_2.setRowStretch(1, 1)

        self.retranslateUi(AuthorUpdate)

        self.rangeBox.setCurrentIndex(1)


        QMetaObject.connectSlotsByName(AuthorUpdate)
    # setupUi

    def retranslateUi(self, AuthorUpdate):
        AuthorUpdate.setWindowTitle(QCoreApplication.translate("AuthorUpdate", u"\u4f5c\u8005\u66f4\u65b0", None))
        self.label.setText(QCoreApplication.translate("AuthorUpdate", u"\u641c\u7d22\uff1a", None))
        self.lineEdit.setPlaceholderText(QCoreApplication.translate("AuthorUpdate", u"\u641c\u7d22\u4f5c\u8005 / \u6807\u9898 / \u5206\u7c7b\u2026", None))
        self.refreshButton.setText(QCoreApplication.translate("AuthorUpdate", u"\u5237\u65b0", None))
        self.authorFilterLabel.setText(QCoreApplication.translate("AuthorUpdate", u"\u4f5c\u8005\u8fc7\u6ee4\uff1a", None))
        self.unfoldButton.setText(QCoreApplication.translate("AuthorUpdate", u"\u5c55\u5f00", None))
        self.selectAllButton.setText(QCoreApplication.translate("AuthorUpdate", u"\u5168\u9009", None))
        self.saveButton.setText(QCoreApplication.translate("AuthorUpdate", u"\u786e\u5b9a", None))
        self.authorNumLabel.setText("")
        self.hideFavoriteBox.setText(QCoreApplication.translate("AuthorUpdate", u"\u9690\u85cf\u5df2\u6536\u85cf", None))
        self.msgLabel.setText("")
        self.rangeBox.setItemText(0, QCoreApplication.translate("AuthorUpdate", u"\u6700\u8fd17\u5929", None))
        self.rangeBox.setItemText(1, QCoreApplication.translate("AuthorUpdate", u"\u6700\u8fd130\u5929", None))
        self.rangeBox.setItemText(2, QCoreApplication.translate("AuthorUpdate", u"\u6700\u8fd190\u5929", None))
        self.rangeBox.setItemText(3, QCoreApplication.translate("AuthorUpdate", u"\u5168\u90e8", None))

        self.favLimitLabel.setText(QCoreApplication.translate("AuthorUpdate", u"\u68c0\u6d4b\u6536\u85cf\u4e0a\u9650\uff1a", None))
#if QT_CONFIG(tooltip)
        self.favLimitSpin.setToolTip(QCoreApplication.translate("AuthorUpdate", u"\u975e\u672c\u5730\u6a21\u5f0f\u4e0b\u6700\u591a\u8bfb\u53d6\u7684\u4e91\u7aef\u6536\u85cf\u9875\u6570\uff08\u6bcf\u9875 20 \u672c\uff09\uff0c\u4fee\u6539\u540e\u70b9\u5237\u65b0\u751f\u6548", None))
#endif // QT_CONFIG(tooltip)
        self.favLimitSpin.setSuffix(QCoreApplication.translate("AuthorUpdate", u" \u9875", None))
        self.authorLimitLabel.setText(QCoreApplication.translate("AuthorUpdate", u"\u68c0\u6d4b\u4f5c\u8005\u4e0a\u9650\uff1a", None))
#if QT_CONFIG(tooltip)
        self.authorLimitSpin.setToolTip(QCoreApplication.translate("AuthorUpdate", u"\u975e\u672c\u5730\u6a21\u5f0f\u4e0b\u6700\u591a\u68c0\u6d4b\u7684\u4f5c\u8005\u6570\u91cf\uff08\u4f18\u5148\u6309\u6536\u85cf\u6570\u4e0e\u8fd1\u671f\u6536\u85cf\u6392\u5e8f\uff09\uff0c\u4fee\u6539\u540e\u70b9\u5237\u65b0\u751f\u6548", None))
#endif // QT_CONFIG(tooltip)
        self.authorLimitSpin.setSuffix(QCoreApplication.translate("AuthorUpdate", u" \u4f4d", None))
        self.pages.setText(QCoreApplication.translate("AuthorUpdate", u"\u9875", None))
        self.jumpButton.setText(QCoreApplication.translate("AuthorUpdate", u"\u8df3\u8f6c", None))
    # retranslateUi

