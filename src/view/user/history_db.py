import os
from contextlib import closing

from config.setting import Setting
from server.state_db import AsyncSqliteDb


class QtHistoryData(object):
    def __init__(self):
        self.bookId = ""         # bookId
        self.name = ""           # name
        self.epsId = 0           # 章节Id
        self.picIndex = 0        # 图片Index
        self.url = ""
        self.path = ""
        self.tick = 0


_SQL_UPSERT_HISTORY = (
    "INSERT INTO history(bookId, name, epsId, picIndex, url, path, tick) "
    "VALUES (?, ?, ?, ?, ?, ?, ?) "
    "ON CONFLICT(bookId) DO UPDATE SET name=?, epsId=?, picIndex=?, url=?, path=?, tick=?"
)


class HistoryDb(AsyncSqliteDb):
    def __init__(self, dbPath=None):
        if dbPath is None:
            dbPath = os.path.join(Setting.GetStatePath(), "history.db")
        AsyncSqliteDb.__init__(self, dbPath)

    def _InitSchema(self, conn):
        conn.execute(
            """
            create table if not exists history(
            bookId varchar primary key,
            name varchar,
            epsId int,
            picIndex int,
            url varchar,
            path varchar,
            tick int
            )
            """
        )
        conn.execute("create index if not exists idx_history_tick on history(tick)")

    @staticmethod
    def _LoadHistoryImpl(conn):
        result = {}
        with closing(conn.execute("SELECT bookId, name, epsId, picIndex, url, path, tick FROM history")) as cur:
            for row in cur:
                info = QtHistoryData()
                info.bookId = row[0]
                info.name = row[1]
                info.epsId = row[2]
                info.picIndex = row[3]
                info.url = row[4]
                info.path = row[5]
                info.tick = row[6]
                result[info.bookId] = info
        return result

    def LoadHistory(self):
        return self.RunSync(self._LoadHistoryImpl)

    def LoadHistoryAsync(self, callback, errorCallback=None):
        self.Submit(self._LoadHistoryImpl, callback=callback, errorCallback=errorCallback)

    @staticmethod
    def _UpsertHistoryImpl(conn, params):
        with conn:
            conn.execute(_SQL_UPSERT_HISTORY, params)
        return True

    def UpsertHistory(self, bookId, name, epsId, picIndex, url, path, tick):
        params = (
            str(bookId), str(name or ""), int(epsId), int(picIndex),
            str(url or ""), str(path or ""), int(tick),
            str(name or ""), int(epsId), int(picIndex),
            str(url or ""), str(path or ""), int(tick),
        )
        self.RunSync(lambda conn: self._UpsertHistoryImpl(conn, params))

    def UpsertHistoryAsync(self, bookId, name, epsId, picIndex, url, path, tick, callback=None):
        params = (
            str(bookId), str(name or ""), int(epsId), int(picIndex),
            str(url or ""), str(path or ""), int(tick),
            str(name or ""), int(epsId), int(picIndex),
            str(url or ""), str(path or ""), int(tick),
        )
        self.Submit(lambda conn: self._UpsertHistoryImpl(conn, params), callback=callback)

    @staticmethod
    def _DelHistoryBatchImpl(conn, bookIds):
        with conn:
            conn.executemany("DELETE FROM history WHERE bookId=?", [(bid,) for bid in bookIds])
        return True

    def DelHistory(self, bookId):
        self.RunSync(lambda conn: self._DelHistoryBatchImpl(conn, (str(bookId),)))

    def DelHistoryAsync(self, bookId, callback=None):
        bid = str(bookId)
        self.Submit(lambda conn: self._DelHistoryBatchImpl(conn, (bid,)), callback=callback)

    def DelHistoryBatch(self, bookIds):
        ids = tuple(str(b) for b in bookIds)
        if not ids:
            return
        self.RunSync(lambda conn: self._DelHistoryBatchImpl(conn, ids))

    def DelHistoryBatchAsync(self, bookIds, callback=None):
        ids = tuple(str(b) for b in bookIds)
        if not ids:
            return
        self.Submit(lambda conn: self._DelHistoryBatchImpl(conn, ids), callback=callback)
