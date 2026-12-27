import json
import os
from pathlib import Path
import pickle
import sqlite3
import sys
from types import ModuleType
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.modules.setdefault("images_rc", ModuleType("images_rc"))

from PySide6.QtWidgets import QApplication, QFrame

from component.list.base_list_widget import BaseListWidget
from config.setting import Setting, SettingValue
from qt_owner import QtOwner
from server.book_mapping import DbBook, book_from_row, books_from_cursor
from server.book_query import BookQuery, FavoriteQuery, books_by_ids_statement, execute_statement
from server.sql_server import DbBook as CompatibilityDbBook, SqlServer
from tools.page_result import PageRequest, PageResult
from tools.status import Status
from view.search.search_view import SearchView
from view.user.favorite_view import FavoriteView
from view.user.local_favorite_db import LocalFavoriteItem
from tests import test_tasks


class QueryTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.addCleanup(self.conn.close)
        fields = vars(DbBook())
        self.conn.execute("CREATE TABLE book ({})".format(",".join(fields)))
        rows = [
            ("a", "alpha beta", "全彩", 1),
            ("b", "alpha gamma", "全彩", 0),
            ("c", "beta gamma", "长篇", 1),
            ("d", "alpha beta gamma", "长篇", 1),
            ("e", '作者 "A"? 读本', "全彩", 1),
        ]
        for identity, title, category, finished in rows:
            values = dict(fields)
            values.update(id=identity, title=title, categories=category, finished=finished,
                          updated_at=1, totalLikes=10, totalViews=20)
            self.conn.execute("INSERT INTO book VALUES ({})".format(",".join("?" for _ in values)), tuple(values.values()))

    def rows(self, query):
        statement, _, _ = query.statements()
        return [book.id for book in books_from_cursor(execute_statement(self.conn, statement))]

    def test_query_keeps_phrase_required_and_excluded_word_semantics(self):
        self.assertEqual(self.rows(BookQuery("alpha beta", ("title",))), ["a", "d"])
        self.assertEqual(self.rows(BookQuery("alpha +beta -gamma", ("title",))), ["a"])
        self.assertEqual(self.rows(BookQuery("+beta -gamma", ("title",))), ["a"])
        self.assertEqual(self.rows(BookQuery("-gamma", ("title",))), ["a", "e"])
        self.assertEqual(self.rows(BookQuery("alpha", ())), [])

    def test_parameterized_and_legacy_queries_round_trip_quotes_and_question_marks(self):
        for text, expected in [('作者 "A"? 读本', ["e"]), ("' OR 1=1 --", [])]:
            query = BookQuery(text, ("title",))
            rows, _, count = query.statements(PageRequest(1))
            self.assertEqual([row[0] for row in execute_statement(self.conn, rows)], expected)
            self.assertEqual([row[0] for row in self.conn.execute(rows.legacy_sql())], expected)
            self.assertEqual(execute_statement(self.conn, count).fetchone()[0], len(expected))
        self.assertEqual(self.conn.execute("SELECT count(*) FROM book").fetchone()[0], 5)

    def test_count_facets_and_rows_keep_one_base_filter(self):
        query = BookQuery("", ("title",), ("全彩",), True, ("a", "b", "c", "d"))
        rows, facets, count = query.statements()
        self.assertEqual([row[0] for row in execute_statement(self.conn, rows)], ["a"])
        self.assertEqual(execute_statement(self.conn, count).fetchone()[0], 1)
        self.assertEqual({row[0] for row in execute_statement(self.conn, facets)}, {"a", "c", "d"})
        empty = BookQuery(limit_ids=())
        self.assertEqual(self.rows(empty), [])
        self.assertEqual(query.for_facets().categories, ())
        self.assertTrue(query.for_facets().finished_only)

    def test_projection_and_named_mapping_support_old_database_and_metrics(self):
        self.conn.execute("ALTER TABLE book DROP COLUMN shareId")
        statement, _, _ = BookQuery("alpha", ("title",)).statements(has_share_id=False)
        books = books_from_cursor(execute_statement(self.conn, statement))
        self.assertEqual([book.id for book in books], ["a", "b", "d"])
        self.assertTrue(all(book.shareId == 0 for book in books))
        metrics = books_by_ids_statement(["a"], metrics_only=True)
        self.assertEqual([column[0] for column in execute_statement(self.conn, metrics).description],
                         ["id", "created_at", "updated_at", "epsCount", "pages", "totalLikes", "totalViews"])
        book = books_from_cursor(self.conn.execute("SELECT totalViews, id, totalLikes FROM book WHERE id='a'"))[0]
        self.assertEqual((book.id, book.totalLikes, book.totalViews), ("a", 10, 20))

    def test_mapping_retains_unknown_metrics_and_defaults_other_nulls(self):
        book = book_from_row(["bookId", "title", "finished", "pages", "totalLikes", "totalViews", "tick"],
                             ["id", None, None, None, None, 0, 123], LocalFavoriteItem)
        self.assertEqual((book.id, book.title, book.finished, book.pagesCount, book.tick), ("id", "", False, 0, 123))
        self.assertIsNone(book.totalLikes)
        self.assertEqual(book.totalViews, 0)
        self.assertEqual(book.shareId, 0)

    def test_legacy_import_and_pickle_still_resolve_db_book(self):
        self.assertIs(CompatibilityDbBook, DbBook)
        book = DbBook()
        book.id = "saved"
        with patch.object(DbBook, "__module__", "server.sql_server"):
            legacy_pickle = pickle.dumps(book)
        restored = pickle.loads(legacy_pickle)
        self.assertIsInstance(restored, DbBook)
        self.assertEqual(restored.id, "saved")

    def test_favorite_statement_preserves_folder_and_search_columns(self):
        self.conn.execute("CREATE TABLE favorite (bookId, title, author, chineseTeam, description, epsCount, pages, finished, categories, tags, created_at, updated_at, path, fileServer, tick)")
        self.conn.execute("CREATE TABLE favorite_fid (fid, bookId)")
        self.conn.execute("INSERT INTO favorite VALUES ('x', 'abc?', '', '', '', 1, 2, 0, '全彩', '', 1, 2, '', '', 3)")
        self.conn.execute("INSERT INTO favorite VALUES ('y', 'abc?', '', '', '', 1, 2, 0, '全彩', '', 1, 2, '', '', 4)")
        self.conn.execute("INSERT INTO favorite_fid VALUES (7, 'x')")
        criteria = FavoriteQuery(text="abc?", folder_id=7)
        statement = criteria.statement(PageRequest(1, 100))
        result = books_from_cursor(execute_statement(self.conn, statement))
        self.assertEqual([book.id for book in result], ["x"])
        self.assertEqual(result[0].tick, 3)

    def test_page_result_preserves_local_size_and_remote_page_metadata(self):
        for size in (20, 100, 30):
            result = PageResult.from_total([], PageRequest(9, size), size * 2)
            self.assertEqual((result.page, result.pages, result.total, result.page_size), (2, 2, size * 2, size))
        result = PageResult.from_remote({"docs": [1, 2], "page": 3, "pages": 7, "total": 50})
        self.assertEqual((result.page, result.pages, result.total, result.page_size), (3, 7, 50, None))
        result = PageResult.from_remote({"docs": [], "page": 1, "pages": 0, "total": 0, "limit": 12})
        self.assertEqual((result.page, result.pages, result.page_size), (1, 1, 12))


class QueryWorkerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.worker_tests = test_tasks.SqlLifecycleTests()
        self.worker_tests.setUp()
        self.addCleanup(self.worker_tests.doCleanups)

    def test_real_worker_emits_one_serializable_page_result(self):
        result = self.worker_tests.run_requests([
            (SqlServer.TaskTypeSelectBookPage, (BookQuery("示例", ("title",)), PageRequest(5, 20))),
            (SqlServer.TaskTypeCategoryBookNum, BookQuery("示例", ("title",)).statements()[1]),
        ])
        page = result[0]
        self.assertIsInstance(page, PageResult)
        self.assertEqual((page.page, page.pages, page.total, page.page_size), (1, 1, 1, 20))
        self.assertEqual([book.id for book in page.items], ["book"])
        self.assertEqual(result[1], {"测试分类": 1})

    def test_real_worker_page_error_notifies_once_and_continues(self):
        result = self.worker_tests.run_requests([
            (SqlServer.TaskTypeSql, "DROP TABLE book"),
            (SqlServer.TaskTypeSelectBookPage, (BookQuery(), PageRequest())),
            (SqlServer.TaskTypeSelectWord, ""),
        ])
        self.assertIsNone(result[1])
        self.assertEqual(result[2], ["词条"])
        result = self.worker_tests.run_requests([
            (SqlServer.TaskTypeSelectBookPage, (BookQuery(), PageRequest()))
        ], missing=True)
        self.assertIsNone(result[0])

    def test_real_worker_page_mapping_without_share_id(self):
        self.worker_tests.connection.execute("ALTER TABLE book DROP COLUMN shareId")
        self.worker_tests.connection.commit()
        result = self.worker_tests.run_requests([
            (SqlServer.TaskTypeSelectBookPage, (BookQuery(), PageRequest())),
            (SqlServer.TaskTypeCacheBook, "book"),
        ])
        self.assertEqual(result[0].items[0].shareId, 0)
        self.assertEqual(result[1]["bookList"][0].shareId, 0)


class OnlineFavoritePaginationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_failure_and_malformed_response_retry_same_page(self):
        with patch.object(QtOwner, "ShowLoading"), patch.object(QtOwner, "CloseLoading"), \
                patch.object(QtOwner, "ShowError"), patch.object(BaseListWidget, "ClearTask"), \
                patch("view.user.favorite_view.req.FavoritesReq", side_effect=lambda page, sort: page), \
                patch("view.user.favorite_view.Log.Error"):
            view = FavoriteView()
            self.addCleanup(view.close)
            requests = []
            view.AddHttpTask = lambda request, callback, pending: requests.append((request, callback, pending))
            view.bookList.AddBookByDict = lambda book: view.bookList.ValueChange(view.bookList.verticalScrollBar().maximum())
            view.bookList.UpdatePage(1, 3)
            for payload in ({"st": Status.Error}, {"st": Status.Ok, "data": "invalid"}):
                view.bookList.RequestNextPage()
                self.assertEqual(requests[-1][0], 2)
                self.assertEqual(view.bookList.page, 1)
                self.assertTrue(view.bookList.isLoadingPage)
                _, callback, pending = requests[-1]
                callback(payload, pending)
                self.assertFalse(view.bookList.isLoadingPage)
                self.assertEqual(view.bookList.page, 1)
            view.bookList.RequestNextPage()
            _, callback, pending = requests[-1]
            callback({"st": Status.Ok, "data": json.dumps({"data": {"comics": {
                "docs": [{"_id": "book"}], "page": 2, "pages": 3, "total": 30}}})}, pending)
            self.assertEqual([request[0] for request in requests], [2, 2, 2])
            self.assertEqual(view.bookList.page, 2)
            self.assertFalse(view.bookList.isLoadingPage)
            view.bookList.RequestNextPage()
            self.assertEqual(requests[-1][0], 3)


class SearchAndFavoriteBarUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_favorite_search_bar_card_and_disabled_when_not_local(self):
        with patch.object(BaseListWidget, "ClearTask"):
            view = FavoriteView()
            self.addCleanup(view.close)
            self.assertIsInstance(view.widget, QFrame)
            self.assertEqual(view.widget.property("role"), "card")
            self.assertEqual(view.label.property("role"), "muted")
            self.assertEqual(view.label_2.property("role"), "muted")
            self.assertTrue(view.lineEdit.isClearButtonEnabled())

            view.SetLocal(False)
            self.assertFalse(view.widget.isHidden())
            self.assertFalse(view.lineEdit.isEnabled())
            self.assertFalse(view.label.isEnabled())
            self.assertTrue(view.localWidget.isEnabled())

            view.SetLocal(True)
            self.assertFalse(view.widget.isHidden())
            self.assertTrue(view.lineEdit.isEnabled())
            self.assertTrue(view.label.isEnabled())
            self.assertTrue(view.localWidget.isEnabled())

    def test_search_bar_card_style_and_expand_collapse(self):
        with patch.object(BaseListWidget, "ClearTask"):
            view = SearchView()
            self.addCleanup(view.close)
            self.assertIsInstance(view.searchWidget, QFrame)
            self.assertEqual(view.searchWidget.property("role"), "card")
            self.assertEqual(view.searchLabel1.property("role"), "muted")
            self.assertEqual(view.searchLabel.property("role"), "helpIcon")
            self.assertEqual(view.cateLabel.property("role"), "muted")
            self.assertTrue(view.lineEdit.isClearButtonEnabled())
            self.assertIs(view.cateLabel.parentWidget(), view.searchWidget)
            self.assertIs(view.widget.parentWidget(), view.searchWidget)

            view.resize(900, 600)
            view.show()
            self.app.processEvents()
            collapsed_height = view.searchWidget.height()
            self.assertLess(collapsed_height, view.bookList.height())

            view.CheckShowWidget()
            self.app.processEvents()
            expanded_height = view.searchWidget.height()
            self.assertFalse(view.widget.isHidden())
            self.assertGreater(expanded_height, collapsed_height)

            view.CheckShowWidget()
            self.app.processEvents()
            self.assertTrue(view.widget.isHidden())
            self.assertEqual(view.searchWidget.height(), collapsed_height)


class LocalFavoriteSyncTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self._saved_settings = {}
        for name, val in vars(Setting).items():
            if isinstance(val, SettingValue):
                self._saved_settings[name] = dict(val.__dict__)
        save_patch = patch.object(Setting, "SaveSettingV")
        save_patch.start()
        self.addCleanup(save_patch.stop)
        self.addCleanup(self._restore_settings)
        Setting.UserId.SetValue("u1")
        Setting.IsOpenLocalFavorite.SetValue(True)

    def _restore_settings(self):
        for name, state in self._saved_settings.items():
            getattr(Setting, name).__dict__.update(state)

    @staticmethod
    def _page_payload(book_ids, page, pages, total, limit=20):
        return {
            "st": Status.Ok,
            "data": json.dumps({
                "data": {
                    "comics": {
                        "docs": [{"_id": bid} for bid in book_ids],
                        "limit": limit,
                        "page": page,
                        "pages": pages,
                        "total": total,
                    }
                }
            }),
        }

    def _make_view(self):
        view = FavoriteView()
        self.addCleanup(view.close)
        sql_tasks = []
        http_tasks = []
        view.AddSqlTask = lambda table, data, task_type, callback=None, back_param=None: sql_tasks.append(
            (table, data, task_type, callback, back_param)
        )
        view.AddHttpTask = lambda request, callback=None, back_param=None: http_tasks.append(
            (request, callback, back_param)
        )
        return view, sql_tasks, http_tasks

    def test_da_last_page_match_short_circuits_in_one_request(self):
        with patch.object(QtOwner, "IsCanUseDb", return_value=True), \
                patch.object(BaseListWidget, "ClearTask"), \
                patch("view.user.favorite_view.req.FavoritesReq", side_effect=lambda page, sort: (page, sort)):
            view, sql_tasks, http_tasks = self._make_view()
            view.InitFavorite()
            self.assertEqual(len(sql_tasks), 1)
            _, _, task_type, cb, seq = sql_tasks[0]
            self.assertEqual(task_type, SqlServer.TaskTypeSelectFavorite)

            items = [(f"b{i}", i) for i in range(1, 24)]
            cb({"items": items, "meta": (23, 23)}, seq)
            self.assertEqual(len(http_tasks), 1)
            self.assertEqual(http_tasks[0][0], (2, "da"))

            _, http_cb, back_param = http_tasks[0]
            http_cb(self._page_payload(["b21", "b22", "b23"], page=2, pages=2, total=23), back_param)
            self.assertEqual(len(http_tasks), 1)
            self.assertEqual(len(sql_tasks), 1)
            self.assertEqual(len(view.allFavoriteIds), 23)
            self.assertTrue(view.isLocal)

    def test_da_last_page_incremental_append_avoids_rescanning_earlier_pages(self):
        with patch.object(QtOwner, "IsCanUseDb", return_value=True), \
                patch.object(BaseListWidget, "ClearTask"), \
                patch("view.user.favorite_view.req.FavoritesReq", side_effect=lambda page, sort: (page, sort)):
            view, sql_tasks, http_tasks = self._make_view()
            view.InitFavorite()
            _, _, _, cb, seq = sql_tasks.pop()
            # 22 local items (pages=2, remainder=2 on page 2); remote added 20 new items -> total=42, pages=3
            items = [(f"b{i}", i) for i in range(1, 23)]
            cb({"items": items, "meta": (22, 22)}, seq)
            self.assertEqual(http_tasks[-1][0], (2, "da"))

            _, http_cb, bp = http_tasks[-1]
            page2_ids = [f"b{i}" for i in range(21, 41)]
            http_cb(self._page_payload(page2_ids, page=2, pages=3, total=42), bp)
            self.assertEqual(http_tasks[-1][0], (3, "da"))

            _, http_cb, bp = http_tasks[-1]
            http_cb(self._page_payload(["b41", "b42"], page=3, pages=3, total=42), bp)
            # Only page 2 and page 3 fetched (never re-fetched page 1!)
            self.assertEqual([req[0] for req in http_tasks], [(2, "da"), (3, "da")])
            self.assertEqual(len(view.allFavoriteIds), 42)
            self.assertEqual(view.allFavoriteIds["b42"], 42)
            self.assertEqual(view.maxSortId, 42)
            update_tasks = [t for t in sql_tasks if t[2] == SqlServer.TaskTypeUpdateFavorite]
            self.assertEqual(len(update_tasks), 1)
            self.assertEqual(len(update_tasks[0][1]["rows"]), 20)
            self.assertEqual(update_tasks[0][1]["rows"][0], ("b23", 23))
            self.assertEqual(update_tasks[0][1]["rows"][-1], ("b42", 42))
            self.assertEqual(update_tasks[0][1]["sync_meta"], (42, 42))

    def test_da_last_page_detects_equal_total_replacement_and_hidden_delete_then_full_resyncs(self):
        with patch.object(QtOwner, "IsCanUseDb", return_value=True), \
                patch.object(BaseListWidget, "ClearTask"), \
                patch("view.user.favorite_view.req.FavoritesReq", side_effect=lambda page, sort: (page, sort)):
            # 1) Equal total replacement (old item deleted, new item added on last page)
            view, sql_tasks, http_tasks = self._make_view()
            view.InitFavorite()
            _, _, _, cb, seq = sql_tasks.pop()
            items = [(f"b{i}", i) for i in range(1, 23)]
            cb({"items": items, "meta": (22, 22)}, seq)
            self.assertEqual(http_tasks[-1][0], (2, "da"))

            _, http_cb, bp = http_tasks[-1]
            http_cb(self._page_payload(["b22", "new1"], page=2, pages=2, total=22), bp)
            # Must fall back to full sync starting at page 1
            self.assertEqual(http_tasks[-1][0], (1, "da"))

            _, http_cb, bp = http_tasks[-1]
            http_cb(self._page_payload([f"b{i}" for i in range(2, 22)], page=1, pages=2, total=22), bp)
            self.assertEqual(http_tasks[-1][0], (2, "da"))
            _, http_cb, bp = http_tasks[-1]
            http_cb(self._page_payload(["b22", "new1"], page=2, pages=2, total=22), bp)

            self.assertNotIn("b1", view.allFavoriteIds)
            self.assertEqual(view.allFavoriteIds["new1"], 22)
            update_tasks = [t for t in sql_tasks if t[2] == SqlServer.TaskTypeUpdateFavorite]
            self.assertEqual(len(update_tasks), 1)
            self.assertEqual(update_tasks[0][1]["delete_ids"], ["b1"])
            self.assertEqual(update_tasks[0][1]["sync_meta"], (22, 22))

            # 2) Hidden delete + more adds (total 22 -> 23, delta=+1, but 2 new items appear on page 2)
            view2, sql_tasks2, http_tasks2 = self._make_view()
            view2.InitFavorite()
            _, _, _, cb2, seq2 = sql_tasks2.pop()
            cb2({"items": items, "meta": (22, 22)}, seq2)
            _, http_cb2, bp2 = http_tasks2[-1]
            http_cb2(self._page_payload(["b22", "new1", "new2"], page=2, pages=2, total=23), bp2)
            # Delta mismatch (2 new != delta 1) -> must fall back to page 1!
            self.assertEqual(http_tasks2[-1][0], (1, "da"))

    def test_remote_total_greater_than_unique_docs_short_circuits_on_reopen_and_tracks_local_edits(self):
        # Simulates PicACG returning {'limit': 20, 'page': 1, 'pages': 2, 'total': 24} while unique docs is 23
        conn = sqlite3.connect(":memory:")
        self.addCleanup(conn.close)
        conn.execute("CREATE TABLE favorite (id VARCHAR, user VARCHAR, sortId BIGINT)")
        conn.execute("CREATE UNIQUE INDEX id_user ON favorite (id, user)")
        sql_server = SqlServer.__new__(SqlServer)

        with patch.object(QtOwner, "IsCanUseDb", return_value=True), \
                patch.object(BaseListWidget, "ClearTask"), \
                patch("view.user.favorite_view.req.FavoritesReq", side_effect=lambda page, sort: (page, sort)):
            view, sql_tasks, http_tasks = self._make_view()

            def run_sql_tasks():
                while sql_tasks:
                    _, data, task_type, callback, back_param = sql_tasks.pop(0)
                    if task_type == SqlServer.TaskTypeSelectFavorite:
                        res = sql_server._SelectFavoriteIds(conn, data, 0)
                        if callback:
                            callback(res, back_param)
                    elif task_type == SqlServer.TaskTypeUpdateFavorite:
                        sql_server._UpdateFavorite(conn, data, 0)

            # 1) Initial full sync (empty DB -> starts at page 1): total=24, unique docs=23
            view.InitFavorite()
            run_sql_tasks()
            self.assertEqual(http_tasks[0][0], (1, "da"))
            _, http_cb, bp = http_tasks.pop(0)
            http_cb(self._page_payload([f"b{i}" for i in range(1, 21)], page=1, pages=2, total=24), bp)
            _, http_cb, bp = http_tasks.pop(0)
            http_cb(self._page_payload(["b20", "b21", "b22", "b23"], page=2, pages=2, total=24), bp)
            run_sql_tasks()
            self.assertEqual(len(view.allFavoriteIds), 23)
            self.assertEqual(view.allFavoriteIds["b23"], 23)

            # 2) Reopen app: probes last page (2) directly, total=24 matches meta -> short-circuits!
            view2, sql_tasks2, http_tasks2 = self._make_view()
            view2.InitFavorite()
            _, data, _, cb, seq = sql_tasks2.pop(0)
            cb(sql_server._SelectFavoriteIds(conn, data, 0), seq)
            self.assertEqual(http_tasks2[0][0], (2, "da"))
            _, http_cb2, bp2 = http_tasks2[0]
            http_cb2(self._page_payload(["b20", "b21", "b22", "b23"], page=2, pages=2, total=24), bp2)
            self.assertEqual(len(http_tasks2), 1)
            self.assertEqual(sql_tasks2, [])

            # 3) Local add increments expected remote_total (24 -> 25), next reopen still short-circuits
            view2.AddFavorites("b24")
            _, data, _, _, _ = sql_tasks2.pop(0)
            sql_server._UpdateFavorite(conn, data, 0)
            view3, sql_tasks3, http_tasks3 = self._make_view()
            view3.InitFavorite()
            _, data, _, cb3, seq3 = sql_tasks3.pop(0)
            cb3(sql_server._SelectFavoriteIds(conn, data, 0), seq3)
            self.assertEqual(http_tasks3[0][0], (2, "da"))
            _, http_cb3, bp3 = http_tasks3[0]
            http_cb3(self._page_payload(["b20", "b21", "b22", "b23", "b24"], page=2, pages=2, total=25), bp3)
            self.assertEqual(len(http_tasks3), 1)
            self.assertEqual(sql_tasks3, [])

            # 4) Remote delete (total 25 -> 24) falls back to full sync from page 1
            view4, sql_tasks4, http_tasks4 = self._make_view()
            view4.InitFavorite()
            _, data, _, cb4, seq4 = sql_tasks4.pop(0)
            cb4(sql_server._SelectFavoriteIds(conn, data, 0), seq4)
            _, http_cb4, bp4 = http_tasks4[0]
            http_cb4(self._page_payload(["b21", "b22", "b23", "b24"], page=2, pages=2, total=24), bp4)
            self.assertEqual(http_tasks4[-1][0], (1, "da"))

    def test_sync_failure_preserves_local_state_and_reinit_ignores_stale_callbacks(self):
        with patch.object(QtOwner, "IsCanUseDb", return_value=True), \
                patch.object(BaseListWidget, "ClearTask"), \
                patch("view.user.favorite_view.req.FavoritesReq", side_effect=lambda page, sort: (page, sort)), \
                patch("view.user.favorite_view.Log.Error"):
            view, sql_tasks, http_tasks = self._make_view()
            view.InitFavorite()
            _, _, _, cb, seq1 = sql_tasks.pop()
            cb([("a", 1), ("b", 2)], seq1)

            # Fail probe/full until resetCnt is exhausted
            for _ in range(5):
                _, http_cb, bp = http_tasks[-1]
                http_cb({"st": Status.Error}, bp)

            self.assertFalse(view.isLocal)
            self.assertEqual(view.allFavoriteIds, {"a": 1, "b": 2})
            self.assertEqual(sql_tasks, [])

            # Re-init resets resetCnt & invalidates stale callbacks
            view.InitFavorite()
            self.assertEqual(view.resetCnt, 5)
            _, _, _, cb2, seq2 = sql_tasks.pop()
            cb([("stale", 99)], seq1)
            self.assertEqual(view.allFavoriteIds, {"a": 1, "b": 2})
            cb2([("old", 1)], seq2)
            self.assertEqual(view.allFavoriteIds, {"old": 1})
            _, http_cb, bp_fresh = http_tasks[-1]
            http_cb(self._page_payload(["ignored"], page=1, pages=1, total=1), bp)
            self.assertEqual(view.allFavoriteIds, {"old": 1})
            http_cb(self._page_payload([], page=1, pages=0, total=0), bp_fresh)
            self.assertEqual(view.allFavoriteIds, {})
            update_tasks = [t for t in sql_tasks if t[2] == SqlServer.TaskTypeUpdateFavorite]
            self.assertEqual(len(update_tasks), 1)
            self.assertEqual(update_tasks[0][1]["delete_ids"], ["old"])
            self.assertEqual(update_tasks[0][1]["sync_meta"], (0, 0))


if __name__ == "__main__":
    unittest.main()
