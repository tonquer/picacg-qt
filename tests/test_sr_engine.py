# -*- coding: utf-8 -*-
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock, patch

from PySide6.QtCore import QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QPushButton, QWidget

from tests._helpers import SettingsGuardMixin, ensure_qapp, make_png_bytes
from config import config
from config.setting import Setting, SettingValue
from qt_owner import QtOwner
from task.qt_task import TaskBase
from task.task_waifu2x import QConvertTask, TaskWaifu2x
from tools.sr_models import AUTO_ROUTER_DEPS, BUILTIN_MODELS, SrModelManager
from tools.sr_rules import (
    DEFAULT_COLOR_MODEL,
    DEFAULT_COSPLAY_MODEL,
    DEFAULT_DOWN_COLOR_MODEL_2X,
    DEFAULT_DOWN_COLOR_MODEL_4X,
    DEFAULT_DOWN_COSPLAY_MODEL,
    DEFAULT_DOWN_FALLBACK_MODEL,
    DEFAULT_FALLBACK_MODEL,
    LEGACY_EMERGENCY_FALLBACK_MODEL,
    SrRuleConfig,
    SrRuleEngine,
    SrScaleTier,
    SrTagRule,
)
from tools.status import Status
from tools.tool import ToolUtil
from view.download.download_db import DownloadDb
from view.download.download_item import DownloadItem
from view.read.read_new_tool import ReadNewTool
from view.setting.setting_sr_rule_view import SettingSrRuleView
from view.setting.setting_sr_select_view import SettingSrSelectView
from view.setting.setting_view import SettingView
from view.tool.waifu2x_tool_view import Waifu2xToolView


def _write_dummy_weights(base_dir: str, enum_name: str):
    meta = SrModelManager.GetModelMeta(enum_name)
    d = Path(base_dir) / meta.model_dir
    d.mkdir(parents=True, exist_ok=True)
    (d / (meta.file_name + ".param")).write_text("p", encoding="utf-8")
    (d / (meta.file_name + ".bin")).write_bytes(b"b")


