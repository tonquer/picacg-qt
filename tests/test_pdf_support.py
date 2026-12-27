import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, PropertyMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from PySide6.QtCore import QMarginsF, QSizeF
from PySide6.QtGui import QColor, QImage, QPageSize, QPainter, QPdfWriter
from PySide6.QtWidgets import QApplication

from qt_owner import QtOwner
from server.state_db import StateDbWorker
from task.qt_task import QtTaskQObject, TaskBase
from task.task_cache import TaskCache
from task.task_local import LocalData, QLocalTask, TaskLocal
from task.task_upload import QtUpTask, TaskUpload
from task.upload_local import LocalClient
from tools.pdf_util import IsPdfFile, MakePdfFromDir, PdfDocumentReader
from tools.status import Status
from tools.str import Str
from view.download.download_item import DownloadEpsItem, DownloadItem
from view.nas.nas_add_view import NasAddView
from view.nas.nas_db import NasDb
from view.nas.nas_item import NasInfoItem, NasUploadItem
from view.tool.local_read_db import LocalReadDb


def _make_solid_image(width, height, color, fmt=QImage.Format.Format_RGB32):
    img = QImage(width, height, fmt)
    img.fill(color)
    return img


def _save_image(path, img, fmt, quality=-1):
    ok = img.save(path, fmt, quality)
    assert ok, f"Failed to save {path}"


def _make_task_local():
    manager = object.__new__(TaskLocal)
    TaskBase.__init__(manager)
    manager.taskObj = QtTaskQObject()
    manager.cacheBookZip = None
    manager.cacheBookId = ""
    manager.cacheBookPdf = None
    manager.cachePdfBookId = ""
    return manager


class PdfSupportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.log_patch = patch("tools.log.Log.Error")
        self.log_patch.start()
        self.addCleanup(self.log_patch.stop)

    def test_nas_info_and_db_pdf_compress_option(self):
        info = NasInfoItem()
        info.nasId = 2001
        info.title = "PDF备份"
        info.type = 2
        info.path = "/tmp/backup"
        info.compress_index = 2

        self.assertTrue(info.isPdf)
        self.assertFalse(info.isCbz)
        self.assertEqual("pdf", info.GetCompressName())

        with tempfile.TemporaryDirectory() as tmp:
            db = NasDb(os.path.join(tmp, "nas.db"))
            try:
                db.AddNasDB(info)
                loaded = db.LoadNasInfo()
                self.assertIn(2001, loaded)
                self.assertEqual(2, loaded[2001].compress_index)
                self.assertTrue(loaded[2001].isPdf)
                self.assertEqual("pdf", loaded[2001].GetCompressName())
            finally:
                db.Close()

    def test_nas_add_view_pdf_radio(self):
        view = NasAddView(None, 3001)
        self.addCleanup(view.deleteLater)
        self.assertTrue(hasattr(view, "compress3Radio"))

        info = NasInfoItem()
        info.nasId = 3001
        info.title = "本地PDF"
        info.type = 2
        info.path = "/tmp/pdf_out"
        info.compress_index = 2
        info.dir_index = 1

        view.Init(info)
        self.assertTrue(view.compress3Radio.isChecked())
        self.assertTrue(view.dir2Radio.isChecked())

        saved = view.GetNasInfo()
        self.assertIsNotNone(saved)
        self.assertEqual(2, saved.compress_index)
        self.assertTrue(saved.isPdf)

    def test_nas_upload_item_generates_pdf_destination(self):
        with tempfile.TemporaryDirectory() as tmp:
            nasInfo = NasInfoItem()
            nasInfo.nasId = 1001
            nasInfo.title = "local_pdf"
            nasInfo.type = 2
            nasInfo.path = tmp
            nasInfo.compress_index = 2

            dlItem = DownloadItem()
            dlItem.bookId = "b1"
            dlItem.title = "测试漫画"
            dlItem.savePath = tmp
            dlItem.epsIds = [0, 1]
            eps0 = DownloadEpsItem()
            eps0.epsId = 0
            eps0.epsTitle = "第一话"
            eps0.picCnt = 1
            eps0.curPreDownloadIndex = 1
            eps0.isDownload = True
            dlItem.epsInfo[0] = eps0

            fakeOwner = SimpleNamespace(
                nasView=SimpleNamespace(nasDict={1001: nasInfo}),
                downloadView=SimpleNamespace(downloadDict={"b1": dlItem}),
            )
            uploadItem = NasUploadItem()
            uploadItem.nasId = 1001
            uploadItem.bookId = "b1"
            uploadItem.curPreUpIndex = 0

            with patch.object(QtOwner, "owner", new_callable=PropertyMock, return_value=fakeOwner), patch.object(
                dlItem, "IsEpsComplete", return_value=True
            ), patch.object(dlItem, "IsSpaceEps", return_value=False):
                self.assertTrue(uploadItem.isPdf)
                self.assertFalse(uploadItem.isCbz)
                self.assertFalse(uploadItem.IsNeedGetXml())

                for dirIdx in (0, 1, 2):
                    nasInfo.dir_index = dirIdx
                    st, params = uploadItem.GetNextParams()
                    self.assertEqual(Str.CvUpload, st)
                    _, _, desFile, _ = params
                    self.assertTrue(desFile.endswith(".pdf"), f"dir_index={dirIdx}: {desFile}")

    def test_make_pdf_from_dir_order_lossless_jpg_alpha_png_and_upload(self):
        with tempfile.TemporaryDirectory() as tmp:
            src_dir = os.path.join(tmp, "ch1")
            os.makedirs(src_dir)

            # 2.jpg (red), 10.png (transparent + blue center), 1.jpg (green)
            # Natural sort order must be: 1.jpg -> 2.jpg -> 10.png
            p1 = os.path.join(src_dir, "1.jpg")
            p2 = os.path.join(src_dir, "2.jpg")
            p10 = os.path.join(src_dir, "10.png")
            _save_image(p1, _make_solid_image(300, 450, QColor(0, 220, 0)), "JPG", 90)
            _save_image(p2, _make_solid_image(320, 480, QColor(220, 0, 0)), "JPG", 90)
            alpha_img = QImage(300, 400, QImage.Format.Format_ARGB32)
            alpha_img.fill(QColor(0, 0, 0, 0))
            painter = QPainter(alpha_img)
            painter.fillRect(100, 100, 100, 100, QColor(0, 0, 220, 255))
            painter.end()
            _save_image(p10, alpha_img, "PNG")

            # Ignored non-image files
            with open(os.path.join(src_dir, "note.txt"), "w", encoding="utf-8") as f:
                f.write("ignored")
            with open(os.path.join(src_dir, "Thumbs.db"), "wb") as f:
                f.write(b"junk")

            with open(p1, "rb") as f:
                raw_jpg_1 = f.read()

            out_pdf = os.path.join(tmp, "out", "漫画_第一话.pdf")
            task = QtUpTask(1)
            task.srcDir = src_dir
            task.desFile = out_pdf
            task.nasInfo = NasInfoItem()
            task.nasInfo.compress_index = 2

            uploader = object.__new__(TaskUpload)
            st = uploader.MakeZip(task)
            self.assertEqual(Str.Ok, st)
            self.assertTrue(os.path.isfile(out_pdf))
            self.assertTrue(IsPdfFile(out_pdf))

            # Lossless raw JPEG passthrough check
            with open(out_pdf, "rb") as f:
                pdf_bytes = f.read()
            self.assertIn(raw_jpg_1, pdf_bytes)

            # Verify page count, page order, and alpha compositing onto white
            st, reader = PdfDocumentReader.Open(out_pdf)
            self.assertEqual(Str.Ok, st)
            self.assertEqual(3, reader.pageCount)
            try:
                img0 = QImage.fromData(reader.RenderPageToBytes(0, isCover=False))
                img1 = QImage.fromData(reader.RenderPageToBytes(1, isCover=False))
                img2 = QImage.fromData(reader.RenderPageToBytes(2, isCover=False))
            finally:
                reader.Close()

            self.assertFalse(img0.isNull())
            self.assertFalse(img1.isNull())
            self.assertFalse(img2.isNull())
            # Page 0: green
            c0 = img0.pixelColor(img0.width() // 2, img0.height() // 2)
            self.assertGreater(c0.green(), 180)
            self.assertLess(c0.red(), 50)
            # Page 1: red
            c1 = img1.pixelColor(img1.width() // 2, img1.height() // 2)
            self.assertGreater(c1.red(), 180)
            self.assertLess(c1.green(), 50)
            # Page 2: transparent corner composited to white, center blue
            c2_corner = img2.pixelColor(5, 5)
            self.assertGreater(c2_corner.red(), 230)
            self.assertGreater(c2_corner.green(), 230)
            self.assertGreater(c2_corner.blue(), 230)
            c2_center = img2.pixelColor(img2.width() // 2, img2.height() // 2)
            self.assertGreater(c2_center.blue(), 180)

            # Verify LocalClient uploads the PDF and removes temp cache
            remote_dir = os.path.join(tmp, "nas_dest")
            nasInfo = NasInfoItem()
            nasInfo.type = 2
            nasInfo.path = remote_dir
            client = LocalClient()
            client.Init(nasInfo)
            self.assertEqual(Str.Ok, client.Upload(out_pdf, remote_dir))
            self.assertFalse(os.path.exists(out_pdf))
            self.assertTrue(os.path.isfile(os.path.join(remote_dir, "漫画_第一话.pdf")))

    def test_make_pdf_error_cases(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_pdf = os.path.join(tmp, "empty.pdf")
            self.assertEqual(Str.FileError, MakePdfFromDir(os.path.join(tmp, "missing"), out_pdf))
            empty_dir = os.path.join(tmp, "empty_dir")
            os.makedirs(empty_dir)
            self.assertEqual(Str.NotPictureFile, MakePdfFromDir(empty_dir, out_pdf))
            self.assertFalse(os.path.exists(out_pdf))

    def test_local_comic_pdf_parse_render_cache_and_db(self):
        with tempfile.TemporaryDirectory() as tmp:
            src_dir = os.path.join(tmp, "src")
            os.makedirs(src_dir)
            _save_image(os.path.join(src_dir, "01.jpg"), _make_solid_image(1200, 1800, QColor(40, 140, 220)), "JPG", 90)
            _save_image(os.path.join(src_dir, "02.jpg"), _make_solid_image(1200, 1800, QColor(220, 140, 40)), "JPG", 90)

            pdf_path = os.path.join(tmp, "本地测试漫画.pdf")
            self.assertEqual(Str.Ok, MakePdfFromDir(src_dir, pdf_path, title="本地测试漫画", author="作者A"))

            manager = _make_task_local()
            self.addCleanup(manager._CloseBookHandles)

            st, book = manager.ParseBookInfoByFile(pdf_path)
            self.assertEqual(Status.Ok, st)
            self.assertIsInstance(book, LocalData)
            self.assertEqual("本地测试漫画", book.title)
            self.assertTrue(book.isZipFile)
            self.assertTrue(book.isPdfFile)
            self.assertEqual(2, book.picCnt)
            self.assertEqual(["0", "1"], book.pic)
            self.assertEqual("0", book.cover)

            # Cover load vs full reading page load must not collide in TaskCache
            cover_task = QLocalTask(1)
            cover_task.bookId = book.id
            cover_task.isZip = book.isZipFile
            cover_task.path = book.file
            cover_task.index = -1
            cover_task.fileName = book.cover

            st_cov, cov_bytes = manager.GetBookPicture(cover_task)
            self.assertEqual(Status.Ok, st_cov)
            cov_img = QImage.fromData(cov_bytes)
            self.assertFalse(cov_img.isNull())
            self.assertLessEqual(cov_img.width(), 480)
            self.assertLessEqual(cov_img.height(), 720)
            # Cover load should not retain open pdf handle
            self.assertIsNone(manager.cacheBookPdf)

            page0_task = QLocalTask(2)
            page0_task.bookId = book.id
            page0_task.isZip = book.isZipFile
            page0_task.path = book.file
            page0_task.index = 0
            page0_task.fileName = book.pic[0]

            st_p0, p0_bytes = manager.GetBookPicture(page0_task)
            self.assertEqual(Status.Ok, st_p0)
            p0_img = QImage.fromData(p0_bytes)
            self.assertFalse(p0_img.isNull())
            self.assertGreaterEqual(p0_img.width(), 1000)
            self.assertIsNotNone(manager.cacheBookPdf)

            # Save & reload via LocalReadDb
            db = LocalReadDb(os.path.join(tmp, "local_read.db"))
            try:
                db.AddLoadLocalBook(book)
                books = db.LoadLocalBook()
                self.assertIn(book.id, books)
                reloaded = books[book.id]
                self.assertTrue(reloaded.isZipFile)
                self.assertTrue(reloaded.isPdfFile)
                self.assertEqual("0", reloaded.cover)
                self.assertEqual(2, reloaded.picCnt)
            finally:
                db.Close()

            # Close handles and confirm Windows file lock is fully released
            manager._CloseBookHandles()
            TaskCache().ClearMemData(book.id)
            os.remove(pdf_path)
            self.assertFalse(os.path.exists(pdf_path))

    def test_local_comic_recursion_and_drag_drop_with_pdfs(self):
        with tempfile.TemporaryDirectory() as tmp:
            img_dir = os.path.join(tmp, "imgs")
            os.makedirs(img_dir)
            _save_image(os.path.join(img_dir, "1.jpg"), _make_solid_image(400, 600, QColor(100, 150, 200)), "JPG", 85)

            series_dir = os.path.join(tmp, "我的漫画合集")
            os.makedirs(series_dir)
            pdf1 = os.path.join(series_dir, "第1话.pdf")
            pdf2 = os.path.join(series_dir, "第2话.pdf")
            zip3 = os.path.join(series_dir, "第3话.cbz")
            self.assertEqual(Str.Ok, MakePdfFromDir(img_dir, pdf1))
            self.assertEqual(Str.Ok, MakePdfFromDir(img_dir, pdf2))
            with zipfile.ZipFile(zip3, "w") as zf:
                zf.write(os.path.join(img_dir, "1.jpg"), arcname="1.jpg")

            manager = _make_task_local()
            st, multi_book = manager.ParseBookInfoByDirRecursion(series_dir)
            self.assertEqual(Status.Ok, st)
            self.assertEqual("我的漫画合集", multi_book.title)
            self.assertEqual(3, len(multi_book.eps))
            self.assertEqual(["第1话", "第2话", "第3话"], [e.title for e in multi_book.eps])
            self.assertTrue(multi_book.eps[0].isPdfFile)
            self.assertTrue(multi_book.eps[1].isPdfFile)
            self.assertFalse(multi_book.eps[2].isPdfFile)

            # Drag & drop batch import
            st_all, all_books = manager.ParseBookInfoByFileAll([pdf1, pdf2])
            self.assertEqual(Status.Ok, st_all)
            self.assertEqual(2, len(all_books))

            # Corrupted PDF should fail gracefully
            bad_pdf = os.path.join(tmp, "broken.pdf")
            with open(bad_pdf, "wb") as f:
                f.write(b"%PDF-1.4\ncorrupted content")
            st_bad, _ = manager.ParseBookInfoByFile(bad_pdf)
            self.assertIn(st_bad, (Str.NotZIPFile, Str.ErrorPath))

    def test_transparent_pdf_renders_with_white_background(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf_path = os.path.join(tmp, "vector.pdf")
            writer = QPdfWriter(pdf_path)
            writer.setPageSize(QPageSize(QSizeF(595, 842), QPageSize.Unit.Point))
            writer.setPageMargins(QMarginsF(0, 0, 0, 0))
            painter = QPainter(writer)
            painter.fillRect(200, 200, 100, 100, QColor(200, 20, 20))
            painter.end()
            del writer

            st, reader = PdfDocumentReader.Open(pdf_path)
            self.assertEqual(Str.Ok, st)
            try:
                data = reader.RenderPageToBytes(0, isCover=False)
            finally:
                reader.Close()

            img = QImage.fromData(data)
            self.assertFalse(img.isNull())
            # Small A4 point size (595x842) should be upscaled for crisp reading
            self.assertGreaterEqual(img.width(), 1100)
            bg = img.pixelColor(5, 5)
            self.assertGreater(bg.red(), 240)
            self.assertGreater(bg.green(), 240)
            self.assertGreater(bg.blue(), 240)


if __name__ == "__main__":
    unittest.main()
