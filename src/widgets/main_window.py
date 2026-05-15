from PySide6.QtWidgets import (
    QMainWindow,
    QWidget,
    QVBoxLayout,
    QSplitter,
    QInputDialog,
    QMessageBox,
    QApplication,
    QFileDialog,
)
from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QIcon, QShortcut
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from utils.runtime_paths import app_ico_path, icons_dir
from utils.special_paths import THIS_PC_PATH, is_this_pc_path
from utils.project_favorite_scope import is_path_under_project_favorites
from utils.wsl_path import windows_path_to_wsl_posix
from utils.app_info import current_app_info
from utils.i18n import I18nManager, set_i18n_manager, tr
from utils.icon_theme import IconThemeManager, set_icon_theme_manager
from services.shortcut_registry import ShortcutRegistry

sys.path.insert(0, str(Path(__file__).parent.parent))
from widgets.local_navigation_tree import LocalNavigationTree
from widgets.menu_bar import MenuBar
from widgets.set_path_dialog import SetPathDialog
from widgets.settings_center_dialog import SettingsCenterDialog
from widgets.project_summary_dialog import ProjectSummaryDialog
from widgets.project_dashboard_dialog import ProjectDashboardDialog
from widgets.open_with_settings_dialog import OpenWithSettingsDialog
from widgets.graph_map_window import GraphMapWindow
from widgets.project_category_manager_dialog import ProjectCategoryManagerDialog
from widgets.global_search_dialog import GlobalSearchDialog
from widgets.status_bar import StatusBar
from widgets.workbench_container import WorkbenchContainer
from widgets.tool_bar import ToolBar
from widgets.search_box import SearchBox
from widgets.filter_dialog import FilterDialog
from widgets.auto_organize_dialog import AutoOrganizeDialog
from widgets.task_queue_dialog import TaskQueueDialog
from widgets.bundle_type_manager_dialog import BundleTypeManagerDialog
from widgets.tag_manager_dialog import TagManagerDialog
from widgets.semantic_edit_dialogs import TagEditDialog, BundleEditDialog
from widgets.preview_dialog import PreviewDialog
from widgets.display_real_name_edit_dialog import DisplayRealNameEditDialog
from utils.config_manager import ConfigManager
from utils.clipboard_manager import ClipboardManager
from utils.icon_provider import IconProvider
from utils.performance_metrics import PerformanceMetrics
from services.file_service import FileService
from services.folder_service import FolderService
from services.app_services import AppServices
from services.feature_gate_service import FeatureGateService
from services.resource_metadata_service import ResourceMetadataService
from services.resource_service import ResourceService
from services.license_service import LicenseService
from services.open_with_service import OpenWithService
from services.open_with_icon_resolver import OpenWithIconResolver
from services.workbench_layout_presets import WorkbenchLayoutPresetService
from services.auto_organize_rule_service import AutoOrganizeRuleService
from services.file_operation_task_queue import FileOperationTaskQueue
from services.shell_navigation_service import ShellNavigationService
from extensions.runtime import CommandRegistry, ContributionRegistry, ExtensionManager
from extensions.markdown_editor import MarkdownEditorPluginManager
from previewers.plugin_registry import set_preview_contribution_registry
from services.file_index_service import FileIndexService
from commands.command_invoker import CommandInvoker
from commands.rename_with_metadata_command import RenameWithMetadataCommand
from controllers.workbench_file_operations import WorkbenchFileOperations
from widgets.shortcuts_reference_dialog import ShortcutsReferenceDialog
from widgets.about_dialog import AboutDialog
from widgets.design_tokens import build_core_component_stylesheet


class _FileIndexChangeBridge(QObject):
    changed = Signal(list)

    def emit_paths(self, paths):
        self.changed.emit(list(paths or []))


