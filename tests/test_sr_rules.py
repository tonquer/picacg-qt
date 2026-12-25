# -*- coding: utf-8 -*-
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QApplication, QWidget

from config import config
from config.setting import Setting, SettingValue
from tools.sr_rules import (
    DEFAULT_COLOR_MODEL,
    DEFAULT_COSPLAY_MODEL,
    DEFAULT_DOWN_COLOR_MODEL_2X,
    DEFAULT_DOWN_COLOR_MODEL_4X,
    DEFAULT_DOWN_COSPLAY_MODEL,
    DEFAULT_DOWN_FALLBACK_MODEL,
    DEFAULT_FALLBACK_MODEL,
    SrRuleConfig,
    SrRuleEngine,
    SrScaleTier,
    SrTagRule,
)
from tools.tool import ToolUtil


class SrRulesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self._setting_backups = []
        for name in dir(Setting):
            item = getattr(Setting, name)
            if isinstance(item, SettingValue):
                self._setting_backups.append((item, item.__dict__.copy()))
        self.addCleanup(self._restore_settings)
        self._save_patcher = patch.object(Setting, "SaveSettingV")
        self._save_patcher.start()
        self.addCleanup(self._save_patcher.stop)
        SrRuleEngine.ClearCache()

    def _restore_settings(self):
        for item, state in self._setting_backups:
            item.__dict__.clear()
            item.__dict__.update(state)
        SrRuleEngine.ClearCache()

    def test_default_rules_resolution_tiers_and_tag_priority(self):
        # 1. 全彩 < 900p -> 4x + IllustrationJaNai V3 Denoise
        m1 = SrRuleEngine.Evaluate(720, 1080, categories=["全彩"], check_availability=False)
        self.assertTrue(m1.should_sr)
        self.assertEqual(4.0, m1.scale)
        self.assertEqual(DEFAULT_COLOR_MODEL, m1.model_name)

        # 2. 繁体 CG雜圖 < 4000p -> 2x + IllustrationJaNai V3 Denoise（简繁归一）
        m2 = SrRuleEngine.Evaluate(1200, 1800, categories=["CG雜圖"], check_availability=False)
        self.assertTrue(m2.should_sr)
        self.assertEqual(2.0, m2.scale)
        self.assertEqual(DEFAULT_COLOR_MODEL, m2.model_name)

        # 3. Cosplay 同时带 全彩 标签 -> Cosplay 优先级更高 -> Nomos8k SPAN Medium
        m3 = SrRuleEngine.Evaluate(1200, 1800, categories=["全彩", "Cosplay"], check_availability=False)
        self.assertTrue(m3.should_sr)
        self.assertEqual(2.0, m3.scale)
        self.assertEqual(DEFAULT_COSPLAY_MODEL, m3.model_name)

        # 4. 其他无匹配标签（看图）-> Waifu2x Anime 2x D3
        m4 = SrRuleEngine.Evaluate(800, 1200, categories=["長篇", "漢化"], tags=["黑白"], check_availability=False)
        self.assertTrue(m4.should_sr)
        self.assertEqual(4.0, m4.scale)
        self.assertEqual("MODEL_WAIFU2X_ANIME_UP2X_DENOISE3X", m4.model_name)
        self.assertEqual(DEFAULT_FALLBACK_MODEL, m4.model_name)

        # 5. 短边 >= 4000p -> 跳过超分
        m5 = SrRuleEngine.Evaluate(4000, 5600, categories=["全彩"], check_availability=False)
        self.assertFalse(m5.should_sr)
        self.assertEqual(0.0, m5.scale)

        # 6. 下载独立默认规则：Cosplay -> Nomos WebPhoto, 全彩 -> IllustrationJaNai V1 (2x/4x), 默认 -> Waifu2x CUnet
        d_cos = SrRuleEngine.Evaluate(1200, 1800, categories=["全彩", "Cosplay"], scene="download", check_availability=False)
        self.assertEqual(DEFAULT_DOWN_COSPLAY_MODEL, d_cos.model_name)
        self.assertEqual("MODEL_NOMOS_WEBPHOTO_ESRGAN_UP4X", d_cos.model_name)

        d_color_2x = SrRuleEngine.Evaluate(1200, 1800, categories=["全彩"], scene="download", check_availability=False)
        self.assertEqual(2.0, d_color_2x.scale)
        self.assertEqual(DEFAULT_DOWN_COLOR_MODEL_2X, d_color_2x.model_name)

        d_color_4x = SrRuleEngine.Evaluate(720, 1080, categories=["全彩"], scene="download", check_availability=False)
        self.assertEqual(4.0, d_color_4x.scale)
        self.assertEqual(DEFAULT_DOWN_COLOR_MODEL_4X, d_color_4x.model_name)

        d_other = SrRuleEngine.Evaluate(1200, 1800, categories=["黑白"], scene="download", check_availability=False)
        self.assertEqual(DEFAULT_DOWN_FALLBACK_MODEL, d_other.model_name)
        self.assertEqual("MODEL_WAIFU2X_CUNET_UP2X_DENOISE3X", d_other.model_name)

    def test_strip_protection_and_output_safety_guard(self):
        # 超长条漫 800x12000：条漫保护限制到 2x，再触发输出最大边长 8192 限制 -> 自动跳过防爆显存
        m_strip = SrRuleEngine.Evaluate(800, 12000, categories=["全彩"], check_availability=False)
        self.assertFalse(m_strip.should_sr)

        # 普通中等条漫 700x2400 (aspect=3.43 >= 3.0)：原本 <900p 为 4x，被条漫保护限制为 2x (4800 <= 8192)
        m_strip_cap = SrRuleEngine.Evaluate(700, 2400, categories=["全彩"], check_availability=False)
        self.assertTrue(m_strip_cap.should_sr)
        self.assertEqual(2.0, m_strip_cap.scale)

        # 大图 3000x4200：短边 3000 < 4000 原本 2x (长边 8400 > 8192)，安全护栏自动降档至 1.5x (6300 <= 8192)
        m_guard = SrRuleEngine.Evaluate(3000, 4200, categories=[], check_availability=False)
        self.assertTrue(m_guard.should_sr)
        self.assertEqual(1.5, m_guard.scale)

    def test_4x_override_skip_action_and_missing_model_fallback(self):
        cfg = SrRuleConfig(
            dim_mode="min",
            scale_tiers=[SrScaleTier(900, 4.0), SrScaleTier(4000, 2.0)],
            tag_rules=[
                SrTagRule(name="动图跳过", tags=["动图", "gif"], action="skip"),
                SrTagRule(
                    name="全彩",
                    tags=["全彩"],
                    action="sr",
                    model_2x="MODEL_ILLUSTRATIONJANAI_V3DENOISE_SPAN_S_UP2X",
                    model_4x="MODEL_ILLUSTRATIONJANAI_V1_ESRGAN_UP4X",
                ),
                SrTagRule(name="默认", tags=[], action="sr", model_2x=DEFAULT_FALLBACK_MODEL, is_default=True),
            ],
        )

        # 命中跳过规则
        m_skip = SrRuleEngine.Evaluate(600, 800, tags=["GIF"], config_obj=cfg, check_availability=False)
        self.assertFalse(m_skip.should_sr)

        # 4x 档位命中 model_4x，2x 档位命中 model_2x
        m_4x = SrRuleEngine.Evaluate(600, 800, categories=["全彩"], config_obj=cfg, check_availability=False)
        self.assertEqual("MODEL_ILLUSTRATIONJANAI_V1_ESRGAN_UP4X", m_4x.model_name)
        m_2x = SrRuleEngine.Evaluate(1200, 1600, categories=["全彩"], config_obj=cfg, check_availability=False)
        self.assertEqual("MODEL_ILLUSTRATIONJANAI_V3DENOISE_SPAN_S_UP2X", m_2x.model_name)

        # 权重缺失自动降级：模拟 4x 缺失 -> 降级到 model_2x；再模拟两者都缺失 -> 降级到默认模型
        def _fake_validate(name, tta=False):
            if name == DEFAULT_FALLBACK_MODEL:
                return (9, "")
            return (0, "missing")

        with patch("tools.sr_models.SrModelManager.ValidateModelForRun", side_effect=_fake_validate):
            m_fb = SrRuleEngine.Evaluate(600, 800, categories=["全彩"], config_obj=cfg, check_availability=True)
            self.assertTrue(m_fb.should_sr)
            self.assertTrue(m_fb.fallback_used)
            self.assertEqual(DEFAULT_FALLBACK_MODEL, m_fb.model_name)

    def test_qsettings_ini_roundtrip_preserves_json_with_commas_and_unicode(self):
        cfg = SrRuleEngine.DefaultConfig()
        cfg.tag_rules.insert(0, SrTagRule(name="画集", tags=["画集", "CG,合集"], action="skip"))
        raw_json = cfg.to_json()

        with tempfile.TemporaryDirectory() as tmp:
            ini_path = os.path.join(tmp, "config.ini")
            qs1 = QSettings(ini_path, QSettings.IniFormat)
            qs1.setValue("Waifu2xSetting/LookSrRules", raw_json)
            qs1.sync()

            qs2 = QSettings(ini_path, QSettings.IniFormat)
            loaded_raw = qs2.value("Waifu2xSetting/LookSrRules", "")
            coerced = SettingValue.GetSettingV(loaded_raw, "")
            self.assertIsInstance(coerced, str)

            restored = SrRuleEngine.Deserialize(coerced)
            self.assertEqual(len(cfg.tag_rules), len(restored.tag_rules))
            self.assertEqual("画集", restored.tag_rules[0].name)
            self.assertEqual("skip", restored.tag_rules[0].action)
            self.assertEqual(DEFAULT_COSPLAY_MODEL, restored.tag_rules[1].model_2x)

    def test_toolutil_look_and_download_scale_model_routing(self):
        with patch.object(config, "CanWaifu2x", True), \
             patch("tools.sr_models.SrModelManager.ValidateModelForRun", return_value=(129, "")), \
             patch("tools.sr_models.SrModelManager.ResolveModelIndex", return_value=129):
            Setting.LookUseSrRules.SetValue(1)
            Setting.DownloadUseSrRules.SetValue(1)

            look_res = ToolUtil.GetLookScaleModel(["全彩"], 800, 1200, "jpg")
            self.assertEqual(4.0, look_res.get("scale"))
            self.assertEqual(DEFAULT_COLOR_MODEL, look_res.get("model_name"))

            # 下载规则独立于看图规则
            dl_res = ToolUtil.GetDownloadScaleModel(1200, 1800, "jpg", categories=["全彩"])
            self.assertEqual(2.0, dl_res.get("scale"))
            self.assertEqual(DEFAULT_DOWN_COLOR_MODEL_2X, dl_res.get("model_name"))

            # 超出阈值看图返回 {}
            look_skip = ToolUtil.GetLookScaleModel(["全彩"], 4200, 5000, "jpg")
            self.assertEqual({}, look_skip)

            # 手动覆盖优先级高于规则表
            override = ToolUtil.GetLookScaleModel(
                ["全彩"], 800, 1200, "jpg",
                manualOverride={"model_name": DEFAULT_FALLBACK_MODEL, "scale": 2.5},
            )
            self.assertEqual(DEFAULT_FALLBACK_MODEL, override.get("model_name"))
            self.assertEqual(2.5, override.get("scale"))

            # 下载超分超阈值返回 skip_sr=True（用于保留/转格式落盘）
            dl_skip = ToolUtil.GetDownloadScaleModel(4200, 5000, "jpg", categories=["全彩"])
            self.assertTrue(dl_skip.get("skip_sr"))

            # 关闭规则表时退回固定单模型模式
            Setting.LookUseSrRules.SetValue(0)
            Setting.LookModelName.SetValue(DEFAULT_FALLBACK_MODEL)
            Setting.LookScale.SetValue(2.0)
            legacy = ToolUtil.GetLookScaleModel(["Cosplay"], 800, 1200, "jpg")
            self.assertEqual(DEFAULT_FALLBACK_MODEL, legacy.get("model_name"))
            self.assertEqual(2.0, legacy.get("scale"))

    def test_download_db_persists_and_migrates_categories_and_tags(self):
        import sqlite3
        from view.download.download_db import DownloadDb
        from view.download.download_item import DownloadItem

        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, "download.db")
            # 先模拟旧版本不含 categories/tags 列的表
            conn = sqlite3.connect(db_path)
            conn.execute(
                "create table download(bookId varchar primary key, downloadEpsIds varchar, "
                "curDownloadEpsId int, curConvertEpsId int, tick int, title varchar, "
                "savePath varchar, convertPath varchar, status varchar, convertStatus varchar)"
            )
            conn.commit()
            conn.close()

            db = DownloadDb(dbPath=db_path)
            try:
                item = DownloadItem()
                item.bookId = "bk_001"
                item.title = "测试全彩本"
                item.epsIds = [0]
                item.categories = ["全彩", "Cosplay"]
                item.tags = ["写真"]
                db.AddDownloadDB(item)

                loaded = db.LoadDownload()
                self.assertIn("bk_001", loaded)
                self.assertEqual(["全彩", "Cosplay"], loaded["bk_001"].categories)
                self.assertEqual(["写真"], loaded["bk_001"].tags)
            finally:
                db.Close()

    def test_setting_sr_rule_dialog_edit_preview_and_save(self):
        from view.setting.setting_sr_rule_view import SettingSrRuleView

        parent = QWidget()
        parent.resize(1100, 760)
        self.addCleanup(parent.deleteLater)

        dlg = SettingSrRuleView(parent, scene="look")
        self.addCleanup(dlg.deleteLater)
        saved_scenes = []
        dlg.RulesSaved.connect(saved_scenes.append)

        # 默认加载 2 档分辨率 + 3 条标签规则
        self.assertEqual(2, dlg.tierTable.rowCount())
        self.assertEqual(3, dlg.ruleTable.rowCount())
        self.assertIn("IllustrationJaNai V3 Denoise 2x", dlg.testResultLabel.text())

        # 新增一条规则并上移、修改、保存
        dlg._AddTagRuleRow()
        self.assertEqual(4, dlg.ruleTable.rowCount())
        dlg.ruleTable.selectRow(2)
        dlg._MoveSelectedRule(-1)

        # 默认兜底行不可删除
        dlg.ruleTable.selectRow(dlg.ruleTable.rowCount() - 1)
        dlg._DeleteSelectedRuleRow()
        self.assertEqual(4, dlg.ruleTable.rowCount())

        # 恢复默认 -> 回到 3 条
        dlg._ResetToDefault()
        self.assertEqual(3, dlg.ruleTable.rowCount())

        dlg._OnSave()
        self.assertEqual(["look"], saved_scenes)
        self.assertTrue(bool(Setting.LookSrRules.value))

    def test_setting_view_sr_rule_toggles_and_summary(self):
        from view.setting.setting_view import SettingView

        view = SettingView()
        self.addCleanup(view.deleteLater)
        view.InitSetting()

        self.assertTrue(view.readUseRulesCheck.isChecked())
        self.assertTrue(view.editReadRulesButton.isEnabled())
        self.assertFalse(hasattr(view, "readRulesSummaryLabel"))

        # 下载规则独立，不再有“复用看图规则”选项
        self.assertFalse(hasattr(view, "downShareRulesCheck"))
        self.assertFalse(hasattr(Setting, "DownloadShareLookRules"))
        self.assertTrue(view.downUseRulesCheck.isChecked())
        self.assertTrue(view.editDownRulesButton.isEnabled())

        # 关闭下载规则表 -> 配置下载规则按钮禁用
        view.downUseRulesCheck.click()
        self.assertEqual(0, Setting.DownloadUseSrRules.value)
        self.assertFalse(view.editDownRulesButton.isEnabled())

    def test_read_new_tool_rule_mode_visibility_and_actual_model_label(self):
        from types import SimpleNamespace
        from qt_owner import QtOwner
        from view.read.read_new_tool import ReadNewTool

        dummy_frame = QWidget()
        dummy_frame.resize(400, 800)
        self.addCleanup(dummy_frame.deleteLater)
        dummy_setting = SimpleNamespace(GetGpuName=lambda: "GPU")

        Setting.LookUseSrRules.SetValue(1)
        tool = ReadNewTool(dummy_frame)
        self.addCleanup(tool.deleteLater)
        dummy_frame.show()
        tool.show()
        self.app.processEvents()

        # 开启规则时：只显示「规则」按钮，隐藏「修改参数」「保存」「放大倍数」「模型」
        self.assertTrue(tool.srRuleButton.isVisible())
        self.assertFalse(tool.waifu2xSave.isVisible())
        self.assertFalse(tool.waifu2xCancle.isVisible())
        self.assertFalse(tool.label_3.isVisible())
        self.assertFalse(tool.scaleLabel.isVisible())
        self.assertFalse(tool.scaleBox.isVisible())
        self.assertFalse(tool.label_8.isVisible())
        self.assertFalse(tool.modelNameButton.isVisible())
        self.assertTrue(tool.actualModelWaifu.isVisible())
        self.assertTrue(tool.waifu2xActualModel.isVisible())

        dummy_owner = SimpleNamespace(settingView=dummy_setting)
        with patch.object(QtOwner(), "_owner", lambda: dummy_owner):
            # 1. 普通规则命中 -> 显示实际模型与倍率
            tool.UpdateText({
                "scale": 4.0,
                "model_name": DEFAULT_COLOR_MODEL,
                "actual_model_name": DEFAULT_COLOR_MODEL,
                "rule_name": "全彩",
                "rule_reason": "短边800p < 900p → 4x",
            })
            self.assertEqual("IllustrationJaNai V3 Denoise 2x (4x)", tool.waifu2xActualModel.text())

            # 2. 自动路由子模型 -> 显示实际执行的子模型及路由来源
            tool.UpdateText({
                "scale": 2.0,
                "model_name": "MODEL_JANAI_AUTO_ESRGAN_UP2X",
                "actual_model_name": "MODEL_MANGAJANAI_1200P_V1_ESRGAN_UP2X",
            })
            self.assertEqual("MangaJaNai 1200p 2x (JaNai Auto 2x, 2x)", tool.waifu2xActualModel.text())

            # 3. 规则跳过 -> 显示「已跳过」
            tool.UpdateText({"skip_sr": True, "rule_reason": "短边4200p ≥ 4000p → 跳过超分"})
            self.assertEqual("已跳过", tool.waifu2xActualModel.text())

            # 4. 关闭规则模式 -> 隐藏「规则」，恢复显示「修改参数」「放大倍数」「模型」
            Setting.LookUseSrRules.SetValue(0)
            tool.SyncSrRuleModeUi()
            self.assertFalse(tool.srRuleButton.isVisible())
            self.assertTrue(tool.waifu2xSave.isVisible())
            self.assertTrue(tool.label_3.isVisible())
            self.assertTrue(tool.scaleLabel.isVisible())
            self.assertTrue(tool.label_8.isVisible())
            self.assertTrue(tool.modelNameButton.isVisible())

    def test_local_manga_categories_apply_to_look_sr_rules(self):
        from types import SimpleNamespace
        from qt_owner import QtOwner
        from task.task_local import LocalData
        from view.read.read_new_view import ReadNewView

        dummy_local_view = SimpleNamespace(
            bookCategory={
                "": ["Cosplay"],  # 模拟 local_category 中的空分类占位行，绝不能污染无分类本子
                "book_color": ["全彩"],
                "book_multi": ["长篇", "Cosplay"],
            }
        )
        dummy_local_view.GetBookCategories = lambda bid: list(dummy_local_view.bookCategory.get(bid, [])) if bid else []
        dummy_owner = SimpleNamespace(localReadView=dummy_local_view)

        class _Harness:
            _cacheBook = None
            epsId = 0

            @property
            def cacheBook(self):
                if self._cacheBook and self._cacheBook.eps and 0 <= self.epsId < len(self._cacheBook.eps):
                    return self._cacheBook.eps[self.epsId]
                return self._cacheBook

            _GetLocalBookCategories = ReadNewView._GetLocalBookCategories

        harness = _Harness()

        with patch.object(QtOwner(), "_owner", lambda: dummy_owner):
            # 1. 单章节本地漫画：命中「全彩」超分规则
            v_color = LocalData()
            v_color.id = "book_color"
            harness._cacheBook = v_color
            cats_color = harness._GetLocalBookCategories(v_color)
            self.assertEqual(["全彩"], cats_color)
            m_color = SrRuleEngine.Evaluate(1200, 1800, categories=cats_color, tags=[], scene="look", check_availability=False)
            self.assertEqual(DEFAULT_COLOR_MODEL, m_color.model_name)

            # 2. 多章节本地漫画（含子章节 main_id 指向父书）：命中「Cosplay」超分规则
            ep = LocalData()
            ep.id = "ep_1"
            ep.main_id = "book_multi"
            harness._cacheBook = ep
            cats_ep = harness._GetLocalBookCategories(ep)
            self.assertEqual(["长篇", "Cosplay"], cats_ep)
            m_cos = SrRuleEngine.Evaluate(1200, 1800, categories=cats_ep, tags=[], scene="look", check_availability=False)
            self.assertEqual(DEFAULT_COSPLAY_MODEL, m_cos.model_name)

            # 3. 未分类本地漫画：不能误读 bookCategory[""] 的空分类占位行
            v_plain = LocalData()
            v_plain.id = "book_uncategorized"
            v_plain.main_id = ""
            harness._cacheBook = v_plain
            cats_plain = harness._GetLocalBookCategories(v_plain)
            self.assertEqual([], cats_plain)
            m_plain = SrRuleEngine.Evaluate(1200, 1800, categories=cats_plain, tags=[], scene="look", check_availability=False)
            self.assertEqual(DEFAULT_FALLBACK_MODEL, m_plain.model_name)

            # 4. 兜底支持 LocalData.category 字段
            v_attr = LocalData()
            v_attr.id = "book_attr_only"
            v_attr.category = "全彩，CG杂图"
            harness._cacheBook = v_attr
            cats_attr = harness._GetLocalBookCategories(v_attr)
            self.assertEqual(["全彩", "CG杂图"], cats_attr)

            # 5. 验证 LocalReadView.GetBookCategories 对空 bookId 的防护
            from view.tool.local_read_view import LocalReadView
            self.assertEqual([], LocalReadView.GetBookCategories(dummy_local_view, ""))
            self.assertEqual(["全彩"], LocalReadView.GetBookCategories(dummy_local_view, "book_color"))


if __name__ == "__main__":
    unittest.main()
