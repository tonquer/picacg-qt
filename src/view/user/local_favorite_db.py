import os.path
import time
from contextlib import closing

from config.setting import Setting
from server.book_mapping import DbBook, book_from_row
from server.book_query import FavoriteQuery, normalize_author
from server.state_db import AsyncSqliteDb
from tools.book import Book
from tools.langconv import ToZhHans
from tools.log import Log
from tools.page_result import PageRequest, PageResult
from tools.pagination import FAVORITE_PAGE_SIZE


class LocalFavoriteItem(DbBook):
    def __init__(self):
        DbBook.__init__(self)
        self.add_tick = 0
        self.tick = 0


def _SnapshotBook(book, tick=None):
    """Extract immutable raw primitives from DbBook/Book on the calling thread."""
    if isinstance(book, DbBook):
        url = str(book.fileServer or "")
        path = str(book.path or "")
    elif isinstance(book, Book):
        thumb = book.thumb or {}
        url = str(thumb.get("fileServer", "") or "")
        path = str(thumb.get("path", "") or "")
    else:
        raise TypeError(f"Unsupported book type: {type(book).__name__}")
    rawCategories = ",".join(book.categories) if isinstance(book.categories, (list, tuple)) else str(book.categories or "")
    rawTags = ",".join(book.tags) if isinstance(book.tags, (list, tuple)) else str(book.tags or "")
    return (
        str(book.id),
        str(book.title or ""),
        str(book.author or ""),
        str(book.chineseTeam or ""),
        str(book.description or ""),
        book.epsCount,
        book.pagesCount,
        int(bool(book.finished)),
        rawCategories,
        rawTags,
        book.created_at,
        book.updated_at,
        path,
        url,
        int(time.time()) if tick is None else int(tick),
    )


def _ConvertBookRow(raw):
    (
        bookId, title, author, chineseTeam, description,
        epsCount, pagesCount, finished, rawCategories, rawTags,
        created_at, updated_at, path, url, tick,
    ) = raw
    return (
        bookId,
        ToZhHans(title),
        ToZhHans(author),
        ToZhHans(chineseTeam),
        ToZhHans(description),
        epsCount,
        pagesCount,
        finished,
        ToZhHans(rawCategories),
        ToZhHans(rawTags),
        created_at,
        updated_at,
        path,
        url,
        tick,
    )


_SQL_UPSERT_FAVORITE = (
    "REPLACE INTO favorite(bookId, title, author, chineseTeam, description, epsCount, pages, finished, "
    "categories, tags, created_at, updated_at, path, fileServer, tick) "
    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
)


