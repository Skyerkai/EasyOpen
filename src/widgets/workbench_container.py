
import os
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QWidget, QVBoxLayout, QSplitter

import sys
sys.path.insert(0, str(Path(__file__).parent.parent))
from widgets.workbench_pane import WorkbenchPane
from widgets.file_manager_widget import normalize_explorer_view_mode


class WorkbenchContainer(QWidget):
    selection_changed = Signal(str)
    path_changed = Signal(str)
    context_menu_action = Signal(str, str)
    file_drop_requested = Signal(list, str, str)
    file_drop_with_meta = Signal(list, str, str, list)
    file_count_changed = Signal(int)
    active_pane_changed = Signal(str)
    operation_message = Signal(str)
    keyboard_file_operation = Signal(str)
    inline_rename_requested = Signal(str, str)
    auto_organize_requested = Signal(str)
    # (selected_count, total_size_bytes, visible_count)
    selection_summary_changed = Signal(int, int, int)

    def __init__(
        self,
        metadata_service=None,
        parent=None,
        opener_provider=None,
        open_with_icon_resolver=None,
        metrics=None,
        config_manager=None,
        clipboard_manager=None,
    ):
        super().__init__(parent)
        self.metadata_service = metadata_service
        self.opener_provider = opener_provider
        self.open_with_icon_resolver = open_with_icon_resolver
        self.metrics = metrics
        self.config_manager = config_manager
        self.clipboard_manager = clipboard_manager
        self.workspace_root = ""
        self.layout_mode = "single"
        self.panes = []
        self.active_pane = None
        self._show_hidden = False
        self._view_mode = normalize_explorer_view_mode(
            config_manager.get("view_mode", "detail") if config_manager is not None else "detail"
        )
        self._filter_text = ""
        self._main_layout = QVBoxLayout(self)
        self._main_layout.setContentsMargins(0, 0, 0, 0)
        self._main_layout.setSpacing(0)
        self.set_layout_mode("single")

    def _clear_layout(self):
        while self._main_layout.count():
            item = self._main_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                self._stop_loads_recursive(widget)
                widget.deleteLater()

    def _stop_loads_recursive(self, widget):
        if hasattr(widget, "stop_background_loads"):
            widget.stop_background_loads()
        for child in widget.findChildren(QWidget):
            if hasattr(child, "stop_background_loads"):
                child.stop_background_loads()

    def _create_pane(self, index: int) -> WorkbenchPane:
        pane = WorkbenchPane(
            str(index + 1),
            metadata_service=self.metadata_service,
            parent=self,
            opener_provider=self.opener_provider,
            open_with_icon_resolver=self.open_with_icon_resolver,
            metrics=self.metrics,
            config_manager=self.config_manager,
            clipboard_manager=self.clipboard_manager,
        )
        pane.set_workspace_root(self.workspace_root)
        pane.set_show_hidden(self._show_hidden)
        pane.set_view_mode(self._view_mode)
        pane.activated.connect(self._on_pane_activated)
        pane.selection_changed.connect(self.selection_changed.emit)
        pane.path_changed.connect(self.path_changed.emit)
        pane.context_menu_action.connect(self.context_menu_action.emit)
        pane.file_drop_requested.connect(self.file_drop_requested.emit)
        pane.file_drop_with_meta.connect(self.file_drop_with_meta.emit)
        pane.file_count_changed.connect(self._on_pane_file_count_changed)
        pane.content_open_requested.connect(self._on_content_open_requested)
        pane.keyboard_file_operation.connect(self._on_pane_keyboard_file_operation)
        pane.inline_rename_requested.connect(self.inline_rename_requested.emit)
        pane.auto_organize_requested.connect(self.auto_organize_requested.emit)
        pane.selection_summary_changed.connect(self._on_pane_selection_summary_changed)
        return pane

    def _on_pane_selection_summary_changed(self, count: int, total_size: int, visible: int):
        if self.sender() is self.active_pane:
            self.selection_summary_changed.emit(int(count), int(total_size), int(visible))

    def try_inline_rename(self) -> bool:
        if self.active_pane and hasattr(self.active_pane, "try_inline_rename"):
            return self.active_pane.try_inline_rename()
        return False

    def _on_pane_keyboard_file_operation(self, op: str):
        if self.sender() is not self.active_pane:
            return
        self.keyboard_file_operation.emit(op)

    def _build_layout(self, mode: str):
        self._clear_layout()
        self.panes = []
        if mode == "hsplit":
            splitter = QSplitter(Qt.Horizontal, self)
            self.panes = [self._create_pane(0), self._create_pane(1)]
            for pane in self.panes:
                splitter.addWidget(pane)
            splitter.setSizes([1, 1])
            self._main_layout.addWidget(splitter)
        elif mode == "vsplit":
            splitter = QSplitter(Qt.Vertical, self)
            self.panes = [self._create_pane(0), self._create_pane(1)]
            for pane in self.panes:
                splitter.addWidget(pane)
            splitter.setSizes([1, 1])
            self._main_layout.addWidget(splitter)
        elif mode == "grid":
            outer = QSplitter(Qt.Vertical, self)
            top = QSplitter(Qt.Horizontal, outer)
            bottom = QSplitter(Qt.Horizontal, outer)
            self.panes = [self._create_pane(i) for i in range(4)]
            top.addWidget(self.panes[0]); top.addWidget(self.panes[1])
            bottom.addWidget(self.panes[2]); bottom.addWidget(self.panes[3])
            outer.addWidget(top); outer.addWidget(bottom)
            top.setSizes([1, 1]); bottom.setSizes([1, 1]); outer.setSizes([1, 1])
            self._main_layout.addWidget(outer)
        else:
            pane = self._create_pane(0)
            self.panes = [pane]
            self._main_layout.addWidget(pane)

    def set_layout_mode(self, mode: str):
        if mode not in ("single", "hsplit", "vsplit", "grid"):
            mode = "single"
        old_state = self.export_state()
        old_state["layout_mode"] = mode
        self.restore_state(old_state)

    def set_workspace_root(self, root_path: str):
        self.workspace_root = root_path or ""
        for pane in self.panes:
            pane.set_workspace_root(self.workspace_root)

    def set_active_pane(self, pane: WorkbenchPane):
        self.active_pane = pane
        for candidate in self.panes:
            candidate.set_active(candidate is pane)
        self.active_pane_changed.emit(pane.pane_id)
        self.file_count_changed.emit(pane.get_visible_count())

    def _on_pane_activated(self, pane_id: str):
        for pane in self.panes:
            if pane.pane_id == pane_id:
                self.set_active_pane(pane)
                path = pane.get_current_path()
                if path:
                    self.path_changed.emit(path)
                sel = pane.get_selected_path()
                if sel:
                    self.selection_changed.emit(sel)
                break

    def _on_pane_file_count_changed(self, count: int):
        if self.sender() is self.active_pane:
            self.file_count_changed.emit(count)

    def _find_pane_by_id(self, pane_id: str):
        for pane in self.panes:
            if pane.pane_id == pane_id:
                return pane
        return None

    def _on_content_open_requested(self, file_path: str, source_pane_id: str):
        target = self._find_pane_by_id(source_pane_id)
        if target is not None:
            self.set_active_pane(target)
        self.selection_changed.emit(file_path)

    def get_active_path(self) -> str:
        return self.active_pane.get_current_path() if self.active_pane else self.workspace_root

    def get_active_selection(self) -> str:
        return self.active_pane.get_selected_path() if self.active_pane else self.workspace_root

    def get_active_selections(self):
        if self.active_pane and hasattr(self.active_pane, "get_selected_paths"):
            return self.active_pane.get_selected_paths()
        return [self.workspace_root] if self.workspace_root else []

    def open_path_in_active_pane(self, path: str, new_tab: bool = False):
        if self.active_pane is None and self.panes:
            self.set_active_pane(self.panes[0])
        if self.active_pane:
            if new_tab and hasattr(self.active_pane, "open_path_in_new_tab"):
                self.active_pane.open_path_in_new_tab(path)
                return
            self.active_pane.load_path(path)

    def refresh_active_pane(self):
        if self.active_pane:
            self.active_pane.refresh()

    def refresh_all_panes(self):
        for pane in self.panes:
            pane.refresh()
        if self.active_pane:
            self.file_count_changed.emit(self.active_pane.get_visible_count())

    def refresh_changed_paths(self, paths):
        refreshed_active = False
        for pane in self.panes:
            if hasattr(pane, "refresh_changed_paths"):
                refreshed = pane.refresh_changed_paths(paths)
                if pane is self.active_pane and refreshed:
                    refreshed_active = True
        if self.active_pane and refreshed_active:
            self.file_count_changed.emit(self.active_pane.get_visible_count())

    def clear_resource_caches(self):
        for pane in self.panes:
            rs = getattr(pane, "resource_service", None)
            if rs is not None and hasattr(rs, "clear_cache"):
                rs.clear_cache()

    def retranslate_ui(self):
        for pane in self.panes:
            if hasattr(pane, "retranslate_ui"):
                pane.retranslate_ui()

    def reload_icons(self):
        for pane in self.panes:
            if hasattr(pane, "reload_icons"):
                pane.reload_icons()

    def rebuild_shortcuts(self):
        for pane in self.panes:
            if hasattr(pane, "rebuild_shortcuts"):
                pane.rebuild_shortcuts()

    def set_filter_text(self, text: str):
        """仅作用于当前活动面板中当前资源标签页的列表筛选（每标签页独立）。"""
        self._filter_text = text or ""
        if self.active_pane:
            self.active_pane.set_filter_text(self._filter_text)
            self.file_count_changed.emit(self.active_pane.get_visible_count())

    def set_show_hidden(self, show: bool):
        self._show_hidden = bool(show)
        for pane in self.panes:
            pane.set_show_hidden(self._show_hidden)

    def set_view_mode(self, mode: str):
        """仅作用于当前活动面板中当前资源标签页（每标签页独立）。"""
        self._view_mode = normalize_explorer_view_mode(mode)
        if self.config_manager is not None:
            try:
                self.config_manager.set("view_mode", self._view_mode)
            except Exception:
                pass
        if self.active_pane:
            self.active_pane.set_view_mode(self._view_mode)

    def select_in_active_pane(self, path: str):
        if self.active_pane:
            self.active_pane.select_path(path)

    def sort_active_resource_by_column(self, column: int):
        if self.active_pane and hasattr(self.active_pane, "sort_active_resource_by_column"):
            self.active_pane.sort_active_resource_by_column(column)

    def export_state(self):
        return {
            "layout_mode": self.layout_mode,
            "active_pane_index": self.panes.index(self.active_pane) if self.active_pane in self.panes else 0,
            "panes": [pane.export_state() for pane in self.panes],
        }

    def restore_state(self, state: dict):
        if not state:
            self.layout_mode = "single"
            self._build_layout(self.layout_mode)
            if self.panes:
                self.set_active_pane(self.panes[0])
                if self.workspace_root:
                    self.panes[0].set_workspace_root(self.workspace_root)
            return
        target_layout = state.get("layout_mode", self.layout_mode)
        if target_layout not in ("single", "hsplit", "vsplit", "grid"):
            target_layout = "single"
        self.layout_mode = target_layout
        self._build_layout(self.layout_mode)
        pane_states = state.get("panes", [])
        
        # 验证工作区根目录路径是否有效
        valid_workspace_root = self.workspace_root if (self.workspace_root and os.path.isdir(self.workspace_root)) else ""
        
        for idx, pane in enumerate(self.panes):
            pane.set_workspace_root(valid_workspace_root)
            if idx < len(pane_states):
                pane.restore_state(pane_states[idx])
            elif valid_workspace_root:
                pane.restore_state({"mode": "resource", "resource_tabs": [valid_workspace_root], "active_resource_index": 0})
        if self.panes:
            active_index = max(0, min(state.get("active_pane_index", 0), len(self.panes)-1))
            self.set_active_pane(self.panes[active_index])

    def stop_background_loads(self):
        for pane in list(self.panes):
            if hasattr(pane, "stop_background_loads"):
                pane.stop_background_loads()
