import copy
import os
from pathlib import Path
import sys
import tempfile
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt, QUrl
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication, QWidget

from config import config
from config.setting import Setting, SettingValue
from task.qt_task import TaskBase
from task.task_waifu2x import QConvertTask, TaskWaifu2x
from tools.sr_models import AUTO_ROUTER_DEPS, BUILTIN_MODELS, SrModelManager
from tools.status import Status
from tools.tool import ToolUtil
from view.setting.setting_sr_select_view import SettingSrSelectView


class SrModelsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.saved_settings = []
        for name in dir(Setting):
            item = getattr(Setting, name)
            if isinstance(item, SettingValue):
                self.saved_settings.append((item, copy.deepcopy(item.__dict__)))
                item.InitValue(copy.deepcopy(item.defaultV), name)
        self.addCleanup(self._restore_settings)
        self.saved_config = (config.CanWaifu2x, config.Encode, config.SrModelPath)
        self.addCleanup(self._restore_config)

    def _restore_settings(self):
        for item, state in self.saved_settings:
            item.__dict__.clear()
            item.__dict__.update(state)

    def _restore_config(self):
        config.CanWaifu2x, config.Encode, config.SrModelPath = self.saved_config

    def test_builtin_catalog_matches_installed_sr_vulkan_if_present(self):
        self.assertEqual(93, len(BUILTIN_MODELS))
        try:
            from sr_vulkan import sr_vulkan as sr
        except ModuleNotFoundError:
            self.skipTest("sr_vulkan not installed in this environment")
        if not hasattr(sr, "getModelList"):
            self.skipTest("older sr_vulkan without getModelList")

        live = sr.getModelList()
        live_names = {"MODEL_" + m["name"] for m in live}
        our_names = {m.enum_name for m in BUILTIN_MODELS}
        self.assertEqual(live_names, our_names)

        with patch.object(config, "CanWaifu2x", True):
            for entry in live:
                enum_name = "MODEL_" + entry["name"]
                self.assertEqual(entry["index"], SrModelManager.ResolveModelIndex(enum_name, tta=False))
                self.assertEqual(entry["ttaIndex"], SrModelManager.ResolveModelIndex(enum_name, tta=True))
                self.assertEqual(entry["ttaIndex"], SrModelManager.ResolveModelIndex(enum_name + "_TTA", tta=False))
                self.assertNotEqual("", ToolUtil.GetShowModelName(enum_name))
                self.assertNotEqual(enum_name, ToolUtil.GetShowModelName(enum_name))

    def test_apply_model_path_calls_set_model_path(self):
        native = SimpleNamespace(setModelPath=Mock(return_value=0))
        fake_mod = ModuleType("sr_vulkan")
        fake_mod.sr_vulkan = native

        with patch.object(config, "CanWaifu2x", True), \
             patch.dict(sys.modules, {"sr_vulkan": fake_mod}), \
             patch.object(Setting, "SaveSettingV"):
            Setting.Waifu2xModelPath.SetValue(r"D:\custom\models")
            ok, effective = SrModelManager.ApplyModelPath()
            self.assertTrue(ok)
            self.assertEqual(os.path.normpath(r"D:\custom\models"), effective)
            self.assertEqual(effective, config.SrModelPath)
            native.setModelPath.assert_called_once_with(effective)

            native.setModelPath.reset_mock()
            ok2, effective2 = SrModelManager.ApplyModelPath("")
            self.assertTrue(ok2)
            self.assertEqual("", effective2)
            native.setModelPath.assert_called_once_with()

    def test_file_availability_and_auto_router_dependencies(self):
        with tempfile.TemporaryDirectory() as tmp:
            # 1. 空目录 -> 所有模型均不可用
            self.assertFalse(SrModelManager.IsModelFilesAvailable("MODEL_WAIFU2X_CUNET_UP2X", base_dir=tmp))
            self.assertFalse(SrModelManager.IsModelFilesAvailable("MODEL_JANAI_AUTO_ESRGAN_UP2X", base_dir=tmp))

            # 2. 创建单个模型文件 -> 该模型可用
            cunet_meta = SrModelManager.GetModelMeta("MODEL_WAIFU2X_CUNET_UP2X")
            cunet_dir = Path(tmp) / cunet_meta.model_dir
            cunet_dir.mkdir(parents=True, exist_ok=True)
            (cunet_dir / (cunet_meta.file_name + ".param")).write_text("p", encoding="utf-8")
            (cunet_dir / (cunet_meta.file_name + ".bin")).write_bytes(b"b")
            self.assertTrue(SrModelManager.IsModelFilesAvailable("MODEL_WAIFU2X_CUNET_UP2X", base_dir=tmp))

            # 3. 补全 JANAI_AUTO_ESRGAN_UP2X 依赖的所有子模型 -> 两个自动路由器就绪
            for dep in AUTO_ROUTER_DEPS["MODEL_JANAI_AUTO_ESRGAN_UP2X"]:
                dep_meta = SrModelManager.GetModelMeta(dep)
                dep_dir = Path(tmp) / dep_meta.model_dir
                dep_dir.mkdir(parents=True, exist_ok=True)
                (dep_dir / (dep_meta.file_name + ".param")).write_text("p", encoding="utf-8")
                (dep_dir / (dep_meta.file_name + ".bin")).write_bytes(b"b")
            self.assertTrue(SrModelManager.IsModelFilesAvailable("MODEL_MANGAJANAI_AUTO_UP2X", base_dir=tmp))
            self.assertTrue(SrModelManager.IsModelFilesAvailable("MODEL_JANAI_AUTO_ESRGAN_UP2X", base_dir=tmp))
            self.assertFalse(SrModelManager.IsModelFilesAvailable("MODEL_JANAI_AUTO_ESRGAN_UP4X", base_dir=tmp))

    def test_validate_model_for_run_checks_cpu_and_weights(self):
        native = SimpleNamespace(
            MODEL_WAIFU2X_CUNET_UP2X=9,
            MODEL_JANAI_AUTO_ESRGAN_UP2X=177,
            MODEL_JANAI_AUTO_ESRGAN_UP2X_TTA=178,
        )
        fake_mod = ModuleType("sr_vulkan")
        fake_mod.sr_vulkan = native

        with tempfile.TemporaryDirectory() as tmp, \
             patch.object(config, "CanWaifu2x", True), \
             patch.object(config, "Encode", -1), \
             patch.dict(sys.modules, {"sr_vulkan": fake_mod}), \
             patch.object(Setting, "SaveSettingV"):
            Setting.Waifu2xModelPath.SetValue(tmp)
            # GPU-only model in CPU mode
            idx, err = SrModelManager.ValidateModelForRun("MODEL_JANAI_AUTO_ESRGAN_UP2X")
            self.assertEqual(0, idx)
            self.assertIn("GPU", err)

            # CPU-capable model missing weights
            idx2, err2 = SrModelManager.ValidateModelForRun("MODEL_WAIFU2X_CUNET_UP2X")
            self.assertEqual(0, idx2)
            self.assertIn("权重文件", err2)

            # Create weights -> passes in CPU mode
            cunet_meta = SrModelManager.GetModelMeta("MODEL_WAIFU2X_CUNET_UP2X")
            cunet_dir = Path(tmp) / cunet_meta.model_dir
            cunet_dir.mkdir(parents=True, exist_ok=True)
            (cunet_dir / (cunet_meta.file_name + ".param")).write_text("p", encoding="utf-8")
            (cunet_dir / (cunet_meta.file_name + ".bin")).write_bytes(b"b")
            idx3, err3 = SrModelManager.ValidateModelForRun("MODEL_WAIFU2X_CUNET_UP2X")
            self.assertEqual(9, idx3)
            self.assertEqual("", err3)

    def test_sr_select_dialog_filters_and_emits_exact_enum(self):
        parent = QWidget()
        parent.resize(1100, 760)
        self.addCleanup(parent.deleteLater)

        with tempfile.TemporaryDirectory() as tmp, patch.object(Setting, "SaveSettingV"):
            # 只放一个新模型文件
            meta = SrModelManager.GetModelMeta("MODEL_ILLUSTRATIONJANAI_V3DETAIL_SPAN_S_UP2X")
            d = Path(tmp) / meta.model_dir
            d.mkdir(parents=True, exist_ok=True)
            (d / (meta.file_name + ".param")).write_text("p", encoding="utf-8")
            (d / (meta.file_name + ".bin")).write_bytes(b"b")
            Setting.Waifu2xModelPath.SetValue(tmp)

            dlg = SettingSrSelectView(parent, curModelName="MODEL_WAIFU2X_CUNET_UP2X")
            self.addCleanup(dlg.deleteLater)
            self.assertGreaterEqual(dlg.tableWidget.rowCount(), 93)
            self.assertEqual(8, dlg.tableWidget.columnCount())

            # 验证所有模型都有严格 2 个字的极简标签，且默认按推荐排在前面
            for m in BUILTIN_MODELS:
                self.assertEqual(2, len(m.short_tag), f"short_tag should be 2 chars: {m.enum_name}={m.short_tag}")

            seen_non_rec = False
            for r in range(dlg.tableWidget.rowCount()):
                tag_text = dlg.tableWidget.item(r, dlg.COL_TAG).text()
                self.assertEqual(2, len(tag_text))
                enum_name = dlg.tableWidget.item(r, dlg.COL_NAME).data(dlg.ROLE_ENUM_NAME)
                meta_r = SrModelManager.GetModelMeta(enum_name)
                if meta_r is not None:
                    if not meta_r.recommended:
                        seen_non_rec = True
                    else:
                        self.assertFalse(seen_non_rec, f"recommended model {enum_name} appeared after non-recommended")

            # 验证排序后仍然精准选中 curModelName，且只有选中行展开换行显示适用说明
            selected_rows = {idx.row() for idx in dlg.tableWidget.selectedIndexes()}
            self.assertEqual(1, len(selected_rows))
            sel_row = next(iter(selected_rows))
            self.assertEqual(
                "MODEL_WAIFU2X_CUNET_UP2X",
                dlg.tableWidget.item(sel_row, dlg.COL_NAME).data(dlg.ROLE_ENUM_NAME),
            )
            self.assertGreaterEqual(dlg.tableWidget.columnWidth(dlg.COL_TAG), 76)
            self.assertGreaterEqual(dlg.tableWidget.columnWidth(dlg.COL_SCALE), 76)
            dlg.tableWidget.setColumnWidth(dlg.COL_DESC, 200)
            dlg.tableWidget.selectRow(0)
            dlg._UpdateSelectedRowHeight()
            self.assertGreater(dlg.tableWidget.rowHeight(0), dlg.DEFAULT_ROW_HEIGHT)
            self.assertEqual(dlg.DEFAULT_ROW_HEIGHT, dlg.tableWidget.rowHeight(1))
            dlg.tableWidget.selectRow(1)
            dlg._UpdateSelectedRowHeight()
            self.assertEqual(dlg.DEFAULT_ROW_HEIGHT, dlg.tableWidget.rowHeight(0))
            self.assertGreater(dlg.tableWidget.rowHeight(1), dlg.DEFAULT_ROW_HEIGHT)

            # 验证仅本地可用过滤后只剩 1 个模型
            dlg.onlyAvailableCheck.setChecked(True)
            visible_rows = [r for r in range(dlg.tableWidget.rowCount()) if not dlg.tableWidget.isRowHidden(r)]
            self.assertEqual(1, len(visible_rows))
            row = visible_rows[0]

            emitted = []
            dlg.Close.connect(emitted.append)
            dlg.tableWidget.selectRow(row)
            dlg._ClickButton()
            self.assertEqual(["MODEL_ILLUSTRATIONJANAI_V3DETAIL_SPAN_S_UP2X"], emitted)

    def test_task_waifu2x_run_load2_returns_model_index(self):
        manager = object.__new__(TaskWaifu2x)
        TaskBase.__init__(manager)
        manager.taskObj = SimpleNamespace(convertBack=SimpleNamespace(emit=Mock()))

        ok_task = QConvertTask()
        ok_id = manager._RegisterTask(ok_task, "t1")
        err_task = QConvertTask()
        err_id = manager._RegisterTask(err_task, "t2")

        load2_results = [
            {"data": b"out-bytes", "format": "png", "backId": ok_id, "tick": 0.42, "modelIndex": 131, "error": ""},
            {"data": None, "format": "", "backId": err_id, "tick": 0.1, "modelIndex": 177, "error": "model file not found"},
            None,
        ]
        native = SimpleNamespace(load2=Mock(side_effect=load2_results), getLastError=Mock(return_value=""))
        fake_mod = ModuleType("sr_vulkan")
        fake_mod.sr_vulkan = native

        with patch.object(config, "CanWaifu2x", True), patch.dict(sys.modules, {"sr_vulkan": fake_mod}):
            manager.RunLoad2()

        self.assertEqual(b"out-bytes", ok_task.saveData)
        self.assertEqual(Status.Ok, ok_task.status)
        self.assertEqual(131, ok_task.modelIndex)
        self.assertEqual(Status.FileFormatError, err_task.status)
        self.assertEqual("model file not found", err_task.errorMsg)

        cb_calls = []
        ok_task.callBack = lambda data, st, bp, tick, model_index=0: cb_calls.append((data, st, bp, tick, model_index))
        manager.HandlerTask(ok_id)
        self.assertEqual([(b"out-bytes", Status.Ok, None, 0.42, 131)], cb_calls)

        cb2_calls = []
        err_task.callBack2 = lambda fdata, st, bp, tick, model_index=0: cb2_calls.append((fdata.data, st, bp, tick, model_index))
        manager.HandlerTask(err_id)
        self.assertEqual([(None, Status.FileFormatError, None, 0.1, 177)], cb2_calls)

    def test_set_model_button_text_elides_long_name_and_keeps_enum_tooltip(self):
        from PySide6.QtWidgets import QPushButton
        btn = QPushButton()
        btn.resize(140, 32)
        self.addCleanup(btn.deleteLater)
        long_model = "MODEL_ANIMEJANAI_HD_V3SHARP1_SUPERULTRACOMPACT_UP2X"
        SrModelManager.SetModelButtonText(btn, long_model)
        self.assertEqual(long_model, btn.toolTip())
        self.assertLessEqual(btn.fontMetrics().horizontalAdvance(btn.text()), 140)
        self.assertTrue(btn.text().endswith("…") or btn.text().endswith("..."))

    def test_waifu2x_tool_view_history_compare_switch_and_clear(self):
        from view.tool.waifu2x_tool_view import Waifu2xToolView

        def _make_png(w, h, color):
            img = QImage(w, h, QImage.Format_RGB888)
            img.fill(QColor(*color))
            ba = QByteArray()
            buf = QBuffer(ba)
            buf.open(QIODevice.WriteOnly)
            img.save(buf, "PNG")
            buf.close()
            return bytes(ba.data())

        orig_bytes = _make_png(40, 40, (200, 40, 40))
        sr_a_bytes = _make_png(80, 80, (40, 200, 40))
        sr_b_bytes = _make_png(160, 160, (40, 40, 200))

        view = Waifu2xToolView()
        view.resize(1000, 700)
        self.addCleanup(view.deleteLater)
        self.assertFalse(view.historyCard.isVisible())

        # 1. 加载原图 -> 记录原图历史并显示历史栏
        self.assertTrue(view.LoadPictureData(orig_bytes))
        self.assertEqual(1, len(view._history))
        self.assertEqual(1, view.historyList.count())
        self.assertEqual(orig_bytes, view._GetActiveImageData())
        self.assertFalse(view.checkBox.isChecked())

        # 2. 模拟两次不同模型超分结果 -> 均保存在历史中且自动切到最新结果
        view.scaleCnt = 5  # 模拟已放大看细节
        view._pendingConvertMeta = {
            "source_id": view._curSourceId,
            "source_data": orig_bytes,
            "model_name": "MODEL_JANAI_AUTO_ESRGAN_UP2X",
            "param_summary": "2.0x",
        }
        view.AddConvertBack(sr_a_bytes, Status.Ok, None, 0.35)
        self.assertEqual(2, len(view._history))
        self.assertEqual(sr_a_bytes, view._GetActiveImageData())
        self.assertTrue(view.checkBox.isChecked())
        self.assertEqual(5, view.scaleCnt)

        view._pendingConvertMeta = {
            "source_id": view._curSourceId,
            "source_data": orig_bytes,
            "model_name": "MODEL_ILLUSTRATIONJANAI_V3DETAIL_SPAN_S_UP2X",
            "param_summary": "2.0x",
        }
        view.AddConvertBack(sr_b_bytes, Status.Ok, None, 0.12)
        self.assertEqual(3, len(view._history))
        self.assertEqual(sr_b_bytes, view._GetActiveImageData())
        self.assertEqual("0.12s", view.tickLabel.text())

        # 3. 切换回模型 A 对比 -> 保持缩放倍数并更新当前显示数据与耗时
        entry_a = view._history[1]
        view._SelectHistoryEntry(entry_a.entry_id, preserve_view=True)
        self.assertEqual(sr_a_bytes, view._GetActiveImageData())
        self.assertEqual("0.35s", view.tickLabel.text())
        self.assertEqual(5, view.scaleCnt)

        # 3.1 焦点在 historyList 上按左右方向键每次只切换 1 张（不跳 2 张）
        from PySide6.QtTest import QTest
        view.show()
        self.app.processEvents()
        view.historyList.setFocus()
        self.app.processEvents()
        QTest.keyClick(view.historyList, Qt.Key_Right)
        self.assertEqual(sr_b_bytes, view._GetActiveImageData())
        QTest.keyClick(view.historyList, Qt.Key_Left)
        self.assertEqual(sr_a_bytes, view._GetActiveImageData())
        QTest.keyClick(view.historyList, Qt.Key_Left)
        self.assertEqual(orig_bytes, view._GetActiveImageData())
        QTest.keyClick(view.historyList, Qt.Key_Right)
        self.assertEqual(sr_a_bytes, view._GetActiveImageData())

        # 4. 取消勾选“显示超分”切回原图，再勾选切回上次查看的模型 A
        view.checkBox.setChecked(False)
        view.SwithPicture()
        self.assertEqual(orig_bytes, view._GetActiveImageData())
        view.checkBox.setChecked(True)
        view.SwithPicture()
        self.assertEqual(sr_a_bytes, view._GetActiveImageData())

        # 5. 删除单个历史项 -> 自动切换至相邻项
        view.RemoveHistoryEntry(entry_a.entry_id)
        self.assertEqual(2, len(view._history))
        self.assertEqual(sr_b_bytes, view._GetActiveImageData())

        # 6. 清空历史 -> 仅保留当前原图
        view.ClearHistory()
        self.assertEqual(1, len(view._history))
        self.assertEqual(orig_bytes, view._GetActiveImageData())
        self.assertFalse(view.checkBox.isChecked())

    def test_multi_select_models_dialog_and_sequential_queue(self):
        from view.tool.waifu2x_tool_view import Waifu2xToolView

        parent = QWidget()
        parent.resize(1100, 760)
        self.addCleanup(parent.deleteLater)

        # 1. 多选弹窗可勾选多个模型并通过 CloseMulti 返回列表
        dlg = SettingSrSelectView(
            parent,
            curModelName="MODEL_JANAI_AUTO_ESRGAN_UP2X",
            multiSelect=True,
            selectedModels=["MODEL_JANAI_AUTO_ESRGAN_UP2X", "MODEL_WAIFU2X_CUNET_UP2X"],
        )
        self.addCleanup(dlg.deleteLater)
        checked = dlg.GetCheckedModels()
        self.assertEqual(2, len(checked))
        self.assertIn("MODEL_JANAI_AUTO_ESRGAN_UP2X", checked)
        self.assertIn("MODEL_WAIFU2X_CUNET_UP2X", checked)

        # 双击未勾选行将其加入勾选列表
        target_row = next(
            r for r in range(dlg.tableWidget.rowCount())
            if dlg.tableWidget.item(r, dlg.COL_NAME).data(dlg.ROLE_ENUM_NAME)
            == "MODEL_ILLUSTRATIONJANAI_V3DETAIL_SPAN_S_UP2X"
        )
        dlg._OnDoubleClick(target_row, 0)
        emitted_multi = []
        dlg.CloseMulti.connect(emitted_multi.append)
        dlg._ClickButton()
        self.assertEqual(1, len(emitted_multi))
        self.assertEqual(3, len(emitted_multi[0]))
        self.assertIn("MODEL_ILLUSTRATIONJANAI_V3DETAIL_SPAN_S_UP2X", emitted_multi[0])

        # 2. Waifu2xToolView 选择多模型后点击转换依次入队并全部写入对比历史
        def _make_png(w, h, color):
            img = QImage(w, h, QImage.Format_RGB888)
            img.fill(QColor(*color))
            ba = QByteArray()
            buf = QBuffer(ba)
            buf.open(QIODevice.WriteOnly)
            img.save(buf, "PNG")
            buf.close()
            return bytes(ba.data())

        orig_bytes = _make_png(32, 32, (120, 120, 120))
        out1 = _make_png(64, 64, (200, 100, 100))
        out2 = _make_png(64, 64, (100, 200, 100))
        out3 = _make_png(64, 64, (100, 100, 200))

        view = Waifu2xToolView()
        self.addCleanup(view.deleteLater)
        view.LoadPictureData(orig_bytes)
        view.OpenSrSelectMultiBack(emitted_multi[0])
        self.assertEqual("已选 3 个模型", view.modelName.text())

        dispatched = []
        fake_outputs = [out1, out2, out3]

        def _fake_add_task(path, data, model, callback, **kwargs):
            dispatched.append(model["model_name"])
            out_data = fake_outputs[len(dispatched) - 1]
            # 模拟第一个自动路由模型返回实际子模型索引 131 (MANGAJANAI_1200P_V1_ESRGAN_UP2X)
            routed_idx = 131 if model["model_name"] == "MODEL_JANAI_AUTO_ESRGAN_UP2X" else model["model"]
            callback(out_data, Status.Ok, None, 0.1 * len(dispatched), routed_idx)

        fake_sr = SimpleNamespace(
            getModelName=lambda idx: {
                131: "MANGAJANAI_1200P_V1_ESRGAN_UP2X",
                9: "WAIFU2X_CUNET_UP2X",
                129: "ILLUSTRATIONJANAI_V3DETAIL_SPAN_S_UP2X",
            }.get(idx)
        )
        fake_sr_mod = ModuleType("sr_vulkan")
        fake_sr_mod.sr_vulkan = fake_sr

        idx_map = {
            "MODEL_JANAI_AUTO_ESRGAN_UP2X": 177,
            "MODEL_WAIFU2X_CUNET_UP2X": 9,
            "MODEL_ILLUSTRATIONJANAI_V3DETAIL_SPAN_S_UP2X": 129,
        }
        with patch.object(config, "CanWaifu2x", True), \
             patch.dict(sys.modules, {"sr_vulkan": fake_sr_mod}), \
             patch("tools.sr_models.SrModelManager.ValidateModelForRun", side_effect=lambda name, tta=False: (idx_map[name], "")), \
             patch.object(view, "AddConvertTask", side_effect=_fake_add_task):
            view.StartWaifu2x()

        self.assertEqual(emitted_multi[0], dispatched)
        self.assertEqual(4, len(view._history))  # 原图 + 3 个模型结果
        self.assertFalse(view._isConverting)
        self.assertTrue(view.modelName.isEnabled())
        self.assertEqual(out3, view._GetActiveImageData())
        last_expected_disp = SrModelManager.GetDisplayName(dispatched[-1])
        self.assertEqual(last_expected_disp, view.srModelLabel.text())

        # 切换到自动路由模型记录 -> 图片信息中同时展示实际执行的子模型名与路由来源
        auto_entry = next(e for e in view._history if e.model_name == "MODEL_JANAI_AUTO_ESRGAN_UP2X")
        view._SelectHistoryEntry(auto_entry.entry_id, preserve_view=True)
        self.assertEqual("MangaJaNai 1200p 2x (JaNai Auto 2x)", view.srModelLabel.text())

        # 切回原图 -> 超分模型显示 "-"
        orig_entry = next(e for e in view._history if e.is_original)
        view._SelectHistoryEntry(orig_entry.entry_id, preserve_view=True)
        self.assertEqual("-", view.srModelLabel.text())

    def test_waifu2x_tool_view_preserves_drag_position_on_compare_switch(self):
        from PySide6.QtCore import QPointF
        from PySide6.QtTest import QTest
        from view.tool.waifu2x_tool_view import Waifu2xToolView

        def _make_png(w, h, color):
            img = QImage(w, h, QImage.Format_RGB888)
            img.fill(QColor(*color))
            ba = QByteArray()
            buf = QBuffer(ba)
            buf.open(QIODevice.WriteOnly)
            img.save(buf, "PNG")
            buf.close()
            return bytes(ba.data())

        orig_bytes = _make_png(200, 200, (180, 60, 60))
        sr_a_bytes = _make_png(400, 400, (60, 180, 60))
        sr_b_bytes = _make_png(800, 800, (60, 60, 180))
        other_bytes = _make_png(120, 200, (90, 90, 90))

        view = Waifu2xToolView()
        view.resize(1000, 700)
        self.addCleanup(view.deleteLater)
        view.show()
        self.app.processEvents()

        self.assertTrue(view.LoadPictureData(orig_bytes))
        self.app.processEvents()

        # 放大并拖动图片到自定义偏移位置
        for _ in range(8):
            view.zoomIn()
        self.app.processEvents()
        dragged_pos = QPointF(-240.0, -180.0)
        view.graphicsItem.setPos(dragged_pos)

        # 超分结果返回并切换展示 -> 不重置拖动位置
        view._pendingConvertMeta = {
            "source_id": view._curSourceId,
            "source_data": orig_bytes,
            "model_name": "MODEL_WAIFU2X_CUNET_UP2X",
            "param_summary": "2.0x",
        }
        view.AddConvertBack(sr_a_bytes, Status.Ok, None, 0.2)
        self.assertAlmostEqual(dragged_pos.x(), view.graphicsItem.pos().x(), places=3)
        self.assertAlmostEqual(dragged_pos.y(), view.graphicsItem.pos().y(), places=3)

        view._pendingConvertMeta = {
            "source_id": view._curSourceId,
            "source_data": orig_bytes,
            "model_name": "MODEL_JANAI_AUTO_ESRGAN_UP2X",
            "param_summary": "4.0x",
        }
        view.AddConvertBack(sr_b_bytes, Status.Ok, None, 0.4)
        self.assertAlmostEqual(dragged_pos.x(), view.graphicsItem.pos().x(), places=3)
        self.assertAlmostEqual(dragged_pos.y(), view.graphicsItem.pos().y(), places=3)

        # 通过方向键、点击历史项、切换“显示超分”对比时均保持位置
        view.historyList.setFocus()
        self.app.processEvents()
        QTest.keyClick(view.historyList, Qt.Key_Left)
        self.assertEqual(sr_a_bytes, view._GetActiveImageData())
        self.assertAlmostEqual(dragged_pos.x(), view.graphicsItem.pos().x(), places=3)
        self.assertAlmostEqual(dragged_pos.y(), view.graphicsItem.pos().y(), places=3)

        view.checkBox.setChecked(False)
        view.SwithPicture()
        self.assertEqual(orig_bytes, view._GetActiveImageData())
        self.assertAlmostEqual(dragged_pos.x(), view.graphicsItem.pos().x(), places=3)
        self.assertAlmostEqual(dragged_pos.y(), view.graphicsItem.pos().y(), places=3)

        # 继续放大时保持当前视口中心对应的图像相对坐标，而不是跳回左上角 (0, 0)
        vp = view.graphicsView.viewport()
        hbar = view.graphicsView.horizontalScrollBar()
        vbar = view.graphicsView.verticalScrollBar()
        rect_before = view.graphicsItem.boundingRect()
        u_before = (hbar.value() + vp.width() / 2.0 - view.graphicsItem.pos().x()) / rect_before.width()
        v_before = (vbar.value() + vp.height() / 2.0 - view.graphicsItem.pos().y()) / rect_before.height()
        view.zoomIn()
        rect_after = view.graphicsItem.boundingRect()
        u_after = (hbar.value() + vp.width() / 2.0 - view.graphicsItem.pos().x()) / rect_after.width()
        v_after = (vbar.value() + vp.height() / 2.0 - view.graphicsItem.pos().y()) / rect_after.height()
        self.assertAlmostEqual(u_before, u_after, places=3)
        self.assertAlmostEqual(v_before, v_after, places=3)

        # 加载一张全新图片时应重置缩放与位置
        self.assertTrue(view.LoadPictureData(other_bytes))
        self.assertEqual(0, view.scaleCnt)
        self.assertGreaterEqual(view.graphicsItem.pos().x(), 0.0)
        self.assertGreaterEqual(view.graphicsItem.pos().y(), 0.0)

    def test_sr_select_dialog_download_button_opens_repo_url(self):
        parent = QWidget()
        parent.resize(1100, 760)
        self.addCleanup(parent.deleteLater)
        dlg = SettingSrSelectView(parent, curModelName="MODEL_WAIFU2X_CUNET_UP2X")
        self.addCleanup(dlg.deleteLater)
        self.assertEqual(config.SrModelDownloadUrl, dlg.downloadModelButton.toolTip())
        with patch("view.setting.setting_sr_select_view.QDesktopServices.openUrl", return_value=True) as open_mock:
            dlg.downloadModelButton.click()
            open_mock.assert_called_once_with(QUrl(config.SrModelDownloadUrl))


if __name__ == "__main__":
    unittest.main()