class LocalFavoriteDb(AsyncSqliteDb):
    def __init__(self, dbPath=None):
        if dbPath is None:
            dbPath = os.path.join(Setting.GetStatePath(), "favorite.db")
        AsyncSqliteDb.__init__(self, dbPath)

    def _InitSchema(self, conn):
        sqlList = [
            """
            create table if not exists favorite(
            bookId varchar primary key,
            title varchar,
            author varchar,
            chineseTeam varchar,
            epsCount int,
            pages int,
            finished int,
            created_at varchar,
            updated_at varchar,
            fileServer varchar,
            path varchar,
            categories varchar,
            tags varchar,
            description varchar,
            tick int DEFAULT 0
            )
            """,
            """
            create table if not exists favorite_fold(
            fid INTEGER primary key autoincrement,
            name varchar,
            tick int,
            UNIQUE(name)
            )
            """,
            """
            create table if not exists favorite_fid(
            fid int,
            bookId varchar
            )
            """,
            "create index if not exists idx_favorite_fid_bookId on favorite_fid(bookId)",
            "create index if not exists idx_favorite_fid_fid on favorite_fid(fid)",
            "create index if not exists idx_favorite_tick on favorite(tick)",
        ]
        for sql in sqlList:
            conn.execute(sql)

    @staticmethod
    def _LoadMetaImpl(conn):
        allBookIds = set()
        with closing(conn.execute("SELECT bookId FROM favorite")) as cur:
            for (bookId,) in cur:
                if bookId is not None:
                    allBookIds.add(str(bookId))

        folderDict = {}
        with closing(conn.execute("SELECT fid, name FROM favorite_fold")) as cur:
            for fid, name in cur:
                folderDict[int(fid)] = name

        fidBookList = {}
        with closing(conn.execute("SELECT fid, bookId FROM favorite_fid")) as cur:
            for fid, bookId in cur:
                fidBookList.setdefault(int(fid), set()).add(str(bookId))

        maxFid = max(folderDict.keys(), default=0)
        try:
            with closing(conn.execute("SELECT seq FROM sqlite_sequence WHERE name='favorite_fold'")) as cur:
                row = cur.fetchone()
                if row and row[0] is not None:
                    maxFid = max(maxFid, int(row[0]))
        except Exception:
            pass
        return allBookIds, folderDict, fidBookList, maxFid + 1

    def LoadMeta(self):
        return self.RunSync(self._LoadMetaImpl)

    def LoadMetaAsync(self, callback, errorCallback=None):
        self.Submit(self._LoadMetaImpl, callback=callback, errorCallback=errorCallback)

    @staticmethod
    def _LoadAuthorSummaryImpl(conn):
        favoriteIds = set()
        authors = {}
        authorCount = {}
        authorOrder = {}
        missingAuthorIds = set()
        with closing(conn.execute("SELECT bookId, author FROM favorite ORDER BY tick DESC")) as cur:
            for bookId, author in cur:
                bid = str(bookId) if bookId is not None else ""
                if bid:
                    favoriteIds.add(bid)
                key = normalize_author(author)
                if key:
                    if key not in authors:
                        authors[key] = author.strip()
                        authorOrder[key] = len(authorOrder)
                    authorCount[key] = authorCount.get(key, 0) + 1
                elif bid:
                    missingAuthorIds.add(bid)
        return {
            "favorite_ids": favoriteIds,
            "authors": authors,
            "author_count": authorCount,
            "author_order": authorOrder,
            "missing_author_ids": missingAuthorIds,
        }

    def LoadAuthorSummary(self):
        return self.RunSync(self._LoadAuthorSummaryImpl)

    def LoadAuthorSummaryAsync(self, callback, errorCallback=None):
        self.Submit(self._LoadAuthorSummaryImpl, callback=callback, errorCallback=errorCallback)

    @staticmethod
    def _DelFavoritesImpl(conn, bookIds):
        with conn:
            for bookId in bookIds:
                conn.execute("DELETE FROM favorite WHERE bookId=?", (bookId,))
                conn.execute("DELETE FROM favorite_fid WHERE bookId=?", (bookId,))
        return True

    def DelFavoriteDB(self, bookId):
        self.RunSync(lambda conn: self._DelFavoritesImpl(conn, (str(bookId),)))

    def DelFavoriteDBAsync(self, bookId, callback=None):
        bid = str(bookId)
        self.Submit(lambda conn: self._DelFavoritesImpl(conn, (bid,)), callback=callback)

    def DelFavoritesBatch(self, bookIds):
        ids = tuple(str(b) for b in bookIds)
        if not ids:
            return
        self.RunSync(lambda conn: self._DelFavoritesImpl(conn, ids))

    def DelFavoritesBatchAsync(self, bookIds, callback=None):
        ids = tuple(str(b) for b in bookIds)
        if not ids:
            return
        self.Submit(lambda conn: self._DelFavoritesImpl(conn, ids), callback=callback)

    @staticmethod
    def _AddBooksImpl(conn, rawRows):
        if not rawRows:
            return True
        converted = [_ConvertBookRow(raw) for raw in rawRows]
        with conn:
            conn.executemany(_SQL_UPSERT_FAVORITE, converted)
        return True

    def AddBookToDB(self, book):
        raw = _SnapshotBook(book)
        self.RunSync(lambda conn: self._AddBooksImpl(conn, (raw,)))

    def AddBookToDBAsync(self, book, callback=None):
        raw = _SnapshotBook(book)
        self.Submit(lambda conn: self._AddBooksImpl(conn, (raw,)), callback=callback)

    def AddBooksBatch(self, books):
        now = int(time.time())
        raws = tuple(_SnapshotBook(b, now) for b in books)
        if not raws:
            return
        self.RunSync(lambda conn: self._AddBooksImpl(conn, raws))

    def AddBooksBatchAsync(self, books, callback=None):
        now = int(time.time())
        raws = tuple(_SnapshotBook(b, now) for b in books)
        if not raws:
            return
        self.Submit(lambda conn: self._AddBooksImpl(conn, raws), callback=callback)

    @staticmethod
    def _AddFavoriteFidImpl(conn, name, fid, tick):
        try:
            with conn:
                if fid is not None:
                    conn.execute(
                        "INSERT INTO favorite_fold(fid, name, tick) VALUES (?, ?, ?)",
                        (int(fid), name, tick),
                    )
                else:
                    conn.execute(
                        "INSERT INTO favorite_fold(name, tick) VALUES (?, ?)",
                        (name, tick),
                    )
            return True
        except Exception as es:
            Log.Warn(str(es))
            return False

    def AddFavoriteFid(self, name, fid=None):
        tick = int(time.time())
        return self.RunSync(lambda conn: self._AddFavoriteFidImpl(conn, str(name), fid, tick))

    def AddFavoriteFidAsync(self, name, fid=None, callback=None):
        tick = int(time.time())
        folderName = str(name)
        self.Submit(
            lambda conn: self._AddFavoriteFidImpl(conn, folderName, fid, tick),
            callback=callback,
        )

    @staticmethod
    def _DelFavoriteFidImpl(conn, fid):
        with conn:
            conn.execute("DELETE FROM favorite_fold WHERE fid=?", (fid,))
            conn.execute("DELETE FROM favorite_fid WHERE fid=?", (fid,))
        return True

    def DelFavoriteFid(self, fid):
        return self.RunSync(lambda conn: self._DelFavoriteFidImpl(conn, int(fid)))

    def DelFavoriteFidAsync(self, fid, callback=None):
        targetFid = int(fid)
        self.Submit(lambda conn: self._DelFavoriteFidImpl(conn, targetFid), callback=callback)

    @staticmethod
    def _DelBookFavoriteFidImpl(conn, bookId):
        with conn:
            conn.execute("DELETE FROM favorite_fid WHERE bookId=?", (bookId,))
        return True

    def DelBookFavoriteFid(self, book_id):
        return self.RunSync(lambda conn: self._DelBookFavoriteFidImpl(conn, str(book_id)))

    def AddBookFavoriteFid(self, bookId, fid):
        bid = str(bookId)
        targetFid = int(fid)

        def _op(conn):
            with conn:
                conn.execute("DELETE FROM favorite_fid WHERE bookId=?", (bid,))
                if targetFid != 0:
                    conn.execute("INSERT INTO favorite_fid(fid, bookId) VALUES (?, ?)", (targetFid, bid))
            return True

        return self.RunSync(_op)

    @staticmethod
    def _UpdateBooksFavoriteFidImpl(conn, bookIds, fids):
        validFids = [int(f) for f in fids if int(f) != 0]
        try:
            with conn:
                for bookId in bookIds:
                    conn.execute("DELETE FROM favorite_fid WHERE bookId=?", (bookId,))
                    if validFids:
                        conn.executemany(
                            "INSERT INTO favorite_fid(fid, bookId) VALUES (?, ?)",
                            [(fid, bookId) for fid in validFids],
                        )
            return True
        except Exception as es:
            Log.Error(es)
            return False

    def UpdateBookFavoriteFid(self, bookId, fids):
        return self.RunSync(
            lambda conn: self._UpdateBooksFavoriteFidImpl(conn, (str(bookId),), tuple(fids))
        )

    def UpdateBooksFavoriteFidAsync(self, bookIds, fids, callback=None):
        ids = tuple(str(b) for b in bookIds)
        fidTuple = tuple(int(f) for f in fids)
        if not ids:
            return
        self.Submit(
            lambda conn: self._UpdateBooksFavoriteFidImpl(conn, ids, fidTuple),
            callback=callback,
        )

    @staticmethod
    def _LoadFoldImpl(conn):
        data = {}
        with closing(conn.execute("SELECT fid, name FROM favorite_fold")) as cur:
            for fid, name in cur:
                data[int(fid)] = name
        return data

    def LoadFold(self):
        return self.RunSync(self._LoadFoldImpl)

    @staticmethod
    def _LoadBookFoldImpl(conn):
        data = {}
        with closing(conn.execute("SELECT fid, bookId FROM favorite_fid")) as cur:
            for fid, bookId in cur:
                data.setdefault(int(fid), set()).add(str(bookId))
        return data

    def LoadBookFold(self):
        return self.RunSync(self._LoadBookFoldImpl)

    @staticmethod
    def _QueryFavoritesImpl(conn, criteria, page=None):
        statement = criteria.statement(page)
        with closing(conn.execute(statement.sql, statement.params)) as cur:
            columns = [desc[0] for desc in cur.description]
            return [book_from_row(columns, row, LocalFavoriteItem) for row in cur]

    def QueryFavorites(self, criteria, page=None):
        return self.RunSync(lambda conn: self._QueryFavoritesImpl(conn, criteria, page))

    def QueryFavoritesAsync(self, criteria, callback, page=None, errorCallback=None):
        self.Submit(
            lambda conn: self._QueryFavoritesImpl(conn, criteria, page),
            callback=callback,
            errorCallback=errorCallback,
        )

    @staticmethod
    def _QueryFavoritePageImpl(conn, criteria, pageRequest):
        countStmt = criteria.count_statement()
        with closing(conn.execute(countStmt.sql, countStmt.params)) as cur:
            row = cur.fetchone()
            total = int(row[0]) if row and row[0] is not None else 0
        clamped = pageRequest.clamp(total)
        if total <= 0:
            return PageResult.from_total([], clamped, 0)
        items = LocalFavoriteDb._QueryFavoritesImpl(conn, criteria, clamped)
        return PageResult.from_total(items, clamped, total)

    def QueryFavoritePage(self, criteria, pageRequest):
        return self.RunSync(lambda conn: self._QueryFavoritePageImpl(conn, criteria, pageRequest))

    def QueryFavoritePageAsync(self, criteria, pageRequest, callback, errorCallback=None):
        self.Submit(
            lambda conn: self._QueryFavoritePageImpl(conn, criteria, pageRequest),
            callback=callback,
            errorCallback=errorCallback,
        )

    def SearchFavorite(self, page, sortKey=0, sortId=0, fid=0, searchText=""):
        """兼容旧列表查询入口，负页号表示读取完整匹配集合。"""
        criteria = FavoriteQuery.from_legacy(searchText, fid, sortKey, sortId)
        request = None if page < 0 else PageRequest(max(1, page), FAVORITE_PAGE_SIZE)
        return self.QueryFavorites(criteria, request)
