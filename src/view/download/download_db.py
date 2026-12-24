import json
import os.path
import time
from contextlib import closing

from config.setting import Setting
from server.state_db import AsyncSqliteDb
from tools.log import Log
from view.download.download_item import DownloadItem, DownloadEpsItem


_SQL_UPSERT_DOWNLOAD = (
    "INSERT INTO download(bookId, downloadEpsIds, curDownloadEpsId, curConvertEpsId, title, "
    "savePath, convertPath, status, convertStatus, tick, categories, tags) "
    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
    "ON CONFLICT(bookId) DO UPDATE SET downloadEpsIds=?, curDownloadEpsId=?, curConvertEpsId=?, "
    "title=?, savePath=?, convertPath=?, status=?, convertStatus=?, categories=?, tags=?"
)

_SQL_UPSERT_DOWNLOAD_EPS = (
    "INSERT INTO download_eps(bookId, epsId, epsTitle, picCnt, curPreDownloadIndex, curPreConvertId) "
    "VALUES (?, ?, ?, ?, ?, ?) "
    "ON CONFLICT(bookId, epsId) DO UPDATE SET epsTitle=?, picCnt=?, curPreDownloadIndex=?, curPreConvertId=?"
)


def SnapshotDownloadTask(task, tick=None):
    assert isinstance(task, DownloadItem)
    ts = int(time.time()) if tick is None else int(tick)
    epsJson = json.dumps(list(task.epsIds))
    catJson = json.dumps(list(getattr(task, "categories", None) or []), ensure_ascii=False)
    tagJson = json.dumps(list(getattr(task, "tags", None) or []), ensure_ascii=False)
    statusStr = str(task.status)
    convertStatusStr = str(task.convertStatus)
    return (
        str(task.bookId), epsJson, int(task.curDownloadEpsId), int(task.curConvertEpsId),
        str(task.title or ""), str(task.savePath or ""), str(task.convertPath or ""),
        statusStr, convertStatusStr, ts, catJson, tagJson,
        epsJson, int(task.curDownloadEpsId), int(task.curConvertEpsId),
        str(task.title or ""), str(task.savePath or ""), str(task.convertPath or ""),
        statusStr, convertStatusStr, catJson, tagJson,
    )


def SnapshotDownloadEps(info):
    assert isinstance(info, DownloadEpsItem)
    return (
        str(info.bookId), int(info.epsId), str(info.epsTitle or ""),
        int(info.picCnt), int(info.curPreDownloadIndex), int(info.curPreConvertId),
        str(info.epsTitle or ""), int(info.picCnt), int(info.curPreDownloadIndex), int(info.curPreConvertId),
    )


