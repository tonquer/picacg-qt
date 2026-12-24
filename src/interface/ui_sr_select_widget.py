# -*- coding: utf-8 -*-

################################################################################
## Form generated from reading UI file 'ui_sr_select_widget.ui'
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
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QPushButton, QSizePolicy, QSpacerItem, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget)
import images_rc

class Ui_SrSelect(object):
    def setupUi(self, SrSelect):
        if not SrSelect.objectName():
            SrSelect.setObjectName(u"SrSelect")
        SrSelect.resize(940, 620)
        SrSelect.setMinimumSize(QSize(720, 500))
        self.verticalLayout = QVBoxLayout(SrSelect)
        self.verticalLayout.setSpacing(10)
        self.verticalLayout.setObjectName(u"verticalLayout")
        self.verticalLayout.setContentsMargins(20, 18, 20, 18)
        self.headerLayout = QHBoxLayout()
        self.headerLayout.setSpacing(10)
        self.headerLayout.setObjectName(u"headerLayout")
        self.titleLabel = QLabel(SrSelect)
        self.titleLabel.setObjectName(u"titleLabel")
        self.titleLabel.setProperty(u"role", u"pageTitle")

        self.headerLayout.addWidget(self.titleLabel)

        self.headerSpacer = QSpacerItem(40, 20, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        self.headerLayout.addItem(self.headerSpacer)

        self.downloadModelButton = QPushButton(SrSelect)
        self.downloadModelButton.setObjectName(u"downloadModelButton")
        self.downloadModelButton.setProperty(u"variant", u"secondary")

        self.headerLayout.addWidget(self.downloadModelButton)


        self.verticalLayout.addLayout(self.headerLayout)

        self.descLayout = QVBoxLayout()
        self.descLayout.setSpacing(2)
        self.descLayout.setObjectName(u"descLayout")
        self.label_4 = QLabel(SrSelect)
        self.label_4.setObjectName(u"label_4")
        self.label_4.setProperty(u"role", u"muted")
        self.label_4.setWordWrap(True)

        self.descLayout.addWidget(self.label_4)

        self.label = QLabel(SrSelect)
        self.label.setObjectName(u"label")
        self.label.setProperty(u"role", u"muted")
        self.label.setWordWrap(True)

        self.descLayout.addWidget(self.label)


        self.verticalLayout.addLayout(self.descLayout)

        self.filterLayout = QHBoxLayout()
        self.filterLayout.setSpacing(8)
        self.filterLayout.setObjectName(u"filterLayout")
        self.searchEdit = QLineEdit(SrSelect)
        self.searchEdit.setObjectName(u"searchEdit")
        self.searchEdit.setClearButtonEnabled(True)

        self.filterLayout.addWidget(self.searchEdit)

        self.algoFilter = QComboBox(SrSelect)
        self.algoFilter.addItem("")
        self.algoFilter.setObjectName(u"algoFilter")
        self.algoFilter.setMinimumSize(QSize(135, 0))

        self.filterLayout.addWidget(self.algoFilter)

        self.sceneFilter = QComboBox(SrSelect)
        self.sceneFilter.addItem("")
        self.sceneFilter.setObjectName(u"sceneFilter")
        self.sceneFilter.setMinimumSize(QSize(120, 0))

        self.filterLayout.addWidget(self.sceneFilter)

        self.scaleFilter = QComboBox(SrSelect)
        self.scaleFilter.addItem("")
        self.scaleFilter.addItem("")
        self.scaleFilter.addItem("")
        self.scaleFilter.addItem("")
        self.scaleFilter.addItem("")
        self.scaleFilter.setObjectName(u"scaleFilter")
        self.scaleFilter.setMinimumSize(QSize(92, 0))

        self.filterLayout.addWidget(self.scaleFilter)

        self.onlyAvailableCheck = QCheckBox(SrSelect)
        self.onlyAvailableCheck.setObjectName(u"onlyAvailableCheck")

        self.filterLayout.addWidget(self.onlyAvailableCheck)


        self.verticalLayout.addLayout(self.filterLayout)

        self.tableWidget = QTableWidget(SrSelect)
        if (self.tableWidget.columnCount() < 8):
            self.tableWidget.setColumnCount(8)
        __qtablewidgetitem = QTableWidgetItem()
        self.tableWidget.setHorizontalHeaderItem(0, __qtablewidgetitem)
        __qtablewidgetitem1 = QTableWidgetItem()
        self.tableWidget.setHorizontalHeaderItem(1, __qtablewidgetitem1)
        __qtablewidgetitem2 = QTableWidgetItem()
        self.tableWidget.setHorizontalHeaderItem(2, __qtablewidgetitem2)
        __qtablewidgetitem3 = QTableWidgetItem()
        self.tableWidget.setHorizontalHeaderItem(3, __qtablewidgetitem3)
        __qtablewidgetitem4 = QTableWidgetItem()
        self.tableWidget.setHorizontalHeaderItem(4, __qtablewidgetitem4)
        __qtablewidgetitem5 = QTableWidgetItem()
        self.tableWidget.setHorizontalHeaderItem(5, __qtablewidgetitem5)
        __qtablewidgetitem6 = QTableWidgetItem()
        self.tableWidget.setHorizontalHeaderItem(6, __qtablewidgetitem6)
        __qtablewidgetitem7 = QTableWidgetItem()
        self.tableWidget.setHorizontalHeaderItem(7, __qtablewidgetitem7)
        self.tableWidget.setObjectName(u"tableWidget")
        self.tableWidget.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tableWidget.setAlternatingRowColors(True)
        self.tableWidget.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tableWidget.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tableWidget.setShowGrid(False)
        self.tableWidget.setSortingEnabled(True)
        self.tableWidget.horizontalHeader().setVisible(True)
        self.tableWidget.horizontalHeader().setCascadingSectionResizes(False)
        self.tableWidget.horizontalHeader().setHighlightSections(False)
        self.tableWidget.horizontalHeader().setProperty(u"showSortIndicator", True)
        self.tableWidget.horizontalHeader().setStretchLastSection(True)
        self.tableWidget.verticalHeader().setVisible(False)
        self.tableWidget.verticalHeader().setDefaultSectionSize(34)

        self.verticalLayout.addWidget(self.tableWidget)

        self.horizontalLayout_3 = QHBoxLayout()
        self.horizontalLayout_3.setSpacing(10)
        self.horizontalLayout_3.setObjectName(u"horizontalLayout_3")
        self.tipLabel = QLabel(SrSelect)
        self.tipLabel.setObjectName(u"tipLabel")
        self.tipLabel.setProperty(u"role", u"muted")

        self.horizontalLayout_3.addWidget(self.tipLabel)

        self.footerSpacer = QSpacerItem(40, 20, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        self.horizontalLayout_3.addItem(self.footerSpacer)

        self.closeButton = QPushButton(SrSelect)
        self.closeButton.setObjectName(u"closeButton")
        self.closeButton.setMinimumSize(QSize(92, 34))

        self.horizontalLayout_3.addWidget(self.closeButton)

        self.saveButton = QPushButton(SrSelect)
        self.saveButton.setObjectName(u"saveButton")
        self.saveButton.setMinimumSize(QSize(92, 34))
        self.saveButton.setProperty(u"variant", u"primary")

        self.horizontalLayout_3.addWidget(self.saveButton)


        self.verticalLayout.addLayout(self.horizontalLayout_3)


        self.retranslateUi(SrSelect)

        QMetaObject.connectSlotsByName(SrSelect)
    # setupUi

    def retranslateUi(self, SrSelect):
        SrSelect.setWindowTitle(QCoreApplication.translate("SrSelect", u"\u9009\u62e9\u8d85\u5206\u6a21\u578b", None))
        self.titleLabel.setText(QCoreApplication.translate("SrSelect", u"\u9009\u62e9\u8d85\u5206\u6a21\u578b", None))
        self.downloadModelButton.setText(QCoreApplication.translate("SrSelect", u"\u4e0b\u8f7d\u6a21\u578b", None))
        self.label_4.setText(QCoreApplication.translate("SrSelect", u"\u652f\u6301 Waifu2x\u3001Real-CUGAN\u3001RealSR\uff08\u652f\u6301 GPU/CPU\uff09\u53ca Real-ESRGAN / JaNai / APISR / ClearReality / Nomos / OpenModelDB \u7b49\u7cfb\u5217\uff08\u4ec5 GPU\uff09", None))
        self.label.setText(QCoreApplication.translate("SrSelect", u"\u9ed1\u767d/\u5f69\u9875\u6df7\u5408\u6f2b\u753b\u63a8\u8350 JaNai Auto\uff1b\u5f69\u6f2b\u63d2\u753b\u9ad8\u901f\u63a8\u8350 IllustrationJaNai V3 SPAN\uff1b\u4f4e\u914d\u6216 CPU \u6a21\u5f0f\u63a8\u8350 Waifu2x / Real-CUGAN", None))
        self.searchEdit.setPlaceholderText(QCoreApplication.translate("SrSelect", u"\u641c\u7d22\u6a21\u578b\u540d\u3001\u7cfb\u5217\u3001\u6807\u7b7e\u6216\u9002\u7528\u8bf4\u660e...", None))
        self.algoFilter.setItemText(0, QCoreApplication.translate("SrSelect", u"\u5168\u90e8\u7cfb\u5217", None))

        self.sceneFilter.setItemText(0, QCoreApplication.translate("SrSelect", u"\u5168\u90e8\u573a\u666f", None))

        self.scaleFilter.setItemText(0, QCoreApplication.translate("SrSelect", u"\u5168\u90e8\u500d\u7387", None))
        self.scaleFilter.setItemText(1, QCoreApplication.translate("SrSelect", u"1x", None))
        self.scaleFilter.setItemText(2, QCoreApplication.translate("SrSelect", u"2x", None))
        self.scaleFilter.setItemText(3, QCoreApplication.translate("SrSelect", u"3x", None))
        self.scaleFilter.setItemText(4, QCoreApplication.translate("SrSelect", u"4x", None))

        self.onlyAvailableCheck.setText(QCoreApplication.translate("SrSelect", u"\u4ec5\u672c\u5730\u53ef\u7528", None))
        ___qtablewidgetitem = self.tableWidget.horizontalHeaderItem(0)
        ___qtablewidgetitem.setText(QCoreApplication.translate("SrSelect", u"\u6a21\u578b\u540d", None));
        ___qtablewidgetitem1 = self.tableWidget.horizontalHeaderItem(1)
        ___qtablewidgetitem1.setText(QCoreApplication.translate("SrSelect", u"\u6807\u7b7e", None));
        ___qtablewidgetitem2 = self.tableWidget.horizontalHeaderItem(2)
        ___qtablewidgetitem2.setText(QCoreApplication.translate("SrSelect", u"\u7cfb\u5217", None));
        ___qtablewidgetitem3 = self.tableWidget.horizontalHeaderItem(3)
        ___qtablewidgetitem3.setText(QCoreApplication.translate("SrSelect", u"\u500d\u7387", None));
        ___qtablewidgetitem4 = self.tableWidget.horizontalHeaderItem(4)
        ___qtablewidgetitem4.setText(QCoreApplication.translate("SrSelect", u"\u964d\u566a", None));
        ___qtablewidgetitem5 = self.tableWidget.horizontalHeaderItem(5)
        ___qtablewidgetitem5.setText(QCoreApplication.translate("SrSelect", u"\u901f\u5ea6", None));
        ___qtablewidgetitem6 = self.tableWidget.horizontalHeaderItem(6)
        ___qtablewidgetitem6.setText(QCoreApplication.translate("SrSelect", u"\u72b6\u6001", None));
        ___qtablewidgetitem7 = self.tableWidget.horizontalHeaderItem(7)
        ___qtablewidgetitem7.setText(QCoreApplication.translate("SrSelect", u"\u9002\u7528\u8bf4\u660e", None));
        self.tipLabel.setText(QCoreApplication.translate("SrSelect", u"\u63d0\u793a\uff1a\u53cc\u51fb\u884c\u53ef\u76f4\u63a5\u786e\u8ba4\u9009\u62e9", None))
        self.closeButton.setText(QCoreApplication.translate("SrSelect", u"\u53d6\u6d88", None))
        self.saveButton.setText(QCoreApplication.translate("SrSelect", u"\u786e\u5b9a", None))
    # retranslateUi

