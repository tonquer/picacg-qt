# -*- coding: utf-8 -*-

################################################################################
## Form generated from reading UI file 'ui_format_widget.ui'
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
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QHBoxLayout, QHeaderView,
    QLabel, QPushButton, QSizePolicy, QSpacerItem,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)
import images_rc

class Ui_FormatWidget(object):
    def setupUi(self, FormatWidget):
        if not FormatWidget.objectName():
            FormatWidget.setObjectName(u"FormatWidget")
        FormatWidget.resize(680, 460)
        FormatWidget.setMinimumSize(QSize(680, 460))
        self.verticalLayout = QVBoxLayout(FormatWidget)
        self.verticalLayout.setSpacing(12)
        self.verticalLayout.setObjectName(u"verticalLayout")
        self.verticalLayout.setContentsMargins(24, 20, 24, 20)
        self.horizontalLayout = QHBoxLayout()
        self.horizontalLayout.setSpacing(10)
        self.horizontalLayout.setObjectName(u"horizontalLayout")
        self.label_4 = QLabel(FormatWidget)
        self.label_4.setObjectName(u"label_4")
        sizePolicy = QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        sizePolicy.setHorizontalStretch(1)
        sizePolicy.setVerticalStretch(0)
        sizePolicy.setHeightForWidth(self.label_4.sizePolicy().hasHeightForWidth())
        self.label_4.setSizePolicy(sizePolicy)
        self.label_4.setProperty(u"role", u"muted")
        self.label_4.setWordWrap(True)

        self.horizontalLayout.addWidget(self.label_4)

        self.pushButton = QPushButton(FormatWidget)
        self.pushButton.setObjectName(u"pushButton")
        self.pushButton.setMinimumSize(QSize(88, 0))

        self.horizontalLayout.addWidget(self.pushButton)


        self.verticalLayout.addLayout(self.horizontalLayout)

        self.tableWidget = QTableWidget(FormatWidget)
        if (self.tableWidget.columnCount() < 4):
            self.tableWidget.setColumnCount(4)
        __qtablewidgetitem = QTableWidgetItem()
        self.tableWidget.setHorizontalHeaderItem(0, __qtablewidgetitem)
        __qtablewidgetitem1 = QTableWidgetItem()
        self.tableWidget.setHorizontalHeaderItem(1, __qtablewidgetitem1)
        __qtablewidgetitem2 = QTableWidgetItem()
        self.tableWidget.setHorizontalHeaderItem(2, __qtablewidgetitem2)
        __qtablewidgetitem3 = QTableWidgetItem()
        self.tableWidget.setHorizontalHeaderItem(3, __qtablewidgetitem3)
        self.tableWidget.setObjectName(u"tableWidget")
        sizePolicy1 = QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        sizePolicy1.setHorizontalStretch(0)
        sizePolicy1.setVerticalStretch(0)
        sizePolicy1.setHeightForWidth(self.tableWidget.sizePolicy().hasHeightForWidth())
        self.tableWidget.setSizePolicy(sizePolicy1)
        self.tableWidget.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tableWidget.setAlternatingRowColors(True)
        self.tableWidget.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tableWidget.setShowGrid(False)
        self.tableWidget.setSortingEnabled(False)
        self.tableWidget.horizontalHeader().setVisible(True)
        self.tableWidget.horizontalHeader().setCascadingSectionResizes(False)
        self.tableWidget.horizontalHeader().setHighlightSections(False)
        self.tableWidget.horizontalHeader().setProperty(u"showSortIndicator", False)
        self.tableWidget.horizontalHeader().setStretchLastSection(False)
        self.tableWidget.verticalHeader().setVisible(False)
        self.tableWidget.verticalHeader().setCascadingSectionResizes(False)
        self.tableWidget.verticalHeader().setMinimumSectionSize(48)
        self.tableWidget.verticalHeader().setDefaultSectionSize(48)
        self.tableWidget.verticalHeader().setHighlightSections(False)
        self.tableWidget.verticalHeader().setProperty(u"showSortIndicator", False)
        self.tableWidget.verticalHeader().setStretchLastSection(False)

        self.verticalLayout.addWidget(self.tableWidget)

        self.horizontalLayout_3 = QHBoxLayout()
        self.horizontalLayout_3.setSpacing(10)
        self.horizontalLayout_3.setObjectName(u"horizontalLayout_3")
        self.resetButton = QPushButton(FormatWidget)
        self.resetButton.setObjectName(u"resetButton")
        self.resetButton.setMinimumSize(QSize(92, 34))
        self.resetButton.setProperty(u"variant", u"secondary")

        self.horizontalLayout_3.addWidget(self.resetButton)

        self.footerSpacer = QSpacerItem(40, 20, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        self.horizontalLayout_3.addItem(self.footerSpacer)

        self.closeButton = QPushButton(FormatWidget)
        self.closeButton.setObjectName(u"closeButton")
        self.closeButton.setMinimumSize(QSize(92, 34))

        self.horizontalLayout_3.addWidget(self.closeButton)

        self.saveButton = QPushButton(FormatWidget)
        self.saveButton.setObjectName(u"saveButton")
        self.saveButton.setMinimumSize(QSize(92, 34))
        self.saveButton.setProperty(u"variant", u"primary")

        self.horizontalLayout_3.addWidget(self.saveButton)


        self.verticalLayout.addLayout(self.horizontalLayout_3)


        self.retranslateUi(FormatWidget)

        QMetaObject.connectSlotsByName(FormatWidget)
    # setupUi

    def retranslateUi(self, FormatWidget):
        FormatWidget.setWindowTitle(QCoreApplication.translate("FormatWidget", u"\u8f93\u51fa\u683c\u5f0f\u8f6c\u6362\u89c4\u5219", None))
        self.label_4.setText(QCoreApplication.translate("FormatWidget", u"\u7cbe\u786e\u683c\u5f0f\u4f18\u5148\u4e8e *\uff0c\u4e13\u5c5e\u5206\u7c7b\u4f18\u5148\u4e8e\u5168\u90e8", None))
        self.pushButton.setText(QCoreApplication.translate("FormatWidget", u"\u6dfb\u52a0\u89c4\u5219", None))
        ___qtablewidgetitem = self.tableWidget.horizontalHeaderItem(0)
        ___qtablewidgetitem.setText(QCoreApplication.translate("FormatWidget", u"\u5206\u7c7b", None));
        ___qtablewidgetitem1 = self.tableWidget.horizontalHeaderItem(1)
        ___qtablewidgetitem1.setText(QCoreApplication.translate("FormatWidget", u"\u6e90\u683c\u5f0f", None));
        ___qtablewidgetitem2 = self.tableWidget.horizontalHeaderItem(2)
        ___qtablewidgetitem2.setText(QCoreApplication.translate("FormatWidget", u"\u76ee\u6807\u683c\u5f0f", None));
        ___qtablewidgetitem3 = self.tableWidget.horizontalHeaderItem(3)
        ___qtablewidgetitem3.setText(QCoreApplication.translate("FormatWidget", u"\u64cd\u4f5c", None));
        self.resetButton.setText(QCoreApplication.translate("FormatWidget", u"\u6062\u590d\u9ed8\u8ba4", None))
        self.closeButton.setText(QCoreApplication.translate("FormatWidget", u"\u53d6\u6d88", None))
        self.saveButton.setText(QCoreApplication.translate("FormatWidget", u"\u4fdd\u5b58", None))
    # retranslateUi

