import copy
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor, QKeySequence, QPixmap
from PySide6.QtSvg import QSvgRenderer  # noqa: F401 - keep C-extension loaded outside patch.dict(sys.modules)
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialogButtonBox, QLineEdit, QListWidgetItem, QPushButton, QWidget

from component.dialog.base_mask_dialog import BaseMaskDialog
from component.dialog.bika_message_dialog import BikaMessageDialog
from component.dialog.show_close_dialog import ShowCloseDialog
from config.setting import Setting, SettingValue
from qt_owner import QtOwner
from view.download.download_dir_view import DownloadDirView
from view.setting.setting_sr_select_view import SettingSrSelectView


def _ensure_optional_deps():
    """Return a sys.modules patch dict only when optional runtime deps are absent locally."""
    overrides = {}
    try:
        import curl_cffi  # noqa: F401
    except ModuleNotFoundError:
        fake_server = MagicMock()
        overrides.update({
            "server": fake_server,
            "server.req": fake_server,
            "server.server": fake_server,
            "server.sql_server": fake_server,
        })
    try:
        import cachetools  # noqa: F401
    except ModuleNotFoundError:
        import types
        class _FakeCache(dict):
            currsize = 0
            def __init__(self, *args, **kwargs):
                super().__init__()
        m = types.ModuleType("cachetools")
        m.LRUCache = _FakeCache
        m.TLRUCache = _FakeCache
        overrides["cachetools"] = m
    try:
        import natsort  # noqa: F401
    except ModuleNotFoundError:
        import types
        m = types.ModuleType("natsort")
        m.natsorted = sorted
        overrides["natsort"] = m
    return overrides


def _layout_buttons(layout):
    buttons = []
    for idx in range(layout.count()):
        item = layout.itemAt(idx)
        widget = item.widget() if item is not None else None
        if isinstance(widget, QPushButton):
            buttons.append(widget)
    return buttons


