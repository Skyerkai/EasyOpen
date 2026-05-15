from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QTreeWidget,
    QTreeWidgetItem,
    QLineEdit,
    QToolButton,
    QMenu,
)
from PySide6.QtCore import Qt, QPoint, QSize, QMimeData, QUrl, Signal
from PySide6.QtGui import QBrush, QColor, QDrag, QIcon, QAction
from pathlib import Path
import os
import sys
from utils.i18n import tr
from utils.icon_theme import get_icon_theme_manager

sys.path.insert(0, str(Path(__file__).parent.parent))
from signals.sidebar_signals import SidebarSignals
from utils.icon_provider import IconProvider
from utils.resource_visibility import is_hidden_resource_name
from widgets.tree_context_menu import TreeContextMenu
from utils.performance_metrics import PerformanceMetrics


class DraggableProjectTree(QTreeWidget):
    zoom_requested = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._drag_start_pos = None

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._drag_start_pos = event.pos()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if not (event.buttons() & Qt.LeftButton) or self._drag_start_pos is None:
            super().mouseMoveEvent(event)
            return
        if (event.pos() - self._drag_start_pos).manhattanLength() < 8:
            super().mouseMoveEvent(event)
            return
        item = self.itemAt(self._drag_start_pos)
        if item is None:
            return
        path = item.data(0, Qt.UserRole)
        if not path or path == "__placeholder__" or not os.path.exists(path):
            return
        drag = QDrag(self)
        mime = QMimeData()
        mime.setText(path)
        mime.setUrls([QUrl.fromLocalFile(path)])
        drag.setMimeData(mime)
        drag.exec(Qt.CopyAction | Qt.MoveAction, Qt.CopyAction)

    def wheelEvent(self, event):
        if event.modifiers() & Qt.ControlModifier:
            self.zoom_requested.emit(1 if event.angleDelta().y() > 0 else -1)
            event.accept()
            return
        super().wheelEvent(event)


