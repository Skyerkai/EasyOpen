import os
import string
import time
from pathlib import Path

from PySide6.QtCore import QObject, QPoint, Qt, QThread, QUrl, Signal, QMimeData
from PySide6.QtGui import QAction, QDrag
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLineEdit,
    QMenu,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

import sys
sys.path.insert(0, str(Path(__file__).parent.parent))
from signals.sidebar_signals import SidebarSignals
from utils.icon_provider import IconProvider
from utils.i18n import tr
from services.async_file_enumerator import enumerate_directory
from services.shell_navigation_service import NavigationNode, ShellNavigationService, normalize_node_path
from widgets.tree_context_menu import TreeContextMenu
from utils.project_favorite_scope import is_path_under_project_favorites
from utils.special_paths import is_this_pc_path
from utils.network_browser import enumerate_network_hosts, enumerate_network_shares
from services.shell_menu_policy import shell_menu_policy
from utils.native_shell_menu import (
    NATIVE_MENU_AVAILABLE,
    RESULT_APP,
    RESULT_SHELL,
    show_native_menu_guarded,
)
def normalize_resource_density(density: str) -> str:
    normalized = (density or "standard").strip().lower()
    if normalized == "normal":
        normalized = "standard"
    return normalized if normalized in {"compact", "standard", "comfortable"} else "standard"


class NavigationLoadWorker(QObject):
    finished = Signal(int, str, object, bool, float, str)

    def __init__(self, token: int, path: str, include_hidden: bool, timeout_ms: int = 800, max_entries: int = 5000):
        super().__init__()
        self.token = token
        self.path = path
        self.include_hidden = include_hidden
        self.timeout_ms = max(100, int(timeout_ms))
        self.max_entries = max(200, int(max_entries))

    def run(self):
        entries, complete, elapsed = enumerate_directory(
            self.path,
            include_hidden=self.include_hidden,
            dirs_only=True,
            timeout_ms=self.timeout_ms,
            max_entries=self.max_entries,
        )
        rows = [(entry.path, entry.name) for entry in entries]
        reason = ""
        if not complete:
            reason = "timeout" if elapsed >= max(1, self.timeout_ms) else "max_entries"
        self.finished.emit(self.token, self.path, rows, complete, elapsed, reason)


class LocalTreeWidget(QTreeWidget):
    zoom_requested = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._drag_start_pos = None

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_start_pos = event.pos()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if not (event.buttons() & Qt.MouseButton.LeftButton) or self._drag_start_pos is None:
            super().mouseMoveEvent(event)
            return
        if (event.pos() - self._drag_start_pos).manhattanLength() < 8:
            super().mouseMoveEvent(event)
            return
        item = self.itemAt(self._drag_start_pos)
        if item is None:
            return
        node = item.data(0, Qt.ItemDataRole.UserRole)
        path = node.path if isinstance(node, NavigationNode) else ""
        if not path or not os.path.exists(path):
            return
        drag = QDrag(self)
        mime = QMimeData()
        mime.setText(path)
        mime.setUrls([QUrl.fromLocalFile(path)])
        drag.setMimeData(mime)
        drag.exec(Qt.DropAction.CopyAction | Qt.DropAction.MoveAction, Qt.DropAction.CopyAction)

    def wheelEvent(self, event):
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.zoom_requested.emit(1 if event.angleDelta().y() > 0 else -1)
            event.accept()
            return
        super().wheelEvent(event)


