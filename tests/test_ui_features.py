# -*- coding: utf-8 -*-
import unittest
from unittest.mock import MagicMock, patch

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QCloseEvent, QKeySequence
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialogButtonBox, QLineEdit, QPushButton, QWidget

from tests._helpers import ROOT, SettingsGuardMixin, ensure_qapp
from component.dialog.base_mask_dialog import BaseMaskDialog
from component.dialog.bika_message_dialog import BikaMessageDialog
from component.dialog.show_close_dialog import ShowCloseDialog
from component.label.comic_label import ComicLabel
from component.list.tag_list_widget import TagListWidget
from component.list.user_list_widget import UserListWidget
from config.setting import Setting
from qt_owner import QtOwner
from view.download.download_dir_view import DownloadDirView
from view.download.download_format_widget import DownloadFormatWidget
from view.help.help_log_widget import HelpLogWidget
from view.nas.nas_add_view import NasAddView
from view.setting.setting_sr_select_view import SettingSrSelectView
from view.tool.forbid_words_view import ForbidWordsView
from view.tool.local_fold_view import LocalFoldView
from view.user.local_favorite_fold_view import LocalFavoriteFoldView


def _layout_buttons(layout):
    return [
        layout.itemAt(i).widget()
        for i in range(layout.count())
        if isinstance(layout.itemAt(i).widget(), QPushButton)
    ]


