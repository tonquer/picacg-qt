import os
import struct
import threading

from natsort import natsorted
from PySide6.QtCore import QBuffer, QIODevice, QSize, Qt
from PySide6.QtGui import QImage, QImageIOHandler, QImageReader, QPainter

try:
    from PySide6.QtPdf import QPdfDocument
except ImportError:
    QPdfDocument = None

from tools.log import Log
from tools.str import Str
from tools.tool import ToolUtil


_PDF_MAX_PAGE_PT = 14400.0
_PDF_COVER_MAX_W = 480
_PDF_COVER_MAX_H = 720
_PDF_PAGE_MIN_SHORT_SIDE = 1400
_PDF_PAGE_MAX_SCALE = 2.5
_PDF_PAGE_MAX_DIM = 8192
_PDF_PAGE_MAX_PIXELS = 16_000_000

_SKIP_FILENAMES = {"thumbs.db", ".ds_store", "desktop.ini", "comicinfo.xml"}
_JPEG_SOF_SUPPORTED = {0xC0, 0xC2}
_JPEG_SOF_UNSUPPORTED = {0xC1, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}


def IsPdfFile(filePath):
    if not filePath:
        return False
    if str(filePath).lower().endswith(".pdf"):
        return True
    try:
        if os.path.isfile(filePath):
            with open(filePath, "rb") as f:
                return f.read(5) == b"%PDF-"
    except OSError:
        pass
    return False


def _ParseJpegInfo(data):
    """解析 JPEG 头信息。若为标准 8bit 1/3 通道非 CMYK 基线/渐进 JPEG，返回 (width, height, components)，否则返回 None。"""
    n = len(data)
    if n < 4 or data[0] != 0xFF or data[1] != 0xD8:
        return None
    pos = 2
    width = 0
    height = 0
    components = 0
    adobe_transform = None

    while pos < n:
        if data[pos] != 0xFF:
            return None
        while pos < n and data[pos] == 0xFF:
            pos += 1
        if pos >= n:
            break
        marker = data[pos]
        pos += 1

        if marker == 0xD9 or marker == 0xDA:  # EOI / SOS
            break
        if marker == 0x01 or (0xD0 <= marker <= 0xD7):  # TEM / RSTn (no length)
            continue

        if pos + 2 > n:
            return None
        seg_len = struct.unpack(">H", data[pos:pos + 2])[0]
        if seg_len < 2 or pos + seg_len > n:
            return None
        seg_start = pos + 2
        seg_end = pos + seg_len

        if marker in _JPEG_SOF_UNSUPPORTED:
            return None
        if marker in _JPEG_SOF_SUPPORTED:
            if seg_len < 8:
                return None
            precision = data[seg_start]
            if precision != 8:
                return None
            height, width = struct.unpack(">HH", data[seg_start + 1:seg_start + 5])
            components = data[seg_start + 5]
            if components not in (1, 3) or width <= 0 or height <= 0:
                return None
        elif marker == 0xEE and seg_len >= 14:  # APP14 Adobe
            if data[seg_start:seg_start + 5] == b"Adobe":
                adobe_transform = data[seg_start + 11]

        pos = seg_end

    if width <= 0 or height <= 0 or components not in (1, 3):
        return None
    if adobe_transform == 2:  # YCCK
        return None
    return width, height, components


def _EncodeQImageToJpeg(img, quality=92):
    if img.isNull():
        return None
    if img.hasAlphaChannel():
        bg = QImage(img.size(), QImage.Format.Format_RGB32)
        bg.fill(Qt.GlobalColor.white)
        painter = QPainter(bg)
        painter.drawImage(0, 0, img)
        painter.end()
        img = bg
    elif img.format() not in (
        QImage.Format.Format_RGB32,
        QImage.Format.Format_RGB888,
        QImage.Format.Format_Grayscale8,
    ):
        img = img.convertToFormat(QImage.Format.Format_RGB32)

    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    ok = img.save(buf, "JPG", quality)
    if not ok:
        return None
    return bytes(buf.data())


def _PreparePdfImage(filePath):
    """返回 (width, height, color_space, jpeg_bytes) 或 None（无法解码）。"""
    try:
        with open(filePath, "rb") as f:
            raw = f.read()
    except OSError:
        return None
    if not raw:
        return None

    # 优先无损直通标准 JPEG（避免重编码损耗与体积膨胀）
    if len(raw) >= 4 and raw[0] == 0xFF and raw[1] == 0xD8:
        jpg_info = _ParseJpegInfo(raw)
        if jpg_info is not None:
            reader = QImageReader(filePath)
            if reader.transformation() == QImageIOHandler.Transformation.TransformationNone:
                width, height, components = jpg_info
                color_space = "/DeviceGray" if components == 1 else "/DeviceRGB"
                return width, height, color_space, raw

    # 其他格式（PNG/WebP/AVIF/JXL/GIF/BMP 或带 EXIF 旋转 / CMYK 的 JPEG）统一经 Qt 解码并转为 JPEG
    reader = QImageReader(filePath)
    reader.setAutoTransform(True)
    img = reader.read()
    if img.isNull():
        return None
    jpg_bytes = _EncodeQImageToJpeg(img, quality=92)
    if not jpg_bytes:
        return None
    jpg_info = _ParseJpegInfo(jpg_bytes)
    if jpg_info is not None:
        width, height, components = jpg_info
        color_space = "/DeviceGray" if components == 1 else "/DeviceRGB"
    else:
        width, height = img.width(), img.height()
        color_space = "/DeviceRGB"
    return width, height, color_space, jpg_bytes


