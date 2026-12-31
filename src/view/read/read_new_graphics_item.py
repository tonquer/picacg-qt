import os

from PySide6.QtCore import (Qt, QRectF, QSize, QBuffer, QByteArray, QIODevice,
                            QUrl, QObject, QRunnable, QThreadPool, Signal, QTimer,
                            QAbstractAnimation, QVariantAnimation, QEasingCurve,
                            QElapsedTimer, QPointF, QSizeF)
from PySide6.QtGui import (QImageReader, QImage, QPixmap, QPainter, QColor,
                           QTransform, QSurfaceFormat, QPen)
from PySide6.QtWidgets import (QApplication, QGraphicsView, QGraphicsScene,
                               QGraphicsItem, QStyleOptionGraphicsItem,
                               QWidget, QVBoxLayout, QHBoxLayout,
                               QComboBox, QCheckBox, QSpinBox,
                               QPushButton, QLabel)

from config.setting import Setting
from task.task_download import FileData
from tools.log import Log


class ReadNewGraphicsItem(QGraphicsItem):
    """单张图片的 item。自身不管布局——位置/尺寸全部由 StripView 决定
    （item 只负责"画"，view 负责"摆"），这样布局逻辑可以按模式统一处理。

    为什么不用 QGraphicsPixmapItem（实测见 bench_item_vs_pixmapitem.py）：
    1) 它的 boundingRect 就是位图尺寸，只能靠 setScale **等比**缩放；而本类
       必须做到"显示尺寸"与"位图尺寸"完全解耦——图片尺寸未知时先用占位宽高比
       参与布局，位图是之后按 dpr 解码出来的，且连续模式需要**非等比拉伸**
       （宽固定为 cross、长随图片比例）。
    2) 占位框、加载失败提示、页模式的信箱式居中（_fit）都要自己画。
    3) 它默认 shapeMode=MaskShape，命中测试时会去算 pixmap 的 alpha mask，
       比本类默认的 boundingRect 更贵。
    性能：PixmapItem 确实快一点，但快的几乎全是"PySide6 每次 paint 从 C++
    回调进 Python"的开销（约 10us/item，一屏 2~3 张 = 0.03ms/帧，不足 60fps
    一帧预算的 0.2%）。真正的绘制大头是"绘制时缩放位图"（1x→4x 位图慢 3 倍），
    这个已由 DecodeTask 的降采样（按渲染尺寸解码）规避，跟 item 类型无关。"""

    # 图片尺寸未知时（还没探测到文件头）的兜底宽高比 h/w = 1.2，即假设图片比
    # 正方形略"竖"。尺寸一旦探测到就立即修正（见 _correct_len）。
    DEFAULT_ASPECT = 1.2
    # 连续模式下，每张图沿阅读方向**多画**多少逻辑像素（盖住两张图之间的接缝）。
    # 为什么需要：长度虽然用 _snap_px 对齐了设备像素，但亚像素滚动（transform 平移）
    # 和 dpr 取整仍可能让相邻两张的边缘落到半像素上，光栅化时露出 1px 白缝。
    # 让前一张多画 1px 盖到后一张的起始处，缝就没了。0 = 关闭。
    # 注意：只影响绘制（boundingRect/paint），**不改布局**——否则每张错 1px 会累积。
    SEAM_OVERLAP = 1.0
    # 解码位图比渲染目标大多少倍就值得缩回去重解。为什么要缩：`drawPixmap` 只有
    # 精确 1:1 走快路径，轻微缩小（0.9~0.99x）是最坏情况（实测慢 5 倍）。留 10%
    # 余量，避免为了 1% 的差异反复重解。
    DECODE_SHRINK_RATIO = 1.10
    # 源图比目标小时，解码阶段最多把它放大到目标的多少倍（线性倍数）。
    # 为什么要在解码时放大：`drawPixmap` 只有精确 1:1 走快路径，小图上采样绘制
    # 成本按**输出面积**算（实测 1.8 倍 0.33ms、4 倍 1.4ms 每张每帧），而解码时
    # 放大一次是后台线程，之后绘制就是 1:1（0.03ms）。
    # 为什么要设上限：放大到目标会让位图占"目标面积"，100×100 的小图铺到 880
    # 会膨胀 77 倍内存，而且画面并不会更清楚。2 倍线性 (=4 倍面积) 是折中。
    DECODE_UPSCALE_MAX_SCALE = 4.0
    # ---- 加载进度环 ----
    PROGRESS_MIN_D = 28.0  # 进度环最小直径（小于它视觉上看不清）
    PROGRESS_MAX_D = 56.0  # 进度环最大直径（再大就喧宾夺主）
    PROGRESS_RATIO = 0.28  # 直径 = 占位框短边 × 这个值（再钳制到上面两个极值）
    SPIN_INTERVAL = 80  # 兼容保留参数（已升级为 VSync 满帧驱动）
    SPIN_STEP = 0.12  # 兼容保留参数
    SPIN_SPEED = 1.5  # 不确定态转圈转速（圈/秒，等效原 0.12 / 0.08s = 1.5 rps）
    SPIN_ARC = 100  # 不确定态那段弧的角度（度）

    # 不确定态进度环的旋转相位（0~1，1 = 转满一圈）。模块级全局：所有 item 共享
    # 同一个相位即可（它们本来就应该同步转动），由 StripView._spin_timer 推进。
    SPIN_PHASE = 0.0

    def __init__(self, index: int, default_aspect: float = DEFAULT_ASPECT):
        super().__init__()
        self.index = index              #
        self.pixmap = None          # 解码完成后的图像；None = 还没加载完（画占位框）
        self.isAnima = False
        self._def_aspect = default_aspect     # 兜底宽高比 h/w（尺寸未知时先用它估高度）
        self.fmt = None
        self._size: QSize = None                     # QSize：图片真实尺寸（API 预估/头探测/解码，任一来源）
        self._size_known = False              # True = _size 是精确值，之后不再修正
        self.scale_size = QSizeF()            # 缩放

        self.file_data: FileData = None
        self._file_size = 0                   # 已下载文件的原始字节大小（动图释放 file_data 后仍供状态栏显示）
        self._reply = None                    # 正在进行的网络请求（None = 没在下载）
        self._re_download_cnt = 0
        self._decoding = None                # 后台解码中（下载完成 -> 等预解码窗口触发）
        self._pending_decode = False           # 有新字节等着解码（下载完 / 位图被 LRU 回收后）
        self.decoding_param = None

        self._failed = False                  # 下载/解码失败（占位框变红显示"加载失败"）
        self._waifu_failed = False                  # 下载/解码失败（占位框变红显示"加载失败"）
        self._progress = None                 # 下载进度 0.0~1.0（由 QNetworkReply 的
                                              # downloadProgress 写入）；None = 总大小
                                              # 未知（chunked 响应没有 Content-Length），
                                              # 此时进度环画成不停转圈的"不确定态"

        self._got_bytes = 0                   # 已下载字节数（进度 >100% 时显示它）
        # self._is_waifu2x = False
        self._cur_is_waifu2x_px = False       # 当前是否使用了超分 pixmap
        self._waifu2x_state = 0               # 0 == auto, -1 == close, 1 == open
        self._waifu_reply = None              # 正在进行的超分请求（None = 没在下载）
        self._waifu_tick = 0
        self.waifu_file_data: FileData = None
        self._waifu_model_name = ""
        self._waifu_actual_model_name = ""
        self._waifu_scale = 0.0
        self._waifu_rule_name = ""
        self._waifu_rule_reason = ""
        self._waifu_skipped_by_rule = False

        self._fit = False                     # True = 页模式：图片等比缩放画在矩形里（信箱留白）；
                                              # False = 连续模式：拉伸填满整个矩形（无缝拼接）
        self._fit_align = (0, 0)              # _fit 模式下内容在矩形里的对齐 (ax, ay)：
                                              # -1=靠左/上、0=居中、+1=靠右/下。
                                              # 双页模式两张图都朝中缝贴（±1），其余居中(0)
        # ---- 动图（GIF / 动画 WebP）----
        # QMovie 在主线程创建（它是 QObject，且有内部定时器，必须在 GUI 线程），
        # 由 view 负责创建/回收；item 只持有引用并在 paint 里取当前帧。
        self._movie = None                    # QMovie；None = 没创建（动图但没在播放）
        self._movie_buf = None                # QMovie 的数据源 QBuffer（要跟 movie 同生共死）
        self._raw = QByteArray()              # 动图的原始压缩字节（用来重建 QMovie）
        self._anim_seq = 0                    # 最近一次"该播放"的时间戳（LRU 回收用，越大越新）
        # ---- 布局状态（由 view 写入，item 自己只读）----
        self._s = 0.0        # 在阅读方向上的偏移：图片起点距离第一张图起点的距离
        self._len = 0.0      # 沿滚动轴占据的长度（ttb=高，横排=宽）
        self._w = self._h = 1.0   # item 的显示宽高（boundingRect 用）
        # 接缝叠加：(left, top, right, bottom) 额外绘制/包围的像素。连续模式下
        # 由 view 设成"沿阅读方向多画 SEAM_OVERLAP"，盖住相邻两张之间的 1px 白缝。
        # 只影响绘制，不影响布局（_s/_len/total 都不动）。
        self._seam_pad = (0.0, 0.0, 0.0, 0.0)
        self._is_debug = os.environ.get("PYCHARM_HOSTED") == "1"

    def init(self):
        mv = self._movie
        buf = self._movie_buf
        self._movie = None
        self._movie_buf = None
        if mv is not None:
            mv.stop()
            if hasattr(mv, "close"):
                mv.close()
            else:
                mv.setDevice(None)
        if buf is not None:
            buf.close()
            buf.setData(QByteArray())
            if mv is None:
                buf.deleteLater()
        if mv is not None:
            mv.deleteLater()
        self.index = -1
        self.pixmap = None          # 解码完成后的图像；None = 还没加载完（画占位框）
        self.isAnima = False
        self.fmt = None
        self._size: QSize = None                     # QSize：图片真实尺寸（API 预估/头探测/解码，任一来源）
        self._size_known = False              # True = _size 是精确值，之后不再修正
        self.scale_size = QSizeF()
        self.file_data: FileData = None
        self._file_size = 0                   # 已下载文件的原始字节大小（动图释放 file_data 后仍供状态栏显示）
        self._reply = None                    # 正在进行的网络请求（None = 没在下载）
        self._re_download_cnt = 0
        self._decoding = None                # 后台解码中（下载完成 -> 等预解码窗口触发）
        self._pending_decode = False           # 有新字节等着解码（下载完 / 位图被 LRU 回收后）强制重新解码
        self.decoding_param = None
        self._failed = False                  # 下载/解码失败（占位框变红显示"加载失败"）
        self._waifu_failed = False                  # 下载/解码失败（占位框变红显示"加载失败"）
        self._progress = None                 # 下载进度 0.0~1.0（由 QNetworkReply 的
                                              # downloadProgress 写入）；None = 总大小
                                              # 未知（chunked 响应没有 Content-Length），
                                              # 此时进度环画成不停转圈的"不确定态"

        self._got_bytes = 0                   # 已下载字节数（进度 >100% 时显示它）
        self._cur_is_waifu2x_px = False       # 当前是否使用了超分 pixmap
        self._waifu2x_state = 0               # 0 == auto, -1 == close, 1 == open
        self._waifu_reply = None              # 正在进行的超分请求（None = 没在下载）
        self._waifu_tick = 0
        self.waifu_file_data: FileData = None
        self._waifu_model_name = ""
        self._waifu_actual_model_name = ""
        self._waifu_scale = 0.0
        self._waifu_rule_name = ""
        self._waifu_rule_reason = ""
        self._waifu_skipped_by_rule = False

        self._fit = False                     # True = 页模式：图片等比缩放居中画在矩形里（周围留白）；
        self._fit_align = (0, 0)              # _fit 模式下内容在矩形里的对齐 (ax, ay)：
                                              # -1=靠左/上、0=居中、+1=靠右/下。
                                              # 双页模式两张图都朝中缝贴（±1），其余居中(0)
        # ---- 动图（GIF / 动画 WebP）----
        # QMovie 在主线程创建（它是 QObject，且有内部定时器，必须在 GUI 线程），
        # 由 view 负责创建/回收；item 只持有引用并在 paint 里取当前帧。
        self._movie = None                    # QMovie；None = 没创建（动图但没在播放）
        self._movie_buf = None                # QMovie 的数据源 QBuffer（要跟 movie 同生共死）
        self._raw = QByteArray()              # 动图的原始压缩字节（用来重建 QMovie）
        self._anim_seq = 0                    # 最近一次"该播放"的时间戳（LRU 回收用，越大越新）
        # ---- 布局状态（由 view 写入，item 自己只读）----
        self._s = 0.0        # 在阅读方向上的偏移：图片起点距离第一张图起点的距离
        self._len = 0.0      # 沿滚动轴占据的长度（ttb=高，横排=宽）
        self.setTransform(QTransform())
        self.setVisible(True)
        self.prepareGeometryChange()   # 改 boundingRect 前必须调用（Qt 规则）
        self._w = self._h = 1.0   # item 的显示宽高（boundingRect 用）
        # 接缝叠加：(left, top, right, bottom) 额外绘制/包围的像素。连续模式下
        # 由 view 设成"沿阅读方向多画 SEAM_OVERLAP"，盖住相邻两张之间的 1px 白缝。
        # 只影响绘制，不影响布局（_s/_len/total 都不动）。
        self._seam_pad = (0.0, 0.0, 0.0, 0.0)

    @property
    def _buf(self):
        if not self.file_data:
            return None
        return self.file_data.data

    @property
    def _waifu_buf(self):
        if not self.waifu_file_data:
            return None
        return self.waifu_file_data.data

    @property
    def is_not_waifu2x(self):
        return self._waifu2x_state == -1

    @property
    def is_need_waifu2x(self):
        return not self.isAnima and ((self._waifu2x_state == 0 and Setting.IsOpenWaifu.value) or (self._waifu2x_state == 1)) and not self._waifu_failed

    @property
    def is_cur_is_waifu2x(self):
        return not self.isAnima and ((self._waifu2x_state == 0 and Setting.IsOpenWaifu.value) or (self._waifu2x_state == 1)) and not self._waifu_failed

    @property
    def is_downloading(self):
        return self._reply is not None

    @property
    def is_need_download(self):
        # 如果没有pixmap，
        return (self.pixmap is None
                and not self.is_downloading)

    @property
    def is_decoding(self):
        return self._decoding is not None

    @property
    def is_waifu2xing(self):
        return self._waifu_reply is not None

    @property
    def is_waifu_decoding(self):
        return self._decoding is not None and self.is_need_waifu2x

    @property
    def is_animated(self) -> bool:
        """当前是否持有动图原始字节（可用于重建 QMovie）。
        永久动图身份请看 self.isAnima（_raw 被预算回收后仍为 True）。"""
        return not self._raw.isEmpty()

    def get_raw_bytes(self):
        """获取原始图片字节（静态图取 file_data.data，动图回退到 _raw）。"""
        if self.file_data and self.file_data.data:
            return self.file_data.data
        if not self._raw.isEmpty():
            return bytes(self._raw)
        return None

    def _format_bytes(self, n: int) -> str:
        """字节数 -> "12B" / "600KB" / "1.5MB"（进度环文字用）。"""
        n = max(0, int(n))
        if n < 1024:
            return f"{n}B"
        if n < 1024 * 1024:
            return f"{n / 1024:.0f}KB"
        return f"{n / (1024 * 1024):.1f}MB"

    def set_geometry(self, w, h):
        """设置显示宽高。变化 <0.01px 时跳过——prepareGeometryChange 有开销
        （会让 Qt 重新计算碰撞索引），布局频繁微调时不能每次都触发。"""
        if abs(w - self._w) < 0.01 and abs(h - self._h) < 0.01:
            return
        self.prepareGeometryChange()   # 改 boundingRect 前必须调用（Qt 规则）
        self._w, self._h = w, h

    def set_seam_pad(self, pad):
        """设置接缝叠加量 (left, top, right, bottom)（逻辑像素）。

        连续模式下沿阅读方向多画 1px，盖住相邻两张之间的白缝。只改绘制区域，
        不改 _s/_len（布局半点不动），所以不会累积偏移。"""
        if pad == self._seam_pad:
            return
        self.prepareGeometryChange()   # boundingRect 变了
        self._seam_pad = pad
        self.update()

    def _padded_rect(self) -> QRectF:
        """绘制区域：item 矩形 + 接缝叠加。"""
        l, t, r, b = self._seam_pad
        if l == 0.0 and t == 0.0 and r == 0.0 and b == 0.0:
            return QRectF(0, 0, self._w, self._h)
        return QRectF(-l, -t, self._w + l + r, self._h + t + b)

    def boundingRect(self) -> QRectF:
        """item 占据的矩形（本地坐标）。Qt 用它做裁剪/碰撞索引，
        必须覆盖 paint 画到的全部区域——除了接缝叠加外，还预留 1px 容差覆盖
        _pixmap_draw_rect / _fit_content_size 为保持 1:1 快路径允许的 ±1 设备像素偏差，
        避免 MinimalViewportUpdate 下边缘出现 1px 残影或闪动。"""
        return self._padded_rect().adjusted(-1.0, -1.0, 1.0, 1.0)

    def _aligned_rect(self, w: float, h: float) -> QRectF:
        """_fit 模式下把 w×h 的内容放进 item 矩形（_w×_h）时的目标矩形。

        对齐由 _fit_align=(ax, ay) 决定：-1 靠左/上、0 居中、+1 靠右/下。
        双页模式用它让同页两张图都朝中缝贴（±1），像翻开的书页拼在一起；
        单页/占位默认 (0,0) 居中。"""
        ax, ay = self._fit_align
        x = 0.0 if ax < 0 else (self._w - w if ax > 0 else (self._w - w) / 2)
        y = 0.0 if ay < 0 else (self._h - h if ay > 0 else (self._h - h) / 2)
        return QRectF(x, y, w, h)

    def _fit_draw_rect(self, w: float, h: float) -> QRectF:
        """_fit 模式下实际绘制的矩形 = _aligned_rect + 接缝叠加。

        双页模式两张图朝中缝贴，中缝处同样可能露 1px 白线；沿对齐方向
        （就是朝中缝的方向）多画 _seam_pad，盖住中缝。单页是 (0,0,0,0)，
        与 _aligned_rect 完全相同。"""
        rect = self._aligned_rect(w, h)
        l, t, r, b = self._seam_pad
        if l == 0.0 and t == 0.0 and r == 0.0 and b == 0.0:
            return rect
        return QRectF(rect.x() - l, rect.y() - t,
                      rect.width() + l + r, rect.height() + t + b)

    def _draw_padded_pixmap(self, painter, pm: QPixmap, sr, rect):
        """按 rect 画 pixmap，再把边缘像素复制到 _seam_pad 覆盖的区域。

        ⚠️ 为什么不直接把 rect 撑大：`drawPixmap` 一旦不是**精确 1:1** 就会走
        缩放（双线性）路径——实测 1080×1620 图：精确 1:1 是 0.09ms，撑高 1px
        （0.06% 拉伸）或 0.999 亚像素缩放都要 0.44~0.47ms，慢约 5 倍。
        所以主图严格按原尺寸画（连续模式下正好 1:1，走快路径），只在 1px 的
        叠加区补一行/一列边缘像素（那一小条即使走缩放也只有 ~1% 的面积）。"""
        l, t, r, b = self._seam_pad
        dpr = pm.devicePixelRatioF() or 1.0
        if (self._is_debug and not self.isAnima  and ((abs(rect.width()*dpr-pm.width()) > 0.01) or abs(rect.height()*dpr-pm.height()) > 0.01)):
            Log.Warn(f"pixmap not same size, {self.index}, size:{pm.size()}, {rect.size()}")
        dev_dpr = float(getattr(self, "_paint_view_dpr", None) or dpr)
        xf = painter.transform()
        exact_1to1 = (
            abs(dpr - dev_dpr) < 1e-3
            and abs(rect.width() * dpr - pm.width()) < 1e-3
            and abs(rect.height() * dpr - pm.height()) < 1e-3
            and abs(sr.x()) < 1e-6
            and abs(sr.y()) < 1e-6
            and abs(sr.width() - pm.width()) < 1e-6
            and abs(sr.height() - pm.height()) < 1e-6
            and not xf.isScaling()
            and not xf.isRotating()
        )
        if exact_1to1 and hasattr(painter, "deviceTransform"):
            # 核对经 deviceTransform() 映射后的最终设备坐标原点：视口边框或父容器偏移在
            # 125%/150%/175% 小数缩放下可能让原点落在非整数（尤其是 .5 半像素）位置，
            # 此时若禁用 SmoothPixmapTransform，临近采样会在浮点舍入边界产生 0/2 像素交替颤抖。
            # 仅当两轴均严格落在整数物理像素网格上时才走关闭平滑的 QPointF 快路径。
            dev_pt = painter.deviceTransform().map(rect.topLeft())
            if (
                abs(dev_pt.x() - round(dev_pt.x())) > 1e-3
                or abs(dev_pt.y() - round(dev_pt.y())) > 1e-3
            ):
                exact_1to1 = False
        if exact_1to1:
            # 精确 1:1 且设备原点对齐整数物理像素的拷屏：临时关闭 SmoothPixmapTransform 并走
            # QPointF 快路径，避免 Qt 光栅引擎在 4K 整帧重绘时额外进入平滑重采样开销。
            smooth = bool(painter.renderHints() & QPainter.RenderHint.SmoothPixmapTransform)
            if smooth:
                painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
            painter.drawPixmap(rect.topLeft(), pm)
            if smooth:
                painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        else:
            painter.drawPixmap(rect, pm, sr)
        if l == 0.0 and t == 0.0 and r == 0.0 and b == 0.0:
            return
        sw, sh = sr.width(), sr.height()
        if b > 0.0:      # 下：复制最后一行
            painter.drawPixmap(
                QRectF(rect.x(), rect.y() + rect.height(), rect.width(), b),
                pm, QRectF(0, sh - 1, sw, 1))
        if t > 0.0:      # 上：复制第一行
            painter.drawPixmap(
                QRectF(rect.x(), rect.y() - t, rect.width(), t),
                pm, QRectF(0, 0, sw, 1))
        if r > 0.0:      # 右：复制最后一列
            painter.drawPixmap(
                QRectF(rect.x() + rect.width(), rect.y(), r, rect.height()),
                pm, QRectF(sw - 1, 0, 1, sh))
        if l > 0.0:      # 左：复制第一列
            painter.drawPixmap(
                QRectF(rect.x() - l, rect.y(), l, rect.height()),
                pm, QRectF(0, 0, 1, sh))

    def _pixmap_draw_rect(self, pm) -> QRectF:
        """连续模式下 pixmap 的绘制矩形（逻辑像素）。

        优先取**位图自己的逻辑尺寸**（物理像素 / 它的 devicePixelRatio）：
        target 和 source 描述的是同一批物理像素，dpr 在 drawPixmap 内部换算时
        正好抵消——`target × dpr == source` 恒成立，因此无论 dpr 是 1.0、1.25
        还是 1.75 都会走精确 1:1 快路径，**不依赖 Qt 对小数 dpr 的取整**。

        容差放宽到 **1 个设备像素**（1/dpr 逻辑像素）：布局矩形和解码尺寸各自
        round 一次，最多差半个设备像素；这点差异由接缝叠加（SEAM_OVERLAP=1px）
        吸收，肉眼不可见。容差再大（>1 设备像素）说明位图和矩形真的不匹配
        （旧位图 / 源图分辨率不足），这时必须按槽位画，否则会露出可见的空隙：
        - 旧位图（窗口缩小/zoom 变小后还没重解）：按槽位降采样绘制；
        - 源图分辨率不足（DecodeTask 只缩不放、或超过放大上限）：按槽位放大。"""
        d = pm.devicePixelRatio() or 1.0
        pw, ph = pm.width() / d, pm.height() / d
        tol = 1.0 / d + 1e-6          # 1 个设备像素折成逻辑像素
        if abs(pw - self._w) <= tol and abs(ph - self._h) <= tol:
            return QRectF(0, 0, pw, ph)
        return QRectF(0, 0, self._w, self._h)

    def _fit_content_size(self, pm):
        """页模式（单页/双页）：内容在 item 局部坐标里的逻辑尺寸 (w, h)。

        优先取 **位图逻辑尺寸 / item 缩放**：`(pm.width()/dpr)/z`。
        绘制时 painter 还会乘上 item 的 scale z，所以
        `target × z × dpr == pm.width()` 恒成立 —— 精确 1:1，不依赖取整。

        这个尺寸和"contain-fit 进槽位"最多差 0.5 个设备像素（两边各自 round
        一次）；超出 1 个设备像素说明位图和槽位真的不匹配（旧位图 / 源图分辨率
        不足），这时必须退回 contain-fit，否则会露出可见空隙。"""
        sc = min(self._w / pm.width(), self._h / pm.height())   # contain-fit（逻辑）
        cw, ch = pm.width() * sc, pm.height() * sc
        z = self.transform().m11() or 1.0
        d = pm.devicePixelRatio() or 1.0
        pw, ph = pm.width() / (d * z), pm.height() / (d * z)
        tol = 1.0 / (d * z) + 1e-6
        if abs(pw - cw) <= tol and abs(ph - ch) <= tol:
            return pw, ph
        return cw, ch

    def paint(self, painter: QPainter, option: QStyleOptionGraphicsItem, widget=None):
        # _fit=True（单/双页模式）：图片等比缩放进 item 矩形，位置按 _fit_align
        # （单页居中、双页朝中缝贴），信箱式留白；
        # _fit=False（连续模式）：图片拉伸填满整个 item 矩形（无缝拼接）
        #
        # 绘制优先级：QMovie 当前帧 > 静态 QPixmap > 占位框。
        # 注意 currentPixmap() 返回的是内部帧的共享副本，每帧取的开销约等于一次
        # 引用计数，不要缓存它（缓存了就永远停在某一帧）。
        ox = oy = 0.0
        if not self._fit and widget is not None:
            view = widget.parent()
            if view is not None and not getattr(view, "_opengl", True):
                ox, oy = getattr(view, "_soft_sub_offset", (0.0, 0.0))

        from_movie = self._movie is not None
        pm = self._movie.currentPixmap() if from_movie else None
        if pm is None or pm.isNull():
            from_movie = False
            pm = self.pixmap
        if pm is not None and not pm.isNull():
            # QMovie 回退路径产出的帧默认 dpr=1.0，但 _movie_scaled_size 是按物理像素
            # （target * dpr）解码的；若帧尺寸刚好匹配物理目标尺寸，补齐 dpr 让它同样走
            # 精确 1:1 快路径，避免小数 DPI 下双线性缩放引发闪烁与 5 倍开销。
            if from_movie and not hasattr(self._movie, "setDevicePixelRatio"):
                view_dpr = (
                    widget.devicePixelRatioF()
                    if widget is not None
                    else (painter.device().devicePixelRatioF() if painter.device() is not None else 1.0)
                ) or 1.0
                if view_dpr > 1.0 + 1e-6 and (pm.devicePixelRatio() or 1.0) <= 1.0 + 1e-6:
                    z = (self.transform().m11() or 1.0) if self._fit else 1.0
                    tol = 1.0 / (view_dpr * z) + 1e-6
                    pw = pm.width() / (view_dpr * z)
                    ph = pm.height() / (view_dpr * z)
                    if not self._fit:
                        if abs(pw - self._w) <= tol and abs(ph - self._h) <= tol:
                            pm.setDevicePixelRatio(view_dpr)
                    else:
                        sc = min(self._w / pm.width(), self._h / pm.height())
                        cw, ch = pm.width() * sc, pm.height() * sc
                        if abs(pw - cw) <= tol and abs(ph - ch) <= tol:
                            pm.setDevicePixelRatio(view_dpr)
            self._paint_view_dpr = (
                (widget.devicePixelRatioF() or 1.0)
                if (widget is not None and hasattr(widget, "devicePixelRatioF"))
                else None
            )
            sr = QRectF(pm.rect())    # 源矩形（PM 自身单位；见下面关于 dpr 的说明）
            try:
                if self._fit:
                    cw, ch = self._fit_content_size(pm)
                    self._draw_padded_pixmap(painter, pm, sr,
                                             self._aligned_rect(cw, ch))
                else:
                    # 绘制矩形取"位图自己的逻辑尺寸"（物理/dpr），而不是 _w/_h。
                    # 两者按构造相等，但这样写让 target×dpr == source 恒成立，
                    # **不依赖 Qt 对小数 dpr 的内部取整**：target 和 source 描述的
                    # 是同一批物理像素，dpr 在换算中正好抵消，drawPixmap 一定走
                    # 精确 1:1 快路径。（实测差 0.001 逻辑像素就会掉到缩放路径，
                    # 慢 3~5 倍，所以这里不赌 Qt 的四舍五入。）
                    draw_rect = self._pixmap_draw_rect(pm)
                    if ox != 0.0 or oy != 0.0:
                        draw_rect = draw_rect.translated(ox, oy)
                    self._draw_padded_pixmap(painter, pm, sr, draw_rect)
            finally:
                self._paint_view_dpr = None
            return
        # 未加载完/失败：画占位框（红色 = 失败，灰色 = 加载中）
        if self._fit:
            # 占位框也按（已知的或兜底的）宽高比、同一个对齐方式画，
            # 加载完成后无缝替换（不会"跳"位置）
            if self._size and self._size.isValid() and self._size.height() > 0:
                rw = self._size.width() / self._size.height()   # 宽高比 w/h
            else:
                rw = 1.0 / self._def_aspect
            pw, ph = self._w, self._w / rw
            if ph > self._h:
                ph, pw = self._h, self._h * rw
            rect = self._fit_draw_rect(pw, ph)
        else:
            rect = self._padded_rect()
            if ox != 0.0 or oy != 0.0:
                rect = rect.translated(ox, oy)
        # view 开了 DontSavePainterState（Qt 不自动保存/恢复 painter 状态），
        # 这里改过的 pen/brush/font 必须自己 save+restore，否则会污染后画的 item
        painter.save()
        isDark = Setting.ThemeIndex.autoValue == 1
        if self._failed:
            borderCol = QColor(239, 68, 68, 120) if isDark else QColor(220, 38, 38, 90)
            fillCol = QColor(239, 68, 68, 32) if isDark else QColor(220, 38, 38, 22)
            textCol = QColor("#FCA5A5") if isDark else QColor("#DC2626")
        else:
            borderCol = QColor("#2E333E") if isDark else QColor("#E2E8F0")
            fillCol = QColor("#22252D") if isDark else QColor("#EEF1F5")
            textCol = QColor("#94A3B8") if isDark else QColor("#64748B")
        painter.setPen(borderCol)
        painter.setBrush(fillCol)
        painter.drawRoundedRect(rect, 8, 8)
        if self._reply is not None:
            # 正在下载：画圆形进度环（比一行文字更直观，也顺便说明"卡在下载"）
            self._draw_progress(painter, rect)
            painter.restore()
            return
        if self._waifu_reply is not None:
            self._draw_progress_ring(painter, rect, self.SPIN_PHASE)
            painter.restore()
            return
        painter.setPen(textCol)
        f = painter.font()
        f.setPixelSize(13)
        painter.setFont(f)
        painter.drawText(rect, Qt.AlignCenter,
                         "加载失败" if self._failed
                         else ("解码中…" if self._decoding else "等待加载…"))
        painter.restore()

    def _draw_progress(self, painter: QPainter, rect: QRectF):
        """在 rect 正中画一个圆形进度环。

        两种形态：
        - 确定态（_progress 是数，服务器给了 Content-Length，或没给时按 512KB
          默认值估算）：整圈是轨道，按进度画一段弧，中心写百分比；超过 100%
          （实际比估算的大）时弧画满，中心改显示已下载的字节数；
        - 不确定态（_progress 是 None，还没收到第一个进度信号）：
          画一段固定 100° 的弧匀速旋转，表示"在动但还不知道进度"。
          相位来自模块级 SPIN_PHASE（view 的定时器推进），所有 item 同步转。

        注意 view 开了 DontSavePainterState 优化（不自动保存/恢复 painter 状态），
        所以这里改过的画笔/画笔状态必须自己 save+restore，否则会污染后续 item。
        """
        d = min(rect.width(), rect.height()) * self.PROGRESS_RATIO
        d = max(self.PROGRESS_MIN_D, min(self.PROGRESS_MAX_D, d))
        r = d / 2.0
        cx, cy = rect.center().x(), rect.center().y()
        box = QRectF(cx - r, cy - r, d, d)
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(0, 0, 0, 70))          # 底盘：保证任何底图上都看得清
        painter.drawEllipse(QPointF(cx, cy), r + 5, r + 5)
        painter.setBrush(Qt.NoBrush)
        track = QPen(QColor(255, 255, 255, 70), 3)     # 轨道（整圈，暗）
        painter.setPen(track)
        painter.drawEllipse(QPointF(cx, cy), r, r)
        arc = QPen(QColor(255, 255, 255, 235), 3)      # 进度弧（亮）
        arc.setCapStyle(Qt.RoundCap)
        painter.setPen(arc)
        # Qt 的 drawArc：角度单位 1/16 度，0° 在 3 点钟方向，逆时针为正。
        # 从 12 点起顺时针画 -> 起始角 90*16，跨度取负
        if self._progress is None:
            painter.drawArc(box, int((90 - self.SPIN_PHASE * 360.0) * 16), -self.SPIN_ARC * 16)
        else:
            # 进度可能 >1（没有 Content-Length 时按 512KB 估算）：弧最多画满一圈
            painter.drawArc(box, 90 * 16, int(-min(self._progress, 1.0) * 360 * 16))
            if d >= 40:                                # 太小就不塞文字了
                f = painter.font()
                f.setPixelSize(12)
                painter.setFont(f)
                painter.setPen(QColor(255, 255, 255, 240))
                painter.drawText(box, Qt.AlignCenter, self._progress_text())
        painter.restore()

    def _progress_text(self) -> str:
        """进度环中心文字：≤100% 显示百分比；超过估算值显示已下载的字节数。"""
        if self._progress is None:
            return ""
        if self._progress <= 1.0:
            return f"{int(self._progress * 100)}%"
        return self._format_bytes(self._got_bytes)

    def _draw_progress_ring(self, painter: QPainter, rect: QRectF,
                           phase: float = 0.0):
        """在 rect 正中画一个进度环——可直接抄进任何 QGraphicsItem.paint 里。

        progress : None = 不确定态（转圈）；0.0~1.0 = 确定态（填充 + 百分比）
        phase    : 不确定态的旋转相位 0~1（由外部定时器推进，不要在 paint 里算时间）

        自己 save/restore，所以调用方就算开了 DontSavePainterState 也不会被污染。
        """
        d = min(rect.width(), rect.height()) * self.PROGRESS_RATIO
        d = max(self.PROGRESS_MIN_D, min(self.PROGRESS_MAX_D, d))
        r = d / 2.0
        cx, cy = rect.center().x(), rect.center().y()
        box = QRectF(cx - r, cy - r, d, d)

        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)

        # 1) 底盘：保证任何底图上都看得清环
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(0, 0, 0, 90))
        painter.drawEllipse(QPointF(cx, cy), r + 5, r + 5)

        # 2) 轨道：整圈，暗
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(QColor(255, 255, 255, 70), 3))
        painter.drawEllipse(QPointF(cx, cy), r, r)

        # 3) 进度弧：亮，圆头
        arc = QPen(QColor(255, 255, 255, 240), 3)
        arc.setCapStyle(Qt.RoundCap)
        painter.setPen(arc)
        # 不确定态：从 12 点偏 phase 处起，画固定 SPIN_ARC 度，随时间转
        painter.drawArc(box, int((90 - phase * 360.0) * 16), -int(self.SPIN_ARC) * 16)

        text_top = rect.center().y() + 42
        painter.drawText(QRectF(rect.left(), text_top, rect.width(), 40),
                         Qt.AlignHCenter | Qt.AlignTop, "waifu2x")
        painter.restore()