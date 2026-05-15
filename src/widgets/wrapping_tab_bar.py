# -*- coding: utf-8 -*-
from __future__ import annotations

import json

from PySide6.QtCore import QMimeData, QPoint, QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QDrag, QIcon, QMouseEvent, QPainter, QPaintEvent, QPen
from PySide6.QtWidgets import QApplication, QMenu, QSizePolicy, QStyle, QStyleOptionTab, QTabBar


class WrappingTabBar(QTabBar):
    RESOURCE_TAB_MIME = "application/x-openlm-resource-tab"
    tabPayloadDropped = Signal(dict, int, str)
    externalTabMoveCompleted = Signal(int)
    groupHeaderClicked = Signal(str)
    groupHeaderContextMenuRequested = Signal(str, QPoint)
    tabDroppedToGroup = Signal(int, str)
    tabDraggedOutOfGroup = Signal(int)

    """Multi-row wrapping tab bar with same-row priority and custom drag reordering.

    设计要点（与 Windows Explorer / Edge 多行 tab 类似）：

    - 同一行优先排布；当宽度不足时再换到下一行
    - 自定义拖动排序（QTabWidget.setMovable 在多行布局下与 QStyle 动画冲突）
    - 关闭按钮**自绘** + 命中区，避免 QTabBar 内部 layoutTabs 把 child close 按钮拉回
      横向流位置（这是导致"标题位置与 tab 不匹配"的根因）
    - paintEvent 按"行内列位置"赋 ``opt.position``，每行 tab 都有完整外框
    """

    def __init__(self, parent=None, tab_width: int = 128):
        super().__init__(parent)
        self._density = "standard"
        self._min_tab_width = 88
        self._tab_width = max(self._min_tab_width, int(tab_width))
        self._tab_height = 28
        self._row_spacing = 2
        self._h_gap = 4
        self._close_btn_size = 16
        self._close_btn_pad = 4
        self._rects: dict[int, QRect] = {}
        self._tab_bg_colors: dict[int, QColor] = {}
        self._tab_fg_colors: dict[int, QColor] = {}

        self._press_pos: QPoint | None = None
        self._press_idx: int = -1
        self._dragging: bool = False
        self._suppress_click: bool = False
        self._hover_close_idx: int = -1
        self._press_close_idx: int = -1
        self._tab_drag_exporter = None
        self._group_provider = None
        self._group_headers: list[dict] = []

        self.setExpanding(False)
        self.setUsesScrollButtons(False)
        self.setElideMode(Qt.TextElideMode.ElideMiddle)
        self.setDrawBase(False)
        self.setMovable(False)  # 我们自己实现拖动排序
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMouseTracking(True)
        self.setAcceptDrops(True)

    # ------------------------------------------------------------------
    # 配置
    # ------------------------------------------------------------------
    def set_tab_width(self, width: int):
        self._tab_width = max(self._min_tab_width, int(width))
        self._rebuild_layout()

    def set_density(self, density: str):
        normalized = (density or "standard").strip().lower()
        if normalized == "normal":
            normalized = "standard"
        if normalized not in {"compact", "standard", "comfortable"}:
            normalized = "standard"
        self._density = normalized
        profile = {
            "compact": {"tab_h": 24, "min_w": 80},
            "standard": {"tab_h": 28, "min_w": 88},
            "comfortable": {"tab_h": 32, "min_w": 98},
        }[self._density]
        self._tab_height = profile["tab_h"]
        self._min_tab_width = profile["min_w"]
        self._tab_width = max(self._min_tab_width, self._tab_width)
        self._rebuild_layout()

    def set_tab_drag_exporter(self, callback) -> None:
        self._tab_drag_exporter = callback
    def set_group_provider(self, callback) -> None:
        self._group_provider = callback
        self._rebuild_layout()

    def set_tab_colors(self, index: int, background: str = "", foreground: str = "") -> None:
        bg = QColor(background) if background else QColor()
        fg = QColor(foreground) if foreground else QColor()
        if bg.isValid():
            self._tab_bg_colors[index] = bg
        else:
            self._tab_bg_colors.pop(index, None)
        if fg.isValid():
            self._tab_fg_colors[index] = fg
            self.setTabTextColor(index, fg)
        else:
            self._tab_fg_colors.pop(index, None)
            self.setTabTextColor(index, QColor())
        self.update()

    def tabSizeHint(self, index: int) -> QSize:
        _ = index
        return QSize(self._tab_width, self._tab_height)

    def minimumTabSizeHint(self, index: int) -> QSize:
        _ = index
        return QSize(self._min_tab_width, self._tab_height)

    # ------------------------------------------------------------------
    # 布局计算
    # ------------------------------------------------------------------
    def _available_width(self) -> int:
        # 父级（QTabWidget）的宽度通常 ≥ tab bar 宽度（QStyle 用 sizeHint().width() 作为
        # bar 宽，形成"鸡生蛋"），所以始终取 max(self.width(), parent.width())。
        w = self.width()
        parent = self.parentWidget()
        if parent is not None:
            try:
                pw = int(parent.width())
                if pw > w:
                    w = pw
            except Exception:
                pass
        return max(int(w), self._min_tab_width)

    def _columns_for_width(self, width: int, count: int | None = None) -> int:
        if self._min_tab_width <= 0:
            return 1
        preferred_slot = self._tab_width + self._h_gap
        if preferred_slot <= 0:
            return 1
        available = max(int(width), self._min_tab_width)
        cols = max(1, (available + self._h_gap) // preferred_slot)
        if count is not None:
            cols = min(max(1, int(count)), cols)
        if count is not None and cols < int(count):
            used = cols * self._tab_width + max(0, cols - 1) * self._h_gap
            leftover = available - used
            candidate_cols = cols + 1
            candidate_width = self._tab_width_for_columns(available, candidate_cols)
            if leftover >= self._min_tab_width and candidate_width >= self._min_tab_width:
                cols = candidate_cols
        return max(1, cols)

    def _tab_width_for_columns(self, width: int, cols: int) -> int:
        cols = max(1, int(cols))
        available = max(int(width), self._min_tab_width)
        gaps = max(0, cols - 1) * self._h_gap
        fit_width = (available - gaps) // cols
        return max(self._min_tab_width, min(self._tab_width, int(fit_width)))

    def _layout_metrics(self, width: int | None = None, count: int | None = None) -> tuple[int, int]:
        count = self.count() if count is None else max(0, int(count))
        available = self._available_width() if width is None else max(int(width), self._min_tab_width)
        cols = self._columns_for_width(available, count if count > 0 else 1)
        return cols, self._tab_width_for_columns(available, cols)

    def _row_tab_widths(self, available: int, row_count: int, base_width: int) -> list[int]:
        row_count = max(1, int(row_count))
        base_width = max(self._min_tab_width, int(base_width))
        used = row_count * base_width + max(0, row_count - 1) * self._h_gap
        blank = max(0, int(available) - used)
        if not (0 < blank < self._min_tab_width):
            return [base_width] * row_count
        extra, remainder = divmod(blank, row_count)
        return [
            base_width + extra + (1 if col < remainder else 0)
            for col in range(row_count)
        ]

    def _layout_rects(self) -> dict[int, QRect]:
        count = self.count()
        if count <= 0:
            return {}
        avail = self._available_width()
        cols, tab_width = self._layout_metrics(avail, count)
        rects: dict[int, QRect] = {}
        for row_start in range(0, count, cols):
            row = row_start // cols
            row_count = min(cols, count - row_start)
            widths = self._row_tab_widths(avail, row_count, tab_width)
            x = 0
            y = row * (self._tab_height + self._row_spacing)
            for col, width in enumerate(widths):
                idx = row_start + col
                rects[idx] = QRect(x, y, width, self._tab_height)
                x += width + self._h_gap
        return rects

    def _rows_for_count(self, count: int, width: int) -> int:
        if count <= 0:
            return 1
        cols, _ = self._layout_metrics(width, count)
        return ((count - 1) // cols) + 1

    def _expected_height(self) -> int:
        rows = self._rows_for_count(self.count(), self._available_width())
        return rows * self._tab_height + max(0, rows - 1) * self._row_spacing

    def _expected_height_for_width(self, width: int) -> int:
        rows = self._rows_for_count(self.count(), max(int(width), self._min_tab_width))
        return rows * self._tab_height + max(0, rows - 1) * self._row_spacing

    def _row_layout_for_index(self, idx: int) -> tuple[int, int]:
        """返回 (col_in_row, total_in_row)，用于按行内列位置赋 opt.position。"""
        cols, _ = self._layout_metrics(self._available_width(), self.count())
        col = idx % cols
        row_start = (idx // cols) * cols
        total_in_row = min(cols, self.count() - row_start)
        return col, max(1, total_in_row)

    def _close_rect(self, idx: int) -> QRect:
        rect = self._rects.get(idx)
        if rect is None or rect.isEmpty():
            return QRect()
        size = self._close_btn_size
        x = rect.right() - self._close_btn_pad - size + 1
        y = rect.top() + (rect.height() - size) // 2
        return QRect(x, y, size, size)

    def _title_rect(self, idx: int) -> QRect:
        """标题文本可绘制区域：始终是 tabRect 的子矩形，不受 Qt 内部布局影响。

        左侧 8px padding；右侧为关闭按钮预留 ``close_size + close_pad*2 + 4``；
        上下保持与 tabRect 相同高度，文本垂直居中由 alignment 控制。
        """
        rect = self._rects.get(idx)
        if rect is None or rect.isEmpty():
            return QRect()
        left_pad = 8
        right_reserved = self._close_btn_size + self._close_btn_pad * 2 + 4
        title = rect.adjusted(left_pad, 0, -right_reserved, 0)
        if title.width() <= 0:
            return QRect()
        return title

    def _close_hit(self, pos: QPoint) -> int:
        for i in range(self.count()):
            r = self._close_rect(i)
            if not r.isEmpty() and r.contains(pos):
                return i
        return -1

    def _rebuild_layout(self):
        self._rects = self._layout_rects()
        self._group_headers = self._layout_group_headers()
        target_h = self._expected_height()
        if self.minimumHeight() != target_h or self.maximumHeight() != target_h:
            # 强制 QTabWidget 给出我们需要的高度
            self.setMinimumHeight(target_h)
            self.setMaximumHeight(target_h)
        self._reposition_tab_buttons()
        self.updateGeometry()
        self.update()

    def _reposition_tab_buttons(self):
        """让 LeftSide 自定义按钮（如未来 pin 标记）跟随多行 rect。

        关闭按钮已自绘并在 ``tabInserted`` 中通过 ``setTabButton(idx, RightSide, None)``
        从 QTabBar 子控件层移除，无需再在此处摆放，避免与 Qt 内部 layoutTabs 来回拉锯。
        """
        for i in range(self.count()):
            btn = self.tabButton(i, QTabBar.ButtonPosition.LeftSide)
            if btn is None:
                continue
            rect = self._rects.get(i)
            if rect is None or rect.isEmpty():
                continue
            bw = max(btn.sizeHint().width(), 12)
            bh = max(btn.sizeHint().height(), 12)
            bx = rect.left() + 4
            by = rect.top() + (rect.height() - bh) // 2
            btn.resize(bw, bh)
            btn.move(bx, by)
            btn.raise_()

    def _disable_native_close_button(self, idx: int) -> None:
        """移除 QTabBar 内置关闭按钮，防止 layoutTabs 把它拉到横向流位置。"""
        for side in (QTabBar.ButtonPosition.RightSide, QTabBar.ButtonPosition.LeftSide):
            btn = self.tabButton(idx, side)
            if btn is None:
                continue
            # LeftSide 留给未来 pin 等自定义 widget；只清掉默认的 RightSide close 按钮
            if side == QTabBar.ButtonPosition.RightSide:
                try:
                    self.setTabButton(idx, side, None)
                except Exception:
                    pass

    def _layout_group_headers(self) -> list[dict]:
        if self._group_provider is None:
            return []
        headers: list[dict] = []
        for idx in range(self.count()):
            rect = self._rects.get(idx)
            if rect is None:
                continue
            meta = self._group_provider(idx) or {}
            gid = str(meta.get("group_id") or "").strip()
            if not gid:
                continue
            if headers and headers[-1]["group_id"] == gid:
                headers[-1]["end"] = idx
                headers[-1]["rect"] = headers[-1]["rect"].united(rect)
            else:
                headers.append({"group_id": gid, "title": str(meta.get("group_name") or gid), "color": str(meta.get("group_bg_color") or ""), "start": idx, "end": idx, "rect": QRect(rect)})
        return headers

    # ------------------------------------------------------------------
    # Qt 重写
    # ------------------------------------------------------------------
    def sizeHint(self) -> QSize:
        # QStyle::SE_TabWidgetTabBar 用 sizeHint().width() 作为 tab bar 实际宽度，
        # 因此必须返回父级 QTabWidget 的宽度，否则 bar 始终被压成 _tab_width。
        avail = self._available_width()
        h = self._expected_height_for_width(avail)
        return QSize(max(avail, self._tab_width), h)

    def minimumSizeHint(self) -> QSize:
        return QSize(self._min_tab_width, self._tab_height)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, w: int) -> int:
        return self._expected_height_for_width(w)

    def tabRect(self, index: int) -> QRect:
        if not self._rects or index not in self._rects:
            self._rects = self._layout_rects()
        return self._rects.get(index, QRect())

    def tabAt(self, pos: QPoint) -> int:
        if not self._rects:
            self._rects = self._layout_rects()
        for idx, rect in self._rects.items():
            if rect.contains(pos):
                return idx
        return -1

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._rebuild_layout()

    def tabInserted(self, index: int):
        super().tabInserted(index)
        self._disable_native_close_button(index)
        self._rebuild_layout()

    def tabRemoved(self, index: int):
        super().tabRemoved(index)
        self._rebuild_layout()

    def tabLayoutChange(self):
        super().tabLayoutChange()
        self._rebuild_layout()

    def leaveEvent(self, event):
        if self._hover_close_idx != -1:
            self._hover_close_idx = -1
            self.update()
        super().leaveEvent(event)

    def paintEvent(self, event: QPaintEvent):
        _ = event
        if not self._rects:
            self._rects = self._layout_rects()

        p = QPainter(self)
        try:
            for idx in range(self.count()):
                rect = self._rects.get(idx)
                if rect is None or rect.isEmpty():
                    continue
                opt = QStyleOptionTab()
                self.initStyleOption(opt, idx)
                opt.rect = rect

                # 按行内列位置赋 opt.position，让每行 tab 都画完整圆角与左右边框，
                # 避免 QStyle 把"中间索引但行末尾"的 tab 当作 Middle 漏画外框。
                col, total_in_row = self._row_layout_for_index(idx)
                if total_in_row == 1:
                    opt.position = QStyleOptionTab.OnlyOneTab
                elif col == 0:
                    opt.position = QStyleOptionTab.Beginning
                elif col == total_in_row - 1:
                    opt.position = QStyleOptionTab.End
                else:
                    opt.position = QStyleOptionTab.Middle

                # 关键：清空 opt.text，避免 QStyle 在 CE_TabBarTabShape 中按内部布局
                # 顺带绘制标题；同时不再调用 CE_TabBarTabLabel——标题改由 _paint_tab_title
                # 在裁剪到 _title_rect 的画布上自绘，彻底杜绝标题溢出 tab 框。
                opt.text = ""
                opt.icon = QIcon()

                self.style().drawControl(QStyle.ControlElement.CE_TabBarTabShape, opt, p, self)
                self._paint_custom_tab_background(p, idx, rect, opt)
                self._paint_tab_title(p, idx, opt)

            # 自绘关闭按钮，放在所有 tab shape/title 之后
            self._paint_close_buttons(p)
            self._paint_group_headers(p)
        finally:
            p.end()

    def _paint_group_headers(self, p: QPainter) -> None:
        p.save()
        try:
            for header in self._group_headers:
                rect = header["rect"].adjusted(0, 0, 0, 0)
                top = QRect(rect.left(), rect.top(), rect.width(), 4)
                color = QColor(header.get("color") or "#60a5fa")
                p.fillRect(top, color)
                label_rect = QRect(rect.left() + 6, rect.top() + 4, min(120, rect.width() - 10), 14)
                p.setPen(QColor("#1f2937"))
                p.drawText(label_rect, int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), header.get("title", ""))
        finally:
            p.restore()

    def _paint_custom_tab_background(self, p: QPainter, idx: int, rect: QRect, opt: QStyleOptionTab) -> None:
        color = self._tab_bg_colors.get(idx)
        if color is None or not color.isValid():
            return
        p.save()
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            fill = QColor(color)
            if not (opt.state & QStyle.StateFlag.State_Selected):
                fill.setAlpha(min(fill.alpha(), 210))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(fill)
            p.drawRoundedRect(rect.adjusted(2, 2, -2, -2), 4, 4)
        finally:
            p.restore()

    def _paint_tab_title(self, p: QPainter, idx: int, opt: QStyleOptionTab) -> None:
        """在 ``_title_rect(idx)`` 中自绘标题，并 setClipRect 强制裁剪。"""
        title_rect = self._title_rect(idx)
        if title_rect.isEmpty():
            return
        raw_text = self.tabText(idx) or ""
        if not raw_text:
            return
        p.save()
        try:
            p.setClipRect(title_rect)
            metrics = p.fontMetrics()
            elided = metrics.elidedText(raw_text, Qt.TextElideMode.ElideMiddle, title_rect.width())
            color = self.tabTextColor(idx)
            if not color.isValid():
                # fallback：用 styleOption 调色板里的文本色
                color = opt.palette.color(self.foregroundRole())
            pen = p.pen()
            pen.setColor(color)
            p.setPen(pen)
            p.drawText(
                title_rect,
                int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft),
                elided,
            )
        finally:
            p.restore()

    def _paint_close_buttons(self, p: QPainter) -> None:
        p.save()
        try:
            for idx in range(self.count()):
                cr = self._close_rect(idx)
                if cr.isEmpty():
                    continue
                hover = (idx == self._hover_close_idx) or (idx == self._press_close_idx)
                if hover:
                    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                    bg = QColor(0, 0, 0, 28) if idx != self._press_close_idx else QColor(0, 0, 0, 56)
                    p.setBrush(bg)
                    p.setPen(Qt.PenStyle.NoPen)
                    p.drawRoundedRect(cr.adjusted(0, 0, 0, 0), 3, 3)
                # 画 X：两条对角线
                p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                pen = QPen(self.palette().windowText().color())
                pen.setWidthF(1.4)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                p.setPen(pen)
                inset = 4
                inner = cr.adjusted(inset, inset, -inset, -inset)
                p.drawLine(inner.topLeft(), inner.bottomRight())
                p.drawLine(inner.topRight(), inner.bottomLeft())
        finally:
            p.restore()

    # ------------------------------------------------------------------
    # 鼠标事件 - 关闭命中优先 / 自定义选中 / 拖动 / 中键关闭
    # ------------------------------------------------------------------
    def mousePressEvent(self, event: QMouseEvent):
        if event.button() == Qt.MouseButton.RightButton:
            gid = self._group_at(event.pos())
            if gid:
                self.groupHeaderContextMenuRequested.emit(gid, self.mapToGlobal(event.pos()))
                event.accept()
                return
        if event.button() == Qt.MouseButton.LeftButton:
            gid = self._group_at(event.pos())
            if gid:
                self.groupHeaderClicked.emit(gid)
                event.accept()
                return
            close_hit = self._close_hit(event.pos())
            if close_hit >= 0:
                self._press_close_idx = close_hit
                self._press_pos = None
                self._press_idx = -1
                self._dragging = False
                self.update()
                event.accept()
                return
            idx = self.tabAt(event.pos())
            self._press_pos = QPoint(event.pos())
            self._press_idx = idx
            self._dragging = False
            self._suppress_click = False
            if idx >= 0:
                self.setCurrentIndex(idx)
            event.accept()
            return
        if event.button() == Qt.MouseButton.MiddleButton:
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent):
        # 实时更新 hover 状态
        new_hover = self._close_hit(event.pos())
        if new_hover != self._hover_close_idx:
            self._hover_close_idx = new_hover
            self.setCursor(
                Qt.CursorShape.PointingHandCursor
                if new_hover >= 0
                else Qt.CursorShape.ArrowCursor
            )
            self.update()

        # 在按下关闭按钮过程中不进入拖动逻辑
        if self._press_close_idx >= 0:
            event.accept()
            return

        if (
            self._press_pos is not None
            and self._press_idx >= 0
            and (event.buttons() & Qt.MouseButton.LeftButton)
        ):
            delta = (event.pos() - self._press_pos).manhattanLength()
            if not self._dragging and delta >= QApplication.startDragDistance():
                self._dragging = True
            if self._dragging:
                if self._press_idx >= 0 and not self.rect().contains(event.pos()):
                    self.tabDraggedOutOfGroup.emit(self._press_idx)
                if not self.rect().adjusted(-16, -16, 16, 16).contains(event.pos()):
                    self._start_external_drag()
                    event.accept()
                    return
                target = self.tabAt(event.pos())
                if target < 0:
                    target = self._closest_tab_index(event.pos())
                if target >= 0 and target != self._press_idx:
                    self.moveTab(self._press_idx, target)
                    self._press_idx = target
                    self._suppress_click = True
                    self._rebuild_layout()
                event.accept()
                return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent):
        if event.button() == Qt.MouseButton.MiddleButton:
            idx = self.tabAt(event.pos())
            if idx >= 0:
                self.tabCloseRequested.emit(idx)
            event.accept()
            return
        if event.button() == Qt.MouseButton.LeftButton:
            # 关闭按钮释放：仍在原命中区才触发关闭
            if self._press_close_idx >= 0:
                idx = self._press_close_idx
                self._press_close_idx = -1
                released_on = self._close_hit(event.pos())
                self.update()
                if released_on == idx:
                    # 注意：tabCloseRequested 接收方通常会 removeTab，
                    # 后续布局会经 tabRemoved → _rebuild_layout 自动刷新
                    self.tabCloseRequested.emit(idx)
                event.accept()
                return

            was_dragging = self._dragging
            press_idx = self._press_idx
            self._press_pos = None
            self._press_idx = -1
            self._dragging = False
            if was_dragging or self._suppress_click:
                self._suppress_click = False
                self._rebuild_layout()
                event.accept()
                return
            idx = self.tabAt(event.pos())
            if idx >= 0 and idx == press_idx:
                self.setCurrentIndex(idx)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def dragEnterEvent(self, event):
        if event.mimeData().hasFormat(self.RESOURCE_TAB_MIME):
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        if event.mimeData().hasFormat(self.RESOURCE_TAB_MIME):
            gid = self._group_at(self._event_pos(event))
            if gid:
                event.setDropAction(Qt.DropAction.MoveAction)
                event.accept()
                return
            action = self._drop_action_for_event(event)
            event.setDropAction(action)
            event.accept()
            return
        super().dragMoveEvent(event)

    def dropEvent(self, event):
        if not event.mimeData().hasFormat(self.RESOURCE_TAB_MIME):
            super().dropEvent(event)
            return
        payload = self._decode_tab_payload(event.mimeData())
        if not payload:
            event.ignore()
            return
        target_index = self._drop_index_for_pos(self._event_pos(event))
        if payload.get("source_tab_bar_id") == str(id(self)):
            source_index = int(payload.get("source_tab_index", -1))
            if 0 <= source_index < self.count():
                if target_index > source_index:
                    target_index -= 1
                target_index = max(0, min(self.count() - 1, target_index))
                if target_index != source_index:
                    self.moveTab(source_index, target_index)
                    self._rebuild_layout()
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
            return
        action = self._drop_action_for_event(event, payload)
        self.tabPayloadDropped.emit(payload, target_index, "copy" if action == Qt.DropAction.CopyAction else "move")
        event.setDropAction(action)
        event.accept()

    def _event_pos(self, event) -> QPoint:
        if hasattr(event, "position"):
            try:
                return event.position().toPoint()
            except Exception:
                pass
        return event.pos()

    def _drop_action_for_event(self, event, payload: dict | None = None):
        if payload is not None and not bool(payload.get("can_move", True)):
            return Qt.DropAction.CopyAction
        modifiers = event.keyboardModifiers() if hasattr(event, "keyboardModifiers") else QApplication.keyboardModifiers()
        return Qt.DropAction.CopyAction if modifiers & Qt.KeyboardModifier.ControlModifier else Qt.DropAction.MoveAction

    def _drop_index_for_pos(self, pos: QPoint) -> int:
        idx = self.tabAt(pos)
        if idx < 0:
            return self.count()
        rect = self.tabRect(idx)
        if rect.isValid() and pos.x() > rect.center().x():
            return min(self.count(), idx + 1)
        return idx

    def _decode_tab_payload(self, mime: QMimeData) -> dict:
        try:
            raw = bytes(mime.data(self.RESOURCE_TAB_MIME)).decode("utf-8")
            payload = json.loads(raw)
            return payload if isinstance(payload, dict) else {}
        except Exception:
            return {}

    def _start_external_drag(self) -> None:
        if self._tab_drag_exporter is None or self._press_idx < 0:
            return
        try:
            payload = self._tab_drag_exporter(self._press_idx)
        except Exception:
            payload = None
        if not isinstance(payload, dict):
            return
        payload.setdefault("source_tab_index", self._press_idx)
        payload["source_tab_bar_id"] = str(id(self))
        payload.setdefault("can_move", self.count() > 1)
        mime = QMimeData()
        mime.setData(self.RESOURCE_TAB_MIME, json.dumps(payload, ensure_ascii=False).encode("utf-8"))
        drag = QDrag(self)
        drag.setMimeData(mime)
        supported = Qt.DropAction.CopyAction
        default = Qt.DropAction.CopyAction
        if payload.get("can_move", True):
            supported = Qt.DropAction.CopyAction | Qt.DropAction.MoveAction
            default = Qt.DropAction.MoveAction
        result = drag.exec(supported, default)
        idx = self._press_idx
        self._press_pos = None
        self._press_idx = -1
        self._dragging = False
        self._suppress_click = True
        self._rebuild_layout()
        if result == Qt.DropAction.MoveAction and payload.get("can_move", True):
            self.externalTabMoveCompleted.emit(idx)

    def _closest_tab_index(self, pos: QPoint) -> int:
        if not self._rects:
            return -1
        best_idx = -1
        best_dist = None
        for idx, rect in self._rects.items():
            cx = rect.center().x()
            cy = rect.center().y()
            dx = pos.x() - cx
            dy = pos.y() - cy
            dist = dx * dx + dy * dy
            if best_dist is None or dist < best_dist:
                best_dist = dist
                best_idx = idx
        return best_idx

    def _group_at(self, pos: QPoint) -> str:
        for header in self._group_headers:
            if header["rect"].contains(pos):
                return header.get("group_id", "")
        return ""
        gid = self._group_at(self._event_pos(event))
        if gid:
            src = int(payload.get("source_tab_index", -1))
            self.tabDroppedToGroup.emit(src, gid)
            event.setDropAction(Qt.DropAction.MoveAction)
            event.accept()
            return