class SidebarWidget(QWidget):
    """结构树侧边栏组件。V0.3.21：补充 remove_path 以提高删除后的树响应速度。"""

    def __init__(self, parent=None, metadata_service=None):
        super().__init__(parent)
        self.signals = SidebarSignals()
        self.icon_provider = IconProvider()
        self.context_menu = TreeContextMenu(self)
        self.metadata_service = metadata_service
        self.root_path = ""
        self._show_hidden = False
        self._tree_mode = "project"
        self._current_project_only = False
        self._current_focus_path = ""
        self._project_filter_text = ""
        self._group_by_tag = False
        self._font_point_size = 9
        self._perf_metrics = PerformanceMetrics()
        self._setup_ui()
        self._setup_connections()

    def wheelEvent(self, event):
        if event.modifiers() & Qt.ControlModifier:
            self._apply_zoom(1 if event.angleDelta().y() > 0 else -1)
            event.accept()
            return
        super().wheelEvent(event)

    def _apply_zoom(self, delta: int):
        self._font_point_size = max(8, min(18, self._font_point_size + delta))
        font = self.tree_widget.font()
        font.setPointSize(self._font_point_size)
        self.tree_widget.setFont(font)
        self.project_filter_edit.setFont(font)

    def _setup_ui(self):
        self._load_icons()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        controls_row = QHBoxLayout()
        controls_row.setContentsMargins(4, 4, 4, 0)
        controls_row.setSpacing(4)

        self.mode_button = QToolButton()
        self.mode_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.mode_button.setToolTip(tr("sidebar.switch_mode"))
        self.mode_button.setIconSize(QSize(16, 16))
        self.mode_button.setAutoRaise(True)
        self.mode_menu = QMenu(self.mode_button)
        self.resource_mode_action = QAction(self._resource_mode_icon, tr("sidebar.resource_mode"), self)
        self.project_mode_action = QAction(self._project_mode_icon, tr("sidebar.project_mode"), self)
        self.mode_menu.addAction(self.resource_mode_action)
        self.mode_menu.addAction(self.project_mode_action)
        self.mode_button.setMenu(self.mode_menu)

        self.show_all_button = QToolButton()
        self.show_all_button.setIcon(self._show_all_icon)
        self.show_all_button.setIconSize(QSize(16, 16))
        self.show_all_button.setToolTip(tr("sidebar.show_all_projects"))
        self.show_all_button.setAutoRaise(True)

        self.current_project_button = QToolButton()
        self.current_project_button.setIcon(self._current_project_icon)
        self.current_project_button.setIconSize(QSize(16, 16))
        self.current_project_button.setToolTip(tr("sidebar.current_project_only"))
        self.current_project_button.setAutoRaise(True)

        self.summary_button = QToolButton()
        self.summary_button.setIcon(self._summary_icon)
        self.summary_button.setIconSize(QSize(16, 16))
        self.summary_button.setToolTip(tr("sidebar.project_summary"))
        self.summary_button.setAutoRaise(True)

        self.group_by_tag_button = QToolButton()
        self.group_by_tag_button.setIcon(self._tag_group_icon)
        self.group_by_tag_button.setIconSize(QSize(16, 16))
        self.group_by_tag_button.setCheckable(True)
        self.group_by_tag_button.setToolTip(tr("sidebar.group_by_tag"))
        self.group_by_tag_button.setAutoRaise(True)

        controls_row.addWidget(self.mode_button)
        controls_row.addWidget(self.show_all_button)
        controls_row.addWidget(self.current_project_button)
        controls_row.addWidget(self.summary_button)
        controls_row.addWidget(self.group_by_tag_button)
        controls_row.addStretch(1)
        layout.addLayout(controls_row)

        self.project_filter_edit = QLineEdit()
        self.project_filter_edit.setPlaceholderText(tr("sidebar.project_filter"))
        self.project_filter_edit.setToolTip(tr("sidebar.project_filter_tip"))
        layout.addWidget(self.project_filter_edit)

        self.tree_widget = DraggableProjectTree()
        self.tree_widget.setHeaderHidden(True)
        self.tree_widget.setEditTriggers(QTreeWidget.NoEditTriggers)
        self.tree_widget.setExpandsOnDoubleClick(False)
        self.tree_widget.setIndentation(15)
        self.tree_widget.setUniformRowHeights(True)
        self.tree_widget.setAnimated(True)
        self.tree_widget.zoom_requested.connect(self._apply_zoom)
        layout.addWidget(self.tree_widget)
        self.mode_button.setVisible(False)
        self._update_mode_button()
        self._update_mode_buttons()

    def _setup_connections(self):
        self.tree_widget.itemExpanded.connect(self._on_item_expanded)
        self.tree_widget.itemCollapsed.connect(self._on_item_collapsed)
        self.tree_widget.itemClicked.connect(self._on_item_clicked)
        self.tree_widget.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree_widget.customContextMenuRequested.connect(self._on_context_menu)
        self.context_menu.action_triggered.connect(self._on_context_menu_action)
        self.resource_mode_action.triggered.connect(lambda: self._apply_mode("resource"))
        self.project_mode_action.triggered.connect(lambda: self._apply_mode("project"))
        self.show_all_button.clicked.connect(self._show_all_projects)
        self.current_project_button.clicked.connect(self._show_current_project_only)
        self.summary_button.clicked.connect(self.signals.project_summary_requested.emit)
        self.group_by_tag_button.clicked.connect(self._toggle_group_by_tag)
        self.project_filter_edit.textChanged.connect(self._on_project_filter_changed)

    def _load_icons(self):
        theme = get_icon_theme_manager()
        self._resource_mode_icon = theme.icon("tree_mode_resource")
        self._project_mode_icon = theme.icon("tree_mode_project")
        self._show_all_icon = theme.icon("show_all_projects")
        self._current_project_icon = theme.icon("current_project")
        self._summary_icon = theme.icon("project_summary")
        self._tag_group_icon = theme.icon("tag_manager")

    def reload_icons(self):
        self._load_icons()
        self.resource_mode_action.setIcon(self._resource_mode_icon)
        self.project_mode_action.setIcon(self._project_mode_icon)
        self.show_all_button.setIcon(self._show_all_icon)
        self.current_project_button.setIcon(self._current_project_icon)
        self.summary_button.setIcon(self._summary_icon)
        self.group_by_tag_button.setIcon(self._tag_group_icon)
        self._update_mode_button()

    def retranslate_ui(self):
        self.mode_button.setToolTip(tr("sidebar.switch_mode"))
        self.resource_mode_action.setText(tr("sidebar.resource_mode"))
        self.project_mode_action.setText(tr("sidebar.project_mode"))
        self.show_all_button.setToolTip(tr("sidebar.show_all_projects"))
        self.current_project_button.setToolTip(tr("sidebar.current_project_only"))
        self.summary_button.setToolTip(tr("sidebar.project_summary"))
        self.group_by_tag_button.setToolTip(tr("sidebar.group_by_tag"))
        self.project_filter_edit.setPlaceholderText(tr("sidebar.project_filter"))
        self.project_filter_edit.setToolTip(tr("sidebar.project_filter_tip"))
        self._update_mode_button()

    def _update_mode_button(self):
        if self._tree_mode == "project":
            self.mode_button.setIcon(self._project_mode_icon)
            self.mode_button.setToolTip(tr("sidebar.current_project_mode"))
        else:
            self.mode_button.setIcon(self._resource_mode_icon)
            self.mode_button.setToolTip(tr("sidebar.current_resource_mode"))

    def _update_mode_buttons(self):
        self.show_all_button.setEnabled(True)
        self.current_project_button.setEnabled(True)
        self.summary_button.setEnabled(True)
        self.group_by_tag_button.setEnabled(True)
        self.project_filter_edit.setEnabled(True)
        self.project_filter_edit.setVisible(True)

    def _apply_mode(self, mode: str):
        self._tree_mode = "project"
        self._update_mode_button()
        self._update_mode_buttons()
        self.refresh_tree(selected_path=self._current_focus_path or self.root_path)
        self.signals.tree_mode_changed.emit(self._tree_mode)
        current_project = self._get_top_level_project(self._current_focus_path)
        self.signals.project_scope_changed.emit(current_project if (self._current_project_only and current_project) else self.root_path)

    def _on_project_filter_changed(self, text: str):
        self._project_filter_text = text.strip().lower()
        if self._tree_mode == "project":
            self.refresh_tree(selected_path=self._current_focus_path or self.root_path)

    def _show_all_projects(self):
        self._current_project_only = False
        self.refresh_tree(selected_path=self._current_focus_path or self.root_path)
        if self.root_path:
            self.signals.project_scope_changed.emit(self.root_path)

    def _show_current_project_only(self):
        self._current_project_only = True
        self.refresh_tree(selected_path=self._current_focus_path or self.root_path)
        current_project = self._get_top_level_project(self._current_focus_path)
        if current_project:
            self.signals.project_scope_changed.emit(current_project)

    def _toggle_group_by_tag(self):
        self._group_by_tag = self.group_by_tag_button.isChecked()
        self.refresh_tree(selected_path=self._current_focus_path or self.root_path)

    def get_tree_mode(self) -> str:
        return "project"

    def set_show_hidden(self, show: bool):
        self._show_hidden = bool(show)

    def set_current_focus_path(self, path: str):
        self._current_focus_path = path or ""

    def _get_display_name(self, path: str) -> str:
        if self.metadata_service is not None:
            return self.metadata_service.get_display_name(path)
        return os.path.basename(path) or path

    def _make_folder_item(self, parent, folder_path: str) -> QTreeWidgetItem:
        item = QTreeWidgetItem(parent)
        item.setText(0, self._get_display_name(folder_path))
        item.setData(0, Qt.UserRole, folder_path)
        item.setToolTip(0, folder_path)
        item.setIcon(0, self.icon_provider.get_folder_icon())
        self._apply_project_color(item, folder_path)
        return item

    def _get_project_color(self, path: str) -> str:
        if self.metadata_service is None:
            return ""
        project_path = self._get_top_level_project(path) or (path if os.path.abspath(path) != os.path.abspath(self.root_path or "") else "")
        if not project_path:
            return ""
        try:
            record = self.metadata_service.ensure_record(project_path, is_folder=True)
            return record.custom_properties.get("project_color", "")
        except Exception:
            return ""

    def _apply_project_color(self, item: QTreeWidgetItem, path: str):
        color = self._get_project_color(path)
        if color:
            item.setBackground(0, QBrush(QColor(color).lighter(155)))

    def _on_item_expanded(self, item: QTreeWidgetItem):
        path = item.data(0, Qt.UserRole)
        if item.childCount() > 0:
            first_child = item.child(0)
            if first_child.data(0, Qt.UserRole) == "__placeholder__":
                item.removeChild(first_child)
                self._load_children(item, path)
        self.signals.node_expanded.emit(path)

    def _on_item_collapsed(self, item: QTreeWidgetItem):
        path = item.data(0, Qt.UserRole)
        self.signals.node_collapsed.emit(path)

    def _on_item_clicked(self, item: QTreeWidgetItem, column: int):
        path = item.data(0, Qt.UserRole)
        if isinstance(path, str) and path.startswith("__group__"):
            return
        self._current_focus_path = path
        self.signals.node_selected.emit(path)

    def _on_context_menu(self, position: QPoint):
        item = self.tree_widget.itemAt(position)
        if item:
            path = item.data(0, Qt.UserRole)
            if isinstance(path, str) and path.startswith("__group__"):
                return
            global_position = self.tree_widget.mapToGlobal(position)
            self.context_menu.show_menu(global_position, path, is_folder=True)

    def _on_context_menu_action(self, action_type: str, path: str):
        self.signals.context_menu_action.emit(action_type, path)

    def _load_children(self, parent_item: QTreeWidgetItem, parent_path: str):
        self._perf_metrics.start("sidebar.load_children")
        folder_count = 0
        try:
            entries = sorted(os.listdir(parent_path), key=lambda x: x.lower())
        except Exception:
            self._perf_metrics.finish("sidebar.load_children", parent=parent_path, folder_count=0)
            return

        for entry in entries:
            if not self._show_hidden and is_hidden_resource_name(entry):
                continue
            entry_path = os.path.join(parent_path, entry)
            if not os.path.isdir(entry_path):
                continue
            folder_count += 1

            child_item = self._make_folder_item(parent_item, entry_path)
            try:
                has_child_folder = any(
                    os.path.isdir(os.path.join(entry_path, sub_entry))
                    and (self._show_hidden or not is_hidden_resource_name(sub_entry))
                    for sub_entry in os.listdir(entry_path)
                )
            except Exception:
                has_child_folder = False

            if has_child_folder:
                placeholder_item = QTreeWidgetItem(child_item)
                placeholder_item.setText(0, "...")
                placeholder_item.setData(0, Qt.UserRole, "__placeholder__")
        self._perf_metrics.finish("sidebar.load_children", parent=parent_path, folder_count=folder_count)

    def _find_item_by_path_recursive(self, parent_item: QTreeWidgetItem, path: str):
        if parent_item.data(0, Qt.UserRole) == path:
            return parent_item
        for index in range(parent_item.childCount()):
            result = self._find_item_by_path_recursive(parent_item.child(index), path)
            if result is not None:
                return result
        return None

    def find_item_by_path(self, path: str):
        for index in range(self.tree_widget.topLevelItemCount()):
            result = self._find_item_by_path_recursive(self.tree_widget.topLevelItem(index), path)
            if result is not None:
                return result
        return None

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

    def _collect_expanded_paths_recursive(self, item: QTreeWidgetItem, results: set):
        path = item.data(0, Qt.UserRole)
        if path and item.isExpanded():
            results.add(path)
        for i in range(item.childCount()):
            self._collect_expanded_paths_recursive(item.child(i), results)

    def collect_expanded_paths(self) -> set:
        expanded = set()
        for index in range(self.tree_widget.topLevelItemCount()):
            self._collect_expanded_paths_recursive(self.tree_widget.topLevelItem(index), expanded)
        return expanded

    def _restore_expanded_paths(self, expanded_paths: set):
        for path in list(expanded_paths):
            item = self.find_item_by_path(path)
            if item is not None:
                item.setExpanded(True)

    def _get_top_level_project(self, path: str) -> str:
        if not self.root_path or not path:
            return ""
        try:
            path_abs = os.path.abspath(path)
            root_abs = os.path.abspath(self.root_path)
            if path_abs == root_abs:
                return ""
            if not path_abs.startswith(root_abs + os.sep):
                return ""
            relative = os.path.relpath(path_abs, root_abs)
            first_part = relative.split(os.sep)[0]
            candidate = os.path.join(root_abs, first_part)
            return candidate if os.path.isdir(candidate) else ""
        except Exception:
            return ""

    def _iter_visible_top_projects(self):
        if not self.root_path or not os.path.isdir(self.root_path):
            return []
        try:
            entries = sorted(os.listdir(self.root_path), key=lambda x: x.lower())
        except Exception:
            return []
        folders = []
        for entry in entries:
            if not self._show_hidden and is_hidden_resource_name(entry):
                continue
            full_path = os.path.join(self.root_path, entry)
            if os.path.isdir(full_path):
                folders.append(full_path)
        if self._current_project_only:
            current_project = self._get_top_level_project(self._current_focus_path)
            if current_project:
                folders = [path for path in folders if os.path.abspath(path) == os.path.abspath(current_project)]
        if self._project_filter_text:
            folders = [
                path for path in folders
                if self._project_filter_text in self._get_display_name(path).lower() or self._project_filter_text in os.path.basename(path).lower()
            ]
        return sorted(folders, key=self._project_sort_key)

    def _project_sort_key(self, path: str):
        if self.metadata_service is None:
            return (999, "", self._get_display_name(path).lower())
        try:
            record = self.metadata_service.ensure_record(path, is_folder=True)
            category = record.custom_properties.get("project_category", "⭐⭐⭐")
            categories = self.metadata_service.get_project_categories()
            order = categories.get(category, {}).get("order", 999)
            return (order, category, self._get_display_name(path).lower())
        except Exception:
            return (999, "", self._get_display_name(path).lower())

    def _project_tag_group(self, path: str) -> str:
        if self.metadata_service is None:
            return "未设置标签"
        try:
            record = self.metadata_service.ensure_record(path, is_folder=True)
            return record.primary_tag or (record.tags[0] if record.tags else "未设置标签")
        except Exception:
            return "未设置标签"

    def _make_tag_group_item(self, tag_name: str) -> QTreeWidgetItem:
        item = QTreeWidgetItem(self.tree_widget)
        item.setText(0, tag_name)
        item.setData(0, Qt.UserRole, f"__group__:{tag_name}")
        item.setIcon(0, self._tag_group_icon)
        item.setExpanded(True)
        if self.metadata_service is not None and tag_name != "未设置标签":
            try:
                color = self.metadata_service.get_tag_registry().get(tag_name, {}).get("color", "")
                if color:
                    item.setBackground(0, QBrush(QColor(color).lighter(165)))
            except Exception:
                pass
        return item

    def _load_project_mode_tree(self, selected_path: str = "", expanded_paths: set = None):
        self.tree_widget.clear()
        if not os.path.exists(self.root_path):
            return
        project_paths = self._iter_visible_top_projects()
        if self._group_by_tag:
            group_items = {}
            for project_path in project_paths:
                group_name = self._project_tag_group(project_path)
                group_item = group_items.get(group_name)
                if group_item is None:
                    group_item = self._make_tag_group_item(group_name)
                    group_items[group_name] = group_item
                child_item = self._make_folder_item(group_item, project_path)
                self._load_children(child_item, project_path)
        else:
            for project_path in project_paths:
                child_item = self._make_folder_item(self.tree_widget, project_path)
                self._load_children(child_item, project_path)
        if expanded_paths:
            self._restore_expanded_paths(set(expanded_paths))
        if selected_path:
            self.select_node(selected_path)

    def load_tree(self, root_path: str, selected_path: str = "", expanded_paths: set = None):
        self._perf_metrics.start("sidebar.load_tree")
        self.root_path = root_path
        self.tree_widget.clear()
        if not os.path.exists(root_path):
            self._perf_metrics.finish("sidebar.load_tree", root_path=root_path, projects=0)
            return
        self._load_project_mode_tree(selected_path=selected_path, expanded_paths=expanded_paths)
        self._perf_metrics.finish("sidebar.load_tree", root_path=root_path, projects=self.tree_widget.topLevelItemCount())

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

    def refresh_tree(self, selected_path: str = ""):
        if self.root_path:
            expanded_paths = self.collect_expanded_paths()
            self.load_tree(self.root_path, selected_path=selected_path, expanded_paths=expanded_paths)
