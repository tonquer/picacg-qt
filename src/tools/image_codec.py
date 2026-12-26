# -*- coding: utf-8 -*-
"""统一图像探测、解码与转码适配层。

策略（基于 sr-vulkan >= 3.3.0 + Qt 兜底）：
1. 所有主流及扩展格式（JPG/PNG/BMP/GIF/WebP/APNG/JXL/AVIF/TIFF/TGA/ICO/CUR/JP2/PSD/PNM，
   以及加载 `sr-vulkan-plugin-heif` 后的 HEIF/HEIC）优先使用 `sr-vulkan` 3.3.0+ 纯 CPU 编解码接口
   （`probe` / `decodeRaw` / `convert`，无需 Vulkan 或 `sr.init()`）。
2. 当 `sr-vulkan` 不可用或遇到非内置格式时，自动回退到 Qt（`QImage` / `QImageReader`）。
   后台线程解码兜底仅使用纯 C++ `QImage.loadFromData()`，避免 `QImageReader(QBuffer)` 引发 GIL 死锁。
"""

import sys
from typing import Optional, Tuple

from PySide6.QtCore import QBuffer, QByteArray, QCoreApplication, QIODevice, QThread
from PySide6.QtGui import QImage, QImageIOHandler, QImageReader, QPixmap

from tools.log import Log


_QT_STATIC_EXPORT_FORMATS = {
    "png": "PNG",
    "jpg": "JPG",
    "webp": "WEBP",
    "bmp": "BMP",
    "tiff": "TIFF",
    "ico": "ICO",
}


def NormalizeFormat(fmt: str) -> str:
    if not fmt:
        return ""
    f = str(fmt).strip().lower().lstrip(".")
    if f == "jpeg":
        return "jpg"
    if f == "tif":
        return "tiff"
    if f == "j2k":
        return "jp2"
    return f


def GetSrModule():
    """安全获取 sr_vulkan 原生模块。纯 CPU 编解码接口无需调用 sr.init()，也不受 CanWaifu2x 开关影响。"""
    try:
        from sr_vulkan import sr_vulkan as sr
        return sr
    except Exception:
        return None


def HasSrProbe() -> bool:
    sr = GetSrModule()
    return bool(sr is not None and hasattr(sr, "probe"))


def HasSrDecodeRaw() -> bool:
    sr = GetSrModule()
    return bool(sr is not None and hasattr(sr, "decodeRaw"))


def HasSrAnimDecoder() -> bool:
    sr = GetSrModule()
    return bool(sr is not None and hasattr(sr, "AnimDecoder"))


def HasSrConvert() -> bool:
    sr = GetSrModule()
    return bool(sr is not None and hasattr(sr, "convert"))


def HasSrAvifEncode() -> bool:
    sr = GetSrModule()
    return bool(sr is not None and getattr(sr, "HAS_AVIF_ENCODE", False))


def HasSrHeif() -> bool:
    sr = GetSrModule()
    if sr is None or not hasattr(sr, "hasHeifPlugin"):
        return False
    try:
        return bool(sr.hasHeifPlugin())
    except Exception:
        return False


def GetSrHeifVersion() -> str:
    sr = GetSrModule()
    if sr is None or not hasattr(sr, "getHeifVersion"):
        return ""
    try:
        return str(sr.getHeifVersion() or "")
    except Exception:
        return ""


def HasSrCodec() -> bool:
    return HasSrProbe() and HasSrDecodeRaw()


def _IsMainGuiThread() -> bool:
    app = QCoreApplication.instance()
    return bool(app is not None and QThread.currentThread() == app.thread())


