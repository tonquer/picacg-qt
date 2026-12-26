# -*- coding: utf-8 -*-
import base64
import os
import struct
import sys
import time
import unittest
import zlib
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QSize
from PySide6.QtGui import QColor, QImage, QMovie
from PySide6.QtWidgets import QApplication, QWidget

from tools import image_codec
from tools.anim_player import CreateAnimPlayer, SrAnimPlayer
from tools.tool import ToolUtil


_APNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAABIAAAAMCAYAAABvEu28AAAACGFjVEwAAAACAAAAAPONk3AAAAAaZmNUTAAA"
    "AAAAAAASAAAADAAAAAAAAAAAAAEAFAAAAN1xBQAAACBJREFUeJxj/M/A8J+BCoCJGoaAwKhBhMFoGBEGgy+M"
    "APkDAhYoPm1JAAAAGmZjVEwAAAABAAAAEgAAAAwAAAAAAAAAAAABABQAAJuum9EAAAAkZmRBVAAAAAJ4nGNk"
    "+M/wn4EKgIkahoDAqEGEwWgYEQaDL4wA+AQCFn9/qmEAAAAASUVORK5CYII="
)

_ANIM_WEBP_BYTES = base64.b64decode(
    "UklGRhQBAABXRUJQVlA4WAoAAAACAAAADwAACwAAQU5JTQYAAAAAAAAAAABBTk1GRgAAAAAAAAAAAA8AAAsA"
    "ACgAAAJWUDggLgAAADABAJ0BKhAADAABQCYloAADcAD+8dyP/1q+tv2jSr//9HG//6ON//0cb/0XAABBTk1G"
    "SAAAAAAAAAAAAA8AAAsAACgAAABWUDggMAAAADQBAJ0BKhAADAAAACYloAADcAD+4uC//+bA/9vP/BHoB///"
    "Ehf/8Ka//wpr/h/AAEFOTUZKAAAAAAAAAAAADwAACwAAKAAAAFZQOCAyAAAANAEAnQEqEAAMAAAAJiWgAANw"
    "AP7qKv//9ej//z0f/+ej/P9//+2h//7aH//tof9kAAA="
)


def _ensure_qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def _make_png_bytes(size=(16, 12), color=(220, 80, 40)):
    w, h = size
    fmt = QImage.Format_RGBA8888 if len(color) == 4 else QImage.Format_RGB888
    img = QImage(w, h, fmt)
    img.fill(QColor(*color))
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "PNG")
    buf.close()
    return bytes(ba.data())


def _make_16bit_png_bytes(size=(8, 6), color=(60000, 30000, 10000, 50000)):
    w, h = size
    has_alpha = len(color) == 4
    color_type = 6 if has_alpha else 2

    def _chunk(tag: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", w, h, 16, color_type, 0, 0, 0)
    px = struct.pack(">" + "H" * len(color), *color)
    raw = b"".join(b"\x00" + px * w for _ in range(h))
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", zlib.compress(raw))
        + _chunk(b"IEND", b"")
    )


class ImageCodecTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = _ensure_qapp()

    def test_qt_fallback_handles_standard_formats_without_sr(self):
        png_data = _make_png_bytes((20, 10))
        with patch.object(image_codec, "GetSrModule", return_value=None):
            w, h, mat, is_ani = ToolUtil.GetPictureSize(png_data)
            self.assertEqual((w, h, mat, is_ani), (20, 10, "png", False))

            qimg = image_codec.DecodeBytesToQImage(png_data)
            self.assertFalse(qimg.isNull())
            self.assertEqual((qimg.width(), qimg.height()), (20, 10))

            qpm = image_codec.DecodeBytesToQPixmap(png_data)
            self.assertFalse(qpm.isNull())
            self.assertEqual((qpm.width(), qpm.height()), (20, 10))

            ok_jpg, jpg_bytes = ToolUtil.ConvertPicture(png_data, "jpg", isAni=False)
            self.assertTrue(ok_jpg)
            self.assertTrue(jpg_bytes.startswith(b"\xff\xd8"))

            ok_bmp, bmp_bytes = ToolUtil.ConvertPicture(png_data, "bmp", isAni=False)
            self.assertTrue(ok_bmp)
            self.assertTrue(bmp_bytes.startswith(b"BM"))

            # 3.3.0+ 策略下不再需要超分前预转格式
            self.assertFalse(ToolUtil.IsSrNeedConvertFormat("avif"))

    def test_sr_handles_gif_jxl_avif_and_apng(self):
        if not image_codec.HasSrConvert() or not image_codec.HasSrProbe():
            self.skipTest("sr-vulkan 3.3.0+ codec API not installed")

        png_data = _make_png_bytes((24, 16), color=(30, 140, 210, 200))

        # APNG 探测
        self.assertEqual(ToolUtil.GetPictureSize(_APNG_BYTES), (18, 12, "apng", True))
        self.assertEqual(ToolUtil.GetAnimationFormat(_APNG_BYTES), "APNG")

        # 静图 PNG -> GIF（sr-vulkan 3.3.0+ 原生导出 GIF）
        ok_gif, gif_bytes = ToolUtil.ConvertPicture(png_data, "gif", isAni=False)
        self.assertTrue(ok_gif)
        self.assertTrue(gif_bytes.startswith(b"GIF8"))
        self.assertIn("gif", ToolUtil.GetSrExportFormats())
        self.assertIn("gif", ToolUtil.GetSrExportAnimaFormats())

        # JXL 往返与转 GIF
        ok_jxl, jxl_bytes = ToolUtil.ConvertPicture(png_data, "jxl", isAni=False)
        self.assertTrue(ok_jxl)
        self.assertTrue(jxl_bytes)

        w, h, mat, is_ani = ToolUtil.GetPictureSize(jxl_bytes)
        self.assertEqual((w, h, mat, is_ani), (24, 16, "jxl", False))

        qimg = image_codec.DecodeBytesToQImage(jxl_bytes)
        self.assertFalse(qimg.isNull())
        self.assertEqual((qimg.width(), qimg.height()), (24, 16))

        qpm = image_codec.DecodeBytesToQPixmap(jxl_bytes)
        self.assertFalse(qpm.isNull())
        self.assertEqual((qpm.width(), qpm.height()), (24, 16))

        ok_png, png_out = ToolUtil.ConvertPicture(jxl_bytes, "png", isAni=False)
        self.assertTrue(ok_png)
        self.assertTrue(png_out.startswith(b"\x89PNG"))

        ok_jxl_gif, jxl_gif = ToolUtil.ConvertPicture(jxl_bytes, "gif", isAni=False)
        self.assertTrue(ok_jxl_gif)
        self.assertTrue(jxl_gif.startswith(b"GIF8"))

        # 动图 WebP -> GIF
        ok_anim_gif, anim_gif = ToolUtil.ConvertPicture(_ANIM_WEBP_BYTES, "gif", isAni=True)
        self.assertTrue(ok_anim_gif)
        self.assertEqual(ToolUtil.GetPictureSize(anim_gif), (16, 12, "gif", True))
        self.assertEqual(ToolUtil.GetAnimationFormat(anim_gif), "GIF")

        if image_codec.HasSrAvifEncode():
            self.assertIn("avif", ToolUtil.GetSrExportFormats())
            self.assertIn("avif", ToolUtil.GetSrExportAnimaFormats())
            self.assertIn("avif", ToolUtil.GetConvertAnimaFormats())

            ok_avif, avif_bytes = ToolUtil.ConvertPicture(png_data, "avif", isAni=False)
            self.assertTrue(ok_avif)
            w2, h2, mat2, is_ani2 = ToolUtil.GetPictureSize(avif_bytes)
            self.assertEqual((w2, h2, mat2, is_ani2), (24, 16, "avif", False))

            qimg2 = image_codec.DecodeBytesToQImage(avif_bytes)
            self.assertFalse(qimg2.isNull())
            self.assertEqual((qimg2.width(), qimg2.height()), (24, 16))

            ok_avif_gif, avif_gif = ToolUtil.ConvertPicture(avif_bytes, "gif", isAni=False)
            self.assertTrue(ok_avif_gif)
            self.assertTrue(avif_gif.startswith(b"GIF8"))

        # 16-bit PNG 自适应解码保留真 16-bit QImage (RGBA64 / RGBX64)
        png16_rgba = _make_16bit_png_bytes((8, 6), (60000, 30000, 10000, 50000))
        q16_rgba = image_codec.DecodeBytesToQImage(png16_rgba)
        self.assertFalse(q16_rgba.isNull())
        self.assertEqual((q16_rgba.width(), q16_rgba.height()), (8, 6))
        self.assertEqual(q16_rgba.format(), QImage.Format_RGBA64)
        c = q16_rgba.pixelColor(0, 0)
        self.assertAlmostEqual(c.redF() * 65535, 60000, delta=2)
        self.assertAlmostEqual(c.greenF() * 65535, 30000, delta=2)
        self.assertAlmostEqual(c.blueF() * 65535, 10000, delta=2)
        self.assertAlmostEqual(c.alphaF() * 65535, 50000, delta=2)

        png16_rgb = _make_16bit_png_bytes((8, 6), (60000, 30000, 10000))
        q16_rgb = image_codec.DecodeBytesToQImage(png16_rgb)
        self.assertFalse(q16_rgb.isNull())
        self.assertEqual(q16_rgb.format(), QImage.Format_RGBX64)

        # 扩展格式（TIFF / TGA / ICO / JP2）往返转码与探测
        for ext_fmt in ("tiff", "tga", "ico", "jp2"):
            self.assertIn(ext_fmt, ToolUtil.GetSrExportFormats())
            ok_ext, ext_bytes = ToolUtil.ConvertPicture(png_data, ext_fmt, isAni=False)
            self.assertTrue(ok_ext, f"convert png -> {ext_fmt} failed")
            w_e, h_e, mat_e, ani_e = ToolUtil.GetPictureSize(ext_bytes)
            self.assertEqual((w_e, h_e, mat_e, ani_e), (24, 16, ext_fmt, False))
            q_e = image_codec.DecodeBytesToQImage(ext_bytes)
            self.assertFalse(q_e.isNull())
            self.assertEqual((q_e.width(), q_e.height()), (24, 16))

    def test_sr_animated_jxl_probe_and_player(self):
        if not image_codec.HasSrAnimDecoder() or not image_codec.HasSrConvert():
            self.skipTest("sr-vulkan 3.3.0+ AnimDecoder/convert not installed")

        ok_jxl, anim_jxl = ToolUtil.ConvertPicture(_ANIM_WEBP_BYTES, "jxl", isAni=True)
        self.assertTrue(ok_jxl)
        w, h, mat, is_ani = ToolUtil.GetPictureSize(anim_jxl)
        self.assertEqual((w, h, mat, is_ani), (16, 12, "jxl", True))
        self.assertEqual(ToolUtil.GetAnimationFormat(anim_jxl), "JXL")

        host = QWidget()
        self.addCleanup(host.deleteLater)
        player = CreateAnimPlayer(anim_jxl, parent=host, target_size=QSize(16, 12))
        self.assertIsInstance(player, SrAnimPlayer)
        self.assertTrue(player.isValid())

        frames_seen = []
        player.frameChanged.connect(lambda idx: frames_seen.append(idx))
        player.start()
        self.assertEqual(player.state(), QMovie.Running)

        deadline = time.monotonic() + 2.0
        while len(frames_seen) < 2 and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.01)

        self.assertGreaterEqual(len(frames_seen), 1)
        self.assertFalse(player.currentPixmap().isNull())

        player.setScaledSize(QSize(8, 6))
        self.assertEqual(player.scaledSize(), QSize(8, 6))
        player.setPaused(True)
        self.assertEqual(player.state(), QMovie.Paused)
        player.setPaused(False)
        self.assertEqual(player.state(), QMovie.Running)
        player.stop()
        self.assertEqual(player.state(), QMovie.NotRunning)
        player.close()
        self.assertFalse(player.isValid())

    def test_create_anim_player_returns_none_without_sr(self):
        with patch("tools.anim_player.GetSrModule", return_value=None):
            self.assertIsNone(CreateAnimPlayer(_ANIM_WEBP_BYTES))

    def test_mock_sr_primary_and_qt_fallback_on_unsupported(self):
        png_data = _make_png_bytes((20, 10))
        decode_calls = []

        def _fake_decode(data, maxWidth=0, maxHeight=0, pixelFormat="auto_qt", bitDepth=0):
            decode_calls.append((data, pixelFormat, bitDepth))
            if data == png_data:
                return {"data": None, "width": 0, "height": 0, "channels": 0, "outBitDepth": 0, "errorCode": "unsupported"}
            if data == b"mock-16bit-rgba":
                return {
                    "data": struct.pack("<HHHH", 60000, 30000, 10000, 50000) * (4 * 2),
                    "width": 4,
                    "height": 2,
                    "channels": 4,
                    "pixelFormat": "rgba",
                    "bitDepth": 16,
                    "outBitDepth": 16,
                    "hasAlpha": True,
                    "errorCode": "ok",
                }
            if data == b"mock-16bit-rgb":
                return {
                    "data": struct.pack("<HHHH", 60000, 30000, 10000, 65535) * (4 * 2),
                    "width": 4,
                    "height": 2,
                    "channels": 4,
                    "pixelFormat": "rgba",
                    "bitDepth": 16,
                    "outBitDepth": 16,
                    "hasAlpha": False,
                    "errorCode": "ok",
                }
            return {
                "data": b"\x00\x80\xff\xff" * (32 * 20),
                "width": 32,
                "height": 20,
                "channels": 4,
                "pixelFormat": "bgra",
                "bitDepth": 8,
                "outBitDepth": 8,
                "hasAlpha": True,
                "errorCode": "ok",
            }

        fake_sr = SimpleNamespace(
            HAS_AVIF_ENCODE=True,
            probe=lambda data: (
                {"format": "", "width": 0, "height": 0, "isAnimated": False, "errorCode": "unsupported"}
                if data == png_data else
                {"format": "avif", "width": 32, "height": 20, "isAnimated": False, "errorCode": "ok"}
            ),
            decodeRaw=_fake_decode,
            convert=lambda data, format="": (
                {"data": None, "errorCode": "unsupported"}
                if data == png_data else
                {"data": b"GIF89a-mock" if format == "gif" else _make_png_bytes((32, 20)), "format": format, "errorCode": "ok"}
            ),
        )
        with patch.object(image_codec, "GetSrModule", return_value=fake_sr):
            # sr-vulkan 主路径（AVIF & GIF）
            w, h, mat, is_ani = ToolUtil.GetPictureSize(b"mock-avif-image")
            self.assertEqual((w, h, mat, is_ani), (32, 20, "avif", False))

            qimg = image_codec.DecodeBytesToQImage(b"mock-avif-image")
            self.assertFalse(qimg.isNull())
            self.assertEqual((qimg.width(), qimg.height()), (32, 20))

            # 16-bit RGBA / RGB 自适应映射到 Qt Format_RGBA64 / Format_RGBX64
            q16_rgba = image_codec.DecodeBytesToQImage(b"mock-16bit-rgba")
            self.assertEqual(q16_rgba.format(), QImage.Format_RGBA64)
            c16 = q16_rgba.pixelColor(0, 0)
            self.assertAlmostEqual(c16.redF() * 65535, 60000, delta=2)
            self.assertAlmostEqual(c16.greenF() * 65535, 30000, delta=2)
            self.assertAlmostEqual(c16.blueF() * 65535, 10000, delta=2)
            self.assertAlmostEqual(c16.alphaF() * 65535, 50000, delta=2)

            q16_rgb = image_codec.DecodeBytesToQImage(b"mock-16bit-rgb")
            self.assertEqual(q16_rgb.format(), QImage.Format_RGBX64)
            c16_rgb = q16_rgb.pixelColor(0, 0)
            self.assertAlmostEqual(c16_rgb.redF() * 65535, 60000, delta=2)
            self.assertAlmostEqual(c16_rgb.greenF() * 65535, 30000, delta=2)
            self.assertAlmostEqual(c16_rgb.blueF() * 65535, 10000, delta=2)
            # 确认 auto_qt + bitDepth=0 下每张 16-bit 图均只需单次 decodeRaw 调用
            self.assertEqual(
                sum(1 for d, pf, bd in decode_calls if d == b"mock-16bit-rgba" and pf == "auto_qt" and bd == 0),
                1,
            )
            self.assertEqual(
                sum(1 for d, pf, bd in decode_calls if d == b"mock-16bit-rgb" and pf == "auto_qt" and bd == 0),
                1,
            )

            ok, out = ToolUtil.ConvertPicture(b"mock-avif-image", "gif", isAni=False)
            self.assertTrue(ok)
            self.assertTrue(out.startswith(b"GIF8"))

            # sr-vulkan 返回 unsupported 时回退 Qt
            w_qt, h_qt, mat_qt, ani_qt = ToolUtil.GetPictureSize(png_data)
            self.assertEqual((w_qt, h_qt, mat_qt, ani_qt), (20, 10, "png", False))

            qimg_qt = image_codec.DecodeBytesToQImage(png_data)
            self.assertFalse(qimg_qt.isNull())
            self.assertEqual((qimg_qt.width(), qimg_qt.height()), (20, 10))

            ok_qt, out_qt = ToolUtil.ConvertPicture(png_data, "jpg", isAni=False)
            self.assertTrue(ok_qt)
            self.assertTrue(out_qt.startswith(b"\xff\xd8"))

    def test_extended_format_normalization_and_helpers(self):
        self.assertEqual(image_codec.NormalizeFormat("jpeg"), "jpg")
        self.assertEqual(image_codec.NormalizeFormat("TIF"), "tiff")
        self.assertEqual(image_codec.NormalizeFormat(".j2k"), "jp2")
        self.assertEqual(image_codec.NormalizeFormat(".HEIC"), "heic")

        for ext in (".heic", ".heif", ".tiff", ".tif", ".jp2", ".j2k", ".tga", ".ico", ".cur", ".psd", ".pnm"):
            self.assertIn(ext, ToolUtil.AllUseFormat)

        self.assertEqual(ToolUtil.GetPictureName("demo.HEIC", "png"), "demo.HEIC")
        self.assertEqual(ToolUtil.GetPictureName("demo.TIFF", "png"), "demo.TIFF")
        self.assertEqual(ToolUtil.GetPictureName("demo", "tiff"), "demo.tiff")
        self.assertEqual(ToolUtil._StripKnownPictureExt("a/b/img.HEIC"), "a/b/img")
        self.assertEqual(ToolUtil._StripKnownPictureExt("a/b/img.tiff"), "a/b/img")

        # 魔数嗅探（Qt 兜底后台线程用）
        self.assertEqual(image_codec._DetectFormatByMagic(b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00"), "heif")
        self.assertEqual(image_codec._DetectFormatByMagic(b"\x00\x00\x00\x18ftypmif1\x00\x00\x00\x00mif1heic"), "heif")
        self.assertEqual(image_codec._DetectFormatByMagic(b"\x00\x00\x00\x18ftypavif\x00\x00\x00\x00"), "avif")
        self.assertEqual(image_codec._DetectFormatByMagic(b"II*\x00\x08\x00\x00\x00"), "tiff")
        self.assertEqual(image_codec._DetectFormatByMagic(b"8BPS\x00\x01"), "psd")
        self.assertEqual(image_codec._DetectFormatByMagic(b"\xff\x4f\xff\x51\x00\x00"), "jp2")
        self.assertEqual(image_codec._DetectFormatByMagic(b"P6\n4 4\n255\n"), "pnm")

        fake_heif_sr = SimpleNamespace(
            hasHeifPlugin=lambda: True,
            getHeifVersion=lambda: "1.21.2",
        )
        with patch.object(image_codec, "GetSrModule", return_value=fake_heif_sr):
            self.assertTrue(image_codec.HasSrHeif())
            self.assertEqual(image_codec.GetSrHeifVersion(), "1.21.2")

    def test_read_tool_set_data_shows_format_in_parentheses(self):
        from view.read.read_new_tool import ReadNewTool

        captured = {}
        tool = SimpleNamespace(
            readImg=SimpleNamespace(epsName="", epsId=0),
            slider=SimpleNamespace(value=lambda: 1, maximum=lambda: 10),
            epsLabel2=SimpleNamespace(setText=lambda _t: None),
            resolutionLabel2=SimpleNamespace(setText=lambda _t: None),
            sizeLabel2=SimpleNamespace(setText=lambda t: captured.__setitem__("raw", t)),
            waifu2xRes=SimpleNamespace(setText=lambda _t: None),
            waifu2xSize=SimpleNamespace(setText=lambda t: captured.__setitem__("waifu", t)),
            stateLable2=SimpleNamespace(setText=lambda _t: None),
            waifu2xStatus=SimpleNamespace(setText=lambda _t: None, setStyleSheet=lambda _s: None),
            waifu2xTick=SimpleNamespace(setText=lambda _t: None),
        )

        ReadNewTool.SetData(
            tool,
            pSize=QSize(800, 1200),
            dataLen=2048,
            waifuSize=QSize(1600, 2400),
            waifuDataLen=4096,
            dataFmt="avif",
            waifuFmt="webp",
        )
        self.assertEqual(captured["raw"], "2.0kb (AVIF)")
        self.assertEqual(captured["waifu"], "4.0kb (WEBP)")

        ReadNewTool.SetData(tool, isInit=True)
        self.assertEqual(captured["raw"], "0bytes")
        self.assertEqual(captured["waifu"], "0bytes")


if __name__ == "__main__":
    unittest.main()
