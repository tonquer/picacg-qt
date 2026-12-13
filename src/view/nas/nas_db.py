import json
import os.path
import time
from contextlib import closing

from config.setting import Setting
from server.state_db import AsyncSqliteDb
from view.nas.nas_item import NasUploadItem, NasInfoItem


_SQL_UPSERT_UPLOAD = (
    "INSERT INTO nas_upload(nas_id, book_id, eps_ids, title, curPreUpIndex, tick, status, status_msg) "
    "VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
    "ON CONFLICT(nas_id, book_id) DO UPDATE SET eps_ids=?, title=?, curPreUpIndex=?, tick=?, status=?, status_msg=?"
)

_SQL_UPSERT_NAS = (
    "INSERT INTO nas_info(nas_id, title, address, type, user, passwd, compress_index, save_index, "
    "dir_index, is_waifu2x, path, port, tick) "
    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
    "ON CONFLICT(nas_id) DO UPDATE SET title=?, address=?, type=?, user=?, passwd=?, "
    "compress_index=?, save_index=?, dir_index=?, is_waifu2x=?, path=?, port=?, tick=?"
)


def SnapshotNasUpload(task):
    assert isinstance(task, NasUploadItem)
    statusMsg = int(task.statusMsg) if str(task.statusMsg).isdigit() else 0
    epsJson = json.dumps(list(task.epsIds))
    return (
        int(task.nasId), str(task.bookId), epsJson, str(task.title or ""),
        int(task.curPreUpIndex), int(task.tick), int(task.status), statusMsg,
        epsJson, str(task.title or ""), int(task.curPreUpIndex), int(task.tick), int(task.status), statusMsg,
    )


def SnapshotNasInfo(task):
    assert isinstance(task, NasInfoItem)
    tick = getattr(task, "tick", 0) or int(time.time())
    return (
        int(task.nasId), str(task.title or ""), str(task.address or ""), int(task.type),
        str(task.user or ""), str(task.passwd or ""), int(task.compress_index), int(task.save_index),
        int(task.dir_index), int(task.is_waifu2x), str(task.path or ""), int(task.port), int(tick),
        str(task.title or ""), str(task.address or ""), int(task.type),
        str(task.user or ""), str(task.passwd or ""), int(task.compress_index), int(task.save_index),
        int(task.dir_index), int(task.is_waifu2x), str(task.path or ""), int(task.port), int(tick),
    )


