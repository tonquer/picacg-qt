import math

from PySide6.QtCore import QElapsedTimer, QObject, QPointF, QTimer

from component.scroll.vsync_pacer import ComputeWheelMinSpeed, VsyncTicker
from view.read.read_enum import ReadMode


# ---------------- 平滑滚动器 ----------------
# 说明：QScrollBar 只是输入/显示部件，滚动手感"生硬"来自一次性 setValue 大步长。
# 平滑 = 在 value 写入路径上做 VSync 同步缓动插值 + 拖拽惯性，无需替换滚动条。
# 所有位置都走 StripView 的 s 空间接口，因此三种阅读模式通用。

class ReadNewScroller(QObject):
    """平滑滚动手感的全部状态机。三种运动源互斥工作，全部由 VsyncTicker 锁定真实屏幕刷新率：

    1) 滚轮     -> VSync 同步速度连续指数缓动（可叠加/中途变向，无重置顿挫）
    2) 拖拽     -> 直接跟随鼠标；松手时按最近速度起 VSync 同步惯性
    3) 自动滚动 -> VSync 同步按固定速度匀速前进（消除 15ms 定时器与 60/120Hz 拍频抖动）

    所有位置都用 view 的 s 空间接口（_scroll_min_s/_set_scroll_min_s），
    因此三种阅读模式（含 RTL）无需任何分支处理。
    """

    # ---- 可调参数（手感相关）----
    WHEEL_DURATION = 600     # 兼容保留参数
    WHEEL_SMOOTHING_RATE = 10.5  # 滚轮指数平滑速率 (1/s)：连滚速度连续、单格柔滑减速
    WHEEL_MIN_SPEED = 95.0       # 滚轮末端最低收尾速度 (px/s)：杜绝停稳前 1px 拖尾抽动
    WHEEL_SNAP_EPSILON = 0.5     # 滚轮落点吸附阈值 (px)
    KINETIC_TAU = 240        # 惯性衰减时间常数 ms：速度每过 240ms 衰减到 1/e≈37%
    KINETIC_STOP = 0.02      # 惯性速度低于此值(px/ms)就彻底停止：20px/s
    FLICK_MIN_V = 0.15       # 松手速度超过此值(px/ms)才算"甩"，才启动惯性
    FLICK_PAUSE_MAX = 80     # 松手前静止超过此时间(ms)则视为停稳，不启动惯性
    SAMPLE_WINDOW = 120      # 松手测速只看最近 120ms 的位移
    AUTO_TICK = 15           # 兼容保留参数
    AUTO_DT_MAX = 0.05       # 单次 tick 的时间上限 s：主线程卡顿后不"补课"跳变

    # ---- 页模式拖拽翻页的手感参数 ----
    PAGE_COMMIT_FRAC = 0.25  # 拖过屏幕的 25% 就翻页
    PAGE_FLICK_V = 0.5       # 甩动速度阈值 px/ms
    PAGE_EDGE_RESIST = 0.3   # 首页/末页再往外拖时的橡皮筋阻力系数

    def __init__(self, view):
        super().__init__(view)
        self._view = view    # 宿主 StripView（弱约定：scroller 不拥有 view）

        # ---- 滚轮 VSync 同步缓动 ----
        self._wheel_ticker = VsyncTicker(self._wheel_tick, widget=view, parent=self, dtMax=self.AUTO_DT_MAX)
        self._target_s = 0.0    # 动画目标位置；连滚时在它上面累加，不重置当前速度
        self._anim_pos = 0.0    # 意图浮点位置：与外部尺寸补偿同步平移（见 on_viewport_shifted）
        self._to_end = False    # 目标是否为"内容末端"

        # ---- 松手惯性（VSync 同步） ----
        self._kinetic = VsyncTicker(self._kinetic_tick, widget=view, parent=self, dtMax=self.AUTO_DT_MAX)
        self._vel = 0.0              # 当前惯性速度 px/ms（正值沿阅读方向前进）
        self._kinetic_pos = 0.0      # 浮点累积位置（避免软件整像素模式下低速截断卡住）
        self._kclock = QElapsedTimer()   # 拖拽测速计时器

        # ---- 自动滚动（VSync 同步） ----
        self._auto = VsyncTicker(self._auto_tick, widget=view, parent=self, dtMax=self.AUTO_DT_MAX)
        self._auto_speed = 0.0     # 速度 px/s（阅读方向）
        self._auto_pos = 0.0       # 浮点累积位置

        # ---- 拖拽 ----
        self._drag_pos = None      # 上次鼠标位置；None = 当前没在拖
        self._drag_s = None        # 拖拽未量化浮点意图位置（避免小数 DPI 反复取整累计误差）
        self._samples = []         # [(时刻ms, 位置s)]：拖拽中的轨迹采样

        # ---- 精密触控板像素滚动 ----
        self._pixel_pos = None     # 触控板未量化浮点意图位置
        self._pixel_clock = QElapsedTimer()
        self._pixel_end_timer = QTimer(self)
        self._pixel_end_timer.setSingleShot(True)
        self._pixel_end_timer.setInterval(260)
        self._pixel_end_timer.timeout.connect(self.end_pixel_scroll)

    # ---- 滚轮：VSync 速度连续缓动（可叠加/变向） ----

    def scroll_by(self, d_s: float):
        """沿阅读方向滚动 d_s（正=往阅读方向前进）。用于滚轮。
        同向连滚在目标值上累加，反向输入则取消旧方向尚未走完的余量以消除延迟感。"""
        view = self._view
        self._pixel_end_timer.stop()
        self._pixel_pos = None
        cur = view._scroll_min_s()
        running = self._wheel_ticker.isActive()
        if running:
            rem = self._target_s - self._anim_pos
            base = self._anim_pos if (rem * d_s < 0.0) else self._target_s
        else:
            base = cur
        lo = 0.0
        hi = max(0.0, view._total - view._viewport_len())
        target = max(lo, min(hi, base + d_s))
        self._to_end = target >= hi - 0.5
        self._animate_to(cur, target)

    def scroll_to(self, target: float):
        """滚到绝对位置 s=target（自动钳制在内容范围内），带平滑缓动。"""
        view = self._view
        self._pixel_end_timer.stop()
        self._pixel_pos = None
        lo = 0.0
        hi = max(0.0, view._total - view._viewport_len())
        target = max(lo, min(hi, target))
        self._to_end = target >= hi - 0.5
        self._animate_to(view._scroll_min_s(), target)

    def scroll_pixel(self, d_s: float):
        """精密触控板 pixelDelta 1:1 滚动：独立维护未量化浮点意图位置，仅写入视口时取整，
        避免 125%/150%/175% 小数 DPI 下小步事件反复取整造成累计漂移。"""
        view = self._view
        self._wheel_ticker.stop()
        self._kinetic.stop()
        self._stop_auto_only()
        self._to_end = False
        self._drag_pos = None
        self._drag_s = None
        self._samples = []

        cur = float(view._scroll_min_s())
        dpr = max(1.0, float(view.devicePixelRatioF() or 1.0)) if hasattr(view, "devicePixelRatioF") else 1.0
        if (self._pixel_pos is None
                or not self._pixel_clock.isValid()
                or self._pixel_clock.elapsed() > 250
                or abs(self._pixel_pos - cur) > (1.0 / dpr) + 1e-4):
            self._pixel_pos = cur
        self._pixel_clock.restart()
        self._pixel_end_timer.start()

        hi = max(0.0, view._total - view._viewport_len())
        self._pixel_pos = max(0.0, min(hi, self._pixel_pos + float(d_s)))
        view._set_scroll_min_s(self._pixel_pos)

    def end_pixel_scroll(self):
        """触控板手势结束：重置累计基准并做静止收尾。"""
        self._pixel_end_timer.stop()
        self._pixel_pos = None
        self._snap_if_idle()

    def _animate_to(self, cur: float, target: float):
        """启动或平滑重定向滚轮缓动到 target。"""
        self._kinetic.stop()
        self._target_s = float(target)
        if not self._wheel_ticker.isActive():
            self._anim_pos = float(cur)
        dist = abs(self._target_s - self._anim_pos)
        if dist < self.WHEEL_SNAP_EPSILON:
            self._wheel_ticker.stop()
            self._anim_pos = self._target_s
            self._view._set_scroll_min_s(self._target_s)
            self._snap_if_idle()
            return
        self._wheel_ticker.start()

    def _wheel_tick(self, dt: float):
        view = self._view
        hi = max(0.0, view._total - view._viewport_len())
        target = max(0.0, min(hi, self._target_s))
        self._target_s = target

        dpr = max(1.0, float(view.devicePixelRatioF() or 1.0)) if hasattr(view, "devicePixelRatioF") else 1.0
        snap_eps = min(self.WHEEL_SNAP_EPSILON, 0.5 / dpr)

        diff = target - self._anim_pos
        if abs(diff) <= snap_eps:
            self._anim_pos = target
            view._set_scroll_min_s(target)
            self._wheel_ticker.stop()
            self._to_end = False
            self._snap_if_idle()
            return

        step = diff * (1.0 - math.exp(-self.WHEEL_SMOOTHING_RATE * dt))
        # 按目标刷新率与 DPR 锁定收尾最低速度：60~144Hz 保持整物理像素步长（120~144 物理 px/s），
        # >144Hz 自动整数分频控制在 ~120 物理 px/s，避免 240/480Hz 收尾急停与小数 DPI 拍频颤抖。
        hz = self._wheel_ticker._GetRefreshRate()
        min_speed = ComputeWheelMinSpeed(hz, dpr)
        min_step = min_speed * dt
        if abs(step) < min_step:
            step = math.copysign(min(abs(diff), min_step), diff)
        self._anim_pos += step

        if abs(target - self._anim_pos) <= snap_eps:
            self._anim_pos = target
            view._set_scroll_min_s(target)
            self._wheel_ticker.stop()
            self._to_end = False
            self._snap_if_idle()
            return

        if (not getattr(view, "_opengl", False)
                and dpr > 1.0 + 1e-6
                and hasattr(view, "_s_to_bar")
                and abs(target - self._anim_pos) <= (1.0 / dpr) + 1e-6):
            cur_phys = math.floor(view._s_to_bar(self._anim_pos) * dpr + 0.5)
            target_phys = math.floor(view._s_to_bar(target) * dpr + 0.5)
            if cur_phys == target_phys:
                self._anim_pos = target
                view._set_scroll_min_s(target)
                self._wheel_ticker.stop()
                self._to_end = False
                self._snap_if_idle()
                return

        view._set_scroll_min_s(self._anim_pos)

    # ---- 末端跟踪：动画冲向内容末端时，内容变长则终点跟随 ----

    def is_end_tracking(self) -> bool:
        return self._to_end and self._wheel_ticker.isActive()

    def retarget_end(self):
        view = self._view
        hi = max(0.0, view._total - view._viewport_len())
        if abs(hi - self._target_s) < 0.5:
            return
        self._target_s = float(hi)
        if not self._wheel_ticker.isActive():
            self._animate_to(view._scroll_min_s(), hi)

    # ---- 拖拽平移 + 松手惯性 ----

    def begin_drag(self):
        """鼠标按下：终止其它一切滚动，开始记录轨迹。"""
        self.stop()
        self._kclock.start()
        self._drag_pos = None
        self._drag_s = float(self._view._scroll_min_s())
        self._samples = []

    def drag_move(self, pos: QPointF):
        """鼠标移动：内容跟手平移（保留未量化浮点意图位置），同时记录轨迹采样。"""
        if self._drag_pos is not None:
            dx = pos.x() - self._drag_pos.x()
            dy = pos.y() - self._drag_pos.y()
            d_s = self._drag_delta_s(dx, dy)
            if d_s:
                hi = max(0.0, self._view._total - self._view._viewport_len())
                base = float(self._view._scroll_min_s()) if self._drag_s is None else self._drag_s
                nxt = max(0.0, min(hi, base + d_s))
                self._drag_s = nxt
                self._view._set_scroll_min_s(nxt)
            self._view._pan_cross(dx, dy)
        self._drag_pos = QPointF(pos)
        t = self._kclock.elapsed()
        cur_s = self._drag_s if self._drag_s is not None else float(self._view._scroll_min_s())
        self._samples.append((t, cur_s))
        while self._samples and t - self._samples[0][0] > self.SAMPLE_WINDOW:
            self._samples.pop(0)

    def end_drag(self):
        """松手：按当前时刻重新筛选最近采样估速度，按住静止超窗后松手不触发惯性。"""
        v = 0.0
        last_s = self._drag_s
        if self._samples:
            now = self._kclock.elapsed() if self._kclock.isValid() else self._samples[-1][0]
            recent = [sample for sample in self._samples if now - sample[0] <= self.SAMPLE_WINDOW]
            if len(recent) >= 2 and (now - recent[-1][0]) <= self.FLICK_PAUSE_MAX:
                t1, s1 = recent[0]
                t2, s2 = recent[-1]
                dt = now - t1
                if dt > 1 and (t2 - t1) > 1:
                    v = (s2 - s1) / dt
        self._drag_pos = None
        self._drag_s = None
        self._samples = []
        if abs(v) > self.FLICK_MIN_V:
            self._vel = v
            self._kinetic_pos = float(last_s if last_s is not None else self._view._scroll_min_s())
            self._kinetic.start()
        else:
            self._snap_if_idle()

    def _drag_delta_s(self, dx: float, dy: float) -> float:
        m = self._view._mode
        if m == ReadMode.UpDown:
            return -dy
        if ReadMode.isLeftRight(m):
            return -dx
        return dx

    def _kinetic_tick(self, dt: float):
        """惯性每帧（VSync 同步）：按指数衰减精确积分计算位移，跨刷新率滑行距离一致，撞边界立即停。"""
        dt_ms = dt * 1000.0
        v0 = self._vel
        v_stop = float(self.KINETIC_STOP)
        if abs(v0) <= v_stop:
            self._vel = 0.0
            self._kinetic.stop()
            self._snap_if_idle()
            return
        tau = float(self.KINETIC_TAU)
        next_v = v0 * math.exp(-dt_ms / tau)
        if abs(next_v) <= v_stop:
            step = math.copysign((abs(v0) - v_stop) * tau, v0)
            reached_stop = True
        else:
            step = v0 * tau * (-math.expm1(-dt_ms / tau))
            reached_stop = False

        view = self._view
        lo = 0.0
        hi = max(0.0, view._total - view._viewport_len())
        nxt = self._kinetic_pos + step
        if nxt <= lo or nxt >= hi:
            self._kinetic_pos = max(lo, min(hi, nxt))
            view._set_scroll_min_s(self._kinetic_pos)
            self._vel = 0.0
            self._kinetic.stop()
            self._snap_if_idle()
            return
        self._kinetic_pos = nxt
        view._set_scroll_min_s(nxt)
        if reached_stop:
            self._vel = 0.0
            self._kinetic.stop()
            self._snap_if_idle()
        else:
            self._vel = next_v

    def stop(self):
        """一刀切停掉所有滚动（动画/惯性/自动），拖拽与触控板累计状态也复位。"""
        self._wheel_ticker.stop()
        self._kinetic.stop()
        self._pixel_end_timer.stop()
        self._stop_auto_only()
        self._to_end = False
        self._drag_pos = None
        self._drag_s = None
        self._pixel_pos = None
        self._samples = []

    # ---- 自动滚动：VSync 同步匀速前进 ----

    def start_auto(self, speed: float):
        if speed <= 0:
            self.stop_auto()
            return
        self._wheel_ticker.stop()
        self._kinetic.stop()
        self._pixel_end_timer.stop()
        self._pixel_pos = None
        self._auto_speed = float(speed)
        self._auto_pos = self._view._scroll_min_s()
        self._auto.start()
        self._view.autoScrollChanged.emit(True)

    def _stop_auto_only(self) -> bool:
        was = self._auto.isActive()
        self._auto.stop()
        self._auto_speed = 0.0
        if was:
            self._view.autoScrollChanged.emit(False)
        return was

    def stop_auto(self):
        was = self._stop_auto_only()
        if was:
            self._snap_if_idle()

    def is_auto_scrolling(self) -> bool:
        return self._auto.isActive()

    def is_moving(self) -> bool:
        if (self._auto.isActive()
                or self._kinetic.isActive()
                or self._wheel_ticker.isActive()
                or self._drag_pos is not None):
            return True
        if (self._pixel_pos is not None
                and self._pixel_clock.isValid()
                and self._pixel_clock.elapsed() <= 250):
            return True
        return False

    def sync_position(self, pos: float):
        """重排或外部重定位后按最终可用坐标同步滚动器内部基准，避免下一帧跳回旧位置。"""
        pos = float(pos)
        self._auto_pos = pos
        self._kinetic_pos = pos
        self._anim_pos = pos
        if not self._wheel_ticker.isActive():
            self._target_s = pos
        self._pixel_end_timer.stop()
        self._pixel_pos = None
        if self._drag_pos is not None:
            self._drag_s = pos

    def on_viewport_shifted(self, d_s: float):
        hi = max(0.0, self._view._total - self._view._viewport_len())
        if self._drag_pos is not None:
            if self._drag_s is not None:
                self._drag_s = max(0.0, min(hi, self._drag_s + d_s))
            self._samples = [(t, s + d_s) for (t, s) in self._samples]
            return
        if self._pixel_pos is not None:
            self._pixel_pos = max(0.0, min(hi, self._pixel_pos + d_s))
        self._auto_pos = max(0.0, min(hi, self._auto_pos + d_s))
        self._target_s = max(0.0, min(hi, self._target_s + d_s))
        self._anim_pos = max(0.0, min(hi, self._anim_pos + d_s))
        self._kinetic_pos = max(0.0, min(hi, self._kinetic_pos + d_s))

    def _snap_if_idle(self):
        if not self.is_moving():
            self._view._snap_rest()

    def _auto_tick(self, dt: float):
        view = self._view
        hi = max(0.0, view._total - view._viewport_len())
        self._auto_pos = min(hi, self._auto_pos + self._auto_speed * dt)
        view._set_scroll_min_s(self._auto_pos)
        if self._auto_pos >= hi - 0.01:
            self.stop_auto()
