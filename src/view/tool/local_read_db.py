import os.path
from contextlib import closing

from config.setting import Setting
from server.state_db import AsyncSqliteDb
from task.task_local import LocalData
from tools.log import Log


_SQL_UPSERT_LOCAL_BOOK = (
    "INSERT INTO local_book(id, title, file, path, cover, epsId, isZipFile, lastIndex, lastEpsId, "
    "addTime, lastReadTime, picCnt, main_id) "
    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
    "ON CONFLICT(id) DO UPDATE SET lastIndex=?, file=?, path=?, lastEpsId=?, addTime=?, "
    "lastReadTime=?, picCnt=?, cover=?"
)


def SnapshotLocalData(info):
    assert isinstance(info, LocalData)
    return (
        str(info.id), str(info.title or ""), str(info.file or ""), str(info.path or ""),
        str(info.cover or ""), int(info.epsId), int(bool(info.isZipFile)),
        int(info.lastIndex), int(info.lastEpsId), int(info.addTime),
        int(info.lastReadTime), int(info.picCnt), str(info.main_id or info.id),
        int(info.lastIndex), str(info.file or ""), str(info.path or ""),
        int(info.lastEpsId), int(info.addTime), int(info.lastReadTime),
        int(info.picCnt), str(info.cover or ""),
    )


def SnapshotLocalBookWithEps(info):
    rows = [SnapshotLocalData(info)]
    for epsInfo in info.eps:
        rows.append(SnapshotLocalData(epsInfo))
    return rows