class NasDb(AsyncSqliteDb):
    def __init__(self, dbPath=None):
        if dbPath is None:
            dbPath = os.path.join(Setting.GetStatePath(), "nas.db")
        AsyncSqliteDb.__init__(self, dbPath)

    def _InitSchema(self, conn):
        conn.execute(
            """
            create table if not exists nas_info(
            nas_id int primary key,
            title varchar,
            address varchar,
            port int,
            type int,
            user varchar,
            passwd varchar,
            compress_index int,
            save_index int,
            dir_index int,
            is_waifu2x int,
            path varchar,
            tick int
            )
            """
        )
        conn.execute(
            """
            create table if not exists nas_upload(
            book_id varchar,
            title varchar,
            nas_id int,
            eps_ids varchar,
            curPreUpIndex int,
            tick int,
            status int,
            status_msg int,
            primary key (book_id,nas_id)
            )
            """
        )

    @staticmethod
    def _DelUploadsImpl(conn, pairs):
        with conn:
            conn.executemany("DELETE FROM nas_upload WHERE nas_id=? AND book_id=?", pairs)
        return True

    def DelUploadDB(self, nas_id, book_id):
        self.RunSync(lambda conn: self._DelUploadsImpl(conn, ((int(nas_id), str(book_id)),)))

    def DelUploadDBAsync(self, nas_id, book_id, callback=None):
        pair = (int(nas_id), str(book_id))
        self.Submit(lambda conn: self._DelUploadsImpl(conn, (pair,)), callback=callback)

    def DelUploadsBatchAsync(self, pairs, callback=None):
        pairTuple = tuple((int(nid), str(bid)) for nid, bid in pairs)
        if not pairTuple:
            return
        self.Submit(lambda conn: self._DelUploadsImpl(conn, pairTuple), callback=callback)

    @staticmethod
    def _AddUploadImpl(conn, snap):
        with conn:
            conn.execute(_SQL_UPSERT_UPLOAD, snap)
        return True

    def AddUploadDB(self, task):
        snap = SnapshotNasUpload(task)
        self.RunSync(lambda conn: self._AddUploadImpl(conn, snap))

    def AddUploadDBAsync(self, task, callback=None):
        snap = SnapshotNasUpload(task)
        self.Submit(lambda conn: self._AddUploadImpl(conn, snap), callback=callback)

    @staticmethod
    def _LoadUploadImpl(conn):
        downloads = {}
        with closing(conn.execute(
            "select eps_ids,nas_id,book_id,title,curPreUpIndex,tick,status,status_msg from nas_upload"
        )) as cur:
            for row in cur:
                info = NasUploadItem()
                data = json.loads(row[0]) if row[0] else []
                info.epsIds = [int(i) for i in data]
                info.nasId = row[1]
                info.bookId = row[2]
                info.title = row[3] or ""
                info.curPreUpIndex = row[4] or 0
                info.tick = row[5] or 0
                info.status = row[6] or 0
                info.statusMsg = row[7] or 0
                downloads[info.key] = info
        return downloads

    def LoadUpload(self, owner=None):
        return self.RunSync(self._LoadUploadImpl)

    @staticmethod
    def _DelNasImpl(conn, nas_id):
        with conn:
            conn.execute("DELETE FROM nas_info WHERE nas_id=?", (nas_id,))
        return True

    def DelNasDB(self, nas_id):
        self.RunSync(lambda conn: self._DelNasImpl(conn, int(nas_id)))

    def DelNasDBAsync(self, nas_id, callback=None):
        nid = int(nas_id)
        self.Submit(lambda conn: self._DelNasImpl(conn, nid), callback=callback)

    @staticmethod
    def _AddNasImpl(conn, snap):
        with conn:
            conn.execute(_SQL_UPSERT_NAS, snap)
        return True

    def AddNasDB(self, task):
        snap = SnapshotNasInfo(task)
        self.RunSync(lambda conn: self._AddNasImpl(conn, snap))

    def AddNasDBAsync(self, task, callback=None):
        snap = SnapshotNasInfo(task)
        self.Submit(lambda conn: self._AddNasImpl(conn, snap), callback=callback)

    @staticmethod
    def _LoadNasInfoImpl(conn):
        nasDict = {}
        with closing(conn.execute(
            "select nas_id, title, address, type, user, passwd, compress_index, save_index, "
            "dir_index, is_waifu2x, tick, path, port from nas_info"
        )) as cur:
            for row in cur:
                info = NasInfoItem()
                info.nasId = row[0]
                info.title = row[1] or ""
                info.address = row[2] or ""
                info.type = row[3] or 0
                info.user = row[4] or ""
                info.passwd = row[5] or ""
                info.compress_index = row[6] or 0
                info.save_index = row[7] or 0
                info.dir_index = row[8] or 0
                info.is_waifu2x = row[9] or 0
                info.tick = row[10] or 0
                info.path = row[11] or ""
                info.port = row[12] or 0
                nasDict[info.nasId] = info
        return nasDict

    def LoadNasInfo(self, owner=None):
        return self.RunSync(self._LoadNasInfoImpl)

    @classmethod
    def _LoadAllImpl(cls, conn):
        return cls._LoadNasInfoImpl(conn), cls._LoadUploadImpl(conn)

    def LoadAll(self):
        return self.RunSync(self._LoadAllImpl)

    def LoadAllAsync(self, callback, errorCallback=None):
        self.Submit(self._LoadAllImpl, callback=callback, errorCallback=errorCallback)
