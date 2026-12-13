import os.path
from contextlib import closing

from config.setting import Setting
from server.state_db import AsyncSqliteDb


_SQL_UPSERT_BATCH_SR = (
    "INSERT INTO batch_sr_item(id, filename, path, addTime, tick, status, msg) "
    "VALUES (?, ?, ?, ?, ?, ?, ?) "
    "ON CONFLICT(id) DO UPDATE SET filename=?, path=?, addTime=?, tick=?, status=?, msg=?"
)


def SnapshotBatchSrItem(info):
    return (
        int(info.index), str(info.fileName or ""), str(info.path or ""),
        int(info.addTime), str(info.tick or ""), int(info.status), str(info.msg or ""),
        str(info.fileName or ""), str(info.path or ""),
        int(info.addTime), str(info.tick or ""), int(info.status), str(info.msg or ""),
    )


class BatchSrToolDb(AsyncSqliteDb):
    def __init__(self, dbPath=None):
        if dbPath is None:
            dbPath = os.path.join(Setting.GetStatePath(), "batch_sr_tool.db")
        AsyncSqliteDb.__init__(self, dbPath)

    def _InitSchema(self, conn):
        conn.execute(
            """
            create table if not exists batch_sr_item(
            id int primary key,
            filename varchar,
            path varchar,
            addTime int,
            tick varchar,
            status int,
            msg varchar
            )
            """
        )

    def GetSaveStr(self, name):
        return name.replace("'", "''")

    @staticmethod
    def _ClearImpl(conn):
        with conn:
            conn.execute("DELETE FROM batch_sr_item")
        return True

    def ClearBatchSrItem(self):
        self.RunSync(self._ClearImpl)

    def ClearBatchSrItemAsync(self, callback=None):
        self.Submit(self._ClearImpl, callback=callback)

    @staticmethod
    def _AddItemsImpl(conn, snaps):
        if not snaps:
            return True
        with conn:
            conn.executemany(_SQL_UPSERT_BATCH_SR, snaps)
        return True

    def AddBatchSrItem(self, info2):
        snap = SnapshotBatchSrItem(info2)
        self.RunSync(lambda conn: self._AddItemsImpl(conn, (snap,)))

    def AddBatchSrItemAsync(self, info2, callback=None):
        snap = SnapshotBatchSrItem(info2)
        self.Submit(lambda conn: self._AddItemsImpl(conn, (snap,)), callback=callback)

    def AddBatchSrItemsBatchAsync(self, items, callback=None):
        snaps = tuple(SnapshotBatchSrItem(item) for item in items)
        if not snaps:
            return
        self.Submit(lambda conn: self._AddItemsImpl(conn, snaps), callback=callback)

    @staticmethod
    def _LoadImpl(conn):
        from view.tool.batch_sr_tool_view import BatchSrItem
        downloads = {}
        with closing(conn.execute(
            "select id, filename, path, addTime, tick, status, msg from batch_sr_item"
        )) as cur:
            for row in cur:
                info = BatchSrItem()
                info.index = row[0]
                info.fileName = row[1] or ""
                info.path = row[2] or ""
                info.addTime = row[3] or 0
                info.tick = row[4] or ""
                info.status = row[5] or 0
                info.msg = row[6] or ""
                downloads[info.index] = info
        return downloads

    def LoadBatchSrItem(self):
        return self.RunSync(self._LoadImpl)

    def LoadBatchSrItemAsync(self, callback, errorCallback=None):
        self.Submit(self._LoadImpl, callback=callback, errorCallback=errorCallback)
