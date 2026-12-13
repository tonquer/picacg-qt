import os.path
import time

from PySide6.QtSql import QSqlDatabase, QSqlQuery

from config.setting import Setting
from server.book_mapping import DbBook, book_from_row
from server.book_query import FavoriteQuery
from tools.page_result import PageRequest
from tools.book import Book
from tools.langconv import Converter
from tools.log import Log
from tools.pagination import FAVORITE_PAGE_SIZE

class LocalFavoriteItem(DbBook):
    def __init__(self):
        DbBook.__init__(self)
        self.add_tick = 0
        self.tick = 0


class LocalFavoriteDb(object):
    def __init__(self):
        self._connName = "favorite"
        if QSqlDatabase.contains(self._connName):
            self.db = QSqlDatabase.database(self._connName)
        else:
            self.db = QSqlDatabase.addDatabase("QSQLITE", self._connName)
        path = os.path.join(Setting.GetStatePath(), "favorite.db")
        self.db.setDatabaseName(path)
        if not self.db.open():
            Log.Warn(self.db.lastError().text())
        sqlList = ["""\
            create table if not exists favorite(\
            bookId varchar primary key,\
            title varchar,\
            author varchar,\
            chineseTeam varchar,\
            epsCount int,\
            pages int,\
            finished int,\
            created_at varchar,\
            updated_at varchar,\
            fileServer varchar,\
            path varchar,\
            categories varchar,\
            tags varchar,\
            description varchar, \
            tick int  DEFAULT 0\
            )\
            """,
            """\
                        create table if not exists favorite_fold(\
                        fid INTEGER primary key autoincrement,\
                        name varchar,\
                        tick int,\
                        UNIQUE(name)\
                        )\
                        """,
            """\
                        create table if not exists favorite_fid(\
                        fid int,\
                        bookId varchar\
                        )\
                        """,
            "create index if not exists idx_favorite_fid_bookId on favorite_fid(bookId)",
        ]
        for sql in sqlList:
            query = QSqlQuery(self.db)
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
        return suc, query

    def DelFavoriteDB(self, bookId):
        self._ExecParams("delete from favorite where bookId=?", (bookId,))
        self._ExecParams("delete from favorite_fid where bookId=?", (bookId,))
        return

    def AddBookToDB(self, book):
        if isinstance(book, DbBook):
            url = book.fileServer or ""
            path = book.path or ""
        elif isinstance(book, Book):
            thumb = book.thumb or {}
            url = thumb.get('fileServer', "")
            path = thumb.get('path', "")
        else:
            raise TypeError(f"Unsupported book type: {type(book).__name__}")
        tick = int(time.time())
        conv = Converter('zh-hans')
        rawCategories = ",".join(book.categories) if isinstance(book.categories, (list, tuple)) else str(book.categories or "")
        rawTags = ",".join(book.tags) if isinstance(book.tags, (list, tuple)) else str(book.tags or "")
        sql = (
            "replace INTO favorite(bookId, title, author, chineseTeam, description, epsCount, pages, finished, "
            "categories, tags, created_at, updated_at, path, fileServer, tick) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
        )
        self._ExecParams(sql, (
            book.id,
            conv.convert(str(book.title or "")),
            conv.convert(str(book.author or "")),
            conv.convert(str(book.chineseTeam or "")),
            conv.convert(str(book.description or "")),
            book.epsCount,
            book.pagesCount,
            int(bool(book.finished)),
            conv.convert(rawCategories),
            conv.convert(rawTags),
            book.created_at,
            book.updated_at,
            path,
            url,
            tick,
        ))
        return

    def AddFavoriteFid(self, name):
        suc, _ = self._ExecParams(
            "INSERT INTO favorite_fold(name, tick) VALUES (?, ?)",
            (name, int(time.time())),
        )
        return suc

    def DelFavoriteFid(self, fid):
        self._ExecParams("delete from favorite_fold where fid=?", (fid,))
        self._ExecParams("delete from favorite_fid where fid=?", (fid,))
        return True

    def AddBookFavoriteFid(self, bookId, fid):
        self.DelBookFavoriteFid(bookId)
        if fid == 0:
            return True
        suc, _ = self._ExecParams(
            "INSERT INTO favorite_fid(fid, bookId) VALUES (?, ?)",
            (fid, bookId),
        )
        return suc

    def UpdateBookFavoriteFid(self, bookId, fids):
        inTx = self.db.transaction()
        try:
            if not self.DelBookFavoriteFid(bookId):
                if inTx:
                    self.db.rollback()
                return False
            if fids != [0]:
                for fid in fids:
                    if fid == 0:
                        continue
                    suc, _ = self._ExecParams(
                        "INSERT INTO favorite_fid(fid, bookId) VALUES (?, ?)",
                        (fid, bookId),
                    )
                    if not suc:
                        if inTx:
                            self.db.rollback()
                        return False
            if inTx:
                self.db.commit()
            return True
        except Exception as es:
            Log.Error(es)
            if inTx:
                self.db.rollback()
            return False

    # def UpdateBookEpsNum(self, bookId, epsNum, updateTick):
    #     query = QSqlQuery(self.db)
    #     sql = f"UPDATE favorite SET max_eps_num={epsNum}, last_uptick={updateTick} WHERE bookId='{bookId}' and max_eps_num!={epsNum}"
    #     suc = query.exec_(sql)
    #     if not suc:
    #         Log.Warn(query.lastError().text())
    #         return False
    #     return True

    # def UpdateBookInfo(self, book):
    #     query = QSqlQuery(self.db)
    #     tagStr = Converter('zh-hans').convert(",".join(book.baseInfo.tagList).replace("'", "''"))
    #     author = Converter('zh-hans').convert(",".join(book.baseInfo.authorList).replace("'", "''"))
    #     coverUrl = book.baseInfo.coverUrl
    #     des = Converter('zh-hans').convert(book.pageInfo.des).replace("'", "''")
    #     title = Converter('zh-hans').convert(book.baseInfo.title).replace("'", "''")
    #     sql = f"UPDATE favorite SET description='{des}', title='{title}', coverUrl='{coverUrl}', author='{author}', tagList='{tagStr}' WHERE bookId='{book.baseInfo.bookId}'"
    #     suc = query.exec_(sql)
    #     if not suc:
    #         Log.Warn(query.lastError().text())
    #         return False
    #     return True

    def DelBookFavoriteFid(self, book_id):
        suc, _ = self._ExecParams("delete from favorite_fid where bookId=?", (book_id,))
        return suc

    def LoadFold(self):
        sql = "select fid, name from favorite_fold where 1"
        query = QSqlQuery(self.db)
        suc = query.exec(sql)
        data = {}
        if not suc:
            Log.Warn(query.lastError().text())
            return data
        while query.next():
            fid = query.value(0)
            name = query.value(1)
            data[int(fid)] = name
        return data

    def LoadBookFold(self):
        sql = "select fid, bookId from favorite_fid where 1"
        query = QSqlQuery(self.db)
        suc = query.exec(sql)
        data = {}
        if not suc:
            Log.Warn(query.lastError().text())
            return data
        while query.next():
            fid = query.value(0)
            bookId = query.value(1)
            data.setdefault(int(fid), set())
            data[int(fid)].add(bookId)
        return data

    def QueryFavorites(self, criteria, page=None):
        statement = criteria.statement(page)
        query = QSqlQuery(self.db)
        query.prepare(statement.sql)
        for value in statement.params:
            query.addBindValue(value)
        if not query.exec():
            Log.Warn(query.lastError().text())
            return []
        record = query.record()
        columns = [record.fieldName(index) for index in range(record.count())]
        data = []
        while query.next():
            row = [query.value(index) for index in range(len(columns))]
            data.append(book_from_row(columns, row, LocalFavoriteItem))
        return data

    def SearchFavorite(self, page, sortKey=0, sortId=0, fid=0, searchText=""):
        """兼容旧列表查询入口，负页号表示读取完整匹配集合。"""
        criteria = FavoriteQuery.from_legacy(searchText, fid, sortKey, sortId)
        request = None if page < 0 else PageRequest(max(1, page), FAVORITE_PAGE_SIZE)
        return self.QueryFavorites(criteria, request)