def _DetectFormatByMagic(data: bytes) -> str:
    if len(data) >= 8 and data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if len(data) >= 3 and data[:3] == b"\xff\xd8\xff":
        return "jpg"
    if len(data) >= 6 and data[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if len(data) >= 2 and data[:2] == b"BM":
        return "bmp"
    if len(data) >= 4 and data[:4] == b"\x00\x00\x01\x00":
        return "ico"
    if len(data) >= 4 and data[:4] == b"\x00\x00\x02\x00":
        return "cur"
    if len(data) >= 4 and data[:4] in (b"II*\x00", b"MM\x00*"):
        return "tiff"
    if len(data) >= 4 and data[:4] == b"8BPS":
        return "psd"
    if len(data) >= 12 and data[:12] == b"\x00\x00\x00\x0cjP  \x0d\x0a\x87\x0a":
        return "jp2"
    if len(data) >= 4 and data[:4] == b"\xff\x4f\xff\x51":
        return "jp2"
    if len(data) >= 3 and data[0:1] == b"P" and data[1:2] in b"123456" and data[2:3] in b" \t\r\n#":
        return "pnm"
    if len(data) >= 2 and data[:2] == b"\xff\x0a":
        return "jxl"
    if len(data) >= 12 and data[:12] == b"\x00\x00\x00\x0cJXL \x0d\x0a\x87\x0a":
        return "jxl"
    if len(data) >= 12 and data[4:8] == b"ftyp":
        brand = data[8:12]
        if brand in (b"avif", b"avis"):
            return "avif"
        if brand in (b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis", b"hevm", b"hevs", b"msf1"):
            return "heif"
        if brand == b"mif1":
            compat = data[16:min(len(data), 64)]
            if b"avif" in compat or b"avis" in compat:
                return "avif"
            if b"heic" in compat or b"heix" in compat or b"hevc" in compat:
                return "heif"
            return "avif"
    return "jpg"


def ProbeImageBySr(data: bytes) -> Optional[Tuple[int, int, str, bool]]:
    """使用 sr-vulkan 3.3.0+ 的 probe() 轻量探测图片元信息（不解码像素）。"""
    if not data:
        return None
    sr = GetSrModule()
    if sr is None or not hasattr(sr, "probe"):
        return None
    try:
        info = sr.probe(data)
        if not isinstance(info, dict):
            return None
        if info.get("errorCode", "ok") != "ok":
            return None
        w = int(info.get("width", 0) or 0)
        h = int(info.get("height", 0) or 0)
        fmt = NormalizeFormat(info.get("format", ""))
        is_anim = bool(info.get("isAnimated", False))
        if fmt == "png" and is_anim:
            fmt = "apng"
        if w > 0 and h > 0 and fmt:
            return w, h, fmt, is_anim
    except Exception as es:
        Log.Error(es)
    return None


def _ProbeImageByQt(data: bytes) -> Optional[Tuple[int, int, str, bool]]:
    """Qt 兜底探测：主线程使用 QImageReader 轻量读头，后台线程使用纯 C++ QImage.loadFromData 避免死锁。"""
    if not data:
        return None
    if _IsMainGuiThread():
        try:
            buf = QBuffer()
            buf.setData(QByteArray(data))
            if buf.open(QIODevice.ReadOnly):
                reader = QImageReader(buf)
                reader.setAutoTransform(True)
                raw_fmt = bytes(reader.format()).decode("ascii", errors="ignore")
                mat = NormalizeFormat(raw_fmt) or _DetectFormatByMagic(data)
                is_anim = bool(reader.supportsAnimation() and reader.imageCount() != 1)
                if mat == "png" and is_anim:
                    mat = "apng"
                sz = reader.size()
                if sz.isValid() and sz.width() > 0 and sz.height() > 0:
                    xform = reader.transformation()
                    w, h = sz.width(), sz.height()
                    if bool(xform & QImageIOHandler.TransformationRotate90):
                        w, h = h, w
                    buf.close()
                    return w, h, mat, is_anim
                buf.close()
        except Exception as es:
            Log.Error(es)

    q = QImage()
    if q.loadFromData(data) and not q.isNull():
        mat = _DetectFormatByMagic(data)
        return q.width(), q.height(), mat, False
    return None


def ProbeImage(data: bytes) -> Optional[Tuple[int, int, str, bool]]:
    """探测图片尺寸、格式与是否动图：sr-vulkan 优先，不支持时回退 Qt。"""
    if not data:
        return None
    info = ProbeImageBySr(data)
    if info is not None:
        return info
    return _ProbeImageByQt(data)


def DecodeBytesToQImageBySr(data: bytes, tw: int = 0, th: int = 0) -> QImage:
    """使用 sr-vulkan 3.3.0+ 的 decodeRaw(pixelFormat='auto_qt', bitDepth=0) 单次解码首帧为 QImage。

    自适应输出 8-bit（RGB888 / ARGB32 / RGBA8888）或 16-bit（RGBX64 / RGBA64），
    支持全部 8 格式与 EXIF 自动旋转。
    """
    if not data:
        return QImage()
    sr = GetSrModule()
    if sr is None or not hasattr(sr, "decodeRaw"):
        return QImage()
    try:
        pixel_fmt = "auto_qt" if sys.byteorder == "little" else "auto"
        max_w = max(0, int(tw or 0))
        max_h = max(0, int(th or 0))
        res = sr.decodeRaw(data, maxWidth=max_w, maxHeight=max_h, pixelFormat=pixel_fmt, bitDepth=0)
        if not isinstance(res, dict):
            return QImage()
        raw = res.get("data")
        if not raw:
            return QImage()
        w = int(res.get("width", 0) or 0)
        h = int(res.get("height", 0) or 0)
        ch = int(res.get("channels", 0) or 0)
        if w <= 0 or h <= 0 or ch not in (3, 4):
            return QImage()
        out_bit = int(res.get("outBitDepth", 8) or 8)
        actual_pf = str(res.get("pixelFormat", "") or "").lower()

        if out_bit == 16:
            if ch != 4 or actual_pf != "rgba":
                return QImage()
            stride = w * 8
            if len(raw) < stride * h:
                return QImage()
            qfmt = QImage.Format_RGBA64 if bool(res.get("hasAlpha", True)) else QImage.Format_RGBX64
            return QImage(raw, w, h, stride, qfmt).copy()

        stride = w * ch
        if len(raw) < stride * h:
            return QImage()
        if ch == 3:
            qfmt = QImage.Format_RGB888
        elif actual_pf == "bgra":
            qfmt = QImage.Format_ARGB32
        else:
            qfmt = QImage.Format_RGBA8888
        return QImage(raw, w, h, stride, qfmt).copy()
    except Exception as es:
        Log.Error(es)
        return QImage()


def DecodeBytesToQImage(data: bytes, tw: int = 0, th: int = 0) -> QImage:
    """解码图片字节为 QImage：sr-vulkan decodeRaw 优先 -> 回退 Qt loadFromData。

    全程避免在后台线程使用 QImageReader(QBufferWrapper)，防止与主线程 Qt 锁发生 AB-BA 死锁。
    """
    if not data:
        return QImage()

    q = DecodeBytesToQImageBySr(data, tw, th)
    if not q.isNull():
        return q

    # 兜底走 Qt 纯 C++ 内部缓冲的 loadFromData（不经过 Python QBufferWrapper，无死锁风险）
    q = QImage()
    q.loadFromData(data)
    return q


def DecodeBytesToQPixmap(data: bytes, tw: int = 0, th: int = 0) -> QPixmap:
    """主线程快捷加载 QPixmap：统一走 sr-vulkan 解码 + Qt 兜底（自动处理 EXIF 旋转与 JXL/AVIF）。"""
    if not data:
        return QPixmap()
    img = DecodeBytesToQImage(data, tw, th)
    if not img.isNull():
        return QPixmap.fromImage(img)
    pm = QPixmap()
    if pm.loadFromData(data) and not pm.isNull():
        return pm
    return QPixmap()


def ConvertBySr(data: bytes, fmt: str) -> Tuple[bool, bytes]:
    """调用 sr-vulkan 3.3.0+ 的 sr.convert() 进行同步转码。

    支持导入 JPG/PNG/BMP/GIF/WebP/APNG/JXL/AVIF/TIFF/TGA/ICO/CUR/JP2/PSD/PNM 及 HEIF/HEIC，
    支持导出 JPG/PNG/BMP/GIF/WebP/APNG/JXL/AVIF/TIFF/TGA/ICO/JP2。
    """
    if not data:
        return False, data
    target = NormalizeFormat(fmt)
    if not target:
        return False, data
    sr = GetSrModule()
    if sr is None or not hasattr(sr, "convert"):
        return False, data
    if target == "avif" and not getattr(sr, "HAS_AVIF_ENCODE", False):
        return False, data
    try:
        res = sr.convert(data, format=target)
        if isinstance(res, dict) and res.get("data") and res.get("errorCode", "ok") == "ok":
            return True, res["data"]
    except Exception as es:
        Log.Error(es)
    return False, data


def _ConvertByQt(data: bytes, target: str, isAni: bool = False) -> Tuple[bool, bytes]:
    """Qt 静态图转码兜底（用于 sr-vulkan 不可用或非内置格式如 ICO/TIFF 转常规静图）。"""
    if isAni or target not in _QT_STATIC_EXPORT_FORMATS:
        return False, data
    try:
        q = QImage()
        if _IsMainGuiThread():
            in_buf = QBuffer()
            in_buf.setData(QByteArray(data))
            if in_buf.open(QIODevice.ReadOnly):
                reader = QImageReader(in_buf)
                reader.setAutoTransform(True)
                q = reader.read()
                in_buf.close()
        if q.isNull() and not q.loadFromData(data):
            return False, data
        if q.isNull():
            return False, data
        if target in ("jpg", "bmp") and q.hasAlphaChannel():
            q = q.convertToFormat(QImage.Format_RGB888)
        ba = QByteArray()
        buf = QBuffer(ba)
        if not buf.open(QIODevice.WriteOnly):
            return False, data
        quality = 80 if target == "webp" else -1
        ok = q.save(buf, _QT_STATIC_EXPORT_FORMATS[target], quality)
        buf.close()
        if ok and ba.size() > 0:
            return True, bytes(ba.data())
    except Exception as es:
        Log.Error(es)
    return False, data


def ConvertImageBytes(data: bytes, fmt: str, isAni: bool = False) -> Tuple[bool, bytes]:
    """统一图片格式转换：sr-vulkan 3.3.0+ 优先（支持含 GIF/JXL/AVIF 在内的静动图），失败时回退 Qt 静图编码。"""
    if not data:
        return False, data
    target = NormalizeFormat(fmt)
    if not target:
        return False, data

    ok, out = ConvertBySr(data, target)
    if ok:
        return True, out

    return _ConvertByQt(data, target, isAni=isAni)