class SrModelsTests(SettingsGuardMixin, unittest.TestCase):
    reset_settings_to_default = True

    @classmethod
    def setUpClass(cls):
        cls.app = ensure_qapp()

    def setUp(self):
        super().setUp()
        self._saved_cfg = (config.CanWaifu2x, config.Encode, config.SrModelPath)
        self.addCleanup(self._restore_cfg)

    def _restore_cfg(self):
        config.CanWaifu2x, config.Encode, config.SrModelPath = self._saved_cfg

    def test_builtin_catalog_matches_installed_sr_vulkan_if_present(self):
        self.assertEqual(93, len(BUILTIN_MODELS))
        try:
            from sr_vulkan import sr_vulkan as sr
        except ModuleNotFoundError:
            self.skipTest("sr_vulkan not installed")
        if not hasattr(sr, "getModelList"):
            self.skipTest("older sr_vulkan without getModelList")

        live = sr.getModelList()
        self.assertEqual({"MODEL_" + m["name"] for m in live}, {m.enum_name for m in BUILTIN_MODELS})
        with patch.object(config, "CanWaifu2x", True):
            for entry in live[:10]:
                enum_name = "MODEL_" + entry["name"]
                self.assertEqual(entry["index"], SrModelManager.ResolveModelIndex(enum_name, tta=False))
                self.assertEqual(entry["ttaIndex"], SrModelManager.ResolveModelIndex(enum_name + "_TTA", tta=False))

    def test_model_path_availability_and_validation(self):
        native = SimpleNamespace(
            setModelPath=Mock(return_value=0),
            MODEL_WAIFU2X_CUNET_UP2X=9,
            MODEL_JANAI_AUTO_ESRGAN_UP2X=177,
        )
        fake_mod = ModuleType("sr_vulkan")
        fake_mod.sr_vulkan = native

        with tempfile.TemporaryDirectory() as tmp, \
             patch.object(config, "CanWaifu2x", True), \
             patch.object(config, "Encode", -1), \
             patch.dict(sys.modules, {"sr_vulkan": fake_mod}):
            Setting.Waifu2xModelPath.SetValue(tmp)
            ok, eff = SrModelManager.ApplyModelPath()
            self.assertTrue(ok and eff == os.path.normpath(tmp))
            native.setModelPath.assert_called_once_with(eff)

            # All built-in models support CPU mode; missing weights fail with weight error
            self.assertTrue(all(m.supports_cpu for m in BUILTIN_MODELS))
            self.assertFalse(SrModelManager.IsModelFilesAvailable("MODEL_WAIFU2X_CUNET_UP2X", base_dir=tmp))
            self.assertIn("权重文件", SrModelManager.ValidateModelForRun("MODEL_JANAI_AUTO_ESRGAN_UP2X")[1])
            self.assertIn("权重文件", SrModelManager.ValidateModelForRun("MODEL_WAIFU2X_CUNET_UP2X")[1])

            _write_dummy_weights(tmp, "MODEL_WAIFU2X_CUNET_UP2X")
            self.assertEqual(SrModelManager.ValidateModelForRun("MODEL_WAIFU2X_CUNET_UP2X"), (9, ""))

            # Auto-router dependencies (also valid in CPU mode once weights exist)
            for dep in AUTO_ROUTER_DEPS["MODEL_JANAI_AUTO_ESRGAN_UP2X"]:
                _write_dummy_weights(tmp, dep)
            self.assertTrue(SrModelManager.IsModelFilesAvailable("MODEL_JANAI_AUTO_ESRGAN_UP2X", base_dir=tmp))
            self.assertEqual(SrModelManager.ValidateModelForRun("MODEL_JANAI_AUTO_ESRGAN_UP2X"), (177, ""))
            self.assertFalse(SrModelManager.IsModelFilesAvailable("MODEL_JANAI_AUTO_ESRGAN_UP4X", base_dir=tmp))

    def test_default_model_path_by_platform(self):
        Setting.Waifu2xModelPath.SetValue("")
        with patch("config.setting.sys.platform", "win32"):
            expected_win = os.path.normpath(os.path.abspath("models"))
            self.assertEqual(Setting.GetModelPath(), "models")
            self.assertEqual(SrModelManager.GetDefaultModelPath(), expected_win)
            self.assertEqual(SrModelManager.GetEffectiveModelPath(), expected_win)

        with tempfile.TemporaryDirectory() as tmp:
            expected = os.path.normpath(os.path.join(tmp, "models"))
            with patch("config.setting.sys.platform", "linux"), \
                 patch.object(Setting, "GetStatePath", return_value=tmp):
                self.assertEqual(Setting.GetModelPath(), expected)
                self.assertEqual(SrModelManager.GetDefaultModelPath(), expected)
                self.assertEqual(SrModelManager.GetEffectiveModelPath(), expected)

            custom = os.path.normpath(os.path.join(tmp, "custom_models"))
            Setting.Waifu2xModelPath.SetValue(custom)
            self.assertEqual(SrModelManager.GetEffectiveModelPath(), custom)

    def test_task_waifu2x_run_load2_returns_model_index(self):
        mgr = object.__new__(TaskWaifu2x)
        TaskBase.__init__(mgr)
        mgr.taskObj = SimpleNamespace(convertBack=SimpleNamespace(emit=Mock()))

        ok_t, err_t = QConvertTask(), QConvertTask()
        ok_id = mgr._RegisterTask(ok_t, "t1")
        err_id = mgr._RegisterTask(err_t, "t2")
        native = SimpleNamespace(
            load2=Mock(side_effect=[
                {"data": b"out", "format": "png", "backId": ok_id, "tick": 0.4, "modelIndex": 131, "error": ""},
                {"data": None, "format": "", "backId": err_id, "tick": 0.1, "modelIndex": 177, "error": "missing"},
                None,
            ]),
            getLastError=Mock(return_value=""),
        )
        fake_mod = ModuleType("sr_vulkan")
        fake_mod.sr_vulkan = native

        with patch.object(config, "CanWaifu2x", True), patch.dict(sys.modules, {"sr_vulkan": fake_mod}):
            mgr.RunLoad2()

        self.assertEqual((ok_t.saveData, ok_t.status, ok_t.modelIndex), (b"out", Status.Ok, 131))
        self.assertEqual((err_t.status, err_t.errorMsg), (Status.FileFormatError, "missing"))

        calls = []
        ok_t.callBack = lambda data, st, bp, tick, model_index=0: calls.append((data, st, model_index))
        mgr.HandlerTask(ok_id)
        self.assertEqual(calls, [(b"out", Status.Ok, 131)])

    def test_sr_select_dialog_and_waifu2x_tool_history(self):
        parent = QWidget()
        parent.resize(1100, 760)
        self.addCleanup(parent.deleteLater)

        with tempfile.TemporaryDirectory() as tmp:
            target = "MODEL_ILLUSTRATIONJANAI_V3DETAIL_SPAN_S_UP2X"
            _write_dummy_weights(tmp, target)
            Setting.Waifu2xModelPath.SetValue(tmp)

            dlg = SettingSrSelectView(parent, curModelName="MODEL_WAIFU2X_CUNET_UP2X")
            self.addCleanup(dlg.deleteLater)
            self.assertGreaterEqual(dlg.tableWidget.rowCount(), 93)
            dlg.onlyAvailableCheck.setChecked(True)
            vis = [r for r in range(dlg.tableWidget.rowCount()) if not dlg.tableWidget.isRowHidden(r)]
            self.assertEqual(len(vis), 1)
            emitted = []
            dlg.Close.connect(emitted.append)
            dlg.tableWidget.selectRow(vis[0])
            dlg._ClickButton()
            self.assertEqual(emitted, [target])

        btn = QPushButton()
        btn.resize(140, 32)
        self.addCleanup(btn.deleteLater)
        long_m = "MODEL_ANIMEJANAI_HD_V3SHARP1_SUPERULTRACOMPACT_UP2X"
        SrModelManager.SetModelButtonText(btn, long_m)
        self.assertEqual(btn.toolTip(), long_m)
        self.assertLessEqual(btn.fontMetrics().horizontalAdvance(btn.text()), 140)

        # Waifu2xToolView history compare & keyboard navigation
        orig = make_png_bytes((40, 40), (200, 40, 40))
        sr_a = make_png_bytes((80, 80), (40, 200, 40))
        sr_b = make_png_bytes((160, 160), (40, 40, 200))
        view = Waifu2xToolView()
        view.resize(1000, 700)
        self.addCleanup(view.deleteLater)
        self.assertTrue(view.LoadPictureData(orig))
        view.scaleCnt = 5
        for data, model, tick in ((sr_a, "MODEL_JANAI_AUTO_ESRGAN_UP2X", 0.35), (sr_b, target, 0.12)):
            view._pendingConvertMeta = {"source_id": view._curSourceId, "source_data": orig, "model_name": model, "param_summary": "2.0x"}
            view.AddConvertBack(data, Status.Ok, None, tick)
        self.assertEqual((len(view._history), view._GetActiveImageData(), view.scaleCnt), (3, sr_b, 5))

        view.show()
        self.app.processEvents()
        view.historyList.setFocus()
        QTest.keyClick(view.historyList, Qt.Key_Left)
        self.assertEqual(view._GetActiveImageData(), sr_a)
        QTest.keyClick(view.historyList, Qt.Key_Left)
        self.assertEqual(view._GetActiveImageData(), orig)
        view.close()


