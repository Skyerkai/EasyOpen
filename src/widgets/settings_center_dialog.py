import os
import shutil
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from utils.i18n import get_i18n_manager, tr
from utils.icon_theme import get_icon_theme_manager
from utils.runtime_paths import cache_dir, default_user_data_dir, indexes_dir, metadata_dir
from widgets.performance_panel_dialog import PerformancePanelDialog


class SettingsCenterDialog(QDialog):
    """Settings center for data, navigation, indexing, performance, and appearance."""

    def __init__(
        self,
        current_path="",
        config_manager=None,
        metadata_service=None,
        extension_manager=None,
        parent=None,
        open_shortcuts_fn=None,
    ):
        super().__init__(parent)
        self.config_manager = config_manager
        self.metadata_service = metadata_service
        self.extension_manager = extension_manager
        self.i18n = get_i18n_manager()
        self.icon_theme = get_icon_theme_manager()
        self._current_path = current_path or ""
        self._open_shortcuts_fn = open_shortcuts_fn
        self.resize(760, 600)
        self._setup_ui()
        self._load_state()

    def _setup_ui(self):
        self.setWindowTitle(tr("settings.title"))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        self.tabs = QTabWidget(self)
        self.tabs.addTab(self._build_data_tab(), tr("settings.tab.data"))
        self.tabs.addTab(self._build_navigation_tab(), tr("settings.tab.navigation"))
        self.tabs.addTab(self._build_index_tab(), tr("settings.tab.index"))
        self.tabs.addTab(self._build_performance_tab(), tr("settings.tab.performance"))
        self.tabs.addTab(self._build_extensions_tab(), tr("settings.tab.extensions"))
        self.tabs.addTab(self._build_semantic_tab(), tr("settings.tab.semantic"))
        self.tabs.addTab(self._build_appearance_tab(), tr("settings.tab.appearance"))
        layout.addWidget(self.tabs, 1)

        button_box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        button_box.accepted.connect(self._on_accept)
        button_box.rejected.connect(self.reject)
        layout.addWidget(button_box)

    def _build_data_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)

        data_group = QGroupBox(tr("settings.data.user_data_dir"))
        form = QFormLayout(data_group)
        row = QHBoxLayout()
        self.user_data_edit = QLineEdit()
        self.browse_data_button = QPushButton(tr("common.browse"))
        self.browse_data_button.clicked.connect(self._browse_user_data_dir)
        row.addWidget(self.user_data_edit, 1)
        row.addWidget(self.browse_data_button)
        form.addRow(tr("settings.data.directory"), row)
        self.default_data_label = QLabel(str(default_user_data_dir()))
        self.default_data_label.setTextInteractionFlags(
            self.default_data_label.textInteractionFlags() | Qt.TextInteractionFlag.TextSelectableByMouse
        )
        form.addRow(tr("settings.data.default"), self.default_data_label)
        layout.addWidget(data_group)

        locations_group = QGroupBox(tr("settings.data.partitions"))
        loc_form = QFormLayout(locations_group)
        self.config_path_label = QLabel("-")
        self.metadata_path_label = QLabel(str(metadata_dir()))
        self.index_path_label = QLabel(str(indexes_dir()))
        self.cache_path_label = QLabel(str(cache_dir()))
        for label in (self.config_path_label, self.metadata_path_label, self.index_path_label, self.cache_path_label):
            label.setWordWrap(True)
            label.setTextInteractionFlags(label.textInteractionFlags() | Qt.TextInteractionFlag.TextSelectableByMouse)
        loc_form.addRow(tr("settings.data.config"), self.config_path_label)
        loc_form.addRow(tr("settings.data.metadata"), self.metadata_path_label)
        loc_form.addRow(tr("settings.data.index"), self.index_path_label)
        loc_form.addRow(tr("settings.data.cache"), self.cache_path_label)
        layout.addWidget(locations_group)
        layout.addStretch(1)
        return page

    def _build_navigation_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)

        quick_group = QGroupBox(tr("settings.navigation.quick_access"))
        quick_layout = QVBoxLayout(quick_group)
        self.quick_list = QListWidget()
        self.quick_list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        quick_layout.addWidget(self.quick_list)
        quick_buttons = QHBoxLayout()
        self.add_quick_button = QPushButton(tr("common.add_directory"))
        self.remove_quick_button = QPushButton(tr("common.remove"))
        self.add_current_quick_button = QPushButton(tr("common.add_current_path"))
        self.add_quick_button.clicked.connect(lambda: self._add_path_to_list(self.quick_list))
        self.add_current_quick_button.clicked.connect(lambda: self._add_path_to_list(self.quick_list, self._current_path))
        self.remove_quick_button.clicked.connect(lambda: self._remove_selected(self.quick_list))
        quick_buttons.addWidget(self.add_quick_button)
        quick_buttons.addWidget(self.add_current_quick_button)
        quick_buttons.addWidget(self.remove_quick_button)
        quick_buttons.addStretch(1)
        quick_layout.addLayout(quick_buttons)
        layout.addWidget(quick_group)

        favorites_group = QGroupBox(tr("settings.navigation.favorites"))
        favorites_layout = QVBoxLayout(favorites_group)
        self.favorite_list = QListWidget()
        self.favorite_list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        favorites_layout.addWidget(self.favorite_list)
        fav_buttons = QHBoxLayout()
        self.add_favorite_button = QPushButton(tr("settings.navigation.add_project"))
        self.add_current_favorite_button = QPushButton(tr("common.add_current_path"))
        self.remove_favorite_button = QPushButton(tr("common.remove"))
        self.add_favorite_button.clicked.connect(lambda: self._add_path_to_list(self.favorite_list))
        self.add_current_favorite_button.clicked.connect(lambda: self._add_path_to_list(self.favorite_list, self._current_path))
        self.remove_favorite_button.clicked.connect(lambda: self._remove_selected(self.favorite_list))
        fav_buttons.addWidget(self.add_favorite_button)
        fav_buttons.addWidget(self.add_current_favorite_button)
        fav_buttons.addWidget(self.remove_favorite_button)
        fav_buttons.addStretch(1)
        favorites_layout.addLayout(fav_buttons)
        layout.addWidget(favorites_group)

        hidden_group = QGroupBox(tr("settings.navigation.hidden_nodes"))
        hidden_layout = QVBoxLayout(hidden_group)
        self.hidden_nav_list = QListWidget()
        self.hidden_nav_list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        hidden_layout.addWidget(self.hidden_nav_list)
        hidden_buttons = QHBoxLayout()
        self.restore_hidden_nav_button = QPushButton(tr("settings.navigation.restore_selected"))
        self.restore_all_hidden_nav_button = QPushButton(tr("settings.navigation.restore_all"))
        self.restore_hidden_nav_button.clicked.connect(lambda: self._remove_selected(self.hidden_nav_list))
        self.restore_all_hidden_nav_button.clicked.connect(self.hidden_nav_list.clear)
        hidden_buttons.addWidget(self.restore_hidden_nav_button)
        hidden_buttons.addWidget(self.restore_all_hidden_nav_button)
        hidden_buttons.addStretch(1)
        hidden_layout.addLayout(hidden_buttons)
        layout.addWidget(hidden_group)
        return page

    def _build_index_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        index_group = QGroupBox(tr("settings.index.scope"))
        index_layout = QVBoxLayout(index_group)
        self.index_list = QListWidget()
        index_layout.addWidget(self.index_list)
        index_buttons = QHBoxLayout()
        self.add_index_button = QPushButton(tr("common.add_directory"))
        self.add_current_index_button = QPushButton(tr("common.add_current_path"))
        self.remove_index_button = QPushButton(tr("common.remove"))
        self.add_index_button.clicked.connect(lambda: self._add_path_to_list(self.index_list))
        self.add_current_index_button.clicked.connect(lambda: self._add_path_to_list(self.index_list, self._current_path))
        self.remove_index_button.clicked.connect(lambda: self._remove_selected(self.index_list))
        index_buttons.addWidget(self.add_index_button)
        index_buttons.addWidget(self.add_current_index_button)
        index_buttons.addWidget(self.remove_index_button)
        index_buttons.addStretch(1)
        index_layout.addLayout(index_buttons)
        layout.addWidget(index_group)
        self.search_indexed_only_checkbox = QCheckBox(tr("settings.index.search_indexed_only"))
        layout.addWidget(self.search_indexed_only_checkbox)
        layout.addStretch(1)
        return page

    def _build_performance_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        options = QGroupBox(tr("settings.performance.flow"))
        form = QFormLayout(options)
        self.show_hidden_checkbox = QCheckBox(tr("settings.performance.show_hidden"))
        self.nav_cache_seconds_edit = QLineEdit()
        self.nav_timeout_ms_edit = QLineEdit()
        self.metrics_enabled_checkbox = QCheckBox(tr("settings.performance.metrics_enabled"))
        form.addRow(tr("settings.performance.file_display"), self.show_hidden_checkbox)
        form.addRow(tr("settings.performance.cache_seconds"), self.nav_cache_seconds_edit)
        form.addRow(tr("settings.performance.timeout_ms"), self.nav_timeout_ms_edit)
        form.addRow(tr("settings.performance.metrics"), self.metrics_enabled_checkbox)
        layout.addWidget(options)

        cache_group = QGroupBox(tr("settings.performance.cache"))
        cache_row = QHBoxLayout(cache_group)
        self.clear_cache_button = QPushButton(tr("settings.performance.clear_cache"))
        self.clear_cache_button.clicked.connect(self._clear_cache)
        self.open_performance_panel_button = QPushButton(tr("settings.performance.open_panel"))
        self.open_performance_panel_button.clicked.connect(self._open_performance_panel)
        cache_row.addWidget(self.clear_cache_button)
        cache_row.addWidget(self.open_performance_panel_button)
        cache_row.addStretch(1)
        layout.addWidget(cache_group)
        layout.addStretch(1)
        return page

    def _build_extensions_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)

        policy_group = QGroupBox(tr("settings.extensions.policy"))
        policy_layout = QVBoxLayout(policy_group)
        self.external_extensions_checkbox = QCheckBox(tr("settings.extensions.external_enabled"))
        policy_layout.addWidget(self.external_extensions_checkbox)
        hint = QLabel(tr("settings.extensions.external_hint"))
        hint.setWordWrap(True)
        policy_layout.addWidget(hint)
        layout.addWidget(policy_group)

        list_group = QGroupBox(tr("settings.extensions.installed"))
        list_layout = QVBoxLayout(list_group)
        self.extensions_list = QListWidget()
        self.extensions_list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        list_layout.addWidget(self.extensions_list)
        layout.addWidget(list_group, 1)
        return page

    def _build_features_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        group = QGroupBox(tr("settings.features.shortcuts"))
        row = QVBoxLayout(group)
        hint = QLabel(tr("settings.features.shortcuts_hint"))
        hint.setWordWrap(True)
        row.addWidget(hint)
        self.shortcuts_button = QPushButton(tr("settings.features.shortcuts_button"))
        if self._open_shortcuts_fn:
            self.shortcuts_button.clicked.connect(lambda: self._open_shortcuts_fn())
        else:
            self.shortcuts_button.setEnabled(False)
        row.addWidget(self.shortcuts_button)
        layout.addWidget(group)
        layout.addStretch(1)
        return page

    def _build_semantic_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        action_group = QGroupBox(tr("settings.semantic.management"))
        action_row = QHBoxLayout(action_group)
        self.manage_tags_button = QPushButton(tr("settings.semantic.manage_tags"))
        self.manage_bundle_button = QPushButton(tr("settings.semantic.manage_bundle"))
        action_row.addWidget(self.manage_tags_button)
        action_row.addWidget(self.manage_bundle_button)
        action_row.addStretch(1)
        layout.addWidget(action_group)

        info_group = QGroupBox(tr("settings.semantic.info"))
        info_layout = QVBoxLayout(info_group)
        info = QLabel(tr("settings.semantic.info_text"))
        info.setWordWrap(True)
        info_layout.addWidget(info)
        layout.addWidget(info_group)
        layout.addStretch(1)
        return page

    def _build_appearance_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        group = QGroupBox(tr("settings.tab.appearance"))
        form = QFormLayout(group)

        self.language_combo = QComboBox()
        for item in self.i18n.available_languages():
            self.language_combo.addItem(item["name"], item["code"])
        form.addRow(tr("settings.appearance.language"), self.language_combo)

        self.icon_theme_combo = QComboBox()
        for item in self.icon_theme.available_themes():
            self.icon_theme_combo.addItem(item["name"], item["id"])
        form.addRow(tr("settings.appearance.icon_theme"), self.icon_theme_combo)

        self.file_icon_mode_combo = QComboBox()
        self.file_icon_mode_combo.addItem(tr("settings.appearance.file_icon_theme"), "theme")
        self.file_icon_mode_combo.addItem(tr("settings.appearance.file_icon_system"), "system")
        form.addRow(tr("settings.appearance.file_icon_mode"), self.file_icon_mode_combo)

        hint = QLabel(tr("settings.appearance.restart_hint"))
        hint.setWordWrap(True)
        layout.addWidget(group)
        layout.addWidget(hint)
        layout.addStretch(1)
        return page

    def _load_state(self):
        if self.config_manager is None:
            return
        self.user_data_edit.setText(self.config_manager.get("user_data_dir", str(default_user_data_dir())))
        self.config_path_label.setText(self.config_manager.get_config_path())
        self.show_hidden_checkbox.setChecked(bool(self.config_manager.get("show_hidden", False)))
        self.nav_cache_seconds_edit.setText(str(self.config_manager.get("navigation_cache_seconds", 20)))
        self.nav_timeout_ms_edit.setText(str(self.config_manager.get("navigation_expand_timeout_ms", 800)))
        self.metrics_enabled_checkbox.setChecked(bool(self.config_manager.get("performance_metrics_enabled", True)))
        self.search_indexed_only_checkbox.setChecked(bool(self.config_manager.get("search_indexed_only", True)))
        self._fill_list(self.quick_list, self.config_manager.get("quick_access_paths", []) or [])
        self._fill_list(self.favorite_list, self.config_manager.get("favorite_project_paths", []) or [])
        self._fill_list(self.hidden_nav_list, self.config_manager.get("navigation_hidden_nodes", []) or [])
        self._fill_list(self.index_list, self.config_manager.get("indexed_paths", []) or [])
        self.external_extensions_checkbox.setChecked(bool(self.config_manager.get("external_extensions_enabled", False)))
        self._fill_extensions_list()
        self._select_combo_value(self.language_combo, self.config_manager.get("language", "zh_CN"))
        self._select_combo_value(self.icon_theme_combo, self.config_manager.get("icon_theme", "default"))
        self._select_combo_value(self.file_icon_mode_combo, self.config_manager.get("file_icon_mode", "theme"))

    def _select_combo_value(self, combo: QComboBox, value: str):
        index = combo.findData(value)
        if index >= 0:
            combo.setCurrentIndex(index)

    def _fill_list(self, widget: QListWidget, paths):
        widget.clear()
        for path in paths:
            if path:
                widget.addItem(QListWidgetItem(path))

    def _fill_extensions_list(self):
        self.extensions_list.clear()
        if self.extension_manager is None:
            return
        enabled = set(self.config_manager.get("extensions_enabled", []) or []) if self.config_manager is not None else set()
        for status in self.extension_manager.statuses():
            manifest = status.manifest
            label = f"{manifest.name} ({manifest.id}) - {self._extension_status_label(status.status)}"
            if status.error:
                label = f"{label}: {status.error}"
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, {"id": manifest.id, "builtin": manifest.builtin})
            item.setToolTip(status.error or manifest.id)
            if manifest.builtin:
                item.setCheckState(Qt.CheckState.Checked if status.status != "disabled" else Qt.CheckState.Unchecked)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsUserCheckable)
            else:
                item.setCheckState(Qt.CheckState.Checked if manifest.id in enabled else Qt.CheckState.Unchecked)
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            self.extensions_list.addItem(item)

    def _extension_status_label(self, status: str) -> str:
        return {
            "loaded": tr("settings.extensions.status.loaded"),
            "disabled": tr("settings.extensions.status.disabled"),
            "error": tr("settings.extensions.status.error"),
            "incompatible": tr("settings.extensions.status.incompatible"),
        }.get(status, status or "-")

    def _enabled_external_extension_ids(self):
        existing = set(self.config_manager.get("extensions_enabled", []) or []) if self.config_manager is not None else set()
        visible = set()
        selected = set()
        for index in range(self.extensions_list.count()):
            item = self.extensions_list.item(index)
            data = item.data(Qt.ItemDataRole.UserRole) or {}
            if data.get("builtin"):
                continue
            ext_id = data.get("id", "")
            if ext_id:
                visible.add(ext_id)
            if item.checkState() == Qt.CheckState.Checked:
                selected.add(ext_id)
        return sorted((existing - visible) | {item for item in selected if item})

    def _list_paths(self, widget: QListWidget):
        result = []
        for index in range(widget.count()):
            path = widget.item(index).text()
            if path and path not in result:
                result.append(path)
        return result

    def _browse_user_data_dir(self):
        path = QFileDialog.getExistingDirectory(
            self,
            tr("settings.data.user_data_dir"),
            self.user_data_edit.text() or str(default_user_data_dir()),
        )
        if path:
            self.user_data_edit.setText(path)

    def _add_path_to_list(self, widget: QListWidget, path: str = ""):
        if not path:
            path = QFileDialog.getExistingDirectory(
                self,
                tr("common.add_directory"),
                self._current_path if os.path.isdir(self._current_path) else str(Path.home()),
            )
        if not path or not os.path.isdir(path):
            return
        normalized = os.path.abspath(path)
        if normalized not in self._list_paths(widget):
            widget.insertItem(0, QListWidgetItem(normalized))

    def _remove_selected(self, widget: QListWidget):
        row = widget.currentRow()
        if row >= 0:
            widget.takeItem(row)

    def _clear_cache(self):
        target = cache_dir(self.user_data_edit.text().strip())
        try:
            if target.exists():
                shutil.rmtree(target)
            target.mkdir(parents=True, exist_ok=True)
        except Exception:
            pass

    def _open_performance_panel(self):
        dialog = PerformancePanelDialog(self)
        dialog.exec()

    def _int_value(self, edit: QLineEdit, default: int, minimum: int, maximum: int):
        try:
            value = int(edit.text().strip())
        except Exception:
            value = default
        return max(minimum, min(maximum, value))

    def _on_accept(self):
        if self.config_manager is not None:
            data_dir = self.user_data_edit.text().strip() or str(default_user_data_dir())
            self.config_manager.set_user_data_dir(data_dir)
            self.config_manager.set("show_hidden", self.show_hidden_checkbox.isChecked())
            self.config_manager.set("quick_access_paths", self._list_paths(self.quick_list))
            self.config_manager.set("favorite_project_paths", self._list_paths(self.favorite_list))
            self.config_manager.set("navigation_hidden_nodes", self._list_paths(self.hidden_nav_list))
            self.config_manager.set("indexed_paths", self._list_paths(self.index_list))
            self.config_manager.set("search_indexed_only", self.search_indexed_only_checkbox.isChecked())
            self.config_manager.set("navigation_cache_seconds", self._int_value(self.nav_cache_seconds_edit, 20, 0, 3600))
            self.config_manager.set("navigation_expand_timeout_ms", self._int_value(self.nav_timeout_ms_edit, 800, 100, 10000))
            self.config_manager.set("performance_metrics_enabled", self.metrics_enabled_checkbox.isChecked())
            self.config_manager.set("external_extensions_enabled", self.external_extensions_checkbox.isChecked())
            self.config_manager.set("extensions_enabled", self._enabled_external_extension_ids())
            self.i18n.set_language(self.language_combo.currentData() or "zh_CN")
            self.icon_theme.set_theme(self.icon_theme_combo.currentData() or "default")
            self.icon_theme.set_file_icon_mode(self.file_icon_mode_combo.currentData() or "theme")
        self.accept()

    def get_selected_path(self):
        return ""

    def get_show_hidden(self):
        return self.show_hidden_checkbox.isChecked()
