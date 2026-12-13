import json
import os.path
import time

from PySide6.QtSql import QSqlDatabase, QSqlQuery

from config.setting import Setting
from tools.log import Log
from view.download.download_item import DownloadItem, DownloadEpsItem
from view.nas.nas_item import NasUploadItem, NasInfoItem


class NasDb(object):
    def __init__(self):
        self._connName = "nas"
        if QSqlDatabase.contains(self._connName):
            self.db = QSqlDatabase.database(self._connName)
        else:
            self.db = QSqlDatabase.addDatabase("QSQLITE", self._connName)
        path = os.path.join(Setting.GetStatePath(), "nas.db")
        self.db.setDatabaseName(path)
        if not self.db.open():
            Log.Warn(self.db.lastError().text())

        query = QSqlQuery(self.db)
        sql = """\
            create table if not exists nas_info(\
            nas_id int primary key,\
            title varchar ,\
            address varchar,\
            port int, \
            type int ,\
            user varchar ,\
            passwd varchar ,\
            compress_index int,\
            save_index int,\
            dir_index int,\
            is_waifu2x int,\
            path varchar ,\
            tick int \
            )\
            """
        suc = query.exec(sql)
        if not suc:
            Log.Warn(query.lastError().text())

        query = QSqlQuery(self.db)
        sql = """\
            create table if not exists nas_upload(\
            book_id varchar ,\
            title varchar,\
            nas_id int,\
            eps_ids varchar, \
            curPreUpIndex int,\
            tick int, \
            status int ,\
            status_msg int ,\
            primary key (book_id,nas_id)\
            )\
            """
        suc = query.exec(sql)
        if not suc:
            Log.Warn(query.lastError().text())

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

    def DelUploadDB(self, nas_id, book_id):
        self._ExecParams("delete from nas_upload where nas_id=? and book_id=?", (nas_id, book_id))
        return

    def AddUploadDB(self, task):
        assert isinstance(task, NasUploadItem)
        statusMsg = int(task.statusMsg) if str(task.statusMsg).isdigit() else 0
        epsJson = json.dumps(task.epsIds)
        sql = (
            "INSERT INTO nas_upload(nas_id, book_id, eps_ids, title, curPreUpIndex, tick, status, status_msg) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(nas_id, book_id) DO UPDATE SET eps_ids=?, title=?, curPreUpIndex=?, tick=?, status=?, status_msg=?"
        )
        self._ExecParams(sql, (
            task.nasId, task.bookId, epsJson, task.title, task.curPreUpIndex, task.tick, task.status, statusMsg,
            epsJson, task.title, task.curPreUpIndex, task.tick, task.status, statusMsg,
        ))
        return

    def LoadUpload(self, owner):
        query = QSqlQuery(self.db)
        suc = query.exec(
            """
            select eps_ids,nas_id,book_id,title,curPreUpIndex,tick,status,status_msg  from nas_upload
            """
        )
        if not suc:
            Log.Warn(query.lastError().text())
        downloads = {}
        while query.next():
            info = NasUploadItem()
            data = json.loads(query.value(0))
            info.epsIds = [int(i) for i in data]
            info.nasId = query.value(1)
            info.bookId = query.value(2)
            info.title = query.value(3)
            info.curPreUpIndex = query.value(4)
            info.tick = query.value(5)
            info.status = query.value(6)
            info.statusMsg = query.value(7)
            downloads[info.key] = info

        return downloads

    def DelNasDB(self, nas_id):
        self._ExecParams("delete from nas_info where nas_id=?", (nas_id,))
        return

    def AddNasDB(self, task):
        assert isinstance(task, NasInfoItem)
        tick = getattr(task, "tick", 0) or int(time.time())
        sql = (
            "INSERT INTO nas_info(nas_id, title, address, type, user, passwd, compress_index, save_index, "
            "dir_index, is_waifu2x, path, port, tick) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(nas_id) DO UPDATE SET title=?, address=?, type=?, user=?, passwd=?, "
            "compress_index=?, save_index=?, dir_index=?, is_waifu2x=?, path=?, port=?, tick=?"
        )
        self._ExecParams(sql, (
            task.nasId, task.title, task.address, task.type, task.user, task.passwd,
            task.compress_index, task.save_index, task.dir_index, task.is_waifu2x, task.path, task.port, tick,
            task.title, task.address, task.type, task.user, task.passwd,
            task.compress_index, task.save_index, task.dir_index, task.is_waifu2x, task.path, task.port, tick,
        ))
        return

    def LoadNasInfo(self, owner):
        query = QSqlQuery(self.db)
        suc = query.exec(
            """
            select nas_id,\
            title  ,\
            address ,\
            type  ,\
            user  ,\
            passwd ,\
            compress_index,\
            save_index ,\
            dir_index ,\
            is_waifu2x ,\
            tick, \
            path,\
            port
            from nas_info
            """
        )
        if not suc:
            Log.Warn(query.lastError().text())
        downloads = {}
        while query.next():
            # bookId, downloadEpsIds, curDownloadEpsId, curConvertEpsId, title, savePath, convertPath
            info = NasInfoItem()
            info.nasId = query.value(0)
            info.title = query.value(1)
            info.address = query.value(2)
            info.type = query.value(3)
            info.user = query.value(4)
            info.passwd = query.value(5)
            info.compress_index = query.value(6)
            info.save_index = query.value(7)
            info.dir_index = query.value(8)
            info.is_waifu2x = query.value(9)
            info.tick = query.value(10)
            info.path = query.value(11)
            info.port = query.value(12)

            downloads[info.nasId] = info

        return downloads
