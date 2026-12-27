import hashlib
import os
import threading
from queue import Queue

from PySide6.QtCore import Signal, QObject
from PySide6.QtGui import QImage

from config import config
from config.setting import Setting
from tools.log import Log
from tools.singleton import Singleton
from tools.tool import time_me
from view.read.read_perf_probe import timed


class QtTaskQObject(QObject):
    taskBack = Signal(int, bytes)
    downloadBack = Signal(int, int, int, bytes)
    downloadStBack = Signal(int, dict)
    convertBack = Signal(int)
    imageBack = Signal(int, QImage)
    sqlBack = Signal(int, bytes)
    localBack = Signal(int, int, list)
    localReadBack = Signal(int, int, bytes)
    uploadBack = Signal(int, int, str)
    diskCacheRefresh = Signal()

    statuApiBack = Signal(float, int, int, int)
    statuImgBack = Signal(float, int, int, int)

    def __init__(self):
        super(self.__class__, self).__init__()


class QtTaskBase:
    Id = 1

    def __init__(self):
        self.__taskFlagId = QtTaskBase.Id
        QtTaskBase.Id += 1

    @property
    def cleanFlag(self):
        return self.__taskFlagId

    @property
    def req(self):
        return

    # callBack(data)
    # callBack(data, backParam)
    def AddHttpTask(self, req, callBack=None, backParam=None, cleanFlag=""):
        from task.task_http import TaskHttp
        if not cleanFlag:
            cleanFlag = self.__taskFlagId
        return TaskHttp().AddHttpTask(req, callBack, backParam, cleanFlag=cleanFlag)

    def AddSqlTask(self, table, data, taskType, callBack=None, backParam=None):
        from task.task_sql import TaskSql
        return TaskSql().AddSqlTask(table, data, taskType, callBack, backParam, cleanFlag=self.__taskFlagId)

    # downloadCallBack(data, laveFileSize, backParam)
    # downloadCallBack(data, laveFileSize)
    # downloadCompleteBack(data, st)
    # downloadCompleteBack(data, st, backParam)
    def AddDownloadTask(self, url, path, downloadCallBack=None, completeCallBack=None, downloadStCallBack=None, backParam=None, loadPath="", cachePath="", savePath="",  cleanFlag="", isReload=False, resetCnt=config.ResetDownloadCntDefault, completeCallBack2=None, otherParams=None):
        from task.task_download import TaskDownload
        if not cleanFlag:
            cleanFlag = self.__taskFlagId
        if not cachePath and not savePath:
            # if not path:
            #     a = hashlib.md5(url.encode("utf-8")).hexdigest() + ".jpg"
            # else:
            #     a = hashlib.md5(path.encode("utf-8")).hexdigest() + ".jpg"
            if Setting.SavePath.value and path:
                cachePath = os.path.join(Setting.GetCachePath(), path)
        return TaskDownload().DownloadTask(url, path, downloadCallBack, completeCallBack, downloadStCallBack, backParam, loadPath, cachePath, savePath, cleanFlag, isReload, resetCnt, completeCallBack2, otherParams)

    # downloadCallBack(data, laveFileSize, backParam)
    # downloadCallBack(data, laveFileSize)
    # downloadCompleteBack(data, st)
    # downloadCompleteBack(data, st, backParam)
    def AddDownloadBook(self, bookId, epsId, index, statusBack=None, downloadCallBack=None, completeCallBack=None, backParam=None, loadPath="", cachePath="", savePath="", cleanFlag="", isInit=False, completeCallBack2=None):
        from task.task_download import TaskDownload
        if not cleanFlag:
            cleanFlag = self.__taskFlagId
        return TaskDownload().DownloadBook(bookId, epsId, index, statusBack, downloadCallBack, completeCallBack, backParam, loadPath, cachePath, savePath, cleanFlag, isInit, completeCallBack2)

    def AddDownloadBookCache(self, loadPath, completeCallBack=None, backParam=0, cleanFlag="", completeCallBack2=None):
        from task.task_download import TaskDownload
        if not cleanFlag:
            cleanFlag = self.__taskFlagId
        return TaskDownload().DownloadCache(loadPath, completeCallBack, backParam, cleanFlag, completeCallBack2)

    # completeCallBack(saveData, taskId, backParam, tick)
    def AddConvertTask(self, path, imgData, model, completeCallBack=None, backParam=None, preDownPath=None, noSaveCache=False, cleanFlag="", completeCallBack2=None, otherParams=None):
        from task.task_waifu2x import TaskWaifu2x
        if not cleanFlag:
            cleanFlag = self.__taskFlagId
        return TaskWaifu2x().AddConvertTaskByData(path, imgData, model, completeCallBack, backParam, preDownPath, noSaveCache, cleanFlag, completeCallBack2, otherParams)

    # completeCallBack(saveData, taskId, backParam, tick)
    def AddConvertTaskByPath(self, loadPath, savePath, completeCallBack, backParam=None, cleanFlag="", otherParams=None):
        from task.task_waifu2x import TaskWaifu2x
        if not cleanFlag:
            cleanFlag = self.__taskFlagId
        return TaskWaifu2x().AddConvertTaskByPath(loadPath, savePath, completeCallBack, backParam, cleanFlag, otherParams)

    # completeCallBack(saveData, taskId, backParam, tick)
    def AddConvertTaskByPathSetModel(self, loadPath, savePath, completeCallBack, backParam=None, model=None, cleanFlag=""):
        from task.task_waifu2x import TaskWaifu2x
        if not cleanFlag:
            cleanFlag = self.__taskFlagId
        return TaskWaifu2x().AddConvertTaskByPathSetModel(loadPath, savePath, completeCallBack, backParam, model, cleanFlag)

    def AddQImageTask(self, data, radio, toW, toH, model, callBack=None, backParam=None, roundRadius=0.0):
        from task.task_qimage import TaskQImage
        return TaskQImage().AddQImageTask(
            data, radio, toW, toH, model, callBack, backParam,
            cleanFlag=self.__taskFlagId, roundRadius=roundRadius,
        )

    def AddLocalTaskLoad(self, type, dir, backparam=None, callBack=None):
        from task.task_local import TaskLocal
        return TaskLocal().AddLoadRead(type, dir, backparam, callBack, cleanFlag=self.__taskFlagId)

    def AddLocalTaskLoadPicture(self, v, index, backparam=None, callBack=None, completeCallBack2=None):
        from task.task_local import TaskLocal
        return TaskLocal().AddLoadReadPicture(v, index, backparam, callBack, cleanFlag=self.__taskFlagId, completeCallBack2=completeCallBack2)

    def AddUploadTask(self, nas_id, type, srcDir, desFile, upDirPath, bookId, epsId, backParam=None, callBack=None, cleanFlag=""):
        from task.task_upload import TaskUpload
        cleanFlag = cleanFlag or self.__taskFlagId
        return TaskUpload().AddLoadReadPicture(nas_id, type, srcDir, desFile, upDirPath, bookId, epsId, backParam, callBack, cleanFlag=cleanFlag)

    def ClearQImageTaskById(self, taskId):
        from task.task_qimage import TaskQImage
        return TaskQImage().ClearQImageTaskById(taskId)

    def ClearTask(self):
        from task.task_http import TaskHttp
        from task.task_download import TaskDownload
        from task.task_waifu2x import TaskWaifu2x
        from task.task_qimage import TaskQImage
        from task.task_local import TaskLocal
        from task.task_upload import TaskUpload
        TaskDownload().Cancel(self.__taskFlagId)
        TaskHttp().Cancel(self.__taskFlagId)
        TaskWaifu2x().Cancel(self.__taskFlagId)
        TaskQImage().Cancel(self.__taskFlagId)
        TaskLocal().Cancel(self.__taskFlagId)
        TaskUpload().Cancel(self.__taskFlagId)

    def ClearDownload(self):
        from task.task_download import TaskDownload
        return TaskDownload().Cancel(self.__taskFlagId)

    def ClearConvert(self):
        from task.task_waifu2x import TaskWaifu2x
        return TaskWaifu2x().Cancel(self.__taskFlagId)

    def ClearSql(self):
        from task.task_sql import TaskSql
        return TaskSql().Cancel(self.__taskFlagId)

    def ClearWaitConvertIds(self, taskIds):
        from task.task_waifu2x import TaskWaifu2x
        return TaskWaifu2x().ClearWaitConvertIds(taskIds)

    def ClearQImageTask(self):
        from task.task_qimage import TaskQImage
        return TaskQImage().Cancel(self.__taskFlagId)


