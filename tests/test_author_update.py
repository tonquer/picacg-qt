import json
import os
from pathlib import Path
import sqlite3
import sys
import time
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.modules.setdefault("images_rc", ModuleType("images_rc"))

from PySide6.QtWidgets import QApplication

from config.setting import Setting, SettingValue
from qt_owner import QtOwner
from server import req
from server.book_mapping import DbBook
from server.book_query import normalize_author
from server.sql_server import SqlServer
from tools.str import Str
from tools.user import User
from view.user.author_update_view import AuthorUpdateView
from view.user.local_favorite_db import LocalFavoriteDb


def _iso_days_ago(days):
    ts = int(time.time()) - days * 24 * 3600
    return time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(ts))


class _FakeLocalDb:
    def __init__(self, books=None, async_mode=True):
        self.books = list(books or [])
        self.async_mode = async_mode

    def QueryFavorites(self, criteria):
        return list(self.books)

    def QueryFavoritesAsync(self, criteria, callback, errorCallback=None):
        if self.async_mode:
            callback(list(self.books))
        else:
            callback(list(self.books))


def _make_book_db():
    conn = sqlite3.connect(":memory:")
    fields = vars(DbBook())
    conn.execute("CREATE TABLE book ({})".format(",".join(fields)))
    conn.execute("CREATE TABLE favorite (id VARCHAR, user VARCHAR, sortId BIGINT)")
    conn.execute("CREATE TABLE category (bookId VARCHAR, category INT)")
    conn.execute("CREATE TABLE system (id VARCHAR PRIMARY KEY, size INT, time VARCHAR, sub_version BIGINT)")
    conn.execute("INSERT INTO system VALUES ('v1.5.6', 0, '', 0)")
    return conn


def _insert_book(conn, book_id, title, author, updated_at, categories="全彩", pages=24, created_at=""):
    values = dict(vars(DbBook()))
    values.update(
        id=book_id,
        title=title,
        author=author,
        updated_at=updated_at,
        created_at=created_at or updated_at,
        categories=categories,
        pages=pages,
        totalLikes=10,
        likesCount=10,
    )
    conn.execute(
        "INSERT INTO book VALUES ({})".format(",".join("?" for _ in values)),
        tuple(values.values()),
    )


class SqlAuthorUpdatesTests(unittest.TestCase):
    def setUp(self):
        self.conn = _make_book_db()
        self.addCleanup(self.conn.close)
        self.server = SqlServer.__new__(SqlServer)

    def test_normalize_author_filters_placeholders_and_normalizes_script(self):
        self.assertEqual(normalize_author(" 水龍敬 "), "水龙敬")
        self.assertEqual(normalize_author("  Byoru  "), "byoru")
        for placeholder in ("", "  ", "无", "無", "未知", "不明", "佚名", "N/A", "Unknown", "none"):
            self.assertEqual(normalize_author(placeholder), "")

    def test_select_author_updates_merges_db_favorites_and_invalidates_cache(self):
        recent = _iso_days_ago(2)
        _insert_book(self.conn, "b1", "Fav Work", "水龍敬", _iso_days_ago(40))
        _insert_book(self.conn, "b2", "New Work", " 水龙敬 ", recent)
        _insert_book(self.conn, "b3", "Missing Author Fav", "Byoru", _iso_days_ago(20))
        _insert_book(self.conn, "b4", "Byoru New", "byoru", recent)
        _insert_book(self.conn, "b5", "Unrelated", "未知", recent)
        self.conn.execute("INSERT INTO favorite VALUES ('b1', 'user1', 10)")

        res = self.server._SelectAuthorUpdates(
            self.conn,
            {
                "authors": {"unknown": "未知"},
                "favorite_ids": ["b3"],
                "db_favorite_user": "user1",
                "missing_author_ids": ["b3"],
                "include_meta": True,
            },
            0,
        )
        self.assertEqual(res["db_favorite_count"], 1)
        self.assertEqual(res["favorite_ids"], {"b1", "b3"})
        self.assertEqual(set(res["authors"].keys()), {"水龙敬", "byoru"})
        self.assertEqual({b.id for b in res["books"]}, {"b1", "b2", "b3", "b4"})
        self.assertEqual(res["book_is_fav"], {"b1", "b3"})
        self.assertEqual(res["total"], 4)

        # Cached snapshot supports fast filtering & paging without resending authors/favorites
        res_filtered = self.server._SelectAuthorUpdates(
            self.conn,
            {
                "use_cached_snapshot": True,
                "hide_favorite": True,
                "search_keywords": ["byoru"],
                "page": 1,
                "page_size": 10,
            },
            0,
        )
        self.assertEqual([b.id for b in res_filtered["books"]], ["b4"])
        self.assertEqual(res_filtered["total"], 1)

        # Author facets sorted by latest update time descending and keep unselected authors visible
        _insert_book(self.conn, "b_newest", "Newest", "Byoru", _iso_days_ago(0))
        res_author = self.server._SelectAuthorUpdates(
            self.conn,
            {
                "use_cached_snapshot": True,
                "selected_authors": ["水龙敬"],
                "page": 1,
                "page_size": 10,
            },
            0,
        )
        self.assertEqual({b.id for b in res_author["books"]}, {"b1", "b2"})
        self.assertEqual(res_author["author_facets"][0][0], "byoru")
        self.assertEqual([f[0] for f in res_author["author_facets"]], ["byoru", "水龙敬"])
        self.assertEqual(res_author["author_facet_total"], 2)

        # Add a new author via _UpdateBookInfo and confirm author index cache is invalidated
        new_book = DbBook()
        new_book.id = "b6"
        new_book.title = "Fresh Author Work"
        new_book.author = "FreshArtist"
        new_book.updated_at = recent
        new_book.created_at = recent
        self.server._UpdateBookInfo(self.conn, ([new_book], int(time.time()), 1), 0)

        res2 = self.server._SelectAuthorUpdates(
            self.conn,
            {"authors": {"freshartist": "FreshArtist"}, "favorite_ids": [], "db_favorite_user": ""},
            0,
        )
        self.assertEqual([b.id for b in res2["books"]], ["b6"])

    def test_local_favorite_db_load_author_summary_runs_in_sql_layer(self):
        conn = sqlite3.connect(":memory:")
        self.addCleanup(conn.close)
        conn.execute("CREATE TABLE favorite (bookId VARCHAR PRIMARY KEY, author VARCHAR, tick INT)")
        conn.executemany(
            "INSERT INTO favorite VALUES (?, ?, ?)",
            [
                ("f1", "水龍敬", 300),
                ("f2", "水龙敬 ", 200),
                ("f3", "", 150),
                ("f4", "未知", 100),
                ("f5", "Byoru", 50),
            ],
        )
        summary = LocalFavoriteDb._LoadAuthorSummaryImpl(conn)
        self.assertEqual(summary["favorite_ids"], {"f1", "f2", "f3", "f4", "f5"})
        self.assertEqual(summary["authors"], {"水龙敬": "水龍敬", "byoru": "Byoru"})
        self.assertEqual(summary["author_count"], {"水龙敬": 2, "byoru": 1})
        self.assertEqual(summary["missing_author_ids"], {"f3", "f4"})


