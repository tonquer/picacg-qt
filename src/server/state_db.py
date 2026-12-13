import atexit
import os
import sqlite3
import threading
import weakref
from concurrent.futures import Future
from queue import Queue

from PySide6.QtCore import QCoreApplication, QObject, Qt, Signal

from tools.log import Log
from tools.singleton import Singleton


_CMD_EXEC = 1
_CMD_CLOSE_DB = 2
_CMD_BARRIER = 3
_CMD_CHECKPOINT_ALL = 4
_CMD_CLOSE_ALL_FILES = 5
_CMD_STOP = 6


class _StateDbDispatcher(QObject):
    resultReady = Signal(int)

    def __init__(self, worker):
        super().__init__()
        self._worker = worker
        self.resultReady.connect(self._OnResultReady, Qt.QueuedConnection)

    def _OnResultReady(self, deliveryId):
        self._worker._DispatchDelivery(deliveryId)


class StateDbWorker(Singleton):
    """Unified single-writer background SQLite worker for all user state DBs.

    All sqlite3 connections are created, queried, checkpointed, and closed
    exclusively inside the dedicated ``DB-State`` worker thread. Callbacks are
    marshaled back onto the Qt main thread via a QueuedConnection signal.
    """

    def __init__(self):
        Singleton.__init__(self)
        self._lock = threading.RLock()
        self._queue = Queue()
        self._thread = None
        self._stopping = False
        self._conns = {}
        self._isMemory = {}
        self._dbs = weakref.WeakValueDictionary()
        self._deliverySeq = 0
        self._deliveries = {}
        self._dispatcher = None
        self._dispatcherApp = None
        self._atexitRegistered = False
        self._EnsureStarted()

    def _EnsureStarted(self):
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stopping = False
            self._queue = Queue()
            self._thread = threading.Thread(target=self._Run, name="DB-State", daemon=True)
            self._thread.start()
            if not self._atexitRegistered:
                atexit.register(self._AtexitStop)
                self._atexitRegistered = True

    def _AtexitStop(self):
        try:
            self.Stop(timeout=3.0)
        except Exception:
            pass

    def _EnsureDispatcherOnMainThread(self):
        app = QCoreApplication.instance()
        if app is None:
            return None
        with self._lock:
            if self._dispatcher is not None and self._dispatcherApp is app:
                return self._dispatcher
            dispatcher = _StateDbDispatcher(self)
            appThread = app.thread()
            if dispatcher.thread() is not appThread:
                dispatcher.moveToThread(appThread)
            self._dispatcher = dispatcher
            self._dispatcherApp = app
            return dispatcher

    def RegisterDb(self, dbObj):
        self._EnsureStarted()
        with self._lock:
            self._dbs[dbObj._connKey] = dbObj
        # Warm connection & schema asynchronously on worker thread
        self.Submit(dbObj, lambda _conn: None)

    def _ScheduleDelivery(self, callback, errorCallback, ok, payload):
        if not callback and not errorCallback:
            return
        with self._lock:
            if self._stopping:
                return
            dispatcher = self._dispatcher
            app = QCoreApplication.instance()
            if app is None:
                dispatcher = None
            elif dispatcher is None or self._dispatcherApp is not app:
                dispatcher = self._EnsureDispatcherOnMainThread()
            if dispatcher is None:
                # Headless non-Qt fallback
                fn = callback if ok else errorCallback
                if fn:
                    try:
                        fn(payload)
                    except Exception as es:
                        Log.Error(es)
                return
            self._deliverySeq += 1
            deliveryId = self._deliverySeq
            self._deliveries[deliveryId] = (callback, errorCallback, ok, payload)
        try:
            dispatcher.resultReady.emit(deliveryId)
        except RuntimeError:
            # Qt object deleted during shutdown
            with self._lock:
                self._deliveries.pop(deliveryId, None)

    def _DispatchDelivery(self, deliveryId):
        with self._lock:
            item = self._deliveries.pop(deliveryId, None)
        if item is None:
            return
        callback, errorCallback, ok, payload = item
        try:
            if ok:
                if callback:
                    callback(payload)
            else:
                if errorCallback:
                    errorCallback(payload)
        except Exception as es:
            Log.Error(es)

    def Submit(self, dbObj, fn, callback=None, errorCallback=None):
        """Enqueue ``fn(conn)`` asynchronously on ``DB-State``."""
        self._EnsureStarted()
        if callback or errorCallback:
            self._EnsureDispatcherOnMainThread()
        self._queue.put((_CMD_EXEC, dbObj, fn, None, callback, errorCallback))

    def RunSync(self, dbObj, fn, timeout=30.0):
        """Run ``fn(conn)`` on ``DB-State`` and synchronously return the result."""
        self._EnsureStarted()
        if threading.current_thread() is self._thread:
            conn = self._GetOrOpenConn(dbObj)
            return fn(conn)
        fut = Future()
        self._queue.put((_CMD_EXEC, dbObj, fn, fut, None, None))
        return fut.result(timeout=timeout)

    def CloseDb(self, dbObj, wait=True, timeout=5.0):
        """Close the SQLite connection owned by ``dbObj`` inside ``DB-State``."""
        self.CloseDbKey(dbObj._connKey, wait=wait, timeout=timeout)

    def CloseDbKey(self, connKey, wait=True, timeout=5.0):
        with self._lock:
            self._dbs.pop(connKey, None)
            thread = self._thread
        if thread is None or not thread.is_alive():
            return
        if threading.current_thread() is thread:
            self._CloseConnByKey(connKey)
            return
        ev = threading.Event() if wait else None
        self._queue.put((_CMD_CLOSE_DB, connKey, None, ev, None, None))
        if ev is not None:
            ev.wait(timeout=timeout)

    def Flush(self, timeout=10.0):
        """Wait until all previously submitted tasks have finished on ``DB-State``."""
        with self._lock:
            thread = self._thread
        if thread is None or not thread.is_alive() or threading.current_thread() is thread:
            return True
        ev = threading.Event()
        self._queue.put((_CMD_BARRIER, None, None, ev, None, None))
        return ev.wait(timeout=timeout)

    def CheckpointAll(self, timeout=10.0):
        """Flush pending writes and run WAL TRUNCATE checkpoint on all open file DBs."""
        with self._lock:
            thread = self._thread
        if thread is None or not thread.is_alive():
            return True
        if threading.current_thread() is thread:
            self._CheckpointAllConns()
            return True
        ev = threading.Event()
        self._queue.put((_CMD_CHECKPOINT_ALL, None, None, ev, None, None))
        return ev.wait(timeout=timeout)

    def PauseAndCloseAll(self, timeout=10.0):
        """Flush pending writes, checkpoint, and close all open file-backed DB handles.

        Connections reopen lazily on the next DB operation. Used before config restore.
        """
        with self._lock:
            thread = self._thread
        if thread is None or not thread.is_alive():
            return True
        if threading.current_thread() is thread:
            self._CloseAllFileConns()
            return True
        ev = threading.Event()
        self._queue.put((_CMD_CLOSE_ALL_FILES, None, None, ev, None, None))
        return ev.wait(timeout=timeout)

    def Stop(self, timeout=5.0):
        """Drain queued writes, checkpoint & close all connections, and stop ``DB-State``."""
        with self._lock:
            thread = self._thread
            if thread is None or not thread.is_alive():
                self._stopping = True
                self._deliveries.clear()
                return
            self._stopping = True
            self._deliveries.clear()
            queueRef = self._queue
        queueRef.put((_CMD_STOP, None, None, None, None, None))
        if threading.current_thread() is not thread:
            thread.join(timeout=timeout)

    def _GetOrOpenConn(self, dbObj):
        key = dbObj._connKey
        conn = self._conns.get(key)
        if conn is not None:
            return conn
        path = dbObj._dbPath
        if path != ":memory:":
            parent = os.path.dirname(path)
            if parent:
                os.makedirs(parent, exist_ok=True)
        conn = sqlite3.connect(path, timeout=5.0)
        try:
            if path != ":memory:":
                conn.execute("PRAGMA journal_mode=WAL")
                conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute("PRAGMA busy_timeout=5000")
            conn.execute("PRAGMA temp_store=MEMORY")
            dbObj._InitSchema(conn)
            conn.commit()
        except Exception:
            try:
                conn.close()
            except Exception:
                pass
            raise
        self._conns[key] = conn
        self._isMemory[key] = (path == ":memory:")
        return conn

    def _CloseConnByKey(self, key):
        conn = self._conns.pop(key, None)
        isMem = self._isMemory.pop(key, False)
        if conn is None:
            return
        if not isMem:
            try:
                conn.execute("PRAGMA wal_checkpoint(PASSIVE)")
            except Exception:
                pass
        try:
            conn.close()
        except Exception as es:
            Log.Warn(f"close state db failed: {es}")

    def _CheckpointAllConns(self):
        for key, conn in list(self._conns.items()):
            if self._isMemory.get(key, False):
                continue
            try:
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            except Exception as es:
                Log.Warn(f"checkpoint state db failed ({key}): {es}")

    def _CloseAllFileConns(self):
        for key in list(self._conns.keys()):
            if self._isMemory.get(key, False):
                continue
            conn = self._conns.pop(key, None)
            self._isMemory.pop(key, None)
            if conn is None:
                continue
            try:
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            except Exception:
                pass
            try:
                conn.close()
            except Exception as es:
                Log.Warn(f"close state db failed ({key}): {es}")

    def _CloseAllConns(self):
        for key in list(self._conns.keys()):
            self._CloseConnByKey(key)

    def _Run(self):
        queueRef = self._queue
        try:
            while True:
                cmd, target, fn, waiter, callback, errorCallback = queueRef.get()
                if cmd == _CMD_STOP:
                    break
                elif cmd == _CMD_BARRIER:
                    if waiter is not None:
                        waiter.set()
                elif cmd == _CMD_CLOSE_DB:
                    try:
                        self._CloseConnByKey(target)
                    finally:
                        if waiter is not None:
                            waiter.set()
                elif cmd == _CMD_CHECKPOINT_ALL:
                    try:
                        self._CheckpointAllConns()
                    finally:
                        if waiter is not None:
                            waiter.set()
                elif cmd == _CMD_CLOSE_ALL_FILES:
                    try:
                        self._CloseAllFileConns()
                    finally:
                        if waiter is not None:
                            waiter.set()
                elif cmd == _CMD_EXEC:
                    try:
                        conn = self._GetOrOpenConn(target)
                        result = fn(conn)
                    except Exception as es:
                        Log.Error(es)
                        if waiter is not None:
                            waiter.set_exception(es)
                        else:
                            self._ScheduleDelivery(callback, errorCallback, False, es)
                    else:
                        if waiter is not None:
                            waiter.set_result(result)
                        else:
                            self._ScheduleDelivery(callback, errorCallback, True, result)
        finally:
            self._CloseAllConns()


class AsyncSqliteDb(object):
    """Base class for user state databases executed on ``StateDbWorker``."""

    def __init__(self, dbPath):
        self._dbPath = dbPath
        self._connKey = f"{self.__class__.__name__}:{id(self)}"
        self._worker = StateDbWorker()
        self._worker.RegisterDb(self)
        self._finalizer = weakref.finalize(self, self._worker.CloseDbKey, self._connKey, False)

    def _InitSchema(self, conn):
        pass

    def Submit(self, fn, callback=None, errorCallback=None):
        self._worker.Submit(self, fn, callback=callback, errorCallback=errorCallback)

    def RunSync(self, fn, timeout=30.0):
        return self._worker.RunSync(self, fn, timeout=timeout)

    def Flush(self, timeout=10.0):
        return self._worker.Flush(timeout=timeout)

    def Close(self):
        self._worker.CloseDb(self, wait=True)