class TaskBase(Singleton):
    taskId = 0
    taskObj = QtTaskQObject()

    def __init__(self):
        Singleton.__init__(self)
        self._inQueue = Queue()
        self.thread = threading.Thread(target=self.Run)
        self.thread.name = "Task-" + str(self.__class__.__name__)
        self.thread.daemon = True
        self.tasks = {}
        self.flagToIds = {}
        self._taskLock = threading.RLock()

    def Stop(self):
        self._inQueue.put("")
        return

    def Run(self):
        return

    def Cancel(self, cleanFlag):
        self._RemoveTasksByFlag(cleanFlag)

    @timed
    def _RegisterTask(self, info, cleanFlag=None, id_attr="taskId"):
        with self._taskLock:
            self.taskId += 1
            taskId = self.taskId
            setattr(info, id_attr, taskId)
            info.cleanFlag = cleanFlag
            self.tasks[taskId] = info
            if cleanFlag:
                self.flagToIds.setdefault(cleanFlag, set()).add(taskId)
            return taskId

    def _GetTask(self, taskId):
        with self._taskLock:
            return self.tasks.get(taskId)

    def _TakeTask(self, taskId):
        # 终态先取出记录，再调用业务回调，避免重入或回调异常留下旧任务。
        with self._taskLock:
            info = self.tasks.pop(taskId, None)
            if info is None:
                return None
            if info.cleanFlag:
                taskIds = self.flagToIds.get(info.cleanFlag)
                if taskIds is not None:
                    taskIds.discard(taskId)
                    if not taskIds:
                        self.flagToIds.pop(info.cleanFlag, None)
            return info

    def _RemoveTasksByFlag(self, cleanFlag):
        with self._taskLock:
            taskIds = list(self.flagToIds.get(cleanFlag, ()))
            removedIds = self._RemoveTasksByIds(taskIds)
            self.flagToIds.pop(cleanFlag, None)
            taskIds and Log.Info(f"cancel {self.__class__.__name__} taskId, {taskIds}")
            return removedIds

    def _RemoveTasksByIds(self, taskIds):
        with self._taskLock:
            return [taskId for taskId in list(taskIds) if self._TakeTask(taskId) is not None]
