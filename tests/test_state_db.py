import os
import sqlite3
import sys
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.modules.setdefault("images_rc", types.ModuleType("images_rc"))

from PySide6.QtWidgets import QApplication

from config.setting import Setting
from qt_owner import QtOwner
from server.book_mapping import DbBook
from server.book_query import FavoriteQuery
from server.state_db import StateDbWorker
from task.task_local import LocalData
from tools.page_result import PageRequest
from view.download.download_db import DownloadDb
from view.download.download_item import DownloadEpsItem, DownloadItem
from view.download.download_status import DownloadStatus
from view.nas.nas_db import NasDb
from view.nas.nas_item import NasInfoItem, NasUploadItem
from view.setting.setting_view import SettingView
from view.tool.batch_sr_tool_db import BatchSrToolDb
from view.tool.batch_sr_tool_view import BatchSrItem
from view.tool.local_read_db import LocalReadDb
from view.user.history_db import HistoryDb
from view.user.history_view import HistoryView
from view.user.local_favorite_db import LocalFavoriteDb
from view.user.local_favorite_view import LocalFavoriteView


class StateDbMigrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _drain(self):
        StateDbWorker().Flush()
        self.app.processEvents()

    def test_all_state_dbs_execute_on_background_worker_with_wal(self):
        with tempfile.TemporaryDirectory() as tmp:
            dbs = [
                LocalFavoriteDb(os.path.join(tmp, "favorite.db")),
                HistoryDb(os.path.join(tmp, "history.db")),
                DownloadDb(os.path.join(tmp, "download.db")),
                LocalReadDb(os.path.join(tmp, "local_read.db")),
                NasDb(os.path.join(tmp, "nas.db")),
                BatchSrToolDb(os.path.join(tmp, "batch_sr_tool.db")),
            ]
            try:
                main_tid = threading.current_thread().ident
                for db in dbs:
                    tid, tname, journal = db.RunSync(
                        lambda conn: (
                            threading.current_thread().ident,
                            threading.current_thread().name,
                            conn.execute("PRAGMA journal_mode").fetchone()[0].lower(),
                        )
                    )
                    self.assertNotEqual(tid, main_tid)
                    self.assertEqual(tname, "DB-State")
                    self.assertEqual(journal, "wal")
            finally:
                for db in dbs:
                    db.Close()

    def test_async_callback_dispatched_on_main_thread(self):
        db = LocalFavoriteDb(":memory:")
        self.addCleanup(db.Close)
        seen = []
        db.Submit(
            lambda conn: threading.current_thread().name,
            callback=lambda worker_name: seen.append((worker_name, threading.current_thread().ident)),
        )
        self._drain()
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0][0], "DB-State")
        self.assertEqual(seen[0][1], threading.main_thread().ident)

    def test_local_favorite_async_pagination_batch_import_and_stale_discard(self):
        db = LocalFavoriteDb(":memory:")
        self.addCleanup(db.Close)
        books = []
        for i in range(150):
            b = DbBook()
            b.id = f"b{i:03}"
            b.title = f"測試標題{i}"
            b.author = "作者"
            b.categories = "全彩"
            b.tags = "純愛"
            books.append(b)
        db.AddBooksBatchAsync(books)
        db.Flush()

        # Verify Traditional -> Simplified conversion happened in background worker
        page1 = db.QueryFavoritePage(FavoriteQuery(text="测试标题"), PageRequest(1, 100))
        self.assertEqual(page1.total, 150)
        self.assertEqual(len(page1.items), 100)
        self.assertEqual(page1.pages, 2)

        page2 = db.QueryFavoritePage(FavoriteQuery(text="测试标题"), PageRequest(2, 100))
        self.assertEqual(len(page2.items), 50)

        # Verify LocalFavoriteView async startup merge, folder create/move, and stale seq discard
        patches = [patch.object(QtOwner, name) for name in ("ShowLoading", "CloseLoading", "ShowError", "ShowMsg")]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        with patch("view.user.local_favorite_view.LocalFavoriteDb", return_value=db):
            view = LocalFavoriteView()
        self.addCleanup(view.close)
        self._drain()
        self.assertEqual(len(view.allBookIds), 150)

        # Create folder & batch move in single async transaction
        self.assertTrue(view.AddFidByName("精选"))
        fid = view.GetFidByName("精选")
        self.assertGreater(fid, 0)
        view.UpdateBookFid(["b001", "b002", "b003"], {fid})
        self._drain()
        self.assertEqual(db.LoadBookFold().get(fid), {"b001", "b002", "b003"})

        # Stale callback with outdated seq must be ignored
        shown = []
        view.bookList.AddBookItemByDbBook = lambda book, **kwargs: shown.append(book.id)
        view._querySeq = 10
        view._OnFavoritePageLoaded(page2, seq=9, replace=True)
        self.assertEqual(shown, [])

        # Batch delete in one transaction
        view.BatchDelCallBack(["b001", "b002"])
        self._drain()
        self.assertNotIn("b001", view.allBookIds)
        self.assertEqual(db.LoadBookFold().get(fid), {"b003"})

    def test_history_async_load_upsert_and_batch_delete(self):
        db = HistoryDb(":memory:")
        self.addCleanup(db.Close)
        db.UpsertHistory("h1", "第一本", 0, 5, "u1", "p1", 100)
        db.UpsertHistory("h2", "第二本", 1, 9, "u2", "p2", 200)

        with patch("view.user.history_view.HistoryDb", return_value=db):
            view = HistoryView()
        self.addCleanup(view.close)
        # Mutate before async initial load completes
        view.AddHistory("h3", "第三本", 0, 1, "u3", "p3")
        self._drain()
        self.assertEqual(set(view.history.keys()), {"h1", "h2", "h3"})

        view.BatchDelCallBack(["h1", "h2"])
        self._drain()
        self.assertEqual(set(db.LoadHistory().keys()), {"h3"})

    def test_download_coalesced_batch_flush_and_persistence(self):
        db = DownloadDb(":memory:")
        self.addCleanup(db.Close)

        status = DownloadStatus.__new__(DownloadStatus)
        status.db = db
        status._dirtyTasks = set()
        status._dbFlushTimer = None

        # Simulate active QTimer coalescing
        class _FakeTimer:
            def __init__(self):
                self.active = False

            def isActive(self):
                return self.active

            def start(self):
                self.active = True

            def stop(self):
                self.active = False

        status._dbFlushTimer = _FakeTimer()
        task = DownloadItem()
        task.bookId = "d1"
        task.epsIds = [0]
        task.title = "Comic"
        task.status = task.Downloading
        task.convertStatus = task.Pause
        task.dirty = True
        eps = DownloadEpsItem()
        eps.bookId = "d1"
        eps.epsId = 0
        eps.epsTitle = "Ep1"
        eps.picCnt = 10
        eps.curPreDownloadIndex = 3
        eps.dirty = True
        task.epsInfo[0] = eps

        # Mid-download write should coalesce via timer instead of writing immediately
        status.UpdateTaskDB(task)
        self.assertTrue(status._dbFlushTimer.active)
        self.assertIn(task, status._dirtyTasks)
        self.assertEqual(db.LoadDownload(), {})

        # Flushing writes task + eps atomically
        status.FlushDirtyTasksToDB()
        self._drain()
        loaded = db.LoadDownload()
        self.assertIn("d1", loaded)
        self.assertEqual(loaded["d1"].epsInfo[0].curPreDownloadIndex, 3)

    def test_local_read_nas_and_batch_sr_async_roundtrip(self):
        lr_db = LocalReadDb(":memory:")
        self.addCleanup(lr_db.Close)
        book = LocalData()
        book.id = "lr1"
        book.main_id = "lr1"
        book.title = "本地漫画"
        book.file = "/tmp/c1"
        lr_db.SaveImportedBooksAsync([book], [("分类A", "lr1")])
        lr_db.Flush()
        cat_book, book_cat, books = lr_db.LoadAll()
        self.assertIn("lr1", books)
        self.assertEqual(book_cat.get("lr1"), ["分类A"])
        self.assertEqual(cat_book.get("分类A"), ["lr1"])

        lr_db.MoveBooksCategoryAsync(["lr1"], ["分类B"])
        lr_db.Flush()
        _, book_cat2, _ = lr_db.LoadAll()
        self.assertEqual(book_cat2.get("lr1"), ["分类B"])

        nas_db = NasDb(":memory:")
        self.addCleanup(nas_db.Close)
        ninfo = NasInfoItem()
        ninfo.nasId = 1001
        ninfo.title = "NAS1"
        up = NasUploadItem()
        up.nasId = 1001
        up.bookId = "nb1"
        up.title = "Up1"
        nas_db.AddNasDBAsync(ninfo)
        nas_db.AddUploadDBAsync(up)
        nas_db.Flush()
        nas_dict, up_dict = nas_db.LoadAll()
        self.assertIn(1001, nas_dict)
        self.assertIn("1001-nb1", up_dict)

        sr_db = BatchSrToolDb(":memory:")
        self.addCleanup(sr_db.Close)
        it1, it2 = BatchSrItem(), BatchSrItem()
        it1.index, it1.fileName, it1.path = 1, "a.png", "sub"
        it2.index, it2.fileName, it2.path = 2, "b.png", "sub"
        sr_db.AddBatchSrItemsBatchAsync([it1, it2])
        sr_db.Flush()
        self.assertEqual(set(sr_db.LoadBatchSrItem().keys()), {1, 2})

    def test_setting_backup_and_restore_with_wal_checkpoint(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = os.path.join(tmp, "state")
            cfg_dir = os.path.join(tmp, "config")
            os.makedirs(state_dir, exist_ok=True)
            os.makedirs(cfg_dir, exist_ok=True)
            fav_path = os.path.join(state_dir, "favorite.db")
            zip_path = os.path.join(tmp, "backup.zip")

            fav_db = LocalFavoriteDb(fav_path)
            try:
                b1 = DbBook()
                b1.id = "bk_keep"
                b1.title = "保留书籍"
                fav_db.AddBookToDBAsync(b1)

                fake_setting_view = types.SimpleNamespace(
                    GetBackupFileMap=SettingView.GetBackupFileMap,
                    SnapshotSqlite=SettingView.SnapshotSqlite,
                )

                with patch.object(Setting, "GetStatePath", return_value=state_dir), \
                     patch.object(Setting, "GetConfigPath", return_value=cfg_dir):
                    count = SettingView.WriteBackupTo(fake_setting_view, zip_path)
                    self.assertGreaterEqual(count, 1)

                    # Mutate DB after backup
                    b2 = DbBook()
                    b2.id = "bk_extra"
                    b2.title = "额外书籍"
                    fav_db.AddBookToDB(b2)
                    self.assertEqual(len(fav_db.LoadMeta()[0]), 2)

                    # Restore must pause/close handles cleanly and roll back to backup state
                    extracted, tmp_dir = SettingView.ReadBackupFrom(fake_setting_view, zip_path)
                    try:
                        SettingView.RestoreConfig(fake_setting_view, extracted)
                    finally:
                        import shutil
                        shutil.rmtree(tmp_dir, ignore_errors=True)

                # Re-open lazily on worker thread and verify restored content
                restored_ids = fav_db.LoadMeta()[0]
                self.assertEqual(restored_ids, {"bk_keep"})
            finally:
                fav_db.Close()

    def test_no_qtsql_remaining_in_src(self):
        src_root = Path(__file__).resolve().parents[1] / "src"
        hits = []
        for py in src_root.rglob("*.py"):
            text = py.read_text(encoding="utf-8", errors="ignore")
            if "PySide6.QtSql" in text or "QSqlDatabase" in text or "QSqlQuery" in text:
                hits.append(str(py.relative_to(src_root)))
        self.assertEqual(hits, [])


if __name__ == "__main__":
    unittest.main()
