import asyncio
import base64
import importlib.util
import io
import os
import pickle
import sqlite3
import struct
import sys
import tempfile
import unittest
import zlib
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, Mock, patch

import requests
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from config import config
from config.setting import Setting
from qt_owner import QtOwner
from server import req, user_handler
from server.book_mapping import DbBook
from server.book_query import BookQuery, FavoriteQuery
from server.server import Task
from server.session_pool import AsyncSessionPool
from server.sql_server import SqlServer
from task.upload_local import LocalClient
from task.upload_webdav import WebdavClient
from tools.status import Status
from tools.str import Str
from tools.tool import ToolUtil
from tools.user import User
from view.chat.chat_websocket import _BuildWsProxyKwargs
from view.chat_new.chat_new_websocket import _MaskWsUrl
from view.download.download_item import DownloadItem
from view.nas.nas_item import NasInfoItem, NasUploadItem
from view.nas.nas_status import NasStatus
from view.user.local_favorite_db import LocalFavoriteDb
from view.user.local_favorite_view import LocalFavoriteView


class SecurityAndNetworkFixTests(unittest.TestCase):
    def test_speed_test_ping_does_not_leak_user_token(self):
        user = User()
        orig_token = user.token
        user.token = "secret-live-token"
        self.addCleanup(setattr, user, "token", orig_token)

        r = req.SpeedTestPingReq()
        self.assertEqual(r.headers.get("authorization"), "")
        self.assertEqual(r.userName, "")

    def test_get_pri_masks_passwords_and_tokens_everywhere(self):
        with patch.object(Setting.LogIndex, "_value", 2):
            cp = req.ChangePasswordReq("user1", "old-secret-pw", "new-secret-pw")
            pri_cp = cp.GetPri()
            self.assertNotIn("old-secret-pw", pri_cp)
            self.assertNotIn("new-secret-pw", pri_cp)

            chat_login = req.GetNewChatLoginReq("alice@example.com", "chat-secret-pw")
            pri_chat = chat_login.GetPri()
            self.assertNotIn("chat-secret-pw", pri_chat)

            app_login = req.LoginAPPReq("https://example.invalid", "my-app-token")
            self.assertNotIn("my-app-token", app_login.GetPri())

            app_info = req.AppInfoReq("my-app-token")
            pri_app = app_info.GetPri()
            self.assertNotIn("my-app-token", pri_app)

        with patch.object(Setting.LogIndex, "_value", 1):
            app_login = req.LoginAPPReq("https://example.invalid", "my-app-token")
            self.assertNotIn("my-app-token", app_login.GetPri())

    def test_new_chat_auth_headers_are_strings_and_img_req_does_not_open_fd(self):
        r1 = req.GetNewChatProfileReq("tok")
        r2 = req.SendNewChatMsgReq("tok", "room1", "hi", [], "")
        r3 = req.SendNewChatImgMsgReq("tok", "room1", "cap", "/nonexistent/file.png")
        self.assertIsInstance(r1.headers["authorization"], str)
        self.assertIsInstance(r2.headers["authorization"], str)
        self.assertIsInstance(r3.headers["authorization"], str)
        self.assertEqual(r3.headers["authorization"], "Bearer tok")
        self.assertEqual(r3.file["medias"], "/nonexistent/file.png")

    def test_user_logout_clears_token_and_bumps_request_generation(self):
        user = User()
        orig_token = user.token
        gen_before = QtOwner().requestGeneration
        self.addCleanup(setattr, user, "token", orig_token)
        self.addCleanup(setattr, QtOwner(), "requestGeneration", gen_before)

        user.token = ""
        user.SetToken("tok-1")
        # Initial login from empty token should not drop startup requests
        self.assertEqual(QtOwner().requestGeneration, gen_before)
        # Switching active token should bump generation
        user.SetToken("tok-2")
        self.assertGreater(QtOwner().requestGeneration, gen_before)
        gen_after_switch = QtOwner().requestGeneration
        user.Logout()
        self.assertEqual(user.token, "")
        self.assertGreater(QtOwner().requestGeneration, gen_after_switch)

    def test_user_update_info_and_favorites_error_return_statuses(self):
        user = User()
        ok_res = SimpleNamespace(
            code=200,
            data={"user": {
                "name": "n", "level": 1, "exp": 2, "created_at": "2025",
                "gender": "m", "title": "t", "isPunched": True, "avatar": None,
            }},
        )
        self.assertEqual(user.UpdateUserInfoBack(SimpleNamespace(res=ok_res)), Status.Ok)

        err_back = SimpleNamespace(
            status=Status.Ok,
            res=SimpleNamespace(code=500, message="server error", data={}),
        )
        st, _ = user.UpdateFavoritesBack(err_back)
        self.assertEqual(st, Status.Error)

    def test_session_pool_no_thrash_on_non_api_and_no_toctou_leak(self):
        async def run():
            created = []

            class FakeSession:
                def __init__(self):
                    self.closed = False
                    created.append(self)

                async def close(self):
                    await asyncio.sleep(0.01)
                    self.closed = True

            pool = AsyncSessionPool("test", maxSessions=2)
            pool._CreateSession = lambda request, maxClients=None: FakeSession()

            api_req = SimpleNamespace(isApi=True, userName="userA", isH3=False, ipList=["1.1.1.1"], curl_opt={})
            non_api_req = SimpleNamespace(isApi=False, userName="", isH3=False, ipList=["2.2.2.2"], curl_opt={})

            e1 = await pool.Acquire(api_req)
            await pool.Release(e1)
            e2 = await pool.Acquire(non_api_req)
            await pool.Release(e2)
            # Non-API request must NOT retire e1
            self.assertFalse(e1.retired)
            self.assertFalse(e1.session.closed)

            # Concurrent acquires for the same new key when pool is full must share one entry and not leak
            new_req = SimpleNamespace(isApi=True, userName="userA", isH3=False, ipList=["3.3.3.3"], curl_opt={})
            a, b = await asyncio.gather(pool.Acquire(new_req), pool.Acquire(new_req))
            self.assertIs(a, b)
            self.assertEqual(a.activeCount, 2)
            await pool.Release(a)
            await pool.Release(b)
            await pool.CloseAll()
            self.assertTrue(all(s.closed for s in created))

        asyncio.run(run())

    def test_handlers_status_and_fallback_fixes(self):
        emitted = []
        with patch.object(user_handler, "TaskBase") as base:
            base.taskObj.taskBack.emit.side_effect = lambda bid, raw: emitted.append((bid, pickle.loads(raw)))

            # DownloadDatabaseReqHandler non-200 must emit Status.Error
            t_db = Task(SimpleNamespace(timeout=5), backParam=11)
            t_db.status = Status.Ok
            t_db.res = SimpleNamespace(raw=SimpleNamespace(status_code=503), GetText=lambda: "err")
            user_handler.DownloadDatabaseReqHandler()(t_db)
            self.assertEqual(emitted[-1][1]["st"], Status.Error)

            # SpeedTestPingHandler with None ttfb_time must emit Status.Error and "0"
            t_ping = Task(SimpleNamespace(timeout=5), backParam=12)
            t_ping.status = Status.Ok
            t_ping.res = SimpleNamespace(
                raw=SimpleNamespace(elapsed=0.1, status_code=200, infos={}),
                GetText=lambda: "<html>not-a-float</html>",
            )
            user_handler.SpeedTestPingHandler()(t_ping)
            self.assertEqual(emitted[-1][1]["st"], Status.Error)
            self.assertEqual(emitted[-1][1]["data"], "0")

            # GetEchConfigReq resetCnt equals len(resetUrl)
            ech_req = req.GetEchConfigReq("example.com", ["https://doh1", "https://doh2"])
            self.assertEqual(ech_req.resetCnt, 1)

    def test_ws_proxy_parsing_and_token_masking(self):
        with (
            patch.object(Setting.ChatProxy, "_value", 1),
            patch.object(Setting.IsHttpProxy, "_value", 1),
            patch.object(Setting.HttpProxy, "_value", "127.0.0.1:7890"),
        ):
            kw = _BuildWsProxyKwargs()
            self.assertEqual(kw["http_proxy_host"], "127.0.0.1")
            self.assertEqual(kw["http_proxy_port"], 7890)
            self.assertEqual(kw["proxy_type"], "http")

        with (
            patch.object(Setting.ChatProxy, "_value", 1),
            patch.object(Setting.IsHttpProxy, "_value", 1),
            patch.object(Setting.HttpProxy, "_value", "http://u:p@127.0.0.1:8080/"),
        ):
            kw = _BuildWsProxyKwargs()
            self.assertEqual(kw["http_proxy_host"], "127.0.0.1")
            self.assertEqual(kw["http_proxy_port"], 8080)
            self.assertEqual(kw["http_proxy_auth"], ("u", "p"))

        masked = _MaskWsUrl("wss://chat.example/?token=jwt-secret&room=123")
        self.assertNotIn("jwt-secret", masked)
        self.assertIn("room=123", masked)