class _FakeOwner:
    def __init__(self, local_books=None):
        self.localFavoriteView = SimpleNamespace(db=_FakeLocalDb(local_books))
        self.msgLabel = SimpleNamespace(ShowError=lambda *a, **kw: None, ShowMsg=lambda *a, **kw: None)
        self.navigationWidget = SimpleNamespace(IsInFilter=lambda *a, **kw: False)


class AuthorUpdateViewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self._saved_settings = {}
        for name, val in vars(Setting).items():
            if isinstance(val, SettingValue):
                self._saved_settings[name] = dict(val.__dict__)
        self.addCleanup(self._restore_settings)

        self._saved_login = User().isLogin
        self._saved_use_db = QtOwner().isUseDb
        self._saved_can_db = QtOwner().canUseDb
        self._saved_owner_ref = QtOwner()._owner
        self._saved_request_gen = QtOwner().requestGeneration
        self.addCleanup(self._restore_globals)

        patcher = patch.object(Setting, "SaveSettingV", return_value=None)
        patcher.start()
        self.addCleanup(patcher.stop)

        Setting.AuthorUpdateLastTick.SetValue(0)
        Setting.UserId.SetValue("user1")

    def _restore_settings(self):
        for name, state in self._saved_settings.items():
            getattr(Setting, name).__dict__.clear()
            getattr(Setting, name).__dict__.update(state)

    def _restore_globals(self):
        User().isLogin = self._saved_login
        QtOwner().isUseDb = self._saved_use_db
        QtOwner().canUseDb = self._saved_can_db
        QtOwner()._owner = self._saved_owner_ref
        QtOwner().requestGeneration = self._saved_request_gen

    def _make_view(self, local_books=None):
        self._fake_owner = _FakeOwner(local_books)
        QtOwner().SetOwner(self._fake_owner)
        view = AuthorUpdateView()
        self.addCleanup(self._cleanup_view, view)
        return view

    def _cleanup_view(self, view):
        view.bookList.clear()
        view.deleteLater()
        self.app.processEvents()

    def test_local_db_with_db_favorites_uses_zero_http_requests(self):
        conn = _make_book_db()
        self.addCleanup(conn.close)
        recent = _iso_days_ago(3)
        _insert_book(conn, "fav1", "Old Fav", "AuthorA", _iso_days_ago(50))
        _insert_book(conn, "new1", "Brand New", "AuthorA", recent, categories="全彩,同人", pages=32)
        conn.execute("INSERT INTO favorite VALUES ('fav1', 'user1', 1)")

        User().isLogin = True
        QtOwner().isUseDb = True
        QtOwner().canUseDb = True
        Setting.IsOpenLocalFavorite.SetValue(True)
        Setting.AuthorUpdateLastTick.SetValue(int(time.time()) - 10 * 24 * 3600)

        view = self._make_view([])
        http_calls = []
        sql_calls = []
        sql_server = SqlServer.__new__(SqlServer)

        def fake_add_http(request, cb=None, backParam=None, cleanFlag=""):
            http_calls.append(request)

        def fake_add_sql(table, data, taskType, cb=None, backParam=None):
            sql_calls.append((table, taskType, data))
            res = sql_server._SelectAuthorUpdates(conn, data, 0)
            cb(res, backParam)

        with patch.object(view, "AddHttpTask", side_effect=fake_add_http), \
             patch.object(view, "AddSqlTask", side_effect=fake_add_sql), \
             patch.object(view, "ClearTask"):
            view.Refresh()

        self.assertEqual(http_calls, [])
        self.assertEqual(len(sql_calls), 1)
        self.assertEqual(sql_calls[0][1], SqlServer.TaskTypeSelectAuthorUpdates)
        self.assertEqual(view._totalCount, 1)
        self.assertEqual(view.bookList.count(), 1)
        card = view.bookList.itemWidget(view.bookList.item(0))
        self.assertEqual(card.id, "new1")
        self.assertEqual(card.categoryLabel.text(), "AuthorA")
        self.assertIn("本地书库", view.msgLabel.text())

        # Changing filter / search in DB mode dispatches cached snapshot query without HTTP
        with patch.object(view, "AddHttpTask", side_effect=fake_add_http), \
             patch.object(view, "AddSqlTask", side_effect=fake_add_sql):
            view.rangeBox.setCurrentIndex(3)  # 全部
        self.assertEqual(len(sql_calls), 2)
        self.assertTrue(sql_calls[1][2].get("use_cached_snapshot"))
        self.assertEqual(view._totalCount, 2)
        self.assertEqual(view.bookList.count(), 2)
        favCard = view.bookList.itemWidget(view.bookList.item(1))
        self.assertEqual(favCard.id, "fav1")
        self.assertEqual(favCard.categoryLabel.text(), "AuthorA · 已收藏")

    def test_local_db_without_login_still_works_for_local_favorites(self):
        conn = _make_book_db()
        self.addCleanup(conn.close)
        recent = _iso_days_ago(1)
        _insert_book(conn, "local_new", "Offline New", "ArtistX", recent)

        User().isLogin = False
        QtOwner().isUseDb = True
        QtOwner().canUseDb = True
        Setting.IsOpenLocalFavorite.SetValue(False)

        local_fav = SimpleNamespace(id="local1", author="ArtistX")
        view = self._make_view([local_fav])
        http_calls = []
        sql_server = SqlServer.__new__(SqlServer)

        def fake_add_sql(table, data, taskType, cb=None, backParam=None):
            res = sql_server._SelectAuthorUpdates(conn, data, 0)
            cb(res, backParam)

        with patch.object(view, "AddHttpTask", side_effect=lambda *a, **kw: http_calls.append(a)), \
             patch.object(view, "AddSqlTask", side_effect=fake_add_sql), \
             patch.object(view, "ClearTask"):
            view.Refresh()

        self.assertEqual(http_calls, [])
        self.assertEqual(view._totalCount, 1)
        self.assertEqual(view.bookList.count(), 1)
        self.assertEqual(view.bookList.itemWidget(view.bookList.item(0)).id, "local_new")
        self.assertTrue(view._usedLocalDb)

    def test_local_db_without_local_favorite_cache_uses_capped_http_favs_and_local_db_authors(self):
        conn = _make_book_db()
        self.addCleanup(conn.close)
        recent = _iso_days_ago(2)
        _insert_book(conn, "db_work", "DB Work", "Author1", recent)

        User().isLogin = True
        QtOwner().isUseDb = True
        QtOwner().canUseDb = True
        Setting.IsOpenLocalFavorite.SetValue(False)

        view = self._make_view([])
        view.favLimitSpin.setValue(2)
        http_reqs = []
        sql_server = SqlServer.__new__(SqlServer)
        sql_count = 0

        def fake_add_http(request, cb=None, backParam=None, cleanFlag=""):
            http_reqs.append(request)
            page = backParam[1]
            payload = {
                "data": {
                    "comics": {
                        "pages": 100,
                        "docs": [{"_id": f"f{page}", "author": f"Author{page}"}],
                    }
                }
            }
            cb({"st": Str.Ok, "data": json.dumps(payload)}, backParam)

        def fake_add_sql(table, data, taskType, cb=None, backParam=None):
            nonlocal sql_count
            sql_count += 1
            res = sql_server._SelectAuthorUpdates(conn, data, 0)
            cb(res, backParam)

        with patch.object(view, "AddHttpTask", side_effect=fake_add_http), \
             patch.object(view, "AddSqlTask", side_effect=fake_add_sql), \
             patch.object(view, "ClearTask"):
            view.Refresh()

        # Only capped favorite pages requested via HTTP; zero author HTTP searches
        self.assertEqual(len(http_reqs), 2)
        self.assertTrue(all(isinstance(r, req.FavoritesReq) for r in http_reqs))
        self.assertEqual(sql_count, 1)
        self.assertEqual(view._totalCount, 1)
        self.assertEqual(view.bookList.count(), 1)
        self.assertEqual(view.bookList.itemWidget(view.bookList.item(0)).id, "db_work")
        self.assertTrue(view._favTruncated)
        self.assertIn("本地书库", view.msgLabel.text())

    def test_local_db_failure_falls_back_to_online_mode(self):
        User().isLogin = True
        QtOwner().isUseDb = True
        QtOwner().canUseDb = True
        Setting.IsOpenLocalFavorite.SetValue(False)

        view = self._make_view([])
        recent = _iso_days_ago(1)
        http_reqs = []

        def fake_add_http(request, cb=None, backParam=None, cleanFlag=""):
            http_reqs.append(request)
            if isinstance(request, req.FavoritesReq):
                payload = {"data": {"comics": {"pages": 1, "docs": [{"_id": "f1", "author": "FallbackAuthor"}]}}}
            else:
                payload = {
                    "data": {
                        "comics": {
                            "docs": [{
                                "_id": "online1",
                                "title": "Online Work",
                                "author": "FallbackAuthor",
                                "updated_at": recent,
                                "categories": ["全彩"],
                            }]
                        }
                    }
                }
            cb({"st": Str.Ok, "data": json.dumps(payload)}, backParam)

        def fake_add_sql(table, data, taskType, cb=None, backParam=None):
            cb(None, backParam)

        with patch.object(view, "AddHttpTask", side_effect=fake_add_http), \
             patch.object(view, "AddSqlTask", side_effect=fake_add_sql), \
             patch.object(view, "ClearTask"):
            view.Refresh()

        self.assertFalse(view._running)
        self.assertEqual(view._filteredIds, ["online1"])
        self.assertEqual(sum(isinstance(r, req.AdvancedSearchReq) for r in http_reqs), 1)

    def test_online_mode_caps_favorite_pages_and_prioritizes_authors_with_single_req(self):
        User().isLogin = True
        QtOwner().isUseDb = False
        QtOwner().canUseDb = False

        # Local favorites: AuthorTop appears 3 times; AuthorB appears 2 times; AuthorC/D/E appear 1 time
        local_books = [
            SimpleNamespace(id="l1", author="AuthorC"),
            SimpleNamespace(id="l2", author="AuthorTop"),
            SimpleNamespace(id="l3", author="AuthorTop"),
            SimpleNamespace(id="l4", author="AuthorTop"),
            SimpleNamespace(id="l5", author="AuthorB"),
            SimpleNamespace(id="l6", author="AuthorB"),
            SimpleNamespace(id="l7", author="AuthorD"),
            SimpleNamespace(id="l8", author="未知"),
        ]
        view = self._make_view(local_books)
        view.favLimitSpin.setValue(2)
        view.authorLimitSpin.setValue(2)

        recent = _iso_days_ago(2)
        fav_reqs = []
        adv_authors = []
        author_search_reqs = []

        def fake_add_http(request, cb=None, backParam=None, cleanFlag=""):
            if isinstance(request, req.FavoritesReq):
                fav_reqs.append(backParam[1])
                page = backParam[1]
                payload = {
                    "data": {
                        "comics": {
                            "pages": 50,
                            "docs": [{"_id": f"c{page}", "author": f"CloudOnly{page}"}],
                        }
                    }
                }
                cb({"st": Str.Ok, "data": json.dumps(payload)}, backParam)
            elif isinstance(request, req.AdvancedSearchReq):
                author = backParam[1]
                adv_authors.append(author)
                payload = {
                    "data": {
                        "comics": {
                            "docs": [{
                                "_id": f"work_{author}",
                                "title": f"Work by {author}",
                                "author": author,
                                "updated_at": recent,
                                "categories": ["单行本"],
                            }]
                        }
                    }
                }
                cb({"st": Str.Ok, "data": json.dumps(payload)}, backParam)
            else:
                author_search_reqs.append(request)

        with patch.object(view, "AddHttpTask", side_effect=fake_add_http), \
             patch.object(view, "ClearTask"):
            view.Refresh()

        self.assertEqual(fav_reqs, [1, 2])
        self.assertEqual(author_search_reqs, [])
        self.assertEqual(adv_authors, ["AuthorTop", "AuthorB"])
        self.assertTrue(view._favTruncated)
        self.assertTrue(view._authorTruncated)
        self.assertEqual(set(view._filteredIds), {"work_AuthorTop", "work_AuthorB"})
        self.assertIn("2/6", view.msgLabel.text())

    def test_local_db_empty_favorite_table_falls_back_to_http_favs_then_queries_db(self):
        conn = _make_book_db()
        self.addCleanup(conn.close)
        recent = _iso_days_ago(2)
        _insert_book(conn, "db_after_http", "DB After HTTP Fav", "CloudArtist", recent)

        User().isLogin = True
        QtOwner().isUseDb = True
        QtOwner().canUseDb = True
        Setting.IsOpenLocalFavorite.SetValue(True)

        view = self._make_view([])
        sql_server = SqlServer.__new__(SqlServer)
        http_reqs = []
        sql_calls = []

        def fake_add_http(request, cb=None, backParam=None, cleanFlag=""):
            http_reqs.append(request)
            payload = {"data": {"comics": {"pages": 1, "docs": [{"_id": "cf1", "author": "CloudArtist"}]}}}
            cb({"st": Str.Ok, "data": json.dumps(payload)}, backParam)

        def fake_add_sql(table, data, taskType, cb=None, backParam=None):
            sql_calls.append(data.get("db_favorite_user"))
            res = sql_server._SelectAuthorUpdates(conn, data, 0)
            cb(res, backParam)

        with patch.object(view, "AddHttpTask", side_effect=fake_add_http), \
             patch.object(view, "AddSqlTask", side_effect=fake_add_sql), \
             patch.object(view, "ClearTask"):
            view.Refresh()

        self.assertEqual(sql_calls, ["user1", ""])
        self.assertEqual(len(http_reqs), 1)
        self.assertIsInstance(http_reqs[0], req.FavoritesReq)
        self.assertEqual(view._totalCount, 1)
        self.assertEqual(view.bookList.count(), 1)
        self.assertEqual(view.bookList.itemWidget(view.bookList.item(0)).id, "db_after_http")
        self.assertTrue(view._usedLocalDb)

    def test_render_paginates_large_results(self):
        User().isLogin = True
        QtOwner().isUseDb = True
        QtOwner().canUseDb = True
        view = self._make_view([])
        view.PAGE_SIZE = 3
        view._authorTotal = 1
        view._usedLocalDb = True
        recent = _iso_days_ago(1)
        for idx in range(7):
            b = DbBook()
            b.id = f"b{idx}"
            b.title = f"Title {idx}"
            b.author = "Artist"
            b.updated_at = recent
            view._books[b.id] = b
            view._bookTick[b.id] = int(time.time()) - idx * 60
            view._bookAuthor[b.id] = "Artist"

        view.Render()
        self.assertEqual(view.bookList.count(), 3)
        self.assertEqual(view.bookList.page, 1)
        self.assertEqual(view.bookList.pages, 3)

        view.LoadNextPage()
        self.assertEqual(view.bookList.count(), 6)
        self.assertEqual(view.bookList.page, 2)

        view.LoadNextPage()
        self.assertEqual(view.bookList.count(), 7)
        self.assertEqual(view.bookList.page, 3)

        # Jump back to page 2
        view.spinBox.setValue(2)
        view.JumpPage()
        self.assertEqual(view.bookList.count(), 3)
        self.assertEqual(view.bookList.page, 2)
        self.assertIn("2/3", view.pages.text())

    def test_ui_layout_and_search_filtering(self):
        User().isLogin = True
        QtOwner().isUseDb = True
        QtOwner().canUseDb = True
        view = self._make_view([])

        # Row 0: search card; Row 1: bookList layout; Row 2: bottom conditions & msgLabel layout
        self.assertIs(view.gridLayout_2.itemAtPosition(0, 0).widget(), view.widget)
        self.assertEqual(view.widget.property("role"), "card")
        self.assertIs(view.gridLayout_3.itemAtPosition(0, 0).widget(), view.bookList)
        self.assertIs(view.gridLayout_2.itemAtPosition(1, 0).layout(), view.gridLayout_3)
        self.assertIs(view.gridLayout_2.itemAtPosition(2, 0).layout(), view.gridLayout_4)
        self.assertIs(view.lineEdit.parent(), view.widget)
        self.assertIs(view.refreshButton.parent(), view.widget)
        # msgLabel at rightmost of authorFilterBarLayout; onlineLimitWidget directly right of rangeBox
        self.assertEqual(view.authorFilterBarLayout.indexOf(view.msgLabel), view.authorFilterBarLayout.count() - 1)
        self.assertEqual(view.horizontalLayout.indexOf(view.onlineLimitWidget), view.horizontalLayout.indexOf(view.rangeBox) + 1)

        view._authorTotal = 2
        view._usedLocalDb = True
        recent = _iso_days_ago(1)

        b1 = DbBook()
        b1.id = "s1"
        b1.title = "水龙敬乐园"
        b1.author = "水龙敬"
        b1.categories = "全彩,同人"
        b1.updated_at = recent

        b2 = DbBook()
        b2.id = "s2"
        b2.title = "Cosplay Collection"
        b2.author = "Byoru"
        b2.categories = "Cosplay"
        b2.updated_at = recent

        view._books = {"s1": b1, "s2": b2}
        view._bookTick = {"s1": int(time.time()) - 60, "s2": int(time.time()) - 120}
        view._bookAuthor = {"s1": "水龙敬", "s2": "Byoru"}

        view.Render()
        self.assertEqual(view._filteredIds, ["s1", "s2"])

        # Traditional Chinese + category keyword filter
        view.lineEdit.setText("水龍敬 同人")
        view._FlushSearchText()
        self.assertEqual(view._filteredIds, ["s1"])
        self.assertEqual(view.bookList.count(), 1)

        # Case-insensitive author/title filter
        view.lineEdit.setText("byoru")
        view._FlushSearchText()
        self.assertEqual(view._filteredIds, ["s2"])

        # retranslateUi retains summary and page text
        view.retranslateUi(view)
        self.assertIn("本地书库", view.msgLabel.text())
        self.assertIn("1/1", view.pages.text())

    def test_author_filter_panel_is_lazy_sorted_by_recent_and_applies_on_confirm(self):
        conn = _make_book_db()
        self.addCleanup(conn.close)
        _insert_book(conn, "a1", "Old By A", "AuthorA", _iso_days_ago(5))
        _insert_book(conn, "b1", "New By B", "AuthorB", _iso_days_ago(1))
        _insert_book(conn, "b2", "Mid By B", "AuthorB", _iso_days_ago(3))
        conn.execute("INSERT INTO favorite VALUES ('a1', 'user1', 1)")
        conn.execute("INSERT INTO favorite VALUES ('b1', 'user1', 2)")

        User().isLogin = True
        QtOwner().isUseDb = True
        QtOwner().canUseDb = True
        Setting.IsOpenLocalFavorite.SetValue(True)

        view = self._make_view([])
        sql_server = SqlServer.__new__(SqlServer)
        sql_calls = []

        def fake_add_sql(table, data, taskType, cb=None, backParam=None):
            sql_calls.append(dict(data))
            res = sql_server._SelectAuthorUpdates(conn, data, 0)
            cb(res, backParam)

        with patch.object(view, "AddSqlTask", side_effect=fake_add_sql), \
             patch.object(view, "ClearTask"):
            view.Refresh()

        # Collapsed by default: lazy panel creates 0 checkboxes until expanded
        self.assertTrue(view.authorScrollArea.isHidden())
        self.assertEqual(view._authorBoxes, {})
        self.assertEqual([f[0] for f in view._authorFacets], ["authorb", "authora"])

        # Expand builds checkboxes sorted by latest update time
        view.ToggleAuthorFilter()
        self.assertFalse(view.authorScrollArea.isHidden())
        self.assertEqual(list(view._authorBoxes.keys()), ["authorb", "authora"])
        self.assertEqual(len(sql_calls), 1)

        # Checking a box does NOT trigger query until clicking confirm (saveButton)
        view._authorBoxes["authora"].setChecked(True)
        self.assertEqual(len(sql_calls), 1)

        with patch.object(view, "AddSqlTask", side_effect=fake_add_sql):
            view.ApplyAuthorFilter()

        self.assertEqual(len(sql_calls), 2)
        self.assertEqual(sql_calls[1]["selected_authors"], ["authora"])
        self.assertEqual(view._totalCount, 1)
        self.assertEqual(view.bookList.count(), 1)
        self.assertEqual(view.bookList.itemWidget(view.bookList.item(0)).id, "a1")
        self.assertIn("已选择 1 位作者", view.authorNumLabel.text())

        # Select all then uncheck 1 still applies remaining selection cleanly
        view.ToggleSelectAllAuthors()
        self.assertTrue(all(b.isChecked() for b in view._authorBoxes.values()))
        view._authorBoxes["authora"].setChecked(False)
        with patch.object(view, "AddSqlTask", side_effect=fake_add_sql):
            view.ApplyAuthorFilter()
        self.assertEqual(sql_calls[2]["selected_authors"], ["authorb"])
        self.assertEqual(view._totalCount, 2)

        # Select all + confirm clears filter back to all authors
        view.ToggleSelectAllAuthors()
        with patch.object(view, "AddSqlTask", side_effect=fake_add_sql):
            view.ApplyAuthorFilter()
        self.assertEqual(sql_calls[3]["selected_authors"], [])
        self.assertEqual(view._totalCount, 3)

        # Layout geometry sanity: uniform column widths, compact top card, no huge gaps
        view.resize(1000, 700)
        view.show()
        self.app.processEvents()
        self.assertEqual({b.width() for b in view._authorBoxes.values()}, {view.AUTHOR_BOX_WIDTH})
        self.assertGreaterEqual(view.widget.height(), view.authorScrollArea.height())
        self.assertLess(view.widget.height(), 300)
        self.assertGreater(view.bookList.height(), 350)

    def test_online_limit_controls_visibility_persistence_and_enforcement(self):
        User().isLogin = True
        Setting.AuthorUpdateMaxFavPages.SetValue(3)
        Setting.AuthorUpdateMaxAuthors.SetValue(2)

        # 1. Local DB + local favorite cache enabled: both hidden
        QtOwner().isUseDb = True
        QtOwner().canUseDb = True
        Setting.IsOpenLocalFavorite.SetValue(True)
        view = self._make_view([])
        self.assertTrue(view.onlineLimitWidget.isHidden())
        self.assertTrue(view.favLimitSpin.isHidden())
        self.assertTrue(view.authorLimitSpin.isHidden())
        self.assertEqual(view.favLimitSpin.value(), 3)
        self.assertEqual(view.authorLimitSpin.value(), 2)

        # 2. Local DB + local favorite cache disabled + logged in: only fav limit shown
        Setting.IsOpenLocalFavorite.SetValue(False)
        view._SyncOnlineLimitVisibility()
        self.assertFalse(view.onlineLimitWidget.isHidden())
        self.assertFalse(view.favLimitSpin.isHidden())
        self.assertTrue(view.authorLimitSpin.isHidden())

        # 3. Local DB + offline (not logged in): both hidden
        User().isLogin = False
        view._SyncOnlineLimitVisibility()
        self.assertTrue(view.onlineLimitWidget.isHidden())

        # 4. Non-local mode: both fav and author limits shown
        User().isLogin = True
        QtOwner().canUseDb = False
        view._SyncOnlineLimitVisibility()
        self.assertFalse(view.onlineLimitWidget.isHidden())
        self.assertFalse(view.favLimitSpin.isHidden())
        self.assertFalse(view.authorLimitSpin.isHidden())

        # Uncommitted typed text in spinbox is interpreted before reading
        view.favLimitSpin.lineEdit().setText("4")
        self.assertEqual(view._GetMaxFavoritePages(), 4)
        view.authorLimitSpin.lineEdit().setText("1")
        self.assertEqual(view._GetMaxOnlineAuthors(), 1)
        self.assertEqual(Setting.AuthorUpdateMaxFavPages.value, 4)
        self.assertEqual(Setting.AuthorUpdateMaxAuthors.value, 1)

        recent = _iso_days_ago(1)
        fav_pages_fetched = []
        adv_authors = []

        def fake_add_http(request, cb=None, backParam=None, cleanFlag=""):
            if isinstance(request, req.FavoritesReq):
                page = backParam[1]
                fav_pages_fetched.append(page)
                payload = {
                    "data": {
                        "comics": {
                            "pages": 25,
                            "docs": [{"_id": f"c{page}", "author": f"Author{page}"}],
                        }
                    }
                }
                cb({"st": Str.Ok, "data": json.dumps(payload)}, backParam)
            elif isinstance(request, req.AdvancedSearchReq):
                author = backParam[1]
                adv_authors.append(author)
                payload = {
                    "data": {
                        "comics": {
                            "docs": [{
                                "_id": f"w_{author}",
                                "title": f"Work {author}",
                                "author": author,
                                "updated_at": recent,
                            }]
                        }
                    }
                }
                cb({"st": Str.Ok, "data": json.dumps(payload)}, backParam)

        with patch.object(view, "AddHttpTask", side_effect=fake_add_http), \
             patch.object(view, "ClearTask"):
            view.Refresh()

        self.assertEqual(fav_pages_fetched, [1, 2, 3, 4])
        self.assertEqual(adv_authors, ["Author1"])
        self.assertIn("前4页", view.msgLabel.text())
        self.assertIn("1/4", view.msgLabel.text())

    def test_snapshot_expired_after_db_update_transparently_rebuilds(self):
        conn = _make_book_db()
        self.addCleanup(conn.close)
        recent = _iso_days_ago(2)
        _insert_book(conn, "b1", "Old Work", "AuthorA", _iso_days_ago(40))
        _insert_book(conn, "b2", "Recent Work", "AuthorA", recent)
        conn.execute("INSERT INTO favorite VALUES ('b1', 'user1', 1)")

        User().isLogin = True
        QtOwner().isUseDb = True
        QtOwner().canUseDb = True
        Setting.IsOpenLocalFavorite.SetValue(True)

        view = self._make_view([])
        sql_server = SqlServer.__new__(SqlServer)
        sql_calls = []

        def fake_add_sql(table, data, taskType, cb=None, backParam=None):
            sql_calls.append(dict(data))
            res = sql_server._SelectAuthorUpdates(conn, data, 0)
            cb(res, backParam)

        with patch.object(view, "AddSqlTask", side_effect=fake_add_sql), \
             patch.object(view, "ClearTask"):
            view.Refresh()
            self.assertEqual(view._totalCount, 1)

            # Simulate background DB update invalidating _authorSnapshotCache
            new_book = DbBook()
            new_book.id = "b3"
            new_book.title = "Newly Synced"
            new_book.author = "AuthorA"
            new_book.updated_at = _iso_days_ago(0)
            new_book.created_at = new_book.updated_at
            sql_server._UpdateBookInfo(conn, ([new_book], int(time.time()), 1), 0)

            # Switching to ALL uses cached snapshot -> gets snapshot_expired -> transparently rebuilds!
            view.rangeBox.setCurrentIndex(3)

        self.assertEqual(len(sql_calls), 3)
        self.assertTrue(sql_calls[1].get("use_cached_snapshot"))
        self.assertFalse(sql_calls[2].get("use_cached_snapshot"))
        self.assertEqual(view._totalCount, 3)
        self.assertEqual(view.bookList.count(), 3)

    def test_switch_current_refreshes_on_account_or_db_mode_change(self):
        User().isLogin = True
        QtOwner().isUseDb = True
        QtOwner().canUseDb = True
        Setting.IsOpenLocalFavorite.SetValue(True)

        view = self._make_view([])
        refresh_calls = []

        def fake_refresh():
            refresh_calls.append((QtOwner().requestGeneration, Setting.UserId.value, QtOwner().IsCanUseDb()))
            view._lastAuthGen = QtOwner().requestGeneration
            view._lastUserId = Setting.UserId.value
            view._lastCanUseDb = QtOwner().IsCanUseDb()
            view._lastRefresh = int(time.time())
            view._usedLocalDb = QtOwner().IsCanUseDb()
            view._hasDbSnapshot = QtOwner().IsCanUseDb()

        with patch.object(view, "Refresh", side_effect=fake_refresh):
            view.SwitchCurrent()
            self.assertEqual(len(refresh_calls), 1)
            # Same account & mode within 30 min -> no refresh
            view.SwitchCurrent()
            self.assertEqual(len(refresh_calls), 1)

            # Account switch clears selected authors and forces refresh
            view._selectedAuthors = {"authora"}
            QtOwner().NewRequestGeneration()
            Setting.UserId.SetValue("user2")
            view.SwitchCurrent()
            self.assertEqual(len(refresh_calls), 2)
            self.assertEqual(view._selectedAuthors, set())

            # DB availability toggle forces refresh
            QtOwner().canUseDb = False
            view.SwitchCurrent()
            self.assertEqual(len(refresh_calls), 3)

    def test_network_failures_do_not_advance_last_tick_or_last_refresh(self):
        User().isLogin = True
        QtOwner().isUseDb = False
        QtOwner().canUseDb = False
        prev_tick = 1700000000
        Setting.AuthorUpdateLastTick.SetValue(prev_tick)

        # Case 1: Cloud favorite page 1 fails with no local favorites
        view = self._make_view([])

        def fail_fav(request, cb=None, backParam=None, cleanFlag=""):
            cb({"st": Str.NetError, "data": ""}, backParam)

        with patch.object(view, "AddHttpTask", side_effect=fail_fav), \
             patch.object(view, "ClearTask"):
            view.Refresh()

        self.assertEqual(Setting.AuthorUpdateLastTick.value, prev_tick)
        self.assertEqual(view._lastRefresh, 0)

        # Case 2: All author requests fail
        view2 = self._make_view([SimpleNamespace(id="l1", author="AuthorA")])

        def fail_authors(request, cb=None, backParam=None, cleanFlag=""):
            if isinstance(request, req.FavoritesReq):
                cb({"st": Str.Ok, "data": json.dumps({"data": {"comics": {"pages": 1, "docs": []}}})}, backParam)
            else:
                cb({"st": Str.NetError, "data": ""}, backParam)

        with patch.object(view2, "AddHttpTask", side_effect=fail_authors), \
             patch.object(view2, "ClearTask"):
            view2.Refresh()

        self.assertEqual(Setting.AuthorUpdateLastTick.value, prev_tick)
        self.assertEqual(view2._lastRefresh, 0)

    def test_jump_page_interprets_uncommitted_spinbox_text(self):
        User().isLogin = True
        QtOwner().isUseDb = False
        QtOwner().canUseDb = False
        view = self._make_view([])
        view.PAGE_SIZE = 2
        view._authorTotal = 1
        recent = _iso_days_ago(1)
        for idx in range(5):
            b = DbBook()
            b.id = f"j{idx}"
            b.title = f"Title {idx}"
            b.author = "Artist"
            b.updated_at = recent
            view._books[b.id] = b
            view._bookTick[b.id] = int(time.time()) - idx * 60
            view._bookAuthor[b.id] = "Artist"
        view.Render()
        self.assertEqual(view.bookList.page, 1)

        view.spinBox.lineEdit().setText("3")
        view.JumpPage()
        self.assertEqual(view.bookList.page, 3)
        self.assertEqual(view.bookList.count(), 1)


if __name__ == "__main__":
    unittest.main()
