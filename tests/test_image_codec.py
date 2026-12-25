# -*- coding: utf-8 -*-
import io
import os
import sys
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from PIL import Image
from PySide6.QtCore import QSize
from PySide6.QtGui import QMovie
from PySide6.QtWidgets import QApplication, QWidget

from tools import image_codec
from tools.anim_player import CreateAnimPlayer, SrAnimPlayer
from tools.tool import ToolUtil


def _ensure_qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def _make_png_bytes(size=(16, 12), mode="RGB", color=(220, 80, 40)):
    buf = io.BytesIO()
    Image.new(mode, size, color=color).save(buf, format="PNG")
    return buf.getvalue()


def _make_anim_webp_bytes(size=(16, 12), frames=3):
    imgs = [
        Image.new("RGBA", size, color=(255, i * 60 % 255, 40, 255))
        for i in range(frames)
    ]
    buf = io.BytesIO()
    imgs[0].save(
        buf,
        format="WEBP",
        save_all=True,
        append_images=imgs[1:],
        duration=[40] * frames,
        loop=0,
    )
    return buf.getvalue()


class ImageCodecTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = _ensure_qapp()

    def test_pillow_handles_standard_formats_without_sr(self):
        png_data = _make_png_bytes((20, 10))
        with patch.object(image_codec, "GetSrModule", return_value=None):
            w, h, mat, is_ani = ToolUtil.GetPictureSize(png_data)
            self.assertEqual((w, h, mat, is_ani), (20, 10, "png", False))

            qimg = image_codec.DecodeBytesToQImage(png_data)
            self.assertFalse(qimg.isNull())
            self.assertEqual((qimg.width(), qimg.height()), (20, 10))

            ok, gif_bytes = ToolUtil.ConvertPicture(png_data, "gif", isAni=False)
            self.assertTrue(ok)
            self.assertTrue(gif_bytes.startswith(b"GIF8"))

            # 多帧 APNG 统一识别为 "apng"
            apng_buf = io.BytesIO()
            f1 = Image.new("RGBA", (18, 12), (255, 0, 0, 255))
            f2 = Image.new("RGBA", (18, 12), (0, 255, 0, 255))
            f1.save(apng_buf, format="PNG", save_all=True, append_images=[f2], duration=[50, 50], loop=0)
            apng_data = apng_buf.getvalue()
            self.assertEqual(ToolUtil.GetPictureSize(apng_data), (18, 12, "apng", True))
            self.assertEqual(ToolUtil.GetAnimationFormat(apng_data), "APNG")

            self.assertTrue(ToolUtil.IsSrNeedConvertFormat("avif"))

    def test_sr_fallback_when_pillow_cannot_decode_jxl_and_avif(self):
        if not image_codec.HasSrConvert() or not image_codec.HasSrProbe():
            self.skipTest("sr-vulkan 3.2.0 codec API not installed")

        png_data = _make_png_bytes((24, 16), mode="RGBA", color=(30, 140, 210, 200))
        ok_jxl, jxl_bytes = ToolUtil.ConvertPicture(png_data, "jxl", isAni=False)
        self.assertTrue(ok_jxl)
        self.assertTrue(jxl_bytes)

        # 确保探测与解码走 sr-vulkan 兜底成功
        w, h, mat, is_ani = ToolUtil.GetPictureSize(jxl_bytes)
        self.assertEqual((w, h, mat, is_ani), (24, 16, "jxl", False))

        qimg = image_codec.DecodeBytesToQImage(jxl_bytes)
        self.assertFalse(qimg.isNull())
        self.assertEqual((qimg.width(), qimg.height()), (24, 16))

        qpm = image_codec.DecodeBytesToQPixmap(jxl_bytes)
        self.assertFalse(qpm.isNull())
        self.assertEqual((qpm.width(), qpm.height()), (24, 16))

        # JXL -> PNG（走 sr.convert）
        ok_png, png_out = ToolUtil.ConvertPicture(jxl_bytes, "png", isAni=False)
        self.assertTrue(ok_png)
        self.assertTrue(png_out.startswith(b"\x89PNG"))

        # JXL -> GIF（sr.convert 桥接 Pillow GIF）
        ok_gif, gif_out = ToolUtil.ConvertPicture(jxl_bytes, "gif", isAni=False)
        self.assertTrue(ok_gif)
        self.assertTrue(gif_out.startswith(b"GIF8"))

        # 3.2.0 下 AVIF 无需超分前转 PNG
        self.assertFalse(ToolUtil.IsSrNeedConvertFormat("avif"))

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

    def test_sr_animated_jxl_and_avif_probe_and_player(self):
        if not image_codec.HasSrAnimDecoder() or not image_codec.HasSrConvert():
            self.skipTest("sr-vulkan 3.2.0 AnimDecoder/convert not installed")

        anim_webp = _make_anim_webp_bytes((16, 12), frames=3)
        ok_jxl, anim_jxl = ToolUtil.ConvertPicture(anim_webp, "jxl", isAni=True)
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
            self.assertIsNone(CreateAnimPlayer(_make_anim_webp_bytes()))

    def test_mock_sr_fallback_when_pillow_fails(self):
        fake_sr = SimpleNamespace(
            HAS_AVIF_ENCODE=True,
            probe=lambda data: {
                "format": "avif",
                "width": 32,
                "height": 20,
                "isAnimated": False,
                "errorCode": "ok",
            },
            decodeRaw=lambda data, maxWidth=0, maxHeight=0, pixelFormat="auto_bgra": {
                "data": b"\x00\x80\xff\xff" * (32 * 20),
                "width": 32,
                "height": 20,
                "channels": 4,
                "pixelFormat": "bgra",
                "errorCode": "ok",
            },
            convert=lambda data, format="": {
                "data": _make_png_bytes((32, 20)),
                "format": format,
                "errorCode": "ok",
            },
        )
        with patch.object(image_codec, "GetSrModule", return_value=fake_sr):
            w, h, mat, is_ani = ToolUtil.GetPictureSize(b"not-a-pillow-image")
            self.assertEqual((w, h, mat, is_ani), (32, 20, "avif", False))

            qimg = image_codec.DecodeBytesToQImage(b"not-a-pillow-image")
            self.assertFalse(qimg.isNull())
            self.assertEqual((qimg.width(), qimg.height()), (32, 20))

            ok, out = ToolUtil.ConvertPicture(b"not-a-pillow-image", "png", isAni=False)
            self.assertTrue(ok)
            self.assertTrue(out.startswith(b"\x89PNG"))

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
