from PySide6.QtWidgets import QStyledItemDelegate, QStyle, QLineEdit, QStyleOptionViewItem, QToolTip, QAbstractItemView
from PySide6.QtCore import QEvent, QSize, Qt, QRect, QTimer, QModelIndex, Signal
from PySide6.QtGui import QPainter, QIcon, QColor, QHelpEvent, QPixmap
from dataclasses import dataclass, field
from typing import Optional, Callable, List
from pathlib import Path
from models.file_item import FileItem
from models.file_table_model import _name_column_display_value


_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp", ".ico", ".tif", ".tiff"}
_ICON_GRID_MODES = {"xlarge_icons", "large_icons", "medium_icons"}
_ICON_TEXT_LINES = {
    "xlarge_icons": 4,
    "large_icons": 4,
    "medium_icons": 3,
}
_ICON_TILE_SIZES = {
    "xlarge_icons": QSize(292, 332),
    "large_icons": QSize(168, 190),
    "medium_icons": QSize(120, 138),
    "small_icons": QSize(220, 34),
    "list": QSize(220, 30),
}


@dataclass
class ResourceBadge:
    kind: str
    label: str
    tooltip: str
    color: QColor
    rect: QRect = field(default_factory=QRect)
    payload: str = ""


def _file_has_display_alias(file_item: FileItem) -> bool:
    """项目收藏子树内，列表显示名与磁盘真实名不一致。"""
    if not file_item or not getattr(file_item, "in_favorite_project_scope", False):
        return False
    d = (file_item.display_name or "").strip()
    r = (file_item.real_name or "").strip()
    return bool(d) and bool(r) and d != r