class MainWindow(QMainWindow):
    """V0.3.5 主窗口。"""

    def __init__(self):
        super().__init__()
        self._current_selected_path = ""
        self._root_path = ""
        self._history = []
        self._history_index = -1
        self._search_box_expanded = False
        self._last_filter_config = {}
        self._task_queue_dialog = None
        self._auto_organize_dialogs = []
        self._last_queued_file_task_id = ""
        self._startup_metric_started = False
        self._pending_index_root = ""
        self._pending_resource_change_paths = set()
        self._setup_window()
        self._setup_config_manager()
        self._setup_services()
        self._setup_search_bar()
        self._setup_ui()
        self._setup_menu_bar()
        self._setup_tool_bar()
        self._setup_status_bar()
        self._setup_shortcuts()
        self.load_config()
        self._apply_design_tokens()
        self._retranslate_ui()


    def _apply_design_tokens(self):
        self.setStyleSheet(build_core_component_stylesheet())

    def _setup_window(self):
        app_info = current_app_info()
        self.setWindowTitle(tr("app.title", version=app_info.version))
        self.setMinimumSize(900, 560)
        self.resize(1280, 820)
        ico = app_ico_path()
        if ico.exists():
            self.setWindowIcon(QIcon(str(ico)))
        else:
            svg = icons_dir() / "app_logo.svg"
            if svg.exists():
                self.setWindowIcon(QIcon(str(svg)))

    def _setup_services(self):
        self.metadata_service = ResourceMetadataService()
        self.resource_service = ResourceService(self.metadata_service, config_manager=self.config_manager)
        self.file_service = FileService()
        self.folder_service = FolderService()
        self.clipboard_manager = ClipboardManager()
        self.file_index_service = FileIndexService(metadata_service=self.metadata_service)
        self._index_change_bridge = _FileIndexChangeBridge(self)
        self._index_change_bridge.changed.connect(self._on_index_paths_changed)
        self._index_change_callback = self._index_change_bridge.emit_paths
        self.file_index_service.add_change_listener(self._index_change_callback)
        self._resource_refresh_timer = QTimer(self)
        self._resource_refresh_timer.setSingleShot(True)
        self._resource_refresh_timer.setInterval(300)
        self._resource_refresh_timer.timeout.connect(self._flush_index_resource_changes)
        self.navigation_service = ShellNavigationService(self.config_manager, self.metadata_service)
        self.license_service = LicenseService(self.config_manager)
        self.feature_gate_service = FeatureGateService(self.config_manager, self.license_service)
        self.file_task_queue = FileOperationTaskQueue(
            file_service=self.file_service,
            folder_service=self.folder_service,
            metadata_service=self.metadata_service,
            parent=self,
        )
        self.auto_organize_rule_service = AutoOrganizeRuleService(self.config_manager, self.metadata_service)
        self.file_task_queue.task_finished.connect(self._on_file_task_finished)
        self._command_invoker = CommandInvoker()
        self._file_ops = WorkbenchFileOperations(self)
        self.app_services = AppServices(
            config_manager=self.config_manager,
            metadata_service=self.metadata_service,
            resource_service=self.resource_service,
            file_service=self.file_service,
            folder_service=self.folder_service,
            clipboard_manager=self.clipboard_manager,
            file_index_service=self.file_index_service,
            file_task_queue=self.file_task_queue,
            auto_organize_rule_service=self.auto_organize_rule_service,
            open_with_service=self.open_with_service,
            navigation_service=self.navigation_service,
            metrics=self.metrics,
            icon_theme=self.icon_theme,
            i18n=self.i18n,
            license_service=self.license_service,
            feature_gate_service=self.feature_gate_service,
            main_window=self,
        )
        self.command_registry = CommandRegistry(metrics=self.metrics)
        self.contribution_registry = ContributionRegistry()
        self.extension_manager = ExtensionManager(
            self.app_services,
            self.command_registry,
            self.contribution_registry,
            config_manager=self.config_manager,
            metrics=self.metrics,
        )
        self.extension_manager.load_all()
        set_preview_contribution_registry(self.contribution_registry)
        self._register_builtin_command_handlers()

    def _register_builtin_command_handlers(self):
        bindings = {
            "core.refresh": self._on_refresh,
            "core.global_search": self._on_open_global_search,
            "core.filter": self.show_filter_dialog,
            "core.open_with_settings": self._on_open_with_settings,
            "core.shortcuts.open": self._open_shortcuts_dialog,
            "core.settings.open": self._on_open_settings_center,
            "core.about.open": self._on_open_about,
            "semantic.edit_tags": self._on_edit_selected_tags,
            "semantic.edit_bundle": self._on_edit_selected_bundle,
            "semantic.bundle_types": self._on_custom_bundle_types,
            "semantic.manage_tags": self._on_manage_tags,
            "project.dashboard": self._on_open_project_dashboard,
            "project.categories": self._on_project_category_manager,
            "extension.graph_map.open": self._on_open_graph_map,
            "extension.markdown.open": self._on_open_markdown_editor,
            "tasks.queue.open": self._on_open_task_queue,
        }
        for command_id, handler in bindings.items():
            self.command_registry.bind(command_id, handler)

    def _reload_extension_platform(self):
        self.command_registry = CommandRegistry(metrics=self.metrics)
        self.contribution_registry = ContributionRegistry()
        self.extension_manager = ExtensionManager(
            self.app_services,
            self.command_registry,
            self.contribution_registry,
            config_manager=self.config_manager,
            metrics=self.metrics,
        )
        self.extension_manager.load_all()
        set_preview_contribution_registry(self.contribution_registry)
        self._register_builtin_command_handlers()
        if hasattr(self, "tool_bar"):
            self.tool_bar.command_registry = self.command_registry
            self.tool_bar.contribution_registry = self.contribution_registry
            self.tool_bar.retranslate_ui()

    def _setup_search_bar(self):
        self.search_box = SearchBox(self)
        self.search_box.setVisible(False)
        self.search_box.search_changed.connect(self._on_search_changed)
        self.search_box.search_cleared.connect(self._on_search_cleared)
        self.filter_dialog = FilterDialog(self)
        self.filter_dialog.filter_applied.connect(self._on_filter_applied)

    def _setup_ui(self):
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        main_layout = QVBoxLayout(central_widget)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.addWidget(self.search_box)

        self.splitter = QSplitter(Qt.Horizontal)
        main_layout.addWidget(self.splitter)

        self.sidebar_widget = LocalNavigationTree(
            self.splitter,
            metadata_service=self.metadata_service,
            config_manager=self.config_manager,
            metrics=self.metrics,
        )
        self.sidebar_widget.setMinimumWidth(220)
        self.sidebar_widget.setMaximumWidth(420)
        self.splitter.addWidget(self.sidebar_widget)

        self.workbench_container = WorkbenchContainer(
            metadata_service=self.metadata_service,
            parent=self.splitter,
            opener_provider=self.open_with_service.get_openers_for_path,
            open_with_icon_resolver=self.open_with_icon_resolver,
            metrics=self.metrics,
            config_manager=self.config_manager,
            clipboard_manager=self.clipboard_manager,
        )
        self.splitter.addWidget(self.workbench_container)

        self.splitter.setStretchFactor(0, 1)
        self.splitter.setStretchFactor(1, 5)
        self.splitter.setSizes([260, 980])

        self.sidebar_widget.signals.node_selected.connect(self._on_sidebar_selected)
        self.sidebar_widget.signals.open_in_new_tab_requested.connect(self._on_sidebar_open_in_new_tab)
        self.sidebar_widget.signals.context_menu_action.connect(self._on_sidebar_context_menu_action)
        self.sidebar_widget.signals.project_scope_changed.connect(self._on_project_scope_changed)
        self.sidebar_widget.signals.project_summary_requested.connect(self._on_project_summary_requested)
        self.sidebar_widget.signals.tree_mode_changed.connect(self._on_tree_mode_changed)
        self.workbench_container.selection_changed.connect(self._on_workbench_selection_changed)
        self.workbench_container.path_changed.connect(self._on_workbench_path_changed)
        self.workbench_container.context_menu_action.connect(self._on_file_context_menu_action)
        self.workbench_container.file_drop_requested.connect(self._on_workbench_file_drop_requested)
        self.workbench_container.file_drop_with_meta.connect(self._on_workbench_file_drop_with_meta)
        self.workbench_container.file_count_changed.connect(self._on_workbench_file_count_changed)
        self.workbench_container.keyboard_file_operation.connect(self._on_workbench_keyboard_file_operation)
        self.workbench_container.inline_rename_requested.connect(self._on_inline_rename_requested)
        self.workbench_container.auto_organize_requested.connect(self._on_auto_organize_requested)

    def _setup_menu_bar(self):
        self.menu_bar = MenuBar(self)
        self.setMenuBar(self.menu_bar)
        self.menu_bar.signals.tools_set_path.connect(self._on_set_path)
        self.menu_bar.setVisible(False)

    def _setup_tool_bar(self):
        self.tool_bar = ToolBar(
            self,
            config_manager=self.config_manager,
            contribution_registry=self.contribution_registry,
            command_registry=self.command_registry,
        )
        self.addToolBar(self.tool_bar)
        self.tool_bar.signals.new_folder.connect(self._on_new_folder)
        self.tool_bar.signals.copy.connect(self._on_copy)
        self.tool_bar.signals.paste.connect(self._on_paste)
        self.tool_bar.signals.cut.connect(self._on_cut)
        self.tool_bar.signals.delete.connect(self._on_delete)
        self.tool_bar.signals.rename.connect(self._on_rename)
        self.tool_bar.signals.refresh.connect(self._on_refresh)
        self.tool_bar.signals.global_search.connect(self._on_open_global_search)
        self.tool_bar.signals.filter.connect(self.show_filter_dialog)
        self.tool_bar.signals.custom_bundle.connect(self._on_custom_bundle_types)
        self.tool_bar.signals.manage_tags.connect(self._on_manage_tags)
        self.tool_bar.signals.edit_tags.connect(self._on_edit_selected_tags)
        self.tool_bar.signals.edit_bundle.connect(self._on_edit_selected_bundle)
        self.tool_bar.signals.open_with_settings.connect(self._on_open_with_settings)
        self.tool_bar.signals.shortcut_settings.connect(self._open_shortcuts_dialog)
        self.tool_bar.signals.graph_map.connect(self._on_open_graph_map)
        self.tool_bar.signals.markdown_editor.connect(self._on_open_markdown_editor)
        self.tool_bar.signals.project_category_manager.connect(self._on_project_category_manager)
        self.tool_bar.signals.project_dashboard.connect(self._on_open_project_dashboard)
        self.tool_bar.signals.settings_center.connect(self._on_open_settings_center)
        self.tool_bar.signals.about.connect(self._on_open_about)
        self.tool_bar.signals.workbench_layout_changed.connect(self._on_workbench_layout_changed)
        self.tool_bar.signals.save_workbench_layout_requested.connect(self._on_save_workbench_layout_preset)
        self.tool_bar.signals.apply_workbench_layout_preset_requested.connect(self._on_apply_workbench_layout_preset)
        self.tool_bar.signals.manage_workbench_layout_presets_requested.connect(self._on_manage_workbench_layout_presets)
        self.tool_bar.signals.task_queue_requested.connect(self._on_open_task_queue)

    def _setup_status_bar(self):
        self.status_bar = StatusBar(self)
        self.setStatusBar(self.status_bar)
        self.workbench_container.operation_message.connect(self.status_bar.set_operation)
        self.workbench_container.selection_summary_changed.connect(self.status_bar.set_selection_summary)

    def _setup_shortcuts(self):
        self._dynamic_shortcuts = []
        self._rebuild_action_shortcuts()

    def _rebuild_action_shortcuts(self):
        for sc in getattr(self, "_dynamic_shortcuts", []) or []:
            sc.deleteLater()
        self._dynamic_shortcuts = []
        registry = ShortcutRegistry(self.config_manager if getattr(self, "config_manager", None) else None)

        def add(action_id: str, handler):
            sequence = registry.key_sequence(action_id)
            if sequence.isEmpty():
                return
            self._dynamic_shortcuts.append(QShortcut(sequence, self, activated=handler))

        add("resource.system_properties", self._on_alt_enter_pressed)
        add("resource.preview", self._open_selected_preview)
        add("semantic.edit_tags", self._on_edit_selected_tags)
        add("semantic.edit_bundle", self._on_edit_selected_bundle)
        add("project.edit_display_real_name", self._on_edit_display_and_real_name)
        add("core.undo_workspace", self._on_undo_workspace)
        add("view.mode.detail", lambda: self._switch_view_mode("detail"))
        add("view.mode.list", lambda: self._switch_view_mode("list"))
        add("view.mode.large_icons", lambda: self._switch_view_mode("large_icons"))
        add("project.bulk_rename", self._on_bulk_rename)
        if hasattr(self, "workbench_container") and hasattr(self.workbench_container, "rebuild_shortcuts"):
            self.workbench_container.rebuild_shortcuts()

    def _switch_view_mode(self, mode: str):
        if hasattr(self, "workbench_container"):
            try:
                self.workbench_container.set_view_mode(mode)
            except Exception:
                return
        if getattr(self, "config_manager", None) is not None:
            self.config_manager.set("view_mode", getattr(self.workbench_container, "_view_mode", mode))

    def _on_alt_enter_pressed(self):
        """Open Windows native properties for the single selected item."""
        sel = self._get_selected_paths() if hasattr(self, "_get_selected_paths") else []
        if len(sel) == 1 and sel[0] and os.path.exists(sel[0]):
            if self._open_system_properties(sel[0]):
                return
        self.status_bar.set_operation("请选择单个文件或文件夹查看系统属性")

    def _open_shortcuts_dialog(self):
        dlg = ShortcutsReferenceDialog(self.config_manager, self)
        if dlg.exec():
            self._rebuild_action_shortcuts()

    def _on_undo_workspace(self):
        if self._command_invoker.undo():
            self._refresh_current_path()
            self.status_bar.set_operation("已撤销")
        else:
            self.status_bar.set_operation("没有可撤销的操作")

    def _open_system_properties(self, path: str) -> bool:
        if not path or is_this_pc_path(path) or not os.path.exists(path):
            return False
        try:
            from utils.shell_context_menu_windows import open_windows_native_properties

            return bool(open_windows_native_properties(path))
        except Exception:
            return False

    def _open_selected_preview(self):
        path = self._get_selected_path()
        if path and os.path.isfile(path):
            dialog = PreviewDialog(path, self)
            dialog.show()

    def _on_edit_selected_tags(self):
        paths = self._get_selected_paths()
        if not paths:
            return
        dialog = TagEditDialog(paths, self.metadata_service, self)
        if dialog.exec():
            self._on_metadata_changed(paths[0])

    def _on_edit_selected_bundle(self):
        paths = self._get_selected_paths()
        if not paths:
            return
        dialog = BundleEditDialog(paths, self.metadata_service, self)
        if dialog.exec():
            self._on_metadata_changed(paths[0])

    def _on_edit_display_and_real_name(self):
        paths = self._get_selected_paths()
        if len(paths) != 1:
            QMessageBox.information(self, "真实名与显示名", "请选择单个文件或文件夹后使用 Alt+E。")
            return
        path = paths[0]
        if not path or not os.path.exists(path) or is_this_pc_path(path):
            QMessageBox.information(self, "真实名与显示名", "当前选择无效。")
            return
        if not is_path_under_project_favorites(path, self.config_manager):
            QMessageBox.information(
                self,
                "真实名与显示名",
                "仅可对「项目收藏」根目录下的文件或文件夹使用 Alt+E（含子文件夹与文件）。",
            )
            return
        dlg = DisplayRealNameEditDialog(path, self, self)
        if dlg.exec():
            final = dlg.result_path()
            self.file_index_service.request_rescan()
            self._current_selected_path = final
            self.sidebar_widget.set_current_focus_path(final)
            self._on_metadata_changed(final)

    def _setup_config_manager(self):
        self.config_manager = ConfigManager()
        self.i18n = I18nManager(self.config_manager)
        set_i18n_manager(self.i18n)
        self.icon_theme = IconThemeManager(self.config_manager)
        set_icon_theme_manager(self.icon_theme)
        self.i18n.language_changed.connect(lambda _language: self._retranslate_ui())
        self.icon_theme.theme_changed.connect(lambda _theme: self._refresh_appearance())
        self.open_with_service = OpenWithService(self.config_manager)
        self.open_with_icon_resolver = OpenWithIconResolver(
            self.open_with_service,
            config_manager=self.config_manager,
            icon_theme_manager=self.icon_theme,
        )
        self.markdown_editor_manager = MarkdownEditorPluginManager(self)
        self.open_with_service.register_builtin_handler(
            OpenWithService.BUILTIN_MARKDOWN_EDITOR_ID,
            self._open_path_with_builtin_markdown_editor,
        )
        self.metrics = PerformanceMetrics(self.config_manager)
        self.metrics.start("startup")
        self._startup_metric_started = True

    def _retranslate_ui(self):
        app_info = current_app_info()
        self.setWindowTitle(tr("app.title", version=app_info.version))
        if hasattr(self, "menuBar") and self.menuBar() and hasattr(self.menuBar(), "retranslate_ui"):
            self.menuBar().retranslate_ui()
        if hasattr(self, "tool_bar") and hasattr(self.tool_bar, "retranslate_ui"):
            self.tool_bar.retranslate_ui()
        if hasattr(self, "status_bar") and hasattr(self.status_bar, "retranslate_ui"):
            self.status_bar.retranslate_ui()
        if hasattr(self, "workbench_container") and hasattr(self.workbench_container, "retranslate_ui"):
            self.workbench_container.retranslate_ui()
        if hasattr(self, "sidebar_widget") and hasattr(self.sidebar_widget, "retranslate_ui"):
            self.sidebar_widget.retranslate_ui()
        self._refresh_open_dialog_translations()

    def _refresh_open_dialog_translations(self):
        for widget in QApplication.topLevelWidgets():
            if widget is self:
                continue
            if hasattr(widget, "retranslate_ui"):
                try:
                    widget.retranslate_ui()
                except Exception:
                    continue

    def _refresh_appearance(self):
        IconProvider().clear_cache()
        if hasattr(self, "tool_bar") and hasattr(self.tool_bar, "reload_icons"):
            self.tool_bar.reload_icons()
        if hasattr(self, "workbench_container"):
            if hasattr(self.workbench_container, "reload_icons"):
                self.workbench_container.reload_icons()
            self.workbench_container.clear_resource_caches()
            self.workbench_container.refresh_all_panes()
        if hasattr(self, "sidebar_widget") and hasattr(self.sidebar_widget, "reload_icons"):
            self.sidebar_widget.reload_icons()

    def _normalize_path(self, path: str) -> str:
        if is_this_pc_path(path):
            return THIS_PC_PATH
        return os.path.normcase(os.path.abspath(path))

    def _is_within_workspace(self, path: str) -> bool:
        return bool(path) and os.path.exists(path)

    def _is_within_semantic_workspace(self, path: str) -> bool:
        if not self._root_path or not path:
            return False
        path_norm = self._normalize_path(path)
        root_norm = self._normalize_path(self._root_path)
        return path_norm == root_norm or path_norm.startswith(root_norm + os.sep)

    def _update_recent_paths(self, path: str):
        recent = self.config_manager.get("recent_workspace_paths", []) or []
        recent = [item for item in recent if self._normalize_path(item) != self._normalize_path(path)]
        recent.insert(0, path)
        self.config_manager.set("recent_workspace_paths", recent[:8])

    def _reset_history(self, root_path: str):
        self._history = [root_path]
        self._history_index = 0

    def _push_history(self, folder_path: str):
        if not folder_path or not os.path.isdir(folder_path) or not self._is_within_workspace(folder_path):
            return
        if self._history and self._normalize_path(self._history[self._history_index]) == self._normalize_path(folder_path):
            return
        if self._history_index < len(self._history) - 1:
            self._history = self._history[: self._history_index + 1]
        self._history.append(folder_path)
        self._history_index = len(self._history) - 1

    def _navigate_to(self, folder_path: str, push_history: bool = True):
        if is_this_pc_path(folder_path):
            if push_history:
                if not (self._history and self._history_index >= 0 and self._normalize_path(self._history[self._history_index]) == THIS_PC_PATH):
                    if self._history_index < len(self._history) - 1:
                        self._history = self._history[: self._history_index + 1]
                    self._history.append(THIS_PC_PATH)
                    self._history_index = len(self._history) - 1
            self._current_selected_path = folder_path
            self.sidebar_widget.set_current_focus_path(folder_path)
            self.sidebar_widget.select_node(folder_path)
            self._load_folder(folder_path, keep_selection=False)
            self.status_bar.set_selection(self.resource_service.get_display_name(folder_path))
            return
        if not folder_path or not os.path.isdir(folder_path) or not self._is_within_workspace(folder_path):
            return
        if push_history:
            self._push_history(folder_path)
        self._current_selected_path = folder_path
        self.sidebar_widget.set_current_focus_path(folder_path)
        self.sidebar_widget.select_node(folder_path)
        self._load_folder(folder_path, keep_selection=False)
        self.status_bar.set_selection(self.resource_service.get_display_name(folder_path))


    def _show_project_overview(self):
        self._navigate_to(self._root_path, push_history=False)

    def _show_resource_browser(self):
        return

    def _on_tree_mode_changed(self, mode: str):
        if mode == "project":
            current_project = self.sidebar_widget._get_top_level_project(self._current_selected_path)
            if self.sidebar_widget._current_project_only and current_project:
                self._navigate_to(current_project, push_history=False)
            else:
                self._navigate_to(self._root_path, push_history=False)
        else:
            self._navigate_to(self.status_bar.get_path() or self._root_path, push_history=False)

    def _on_project_overview_selected(self, project_path: str):
        if project_path and os.path.isdir(project_path):
            self.sidebar_widget.set_current_focus_path(project_path)
            self._navigate_to(project_path, push_history=True)

    def _on_project_scope_changed(self, path: str):
        if not path or not os.path.isdir(path) or not self._is_within_workspace(path):
            return
        self._navigate_to(path, push_history=False)

    def _on_project_summary_requested(self):

        dialog = ProjectSummaryDialog(self._root_path, metadata_service=self.metadata_service, parent=self)
        dialog.exec()

    def _on_custom_bundle_types(self):
        dialog = BundleTypeManagerDialog(self.metadata_service, self)
        dialog.exec()
        self.filter_dialog.set_bundle_type_items(self.metadata_service.get_bundle_type_registry())
        self.workbench_container.set_workspace_root(self._root_path)
        self.workbench_container.refresh_all_panes()

    def _on_manage_tags(self):
        dialog = TagManagerDialog(self.metadata_service, self)
        dialog.exec()
        self._refresh_current_path()

    def _on_open_with_settings(self):
        dialog = OpenWithSettingsDialog(self.open_with_service, self)
        if dialog.exec():
            if hasattr(self, "open_with_icon_resolver"):
                self.open_with_icon_resolver.clear_cache()
            IconProvider().clear_cache()
            if hasattr(self, "workbench_container"):
                self.workbench_container.refresh_all_panes()

    def _get_active_project_root(self) -> str:
        path = self._current_selected_path or self.status_bar.get_path() or self._root_path
        if not self._root_path or not path:
            return self._root_path
        try:
            path_abs = os.path.abspath(path)
            root_abs = os.path.abspath(self._root_path)
            if path_abs == root_abs:
                return root_abs
            if not path_abs.startswith(root_abs + os.sep):
                return root_abs
            rel = os.path.relpath(path_abs, root_abs)
            first = rel.split(os.sep)[0]
            candidate = os.path.join(root_abs, first)
            return candidate if os.path.isdir(candidate) else root_abs
        except Exception:
            return self._root_path

    def _resolve_favorite_project_root_for_path(self, path: str) -> str | None:
        """Return the longest favorite_project_paths entry that contains ``path`` (directory or file parent)."""
        if not path or is_this_pc_path(path):
            return None
        try:
            abs_path = os.path.abspath(path)
            if os.path.isfile(abs_path):
                abs_path = os.path.abspath(os.path.dirname(abs_path))
            if not os.path.isdir(abs_path):
                return None
        except Exception:
            return None
        key_path = self._normalize_path(abs_path)
        best: str | None = None
        best_len = -1
        for fav in self.config_manager.get("favorite_project_paths", []) or []:
            if not fav:
                continue
            try:
                fav_abs = os.path.abspath(fav)
            except Exception:
                continue
            if not os.path.isdir(fav_abs):
                continue
            key_fav = self._normalize_path(fav_abs)
            if key_path == key_fav or key_path.startswith(key_fav + os.sep):
                if len(key_fav) > best_len:
                    best_len = len(key_fav)
                    best = fav_abs
        return best

    def _on_open_graph_map(self):
        base = self._current_selected_path or self.status_bar.get_path() or self._root_path or ""
        project_root = self._resolve_favorite_project_root_for_path(base)
        if not project_root:
            QMessageBox.information(
                self,
                "项目图谱",
                "图谱功能仅适用于「项目收藏」中的文件夹。\n"
                "请先将目录加入项目收藏，或在侧栏选中收藏内的路径后再打开图谱。",
            )
            return
        if not hasattr(self, "_graph_windows"):
            self._graph_windows = []
        window = GraphMapWindow(project_root, metadata_service=self.metadata_service, parent=self)
        window.setAttribute(Qt.WA_DeleteOnClose, True)
        window.destroyed.connect(lambda _obj=None, w=window: self._graph_windows.remove(w) if w in self._graph_windows else None)
        self._graph_windows.append(window)
        window.show()

    def _open_path_with_builtin_markdown_editor(self, file_path: str) -> bool:
        self.markdown_editor_manager.open_file(file_path)
        return True

    def _on_open_markdown_editor(self):
        path = self._get_selected_path()
        if path and os.path.isfile(path) and Path(path).suffix.lower() in (
            ".md",
            ".markdown",
            ".mdown",
        ):
            self.markdown_editor_manager.open_file(path)
            self.status_bar.set_operation("已打开 Markdown 编辑预览")
            return
        self.markdown_editor_manager.open_file(None)
        self.status_bar.set_operation("已打开 Markdown 库（当前资源目录）")

    def _on_project_category_manager(self):
        dialog = ProjectCategoryManagerDialog(self.metadata_service, self)
        if dialog.exec():
            self.sidebar_widget.refresh_tree(selected_path=self._current_selected_path or self._root_path)
            self.workbench_container.refresh_all_panes()

    def _on_set_path(self):
        self._on_open_settings_center()

    def _on_open_settings_center(self):
        dialog = SettingsCenterDialog(
            current_path=self._current_selected_path or self.status_bar.get_path() or self._root_path,
            config_manager=self.config_manager,
            metadata_service=self.metadata_service,
            extension_manager=self.extension_manager,
            parent=self,
            open_shortcuts_fn=self._open_shortcuts_dialog,
        )
        dialog.manage_tags_button.clicked.connect(lambda: self._on_manage_tags())
        dialog.manage_bundle_button.clicked.connect(lambda: self._on_custom_bundle_types())
        if dialog.exec():
            self._reload_extension_platform()
            self._on_show_hidden(dialog.get_show_hidden())
            self._refresh_appearance()
            self.workbench_container.clear_resource_caches()
            self.workbench_container.refresh_all_panes()
            self.sidebar_widget.refresh_tree(selected_path=self._current_selected_path or self.status_bar.get_path())
            self._rebuild_action_shortcuts()
            self.status_bar.set_operation(tr("settings.updated"))


    def _on_open_about(self):
        dialog = AboutDialog(self.config_manager, self)
        dialog.exec()


    def _on_open_project_dashboard(self):
        dialog = ProjectDashboardDialog(
            self._root_path,
            metadata_service=self.metadata_service,
            file_index_service=self.file_index_service,
            parent=self,
            project_paths=self.config_manager.get("favorite_project_paths", []) or [],
        )
        dialog.exec()

    def _on_open_global_search(self):
        self.file_index_service.request_rescan()
        dialog = GlobalSearchDialog(
            self.file_index_service,
            metadata_service=self.metadata_service,
            initial_filter_config=self._last_filter_config,
            parent=self,
            project_paths=self.config_manager.get("favorite_project_paths", []) or [],
        )
        dialog.locate_requested.connect(self._locate_path_in_main_window)
        dialog.exec()

    def _locate_path_in_main_window(self, path: str):
        if not path or not os.path.exists(path):
            return
        target_dir = path if os.path.isdir(path) else os.path.dirname(path)
        if not target_dir or not os.path.isdir(target_dir):
            return
        self._navigate_to(target_dir, push_history=True)
        self._current_selected_path = path
        if os.path.isfile(path):
            self.workbench_container.select_in_active_pane(path)
        self.status_bar.set_selection(self.resource_service.get_display_name(path))

    def _set_root_path(self, root_path: str, record_recent: bool = True):
        if not root_path or not os.path.isdir(root_path):
            return
        self._root_path = os.path.abspath(root_path)
        self.metadata_service.set_workspace_root(self._root_path)
        self.sidebar_widget.set_current_focus_path(self._root_path)
        self.sidebar_widget.load_tree(self._root_path, selected_path=self._root_path)
        self.filter_dialog.set_bundle_type_items(self.metadata_service.get_bundle_type_registry())
        self.workbench_container.set_workspace_root(self._root_path)
        self._pending_index_root = self._root_path
        QTimer.singleShot(1800, self._start_pending_index)
        self._reset_history(self._root_path)
        self._load_folder(self._root_path, keep_selection=False)
        self.config_manager.set("current_root_path", self._root_path)
        if record_recent:
            self._update_recent_paths(self._root_path)

    def _start_pending_index(self):
        root = self._pending_index_root
        if root and os.path.isdir(root):
            self.file_index_service.start(root)

    def _load_folder(self, folder_path: str, keep_selection: bool = True):
        if is_this_pc_path(folder_path):
            self.workbench_container.open_path_in_active_pane(folder_path)
            self.status_bar.set_path(folder_path)
            self.status_bar.set_file_count(
                self.workbench_container.active_pane.get_visible_count() if self.workbench_container.active_pane else 0
            )
            self._current_selected_path = folder_path
            return
        if not folder_path or not os.path.isdir(folder_path) or not self._is_within_workspace(folder_path):
            return
        preserve_selection = self._current_selected_path if keep_selection else ""
        self.workbench_container.open_path_in_active_pane(folder_path)
        self.status_bar.set_path(folder_path)
        self.status_bar.set_file_count(self.workbench_container.active_pane.get_visible_count() if self.workbench_container.active_pane else 0)
        if preserve_selection and os.path.dirname(preserve_selection) == folder_path and os.path.exists(preserve_selection):
            self.workbench_container.select_in_active_pane(preserve_selection)
        else:
            self._current_selected_path = folder_path

    def _get_selected_path(self) -> str:
        return self._current_selected_path or ""

    def _get_selected_paths(self):
        paths = []
        if hasattr(self.workbench_container, "get_active_selections"):
            paths.extend(self.workbench_container.get_active_selections() or [])
        if self._current_selected_path:
            paths.append(self._current_selected_path)
        result = []
        for path in paths:
            if path and os.path.exists(path) and path not in result:
                result.append(path)
        return result

    def _refresh_current_path(self):
        current_path = self.status_bar.get_path()
        selected_path = self._current_selected_path
        if current_path and os.path.isdir(current_path) and self._is_within_workspace(current_path):
            self.sidebar_widget.refresh_tree(selected_path=selected_path if os.path.isdir(selected_path) else current_path)
            self.workbench_container.refresh_active_pane()
            self._load_folder(current_path, keep_selection=True)

    def _on_new_folder(self):
        current_path = self.status_bar.get_path()
        if not current_path or not self._is_within_workspace(current_path):
            return
        folder_name, ok = QInputDialog.getText(self, "新建文件夹", "请输入文件夹名称:")
        if not ok or not folder_name.strip():
            return
        new_folder_path = os.path.join(current_path, folder_name.strip())
        try:
            self.folder_service.create_folder(new_folder_path)
            self.metadata_service.ensure_record(new_folder_path, is_folder=True)
            self.file_index_service.request_rescan()
            self._current_selected_path = new_folder_path
            self.sidebar_widget.set_current_focus_path(new_folder_path)
            self._refresh_current_path()
            self.status_bar.set_operation(f"文件夹 '{folder_name}' 创建成功")
        except Exception as e:
            self.status_bar.set_operation(f"创建文件夹失败: {str(e)}")

    def _on_copy(self, path: str = None):
        if path:
            paths = [path]
        else:
            paths = self._get_selected_paths()
        if not paths:
            return
        if len(paths) == 1:
            self.clipboard_manager.copy_file(paths[0])
            self.status_bar.set_operation(f"已复制: {self.resource_service.get_display_name(paths[0])}")
        else:
            self.clipboard_manager.copy_files_multi(paths, 'copy')
            self.status_bar.set_operation(f"已复制 {len(paths)} 个项目")

    def _on_cut(self, path: str = None):
        if path:
            paths = [path]
        else:
            paths = self._get_selected_paths()
        if not paths:
            return
        if len(paths) == 1:
            self.clipboard_manager.cut_file(paths[0])
            self.status_bar.set_operation(f"已剪切: {self.resource_service.get_display_name(paths[0])}")
        else:
            self.clipboard_manager.copy_files_multi(paths, 'cut')
            self.status_bar.set_operation(f"已剪切 {len(paths)} 个项目")

    def _perform_paste(self, target_dir: str):
        if is_this_pc_path(target_dir):
            return False
        return self._file_ops.perform_paste(target_dir)

    def _copy_or_move_path(self, src_path: str, target_dir: str, action: str) -> bool:
        return self._file_ops.copy_or_move_path(src_path, target_dir, action)

    def _on_paste(self):
        self._perform_paste(self.status_bar.get_path())

    def _on_workbench_file_drop_requested(self, src_paths: list, target_dir: str, action: str):
        if not src_paths or not target_dir:
            return
        self._last_queued_file_task_id = ""
        ok, fail = self._file_ops.copy_or_move_paths_batch(src_paths, target_dir, action)
        if ok > 0 and self._current_selected_path:
            self.workbench_container.refresh_all_panes()
            self.sidebar_widget.refresh_tree(selected_path=target_dir)

    def _on_open_task_queue(self):
        if self._task_queue_dialog is None:
            self._task_queue_dialog = TaskQueueDialog(self.file_task_queue, self)
            self._task_queue_dialog.destroyed.connect(lambda _obj=None: setattr(self, "_task_queue_dialog", None))
        self._task_queue_dialog.refresh()
        self._task_queue_dialog.show()
        self._task_queue_dialog.raise_()
        self._task_queue_dialog.activateWindow()

    def _on_auto_organize_requested(self, folder: str):
        if not folder or not os.path.isdir(folder):
            return
        dialog = AutoOrganizeDialog(folder, self.auto_organize_rule_service, self.file_task_queue, self)
        dialog.task_submitted.connect(lambda _task: self._on_open_task_queue())
        dialog.destroyed.connect(lambda _obj=None, d=dialog: self._auto_organize_dialogs.remove(d) if d in self._auto_organize_dialogs else None)
        self._auto_organize_dialogs.append(dialog)
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    def _on_file_task_finished(self, task):
        if task.metadata.get("clear_clipboard_on_success") and task.succeeded > 0:
            try:
                self.clipboard_manager.clear()
            except Exception:
                pass
        drop_meta = task.metadata.get("drop_copy_metadata")
        if isinstance(drop_meta, dict) and task.action == "copy" and task.succeeded > 0:
            self._apply_drop_metadata_copy(
                drop_meta.get("src_paths") or [],
                drop_meta.get("target_dir") or "",
                drop_meta.get("meta_items") or [],
            )
        try:
            self.file_index_service.request_rescan()
            self.workbench_container.refresh_all_panes()
            target = task.metadata.get("target_dir") or task.metadata.get("folder") or self.status_bar.get_path()
            if target:
                self.sidebar_widget.refresh_tree(selected_path=target)
        except Exception:
            pass
        self.status_bar.set_operation(
            f"{task.title}: {task.succeeded} 成功" + (f", {task.failed} 失败" if task.failed else "")
        )

    def _apply_drop_metadata_copy(self, src_paths: list, target_dir: str, meta_items: list) -> int:
        if not src_paths or not target_dir or not meta_items:
            return 0
        metadata_service = self.metadata_service
        path_to_meta = {}
        for entry in meta_items or []:
            if not isinstance(entry, dict):
                continue
            p = entry.get("path") or ""
            if p:
                path_to_meta[os.path.normcase(os.path.abspath(p))] = entry
        merged = 0
        for src in src_paths:
            try:
                key = os.path.normcase(os.path.abspath(src))
            except Exception:
                continue
            entry = path_to_meta.get(key)
            if not entry:
                continue
            new_path = os.path.join(target_dir, os.path.basename(src))
            if not os.path.exists(new_path):
                continue
            try:
                metadata_service.ensure_record(new_path, is_folder=os.path.isdir(new_path))
                metadata_service.update_record(
                    new_path,
                    display_name=entry.get("display_name") or None,
                    tags=list(entry.get("tags") or []),
                    primary_tag=entry.get("primary_tag") or None,
                    tag_color=entry.get("tag_color") or None,
                    bundle_enabled=bool(entry.get("bundle_enabled", False)),
                    bundle_type=entry.get("bundle_type") or None,
                    bundle_payload=dict(entry.get("bundle_payload") or {}),
                )
                merged += 1
            except Exception:
                continue
        if merged:
            self.workbench_container.refresh_all_panes()
            self.status_bar.set_operation(f"已合并 {merged} 项元数据")
        return merged

    def _on_workbench_file_drop_with_meta(self, src_paths: list, target_dir: str, action: str, meta_items: list):
        """同应用拖拽：对 copy 操作合并源元数据（tags、bundle、收藏属性）到目标。

        action == "move" 时元数据本身随路径迁移由 ``update_subtree_paths`` 完成，无需在此处覆盖；
        action == "copy" 时拷贝出新路径，对新路径应用源元数据。失败逐项记录但不阻塞其它项。
        """
        if not src_paths or not target_dir or not meta_items:
            return
        if str(action).lower() != "copy":
            return
        task_id = getattr(self, "_last_queued_file_task_id", "")
        if task_id and hasattr(self, "file_task_queue"):
            task = self.file_task_queue.get_task(task_id)
            if task is not None and task.status in ("queued", "running"):
                attached = self.file_task_queue.set_task_metadata(
                    task_id,
                    "drop_copy_metadata",
                    {"src_paths": list(src_paths), "target_dir": target_dir, "meta_items": list(meta_items)},
                )
                if attached:
                    return
        try:
            metadata_service = self.metadata_service
        except Exception:
            metadata_service = None
        if metadata_service is None:
            return
        path_to_meta = {}
        for entry in meta_items or []:
            if not isinstance(entry, dict):
                continue
            p = entry.get("path") or ""
            if p:
                path_to_meta[os.path.normcase(os.path.abspath(p))] = entry
        merged = 0
        for src in src_paths:
            try:
                key = os.path.normcase(os.path.abspath(src))
            except Exception:
                continue
            entry = path_to_meta.get(key)
            if not entry:
                continue
            new_path = os.path.join(target_dir, os.path.basename(src))
            if not os.path.exists(new_path):
                continue
            try:
                metadata_service.ensure_record(new_path, is_folder=os.path.isdir(new_path))
                metadata_service.update_record(
                    new_path,
                    display_name=entry.get("display_name") or None,
                    tags=list(entry.get("tags") or []),
                    primary_tag=entry.get("primary_tag") or None,
                    tag_color=entry.get("tag_color") or None,
                    bundle_enabled=bool(entry.get("bundle_enabled", False)),
                    bundle_type=entry.get("bundle_type") or None,
                    bundle_payload=dict(entry.get("bundle_payload") or {}),
                )
                merged += 1
            except Exception:
                continue
        if merged:
            try:
                self.workbench_container.refresh_all_panes()
            except Exception:
                pass
            try:
                self.status_bar.set_operation(f"已合并 {merged} 项元数据")
            except Exception:
                pass

    def _on_delete(self, path: str = None):
        paths = []
        if path:
            paths = [path]
        else:
            paths = list(self._get_selected_paths())
        if not paths:
            sp = self._get_selected_path()
            if sp:
                paths = [sp]
        paths = [p for p in paths if p and os.path.exists(p) and self._is_within_workspace(p)]
        if not paths:
            return
        if len(paths) == 1:
            name = self.resource_service.get_display_name(paths[0])
            msg = f"确定要删除 '{name}' 吗？"
        else:
            msg = f"确定要将 {len(paths)} 个项目移入回收站吗？"
        reply = QMessageBox.question(self, "确认删除", msg, QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if reply != QMessageBox.StandardButton.Yes:
            return
        current_path = self.status_bar.get_path()
        success = 0
        last_error = ""
        for del_path in paths:
            try:
                if os.path.isdir(del_path):
                    self.folder_service.delete_folder(del_path, use_recycle_bin=True, recursive=True)
                else:
                    self.file_service.delete_file(del_path, use_recycle_bin=True)
                self.metadata_service.remove_path(del_path)
                self.sidebar_widget.remove_path(del_path)
                success += 1
            except Exception as e:
                last_error = str(e)
        if success == 0:
            self.status_bar.set_operation(f"删除失败: {last_error}" if last_error else "删除失败")
            return
        self.file_index_service.request_rescan()
        current_still_valid = bool(current_path) and os.path.isdir(current_path)
        if current_still_valid:
            parent = os.path.dirname(paths[0]) if paths else ""
            fallback_path = parent if parent and os.path.isdir(parent) else current_path
            self._current_selected_path = fallback_path if fallback_path and os.path.isdir(fallback_path) else current_path
            self.sidebar_widget.set_current_focus_path(self._current_selected_path)
            self.workbench_container.refresh_active_pane()
            if self._current_selected_path and os.path.exists(self._current_selected_path):
                self.status_bar.set_selection(self.resource_service.get_display_name(self._current_selected_path))
        else:
            navigate_fallback = ""
            for del_path in sorted(paths, key=len, reverse=True):
                p = os.path.dirname(del_path)
                while p and (not os.path.isdir(p) or p == del_path):
                    p = os.path.dirname(p)
                if p and os.path.isdir(p):
                    navigate_fallback = p
                    break
            if not navigate_fallback:
                navigate_fallback = self._root_path if self._root_path and os.path.isdir(self._root_path) else ""
            if navigate_fallback and os.path.isdir(navigate_fallback):
                self._current_selected_path = navigate_fallback
                self.sidebar_widget.set_current_focus_path(self._current_selected_path)
                self._navigate_to(navigate_fallback, push_history=False)
            else:
                self.workbench_container.refresh_active_pane()
        if len(paths) == 1:
            self.status_bar.set_operation(f"'{self.resource_service.get_display_name(paths[0])}' 已移入回收站")
        else:
            extra = f"，{len(paths) - success} 项失败: {last_error}" if success < len(paths) and last_error else ""
            self.status_bar.set_operation(f"已移入回收站 {success} 项{extra}")

    def _on_delete_permanent(self, path: str = None):
        paths = []
        if path:
            paths = [path]
        else:
            paths = list(self._get_selected_paths())
        if not paths:
            sp = self._get_selected_path()
            if sp:
                paths = [sp]
        paths = [p for p in paths if p and os.path.exists(p) and self._is_within_workspace(p)]
        if not paths:
            return
        msg = (
            f"确定永久删除「{self.resource_service.get_display_name(paths[0])}」吗？此操作不可恢复。"
            if len(paths) == 1
            else f"确定永久删除 {len(paths)} 个项目吗？此操作不可恢复且不会进入回收站。"
        )
        reply = QMessageBox.question(
            self, "永久删除", msg, QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        current_path = self.status_bar.get_path()
        success = 0
        last_error = ""
        for del_path in paths:
            try:
                if os.path.isdir(del_path):
                    self.folder_service.delete_folder(del_path, use_recycle_bin=False, recursive=True)
                else:
                    self.file_service.delete_file(del_path, use_recycle_bin=False)
                self.metadata_service.remove_path(del_path)
                self.sidebar_widget.remove_path(del_path)
                success += 1
            except Exception as e:
                last_error = str(e)
        if success == 0:
            self.status_bar.set_operation(f"删除失败: {last_error}" if last_error else "删除失败")
            return
        self.file_index_service.request_rescan()
        current_still_valid = bool(current_path) and os.path.isdir(current_path)
        if current_still_valid:
            self.workbench_container.refresh_active_pane()
            self.status_bar.set_operation(f"已永久删除 {success} 项")
        else:
            navigate_fallback = self._root_path if self._root_path and os.path.isdir(self._root_path) else ""
            if navigate_fallback:
                self._navigate_to(navigate_fallback, push_history=False)
            else:
                self.workbench_container.refresh_active_pane()
            self.status_bar.set_operation(f"已永久删除 {success} 项")

    def _norm_quick_access_key(self, path: str) -> str:
        try:
            return os.path.normcase(os.path.abspath(path or ""))
        except OSError:
            return ""

    def _on_pin_quick_access(self, path: str):
        if not path or is_this_pc_path(path) or not os.path.exists(path):
            self.status_bar.set_operation("无法固定：路径无效")
            return
        key = self._norm_quick_access_key(path)
        raw = list(self.config_manager.get("quick_access_paths", []) or [])
        normalized = [os.path.abspath(p) for p in raw if p]
        if any(self._norm_quick_access_key(p) == key for p in normalized):
            self.status_bar.set_operation("已在快速访问中")
            return
        normalized.insert(0, os.path.abspath(path))
        self.config_manager.set("quick_access_paths", normalized[:48])
        self.sidebar_widget.refresh_tree(selected_path=self._current_selected_path or path)
        self.status_bar.set_operation("已固定到快速访问")

    def _on_unpin_quick_access(self, path: str):
        if not path:
            return
        key = self._norm_quick_access_key(path)
        raw = list(self.config_manager.get("quick_access_paths", []) or [])
        new_list = [os.path.abspath(p) for p in raw if p and self._norm_quick_access_key(p) != key]
        if len(new_list) == len([os.path.abspath(p) for p in raw if p]):
            self.status_bar.set_operation("该项不在快速访问列表中")
            return
        self.config_manager.set("quick_access_paths", new_list)
        self.sidebar_widget.refresh_tree(selected_path=self._current_selected_path or path)
        self.status_bar.set_operation("已从快速访问移除")

    def _on_add_project_favorite(self, path: str):
        if not path or is_this_pc_path(path) or not os.path.isdir(path):
            self.status_bar.set_operation("只能将文件夹添加到项目收藏")
            return
        ap = os.path.abspath(path)
        key = self._norm_quick_access_key(ap)
        raw = list(self.config_manager.get("favorite_project_paths", []) or [])
        filtered = [os.path.abspath(p) for p in raw if p and self._norm_quick_access_key(p) != key]
        filtered.insert(0, ap)
        self.config_manager.set("favorite_project_paths", filtered[:64])
        try:
            self.metadata_service.ensure_record(ap, is_folder=True)
        except Exception:
            pass
        self.workbench_container.clear_resource_caches()
        self.workbench_container.refresh_all_panes()
        self.sidebar_widget.refresh_tree(selected_path=self._current_selected_path or ap)
        self.status_bar.set_operation("已添加到项目收藏")

    def _on_remove_project_favorite(self, path: str):
        if not path:
            return
        key = self._norm_quick_access_key(path)
        raw = list(self.config_manager.get("favorite_project_paths", []) or [])
        new_list = [os.path.abspath(p) for p in raw if p and self._norm_quick_access_key(p) != key]
        if len(new_list) == len([os.path.abspath(p) for p in raw if p]):
            self.status_bar.set_operation("该项不在项目收藏中")
            return
        self.config_manager.set("favorite_project_paths", new_list)
        self.workbench_container.clear_resource_caches()
        self.workbench_container.refresh_all_panes()
        self.sidebar_widget.refresh_tree(selected_path=self._current_selected_path or path)
        self.status_bar.set_operation("已从项目收藏移除")

    def _shell_working_directory(self, path: str) -> str | None:
        """右键「在此处打开…」时解析出的工作目录；无效则返回 None。"""
        if not path or is_this_pc_path(path) or not os.path.exists(path):
            return None
        folder = path if os.path.isdir(path) else os.path.dirname(path)
        if not folder or not os.path.isdir(folder):
            return None
        return os.path.abspath(folder)

    @staticmethod
    def _win_create_new_console_flag() -> int:
        """GUI 进程下启动控制台子进程时分配新控制台，否则窗口可能不出现。"""
        if sys.platform == "win32":
            return int(getattr(subprocess, "CREATE_NEW_CONSOLE", 0))
        return 0

    def _popen_console_app(self, args: list, cwd: str) -> subprocess.Popen:
        flags = self._win_create_new_console_flag()
        if flags:
            return subprocess.Popen(args, cwd=cwd, creationflags=flags)
        return subprocess.Popen(args, cwd=cwd)

    @staticmethod
    def _resolve_windows_terminal_exe() -> str | None:
        for name in ("wt.exe", "wt"):
            w = shutil.which(name)
            if w:
                return w
        lad = os.environ.get("LOCALAPPDATA", "")
        if lad:
            cand = os.path.join(lad, "Microsoft", "WindowsApps", "wt.exe")
            if os.path.isfile(cand):
                return cand
        return None

    def _on_open_terminal_here(self, path: str):
        folder = self._shell_working_directory(path)
        if not folder:
            self.status_bar.set_operation("无法打开终端：请先选择磁盘上的具体路径")
            return
        if sys.platform != "win32":
            self.status_bar.set_operation("当前系统暂仅支持在 Windows 上打开终端")
            return
        wt = self._resolve_windows_terminal_exe()
        if wt:
            try:
                subprocess.Popen([wt, "-d", folder], cwd=folder)
                self.status_bar.set_operation("已打开 Windows Terminal")
                return
            except OSError:
                pass
        try:
            self._popen_console_app(["cmd.exe", "/k"], folder)
            self.status_bar.set_operation("已打开命令提示符")
        except OSError as e:
            self.status_bar.set_operation(f"打开终端失败: {e}")

    def _on_open_cmd_here(self, path: str):
        folder = self._shell_working_directory(path)
        if not folder:
            self.status_bar.set_operation("无法打开 cmd：请先选择磁盘上的具体路径")
            return
        if sys.platform != "win32":
            self.status_bar.set_operation("当前系统暂仅支持在 Windows 上打开命令提示符")
            return
        try:
            self._popen_console_app(["cmd.exe", "/k"], folder)
            self.status_bar.set_operation("已打开命令提示符")
        except OSError as e:
            self.status_bar.set_operation(f"打开命令提示符失败: {e}")

    def _resolve_git_bash_executable(self) -> str | None:
        root = os.environ.get("GIT_INSTALL_ROOT")
        if root:
            for sub in ("bin/bash.exe", "usr/bin/bash.exe"):
                p = os.path.join(root, sub)
                if os.path.isfile(p):
                    return p
        pf = os.environ.get("ProgramFiles", r"C:\Program Files")
        pf86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
        for base in (pf, pf86):
            for sub in ("Git/bin/bash.exe", "Git/usr/bin/bash.exe"):
                p = os.path.join(base, sub)
                if os.path.isfile(p):
                    return p
        found = shutil.which("bash.exe")
        if found and os.path.isfile(found):
            return found
        return None

    def _on_open_git_bash_here(self, path: str):
        folder = self._shell_working_directory(path)
        if not folder:
            self.status_bar.set_operation("无法打开 Git Bash：请先选择磁盘上的具体路径")
            return
        if sys.platform != "win32":
            self.status_bar.set_operation("当前系统暂仅支持在 Windows 上打开 Git Bash")
            return
        pf = os.environ.get("ProgramFiles", r"C:\Program Files")
        for base in (pf, os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")):
            git_bash = os.path.join(base, "Git", "git-bash.exe")
            if os.path.isfile(git_bash):
                try:
                    subprocess.Popen([git_bash, f"--cd={folder}"], cwd=folder)
                    self.status_bar.set_operation("已打开 Git Bash")
                    return
                except OSError:
                    pass
        bash_exe = self._resolve_git_bash_executable()
        if not bash_exe:
            self.status_bar.set_operation("未找到 Git Bash，请安装 Git for Windows")
            return
        env = os.environ.copy()
        env["CHERE_INVOKING"] = "1"
        try:
            self._popen_console_app([bash_exe, "--login", "-i"], folder)
            self.status_bar.set_operation("已打开 Git Bash")
        except OSError as e:
            self.status_bar.set_operation(f"打开 Git Bash 失败: {e}")

    def _on_open_powershell_here(self, path: str):
        folder = self._shell_working_directory(path)
        if not folder:
            self.status_bar.set_operation("无法打开 PowerShell：请先选择磁盘上的具体路径")
            return
        if sys.platform != "win32":
            self.status_bar.set_operation("当前系统暂仅支持在 Windows 上打开 PowerShell")
            return
        ps_system = os.path.join(
            os.environ.get("SystemRoot", r"C:\Windows"),
            "System32",
            "WindowsPowerShell",
            "v1.0",
            "powershell.exe",
        )
        candidates = []
        if os.path.isfile(ps_system):
            candidates.append(ps_system)
        for name in ("pwsh.exe", "pwsh", "powershell.exe", "powershell"):
            found = shutil.which(name)
            if found and found not in candidates:
                candidates.append(found)
        for exe in candidates:
            try:
                self._popen_console_app([exe, "-NoExit", "-NoLogo"], folder)
                self.status_bar.set_operation("已打开 PowerShell")
                return
            except OSError:
                continue
        wt = self._resolve_windows_terminal_exe()
        if wt:
            try:
                subprocess.Popen([wt, "-d", folder, "powershell.exe", "-NoExit", "-NoLogo"], cwd=folder)
                self.status_bar.set_operation("已通过 Windows Terminal 打开 PowerShell")
                return
            except OSError:
                pass
        self.status_bar.set_operation("打开 PowerShell 失败：未找到 powershell.exe")

    def _on_copy_path_wsl(self, path: str):
        if not path or is_this_pc_path(path) or not os.path.exists(path):
            self.status_bar.set_operation("无法复制 WSL 路径")
            return
        wsl_text = windows_path_to_wsl_posix(path)
        if not wsl_text:
            self.status_bar.set_operation("当前路径无法转换为 WSL 形式")
            return
        QApplication.clipboard().setText(wsl_text)
        self.status_bar.set_operation("已复制 WSL 路径")

    def _on_bulk_rename(self):
        """批量重命名：支持模板和预览。"""
        sel = list(self._get_selected_paths() or [])
        sel = [p for p in sel if p and os.path.exists(p) and self._is_within_workspace(p)]
        if len(sel) < 2:
            self.status_bar.set_operation("批量重命名需要至少 2 项")
            return
        from datetime import datetime as _dt

        items = []
        for p in sel:
            try:
                stat = os.stat(p)
                mtime = _dt.fromtimestamp(stat.st_mtime)
            except OSError:
                mtime = None
            items.append((p, os.path.isdir(p), mtime))

        def _executor(old_path: str, new_basename: str):
            try:
                parent = os.path.dirname(old_path)
                new_path = os.path.join(parent, new_basename)
                if not new_basename.strip():
                    return False, "名称不能为空"
                if os.path.exists(new_path):
                    return False, "目标名称已存在"
                cmd = RenameWithMetadataCommand(
                    old_path,
                    new_path,
                    self.metadata_service,
                    self.file_service,
                    self.folder_service,
                )
                ok = self._command_invoker.execute_command(cmd)
                return bool(ok), ("" if ok else "重命名失败")
            except Exception as e:
                return False, str(e)

        try:
            from widgets.bulk_rename_dialog import BulkRenameDialog
            dlg = BulkRenameDialog(items, _executor, self)
            dlg.exec()
        except Exception as e:
            self.status_bar.set_operation(f"批量重命名打开失败: {e}")
            return
        self.file_index_service.request_rescan()
        self._refresh_current_path()
        self.status_bar.set_operation("批量重命名已结束")

    def _on_rename(self, path: str = None):
        if path is None:
            if self.workbench_container.try_inline_rename():
                return
            sel = self._get_selected_paths()
            if len(sel) > 1:
                self.status_bar.set_operation("请只选择一项进行重命名")
                return
            path = sel[0] if sel else self._get_selected_path()
        else:
            self.workbench_container.select_in_active_pane(path)
            if self.workbench_container.try_inline_rename():
                return
        if not path or not os.path.exists(path):
            return
        old_name = os.path.basename(path)
        new_name, ok = QInputDialog.getText(self, "重命名真实名称", "请输入新的真实名称:", text=old_name)
        if not ok or not new_name or new_name == old_name:
            return
        reason = self._validate_rename_basename(new_name)
        if reason:
            self.status_bar.set_operation(reason)
            return
        parent_path = os.path.dirname(path)
        new_path = os.path.join(parent_path, new_name)
        same_target = os.path.normcase(os.path.abspath(new_path)) == os.path.normcase(os.path.abspath(path))
        if os.path.exists(new_path) and not same_target:
            self.status_bar.set_operation("目标名称已存在")
            return
        cmd = RenameWithMetadataCommand(path, new_path, self.metadata_service, self.file_service, self.folder_service)
        if self._command_invoker.execute_command(cmd):
            self.file_index_service.request_rescan()
            self._current_selected_path = new_path
            self.sidebar_widget.set_current_focus_path(new_path)
            self._refresh_current_path()
            self.status_bar.set_operation(f"重命名成功: {old_name} -> {new_name}")
        else:
            self.status_bar.set_operation("重命名失败")

    def _on_inline_rename_requested(self, old_path: str, new_basename: str):
        if not old_path or not new_basename:
            return
        if not self._is_within_workspace(old_path):
            self._inline_rename_feedback(old_path, new_basename, ok=False, reason="重命名仅在当前工作区内允许")
            return
        parent_path = os.path.dirname(old_path)
        new_basename_clean = new_basename or ""
        new_path = os.path.join(parent_path, new_basename_clean)
        if new_path == old_path:
            self._inline_rename_feedback(old_path, new_basename, ok=True, reason="")
            return
        reason = self._validate_rename_basename(new_basename_clean)
        if reason:
            self._inline_rename_feedback(old_path, new_basename, ok=False, reason=reason)
            return
        same_target = os.path.normcase(os.path.abspath(new_path)) == os.path.normcase(os.path.abspath(old_path))
        if os.path.exists(new_path) and not same_target:
            self.status_bar.set_operation("名称已存在")
            self._inline_rename_feedback(old_path, new_basename, ok=False, reason="同名条目已存在，请换一个名称")
            return
        cmd = RenameWithMetadataCommand(old_path, new_path, self.metadata_service, self.file_service, self.folder_service)
        if self._command_invoker.execute_command(cmd):
            self.file_index_service.request_rescan()
            self._current_selected_path = new_path
            self.sidebar_widget.set_current_focus_path(new_path)
            self._refresh_current_path()
            self.status_bar.set_operation("重命名成功")
            self._inline_rename_feedback(old_path, new_basename, ok=True, reason="")
        else:
            self.status_bar.set_operation("重命名失败")
            self._inline_rename_feedback(old_path, new_basename, ok=False, reason="磁盘操作失败（可能权限不足或目标被占用）")

    def _validate_rename_basename(self, basename: str) -> str:
        name = basename or ""
        if not name or not name.strip():
            return "名称不能为空"
        if name in (".", ".."):
            return "名称不能为 . 或 .."
        invalid_chars = set('<>:"/\\|?*')
        if any(ch in name for ch in invalid_chars):
            return "名称包含非法字符 < > : \" / \\ | ? *"
        if name.endswith(" ") or name.endswith("."):
            return "名称不能以空格或句点结尾"
        reserved = {
            "CON", "PRN", "AUX", "NUL",
            *(f"COM{i}" for i in range(1, 10)),
            *(f"LPT{i}" for i in range(1, 10)),
        }
        if name.split(".", 1)[0].upper() in reserved:
            return "名称为系统保留名称"
        return ""

    def _inline_rename_feedback(self, old_path: str, new_basename: str, ok: bool, reason: str):
        """转发重命名结果到当前活动 FileManagerWidget，由其展示红框/提示。"""
        try:
            pane = self.workbench_container.active_pane if hasattr(self.workbench_container, "active_pane") else None
            if pane is None:
                return
            widget = pane._current_resource_widget() if hasattr(pane, "_current_resource_widget") else None
            if widget is None:
                return
            if hasattr(widget, "notify_rename_result"):
                widget.notify_rename_result(old_path, new_basename, ok, reason)
        except Exception:
            pass

    def _on_refresh(self):
        self._refresh_current_path()
        self.status_bar.set_operation("已刷新")

    def _on_up(self):
        current_path = self.status_bar.get_path()
        if not current_path:
            return
        parent_path = str(Path(current_path).parent)
        if parent_path and parent_path != current_path and os.path.isdir(parent_path) and self._is_within_workspace(parent_path):
            self._navigate_to(parent_path, push_history=True)

    def _on_back(self):
        if self._history_index > 0:
            self._history_index -= 1
            self._navigate_to(self._history[self._history_index], push_history=False)

    def _on_forward(self):
        if self._history_index < len(self._history) - 1:
            self._history_index += 1
            self._navigate_to(self._history[self._history_index], push_history=False)

    def _on_sidebar_selected(self, path: str):
        if is_this_pc_path(path):
            self._navigate_to(path, push_history=True)
            return
        if not path or not os.path.exists(path):
            return
        self._current_selected_path = path
        self.sidebar_widget.set_current_focus_path(path)
        if os.path.isdir(path):
            self._navigate_to(path, push_history=True)
        self.status_bar.set_selection(self.resource_service.get_display_name(path))

    def _on_sidebar_open_in_new_tab(self, path: str):
        if not path or (not is_this_pc_path(path) and not os.path.isdir(path)):
            return
        self._current_selected_path = path
        self.sidebar_widget.set_current_focus_path(path)
        self.sidebar_widget.select_node(path)
        self.workbench_container.open_path_in_active_pane(path, new_tab=True)
        self.status_bar.set_path(path)
        self.status_bar.set_selection(self.resource_service.get_display_name(path))
        self.status_bar.set_file_count(
            self.workbench_container.active_pane.get_visible_count() if self.workbench_container.active_pane else 0
        )

    def _handle_common_context_action(self, action_type: str, path: str, source: str):
        self._current_selected_path = path
        if action_type == "open":
            if is_this_pc_path(path):
                self._navigate_to(path, push_history=True)
            elif os.path.isdir(path):
                self._navigate_to(path, push_history=True)
            else:
                self.status_bar.set_selection(self.resource_service.get_display_name(path))
                self._open_path_with(path, "system_default")
        elif action_type == "open_new_tab" and (is_this_pc_path(path) or os.path.isdir(path)):
            self.workbench_container.open_path_in_active_pane(path, new_tab=True)
        elif action_type == "navigation_settings":
            self._on_open_settings_center()
        elif action_type == "open_external":
            self._open_path_with(path, "system_default")
        elif action_type.startswith("open_with:"):
            self._open_path_with(path, action_type.split(":", 1)[1] or "system_default")
        elif action_type == "reveal":
            try:
                if os.path.isdir(path):
                    os.startfile(path)
                else:
                    subprocess.Popen(["explorer", f"/select,{path}"])
            except Exception as e:
                self.status_bar.set_operation(f"定位失败: {str(e)}")
        elif action_type == "expand" and source == "sidebar":
            self.sidebar_widget.expand_path(path)
        elif action_type == "collapse" and source == "sidebar":
            self.sidebar_widget.collapse_path(path)
        elif action_type == "new_folder" and os.path.isdir(path):
            self._on_new_folder_at_path(path)
        elif action_type.startswith("view_mode:") and source == "file_manager":
            mode = action_type.split(":", 1)[1]
            self.workbench_container.set_view_mode(mode)
            self._refresh_current_path()
        elif action_type.startswith("sort_column:") and source == "file_manager":
            try:
                col = int(action_type.split(":", 1)[1])
            except ValueError:
                return
            self.workbench_container.sort_active_resource_by_column(col)
        elif action_type == "undo_workspace":
            self._on_undo_workspace()
        elif action_type.startswith("new_blank_file:") and os.path.isdir(path):
            kind = action_type.split(":", 1)[1]
            self._on_new_blank_file_at_path(path, kind)
        elif action_type == "copy":
            if source == "file_manager":
                self._on_copy()
            else:
                self._on_copy(path)
        elif action_type == "cut":
            if source == "file_manager":
                self._on_cut()
            else:
                self._on_cut(path)
        elif action_type == "paste" and os.path.isdir(path):
            self._perform_paste(path)
        elif action_type == "copy_path":
            QApplication.clipboard().setText(path)
            self.status_bar.set_operation("路径已复制")
        elif action_type == "copy_path_unix":
            if path and not is_this_pc_path(path) and os.path.exists(path):
                text = Path(os.path.abspath(path)).as_posix()
                QApplication.clipboard().setText(text)
                self.status_bar.set_operation("已复制 Unix 风格路径")
        elif action_type == "copy_path_quoted":
            if path and not is_this_pc_path(path) and os.path.exists(path):
                QApplication.clipboard().setText(json.dumps(os.path.abspath(path), ensure_ascii=False))
                self.status_bar.set_operation("已复制带引号路径")
        elif action_type == "copy_path_wsl":
            self._on_copy_path_wsl(path)
        elif action_type == "rename":
            if source == "file_manager":
                self._on_rename()
            else:
                self._on_rename(path)
        elif action_type == "delete":
            if source == "file_manager":
                self._on_delete()
            else:
                self._on_delete(path)
        elif action_type == "delete_permanent":
            self._on_delete_permanent(None if source == "file_manager" else path)
        elif action_type == "pin_quick_access":
            self._on_pin_quick_access(path)
        elif action_type == "unpin_quick_access":
            self._on_unpin_quick_access(path)
        elif action_type == "add_project_favorite":
            self._on_add_project_favorite(path)
        elif action_type == "remove_project_favorite":
            self._on_remove_project_favorite(path)
        elif action_type == "open_terminal_here":
            self._on_open_terminal_here(path)
        elif action_type == "open_powershell_here":
            self._on_open_powershell_here(path)
        elif action_type == "open_cmd_here":
            self._on_open_cmd_here(path)
        elif action_type == "open_git_bash_here":
            self._on_open_git_bash_here(path)
        elif action_type == "properties":
            if path:
                if not self._open_system_properties(path):
                    self.status_bar.set_operation("无法打开系统属性")
                self.status_bar.set_selection(self.resource_service.get_display_name(path))
            return
            # 统一行为：右键「属性」优先走系统属性窗口；仅在无法打开时回退应用内属性面板。
            handled = False
        elif action_type == "refresh":
            self._refresh_current_path()
        elif action_type == "edit_alias":
            # 来自 🔁 alias marker 的可交互入口：打开"显示名/真名"编辑器。
            try:
                self._on_edit_display_and_real_name()
            except Exception:
                pass
        elif action_type == "bulk_rename":
            self._on_bulk_rename()
        elif action_type == "edit_tags":
            self._on_edit_selected_tags()
        elif action_type == "edit_bundle":
            self._on_edit_selected_bundle()

    def _open_path_with(self, path: str, opener_id: str):
        try:
            if self.open_with_service.open_path(path, opener_id):
                self.status_bar.set_operation("已发送到打开方式")
        except Exception as e:
            self.status_bar.set_operation(f"打开失败: {str(e)}")

    def _on_sidebar_context_menu_action(self, action_type: str, path: str):
        self._handle_common_context_action(action_type, path, source="sidebar")

    def _on_file_context_menu_action(self, action_type: str, path: str):
        self._handle_common_context_action(action_type, path, source="file_manager")

    def _on_new_blank_file_at_path(self, dir_path: str, kind_id: str):
        if not dir_path or not os.path.isdir(dir_path) or not self._is_within_workspace(dir_path):
            return
        try:
            from utils.blank_file_factory import create_blank_file

            new_path = create_blank_file(dir_path, kind_id)
            self.metadata_service.ensure_record(new_path, is_folder=False)
            self.file_index_service.request_rescan()
            self._current_selected_path = new_path
            self.sidebar_widget.set_current_focus_path(new_path)
            self.sidebar_widget.refresh_tree(selected_path=dir_path)
            self._refresh_current_path()
            self.workbench_container.select_in_active_pane(new_path)
            self.status_bar.set_selection(self.resource_service.get_display_name(new_path))
            self.status_bar.set_operation(f"已创建: {os.path.basename(new_path)}")
        except Exception as e:
            self.status_bar.set_operation(f"创建文件失败: {str(e)}")

    def _on_new_folder_at_path(self, path: str):
        if not os.path.isdir(path) or not self._is_within_workspace(path):
            return
        folder_name, ok = QInputDialog.getText(self, "新建文件夹", "请输入文件夹名称:")
        if not ok or not folder_name.strip():
            return
        new_folder_path = os.path.join(path, folder_name.strip())
        try:
            self.folder_service.create_folder(new_folder_path)
            self.metadata_service.ensure_record(new_folder_path, is_folder=True)
            self.file_index_service.request_rescan()
            self._current_selected_path = new_folder_path
            self.sidebar_widget.set_current_focus_path(new_folder_path)
            self.sidebar_widget.refresh_tree(selected_path=path)
            if path == self.status_bar.get_path():
                self._refresh_current_path()
            self.status_bar.set_operation(f"文件夹 '{folder_name}' 创建成功")
        except Exception as e:
            self.status_bar.set_operation(f"创建文件夹失败: {str(e)}")

    def _on_file_selected(self, file_path: str):
        self._current_selected_path = file_path
        self.sidebar_widget.set_current_focus_path(file_path)
        self.status_bar.set_selection(self.resource_service.get_display_name(file_path))

    def _on_file_double_clicked(self, file_path: str):
        self._current_selected_path = file_path
        self.sidebar_widget.set_current_focus_path(file_path)
        if os.path.isdir(file_path) and self._is_within_workspace(file_path):
            self._navigate_to(file_path, push_history=True)
        self.status_bar.set_selection(self.resource_service.get_display_name(file_path))

    def _on_show_hidden(self, show: bool):
        self.workbench_container.set_show_hidden(show)
        self.sidebar_widget.set_show_hidden(show)
        self._refresh_current_path()
        self.status_bar.set_operation(f"{'显示' if show else '隐藏'}隐藏文件")

    def _update_visible_count_hint(self):
        self.status_bar.set_file_count(self.workbench_container.active_pane.get_visible_count() if self.workbench_container.active_pane else 0)

    def _on_search_changed(self, text: str):
        self.workbench_container.set_filter_text(text)
        if len((text or "").strip()) >= 2:
            started = time.perf_counter()
            rows = self.file_index_service.search(text, limit=50)
            self.metrics.record("search_response", query_length=len(text), elapsed_ms=(time.perf_counter() - started) * 1000, count=len(rows))
        self._update_visible_count_hint()

    def _on_search_cleared(self):
        self.workbench_container.set_filter_text("")
        self._update_visible_count_hint()

    def _on_filter_applied(self, config: dict):
        self._last_filter_config = dict(config or {})
        self.workbench_container.set_show_hidden(config.get('show_hidden', False))
        self.sidebar_widget.set_show_hidden(config.get('show_hidden', False))
        active_pane = self.workbench_container.active_pane
        if active_pane is not None and active_pane.get_mode() == 'resource':
            resource_widget = active_pane.get_current_resource_widget()
            if resource_widget is None:
                self._update_visible_count_hint()
                return
            if hasattr(active_pane, "_apply_resource_tab_filter_config"):
                active_pane._apply_resource_tab_filter_config(resource_widget, config)
                self._update_visible_count_hint()
                self.status_bar.set_operation("筛选已应用")
                return
            if not hasattr(resource_widget, 'proxy_model'):
                resource_widget.set_filter_text(config.get('name', ''))
                self._update_visible_count_hint()
                return
            resource_widget.proxy_model.set_filter_text(config.get('name', ''))
            resource_widget.proxy_model.set_filter_config(config)
            file_type = config.get('type', '全部')
            if file_type == '文件夹':
                resource_widget.proxy_model.set_filter_folders(False)
                resource_widget.proxy_model.set_filter_files(True)
            elif file_type == '文件':
                resource_widget.proxy_model.set_filter_folders(True)
                resource_widget.proxy_model.set_filter_files(False)
            else:
                resource_widget.proxy_model.set_filter_folders(False)
                resource_widget.proxy_model.set_filter_files(False)
            sort_order = Qt.DescendingOrder if config.get('sort_order', 'asc') == 'desc' else Qt.AscendingOrder
            resource_widget.table_view.sortByColumn(0, sort_order)
        self._update_visible_count_hint()
        self.status_bar.set_operation("过滤已应用")

    def _on_metadata_changed(self, path: str):
        selected_path = path or self._current_selected_path
        if path:
            self.file_index_service.request_path_update(path)
        self.sidebar_widget.refresh_tree(selected_path=selected_path if os.path.isdir(selected_path) else self.status_bar.get_path())
        current_path = self.status_bar.get_path()
        if current_path and os.path.isdir(current_path):
            self.workbench_container.refresh_all_panes()
            self._load_folder(current_path, keep_selection=True)
            if path and os.path.dirname(path) == current_path:
                self.workbench_container.select_in_active_pane(path)
        if self.sidebar_widget.get_tree_mode() == "project":
            self.workbench_container.set_workspace_root(self._root_path)
        if path:
            self._current_selected_path = path
            self.status_bar.set_selection(self.resource_service.get_display_name(path))
        self.status_bar.set_operation("元数据已更新")

    def _on_index_paths_changed(self, paths: list):
        for path in paths or []:
            if not path:
                continue
            try:
                self._pending_resource_change_paths.add(os.path.abspath(path))
            except Exception:
                self._pending_resource_change_paths.add(path)
        if self._pending_resource_change_paths:
            self._resource_refresh_timer.start()

    def _flush_index_resource_changes(self):
        paths = list(self._pending_resource_change_paths)
        self._pending_resource_change_paths.clear()
        if not paths:
            return
        try:
            if hasattr(self.resource_service, "invalidate_paths"):
                self.resource_service.invalidate_paths(paths)
            if hasattr(self.workbench_container, "refresh_changed_paths"):
                self.workbench_container.refresh_changed_paths(paths)
            selected_path = self._current_selected_path or self.status_bar.get_path()
            if selected_path:
                self.sidebar_widget.refresh_tree(
                    selected_path=selected_path if os.path.isdir(selected_path) else self.status_bar.get_path()
                )
        except Exception:
            pass

    def show_search_bar(self):
        self.search_box.setVisible(True)
        self.search_box.set_focus()
        self._search_box_expanded = True

    def hide_search_bar(self):
        self.search_box.setVisible(False)
        self.search_box.clear()
        self._search_box_expanded = False

    def toggle_search_bar(self):
        if self._search_box_expanded:
            self.hide_search_bar()
        else:
            self.show_search_bar()

    def show_filter_dialog(self):
        self.filter_dialog.set_bundle_type_items(self.metadata_service.get_bundle_type_registry())
        self.workbench_container.set_workspace_root(self._root_path)
        self.filter_dialog.exec()

    def _on_workbench_selection_changed(self, path: str):
        if not path:
            return
        if is_this_pc_path(path):
            self._current_selected_path = path
            self.sidebar_widget.set_current_focus_path(path)
            self.status_bar.set_selection(self.resource_service.get_display_name(path))
            return
        if not os.path.exists(path):
            return
        self._current_selected_path = path
        self.sidebar_widget.set_current_focus_path(path)
        self.status_bar.set_selection(self.resource_service.get_display_name(path))

    def _on_workbench_path_changed(self, path: str):
        if not path or (not is_this_pc_path(path) and not os.path.isdir(path)):
            return
        self.status_bar.set_path(path)

    def _on_workbench_file_count_changed(self, count: int):
        self.status_bar.set_file_count(count)

    def _on_workbench_keyboard_file_operation(self, op: str):
        if op == "copy":
            self._on_copy()
        elif op == "cut":
            self._on_cut()
        elif op == "paste":
            self._on_paste()
        elif op == "delete":
            self._on_delete()
        elif op == "delete_permanent":
            self._on_delete_permanent()
        elif op == "rename":
            self._on_rename()
        elif op == "refresh":
            self._on_refresh()
        elif op == "parent_dir":
            self._on_up()
        elif op == "history_back":
            self._on_back()
        elif op == "history_forward":
            self._on_forward()
        elif op == "properties":
            self._on_alt_enter_pressed()
        elif op == "undo_workspace":
            self._on_undo_workspace()
        elif op == "open_builtin_markdown":
            path = self._get_selected_path()
            if path and os.path.isfile(path) and Path(path).suffix.lower() in (
                ".md",
                ".markdown",
                ".mdown",
            ):
                self.markdown_editor_manager.open_file(path)
                self.status_bar.set_operation("已打开 Markdown 编辑预览")

    def _on_workbench_layout_changed(self, mode: str):
        self.workbench_container.set_layout_mode(mode)
        labels = {
            'single': '单栏布局',
            'hsplit': '左右双栏',
            'vsplit': '上下双栏',
            'grid': '四宫格',
        }
        self.status_bar.set_operation(f"已切换到{labels.get(mode, mode)}")

    def _workbench_layout_preset_service(self) -> WorkbenchLayoutPresetService:
        return WorkbenchLayoutPresetService(self.config_manager)

    def _on_save_workbench_layout_preset(self):
        default_name = tr("layout.default_preset_name")
        name, ok = QInputDialog.getText(self, tr("layout.save_current"), tr("layout.preset_name"), text=default_name)
        name = (name or "").strip()
        if not ok or not name:
            return
        preset = self._workbench_layout_preset_service().save_preset(name, self.workbench_container.export_state())
        self.status_bar.set_operation(tr("layout.preset_saved", name=preset.get("name", name)))

    def _on_apply_workbench_layout_preset(self, preset_id: str):
        service = self._workbench_layout_preset_service()
        preset = service.get_preset(preset_id)
        if not preset:
            self.status_bar.set_operation(tr("layout.preset_missing"))
            return
        state = service.preset_to_state(preset)
        self.workbench_container.restore_state(state)
        self.config_manager.set("workbench_layout_mode", self.workbench_container.layout_mode)
        self.config_manager.set("workbench_state", self.workbench_container.export_state())
        self.status_bar.set_operation(tr("layout.preset_applied", name=preset.get("name", "")))

    def _on_manage_workbench_layout_presets(self):
        service = self._workbench_layout_preset_service()
        presets = service.list_presets()
        if not presets:
            QMessageBox.information(self, tr("layout.manage_presets"), tr("layout.no_saved"))
            return
        labels = [item.get("name", "") for item in presets]
        selected, ok = QInputDialog.getItem(
            self,
            tr("layout.manage_presets"),
            tr("layout.select_preset_to_delete"),
            labels,
            0,
            False,
        )
        if not ok or not selected:
            return
        preset = presets[labels.index(selected)]
        confirm = QMessageBox.question(
            self,
            tr("layout.manage_presets"),
            tr("layout.confirm_delete_preset", name=preset.get("name", "")),
        )
        if confirm != QMessageBox.StandardButton.Yes:
            return
        if service.delete_preset(preset.get("id", "")):
            self.status_bar.set_operation(tr("layout.preset_deleted", name=preset.get("name", "")))

    def load_config(self):
        root_path = self.config_manager.get('current_root_path', '')
        show_hidden = self.config_manager.get('show_hidden', False)
        view_mode = self.config_manager.get("view_mode", "detail")
        layout_mode = self.config_manager.get("workbench_layout_mode", "single")
        self.workbench_container.set_layout_mode(layout_mode)
        self.workbench_container.set_show_hidden(show_hidden)
        self.sidebar_widget.set_show_hidden(show_hidden)
        
        # 验证配置的工作区根目录是否有效
        if root_path and os.path.isdir(root_path):
            self._set_root_path(root_path, record_recent=False)
        else:
            # 如果配置的路径无效，清除配置并使用当前工作目录
            self.config_manager.set('current_root_path', '')
            cwd = os.getcwd()
            if os.path.isdir(cwd):
                self._set_root_path(cwd, record_recent=False)
        
        self.workbench_container.set_view_mode(view_mode)
        workbench_state = self.config_manager.get('workbench_state', {})
        if workbench_state:
            self.workbench_container.restore_state(workbench_state)
        window_size = self.config_manager.get('window_size', {'width': 1280, 'height': 820})
        self.resize(window_size['width'], window_size['height'])
        if self._startup_metric_started:
            self.metrics.finish("startup", panes=len(self.workbench_container.panes))
            self._startup_metric_started = False
        self._rebuild_action_shortcuts()

    def save_config(self):
        current_path = self.status_bar.get_path()
        if current_path:
            self.config_manager.set('current_path', current_path)
        if self._root_path:
            self.config_manager.set('current_root_path', self._root_path)
        active_pane = self.workbench_container.active_pane
        self.config_manager.set('show_hidden', active_pane._show_hidden if active_pane else False)
        vm = "detail"
        if active_pane and hasattr(active_pane, "_current_resource_widget"):
            rw = active_pane._current_resource_widget()
            if rw is not None and hasattr(rw, "current_view_mode"):
                vm = rw.current_view_mode or "detail"
            elif active_pane:
                vm = getattr(active_pane, "_view_mode", "detail") or "detail"
        self.config_manager.set("view_mode", vm)
        self.config_manager.set('workbench_layout_mode', self.workbench_container.layout_mode)
        self.config_manager.set('workbench_state', self.workbench_container.export_state())
        self.config_manager.set('window_size', {'width': self.width(), 'height': self.height()})

    def closeEvent(self, event):
        self._pending_index_root = ""
        self.save_config()
        try:
            self.file_index_service.remove_change_listener(self._index_change_callback)
        except Exception:
            pass
        if hasattr(self, "_resource_refresh_timer"):
            self._resource_refresh_timer.stop()
        if hasattr(self.sidebar_widget, "stop_background_loads"):
            self.sidebar_widget.stop_background_loads()
        if hasattr(self.workbench_container, "stop_background_loads"):
            self.workbench_container.stop_background_loads()
        self.file_index_service.stop()
        event.accept()