class SrRulesTests(SettingsGuardMixin, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = ensure_qapp()

    def setUp(self):
        super().setUp()
        SrRuleEngine.ClearCache()
        self.addCleanup(SrRuleEngine.ClearCache)

    def test_rule_evaluation_tiers_priority_guards_and_fallback(self):
        # Default look tiers & tag priority (Cosplay > Full color > Fallback; >=4000 skip)
        m1 = SrRuleEngine.Evaluate(720, 1080, categories=["全彩"], check_availability=False)
        self.assertEqual((m1.should_sr, m1.scale, m1.model_name), (True, 4.0, DEFAULT_COLOR_MODEL))

        m1_ai = SrRuleEngine.Evaluate(720, 1080, tags=["AI繪圖"], check_availability=False)
        self.assertEqual((m1_ai.should_sr, m1_ai.scale, m1_ai.model_name, m1_ai.rule_name), (True, 4.0, DEFAULT_COLOR_MODEL, "全彩"))

        m2 = SrRuleEngine.Evaluate(1200, 1800, categories=["全彩", "Cosplay"], check_availability=False)
        self.assertEqual((m2.scale, m2.model_name), (2.0, DEFAULT_COSPLAY_MODEL))

        m3 = SrRuleEngine.Evaluate(4000, 5600, categories=["全彩"], check_availability=False)
        self.assertFalse(m3.should_sr)

        # Look default max_input_dim=4000 & output_format='jpg'; download default is unlimited (0) & ''
        self.assertEqual(SrRuleEngine.DefaultConfig("look").max_input_dim, 4000)
        self.assertEqual(SrRuleEngine.DefaultConfig("look").output_format, "jpg")
        self.assertEqual(SrRuleEngine.DefaultConfig("download").max_input_dim, 0)
        self.assertEqual(SrRuleEngine.DefaultConfig("download").output_format, "")
        self.assertEqual(m1.output_format, "jpg")
        self.assertEqual(SrRuleEngine.Evaluate(1200, 1800, categories=["全彩"], scene="download", check_availability=False).output_format, "")
        # Legacy JSON without output_format defaults to 'jpg' for look; explicit '' is preserved
        self.assertEqual(SrRuleEngine.Deserialize('{"dim_mode":"min"}', scene="look").output_format, "jpg")
        self.assertEqual(SrRuleEngine.Deserialize('{"dim_mode":"min","output_format":""}', scene="look").output_format, "")
        self.assertEqual(SrRuleEngine.Deserialize('{"dim_mode":"min","output_format":"png"}', scene="look").output_format, "png")
        self.assertTrue(SrRuleEngine.Evaluate(2000, 4000, categories=["全彩"], check_availability=False).should_sr)
        self.assertFalse(SrRuleEngine.Evaluate(2000, 4001, categories=["全彩"], check_availability=False).should_sr)
        self.assertTrue(SrRuleEngine.Evaluate(2000, 4001, categories=["全彩"], scene="download", check_availability=False).should_sr)

        # Download independent rules
        self.assertEqual(SrRuleEngine.Evaluate(1200, 1800, categories=["Cosplay"], scene="download", check_availability=False).model_name, DEFAULT_DOWN_COSPLAY_MODEL)
        self.assertEqual(SrRuleEngine.Evaluate(1200, 1800, categories=["全彩"], scene="download", check_availability=False).model_name, DEFAULT_DOWN_COLOR_MODEL_2X)
        self.assertEqual(SrRuleEngine.Evaluate(1200, 1800, tags=["AI绘图"], scene="download", check_availability=False).model_name, DEFAULT_DOWN_COLOR_MODEL_2X)
        self.assertEqual(SrRuleEngine.Evaluate(720, 1080, categories=["全彩"], scene="download", check_availability=False).model_name, DEFAULT_DOWN_COLOR_MODEL_4X)
        self.assertEqual(SrRuleEngine.Evaluate(1200, 1800, categories=["黑白"], scene="download", check_availability=False).model_name, DEFAULT_DOWN_FALLBACK_MODEL)

        # Strip protection & output safety guard
        self.assertFalse(SrRuleEngine.Evaluate(800, 12000, categories=["全彩"], check_availability=False).should_sr)
        self.assertFalse(SrRuleEngine.Evaluate(800, 12000, categories=["全彩"], scene="download", check_availability=False).should_sr)
        self.assertEqual(SrRuleEngine.Evaluate(700, 2400, categories=["全彩"], check_availability=False).scale, 2.0)
        self.assertEqual(SrRuleEngine.Evaluate(3000, 4200, categories=[], scene="download", check_availability=False).scale, 1.5)

        # Custom 4x override, skip action, and missing-weight fallback
        cfg = SrRuleConfig(
            dim_mode="min",
            scale_tiers=[SrScaleTier(900, 4.0), SrScaleTier(4000, 2.0)],
            tag_rules=[
                SrTagRule(name="动图跳过", tags=["gif"], action="skip"),
                SrTagRule(name="全彩", tags=["全彩"], action="sr", model_2x=DEFAULT_COLOR_MODEL, model_4x="MODEL_ILLUSTRATIONJANAI_V1_ESRGAN_UP4X"),
                SrTagRule(name="默认", tags=[], action="sr", model_2x=DEFAULT_FALLBACK_MODEL, is_default=True),
            ],
        )
        self.assertFalse(SrRuleEngine.Evaluate(600, 800, tags=["GIF"], config_obj=cfg, check_availability=False).should_sr)
        self.assertEqual(SrRuleEngine.Evaluate(600, 800, categories=["全彩"], config_obj=cfg, check_availability=False).model_name, "MODEL_ILLUSTRATIONJANAI_V1_ESRGAN_UP4X")

        with patch("tools.sr_models.SrModelManager.ValidateModelForRun", side_effect=lambda n, tta=False: (9, "") if n == DEFAULT_FALLBACK_MODEL else (0, "missing")):
            fb = SrRuleEngine.Evaluate(600, 800, categories=["全彩"], config_obj=cfg, check_availability=True)
            self.assertTrue(fb.should_sr and fb.fallback_used and fb.model_name == DEFAULT_FALLBACK_MODEL)

        with patch("tools.sr_models.SrModelManager.ValidateModelForRun", side_effect=lambda n, tta=False: (27, "") if n == LEGACY_EMERGENCY_FALLBACK_MODEL else (0, "missing")):
            fb2 = SrRuleEngine.Evaluate(600, 800, categories=["全彩"], config_obj=cfg, check_availability=True)
            self.assertTrue(fb2.should_sr and fb2.fallback_used and fb2.model_name == LEGACY_EMERGENCY_FALLBACK_MODEL)

        # Upgraded modern default models (no JaNai Auto)
        self.assertEqual(DEFAULT_FALLBACK_MODEL, "MODEL_REALCUGAN_PRO_UP2X_CONSERVATIVE")
        self.assertEqual(DEFAULT_DOWN_FALLBACK_MODEL, "MODEL_REALCUGAN_PRO_UP2X_DENOISE3X")
        self.assertEqual(Setting.CoverLookModelName.defaultV, "MODEL_ILLUSTRATIONJANAI_V3DENOISE_SPAN_S_UP2X")
        self.assertEqual(Setting.BatchSrModelName.defaultV, "MODEL_REALCUGAN_PRO_UP2X_DENOISE3X")

    def test_qsettings_ini_roundtrip_toolutil_routing_and_db_migration(self):
        cfg = SrRuleEngine.DefaultConfig()
        cfg.max_input_dim = 4500
        cfg.tag_rules.insert(0, SrTagRule(name="画集", tags=["CG,合集"], action="skip"))
        with tempfile.TemporaryDirectory() as tmp:
            ini = os.path.join(tmp, "config.ini")
            qs1 = QSettings(ini, QSettings.IniFormat)
            qs1.setValue("Waifu2xSetting/LookSrRules", cfg.to_json())
            qs1.sync()
            raw = SettingValue.GetSettingV(QSettings(ini, QSettings.IniFormat).value("Waifu2xSetting/LookSrRules", ""), "")
            restored = SrRuleEngine.Deserialize(raw)
            self.assertEqual((restored.max_input_dim, restored.tag_rules[0].name, restored.tag_rules[0].action), (4500, "画集", "skip"))

            # DownloadDb schema migration for categories & tags
            db_path = os.path.join(tmp, "download.db")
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
                it = DownloadItem()
                it.bookId, it.title, it.epsIds, it.categories, it.tags = "bk1", "T", [0], ["全彩"], ["写真"]
                db.AddDownloadDB(it)
                loaded = db.LoadDownload()["bk1"]
                self.assertEqual((loaded.categories, loaded.tags), (["全彩"], ["写真"]))
            finally:
                db.Close()

        with patch.object(config, "CanWaifu2x", True), \
             patch("tools.sr_models.SrModelManager.ValidateModelForRun", return_value=(129, "")), \
             patch("tools.sr_models.SrModelManager.ResolveModelIndex", return_value=129):
            look_m = ToolUtil.GetLookScaleModel(["全彩"], 800, 1200, "webp")
            self.assertEqual((look_m.get("scale"), look_m.get("format"), look_m.get("quality")), (4.0, "jpg", 92))
            self.assertEqual(ToolUtil.GetLookScaleModel(["全彩"], 2000, 4001, "jpg"), {})
            self.assertEqual(ToolUtil.GetLookScaleModel(["全彩"], 4200, 5000, "jpg"), {})
            self.assertTrue(ToolUtil.GetDownloadScaleModel(4200, 5000, "jpg", categories=["全彩"]).get("skip_sr"))
            ov = ToolUtil.GetLookScaleModel(["全彩"], 800, 1200, "webp", manualOverride={"model_name": DEFAULT_FALLBACK_MODEL, "scale": 2.5})
            self.assertEqual((ov.get("model_name"), ov.get("scale"), ov.get("format"), ov.get("quality")), (DEFAULT_FALLBACK_MODEL, 2.5, "jpg", 92))
            cover_ok = ToolUtil.GetCoverScaleModel(2.0, "jpg")
            self.assertEqual((cover_ok.get("model_name"), cover_ok.get("scale")), (Setting.CoverLookModelName.defaultV, 2.0))

        with patch.object(config, "CanWaifu2x", True), \
             patch("tools.sr_models.SrModelManager.ValidateModelForRun", side_effect=lambda n, tta=False: (41, "") if n == DEFAULT_FALLBACK_MODEL else (0, "missing")), \
             patch("tools.sr_models.SrModelManager.ResolveModelIndex", side_effect=lambda n, tta=False: 41 if n == DEFAULT_FALLBACK_MODEL else 129):
            cover_fb = ToolUtil.GetCoverScaleModel(2.0, "jpg")
            self.assertEqual((cover_fb.get("model_name"), cover_fb.get("model"), cover_fb.get("scale")), (DEFAULT_FALLBACK_MODEL, 41, 2.0))

    def test_sr_rule_dialog_setting_view_and_read_tool_visibility(self):
        parent = QWidget()
        self.addCleanup(parent.deleteLater)
        dlg = SettingSrRuleView(parent, scene="look")
        self.addCleanup(dlg.deleteLater)
        saved = []
        dlg.RulesSaved.connect(saved.append)
        self.assertEqual((dlg.tierTable.rowCount(), dlg.ruleTable.rowCount(), dlg.maxInputDimSpin.value(), dlg.outputFormatBox.currentData()), (2, 3, 4000, "jpg"))
        self.assertFalse(dlg.outputFormatBox.isHidden())
        dlg.outputFormatBox.setCurrentIndex(dlg.outputFormatBox.findData("png"))
        self.assertEqual(dlg.CollectConfig().output_format, "png")
        dlg._AddTagRuleRow()
        self.assertEqual(dlg.ruleTable.rowCount(), 4)
        dlg.ruleTable.selectRow(3)
        dlg._DeleteSelectedRuleRow()  # Default fallback row cannot be deleted
        self.assertEqual(dlg.ruleTable.rowCount(), 4)
        dlg.maxInputDimSpin.setValue(4096)
        self.assertEqual(dlg.CollectConfig().max_input_dim, 4096)
        dlg._ResetToDefault()
        self.assertEqual((dlg.maxInputDimSpin.value(), dlg.outputFormatBox.currentData()), (4000, "jpg"))
        dlg._OnSave()
        self.assertEqual(saved, ["look"])

        dlg_down = SettingSrRuleView(parent, scene="download")
        self.addCleanup(dlg_down.deleteLater)
        self.assertEqual((dlg_down.maxInputDimSpin.value(), dlg_down.CollectConfig().output_format), (0, ""))
        self.assertTrue(dlg_down.outputFormatBox.isHidden())

        sv = SettingView()
        self.addCleanup(sv.deleteLater)
        sv.InitSetting()
        self.assertTrue(sv.editReadRulesButton.isEnabled() and sv.editDownRulesButton.isEnabled())
        for removed in ("readUseRulesCheck", "downUseRulesCheck", "lookMaxBox", "readModelName", "readScale", "downModelName", "downScale"):
            self.assertFalse(hasattr(sv, removed))
        for kept in ("readCheckBox", "downAuto", "coverModelName", "coverScale", "coverMaxBox"):
            self.assertTrue(hasattr(sv, kept))

        frame = QWidget()
        frame.resize(400, 800)
        self.addCleanup(frame.deleteLater)
        tool = ReadNewTool(frame)
        self.addCleanup(tool.deleteLater)
        frame.show()
        tool.show()
        self.app.processEvents()
        self.assertTrue(tool.srRuleButton.isVisible() and tool.waifu2xActualModel.isVisible())
        self.assertFalse(tool.scaleBox.isVisible() or tool.modelNameButton.isVisible())

    def test_task_cache_clears_book_and_waifu_mem_entries_and_formats_model_key(self):
        from task.task_cache import TaskCache

        cache = TaskCache()
        saved_mem = dict(cache.memeryCache)
        self.addCleanup(lambda: (cache.memeryCache.clear(), cache.memeryCache.update(saved_mem)))
        cache.memeryCache.clear()

        cache.memeryCache["k_img"] = SimpleNamespace(bookId="b123", path="book/b123/1/001.jpg", data=b"1", size=1)
        cache.memeryCache["k_sr"] = SimpleNamespace(bookId="", path="waifu2x/book/b123/1/001.jpg", data=b"2", size=1)
        cache.memeryCache["k_cov"] = SimpleNamespace(bookId="b123", path="cover/b123.jpg", data=b"3", size=1)
        cache.memeryCache["k_other"] = SimpleNamespace(bookId="b999", path="book/b999/1/001.jpg", data=b"4", size=1)

        self.assertTrue(cache.HasMemData("b123"))
        cache.ClearMemData("b123")
        self.assertFalse(cache.HasMemData("b123"))
        self.assertNotIn("k_img", cache.memeryCache)
        self.assertNotIn("k_sr", cache.memeryCache)
        self.assertIn("k_cov", cache.memeryCache)
        self.assertIn("k_other", cache.memeryCache)

        self.assertTrue(cache.HasMemData("b123", includeCover=True))
        cache.ClearMemData("b123", includeCover=True)
        self.assertNotIn("k_cov", cache.memeryCache)

        self.assertTrue(cache.GetModelCachePath("p", {"model": 1, "scale": 2, "format": "jpg"}).endswith("/fmt/jpg"))
        self.assertNotIn("/fmt/", cache.GetModelCachePath("p", {"model": 1, "scale": 2}))


if __name__ == "__main__":
    unittest.main()
