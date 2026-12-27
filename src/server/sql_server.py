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
from server.book_query import BookQuery, SqlStatement, books_by_ids_statement, execute_statement, normalize_author
from tools.langconv import ToZhHans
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
    TaskTypeSelectAuthorUpdates = 110  # 按关注作者查询本地书库作品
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
                            elif taskType == self.TaskTypeSelectAuthorUpdates:
                                result = self._SelectAuthorUpdates(conn, data, backId)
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
                authorCache = getattr(self, "_authorNormCache", None)
                if isinstance(authorCache, dict):
                    authorCache.pop(conn, None)
                snapCache = getattr(self, "_authorSnapshotCache", None)
                if isinstance(snapCache, dict):
                    snapCache.pop(conn, None)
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
        cleanUser = self._CleanText(Setting.UserId.value)
        with closing(conn.cursor()) as cur:
            cur.execute("select id, sortId from favorite where user = ?", (cleanUser,))
            items = [(data[0], data[1]) for data in cur.fetchall()]
            meta = None
            cur.execute("select 1 from sqlite_master where type='table' and name='favorite_sync_meta'")
            if cur.fetchone():
                cur.execute(
                    "select remote_total, local_count from favorite_sync_meta where user = ?",
                    (cleanUser,),
                )
                row = cur.fetchone()
                if row is not None:
                    meta = (int(row[0]), int(row[1]))
            return {"items": items, "meta": meta}

    def _GetRawAuthorNormCache(self, conn):
        cache = getattr(self, "_authorNormCache", None)
        if cache is None:
            cache = {}
            self._authorNormCache = cache
        normMap = cache.get(conn)
        if normMap is None:
            normMap = {}
            cache[conn] = normMap
        return normMap

    @staticmethod
    def _NormAuthorCached(rawAuthor, normMap):
        if not rawAuthor:
            return ""
        key = normMap.get(rawAuthor)
        if key is None:
            key = normalize_author(rawAuthor)
            normMap[rawAuthor] = key
        return key

    @staticmethod
    def _MatchesAuthorSearch(authorDisplay, rawAuthor, title, title2, categories, tags, keywords):
        haystack = " ".join(
            str(part) for part in (authorDisplay, rawAuthor, title, title2, categories, tags) if part
        )
        if not haystack:
            return False
        try:
            haystack = ToZhHans(haystack)
        except Exception:
            pass
        haystack = haystack.lower()
        return all(word in haystack for word in keywords)

    def _SelectAuthorUpdates(self, conn, data, backId):
        payload = data if isinstance(data, dict) else {}
        normMap = self._GetRawAuthorNormCache(conn)
        snapCache = getattr(self, "_authorSnapshotCache", None)
        if snapCache is None:
            snapCache = {}
            self._authorSnapshotCache = snapCache

        useSnapshot = bool(payload.get("use_cached_snapshot"))
        cachedSnap = snapCache.get(conn) if useSnapshot else None
        if useSnapshot and cachedSnap is None:
            return {"snapshot_expired": True}
        if cachedSnap is not None:
            authors, favoriteIds, dbFavCount = cachedSnap
        else:
            authors = {}
            for rawKey, rawName in (payload.get("authors") or {}).items():
                key = self._NormAuthorCached(rawName or rawKey, normMap)
                if key and key not in authors:
                    authors[key] = str(rawName or rawKey).strip()
            favoriteIds = {str(bookId) for bookId in (payload.get("favorite_ids") or ()) if bookId}
            dbFavCount = 0

            dbFavUser = payload.get("db_favorite_user") or ""
            if dbFavUser:
                try:
                    with closing(conn.execute(
                        "SELECT f.id, b.author FROM favorite f LEFT JOIN book b ON f.id = b.id "
                        "WHERE f.user = ? ORDER BY f.sortId DESC",
                        (dbFavUser,),
                    )) as cur:
                        for bookId, author in cur.fetchall():
                            dbFavCount += 1
                            if bookId:
                                favoriteIds.add(str(bookId))
                            key = self._NormAuthorCached(author, normMap)
                            if key and key not in authors:
                                authors[key] = author.strip()
                except sqlite3.OperationalError as es:
                    Log.Warn("db: select favorite authors skipped: {}".format(es))

            missingIds = [str(bookId) for bookId in (payload.get("missing_author_ids") or ()) if bookId]
            for i in range(0, len(missingIds), 500):
                chunk = missingIds[i:i + 500]
                placeholders = ",".join("?" for _ in chunk)
                with closing(conn.execute(
                    "SELECT id, author FROM book WHERE id IN ({})".format(placeholders),
                    tuple(chunk),
                )) as cur:
                    for _, author in cur.fetchall():
                        key = self._NormAuthorCached(author, normMap)
                        if key and key not in authors:
                            authors[key] = author.strip()

            snapCache[conn] = (authors, favoriteIds, dbFavCount)

        page = max(1, int(payload.get("page") or 1))
        pageSize = int(payload.get("page_size", 40))
        minIso = str(payload.get("min_iso") or "")
        newSinceIso = str(payload.get("new_since_iso") or "")
        hideFavorite = bool(payload.get("hide_favorite"))
        searchKeywords = [str(w).lower() for w in (payload.get("search_keywords") or ()) if w]
        selectedAuthors = {str(k) for k in (payload.get("selected_authors") or ()) if k}
        facetLimit = max(0, int(payload.get("facet_limit", 150)))
        includeMeta = bool(payload.get("include_meta"))

        if not authors:
            res = {
                "books": [],
                "book_authors": {},
                "book_is_fav": set(),
                "book_is_new": set(),
                "total": 0,
                "new_count": 0,
                "page": 1,
                "pages": 1,
                "author_total": 0,
                "author_facets": [],
                "author_facet_total": 0,
                "db_favorite_count": dbFavCount,
            }
            if includeMeta:
                res["authors"] = authors
                res["favorite_ids"] = favoriteIds
            return res

        # 轻量化筛选与排序：先只读取关键列，最后仅对当前页的 <= pageSize 本书拉取完整 DbBook
        whereClauses = ["author IS NOT NULL", "author != ''"]
        params = []
        if minIso:
            whereClauses.append("(updated_at >= ? OR ((updated_at IS NULL OR updated_at = '') AND created_at >= ?))")
            params.extend((minIso, minIso))

        if searchKeywords:
            selectCols = "id, author, updated_at, created_at, title, title2, categories, tags"
        else:
            selectCols = "id, author, updated_at, created_at"

        sql = "SELECT {} FROM book WHERE {}".format(selectCols, " AND ".join(whereClauses))
        matched = []
        facetStats = {}  # key -> [displayName, count, latestIso]
        newCount = 0
        with closing(conn.execute(sql, tuple(params))) as cur:
            for row in cur:
                bookId = row[0]
                if not bookId:
                    continue
                bid = str(bookId)
                if hideFavorite and bid in favoriteIds:
                    continue
                rawAuthor = row[1]
                key = self._NormAuthorCached(rawAuthor, normMap)
                authorDisplay = authors.get(key)
                if authorDisplay is None:
                    continue
                if searchKeywords:
                    if not self._MatchesAuthorSearch(
                        authorDisplay, rawAuthor, row[4], row[5], row[6], row[7], searchKeywords
                    ):
                        continue
                sortIso = (row[2] or row[3] or "")
                stat = facetStats.get(key)
                if stat is None:
                    facetStats[key] = [authorDisplay, 1, sortIso]
                else:
                    stat[1] += 1
                    if sortIso > stat[2]:
                        stat[2] = sortIso
                if selectedAuthors and key not in selectedAuthors:
                    continue
                isNew = bool(newSinceIso and sortIso and sortIso[:19] > newSinceIso)
                if isNew:
                    newCount += 1
                matched.append((sortIso, bid, authorDisplay, isNew))

        sortedFacets = sorted(
            facetStats.items(),
            key=lambda kv: (kv[1][2], kv[1][1], kv[1][0]),
            reverse=True,
        )
        facetTotal = len(sortedFacets)
        topFacets = sortedFacets[:facetLimit] if facetLimit else sortedFacets
        if selectedAuthors and facetLimit:
            shownKeys = {k for k, _ in topFacets}
            for k, info in sortedFacets[facetLimit:]:
                if k in selectedAuthors and k not in shownKeys:
                    topFacets.append((k, info))
                    shownKeys.add(k)
        authorFacets = [(k, info[0], info[1]) for k, info in topFacets]

        matched.sort(key=lambda item: (item[0], item[1]), reverse=True)
        total = len(matched)
        if pageSize > 0:
            totalPages = max(1, (total + pageSize - 1) // pageSize)
            page = min(page, totalPages)
            start = (page - 1) * pageSize
            pageSlice = matched[start:start + pageSize]
        else:
            totalPages = 1
            page = 1
            pageSlice = matched

        pageBooks = []
        bookAuthors = {}
        bookIsFav = set()
        bookIsNew = set()
        if pageSlice:
            pageIds = [item[1] for item in pageSlice]
            hasShareId = self._HasShareId(conn)
            projection = book_projection(hasShareId)
            booksById = {}
            for i in range(0, len(pageIds), 500):
                chunk = pageIds[i:i + 500]
                placeholders = ",".join("?" for _ in chunk)
                stmt = SqlStatement(
                    "SELECT {} FROM book WHERE id IN ({})".format(projection, placeholders),
                    tuple(chunk),
                )
                with closing(execute_statement(conn, stmt)) as cur:
                    for book in books_from_cursor(cur):
                        booksById[str(book.id)] = book
            for _, bid, authorDisplay, isNew in pageSlice:
                book = booksById.get(bid)
                if book is None:
                    continue
                pageBooks.append(book)
                bookAuthors[bid] = authorDisplay
                if bid in favoriteIds:
                    bookIsFav.add(bid)
                if isNew:
                    bookIsNew.add(bid)

        res = {
            "books": pageBooks,
            "book_authors": bookAuthors,
            "book_is_fav": bookIsFav,
            "book_is_new": bookIsNew,
            "total": total,
            "new_count": newCount,
            "page": page,
            "pages": totalPages,
            "author_total": len(authors),
            "author_facets": authorFacets,
            "author_facet_total": facetTotal,
            "db_favorite_count": dbFavCount,
        }
        if includeMeta:
            res["authors"] = authors
            res["favorite_ids"] = favoriteIds
        return res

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
        authorCache = getattr(self, "_authorNormCache", None)
        if isinstance(authorCache, dict):
            authorCache.pop(conn, None)
        snapCache = getattr(self, "_authorSnapshotCache", None)
        if isinstance(snapCache, dict):
            snapCache.pop(conn, None)
        return {"st": Status.Ok}

    def _UpdateFavorite(self, conn, addData, backId):
        cleanUser = self._CleanText(Setting.UserId.value)
        if isinstance(addData, dict):
            rows = addData.get("rows") or []
            deleteIds = addData.get("delete_ids") or []
            syncMeta = addData.get("sync_meta")
        else:
            rows = addData or []
            deleteIds = []
            syncMeta = None
        with conn:
            with closing(conn.cursor()) as cur:
                for bookId, sortId in rows:
                    if not bookId:
                        continue
                    cur.execute(
                        "replace INTO favorite(id, user, sortId) VALUES (?, ?, ?)",
                        (self._CleanText(bookId), cleanUser, sortId),
                    )
                for bookId in deleteIds:
                    if not bookId:
                        continue
                    cur.execute(
                        "delete from favorite where id=? and user=?",
                        (self._CleanText(bookId), cleanUser),
                    )
                if syncMeta is not None:
                    remoteTotal, localCount = syncMeta
                    cur.execute(
                        "CREATE TABLE IF NOT EXISTS favorite_sync_meta "
                        "(user VARCHAR PRIMARY KEY, remote_total BIGINT, local_count BIGINT)"
                    )
                    cur.execute(
                        "replace INTO favorite_sync_meta(user, remote_total, local_count) VALUES (?, ?, ?)",
                        (cleanUser, int(remoteTotal), int(localCount)),
                    )
        snapCache = getattr(self, "_authorSnapshotCache", None)
        if isinstance(snapCache, dict):
            snapCache.pop(conn, None)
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
