import json
import os.path
import time

from PySide6.QtSql import QSqlDatabase, QSqlQuery

from config.setting import Setting
from tools.log import Log
from view.download.download_item import DownloadItem, DownloadEpsItem


class DownloadDb(object):
    def __init__(self):
        self._connName = "download"
        if QSqlDatabase.contains(self._connName):
            self.db = QSqlDatabase.database(self._connName)
        else:
            self.db = QSqlDatabase.addDatabase("QSQLITE", self._connName)
        path = os.path.join(Setting.GetStatePath(), "download.db")
        self.db.setDatabaseName(path)
        if not self.db.open():
            Log.Warn(self.db.lastError().text())

        query = QSqlQuery(self.db)
        sql = """\
            create table if not exists download(\
            bookId varchar primary key,\
            downloadEpsIds varchar,\
            curDownloadEpsId int,\
            curConvertEpsId int,\
            tick int,\
            title varchar,\
            savePath varchar,\
            convertPath varchar,\
            status varchar,\
            convertStatus varchar\
            )\
            """
        suc = query.exec(sql)
        if not suc:
            a = query.lastError().text()
            Log.Warn(a)

        self._EnsureColumns("download", [
            ("tick", """ALTER TABLE 'download' ADD 'tick' int DEFAULT 1683388800;"""),
        ])

        query = QSqlQuery(self.db)
        sql = """\
            create table if not exists download_eps(\
            bookId varchar,\
            epsId int,\
            epsTitle varchar,\
            picCnt int,\
            curPreDownloadIndex int,\
            curPreConvertId int,\
            primary key (bookId,epsId)\
            )\
            """
        suc = query.exec(sql)
        if not suc:
            a = query.lastError().text()
            Log.Warn(a)

    def Close(self):
        if getattr(self, "db", None) is not None and self.db.isOpen():
            self.db.close()

    def _ExecParams(self, sql, params=()):
        query = QSqlQuery(self.db)
        query.prepare(sql)
        for value in params:
            query.addBindValue(value)
        suc = query.exec()
        if not suc:
            Log.Warn(query.lastError().text())
        return suc

    def _EnsureColumns(self, tableName, columns):
        query = QSqlQuery(self.db)
        if not query.exec(f"PRAGMA table_info('{tableName}')"):
            Log.Warn(query.lastError().text())
            return
        existing = set()
        while query.next():
            existing.add(str(query.value(1)).lower())
        for colName, sql in columns:
            if colName.lower() in existing:
                continue
            alterQuery = QSqlQuery(self.db)
            if not alterQuery.exec(sql):
                Log.Warn(alterQuery.lastError().text())

    def DelDownloadDB(self, bookId):
        self._ExecParams("delete from download where bookId=?", (bookId,))
        self._ExecParams("delete from download_eps where bookId=?", (bookId,))
        return

    def AddDownloadDB(self, task):
        assert isinstance(task, DownloadItem)
        tick = int(time.time())
        epsJson = json.dumps(task.epsIds)
        sql = (
            "INSERT INTO download(bookId, downloadEpsIds, curDownloadEpsId, curConvertEpsId, title, "
            "savePath, convertPath, status, convertStatus, tick) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(bookId) DO UPDATE SET downloadEpsIds=?, curDownloadEpsId=?, curConvertEpsId=?, "
            "title=?, savePath=?, convertPath=?, status=?, convertStatus=?"
        )
        self._ExecParams(sql, (
            task.bookId, epsJson, task.curDownloadEpsId, task.curConvertEpsId, task.title,
            task.savePath, task.convertPath, task.status, task.convertStatus, tick,
            epsJson, task.curDownloadEpsId, task.curConvertEpsId, task.title,
            task.savePath, task.convertPath, task.status, task.convertStatus,
        ))
        return

    def AddDownloadEpsDB(self, info):
        assert isinstance(info, DownloadEpsItem)
        sql = (
            "INSERT INTO download_eps(bookId, epsId, epsTitle, picCnt, curPreDownloadIndex, curPreConvertId) "
            "VALUES (?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(bookId, epsId) DO UPDATE SET epsTitle=?, picCnt=?, curPreDownloadIndex=?, curPreConvertId=?"
        )
        self._ExecParams(sql, (
            info.bookId, info.epsId, info.epsTitle, info.picCnt, info.curPreDownloadIndex, info.curPreConvertId,
            info.epsTitle, info.picCnt, info.curPreDownloadIndex, info.curPreConvertId,
        ))
        return

    def LoadDownload(self, owner):
        query = QSqlQuery(self.db)
        suc = query.exec(
            """
            select bookId,downloadEpsIds,curDownloadEpsId,curConvertEpsId,title,savePath,convertPath,status,convertStatus,tick  from download
            """
        )
        if not suc:
            Log.Warn(query.lastError().text())
        downloads = {}
        while query.next():
            # bookId, downloadEpsIds, curDownloadEpsId, curConvertEpsId, title, savePath, convertPath
            info = DownloadItem()
            info.bookId = query.value(0)
            data = json.loads(query.value(1))
            info.epsIds = [int(i) for i in data]
            info.curDownloadEpsId = query.value(2)
            info.curConvertEpsId = query.value(3)
            info.title = query.value(4)
            info.savePath = query.value(5)
            info.convertPath = query.value(6)
            info.status = query.value(7)
            info.convertStatus = query.value(8)
            info.tick = query.value(9)
            downloads[info.bookId] = info

        query = QSqlQuery(self.db)
        suc = query.exec(
            """
            select * from download_eps
            """
        )
        if not suc:
            Log.Warn(query.lastError().text())
        while query.next():
            # bookId, epsId, epsTitle, picCnt, curPreDownloadIndex, curPreConvertId

            bookId = query.value(0)
            task = downloads.get(bookId)
            if not task:
                continue
            info = DownloadEpsItem()
            info.bookId = bookId
            info.epsId = query.value(1)
            info.epsTitle = query.value(2)
            info.picCnt = query.value(3)
            info.curPreDownloadIndex = query.value(4)
            info.curPreConvertId = query.value(5)
            task.epsInfo[info.epsId] = info

        return downloads
