import os
import re
import sys
from html import escape
from pathlib import Path

from PySide6.QtCore import (
    QEvent,
    QMimeData,
    QObject,
    QPoint,
    Qt,
    QModelIndex,
    QPersistentModelIndex,
    QRunnable,
    QTimer,
    QThreadPool,
    QUrl,
    Signal,
    QRect,
    QSize,
    QItemSelection,
    QItemSelectionModel,
)
from PySide6.QtGui import QAction, QColor, QCursor, QDrag, QPainter, QPen
from PySide6.QtWidgets import (
    QApplication,
    QAbstractItemView,
    QCompleter,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListView,
    QMenu,
    QPushButton,
    QRubberBand,
    QStackedWidget,
    QTableView,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

sys.path.insert(0, str(Path(__file__).parent.parent))
from models.explorer_group_model import ExplorerGroupModel
from models.file_sort_filter_proxy_model import FileSortFilterProxyModel, parse_filter_query
from models.file_table_model import EXPLORER_COLUMN_PRESETS, FileTableModel
from models.resource_tab_state import normalize_filter_config
from signals.file_manager_signals import FileManagerSignals
from services.drop_action_policy import DropActionPolicy
from widgets.file_list_delegate import FileListDelegate
from widgets.tree_context_menu import TreeContextMenu
from utils.icon_provider import IconProvider
from services.ui_work_scheduler import UiWorkScheduler
from services.shortcut_registry import ShortcutRegistry
from utils.native_shell_menu import (
    NATIVE_MENU_AVAILABLE,
    NativeMenuCallOutcome,
    RESULT_APP,
    RESULT_DISMISS,
    RESULT_SHELL,
    show_native_menu,
    show_native_menu_guarded,
)
from utils.special_paths import is_this_pc_path
from utils.performance_metrics import PerformanceMetrics
from services.shell_menu_policy import shell_menu_policy


EXPLORER_VIEW_MODES = (
    "xlarge_icons",
    "large_icons",
    "medium_icons",
    "small_icons",
    "list",
    "detail",
    "tiles",
    "content",
)
EXPLORER_ICON_VIEW_MODES = {"xlarge_icons", "large_icons", "medium_icons"}
EXPLORER_SINGLE_COLUMN_VIEW_MODES = {
    "xlarge_icons",
    "large_icons",
    "medium_icons",
    "small_icons",
    "list",
    "tiles",
    "content",
}


class _SelectionSizeDispatcher(QObject):
    delivered = Signal(int, int, int, int)  # generation, count, total_size, visible


class _SelectionSizeWorker(QRunnable):
    def __init__(self, generation: int, paths: list[str], visible: int, dispatcher: _SelectionSizeDispatcher):
        super().__init__()
        self.setAutoDelete(True)
        self._generation = int(generation)
        self._paths = list(paths or [])
        self._visible = int(visible)
        self._dispatcher = dispatcher

    def run(self):
        total_size = 0
        for path in self._paths:
            try:
                if path and os.path.isfile(path):
                    total_size += os.path.getsize(path)
            except OSError:
                continue
        try:
            self._dispatcher.delivered.emit(self._generation, len(self._paths), int(total_size), self._visible)
        except Exception:
            pass


def normalize_explorer_view_mode(mode: str) -> str:
    mode = (mode or "detail").strip() or "detail"
    if mode == "card":
        mode = "large_icons"
    return mode if mode in EXPLORER_VIEW_MODES else "detail"


def normalize_resource_density(density: str) -> str:
    normalized = (density or "standard").strip().lower()
    if normalized == "normal":
        normalized = "standard"
    return normalized if normalized in {"compact", "standard", "comfortable"} else "standard"


class DraggableTableView(QTableView):
    """Table view with file drag/drop、橡皮筋框选、中键新标签。"""

    file_drop_requested = Signal(list, QPoint, str)
    zoom_requested = Signal(int)
    space_pressed = Signal()
    space_released = Signal()
    middle_click_folder = Signal(str)

    def __init__(self, path_provider, parent=None):
        super().__init__(parent)
        self._path_provider = path_provider
        self._file_item_resolver = None
        self._drag_start_pos = None
        self._rubber_selecting = False
        self._rubber_origin = QPoint()
        self._rubber_band = None
        self._empty_state_provider = None
        # 框选 Esc 回滚：开始橡皮筋时缓存原 selection，Esc 时恢复。
        self._rubber_initial_selection = None
        self._rubber_initial_current = None
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.viewport().setAcceptDrops(True)
        self.setAlternatingRowColors(True)
        self.setEditTriggers(QTableView.EditTrigger.NoEditTriggers)
        self.viewport().installEventFilter(self)

    def set_empty_state_provider(self, provider):
        """provider() -> dict|None；返回 ``{"title": str, "hint": str}`` 时绘制空状态。"""
        self._empty_state_provider = provider

    def eventFilter(self, watched, event):
        # 在视口（viewport）上绘制空状态文案，避免和 paintEvent 中网格冲突。
        if watched is self.viewport() and event.type() == QEvent.Type.Paint:
            super_result = super().eventFilter(watched, event)
            self._maybe_paint_empty_state()
            return super_result
        return super().eventFilter(watched, event)

    def _maybe_paint_empty_state(self):
        provider = self._empty_state_provider
        if provider is None:
            return
        try:
            info = provider()
        except Exception:
            info = None
        if not info:
            return
        title = (info.get("title") if isinstance(info, dict) else "") or ""
        hint = (info.get("hint") if isinstance(info, dict) else "") or ""
        if not title and not hint:
            return
        painter = QPainter(self.viewport())
        try:
            painter.setRenderHint(QPainter.Antialiasing, True)
            rect = self.viewport().rect().adjusted(24, 32, -24, -32)
            title_color = QColor("#475569")
            hint_color = QColor("#94a3b8")
            font = painter.font()
            title_font = self.font()
            title_font.setPointSize(max(12, title_font.pointSize() + 2))
            title_font.setBold(True)
            painter.setFont(title_font)
            painter.setPen(QPen(title_color))
            title_rect = QRect(rect.left(), rect.top(), rect.width(), rect.height() // 2)
            painter.drawText(title_rect, Qt.AlignHCenter | Qt.AlignBottom, title)
            hint_font = self.font()
            hint_font.setPointSize(max(9, hint_font.pointSize()))
            painter.setFont(hint_font)
            painter.setPen(QPen(hint_color))
            hint_rect = QRect(rect.left(), title_rect.bottom() + 8, rect.width(), rect.height() // 2)
            painter.drawText(hint_rect, Qt.AlignHCenter | Qt.AlignTop | Qt.TextWordWrap, hint)
            painter.setFont(font)
        finally:
            painter.end()

    def set_file_item_resolver(self, resolver):
        """Callable(proxy_index) -> FileItem | None; required for多行拖放与框选。"""
        self._file_item_resolver = resolver

    def _viewport_pos(self, event) -> QPoint:
        """indexAt / visualRect 使用视口坐标；用全局坐标映射避免坐标系不一致。"""
        return self.viewport().mapFromGlobal(event.globalPosition().toPoint())

    def mousePressEvent(self, event):
        vp_pos = self._viewport_pos(event)
        if event.button() == Qt.MouseButton.MiddleButton:
            idx = self.indexAt(vp_pos)
            if idx.isValid() and self._file_item_resolver:
                fi = self._file_item_resolver(idx)
                if fi and fi.is_folder and fi.path:
                    self.middle_click_folder.emit(fi.path)
            event.accept()
            return
        if event.button() == Qt.MouseButton.LeftButton:
            idx = self.indexAt(vp_pos)
            if not idx.isValid():
                self._rubber_selecting = True
                self._rubber_origin = QPoint(vp_pos)
                self._drag_start_pos = None
                self._snapshot_selection_for_rubber()
                if not (event.modifiers() & Qt.KeyboardModifier.ControlModifier):
                    self.clearSelection()
                if self._rubber_band is not None:
                    self._rubber_band.hide()
                    self._rubber_band.deleteLater()
                self._rubber_band = QRubberBand(QRubberBand.Shape.Rectangle, self.viewport())
                self._rubber_band.setGeometry(QRect(self._rubber_origin, QSize()).normalized())
                self._rubber_band.show()
                self.setFocus(Qt.FocusReason.MouseFocusReason)
                event.accept()
                return
            self._drag_start_pos = vp_pos
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._rubber_selecting and self._rubber_band is not None:
            cur = self._viewport_pos(event)
            rect = QRect(self._rubber_origin, cur).normalized()
            self._rubber_band.setGeometry(rect)
            self._apply_rubber_selection(rect, event.modifiers())
            event.accept()
            return
        if not (event.buttons() & Qt.MouseButton.LeftButton) or self._drag_start_pos is None:
            super().mouseMoveEvent(event)
            return
        cur_vp = self._viewport_pos(event)
        if (cur_vp - self._drag_start_pos).manhattanLength() < QApplication.startDragDistance():
            super().mouseMoveEvent(event)
            return

        selected_paths = self._get_selected_paths()
        if not selected_paths:
            super().mouseMoveEvent(event)
            return

        drag = QDrag(self)
        mime = QMimeData()
        mime.setText("\n".join(selected_paths))
        mime.setUrls([QUrl.fromLocalFile(path) for path in selected_paths])
        meta_payload = self._build_drag_meta_payload(selected_paths)
        if meta_payload:
            try:
                from PySide6.QtCore import QByteArray
                mime.setData("application/x-openlm-meta", QByteArray(meta_payload))
            except Exception:
                pass
        drag.setMimeData(mime)
        drag.exec(Qt.CopyAction | Qt.MoveAction, Qt.MoveAction)
        self._drag_start_pos = None

    def _build_drag_meta_payload(self, paths: list) -> bytes:
        """为同应用内拖拽收集元数据（tags/bundle/收藏属性等），用于跨标签/项目复制时合并。

        失败或无信息时返回 b""，调用方将不写入 meta MIME 段，避免污染外部应用剪贴板。
        """
        if not paths:
            return b""
        items = []
        try:
            model = self.model()
            row_to_path = {}
            if model is not None:
                for row in range(model.rowCount()):
                    idx = model.index(row, 0)
                    if not idx.isValid():
                        continue
                    fi = self._file_item_resolver(idx) if self._file_item_resolver else None
                    if fi and fi.path:
                        row_to_path[fi.path] = fi
            for p in paths:
                fi = row_to_path.get(p)
                if not fi:
                    continue
                items.append({
                    "path": p,
                    "tags": list(fi.tags or []),
                    "primary_tag": fi.primary_tag or "",
                    "tag_color": fi.tag_color or "",
                    "bundle_enabled": bool(fi.bundle_enabled),
                    "bundle_type": fi.bundle_type or "",
                    "bundle_payload": dict(fi.bundle_payload or {}),
                    "display_name": fi.display_name or "",
                    "real_name": fi.real_name or "",
                    "object_id": fi.object_id or "",
                    "is_project_favorite": bool(getattr(fi, "is_project_favorite", False)),
                    "in_favorite_project_scope": bool(getattr(fi, "in_favorite_project_scope", False)),
                    "is_folder": bool(fi.is_folder),
                })
        except Exception:
            items = []
        if not items:
            return b""
        try:
            import json
            return json.dumps(
                {"source_app": "openlm", "version": 1, "items": items},
                ensure_ascii=False,
            ).encode("utf-8")
        except Exception:
            return b""

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._rubber_selecting:
            self._rubber_selecting = False
            if self._rubber_band is not None:
                self._rubber_band.hide()
                self._rubber_band.deleteLater()
                self._rubber_band = None
            # 释放后丢弃快照，确认提交新的 selection。
            self._rubber_initial_selection = None
            self._rubber_initial_current = None
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def _snapshot_selection_for_rubber(self):
        """开始框选前快照当前 selection / current index，Esc 时用于回滚。"""
        try:
            sm = self.selectionModel()
            if sm is None:
                self._rubber_initial_selection = None
                self._rubber_initial_current = None
                return
            sel = sm.selection()
            self._rubber_initial_selection = QItemSelection(sel) if sel is not None else QItemSelection()
            cur = sm.currentIndex()
            self._rubber_initial_current = cur if (cur is not None and cur.isValid()) else None
        except Exception:
            self._rubber_initial_selection = None
            self._rubber_initial_current = None

    def _cancel_rubber_band(self) -> bool:
        """Esc 时回滚框选：恢复初始 selection 并隐藏橡皮筋。返回是否真的取消了一次进行中的框选。"""
        if not self._rubber_selecting:
            return False
        self._rubber_selecting = False
        if self._rubber_band is not None:
            self._rubber_band.hide()
            self._rubber_band.deleteLater()
            self._rubber_band = None
        try:
            sm = self.selectionModel()
            if sm is not None:
                sm.clearSelection()
                if self._rubber_initial_selection is not None and not self._rubber_initial_selection.isEmpty():
                    sm.select(self._rubber_initial_selection, QItemSelectionModel.SelectionFlag.Select)
                if self._rubber_initial_current is not None and self._rubber_initial_current.isValid():
                    sm.setCurrentIndex(
                        self._rubber_initial_current,
                        QItemSelectionModel.SelectionFlag.NoUpdate,
                    )
        except Exception:
            pass
        self._rubber_initial_selection = None
        self._rubber_initial_current = None
        return True

    def _apply_rubber_selection(self, rect_norm: QRect, modifiers):
        model = self.model()
        sm = self.selectionModel()
        if model is None or sm is None:
            return
        sel = QItemSelection()
        last_col = max(0, model.columnCount() - 1)
        name_col = 0
        for row in range(model.rowCount()):
            idx_name = model.index(row, name_col)
            if not idx_name.isValid():
                continue
            vr = self.visualRect(idx_name)
            if vr.isEmpty() and last_col != name_col:
                vr = self.visualRect(model.index(row, 0))
            if vr.isEmpty():
                continue
            if vr.intersects(rect_norm):
                sel.select(model.index(row, 0), model.index(row, last_col))
        if sel.isEmpty():
            return
        if modifiers & Qt.KeyboardModifier.ControlModifier:
            sm.select(sel, QItemSelectionModel.SelectionFlag.Select)
        else:
            sm.clearSelection()
            sm.select(sel, QItemSelectionModel.SelectionFlag.Select)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls() or event.mimeData().hasText():
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        if event.mimeData().hasUrls() or event.mimeData().hasText():
            event.acceptProposedAction()
            return
        super().dragMoveEvent(event)

    def dropEvent(self, event):
        src_paths = []
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                if url.isLocalFile():
                    src_paths.append(url.toLocalFile())
        if not src_paths and event.mimeData().hasText():
            text = event.mimeData().text() or ""
            for line in text.splitlines():
                line = line.strip().strip('"')
                if line:
                    src_paths.append(line)

        if src_paths:
            valid_paths = [p for p in src_paths if os.path.exists(p)]
            if valid_paths:
                target_dir = self._resolve_drop_target_dir(event.position().toPoint())
                action = self._infer_drop_action(event.keyboardModifiers(), valid_paths, target_dir)
                # 记录同应用内拖拽元数据，便于上层在跨标签/项目复制时合并 tags/bundle/收藏属性。
                meta_items = self._extract_drop_meta_items(event.mimeData())
                if meta_items:
                    try:
                        self.setProperty("_last_drop_meta_items", meta_items)
                    except Exception:
                        pass
                self.file_drop_requested.emit(valid_paths, event.position().toPoint(), action)
                event.setDropAction(Qt.DropAction.CopyAction if action == "copy" else Qt.DropAction.MoveAction)
                event.accept()
                return
        super().dropEvent(event)

    @staticmethod
    def _extract_drop_meta_items(mime_data) -> list:
        """从 mime 中读取同应用拖拽元数据。外部应用拖入时返回空列表。"""
        try:
            if not mime_data.hasFormat("application/x-openlm-meta"):
                return []
            raw = bytes(mime_data.data("application/x-openlm-meta"))
            if not raw:
                return []
            import json
            payload = json.loads(raw.decode("utf-8", errors="ignore"))
            if not isinstance(payload, dict):
                return []
            if payload.get("source_app") != "openlm":
                return []
            items = payload.get("items") or []
            return list(items) if isinstance(items, list) else []
        except Exception:
            return []

    def _resolve_drop_target_dir(self, position: QPoint) -> str:
        """Best-effort target folder under the drop position, fallback to current dir."""
        index = self.indexAt(position)
        if index.isValid() and self._file_item_resolver is not None:
            file_item = self._file_item_resolver(index)
            if file_item and file_item.is_folder and file_item.path:
                return file_item.path
        try:
            return self._path_provider() or ""
        except Exception:
            return ""

    @staticmethod
    def _drop_drive_key(path: str) -> str:
        return DropActionPolicy._drive_key(path)

    def _infer_drop_action(self, modifiers, src_paths, target_dir: str) -> str:
        """Match Explorer：Ctrl=copy、Shift=move、否则按盘符自动选 move/copy。"""
        return DropActionPolicy.infer(src_paths, target_dir, modifiers)

    def wheelEvent(self, event):
        if event.modifiers() & Qt.ControlModifier:
            self.zoom_requested.emit(1 if event.angleDelta().y() > 0 else -1)
            event.accept()
            return
        super().wheelEvent(event)

    def viewportEvent(self, event):
        if event.type() == QEvent.Type.Wheel:
            we = event
            if we.modifiers() & Qt.ControlModifier:
                self.zoom_requested.emit(1 if we.angleDelta().y() > 0 else -1)
                return True
        return super().viewportEvent(event)

    def keyPressEvent(self, event):
        if (
            event.key() == Qt.Key.Key_Escape
            and self._rubber_selecting
            and not event.isAutoRepeat()
        ):
            if self._cancel_rubber_band():
                event.accept()
                return
        if (
            event.key() == Qt.Key.Key_Space
            and (event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
            and not event.isAutoRepeat()
        ):
            self.space_pressed.emit()
            event.accept()
            return
        QTableView.keyPressEvent(self, event)

    def keyReleaseEvent(self, event):
        if (
            event.key() == Qt.Key.Key_Space
            and (event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
            and not event.isAutoRepeat()
        ):
            self.space_released.emit()
            event.accept()
            return
        super().keyReleaseEvent(event)

    def _get_selected_paths(self):
        selected = []
        sm = self.selectionModel()
        if not sm:
            return selected
        for index in sm.selectedRows(0):
            if index.isValid():
                file_item = self._get_file_item_by_index(index)
                if file_item and file_item.path:
                    selected.append(file_item.path)
        if not selected:
            seen = set()
            for index in sm.selectedIndexes():
                if index.isValid() and index.column() == 0 and index.row() not in seen:
                    seen.add(index.row())
                    file_item = self._get_file_item_by_index(index)
                    if file_item and file_item.path:
                        selected.append(file_item.path)
        return selected

    def _get_file_item_by_index(self, index):
        if self._file_item_resolver is not None:
            return self._file_item_resolver(index)
        return None


class ResourceTableView(DraggableTableView):
    """Explorer-like shortcuts; forwards copy/cut/paste/delete/rename/refresh/parent to the app."""

    def __init__(self, path_provider, file_manager_widget, parent=None):
        super().__init__(path_provider, parent)
        self._fm = file_manager_widget

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.BackButton:
            self._fm.signals.keyboard_file_op.emit("history_back")
            event.accept()
            return
        if event.button() == Qt.MouseButton.ForwardButton:
            self._fm.signals.keyboard_file_op.emit("history_forward")
            event.accept()
            return
        super().mousePressEvent(event)

    def keyPressEvent(self, event):
        key = event.key()
        mods = event.modifiers()
        fm = self._fm
        # Esc 框选回滚优先级最高：只有正在橡皮筋时拦截。
        if (
            key == Qt.Key.Key_Escape
            and self._rubber_selecting
            and not event.isAutoRepeat()
        ):
            if self._cancel_rubber_band():
                event.accept()
                return
        if fm.shortcut_matches("nav.back", event):
            fm.signals.keyboard_file_op.emit("history_back")
            event.accept()
            return
        if fm.shortcut_matches("nav.forward", event):
            fm.signals.keyboard_file_op.emit("history_forward")
            event.accept()
            return
        if fm.shortcut_matches("nav.up", event) or fm.shortcut_matches("nav.parent", event):
            fm.signals.keyboard_file_op.emit("parent_dir")
            event.accept()
            return
        if fm.shortcut_matches("resource.system_properties", event):
            fm.signals.keyboard_file_op.emit("properties")
            event.accept()
            return
        if fm.shortcut_matches("core.undo_workspace", event):
            fm.signals.keyboard_file_op.emit("undo_workspace")
            event.accept()
            return
        if fm.shortcut_matches("resource.select_all", event):
            self.selectAll()
            event.accept()
            return
        if fm.shortcut_matches("file.copy", event):
            fm.signals.keyboard_file_op.emit("copy")
            event.accept()
            return
        if fm.shortcut_matches("file.cut", event):
            fm.signals.keyboard_file_op.emit("cut")
            event.accept()
            return
        if fm.shortcut_matches("file.paste", event):
            fm.signals.keyboard_file_op.emit("paste")
            event.accept()
            return
        if fm.shortcut_matches("file.find_in_folder", event):
            fm.signals.keyboard_file_op.emit("find_in_folder")
            event.accept()
            return
        if fm.shortcut_matches("file.delete_permanent", event):
            fm.signals.keyboard_file_op.emit("delete_permanent")
            event.accept()
            return
        if fm.shortcut_matches("file.delete", event):
            fm.signals.keyboard_file_op.emit("delete")
            event.accept()
            return
        if fm.shortcut_matches("file.rename", event):
            fm.open_rename_editor()
            event.accept()
            return
        if fm.shortcut_matches("file.refresh", event):
            fm.signals.keyboard_file_op.emit("refresh")
            event.accept()
            return
        if fm.shortcut_matches("tab.open_new", event):
            item = fm._get_current_file_item()
            if item and item.is_folder and item.path:
                fm.signals.open_in_new_tab.emit(item.path)
                event.accept()
                return
        if fm.shortcut_matches("resource.open", event):
            # 名称列内联重命名打开时，Enter 应提交编辑，不可当作打开文件夹
            model = fm.table_view.model()
            for r in range(model.rowCount()):
                idx = model.index(r, 0)
                if not idx.isValid():
                    continue
                ew = fm.table_view.indexWidget(idx)
                if isinstance(ew, QLineEdit):
                    # 不在 key 事件栈内同步 close，避免与 delegate 提交/模型刷新重入导致进程退出
                    pidx = QPersistentModelIndex(idx)
                    tv = fm.table_view

                    def _close_rename_editor():
                        if pidx.isValid():
                            tv.closePersistentEditor(QModelIndex(pidx))

                    QTimer.singleShot(0, _close_rename_editor)
                    event.accept()
                    return
            item = fm._get_current_file_item()
            if item:
                fm.signals.file_double_clicked.emit(item.path)
            event.accept()
            return
        # Shift+F10 / Menu key 触发与右键一致的原生菜单
        if (
            fm.shortcut_matches("resource.context_menu", event)
            or key == Qt.Key.Key_Menu
        ):
            cur = self.currentIndex()
            if cur.isValid():
                vr = self.visualRect(cur)
                center = vr.center() if vr.isValid() else QPoint(0, 0)
                # _on_context_menu 期望 viewport 坐标
                fm._on_context_menu(center)
            else:
                fm._on_context_menu(QPoint(8, 8))
            event.accept()
            return
        if fm.shortcut_matches("resource.preview", event) and not event.isAutoRepeat():
            self.space_pressed.emit()
            event.accept()
            return
        if fm.shortcut_matches("resource.open_builtin_markdown", event) and not event.isAutoRepeat():
            item = fm._get_current_file_item()
            if item and not item.is_folder and item.path:
                ext = Path(item.path).suffix.lower()
                if ext in (".md", ".markdown", ".mdown"):
                    fm.signals.keyboard_file_op.emit("open_builtin_markdown")
                    event.accept()
                    return
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event):
        if (
            self._fm.shortcut_matches("resource.preview", event)
            and not event.isAutoRepeat()
        ):
            self.space_released.emit()
            event.accept()
            return
        super().keyReleaseEvent(event)


class ResourceListView(QListView):
    """Explorer icon/list view with the same file operations as the detail table."""

    file_drop_requested = Signal(list, QPoint, str)
    zoom_requested = Signal(int)
    space_pressed = Signal()
    space_released = Signal()
    middle_click_folder = Signal(str)

    def __init__(self, path_provider, file_manager_widget, parent=None):
        super().__init__(parent)
        self._path_provider = path_provider
        self._fm = file_manager_widget
        self._file_item_resolver = None
        self._drag_start_pos = None
        self._empty_state_provider = None
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.viewport().setAcceptDrops(True)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setSelectionRectVisible(True)
        self.viewport().installEventFilter(self)

    def set_file_item_resolver(self, resolver):
        self._file_item_resolver = resolver

    def set_empty_state_provider(self, provider):
        self._empty_state_provider = provider

    def eventFilter(self, watched, event):
        if watched is self.viewport() and event.type() == QEvent.Type.Paint:
            result = super().eventFilter(watched, event)
            self._maybe_paint_empty_state()
            return result
        return super().eventFilter(watched, event)

    def _maybe_paint_empty_state(self):
        provider = self._empty_state_provider
        if provider is None:
            return
        try:
            info = provider()
        except Exception:
            info = None
        if not info:
            return
        title = (info.get("title") if isinstance(info, dict) else "") or ""
        hint = (info.get("hint") if isinstance(info, dict) else "") or ""
        if not title and not hint:
            return
        painter = QPainter(self.viewport())
        try:
            painter.setRenderHint(QPainter.Antialiasing, True)
            rect = self.viewport().rect().adjusted(24, 32, -24, -32)
            title_font = self.font()
            title_font.setPointSize(max(12, title_font.pointSize() + 2))
            title_font.setBold(True)
            painter.setFont(title_font)
            painter.setPen(QPen(QColor("#475569")))
            title_rect = QRect(rect.left(), rect.top(), rect.width(), rect.height() // 2)
            painter.drawText(title_rect, Qt.AlignHCenter | Qt.AlignBottom, title)
            hint_font = self.font()
            hint_font.setPointSize(max(9, hint_font.pointSize()))
            painter.setFont(hint_font)
            painter.setPen(QPen(QColor("#94a3b8")))
            hint_rect = QRect(rect.left(), title_rect.bottom() + 8, rect.width(), rect.height() // 2)
            painter.drawText(hint_rect, Qt.AlignHCenter | Qt.AlignTop | Qt.TextWordWrap, hint)
        finally:
            painter.end()

    def _viewport_pos(self, event) -> QPoint:
        return self.viewport().mapFromGlobal(event.globalPosition().toPoint())

    def mousePressEvent(self, event):
        vp_pos = self._viewport_pos(event)
        if event.button() == Qt.MouseButton.MiddleButton:
            idx = self.indexAt(vp_pos)
            if idx.isValid() and self._file_item_resolver:
                fi = self._file_item_resolver(idx)
                if fi and fi.is_folder and fi.path:
                    self.middle_click_folder.emit(fi.path)
            event.accept()
            return
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_start_pos = vp_pos
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if not (event.buttons() & Qt.MouseButton.LeftButton) or self._drag_start_pos is None:
            super().mouseMoveEvent(event)
            return
        cur_vp = self._viewport_pos(event)
        if (cur_vp - self._drag_start_pos).manhattanLength() < QApplication.startDragDistance():
            super().mouseMoveEvent(event)
            return
        selected_paths = self._get_selected_paths()
        if not selected_paths:
            super().mouseMoveEvent(event)
            return
        drag = QDrag(self)
        mime = QMimeData()
        mime.setText("\n".join(selected_paths))
        mime.setUrls([QUrl.fromLocalFile(path) for path in selected_paths])
        try:
            meta_payload = self._fm.table_view._build_drag_meta_payload(selected_paths)
        except Exception:
            meta_payload = b""
        if meta_payload:
            try:
                from PySide6.QtCore import QByteArray
                mime.setData("application/x-openlm-meta", QByteArray(meta_payload))
            except Exception:
                pass
        drag.setMimeData(mime)
        drag.exec(Qt.CopyAction | Qt.MoveAction, Qt.MoveAction)
        self._drag_start_pos = None

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls() or event.mimeData().hasText():
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        if event.mimeData().hasUrls() or event.mimeData().hasText():
            event.acceptProposedAction()
            return
        super().dragMoveEvent(event)

    def dropEvent(self, event):
        src_paths = []
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                if url.isLocalFile():
                    src_paths.append(url.toLocalFile())
        if not src_paths and event.mimeData().hasText():
            for line in (event.mimeData().text() or "").splitlines():
                line = line.strip().strip('"')
                if line:
                    src_paths.append(line)
        valid_paths = [p for p in src_paths if os.path.exists(p)]
        if valid_paths:
            target_dir = self._resolve_drop_target_dir(event.position().toPoint())
            action = self._infer_drop_action(event.keyboardModifiers(), valid_paths, target_dir)
            meta_items = DraggableTableView._extract_drop_meta_items(event.mimeData())
            if meta_items:
                try:
                    self.setProperty("_last_drop_meta_items", meta_items)
                except Exception:
                    pass
            self.file_drop_requested.emit(valid_paths, event.position().toPoint(), action)
            event.setDropAction(Qt.DropAction.CopyAction if action == "copy" else Qt.DropAction.MoveAction)
            event.accept()
            return
        super().dropEvent(event)

    def _resolve_drop_target_dir(self, position: QPoint) -> str:
        index = self.indexAt(position)
        if index.isValid() and self._file_item_resolver is not None:
            file_item = self._file_item_resolver(index)
            if file_item and file_item.is_folder and file_item.path:
                return file_item.path
        try:
            return self._path_provider() or ""
        except Exception:
            return ""

    @staticmethod
    def _drop_drive_key(path: str) -> str:
        return DropActionPolicy._drive_key(path)

    def _infer_drop_action(self, modifiers, src_paths, target_dir: str) -> str:
        return DropActionPolicy.infer(src_paths, target_dir, modifiers)

    def wheelEvent(self, event):
        if event.modifiers() & Qt.ControlModifier:
            self.zoom_requested.emit(1 if event.angleDelta().y() > 0 else -1)
            event.accept()
            return
        super().wheelEvent(event)

    def keyPressEvent(self, event):
        key = event.key()
        mods = event.modifiers()
        fm = self._fm
        if fm.shortcut_matches("nav.back", event):
            fm.signals.keyboard_file_op.emit("history_back")
            event.accept()
            return
        if fm.shortcut_matches("nav.forward", event):
            fm.signals.keyboard_file_op.emit("history_forward")
            event.accept()
            return
        if fm.shortcut_matches("nav.up", event) or fm.shortcut_matches("nav.parent", event):
            fm.signals.keyboard_file_op.emit("parent_dir")
            event.accept()
            return
        if fm.shortcut_matches("resource.system_properties", event):
            fm.signals.keyboard_file_op.emit("properties")
            event.accept()
            return
        if fm.shortcut_matches("core.undo_workspace", event):
            fm.signals.keyboard_file_op.emit("undo_workspace")
            event.accept()
            return
        if fm.shortcut_matches("resource.select_all", event):
            self.selectAll()
            event.accept()
            return
        if fm.shortcut_matches("file.copy", event):
            fm.signals.keyboard_file_op.emit("copy")
            event.accept()
            return
        if fm.shortcut_matches("file.cut", event):
            fm.signals.keyboard_file_op.emit("cut")
            event.accept()
            return
        if fm.shortcut_matches("file.paste", event):
            fm.signals.keyboard_file_op.emit("paste")
            event.accept()
            return
        if fm.shortcut_matches("file.find_in_folder", event):
            fm.signals.keyboard_file_op.emit("find_in_folder")
            event.accept()
            return
        if fm.shortcut_matches("file.delete_permanent", event):
            fm.signals.keyboard_file_op.emit("delete_permanent")
            event.accept()
            return
        if fm.shortcut_matches("file.delete", event):
            fm.signals.keyboard_file_op.emit("delete")
            event.accept()
            return
        if fm.shortcut_matches("file.rename", event):
            fm.open_rename_editor()
            event.accept()
            return
        if fm.shortcut_matches("file.refresh", event):
            fm.signals.keyboard_file_op.emit("refresh")
            event.accept()
            return
        if fm.shortcut_matches("tab.open_new", event):
            idx = self.currentIndex()
            item = fm._get_file_item_by_proxy_index(idx)
            if item and item.is_folder and item.path:
                fm.signals.open_in_new_tab.emit(item.path)
                event.accept()
                return
        if fm.shortcut_matches("resource.open", event):
            idx = self.currentIndex()
            item = fm._get_file_item_by_proxy_index(idx)
            if item:
                fm.signals.file_double_clicked.emit(item.path)
            event.accept()
            return
        if (
            fm.shortcut_matches("resource.context_menu", event)
            or key == Qt.Key.Key_Menu
        ):
            cur = self.currentIndex()
            center = self.visualRect(cur).center() if cur.isValid() else QPoint(8, 8)
            fm._on_context_menu(center)
            event.accept()
            return
        if fm.shortcut_matches("resource.preview", event) and not event.isAutoRepeat():
            self.space_pressed.emit()
            event.accept()
            return
        if fm.shortcut_matches("resource.open_builtin_markdown", event) and not event.isAutoRepeat():
            item = fm._get_current_file_item()
            if item and not item.is_folder and item.path:
                ext = Path(item.path).suffix.lower()
                if ext in (".md", ".markdown", ".mdown"):
                    fm.signals.keyboard_file_op.emit("open_builtin_markdown")
                    event.accept()
                    return
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event):
        if (
            self._fm.shortcut_matches("resource.preview", event)
            and not event.isAutoRepeat()
        ):
            self.space_released.emit()
            event.accept()
            return
        super().keyReleaseEvent(event)

    def _get_selected_paths(self):
        selected = []
        sm = self.selectionModel()
        if not sm:
            return selected
        seen = set()
        for index in sm.selectedIndexes():
            if not index.isValid() or index.row() in seen:
                continue
            seen.add(index.row())
            file_item = self._get_file_item_by_index(index)
            if file_item and file_item.path:
                selected.append(file_item.path)
        return selected

    def _get_file_item_by_index(self, index):
        if self._file_item_resolver is not None:
            return self._file_item_resolver(index)
        return None


class FileManagerWidget(QWidget):
    """Resource browser that keeps the app's metadata-aware views and actions."""

    def __init__(
        self,
        parent=None,
        opener_provider=None,
        open_with_icon_resolver=None,
        metrics=None,
        config_manager=None,
        clipboard_manager=None,
    ):
        super().__init__(parent)
        self.config_manager = config_manager
        self.metrics = metrics
        self._perf_metrics = PerformanceMetrics(config_manager=self.config_manager)
        self._clipboard_manager = clipboard_manager
        self._open_with_icon_resolver = open_with_icon_resolver
        # 剪贴板高亮：仅在 clipboard_changed 时刷新，避免 paint 内读剪贴板导致 Windows 上 UI 阻塞
        self._clipboard_highlight = {}
        self._restoring_columns = False
        self.signals = FileManagerSignals()
        self.context_menu = TreeContextMenu(
            self,
            show_expand_collapse=False,
            show_properties=True,
            opener_provider=opener_provider,
            use_explorer_background_menu=True,
            config_manager=self.config_manager,
        )
        self.current_view_mode = "detail"
        self._group_key = ""
        self._group_order = Qt.SortOrder.AscendingOrder
        self._current_selected_path = ""
        self._current_dir = ""
        self._font_point_size = 9
        self._bundle_popup = None
        self._filter_config = normalize_filter_config({})
        self._icon_provider = IconProvider(open_with_icon_resolver=self._open_with_icon_resolver)
        self._scheduler = UiWorkScheduler(self, metrics=self.metrics)
        self._filter_apply_timer = QTimer(self)
        self._filter_apply_timer.setSingleShot(True)
        self._filter_apply_timer.setInterval(120)
        self._filter_apply_timer.timeout.connect(self._apply_pending_filter_text)
        self._pending_filter_text = ""
        self._selection_summary_generation = 0
        self._selection_size_dispatcher = _SelectionSizeDispatcher()
        self._selection_size_dispatcher.delivered.connect(self._on_selection_size_ready)
        self._pending_rename_old_path = ""
        self._pending_rename_new_basename = ""
        self._selection_models_connected = set()
        self._setup_ui()
        self._setup_connections()
        self._restore_list_font()
        if self._clipboard_manager is not None:
            self._clipboard_manager.clipboard_changed.connect(self._on_clipboard_changed_for_highlight)
            self._refresh_clipboard_highlight_cache()

    def shortcut_matches(self, action_id: str, event) -> bool:
        return ShortcutRegistry(self.config_manager).matches_event(action_id, event)

    def shortcut_text(self, action_id: str) -> str:
        return ShortcutRegistry(self.config_manager).shortcut_text(action_id)

    def _config_get(self, key: str, default=None):
        if self.config_manager is None:
            return default
        try:
            return self.config_manager.get(key, default)
        except Exception:
            return default

    def _refresh_clipboard_highlight_cache(self):
        self._clipboard_highlight = {}
        if not self._clipboard_manager:
            return
        data = self._clipboard_manager.get_clipboard_data()
        if not data:
            return
        act = data.get("action")
        if act not in ("copy", "cut"):
            return
        for p in data.get("paths") or []:
            if not p:
                continue
            try:
                key = os.path.normcase(os.path.abspath(p))
            except Exception:
                key = os.path.normcase(p)
            self._clipboard_highlight[key] = act

    def _on_clipboard_changed_for_highlight(self):
        self._refresh_clipboard_highlight_cache()
        for view in self._resource_views():
            view.viewport().update()
            view.update()
        self.table_view.horizontalHeader().update()

    def _clipboard_action_for_path(self, path: str):
        """若 path 在当前应用内复制/剪切剪贴板中，返回 copy 或 cut。"""
        if not self._clipboard_manager or not path:
            return None
        try:
            np = os.path.normcase(os.path.abspath(path))
        except Exception:
            np = os.path.normcase(path)
        return self._clipboard_highlight.get(np)

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self.folder_filter_edit = QLineEdit(self)
        self.folder_filter_edit.setPlaceholderText(
            "筛选 / 语法：foo  *.md  ext:pdf,doc  tag:work  size:>1MB  mtime:7d  is:folder  -tmp"
        )
        self.folder_filter_edit.setVisible(False)
        self.folder_filter_edit.setClearButtonEnabled(True)
        self.folder_filter_edit.textChanged.connect(self._on_folder_filter_text_changed)
        self.folder_filter_edit.returnPressed.connect(self._on_folder_filter_committed)
        # 历史 + 自动补全
        self._filter_history: list = []
        self._filter_completer = QCompleter(self._filter_history, self.folder_filter_edit)
        self._filter_completer.setCaseSensitivity(Qt.CaseInsensitive)
        self._filter_completer.setFilterMode(Qt.MatchContains)
        self.folder_filter_edit.setCompleter(self._filter_completer)
        self._restore_filter_history()
        layout.addWidget(self.folder_filter_edit)

        # 快速 chips：仅文件夹/仅文件/最近修改/有标签/有包
        self._chips_bar = QWidget(self)
        chips_layout = QHBoxLayout(self._chips_bar)
        chips_layout.setContentsMargins(2, 0, 2, 0)
        chips_layout.setSpacing(4)
        self._chip_buttons: dict = {}
        chip_specs = [
            ("only_folders", "仅文件夹"),
            ("only_files", "仅文件"),
            ("recent_7d", "最近 7 天"),
            ("with_tags", "有标签"),
            ("with_bundle", "有包"),
        ]
        for key, label in chip_specs:
            btn = QPushButton(label, self._chips_bar)
            btn.setCheckable(True)
            btn.setFlat(True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setStyleSheet(
                "QPushButton { padding: 2px 10px; border: 1px solid #cbd5e1; border-radius: 11px;"
                " background: #f8fafc; color: #334155; }"
                "QPushButton:hover { background: #eef2ff; }"
                "QPushButton:checked { background: #dbeafe; border-color: #60a5fa; color: #1e40af; }"
            )
            btn.toggled.connect(lambda _checked, k=key: self._on_quick_chip_toggled(k))
            chips_layout.addWidget(btn)
            self._chip_buttons[key] = btn
        chips_layout.addStretch(1)
        self._chips_bar.setVisible(False)
        layout.addWidget(self._chips_bar)
        self._query_chips_bar = QWidget(self)
        self._query_chips_layout = QHBoxLayout(self._query_chips_bar)
        self._query_chips_layout.setContentsMargins(2, 0, 2, 0)
        self._query_chips_layout.setSpacing(4)
        self._query_chips_bar.setVisible(False)
        layout.addWidget(self._query_chips_bar)

        self.table_model = FileTableModel()
        self.proxy_model = FileSortFilterProxyModel()
        self.proxy_model.setSourceModel(self.table_model)
        self.group_model = ExplorerGroupModel(self)
        self.group_model.setSourceModel(self.proxy_model)

        self.resource_view_stack = QStackedWidget(self)

        self.table_view = ResourceTableView(self.get_selected_path, self, self)
        self.table_view.setSelectionBehavior(QTableView.SelectRows)
        self.table_view.setSelectionMode(QTableView.ExtendedSelection)
        self.table_view.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table_view.setSortingEnabled(True)
        self.table_view.setModel(self.group_model)
        self.table_view.set_file_item_resolver(self._get_file_item_by_proxy_index)

        self.list_view = ResourceListView(self.get_selected_path, self, self)
        self.list_view.setObjectName("resourceExplorerListView")
        self.list_view.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list_view.setMouseTracking(True)
        self.list_view.setModel(self.group_model)
        self.list_view.set_file_item_resolver(self._get_file_item_by_proxy_index)

        self._file_delegate = FileListDelegate(
            rename_commit_fn=self._on_inline_rename_commit,
            editor_host=self.table_view,
            clipboard_action_for_path=self._clipboard_action_for_path,
            icon_provider=self._icon_provider,
        )
        self._file_delegate.alias_marker_clicked.connect(self._on_alias_marker_clicked)
        self._file_delegate.tag_badge_clicked.connect(self._on_tag_badge_clicked)
        self._file_delegate.bundle_badge_clicked.connect(self._on_bundle_badge_clicked)
        self._file_delegate.project_badge_clicked.connect(self._on_project_badge_clicked)
        self._file_delegate.thumbnail_loaded.connect(self._on_delegate_thumbnail_loaded)
        self.table_view.setItemDelegate(self._file_delegate)
        self._list_delegate = FileListDelegate(
            rename_commit_fn=self._on_inline_rename_commit,
            editor_host=self.list_view,
            clipboard_action_for_path=self._clipboard_action_for_path,
            icon_provider=self._icon_provider,
        )
        self._list_delegate.alias_marker_clicked.connect(self._on_alias_marker_clicked)
        self._list_delegate.tag_badge_clicked.connect(self._on_tag_badge_clicked)
        self._list_delegate.bundle_badge_clicked.connect(self._on_bundle_badge_clicked)
        self._list_delegate.project_badge_clicked.connect(self._on_project_badge_clicked)
        self._list_delegate.thumbnail_loaded.connect(self._on_delegate_thumbnail_loaded)
        self.list_view.setItemDelegate(self._list_delegate)

        header = self.table_view.horizontalHeader()
        header.setStretchLastSection(False)
        for column in range(self.table_model.columnCount()):
            header.setSectionResizeMode(column, QHeaderView.Interactive)
        header.setSectionsMovable(False)
        header.setContextMenuPolicy(Qt.CustomContextMenu)
        header.customContextMenuRequested.connect(self._show_header_menu)

        self.resource_view_stack.addWidget(self.table_view)
        self.resource_view_stack.addWidget(self.list_view)
        layout.addWidget(self.resource_view_stack)
        self.table_view.set_empty_state_provider(self._compute_empty_state)
        self.list_view.set_empty_state_provider(self._compute_empty_state)
        self.set_view_mode("detail")

    def _compute_empty_state(self):
        try:
            row_count = self.proxy_model.rowCount() if self.proxy_model is not None else 0
            source_count = self.table_model.rowCount() if self.table_model is not None else 0
        except Exception:
            return None
        if row_count > 0:
            return None
        filter_text = (self.folder_filter_edit.text() or "").strip() if self.folder_filter_edit else ""
        if source_count == 0:
            return {"title": "此文件夹为空", "hint": "可拖入文件，或使用菜单创建新项；按 F5 重新读取磁盘。"}
        if filter_text:
            return {
                "title": "没有匹配项",
                "hint": f"当前筛选：'{filter_text}' 没有匹配的资源；可清除筛选 (Esc) 或使用更宽泛的语法。",
            }
        return {"title": "没有可显示的项", "hint": "可能是隐藏文件未显示，或被过滤条件排除了所有项。"}

    def _setup_connections(self):
        for view in self._resource_views():
            view.clicked.connect(self._on_item_clicked)
            view.doubleClicked.connect(self._on_item_double_clicked)
            view.customContextMenuRequested.connect(self._on_context_menu)
            view.file_drop_requested.connect(self._on_file_drop_requested)
            view.middle_click_folder.connect(self.signals.open_in_new_tab.emit)
            view.zoom_requested.connect(self._apply_zoom)
            view.space_pressed.connect(self._show_bundle_popup)
            view.space_released.connect(self._hide_bundle_popup)
        self.context_menu.action_triggered.connect(self._on_context_menu_action)
        for view in self._resource_views():
            self._connect_selection_model(view)
        # proxy_model 在 set_files/refresh 后 layoutChanged 时也需要刷新可见数。
        self.proxy_model.modelReset.connect(self._rebind_selection_model_signal)
        self.proxy_model.modelReset.connect(self._rebind_selection_model_signal)
        self.proxy_model.layoutChanged.connect(self._on_selection_changed_for_summary)
        self.group_model.modelReset.connect(self._apply_group_spans)
        self.group_model.layoutChanged.connect(self._apply_group_spans)
        header = self.table_view.horizontalHeader()
        header.sectionResized.connect(lambda *_args: self._save_column_config())
        self.table_view.horizontalHeader().sortIndicatorChanged.connect(lambda *_args: self._save_column_config())

    def _rebind_selection_model_signal(self):
        for view in self._resource_views():
            self._connect_selection_model(view)
        self._on_selection_changed_for_summary()

    def _connect_selection_model(self, view):
        sm = view.selectionModel()
        if sm is None:
            return
        key = id(sm)
        if key in self._selection_models_connected:
            return
        sm.selectionChanged.connect(self._on_selection_changed_for_summary)
        self._selection_models_connected.add(key)

    def _resource_views(self):
        return (self.table_view, self.list_view)

    def _active_resource_view(self):
        if getattr(self, "current_view_mode", "detail") == "detail":
            return self.table_view
        return self.list_view

    def active_resource_view(self):
        return self._active_resource_view()

    def _apply_group_spans(self, *_args):
        try:
            self.table_view.clearSpans()
            if not getattr(self.group_model, "group_key", lambda: "")():
                return
            col_count = max(1, self.group_model.columnCount())
            for row in self.group_model.group_header_rows():
                self.table_view.setSpan(row, 0, 1, col_count)
        except Exception:
            pass

    def _on_selection_changed_for_summary(self, *_args):
        try:
            paths = self.get_selected_paths()
        except Exception:
            paths = []
        try:
            visible = self.proxy_model.rowCount() if self.proxy_model is not None else 0
        except Exception:
            visible = 0
        self._selection_summary_generation += 1
        generation = self._selection_summary_generation
        self.signals.selection_summary_changed.emit(len(paths), 0, int(visible))
        if not paths:
            return
        if self.metrics is not None:
            self.metrics.record("resource_selection_summary_requested", count=len(paths), visible=int(visible))
        worker = _SelectionSizeWorker(generation, list(paths), int(visible), self._selection_size_dispatcher)
        QThreadPool.globalInstance().start(worker)

    def _on_selection_size_ready(self, generation: int, count: int, total_size: int, visible: int):
        if generation != self._selection_summary_generation:
            return
        self.signals.selection_summary_changed.emit(int(count), int(total_size), int(visible))

    def _on_folder_filter_text_changed(self, text: str):
        self._pending_filter_text = text or ""
        self._render_query_token_chips(self._pending_filter_text)
        self._filter_config = normalize_filter_config(self._filter_config, self._pending_filter_text)
        self._filter_config["name"] = (self._pending_filter_text or "").strip()
        self._filter_apply_timer.start()

    def _apply_pending_filter_text(self):
        self.proxy_model.set_filter_text((self._pending_filter_text or "").strip())

    def _on_folder_filter_committed(self):
        self._filter_apply_timer.stop()
        self._apply_pending_filter_text()
        text = (self.folder_filter_edit.text() or "").strip()
        if text:
            self._push_filter_history(text)

    def toggle_folder_filter(self):
        if self.folder_filter_edit.isVisible():
            self.folder_filter_edit.setVisible(False)
            self._chips_bar.setVisible(False)
            self.set_folder_filter_text("")
            self._reset_quick_chips_silently()
        else:
            self.show_folder_filter()

    def show_folder_filter(self):
        self.folder_filter_edit.setVisible(True)
        self._chips_bar.setVisible(True)
        self._query_chips_bar.setVisible(True)
        self.folder_filter_edit.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.folder_filter_edit.selectAll()

    def clear_folder_filter(self):
        self.set_folder_filter_text("")
        self._reset_quick_chips_silently()

    def _on_quick_chip_toggled(self, key: str):
        # 互斥：仅文件夹 / 仅文件 不能同时
        if key in ("only_folders", "only_files"):
            other = "only_files" if key == "only_folders" else "only_folders"
            other_btn = self._chip_buttons.get(other)
            if other_btn and other_btn.isChecked() and self._chip_buttons[key].isChecked():
                blk = other_btn.blockSignals(True)
                other_btn.setChecked(False)
                other_btn.blockSignals(blk)
        self._apply_quick_chips()

    def _apply_quick_chips(self):
        only_folders = self._chip_buttons["only_folders"].isChecked()
        only_files = self._chip_buttons["only_files"].isChecked()
        with_tags = self._chip_buttons["with_tags"].isChecked()
        with_bundle = self._chip_buttons["with_bundle"].isChecked()
        recent_days = 7 if self._chip_buttons["recent_7d"].isChecked() else 0
        self.proxy_model.set_quick_chips(
            only_folders=only_folders,
            only_files=only_files,
            with_tags=with_tags,
            with_bundle=with_bundle,
            recent_days=recent_days,
        )

    def _reset_quick_chips_silently(self):
        for btn in self._chip_buttons.values():
            blk = btn.blockSignals(True)
            btn.setChecked(False)
            btn.blockSignals(blk)
        self.proxy_model.set_quick_chips()

    def _filter_history_config_key(self) -> str:
        return "resource_filter_history"

    def _restore_filter_history(self):
        if self.config_manager is None:
            return
        try:
            raw = self.config_manager.get(self._filter_history_config_key(), [])
        except Exception:
            raw = []
        if isinstance(raw, list):
            self._filter_history = [str(item) for item in raw if isinstance(item, str) and item]
            self._refresh_filter_completer()

    def _push_filter_history(self, text: str):
        text = (text or "").strip()
        if not text:
            return
        if text in self._filter_history:
            self._filter_history.remove(text)
        self._filter_history.insert(0, text)
        self._filter_history = self._filter_history[:30]
        self._refresh_filter_completer()
        if self.config_manager is not None:
            try:
                self.config_manager.set(self._filter_history_config_key(), list(self._filter_history))
            except Exception:
                pass

    def _refresh_filter_completer(self):
        try:
            from PySide6.QtCore import QStringListModel

            model = QStringListModel(list(self._filter_history))
            self._filter_completer.setModel(model)
        except Exception:
            pass

    def set_folder_filter_text(self, text: str):
        self._filter_config = normalize_filter_config(self._filter_config, text or "")
        self._filter_config["name"] = (text or "").strip()
        self.folder_filter_edit.blockSignals(True)
        self.folder_filter_edit.setText(text or "")
        self.folder_filter_edit.blockSignals(False)
        self._pending_filter_text = text or ""
        self._render_query_token_chips(self._pending_filter_text)
        self._filter_apply_timer.stop()
        self.proxy_model.set_filter_text((text or "").strip())

    def _render_query_token_chips(self, text: str):
        while self._query_chips_layout.count():
            item = self._query_chips_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        parsed = parse_filter_query(text or "")
        supported = {"ext", "tag", "size", "mtime", "is", "unknown"}
        tokens = [t for t in (parsed.get("tokens") or []) if t.get("kind") in supported]
        for idx, tok in enumerate(tokens):
            kind = tok.get("kind")
            negate = bool(tok.get("negate"))
            raw = tok.get("raw") or self._token_to_text(tok)
            label = self._token_to_text(tok)
            if kind == "unknown":
                label = f"未识别: {raw}"
            if negate:
                label = f"¬ {label}"
            btn = QPushButton(label, self._query_chips_bar)
            btn.setFlat(True)
            style = (
                "QPushButton { padding:2px 8px; border:1px solid #f59e0b; border-radius:10px; background:#fffbeb; color:#92400e;}"
                if kind == "unknown"
                else "QPushButton { padding:2px 8px; border:1px solid #bfdbfe; border-radius:10px; background:#eff6ff; color:#1e3a8a;}"
            )
            btn.setStyleSheet(style)
            btn.clicked.connect(lambda _=False, i=idx: self._remove_query_chip(i))
            self._query_chips_layout.addWidget(btn)
        self._query_chips_layout.addStretch(1)
        self._query_chips_bar.setVisible(bool(tokens) and self.folder_filter_edit.isVisible())

    def _token_to_text(self, tok: dict) -> str:
        kind = tok.get("kind")
        if kind == "ext":
            return "ext:" + ",".join(tok.get("exts") or [])
        if kind == "tag":
            return f"tag:{tok.get('value', '')}"
        if kind == "size":
            return f"size:{tok.get('op', '>=')}{int(tok.get('bytes', 0))}"
        if kind == "mtime":
            return "mtime:"
        if kind == "is":
            return f"is:{tok.get('value', '')}"
        return tok.get("raw", "")

    def _remove_query_chip(self, chip_idx: int):
        parts = re.findall(r'"[^"]*"|\S+', self.folder_filter_edit.text() or "")
        filtered_parts = []
        matched_idx = -1
        for part in parts:
            parsed = parse_filter_query(part)
            kind = ((parsed.get("tokens") or [{}])[0]).get("kind")
            if kind in {"ext", "tag", "size", "mtime", "is", "unknown"}:
                matched_idx += 1
                if matched_idx == chip_idx:
                    continue
            filtered_parts.append(part)
        self.set_folder_filter_text(" ".join(filtered_parts))

    def get_folder_filter_line_text(self) -> str:
        return (self.folder_filter_edit.text() or "").strip()

    def set_filter_config(self, config: dict):
        self._filter_config = normalize_filter_config(config or {})
        self.folder_filter_edit.blockSignals(True)
        self.folder_filter_edit.setText(self._filter_config.get("name", ""))
        self.folder_filter_edit.setVisible(False)
        self.folder_filter_edit.blockSignals(False)
        self._pending_filter_text = self._filter_config.get("name", "")
        self._filter_apply_timer.stop()
        self.proxy_model.set_filter_config(self._filter_config)
        order = Qt.SortOrder.DescendingOrder if self._filter_config.get("sort_order") == "desc" else Qt.SortOrder.AscendingOrder
        sort_mode = self._filter_config.get("sort_mode") or "name"
        if sort_mode == "tag":
            column = 9
        elif sort_mode == "bundle_type":
            column = 10
        else:
            column = 0
        try:
            self.table_view.sortByColumn(column, order)
        except Exception:
            self.table_view.sortByColumn(0, order)

    def get_filter_config(self) -> dict:
        config = normalize_filter_config(self._filter_config, self.get_folder_filter_line_text())
        config["name"] = self.get_folder_filter_line_text()
        return config

    def open_rename_editor(self):
        view = self._active_resource_view()
        sm = view.selectionModel()
        rows = sm.selectedRows(0) if sm else []
        if len(rows) > 1:
            return
        idx = rows[0] if rows else view.currentIndex()
        if not idx.isValid():
            return
        if self.group_model.is_group_header(idx):
            return
        if idx.column() != 0:
            idx = idx.sibling(idx.row(), 0)
        if not idx.isValid():
            return
        view.setCurrentIndex(idx)
        view.scrollTo(idx)
        model = view.model()
        for r in range(model.rowCount()):
            cidx = model.index(r, 0)
            if cidx.isValid():
                view.closePersistentEditor(cidx)
        view.openPersistentEditor(idx)

        def _focus_rename_widget():
            w = view.indexWidget(idx)
            if w is not None:
                w.setFocus(Qt.FocusReason.OtherFocusReason)
                # 与 Explorer 一致：F2 默认仅选中主名（不含扩展名）。
                fi = self._get_file_item_by_proxy_index(idx)
                if isinstance(w, QLineEdit) and fi is not None:
                    FileListDelegate._select_stem_only(w, fi)
                elif hasattr(w, "selectAll"):
                    w.selectAll()

        _focus_rename_widget()
        if view.indexWidget(idx) is None:
            QTimer.singleShot(0, _focus_rename_widget)

    def _on_inline_rename_commit(self, old_path: str, new_basename: str):
        self._pending_rename_old_path = old_path
        self._pending_rename_new_basename = new_basename
        self.signals.inline_rename_requested.emit(old_path, new_basename)

    def _on_alias_marker_clicked(self, path: str):
        """点击 🔁 alias 标记入口：选中行并广播 ``edit_alias`` 上下文动作，由 main_window 解释为打开显示/真名编辑器。"""
        if not path:
            return
        self._current_selected_path = path
        self.signals.file_selected.emit(path)
        self.signals.context_menu_action.emit("edit_alias", path)

    def _on_tag_badge_clicked(self, path: str, tag: str):
        tag = (tag or "").strip()
        if not tag:
            return
        self._current_selected_path = path or self._current_selected_path
        if path:
            self.signals.file_selected.emit(path)
        self.set_folder_filter_text(f"tag:{tag}")
        self.show_folder_filter()

    def _on_bundle_badge_clicked(self, path: str, bundle_type: str):
        bundle_type = (bundle_type or "").strip()
        if not bundle_type:
            if path:
                self._current_selected_path = path
                self.signals.file_selected.emit(path)
            self._show_bundle_popup()
            return
        self._current_selected_path = path or self._current_selected_path
        if path:
            self.signals.file_selected.emit(path)
        self.set_folder_filter_text(f"bundle:{bundle_type}")
        self.show_folder_filter()

    def _on_project_badge_clicked(self, path: str):
        if path:
            self._current_selected_path = path
            self.signals.file_selected.emit(path)
        item = self._get_current_file_item()
        if not item:
            return
        display = getattr(item, "display_name", "") or getattr(item, "name", "")
        real = getattr(item, "real_name", "") or ""
        lines = ["项目内资源", f"显示名: {display}"]
        if real and real != display:
            lines.append(f"真实名: {real}")
        QToolTip.showText(QCursor.pos(), "\n".join(lines), self)

    def _on_delegate_thumbnail_loaded(self, path: str):
        """异步 Shell 缩略图加载完成：触发 viewport 重绘以显示新像素。"""
        self._scheduler.schedule(self._refresh_resource_viewports, key="thumbnail_viewport_update", delay_ms=24, name="thumbnail_viewport_update")

    def _refresh_resource_viewports(self):
        for view in self._resource_views():
            vp = view.viewport()
            if vp is not None:
                vp.update()

    def notify_rename_result(self, old_path: str, new_basename: str, ok: bool, reason: str = ""):
        """重命名结果回调：失败时重新打开编辑器，红框 + tooltip 提示原因。"""
        self.signals.rename_feedback.emit(old_path or "", new_basename or "", bool(ok), reason or "")
        if ok:
            self._pending_rename_old_path = ""
            self._pending_rename_new_basename = ""
            return
        # 找到当前模型中名称匹配的行（重命名失败磁盘上仍保留 old_path）
        target_path = old_path
        idx = None
        view = self._active_resource_view()
        model = view.model()
        if target_path:
            for r in range(model.rowCount()):
                pidx = model.index(r, 0)
                fi = self._get_file_item_by_proxy_index(pidx)
                if fi and fi.path and os.path.normcase(os.path.abspath(fi.path)) == os.path.normcase(os.path.abspath(target_path)):
                    idx = pidx
                    break
        if idx is None:
            return
        view.setCurrentIndex(idx)
        view.scrollTo(idx)
        view.openPersistentEditor(idx)

        def _apply_failure_visual():
            w = view.indexWidget(idx)
            if isinstance(w, QLineEdit):
                if new_basename:
                    w.setText(new_basename)
                FileListDelegate._select_stem_only(w, self._get_file_item_by_proxy_index(idx))
                w.setStyleSheet(
                    "QLineEdit { border: 1.5px solid #dc2626; background: #fef2f2; color: #991b1b; }"
                )
                tip = reason or "重命名失败"
                w.setToolTip(tip)
                QToolTip.showText(w.mapToGlobal(QPoint(0, w.height())), tip, w)
                w.setFocus(Qt.FocusReason.OtherFocusReason)

        QTimer.singleShot(0, _apply_failure_visual)

    def _list_font_config_key(self) -> str:
        return "resource_list_font_point_size"

    def _restore_list_font(self):
        if self.config_manager is None:
            return
        try:
            raw = int(self.config_manager.get(self._list_font_config_key(), self._font_point_size))
        except (TypeError, ValueError):
            raw = self._font_point_size
        self._font_point_size = max(8, min(18, raw))
        self._apply_list_font_to_widgets()

    def _save_list_font(self):
        if self.config_manager is None:
            return
        self.config_manager.set(self._list_font_config_key(), int(self._font_point_size))

    def _apply_list_font_to_widgets(self):
        font = self.table_view.font()
        font.setPointSize(self._font_point_size)
        self.table_view.setFont(font)
        self.list_view.setFont(font)
        self.table_view.horizontalHeader().setFont(font)
        self.table_view.verticalHeader().setFont(font)
        if getattr(self, "current_view_mode", "detail") == "detail":
            self.table_view.verticalHeader().setDefaultSectionSize(self._detail_row_height())
        else:
            self.table_view.verticalHeader().setDefaultSectionSize(max(26, self._font_point_size * 4))
        ff = self.folder_filter_edit.font()
        ff.setPointSize(self._font_point_size)
        self.folder_filter_edit.setFont(ff)
        # Ctrl+滚轮缩放时立即刷新绘制；否则部分平台要等下一次点击才重绘视口
        self.table_view.updateGeometries()
        self.table_view.doItemsLayout()
        self.list_view.updateGeometries()
        self.list_view.doItemsLayout()
        self.table_view.horizontalHeader().update()
        self.table_view.verticalHeader().update()
        for view in self._resource_views():
            view.viewport().update()
            view.update()
        # 仅在视口内有可见的内联编辑器时才扫描；否则跳过，避免大目录下逐行 indexWidget 调用变成 O(N)。
        if not self._has_inline_editor_visible():
            return
        first, last = self._visible_proxy_row_range()
        if first < 0:
            return
        for row in range(first, last + 1):
            view = self._active_resource_view()
            ew = view.indexWidget(view.model().index(row, 0))
            if ew is not None:
                wf = ew.font()
                wf.setPointSize(self._font_point_size)
                ew.setFont(wf)

    def _has_inline_editor_visible(self) -> bool:
        """快速判断当前是否存在已打开的 persistent editor；避免空目录/大目录下做 O(N) 扫描。"""
        try:
            state = self._active_resource_view().state()
        except Exception:
            return True
        # QAbstractItemView.State.EditingState 表示当前有打开的 editor。
        try:
            from PySide6.QtWidgets import QAbstractItemView
            return state == QAbstractItemView.State.EditingState
        except Exception:
            return True

    def _visible_proxy_row_range(self):
        try:
            view = self._active_resource_view()
            if hasattr(view, "rowAt"):
                top = view.rowAt(0)
                vp_h = view.viewport().height()
                bottom = view.rowAt(max(0, vp_h - 1))
            else:
                top_index = view.indexAt(QPoint(0, 0))
                bottom_index = view.indexAt(QPoint(0, max(0, view.viewport().height() - 1)))
                top = top_index.row() if top_index.isValid() else 0
                bottom = bottom_index.row() if bottom_index.isValid() else view.model().rowCount() - 1
        except Exception:
            return -1, -1
        if top < 0:
            top = 0
        if bottom < 0:
            bottom = self.proxy_model.rowCount() - 1
        if bottom < top:
            return -1, -1
        return top, bottom

    def _apply_zoom(self, delta: int):
        self._font_point_size = max(8, min(18, self._font_point_size + delta))
        self._apply_list_font_to_widgets()
        self._save_list_font()

    def _get_file_item_by_proxy_index(self, index):
        if not index.isValid():
            return None
        model = index.model()
        if hasattr(model, "file_item_for_index"):
            try:
                return model.file_item_for_index(index)
            except Exception:
                return None
        if model is self.proxy_model:
            return self.table_model.get_file(self.proxy_model.mapToSource(index))
        if model is self.table_model:
            return self.table_model.get_file(index)
        if hasattr(model, "mapToSource") and hasattr(model, "sourceModel"):
            try:
                mapped = model.mapToSource(index)
                source = model.sourceModel()
                if hasattr(source, "get_file"):
                    return source.get_file(mapped)
            except Exception:
                return None
        return None

    def _get_current_file_item(self):
        view = self._active_resource_view()
        selected = view.selectionModel().selectedRows(0)
        if selected:
            return self._get_file_item_by_proxy_index(selected[0])
        current = view.currentIndex()
        return self._get_file_item_by_proxy_index(current) if current.isValid() else None

    def _bundle_payload_html(self, file_item) -> str:
        rows = [
            "<div style='font-size:13px; font-weight:600; color:#111827;'>结构化包信息</div>",
            f"<div style='margin:6px 0;color:#4b5563;'>类型：{escape(file_item.bundle_type or '未设置')}</div>",
        ]
        payload = file_item.bundle_payload or {}
        for key, value in payload.items():
            if value in ("", None, [], {}):
                continue
            rows.append(
                "<div style='margin-top:5px;'>"
                f"<span style='color:#6b7280;'>{escape(str(key))}</span>："
                f"<span style='color:#111827;'>{escape(str(value))}</span>"
                "</div>"
            )
        if len(rows) == 2:
            rows.append("<div style='color:#9ca3af;'>暂无已填写字段</div>")
        return "".join(rows)

    def _show_bundle_popup(self):
        view = self._active_resource_view()
        selected = view.selectionModel().selectedRows(0)
        index = selected[0] if selected else view.currentIndex()
        file_item = self._get_current_file_item()
        if not file_item or not file_item.bundle_enabled:
            return
        self._hide_bundle_popup()
        popup = QFrame(None, Qt.WindowType.ToolTip)
        popup.setObjectName("bundleSpacePopup")
        popup.setStyleSheet(
            "#bundleSpacePopup { background: #ffffff; border: 1px solid #cbd5e1; border-radius: 8px; }"
            "QLabel { padding: 10px; }"
        )
        layout = QVBoxLayout(popup)
        layout.setContentsMargins(0, 0, 0, 0)
        label = QLabel()
        label.setTextFormat(Qt.TextFormat.RichText)
        label.setWordWrap(True)
        label.setMinimumWidth(280)
        label.setMaximumWidth(420)
        label.setText(self._bundle_payload_html(file_item))
        layout.addWidget(label)
        popup.adjustSize()
        anchor = view.viewport().mapToGlobal(view.visualRect(index).bottomRight())
        popup.move(anchor + QPoint(12, 8))
        popup.show()
        self._bundle_popup = popup

    def _hide_bundle_popup(self):
        if self._bundle_popup is not None:
            self._bundle_popup.close()
            self._bundle_popup.deleteLater()
            self._bundle_popup = None

    def _on_item_clicked(self, index):
        file_item = self._get_file_item_by_proxy_index(index)
        if not file_item:
            return
        self._current_selected_path = file_item.path
        if file_item.is_folder and (QApplication.keyboardModifiers() & Qt.AltModifier):
            self.signals.open_in_new_tab.emit(file_item.path)
        else:
            self.signals.file_selected.emit(file_item.path)

    def _on_item_double_clicked(self, index):
        file_item = self._get_file_item_by_proxy_index(index)
        if file_item:
            self._current_selected_path = file_item.path
            self.signals.file_double_clicked.emit(file_item.path)

    def _on_context_menu(self, position: QPoint):
        if self.metrics is not None:
            self.metrics.record("resource_context_menu_requested", view_mode=self.current_view_mode)
        try:
            sender = self.sender()
            view = sender if sender in self._resource_views() else self._active_resource_view()
        except RuntimeError:
            view = self._active_resource_view()
        if view is None:
            return
        index = view.indexAt(position)
        is_background = False
        if index.isValid():
            file_item = self._get_file_item_by_proxy_index(index)
            if not file_item:
                return
            path = file_item.path
            is_folder = file_item.is_folder
            self._current_selected_path = path
            sm = view.selectionModel()
            rows = sm.selectedRows(0) if sm else []
            clicked_in_selection = any(r.row() == index.row() for r in rows)
            if not clicked_in_selection:
                if hasattr(view, "selectRow"):
                    view.selectRow(index.row())
                else:
                    view.setCurrentIndex(index)
                    view.selectionModel().select(
                        index,
                        QItemSelectionModel.SelectionFlag.ClearAndSelect,
                    )
                self.signals.file_selected.emit(path)
        else:
            path = self._current_dir
            is_folder = True
            is_background = True
            self.clear_selection()
        if index.isValid():
            is_background = False

        if not path:
            return
        selected_count = len(self.get_selected_paths()) if not is_background else 0
        global_position = view.viewport().mapToGlobal(position)
        self.signals.context_menu_requested.emit(path, global_position)

        if self._try_native_context_menu(
            global_position,
            path,
            is_folder=is_folder,
            is_background=is_background,
            selected_count=selected_count,
        ):
            return

        self.context_menu.show_menu(
            global_position,
            path,
            is_folder=is_folder,
            is_background=is_background,
            selected_count=selected_count,
            current_view_mode=self.current_view_mode,
        )

    def _try_native_context_menu(
        self,
        global_position: QPoint,
        path: str,
        is_folder: bool,
        is_background: bool,
        selected_count: int,
    ) -> bool:
        """优先弹出 Win32 原生 Shell 菜单（顶部本软件命令 + 底部 Shell 菜单）。

        返回 True 表示已使用原生菜单（无论用户最终是否选择了命令），调用方应跳过 Qt 回退。
        返回 False 表示原生菜单不可用，调用方应继续使用现有 Qt 菜单。
        """
        # Win32 原生 Shell 右键菜单优先：默认开启。
        # 如需回退，可在配置中显式设置 enable_native_shell_context_menu = False。
        if not bool(self._config_get("enable_native_shell_context_menu", True)):
            return False
        policy = shell_menu_policy(self.config_manager)
        if not NATIVE_MENU_AVAILABLE:
            return False
        if is_this_pc_path(path):
            return False

        if is_background:
            folder = self._current_dir
            if not folder or is_this_pc_path(folder) or not os.path.isdir(folder):
                return False
            paths_for_native: list = []
            background_folder = folder
        else:
            paths_for_native = [p for p in self.get_selected_paths() if p and not is_this_pc_path(p)]
            if not paths_for_native and path and not is_this_pc_path(path):
                paths_for_native = [path]
            if not paths_for_native:
                return False
            # 跨父目录多选由原生菜单内部走 SHCreateShellItemArrayFromIDLists；这里不再前置剔除。
            background_folder = None

        allow_native, _reason = policy.should_try_native(paths_for_native if not is_background else ([background_folder] if background_folder else []), selected_count=max(1, selected_count))
        if not allow_native:
            return False
        started = policy.begin()
        try:
            multi = (selected_count > 1) and not is_background
            app_items = self.context_menu.build_native_app_items(
                path=path,
                is_folder=is_folder,
                multi=multi,
                is_background=is_background,
            )
            hwnd_owner = int(self.window().windowHandle().winId()) if self.window() and self.window().windowHandle() else 0
        except Exception:
            return False

        extended = bool(QApplication.keyboardModifiers() & Qt.KeyboardModifier.ShiftModifier)
        try:
            timeout_ms = int(self._config_get("native_shell_menu_timeout_ms", 900))
            watchdog_ms = int(self._config_get("native_shell_menu_watchdog_ms", 1200))
            use_split_branch = is_background or selected_count > 1
            max_shell_objects = int(self._config_get("native_shell_menu_max_objects", 100))
            chunk_size = int(self._config_get("native_shell_menu_chunk_size", 100))
            call_outcome: NativeMenuCallOutcome = show_native_menu_guarded(
                hwnd_owner=hwnd_owner,
                x=global_position.x(),
                y=global_position.y(),
                paths=paths_for_native,
                is_background=is_background,
                app_items=app_items,
                background_folder=background_folder,
                extended_verbs=extended,
                allowed_shell_classifications=(set(policy.SAFE_CLASSIFICATIONS) if policy.safe_shell_only() else None),
                timeout_ms=timeout_ms,
                watchdog_ms=watchdog_ms,
                max_shell_objects=max_shell_objects if use_split_branch else max(len(paths_for_native), 1),
                chunk_size=chunk_size if use_split_branch else max(len(paths_for_native), 1),
            )
            result = call_outcome.result
        except Exception:
            unhealthy, _ = policy.end(started, ok=False, had_exception=True, paths=paths_for_native)
            if unhealthy:
                self._notify_shell_menu_fallback()
            return False

        if call_outcome.timed_out or call_outcome.risk:
            unhealthy, _ = policy.end(started, ok=False, had_exception=False, paths=paths_for_native)
            if unhealthy:
                self._notify_shell_menu_fallback()
            return False

        if result is None:
            # 原生菜单初始化失败（COM/Win32 错误）：回退到 Qt 菜单
            unhealthy, _ = policy.end(started, ok=False, had_exception=False, paths=paths_for_native)
            if unhealthy:
                self._notify_shell_menu_fallback()
            return False

        unhealthy, _ = policy.end(started, ok=True, had_exception=False, paths=paths_for_native)
        if unhealthy:
            self._notify_shell_menu_fallback()
        kind, payload = result
        if kind == RESULT_APP and payload:
            target_path = path if is_background else (paths_for_native[0] if paths_for_native else path)
            # 多选 + 「属性」：使用 detached 子进程逐个打开系统属性，避免阻塞 UI 线程
            if payload == "properties" and not is_background and len(paths_for_native) > 1:
                try:
                    from utils.shell_context_menu_windows import open_windows_native_properties_multi
                    open_windows_native_properties_multi(paths_for_native)
                    return True
                except Exception:
                    pass
            self.signals.context_menu_action.emit(payload, target_path)
        elif kind == RESULT_SHELL:
            # Shell 命令可能改变文件系统/剪贴板状态，请求一次刷新
            self.signals.context_menu_action.emit("refresh", path)
        # RESULT_DISMISS：用户主动取消，不做任何动作
        return True

    def _notify_shell_menu_fallback(self):
        try:
            win = self.window()
            if win is not None and hasattr(win, "status_bar"):
                win.status_bar.set_operation("原生右键菜单已自动降级为 Qt 菜单（本次会话）")
        except Exception:
            pass

    def _on_context_menu_action(self, action_type: str, path: str):
        self.signals.context_menu_action.emit(action_type, path)

    def _get_file_item_by_index(self, index):
        return self._get_file_item_by_proxy_index(index)

    def _on_file_drop_requested(self, src_paths: list, position: QPoint, action: str):
        target_dir = self._current_dir
        view = self.sender() if self.sender() in self._resource_views() else self._active_resource_view()
        index = view.indexAt(position)
        if index.isValid():
            file_item = self._get_file_item_by_proxy_index(index)
            if file_item and file_item.is_folder:
                target_dir = file_item.path
        if target_dir and os.path.isdir(target_dir):
            meta_items = []
            try:
                meta_items = view.property("_last_drop_meta_items") or []
                view.setProperty("_last_drop_meta_items", None)
                # 取一次后清掉，避免下一次外部拖入误用旧值。
                self.table_view.setProperty("_last_drop_meta_items", None)
            except Exception:
                meta_items = []
            self.signals.file_drop_requested.emit(src_paths, target_dir, action)
            if meta_items:
                self.signals.file_drop_with_meta.emit(src_paths, target_dir, action, list(meta_items))

    def set_current_dir(self, folder_path: str):
        from utils.special_paths import is_this_pc_path, THIS_PC_PATH

        if is_this_pc_path(folder_path):
            self._current_dir = THIS_PC_PATH
        else:
            self._current_dir = os.path.abspath(folder_path) if folder_path else ""

    def load_files(self, files):
        batch_size = len(files or [])
        self._perf_metrics.count("file_manager.load_files.count", batch_size=batch_size)
        self._perf_metrics.start("file_manager.load_files")
        prev_paths = [p for p in self.get_selected_paths() if p]
        self.table_model.refresh(files)
        # modelReset 后 Qt 可能在本事件尾才调整列几何，延迟一帧再恢复宽度/排序/隐藏，避免刷新后列宽被冲掉
        QTimer.singleShot(0, self._restore_columns_after_model_change)
        QTimer.singleShot(40, lambda: self._restore_columns_after_model_change(apply_sort=False))
        self._scheduler.schedule(self._apply_group_spans, key="apply_group_spans", name="apply_group_spans")
        paths = [getattr(item, "path", "") for item in files[:256]]
        self._scheduler.schedule(lambda p=paths: self._icon_provider.warmup_for_paths(p, limit=256), key="icon_warmup", name="icon_warmup")
        if prev_paths:
            self._scheduler.schedule(lambda pp=list(prev_paths): self._restore_selection_paths(pp), key="restore_selection", name="restore_selection")
        self._perf_metrics.finish("file_manager.load_files", batch_size=batch_size)

    def _restore_columns_after_model_change(self, apply_sort=True):
        self._restore_column_config(apply_sort=apply_sort)
        if getattr(self, "current_view_mode", "detail") in EXPLORER_SINGLE_COLUMN_VIEW_MODES:
            self._fit_name_column_to_viewport()

    def _restore_selection_paths(self, paths: list):
        existing = [p for p in paths if p and os.path.exists(p)]
        if not existing:
            return
        self.select_paths(existing)

    def select_paths(self, paths: list):
        if not paths:
            return
        view = self._active_resource_view()
        sm = view.selectionModel()
        if sm is None:
            return
        want = set(paths)
        sel = QItemSelection()
        model = view.model()
        last_col = 0 if view is self.list_view else max(0, model.columnCount() - 1)
        for row in range(model.rowCount()):
            index = model.index(row, 0)
            file_item = self._get_file_item_by_proxy_index(index)
            if file_item and file_item.path in want:
                p0 = model.index(row, 0)
                p1 = model.index(row, last_col)
                if p0.isValid() and p1.isValid():
                    sel.select(p0, p1)
        if not sel.isEmpty():
            sm.clearSelection()
            sm.select(sel, QItemSelectionModel.SelectionFlag.Select)
            self._current_selected_path = paths[0]

    def get_selected_path(self):
        return self._current_selected_path

    def get_selected_paths(self):
        """名称列为第 0 列；按行选择时用该列取路径。"""
        selected = []
        view = self._active_resource_view()
        selection_model = view.selectionModel()
        if selection_model is None:
            return selected
        for index in selection_model.selectedRows(0):
            file_item = self._get_file_item_by_proxy_index(index)
            if file_item and file_item.path not in selected:
                selected.append(file_item.path)
        if not selected:
            seen_rows = set()
            for index in selection_model.selectedIndexes():
                if not index.isValid() or index.column() != 0:
                    continue
                if index.row() in seen_rows:
                    continue
                seen_rows.add(index.row())
                file_item = self._get_file_item_by_proxy_index(index)
                if file_item and file_item.path not in selected:
                    selected.append(file_item.path)
        return selected

    def select_file(self, file_path: str):
        self._current_selected_path = file_path
        view = self._active_resource_view()
        model = view.model()
        for row in range(model.rowCount()):
            index = model.index(row, 0)
            file_item = self._get_file_item_by_proxy_index(index)
            if file_item and file_item.path == file_path:
                if index.isValid():
                    if hasattr(view, "selectRow"):
                        view.selectRow(index.row())
                    else:
                        view.selectionModel().select(
                            index,
                            QItemSelectionModel.SelectionFlag.ClearAndSelect,
                        )
                        view.setCurrentIndex(index)
                    view.scrollTo(index)
                break

    def clear_selection(self):
        self._current_selected_path = ""
        for view in self._resource_views():
            view.clearSelection()

    def set_filter_text(self, text: str):
        t = (text or "").strip()
        self._filter_config = normalize_filter_config(self._filter_config, t)
        self._filter_config["name"] = t
        self.folder_filter_edit.blockSignals(True)
        self.folder_filter_edit.setText(text or "")
        self.folder_filter_edit.setVisible(bool(t))
        self.folder_filter_edit.blockSignals(False)
        self.proxy_model.set_filter_text(t)

    def set_show_hidden(self, show: bool):
        self.proxy_model.set_show_hidden(show)

    def _detail_row_height(self) -> int:
        density = self._resource_density()
        extra = {"compact": 6, "standard": 10, "comfortable": 14}.get(density, 10)
        metrics = self.table_view.fontMetrics() if hasattr(self, "table_view") else self.fontMetrics()
        return max(34, metrics.lineSpacing() + extra, 16 + extra)

    def _resource_density(self) -> str:
        raw = "standard"
        if self.config_manager is not None:
            try:
                raw = self.config_manager.get("resource_density", None)
                if not raw:
                    raw = self.config_manager.get("resource_detail_row_density", "standard")
            except Exception:
                raw = "standard"
        return normalize_resource_density(str(raw))

    def set_view_mode(self, mode: str):
        mode = normalize_explorer_view_mode(mode)
        self.current_view_mode = mode
        if hasattr(self, "resource_view_stack"):
            self.resource_view_stack.setCurrentWidget(self.table_view if mode == "detail" else self.list_view)
        self.table_view.verticalHeader().setVisible(False)
        self.table_view.horizontalHeader().setVisible(mode == "detail")
        self.table_view.setAlternatingRowColors(False)
        self.table_view.setShowGrid(False)
        self.table_view.setWordWrap(mode in EXPLORER_ICON_VIEW_MODES)
        density = self._resource_density()
        row_heights = {
            "xlarge_icons": 280,
            "large_icons": 144,
            "medium_icons": 88,
            "small_icons": {"compact": 36, "standard": 40, "comfortable": 44}[density],
            "list": {"compact": 26, "standard": 28, "comfortable": 32}[density],
            "detail": self._detail_row_height(),
            "tiles": 80,
            "content": 64,
        }
        self.table_view.verticalHeader().setDefaultSectionSize(row_heights.get(mode, 32))
        self.proxy_model._sort_mode = "name"
        if hasattr(self, "_file_delegate") and self._file_delegate is not None:
            self._file_delegate.set_density(density)
            self._file_delegate.set_view_mode(mode)
        if hasattr(self, "_list_delegate") and self._list_delegate is not None:
            self._list_delegate.set_density(density)
            self._list_delegate.set_view_mode(mode)
        self._configure_list_view_for_mode(mode)
        # 不在此处对列逐个 setColumnHidden(True/False) 再恢复，否则会短暂显示隐藏列并触发默认列宽，冲掉用户调整的宽度
        self._restore_column_config(apply_sort=False)
        if mode in EXPLORER_SINGLE_COLUMN_VIEW_MODES:
            self._fit_name_column_to_viewport()
        self.table_view.doItemsLayout()
        self.list_view.doItemsLayout()
        self.table_view.viewport().update()
        self.list_view.viewport().update()

    def _configure_list_view_for_mode(self, mode: str):
        if not hasattr(self, "list_view"):
            return
        self.list_view.setUniformItemSizes(False)
        self.list_view.setWrapping(True)
        self.list_view.setResizeMode(QListView.ResizeMode.Adjust)
        self.list_view.setMovement(QListView.Movement.Static)
        self.list_view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectItems)
        self.list_view.setSpacing(4)
        if mode in ("xlarge_icons", "large_icons", "medium_icons", "small_icons", "list"):
            self.list_view.setViewMode(QListView.ViewMode.IconMode)
            self.list_view.setFlow(QListView.Flow.LeftToRight)
            sizes = {
                "xlarge_icons": QSize(292, 332),
                "large_icons": QSize(168, 190),
                "medium_icons": QSize(120, 138),
                "small_icons": QSize(220, 34),
                "list": QSize(220, 30),
            }
            self.list_view.setGridSize(QSize() if self._group_key else sizes.get(mode, QSize(220, 30)))
            return
        self.list_view.setViewMode(QListView.ViewMode.ListMode)
        self.list_view.setFlow(QListView.Flow.TopToBottom)
        self.list_view.setWrapping(False)
        self.list_view.setGridSize(QSize())
        self.list_view.setSpacing(2 if mode == "content" else 4)

    def _fit_name_column_to_viewport(self):
        width = max(180, self.table_view.viewport().width() - 2)
        if width <= 0:
            width = max(180, self.table_view.width() - 2)
        was_restoring = self._restoring_columns
        self._restoring_columns = True
        try:
            self.table_view.setColumnWidth(0, width)
        finally:
            self._restoring_columns = was_restoring

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.current_view_mode in EXPLORER_SINGLE_COLUMN_VIEW_MODES:
            QTimer.singleShot(0, self._fit_name_column_to_viewport)
            QTimer.singleShot(0, self.list_view.doItemsLayout)

    def set_sort_column(self, column: int):
        self.table_view.sortByColumn(column, self.proxy_model.sortOrder())

    def set_sort_order(self, order: Qt.SortOrder):
        self.table_view.sortByColumn(self.proxy_model.sortColumn(), order)

    def _show_header_menu(self, position: QPoint):
        menu = QMenu(self)
        preset_menu = menu.addMenu("列方案")
        active_preset = self.get_column_state().get("preset_id", "general")
        for preset in EXPLORER_COLUMN_PRESETS:
            act = QAction(str(preset.get("title") or preset.get("id")), preset_menu)
            act.setCheckable(True)
            act.setChecked(active_preset == preset.get("id"))
            act.triggered.connect(lambda *_a, pid=preset.get("id", "general"): self.apply_column_preset(str(pid)))
            preset_menu.addAction(act)
        menu.addSeparator()
        common_columns = self.table_model.common_column_indexes() if hasattr(self.table_model, "common_column_indexes") else range(self.table_model.columnCount())
        seen = set()
        for col in common_columns:
            seen.add(col)
            title = str(self.table_model.headerData(col, Qt.Horizontal, Qt.DisplayRole) or col)
            action = QAction(title, menu)
            action.setCheckable(True)
            action.setChecked(not self.table_view.isColumnHidden(col))
            if col == 0:
                action.setEnabled(False)
            action.toggled.connect(lambda checked, c=col: self._set_column_visible(c, checked))
            menu.addAction(action)
        advanced_columns = [col for col in range(self.table_model.columnCount()) if col not in seen]
        if advanced_columns:
            menu.addSeparator()
            for col in advanced_columns:
                title = str(self.table_model.headerData(col, Qt.Horizontal, Qt.DisplayRole) or col)
                action = QAction(title, menu)
                action.setCheckable(True)
                action.setChecked(not self.table_view.isColumnHidden(col))
                action.toggled.connect(lambda checked, c=col: self._set_column_visible(c, checked))
                menu.addAction(action)
        menu.addSeparator()
        other = QAction("\u5176\u4ed6(M)...", menu)
        other.setEnabled(False)
        menu.addAction(other)
        header = self.table_view.horizontalHeader()
        menu.exec(header.mapToGlobal(position))

    def _set_column_visible(self, column: int, visible: bool):
        self.table_view.setColumnHidden(column, not visible)
        self._save_column_config()

    def apply_column_preset(self, preset_id: str):
        preset_id = str(preset_id or "general")
        preset = next((p for p in EXPLORER_COLUMN_PRESETS if p.get("id") == preset_id), EXPLORER_COLUMN_PRESETS[0])
        visible_ids = set(preset.get("column_ids") or ())
        self._restoring_columns = True
        try:
            for col in range(self.table_model.columnCount()):
                col_id = self.table_model.column_id(col)
                self.table_view.setColumnHidden(col, col_id not in visible_ids)
        finally:
            self._restoring_columns = False
        self._save_column_config()

    def get_column_state(self) -> dict:
        config = self.config_manager.get(self._column_config_key(), {}) if self.config_manager is not None else {}
        return {
            "preset_id": str((config or {}).get("preset_id") or "general"),
            "overrides": dict((config or {}).get("overrides") or {}),
        }

    def restore_column_state(self, state: dict):
        state = dict(state or {})
        config = self.config_manager.get(self._column_config_key(), {}) if self.config_manager is not None else {}
        config = dict(config or {})
        config["preset_id"] = str(state.get("preset_id") or "general")
        config["overrides"] = dict(state.get("overrides") or {})
        if self.config_manager is not None:
            self.config_manager.set(self._column_config_key(), config)
        self._restore_column_config(apply_sort=False)

    def _column_config_key(self):
        return "file_table_columns"

    def _forced_hidden_by_view_mode(self) -> set:
        """各视图模式下必须隐藏的列（与表头菜单里用户勾选的隐藏列合并）。

        列定义对齐 Explorer：0=名称 1=修改日期 2=类型 3=大小，4..8 为高级列默认隐藏。
        """
        n = self.table_model.columnCount()
        if self.current_view_mode == "detail":
            defaults = set(self.table_model.default_column_indexes()) if hasattr(self.table_model, "default_column_indexes") else {0, 1, 2, 3}
            return {c for c in range(n) if c not in defaults}
        if self.current_view_mode in (
            "list",
            "small_icons",
            "medium_icons",
            "large_icons",
            "xlarge_icons",
            "tiles",
            "content",
            "card",
        ):
            return {c for c in range(n) if c != 0}
        return set()

    def set_group_by(self, key: str, order: Qt.SortOrder = Qt.SortOrder.AscendingOrder):
        """分组依据（轻量版）：先按对应列排序，为后续分组锚点代理保留接口。"""
        self._group_key = (key or "").strip().lower()
        if self._group_key in ("none", "no", "off"):
            self._group_key = ""
        if self._group_key == "modified":
            self._group_key = "mtime"
        self._group_order = order
        self.group_model.set_group_by(self._group_key, order)
        self._configure_list_view_for_mode(self.current_view_mode)
        self._apply_group_spans()
        self._active_resource_view().doItemsLayout()
        self._active_resource_view().viewport().update()

    def get_group_state(self) -> dict:
        return {
            "key": self._group_key,
            "order": "desc" if self._group_order == Qt.SortOrder.DescendingOrder else "asc",
            "collapsed": self.group_model.collapsed_groups() if hasattr(self, "group_model") else [],
        }

    def restore_group_state(self, state: dict):
        state = state or {}
        order = (
            Qt.SortOrder.DescendingOrder
            if state.get("order") == "desc"
            else Qt.SortOrder.AscendingOrder
        )
        self.set_group_by(state.get("key", ""), order)
        collapsed = state.get("collapsed") or []
        if hasattr(self, "group_model"):
            self.group_model.set_collapsed_groups(collapsed)
            self._apply_group_spans()

    def get_sort_state(self) -> dict:
        header = self.table_view.horizontalHeader()
        return {
            "column": int(header.sortIndicatorSection()),
            "order": "desc" if header.sortIndicatorOrder() == Qt.SortOrder.DescendingOrder else "asc",
        }

    def restore_sort_state(self, state: dict):
        state = state or {}
        try:
            column = int(state.get("column", 0))
        except (TypeError, ValueError):
            column = 0
        order = (
            Qt.SortOrder.DescendingOrder
            if state.get("order") == "desc"
            else Qt.SortOrder.AscendingOrder
        )
        column = max(0, min(column, self.table_model.columnCount() - 1))
        self.table_view.sortByColumn(column, order)

    # 与 Explorer 默认详细信息视图一致的初始列宽：名称 / 修改日期 / 类型 / 大小
    _DEFAULT_EXPLORER_COLUMN_WIDTHS = {0: 260, 1: 150, 2: 130, 3: 90}
    # schema_version 用于在列定义改变时丢弃旧配置；与 Explorer 列对齐版本 = 2。
    _COLUMN_SCHEMA_VERSION = 3

    def _save_column_config(self):
        if self._restoring_columns or self.config_manager is None:
            return
        header = self.table_view.horizontalHeader()
        existing = self.config_manager.get(self._column_config_key(), {}) or {}
        preset_id = str(existing.get("preset_id") or "general")
        preset = next((p for p in EXPLORER_COLUMN_PRESETS if p.get("id") == preset_id), EXPLORER_COLUMN_PRESETS[0])
        preset_visible_ids = set(preset.get("column_ids") or ())
        hidden_now = [col for col in range(self.table_model.columnCount()) if self.table_view.isColumnHidden(col)]
        hidden_ids_now = {self.table_model.column_id(c) for c in hidden_now}
        all_ids = {self.table_model.column_id(c) for c in range(self.table_model.columnCount())}
        current_visible_ids = all_ids - hidden_ids_now
        overrides = {
            "show": sorted(current_visible_ids - preset_visible_ids),
            "hide": sorted(preset_visible_ids - current_visible_ids),
        }
        if getattr(self, "current_view_mode", "detail") != "detail":
            payload = dict(existing) if isinstance(existing, dict) else {}
            payload.setdefault("schema_version", self._COLUMN_SCHEMA_VERSION)
            payload.setdefault("schema_cols", self.table_model.columnCount())
            payload.setdefault("widths", {})
            payload.setdefault("hidden", [])
            payload["sort_column"] = header.sortIndicatorSection()
            payload["sort_order"] = "desc" if header.sortIndicatorOrder() == Qt.DescendingOrder else "asc"
            payload["preset_id"] = preset_id
            payload["overrides"] = overrides
            self.config_manager.set(self._column_config_key(), payload)
            return
        payload = {
            "schema_version": self._COLUMN_SCHEMA_VERSION,
            "schema_cols": self.table_model.columnCount(),
            "widths": {str(col): self.table_view.columnWidth(col) for col in range(self.table_model.columnCount())},
            "hidden": hidden_now,
            "sort_column": header.sortIndicatorSection(),
            "sort_order": "desc" if header.sortIndicatorOrder() == Qt.DescendingOrder else "asc",
            "preset_id": preset_id,
            "overrides": overrides,
        }
        self.config_manager.set(self._column_config_key(), payload)

    def _migrate_legacy_hash_column_config(self, config: dict) -> dict:
        """旧版 7 列含「#」列时，将列号与宽度映射到当前 6 列模型。"""
        widths = dict(config.get("widths") or {})
        int_keys = []
        for k in widths.keys():
            try:
                int_keys.append(int(k))
            except (TypeError, ValueError):
                continue
        legacy = max(int_keys, default=-1) >= 6
        if not legacy:
            try:
                legacy = int(config.get("sort_column", 0)) > 5
            except (TypeError, ValueError):
                legacy = False
        if not legacy:
            return config
        out = dict(config)
        new_widths = {}
        for k, w in widths.items():
            try:
                c = int(k)
            except (TypeError, ValueError):
                continue
            if c <= 0:
                continue
            nc = c - 1
            if 0 <= nc <= 5:
                new_widths[str(nc)] = w
        out["widths"] = new_widths
        nh = []
        for col in config.get("hidden", []) or []:
            try:
                c = int(col)
            except (TypeError, ValueError):
                continue
            if c <= 0:
                continue
            nc = c - 1
            if 0 <= nc <= 5:
                nh.append(nc)
        out["hidden"] = nh
        try:
            sc = int(config.get("sort_column", 0))
        except (TypeError, ValueError):
            sc = 0
        if sc <= 0:
            out["sort_column"] = 0
        else:
            out["sort_column"] = max(0, min(5, sc - 1))
        out["schema_cols"] = 6
        return out

    def _apply_explorer_default_widths(self):
        """应用 Explorer 默认详细信息视图的初始列宽。"""
        for col, width in self._DEFAULT_EXPLORER_COLUMN_WIDTHS.items():
            if 0 <= col < self.table_model.columnCount():
                self.table_view.setColumnWidth(col, int(width))

    def _restore_column_config(self, apply_sort=True):
        max_col = max(0, self.table_model.columnCount() - 1)
        forced = self._forced_hidden_by_view_mode()
        if self.config_manager is None:
            self._restoring_columns = True
            try:
                for col in range(self.table_model.columnCount()):
                    self.table_view.setColumnHidden(col, col in forced)
                self._apply_explorer_default_widths()
                if apply_sort:
                    self.table_view.sortByColumn(0, Qt.AscendingOrder)
            finally:
                self._restoring_columns = False
            return
        config = self.config_manager.get(self._column_config_key(), {}) or {}
        cur_cols = self.table_model.columnCount()
        prev_cols = int(config.get("schema_cols", 0) or 0)
        prev_version = int(config.get("schema_version", 0) or 0)
        version_outdated = prev_version != self._COLUMN_SCHEMA_VERSION
        if prev_cols != cur_cols or version_outdated:
            # 旧版 7 列 (含 "#") → 6 列：使用迁移函数（兼容历史 V1 数据）。
            if prev_cols == 7 and cur_cols >= 6 and not version_outdated:
                config = self._migrate_legacy_hash_column_config(config)
            else:
                # 列定义已变（V1 → V2 重排序，或列总数不一致）：丢弃旧的列号映射，
                # 仅保留 schema_version，使下方 widths/hidden 走默认路径。
                config = {
                    "schema_version": self._COLUMN_SCHEMA_VERSION,
                    "schema_cols": cur_cols,
                    "widths": {},
                    "hidden": [],
                }
        self._restoring_columns = True
        try:
            preset_id = str(config.get("preset_id") or "general")
            preset = next((p for p in EXPLORER_COLUMN_PRESETS if p.get("id") == preset_id), EXPLORER_COLUMN_PRESETS[0])
            preset_visible = {
                self.table_model.column_index(cid)
                for cid in (preset.get("column_ids") or ())
            }
            preset_visible = {idx for idx in preset_visible if idx >= 0}
            overrides = dict(config.get("overrides") or {})
            add_visible = set()
            remove_visible = set()
            for v in overrides.get("show", []) or []:
                idx = self.table_model.column_index(str(v))
                if idx >= 0:
                    add_visible.add(idx)
            for v in overrides.get("hide", []) or []:
                idx = self.table_model.column_index(str(v))
                if idx >= 0:
                    remove_visible.add(idx)
            hidden = set()
            for col in config.get("hidden", []):
                try:
                    c = int(col)
                    if 0 <= c <= max_col:
                        hidden.add(c)
                except (TypeError, ValueError):
                    continue
            if self.current_view_mode in (
                "list",
                "small_icons",
                "medium_icons",
                "large_icons",
                "xlarge_icons",
                "tiles",
                "content",
                "card",
            ):
                hidden = set(forced)
            else:
                if preset_visible:
                    hidden = {c for c in range(self.table_model.columnCount()) if c not in preset_visible}
                hidden -= add_visible
                hidden |= remove_visible
                hidden |= forced
            for col in range(self.table_model.columnCount()):
                self.table_view.setColumnHidden(col, col in hidden)
            widths = config.get("widths", {}) or {}
            if not widths:
                # 无配置（首次启动 / 旧版本迁移后）：应用 Explorer 默认列宽
                self._apply_explorer_default_widths()
            else:
                for col_text, width in widths.items():
                    try:
                        col = int(col_text)
                        if 0 <= col < self.table_model.columnCount():
                            self.table_view.setColumnWidth(col, max(40, int(width)))
                    except Exception:
                        continue
            if apply_sort:
                try:
                    raw_sort_col = int(config.get("sort_column", 0))
                except (TypeError, ValueError):
                    raw_sort_col = 0
                if raw_sort_col < 0 or raw_sort_col > max_col or raw_sort_col in hidden:
                    sort_column = 0
                else:
                    sort_column = raw_sort_col
                stored = config.get("sort_order")
                if stored == "desc":
                    sort_order = Qt.DescendingOrder
                elif stored == "asc":
                    sort_order = Qt.AscendingOrder
                elif sort_column in (1, 4, 5):
                    # 日期类列首击：较新项在上，与 Explorer 一致
                    sort_order = Qt.DescendingOrder
                else:
                    sort_order = Qt.AscendingOrder
                self.table_view.sortByColumn(sort_column, sort_order)
        finally:
            self._restoring_columns = False
