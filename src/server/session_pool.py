import copy
from collections import OrderedDict
from contextlib import asynccontextmanager

from curl_cffi import CurlInfo, requests as requests2

import server.req as req
from tools.log import Log

CURL_INFOS = [
    CurlInfo.NAMELOOKUP_TIME,
    CurlInfo.CONNECT_TIME,
    CurlInfo.APPCONNECT_TIME,
    CurlInfo.PRETRANSFER_TIME,
    CurlInfo.STARTTRANSFER_TIME,
    CurlInfo.TOTAL_TIME,
]


def _NormalizeIpKey(ipList) -> tuple:
    if not ipList:
        return ()
    if isinstance(ipList, str):
        return (ipList,)
    return tuple(sorted(ipList))


def _NormalizeValue(value):
    if isinstance(value, (list, tuple, set)):
        items = [_NormalizeValue(item) for item in value]
        return tuple(sorted(set(items), key=str))
    if isinstance(value, dict):
        items = [(_NormalizeValue(k), _NormalizeValue(v)) for k, v in value.items()]
        return tuple(sorted(items, key=lambda pair: str(pair[0])))
    try:
        hash(value)
        return value
    except TypeError:
        return repr(value)


def _NormalizeCurlOptKey(curlOpt) -> tuple:
    if not curlOpt:
        return ()

    def _SortKey(item):
        key = item[0]
        try:
            return (0, int(key))
        except (TypeError, ValueError):
            return (1, str(key))

    result = []
    for k, v in sorted(curlOpt.items(), key=_SortKey):
        try:
            optKey = int(k)
        except (TypeError, ValueError):
            optKey = str(k)
        result.append((optKey, _NormalizeValue(v)))
    return tuple(result)


def BuildSessionKey(request: req.ServerReq, impersonate) -> tuple:
    """Build an immutable cache key so curl_options are never mutated across concurrent requests."""
    return (
        impersonate,
        getattr(request, "userName", ""),
        bool(getattr(request, "isH3", False)),
        _NormalizeIpKey(getattr(request, "ipList", None)),
        _NormalizeCurlOptKey(getattr(request, "curl_opt", None)),
    )


class _SessionEntry:
    def __init__(self, session: requests2.AsyncSession, key: tuple):
        self.session = session
        self.key = key
        self.activeCount = 0
        self.retired = False
        self.closed = False

    async def Close(self):
        if self.closed or self.session is None:
            return
        self.closed = True
        session = self.session
        self.session = None
        try:
            await session.close()
        except Exception as es:
            Log.Error(es)


