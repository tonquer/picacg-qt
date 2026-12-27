from PySide6.QtCore import QRect, QUrl, Signal, Qt
from PySide6.QtGui import QColor, QDesktopServices, QFontMetrics
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHeaderView,
    QPushButton,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTableWidgetItem,
)

from component.dialog.base_mask_dialog import BaseMaskDialog
from component.scroll.touch_scroll import InstallSmoothScroll
from config import config
from interface.ui_sr_select_widget import Ui_SrSelect
from qt_owner import QtOwner
from tools.sr_models import SCENE_FILTERS, SERIES_GROUPS, SrModelManager
from tools.str import Str


class _SortableItem(QTableWidgetItem):
    """支持按自定义排序键排序的表格项（用于倍率、降噪、速度评级列）。"""

    def __init__(self, text, sort_key):
        super().__init__(text)
        self._sort_key = sort_key

    def __lt__(self, other):
        if isinstance(other, _SortableItem):
            return self._sort_key < other._sort_key
        return super().__lt__(other)


class _SrDescDelegate(QStyledItemDelegate):
    """适用说明列委托：未选中行单行省略，选中行自动换行完整展示，字体与样式完全沿用表格 QSS。"""

    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        is_selected = bool(option.state & QStyle.StateFlag.State_Selected)
        if is_selected:
            option.features |= QStyleOptionViewItem.ViewItemFeature.WrapText
            option.textElideMode = Qt.TextElideMode.ElideNone
        else:
            option.features &= ~QStyleOptionViewItem.ViewItemFeature.WrapText
            option.textElideMode = Qt.TextElideMode.ElideRight


