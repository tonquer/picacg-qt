import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from PySide6.QtCore import Qt
from PySide6.QtSvg import QSvgRenderer  # noqa: F401
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

import images_rc  # noqa: F401
from component.widget.comment_item_widget import CommentItemWidget
from component.widget.comment_widget import CommentWidget
from qt_owner import QtOwner
from server import Status, req
from tools.str import Str


def _make_comment_payload(docs, page=1, pages=1, limit=20, total=None, top_comments=None):
    if total is None:
        total = len(docs)
    return {
        "st": Status.Ok,
        "data": json.dumps({
            "code": 200,
            "data": {
                "comments": {
                    "docs": docs,
                    "total": total,
                    "limit": limit,
                    "page": page,
                    "pages": pages,
                },
                "topComments": top_comments or [],
            },
        }),
    }


def _make_doc(cid, content, name="Tester", level=5, title="萌新", likes=2, comments_count=None, is_liked=False):
    doc = {
        "_id": cid,
        "content": content,
        "_user": {
            "_id": f"u_{cid}",
            "name": name,
            "level": level,
            "title": title,
            "avatar": {},
            "character": "",
            "slogan": "",
        },
        "likesCount": likes,
        "isLiked": is_liked,
        "created_at": "2026-01-01T00:00:00.000Z",
    }
    if comments_count is not None:
        doc["commentsCount"] = comments_count
    return doc


class InlineSubCommentsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        Str.Reload()
        Str.CheckStr()

    def setUp(self):
        prev_owner = getattr(QtOwner(), "_owner", None)
        self.owner_mock = MagicMock()
        QtOwner().SetOwner(self.owner_mock)
        self.addCleanup(setattr, QtOwner(), "_owner", prev_owner)

        self.widget = CommentWidget()
        self.addCleanup(self.widget.deleteLater)
        self.widget.InitReq(req.GetCommentsReq, req.SendCommentReq, req.CommentsLikeReq, req.CommentsReportReq)
        self.widget.resize(720, 600)
        self.widget.show()
        self.app.processEvents()

        self.http_calls = []

        def fake_add_http(request_obj, callBack=None, backParam=None, cleanFlag=""):
            self.http_calls.append((request_obj, callBack, backParam))
            return len(self.http_calls)

        patcher = patch.object(self.widget, "AddHttpTask", side_effect=fake_add_http)
        patcher.start()
        self.addCleanup(patcher.stop)

        # Populate two top-level comments
        self.widget.bookId = "book_1"
        self.widget.GetCommnetBack(
            _make_comment_payload(
                [
                    _make_doc("c1", "主评论1", comments_count=3),
                    _make_doc("c2", "主评论2", comments_count=0),
                ],
                page=1,
                pages=2,
                total=2,
            )
        )
        self.app.processEvents()

    def _get_comment_widget(self, row):
        item = self.widget.listWidget.item(row)
        return item, self.widget.listWidget.itemWidget(item)

    def test_click_comment_button_expands_inline_and_collapses(self):
        item0, w0 = self._get_comment_widget(0)
        base_height = item0.sizeHint().height()

        with patch.object(QtOwner(), "OpenSubComment") as open_sub_mock:
            QTest.mouseClick(w0.commentButton, Qt.MouseButton.LeftButton)
            self.app.processEvents()
            open_sub_mock.assert_not_called()

        self.assertTrue(w0.isSubCommentExpanded)
        self.assertIsNotNone(w0.subCommentPanel)
        self.assertFalse(w0.subCommentPanel.isHidden())
        self.assertEqual(w0.commentButton.property("expanded"), "true")
        self.assertEqual(len(self.http_calls), 1)
        req_obj, cb, back_param = self.http_calls[0]
        self.assertIsInstance(req_obj, req.GetCommentsChildrenReq)
        self.assertIn("comments/c1/childrens?page=1", req_obj.url)

        # Deliver page 1 of 2 (with multi-line reply)
        cb(
            _make_comment_payload(
                [
                    _make_doc("s1", "第一条子评论"),
                    _make_doc("s2", "第二条子评论\n换行内容\n第三行内容\n第四行内容"),
                ],
                page=1,
                pages=2,
                limit=2,
                total=3,
            ),
            back_param,
        )
        self.app.processEvents()

        self.assertEqual(len(w0.subCommentPanel.rows), 2)
        self.assertFalse(w0.subCommentPanel.loadMoreButton.isHidden())
        self.assertIn("1/2", w0.subCommentPanel.loadMoreButton.text())
        self.assertEqual(w0.commentButton.text(), "(3)")
        expanded_height = item0.sizeHint().height()
        self.assertGreater(expanded_height, base_height + 120)

        # Narrowing viewport increases wrapped height without clipping
        self.widget.resize(400, 600)
        self.app.processEvents()
        narrow_height = item0.sizeHint().height()
        self.assertGreaterEqual(narrow_height, expanded_height)
        row1 = w0.subCommentPanel.rows[1]
        self.assertGreaterEqual(row1.commentLabel.height(), row1.commentLabel.minimumHeight())

        # Load page 2 via "加载更多" button
        QTest.mouseClick(w0.subCommentPanel.loadMoreButton, Qt.MouseButton.LeftButton)
        self.app.processEvents()
        self.assertEqual(len(self.http_calls), 2)
        req2, cb2, bp2 = self.http_calls[1]
        self.assertIn("comments/c1/childrens?page=2", req2.url)
        cb2(
            _make_comment_payload([_make_doc("s3", "第三条子评论")], page=2, pages=2, limit=2, total=3),
            bp2,
        )
        self.app.processEvents()
        self.assertEqual(len(w0.subCommentPanel.rows), 3)
        self.assertTrue(w0.subCommentPanel.loadMoreButton.isHidden())
        self.assertGreater(item0.sizeHint().height(), narrow_height)

        # Collapse via panel collapse button -> exact height restoration without drift
        QTest.mouseClick(w0.subCommentPanel.collapseButton, Qt.MouseButton.LeftButton)
        self.app.processEvents()
        self.assertFalse(w0.isSubCommentExpanded)
        self.assertTrue(w0.subCommentPanel.isHidden())
        self.assertEqual(w0.commentButton.property("expanded"), "false")
        self.assertEqual(item0.sizeHint().height(), base_height)

        # Re-expanding reuses cached rows without issuing a duplicate network request
        QTest.mouseClick(w0.commentButton, Qt.MouseButton.LeftButton)
        self.app.processEvents()
        self.assertTrue(w0.isSubCommentExpanded)
        self.assertEqual(len(self.http_calls), 2)
        self.assertEqual(len(w0.subCommentPanel.rows), 3)

        # Refresh button triggers page 1 reload
        QTest.mouseClick(w0.subCommentPanel.refreshButton, Qt.MouseButton.LeftButton)
        self.app.processEvents()
        self.assertEqual(len(self.http_calls), 3)
        req3, cb3, bp3 = self.http_calls[2]
        self.assertIn("comments/c1/childrens?page=1", req3.url)
        cb3({"st": Status.NetError, "data": ""}, bp3)
        self.app.processEvents()
        self.assertTrue(w0.subCommentPanel.refreshButton.isEnabled())
        # Existing rows remain visible on refresh failure
        self.assertEqual(len(w0.subCommentPanel.rows), 3)

    def test_inline_reply_and_enter_key_do_not_trigger_outer_send(self):
        _, w0 = self._get_comment_widget(0)
        QTest.mouseClick(w0.commentButton, Qt.MouseButton.LeftButton)
        self.app.processEvents()
        _, cb, bp = self.http_calls[0]
        cb(_make_comment_payload([], page=1, pages=1, total=0), bp)
        self.app.processEvents()
        self.assertFalse(w0.subCommentPanel.statusLabel.isHidden())
        self.assertEqual(w0.subCommentPanel.statusLabel.text(), Str.GetStr(Str.SubCommentEmpty))

        # Put text in BOTH outer commentLine and inline replyInput, then press Return in replyInput
        self.widget.commentLine.setText("外层评论不应被发送")
        w0.subCommentPanel.replyInput.setFocus()
        w0.subCommentPanel.replyInput.setText("这是一条子回复")
        self.app.processEvents()

        QTest.keyClick(w0.subCommentPanel.replyInput, Qt.Key.Key_Return)
        self.app.processEvents()

        self.assertEqual(len(self.http_calls), 2)
        send_req, send_cb, send_bp = self.http_calls[1]
        self.assertIsInstance(send_req, req.SendCommentChildrenReq)
        self.assertEqual(send_req.json.get("content"), "这是一条子回复")
        self.assertEqual(self.widget.commentLine.text(), "外层评论不应被发送")
        self.assertFalse(w0.subCommentPanel.replyButton.isEnabled())

        # Deliver send success -> triggers reload of sub-comments & clears input
        send_cb({"st": Status.Ok, "data": json.dumps({"code": 200})}, send_bp)
        self.app.processEvents()
        self.assertTrue(w0.subCommentPanel.replyButton.isEnabled())
        self.assertEqual(w0.subCommentPanel.replyInput.text(), "")
        self.assertEqual(len(self.http_calls), 3)
        reload_req, reload_cb, reload_bp = self.http_calls[2]
        self.assertIsInstance(reload_req, req.GetCommentsChildrenReq)
        reload_cb(
            _make_comment_payload([_make_doc("s_new", "这是一条子回复")], page=1, pages=1, total=1),
            reload_bp,
        )
        self.app.processEvents()
        self.assertEqual(len(w0.subCommentPanel.rows), 1)
        self.assertEqual(w0.commentButton.text(), "(1)")

    def test_sub_comment_like_updates_row(self):
        _, w0 = self._get_comment_widget(0)
        QTest.mouseClick(w0.commentButton, Qt.MouseButton.LeftButton)
        self.app.processEvents()
        _, cb, bp = self.http_calls[0]
        cb(_make_comment_payload([_make_doc("s1", "赞我", likes=5)], page=1, pages=1, total=1), bp)
        self.app.processEvents()

        row0 = w0.subCommentPanel.rows[0]
        self.assertEqual(row0.starButton.text(), "(5)")

        QTest.mouseClick(row0.starButton, Qt.MouseButton.LeftButton)
        self.app.processEvents()
        self.assertEqual(len(self.http_calls), 2)
        like_req, like_cb, like_bp = self.http_calls[1]
        self.assertIsInstance(like_req, req.CommentsLikeReq)
        self.assertIn("comments/s1/like", like_req.url)

        like_cb({"st": Status.Ok, "data": json.dumps({"code": 200, "data": {"action": "like"}})}, like_bp)
        self.app.processEvents()
        self.assertEqual(row0.starButton.text(), "(6)")
        self.assertTrue(row0.isLiked)

        like_cb({"st": Status.Ok, "data": json.dumps({"code": 200, "data": {"action": "unlike"}})}, like_bp)
        self.app.processEvents()
        self.assertEqual(row0.starButton.text(), "(5)")
        self.assertFalse(row0.isLiked)

    def test_stale_callback_ignored_after_clear(self):
        _, w0 = self._get_comment_widget(0)
        QTest.mouseClick(w0.commentButton, Qt.MouseButton.LeftButton)
        self.app.processEvents()
        _, cb, bp = self.http_calls[0]

        self.widget.ClearCommnetList()
        self.app.processEvents()
        # Should not raise even when stale callback fires after widgets are cleared
        cb(_make_comment_payload([_make_doc("s1", "迟到的响应")], page=1, pages=1, total=1), bp)
        self.app.processEvents()
        self.assertEqual(self.widget.listWidget.count(), 0)

    def test_standalone_comment_item_keeps_legacy_fallback(self):
        standalone = CommentItemWidget(None)
        self.addCleanup(standalone.deleteLater)
        standalone.id = "legacy_id"
        with patch.object(QtOwner(), "OpenSubComment") as open_sub_mock:
            standalone.OpenComment()
            open_sub_mock.assert_called_once_with("legacy_id", standalone)


if __name__ == "__main__":
    unittest.main()
