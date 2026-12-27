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

from PySide6.QtWidgets import QApplication, QWidget

from config.setting import Setting, SettingValue
from qt_owner import QtOwner
from tools.str import Str
from tools.tool import ToolUtil
from view.download.download_format_widget import DownloadFormatWidget


def _ensure_app():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    Str.Reload()
    return app


def _snapshot_settings():
    snap = {}
    for name in dir(Setting):
        item = getattr(Setting, name)
        if isinstance(item, SettingValue):
            snap[name] = dict(item.__dict__)
    return snap


def _restore_settings(snap):
    for name, state in snap.items():
        item = getattr(Setting, name)
        item.__dict__.clear()
        item.__dict__.update(state)


class DownloadFormatRuleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = _ensure_app()

    def setUp(self):
        self._settingSnap = _snapshot_settings()
        self.addCleanup(_restore_settings, self._settingSnap)
        self.owner = QtOwner()
        self._origAll = dict(self.owner.allFmtRule)
        self._origDown = dict(self.owner.downFmtRule)
        self._origConv = dict(self.owner.convertFmtRule)
        self._origAni = dict(self.owner.aniFmtRule)
        self._origDownLoaded = self.owner._downFmtLoaded
        self._origConvLoaded = self.owner._convertFmtLoaded
        self._origAniLoaded = self.owner._aniFmtLoaded
        self.addCleanup(self._restore_owner_rules)

        self.parent = QWidget()
        self.addCleanup(self.parent.deleteLater)

    def _restore_owner_rules(self):
        self.owner.allFmtRule = self._origAll
        self.owner.downFmtRule = self._origDown
        self.owner.convertFmtRule = self._origConv
        self.owner.aniFmtRule = self._origAni
        self.owner._downFmtLoaded = self._origDownLoaded
        self.owner._convertFmtLoaded = self._origConvLoaded
        self.owner._aniFmtLoaded = self._origAniLoaded

    def _apply_rule_str(self, raw: str):
        Setting.DownloadConvertFmt._value = raw
        Setting.DownloadConvertFmt.setV = raw
        self.owner.UpdateAllFmtRules()

    def test_default_setting_converts_animated_gif_to_webp_only(self):
        self.assertEqual(Setting.DownloadConvertFmt.defaultV, "3,gif,webp")
        self._apply_rule_str(Setting.DownloadConvertFmt.defaultV)

        # 默认规则：动图 gif -> webp（下载和超分均生效）
        self.assertEqual(self.owner.GetDownFmtRule("gif", isAni=True), "webp")
        self.assertEqual(self.owner.GetConvertFmtRule("gif", isAni=True), "webp")
        self.assertEqual(self.owner.GetAniFmtRule("gif"), "webp")

        # 其他动图保持原格式
        self.assertEqual(self.owner.GetDownFmtRule("webp", isAni=True), "webp")
        self.assertEqual(self.owner.GetDownFmtRule("apng", isAni=True), "apng")
        self.assertEqual(self.owner.GetConvertFmtRule("jxl", isAni=True), "jxl")

        # 静图不受默认动图规则影响
        self.assertEqual(self.owner.GetDownFmtRule("jpg", isAni=False), "jpg")
        self.assertEqual(self.owner.GetDownFmtRule("png", isAni=False), "png")
        self.assertEqual(self.owner.GetConvertFmtRule("png", isAni=False), "png")

    def test_static_priority_is_order_independent_and_isolated_from_animation(self):
        # 故意把专属规则写在通用规则前面，验证与顺序无关
        self._apply_rule_str("1,*,webp:0,*,jpg:2,png,jxl:0,png,webp:3,gif,webp")

        # 下载静图：专属通配(webp) > 全部通配(jpg)，全部精确(png->webp) > 专属通配
        self.assertEqual(self.owner.GetDownFmtRule("jpg", isAni=False), "webp")
        self.assertEqual(self.owner.GetDownFmtRule("jpeg", isAni=False), "webp")
        self.assertEqual(self.owner.GetDownFmtRule("png", isAni=False), "webp")

        # 超分静图：专属精确(png->jxl) > 全部精确(png->webp) > 全部通配(*->jpg)
        self.assertEqual(self.owner.GetConvertFmtRule("png", isAni=False), "jxl")
        self.assertEqual(self.owner.GetConvertFmtRule("webp", isAni=False), "jpg")

        # 动图只走动图规则，不受静图通配符 0,*,jpg / 1,*,webp 干扰
        self.assertEqual(self.owner.GetDownFmtRule("gif", isAni=True), "webp")
        self.assertEqual(self.owner.GetConvertFmtRule("gif", isAni=True), "webp")
        self.assertEqual(self.owner.GetDownFmtRule("apng", isAni=True), "apng")
        self.assertEqual(self.owner.GetConvertFmtRule("apng", isAni=True), "apng")

    def test_legacy_exact_animation_fallback_without_wildcard_pollution(self):
        # 旧配置未配置 type=3，但精确指定了 0,gif,webp 和 0,*,webp
        self._apply_rule_str("0,*,webp:0,gif,webp")
        # 精确 gif -> webp 向后兼容
        self.assertEqual(self.owner.GetDownFmtRule("gif", isAni=True), "webp")
        self.assertEqual(self.owner.GetConvertFmtRule("gif", isAni=True), "webp")
        # 静图通配 * 不误伤 apng 动图
        self.assertEqual(self.owner.GetDownFmtRule("apng", isAni=True), "apng")
        self.assertEqual(self.owner.GetConvertFmtRule("apng", isAni=True), "apng")

        # 若旧配置把 gif 指向静图 jpg，动图必须保持原格式
        self._apply_rule_str("0,gif,jpg")
        self.assertEqual(self.owner.GetDownFmtRule("gif", isAni=True), "gif")

    def test_save_download_and_convert_picture_respect_animation_rule(self):
        self._apply_rule_str("0,*,jpg:3,gif,webp")

        with tempfile.TemporaryDirectory() as tmpdir:
            calls = []

            def fake_convert(data, fmt, isAni=False):
                calls.append((fmt, isAni))
                return True, b"converted-" + fmt.encode("ascii")

            with patch.object(ToolUtil, "ConvertPicture", side_effect=fake_convert):
                # 1. 下载动图 gif -> 按动图规则转为 webp
                p_ani = os.path.join(tmpdir, "0001")
                ToolUtil.SaveDownloadPicture(b"GIF89a-raw", p_ani, "gif", isAni=True)
                self.assertTrue(os.path.isfile(p_ani + ".webp"))
                self.assertEqual(calls[-1], ("webp", True))

                # 2. 下载静图 png -> 按全部规则转为 jpg
                p_static = os.path.join(tmpdir, "0002")
                ToolUtil.SaveDownloadPicture(b"PNG-raw", p_static, "png", isAni=False)
                self.assertTrue(os.path.isfile(p_static + ".jpg"))
                self.assertEqual(calls[-1], ("jpg", False))

                # 3. 超分动图 gif -> 按动图规则转为 webp
                p_sr_ani = os.path.join(tmpdir, "0003")
                ToolUtil.SaveConvertPicture(b"GIF89a-sr", p_sr_ani, "gif", isAni=True, rawFormat="gif")
                self.assertTrue(os.path.isfile(p_sr_ani + ".webp"))
                self.assertEqual(calls[-1], ("webp", True))

                # 4. 下载静图 jpeg -> 归一化为 jpg，命中 0,*,jpg 不触发冗余转码
                before = len(calls)
                p_jpeg = os.path.join(tmpdir, "0004")
                ToolUtil.SaveDownloadPicture(b"JPG-raw", p_jpeg, "jpeg", isAni=False)
                self.assertTrue(os.path.isfile(p_jpeg + ".jpg"))
                self.assertEqual(len(calls), before)

    def test_dialog_compact_formats_dynamic_switch_and_validation(self):
        with patch.object(Setting, "SaveSettingV"), patch.object(QtOwner, "ShowMsg") as mock_msg:
            self._apply_rule_str(Setting.DownloadConvertFmt.defaultV)
            dlg = DownloadFormatWidget(self.parent)
            self.addCleanup(dlg.deleteLater)

            # 格式集合精简为 6 种核心格式
            self.assertEqual(dlg.STATIC_SRC_FORMATS, ["*", "jpg", "png", "webp", "gif", "jxl", "apng"])
            self.assertEqual(dlg.STATIC_DST_FORMATS, ["jpg", "png", "webp", "gif", "jxl", "apng"])
            self.assertEqual(dlg.ANI_SRC_FORMATS, ["*", "gif", "webp", "apng", "jxl"])
            self.assertEqual(dlg.ANI_DST_FORMATS, ["webp", "gif", "jxl", "apng"])

            # 默认加载 1 行：动图 gif -> webp
            self.assertEqual(dlg.tableWidget.rowCount(), 1)
            typeBox = dlg._GetCellControl(0, 0)
            srcBox = dlg._GetCellControl(0, 1)
            dstBox = dlg._GetCellControl(0, 2)
            self.assertEqual(typeBox.currentData(), QtOwner.FMT_TYPE_ANIMATION)
            self.assertEqual(srcBox.currentData(), "gif")
            self.assertEqual(dstBox.currentData(), "webp")
            # 动图目标格式不应包含 jpg/png
            dstItems = [dstBox.itemData(i) for i in range(dstBox.count())]
            self.assertNotIn("jpg", dstItems)
            self.assertNotIn("png", dstItems)

            # 切换为下载（静图），目标格式展开为 6 种
            typeBox.setCurrentIndex(typeBox.findData(QtOwner.FMT_TYPE_DOWNLOAD))
            dstItemsStatic = [dstBox.itemData(i) for i in range(dstBox.count())]
            self.assertEqual(dstItemsStatic, ["jpg", "png", "webp", "gif", "jxl", "apng"])

            # 源格式与目标格式相同时拦截保存
            srcBox.setCurrentIndex(srcBox.findData("webp"))
            dstBox.setCurrentIndex(dstBox.findData("webp"))
            Setting.DownloadConvertFmt._value = "sentinel"
            dlg.Save()
            self.assertEqual(Setting.DownloadConvertFmt.value, "sentinel")
            self.assertTrue(mock_msg.called)

            # 重复规则拦截保存
            srcBox.setCurrentIndex(srcBox.findData("png"))
            dstBox.setCurrentIndex(dstBox.findData("webp"))
            dlg.Add(QtOwner.FMT_TYPE_DOWNLOAD, "png", "jpg")
            mock_msg.reset_mock()
            dlg.Save()
            self.assertEqual(Setting.DownloadConvertFmt.value, "sentinel")
            mock_msg.assert_called_with(Str.GetStr(Str.RepeatRule))

            # 恢复默认并保存
            dlg.ResetToDefault()
            self.assertEqual(dlg.tableWidget.rowCount(), 1)
            dlg.Save()
            self.assertEqual(Setting.DownloadConvertFmt.value, "3,gif,webp")
            self.assertEqual(self.owner.GetDownFmtRule("gif", isAni=True), "webp")

    def test_dialog_preserves_legacy_formats_on_load(self):
        with patch.object(Setting, "SaveSettingV"):
            self._apply_rule_str("1,bmp,tiff")
            dlg = DownloadFormatWidget(self.parent)
            self.addCleanup(dlg.deleteLater)
            self.assertEqual(dlg.tableWidget.rowCount(), 1)
            srcBox = dlg._GetCellControl(0, 1)
            dstBox = dlg._GetCellControl(0, 2)
            self.assertEqual(srcBox.currentData(), "bmp")
            self.assertEqual(dstBox.currentData(), "tiff")
            self.assertIn("旧", srcBox.currentText())
            self.assertIn("旧", dstBox.currentText())

    def test_dialog_layout_no_clipping_under_theme_and_large_font(self):
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QFont

        theme_qss = (ROOT / "res" / "theme" / "light_pink.qss").read_text(encoding="utf-8")
        orig_qss = self.app.styleSheet()
        orig_font = self.app.font()
        self.addCleanup(self.app.setStyleSheet, orig_qss)
        self.addCleanup(self.app.setFont, orig_font)

        big_font = QFont(orig_font)
        big_font.setPointSize(14)
        self.app.setFont(big_font)
        self.app.setStyleSheet(theme_qss)

        with patch.object(Setting, "SaveSettingV"):
            self._apply_rule_str("3,gif,webp:2,*,jpg")
            dlg = DownloadFormatWidget(self.parent)
            self.addCleanup(dlg.deleteLater)
            dlg.show()
            self.app.processEvents()

            # 下拉框弹出列表不省略且最小宽度覆盖最长文案
            typeBox = dlg._GetCellControl(0, 0)
            self.assertEqual(typeBox.view().textElideMode(), Qt.TextElideMode.ElideNone)
            maxTypeTextW = max(
                typeBox.fontMetrics().horizontalAdvance(typeBox.itemText(i))
                for i in range(typeBox.count())
            )
            self.assertGreaterEqual(typeBox.view().minimumWidth(), maxTypeTextW + 30)

            # 行高与操作列宽足够容纳大字体下的删除按钮，绝不裁切
            delBtn = dlg._GetCellControl(0, 3)
            self.assertGreaterEqual(dlg.tableWidget.rowHeight(0), delBtn.sizeHint().height() + 10)
            self.assertGreaterEqual(dlg.tableWidget.columnWidth(3), delBtn.sizeHint().width() + 12)
            # 顶部状态栏不被多余 spacer 挤压
            self.assertFalse(hasattr(dlg, "horizontalSpacer"))


if __name__ == "__main__":
    unittest.main()