class DialogButtonLayoutTests(unittest.TestCase):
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
        self.parent = QWidget()
        self.parent.resize(1000, 700)
        self.addCleanup(self.parent.deleteLater)

    def _restore_settings(self):
        for item, state in self.saved_settings:
            item.__dict__.clear()
            item.__dict__.update(state)

    def test_is_confirm_on_left_modes(self):
        with patch.object(Setting, "SaveSettingV"):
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
                self.assertIsInstance(BaseMaskDialog.IsConfirmOnLeft(), bool)
                style = self.app.style()
                for hint, expected in (
                    (QDialogButtonBox.ButtonLayout.WinLayout.value, True),
                    (QDialogButtonBox.ButtonLayout.KdeLayout.value, True),
                    (QDialogButtonBox.ButtonLayout.KdeLayout, True),
                    (QDialogButtonBox.ButtonLayout.GnomeLayout.value, False),
                    (QDialogButtonBox.ButtonLayout.MacLayout.value, False),
                ):
                    with patch.object(style, "styleHint", return_value=hint):
                        self.assertIs(expected, BaseMaskDialog.IsConfirmOnLeft())

    def test_dialogs_follow_win_and_mac_button_order_and_sync_on_show(self):
        with patch.dict(sys.modules, _ensure_optional_deps()), \
             patch.object(Setting, "SaveSettingV"):
            from view.download.download_format_widget import DownloadFormatWidget
            Setting.DialogButtonStyle.SetValue(1)  # Windows: Confirm Left, Cancel Right
            dialogs = [
                (BikaMessageDialog(self.parent, "标题", "内容"), lambda d: (d.confirmButton, d.cancelButton)),
                (ShowCloseDialog(self.parent), lambda d: (d.button, d.cancelButton)),
                (SettingSrSelectView(self.parent), lambda d: (d.saveButton, d.closeButton)),
                (DownloadDirView(self.parent), lambda d: (d.saveDir, d.closeButton)),
                (DownloadFormatWidget(self.parent), lambda d: (d.saveButton, d.closeButton)),
            ]
            for dlg, get_pair in dialogs:
                self.addCleanup(dlg.deleteLater)
                confirm_btn, cancel_btn = get_pair(dlg)
                layout = dlg._footerConfig[0]
                with self.subTest(dialog=dlg.__class__.__name__, mode="win"):
                    self.assertEqual("primary", confirm_btn.property("variant"))
                    self.assertTrue(confirm_btn.isDefault())
                    self.assertEqual(QKeySequence(), confirm_btn.shortcut())
                    btns = _layout_buttons(layout)
                    self.assertLess(btns.index(confirm_btn), btns.index(cancel_btn))

            # Switch to macOS mode and verify dynamic reorder on SyncFooterButtonOrder / showEvent
            Setting.DialogButtonStyle.SetValue(2)
            for dlg, get_pair in dialogs:
                confirm_btn, cancel_btn = get_pair(dlg)
                layout = dlg._footerConfig[0]
                dlg.SyncFooterButtonOrder()
                with self.subTest(dialog=dlg.__class__.__name__, mode="mac"):
                    btns = _layout_buttons(layout)
                    self.assertLess(btns.index(cancel_btn), btns.index(confirm_btn))

    def test_fold_and_forbid_and_nas_dialogs(self):
        with patch.dict(sys.modules, _ensure_optional_deps()), \
             patch.object(Setting, "SaveSettingV"):
            from view.nas.nas_add_view import NasAddView
            from view.tool.local_fold_view import LocalFoldView
            from view.tool.forbid_words_view import ForbidWordsView
            from view.user.local_favorite_fold_view import LocalFavoriteFoldView

            Setting.DialogButtonStyle.SetValue(1)
            nas = NasAddView(self.parent)
            self.addCleanup(nas.deleteLater)
            self.assertEqual(QLineEdit.EchoMode.Password, nas.passEdit.echoMode())
            self.assertEqual(
                [nas.testButton, nas.saveButton, nas.closeButton],
                _layout_buttons(nas.horizontalLayout_3),
            )
            nas.comboBox.setCurrentIndex(2)  # 本地路径
            self.assertTrue(nas.label_user.isHidden())
            self.assertTrue(nas.label_pass.isHidden())
            self.assertTrue(nas.label_address.isHidden())
            self.assertTrue(nas.label_port.isHidden())

            Setting.DialogButtonStyle.SetValue(2)
            nas.SyncFooterButtonOrder()
            self.assertEqual(
                [nas.testButton, nas.closeButton, nas.saveButton],
                _layout_buttons(nas.horizontalLayout_3),
            )

            # LocalFoldView closes on Save and reorders Win/Mac buttons
            fake_owner = MagicMock()
            fake_owner.categoryBook = {"分类A": []}
            fake_owner.bookCategory = {}
            local_fold = LocalFoldView(self.parent, fake_owner, bookId="b1")
            self.addCleanup(local_fold.deleteLater)
            self.assertEqual([local_fold.closeButton, local_fold.saveButton], _layout_buttons(local_fold.horizontalLayout_2))
            self.assertEqual("取消", local_fold.closeButton.text())
            local_fold.SwitchEdit()
            self.assertEqual("完成编辑", local_fold.editButton.text())
            self.assertEqual("关闭", local_fold.closeButton.text())
            local_fold.SwitchEdit()
            self.assertEqual("取消", local_fold.closeButton.text())
            with patch.object(local_fold, "close") as mock_close:
                local_fold._MoveBookToFold()
                mock_close.assert_called_once()

            # ForbidWordsView
            forbid = ForbidWordsView(self.parent, fake_owner)
            self.addCleanup(forbid.deleteLater)
            self.assertEqual([forbid.closeButton, forbid.saveButton], _layout_buttons(forbid.horizontalLayout_2))
            Setting.DialogButtonStyle.SetValue(1)
            forbid.SyncFooterButtonOrder()
            self.assertEqual([forbid.saveButton, forbid.closeButton], _layout_buttons(forbid.horizontalLayout_2))

            # LocalFavoriteFoldView
            fake_fav_view = MagicMock()
            fake_fav_view.fidBookList = {}
            fake_fav_view.folderDict = {"f1": "测试夹"}
            with patch.object(QtOwner(), "_owner", return_value=MagicMock(localFavoriteView=fake_fav_view)):
                fav_fold = LocalFavoriteFoldView(self.parent, bookIds="b1")
                self.addCleanup(fav_fold.deleteLater)
                self.assertEqual([fav_fold.saveButton, fav_fold.closeButton], _layout_buttons(fav_fold.horizontalLayout_2))

    def test_generated_themes_and_semantic_colors(self):
        for name in ("dark_orange", "dark_pink", "light_orange", "light_pink"):
            qss = (ROOT / "res" / "theme" / f"{name}.qss").read_text(encoding="utf-8")
            self.assertIn("PicACG-qt Modern Theme", qss)
            self.assertIn("QListView::indicator:unchecked", qss)
            self.assertIn('QPushButton[variant="danger"]', qss)
            self.assertIn('QPushButton[variant="secondary"]', qss)
            self.assertIn("NasItemWidget", qss)
            self.assertIn("QWidget#ChatRoomMsg QWidget#widget", qss)
            self.assertNotIn("checklist_invert.svg", qss)
            self.assertNotIn("checkbox_checked_invert.svg", qss)
            self.assertNotIn("{primary}", qss)

        with patch.object(Setting, "SaveSettingV"):
            Setting.ThemeIndex.autoValue = 1
            Setting.ThemeColorIndex.SetValue(0)
            self.assertEqual("#FF8A1F", QtOwner().GetSemanticColor("primary"))
            self.assertEqual("#EF4444", QtOwner().GetSemanticColor("danger"))
            Setting.ThemeIndex.autoValue = 2
            Setting.ThemeColorIndex.SetValue(1)
            self.assertEqual("#EC4899", QtOwner().GetSemanticColor("primary"))
            self.assertEqual("#DC2626", QtOwner().GetSemanticColor("danger"))

    def test_chat_and_fried_widgets_instantiate_cleanly(self):
        with patch.dict(sys.modules, _ensure_optional_deps()):
            from view.chat.chat_msg_widget import ChatMsgWidget
            from view.chat_new.chat_new_msg_widget import ChatNewMsgWidget
            from view.fried.qt_fried_msg import QtFriedMsg
            from view.help.help_log_widget import HelpLogWidget
            from component.label.comic_label import ComicLabel

            room = QWidget()
            self.addCleanup(room.deleteLater)
            for cls in (ChatMsgWidget, ChatNewMsgWidget, QtFriedMsg):
                w = cls(room)
                self.addCleanup(w.deleteLater)
                self.assertTrue(w.widget.testAttribute(Qt.WidgetAttribute.WA_StyledBackground))
                self.assertNotIn("skin_aio_friend_bubble", w.styleSheet())
                self.assertNotIn("skin_aio_friend_bubble", w.widget.styleSheet())

            log_w = HelpLogWidget()
            self.addCleanup(log_w.deleteLater)
            log_w.show()
            log_w.AddLog(20, "info line https://example.com test")
            self.assertNotIn("#ff4081", log_w.textBrowser.toHtml().lower())

            ComicLabel.ResetThemeCache()
            lbl = ComicLabel()
            self.addCleanup(lbl.deleteLater)
            lbl.SetSelect(True)
            self.assertIsNotNone(lbl.selectSvg)

    def test_multiline_comment_not_clipped_and_updates_on_resize(self):
        with patch.dict(sys.modules, _ensure_optional_deps()):
            from component.list.user_list_widget import UserListWidget

            ul = UserListWidget(None)
            self.addCleanup(ul.deleteLater)
            ul.resize(700, 600)
            ul.show()
            self.app.processEvents()

            short_info = {
                "_id": "1",
                "content": "单行评论",
                "_user": {"_id": "u1", "name": "A", "level": 1, "title": "T"},
                "likesCount": 1,
                "commentsCount": 1,
            }
            long_info = {
                "_id": "2",
                "content": "🎉 哔咔 2026 年度報告出爐啦!\n\n請各位稍移玉步：\nhttps://recap2026.bidobido.xyz\n第五行继续测试",
                "_user": {"_id": "u2", "name": "哔咔服务器君", "level": 30, "title": "我是🐷"},
                "likesCount": 63,
                "commentsCount": 23,
            }
            ul.AddUserItem(short_info, 1)
            ul.AddUserItem(long_info, 2)
            self.app.processEvents()

            s0 = ul.item(0).sizeHint()
            s1 = ul.item(1).sizeHint()
            w1 = ul.itemWidget(ul.item(1))
            self.assertGreater(s1.height(), s0.height() + 30)
            self.assertGreaterEqual(w1.commentLabel.height(), w1.commentLabel.minimumHeight())

            # Narrower width forces additional wrapping and grows item height
            ul.resize(360, 600)
            self.app.processEvents()
            self.assertGreaterEqual(ul.item(1).sizeHint().height(), s1.height())

    def test_forbid_words_checkbox_click_sync(self):
        with patch.dict(sys.modules, _ensure_optional_deps()):
            from view.tool.forbid_words_view import ForbidWordsView

            fv = ForbidWordsView(self.parent, MagicMock())
            self.addCleanup(fv.deleteLater)
            fv.AddItem("耽美花園", isDef=True)
            fv.show()
            self.app.processEvents()

            item = fv.listWidget.item(0)
            rect = fv.listWidget.visualItemRect(item)
            QTest.mouseClick(
                fv.listWidget.viewport(),
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
                QPoint(rect.left() + 10, rect.center().y()),
            )
            self.app.processEvents()
            self.assertTrue(item.isSelected())
            self.assertEqual(Qt.CheckState.Checked, item.checkState())
            self.assertTrue(fv.listWidget.itemWidget(item).lineEdit.font().bold())

            QTest.mouseClick(
                fv.listWidget.viewport(),
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
                QPoint(rect.center().x(), rect.center().y()),
            )
            self.app.processEvents()
            self.assertFalse(item.isSelected())
            self.assertEqual(Qt.CheckState.Unchecked, item.checkState())

    def test_game_info_screenshots_horizontal_gallery(self):
        with patch.dict(sys.modules, _ensure_optional_deps()):
            from view.info.game_info_view import GameInfoView, GameScreenshotCard

            gv = GameInfoView()
            self.addCleanup(gv.deleteLater)
            gv.resize(960, 760)
            gv.show()
            self.app.processEvents()

            for _ in range(4):
                it = QListWidgetItem(gv.epsListWidget)
                card = GameScreenshotCard("loading", gv.epsListWidget)
                pm = QPixmap(720, 1280)
                pm.fill(QColor("#ec4899"))
                sz = card.SetRawPixmap(pm)
                it.setSizeHint(sz)
                gv.epsListWidget.setItemWidget(it, card)
            self.app.processEvents()

            rects = [gv.epsListWidget.visualItemRect(gv.epsListWidget.item(i)) for i in range(4)]
            self.assertEqual(rects[0].y(), rects[1].y())
            self.assertEqual(rects[1].y(), rects[2].y())
            self.assertGreater(rects[1].x(), rects[0].right())
            self.assertGreaterEqual(rects[0].height(), 300)


if __name__ == "__main__":
    unittest.main()
