import os
import pickle
import shutil
import sqlite3
import sys
import threading
import time
from contextlib import closing
from datetime import timezone, timedelta, datetime
from queue import Queue

# 一本书
from config import config
from config.setting import Setting
from qt_owner import QtOwner
from task.task_sql import TaskSql
from tools.book import BookMgr
from tools.log import Log
from tools.singleton import Singleton
from tools.status import Status
from tools.tool import time_me
# 保留 DbBook 的旧导入路径和历史序列化兼容性。
from server.book_mapping import DbBook, book_projection, books_from_cursor
from server.book_query import BookQuery, SqlStatement, books_by_ids_statement, execute_statement
from tools.page_result import PageRequest, PageResult


class SqlServer(Singleton):
    DbInfos = dict()
    DbInfos["book"] = "book.db"

    TaskCheck = 0
    TaskTypeSql = 1
    TaskTypeSelectBook = 100
    TaskTypeSelectWord = 101
    TaskTypeSelectUpdate = 102
    TaskTypeSelectFavorite = 103
    TaskTypeCacheBook = 104  # 缓存
    TaskTypeCacheBookByShareId = 107  # 缓存
    TaskTypeCategoryBookNum = 105  # 查询分类数量
    TaskTypeSearchBookNum = 106  # 查询分页数量
    TaskTypeSelectBookPage = 108  # 查询书籍与分页总数

    TaskTypeSelectBookAllIds = 109  # 获取所有bookIds
    TaskTypeUpdateBook = 2
    TaskTypeUpdateFavorite = 3
    TaskTypeClose = 4

    def __init__(self):
        self._inQueue = {}
        self._threads = []
        self.cacheWord = []
        self.data = []
        for i in self.DbInfos.keys():
            self._inQueue[i] = Queue()
            thread = threading.Thread(target=self._Run, args=(i,))
            thread.name = "DB-" + str(i)
            thread.daemon = True
            thread.start()
            self._threads.append(thread)

    def AddSqlTask(self, table, taskType, data, taskId):
        self._inQueue[table].put((taskType, data, taskId))

    def SetCacheWord(self, data):
        self.cacheWord = data
        self.LoadCacheWord()

    def Stop(self):
        SqlServer.SaveCacheWord()
        for i in self.DbInfos.keys():
            self._inQueue[i].put((self.TaskTypeClose, "", ""))
        for thread in list(getattr(self, "_threads", [])):
            if thread.is_alive() and thread is not threading.current_thread():
                thread.join(timeout=2.0)

    @staticmethod
    def _ParseVersionTuple(ver):
        parts = []
        for token in str(ver or "").lstrip("vV").split("."):
            digits = ""
            for ch in token:
                if ch.isdigit():
                    digits += ch
                else:
                    break
            parts.append(int(digits) if digits else 0)
        return tuple(parts)

    def CheckMacOSInitDb(self, bookPath):
        if not sys.platform == "darwin":
            return
        srcPath = "db"
        srcDbPath = os.path.join(srcPath, bookPath)
        destPath = Setting.GetDBPath()
        destDbPath = os.path.join(destPath, bookPath)
        versionFile = os.path.join(destPath, "version")
        if os.path.isfile(versionFile) and os.path.isfile(destDbPath):
            with open(versionFile, "r", encoding="utf8") as f:
                data = f.read()
                ver = data.strip("\n").strip("\r").strip(" ")
            if self._ParseVersionTuple(ver) >= self._ParseVersionTuple(config.UpdateVersion):
                return
        if not os.path.isfile(srcDbPath):
            return
        if srcDbPath == destDbPath:
            return
        shutil.copy2(srcDbPath, destDbPath)
        with open(versionFile, "w", encoding="utf8") as f:
            f.write(config.UpdateVersion)
        return

    def _Run(self, bookName):
        bookPath = self.DbInfos.get(bookName)
        isInit = True
        conn = None
        try:
            self.CheckMacOSInitDb(bookPath)
            path = os.path.join(Setting.GetDBPath(), bookPath)
            if not os.path.isfile(path):
                QtOwner().isUseDb = False
                isInit = False
            else:
                conn = sqlite3.connect(path, timeout=5)
                conn.execute("PRAGMA journal_mode=WAL")
                self.__DoCheckHavePicaID(conn)
        except Exception as es:
            Log.Error(es)
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass
                conn = None
            QtOwner().isUseDb = False
            isInit = False

        inQueue = self._inQueue[bookName]
        try:
            while True:
                taskType, data, backId = inQueue.get(True)
                try:
                    if taskType == self.TaskTypeClose:
                        break
                    result = self._SqlFailureResult(taskType)
                    try:
                        if isInit:
                            if taskType == self.TaskCheck:
                                with closing(conn.execute("select * from system")) as cur:
                                    cur.fetchone()
                                result = "1"
                            elif taskType == self.TaskTypeSql:
                                with conn:
                                    with closing(execute_statement(conn, data)):
                                        pass
                                result = ""
                            elif taskType == self.TaskTypeSelectBook:
                                result = self._SelectBook(conn, data, backId)
                            elif taskType == self.TaskTypeSelectBookPage:
                                result = self._SelectBookPage(conn, data, backId)
                            elif taskType == self.TaskTypeSelectWord:
                                result = self._SelectWord(conn, data, backId)
                            elif taskType == self.TaskTypeSelectUpdate:
                                result = self._SelectUpdateInfo(conn, data, backId)
                            elif taskType == self.TaskTypeSelectFavorite:
                                result = self._SelectFavoriteIds(conn, data, backId)
                            elif taskType == self.TaskTypeCacheBook:
                                result = self._SelectCacheBook(conn, data, backId)
                            elif taskType == self.TaskTypeCategoryBookNum:
                                result = self._SelectCategoryBookNum(conn, data, backId)
                            elif taskType == self.TaskTypeSearchBookNum:
                                result = self._SelectBookNum(conn, data, backId)
                            elif taskType == self.TaskTypeUpdateFavorite:
                                result = self._UpdateFavorite(conn, data, backId)
                            elif taskType == self.TaskTypeUpdateBook:
                                result = self._UpdateBookInfo(conn, data, backId)
                            elif taskType == self.TaskTypeSelectBookAllIds:
                                result = self._SelectBookAllIds(conn)
                        response = pickle.dumps(result)
                    except Exception as es:
                        Log.Error(es)
                        response = pickle.dumps(self._SqlFailureResult(taskType))
                    # 每个 SQL 任务只有这一处终态通知，写操作在事务提交后才到达这里。
                    if backId:
                        TaskSql().taskObj.sqlBack.emit(backId, response)
                finally:
                    inQueue.task_done()
        finally:
            if conn is not None:
                cache = getattr(self, "_shareIdCache", None)
                if isinstance(cache, dict):
                    cache.pop(conn, None)
                try:
                    conn.close()
                except Exception as es:
                    Log.Error(es)
            Log.Info("db: close conn:{}".format(bookName))
        return

    @classmethod
    def _SqlFailureResult(cls, taskType):
        if taskType == cls.TaskCheck:
            return ""
        if taskType == cls.TaskTypeCacheBook:
            return {"st": Status.Error, "bookList": []}
        if taskType in (cls.TaskTypeUpdateBook, cls.TaskTypeUpdateFavorite):
            return {"st": Status.Error}
        return None

    def __DoCheckHavePicaID(self, conn):
        with closing(conn.cursor()) as cur:
            cur.execute("PRAGMA table_info(book);")
            allName = [data[1] for data in cur.fetchall()]
        QtOwner().isDbHavePicaID = "shareId" in allName

    def _HasShareId(self, conn):
        cache = getattr(self, "_shareIdCache", None)
        if cache is None:
            cache = {}
            self._shareIdCache = cache
        if conn in cache:
            return cache[conn]
        with closing(conn.execute("PRAGMA table_info(book)")) as cur:
            result = any(column[1] == "shareId" for column in cur.fetchall())
        cache[conn] = result
        return result

    def _SelectBook(self, conn, sql, backId):
        with closing(execute_statement(conn, sql)) as cur:
            return books_from_cursor(cur)

    def _SelectBookPage(self, conn, data, backId):
        query, request = data
        hasShareId = self._HasShareId(conn)
        _, _, count = query.statements(has_share_id=hasShareId)
        with closing(execute_statement(conn, count)) as cur:
            total = cur.fetchone()[0]
        request = request.clamp(total)
        rows, _, _ = query.statements(request, hasShareId)
        with closing(execute_statement(conn, rows)) as cur:
            books = books_from_cursor(cur)
        return PageResult.from_total(books, request, total)

    def _SelectBookNum(self, conn, sql, backId):
        with closing(execute_statement(conn, sql)) as cur:
            return cur.fetchone()[0]

    def _SelectCategoryBookNum(self, conn, sql, backId):
        from tools.category import CateGoryMgr
        if isinstance(sql, SqlStatement):
            statement = SqlStatement(
                "select category, count(*) from category where bookId in ({}) group by category".format(sql.sql),
                sql.params)
        else:
            statement = "select category, count(*) from category where bookId in ({}) group by category".format(sql)
        with closing(execute_statement(conn, statement)) as cur:
            return {CateGoryMgr().indexCategories.get(category): count
                    for category, count in cur.fetchall()}

    def _SelectWord(self, conn, sql, backId):
        with closing(conn.cursor()) as cur:
            cur.execute("select * from words")
            return [data[1] for data in cur.fetchall()]

    def _SelectBookAllIds(self, conn):
        with closing(conn.cursor()) as cur:
            cur.execute("select id from book where 1;")
            return {data[0] for data in cur.fetchall()}

    def _SelectUpdateInfo(self, conn, sql, backId):
        with closing(conn.cursor()) as cur:
            cur.execute("select id, size, time, sub_version from system where 1 order by id desc limit 1")
            nums = 0
            time = ""
            version = 0
            dbVer = ""
            for data in cur.fetchall():
                dbVer = data[0]
                nums = data[1]
                time = data[2]
                version = data[3]

            cur.execute("select count(*) from book")
            for data in cur.fetchall():
                nums = data[0]

            return dbVer, nums, time, version

    def _SelectFavoriteIds(self, conn, sql, backId):
        with closing(conn.cursor()) as cur:
            cur.execute("select id, sortId from favorite where user = ?", (Setting.UserId.value,))
            return [(data[0], data[1]) for data in cur.fetchall()]

    def _SelectCacheBook(self, conn, bookId, backId):
        hasShareId = self._HasShareId(conn)
        if isinstance(bookId, int) and not hasShareId:
            return self._SqlFailureResult(self.TaskTypeCacheBook)
        field = "shareId" if isinstance(bookId, int) else "id"
        statement = SqlStatement("SELECT {} FROM book WHERE {} = ?".format(
            book_projection(hasShareId), field), (bookId,))
        books = self._SelectBook(conn, statement, backId)
        for book in books:
            BookMgr().AddBookByDb(book)
        return {"st": Status.Ok, "bookList": books}

    @staticmethod
    def _CleanText(val):
        return val.replace("\0", "") if isinstance(val, str) else val

    @time_me
    def _UpdateBookInfo(self, conn, data, backId):
        from tools.category import CateGoryMgr
        addData, tick, version = data
        with conn:
            with closing(conn.cursor()) as cur:
                sqlWithShareId = (
                    "replace INTO book(id, title, title2, author, chineseTeam, description, epsCount, pages, finished, "
                    "likesCount, categories, tags, created_at, updated_at, path, fileServer, creator, totalLikes, "
                    "totalViews, shareId) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
                )
                sqlNoShareId = (
                    "replace INTO book(id, title, title2, author, chineseTeam, description, epsCount, pages, finished, "
                    "likesCount, categories, tags, created_at, updated_at, path, fileServer, creator, totalLikes, "
                    "totalViews) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
                )
                catIndexMap = CateGoryMgr().categoriseIndex
                for book in addData:
                    if not book:
                        continue
                    baseParams = (
                        self._CleanText(book.id),
                        self._CleanText(book.title),
                        self._CleanText(book.title2),
                        self._CleanText(book.author),
                        self._CleanText(book.chineseTeam),
                        self._CleanText(book.description),
                        book.epsCount,
                        book.pages,
                        int(book.finished),
                        book.likesCount,
                        self._CleanText(book.categories),
                        self._CleanText(book.tags),
                        self._CleanText(book.created_at),
                        self._CleanText(book.updated_at),
                        self._CleanText(book.path),
                        self._CleanText(book.fileServer),
                        self._CleanText(book.creator),
                        book.totalLikes,
                        book.totalViews,
                    )
                    if QtOwner().isDbHavePicaID and book.shareId > 0:
                        cur.execute(sqlWithShareId, baseParams + (book.shareId,))
                    else:
                        cur.execute(sqlNoShareId, baseParams)

                    cleanBookId = self._CleanText(book.id)
                    for name in (book.categories or "").split(","):
                        index = catIndexMap.get(name)
                        if not index:
                            continue
                        cur.execute("replace INTO category(bookId, category) VALUES (?, ?)", (cleanBookId, index))

                CHINA_TZ = timezone(timedelta(hours=8))
                lastUpdateDate = datetime.fromtimestamp(tick, tz=CHINA_TZ)
                strTime = lastUpdateDate.strftime('%Y-%m-%d %H:%M:%S')

                cur.execute(
                    "update system set sub_version=?, time=? where id=?",
                    (version, strTime, config.DbVersion),
                )

                Log.Info("db: update database, len:{}, version:{}, tick:{} ".format(len(addData), tick, version))
        return {"st": Status.Ok}

    def _UpdateFavorite(self, conn, addData, backId):
        cleanUser = self._CleanText(Setting.UserId.value)
        with conn:
            with closing(conn.cursor()) as cur:
                for bookId, sortId in addData:
                    if not bookId:
                        continue
                    cur.execute(
                        "replace INTO favorite(id, user, sortId) VALUES (?, ?, ?)",
                        (self._CleanText(bookId), cleanUser, sortId),
                    )
        return {"st": Status.Ok}

    @staticmethod
    def GetBookByIds(bookIds):
        return books_by_ids_statement(bookIds, QtOwner().isDbHavePicaID).legacy_sql()

    @staticmethod
    def GetBookMetrics(bookIds):
        return books_by_ids_statement(bookIds, metrics_only=True).legacy_sql()

    @staticmethod
    def Search2(wordList, isTitle, isAuthor, isDes, isTag, isCategory, isCreator,
                categorys, page, sortKey=0, sortId=0, isFinish=False, limitIds=None):
        """兼容原有三段字符串 SQL 接口，新分页调用直接传入查询条件。"""
        query = BookQuery.from_legacy(wordList, isTitle, isAuthor, isDes, isTag,
                                      isCategory, isCreator, categorys, sortKey,
                                      sortId, isFinish, limitIds)
        request = None if page < 0 else PageRequest(max(1, page))
        return tuple(statement.legacy_sql() for statement in query.statements(
            request, QtOwner().isDbHavePicaID))

    @staticmethod
    def SaveCacheWord():
        path = os.path.join(Setting.GetStatePath(), "cache_word")
        try:
            if not SqlServer().cacheWord:
                return
            f = open(path, "w+", encoding="utf-8")
            f.write("\n".join(SqlServer().cacheWord))
            f.close()
        except Exception as es:
            Log.Error(es)

    @staticmethod
    def LoadCacheWord():
        path = os.path.join(Setting.GetStatePath(), "cache_word")
        try:
            if not os.path.isfile(path):
                return
            f = open(path, "r", encoding="utf-8")
            data = f.read()
            f.close()
            for v in data.split("\n"):
                if v:
                    SqlServer().cacheWord.append(v)
        except Exception as es:
            Log.Error(es)
