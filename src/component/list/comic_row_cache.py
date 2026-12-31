"""大视口整画时复用已合成的横排。滚动与绘制回调都不负责合成。"""
from collections import OrderedDict
from typing import NamedTuple

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QTimer, Qt
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtWidgets import QAbstractItemView


class RowTile(NamedTuple):
    """局部重绘仍可读取单卡，实际像素只在整排位图中保留一份。"""
    image: QPixmap
    source: QRectF


def draw_card(painter, pos, tile):
    if isinstance(tile, RowTile):
        painter.drawPixmap(pos, tile.image, tile.source)
    else:
        painter.drawPixmap(pos, tile)


class ComicRowCache:
    # 仅启用经过像素对照的 2x 大视口；每物理像素 4 字节。
    MIN_PIXELS = 5_000_000

    def __init__(self, delegate):
        self._cards = delegate._cardPixmapCache
        self._timer = QTimer(delegate)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._step)
        self._rows = OrderedDict()
        self._building = None
        self._queue = []
        self._replan = False
        self._direction = 0
        self._lastPlan = None
        self.waitingForBudget = False
        self.enabled = True
        self.bytes = 0

    def clear(self):
        self._cancel()
        for plan in list(self._rows):
            self._discard(plan)
        self._direction = 0
        self._lastPlan = None
        self.waitingForBudget = False
        self.bytes = 0

    def _cancel(self):
        try:
            self._timer.stop()
        except RuntimeError:  # 委托的 C++ 对象可能已销毁
            pass
        self._queue.clear()
        self._replan = False
        if self._building is not None:
            plan, image, _ = self._building
            self._removeTiles(image, plan.keys)
            self.bytes -= plan.cost
            self._building = None

    def invalidateLayout(self):
        self._cancel()
        self._lastPlan = None

    def _removeTiles(self, image, keys):
        for key in keys:
            entry = self._cards.get(key)
            if entry and isinstance(entry[0], RowTile) and entry[0].image is image:
                del self._cards[key]

    def _discard(self, plan):
        self._removeTiles(self._rows.pop(plan), plan.keys)
        self.bytes -= plan.cost

    def release(self, owner, needed):
        """只释放已离屏的排和未完成的预取，不从另一可见列表抢占像素。"""
        for plan in list(self._rows):
            if needed <= 0:
                break
            if owner is not None and owner.isVisible():
                idx = owner.model().index(plan.start, 0)
                rect = owner.visualRect(idx)
                rect.setHeight(plan.height)
                if rect.intersects(owner.viewport().rect()):
                    continue
            self._discard(plan)
            needed -= plan.cost
        if needed > 0:
            self._cancel()
        self._lastPlan = None

    def invalidate(self, uid):
        # PurgeCardCacheVersions 已移除旧切片，整排将因键不匹配回退到单卡。
        if self._building and uid in self._building[0].uids:
            self._cancel()
        self._lastPlan = None

    def scroll(self, dy):
        direction = 1 if dy < 0 else -1
        if dy and direction != self._direction:
            self._direction = direction
            self._cancel()
            self._lastPlan = None

    def eligible(self, owner, vp):
        return (self.enabled and vp is not None and vp.devicePixelRatioF() == 2.0
                and vp.width() * vp.height() * 4 >= self.MIN_PIXELS
                and owner.state() == QAbstractItemView.NoState
                and owner.layoutDirection() == Qt.LeftToRight
                and owner.isVisible())

    def schedule(self, owner, vp, force=False):
        # 每滚动约 1/6 屏才重新规划一次。界面变化可主动使计划失效。
        pos = owner.vScrollBar.value()
        if not force and self._lastPlan is not None and abs(pos - self._lastPlan) < vp.height() // 6:
            return
        self._lastPlan = pos
        # 快速跳转时不可继续构建远离当前视口的排。
        if self._building:
            plan = self._building[0]
            first = owner.model().index(plan.start, 0)
            if not owner.visualRect(first).intersects(vp.rect().adjusted(0, -plan.height, 0, plan.height)):
                self._cancel()
            else:
                self._replan = True
        if not self._timer.isActive():
            self._timer.start(0)
        self._queue.clear()

    @staticmethod
    def _line(owner, vp, y):
        # 短卡底部可能留白，从同排任一命中的卡片找到行顶，再沿实际布局取索引。
        # indexAt 也能查到视口外相邻排，无需扫描整个模型或假定索引连续。
        anchor = owner.indexAt(QPoint(0, y))
        if not anchor.isValid():
            if not owner.count():
                return []
            step = max(1, owner.item(0).sizeHint().width())
            for x in range(step, vp.width(), step):
                anchor = owner.indexAt(QPoint(x, y))
                if anchor.isValid():
                    break
            else:
                return []
        rect = owner.visualRect(anchor)
        w, top = rect.width(), rect.top()
        if w <= 0:
            return []
        cells = []
        for x in range(0, vp.width() - w + 1, w):
            idx = owner.indexAt(QPoint(x, top))
            if not idx.isValid():
                break
            r = owner.visualRect(idx)
            if r.x() != x or r.y() != top or r.width() != w or r.height() <= 0:
                return []
            cells.append((idx, r))
        return cells

    @staticmethod
    def blockSize(cols, height, visibleHeight, capacity):
        # 先按典型可见行数估算可同时保留的新旧像素，极大窗口至少两张一段。
        lines = (visibleHeight + height - 1) // height
        spare = capacity - lines * cols
        if spare >= cols:
            return cols
        block = max(2, min((cols + 1) // 2, spare))
        return 2 if block == 3 and cols % 3 == 1 else block

    def _plan(self, owner, vp, dg):
        lines = []
        y = 0
        while y < vp.height():
            cells = self._line(owner, vp, y)
            if not cells:
                break
            bottom = max(r.bottom() for _, r in cells) + 1
            if bottom <= y:
                break
            lines.append(cells)
            y = bottom
        if not lines:
            return []
        center = vp.height() / 2
        ahead = []
        if self._direction:
            edge = y if self._direction > 0 else lines[0][0][1].top() - 1
            ahead = self._line(owner, vp, edge)
            center += self._direction * lines[0][0][1].height() / 4
        lines.sort(key=lambda row: abs(row[0][1].center().y() - center))
        if ahead:
            lines.append(ahead)

        plans = []
        remaining = dg._CARD_CACHE_MAX_BYTES
        slots = dg._CARD_CACHE_MAX
        for cells in lines:
            w = cells[0][1].width()
            cols = len(cells)
            # 预留合成过程中新旧像素共存的空间。宽屏分段，优先用尽量大的连续块。
            h = max(r.height() for _, r in cells)
            cellCost = w * h * 16
            capacity = dg._CARD_CACHE_MAX_BYTES // cellCost
            block = self.blockSize(cols, h, vp.height(), capacity)
            for offset in range(0, cols, block):
                part = cells[offset:offset + block]
                if len(part) < 2 or len(part) > slots:
                    continue
                keys = []
                for idx, r in part:
                    card = owner.GetCardData(idx)
                    if card is None:
                        break
                    if not card.isShiled and card._roundedPixmap is None and (card.url or cells is ahead):
                        if cells is ahead:
                            dg.ScheduleCover(owner, idx, card)
                        continue
                    keys.append(dg.NormalCardKey(card, w, r.height()))
                if len(keys) != len(part):
                    continue
                plan = _Row(tuple(idx.row() for idx, _ in part), offset * w, w,
                            max(r.height() for _, r in part), tuple(keys))
                if plan.cost <= remaining:
                    plans.append(plan)
                    remaining -= plan.cost
                    slots -= len(part)
        return plans

    def _reserve(self, dg, owner, plan):
        # 先回收离屏单卡，给新位图腾出临时空间。不要为了预取挤掉可见卡。
        excess = self.bytes + dg._cardCacheBytes + plan.cost - dg._CARD_CACHE_MAX_BYTES
        if excess > 0:
            vpRect = owner.viewport().rect()
            for key, entry in list(self._cards.items()):
                if not entry[1] or dg._IsRowVisible(owner, vpRect, entry[3], key[0], key[1]):
                    continue
                del self._cards[key]
                dg._cardCacheBytes -= entry[1]
                excess -= entry[1]
                if excess <= 0:
                    break
            if excess > 0:
                return False
        dg.ReclaimHiddenCaches(plan.cost)
        return dg._TotalGlobalCacheBytes() + plan.cost <= dg._GLOBAL_CACHE_MAX_BYTES

    def _step(self):
        dg = self._timer.parent()
        owner = dg.parent()
        if owner is None or owner.itemDelegate() is not dg or not self.eligible(owner, owner.viewport()):
            self.clear()
            return
        if not self._queue and not self._building:
            self._replan = False
            self.waitingForBudget = False
            plans = self._plan(owner, owner.viewport(), dg)
            layouts = {p.geometry for p in plans}
            for old in list(self._rows):
                if old.geometry not in layouts:
                    self._discard(old)
            self._queue = [p for p in plans if p not in self._rows]
            # 即使首个新分段无法分配，也要先完成无需额外空间的原位修复。
            reusable = {p.geometry for p in self._rows}
            self._queue.sort(key=lambda p: p.geometry not in reusable)
        if self._building is None:
            if not self._queue:
                return
            plan = self._queue.pop(0)
            old = next((p for p in self._rows if p.geometry == plan.geometry), None)
            if old is not None:
                # 原位替换变化的格子，其余切片继续服务局部绘制。完成前不允许整排绘制。
                image = self._rows.pop(old)
                self._removeTiles(image, (k for k, new in zip(old.keys, plan.keys) if k != new))
            else:
                if not self._reserve(dg, owner, plan):
                    self.waitingForBudget = True
                    self._queue.clear()
                    return
                image = QPixmap(plan.width * len(plan.keys) * 2, plan.height * 2)
                if image.isNull() or image.depth() != 32:
                    self._queue.clear()
                    return
                image.setDevicePixelRatio(2)
                self.bytes += plan.cost
            self._building = (plan, image, 0)

        plan, image, col = self._building
        idx = owner.model().index(plan.indices[col], 0)
        card = owner.GetCardData(idx)
        key = plan.keys[col]
        height = key[3]
        if card is None or dg.NormalCardKey(card, plan.width, height) != key:
            self.invalidateLayout()
            return
        entry = self._cards.get(key)
        if not (entry and isinstance(entry[0], RowTile) and entry[0].image is image):
            rect = QRect(0, 0, plan.width, height)
            p = QPainter(image)
            try:
                p.translate(col * plan.width, 0)
                pal = dg._GetPalette()
                if height < plan.height:
                    p.fillRect(0, height, plan.width, plan.height - height, pal["bg_base"])
                p.setClipRect(rect)
                if entry is not None:
                    draw_card(p, QPointF(), entry[0])
                else:
                    p.fillRect(rect, pal["bg_base"])
                    dg._RenderCardContent(p, rect, card, pal, 2.0, False)
            finally:
                p.end()
        if col + 1 == len(plan.keys):
            for i, cardKey in enumerate(plan.keys):
                entry = self._cards.get(cardKey)
                if entry is None and len(self._cards) >= dg._CARD_CACHE_MAX:
                    continue
                if entry is not None:
                    dg._cardCacheBytes -= entry[1]
                source = QRectF(i * plan.width * 2, 0, plan.width * 2, cardKey[3] * 2)
                tile = RowTile(image, source)
                self._cards[cardKey] = (tile, 0, -1, plan.indices[i], cardKey[0])
            self._rows[plan] = image
            self._building = None
        else:
            self._building = (plan, image, col + 1)
        if self._building or self._queue or self._replan:
            self._timer.start(0)

    def draw(self, painter, hits):
        drawn = set()
        for plan in list(self._rows):
            first = hits.get(plan.start)
            if first is None:
                continue
            y = first[0].y() + first[6]
            for col, key in enumerate(plan.keys):
                hit = hits.get(plan.indices[col])
                if (not hit or hit[3] != key or hit[0].x() + hit[5] != plan.x + col * plan.width
                        or hit[0].y() + hit[6] != y):
                    break
            else:
                painter.drawPixmap(QPointF(plan.x, y), self._rows[plan])
                self._rows.move_to_end(plan)
                drawn.update(plan.indices)
        return drawn


class _Row(NamedTuple):
    indices: tuple
    x: int
    width: int
    height: int
    keys: tuple

    @property
    def start(self):
        return self.indices[0]

    @property
    def geometry(self):
        return self.indices, self.x, self.width, self.height

    @property
    def cost(self):
        return self.width * self.height * len(self.keys) * 16

    @property
    def uids(self):
        return (key[0] for key in self.keys)