class SettingSrSelectView(BaseMaskDialog, Ui_SrSelect):
    Close = Signal(str)
    CloseMulti = Signal(list)

    ROLE_ENUM_NAME = Qt.UserRole
    ROLE_SERIES_GROUP = Qt.UserRole + 1
    ROLE_SCENES = Qt.UserRole + 2
    ROLE_SCALE = Qt.UserRole + 3
    ROLE_AVAILABLE = Qt.UserRole + 4
    ROLE_SEARCH_TEXT = Qt.UserRole + 5

    COL_NAME = 0
    COL_TAG = 1
    COL_SERIES = 2
    COL_SCALE = 3
    COL_DENOISE = 4
    COL_SPEED = 5
    COL_STATUS = 6
    COL_DESC = 7

    DEFAULT_ROW_HEIGHT = 34

    def __init__(self, parent=None, curModelName="", multiSelect=False, selectedModels=None):
        BaseMaskDialog.__init__(self, parent)
        Ui_SrSelect.__init__(self)
        self.setupUi(self.widget)
        InstallSmoothScroll(self.tableWidget, vertical=True, horizontal=True)
        self.multiSelect = bool(multiSelect)
        self.curModelName = curModelName or ""
        if selectedModels:
            self._initSelectedModels = [m for m in selectedModels if m]
        elif self.curModelName:
            self._initSelectedModels = [self.curModelName]
        else:
            self._initSelectedModels = []
        self._availableCount = 0
        self._totalCount = 0
        self._buildingTable = False

        if self.multiSelect:
            self.titleLabel.setText("选择超分模型（可多选对比）")
            self.clearCheckButton = QPushButton("清空勾选", self.widget)
            self.clearCheckButton.setProperty("variant", "secondary")
            self.clearCheckButton.clicked.connect(self._ClearCheckedModels)
            self.filterLayout.addWidget(self.clearCheckButton)

        # 根据父窗口尺寸合理放大弹窗，避免在小屏溢出、大屏过小
        target_w, target_h = 1080, 660
        if parent is not None:
            pw, ph = parent.width(), parent.height()
            if pw > 0:
                target_w = max(720, min(target_w, pw - 48))
            if ph > 0:
                target_h = max(480, min(target_h, ph - 48))
        self.widget.setMinimumSize(target_w, target_h)
        self.widget.resize(target_w, target_h)

        self.saveButton.clicked.connect(self._ClickButton)
        self.closeButton.clicked.connect(self.close)
        self.downloadModelButton.clicked.connect(self._OpenModelDownloadUrl)
        self.downloadModelButton.setToolTip(config.SrModelDownloadUrl)
        self.ConfigureFooterButtons(
            self.horizontalLayout_3,
            confirmButton=self.saveButton,
            cancelButton=self.closeButton,
            leadingWidgets=[self.tipLabel],
            minButtonWidth=92,
            buttonHeight=34,
        )
        self.tableWidget.cellDoubleClicked.connect(self._OnDoubleClick)
        self.tableWidget.itemSelectionChanged.connect(self._UpdateSelectedRowHeight)
        if self.multiSelect:
            self.tableWidget.itemChanged.connect(self._OnItemChanged)
        self.searchEdit.textChanged.connect(self._FilterRows)
        self.algoFilter.currentIndexChanged.connect(self._FilterRows)
        self.sceneFilter.currentIndexChanged.connect(self._FilterRows)
        self.scaleFilter.currentIndexChanged.connect(self._FilterRows)
        self.onlyAvailableCheck.toggled.connect(self._FilterRows)

        self.tableWidget.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tableWidget.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tableWidget.setAlternatingRowColors(True)
        self.tableWidget.setShowGrid(False)
        self.tableWidget.setWordWrap(False)
        self.tableWidget.verticalHeader().setVisible(False)
        self.tableWidget.verticalHeader().setDefaultSectionSize(self.DEFAULT_ROW_HEIGHT)

        self._descDelegate = _SrDescDelegate(self.tableWidget)
        self.tableWidget.setItemDelegateForColumn(self.COL_DESC, self._descDelegate)

        header = self.tableWidget.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.Interactive)
        header.setStretchLastSection(True)
        header.setMinimumSectionSize(74)
        header.sectionResized.connect(self._OnSectionResized)
        header.sortIndicatorChanged.connect(self._OnSortChanged)
        self.tableWidget.setColumnWidth(self.COL_NAME, 206 if self.multiSelect else 180)
        self.tableWidget.setColumnWidth(self.COL_TAG, 78)
        self.tableWidget.setColumnWidth(self.COL_SERIES, 118)
        self.tableWidget.setColumnWidth(self.COL_SCALE, 78)
        self.tableWidget.setColumnWidth(self.COL_DENOISE, 86)
        self.tableWidget.setColumnWidth(self.COL_SPEED, 88)
        self.tableWidget.setColumnWidth(self.COL_STATUS, 96)
        self.Init()

    def _OpenModelDownloadUrl(self):
        QDesktopServices.openUrl(QUrl(config.SrModelDownloadUrl))

    def _OnDoubleClick(self, row, col):
        if self.multiSelect:
            name_item = self.tableWidget.item(row, self.COL_NAME)
            if name_item is not None:
                new_state = (
                    Qt.CheckState.Unchecked
                    if name_item.checkState() == Qt.CheckState.Checked
                    else Qt.CheckState.Checked
                )
                name_item.setCheckState(new_state)
            return
        self._ClickButton()

    def _OnItemChanged(self, item):
        if self._buildingTable or not self.multiSelect:
            return
        if item.column() == self.COL_NAME:
            self._UpdateTipLabel()

    def _ClearCheckedModels(self):
        if not self.multiSelect:
            return
        self._buildingTable = True
        try:
            for row in range(self.tableWidget.rowCount()):
                item = self.tableWidget.item(row, self.COL_NAME)
                if item is not None and item.checkState() != Qt.CheckState.Unchecked:
                    item.setCheckState(Qt.CheckState.Unchecked)
        finally:
            self._buildingTable = False
        self._UpdateTipLabel()

    def GetCheckedModels(self):
        checked = []
        for row in range(self.tableWidget.rowCount()):
            item = self.tableWidget.item(row, self.COL_NAME)
            if item is not None and item.checkState() == Qt.CheckState.Checked:
                enum_name = item.data(self.ROLE_ENUM_NAME) or item.text()
                if enum_name:
                    checked.append(enum_name)
        return checked

    def _OnSectionResized(self, logicalIndex, oldSize, newSize):
        self._UpdateSelectedRowHeight()

    def _OnSortChanged(self, logicalIndex, order):
        self._UpdateSelectedRowHeight()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._UpdateSelectedRowHeight()

    def showEvent(self, event):
        super().showEvent(event)
        self._UpdateSelectedRowHeight()

    def _UpdateSelectedRowHeight(self):
        selected = self.tableWidget.selectedIndexes()
        selected_row = selected[0].row() if selected else -1
        for row in range(self.tableWidget.rowCount()):
            if row == selected_row:
                continue
            if self.tableWidget.rowHeight(row) != self.DEFAULT_ROW_HEIGHT:
                self.tableWidget.setRowHeight(row, self.DEFAULT_ROW_HEIGHT)

        if selected_row < 0 or self.tableWidget.isRowHidden(selected_row):
            return
        desc_item = self.tableWidget.item(selected_row, self.COL_DESC)
        if desc_item is None:
            return
        text = desc_item.text() or ""
        col_w = self.tableWidget.columnWidth(self.COL_DESC)
        opt = QStyleOptionViewItem()
        self.tableWidget.initViewItemOption(opt)
        opt.state |= QStyle.StateFlag.State_Selected
        index = self.tableWidget.model().index(selected_row, self.COL_DESC)
        self._descDelegate.initStyleOption(opt, index)
        # 扣除 QTableView::item 左右内边距(8px*2)及额外余量，确保换行高度完整显示
        text_w = max(80, col_w - 22)
        fm = QFontMetrics(opt.font)
        rect = fm.boundingRect(QRect(0, 0, text_w, 10000), int(Qt.TextFlag.TextWordWrap), text)
        target_h = max(self.DEFAULT_ROW_HEIGHT, rect.height() + 20)
        if self.tableWidget.rowHeight(selected_row) != target_h:
            self.tableWidget.setRowHeight(selected_row, target_h)
        self.tableWidget.viewport().update()

    def _PopulateFilters(self):
        self.algoFilter.blockSignals(True)
        self.algoFilter.clear()
        self.algoFilter.addItem("全部系列", "")
        for group in SERIES_GROUPS:
            self.algoFilter.addItem(group, group)
        self.algoFilter.blockSignals(False)

        self.sceneFilter.blockSignals(True)
        self.sceneFilter.clear()
        self.sceneFilter.addItem("全部场景", "")
        for key, label in SCENE_FILTERS:
            self.sceneFilter.addItem(label, key)
        self.sceneFilter.blockSignals(False)

    def _UpdateTipLabel(self, visible_count=None):
        if visible_count is None:
            visible_count = sum(
                1 for row in range(self.tableWidget.rowCount())
                if not self.tableWidget.isRowHidden(row)
            )
        if self.multiSelect:
            checked_cnt = len(self.GetCheckedModels())
            if self._availableCount == 0 and self._totalCount > 0:
                self.tipLabel.setText(
                    "已勾选 {} 个 · 未检测到本地模型文件（请在「设置 -> 超分设置」配置 models 目录）".format(
                        checked_cnt
                    )
                )
            else:
                self.tipLabel.setText(
                    "已勾选 {} 个模型 · 本地就绪 {}/{} · 显示 {} 项 · 勾选或双击行可多选".format(
                        checked_cnt, self._availableCount, self._totalCount, visible_count
                    )
                )
            return
        if self._availableCount == 0 and self._totalCount > 0:
            self.tipLabel.setText(
                "未检测到本地模型文件（请在「设置 -> 超分设置」配置 models 目录）· 显示 {}/{}".format(
                    visible_count, self._totalCount
                )
            )
        else:
            self.tipLabel.setText(
                "本地就绪 {}/{} · 显示 {} 项 · 双击行可直接确认".format(
                    self._availableCount, self._totalCount, visible_count
                )
            )

    def _FilterRows(self):
        keyword = self.searchEdit.text().strip().lower()
        series_group = self.algoFilter.currentData() or ""
        scene_key = self.sceneFilter.currentData() or ""
        scale_text = self.scaleFilter.currentText() if self.scaleFilter.currentIndex() > 0 else ""
        only_available = self.onlyAvailableCheck.isChecked()

        visible_count = 0
        for row in range(self.tableWidget.rowCount()):
            name_item = self.tableWidget.item(row, 0)
            if name_item is None:
                continue
            row_group = name_item.data(self.ROLE_SERIES_GROUP) or ""
            row_scenes = name_item.data(self.ROLE_SCENES) or ()
            row_scale = name_item.data(self.ROLE_SCALE) or ""
            row_avail = bool(name_item.data(self.ROLE_AVAILABLE))
            row_search = name_item.data(self.ROLE_SEARCH_TEXT) or ""

            hidden = False
            if series_group and row_group != series_group:
                hidden = True
            elif scene_key and scene_key not in row_scenes:
                hidden = True
            elif scale_text and row_scale != scale_text:
                hidden = True
            elif only_available and not row_avail:
                hidden = True
            elif keyword and keyword not in row_search:
                hidden = True

            self.tableWidget.setRowHidden(row, hidden)
            if not hidden:
                visible_count += 1
        self._UpdateTipLabel(visible_count)

    def _ClickButton(self):
        if self.multiSelect:
            models = self.GetCheckedModels()
            if not models:
                selected = self.tableWidget.selectedIndexes()
                if not selected:
                    return
                name_item = self.tableWidget.item(selected[0].row(), self.COL_NAME)
                if name_item is None:
                    return
                models = [name_item.data(self.ROLE_ENUM_NAME) or name_item.text()]
            self.CloseMulti.emit(models)
            self.Close.emit(models[0])
            self.close()
            return
        selected = self.tableWidget.selectedIndexes()
        if not selected:
            return
        row = selected[0].row()
        name_item = self.tableWidget.item(row, 0)
        if name_item is None:
            return
        modelName = name_item.data(self.ROLE_ENUM_NAME) or name_item.text()
        self.Close.emit(modelName)
        self.close()

    def Init(self):
        self._PopulateFilters()
        models = SrModelManager.GetAllModels()
        effective_dir = SrModelManager.GetEffectiveModelPath()
        is_cpu_mode = (config.Encode == -1)

        recommended_text = Str.GetStr(Str.Recommended)
        color_primary = QColor(QtOwner().GetSemanticColor("primary"))
        color_success = QColor(QtOwner().GetSemanticColor("success"))
        color_warning = QColor(QtOwner().GetSemanticColor("warning"))
        color_danger = QColor(QtOwner().GetSemanticColor("danger"))
        color_muted = QColor(QtOwner().GetSemanticColor("muted"))

        was_sorting = self.tableWidget.isSortingEnabled()
        self._buildingTable = True
        self.tableWidget.setSortingEnabled(False)
        self.tableWidget.setRowCount(0)

        cur_base, _ = SrModelManager.NormalizeModelName(self.curModelName)
        cur_upper = cur_base.upper()
        init_checked_set = set()
        for m in self._initSelectedModels:
            base_m, _ = SrModelManager.NormalizeModelName(m)
            if base_m:
                init_checked_set.add(base_m.upper())
        available_count = 0

        for idx, meta in enumerate(models):
            rowCont = self.tableWidget.rowCount()
            self.tableWidget.insertRow(rowCont)

            is_avail = SrModelManager.IsModelFilesAvailable(meta, base_dir=effective_dir)
            if is_avail:
                available_count += 1
            cpu_incompatible = is_cpu_mode and not meta.supports_cpu

            name_tooltip = "{}\n系列：{}\n引擎：{}（{}）\n发布：{}\n路径：{}".format(
                meta.enum_name,
                meta.series,
                meta.engine,
                "支持 GPU/CPU" if meta.supports_cpu else "仅 Vulkan GPU",
                meta.release_date,
                "[自动路由]" if meta.is_auto_router else "{}/{}".format(meta.model_dir, meta.file_name),
            )
            nameItem = QTableWidgetItem(meta.display_name)
            if self.multiSelect:
                nameItem.setFlags(nameItem.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                is_checked = meta.enum_name.upper() in init_checked_set
                nameItem.setCheckState(Qt.CheckState.Checked if is_checked else Qt.CheckState.Unchecked)
            nameItem.setToolTip(name_tooltip)
            nameItem.setData(self.ROLE_ENUM_NAME, meta.enum_name)
            nameItem.setData(self.ROLE_SERIES_GROUP, meta.series_group)
            nameItem.setData(self.ROLE_SCENES, meta.scenes)
            nameItem.setData(self.ROLE_SCALE, "{}x".format(meta.scale))
            nameItem.setData(self.ROLE_AVAILABLE, is_avail)
            search_haystack = " ".join([
                meta.display_name,
                meta.short_tag,
                meta.enum_name,
                meta.short_name,
                meta.series,
                meta.series_group,
                meta.engine,
                "{}x".format(meta.scale),
                meta.denoise,
                meta.speed,
                " ".join(meta.tags),
                meta.description,
            ]).lower()
            nameItem.setData(self.ROLE_SEARCH_TEXT, search_haystack)

            tagItem = QTableWidgetItem(meta.short_tag)
            tagItem.setTextAlignment(Qt.AlignCenter)
            if meta.short_tag in ("自动", "插画", "漫画"):
                tagItem.setForeground(color_primary)
            elif meta.short_tag in ("老番", "降噪"):
                tagItem.setForeground(color_warning)
            elif meta.short_tag == "照片":
                tagItem.setForeground(color_success)
            if meta.tags:
                tagItem.setToolTip("、".join(meta.tags))

            seriesItem = QTableWidgetItem(meta.series)
            seriesItem.setTextAlignment(Qt.AlignCenter)

            scaleItem = _SortableItem("{}x".format(meta.scale), meta.scale)
            scaleItem.setTextAlignment(Qt.AlignCenter)

            denoiseItem = _SortableItem(meta.denoise, meta.denoise_rank)
            denoiseItem.setTextAlignment(Qt.AlignCenter)

            speedItem = _SortableItem(meta.speed, meta.speed_rank)
            speedItem.setTextAlignment(Qt.AlignCenter)

            status_parts = []
            status_color = color_muted
            if meta.recommended:
                status_parts.append(recommended_text)
                status_color = color_primary
            if cpu_incompatible:
                status_parts.append("仅GPU")
                status_color = color_danger
            elif not is_avail:
                status_parts.append("缺文件")
                if not meta.recommended:
                    status_color = color_warning
            elif not status_parts:
                status_parts.append("就绪")
                status_color = color_success

            if meta.recommended:
                if not cpu_incompatible and is_avail:
                    status_group = 0
                elif not cpu_incompatible:
                    status_group = 1
                else:
                    status_group = 2
            else:
                if not cpu_incompatible and is_avail:
                    status_group = 3
                elif not cpu_incompatible:
                    status_group = 4
                else:
                    status_group = 5

            statusItem = _SortableItem(" · ".join(status_parts), (status_group, idx))
            statusItem.setTextAlignment(Qt.AlignCenter)
            statusItem.setForeground(status_color)
            if cpu_incompatible:
                statusItem.setToolTip("当前处于 CPU 模式，该模型依赖 Real-ESRGAN 引擎，仅支持 Vulkan GPU 推理")
            elif not is_avail:
                statusItem.setToolTip("未在当前模型目录中找到所需 .param / .bin 文件")
            else:
                statusItem.setToolTip("本地权重已就绪")

            desc_preview = meta.description
            descItem = QTableWidgetItem(desc_preview)
            descItem.setToolTip(
                "{}\n标签：{}".format(meta.description, "、".join(meta.tags)) if meta.tags else meta.description
            )

            if not is_avail or cpu_incompatible:
                nameItem.setForeground(color_muted)

            self.tableWidget.setItem(rowCont, self.COL_NAME, nameItem)
            self.tableWidget.setItem(rowCont, self.COL_TAG, tagItem)
            self.tableWidget.setItem(rowCont, self.COL_SERIES, seriesItem)
            self.tableWidget.setItem(rowCont, self.COL_SCALE, scaleItem)
            self.tableWidget.setItem(rowCont, self.COL_DENOISE, denoiseItem)
            self.tableWidget.setItem(rowCont, self.COL_SPEED, speedItem)
            self.tableWidget.setItem(rowCont, self.COL_STATUS, statusItem)
            self.tableWidget.setItem(rowCont, self.COL_DESC, descItem)

        self._availableCount = available_count
        self._totalCount = len(models)
        self._buildingTable = False
        self.tableWidget.setSortingEnabled(was_sorting)
        self.tableWidget.sortItems(self.COL_STATUS, Qt.AscendingOrder)
        self._UpdateTipLabel(len(models))

        matched_row = -1
        if cur_upper:
            for row in range(self.tableWidget.rowCount()):
                item = self.tableWidget.item(row, self.COL_NAME)
                if item is not None and (item.data(self.ROLE_ENUM_NAME) or "").upper() == cur_upper:
                    matched_row = row
                    break
        if matched_row >= 0:
            self.tableWidget.selectRow(matched_row)
            self._UpdateSelectedRowHeight()
            self.tableWidget.scrollToItem(
                self.tableWidget.item(matched_row, self.COL_NAME),
                QAbstractItemView.PositionAtCenter,
            )