class LocalNavigationTree(QWidget):
    """Local-first navigation tree with quick access, drives, and project favorites."""

    def __init__(self, parent=None, metadata_service=None, config_manager=None, metrics=None):
        super().__init__(parent)
        self.signals = SidebarSignals()
        self.metadata_service = metadata_service
        self.config_manager = config_manager
        self.metrics = metrics
        self.icon_provider = IconProvider()
        self.navigation_service = ShellNavigationService(config_manager, metadata_service)
        self.context_menu = TreeContextMenu(self)
        self.root_path = ""
        self._show_hidden = False
        self._current_focus_path = ""
        self._font_point_size = 9
        self._filter_text = ""
        self._load_threads = []
        self._load_workers = []
        self._load_token = 0
        self._pending_items = {}
        self._children_cache = {}
        self._refreshing_paths = set()
        self._setup_ui()
        self._setup_connections()
        self._restore_navigation_font()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        self.filter_edit = QLineEdit()
        self.filter_edit.setPlaceholderText("筛选快速访问/项目收藏...")
        layout.addWidget(self.filter_edit)

        self.tree_widget = LocalTreeWidget()
        self.tree_widget.setHeaderHidden(True)
        self.tree_widget.setEditTriggers(QTreeWidget.EditTrigger.NoEditTriggers)
        self.tree_widget.setIndentation(15)
        self.tree_widget.setUniformRowHeights(True)
        self.tree_widget.setAnimated(True)
        self.tree_widget.zoom_requested.connect(self._apply_zoom)
        layout.addWidget(self.tree_widget, 1)

    def _setup_connections(self):
        self.filter_edit.textChanged.connect(self._on_filter_changed)
        self.tree_widget.itemExpanded.connect(self._on_item_expanded)
        self.tree_widget.itemClicked.connect(self._on_item_clicked)
        self.tree_widget.itemCollapsed.connect(lambda item: self.signals.node_collapsed.emit(self._node_path(item)))
        self.tree_widget.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree_widget.customContextMenuRequested.connect(self._on_context_menu)
        self.context_menu.action_triggered.connect(self.signals.context_menu_action.emit)

    def _navigation_font_config_key(self) -> str:
        return "navigation_panel_font_point_size"

    def _restore_navigation_font(self):
        try:
            raw = int(self._config_get(self._navigation_font_config_key(), self._font_point_size))
        except (TypeError, ValueError):
            raw = self._font_point_size
        self._font_point_size = max(8, min(18, raw))
        self._apply_navigation_font_widgets()

    def _apply_navigation_font_widgets(self):
        density = normalize_resource_density(self._config_get("resource_density", "standard"))
        density_font_delta = {"compact": -1, "standard": 0, "comfortable": 1}[density]
        font = self.tree_widget.font()
        font.setPointSize(max(8, self._font_point_size + density_font_delta))
        self.tree_widget.setFont(font)
        self.filter_edit.setFont(font)
        row_padding = {"compact": 1, "standard": 3, "comfortable": 5}[density]
        self.tree_widget.setStyleSheet(f"QTreeView::item {{ padding-top: {row_padding}px; padding-bottom: {row_padding}px; }}")

    def _apply_zoom(self, delta: int):
        self._font_point_size = max(8, min(18, self._font_point_size + delta))
        self._apply_navigation_font_widgets()
        self._config_set(self._navigation_font_config_key(), int(self._font_point_size))

    def _config_get(self, key: str, default):
        return self.config_manager.get(key, default) if self.config_manager is not None else default

    def _config_set(self, key: str, value):
        if self.config_manager is not None:
            self.config_manager.set(key, value)

    def _node_path(self, item) -> str:
        node = item.data(0, Qt.ItemDataRole.UserRole) if item is not None else None
        return node.path if isinstance(node, NavigationNode) else ""

    def _node_id(self, item) -> str:
        node = item.data(0, Qt.ItemDataRole.UserRole) if item is not None else None
        return node.node_id if isinstance(node, NavigationNode) else ""

    def _make_item(self, parent, node: NavigationNode) -> QTreeWidgetItem:
        item = QTreeWidgetItem(parent)
        item.setText(0, node.label)
        item.setData(0, Qt.ItemDataRole.UserRole, node)
        if node.path:
            item.setToolTip(0, node.path)
        elif node.display_name:
            item.setToolTip(0, node.display_name)
        item.setIcon(0, self.icon_provider.get_shell_icon(node.icon_key or node.path or node.node_type))
        for child in getattr(node, "children", []) or []:
            self._make_item(item, child)
        if node.lazy:
            placeholder = QTreeWidgetItem(item)
            placeholder.setText(0, "...")
            placeholder.setData(
                0,
                Qt.ItemDataRole.UserRole,
                NavigationNode(node_id="placeholder", node_type="placeholder", display_name="..."),
            )
        return item

    def _path_label(self, path: str) -> str:
        if not path:
            return ""
        normalized = os.path.abspath(path)
        if os.path.splitdrive(normalized)[1] in ("\\", "/"):
            return normalized
        if self.metadata_service is not None and is_path_under_project_favorites(path, self.config_manager):
            return self.metadata_service.get_display_name(path)
        if self.metadata_service is not None and self._is_in_workspace(path):
            return self.metadata_service.get_display_name(path)
        return os.path.basename(normalized) or normalized

    def _passes_filter(self, path: str) -> bool:
        text = self._filter_text
        if not text:
            return True
        label = self._path_label(path).lower()
        return text in label or text in path.lower()

    def _default_quick_access(self):
        home = Path.home()
        candidates = [
            home / "Desktop",
            home / "Documents",
            home / "Downloads",
        ]
        return [str(path) for path in candidates if path.exists()]

    def _quick_access_paths(self):
        configured = self._config_get("quick_access_paths", []) or []
        recent = self._config_get("recent_workspace_paths", []) or []
        paths = []
        for path in [*configured, *self._default_quick_access(), *recent]:
            if path and os.path.exists(path) and path not in paths and self._passes_filter(path):
                paths.append(path)
        return paths[:16]

    def _favorite_project_paths(self):
        configured = self._config_get("favorite_project_paths", []) or []
        return [path for path in configured if path and os.path.isdir(path) and self._passes_filter(path)]

    def _drive_paths(self):
        drives = []
        if os.name == "nt":
            for letter in string.ascii_uppercase:
                path = f"{letter}:\\"
                if os.path.exists(path):
                    drives.append(path)
        else:
            drives.append("/")
        return drives

    def _load_children(self, item: QTreeWidgetItem):
        node = item.data(0, Qt.ItemDataRole.UserRole)
        if not isinstance(node, NavigationNode) or node.children_loaded:
            return
        if node.node_type == "network_root":
            item.takeChildren()
            hosts = enumerate_network_hosts(timeout_sec=2)
            for host in hosts:
                self._make_item(
                    item,
                    NavigationNode(
                        node_id=f"network_host:{host}",
                        node_type="network_host",
                        path=host,
                        display_name=host,
                        icon_key="network",
                        lazy=True,
                        capabilities=("open",),
                    ),
                )
            if not hosts:
                self._make_item(
                    item,
                    NavigationNode(
                        node_id="placeholder",
                        node_type="placeholder",
                        display_name="网络不可用或无可见主机",
                    ),
                )
            node.children_loaded = True
            item.setData(0, Qt.ItemDataRole.UserRole, node)
            return
        if node.node_type == "network_host":
            item.takeChildren()
            shares = enumerate_network_shares(node.path, timeout_sec=2)
            for share in shares:
                self._make_item(
                    item,
                    NavigationNode(
                        node_id=f"network_share:{share}",
                        node_type="network_share",
                        path=share,
                        display_name=share,
                        icon_key="network",
                        lazy=False,
                        capabilities=("open",),
                    ),
                )
            if not shares:
                self._make_item(
                    item,
                    NavigationNode(
                        node_id="placeholder",
                        node_type="placeholder",
                        display_name="无可访问共享",
                    ),
                )
            node.children_loaded = True
            item.setData(0, Qt.ItemDataRole.UserRole, node)
            return
        if not node.path:
            return
        cached = self._cached_children(node.path)
        if cached is not None:
            self._apply_children(item, node.path, cached, complete=True, elapsed_ms=0.0)
            if node.path not in self._refreshing_paths:
                self._refreshing_paths.add(node.path)
                self._start_child_load(item, node.path, background_refresh=True)
            return
        item.takeChildren()
        loading = QTreeWidgetItem(item)
        loading.setText(0, "加载中...")
        loading.setData(
            0,
            Qt.ItemDataRole.UserRole,
            NavigationNode(node_id="placeholder", node_type="placeholder", display_name="加载中..."),
        )
        self._start_child_load(item, node.path)

    def _start_child_load(self, item: QTreeWidgetItem, path: str, background_refresh: bool = False):
        self._load_token += 1
        token = self._load_token
        thread = QThread(self)
        is_network = path.startswith("\\\\") or path.lower().startswith("network://")
        timeout_key = "navigation_expand_timeout_network_ms" if is_network else "navigation_expand_timeout_ms"
        max_entries_key = "navigation_expand_max_entries_network" if is_network else "navigation_expand_max_entries_local"
        timeout_ms = self._config_get(timeout_key, self._config_get("navigation_expand_timeout_ms", 800))
        max_entries = self._config_get(max_entries_key, 2000 if is_network else 5000)
        worker = NavigationLoadWorker(token, path, self._show_hidden, timeout_ms=timeout_ms, max_entries=max_entries)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        self._pending_items[token] = (item, background_refresh)
        worker.finished.connect(self._on_worker_children_loaded, Qt.ConnectionType.QueuedConnection)
        worker.finished.connect(thread.quit)
        worker.finished.connect(lambda *args, w=worker: self._load_workers.remove(w) if w in self._load_workers else None)
        worker.finished.connect(worker.deleteLater)
        thread.finished.connect(lambda t=thread: self._load_threads.remove(t) if t in self._load_threads else None)
        thread.finished.connect(thread.deleteLater)
        self._load_threads.append(thread)
        self._load_workers.append(worker)
        thread.start()

    def _on_worker_children_loaded(self, token: int, path: str, rows, complete: bool, elapsed_ms: float, reason: str):
        payload = self._pending_items.pop(token, None)
        if path in self._refreshing_paths:
            self._refreshing_paths.discard(path)
        item, background_refresh = payload if isinstance(payload, tuple) else (payload, False)
        self._on_children_loaded(token, item, path, rows, complete, elapsed_ms, reason, background_refresh)

    def _cache_signature(self, path: str):
        try:
            stat = os.stat(path)
            return (stat.st_mtime_ns, stat.st_size)
        except OSError:
            return None

    def _cached_children(self, path: str):
        cache_ttl = max(0, int(self._config_get("navigation_cache_seconds", 20)))
        if cache_ttl <= 0:
            return None
        signature = self._cache_signature(path)
        cached = self._children_cache.get(os.path.normcase(os.path.abspath(path)))
        if not cached or cached.get("signature") != signature:
            return None
        if time.monotonic() - cached.get("loaded_at", 0) > cache_ttl:
            return None
        return list(cached.get("rows", []))

    def _store_children_cache(self, path: str, rows):
        key = os.path.normcase(os.path.abspath(path))
        self._children_cache[key] = {
            "signature": self._cache_signature(path),
            "loaded_at": time.monotonic(),
            "rows": list(rows),
        }
        if len(self._children_cache) > 512:
            oldest = sorted(self._children_cache.items(), key=lambda item: item[1].get("loaded_at", 0))[:128]
            for old_key, _value in oldest:
                self._children_cache.pop(old_key, None)

    def _on_children_loaded(
        self,
        token: int,
        item: QTreeWidgetItem,
        path: str,
        rows,
        complete: bool,
        elapsed_ms: float,
        reason: str,
        background_refresh: bool = False,
    ):
        if token != self._load_token:
            return
        self._apply_children(item, path, rows, complete=complete, elapsed_ms=elapsed_ms, reason=reason, background_refresh=background_refresh)

    def stop_background_loads(self):
        self._load_token += 1
        self._pending_items.clear()
        for thread in list(self._load_threads):
            try:
                thread.requestInterruption()
                thread.quit()
                thread.wait(150)
            except RuntimeError:
                pass
        self._load_threads.clear()
        self._load_workers.clear()

    def closeEvent(self, event):
        self.stop_background_loads()
        super().closeEvent(event)

    def _apply_children(
        self,
        item: QTreeWidgetItem,
        path: str,
        rows,
        complete: bool,
        elapsed_ms: float,
        reason: str = "",
        background_refresh: bool = False,
    ):
        if item is None:
            return
        try:
            node = item.data(0, Qt.ItemDataRole.UserRole)
        except RuntimeError:
            return
        if not isinstance(node, NavigationNode) or node.path != path:
            return
        try:
            item.takeChildren()
            for child_path, _name in rows:
                child_node = NavigationNode(
                    node_id=f"folder:{normalize_node_path(child_path)}",
                    node_type="folder",
                    path=child_path,
                    display_name=self._path_label(child_path),
                    icon_key=child_path,
                    lazy=True,
                    capabilities=("open", "open_new_tab", "pin_quick", "pin_project"),
                )
                self._make_item(item, child_node)
            if not complete and not background_refresh:
                more_item = QTreeWidgetItem(item)
                if reason == "timeout":
                    more_item.setText(0, "加载超时，点击重试加载")
                    more_item.setData(0, Qt.ItemDataRole.UserRole + 1, "retry_load")
                else:
                    more_item.setText(0, "结果较多，请刷新继续加载...")
                more_item.setData(
                    0,
                    Qt.ItemDataRole.UserRole,
                    NavigationNode(node_id="placeholder", node_type="placeholder", display_name="partial"),
                )
            node.children_loaded = bool(complete)
            item.setData(0, Qt.ItemDataRole.UserRole, node)
            if complete:
                self._store_children_cache(path, rows)
            if self.metrics is not None:
                self.metrics.record(
                    "navigation_expand",
                    path=path,
                    elapsed_ms=elapsed_ms,
                    count=len(rows),
                    complete=bool(complete),
                )
            self.signals.node_expanded.emit(path)
        except RuntimeError:
            return

    def _filtered_navigation_roots(self):
        roots = self.navigation_service.navigation_roots(self.root_path)
        if not self._filter_text:
            return roots
        return [node for node in (self._filter_node(root) for root in roots) if node is not None]

    def _filter_node(self, node: NavigationNode):
        children = [child for child in (self._filter_node(child) for child in (node.children or [])) if child is not None]
        if children or self._passes_node_filter(node):
            clone = NavigationNode(
                node_id=node.node_id,
                node_type=node.node_type,
                path=node.path,
                display_name=node.display_name,
                icon_source=node.icon_source,
                icon_key=node.icon_key,
                icon_path=node.icon_path,
                pinned=node.pinned,
                hidden=node.hidden,
                order=node.order,
                capabilities=node.capabilities,
                lazy=node.lazy and not children,
                children_loaded=node.children_loaded or bool(children),
                children=children,
                group_id=node.group_id,
                group_label=node.group_label,
                drive_total=node.drive_total,
                drive_free=node.drive_free,
                drive_used_ratio=node.drive_used_ratio,
            )
            return clone
        return None

    def _passes_node_filter(self, node: NavigationNode) -> bool:
        text = self._filter_text
        if not text:
            return True
        label = (node.display_name or "").lower()
        path = (node.path or "").lower()
        return text in label or text in path

    def _build_tree(self, selected_path: str = ""):
        self.tree_widget.clear()
        started = time.monotonic()
        for node in self._filtered_navigation_roots():
            item = self._make_item(self.tree_widget, node)
            if node.node_id in {"quick_access", "this_pc", "project_favorites"}:
                item.setExpanded(True)
        self._restore_expanded_paths()
        if selected_path:
            self.select_node(selected_path)
        if self.metrics is not None:
            try:
                self.metrics.record(
                    "navigation_tree_build",
                    elapsed_ms=(time.monotonic() - started) * 1000,
                    count=self.tree_widget.topLevelItemCount(),
                )
            except Exception:
                pass
        return
        known = get_known_folder_paths()
        quick = self._make_item(self.tree_widget, NavigationNode("root", "", "快速访问"))
        for key, label in (
            ("desktop", "桌面"),
            ("downloads", "下载"),
            ("documents", "文档"),
            ("pictures", "图片"),
        ):
            p = known.get(key) or ""
            if p and os.path.exists(p):
                self._make_item(quick, NavigationNode("known_folder", p, label, lazy=True))
        for path in self._quick_access_paths():
            self._make_item(quick, NavigationNode("quick", path, self._path_label(path), lazy=os.path.isdir(path)))
        quick.setExpanded(True)

        one_drive = known.get("onedrive") or ""
        if one_drive and os.path.isdir(one_drive):
            od = self._make_item(self.tree_widget, NavigationNode("root", "", "OneDrive"))
            self._make_item(od, NavigationNode("onedrive", one_drive, "OneDrive", lazy=True))
            od.setExpanded(True)

        computer = self._make_item(self.tree_widget, NavigationNode("root", "", "此电脑"))
        for key, label in (
            ("desktop", "桌面"),
            ("documents", "文档"),
            ("downloads", "下载"),
            ("pictures", "图片"),
            ("music", "音乐"),
            ("videos", "视频"),
            ("objects3d", "3D 对象"),
        ):
            p = known.get(key) or ""
            if p and os.path.exists(p):
                self._make_item(computer, NavigationNode("known_folder", p, label, lazy=True))
        for path in self._drive_paths():
            self._make_item(computer, NavigationNode("drive", path, path, lazy=True))
        computer.setExpanded(True)

        network = self._make_item(self.tree_widget, NavigationNode("root", "", "网络"))
        self._make_item(network, NavigationNode("network_root", "network://", "网络", lazy=True))
        network.setExpanded(False)

        favorites = self._make_item(self.tree_widget, NavigationNode("root", "", "项目收藏"))
        for path in self._favorite_project_paths():
            self._make_item(favorites, NavigationNode("project", path, self._path_label(path), lazy=True))
        favorites.setExpanded(True)
        self._restore_expanded_paths()
        if selected_path:
            self.select_node(selected_path)

    def load_tree(self, root_path: str = "", selected_path: str = "", expanded_paths: set = None):
        self.root_path = os.path.abspath(root_path) if root_path else self.root_path
        if expanded_paths is not None:
            self._config_set("navigation_expanded_paths", sorted(expanded_paths))
        self._build_tree(selected_path=selected_path or self._current_focus_path)

    def refresh_tree(self, selected_path: str = ""):
        self._build_tree(selected_path=selected_path or self._current_focus_path)

    def set_show_hidden(self, show: bool):
        self._show_hidden = bool(show)
        self._children_cache.clear()
        self.refresh_tree(self._current_focus_path)

    def set_current_focus_path(self, path: str):
        self._current_focus_path = path or ""

    def get_tree_mode(self) -> str:
        return "local"

    def _is_in_workspace(self, path: str) -> bool:
        if not self.root_path or not path:
            return False
        try:
            root = os.path.normcase(os.path.abspath(self.root_path))
            target = os.path.normcase(os.path.abspath(path))
            return target == root or target.startswith(root + os.sep)
        except Exception:
            return False

    def _get_top_level_project(self, path: str) -> str:
        if not self._is_in_workspace(path):
            return ""
        root = os.path.abspath(self.root_path)
        target = os.path.abspath(path)
        if target == root:
            return ""
        first = os.path.relpath(target, root).split(os.sep)[0]
        candidate = os.path.join(root, first)
        return candidate if os.path.isdir(candidate) else ""

    def _on_filter_changed(self, text: str):
        self._filter_text = (text or "").strip().lower()
        self.refresh_tree(self._current_focus_path)

    def _on_item_expanded(self, item: QTreeWidgetItem):
        self._load_children(item)
        self._save_expanded_paths()

    def _on_item_clicked(self, item: QTreeWidgetItem, column: int):
        _ = column
        if item.data(0, Qt.ItemDataRole.UserRole + 1) == "retry_load":
            parent = item.parent()
            if parent is not None:
                parent_node = parent.data(0, Qt.ItemDataRole.UserRole)
                if isinstance(parent_node, NavigationNode):
                    parent_node.children_loaded = False
                    parent.setData(0, Qt.ItemDataRole.UserRole, parent_node)
                    self._load_children(parent)
            return
        path = self._node_path(item)
        node = item.data(0, Qt.ItemDataRole.UserRole)
        if not path or (isinstance(node, NavigationNode) and node.node_type == "network_root"):
            return
        self._current_focus_path = path
        if (
            QApplication.keyboardModifiers() & Qt.KeyboardModifier.ControlModifier
            and (is_this_pc_path(path) or os.path.isdir(path))
        ):
            self.signals.open_in_new_tab_requested.emit(path)
            return
        self.signals.node_selected.emit(path)

    def _on_context_menu(self, position: QPoint):
        item = self.tree_widget.itemAt(position)
        path = self._node_path(item)
        node = item.data(0, Qt.ItemDataRole.UserRole) if item is not None else None
        if not isinstance(node, NavigationNode):
            return
        capabilities = set(node.capabilities or ())
        if not path and "hide" not in capabilities:
            return
        global_position = self.tree_widget.mapToGlobal(position)
        if "hide" not in capabilities and path and self._try_native_context_menu(global_position, path):
            return
        menu = QMenu(self)
        can_open = bool(path and (is_this_pc_path(path) or os.path.exists(path)))
        if can_open:
            open_action = QAction(tr("common.open"), menu)
            open_action.triggered.connect(lambda: self.signals.context_menu_action.emit("open", path))
            menu.addAction(open_action)
            if is_this_pc_path(path) or os.path.isdir(path):
                new_tab_action = QAction(tr("tree.open_new_tab"), menu)
                new_tab_action.triggered.connect(lambda: self.signals.context_menu_action.emit("open_new_tab", path))
                menu.addAction(new_tab_action)
        if path and os.path.exists(path):
            external_action = QAction(tr("tree.open_external"), menu)
            reveal_action = QAction(tr("tree.reveal"), menu)
            copy_path_action = QAction(tr("tree.copy_path"), menu)
            properties_action = QAction(tr("common.properties"), menu)
            external_action.triggered.connect(lambda: self.signals.context_menu_action.emit("open_external", path))
            reveal_action.triggered.connect(lambda: self.signals.context_menu_action.emit("reveal", path))
            copy_path_action.triggered.connect(lambda: self.signals.context_menu_action.emit("copy_path", path))
            properties_action.triggered.connect(lambda: self.signals.context_menu_action.emit("properties", path))
            menu.addAction(external_action)
            menu.addAction(reveal_action)
            menu.addAction(copy_path_action)
            menu.addAction(properties_action)
            if os.path.isdir(path):
                menu.addSeparator()
                if "pin_quick" in capabilities:
                    pin_quick_action = QAction(tr("tree.pin_quick_access"), menu)
                    pin_quick_action.triggered.connect(lambda: self.signals.context_menu_action.emit("pin_quick_access", path))
                    menu.addAction(pin_quick_action)
                if "unpin_quick" in capabilities:
                    unpin_quick_action = QAction(tr("tree.unpin_quick_access"), menu)
                    unpin_quick_action.triggered.connect(lambda: self.signals.context_menu_action.emit("unpin_quick_access", path))
                    menu.addAction(unpin_quick_action)
                if "pin_project" in capabilities:
                    pin_project_action = QAction(tr("tree.add_project_favorite"), menu)
                    pin_project_action.triggered.connect(lambda: self.signals.context_menu_action.emit("add_project_favorite", path))
                    menu.addAction(pin_project_action)
                if "unpin_project" in capabilities:
                    unpin_project_action = QAction(tr("tree.remove_project_favorite"), menu)
                    unpin_project_action.triggered.connect(lambda: self.signals.context_menu_action.emit("remove_project_favorite", path))
                    menu.addAction(unpin_project_action)
        if "hide" in capabilities:
            menu.addSeparator()
            hide_action = QAction(tr("navigation.hide_node"), menu)
            hide_action.triggered.connect(lambda _checked=False, n=node: self._hide_navigation_node(n))
            menu.addAction(hide_action)
        manage_action = QAction(tr("navigation.manage_hidden"), menu)
        manage_action.triggered.connect(lambda: self.signals.context_menu_action.emit("navigation_settings", path or ""))
        if menu.actions():
            menu.addSeparator()
        menu.addAction(manage_action)
        refresh_action = QAction(tr("navigation.refresh"), menu)
        refresh_action.triggered.connect(lambda: self.refresh_tree(self._current_focus_path))
        menu.addAction(refresh_action)
        menu.exec(global_position)
        return
        if not path or (isinstance(node, NavigationNode) and node.node_type.startswith("network")):
            return
        global_position = self.tree_widget.mapToGlobal(position)
        if self._try_native_context_menu(global_position, path):
            return
        menu = QMenu(self)
        open_action = QAction("打开", menu)
        new_tab_action = QAction("在当前 pane 新标签打开", menu)
        external_action = QAction("用系统打开", menu)
        reveal_action = QAction("在资源管理器中定位", menu)
        copy_path_action = QAction("复制路径", menu)
        properties_action = QAction("属性", menu)
        pin_action = QAction("加入项目收藏", menu)
        unpin_action = QAction("从项目收藏移除", menu)
        refresh_action = QAction("刷新导航", menu)
        menu.addAction(open_action)
        if os.path.isdir(path):
            menu.addAction(new_tab_action)
        menu.addAction(external_action)
        menu.addAction(reveal_action)
        menu.addAction(copy_path_action)
        menu.addAction(properties_action)
        menu.addAction(pin_action)
        menu.addAction(unpin_action)
        menu.addSeparator()
        menu.addAction(refresh_action)
        open_action.triggered.connect(lambda: self.signals.context_menu_action.emit("open", path))
        new_tab_action.triggered.connect(lambda: self.signals.context_menu_action.emit("open_new_tab", path))
        external_action.triggered.connect(lambda: self.signals.context_menu_action.emit("open_external", path))
        reveal_action.triggered.connect(lambda: self.signals.context_menu_action.emit("reveal", path))
        copy_path_action.triggered.connect(lambda: self.signals.context_menu_action.emit("copy_path", path))
        properties_action.triggered.connect(lambda: self.signals.context_menu_action.emit("properties", path))
        pin_action.triggered.connect(lambda: self._add_favorite(path))
        unpin_action.triggered.connect(lambda: self._remove_favorite(path))
        refresh_action.triggered.connect(lambda: self.refresh_tree(self._current_focus_path))
        menu.exec(global_position)

    def _try_native_context_menu(self, global_position: QPoint, path: str) -> bool:
        """侧边栏接入原生 Shell 菜单：成功返回 True 让调用方跳过 Qt 回退。"""
        if not bool(self._config_get("enable_native_shell_context_menu", True)):
            return False
        policy = shell_menu_policy(self.config_manager)
        if not NATIVE_MENU_AVAILABLE:
            return False
        if not path or is_this_pc_path(path) or not os.path.exists(path):
            return False
        is_folder = os.path.isdir(path)
        allow_native, _reason = policy.should_try_native([path], selected_count=1)
        if not allow_native:
            return False
        started = policy.begin()
        try:
            app_items = self.context_menu.build_native_app_items(
                path=path,
                is_folder=is_folder,
                multi=False,
                is_background=False,
            )
        except Exception:
            return False
        try:
            from PySide6.QtWidgets import QApplication
            hwnd_owner = (
                int(self.window().windowHandle().winId())
                if self.window() and self.window().windowHandle()
                else 0
            )
            extended = bool(QApplication.keyboardModifiers() & Qt.KeyboardModifier.ShiftModifier)
            timeout_ms = int(self._config_get("native_shell_menu_timeout_ms", 900))
            watchdog_ms = int(self._config_get("native_shell_menu_watchdog_ms", 1200))
            outcome = show_native_menu_guarded(
                hwnd_owner=hwnd_owner,
                x=global_position.x(),
                y=global_position.y(),
                paths=[path],
                is_background=False,
                app_items=app_items,
                background_folder=None,
                extended_verbs=extended,
                allowed_shell_classifications=(set(policy.SAFE_CLASSIFICATIONS) if policy.safe_shell_only() else None),
                timeout_ms=timeout_ms,
                watchdog_ms=watchdog_ms,
                max_shell_objects=100,
                chunk_size=100,
            )
            result = outcome.result
        except Exception:
            unhealthy, _ = policy.end(started, ok=False, had_exception=True, paths=[path])
            if unhealthy:
                self._notify_shell_menu_fallback()
            return False
        if outcome.timed_out or outcome.risk:
            unhealthy, _ = policy.end(started, ok=False, had_exception=False, paths=[path])
            if unhealthy:
                self._notify_shell_menu_fallback()
            return False
        if result is None:
            unhealthy, _ = policy.end(started, ok=False, had_exception=False, paths=[path])
            if unhealthy:
                self._notify_shell_menu_fallback()
            return False
        unhealthy, _ = policy.end(started, ok=True, had_exception=False, paths=[path])
        if unhealthy:
            self._notify_shell_menu_fallback()
        kind, payload = result
        if kind == RESULT_APP and payload:
            self.signals.context_menu_action.emit(payload, path)
        elif kind == RESULT_SHELL:
            self.signals.context_menu_action.emit("refresh", path)
        return True

    def _notify_shell_menu_fallback(self):
        try:
            win = self.window()
            if win is not None and hasattr(win, "status_bar"):
                win.status_bar.set_operation("原生右键菜单已自动降级为 Qt 菜单（本次会话）")
        except Exception:
            pass

    def _hide_navigation_node(self, node: NavigationNode):
        if not node or not node.node_id:
            return
        self.navigation_service.set_node_hidden(node.node_id, True)
        focus = self._current_focus_path
        if normalize_node_path(focus) == normalize_node_path(node.path):
            focus = ""
        self.refresh_tree(focus)

    def _add_current_favorite(self):
        path = self._current_focus_path
        if path and os.path.isdir(path):
            self._add_favorite(path)

    def _add_favorite(self, path: str):
        favorites = self._config_get("favorite_project_paths", []) or []
        path = os.path.abspath(path)
        favorites = [item for item in favorites if os.path.normcase(os.path.abspath(item)) != os.path.normcase(path)]
        favorites.insert(0, path)
        self._config_set("favorite_project_paths", favorites[:64])
        self.refresh_tree(path)

    def _remove_favorite(self, path: str):
        path_norm = os.path.normcase(os.path.abspath(path))
        favorites = [
            item for item in (self._config_get("favorite_project_paths", []) or [])
            if os.path.normcase(os.path.abspath(item)) != path_norm
        ]
        self._config_set("favorite_project_paths", favorites)
        self.refresh_tree(self._current_focus_path)

    def _save_expanded_paths(self):
        paths = []
        for index in range(self.tree_widget.topLevelItemCount()):
            self._collect_expanded_paths(self.tree_widget.topLevelItem(index), paths)
        self._config_set("navigation_expanded_paths", paths[:256])

    def _collect_expanded_paths(self, item: QTreeWidgetItem, paths: list):
        path = self._node_path(item)
        if path and item.isExpanded():
            paths.append(path)
        for index in range(item.childCount()):
            self._collect_expanded_paths(item.child(index), paths)

    def collect_expanded_paths(self) -> set:
        paths = []
        for index in range(self.tree_widget.topLevelItemCount()):
            self._collect_expanded_paths(self.tree_widget.topLevelItem(index), paths)
        return set(paths)

    def _restore_expanded_paths(self):
        for path in self._config_get("navigation_expanded_paths", []) or []:
            item = self.find_item_by_path(path)
            if item is not None:
                item.setExpanded(True)

    def find_item_by_path(self, path: str):
        target = normalize_node_path(path) if path else ""
        if not target:
            return None
        for index in range(self.tree_widget.topLevelItemCount()):
            found = self._find_item_recursive(self.tree_widget.topLevelItem(index), target)
            if found is not None:
                return found
        return None

    def _find_item_recursive(self, item: QTreeWidgetItem, target_norm: str):
        path = self._node_path(item)
        if path and normalize_node_path(path) == target_norm:
            return item
        for index in range(item.childCount()):
            found = self._find_item_recursive(item.child(index), target_norm)
            if found is not None:
                return found
        return None

    def select_node(self, path: str):
        item = self.find_item_by_path(path)
        if item is not None:
            self.tree_widget.setCurrentItem(item)

    def expand_path(self, path: str):
        item = self.find_item_by_path(path)
        if item is not None:
            item.setExpanded(True)

    def collapse_path(self, path: str):
        item = self.find_item_by_path(path)
        if item is not None:
            item.setExpanded(False)

    def remove_path(self, path: str):
        item = self.find_item_by_path(path)
        if item is None:
            return
        parent = item.parent()
        if parent is not None:
            parent.removeChild(item)
        else:
            idx = self.tree_widget.indexOfTopLevelItem(item)
            if idx >= 0:
                self.tree_widget.takeTopLevelItem(idx)
