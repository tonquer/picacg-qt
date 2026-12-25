# -*- coding: utf-8 -*-
"""基于 sr-vulkan 3.2.0+ AnimDecoder 的跨格式流式动图播放器。

提供与 PySide6 QMovie 兼容的核心接口（start / stop / setPaused / state /
setScaledSize / scaledSize / currentPixmap / jumpToFrame / frameChanged），
并在后台线程解码（AnimDecoder 全程释放 GIL），原生支持 GIF / WebP / APNG / JXL / AVIF(AVIS)。
"""

from concurrent.futures import ThreadPoolExecutor
import sys
import threading

from PySide6.QtCore import QObject, QSize, QTimer, Qt, Signal
from PySide6.QtGui import QImage, QMovie, QPixmap

from tools.image_codec import GetSrModule
from tools.log import Log


_ANIM_POOL = None
_ANIM_POOL_LOCK = threading.Lock()


def _GetAnimPool() -> ThreadPoolExecutor:
    global _ANIM_POOL
    if _ANIM_POOL is None:
        with _ANIM_POOL_LOCK:
            if _ANIM_POOL is None:
                _ANIM_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="SrAnim")
    return _ANIM_POOL


class SrAnimPlayer(QObject):
    """兼容 QMovie 核心调用约定的后台流式动图播放器。"""

    frameChanged = Signal(int)
    _frameDecoded = Signal(int, object, int, int, bool)  # (gen, qimage, delay_ms, frame_idx, is_eof)

    def __init__(self, data: bytes, parent=None, target_size: QSize = None):
        super().__init__(parent)
        self._lock = threading.Lock()
        self._decoder = None
        self._valid = False
        self._closed = False
        self._state = QMovie.NotRunning
        self._scaled_size = QSize()
        self._dpr = 1.0

        self._max_loops = 0
        self._played_loops = 0
        self._gen = 0
        self._decoding = False
        self._waiting_for_frame = False
        self._need_reset = False
        self._pending_target_size = None
        self._next_frame = None  # (QImage, delay_ms, frame_idx)
        self._current_image = QImage()
        self._current_pixmap = QPixmap()
        self._current_frame_idx = -1

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._on_timer)
        self._frameDecoded.connect(self._on_frame_decoded, Qt.QueuedConnection)

        self._init_decoder(data, target_size)

    def _init_decoder(self, data: bytes, target_size: QSize = None):
        if not data:
            return
        sr = GetSrModule()
        if sr is None or not hasattr(sr, "AnimDecoder"):
            return
        raw = bytes(data) if not isinstance(data, (bytes, bytearray, memoryview)) else data
        pixel_fmt = "bgra" if sys.byteorder == "little" else "rgba"
        max_w = max(0, target_size.width()) if (target_size is not None and target_size.isValid()) else 0
        max_h = max(0, target_size.height()) if (target_size is not None and target_size.isValid()) else 0
        try:
            dec = sr.AnimDecoder(raw, maxWidth=max_w, maxHeight=max_h, pixelFormat=pixel_fmt)
        except Exception as es:
            Log.Error(es)
            return

        if not getattr(dec, "isValid", False):
            try:
                dec.close()
            except Exception:
                pass
            return

        self._decoder = dec
        self._valid = True
        self._max_loops = int(getattr(dec, "loopCount", 0) or 0)
        if target_size is not None and target_size.isValid():
            self._scaled_size = QSize(target_size)

    def isValid(self) -> bool:
        return self._valid and not self._closed and self._decoder is not None

    def isAnimated(self) -> bool:
        if not self.isValid():
            return False
        try:
            return bool(getattr(self._decoder, "isAnimated", False))
        except Exception:
            return False

    def state(self):
        return self._state

    def scaledSize(self) -> QSize:
        return QSize(self._scaled_size)

    def setScaledSize(self, size: QSize):
        if size is None or not size.isValid():
            return
        if self._scaled_size == size:
            return
        self._scaled_size = QSize(size)
        if not self.isValid():
            return
        w, h = max(0, size.width()), max(0, size.height())
        if self._lock.acquire(blocking=False):
            try:
                if self._decoder is not None and not self._closed:
                    self._decoder.setTargetSize(maxWidth=w, maxHeight=h)
                    self._pending_target_size = None
            except Exception as es:
                Log.Error(es)
            finally:
                self._lock.release()
        else:
            self._pending_target_size = (w, h)

    def setDevicePixelRatio(self, dpr: float):
        self._dpr = max(1.0, float(dpr or 1.0))

    def currentImage(self) -> QImage:
        return self._current_image

    def currentPixmap(self) -> QPixmap:
        return self._current_pixmap

    def setDevice(self, _device):
        # 兼容 QMovie 清理调用（如 mv.setDevice(None)）
        if _device is None:
            self.close()

    def start(self):
        if not self.isValid():
            return
        if self._state == QMovie.Running:
            return
        was_paused = (self._state == QMovie.Paused)
        self._state = QMovie.Running
        if was_paused and self._next_frame is not None:
            self._timer.start(16)
            return
        if not was_paused:
            self._played_loops = 0
        if self._next_frame is not None:
            self._present_buffered_frame()
        else:
            self._waiting_for_frame = True
            self._request_next_frame()

    def setPaused(self, paused: bool):
        if not self.isValid():
            return
        if paused:
            if self._state == QMovie.Running:
                self._state = QMovie.Paused
                self._timer.stop()
                self._waiting_for_frame = False
        else:
            if self._state == QMovie.Paused:
                self._state = QMovie.Running
                if self._next_frame is not None:
                    self._present_buffered_frame()
                else:
                    self._waiting_for_frame = True
                    self._request_next_frame()
            elif self._state == QMovie.NotRunning:
                self.start()

    def stop(self):
        self._timer.stop()
        self._state = QMovie.NotRunning
        self._waiting_for_frame = False
        self._next_frame = None
        self._played_loops = 0
        self._gen += 1
        if self._decoder is not None and not self._closed:
            if self._lock.acquire(blocking=False):
                try:
                    if self._decoder is not None and not self._closed:
                        self._decoder.reset()
                        self._need_reset = False
                except Exception:
                    pass
                finally:
                    self._lock.release()
            else:
                self._need_reset = True

    def jumpToFrame(self, frameNumber: int) -> bool:
        if not self.isValid():
            return False
        if frameNumber == 0 and not self._current_pixmap.isNull() and self._current_frame_idx == 0:
            return True
        if frameNumber == 0:
            self._timer.stop()
            self._next_frame = None
            self._played_loops = 0
            self._gen += 1
            self._waiting_for_frame = True
            if self._lock.acquire(blocking=False):
                try:
                    if self._decoder is not None and not self._closed:
                        self._decoder.reset()
                        self._need_reset = False
                except Exception:
                    pass
                finally:
                    self._lock.release()
            else:
                self._need_reset = True
            self._request_next_frame()
            return True
        return False

    def close(self):
        if self._closed:
            return
        self._closed = True
        self._valid = False
        self._state = QMovie.NotRunning
        self._waiting_for_frame = False
        self._next_frame = None
        self._gen += 1
        self._timer.stop()
        # 尝试立即非阻塞释放解码器；若后台正在解帧，则由后台线程退出时释放
        if self._lock.acquire(blocking=False):
            try:
                dec = self._decoder
                self._decoder = None
                if dec is not None:
                    dec.close()
            except Exception:
                pass
            finally:
                self._lock.release()

    def _request_next_frame(self):
        if self._closed or not self._valid or self._decoding:
            return
        self._decoding = True
        gen = self._gen
        try:
            _GetAnimPool().submit(self._decode_worker, gen)
        except Exception as es:
            self._decoding = False
            Log.Error(es)

    def _decode_worker(self, gen: int):
        qimg = None
        delay_ms = 100
        frame_idx = 0
        is_eof = False

        with self._lock:
            dec = self._decoder
            if self._closed or dec is None:
                if dec is not None:
                    self._decoder = None
                    try:
                        dec.close()
                    except Exception:
                        pass
                return
            try:
                if self._need_reset:
                    self._need_reset = False
                    dec.reset()
                pending_sz = self._pending_target_size
                if pending_sz is not None:
                    self._pending_target_size = None
                    dec.setTargetSize(maxWidth=pending_sz[0], maxHeight=pending_sz[1])
                frame = dec.nextFrame()
                if frame is None:
                    self._played_loops += 1
                    if self._max_loops > 0 and self._played_loops >= self._max_loops:
                        is_eof = True
                    else:
                        if dec.reset():
                            frame = dec.nextFrame()
                        else:
                            is_eof = True

                if not is_eof and isinstance(frame, dict) and frame.get("data"):
                    w = int(frame.get("width", 0) or 0)
                    h = int(frame.get("height", 0) or 0)
                    ch = int(frame.get("channels", 4) or 4)
                    pf = str(frame.get("pixelFormat", "bgra") or "bgra").lower()
                    if w > 0 and h > 0 and ch in (3, 4):
                        if ch == 3:
                            qfmt = QImage.Format_RGB888
                        elif pf == "bgra":
                            qfmt = QImage.Format_ARGB32
                        else:
                            qfmt = QImage.Format_RGBA8888
                        qimg = QImage(frame["data"], w, h, w * ch, qfmt).copy()
                        raw_dur = int(frame.get("durationMs", 0) or 0)
                        delay_ms = max(16, raw_dur if raw_dur > 0 else 100)
                        frame_idx = int(frame.get("frameIndex", 0) or 0)
                    else:
                        is_eof = True
                elif not is_eof:
                    is_eof = True
            except Exception as es:
                Log.Error(es)
                is_eof = True

            if self._closed and self._decoder is not None:
                closed_dec = self._decoder
                self._decoder = None
                try:
                    closed_dec.close()
                except Exception:
                    pass
                return

        if not self._closed:
            try:
                self._frameDecoded.emit(gen, qimg, delay_ms, frame_idx, is_eof)
            except RuntimeError:
                pass

    def _on_frame_decoded(self, gen: int, qimg, delay_ms: int, frame_idx: int, is_eof: bool):
        self._decoding = False
        if self._closed or gen != self._gen:
            return
        if is_eof or qimg is None or qimg.isNull():
            self._waiting_for_frame = False
            self._timer.stop()
            self._state = QMovie.NotRunning
            return

        self._next_frame = (qimg, delay_ms, frame_idx)
        if self._waiting_for_frame:
            self._waiting_for_frame = False
            self._present_buffered_frame()

    def _on_timer(self):
        if self._closed or self._state != QMovie.Running:
            return
        if self._next_frame is not None:
            self._present_buffered_frame()
        else:
            self._waiting_for_frame = True
            self._request_next_frame()

    def _present_buffered_frame(self):
        if self._closed or self._next_frame is None:
            return
        qimg, delay_ms, frame_idx = self._next_frame
        self._next_frame = None
        if self._dpr != 1.0:
            qimg.setDevicePixelRatio(self._dpr)
        pm = QPixmap.fromImage(qimg)
        if not pm.isNull():
            self._current_image = qimg
            self._current_pixmap = pm
            self._current_frame_idx = frame_idx
            self.frameChanged.emit(frame_idx)

        if self._state == QMovie.Running and not self._closed:
            self._timer.start(delay_ms)
            self._request_next_frame()


def CreateAnimPlayer(data: bytes, parent=None, target_size: QSize = None):
    """优先创建基于 sr-vulkan AnimDecoder 的流式动图播放器；不可用时返回 None 交由调用方回退 QMovie。"""
    sr = GetSrModule()
    if sr is None or not hasattr(sr, "AnimDecoder"):
        return None
    player = SrAnimPlayer(data, parent=parent, target_size=target_size)
    if not player.isValid():
        player.close()
        player.deleteLater()
        return None
    return player