class DialogThemeAndWidgetTests(SettingsGuardMixin, unittest.TestCase):
    reset_settings_to_default = True

    @classmethod
    def setUpClass(cls):
        cls.app = ensure_qapp(reload_str=True)

    def setUp(self):
        super().setUp()
        self.parent = QWidget()
        self.parent.resize(1000, 700)
        self.addCleanup(self.parent.deleteLater)

    def test_dialog_button_order_modes_and_dynamic_sync(self):
        Setting.DialogButtonStyle.SetValue(1)
        self.assertTrue(BaseMaskDialog.IsConfirmOnLeft())
        Setting.DialogButtonStyle.SetValue(2)
        self.assertFalse(BaseMaskDialog.IsConfirmOnLeft())
        Setting.DialogButtonStyle.SetValue(0)
        with patch("component.dialog.base_mask_dialog.sys.platform", "win32"):
            self.assertTrue(BaseMaskDialog.IsConfirmOnLeft())
        with patch("component.dialog.base_mask_dialog.sys.platform", "darwin"):
            self.assertFalse(BaseMaskDialog.IsConfirmOnLeft())
        with patch("component.dialog.base_mask_dialog.sys.platform", "linux"):
            style = self.app.style()
            for hint, expected in (
                (QDialogButtonBox.ButtonLayout.WinLayout.value, True),
                (QDialogButtonBox.ButtonLayout.MacLayout.value, False),
            ):
                with patch.object(style, "styleHint", return_value=hint):
                    self.assertIs(expected, BaseMaskDialog.IsConfirmOnLeft())

        Setting.DialogButtonStyle.SetValue(1)
        dialogs = [
            (BikaMessageDialog(self.parent, "标题", "内容"), lambda d: (d.confirmButton, d.cancelButton)),
            (ShowCloseDialog(self.parent), lambda d: (d.button, d.cancelButton)),
            (SettingSrSelectView(self.parent), lambda d: (d.saveButton, d.closeButton)),
            (DownloadDirView(self.parent), lambda d: (d.saveDir, d.closeButton)),
            (DownloadFormatWidget(self.parent), lambda d: (d.saveButton, d.closeButton)),
        ]
        for dlg, get_pair in dialogs:
            self.addCleanup(dlg.deleteLater)
            ok_btn, cancel_btn = get_pair(dlg)
            btns = _layout_buttons(dlg._footerConfig[0])
            self.assertEqual((ok_btn.property("variant"), ok_btn.isDefault(), ok_btn.shortcut()), ("primary", True, QKeySequence()))
            self.assertLess(btns.index(ok_btn), btns.index(cancel_btn))

        Setting.DialogButtonStyle.SetValue(2)
        for dlg, get_pair in dialogs:
            ok_btn, cancel_btn = get_pair(dlg)
            dlg.SyncFooterButtonOrder()
            btns = _layout_buttons(dlg._footerConfig[0])
            self.assertLess(btns.index(cancel_btn), btns.index(ok_btn))

    def test_nas_fold_forbid_and_tag_list_widgets(self):
        Setting.DialogButtonStyle.SetValue(1)
        nas = NasAddView(self.parent)
        self.addCleanup(nas.deleteLater)
        self.assertEqual(nas.passEdit.echoMode(), QLineEdit.EchoMode.Password)
        nas.comboBox.setCurrentIndex(2)
        self.assertTrue(nas.label_user.isHidden() and nas.label_address.isHidden())

        fake_owner = MagicMock(categoryBook={"分类A": []}, bookCategory={})
        local_fold = LocalFoldView(self.parent, fake_owner, bookId="b1")
        self.addCleanup(local_fold.deleteLater)
        local_fold.SwitchEdit()
        self.assertEqual((local_fold.editButton.text(), local_fold.closeButton.text()), ("完成编辑", "关闭"))
        with patch.object(local_fold, "close") as mock_close:
            local_fold._MoveBookToFold()
            mock_close.assert_called_once()

        # ForbidWordsView checkbox click sync
        fv = ForbidWordsView(self.parent, fake_owner)
        self.addCleanup(fv.deleteLater)
        fv.AddItem("耽美花園", isDef=True)
        fv.show()
        self.app.processEvents()
        item = fv.listWidget.item(0)
        rect = fv.listWidget.visualItemRect(item)
        QTest.mouseClick(fv.listWidget.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(rect.left() + 10, rect.center().y()))
        self.app.processEvents()
        self.assertTrue(item.isSelected() and item.checkState() == Qt.CheckState.Checked)

        # LocalFavoriteFoldView & TagListWidget blank guard
        fake_fav = MagicMock(fidBookList={}, folderDict={"f1": "测试夹"})
        with patch.object(QtOwner(), "_owner", return_value=MagicMock(localFavoriteView=fake_fav)):
            fav_fold = LocalFavoriteFoldView(self.parent, bookIds="b1")
            self.addCleanup(fav_fold.deleteLater)
            self.assertEqual(_layout_buttons(fav_fold.horizontalLayout_2), [fav_fold.saveButton, fav_fold.closeButton])

        tags = TagListWidget(None)
        self.addCleanup(tags.close)
        self.assertIsNone(tags.AddItem(""))
        self.assertIsNone(tags.AddItem("   "))
        self.assertIsNotNone(tags.AddItem("全彩"))
        self.assertEqual(tags.count(), 1)

    def test_themes_semantic_colors_help_log_and_multiline_comment(self):
        for name in ("dark_orange", "dark_pink", "light_orange", "light_pink"):
            qss = (ROOT / "res" / "theme" / f"{name}.qss").read_text(encoding="utf-8")
            self.assertIn("PicACG-qt Modern Theme", qss)
            self.assertNotIn("{primary}", qss)

        Setting.ThemeIndex.autoValue = 1
        Setting.ThemeColorIndex.SetValue(0)
        self.assertEqual((QtOwner().GetSemanticColor("primary"), QtOwner().GetSemanticColor("danger")), ("#FF8A1F", "#EF4444"))

        log_w = HelpLogWidget()
        self.addCleanup(log_w.deleteLater)
        log_w.AddLog(20, "info https://example.com")
        self.assertNotIn("#ff4081", log_w.textBrowser.toHtml().lower())

        ComicLabel.ResetThemeCache()
        lbl = ComicLabel()
        self.addCleanup(lbl.deleteLater)
        lbl.SetSelect(True)
        self.assertIsNotNone(lbl.selectSvg)

        ul = UserListWidget(None)
        self.addCleanup(ul.deleteLater)
        ul.resize(700, 600)
        ul.show()
        ul.AddUserItem({"_id": "1", "content": "单行评论", "_user": {"_id": "u1", "name": "A", "level": 1, "title": "T"}, "likesCount": 1, "commentsCount": 1}, 1)
        ul.AddUserItem({"_id": "2", "content": "第一行\n\n第二行\nhttps://example.com\n第五行继续测试", "_user": {"_id": "u2", "name": "B", "level": 3, "title": "T"}, "likesCount": 2, "commentsCount": 2}, 2)
        self.app.processEvents()
        s1 = ul.item(1).sizeHint().height()
        self.assertGreater(s1, ul.item(0).sizeHint().height() + 30)
        ul.resize(360, 600)
        self.app.processEvents()
        self.assertGreaterEqual(ul.item(1).sizeHint().height(), s1)

    def test_show_close_dialog_title(self):
        dlg = ShowCloseDialog(self.parent)
        self.addCleanup(dlg.deleteLater)
        self.assertEqual(dlg.titleLabel.text(), "要离开哔咔了吗？")


if __name__ == "__main__":
    unittest.main()
