# -*- coding: utf-8 -*-
"""统一图像探测、解码与转码适配层。

策略：
1. 常规格式（JPG/PNG/BMP/GIF/WebP/APNG 等）优先使用 Pillow（保留 Pillow，无需 pillow-jxl/avif 插件）。
2. 当 Pillow 不支持（如 JXL / AVIF 输入或导出）或处理失败时，自动调用 `sr-vulkan` 3.2.0+ 的
   纯 CPU 编解码接口（`probe` / `decodeRaw` / `convert`，无需 Vulkan 驱动或 `sr.init()`）。
3. 当输入为 JXL/AVIF 而导出目标为 GIF（`sr-vulkan` 不支持导出 GIF）时，先由 `sr.convert`
   转成中间格式再由 Pillow 编码为 GIF。
"""

import io
import sys
from typing import Optional, Tuple

from PIL import Image, ImageOps
from PySide6.QtGui import QImage, QPixmap

from tools.log import Log


_PILLOW_EXPORT_FORMATS = frozenset({"png", "jpg", "jpeg", "webp", "bmp", "gif", "apng"})


def NormalizeFormat(fmt: str) -> str:
    if not fmt:
        return ""
    f = str(fmt).strip().lower().lstrip(".")
    if f == "jpeg":
        return "jpg"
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


def HasSrCodec() -> bool:
    return HasSrProbe() and HasSrDecodeRaw()


def ProbeImageBySr(data: bytes) -> Optional[Tuple[int, int, str, bool]]:
    """使用 sr-vulkan 3.2.0+ 的 probe() 轻量探测图片元信息（不解码像素）。"""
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
        if w > 0 and h > 0 and fmt:
            return w, h, fmt, is_anim
    except Exception as es:
        Log.Error(es)
    return None


def ProbeImage(data: bytes) -> Optional[Tuple[int, int, str, bool]]:
    """探测图片尺寸、格式与是否动图：Pillow 优先，不支持时回退 sr-vulkan probe()。"""
    if not data:
        return None
    try:
        with io.BytesIO(data) as bio, Image.open(bio) as img:
            raw_fmt = (img.format or "").upper()
            is_anim = bool(getattr(img, "is_animated", False))
            if raw_fmt == "PNG":
                mat = "apng" if is_anim else "png"
            elif raw_fmt == "GIF":
                mat = "gif"
            elif raw_fmt == "WEBP":
                mat = "webp"
            elif raw_fmt == "JXL":
                mat = "jxl"
            elif raw_fmt == "AVIF":
                mat = "avif"
            elif raw_fmt == "JPEG":
                mat = "jpg"
            else:
                mat = NormalizeFormat(raw_fmt) or "jpg"

            try:
                exif = img.getexif()
                orientation = exif.get(274, 1)
            except Exception:
                orientation = 1
            width, height = img.width, img.height
            if orientation in (5, 6, 7, 8):
                width, height = height, width
            return width, height, mat, is_anim
    except Exception:
        pass

    return ProbeImageBySr(data)


def DecodeBytesToQImageBySr(data: bytes, tw: int = 0, th: int = 0) -> QImage:
    """使用 sr-vulkan 3.2.0+ 的 decodeRaw() 后台解码首帧为 QImage（支持 JXL/AVIF 及全部 8 格式）。"""
    if not data:
        return QImage()
    sr = GetSrModule()
    if sr is None or not hasattr(sr, "decodeRaw"):
        return QImage()
    try:
        pixel_fmt = "auto_bgra" if sys.byteorder == "little" else "auto"
        max_w = max(0, int(tw or 0))
        max_h = max(0, int(th or 0))
        res = sr.decodeRaw(data, maxWidth=max_w, maxHeight=max_h, pixelFormat=pixel_fmt)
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
        actual_pf = str(res.get("pixelFormat", "") or "").lower()
        if ch == 3:
            qfmt = QImage.Format_RGB888
        elif actual_pf == "bgra":
            qfmt = QImage.Format_ARGB32
        else:
            qfmt = QImage.Format_RGBA8888
        return QImage(raw, w, h, w * ch, qfmt).copy()
    except Exception as es:
        Log.Error(es)
        return QImage()


