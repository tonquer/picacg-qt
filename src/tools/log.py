import atexit
import logging
import os
import queue
import sys
import time
from logging.handlers import QueueHandler, QueueListener

from config.setting import Setting


class _BoundedQueueHandler(QueueHandler):
    def enqueue(self, record):
        try:
            self.queue.put_nowait(record)
        except queue.Full:
            try:
                self.queue.get_nowait()
            except queue.Empty:
                pass
            try:
                self.queue.put_nowait(record)
            except queue.Full:
                pass


class Log(object):
    logger = logging.getLogger()
    logger.setLevel(logging.DEBUG)
    ch = None
    fh = None
    listener = None
    qh = None
    _uiHandler = None
    _uiStream = None
    _atexit_registered = False

    @staticmethod
    def _LevelForIndex(index):
        if index == 0:
            return logging.WARN
        if index == 1:
            return logging.INFO
        return logging.DEBUG

    @staticmethod
    def UpdateLoggingLevel():
        level = Log._LevelForIndex(Setting.LogIndex.value)
        if Log.ch:
            Log.ch.setLevel(level)
        if Log.fh:
            Log.fh.setLevel(level)
        effective = level
        uiStream = Log._uiStream
        if uiStream is not None:
            try:
                if not uiStream.isHidden():
                    uiLevel = uiStream.buttonGroup.checkedId()
                    if uiLevel > 0:
                        effective = min(effective, uiLevel)
            except Exception:
                pass
        if Log._uiHandler is not None:
            Log._uiHandler.setLevel(effective)
        if Log.logger is not None:
            Log.logger.setLevel(effective)
        return

    @staticmethod
    def Stop():
        if Log.qh and Log.logger:
            Log.logger.removeHandler(Log.qh)
            Log.qh = None
        if Log.listener:
            try:
                Log.listener.stop()
            except Exception:
                pass
            Log.listener = None
        if Log.fh:
            try:
                Log.fh.close()
            except Exception:
                pass
            Log.fh = None

    @staticmethod
    def _LogError(msg, *args, **kwargs):
        if "exc_info" not in kwargs:
            kwargs["exc_info"] = sys.exc_info()[0] is not None
        Log.logger.error(msg, *args, **kwargs)

    @staticmethod
    def Init():
        Log.Stop()
        formatter = logging.Formatter("%(asctime)s - %(filename)s[line:%(lineno)d] - %(levelname)s: %(message)s")
        ch = logging.StreamHandler()
        ch.setLevel(logging.DEBUG)
        ch.setFormatter(formatter)
        Log.ch = ch
        logPath = Setting.GetLogPath()
        os.makedirs(logPath, exist_ok=True)
        day = time.strftime('%Y%m%d', time.localtime(time.time()))
        logfile = os.path.join(logPath, day + ".log")
        fh = logging.FileHandler(logfile, mode='a', encoding="utf-8")
        Log.fh = fh
        fh.setLevel(logging.INFO)
        fh.setFormatter(formatter)
        log_queue = queue.Queue(maxsize=10000)
        handlers = (ch, fh) if os.environ.get("PYCHARM_HOSTED") == "1" else (fh,)
        listener = QueueListener(log_queue, *handlers, respect_handler_level=True)
        listener.start()
        Log.listener = listener
        # 用 _atexit_registered 保证整个进程生命周期只注册一次退出钩子（停止监听并关闭句柄）
        if not Log._atexit_registered:
            atexit.register(Log.Stop)
            Log._atexit_registered = True
        logger = logging.getLogger("fast_logger")
        logger.propagate = False
        qh = _BoundedQueueHandler(log_queue)
        logger.addHandler(qh)
        if Log._uiHandler is not None:
            logger.addHandler(Log._uiHandler)
        Log.qh = qh
        Log.logger = logger
        Log.Debug = Log.logger.debug
        Log.Info = Log.logger.info
        Log.Warn = Log.logger.warning
        Log.Error = Log._LogError
        Log.UpdateLoggingLevel()
        return

    @staticmethod
    def Debug(es):
        Log.logger.debug(es)

    @staticmethod
    def Info(es):
        Log.logger.info(es)

    @staticmethod
    def Warn(es):
        Log.logger.warning(es)

    @staticmethod
    def Error(es):
        Log._LogError(es)

    @staticmethod
    def InstallFilter(stream2):
        class Stream2Handler(logging.StreamHandler):
            def __init__(self, stream=None):
                logging.StreamHandler.__init__(self, stream)

            def emit(self, record):
                try:
                    stream = self.stream
                    if hasattr(stream, "isHidden") and stream.isHidden():
                        return
                    msg = self.format(record)
                    stream.write(record.levelno, msg + self.terminator)
                    self.flush()
                except RecursionError:
                    raise
                except Exception:
                    self.handleError(record)

        if Log._uiHandler is not None and Log.logger is not None:
            Log.logger.removeHandler(Log._uiHandler)
        formatter = logging.Formatter("%(asctime)s - %(filename)s[line:%(lineno)d] - %(levelname)s: %(message)s", datefmt=logging.Formatter.default_time_format)
        ch = Stream2Handler(stream2)
        ch.setLevel(logging.DEBUG)
        ch.setFormatter(formatter)
        Log._uiHandler = ch
        Log._uiStream = stream2
        Log.logger.addHandler(ch)
        Log.UpdateLoggingLevel()
