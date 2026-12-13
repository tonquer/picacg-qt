import os.path
import sqlite3
import threading
from contextlib import closing

from config.setting import Setting
from task.task_local import LocalData
from tools.log import Log


class LocalReadDb(object):
    def __init__(self):
        self._lock = threading.RLock()
        self.db = sqlite3.connect(os.path.join(Setting.GetStatePath(), "local_read.db"), check_same_thread=False)

        sql = """\
            create table if not exists local_book(\
            id varchar primary key,\
            title varchar,\
            file varchar,\
            path varchar,\
            cover varchar,\
            category varchar,\
            epsId int,\
            isZipFile int,\
            lastIndex int,\
            lastEpsId int,\
            addTime int,\
            lastReadTime int,\
            picCnt int,\
            pic varchar,\
            main_id varchar\
            )\
            """
        try:
            with self._lock, self.db:
                self.db.execute(sql)
        except Exception as es:
            Log.Error(es)

        sql = """\
            create table if not exists local_category(\
            category varchar,\
            book_id varchar,\
            unique(category,book_id)\
            )\
            """
        try:
            with self._lock, self.db:
                self.db.execute(sql)
                self.db.execute("create index if not exists idx_local_book_main_id on local_book(main_id)")
                self.db.execute("create index if not exists idx_local_category_book_id on local_category(book_id)")
        except Exception as es:
            Log.Error(es)

    def Close(self):
        with self._lock:
            if getattr(self, "db", None) is not None:
                try:
                    self.db.close()
                except Exception as es:
                    Log.Error(es)
                self.db = None

    def DelCategory(self, category):
        with self._lock, self.db:
            with closing(self.db.cursor()) as cur:
                cur.execute("delete from local_category where category=?", (category,))
        return

    def DelBookCategory(self, bookID):
        with self._lock, self.db:
            with closing(self.db.cursor()) as cur:
                cur.execute("delete from local_category where book_id=?", (bookID,))

    def AddCategory(self, category, bookId=""):
        try:
            with self._lock, self.db:
                with closing(self.db.cursor()) as cur:
                    cur.execute("INSERT OR IGNORE INTO local_category(category, book_id) values (?, ?)", (category, bookId))
        except Exception as es:
            Log.Error(es)
        return

    def LoadCategory(self):
        with self._lock:
            with closing(self.db.cursor()) as cur:
                cur.execute("select category, book_id from local_category")
                rows = cur.fetchall()
        categoryBook = {}
        bookCategory = {}
        for query in rows:
            category = query[0]
            book_id = query[1]
            data = bookCategory.setdefault(book_id, [])
            data.append(category)

            data2 = categoryBook.setdefault(category, [])
            data2.append(book_id)

        return categoryBook, bookCategory

    def GetSaveStr(self, name):
        return name.replace("'", "''")

    def AddLoadLocalBook(self, info2):
        info = info2
        assert isinstance(info, LocalData)
        with self._lock, self.db:
            with closing(self.db.cursor()) as cur:
                self._InsertLocalBook(cur, info)
                for epsInfo in info2.eps:
                    self._InsertLocalBook(cur, epsInfo)
        return

    def AddLoadLocalEpsBook(self, info2):
        info = info2
        assert isinstance(info, LocalData)
        with self._lock, self.db:
            with closing(self.db.cursor()) as cur:
                self._InsertLocalBook(cur, info)
        return

    def _InsertLocalBook(self, cur, info):
        assert isinstance(info, LocalData)
        sql = (
            "INSERT INTO local_book(id, title, file, path, cover, epsId, isZipFile, lastIndex, lastEpsId, "
            "addTime, lastReadTime, picCnt, main_id) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET lastIndex=?, file=?, path=?, lastEpsId=?, addTime=?, "
            "lastReadTime=?, picCnt=?, cover=?"
        )
        cur.execute(sql, (
            info.id, info.title, info.file, info.path, info.cover, info.epsId, int(info.isZipFile),
            info.lastIndex, info.lastEpsId, info.addTime, info.lastReadTime, info.picCnt, info.main_id,
            info.lastIndex, info.file, info.path, info.lastEpsId, info.addTime,
            info.lastReadTime, info.picCnt, info.cover,
        ))

    def AddLoadLocalBook2(self, info2):
        with self._lock, self.db:
            with closing(self.db.cursor()) as cur:
                self._InsertLocalBook(cur, info2)

    def DelDownloadDB(self, bookId):
        with self._lock, self.db:
            with closing(self.db.cursor()) as cur:
                cur.execute("delete from local_book where id=?", (bookId,))
                cur.execute("delete from local_book where main_id=?", (bookId,))
                cur.execute("delete from local_category where book_id=?", (bookId,))
        return

    def LoadLocalBook(self):
        with self._lock:
            with closing(self.db.cursor()) as cur:
                cur.execute(
                    "select id, main_id, title, file, path, cover, epsId, isZipFile, lastIndex, lastEpsId, "
                    "addTime, lastReadTime, picCnt, pic from local_book"
                )
                rows = cur.fetchall()

        downloads = {}
        for query in rows:
            info = LocalData()
            info.id = query[0]
            info.main_id = query[1]
            info.title = query[2]
            info.file = query[3]
            info.path = query[4]
            info.cover = query[5]
            info.epsId = query[6]
            info.isZipFile = bool(query[7])
            info.lastIndex = query[8]
            info.lastEpsId = query[9]
            info.addTime = query[10]
            info.lastReadTime = query[11]
            info.picCnt = query[12]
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

    def Search(self, searchTxt):
        try:
            with self._lock:
                with closing(self.db.cursor()) as cur:
                    cur.execute(
                        "select id from local_book where id = main_id and title like ?",
                        (f"%{searchTxt}%",),
                    )
                    return [row[0] for row in cur.fetchall()]
        except Exception as es:
            Log.Error(es)
            return []