def DecodeBytesToQImage(data: bytes, tw: int = 0, th: int = 0) -> QImage:
    """解码图片字节为 QImage：Pillow 优先 -> 不支持时调用 sr-vulkan decodeRaw -> 最终回退 Qt loadFromData。

    全程避免在后台线程使用 QImageReader(QBufferWrapper)，防止与主线程 Qt 锁发生 AB-BA 死锁。
    """
    if not data:
        return QImage()
    try:
        with io.BytesIO(data) as bio, Image.open(bio) as im:
            is_anim = getattr(im, "is_animated", False)
            if is_anim:
                im.seek(0)
            exif = im.getexif()
            has_exif_rot = bool(exif and exif.get(274, 1) != 1)
            if (not is_anim and not has_exif_rot and im.format == "JPEG"
                    and tw > 0 and (im.width > tw or (th > 0 and im.height > th))):
                draft_h = th if th > 0 else max(1, round(im.height * (tw / im.width)))
                im.draft("RGB", (tw, draft_h))
            if has_exif_rot:
                im = ImageOps.exif_transpose(im)
            has_alpha = (
                im.mode in ("RGBA", "LA", "PA")
                or (im.mode == "P" and "transparency" in im.info)
            )
            if not has_alpha:
                im_rgb = im.convert("RGB") if im.mode != "RGB" else im
                w, h = im_rgb.width, im_rgb.height
                raw = im_rgb.tobytes("raw", "RGB")
                return QImage(raw, w, h, w * 3, QImage.Format_RGB888).copy()
            im_rgba = im.convert("RGBA") if im.mode != "RGBA" else im
            w, h = im_rgba.width, im_rgba.height
            if sys.byteorder == "little":
                raw = im_rgba.tobytes("raw", "BGRA")
                fmt = QImage.Format_ARGB32
            else:
                raw = im_rgba.tobytes("raw", "RGBA")
                fmt = QImage.Format_RGBA8888
            return QImage(raw, w, h, w * 4, fmt).copy()
    except Exception:
        pass

    q = DecodeBytesToQImageBySr(data, tw, th)
    if not q.isNull():
        return q

    # 兜底走 Qt 纯 C++ 内部缓冲的 loadFromData（不经过 Python QBufferWrapper，无死锁风险）
    q = QImage()
    q.loadFromData(data)
    return q


def DecodeBytesToQPixmap(data: bytes, tw: int = 0, th: int = 0) -> QPixmap:
    """主线程快捷加载 QPixmap：无缩放时优先 Qt loadFromData，不支持（如 JXL/AVIF）时走统一解码。"""
    if not data:
        return QPixmap()
    if tw <= 0 and th <= 0:
        pm = QPixmap()
        if pm.loadFromData(data) and not pm.isNull():
            return pm
    img = DecodeBytesToQImage(data, tw, th)
    if img.isNull():
        return QPixmap()
    return QPixmap.fromImage(img)


def _ConvertByPillow(data: bytes, target: str, isAni: bool = False) -> Tuple[bool, bytes]:
    if target not in _PILLOW_EXPORT_FORMATS:
        return False, data
    try:
        with io.BytesIO(data) as buffer, io.BytesIO() as output_io, Image.open(buffer) as img:
            imgFmt = target
            if not isAni:
                img = ImageOps.exif_transpose(img)
                if target == "jpg" and img.mode not in ("RGB", "L"):
                    img = img.convert("RGB")
                if target == "jpg":
                    imgFmt = "JPEG"
                elif target == "apng":
                    imgFmt = "PNG"
                img.save(output_io, format=imgFmt)
                return True, output_io.getvalue()
            else:
                frames = []
                durations = []
                if target == "apng":
                    imgFmt = "PNG"
                for frame_idx in range(getattr(img, "n_frames", 1)):
                    img.seek(frame_idx)
                    rgba_frame = img.convert("RGBA")
                    frames.append(rgba_frame)
                    durations.append(img.info.get("duration", 100))
                if not frames:
                    return False, data
                loop = img.info.get("loop", 0)
                frames[0].save(
                    output_io,
                    format=imgFmt,
                    save_all=True,
                    append_images=frames[1:],
                    duration=durations,
                    loop=loop,
                    quality=80,
                )
                return True, output_io.getvalue()
    except Exception:
        return False, data


def ConvertBySr(data: bytes, fmt: str) -> Tuple[bool, bytes]:
    """调用 sr-vulkan 3.2.0+ 的 sr.convert() 进行同步转码（支持 JXL / AVIF 静动图）。"""
    if not data:
        return False, data
    target = NormalizeFormat(fmt)
    if not target or target == "gif":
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


def ConvertImageBytes(data: bytes, fmt: str, isAni: bool = False) -> Tuple[bool, bytes]:
    """统一图片格式转换：
    - 目标为 Pillow 原生支持格式时，先尝试 Pillow（含 GIF 导出）。
    - 目标为 JXL/AVIF 或 Pillow 无法解码源图（如 JXL/AVIF 输入）时，调用 sr-vulkan convert()。
    - 源图为 JXL/AVIF 且目标为 GIF 时，先由 sr.convert 转为 WebP/PNG 中间数据，再由 Pillow 编码 GIF。
    """
    if not data:
        return False, data
    target = NormalizeFormat(fmt)
    if not target:
        return False, data

    # 1. 目标是 JXL / AVIF（无插件 Pillow 不支持导出）-> 直接走 sr-vulkan
    if target in ("jxl", "avif"):
        return ConvertBySr(data, target)

    # 2. 常规目标格式 -> 先尝试 Pillow
    ok, out = _ConvertByPillow(data, target, isAni=isAni)
    if ok:
        return True, out

    # 3. Pillow 失败（常见原因：输入是 JXL/AVIF）
    if target == "gif":
        # sr-vulkan 不支持导出 GIF，通过中间格式桥接回 Pillow
        mid_fmt = "webp" if isAni else "png"
        ok_mid, mid_data = ConvertBySr(data, mid_fmt)
        if ok_mid and mid_data:
            ok_gif, gif_data = _ConvertByPillow(mid_data, "gif", isAni=isAni)
            if ok_gif:
                return True, gif_data
        return False, data

    return ConvertBySr(data, target)
