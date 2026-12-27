import os
import shutil
import threading
import uuid
from queue import Queue
import zipfile

from config import config
from config.setting import Setting
from task.qt_task import TaskBase, QtTaskBase
from tools.book import BookMgr
from tools.log import Log
from tools.status import Status
from tools.str import Str
from tools.tool import ToolUtil


class UpLoadBase:
    def __init__(self):
        self.username = ""
        self.password = ""
        self.address = ""
        self.port = 0
        self.service_name = ""
        self.isV2 = True
        self.path = ""
        self.client = None


class QtUpTask:
    Check = 1
    MakeZip = 2
    Upload = 3

    def __init__(self, taskId):
        self.taskId = taskId
        self.bookId = ""
        self.epsId = 0
        self.nasInfo = None
        self.type = 0
        self.callBack = None
        self.backParam = 0
        self.cleanFlag = 0
        self.srcDir = ""
        self.desFile = ""
        self.comicXml = b""
        self.upDirPath = ""


class TaskUpload(TaskBase, QtTaskBase):
    def __init__(self) -> None:
        TaskBase.__init__(self)
        QtTaskBase.__init__(self)

        # self.thread.start()
        #
        # self.cacheBookZipName = ""
        # self.cacheBookZip = None
        self._inQueue = Queue()
        self._loadQueue = Queue()
        self.thread.start()

        self.taskObj.uploadBack.connect(self.HandlerTask)

    def AddLoadReadPicture(self, nasInfo, type, srcDir, desFile, upDirPath, bookId, epsId, backParam, callBack, cleanFlag):
        info = QtUpTask(0)
        info.callBack = callBack
        info.backParam = backParam
        info.nasInfo = nasInfo
        info.bookId = bookId
        info.epsId = epsId
        info.type = type
        info.srcDir = srcDir
        info.desFile = desFile
        info.upDirPath = upDirPath

        taskId = self._RegisterTask(info, cleanFlag)
        self._inQueue.put(taskId)
        return taskId

    def Run(self):
        while True:
            taskId = self._inQueue.get(True)
            self._inQueue.task_done()
            try:
                if taskId == "":
                    break
                self._LoadRead(taskId)
            except Exception as es:
                Log.Error(es)
                self.taskObj.uploadBack.emit(taskId, Str.Error, "")
        pass

    def Stop(self):
        self._inQueue.put("")

    def _LoadRead(self, taskId):
        task = self._GetTask(taskId)
        if not task:
            return
        assert isinstance(task, QtUpTask)
        Log.Info("task_id:{}, type_id:{}".format(taskId, task.type))
        type = task.type
        msg = ""
        if type == task.Check:
            st, msg = self.CheckLink(task)
        elif type == task.MakeZip:
            st = self.MakeZip(task)
        elif type == task.Upload:
            st = self.UpData(task)
        else:
            st = Str.UnKnowError

        self.taskObj.uploadBack.emit(taskId, st, msg)

    def CheckLink(self, task):
        from qt_owner import QtOwner
        from view.nas.nas_item import NasInfoItem
        nasInfo = task.nasInfo
        assert isinstance(nasInfo, NasInfoItem)
        from task.upload_webdav import WebdavClient
        from task.upload_smb import SmbClient
        from task.upload_local import LocalClient
        from task.upload_smbv3 import SmbV3Client
        if task.nasInfo.type == 0:
            client = WebdavClient()
        elif task.nasInfo.type == 2:
            client = LocalClient()
        elif task.nasInfo.type == 3:
            client = SmbV3Client()
        else:
            client = SmbClient()

        client.Init(nasInfo)
        return client.TestConnect()

    def MakeZip(self, task):
        assert isinstance(task, QtUpTask)
        if task.nasInfo and getattr(task.nasInfo, "isPdf", False):
            return self.MakePdfFile(task)
        return self.MakeZipFile(task)

    def UpData(self, task):
        from qt_owner import QtOwner
        assert isinstance(task, QtUpTask)
        nasInfo = task.nasInfo
        from view.nas.nas_item import NasInfoItem
        assert isinstance(nasInfo, NasInfoItem)
        from task.upload_webdav import WebdavClient
        from task.upload_smb import SmbClient
        from task.upload_local import LocalClient
        from task.upload_smbv3 import SmbV3Client
        if task.nasInfo.type == 0:
            client = WebdavClient()
        elif task.nasInfo.type == 2:
            client = LocalClient()
        elif task.nasInfo.type == 3:
            client = SmbV3Client()
        else:
            client = SmbClient()
        client.Init(nasInfo)
        return client.Upload(task.desFile, task.upDirPath)

    def HandlerTask(self, taskId, st, msg):
        try:
            info = self._TakeTask(taskId)
            if not info:
                return
            assert isinstance(info, QtUpTask)
            if info.callBack:
                if info.backParam is None:
                    info.callBack(st, msg)
                else:
                    info.callBack(st, info.backParam, msg)
        except Exception as es:
            Log.Error(es)

    @classmethod
    def MakeZipFile(cls, task):
        srcDirPath = task.srcDir
        fileName = task.desFile
        nasInfo = task.nasInfo
        tmpZipPath = ""
        try:
            if not os.path.isdir(srcDirPath):
                return Str.FileError
            cacheZipPath = os.path.dirname(fileName)
            if cacheZipPath:
                os.makedirs(cacheZipPath, exist_ok=True)
            zipFileName = fileName
            tmpZipPath = f"{zipFileName}.{os.getpid()}.{threading.get_ident()}.tmp"
            with zipfile.ZipFile(tmpZipPath, "w") as zip_file:
                picNum = 0
                compressedExts = {
                    ".jpg", ".jpeg", ".png", ".webp", ".avif", ".jxl", ".gif", ".apng",
                    ".heic", ".heif", ".jp2", ".j2k",
                }
                with os.scandir(srcDirPath) as entries:
                    for item in entries:
                        if item.is_file():
                            picNum += 1
                            arcname = os.path.basename(item.path)
                            ext = os.path.splitext(arcname)[1].lower()
                            cType = zipfile.ZIP_STORED if ext in compressedExts else zipfile.ZIP_DEFLATED
                            zip_file.write(item.path, arcname=arcname, compress_type=cType)

                if task.bookId and nasInfo.isCbz:
                    bookInfo = BookMgr().GetBook(task.bookId)
                    if bookInfo:
                        xmlData = ToolUtil.GetComicInfoXml(task.epsId, picNum, bookInfo)
                        zip_file.writestr("ComicInfo.xml", xmlData)
            os.replace(tmpZipPath, zipFileName)
            tmpZipPath = ""
        except Exception as es:
            Log.Error(es)
            if tmpZipPath and os.path.exists(tmpZipPath):
                try:
                    os.remove(tmpZipPath)
                except OSError:
                    pass
            return Str.CvZipError
        return Str.Ok

    @classmethod
    def MakePdfFile(cls, task):
        from tools.pdf_util import MakePdfFromDir
        title = ""
        author = ""
        if task.bookId:
            bookInfo = BookMgr().GetBook(task.bookId)
            if bookInfo:
                title = getattr(bookInfo, "title", "") or ""
                author = getattr(bookInfo, "author", "") or ""
        return MakePdfFromDir(task.srcDir, task.desFile, title=title, author=author)