class FileListDelegate(QStyledItemDelegate):
    """文件列表代理；第 1 列支持就地编辑（真实文件名）。"""

    alias_marker_clicked = Signal(str)
    tag_badge_clicked = Signal(str, str)
    bundle_badge_clicked = Signal(str, str)
    project_badge_clicked = Signal(str)
    thumbnail_loaded = Signal(str)  # 后台 Shell 缩略图加载完成；上层连接到 viewport().update()

    def __init__(
        self,
        parent=None,
        rename_commit_fn: Optional[Callable[[str, str], None]] = None,
        editor_host=None,
        clipboard_action_for_path: Optional[Callable[[str], Optional[str]]] = None,
        icon_provider=None,
    ):
        super().__init__(parent)
        self._rename_commit_fn = rename_commit_fn
        self._editor_host = editor_host
        self._clipboard_action_for_path = clipboard_action_for_path
        self._icon_size = QSize(24, 24)
        self._density = "standard"
        self._view_mode = "detail"
        self._text_margin = 8
        self._icon_spacing = 8
        self._tag_bar_width = 5
        from utils.icon_provider import IconProvider
        self._icon_provider = icon_provider or IconProvider()
        # 缩略图一期：仅对图片文件做轻量缩略（同步加载小尺寸 QPixmap，按 mtime 缓存）。
        self._thumb_cache: dict = {}
        self._thumb_max_bytes = 12 * 1024 * 1024  # 文件 >12MB 不在 paint 中加载，等后续 phase 2 走后台
        self._thumb_enabled = True
        # 缩略图二期：Windows IShellItemImageFactory 异步缩略，主线程 paint 时只查缓存。
        self._shell_thumb_cache: dict = {}
        self._shell_thumb_failed: set = set()

    def set_density(self, density: str):
        normalized = (density or "standard").strip().lower()
        if normalized not in {"compact", "standard", "comfortable"}:
            normalized = "standard"
        self._density = normalized
        margins = {
            "compact": (6, 6),
            "standard": (8, 8),
            "comfortable": (10, 10),
        }
        self._text_margin, self._icon_spacing = margins[self._density]
        self.set_view_mode(self._view_mode)

    def set_view_mode(self, mode: str):
        self._view_mode = (mode or "detail").strip() or "detail"
        icon_sizes = {
            "xlarge_icons": QSize(256, 256),
            "large_icons": QSize(96, 96),
            "medium_icons": QSize(48, 48),
            "small_icons": QSize(16, 16),
            "list": QSize(16, 16),
            "detail": QSize(16, 16),
            "tiles": QSize(48, 48),
            "content": QSize(32, 32),
            "card": QSize(96, 96),
        }
        multipliers = {"compact": 0.9, "standard": 1.0, "comfortable": 1.15}
        base = icon_sizes.get(self._view_mode, QSize(16, 16))
        scale = multipliers.get(self._density, 1.0)
        self._icon_size = QSize(max(14, int(base.width() * scale)), max(14, int(base.height() * scale)))

    def set_rename_commit_fn(self, fn: Optional[Callable[[str, str], None]]):
        self._rename_commit_fn = fn

    def set_editor_host(self, host):
        self._editor_host = host

    def _resolve_file_item(self, index):
        model = index.model()
        if hasattr(model, "file_item_for_index"):
            try:
                return model.file_item_for_index(index)
            except Exception:
                return None
        source_index = index
        if hasattr(model, "mapToSource") and hasattr(model, "sourceModel"):
            source_index = model.mapToSource(index)
            model = model.sourceModel()
        if hasattr(model, "get_file"):
            return model.get_file(source_index)
        return None

    def paint(self, painter: QPainter, option, index):
        if not isinstance(option, QStyleOptionViewItem):
            option = QStyleOptionViewItem(option)
        self.initStyleOption(option, index)
        painter.save()
        painter.setFont(option.font)
        if self._is_group_header(index):
            self._paint_group_header(painter, option, index)
            painter.restore()
            return
        file_item = self._resolve_file_item(index)
        background_rect = option.rect
        clip = None
        if index.column() == 0 and file_item and self._clipboard_action_for_path:
            clip = self._clipboard_action_for_path(file_item.path)

        if option.state & QStyle.State_Selected:
            painter.fillRect(background_rect, option.palette.highlight())
        else:
            if clip == "copy":
                painter.fillRect(background_rect, QColor("#eff6ff"))
            elif clip == "cut":
                painter.fillRect(background_rect, QColor("#fffbeb"))
            else:
                painter.fillRect(background_rect, option.palette.base())
            if file_item and file_item.tag_color:
                tag_color = QColor(file_item.tag_color)
                if tag_color.isValid():
                    soft_color = QColor(tag_color)
                    soft_color.setAlpha(28)
                    painter.fillRect(background_rect, soft_color)
                    bar_rect = QRect(background_rect.left(), background_rect.top(), self._tag_bar_width, background_rect.height())
                    painter.fillRect(bar_rect, tag_color)

        if clip == "copy":
            painter.fillRect(
                QRect(background_rect.left(), background_rect.top(), 5, background_rect.height()),
                QColor("#2563eb"),
            )
        elif clip == "cut":
            painter.fillRect(
                QRect(background_rect.left(), background_rect.top(), 5, background_rect.height()),
                QColor("#d97706"),
            )

        if index.column() == 0 and file_item:
            icon_rect = self._get_icon_rect(option)
            alias_rect = self._alias_marker_rect(option, file_item, icon_rect)
            badges = self._badge_rects(option, file_item, icon_rect)
            text_rect = self._get_text_rect(option, icon_rect, file_item, badges)
            self._paint_icon(painter, file_item, icon_rect)
            if alias_rect is not None:
                self._paint_alias_marker(painter, option, alias_rect)
            label = _name_column_display_value(file_item)
            if self._view_mode in ("tiles", "content"):
                self._paint_rich_label(painter, option, file_item, label, text_rect)
            else:
                self._paint_text(painter, option, label, text_rect)
            self._paint_resource_badges(painter, option, badges)
        else:
            text_rect = QRect(
                option.rect.left() + self._text_margin,
                option.rect.top() + self._text_margin,
                option.rect.width() - self._text_margin * 2,
                option.rect.height() - self._text_margin * 2,
            )
            text = str(index.data(Qt.DisplayRole) or "")
            self._paint_text(painter, option, text, text_rect)
        painter.restore()

    def sizeHint(self, option, index) -> QSize:
        if not isinstance(option, QStyleOptionViewItem):
            option = QStyleOptionViewItem(option)
        self.initStyleOption(option, index)
        if self._is_group_header(index):
            width = option.rect.width()
            widget = getattr(option, "widget", None)
            try:
                if widget is not None and widget.viewport() is not None:
                    width = widget.viewport().width()
            except Exception:
                pass
            return QSize(max(220, width), max(28, option.fontMetrics.lineSpacing() + 9))
        if self._view_mode in _ICON_GRID_MODES:
            tile = _ICON_TILE_SIZES.get(self._view_mode, QSize(148, 172))
            fi = self._resolve_file_item(index)
            if fi is not None and self._should_expand_icon_text(option):
                width = max(40, tile.width() - 16)
                lines = self._wrap_text_lines(
                    option.fontMetrics,
                    _name_column_display_value(fi),
                    width,
                    self._expanded_icon_line_limit(option.fontMetrics, _name_column_display_value(fi), width),
                )
                text_height = max(1, len(lines)) * option.fontMetrics.lineSpacing() + 8
                min_height = self._icon_size.height() + text_height + 18
                return QSize(tile.width(), max(tile.height(), min_height))
            return tile
        if self._view_mode in ("small_icons", "list"):
            return _ICON_TILE_SIZES.get(self._view_mode, QSize(220, 30))
        if self._view_mode == "tiles":
            return QSize(260, 82)
        if self._view_mode == "content":
            return QSize(420, 66)
        if self._view_mode == "detail":
            height = max(self._icon_size.height() + 8, option.fontMetrics.lineSpacing() + 10, 34)
            return QSize(option.rect.width(), height)
        height = max(self._icon_size.height(), option.fontMetrics.height())
        height += self._text_margin * 2
        return QSize(option.rect.width(), height)

    def _is_group_header(self, index: QModelIndex) -> bool:
        model = index.model() if index.isValid() else None
        if model is not None and hasattr(model, "is_group_header"):
            try:
                return bool(model.is_group_header(index))
            except Exception:
                return False
        return False

    def _paint_group_header(self, painter: QPainter, option, index: QModelIndex):
        rect = option.rect.adjusted(6, 0, -6, 0)
        model = index.model()
        collapsed = False
        try:
            collapsed = bool(model.data(index, int(Qt.ItemDataRole.UserRole) + 303))
        except Exception:
            collapsed = False
        label = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        arrow = ">" if collapsed else "v"
        line_color = QColor("#d9e2ef")
        text_color = QColor("#1f4fa3")
        painter.fillRect(option.rect, option.palette.base())
        painter.setPen(line_color)
        y = option.rect.center().y()
        painter.drawLine(rect.left() + 92, y, rect.right(), y)
        font = option.font
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(text_color)
        painter.drawText(rect, Qt.AlignLeft | Qt.AlignVCenter, f"{arrow}  {label}")

    @staticmethod
    def _select_stem_only(editor: QLineEdit, file_item: Optional[FileItem]):
        """与 Explorer 一致：文件默认仅选中主名（不含扩展名）；文件夹/无扩展则全选。"""
        text = editor.text() or ""
        if not text:
            editor.selectAll()
            return
        if file_item is not None and file_item.is_folder:
            editor.selectAll()
            return
        # 处理多重扩展名时仅去掉最后一段，比如 ``foo.tar.gz`` 选择 ``foo.tar``。
        stem_len = len(text)
        dot = text.rfind(".")
        if dot > 0 and dot < len(text) - 1:
            stem_len = dot
        if stem_len <= 0:
            editor.selectAll()
            return
        editor.setSelection(0, stem_len)

    def createEditor(self, parent, option, index):
        if index.column() != 0 or self._rename_commit_fn is None:
            return super().createEditor(parent, option, index)
        editor = QLineEdit(parent)
        fi = self._resolve_file_item(index)
        if fi:
            editor.setText(fi.real_name or Path(fi.path).name)
        else:
            editor.setText("")
        self._select_stem_only(editor, fi)
        return editor

    def setEditorData(self, editor, index):
        """视图在 openPersistentEditor 后会调用此方法，默认实现会用空/错误的 Edit 数据覆盖 createEditor 中的文本。"""
        if index.column() == 0 and isinstance(editor, QLineEdit) and self._rename_commit_fn is not None:
            fi = self._resolve_file_item(index)
            if fi:
                editor.setText(fi.real_name or Path(fi.path).name)
                self._select_stem_only(editor, fi)
            else:
                super().setEditorData(editor, index)
            return
        super().setEditorData(editor, index)

    def setModelData(self, editor, model, index):
        if index.column() != 0 or self._rename_commit_fn is None:
            return super().setModelData(editor, model, index)
        fi = self._resolve_file_item(index)
        if not fi:
            return
        text = editor.text()
        old_base = fi.real_name or Path(fi.path).name
        if text == old_base:
            # 由视图 closePersistentEditor 在提交结束后统一关闭，避免重入再次 close
            return
        old_path = fi.path
        # 重命名会刷新列表模型，若在 Qt 提交/销毁编辑器栈内同步执行易导致崩溃，推迟到下一轮事件循环
        QTimer.singleShot(0, lambda p=old_path, t=text: self._rename_commit_fn(p, t))
        self.commitData.emit(editor)

    def updateEditorGeometry(self, editor, option, index):
        if index.column() == 0 and isinstance(editor, QLineEdit):
            editor.setGeometry(option.rect.adjusted(2, 2, -2, -2))
        else:
            super().updateEditorGeometry(editor, option, index)

    def _get_icon_rect(self, option) -> QRect:
        if self._view_mode in _ICON_GRID_MODES:
            lines = _ICON_TEXT_LINES.get(self._view_mode, 3)
            label_height = max(option.fontMetrics.lineSpacing() * lines + 8, 28)
            icon_extent = min(
                self._icon_size.height(),
                max(16, option.rect.height() - label_height - 10),
            )
            x = option.rect.left() + max(0, (option.rect.width() - icon_extent) // 2)
            y = option.rect.top() + max(6, (option.rect.height() - label_height - icon_extent) // 2)
            return QRect(x, y, icon_extent, icon_extent)
        x = option.rect.left() + self._text_margin + self._tag_bar_width
        y = option.rect.top() + (option.rect.height() - self._icon_size.height()) // 2
        return QRect(x, y, self._icon_size.width(), self._icon_size.height())

    def _alias_marker_rect(self, option, file_item: FileItem, icon_rect: QRect) -> Optional[QRect]:
        if not _file_has_display_alias(file_item):
            return None
        w, h = 22, min(22, max(16, option.rect.height() - 6))
        y = option.rect.top() + (option.rect.height() - h) // 2
        x = icon_rect.right() + self._icon_spacing
        return QRect(x, y, w, h)

    def _paint_alias_marker(self, painter: QPainter, option, rect: QRect):
        painter.save()
        painter.setBrush(Qt.BrushStyle.NoBrush)
        pen = (
            option.palette.highlightedText().color()
            if (option.state & QStyle.State_Selected)
            else option.palette.text().color()
        )
        painter.setPen(pen)
        f = painter.font()
        f.setPointSize(max(11, f.pointSize()))
        painter.setFont(f)
        painter.drawText(rect, Qt.AlignCenter, "🔁")
        painter.restore()

    def _get_text_rect(
        self,
        option,
        icon_rect: QRect,
        file_item: Optional[FileItem] = None,
        badges: Optional[List[ResourceBadge]] = None,
    ) -> QRect:
        if self._view_mode in _ICON_GRID_MODES:
            top = icon_rect.bottom() + 4
            bottom = option.rect.bottom() - 6
            if self._should_expand_icon_text(option) and file_item is not None:
                width = max(40, option.rect.width() - 16)
                line_limit = self._expanded_icon_line_limit(
                    option.fontMetrics,
                    _name_column_display_value(file_item),
                    width,
                )
                bottom = max(bottom, top + option.fontMetrics.lineSpacing() * line_limit + 8)
            return QRect(
                option.rect.left() + 8,
                top,
                max(40, option.rect.width() - 16),
                max(option.fontMetrics.height() + 4, bottom - top + 1),
            )
        x = icon_rect.right() + self._icon_spacing
        if file_item is not None and _file_has_display_alias(file_item):
            x += 22 + 4
        vertical_margin = 3 if self._view_mode == "detail" else self._text_margin
        badge_left = min((badge.rect.left() for badge in badges or []), default=option.rect.right() + 1)
        right = min(option.rect.right() - self._text_margin, badge_left - 6)
        width = right - x
        height = option.rect.height() - vertical_margin * 2
        return QRect(x, option.rect.top() + vertical_margin, max(width, 40), height)
        y = option.rect.top() + self._text_margin
        right_reserved = 0
        if file_item is not None:
            if file_item.bundle_enabled:
                right_reserved += 40  # 包 badge
            if file_item.primary_tag and file_item.tag_color:
                right_reserved += 84  # 标签 badge
            if getattr(file_item, "is_project_favorite", False) and file_item.is_folder:
                right_reserved += 32  # 项 badge
        width = option.rect.right() - x - self._text_margin - right_reserved
        height = option.rect.height() - self._text_margin * 2
        return QRect(x, y, max(width, 40), height)

    def _paint_icon(self, painter: QPainter, file_item: FileItem, icon_rect: QRect):
        # 优先尝试缩略图：仅对启用项 + 图片文件 + 大图标视图（card/list 较高 row）加载，避免详情视图常态加载图片成本
        if self._thumb_enabled and not file_item.is_folder:
            pix = self._maybe_get_image_thumb(file_item, icon_rect.size())
            if pix is not None and not pix.isNull():
                target = pix.scaled(
                    icon_rect.size(),
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
                tx = icon_rect.left() + (icon_rect.width() - target.width()) // 2
                ty = icon_rect.top() + (icon_rect.height() - target.height()) // 2
                painter.drawPixmap(tx, ty, target)
                return
            # 二期 Shell 缩略图：覆盖视频/Office/PDF 等系统注册的 thumbnail provider。
            shell_pix = self._maybe_get_shell_thumb(file_item, icon_rect.size())
            if shell_pix is not None and not shell_pix.isNull():
                target = shell_pix.scaled(
                    icon_rect.size(),
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
                tx = icon_rect.left() + (icon_rect.width() - target.width()) // 2
                ty = icon_rect.top() + (icon_rect.height() - target.height()) // 2
                painter.drawPixmap(tx, ty, target)
                return
        icon = self._get_file_icon(file_item)
        if icon:
            icon.paint(painter, icon_rect)

    def _maybe_get_shell_thumb(self, file_item: FileItem, target_size: QSize) -> Optional[QPixmap]:
        """二期：通过 IShellItemImageFactory 异步取系统缩略图；命中缓存才返回。"""
        if target_size.height() < 48:
            return None
        path = file_item.path or ""
        if not path:
            return None
        try:
            from utils.shell_thumbnail import is_supported_for_shell_thumb, request as request_shell_thumb
        except Exception:
            return None
        if not is_supported_for_shell_thumb(path):
            return None
        # 跳过图片：图片走一期同步加载（更轻量）。
        ext = (Path(path).suffix or "").lower()
        if ext in _IMAGE_EXTS:
            return None
        try:
            mtime = int(file_item.modified_time.timestamp()) if file_item.modified_time else 0
        except Exception:
            mtime = 0
        size_bucket = max(64, min(target_size.height(), 256))
        cache_key = (path, mtime, size_bucket)
        if cache_key in self._shell_thumb_cache:
            return self._shell_thumb_cache[cache_key]
        if cache_key in self._shell_thumb_failed:
            return None
        # 提交异步请求；当 worker 完成时通过回调写回缓存并 emit thumbnail_loaded。
        try:
            request_shell_thumb(
                path,
                size_bucket,
                lambda p, pix, key=cache_key: self._on_shell_thumb_done(key, pix),
            )
        except Exception:
            self._shell_thumb_failed.add(cache_key)
        return None

    def _on_shell_thumb_done(self, cache_key, pixmap):
        if pixmap is None or pixmap.isNull():
            self._shell_thumb_failed.add(cache_key)
        else:
            if len(self._shell_thumb_cache) > 800:
                self._shell_thumb_cache.clear()
            self._shell_thumb_cache[cache_key] = pixmap
        try:
            path = cache_key[0] if isinstance(cache_key, tuple) else ""
            if path:
                self.thumbnail_loaded.emit(path)
        except Exception:
            pass

    def _maybe_get_image_thumb(self, file_item: FileItem, target_size: QSize) -> Optional[QPixmap]:
        if target_size.height() < 28:
            return None
        path = file_item.path or ""
        if not path:
            return None
        ext = (Path(path).suffix or "").lower()
        if ext not in _IMAGE_EXTS:
            return None
        try:
            mtime = int(file_item.modified_time.timestamp()) if file_item.modified_time else 0
        except Exception:
            mtime = 0
        size_bucket = max(48, target_size.height())
        cache_key = (path, mtime, size_bucket)
        cached = self._thumb_cache.get(cache_key)
        if cached is not None:
            return cached if not cached.isNull() else None
        try:
            if file_item.size and int(file_item.size) > self._thumb_max_bytes:
                self._thumb_cache[cache_key] = QPixmap()
                return None
        except Exception:
            pass
        pix = QPixmap()
        try:
            ok = pix.load(path)
        except Exception:
            ok = False
        if not ok or pix.isNull():
            self._thumb_cache[cache_key] = QPixmap()
            return None
        scaled = pix.scaled(
            QSize(size_bucket, size_bucket),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        if len(self._thumb_cache) > 600:
            self._thumb_cache.clear()
        self._thumb_cache[cache_key] = scaled
        return scaled

    def _paint_text(self, painter: QPainter, option, text: str, text_rect: QRect):
        pen = option.palette.highlightedText().color() if (option.state & QStyle.State_Selected) else option.palette.text().color()
        painter.setPen(pen)
        if self._view_mode in _ICON_GRID_MODES:
            normal_lines = _ICON_TEXT_LINES.get(self._view_mode, 3)
            line_limit = (
                self._expanded_icon_line_limit(option.fontMetrics, text or "", text_rect.width())
                if self._should_expand_icon_text(option)
                else normal_lines
            )
            lines = self._wrap_text_lines(option.fontMetrics, text or "", text_rect.width(), line_limit)
            y = text_rect.top()
            line_height = option.fontMetrics.lineSpacing()
            for line in lines:
                line_rect = QRect(text_rect.left(), y, text_rect.width(), line_height)
                painter.drawText(line_rect, Qt.AlignHCenter | Qt.AlignTop, line)
                y += line_height
        else:
            elided = option.fontMetrics.elidedText(text or "", Qt.TextElideMode.ElideRight, max(0, text_rect.width()))
            painter.drawText(text_rect, Qt.AlignLeft | Qt.AlignVCenter, elided)

    def _should_expand_icon_text(self, option) -> bool:
        state = option.state
        return bool(
            state & QStyle.State_Selected
            or state & QStyle.State_MouseOver
            or state & QStyle.State_HasFocus
        )

    def _expanded_icon_line_limit(self, metrics, text: str, width: int) -> int:
        if not text:
            return _ICON_TEXT_LINES.get(self._view_mode, 3)
        line_height = max(1, metrics.lineSpacing())
        max_lines_by_height = max(4, min(12, 240 // line_height))
        estimated = max(1, len(self._wrap_text_lines(metrics, text, width, 99)))
        return min(max_lines_by_height, max(_ICON_TEXT_LINES.get(self._view_mode, 3), estimated))

    def _wrap_text_lines(self, metrics, text: str, width: int, max_lines: int) -> list:
        text = text or ""
        width = max(16, int(width or 16))
        max_lines = max(1, int(max_lines or 1))
        lines = []
        cur = ""
        last_break = -1
        for ch in text:
            candidate = cur + ch
            if ch in " _-.()[]{}":
                last_break = len(candidate)
            if not cur or metrics.horizontalAdvance(candidate) <= width:
                cur = candidate
                continue
            if last_break > 0 and last_break < len(candidate):
                line = candidate[:last_break].rstrip()
                rest = candidate[last_break:].lstrip()
                lines.append(line)
                cur = rest
            else:
                lines.append(cur)
                cur = ch
            last_break = -1
            if len(lines) >= max_lines:
                break
        if len(lines) < max_lines and cur:
            lines.append(cur)
        if len(lines) > max_lines:
            lines = lines[:max_lines]
        if lines:
            consumed = "".join(lines)
            if len(consumed) < len(text) or len(lines) == max_lines and metrics.horizontalAdvance(lines[-1]) > width:
                lines[-1] = metrics.elidedText(lines[-1], Qt.TextElideMode.ElideRight, width)
        return lines or [""]

    def _paint_rich_label(self, painter: QPainter, option, file_item: FileItem, text: str, text_rect: QRect):
        primary_pen = option.palette.highlightedText().color() if (option.state & QStyle.State_Selected) else option.palette.text().color()
        secondary_pen = option.palette.highlightedText().color() if (option.state & QStyle.State_Selected) else QColor("#667085")
        primary_font = option.font
        primary_font.setBold(False)
        painter.setFont(primary_font)
        painter.setPen(primary_pen)
        first_line = option.fontMetrics.elidedText(text or "", Qt.TextElideMode.ElideRight, max(0, text_rect.width()))
        first_rect = QRect(text_rect.left(), text_rect.top(), text_rect.width(), option.fontMetrics.height() + 2)
        painter.drawText(first_rect, Qt.AlignLeft | Qt.AlignVCenter, first_line)

        if getattr(file_item, "virtual_kind", "") == "drive":
            bar_rect = QRect(text_rect.left(), first_rect.bottom() + 4, min(190, text_rect.width()), 8)
            self._paint_drive_usage(painter, option, file_item, bar_rect)
            secondary_font = option.font
            secondary_font.setPointSize(max(8, secondary_font.pointSize() - 1))
            painter.setFont(secondary_font)
            painter.setPen(secondary_pen)
            free = self._format_capacity(getattr(file_item, "drive_free", 0))
            total = self._format_capacity(getattr(file_item, "drive_total", 0))
            capacity = f"{free} \u53ef\u7528\uff0c\u5171 {total}" if total else ""
            if capacity:
                cap_rect = QRect(
                    text_rect.left(),
                    bar_rect.bottom() + 2,
                    text_rect.width(),
                    max(0, text_rect.bottom() - bar_rect.bottom() - 1),
                )
                cap_line = option.fontMetrics.elidedText(capacity, Qt.TextElideMode.ElideRight, max(0, cap_rect.width()))
                painter.drawText(cap_rect, Qt.AlignLeft | Qt.AlignTop, cap_line)
            return

        meta_parts = []
        if file_item.is_folder:
            meta_parts.append(getattr(file_item, "shell_type_desc", "") or "\u6587\u4ef6\u5939")
        else:
            meta_parts.append(
                getattr(file_item, "shell_type_desc", "")
                or getattr(file_item, "file_type", "")
                or ""
            )
            try:
                meta_parts.append(file_item.get_size_str())
            except Exception:
                pass
        if self._view_mode == "content":
            try:
                meta_parts.append(file_item.get_modified_time_str())
            except Exception:
                pass
        meta = "  ".join([part for part in meta_parts if part])
        if not meta:
            return
        secondary_font = option.font
        secondary_font.setPointSize(max(8, secondary_font.pointSize() - 1))
        painter.setFont(secondary_font)
        painter.setPen(secondary_pen)
        second_rect = QRect(
            text_rect.left(),
            first_rect.bottom() + 2,
            text_rect.width(),
            max(0, text_rect.bottom() - first_rect.bottom() - 1),
        )
        second_line = option.fontMetrics.elidedText(meta, Qt.TextElideMode.ElideRight, max(0, second_rect.width()))
        painter.drawText(second_rect, Qt.AlignLeft | Qt.AlignTop, second_line)

    @staticmethod
    def _format_capacity(value: int) -> str:
        try:
            size = float(value)
        except Exception:
            size = 0.0
        if size <= 0:
            return ""
        for unit in ("B", "KB", "MB", "GB", "TB", "PB"):
            if size < 1024.0 or unit == "PB":
                return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} B"
            size /= 1024.0
        return ""

    def _paint_drive_usage(self, painter: QPainter, option, file_item: FileItem, rect: QRect):
        if rect.width() <= 0 or rect.height() <= 0:
            return
        ratio = max(0.0, min(1.0, float(getattr(file_item, "drive_used_ratio", 0.0) or 0.0)))
        border = QColor("#b8c2cc")
        fill = QColor("#1f8fdb") if ratio < 0.9 else QColor("#d93025")
        background = QColor("#f1f5f9")
        if option.state & QStyle.State_Selected:
            background = QColor(option.palette.highlightedText().color())
            background.setAlpha(55)
        painter.save()
        painter.setPen(border)
        painter.setBrush(background)
        painter.drawRect(rect)
        inner = rect.adjusted(1, 1, -1, -1)
        used = QRect(inner.left(), inner.top(), int(inner.width() * ratio), inner.height())
        painter.fillRect(used, fill)
        painter.restore()

    def _badge_specs(self, file_item: FileItem) -> List[ResourceBadge]:
        badges: List[ResourceBadge] = []
        if getattr(file_item, "in_favorite_project_scope", False):
            tooltip = "项目内资源"
            if getattr(file_item, "is_project_favorite", False):
                tooltip = "项目收藏根目录"
            real = (getattr(file_item, "real_name", "") or "").strip()
            display = (getattr(file_item, "display_name", "") or "").strip()
            if real and display and real != display:
                tooltip = f"{tooltip}\n显示名: {display}\n真实名: {real}"
            badges.append(ResourceBadge("project", "项", tooltip, QColor("#4f46e5"), payload=file_item.path or ""))
        tag = (getattr(file_item, "primary_tag", "") or "").strip()
        if tag:
            color = QColor(getattr(file_item, "tag_color", "") or "#93c5fd")
            if not color.isValid():
                color = QColor("#93c5fd")
            badges.append(ResourceBadge("tag", tag.split("/")[-1][:8] or "标", f"标签: {tag}", color, payload=tag))
        if getattr(file_item, "bundle_enabled", False):
            bundle_type = (getattr(file_item, "bundle_type", "") or "").strip()
            label = bundle_type[:6] if bundle_type else "包"
            tooltip = f"结构化包: {bundle_type or '未设置类型'}"
            payload = getattr(file_item, "bundle_payload", {}) or {}
            if isinstance(payload, dict) and payload:
                summary = []
                for key, value in list(payload.items())[:4]:
                    if value not in ("", None, [], {}):
                        summary.append(f"{key}: {value}")
                if summary:
                    tooltip += "\n" + "\n".join(summary)
            badges.append(ResourceBadge("bundle", label, tooltip, QColor("#f59e0b"), payload=bundle_type))
        return badges

    def _badge_rects(self, option, file_item: FileItem, icon_rect: Optional[QRect] = None) -> List[ResourceBadge]:
        specs = self._badge_specs(file_item)
        if not specs:
            return []
        if self._view_mode in _ICON_GRID_MODES:
            right = option.rect.right() - 7
            top = option.rect.top() + 7
            out = []
            for spec in reversed(specs):
                w = 22
                spec.rect = QRect(right - w + 1, top, w, 20)
                right = spec.rect.left() - 3
                out.append(spec)
            return list(reversed(out))

        x_min = option.rect.left() + 70
        if icon_rect is not None:
            x_min = icon_rect.right() + self._icon_spacing + 118
            if _file_has_display_alias(file_item):
                x_min += 26
        row_h = option.rect.height()
        compact = option.rect.width() < 360 or self._view_mode in ("small_icons", "list", "detail")
        badge_h = min(22, max(16, row_h - 8))
        y = option.rect.top() + (row_h - badge_h) // 2
        right = option.rect.right() - 6
        placed: List[ResourceBadge] = []
        for spec in reversed(specs):
            if compact:
                w = 22 if spec.kind != "tag" else min(54, max(22, option.fontMetrics.horizontalAdvance(spec.label) + 14))
            else:
                w = min(84, max(28, option.fontMetrics.horizontalAdvance(spec.label) + 18))
            if right - w < x_min:
                continue
            spec.rect = QRect(right - w + 1, y, w, badge_h)
            right = spec.rect.left() - 4
            placed.append(spec)
        return list(reversed(placed))

    def _paint_resource_badges(self, painter: QPainter, option, badges: List[ResourceBadge]):
        if not badges:
            return
        painter.save()
        selected = bool(option.state & QStyle.State_Selected)
        for badge in badges:
            rect = badge.rect
            if rect.isNull() or rect.width() <= 0:
                continue
            color = QColor(badge.color)
            if not color.isValid():
                color = QColor("#dbeafe")
            fill = QColor(color)
            fill.setAlpha(210 if selected else 52)
            border = QColor(color)
            border.setAlpha(220)
            painter.setBrush(fill)
            painter.setPen(border)
            painter.drawRoundedRect(rect, 5, 5)
            text_color = option.palette.highlightedText().color() if selected else QColor("#1f2937")
            painter.setPen(text_color)
            label = badge.label
            if rect.width() <= 24 and len(label) > 1:
                label = {"tag": "标", "bundle": "包", "project": "项"}.get(badge.kind, label[:1])
            label = option.fontMetrics.elidedText(label, Qt.TextElideMode.ElideRight, max(0, rect.width() - 6))
            painter.drawText(rect.adjusted(3, 0, -3, 0), Qt.AlignCenter, label)
        painter.restore()

    def _badge_at(self, option, file_item: FileItem, icon_rect: QRect, pos) -> Optional[ResourceBadge]:
        for badge in self._badge_rects(option, file_item, icon_rect):
            if badge.rect.contains(pos):
                return badge
        return None

    def _paint_project_favorite_badge(self, painter: QPainter, option, file_item: FileItem):
        tag_off = 122 if file_item.bundle_enabled else 82
        w, h = 26, max(16, option.rect.height() - 10)
        top = option.rect.top() + (option.rect.height() - h) // 2
        left = option.rect.right() - tag_off - w - 4
        badge_rect = QRect(left, top, w, h)
        painter.setBrush(QColor("#e0e7ff"))
        painter.setPen(QColor("#4338ca"))
        painter.drawRoundedRect(badge_rect, 5, 5)
        painter.setPen(QColor("#312e81"))
        painter.drawText(badge_rect, Qt.AlignCenter, "项")

    def _paint_tag_badge(self, painter: QPainter, option, tag_text: str, color_hex: str, has_bundle: bool = False):
        right_offset = 122 if has_bundle else 82
        badge_rect = QRect(option.rect.right() - right_offset, option.rect.top() + 5, 76, option.rect.height() - 10)
        fill = QColor(color_hex) if color_hex else QColor("#dcdcdc")
        if not fill.isValid():
            fill = QColor("#dcdcdc")
        painter.setBrush(fill)
        painter.setPen(Qt.NoPen)
        painter.drawRoundedRect(badge_rect, 6, 6)
        painter.setPen(QColor("#222"))
        painter.drawText(badge_rect, Qt.AlignCenter, tag_text.split("/")[-1][:8])

    def _paint_bundle_badge(self, painter: QPainter, option):
        badge_rect = QRect(option.rect.right() - 38, option.rect.top() + 6, 30, option.rect.height() - 12)
        painter.setBrush(QColor("#fef3c7"))
        painter.setPen(QColor("#d97706"))
        painter.drawRoundedRect(badge_rect, 5, 5)
        painter.setPen(QColor("#92400e"))
        painter.drawText(badge_rect, Qt.AlignCenter, "包")

    def _get_file_icon(self, file_item: FileItem) -> Optional[QIcon]:
        shell_key = getattr(file_item, "shell_icon_key", "") or ""
        if shell_key:
            return self._icon_provider.get_shell_icon(shell_key)
        if getattr(file_item, "virtual_kind", "") == "drive":
            return self._icon_provider.get_shell_icon("drive")
        if file_item.is_folder:
            return self._icon_provider.get_folder_icon()
        cache = getattr(self, "_path_icon_cache", None)
        if cache is None:
            cache = {}
            self._path_icon_cache = cache
        path = file_item.path or ""
        suffix = cache.get(path) if path else None
        if suffix is None:
            suffix = Path(path).suffix.lower() if path else ""
            if path:
                if len(cache) > 4096:
                    cache.clear()
                cache[path] = suffix
        return self._icon_provider.get_file_icon(suffix)

    def editorEvent(self, event, model, option, index) -> bool:
        if self._is_group_header(index):
            try:
                etype = event.type()
            except Exception:
                etype = None
            if etype == QEvent.Type.MouseButtonRelease and hasattr(model, "toggle_group_at_row"):
                return bool(model.toggle_group_at_row(index.row()))
            return True
        # 让 🔁 alias 标记成为可交互入口：点击后发射信号，由上层决定后续动作（如打开重命名/属性面板）。
        try:
            etype = event.type()
        except Exception:
            etype = None
        if etype == QEvent.Type.MouseButtonRelease and index.column() == 0:
            try:
                pos = event.pos()
            except Exception:
                pos = None
            if pos is not None:
                if not isinstance(option, QStyleOptionViewItem):
                    option = QStyleOptionViewItem(option)
                self.initStyleOption(option, index)
                fi = self._resolve_file_item(index)
                if fi is not None:
                    icon_rect = self._get_icon_rect(option)
                    badge = self._badge_at(option, fi, icon_rect, pos)
                    if badge is not None:
                        if badge.kind == "tag":
                            self.tag_badge_clicked.emit(fi.path or "", badge.payload or badge.label)
                        elif badge.kind == "bundle":
                            self.bundle_badge_clicked.emit(fi.path or "", badge.payload or "")
                        elif badge.kind == "project":
                            self.project_badge_clicked.emit(fi.path or "")
                        return True
                if fi is not None and _file_has_display_alias(fi):
                    icon_rect = self._get_icon_rect(option)
                    ar = self._alias_marker_rect(option, fi, icon_rect)
                    if ar is not None and ar.contains(pos):
                        self.alias_marker_clicked.emit(fi.path or "")
                        return True
        return super().editorEvent(event, model, option, index)

    def helpEvent(self, event: QHelpEvent, view: QAbstractItemView, option, index: QModelIndex) -> bool:
        if not isinstance(event, QHelpEvent):
            return super().helpEvent(event, view, option, index)
        if self._is_group_header(index):
            return False
        if index.column() != 0:
            return super().helpEvent(event, view, option, index)
        if not isinstance(option, QStyleOptionViewItem):
            option = QStyleOptionViewItem(option)
        self.initStyleOption(option, index)
        fi = self._resolve_file_item(index)
        if fi is not None:
            icon_rect = self._get_icon_rect(option)
            badge = self._badge_at(option, fi, icon_rect, event.pos())
            if badge is not None:
                QToolTip.showText(event.globalPos(), badge.tooltip, view)
                return True
            badges = self._badge_rects(option, fi, icon_rect)
            text_rect = self._get_text_rect(option, icon_rect, fi, badges)
            label = _name_column_display_value(fi)
            if text_rect.contains(event.pos()) and option.fontMetrics.horizontalAdvance(label or "") > text_rect.width():
                QToolTip.showText(event.globalPos(), label, view)
                return True
        if not fi or not _file_has_display_alias(fi):
            if fi is not None and self._view_mode in _ICON_GRID_MODES:
                icon_rect = self._get_icon_rect(option)
                text_rect = self._get_text_rect(option, icon_rect, fi)
                if text_rect.contains(event.pos()):
                    QToolTip.showText(event.globalPos(), _name_column_display_value(fi), view)
                    return True
            return super().helpEvent(event, view, option, index)
        icon_rect = self._get_icon_rect(option)
        ar = self._alias_marker_rect(option, fi, icon_rect)
        if ar is None or not ar.contains(event.pos()):
            if self._view_mode in _ICON_GRID_MODES:
                text_rect = self._get_text_rect(option, icon_rect, fi)
                if text_rect.contains(event.pos()):
                    QToolTip.showText(event.globalPos(), _name_column_display_value(fi), view)
                    return True
            return super().helpEvent(event, view, option, index)
        real = (fi.real_name or Path(fi.path).name or "").strip() or "(空)"
        tip = f"磁盘上的真实名：{real}"
        QToolTip.showText(event.globalPos(), tip, view)
        return True