def _EncodePdfUnicodeString(text):
    utf16_bytes = b"\xfe\xff" + str(text).encode("utf-16-be")
    return b"<" + utf16_bytes.hex().upper().encode("ascii") + b">"


def _CollectImageFiles(srcDirPath):
    valid_exts = {ext.lower() for ext in ToolUtil.AllFormatStr}
    candidates = []
    with os.scandir(srcDirPath) as entries:
        for item in entries:
            if not item.is_file():
                continue
            name_lower = item.name.lower()
            if name_lower in _SKIP_FILENAMES or name_lower.endswith(".tmp"):
                continue
            ext = os.path.splitext(name_lower)[1].lstrip(".")
            if ext and ext not in valid_exts:
                continue
            candidates.append(item.path)
    return natsorted(candidates, key=lambda p: os.path.basename(p))


def MakePdfFromDir(srcDirPath, outPdfPath, title="", author=""):
    """将目录中的图片按自然顺序打包为 PDF（流式写入 + 原子替换）。"""
    if not os.path.isdir(srcDirPath):
        return Str.FileError

    image_paths = _CollectImageFiles(srcDirPath)
    if not image_paths:
        return Str.NotPictureFile

    out_dir = os.path.dirname(outPdfPath)
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)

    tmp_pdf_path = f"{outPdfPath}.{os.getpid()}.{threading.get_ident()}.tmp"
    try:
        offsets = {}  # obj_id -> byte offset
        page_obj_ids = []
        next_obj_id = 3  # 1: Catalog, 2: Pages

        with open(tmp_pdf_path, "wb") as f:
            f.write(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")

            for img_path in image_paths:
                prepared = _PreparePdfImage(img_path)
                if prepared is None:
                    continue
                width, height, color_space, jpg_bytes = prepared

                page_w = float(width)
                page_h = float(height)
                max_side = max(page_w, page_h)
                if max_side > _PDF_MAX_PAGE_PT:
                    scale = _PDF_MAX_PAGE_PT / max_side
                    page_w *= scale
                    page_h *= scale

                img_obj_id = next_obj_id
                content_obj_id = next_obj_id + 1
                page_obj_id = next_obj_id + 2
                next_obj_id += 3

                # Image XObject
                offsets[img_obj_id] = f.tell()
                img_header = (
                    f"{img_obj_id} 0 obj\n"
                    f"<< /Type /XObject /Subtype /Image /Width {width} /Height {height} "
                    f"/ColorSpace {color_space} /BitsPerComponent 8 "
                    f"/Filter /DCTDecode /Length {len(jpg_bytes)} >>\n"
                    f"stream\n"
                ).encode("ascii")
                f.write(img_header)
                f.write(jpg_bytes)
                f.write(b"\nendstream\nendobj\n")

                # Page content stream
                content_bytes = f"q\n{page_w:.4f} 0 0 {page_h:.4f} 0 0 cm\n/Im0 Do\nQ\n".encode("ascii")
                offsets[content_obj_id] = f.tell()
                f.write(
                    f"{content_obj_id} 0 obj\n<< /Length {len(content_bytes)} >>\nstream\n".encode("ascii")
                )
                f.write(content_bytes)
                f.write(b"endstream\nendobj\n")

                # Page object
                offsets[page_obj_id] = f.tell()
                page_dict = (
                    f"{page_obj_id} 0 obj\n"
                    f"<< /Type /Page /Parent 2 0 R "
                    f"/MediaBox [0 0 {page_w:.4f} {page_h:.4f}] "
                    f"/Resources << /XObject << /Im0 {img_obj_id} 0 R >> >> "
                    f"/Contents {content_obj_id} 0 R >>\n"
                    f"endobj\n"
                ).encode("ascii")
                f.write(page_dict)
                page_obj_ids.append(page_obj_id)

            if not page_obj_ids:
                raise ValueError("No valid images for PDF")

            # Object 1: Catalog
            offsets[1] = f.tell()
            f.write(b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n")

            # Object 2: Pages
            kids_str = " ".join(f"{pid} 0 R" for pid in page_obj_ids)
            offsets[2] = f.tell()
            f.write(
                f"2 0 obj\n<< /Type /Pages /Kids [{kids_str}] /Count {len(page_obj_ids)} >>\nendobj\n".encode("ascii")
            )

            # Info object
            info_obj_id = next_obj_id
            next_obj_id += 1
            offsets[info_obj_id] = f.tell()
            info_parts = [b"/Creator " + _EncodePdfUnicodeString("PicACG-qt")]
            if title:
                info_parts.append(b"/Title " + _EncodePdfUnicodeString(title))
            if author:
                info_parts.append(b"/Author " + _EncodePdfUnicodeString(author))
            f.write(f"{info_obj_id} 0 obj\n<< ".encode("ascii"))
            f.write(b" ".join(info_parts))
            f.write(b" >>\nendobj\n")

            # xref table
            xref_offset = f.tell()
            f.write(f"xref\n0 {next_obj_id}\n".encode("ascii"))
            f.write(b"0000000000 65535 f \n")
            for obj_id in range(1, next_obj_id):
                f.write(f"{offsets[obj_id]:010d} 00000 n \n".encode("ascii"))

            # trailer
            trailer = (
                f"trailer\n<< /Size {next_obj_id} /Root 1 0 R /Info {info_obj_id} 0 R >>\n"
                f"startxref\n{xref_offset}\n%%EOF\n"
            ).encode("ascii")
            f.write(trailer)

        os.replace(tmp_pdf_path, outPdfPath)
        tmp_pdf_path = ""
        return Str.Ok
    except ValueError:
        if tmp_pdf_path and os.path.exists(tmp_pdf_path):
            try:
                os.remove(tmp_pdf_path)
            except OSError:
                pass
        return Str.NotPictureFile
    except Exception as es:
        Log.Error(es)
        if tmp_pdf_path and os.path.exists(tmp_pdf_path):
            try:
                os.remove(tmp_pdf_path)
            except OSError:
                pass
        return Str.CvZipError


class PdfDocumentReader:
    """封装 QPdfDocument，保证关闭时释放底层文件句柄（避免 Windows 文件锁残留）。"""

    def __init__(self, doc=None):
        self._doc = doc

    @classmethod
    def Open(cls, filePath):
        if not os.path.isfile(filePath):
            return Str.ErrorPath, None
        if QPdfDocument is None:
            Log.Error("PySide6.QtPdf is not available")
            return Str.ErrorPath, None
        doc = QPdfDocument()
        err = doc.load(filePath)
        if err != QPdfDocument.Error.None_:
            doc.close()
            doc = None
            if err == QPdfDocument.Error.IncorrectPassword:
                return Str.FileLock, None
            if err == QPdfDocument.Error.InvalidFileFormat:
                return Str.NotZIPFile, None
            return Str.ErrorPath, None
        return Str.Ok, cls(doc)

    @property
    def pageCount(self):
        if self._doc is None:
            return 0
        return self._doc.pageCount()

    def Close(self):
        if self._doc is not None:
            try:
                self._doc.close()
            except Exception:
                pass
            self._doc = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.Close()
        return False

    @staticmethod
    def ComputeRenderSize(ptW, ptH, isCover=False):
        w = max(1.0, float(ptW))
        h = max(1.0, float(ptH))
        if isCover:
            scale = min(1.0, _PDF_COVER_MAX_W / w, _PDF_COVER_MAX_H / h)
            return max(1, int(round(w * scale))), max(1, int(round(h * scale)))

        short_side = min(w, h)
        scale = 1.0
        if short_side < _PDF_PAGE_MIN_SHORT_SIDE:
            scale = min(_PDF_PAGE_MAX_SCALE, _PDF_PAGE_MIN_SHORT_SIDE / short_side)

        out_w = w * scale
        out_h = h * scale

        # 限制单边最大尺寸与总像素上限，防止超长条漫/超大矢量 PDF 占用过多内存
        max_dim = max(out_w, out_h)
        if max_dim > _PDF_PAGE_MAX_DIM:
            shrink = _PDF_PAGE_MAX_DIM / max_dim
            out_w *= shrink
            out_h *= shrink

        pixels = out_w * out_h
        if pixels > _PDF_PAGE_MAX_PIXELS:
            shrink = (_PDF_PAGE_MAX_PIXELS / pixels) ** 0.5
            out_w *= shrink
            out_h *= shrink

        return max(1, int(round(out_w))), max(1, int(round(out_h)))

    def RenderPageToBytes(self, pageIndex, isCover=False):
        if self._doc is None:
            return b""
        if pageIndex < 0 or pageIndex >= self._doc.pageCount():
            return b""
        pt_size = self._doc.pagePointSize(pageIndex)
        if pt_size.isEmpty():
            return b""
        target_w, target_h = self.ComputeRenderSize(pt_size.width(), pt_size.height(), isCover=isCover)
        img = self._doc.render(pageIndex, QSize(target_w, target_h))
        if img.isNull():
            return b""

        # QPdfDocument.render() 背景为透明，必须先合成到白底再编码 JPEG，否则透明页会变黑
        bg = QImage(img.size(), QImage.Format.Format_RGB32)
        bg.fill(Qt.GlobalColor.white)
        painter = QPainter(bg)
        painter.drawImage(0, 0, img)
        painter.end()

        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        quality = 88 if isCover else 95
        if not bg.save(buf, "JPG", quality):
            return b""
        return bytes(buf.data())