class StorageToolAndNasFixTests(unittest.TestCase):
    def test_get_can_save_name_blocks_traversal_and_reserved_names(self):
        self.assertEqual(ToolUtil.GetCanSaveName(".. "), "_")
        self.assertEqual(ToolUtil.GetCanSaveName(". "), "_")
        self.assertEqual(ToolUtil.GetCanSaveName("   "), "_")
        self.assertEqual(ToolUtil.GetCanSaveName("CON"), "_CON")
        self.assertEqual(ToolUtil.GetCanSaveName("nul.txt"), "_nul.txt")
        self.assertEqual(ToolUtil.GetCanSaveName("abc\x01\x1fdef."), "abcdef")

    def test_get_look_scale_model_returns_empty_when_waifu_disabled(self):
        with patch.object(config, "CanWaifu2x", False):
            self.assertEqual(ToolUtil.GetLookScaleModel("", 3500, 3500, "jpg"), {})
            self.assertEqual(ToolUtil.GetLookScaleModel("", 2500, 2500, "jpg"), {})

    def test_convert_picture_preserves_exif_orientation_and_la_to_jpg(self):
        # 4x2 JPEG with EXIF Orientation=6 (Rotate 90 CW -> should become 2x4)
        exif_jpg = base64.b64decode(
            "/9j/4AAQSkZJRgABAQAAAQABAAD/4QAiRXhpZgAATU0AKgAAAAgAAQESAAMAAAABAAYAAAAAAAD/2wBD"
            "ABALDA4MChAODQ4SERATGCgaGBYWGDEjJR0oOjM9PDkzODdASFxOQERXRTc4UG1RV19iZ2hnPk1xeXBk"
            "eFxlZ2P/2wBDARESEhgVGC8aGi9jQjhCY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2Nj"
            "Y2NjY2NjY2NjY2NjY2P/wAARCAACAAQDASIAAhEBAxEB/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQF"
            "BgcICQoL/8QAtRAAAgEDAwIEAwUFBAQAAAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS0fAk"
            "M2JyggkKFhcYGRolJicoKSo0NTY3ODk6Q0RFRkdISUpTVFVWV1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWG"
            "h4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uHi4+Tl5ufo6erx"
            "8vP09fb3+Pn6/8QAHwEAAwEBAQEBAQEBAQAAAAAAAAECAwQFBgcICQoL/8QAtREAAgECBAQDBAcFBAQA"
            "AQJ3AAECAxEEBSExBhJBUQdhcRMiMoEIFEKRobHBCSMzUvAVYnLRChYkNOEl8RcYGRomJygpKjU2Nzg5"
            "OkNERUZHSElKU1RVVldYWVpjZGVmZ2hpanN0dXZ3eHl6goOEhYaHiImKkpOUlZaXmJmaoqOkpaanqKmq"
            "srO0tba3uLm6wsPExcbHyMnK0tPU1dbX2Nna4uPk5ebn6Onq8vP09fb3+Pn6/9oADAMBAAIRAxEAPwDF"
            "oooryz7w/9k="
        )
        ok, converted = ToolUtil.ConvertPicture(exif_jpg, "png", isAni=False)
        self.assertTrue(ok)
        out = QImage()
        self.assertTrue(out.loadFromData(converted))
        self.assertEqual((out.width(), out.height()), (2, 4))

        # 4x4 8-bit LA (Grayscale + Alpha, PNG color type 4)
        def _png_chunk(tag: bytes, payload: bytes) -> bytes:
            crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
            return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", crc)

        ihdr = struct.pack(">IIBBBBB", 4, 4, 8, 4, 0, 0, 0)
        raw = b"".join(b"\x00" + bytes([128, 200] * 4) for _ in range(4))
        la_png = b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", ihdr) + _png_chunk(b"IDAT", zlib.compress(raw)) + _png_chunk(b"IEND", b"")
        ok2, jpg_bytes = ToolUtil.ConvertPicture(la_png, "jpg", isAni=False)
        self.assertTrue(ok2)
        self.assertTrue(jpg_bytes.startswith(b"\xff\xd8"))

    def test_book_query_parameterizes_user_and_guards_empty_favorite_user(self):
        with self.assertRaises(ValueError):
            BookQuery(sort_field="favorite.sortId", link_favorite_user="")

        q = BookQuery(sort_field="favorite.sortId", link_favorite_user="O'Brien")
        rows, facets, count = q.statements()
        self.assertNotIn("O'Brien", rows.sql)
        self.assertIn("O'Brien", rows.params)
        self.assertIn("O'Brien", facets.params)
        self.assertIn("O'Brien", count.params)

        fq = FavoriteQuery.from_legacy("", 0, 0, 0)
        self.assertEqual(fq.sort_field, "tick")

    def test_sql_server_update_book_handles_quotes(self):
        conn = sqlite3.connect(":memory:")
        self.addCleanup(conn.close)
        conn.execute(
            "CREATE TABLE book (id TEXT PRIMARY KEY, title TEXT, title2 TEXT, author TEXT, chineseTeam TEXT, "
            "description TEXT, epsCount INT, pages INT, finished INT, likesCount INT, categories TEXT, tags TEXT, "
            "created_at TEXT, updated_at TEXT, path TEXT, fileServer TEXT, creator TEXT, totalLikes INT, totalViews INT)"
        )
        conn.execute("CREATE TABLE category (bookId TEXT, category INT, PRIMARY KEY(bookId, category))")
        conn.execute("CREATE TABLE system (id TEXT, sub_version INT, time TEXT)")
        conn.execute("INSERT INTO system VALUES (?, 0, '')", (config.DbVersion,))

        srv = object.__new__(SqlServer)
        b = DbBook()
        b.id = "b'1"
        b.title = "O'Brien's Comic"
        b.description = "It's a 'quoted' test"
        b.categories = ""
        res = srv._UpdateBookInfo(conn, ([b], 1700000000, 1), 0)
        self.assertEqual(res["st"], Status.Ok)
        row = conn.execute("SELECT title FROM book WHERE id=?", ("b'1",)).fetchone()
        self.assertEqual(row[0], "O'Brien's Comic")

    def test_local_favorite_db_preserves_dbbook_categories_and_mixed_sort(self):
        app = QApplication.instance() or QApplication([])
        _ = app
        db = LocalFavoriteDb(":memory:")
        self.addCleanup(db.Close)

        b = DbBook()
        b.id = "bk'1"
        b.title = "O'Brien"
        b.categories = "全彩,长篇"
        b.tags = "纯爱,校园"
        db.AddBookToDB(b)

        rows = db.SearchFavorite(1, 0, 0)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].categories, "全彩,长篇")
        self.assertEqual(rows[0].tags, "纯爱,校园")

        # Mixed int(0) and str dates in ReceiveSortMetrics must not raise TypeError
        fake_view = SimpleNamespace(
            _snapshot=None,
            _snapshotKey=None,
            SetPageLoading=Mock(),
            LoadSnapshotPage=Mock(),
        )
        m1 = SimpleNamespace(id="1", updated_at="2026-01-02T00:00:00")
        m2 = SimpleNamespace(id="2", updated_at=0)
        criteria = FavoriteQuery(sort_field="updated_at", descending=True)
        LocalFavoriteView.ReceiveSortMetrics(fake_view, [m1, m2], ([m2, m1], (criteria, True), 1, True))
        self.assertEqual([x.id for x in fake_view._snapshot], ["1", "2"])

    def test_nas_space_eps_does_not_recurse_or_stall(self):
        dl_info = DownloadItem()
        dl_info.bookId = "b1"
        dl_info.title = "Book"
        dl_info.savePath = "/tmp/book"
        dl_info.convertPath = "/tmp/waifu"
        dl_info.epsIds = [0, 1]
        dl_info.epsInfo = {0: SimpleNamespace(epsTitle="ep0"), 1: SimpleNamespace(epsTitle="ep1")}
        dl_info.IsSpaceEps = lambda idx: True
        dl_info.IsEpsComplete = lambda idx: True
        dl_info.IsWaifu2xComplete = lambda idx: True
        nas_info = NasInfoItem()
        nas_info.nasId = 1
        fake_owner = SimpleNamespace(
            downloadView=SimpleNamespace(downloadDict={"b1": dl_info}),
            owner=SimpleNamespace(nasView=SimpleNamespace(nasDict={1: nas_info})),
        )
        task = NasUploadItem()
        task.bookId = "b1"
        task.nasId = 1
        task.curPreUpIndex = 0
        task.epsIds = []
        task.UploadInit = lambda: task.Uploading

        status_holder = SimpleNamespace(
            SetNewStatus=lambda t, st, msg=0: setattr(t, "status", st),
            UpdateTableItem=Mock(),
            UpdateTaskDB=Mock(),
        )
        with patch("view.nas.nas_item.QtOwner", return_value=fake_owner):
            NasStatus.StartItemDownload(status_holder, task)
        self.assertEqual(task.status, Str.CvSuccess)
        self.assertEqual(sorted(task.epsIds), [0, 1])

    def test_webdav_defaults_and_local_upload_samefile_guard(self):
        nas = NasInfoItem()
        nas.address = "https://dav.example.com/dav"
        nas.port = 8443
        nas.user = "u"
        nas.passwd = "p"
        w = WebdavClient()
        w.Init(nas)
        self.assertTrue(w.client.verify)
        self.assertEqual(w.address, "https://dav.example.com:8443/dav")
        self.assertEqual(w.GetExceptionSt(requests.exceptions.ReadTimeout("slow")), Status.TimeOut)
        w.DisConnect()

        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "book.zip")
            with open(p, "wb") as f:
                f.write(b"zipdata")
            lc = LocalClient()
            st = lc.Upload(p, tmp)
            self.assertEqual(st, Str.Ok)
            self.assertTrue(os.path.isfile(p))

    def test_qt_owner_null_safety_and_build_translate_multiline(self):
        owner = QtOwner()
        orig_owner = owner._owner
        owner._owner = None
        self.addCleanup(setattr, owner, "_owner", orig_owner)
        self.assertIsNone(owner.owner)
        self.assertEqual(owner.GetFileData(":/png/icon/does_not_exist.png"), b"")

        spec = importlib.util.spec_from_file_location("build_translate_mod", ROOT / "script" / "build_translate.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        with tempfile.TemporaryDirectory() as tmp:
            ts = Path(tmp) / "sample.ts"
            ts.write_text(
                '<?xml version="1.0" encoding="utf-8"?>\n'
                '<!DOCTYPE TS>\n'
                '<TS version="2.1">\n'
                '<context><name>cls</name>\n'
                '<message><source>清除缓存</source><translation>清除緩存</translation></message>\n'
                '<message><source>是否清除本书所有缓存\n{}\n{}</source>'
                '<translation type="unfinished"></translation></message>\n'
                '</context></TS>\n',
                encoding="utf-8",
            )
            mod.fill_hk_translations(ts)
            out = ts.read_text(encoding="utf-8")
            self.assertIn("<translation>是否清除本書所有緩存\n{}\n{}</translation>", out)


class Phase3OptimizationTests(unittest.TestCase):
    def test_book_query_empty_text_skips_like_wildcard_scan(self):
        rows, facets, count = BookQuery("").statements()
        self.assertNotIn("LIKE", rows.sql)
        self.assertEqual(rows.params, ())

    def test_is_ip_address_uses_strict_ipaddress_validation(self):
        self.assertTrue(ToolUtil.IsipAddress("127.0.0.1"))
        self.assertTrue(ToolUtil.IsipAddress("2001:db8::1"))
        self.assertTrue(ToolUtil.IsipAddress("[2001:db8::1]"))
        self.assertTrue(ToolUtil.IsipAddress("fe80::1%eth0"))
        self.assertFalse(ToolUtil.IsipAddress("999.999.999.999"))
        self.assertFalse(ToolUtil.IsipAddress("example.com"))
        self.assertFalse(ToolUtil.IsipAddress(""))

    def test_sql_server_semantic_version_comparison(self):
        self.assertGreater(
            SqlServer._ParseVersionTuple("v1.5.10"),
            SqlServer._ParseVersionTuple("v1.5.9"),
        )
        self.assertEqual(
            SqlServer._ParseVersionTuple("v2.0.1"),
            SqlServer._ParseVersionTuple("2.0.1"),
        )

    def test_download_handler_aborts_on_cancel_check_and_filedata_reuses_meta(self):
        from task.task_download import FileData

        with patch.object(ToolUtil, "GetPictureSize") as probe:
            fd = FileData(b"fakebytes", meta=(100, 200, "png", False))
            probe.assert_not_called()
            self.assertEqual((fd.w, fd.h, fd.fmt, fd.isAnima), (100, 200, "png", False))

        handler = user_handler.DownloadBookHandler()
        chunks_yielded = 0

        async def multi_chunk():
            nonlocal chunks_yielded
            chunks_yielded += 1
            yield b"part1"
            chunks_yielded += 1
            yield b"part2"

        resp = SimpleNamespace(
            headers={"Content-Length": "10"},
            infos={},
            status_code=200,
            aiter_content=multi_chunk,
            aclose=AsyncMock(),
        )
        req_obj = SimpleNamespace(
            url="https://example.invalid/a.jpg",
            headers={},
            proxy={},
            timeout=5,
            isImg=False,
            savePath="",
            cachePath="",
            ResetToSwitchNextUrl=Mock(),
        )
        t = Task(req_obj, backParam=99, cancelCheck=lambda: True)
        t._session = SimpleNamespace(get=AsyncMock(return_value=resp))
        with patch.object(user_handler, "TaskBase") as base:
            asyncio.run(handler(t))
        self.assertEqual(chunks_yielded, 1)
        base.taskObj.downloadBack.emit.assert_not_called()

    def test_make_zip_uses_stored_for_images_and_deflated_for_xml(self):
        import zipfile
        from task.task_upload import TaskUpload, QtUpTask

        with tempfile.TemporaryDirectory() as tmp:
            src_dir = os.path.join(tmp, "ch1")
            os.makedirs(src_dir)
            with open(os.path.join(src_dir, "001.jpg"), "wb") as f:
                f.write(b"\xff\xd8\xff\xe0" + b"0" * 200)
            with open(os.path.join(src_dir, "note.txt"), "wb") as f:
                f.write(b"hello " * 100)
            out_zip = os.path.join(tmp, "out.cbz")
            task = QtUpTask(1)
            task.srcDir = src_dir
            task.desFile = out_zip
            task.nasInfo = NasInfoItem()
            task.nasInfo.compress_index = 1
            st = TaskUpload.MakeZipFile(task)
            self.assertEqual(st, Str.Ok)
            with zipfile.ZipFile(out_zip, "r") as zf:
                self.assertEqual(zf.getinfo("001.jpg").compress_type, zipfile.ZIP_STORED)
                self.assertEqual(zf.getinfo("note.txt").compress_type, zipfile.ZIP_DEFLATED)

    def test_log_level_sync_and_qt_owner_format_rule_cache(self):
        import logging
        from tools.log import Log

        orig_level = Log.logger.level
        self.addCleanup(Log.logger.setLevel, orig_level)
        with patch.object(Setting.LogIndex, "_value", 0):
            Log.UpdateLoggingLevel()
            self.assertEqual(Log.logger.level, logging.WARN)
        with patch.object(Setting.LogIndex, "_value", 2):
            Log.UpdateLoggingLevel()
            self.assertEqual(Log.logger.level, logging.DEBUG)

        owner = QtOwner()
        owner._downFmtLoaded = False
        with patch.object(Setting.DownloadConvertFmt, "_value", ""):
            with patch.object(owner, "UpdateDownFmtRule", wraps=owner.UpdateDownFmtRule) as spy:
                self.assertEqual(owner.GetDownFmtRule("jpg"), "jpg")
                self.assertEqual(owner.GetDownFmtRule("png"), "png")
                self.assertEqual(spy.call_count, 1)

    def test_singleton_is_thread_safe(self):
        import threading
        from tools.singleton import Singleton

        init_calls = []

        class _TestSingleton(Singleton):
            def __init__(self):
                init_calls.append(1)

        barrier = threading.Barrier(6)
        instances = []

        def worker():
            barrier.wait()
            instances.append(_TestSingleton())

        threads = [threading.Thread(target=worker) for _ in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(len(init_calls), 1)
        self.assertEqual(len({id(x) for x in instances}), 1)


if __name__ == "__main__":
    unittest.main()
