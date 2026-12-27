import threading

from PySide6.QtGui import QImage
from PySide6.QtCore import Qt

from task.qt_task import TaskBase
from tools.image_codec import DecodeBytesToQImage
from tools.log import Log


def _decode_bytes_to_qimage(data: bytes, tw: int = 0, th: int = 0) -> QImage:
    """在后台线程解码图片并构造 QImage（sr-vulkan decodeRaw 优先，回退 Qt loadFromData），
    避免 PySide6 的 QImageReader(QBuffer) 在后台线程持 Qt QFactoryLoader 锁回调
    QBufferWrapper 抢 GIL，与主线程发生 AB-BA 死锁。"""
    return DecodeBytesToQImage(data, tw, th)


class QtQImageTask(object):
    def __init__(self, taskId):
        self.taskId = taskId
        self.callBack = None
        self.backParam = None
        self.cleanFlag = ""
        self.data = ""
        self.radio = 1
        self.toH = 0
        self.toW = 0
        self.model = 0
        self.roundRadius = 0.0


class TaskQImage(TaskBase):
    threadNum = 4

    def __init__(self):
        TaskBase.__init__(self)
        self.taskObj.imageBack.connect(self.HandlerTask)
        self.threadNum = 4
        self.threadList = []
        for i in range(self.threadNum):
            thread = threading.Thread(target=self.Run)
            thread.name = "Task-" + str(self.__class__.__name__)+str(i)
            thread.daemon = True
            thread.start()
            self.threadList.append(thread)

    def Stop(self):
        for i in range(self.threadNum):
            self._inQueue.put("")
        return

    def Run(self):
        while True:
            try:
                v = self._inQueue.get(True)
                if v == "":
                    break
                taskId = v
            except Exception:
                continue
            self._inQueue.task_done()

            if taskId < 0:
                break

            info = self._GetTask(taskId)
            if not info:
                continue
            newQ = QImage()
            try:
                target_w = round(info.toW * info.radio) if info.toW > 0 else 0
                target_h = round(info.toH * info.radio) if info.toH > 0 else 0
                model = info.model if info.model else Qt.KeepAspectRatio
                # KeepAspectRatioByExpanding 需覆盖目标框，不可按 fit-inside 提前缩小短边
                dec_w, dec_h = (0, 0) if model == Qt.KeepAspectRatioByExpanding else (target_w, target_h)
                q = _decode_bytes_to_qimage(info.data, dec_w, dec_h)
                if not q.isNull():
                    if 0 < target_w < q.width() and target_h == 0:
                        newQ = q.scaledToWidth(target_w, Qt.SmoothTransformation)
                    elif target_w > 0 and target_h > 0 and (q.width() != target_w or q.height() != target_h):
                        newQ = q.scaled(target_w, target_h, model, Qt.SmoothTransformation)
                    else:
                        newQ = q
                    newQ.setDevicePixelRatio(info.radio)
                    if info.roundRadius > 0 and info.toW > 0 and info.toH > 0:
                        from component.list.comic_item_delegate import BakeRoundedCoverImage
                        baked, _, _, _, _ = BakeRoundedCoverImage(newQ, info.toW, info.toH, info.roundRadius)
                        if baked is not None and not baked.isNull():
                            newQ = baked
            except Exception as es:
                Log.Error(es)
            finally:
                info.data = b""
                self.taskObj.imageBack.emit(taskId, newQ)

    def AddQImageTask(self, data, radio, toW, toH, model, callBack=None, backParam=None, cleanFlag=None, roundRadius=0.0):
        info = QtQImageTask(0)
        info.callBack = callBack
        info.backParam = backParam
        info.data = data
        info.radio = radio
        info.toW = toW
        info.toH = toH
        info.model = model
        info.roundRadius = roundRadius

        taskId = self._RegisterTask(info, cleanFlag)
        self._inQueue.put(taskId)
        return taskId

    def ClearQImageTaskById(self, taskId):
        self._TakeTask(taskId)

    def HandlerTask(self, taskId, newData):
        try:
            info = self._TakeTask(taskId)
            if not info:
                return
            assert isinstance(info, QtQImageTask)
            if info.callBack:
                if info.backParam is None:
                    info.callBack(newData)
                else:
                    info.callBack(newData, info.backParam)
        except Exception as es:
            Log.Error(es)
