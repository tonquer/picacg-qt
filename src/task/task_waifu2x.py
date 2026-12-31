import json
import os
import threading
import time
from zlib import crc32

from config import config
from config.setting import Setting
from task.qt_task import TaskBase
from task.task_download import FileData
from tools.log import Log
from tools.status import Status
from tools.str import Str
from tools.tool import CTime, ToolUtil


class QConvertTask(object):
    def __init__(self, taskId=0):
        self.taskId = taskId
        self.callBack = None       # addData, laveSize
        self.callBack2 = None
        self.backParam = None
        self.cleanFlag = ""
        self.status = Status.Ok
        self.bookId = ""
        self.convertType = ""
        self.path = ""
        self.tick = 0
        self.loadPath = ""  #
        self.preDownPath = ""  #
        self.noSaveCache = False
        self.cachePath = ""  #
        self.savePath = ""  #
        self.imgData = b""
        self.saveData = b""
        self.isAni = False
        self.rawFormat = ""
        self.isCacheFetch = False
        self.errorMsg = ""
        self.modelIndex = 0
        self.categories = []
        self.tags = []

        self.model = {
            "isForce":0,
            "model": 1,
            "scale": 2,
            "toH": 100,
            "toW": 100,
        }

class TaskWaifu2x(TaskBase):

    def __init__(self):
        TaskBase.__init__(self)
        from task.task_cache import TaskCache
        TaskCache().InitWaifu2x()
        self.taskObj.convertBack.connect(self.HandlerTask)
        self.thread.start()

        self.thread2 = threading.Thread(target=self.RunLoad2)
        self.thread2.name = "Task-" + str("Waifu2x")
        self.thread2.daemon = True

    def Start(self):
        self.thread2.start()
        return

    def Run(self):
        while True:
            taskId = self._inQueue.get(True)
            self._inQueue.task_done()
            if taskId == "":
                break

            task = self._GetTask(taskId)
            if not task:
                continue
            assert isinstance(task, QConvertTask)
            try:
                assert isinstance(task, QConvertTask)
                isFind = False

                if task.cachePath:
                    data = ToolUtil.LoadCachePicture(task.cachePath)
                    if data:
                        task.saveData = data
                        self.taskObj.convertBack.emit(taskId)
                        continue

                if task.preDownPath:
                    data = ToolUtil.LoadCachePicture(task.preDownPath)
                    if data:
                        task.saveData = data
                        self.taskObj.convertBack.emit(taskId)
                        continue

                if task.savePath:
                    if ToolUtil.IsHavePictureFile(task.savePath):
                        self.taskObj.convertBack.emit(taskId)
                        continue

                if task.loadPath:
                    data = ToolUtil.LoadCachePicture(task.loadPath)
                    if data:
                        w, h, mat,_ = ToolUtil.GetPictureSize(data)
                        model = ToolUtil.GetDownloadScaleModel(
                            w, h, mat, categories=task.categories, tags=task.tags
                        )
                        if not task.model.get("isForce"):
                            task.model = model
                        task.imgData = data

                if not task.imgData:
                    task.status = Status.FileError
                    self.taskObj.convertBack.emit(taskId)
                    continue

                w, h, mat, isAni = ToolUtil.GetPictureSize(task.imgData)
                task.isAni = isAni
                task.rawFormat = mat

                if isinstance(task.model, dict) and task.model.get("skip_sr"):
                    task.status = Status.Ok
                    task.saveData = task.imgData
                    task.tick = 0.0
                    task.modelIndex = 0
                    if task.savePath:
                        if task.convertType == "download":
                            ToolUtil.SaveConvertPicture(task.imgData, task.savePath, mat, isAni, mat)
                        else:
                            ToolUtil.SavePicture(task.imgData, task.savePath, mat)
                    self.taskObj.convertBack.emit(taskId)
                    continue

                if ToolUtil.IsSrNeedConvertFormat(mat):
                    task.imgData = ToolUtil.GetCanConvertUseData(task.imgData)

                if task.convertType == "download":
                    from qt_owner import QtOwner
                    newFormat = QtOwner().GetConvertFmtRule(mat, isAni=isAni)
                    if isAni:
                        # 动图：目标是 sr_vulkan 支持的动图格式（gif/webp/apng/jxl，按 HAS_AVIF_ENCODE 含 avif）直接导出
                        task.model['format'] = newFormat if newFormat in ToolUtil.GetSrExportAnimaFormats() else ""
                    else:
                        # 静图：目标是 sr_vulkan 原生支持导出格式直接导出；否则留空走后续转换回退
                        task.model['format'] = newFormat if newFormat in ToolUtil.GetSrExportFormats() else ""

                if isFind:
                    continue

                err = ""
                if config.CanWaifu2x:
                    from sr_vulkan import sr_vulkan as sr
                    from tools.sr_models import SrModelManager
                    scale = task.model.get("scale", 0)
                    toMat = task.model.get("format", "")
                    if task.isAni and toMat and toMat not in ToolUtil.GetSrExportAnimaFormats():
                        toMat = ""
                    quality = task.model.get("quality", None)
                    tileSize = Setting.Waifu2xTileSize.GetIndexV()
                    model_idx = task.model.get("model", 0)
                    model_name = task.model.get("model_name", "")

                    def _sr_add(m_idx):
                        kwargs = {"format": toMat, "tileSize": tileSize}
                        if quality is not None:
                            kwargs["quality"] = int(quality)
                        try:
                            if scale <= 0:
                                return sr.add(task.imgData, m_idx, task.taskId, task.model.get("width", 0), task.model.get("high", 0), **kwargs)
                            return sr.add(task.imgData, m_idx, task.taskId, scale, **kwargs)
                        except TypeError:
                            kwargs.pop("quality", None)
                            if scale <= 0:
                                return sr.add(task.imgData, m_idx, task.taskId, task.model.get("width", 0), task.model.get("high", 0), **kwargs)
                            return sr.add(task.imgData, m_idx, task.taskId, scale, **kwargs)

                    if model_idx == 0 and model_name:
                        model_idx = SrModelManager.ResolveModelIndex(model_name)
                        task.model["model"] = model_idx
                    if model_idx == 0:
                        sts = -1
                        err = "未找到超分模型：{}".format(model_name or model_idx)
                    elif model_idx > 0 and model_name:
                        validated_idx, validate_err = SrModelManager.ValidateModelForRun(model_name)
                        if validate_err:
                            sts = -1
                            err = validate_err
                        else:
                            model_idx = validated_idx
                            task.model["model"] = model_idx
                            ## sr 支持 bmp/png/jpg/gif/apng/webp/jxl/avif
                            sts = _sr_add(model_idx)
                            if sts <= 0:
                                err = sr.getLastError()
                    else:
                        ## sr 支持 bmp/png/jpg/gif/apng/webp/jxl/avif（model_idx < 0 为仅缩放/转格式模式）
                        sts = _sr_add(model_idx)
                        if sts <= 0:
                            err = sr.getLastError()

                else:
                    sts = -1
                if sts <= 0:
                    task.status = Status.AddError
                    task.errorMsg = str(err)
                    self.taskObj.convertBack.emit(taskId)
                    Log.Warn("Waifu2x convert error, taskId: {}, model:{}, err:{}".format(str(task.taskId), task.model,
                                                                                     str(err)))
                    continue
            except Exception as es:
                Log.Error(es)
                task.status = Status.PathError
                self.taskObj.convertBack.emit(taskId)
                continue

    def LoadData(self):
        if not config.CanWaifu2x:
            time.sleep(100)
            return None
        from sr_vulkan import sr_vulkan as sr
        return sr.load2(0)

    def RunLoad2(self):
        while True:
            raw = self.LoadData()
            if not raw:
                break
            t1 = CTime()
            data = raw.get("data")
            format = raw.get("format", "")
            taskId = raw.get("backId", 0)
            tick = raw.get("tick", 0.0)
            taskErr = raw.get("error", "") or ""
            modelIndex = raw.get("modelIndex", 0)
            info = self._GetTask(taskId)
            tick = round(tick, 2)
            if not info:
                continue
            if not modelIndex and isinstance(info.model, dict):
                modelIndex = info.model.get("model", 0)
            info.modelIndex = int(modelIndex or 0)
            if not data:
                lenData = 0
            else:
                lenData = len(data)
            if lenData <= 0:
                info.status = Status.FileFormatError
                from sr_vulkan import sr_vulkan as sr
                err = taskErr or sr.getLastError()
                info.errorMsg = str(err)
                Log.Warn("convert error, taskId: {}, dataLen:{}, sts:{} tick:{}, skip:{}, err:{}".format(str(taskId), lenData,
                                                                                          str(format),
                                                                                          str(tick), str(Setting.IsSkipPic.value), err))
                if info.savePath and Setting.IsSkipPic.value:
                    info.status = Status.Ok
                    data = info.imgData
                    _, _, format, _ = ToolUtil.GetPictureSize(data)

            assert isinstance(info, QConvertTask)
            info.saveData = data
            info.tick = tick
            try:
                if info.status == Status.Ok and data:
                    if not info.noSaveCache:
                        if info.cachePath:
                            from task.task_cache import TaskCache
                            TaskCache().AddCacheDiskPath(ToolUtil.GetPictureName(info.cachePath, format), data)

                        for path in [info.savePath]:
                            if not path:
                                continue
                            if info.convertType == "download" and not info.model.get("format"):
                                ToolUtil.SaveConvertPicture(data, path, format, info.isAni, info.rawFormat)
                            else:
                                ToolUtil.SavePicture(data, path, format)
            except Exception as es:
                info.status = Status.SaveError
                Log.Error(es)

            self.taskObj.convertBack.emit(taskId)
            t1.Refresh("RunLoad")

    def AddConvertTaskByData(self, path, imgData, model, callBack, backParam=None, preDownPath=None, noSaveCache=False, cleanFlag=None, completeCallBack2=None, otherParams=None):
        info = QConvertTask()
        info.callBack = callBack
        info.callBack2 = completeCallBack2
        info.backParam = backParam
        info.imgData = imgData
        info.model = model
        info.path = path
        info.preDownPath = preDownPath
        info.noSaveCache = noSaveCache
        if isinstance(otherParams, dict):
            info.bookId = otherParams.get("bookId", "")
        if not noSaveCache and path and Setting.SavePath.value:
            info.cachePath = os.path.join(Setting.GetCachePath(), os.path.join("waifu2x", path))

        taskId = self._RegisterTask(info, cleanFlag)
        Log.Debug("add convert info, taskId:{}, cachePath:{}".format(info.taskId, info.cachePath))

        from task.task_cache import TaskCache
        isCache = TaskCache().AddConvertFromCache(info)
        if not isCache:
            self._inQueue.put(taskId)
        return taskId

    def AddConvertTaskByPath(self, loadPath, savePath, callBack, backParam=None, cleanFlag=None, otherParams = None):
        info = QConvertTask()
        info.loadPath = loadPath
        info.savePath = savePath
        info.callBack = callBack
        info.backParam = backParam
        taskId = self._RegisterTask(info, cleanFlag)
        if isinstance(otherParams, dict):
            info.bookId = otherParams.get("bookId", "")
            info.convertType = otherParams.get("type", "")
            info.categories = list(otherParams.get("categories") or [])
            info.tags = list(otherParams.get("tags") or [])
        Log.Debug("add convert info, loadPath:{}, savePath:{}".format(info.loadPath, info.savePath))
        self._inQueue.put(taskId)
        return taskId

    def AddConvertTaskByPathSetModel(self, loadPath, savePath, callBack, backParam=None, model=None, cleanFlag=None):
        info = QConvertTask()
        info.loadPath = loadPath
        info.savePath = savePath
        info.callBack = callBack
        info.backParam = backParam
        if model:
            info.model = model
        taskId = self._RegisterTask(info, cleanFlag)
        Log.Debug("add convert info, loadPath:{}, savePath:{}".format(info.loadPath, info.savePath))
        self._inQueue.put(taskId)
        return taskId

    def HandlerTask(self, taskId, isCallBack=True):
        try:
            info = self._TakeTask(taskId)
            if not info:
                return

            assert isinstance(info, QConvertTask)
            if info.callBack:
                info.callBack(info.saveData, info.status, info.backParam, info.tick, info.modelIndex)
            if info.callBack2:
                info.callBack2(FileData(info.saveData), info.status, info.backParam, info.tick, info.modelIndex)
        except Exception as es:
            Log.Error(es)

    def ClearWaitConvertIds(self, taskIds):
        if not taskIds:
            return
        self._RemoveTasksByIds(taskIds)
        Log.Info("cancel wait convert taskId, {}".format(taskIds))
        if config.CanWaifu2x:
            from sr_vulkan import sr_vulkan as sr
            sr.removeWaitProc(list(taskIds))

    def Cancel(self, cleanFlag):
        removeIds = self._RemoveTasksByFlag(cleanFlag)
        if not removeIds:
            return
        Log.Info("cancel convert taskId, {}".format(removeIds))
        if config.CanWaifu2x:
            from sr_vulkan import sr_vulkan as sr
            sr.remove(removeIds)

