# -*- coding: utf-8 -*-
import base64
import os
import struct
import tempfile
import time
import unittest
import zipfile
import zlib
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import PropertyMock, patch

from PySide6.QtCore import QMarginsF, QSize, QSizeF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QMovie, QPageSize, QPainter, QPdfWriter
from PySide6.QtWidgets import QWidget

from tests._helpers import ROOT, SettingsGuardMixin, ensure_qapp, make_png_bytes
from config.setting import Setting
from qt_owner import QtOwner
from task.qt_task import QtTaskQObject, TaskBase
from task.task_cache import TaskCache
from task.task_local import LocalData, QLocalTask, TaskLocal
from task.task_upload import QtUpTask, TaskUpload
from task.upload_local import LocalClient
from tools import image_codec
from tools.anim_player import CreateAnimPlayer, SrAnimPlayer
from tools.pdf_util import IsPdfFile, MakePdfFromDir, PdfDocumentReader
from tools.status import Status
from tools.str import Str
from tools.tool import ToolUtil
from view.download.download_format_widget import DownloadFormatWidget
from view.download.download_item import DownloadEpsItem, DownloadItem
from view.nas.nas_add_view import NasAddView
from view.nas.nas_db import NasDb
from view.nas.nas_item import NasInfoItem, NasUploadItem
from view.read.read_new_tool import ReadNewTool
from view.tool.local_read_db import LocalReadDb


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


def _make_16bit_png(size=(8, 6), color=(60000, 30000, 10000, 50000)):
    w, h = size
    color_type = 6 if len(color) == 4 else 2

    def _chunk(tag: bytes, payload: bytes) -> bytes:
        return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", w, h, 16, color_type, 0, 0, 0)
    raw = b"".join(b"\x00" + struct.pack(">" + "H" * len(color), *color) * w for _ in range(h))
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", zlib.compress(raw)) + _chunk(b"IEND", b"")


def _make_task_local():
    mgr = object.__new__(TaskLocal)
    TaskBase.__init__(mgr)
    mgr.taskObj = QtTaskQObject()
    mgr.cacheBookZip = mgr.cacheBookPdf = None
    mgr.cacheBookId = mgr.cachePdfBookId = ""
    return mgr


class ImageCodecTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = ensure_qapp()

    def test_qt_fallback_and_mock_sr_primary_with_16bit_mapping(self):
        png_data = make_png_bytes((20, 10))
        with patch.object(image_codec, "GetSrModule", return_value=None):
            self.assertEqual(ToolUtil.GetPictureSize(png_data), (20, 10, "png", False))
            self.assertEqual((image_codec.DecodeBytesToQImage(png_data).width(), image_codec.DecodeBytesToQPixmap(png_data).height()), (20, 10))
            ok_jpg, jpg = ToolUtil.ConvertPicture(png_data, "jpg", isAni=False)
            self.assertTrue(ok_jpg and jpg.startswith(b"\xff\xd8"))
            self.assertFalse(ToolUtil.IsSrNeedConvertFormat("avif"))

        with patch("tools.anim_player.GetSrModule", return_value=None):
            self.assertIsNone(CreateAnimPlayer(_ANIM_WEBP_BYTES))

        # Mock sr primary path + 16-bit RGBA64/RGBX64 + fallback to Qt on unsupported
        def _fake_decode(data, maxWidth=0, maxHeight=0, pixelFormat="auto_qt", bitDepth=0):
            if data == png_data:
                return {"data": None, "width": 0, "height": 0, "channels": 0, "outBitDepth": 0, "errorCode": "unsupported"}
            if data == b"16-rgba":
                return {
                    "data": struct.pack("<HHHH", 60000, 30000, 10000, 50000) * 8,
                    "width": 4, "height": 2, "channels": 4, "pixelFormat": "rgba",
                    "bitDepth": 16, "outBitDepth": 16, "hasAlpha": True, "errorCode": "ok",
                }
            return {
                "data": b"\x00\x80\xff\xff" * (32 * 20),
                "width": 32, "height": 20, "channels": 4, "pixelFormat": "bgra",
                "bitDepth": 8, "outBitDepth": 8, "hasAlpha": True, "errorCode": "ok",
            }

        fake_sr = SimpleNamespace(
            HAS_AVIF_ENCODE=True,
            probe=lambda d: {"format": "", "width": 0, "height": 0, "isAnimated": False, "errorCode": "unsupported"} if d == png_data else {"format": "avif", "width": 32, "height": 20, "isAnimated": False, "errorCode": "ok"},
            decodeRaw=_fake_decode,
            convert=lambda d, format="": {"data": None, "errorCode": "unsupported"} if d == png_data else {"data": b"GIF89a-mock", "format": format, "errorCode": "ok"},
        )
        with patch.object(image_codec, "GetSrModule", return_value=fake_sr):
            self.assertEqual(ToolUtil.GetPictureSize(b"avif"), (32, 20, "avif", False))
            self.assertEqual(image_codec.DecodeBytesToQImage(b"16-rgba").format(), QImage.Format_RGBA64)
            self.assertTrue(ToolUtil.ConvertPicture(b"avif", "gif", isAni=False)[1].startswith(b"GIF8"))
            self.assertEqual(ToolUtil.GetPictureSize(png_data), (20, 10, "png", False))
            self.assertTrue(ToolUtil.ConvertPicture(png_data, "jpg", isAni=False)[0])

    def test_sr_native_formats_and_anim_player_if_installed(self):
        if not (image_codec.HasSrConvert() and image_codec.HasSrProbe()):
            self.skipTest("sr-vulkan 3.3.0+ codec API not installed")

        png_data = make_png_bytes((24, 16), color=(30, 140, 210, 200))
        self.assertEqual(ToolUtil.GetPictureSize(_APNG_BYTES), (18, 12, "apng", True))

        for fmt in ("gif", "jxl", "tiff"):
            ok, out = ToolUtil.ConvertPicture(png_data, fmt, isAni=False)
            self.assertTrue(ok, f"convert -> {fmt} failed")
            self.assertEqual(ToolUtil.GetPictureSize(out), (24, 16, fmt, False))

        # 16-bit PNG adaptive decode
        q16 = image_codec.DecodeBytesToQImage(_make_16bit_png())
        self.assertEqual(q16.format(), QImage.Format_RGBA64)

        if image_codec.HasSrAnimDecoder():
            ok_jxl, anim_jxl = ToolUtil.ConvertPicture(_ANIM_WEBP_BYTES, "jxl", isAni=True)
            self.assertTrue(ok_jxl)
            host = QWidget()
            self.addCleanup(host.deleteLater)
            player = CreateAnimPlayer(anim_jxl, parent=host, target_size=QSize(16, 12))
            self.assertIsInstance(player, SrAnimPlayer)
            frames = []
            player.frameChanged.connect(frames.append)
            player.start()
            deadline = time.monotonic() + 1.5
            while len(frames) < 1 and time.monotonic() < deadline:
                self.app.processEvents()
                time.sleep(0.01)
            self.assertGreaterEqual(len(frames), 1)
            player.setPaused(True)
            self.assertEqual(player.state(), QMovie.Paused)
            player.stop()
            player.close()

    def test_format_normalization_magic_and_read_tool_display(self):
        self.assertEqual(image_codec.NormalizeFormat("jpeg"), "jpg")
        self.assertEqual(image_codec.NormalizeFormat("TIF"), "tiff")
        self.assertEqual(image_codec.NormalizeFormat(".HEIC"), "heic")
        self.assertEqual(ToolUtil.GetPictureName("demo", "tiff"), "demo.tiff")
        self.assertEqual(ToolUtil._StripKnownPictureExt("a/b/img.HEIC"), "a/b/img")
        self.assertEqual(image_codec._DetectFormatByMagic(b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00"), "heif")
        self.assertEqual(image_codec._DetectFormatByMagic(b"\x00\x00\x00\x18ftypavif\x00\x00\x00\x00"), "avif")
        self.assertEqual(image_codec._DetectFormatByMagic(b"II*\x00\x08\x00\x00\x00"), "tiff")

        captured = {}
        noop = SimpleNamespace(setText=lambda _t: None, setStyleSheet=lambda _s: None)
        tool = SimpleNamespace(
            readImg=SimpleNamespace(epsName="", epsId=0),
            slider=SimpleNamespace(value=lambda: 1, maximum=lambda: 10),
            epsLabel2=noop, resolutionLabel2=noop, waifu2xRes=noop, stateLable2=noop, waifu2xStatus=noop, waifu2xTick=noop,
            sizeLabel2=SimpleNamespace(setText=lambda t: captured.__setitem__("raw", t)),
            waifu2xSize=SimpleNamespace(setText=lambda t: captured.__setitem__("waifu", t)),
        )
        ReadNewTool.SetData(tool, pSize=QSize(800, 1200), dataLen=2048, waifuSize=QSize(1600, 2400), waifuDataLen=4096, dataFmt="avif", waifuFmt="webp")
        self.assertEqual((captured["raw"], captured["waifu"]), ("2.0kb (AVIF)", "4.0kb (WEBP)"))


class PdfSupportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = ensure_qapp()

    def setUp(self):
        p = patch("tools.log.Log.Error")
        p.start()
        self.addCleanup(p.stop)

    def test_nas_pdf_option_db_ui_and_destination(self):
        info = NasInfoItem()
        info.nasId, info.title, info.type, info.path, info.compress_index, info.dir_index = 2001, "PDF备份", 2, "/tmp/backup", 2, 1
        self.assertTrue(info.isPdf)
        self.assertEqual(info.GetCompressName(), "pdf")

        view = NasAddView(None, 2001)
        self.addCleanup(view.deleteLater)
        view.Init(info)
        self.assertTrue(view.compress3Radio.isChecked())
        self.assertTrue(view.GetNasInfo().isPdf)

        with tempfile.TemporaryDirectory() as tmp:
            db = NasDb(os.path.join(tmp, "nas.db"))
            try:
                db.AddNasDB(info)
                self.assertTrue(db.LoadNasInfo()[2001].isPdf)
            finally:
                db.Close()

            dl = DownloadItem()
            dl.bookId, dl.title, dl.savePath, dl.epsIds = "b1", "测试漫画", tmp, [0]
            eps = DownloadEpsItem()
            eps.epsId, eps.epsTitle, eps.picCnt, eps.curPreDownloadIndex, eps.isDownload = 0, "第一话", 1, 1, True
            dl.epsInfo[0] = eps
            fake_owner = SimpleNamespace(nasView=SimpleNamespace(nasDict={2001: info}), downloadView=SimpleNamespace(downloadDict={"b1": dl}))
            up = NasUploadItem()
            up.nasId, up.bookId, up.curPreUpIndex = 2001, "b1", 0
            with patch.object(QtOwner, "owner", new_callable=PropertyMock, return_value=fake_owner), \
                 patch.object(dl, "IsEpsComplete", return_value=True), patch.object(dl, "IsSpaceEps", return_value=False):
                self.assertFalse(up.IsNeedGetXml())
                st, params = up.GetNextParams()
                self.assertEqual(st, Str.CvUpload)
                self.assertTrue(params[2].endswith(".pdf"))

    def test_make_pdf_order_lossless_jpg_alpha_white_bg_and_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(MakePdfFromDir(os.path.join(tmp, "missing"), os.path.join(tmp, "x.pdf")), Str.FileError)
            empty = os.path.join(tmp, "empty")
            os.makedirs(empty)
            self.assertEqual(MakePdfFromDir(empty, os.path.join(tmp, "x.pdf")), Str.NotPictureFile)

            src = os.path.join(tmp, "ch1")
            os.makedirs(src)
            for name, color, fmt in (("1.jpg", QColor(0, 220, 0), "JPG"), ("2.jpg", QColor(220, 0, 0), "JPG")):
                img = QImage(300, 450, QImage.Format.Format_RGB32)
                img.fill(color)
                img.save(os.path.join(src, name), fmt, 90)
            alpha_img = QImage(300, 400, QImage.Format.Format_ARGB32)
            alpha_img.fill(QColor(0, 0, 0, 0))
            p = QPainter(alpha_img)
            p.fillRect(100, 100, 100, 100, QColor(0, 0, 220, 255))
            p.end()
            alpha_img.save(os.path.join(src, "10.png"), "PNG")

            raw_jpg1 = Path(src, "1.jpg").read_bytes()
            out_pdf = os.path.join(tmp, "out", "漫画.pdf")
            task = QtUpTask(1)
            task.srcDir, task.desFile, task.nasInfo = src, out_pdf, NasInfoItem()
            task.nasInfo.compress_index = 2
            self.assertEqual(object.__new__(TaskUpload).MakeZip(task), Str.Ok)
            self.assertTrue(IsPdfFile(out_pdf))
            self.assertIn(raw_jpg1, Path(out_pdf).read_bytes())

            st, reader = PdfDocumentReader.Open(out_pdf)
            self.assertEqual((st, reader.pageCount), (Str.Ok, 3))
            try:
                imgs = [QImage.fromData(reader.RenderPageToBytes(i, isCover=False)) for i in range(3)]
            finally:
                reader.Close()
            self.assertGreater(imgs[0].pixelColor(imgs[0].width() // 2, imgs[0].height() // 2).green(), 180)
            self.assertGreater(imgs[1].pixelColor(imgs[1].width() // 2, imgs[1].height() // 2).red(), 180)
            self.assertGreater(imgs[2].pixelColor(5, 5).red(), 230)  # transparent -> white

            # LocalClient upload removes temp file
            remote = os.path.join(tmp, "nas_dest")
            client = LocalClient()
            ni = NasInfoItem()
            ni.type, ni.path = 2, remote
            client.Init(ni)
            self.assertEqual(client.Upload(out_pdf, remote), Str.Ok)
            self.assertFalse(os.path.exists(out_pdf))
            self.assertTrue(os.path.isfile(os.path.join(remote, "漫画.pdf")))

    def test_local_comic_pdf_parse_render_recursion_and_vector_white_bg(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "src")
            os.makedirs(src)
            for idx, c in enumerate((QColor(40, 140, 220), QColor(220, 140, 40)), 1):
                img = QImage(1000, 1500, QImage.Format.Format_RGB32)
                img.fill(c)
                img.save(os.path.join(src, f"0{idx}.jpg"), "JPG", 85)

            series = os.path.join(tmp, "合集")
            os.makedirs(series)
            pdf1 = os.path.join(series, "第1话.pdf")
            zip2 = os.path.join(series, "第2话.cbz")
            self.assertEqual(MakePdfFromDir(src, pdf1, title="测试PDF"), Str.Ok)
            with zipfile.ZipFile(zip2, "w") as zf:
                zf.write(os.path.join(src, "01.jpg"), arcname="01.jpg")

            mgr = _make_task_local()
            self.addCleanup(mgr._CloseBookHandles)
            st, book = mgr.ParseBookInfoByFile(pdf1)
            self.assertEqual((st, book.isPdfFile, book.picCnt), (Status.Ok, True, 2))

            # Cover vs page0 rendering & file handle release
            t_cov = QLocalTask(1)
            t_cov.bookId, t_cov.isZip, t_cov.path, t_cov.index, t_cov.fileName = book.id, True, book.file, -1, book.cover
            self.assertLessEqual(QImage.fromData(mgr.GetBookPicture(t_cov)[1]).width(), 480)
            self.assertIsNone(mgr.cacheBookPdf)

            t_p0 = QLocalTask(2)
            t_p0.bookId, t_p0.isZip, t_p0.path, t_p0.index, t_p0.fileName = book.id, True, book.file, 0, book.pic[0]
            self.assertGreaterEqual(QImage.fromData(mgr.GetBookPicture(t_p0)[1]).width(), 900)

            db = LocalReadDb(os.path.join(tmp, "local_read.db"))
            try:
                db.AddLoadLocalBook(book)
                self.assertTrue(db.LoadLocalBook()[book.id].isPdfFile)
            finally:
                db.Close()

            st_rec, multi = mgr.ParseBookInfoByDirRecursion(series)
            self.assertEqual((st_rec, len(multi.eps), [e.isPdfFile for e in multi.eps]), (Status.Ok, 2, [True, False]))
            mgr._CloseBookHandles()
            TaskCache().ClearMemData(book.id)

            # Vector PDF with transparent background renders white
            vec_pdf = os.path.join(tmp, "vec.pdf")
            writer = QPdfWriter(vec_pdf)
            writer.setPageSize(QPageSize(QSizeF(595, 842), QPageSize.Unit.Point))
            writer.setPageMargins(QMarginsF(0, 0, 0, 0))
            p = QPainter(writer)
            p.fillRect(200, 200, 100, 100, QColor(200, 20, 20))
            p.end()
            del writer
            st_v, r_v = PdfDocumentReader.Open(vec_pdf)
            try:
                v_img = QImage.fromData(r_v.RenderPageToBytes(0, isCover=False))
            finally:
                r_v.Close()
            self.assertEqual(st_v, Str.Ok)
            self.assertGreater(v_img.pixelColor(5, 5).red(), 240)


class DownloadFormatRuleTests(SettingsGuardMixin, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = ensure_qapp(reload_str=True)

    def setUp(self):
        super().setUp()
        self.owner = QtOwner()
        self._orig = (
            dict(self.owner.allFmtRule), dict(self.owner.downFmtRule),
            dict(self.owner.convertFmtRule), dict(self.owner.aniFmtRule),
            self.owner._downFmtLoaded, self.owner._convertFmtLoaded, self.owner._aniFmtLoaded,
        )
        self.addCleanup(self._restore_owner)
        self.parent = QWidget()
        self.addCleanup(self.parent.deleteLater)

    def _restore_owner(self):
        (
            self.owner.allFmtRule, self.owner.downFmtRule, self.owner.convertFmtRule, self.owner.aniFmtRule,
            self.owner._downFmtLoaded, self.owner._convertFmtLoaded, self.owner._aniFmtLoaded,
        ) = self._orig

    def _apply_rules(self, raw: str):
        Setting.DownloadConvertFmt._value = Setting.DownloadConvertFmt.setV = raw
        self.owner.UpdateAllFmtRules()

    def test_rule_priority_isolation_and_legacy_fallback(self):
        self._apply_rules(Setting.DownloadConvertFmt.defaultV)
        self.assertEqual(self.owner.GetDownFmtRule("gif", isAni=True), "webp")
        self.assertEqual(self.owner.GetDownFmtRule("png", isAni=False), "png")

        # Order-independent static priority & animation isolation
        self._apply_rules("1,*,webp:0,*,jpg:2,png,jxl:0,png,webp:3,gif,webp")
        self.assertEqual(self.owner.GetDownFmtRule("jpeg", isAni=False), "webp")
        self.assertEqual(self.owner.GetConvertFmtRule("png", isAni=False), "jxl")
        self.assertEqual(self.owner.GetDownFmtRule("apng", isAni=True), "apng")

        # Legacy exact fallback without wildcard pollution
        self._apply_rules("0,*,webp:0,gif,webp")
        self.assertEqual((self.owner.GetDownFmtRule("gif", isAni=True), self.owner.GetDownFmtRule("apng", isAni=True)), ("webp", "apng"))
        self._apply_rules("0,gif,jpg")
        self.assertEqual(self.owner.GetDownFmtRule("gif", isAni=True), "gif")

    def test_save_download_and_convert_picture_respect_rules(self):
        self._apply_rules("0,*,jpg:3,gif,webp")
        with tempfile.TemporaryDirectory() as tmp:
            calls = []
            with patch.object(ToolUtil, "ConvertPicture", side_effect=lambda d, fmt, isAni=False: (calls.append((fmt, isAni)) or True, b"ok")):
                ToolUtil.SaveDownloadPicture(b"GIF89a", os.path.join(tmp, "1"), "gif", isAni=True)
                self.assertEqual(calls[-1], ("webp", True))
                ToolUtil.SaveDownloadPicture(b"PNG", os.path.join(tmp, "2"), "png", isAni=False)
                self.assertEqual(calls[-1], ("jpg", False))
                ToolUtil.SaveConvertPicture(b"GIF89a", os.path.join(tmp, "3"), "gif", isAni=True, rawFormat="gif")
                self.assertEqual(calls[-1], ("webp", True))
                before = len(calls)
                ToolUtil.SaveDownloadPicture(b"JPG", os.path.join(tmp, "4"), "jpeg", isAni=False)
                self.assertEqual(len(calls), before)

    def test_format_dialog_validation_legacy_and_layout(self):
        with patch.object(QtOwner, "ShowMsg") as mock_msg:
            self._apply_rules(Setting.DownloadConvertFmt.defaultV)
            dlg = DownloadFormatWidget(self.parent)
            self.addCleanup(dlg.deleteLater)
            self.assertEqual(dlg.tableWidget.rowCount(), 1)
            type_box, src_box, dst_box = (dlg._GetCellControl(0, i) for i in range(3))
            self.assertNotIn("jpg", [dst_box.itemData(i) for i in range(dst_box.count())])

            type_box.setCurrentIndex(type_box.findData(QtOwner.FMT_TYPE_DOWNLOAD))
            src_box.setCurrentIndex(src_box.findData("webp"))
            dst_box.setCurrentIndex(dst_box.findData("webp"))
            Setting.DownloadConvertFmt._value = "sentinel"
            dlg.Save()
            self.assertEqual(Setting.DownloadConvertFmt.value, "sentinel")
            self.assertTrue(mock_msg.called)

            dlg.ResetToDefault()
            dlg.Save()
            self.assertEqual(Setting.DownloadConvertFmt.value, "3,gif,webp")

        self._apply_rules("1,bmp,tiff")
        dlg2 = DownloadFormatWidget(self.parent)
        self.addCleanup(dlg2.deleteLater)
        self.assertIn("旧", dlg2._GetCellControl(0, 1).currentText())

        orig_qss, orig_font = self.app.styleSheet(), self.app.font()
        self.addCleanup(self.app.setStyleSheet, orig_qss)
        self.addCleanup(self.app.setFont, orig_font)
        big_font = QFont(orig_font)
        big_font.setPointSize(14)
        self.app.setFont(big_font)
        self.app.setStyleSheet((ROOT / "res" / "theme" / "light_pink.qss").read_text(encoding="utf-8"))
        dlg2.show()
        self.app.processEvents()
        del_btn = dlg2._GetCellControl(0, 3)
        self.assertGreaterEqual(dlg2.tableWidget.rowHeight(0), del_btn.sizeHint().height() + 10)
        self.assertEqual(dlg2._GetCellControl(0, 0).view().textElideMode(), Qt.TextElideMode.ElideNone)


if __name__ == "__main__":
    unittest.main()
