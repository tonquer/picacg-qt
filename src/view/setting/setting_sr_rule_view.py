# -*- coding: utf-8 -*-
"""智能超分规则配置弹窗（方案 A：分辨率倍率阶梯 + 标签模型优先级表）。"""

from functools import partial
from typing import List

from PySide6 import QtWidgets
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from component.box.wheel_combo_box import WheelComboBox
from component.box.wheel_double_spin_box import WheelDoubleSpinBox
from component.box.wheel_spin_box import WheelSpinBox
from component.dialog.base_mask_dialog import BaseMaskDialog
from tools.sr_models import SrModelManager
from tools.sr_rules import (
    DEFAULT_FALLBACK_MODEL,
    SrRuleConfig,
    SrRuleEngine,
    SrScaleTier,
    SrTagRule,
)


def _refresh_widget_style(widget):
    style = widget.style()
    if style is not None:
        style.unpolish(widget)
        style.polish(widget)


class SettingSrRuleView(BaseMaskDialog):
    RulesSaved = Signal(str)  # scene: "look" | "download"

    TIER_COL_DIM = 0
    TIER_COL_SCALE = 1
    TIER_COL_DESC = 2

    RULE_COL_ENABLED = 0
    RULE_COL_NAME = 1
    RULE_COL_TAGS = 2
    RULE_COL_ACTION = 3
    RULE_COL_MODEL2X = 4
    RULE_COL_MODEL4X = 5

    def __init__(self, parent=None, scene: str = "look"):
        super().__init__(parent)
        self.scene = "download" if scene == "download" else "look"
        self._loading = False
        self._rule_models: List[dict] = []  # parallel list: [{"m2": str, "m4": str, "is_default": bool}, ...]

        self._BuildUi()
        cfg = SrRuleEngine.LoadConfig(self.scene)
        self._LoadConfigToUi(cfg)

    def _BuildUi(self):
        self.widget.setMinimumSize(1080, 680)
        self.widget.resize(1140, 740)

        # 仅调整表格内嵌控件的内边距与高度，且严格按选择器限定范围，避免向 QToolTip 或下拉弹窗级联
        compact_qss = (
            "QWidget#srCellWrap { background: transparent; }"
            "QTableWidget QLineEdit { padding: 2px 8px; min-height: 0px; }"
            "QTableWidget QComboBox { padding: 2px 22px 2px 8px; min-height: 0px; }"
            "QTableWidget QSpinBox, QTableWidget QDoubleSpinBox { padding: 2px 22px 2px 8px; min-height: 0px; }"
            "QTableWidget QPushButton { padding: 0px 10px; height: 28px; min-height: 28px; max-height: 28px; }"
            "QTableWidget QToolButton { padding: 0px; height: 28px; min-height: 28px; max-height: 28px; }"
        )

        root = QVBoxLayout(self.widget)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        scene_name = "下载超分" if self.scene == "download" else "看图超分"
        title, subtitle, divider = self.BuildDialogHeader(
            "智能超分规则配置（{}）".format(scene_name),
            "先按标签优先级匹配模型（自动合并分类与 TAG，忽略大小写与简繁），再按分辨率阶梯与安全上限决定放大倍率或跳过。",
        )
        root.addWidget(title)
        root.addWidget(subtitle)
        root.addWidget(divider)

        # ---- Card 1: 分辨率倍率阶梯与安全保护 ----
        tier_card = QFrame(self.widget)
        tier_card.setProperty("role", "card")
        tier_layout = QVBoxLayout(tier_card)
        tier_layout.setContentsMargins(14, 12, 14, 12)
        tier_layout.setSpacing(8)

        tier_top = QHBoxLayout()
        tier_top.setSpacing(8)
        tier_title = QLabel("1. 分辨率倍率阶梯与安全保护", tier_card)
        tier_title.setProperty("role", "sectionTitle")
        tier_top.addWidget(tier_title)
        tier_top.addStretch(1)

        tier_top.addWidget(QLabel("判定口径:", tier_card))
        self.dimModeBox = WheelComboBox(tier_card)
        self.dimModeBox.addItem("短边 (min)", "min")
        self.dimModeBox.addItem("长边 (max)", "max")
        self.dimModeBox.setMinimumWidth(104)
        self.dimModeBox.currentIndexChanged.connect(self._OnAnyConfigChanged)
        tier_top.addWidget(self.dimModeBox)

        self.outputFormatLabel = QLabel("输出格式:", tier_card)
        self.outputFormatBox = WheelComboBox(tier_card)
        self.outputFormatBox.addItem("JPG（快速，推荐）", "jpg")
        self.outputFormatBox.addItem("PNG（无损）", "png")
        self.outputFormatBox.addItem("WebP（体积小）", "webp")
        self.outputFormatBox.addItem("跟随原图", "")
        self.outputFormatBox.setMinimumWidth(148)
        self.outputFormatBox.setToolTip(
            "看图超分后的临时编码格式：JPG 编解码最快且省内存（推荐）；"
            "PNG 无损但体积较大；WebP 体积小但编码较慢；跟随原图则保持输入格式。"
        )
        self.outputFormatBox.currentIndexChanged.connect(self._OnAnyConfigChanged)
        if self.scene == "look":
            tier_top.addWidget(self.outputFormatLabel)
            tier_top.addWidget(self.outputFormatBox)
        else:
            self.outputFormatLabel.hide()
            self.outputFormatBox.hide()

        self.addTierBtn = QPushButton("添加档位", tier_card)
        self.addTierBtn.setProperty("variant", "secondary")
        self.addTierBtn.clicked.connect(self._AddTierRow)
        tier_top.addWidget(self.addTierBtn)

        self.delTierBtn = QPushButton("删除档位", tier_card)
        self.delTierBtn.setProperty("variant", "secondary")
        self.delTierBtn.clicked.connect(self._DeleteSelectedTierRow)
        tier_top.addWidget(self.delTierBtn)
        tier_layout.addLayout(tier_top)

        self.tierTable = QTableWidget(0, 3, tier_card)
        self.tierTable.setStyleSheet(compact_qss)
        self.tierTable.setHorizontalHeaderLabels(["分辨率上限 (< px)", "目标倍率 (0=跳过)", "档位效果说明"])
        self.tierTable.verticalHeader().setVisible(False)
        self.tierTable.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tierTable.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tierTable.setAlternatingRowColors(True)
        self.tierTable.setFixedHeight(148)
        t_hdr = self.tierTable.horizontalHeader()
        t_hdr.setSectionResizeMode(self.TIER_COL_DIM, QHeaderView.ResizeMode.Fixed)
        t_hdr.setSectionResizeMode(self.TIER_COL_SCALE, QHeaderView.ResizeMode.Fixed)
        t_hdr.setSectionResizeMode(self.TIER_COL_DESC, QHeaderView.ResizeMode.Stretch)
        self.tierTable.setColumnWidth(self.TIER_COL_DIM, 180)
        self.tierTable.setColumnWidth(self.TIER_COL_SCALE, 180)
        tier_layout.addWidget(self.tierTable)

        guard_row = QHBoxLayout()
        guard_row.setSpacing(10)

        guard_row.addWidget(QLabel("原图最大边 ≤", tier_card))
        self.maxInputDimSpin = WheelSpinBox(tier_card)
        self.maxInputDimSpin.setRange(0, 32768)
        self.maxInputDimSpin.setSingleStep(100)
        self.maxInputDimSpin.setSuffix(" p")
        self.maxInputDimSpin.setSpecialValueText("不限制")
        self.maxInputDimSpin.setToolTip("为了保证速度，图片分辨率（宽/高较大值）小于等于该值时才进行转换，超过则跳过超分；设为 0 不限制")
        self.maxInputDimSpin.setFixedWidth(124)
        self.maxInputDimSpin.valueChanged.connect(self._OnAnyConfigChanged)
        guard_row.addWidget(self.maxInputDimSpin)

        guard_row.addWidget(QLabel("条漫长宽比 ≥", tier_card))
        self.stripRatioSpin = WheelDoubleSpinBox(tier_card)
        self.stripRatioSpin.setRange(0.0, 20.0)
        self.stripRatioSpin.setSingleStep(0.5)
        self.stripRatioSpin.setDecimals(1)
        self.stripRatioSpin.setSpecialValueText("关闭")
        self.stripRatioSpin.setToolTip("长边 / 短边达到该比例时视为条漫；设为 0 关闭条漫保护")
        self.stripRatioSpin.setFixedWidth(96)
        self.stripRatioSpin.valueChanged.connect(self._OnAnyConfigChanged)
        guard_row.addWidget(self.stripRatioSpin)

        guard_row.addWidget(QLabel("条漫最高倍率:", tier_card))
        self.stripMaxScaleSpin = WheelDoubleSpinBox(tier_card)
        self.stripMaxScaleSpin.setRange(0.0, 8.0)
        self.stripMaxScaleSpin.setSingleStep(0.5)
        self.stripMaxScaleSpin.setDecimals(1)
        self.stripMaxScaleSpin.setSuffix("x")
        self.stripMaxScaleSpin.setSpecialValueText("跳过超分")
        self.stripMaxScaleSpin.setToolTip("命中条漫时的最高允许倍率；0 表示条漫直接跳过超分")
        self.stripMaxScaleSpin.setFixedWidth(114)
        self.stripMaxScaleSpin.valueChanged.connect(self._OnAnyConfigChanged)
        guard_row.addWidget(self.stripMaxScaleSpin)

        guard_row.addWidget(QLabel("输出最大边长:", tier_card))
        self.maxOutputDimSpin = WheelSpinBox(tier_card)
        self.maxOutputDimSpin.setRange(0, 32768)
        self.maxOutputDimSpin.setSingleStep(512)
        self.maxOutputDimSpin.setSuffix(" px")
        self.maxOutputDimSpin.setSpecialValueText("不限制")
        self.maxOutputDimSpin.setToolTip("超分后长边超过该值时自动降档或跳过，防止爆显存与 QImage 显示失败")
        self.maxOutputDimSpin.setFixedWidth(138)
        self.maxOutputDimSpin.valueChanged.connect(self._OnAnyConfigChanged)
        guard_row.addWidget(self.maxOutputDimSpin)

        guard_row.addStretch(1)
        tier_layout.addLayout(guard_row)

        self.tierHintLabel = QLabel("", tier_card)
        self.tierHintLabel.setProperty("role", "muted")
        tier_layout.addWidget(self.tierHintLabel)

        root.addWidget(tier_card)

        # ---- Card 2: 标签 -> 模型优先级表 ----
        rule_card = QFrame(self.widget)
        rule_card.setProperty("role", "card")
        rule_layout = QVBoxLayout(rule_card)
        rule_layout.setContentsMargins(14, 12, 14, 12)
        rule_layout.setSpacing(8)

        rule_top = QHBoxLayout()
        rule_top.setSpacing(8)
        rule_title = QLabel("2. 漫画标签 → 模型优先级（自上而下首条命中）", rule_card)
        rule_title.setProperty("role", "sectionTitle")
        rule_top.addWidget(rule_title)
        rule_top.addStretch(1)

        self.addRuleBtn = QPushButton("新增规则", rule_card)
        self.addRuleBtn.setProperty("variant", "secondary")
        self.addRuleBtn.clicked.connect(self._AddTagRuleRow)
        rule_top.addWidget(self.addRuleBtn)

        self.moveUpBtn = QPushButton("上移", rule_card)
        self.moveUpBtn.setProperty("variant", "secondary")
        self.moveUpBtn.clicked.connect(partial(self._MoveSelectedRule, -1))
        rule_top.addWidget(self.moveUpBtn)

        self.moveDownBtn = QPushButton("下移", rule_card)
        self.moveDownBtn.setProperty("variant", "secondary")
        self.moveDownBtn.clicked.connect(partial(self._MoveSelectedRule, 1))
        rule_top.addWidget(self.moveDownBtn)

        self.delRuleBtn = QPushButton("删除规则", rule_card)
        self.delRuleBtn.setProperty("variant", "secondary")
        self.delRuleBtn.clicked.connect(self._DeleteSelectedRuleRow)
        rule_top.addWidget(self.delRuleBtn)
        rule_layout.addLayout(rule_top)

        self.ruleTable = QTableWidget(0, 6, rule_card)
        self.ruleTable.setStyleSheet(compact_qss)
        self.ruleTable.setHorizontalHeaderLabels([
            "启用",
            "规则名",
            "匹配标签（逗号分隔）",
            "动作",
            "主模型 (2x/通用)",
            "4x 模型 (留空同主模型)",
        ])
        self.ruleTable.verticalHeader().setVisible(False)
        self.ruleTable.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.ruleTable.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.ruleTable.setAlternatingRowColors(True)
        self.ruleTable.setMinimumHeight(210)
        r_hdr = self.ruleTable.horizontalHeader()
        r_hdr.setSectionResizeMode(self.RULE_COL_ENABLED, QHeaderView.ResizeMode.Fixed)
        r_hdr.setSectionResizeMode(self.RULE_COL_NAME, QHeaderView.ResizeMode.Fixed)
        r_hdr.setSectionResizeMode(self.RULE_COL_TAGS, QHeaderView.ResizeMode.Stretch)
        r_hdr.setSectionResizeMode(self.RULE_COL_ACTION, QHeaderView.ResizeMode.Fixed)
        r_hdr.setSectionResizeMode(self.RULE_COL_MODEL2X, QHeaderView.ResizeMode.Fixed)
        r_hdr.setSectionResizeMode(self.RULE_COL_MODEL4X, QHeaderView.ResizeMode.Fixed)
        self.ruleTable.setColumnWidth(self.RULE_COL_ENABLED, 54)
        self.ruleTable.setColumnWidth(self.RULE_COL_NAME, 144)
        self.ruleTable.setColumnWidth(self.RULE_COL_ACTION, 116)
        self.ruleTable.setColumnWidth(self.RULE_COL_MODEL2X, 206)
        self.ruleTable.setColumnWidth(self.RULE_COL_MODEL4X, 214)
        rule_layout.addWidget(self.ruleTable, 1)

        root.addWidget(rule_card, 1)

        # ---- Card 3: 规则实时试算 ----
        test_card = QFrame(self.widget)
        test_card.setProperty("role", "card")
        test_layout = QVBoxLayout(test_card)
        test_layout.setContentsMargins(14, 10, 14, 10)
        test_layout.setSpacing(6)

        test_row = QHBoxLayout()
        test_row.setSpacing(8)
        test_title = QLabel("规则试算:", test_card)
        test_title.setProperty("role", "sectionTitle")
        test_row.addWidget(test_title)

        test_row.addWidget(QLabel("标签:", test_card))
        self.testTagsEdit = QLineEdit(test_card)
        self.testTagsEdit.setPlaceholderText("如：全彩, Cosplay, CG雜圖")
        self.testTagsEdit.setText("全彩")
        self.testTagsEdit.setMaximumWidth(220)
        self.testTagsEdit.textChanged.connect(self._RefreshPreview)
        test_row.addWidget(self.testTagsEdit)

        test_row.addWidget(QLabel("尺寸:", test_card))
        self.testWidthSpin = WheelSpinBox(test_card)
        self.testWidthSpin.setRange(64, 20000)
        self.testWidthSpin.setSingleStep(100)
        self.testWidthSpin.setValue(800)
        self.testWidthSpin.setFixedWidth(114)
        self.testWidthSpin.valueChanged.connect(self._RefreshPreview)
        test_row.addWidget(self.testWidthSpin)

        test_row.addWidget(QLabel("×", test_card))
        self.testHeightSpin = WheelSpinBox(test_card)
        self.testHeightSpin.setRange(64, 40000)
        self.testHeightSpin.setSingleStep(100)
        self.testHeightSpin.setValue(1200)
        self.testHeightSpin.setFixedWidth(114)
        self.testHeightSpin.valueChanged.connect(self._RefreshPreview)
        test_row.addWidget(self.testHeightSpin)

        self.testResultLabel = QLabel("", test_card)
        self.testResultLabel.setWordWrap(True)
        test_row.addWidget(self.testResultLabel, 1)
        test_layout.addLayout(test_row)

        root.addWidget(test_card)

        # ---- Footer ----
        footer = QHBoxLayout()
        self.resetDefaultButton = QPushButton("恢复默认规则", self.widget)
        self.resetDefaultButton.setProperty("variant", "secondary")
        self.resetDefaultButton.clicked.connect(self._ResetToDefault)

        self.saveButton = QPushButton("保存", self.widget)
        self.saveButton.clicked.connect(self._OnSave)

        self.closeButton = QPushButton("取消", self.widget)
        self.closeButton.clicked.connect(self.close)

        self.ConfigureFooterButtons(
            footer,
            confirmButton=self.saveButton,
            cancelButton=self.closeButton,
            leadingWidgets=[self.resetDefaultButton],
            minButtonWidth=92,
            buttonHeight=34,
            confirmVariant="primary",
        )
        root.addLayout(footer)

    # ---- Loading & Collecting Config ----

    def _LoadConfigToUi(self, cfg: SrRuleConfig):
        self._loading = True
        try:
            idx = self.dimModeBox.findData(cfg.dim_mode)
            self.dimModeBox.setCurrentIndex(idx if idx >= 0 else 0)
            fmt_idx = self.outputFormatBox.findData(cfg.output_format)
            self.outputFormatBox.setCurrentIndex(fmt_idx if fmt_idx >= 0 else 0)
            self.maxInputDimSpin.setValue(int(cfg.max_input_dim))
            self.stripRatioSpin.setValue(float(cfg.strip_aspect_ratio))
            self.stripMaxScaleSpin.setValue(float(cfg.strip_max_scale))
            self.maxOutputDimSpin.setValue(int(cfg.max_output_dim))

            self.tierTable.setRowCount(0)
            for tier in cfg.scale_tiers:
                self._InsertTierRow(tier.max_dim, tier.scale)

            self.ruleTable.setRowCount(0)
            self._rule_models.clear()
            for rule in cfg.tag_rules:
                self._InsertRuleRow(rule)
        finally:
            self._loading = False
        self._RefreshTierDescriptions()
        self._RefreshPreview()

    def CollectConfig(self) -> SrRuleConfig:
        dim_mode = self.dimModeBox.currentData() or "min"
        tiers: List[SrScaleTier] = []
        for row in range(self.tierTable.rowCount()):
            d_wrap = self.tierTable.cellWidget(row, self.TIER_COL_DIM)
            s_wrap = self.tierTable.cellWidget(row, self.TIER_COL_SCALE)
            dim_spin = d_wrap.findChild(WheelSpinBox) if d_wrap is not None else None
            scale_spin = s_wrap.findChild(WheelDoubleSpinBox) if s_wrap is not None else None
            if dim_spin is not None and scale_spin is not None:
                tiers.append(SrScaleTier(max_dim=int(dim_spin.value()), scale=round(float(scale_spin.value()), 2)))

        fallback_model = SrRuleEngine.DefaultFallbackModel(self.scene)
        rules: List[SrTagRule] = []
        for row in range(self.ruleTable.rowCount()):
            meta = self._rule_models[row] if row < len(self._rule_models) else {"m2": "", "m4": "", "is_default": False}
            is_default = bool(meta.get("is_default", False))
            en_wrap = self.ruleTable.cellWidget(row, self.RULE_COL_ENABLED)
            en_cb = en_wrap.findChild(QCheckBox) if en_wrap is not None else None
            name_wrap = self.ruleTable.cellWidget(row, self.RULE_COL_NAME)
            name_edit = name_wrap.findChild(QLineEdit) if name_wrap is not None else None
            tags_wrap = self.ruleTable.cellWidget(row, self.RULE_COL_TAGS)
            tags_edit = tags_wrap.findChild(QLineEdit) if tags_wrap is not None else None
            action_wrap = self.ruleTable.cellWidget(row, self.RULE_COL_ACTION)
            action_box = action_wrap.findChild(WheelComboBox) if action_wrap is not None else None

            name = name_edit.text().strip() if name_edit is not None else ""
            raw_tags = tags_edit.text().strip() if (tags_edit is not None and not is_default) else ""
            tags = [t.strip() for t in raw_tags.replace("，", ",").split(",") if t.strip()] if not is_default else []
            action = action_box.currentData() if action_box is not None else "sr"
            enabled = True if is_default else (bool(en_cb.isChecked()) if en_cb is not None else True)

            rules.append(SrTagRule(
                name=name or ("默认（其他）" if is_default else "规则"),
                tags=tags,
                action="skip" if action == "skip" else "sr",
                model_2x=meta.get("m2", "") or (fallback_model if is_default else ""),
                model_4x=meta.get("m4", ""),
                enabled=enabled,
                is_default=is_default,
            ))

        output_format = (self.outputFormatBox.currentData() or "") if self.scene == "look" else ""
        cfg = SrRuleConfig(
            dim_mode=dim_mode,
            scale_tiers=tiers,
            max_input_dim=int(self.maxInputDimSpin.value()),
            max_output_dim=int(self.maxOutputDimSpin.value()),
            max_output_pixels=64000000,
            strip_aspect_ratio=round(float(self.stripRatioSpin.value()), 2),
            strip_max_scale=round(float(self.stripMaxScaleSpin.value()), 2),
            output_format=output_format,
            tag_rules=rules,
        )
        return SrRuleEngine.NormalizeConfig(cfg, scene=self.scene)

    # ---- Tier Table Helpers ----

    @staticmethod
    def _WrapCellWidget(parent, child, margins=(5, 4, 5, 4)):
        child.setFixedHeight(32)
        wrap = QWidget(parent)
        wrap.setObjectName("srCellWrap")
        lay = QHBoxLayout(wrap)
        lay.setContentsMargins(*margins)
        lay.setSpacing(0)
        lay.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(child)
        return wrap

    def _InsertTierRow(self, max_dim: int, scale: float):
        row = self.tierTable.rowCount()
        self.tierTable.insertRow(row)
        self.tierTable.setRowHeight(row, 46)

        dim_spin = WheelSpinBox(self.tierTable)
        dim_spin.setRange(100, 20000)
        dim_spin.setSingleStep(100)
        dim_spin.setSuffix(" p")
        dim_spin.setValue(int(max_dim))
        dim_spin.valueChanged.connect(self._OnAnyConfigChanged)
        self.tierTable.setCellWidget(row, self.TIER_COL_DIM, self._WrapCellWidget(self.tierTable, dim_spin))

        scale_spin = WheelDoubleSpinBox(self.tierTable)
        scale_spin.setRange(0.0, 8.0)
        scale_spin.setSingleStep(0.5)
        scale_spin.setDecimals(1)
        scale_spin.setSuffix(" x")
        scale_spin.setSpecialValueText("跳过超分")
        scale_spin.setValue(float(scale))
        scale_spin.valueChanged.connect(self._OnAnyConfigChanged)
        self.tierTable.setCellWidget(row, self.TIER_COL_SCALE, self._WrapCellWidget(self.tierTable, scale_spin))

        desc_item = QTableWidgetItem("")
        desc_item.setFlags(desc_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
        self.tierTable.setItem(row, self.TIER_COL_DESC, desc_item)

    def _AddTierRow(self):
        last_dim = 900
        if self.tierTable.rowCount() > 0:
            wrap = self.tierTable.cellWidget(self.tierTable.rowCount() - 1, self.TIER_COL_DIM)
            spin = wrap.findChild(WheelSpinBox) if wrap is not None else None
            if spin is not None:
                last_dim = min(19000, int(spin.value()) + 1000)
        self._InsertTierRow(last_dim, 2.0)
        self._OnAnyConfigChanged()

    def _DeleteSelectedTierRow(self):
        if self.tierTable.rowCount() <= 1:
            return
        row = self.tierTable.currentRow()
        if row < 0:
            row = self.tierTable.rowCount() - 1
        self.tierTable.removeRow(row)
        self._OnAnyConfigChanged()

    def _RefreshTierDescriptions(self):
        dim_label = "长边" if self.dimModeBox.currentData() == "max" else "短边"
        rows = []
        for row in range(self.tierTable.rowCount()):
            d_wrap = self.tierTable.cellWidget(row, self.TIER_COL_DIM)
            s_wrap = self.tierTable.cellWidget(row, self.TIER_COL_SCALE)
            d_spin = d_wrap.findChild(WheelSpinBox) if d_wrap is not None else None
            s_spin = s_wrap.findChild(WheelDoubleSpinBox) if s_wrap is not None else None
            if d_spin is not None and s_spin is not None:
                rows.append((row, int(d_spin.value()), round(float(s_spin.value()), 2)))
        sorted_dims = sorted({d for _, d, _ in rows})
        prev_by_dim = {}
        prev = 0
        for d in sorted_dims:
            prev_by_dim[d] = prev
            prev = d
        for row, d, s in rows:
            item = self.tierTable.item(row, self.TIER_COL_DESC)
            if item is None:
                continue
            low = prev_by_dim.get(d, 0)
            range_str = "{} < {}p".format(dim_label, d) if low == 0 else "{} {}p ~ {}p".format(dim_label, low, d)
            act_str = "{:g}x 超分".format(s) if s > 0 else "跳过超分"
            item.setText("{} → {}".format(range_str, act_str))
        hints = []
        max_in = int(self.maxInputDimSpin.value())
        if max_in > 0:
            hints.append("原图最大边 > {}p 自动跳过超分".format(max_in))
        if sorted_dims:
            hints.append("超过最高档位（{} ≥ {}p）自动跳过超分".format(dim_label, sorted_dims[-1]))
        self.tierHintLabel.setText("；".join(hints))

    # ---- Tag Rule Table Helpers ----

    def _InsertRuleRow(self, rule: SrTagRule, insert_at: int = -1):
        row = self.ruleTable.rowCount() if insert_at < 0 else insert_at
        self.ruleTable.insertRow(row)
        self.ruleTable.setRowHeight(row, 48)
        meta = {"m2": rule.model_2x or "", "m4": rule.model_4x or "", "is_default": bool(rule.is_default)}
        self._rule_models.insert(row, meta)

        # Col 0: 启用
        cb_wrap = QWidget(self.ruleTable)
        cb_wrap.setObjectName("srCellWrap")
        cb_layout = QHBoxLayout(cb_wrap)
        cb_layout.setContentsMargins(0, 0, 0, 0)
        cb_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cb = QCheckBox(cb_wrap)
        cb.setChecked(True if rule.is_default else bool(rule.enabled))
        cb.setEnabled(not rule.is_default)
        cb.toggled.connect(self._OnAnyConfigChanged)
        cb_layout.addWidget(cb)
        self.ruleTable.setCellWidget(row, self.RULE_COL_ENABLED, cb_wrap)

        # Col 1: 规则名
        name_edit = QLineEdit(rule.name or ("默认（其他）" if rule.is_default else "新规则"), self.ruleTable)
        name_edit.setCursorPosition(0)
        name_edit.textChanged.connect(self._OnAnyConfigChanged)
        self.ruleTable.setCellWidget(row, self.RULE_COL_NAME, self._WrapCellWidget(self.ruleTable, name_edit))

        # Col 2: 标签列表
        tags_edit = QLineEdit(self.ruleTable)
        if rule.is_default:
            tags_edit.setText("")
            tags_edit.setPlaceholderText("兜底规则：匹配其余所有漫画")
            tags_edit.setReadOnly(True)
            tags_edit.setEnabled(False)
        else:
            tags_edit.setText(", ".join(rule.tags or []))
            tags_edit.setCursorPosition(0)
            tags_edit.setPlaceholderText("多个标签用逗号分隔，如：全彩, CG杂图")
            tags_edit.textChanged.connect(self._OnAnyConfigChanged)
        self.ruleTable.setCellWidget(row, self.RULE_COL_TAGS, self._WrapCellWidget(self.ruleTable, tags_edit))

        # Col 3: 动作
        action_box = WheelComboBox(self.ruleTable)
        action_box.addItem("超分", "sr")
        action_box.addItem("跳过", "skip")
        action_box.view().setMinimumWidth(110)
        action_box.setCurrentIndex(1 if rule.action == "skip" else 0)
        action_box.currentIndexChanged.connect(partial(self._OnRuleActionChanged, action_box))
        self.ruleTable.setCellWidget(row, self.RULE_COL_ACTION, self._WrapCellWidget(self.ruleTable, action_box))

        # Col 4: 主模型
        btn_m2 = QPushButton(self.ruleTable)
        btn_m2.setProperty("variant", "secondary")
        btn_m2.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Fixed)
        self._SetModelBtnDisplay(btn_m2, meta["m2"], empty_text="选择模型...")
        btn_m2.clicked.connect(partial(self._PickModelForButton, btn_m2, "m2"))
        self.ruleTable.setCellWidget(row, self.RULE_COL_MODEL2X, self._WrapCellWidget(self.ruleTable, btn_m2))

        # Col 5: 4x 模型 + 清除按钮
        m4_wrap = QWidget(self.ruleTable)
        m4_wrap.setObjectName("srCellWrap")
        m4_layout = QHBoxLayout(m4_wrap)
        m4_layout.setContentsMargins(5, 4, 5, 4)
        m4_layout.setSpacing(6)
        m4_layout.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        btn_m4 = QPushButton(m4_wrap)
        btn_m4.setFixedHeight(32)
        btn_m4.setProperty("variant", "secondary")
        btn_m4.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Fixed)
        self._SetModelBtnDisplay(btn_m4, meta["m4"], empty_text="同主模型")
        btn_m4.clicked.connect(partial(self._PickModelForButton, btn_m4, "m4"))
        clear_m4 = QToolButton(m4_wrap)
        clear_m4.setText("×")
        clear_m4.setFixedSize(28, 30)
        clear_m4.setToolTip("清除 4x 专用模型，改为共用主模型")
        clear_m4.clicked.connect(partial(self._ClearModel4xForButton, m4_wrap, btn_m4))
        m4_layout.addWidget(btn_m4, 1)
        m4_layout.addWidget(clear_m4)
        self.ruleTable.setCellWidget(row, self.RULE_COL_MODEL4X, m4_wrap)

        self._SyncRowModelButtonsEnabled(row)

    def _SetModelBtnDisplay(self, btn: QPushButton, model_name: str, empty_text: str):
        if not model_name:
            btn.setText(empty_text)
            btn.setToolTip(empty_text)
            return
        SrModelManager.SetModelButtonText(btn, model_name)
        meta = SrModelManager.GetModelMeta(model_name)
        if meta is not None:
            avail = SrModelManager.IsModelFilesAvailable(meta)
            tip = "{} ({})\n{}".format(
                meta.display_name,
                meta.enum_name,
                "本地权重已就绪" if avail else "未检测到本地权重，运行时将自动降级",
            )
            btn.setToolTip(tip)

    def _FindRowByCellWidget(self, target_widget, col: int) -> int:
        for r in range(self.ruleTable.rowCount()):
            w = self.ruleTable.cellWidget(r, col)
            if w is target_widget or (w is not None and w.isAncestorOf(target_widget)):
                return r
        return -1

    def _OnRuleActionChanged(self, action_box, *_):
        row = self._FindRowByCellWidget(action_box, self.RULE_COL_ACTION)
        if row >= 0:
            self._SyncRowModelButtonsEnabled(row)
        self._OnAnyConfigChanged()

    def _SyncRowModelButtonsEnabled(self, row: int):
        action_wrap = self.ruleTable.cellWidget(row, self.RULE_COL_ACTION)
        action_box = action_wrap.findChild(WheelComboBox) if action_wrap is not None else None
        is_sr = (action_box.currentData() != "skip") if action_box is not None else True
        m2_w = self.ruleTable.cellWidget(row, self.RULE_COL_MODEL2X)
        m4_w = self.ruleTable.cellWidget(row, self.RULE_COL_MODEL4X)
        if m2_w is not None:
            m2_w.setEnabled(is_sr)
        if m4_w is not None:
            m4_w.setEnabled(is_sr)

    def _PickModelForButton(self, btn: QPushButton, key: str):
        col = self.RULE_COL_MODEL2X if key == "m2" else self.RULE_COL_MODEL4X
        row = self._FindRowByCellWidget(btn, col)
        if row < 0 or row >= len(self._rule_models):
            return
        cur = self._rule_models[row].get(key) or self._rule_models[row].get("m2") or SrRuleEngine.DefaultFallbackModel(self.scene)
        from view.setting.setting_sr_select_view import SettingSrSelectView
        dlg = SettingSrSelectView(self, cur)
        dlg.Close.connect(partial(self._OnModelPicked, btn, key))
        dlg.show()

    def _OnModelPicked(self, btn: QPushButton, key: str, model_name: str):
        col = self.RULE_COL_MODEL2X if key == "m2" else self.RULE_COL_MODEL4X
        row = self._FindRowByCellWidget(btn, col)
        if row < 0 or row >= len(self._rule_models):
            return
        self._rule_models[row][key] = model_name
        empty_text = "选择模型..." if key == "m2" else "同主模型"
        self._SetModelBtnDisplay(btn, model_name, empty_text)
        self._OnAnyConfigChanged()

    def _ClearModel4xForButton(self, wrap: QWidget, btn: QPushButton):
        row = self._FindRowByCellWidget(wrap, self.RULE_COL_MODEL4X)
        if row < 0 or row >= len(self._rule_models):
            return
        self._rule_models[row]["m4"] = ""
        self._SetModelBtnDisplay(btn, "", "同主模型")
        self._OnAnyConfigChanged()

    def _AddTagRuleRow(self):
        # 插入在末尾默认兜底行之前
        insert_at = max(0, self.ruleTable.rowCount() - 1)
        new_rule = SrTagRule(
            name="新规则",
            tags=[],
            action="sr",
            model_2x=SrRuleEngine.DefaultFallbackModel(self.scene),
            model_4x="",
            enabled=True,
            is_default=False,
        )
        self._InsertRuleRow(new_rule, insert_at=insert_at)
        self.ruleTable.selectRow(insert_at)
        self._OnAnyConfigChanged()

    def _DeleteSelectedRuleRow(self):
        row = self.ruleTable.currentRow()
        if row < 0 or row >= len(self._rule_models):
            return
        if self._rule_models[row].get("is_default"):
            return
        self.ruleTable.removeRow(row)
        self._rule_models.pop(row)
        self._OnAnyConfigChanged()

    def _MoveSelectedRule(self, delta: int):
        row = self.ruleTable.currentRow()
        if row < 0 or row >= len(self._rule_models):
            return
        if self._rule_models[row].get("is_default"):
            return
        # 非默认规则最大可移动索引是倒数第二行
        max_non_default = max(0, len(self._rule_models) - 2)
        target = row + delta
        if target < 0 or target > max_non_default or target == row:
            return
        cfg = self.CollectConfig()
        non_default = [r for r in cfg.tag_rules if not r.is_default]
        defaults = [r for r in cfg.tag_rules if r.is_default]
        if row < len(non_default) and target < len(non_default):
            non_default[row], non_default[target] = non_default[target], non_default[row]
            cfg.tag_rules = non_default + defaults
            self._LoadConfigToUi(cfg)
            self.ruleTable.selectRow(target)

    # ---- Live Preview & Actions ----

    def _OnAnyConfigChanged(self, *_):
        if self._loading:
            return
        self._RefreshTierDescriptions()
        self._RefreshPreview()

    def _RefreshPreview(self, *_):
        if self._loading:
            return
        cfg = self.CollectConfig()
        tags = self.testTagsEdit.text().strip()
        w = int(self.testWidthSpin.value())
        h = int(self.testHeightSpin.value())
        match = SrRuleEngine.Evaluate(
            w, h,
            categories=tags,
            config_obj=cfg,
            scene=self.scene,
            check_availability=False,
        )
        if not match.should_sr:
            text = "结果：跳过超分（{}）".format(match.reason)
            role = "muted"
        else:
            disp = SrModelManager.GetDisplayName(match.model_name) or match.model_name
            meta = SrModelManager.GetModelMeta(match.model_name)
            avail = SrModelManager.IsModelFilesAvailable(meta) if meta is not None else False
            avail_text = "本地就绪" if avail else "本地缺失权重，运行时将降级"
            if self.scene == "look":
                fmt_label = match.output_format.upper() if match.output_format else "跟随原图"
                text = "结果：{} × {:g}x ({})  |  {}  [{}]".format(disp, match.scale, fmt_label, match.reason, avail_text)
            else:
                text = "结果：{} × {:g}x  |  {}  [{}]".format(disp, match.scale, match.reason, avail_text)
            role = "success" if avail else "warning"
        self.testResultLabel.setText(text)
        if self.testResultLabel.property("role") != role:
            self.testResultLabel.setProperty("role", role)
            _refresh_widget_style(self.testResultLabel)

    def _ResetToDefault(self):
        self._LoadConfigToUi(SrRuleEngine.DefaultConfig(self.scene))

    def _OnSave(self):
        cfg = self.CollectConfig()
        SrRuleEngine.SaveConfig(cfg, scene=self.scene)
        self.RulesSaved.emit(self.scene)
        self.close()
