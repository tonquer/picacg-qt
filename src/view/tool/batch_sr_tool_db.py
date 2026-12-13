import json
import os.path

from PySide6.QtSql import QSqlDatabase, QSqlQuery
import sqlite3
from config.setting import Setting
from task.task_local import LocalData
from tools.log import Log


class BatchSrToolDb(object):
    def __init__(self):
        self._connName = "batch_sr_tool"
        if QSqlDatabase.contains(self._connName):
            self.db = QSqlDatabase.database(self._connName)
        else:
            self.db = QSqlDatabase.addDatabase("QSQLITE", self._connName)
        path = os.path.join(Setting.GetStatePath(), "batch_sr_tool.db")
        self.db.setDatabaseName(path)
        if not self.db.open():
            Log.Warn(self.db.lastError().text())

        query = QSqlQuery(self.db)
        sql = """\
            create table if not exists batch_sr_item(id int primary key,\
            filename varchar,\
            path varchar,\
            addTime int,\
            tick varchar,\
            status int,\
            msg varchar\
            )\
            """
        suc = query.exec(sql)
        if not suc:
            Log.Warn(query.lastError().text())

    def Close(self):
        if getattr(self, "db", None) is not None and self.db.isOpen():
            self.db.close()

    def GetSaveStr(self, name):
        return name.replace("'", "''")

    def ClearBatchSrItem(self):
        query = QSqlQuery(self.db)
        suc = query.exec("delete from batch_sr_item")
        if not suc:
            Log.Warn(query.lastError().text())

    def AddBatchSrItem(self, info2):
        info = info2
        from view.tool.batch_sr_tool_view import BatchSrItem
        assert isinstance(info, BatchSrItem)
        query = QSqlQuery(self.db)
        sql = (
            "INSERT INTO batch_sr_item(id, filename, path, addTime, tick, status, msg) "
            "VALUES (?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET filename=?, path=?, addTime=?, tick=?, status=?, msg=?"
        )
        query.prepare(sql)
        for val in (
            info.index, info.fileName, info.path, info.addTime, info.tick, info.status, info.msg,
            info.fileName, info.path, info.addTime, info.tick, info.status, info.msg,
        ):
            query.addBindValue(val)
        suc = query.exec()
        if not suc:
            Log.Warn(query.lastError().text())
        return

    def LoadBatchSrItem(self):
        query = QSqlQuery(self.db)
        sql = """
            select id, filename, path, addTime, tick, status, msg from batch_sr_item
            """

        from view.tool.batch_sr_tool_view import BatchSrItem
        suc = query.exec(sql)
        if not suc:
            Log.Warn(query.lastError().text())
        downloads = {}
        while query.next():
            # bookId, downloadEpsIds, curDownloadEpsId, curConvertEpsId, title, savePath, convertPath
            info = BatchSrItem()
            info.index = query.value(0)
            info.fileName = query.value(1)
            info.path = query.value(2)
            info.addTime = query.value(3)
            info.tick = query.value(4)
            info.status = query.value(5)
            info.msg = query.value(6)

            downloads[info.index] = info

        return downloads