class AsyncSessionPool:
    """LRU pool of curl_cffi AsyncSession instances with safe deferred retirement."""

    def __init__(
        self,
        name: str,
        impersonate=None,
        maxClients: int = 10,
        maxSessions: int = 6,
        reuseSession: bool = True,
    ):
        self.name = name
        self.impersonate = impersonate
        self.maxClients = max(1, maxClients)
        self.maxSessions = max(1, maxSessions)
        self.reuseSession = reuseSession
        self._sessions: OrderedDict[tuple, _SessionEntry] = OrderedDict()
        self._retiring: set[_SessionEntry] = set()
        self._lastUserName = None

    def _CreateSession(self, request: req.ServerReq, maxClients: int = None) -> requests2.AsyncSession:
        kwargs = {
            "curl_infos": CURL_INFOS,
            "curl_options": copy.deepcopy(getattr(request, "curl_opt", {})),
            "max_clients": self.maxClients if maxClients is None else max(1, maxClients),
        }
        if self.impersonate:
            kwargs["impersonate"] = self.impersonate
        return requests2.AsyncSession(**kwargs)

    def _CreateEphemeralEntry(self, request: req.ServerReq, reason: str) -> _SessionEntry:
        entry = _SessionEntry(self._CreateSession(request, maxClients=1), key=())
        entry.retired = True
        entry.activeCount = 1
        self._retiring.add(entry)
        Log.Info(
            f"create new async session ({reason}), pool:{self.name}, "
            f"ip:{getattr(request, 'ipList', None)}, isH3:{bool(getattr(request, 'isH3', False))}"
        )
        return entry

    def _RetireEntrySync(self, entry: _SessionEntry):
        entry.retired = True
        if entry.activeCount <= 0:
            self._retiring.discard(entry)
            return entry
        self._retiring.add(entry)
        return None

    async def _RetireEntry(self, entry: _SessionEntry):
        idle = self._RetireEntrySync(entry)
        if idle is not None:
            await idle.Close()

    async def RetireEntry(self, entry: _SessionEntry, reason: str = ""):
        """Retire a specific session entry by identity so a newer healthy replacement is never evicted."""
        if entry is None:
            return
        wasRetired = entry.retired
        if self._sessions.get(entry.key) is entry:
            self._sessions.pop(entry.key, None)
        await self._RetireEntry(entry)
        if not wasRetired and reason:
            Log.Info(f"retire async session ({reason}), pool:{self.name}")

    def _RetireAllSync(self) -> list[_SessionEntry]:
        entries = list(self._sessions.values())
        self._sessions.clear()
        toClose = []
        for entry in entries:
            idle = self._RetireEntrySync(entry)
            if idle is not None:
                toClose.append(idle)
        return toClose

    async def RetireAll(self):
        toClose = self._RetireAllSync()
        for entry in toClose:
            await entry.Close()

    async def _RetireAll(self):
        await self.RetireAll()

    def _EvictOneIfFullSync(self):
        if len(self._sessions) < self.maxSessions:
            return None
        evictKey = next(
            (k for k, entry in self._sessions.items() if entry.activeCount == 0),
            next(iter(self._sessions)),
        )
        return self._RetireEntrySync(self._sessions.pop(evictKey))

    async def Acquire(self, request: req.ServerReq) -> _SessionEntry:
        # 测速请求不复用 session，避免 RESOLVE/DNS 缓存与长连接复用导致延迟失真
        if not self.reuseSession or isinstance(
            request, (req.SpeedTestPingReq, req.SpeedTestPing2Req, req.SpeedTestReq)
        ):
            return self._CreateEphemeralEntry(request, reason="ephemeral")

        toClose = []
        # 仅在已登录 API 账号切换时清理旧会话，避免非 API 请求(userName=="")反复清空连接池
        if getattr(request, "isApi", False):
            userName = getattr(request, "userName", "")
            if userName:
                if self._lastUserName is not None and userName != self._lastUserName:
                    toClose.extend(self._RetireAllSync())
                self._lastUserName = userName

        # 登录请求始终使用独立的新会话，结束后立即释放
        if isinstance(request, req.LoginReq):
            toClose.extend(self._RetireAllSync())
            entry = self._CreateEphemeralEntry(request, reason="login")
            for old in toClose:
                await old.Close()
            return entry

        # 所有字典查改在同一同步临界区内完成，避免 await 让出导致并发同 key 覆盖泄露 session
        key = BuildSessionKey(request, self.impersonate)
        entry = self._sessions.get(key)
        if entry is not None:
            self._sessions.move_to_end(key)
        else:
            evicted = self._EvictOneIfFullSync()
            if evicted is not None:
                toClose.append(evicted)
            entry = _SessionEntry(self._CreateSession(request), key)
            self._sessions[key] = entry
            Log.Info(
                f"create new async session, pool:{self.name}, "
                f"ip:{getattr(request, 'ipList', None)}, isH3:{bool(getattr(request, 'isH3', False))}"
            )

        entry.activeCount += 1
        for old in toClose:
            await old.Close()
        return entry

    async def Release(self, entry: _SessionEntry):
        entry.activeCount = max(0, entry.activeCount - 1)
        if entry.retired and entry.activeCount == 0:
            self._retiring.discard(entry)
            await entry.Close()

    @asynccontextmanager
    async def Use(self, request: req.ServerReq):
        entry = await self.Acquire(request)
        try:
            yield entry.session
        finally:
            await self.Release(entry)

    async def CloseAll(self):
        entries = list(self._sessions.values()) + list(self._retiring)
        self._sessions.clear()
        self._retiring.clear()
        for entry in entries:
            entry.retired = True
            await entry.Close()