class DownloadDb(AsyncSqliteDb):
    def __init__(self, dbPath=None):
        if dbPath is None:
            dbPath = os.path.join(Setting.GetStatePath(), "download.db")
        AsyncSqliteDb.__init__(self, dbPath)

    def _InitSchema(self, conn):
        conn.execute(
            """
            create table if not exists download(
            bookId varchar primary key,
            downloadEpsIds varchar,
            curDownloadEpsId int,
            curConvertEpsId int,
            tick int,
            title varchar,
            savePath varchar,
            convertPath varchar,
            status varchar,
            convertStatus varchar,
            categories varchar DEFAULT '',
            tags varchar DEFAULT ''
            )
            """
        )
        self._EnsureColumns(conn, "download", [
            ("tick", "ALTER TABLE 'download' ADD 'tick' int DEFAULT 1683388800;"),
            ("categories", "ALTER TABLE 'download' ADD 'categories' varchar DEFAULT '';"),
            ("tags", "ALTER TABLE 'download' ADD 'tags' varchar DEFAULT '';"),
        ])
        conn.execute(
            """
            create table if not exists download_eps(
            bookId varchar,
            epsId int,
            epsTitle varchar,
            picCnt int,
            curPreDownloadIndex int,
            curPreConvertId int,
            primary key (bookId,epsId)
            )
            """
        )
        conn.execute("create index if not exists idx_download_eps_bookId on download_eps(bookId)")

    @staticmethod
    def _EnsureColumns(conn, tableName, columns):
        existing = set()
        with closing(conn.execute(f"PRAGMA table_info('{tableName}')")) as cur:
            for row in cur:
                existing.add(str(row[1]).lower())
        for colName, sql in columns:
            if colName.lower() in existing:
                continue
            try:
                conn.execute(sql)
            except Exception as es:
                Log.Warn(str(es))

    @staticmethod
    def _DelDownloadsImpl(conn, bookIds):
        with conn:
            for bookId in bookIds:
                conn.execute("DELETE FROM download WHERE bookId=?", (bookId,))
                conn.execute("DELETE FROM download_eps WHERE bookId=?", (bookId,))
        return True

    def DelDownloadDB(self, bookId):
        self.RunSync(lambda conn: self._DelDownloadsImpl(conn, (str(bookId),)))

    def DelDownloadDBAsync(self, bookId, callback=None):
        bid = str(bookId)
        self.Submit(lambda conn: self._DelDownloadsImpl(conn, (bid,)), callback=callback)

    def DelDownloadsBatch(self, bookIds):
        ids = tuple(str(b) for b in bookIds)
        if not ids:
            return
        self.RunSync(lambda conn: self._DelDownloadsImpl(conn, ids))

    def DelDownloadsBatchAsync(self, bookIds, callback=None):
        ids = tuple(str(b) for b in bookIds)
        if not ids:
            return
        self.Submit(lambda conn: self._DelDownloadsImpl(conn, ids), callback=callback)

    @staticmethod
    def _SaveBatchImpl(conn, taskSnaps, epsSnaps):
        with conn:
            if taskSnaps:
                conn.executemany(_SQL_UPSERT_DOWNLOAD, taskSnaps)
            if epsSnaps:
                conn.executemany(_SQL_UPSERT_DOWNLOAD_EPS, epsSnaps)
        return True

    def SaveBatchSnapshotsAsync(self, taskSnaps, epsSnaps, callback=None):
        tSnaps = tuple(taskSnaps)
        eSnaps = tuple(epsSnaps)
        if not tSnaps and not eSnaps:
            return
        self.Submit(lambda conn: self._SaveBatchImpl(conn, tSnaps, eSnaps), callback=callback)

    def AddDownloadDB(self, task):
        snap = SnapshotDownloadTask(task)
        self.RunSync(lambda conn: self._SaveBatchImpl(conn, (snap,), ()))

    def AddDownloadDBAsync(self, task, callback=None):
        snap = SnapshotDownloadTask(task)
        self.Submit(lambda conn: self._SaveBatchImpl(conn, (snap,), ()), callback=callback)

    def AddDownloadEpsDB(self, info):
        snap = SnapshotDownloadEps(info)
        self.RunSync(lambda conn: self._SaveBatchImpl(conn, (), (snap,)))

    def AddDownloadEpsDBAsync(self, info, callback=None):
        snap = SnapshotDownloadEps(info)
        self.Submit(lambda conn: self._SaveBatchImpl(conn, (), (snap,)), callback=callback)

    @staticmethod
    def _LoadDownloadImpl(conn):
        downloads = {}
        with closing(conn.execute(
            "select bookId,downloadEpsIds,curDownloadEpsId,curConvertEpsId,title,savePath,convertPath,status,convertStatus,tick,categories,tags from download"
        )) as cur:
            for row in cur:
                info = DownloadItem()
                info.bookId = row[0]
                data = json.loads(row[1]) if row[1] else []
                info.epsIds = [int(i) for i in data]
                info.curDownloadEpsId = row[2]
                info.curConvertEpsId = row[3]
                info.title = row[4] or ""
                info.savePath = row[5] or ""
                info.convertPath = row[6] or ""
                info.status = str(row[7]) if row[7] is not None else ""
                info.convertStatus = str(row[8]) if row[8] is not None else ""
                info.tick = row[9] or 0
                try:
                    info.categories = json.loads(row[10]) if row[10] else []
                except Exception:
                    info.categories = []
                try:
                    info.tags = json.loads(row[11]) if row[11] else []
                except Exception:
                    info.tags = []
                downloads[info.bookId] = info

        with closing(conn.execute(
            "select bookId, epsId, epsTitle, picCnt, curPreDownloadIndex, curPreConvertId from download_eps"
        )) as cur:
            for row in cur:
                bookId = row[0]
                task = downloads.get(bookId)
                if not task:
                    continue
                info = DownloadEpsItem()
                info.bookId = bookId
                info.epsId = row[1]
                info.epsTitle = row[2] or ""
                info.picCnt = row[3] or 0
                info.curPreDownloadIndex = row[4] or 0
                info.curPreConvertId = row[5] or 0
                task.epsInfo[info.epsId] = info
        return downloads

    def LoadDownload(self, owner=None):
        return self.RunSync(self._LoadDownloadImpl)

    def LoadDownloadAsync(self, callback, errorCallback=None):
        self.Submit(self._LoadDownloadImpl, callback=callback, errorCallback=errorCallback)
