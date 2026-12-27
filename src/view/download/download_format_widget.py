from functools import partial

from PySide6.QtCore import Qt, QEvent
from PySide6.QtGui import QAction, QCursor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QMenu,
    QPushButton,
    QWidget,
)

from component.box.wheel_combo_box import WheelComboBox
from component.dialog.base_mask_dialog import BaseMaskDialog
from component.scroll.touch_scroll import InstallSmoothScroll
from config.setting import Setting
from interface.ui_format_widget import Ui_FormatWidget
from qt_owner import QtOwner
from tools.image_codec import NormalizeFormat
from tools.str import Str
from tools.tool import ToolUtil


class DownloadFormatWidget(BaseMaskDialog, Ui_FormatWidget):
    STATIC_SRC_FORMATS = ["*", "jpg", "png", "webp", "gif", "jxl", "apng"]
    STATIC_DST_FORMATS = ["jpg", "png", "webp", "gif", "jxl", "apng"]
    ANI_SRC_FORMATS = ["*", "gif", "webp", "apng", "jxl"]
    ANI_DST_FORMATS = ["webp", "gif", "jxl", "apng"]

    TYPE_ITEMS = [
        (QtOwner.FMT_TYPE_ALL, "全部 (静图)"),
        (QtOwner.FMT_TYPE_DOWNLOAD, "下载 (静图)"),
        (QtOwner.FMT_TYPE_CONVERT, "超分 (静图)"),
        (QtOwner.FMT_TYPE_ANIMATION, "动图"),
    ]

    _DEFAULT_NEW_RULE_CANDIDATES = [
        (QtOwner.FMT_TYPE_ANIMATION, "gif", "webp"),
        (QtOwner.FMT_TYPE_DOWNLOAD, "png", "webp"),
        (QtOwner.FMT_TYPE_CONVERT, "*", "webp"),
        (QtOwner.FMT_TYPE_ALL, "*", "webp"),
        (QtOwner.FMT_TYPE_DOWNLOAD, "jpg", "webp"),
    ]

    def __init__(self, parent):
        BaseMaskDialog.__init__(self, parent)
        Ui_FormatWidget.__init__(self)
        self.setupUi(self.widget)
        InstallSmoothScroll(self.tableWidget, vertical=True, horizontal=True)
        self.widget.setMinimumSize(680, 460)

        titleLabel, subtitleLabel, divider = self.BuildDialogHeader(
            "输出格式转换规则",
            "静图按「全部 / 下载 / 超分」生效，动图由「动图」单独处理；未命中规则时保持原格式。",
        )
        self.verticalLayout.insertWidget(0, titleLabel)
        self.verticalLayout.insertWidget(1, subtitleLabel)
        self.verticalLayout.insertWidget(2, divider)

        compact_qss = (
            "QWidget#fmtCellWrap { background: transparent; }"
            "QTableWidget::item { padding: 0px; }"
            "QTableWidget QComboBox { padding: 3px 26px 3px 10px; min-height: 28px; }"
            "QTableWidget QPushButton, QTableWidget QPushButton[variant=\"danger\"] {"
            " padding: 3px 12px; min-height: 28px; max-height: 16777215px; }"
        )
        self.tableWidget.setStyleSheet(compact_qss)
        self.tableWidget.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tableWidget.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tableWidget.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tableWidget.setAlternatingRowColors(True)
        self.tableWidget.setShowGrid(False)
        self.tableWidget.verticalHeader().setVisible(False)
        self.tableWidget.verticalHeader().setMinimumSectionSize(48)
        self.tableWidget.verticalHeader().setDefaultSectionSize(48)

        header = self.tableWidget.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        header.setSectionResizeMode(1, QHeaderView.Stretch)
        header.setSectionResizeMode(2, QHeaderView.Stretch)
        header.setSectionResizeMode(3, QHeaderView.Fixed)
        self.tableWidget.setColumnWidth(3, 100)

        self.tableWidget.customContextMenuRequested.connect(self.SelectMenu)
        self.pushButton.setProperty("variant", "secondary")
        self.pushButton.clicked.connect(lambda _checked=False: self.AddSuggestedRule())
        self.resetButton.setProperty("variant", "secondary")
        self.resetButton.clicked.connect(self.ResetToDefault)
        self.saveButton.clicked.connect(self.Save)
        self.closeButton.clicked.connect(self.close)
        self.ConfigureFooterButtons(
            self.horizontalLayout_3,
            confirmButton=self.saveButton,
            cancelButton=self.closeButton,
            leadingWidgets=[self.resetButton],
            minButtonWidth=92,
            buttonHeight=34,
        )

        self.typeList = [label for _, label in self.TYPE_ITEMS]
        self.formatList = list(self.STATIC_SRC_FORMATS)
        self.toFormatList = list(self.STATIC_DST_FORMATS)

        self._Load(Setting.DownloadConvertFmt.value)
        self.widget.adjustSize()

    @staticmethod
    def _WrapCellWidget(child: QWidget, centered: bool = False) -> QWidget:
        wrap = QWidget()
        wrap.setObjectName("fmtCellWrap")
        layout = QHBoxLayout(wrap)
        layout.setContentsMargins(6, 5, 6, 5)
        layout.setSpacing(0)
        if centered:
            layout.addStretch(1)
            layout.addWidget(child, 0, Qt.AlignmentFlag.AlignVCenter)
            layout.addStretch(1)
        else:
            layout.addWidget(child, 1, Qt.AlignmentFlag.AlignVCenter)
        wrap._innerWidget = child
        return wrap

    @staticmethod
    def _SyncComboPopupWidth(combo: WheelComboBox):
        view = combo.view()
        if view is None:
            return
        view.setTextElideMode(Qt.TextElideMode.ElideNone)
        fm = combo.fontMetrics()
        maxTextWidth = max(
            (fm.horizontalAdvance(combo.itemText(i)) for i in range(combo.count())),
            default=0,
        )
        if maxTextWidth > 0:
            view.setMinimumWidth(maxTextWidth + 44)

    def _GetCellControl(self, row: int, col: int):
        cell = self.tableWidget.cellWidget(row, col)
        if cell is None:
            return None
        return getattr(cell, "_innerWidget", cell)

    @staticmethod
    def _FormatDisplayText(fmt: str, legacy: bool = False) -> str:
        if fmt == "*":
            return "全部 (*)"
        label = fmt.upper()
        return "{} (旧)".format(label) if legacy else label

    @classmethod
    def _PopulateFormatCombo(cls, combo: WheelComboBox, formats, selectedFmt: str = ""):
        prev = combo.blockSignals(True)
        combo.clear()
        for fmt in formats:
            combo.addItem(cls._FormatDisplayText(fmt), fmt)

        normSelected = str(selectedFmt or "").strip().lower()
        if normSelected and normSelected != "*":
            normSelected = NormalizeFormat(normSelected) or normSelected

        if normSelected:
            idx = combo.findData(normSelected)
            if idx < 0:
                combo.addItem(cls._FormatDisplayText(normSelected, legacy=True), normSelected)
                idx = combo.count() - 1
            combo.setCurrentIndex(idx)
        elif combo.count() > 0:
            combo.setCurrentIndex(0)
        combo.blockSignals(prev)
        cls._SyncComboPopupWidth(combo)

    def _Load(self, rawValue: str):
        self.tableWidget.setRowCount(0)
        if rawValue:
            for v in str(rawValue).split(":"):
                v2 = v.split(",")
                if len(v2) < 3:
                    continue
                try:
                    indexType = int(v2[0].strip())
                except ValueError:
                    continue
                if indexType not in (
                    QtOwner.FMT_TYPE_ALL,
                    QtOwner.FMT_TYPE_DOWNLOAD,
                    QtOwner.FMT_TYPE_CONVERT,
                    QtOwner.FMT_TYPE_ANIMATION,
                ):
                    continue
                format1 = v2[1].strip().lower()
                toFormat = v2[2].strip().lower()
                self.Add(indexType, format1, toFormat)
        self._UpdateSummary()

    # 右键菜单
    def SelectMenu(self, pos):
        menu = QMenu(self.tableWidget)
        addAction = QAction(Str.GetStr(Str.Add), self)
        addAction.triggered.connect(lambda _checked=False: self.AddSuggestedRule())

        delAction = QAction(Str.GetStr(Str.Delete), self)
        delAction.triggered.connect(self.Delete)
        menu.addAction(addAction)
        menu.addAction(delAction)
        menu.exec_(QCursor.pos())

    def _ExistingRuleKeys(self):
        keys = set()
        for row in range(self.tableWidget.rowCount()):
            typeBox = self._GetCellControl(row, 0)
            srcBox = self._GetCellControl(row, 1)
            if isinstance(typeBox, WheelComboBox) and isinstance(srcBox, WheelComboBox):
                keys.add((typeBox.currentData(), srcBox.currentData()))
        return keys

    def AddSuggestedRule(self):
        existing = self._ExistingRuleKeys()
        for typeId, srcFmt, dstFmt in self._DEFAULT_NEW_RULE_CANDIDATES:
            if (typeId, srcFmt) not in existing:
                self.Add(typeId, srcFmt, dstFmt)
                return
        self.Add(QtOwner.FMT_TYPE_DOWNLOAD, "*", "webp")

    def Add(self, typeIndex=QtOwner.FMT_TYPE_DOWNLOAD, format="", toFormat=""):
        row_count = self.tableWidget.rowCount()
        self.tableWidget.setRowCount(row_count + 1)

        typeBox = WheelComboBox()
        for typeId, label in self.TYPE_ITEMS:
            typeBox.addItem(label, typeId)
        idx = typeBox.findData(typeIndex)
        if idx < 0:
            idx = 0
        typeBox.setCurrentIndex(idx)
        self._SyncComboPopupWidth(typeBox)
        actualTypeId = typeBox.currentData()

        isAni = actualTypeId == QtOwner.FMT_TYPE_ANIMATION
        srcFormats = self.ANI_SRC_FORMATS if isAni else self.STATIC_SRC_FORMATS
        dstFormats = self.ANI_DST_FORMATS if isAni else self.STATIC_DST_FORMATS

        defaultSrc = format or ("gif" if isAni else "*")
        defaultDst = toFormat or ("webp" if defaultSrc != "webp" else ("jxl" if isAni else "jpg"))

        srcBox = WheelComboBox()
        self._PopulateFormatCombo(srcBox, srcFormats, defaultSrc)

        dstBox = WheelComboBox()
        self._PopulateFormatCombo(dstBox, dstFormats, defaultDst)

        typeBox.currentIndexChanged.connect(partial(self._OnTypeChanged, typeBox))
        srcBox.currentIndexChanged.connect(self._UpdateSummary)
        dstBox.currentIndexChanged.connect(self._UpdateSummary)

        delBtn = QPushButton(Str.GetStr(Str.Delete))
        delBtn.setProperty("variant", "danger")
        delBtn.setMinimumWidth(72)
        delBtn.clicked.connect(partial(self.DeleteByButton, delBtn))

        typeWrap = self._WrapCellWidget(typeBox)
        srcWrap = self._WrapCellWidget(srcBox)
        dstWrap = self._WrapCellWidget(dstBox)
        delWrap = self._WrapCellWidget(delBtn, centered=True)

        self.tableWidget.setCellWidget(row_count, 0, typeWrap)
        self.tableWidget.setCellWidget(row_count, 1, srcWrap)
        self.tableWidget.setCellWidget(row_count, 2, dstWrap)
        self.tableWidget.setCellWidget(row_count, 3, delWrap)
        self._SyncRowGeometry(row_count)
        self._UpdateSummary()
        return

    def _SyncRowGeometry(self, row: int):
        rowHeight = 50
        actionColWidth = max(100, self.tableWidget.columnWidth(3))
        for col in range(4):
            cell = self.tableWidget.cellWidget(row, col)
            if cell is None:
                continue
            ctrl = self._GetCellControl(row, col)
            if isinstance(ctrl, WheelComboBox):
                self._SyncComboPopupWidth(ctrl)
            cell.ensurePolished()
            if ctrl is not None:
                ctrl.ensurePolished()
                ctrlSh = ctrl.sizeHint()
                rowHeight = max(rowHeight, ctrlSh.height() + 14)
                if col == 3:
                    actionColWidth = max(actionColWidth, ctrlSh.width() + 24)
            sh = cell.sizeHint()
            rowHeight = max(rowHeight, sh.height() + 6)
        self.tableWidget.setRowHeight(row, rowHeight)
        if actionColWidth != self.tableWidget.columnWidth(3):
            self.tableWidget.setColumnWidth(3, actionColWidth)

    def _SyncAllRowsGeometry(self):
        for row in range(self.tableWidget.rowCount()):
            self._SyncRowGeometry(row)

    def showEvent(self, event):
        BaseMaskDialog.showEvent(self, event)
        self._SyncAllRowsGeometry()

    def _FindRowByControl(self, control, col: int) -> int:
        for row in range(self.tableWidget.rowCount()):
            if self._GetCellControl(row, col) is control:
                return row
        return -1

    def _OnTypeChanged(self, typeBox: WheelComboBox, _index: int):
        row = self._FindRowByControl(typeBox, 0)
        if row < 0:
            return
        srcBox = self._GetCellControl(row, 1)
        dstBox = self._GetCellControl(row, 2)
        if not isinstance(srcBox, WheelComboBox) or not isinstance(dstBox, WheelComboBox):
            return

        isAni = typeBox.currentData() == QtOwner.FMT_TYPE_ANIMATION
        srcFormats = self.ANI_SRC_FORMATS if isAni else self.STATIC_SRC_FORMATS
        dstFormats = self.ANI_DST_FORMATS if isAni else self.STATIC_DST_FORMATS

        curSrc = srcBox.currentData() or ""
        curDst = dstBox.currentData() or ""

        nextSrc = curSrc if curSrc in srcFormats else ("gif" if isAni else "*")
        if curDst in dstFormats and curDst != nextSrc:
            nextDst = curDst
        else:
            nextDst = next((f for f in dstFormats if f != nextSrc), dstFormats[0])

        self._PopulateFormatCombo(srcBox, srcFormats, nextSrc)
        self._PopulateFormatCombo(dstBox, dstFormats, nextDst)
        self._UpdateSummary()

    def _UpdateSummary(self):
        total = self.tableWidget.rowCount()
        staticCount = 0
        aniCount = 0
        for row in range(total):
            typeBox = self._GetCellControl(row, 0)
            if isinstance(typeBox, WheelComboBox):
                if typeBox.currentData() == QtOwner.FMT_TYPE_ANIMATION:
                    aniCount += 1
                else:
                    staticCount += 1
        if total == 0:
            self.label_4.setText("当前无转换规则，所有图片将保持原格式")
        else:
            self.label_4.setText(
                "共 {} 条规则（静图 {}，动图 {}）· 具体格式优先于 *，专属分类优先于全部".format(
                    total, staticCount, aniCount
                )
            )

    def ResetToDefault(self):
        self._Load(Setting.DownloadConvertFmt.defaultV)

    def DeleteByButton(self, button):
        row = self._FindRowByControl(button, 3)
        if row >= 0:
            self.tableWidget.removeRow(row)
            self._UpdateSummary()

    def DeleteByIndex(self, row):
        if row >= 0:
            self.tableWidget.removeRow(row)
            self._UpdateSummary()

    def Delete(self):
        selected = self.tableWidget.selectedIndexes()
        selectRows = set()
        for index in selected:
            selectRows.add(index.row())
        if not selectRows:
            return
        for row in sorted(selectRows, reverse=True):
            if row >= 0:
                self.tableWidget.removeRow(row)
        self._UpdateSummary()
        return

    def Save(self):
        settingList = []
        seenKeys = set()
        aniAllowed = set(ToolUtil.GetConvertAnimaFormats())
        row_count = self.tableWidget.rowCount()
        for i in range(row_count):
            typeBox = self._GetCellControl(i, 0)
            formatBox = self._GetCellControl(i, 1)
            toFormatBox = self._GetCellControl(i, 2)
            assert isinstance(typeBox, WheelComboBox)
            assert isinstance(formatBox, WheelComboBox)
            assert isinstance(toFormatBox, WheelComboBox)

            typeId = int(typeBox.currentData())
            srcFmt = str(formatBox.currentData() or "").strip().lower()
            dstFmt = str(toFormatBox.currentData() or "").strip().lower()

            if srcFmt != "*" and srcFmt == dstFmt:
                self.tableWidget.selectRow(i)
                QtOwner().ShowMsg("第 {} 行源格式与目标格式相同，无需转换".format(i + 1))
                return

            if typeId == QtOwner.FMT_TYPE_ANIMATION and dstFmt not in aniAllowed:
                self.tableWidget.selectRow(i)
                QtOwner().ShowMsg("第 {} 行目标格式不支持动图输出".format(i + 1))
                return

            ruleKey = (typeId, srcFmt)
            if ruleKey in seenKeys:
                self.tableWidget.selectRow(i)
                QtOwner().ShowMsg(Str.GetStr(Str.RepeatRule))
                return
            seenKeys.add(ruleKey)

            settingList.append(",".join([str(typeId), srcFmt, dstFmt]))

        Setting.DownloadConvertFmt.SetValue(":".join(settingList))
        QtOwner().UpdateAllFmtRules()

        QtOwner().ShowMsg(Str.GetStr(Str.SaveSuc))
        self.close()
        return

    def eventFilter(self, obj, event):
        if event.type() == QEvent.ContextMenu:
            return False
        return BaseMaskDialog.eventFilter(self, obj, event)