class LocalReadDb(AsyncSqliteDb):
    def __init__(self, dbPath=None):
        if dbPath is None:
            dbPath = os.path.join(Setting.GetStatePath(), "local_read.db")
        AsyncSqliteDb.__init__(self, dbPath)

    def _InitSchema(self, conn):
        conn.execute(
            """
            create table if not exists local_book(
            id varchar primary key,
            title varchar,
            file varchar,
            path varchar,
            cover varchar,
            category varchar,
            epsId int,
            isZipFile int,
            lastIndex int,
            lastEpsId int,
            addTime int,
            lastReadTime int,
            picCnt int,
            pic varchar,
            main_id varchar
            )
            """
        )
        conn.execute(
            """
            create table if not exists local_category(
            category varchar,
            book_id varchar,
            unique(category,book_id)
            )
            """
        )
        conn.execute("create index if not exists idx_local_book_main_id on local_book(main_id)")
        conn.execute("create index if not exists idx_local_category_book_id on local_category(book_id)")

    def GetSaveStr(self, name):
        return name.replace("'", "''")

    @staticmethod
    def _DelCategoryImpl(conn, category):
        with conn:
            conn.execute("DELETE FROM local_category WHERE category=?", (category,))
        return True

    def DelCategory(self, category):
        self.RunSync(lambda conn: self._DelCategoryImpl(conn, str(category)))

    def DelCategoryAsync(self, category, callback=None):
        cat = str(category)
        self.Submit(lambda conn: self._DelCategoryImpl(conn, cat), callback=callback)

    @staticmethod
    def _DelBookCategoryImpl(conn, bookId):
        with conn:
            conn.execute("DELETE FROM local_category WHERE book_id=?", (bookId,))
        return True

    def DelBookCategory(self, bookID):
        self.RunSync(lambda conn: self._DelBookCategoryImpl(conn, str(bookID)))

    def DelBookCategoryAsync(self, bookID, callback=None):
        bid = str(bookID)
        self.Submit(lambda conn: self._DelBookCategoryImpl(conn, bid), callback=callback)

    @staticmethod
    def _AddCategoryImpl(conn, category, bookId):
        with conn:
            conn.execute(
                "INSERT OR IGNORE INTO local_category(category, book_id) VALUES (?, ?)",
                (category, bookId),
            )
        return True

    def AddCategory(self, category, bookId=""):
        self.RunSync(lambda conn: self._AddCategoryImpl(conn, str(category), str(bookId)))

    def AddCategoryAsync(self, category, bookId="", callback=None):
        cat = str(category)
        bid = str(bookId)
        self.Submit(lambda conn: self._AddCategoryImpl(conn, cat, bid), callback=callback)

    @staticmethod
    def _MoveBooksCategoryImpl(conn, bookIds, categories):
        with conn:
            for bookId in bookIds:
                conn.execute("DELETE FROM local_category WHERE book_id=?", (bookId,))
                if categories:
                    conn.executemany(
                        "INSERT OR IGNORE INTO local_category(category, book_id) VALUES (?, ?)",
                        [(cat, bookId) for cat in categories],
                    )
        return True

    def MoveBooksCategoryAsync(self, bookIds, categoryList, callback=None):
        ids = tuple(str(b) for b in bookIds)
        cats = tuple(str(c) for c in categoryList)
        if not ids:
            return
        self.Submit(lambda conn: self._MoveBooksCategoryImpl(conn, ids, cats), callback=callback)

    @staticmethod
    def _LoadCategoryImpl(conn):
        with closing(conn.execute("SELECT category, book_id FROM local_category")) as cur:
            rows = cur.fetchall()
        categoryBook = {}
        bookCategory = {}
        for category, book_id in rows:
            bookCategory.setdefault(book_id, []).append(category)
            categoryBook.setdefault(category, []).append(book_id)
        return categoryBook, bookCategory

    def LoadCategory(self):
        return self.RunSync(self._LoadCategoryImpl)

    @staticmethod
    def _SaveRowsImpl(conn, bookRows, categoryLinks=()):
        with conn:
            if bookRows:
                conn.executemany(_SQL_UPSERT_LOCAL_BOOK, bookRows)
            if categoryLinks:
                conn.executemany(
                    "INSERT OR IGNORE INTO local_category(category, book_id) VALUES (?, ?)",
                    categoryLinks,
                )
        return True

    def AddLoadLocalBook(self, info2):
        rows = tuple(SnapshotLocalBookWithEps(info2))
        self.RunSync(lambda conn: self._SaveRowsImpl(conn, rows))

    def AddLoadLocalBookAsync(self, info2, callback=None):
        rows = tuple(SnapshotLocalBookWithEps(info2))
        self.Submit(lambda conn: self._SaveRowsImpl(conn, rows), callback=callback)

    def AddLoadLocalEpsBook(self, info2):
        row = SnapshotLocalData(info2)
        self.RunSync(lambda conn: self._SaveRowsImpl(conn, (row,)))

    def AddLoadLocalEpsBookAsync(self, info2, callback=None):
        row = SnapshotLocalData(info2)
        self.Submit(lambda conn: self._SaveRowsImpl(conn, (row,)), callback=callback)

    def AddLoadLocalBook2(self, info2):
        self.AddLoadLocalEpsBook(info2)

    def SaveImportedBooksAsync(self, books, categoryLinks=(), callback=None):
        rows = []
        for book in books:
            rows.extend(SnapshotLocalBookWithEps(book))
        rowTuple = tuple(rows)
        catTuple = tuple((str(c), str(b)) for c, b in categoryLinks)
        if not rowTuple and not catTuple:
            return
        self.Submit(lambda conn: self._SaveRowsImpl(conn, rowTuple, catTuple), callback=callback)

    @staticmethod
    def _DelBooksImpl(conn, bookIds):
        with conn:
            for bookId in bookIds:
                conn.execute("DELETE FROM local_book WHERE id=?", (bookId,))
                conn.execute("DELETE FROM local_book WHERE main_id=?", (bookId,))
                conn.execute("DELETE FROM local_category WHERE book_id=?", (bookId,))
        return True

    def DelDownloadDB(self, bookId):
        self.RunSync(lambda conn: self._DelBooksImpl(conn, (str(bookId),)))

    def DelDownloadDBAsync(self, bookId, callback=None):
        bid = str(bookId)
        self.Submit(lambda conn: self._DelBooksImpl(conn, (bid,)), callback=callback)

    def DelBooksBatch(self, bookIds):
        ids = tuple(str(b) for b in bookIds)
        if not ids:
            return
        self.RunSync(lambda conn: self._DelBooksImpl(conn, ids))

    def DelBooksBatchAsync(self, bookIds, callback=None):
        ids = tuple(str(b) for b in bookIds)
        if not ids:
            return
        self.Submit(lambda conn: self._DelBooksImpl(conn, ids), callback=callback)

    @staticmethod
    def _LoadLocalBookImpl(conn):
        with closing(conn.execute(
            "select id, main_id, title, file, path, cover, epsId, isZipFile, lastIndex, lastEpsId, "
            "addTime, lastReadTime, picCnt, pic from local_book"
        )) as cur:
            rows = cur.fetchall()

        downloads = {}
        for row in rows:
            info = LocalData()
            info.id = row[0]
            info.main_id = row[1]
            info.title = row[2]
            info.file = row[3]
            info.path = row[4]
            info.cover = row[5]
            info.epsId = row[6]
            info.isZipFile = bool(row[7])
            info.lastIndex = row[8]
            info.lastEpsId = row[9]
            info.addTime = row[10]
            info.lastReadTime = row[11]
            info.picCnt = row[12]
            downloads[info.id] = info
        books = {}
        for v in downloads.values():
            if v.main_id != v.id:
                newV = downloads.get(v.main_id)
                if not newV:
                    continue
                newV.eps.append(v)
            else:
                books[v.id] = v
        for book in books.values():
            if book.eps:
                book.eps.sort(key=lambda a: a.epsId)
        return books

    def LoadLocalBook(self):
        return self.RunSync(self._LoadLocalBookImpl)

    @classmethod
    def _LoadAllImpl(cls, conn):
        categoryBook, bookCategory = cls._LoadCategoryImpl(conn)
        books = cls._LoadLocalBookImpl(conn)
        return categoryBook, bookCategory, books

    def LoadAll(self):
        return self.RunSync(self._LoadAllImpl)

    def LoadAllAsync(self, callback, errorCallback=None):
        self.Submit(self._LoadAllImpl, callback=callback, errorCallback=errorCallback)

    def Search(self, searchTxt):
        pattern = f"%{searchTxt}%"

        def _op(conn):
            with closing(conn.execute(
                "select id from local_book where id = main_id and title like ?",
                (pattern,),
            )) as cur:
                return [row[0] for row in cur.fetchall()]

        try:
            return self.RunSync(_op)
        except Exception as es:
            Log.Error(es)
            return []
