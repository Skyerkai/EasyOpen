from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QObject, QPoint, QSize, Signal, Qt
from PySide6.QtGui import QAction, QIcon
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QMenu, QSizePolicy, QToolBar, QToolButton, QWidget

import sys
from utils.i18n import tr
from utils.icon_theme import get_icon_theme_manager
from services.workbench_layout_presets import WorkbenchLayoutPresetService
sys.path.insert(0, str(Path(__file__).parent.parent))


class ToolBarSignals(QObject):
    new_folder = Signal()
    copy = Signal()
    paste = Signal()
    cut = Signal()
    delete = Signal()
    rename = Signal()
    refresh = Signal()
    global_search = Signal()
    filter = Signal()
    custom_bundle = Signal()
    manage_tags = Signal()
    edit_tags = Signal()
    edit_bundle = Signal()
    open_with_settings = Signal()
    shortcut_settings = Signal()
    graph_map = Signal()
    markdown_editor = Signal()
    project_category_manager = Signal()
    settings_center = Signal()
    about = Signal()
    project_dashboard = Signal()
    workbench_layout_changed = Signal(str)
    save_workbench_layout_requested = Signal()
    apply_workbench_layout_preset_requested = Signal(str)
    manage_workbench_layout_presets_requested = Signal()
    task_queue_requested = Signal()


@dataclass
class ToolActionSpec:
    key: str
    tip: str
    callback: object = None
    command_id: str = ""
    icon_key: str = ""


@dataclass
class ToolGroup:
    group_id: str
    title: str
    actions: list
    priority: int = 0
    collapsed: bool = False


class ToolGroupWidget(QFrame):
    order_changed = Signal(str, int)

    def __init__(self, group: ToolGroup, icons: dict, parent=None):
        super().__init__(parent)
        self.group = group
        self.icons = icons
        self._drag_start_pos = None
        self.setObjectName(f"toolGroup_{group.group_id}")
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setStyleSheet(
            "QFrame { border: 1px solid #d0d7de; border-radius: 4px; background: #ffffff; }"
            "QLabel { border: none; color: #303846; font-size: 11px; }"
            "QToolButton { border: none; padding: 3px; }"
        )
        self._setup_ui()
        self.set_collapsed(group.collapsed)

    def _setup_ui(self):
        layout = QHBoxLayout(self)
        layout.setContentsMargins(5, 2, 5, 2)
        layout.setSpacing(3)

        self.title_label = QLabel(self.group.title)
        layout.addWidget(self.title_label)

        self.buttons = []
        for spec in self.group.actions:
            if spec.key == "view_layout":
                button = self._make_view_layout_button(spec)
            elif spec.key == "layout_memory":
                button = self._make_layout_memory_button(spec)
            elif spec.key == "workbench_layout":
                button = self._make_legacy_layout_button(spec)
            else:
                button = self._make_action_button(spec)
            self.buttons.append(button)
            layout.addWidget(button)

        self.menu_button = QToolButton(self)
        self.menu_button.setText(self.group.title)
        self.menu_button.setToolTip(self.group.title)
        self.menu_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.menu_button.setMenu(self._build_menu())
        layout.addWidget(self.menu_button)
        self.setToolTip(self.group.title)

    def _make_action_button(self, spec: ToolActionSpec):
        button = QToolButton(self)
        button.setIcon(self._icon_for(spec))
        button.setIconSize(QSize(22, 22))
        button.setToolTip(spec.tip)
        button.setAutoRaise(True)
        button.clicked.connect(lambda checked=False, s=spec: self._run_action(s))
        return button

    def _icon_for(self, spec: ToolActionSpec):
        return self.icons.get(spec.icon_key or spec.key, QIcon())

    def _run_action(self, spec: ToolActionSpec):
        toolbar = self.parent()
        if hasattr(toolbar, "_run_action"):
            toolbar._run_action(spec)
        elif spec.callback is not None:
            spec.callback()

    def _make_view_layout_button(self, spec: ToolActionSpec):
        button = QToolButton(self)
        button.setIcon(self._icon_for(spec))
        button.setIconSize(QSize(22, 22))
        button.setToolTip(spec.tip)
        button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        button.setMenu(self._build_view_layout_menu(button))
        button.setAutoRaise(True)
        return button

    def _make_layout_memory_button(self, spec: ToolActionSpec):
        button = QToolButton(self)
        button.setIcon(self._icon_for(spec))
        button.setIconSize(QSize(22, 22))
        button.setToolTip(spec.tip)
        button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        button.setMenu(self._build_layout_memory_menu(button))
        button.setAutoRaise(True)
        return button

    def _make_legacy_layout_button(self, spec: ToolActionSpec):
        button = QToolButton(self)
        button.setIcon(self._icon_for(spec))
        button.setIconSize(QSize(22, 22))
        button.setToolTip(spec.tip)
        button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        button.setMenu(self._build_legacy_layout_menu(button))
        button.setAutoRaise(True)
        return button

    def _build_view_layout_menu(self, parent):
        menu = QMenu(parent)
        menu.aboutToShow.connect(lambda m=menu: self._populate_view_layout_menu(m))
        self._populate_view_layout_menu(menu)
        return menu

    def _build_layout_memory_menu(self, parent):
        menu = QMenu(parent)
        menu.aboutToShow.connect(lambda m=menu: self._populate_layout_memory_menu(m))
        self._populate_layout_memory_menu(menu)
        return menu

    def _build_legacy_layout_menu(self, parent):
        menu = QMenu(parent)
        menu.aboutToShow.connect(lambda m=menu: self._populate_legacy_layout_menu(m))
        self._populate_legacy_layout_menu(menu)
        return menu

    def _populate_view_layout_menu(self, menu, clear: bool = True):
        if clear:
            menu.clear()
        toolbar = self.parent()
        for mode, label, icon_key in [
            ("single", tr("layout.single"), "layout_single"),
            ("hsplit", tr("layout.hsplit"), "layout_hsplit"),
            ("vsplit", tr("layout.vsplit"), "layout_vsplit"),
            ("grid", tr("layout.grid"), "layout_grid"),
        ]:
            action = QAction(self.icons[icon_key], label, menu)
            action.triggered.connect(lambda checked=False, m=mode: toolbar.signals.workbench_layout_changed.emit(m))
            menu.addAction(action)

    def _populate_layout_memory_menu(self, menu, clear: bool = True):
        if clear:
            menu.clear()
        toolbar = self.parent()
        save_action = QAction(self.icons["layout_memory"], tr("layout.save_current"), menu)
        save_action.triggered.connect(toolbar.signals.save_workbench_layout_requested.emit)
        menu.addAction(save_action)

        apply_menu = menu.addMenu(self.icons["layout_memory"], tr("layout.apply_saved"))
        presets = toolbar.workbench_layout_presets() if hasattr(toolbar, "workbench_layout_presets") else []
        if presets:
            for preset in presets:
                action = QAction(preset.get("name", ""), apply_menu)
                action.triggered.connect(
                    lambda checked=False, preset_id=preset.get("id", ""): toolbar.signals.apply_workbench_layout_preset_requested.emit(preset_id)
                )
                apply_menu.addAction(action)
        else:
            empty = QAction(tr("layout.no_saved"), apply_menu)
            empty.setEnabled(False)
            apply_menu.addAction(empty)

        manage_action = QAction(tr("layout.manage_presets"), menu)
        manage_action.triggered.connect(toolbar.signals.manage_workbench_layout_presets_requested.emit)
        menu.addAction(manage_action)

    def _populate_legacy_layout_menu(self, menu):
        menu.clear()
        self._populate_view_layout_menu(menu, clear=False)
        menu.addSeparator()
        self._populate_layout_memory_menu(menu, clear=False)

    def _build_menu(self):
        menu = QMenu(self)
        for spec in self.group.actions:
            if spec.key == "view_layout":
                submenu = menu.addMenu(self._icon_for(spec), spec.tip)
                submenu.aboutToShow.connect(lambda m=submenu: self._populate_view_layout_menu(m))
                self._populate_view_layout_menu(submenu)
                continue
            if spec.key == "layout_memory":
                submenu = menu.addMenu(self._icon_for(spec), spec.tip)
                submenu.aboutToShow.connect(lambda m=submenu: self._populate_layout_memory_menu(m))
                self._populate_layout_memory_menu(submenu)
                continue
            if spec.key == "workbench_layout":
                submenu = menu.addMenu(self._icon_for(spec), spec.tip)
                submenu.aboutToShow.connect(lambda m=submenu: self._populate_legacy_layout_menu(m))
                self._populate_legacy_layout_menu(submenu)
                continue
            action = QAction(self._icon_for(spec), spec.tip, menu)
            action.triggered.connect(lambda checked=False, s=spec: self._run_action(s))
            menu.addAction(action)
        return menu

    def set_collapsed(self, collapsed: bool):
        self.group.collapsed = bool(collapsed)
        self.title_label.setVisible(not collapsed)
        for button in self.buttons:
            button.setVisible(not collapsed)
        self.menu_button.setVisible(collapsed)

    def enterEvent(self, event):
        if self.group.collapsed:
            self._build_menu().popup(self.mapToGlobal(QPoint(0, self.height())))
        super().enterEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_start_pos = event.position().toPoint()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if self._drag_start_pos is not None:
            delta = event.position().toPoint().x() - self._drag_start_pos.x()
            if abs(delta) >= 24:
                self.order_changed.emit(self.group.group_id, -1 if delta < 0 else 1)
        self._drag_start_pos = None
        super().mouseReleaseEvent(event)


class ToolBar(QToolBar):
    def __init__(self, parent=None, config_manager=None, contribution_registry=None, command_registry=None):
        super().__init__(parent)
        self.signals = ToolBarSignals()
        self.config_manager = config_manager
        self.contribution_registry = contribution_registry
        self.command_registry = command_registry
        self.icon_theme = get_icon_theme_manager()
        self._group_widgets = {}
        self._groups = []
        self._load_icons()
        self._setup_ui()

    def _load_icons(self):
        self.icons = {
            "new_folder": self.icon_theme.icon("new_folder"),
            "copy": self.icon_theme.icon("copy"),
            "paste": self.icon_theme.icon("paste"),
            "cut": self.icon_theme.icon("cut"),
            "delete": self.icon_theme.icon("delete"),
            "rename": self.icon_theme.icon("rename"),
            "refresh": self.icon_theme.icon("refresh"),
            "global_search": self.icon_theme.icon("global_search"),
            "filter": self.icon_theme.icon("filter"),
            "custom_bundle": self.icon_theme.icon("bundle_type_schema"),
            "manage_tags": self.icon_theme.icon("tag_manager_distinct"),
            "edit_tags": self.icon_theme.icon("tag_edit"),
            "edit_bundle": self.icon_theme.icon("bundle_attribute"),
            "open_with_settings": self.icon_theme.icon("open_with_settings"),
            "shortcut_settings": self.icon_theme.icon("shortcut_settings"),
            "graph_map": self.icon_theme.icon("graph_map"),
            "markdown_editor": self.icon_theme.icon("markdown_editor"),
            "project_category": self.icon_theme.icon("project_category"),
            "workbench_layout": self.icon_theme.icon("workbench_layout"),
            "view_layout": self.icon_theme.icon("view_layout"),
            "layout_memory": self.icon_theme.icon("layout_memory"),
            "layout_single": self.icon_theme.icon("layout_single"),
            "layout_hsplit": self.icon_theme.icon("layout_hsplit"),
            "layout_vsplit": self.icon_theme.icon("layout_vsplit"),
            "layout_grid": self.icon_theme.icon("layout_grid"),
            "tag_edit": self.icon_theme.icon("tag_edit"),
            "tag_manager_distinct": self.icon_theme.icon("tag_manager_distinct"),
            "bundle_attribute": self.icon_theme.icon("bundle_attribute"),
            "bundle_type_schema": self.icon_theme.icon("bundle_type_schema"),
            "project_dashboard": self.icon_theme.icon("project_dashboard"),
            "settings_center": self.icon_theme.icon("settings_center"),
            "about": self.icon_theme.icon("about"),
            "task_queue": self.icon_theme.icon("task_queue"),
        }
        if self.icons["task_queue"].isNull():
            self.icons["task_queue"] = self.icons["refresh"]

    def _config_get(self, key, default):
        return self.config_manager.get(key, default) if self.config_manager is not None else default

    def _config_set(self, key, value):
        if self.config_manager is not None:
            self.config_manager.set(key, value)

    def workbench_layout_presets(self):
        return WorkbenchLayoutPresetService(self.config_manager).list_presets()

    def _setup_ui(self):
        self.setMovable(True)
        self.setFloatable(False)
        self.setIconSize(QSize(22, 22))
        self._groups = self._build_groups()
        self._apply_saved_order()
        self._render_groups()

    def retranslate_ui(self):
        self._groups = self._build_groups()
        self._apply_saved_order()
        self._render_groups()

    def reload_icons(self):
        self._load_icons()
        self._render_groups()

    def _icon_for(self, spec: ToolActionSpec):
        key = spec.icon_key or spec.key
        if key not in self.icons:
            self.icons[key] = self.icon_theme.icon(key)
        return self.icons.get(key, QIcon())

    def _run_action(self, spec: ToolActionSpec):
        if spec.command_id and self.command_registry is not None:
            try:
                self.command_registry.execute(spec.command_id)
                return
            except Exception:
                return
        if spec.callback is not None:
            spec.callback()

    def _build_groups(self):
        contributed = self._build_contributed_groups()
        if contributed:
            return contributed
        return [
            ToolGroup("view", tr("toolbar.group.view"), [
                ToolActionSpec("refresh", tr("common.refresh"), self.signals.refresh.emit),
                ToolActionSpec("view_layout", tr("toolbar.view_layout"), None),
                ToolActionSpec("layout_memory", tr("toolbar.layout_memory"), None),
            ], priority=30),
            ToolGroup("file_tasks", tr("toolbar.group.file_tasks"), [
                ToolActionSpec("task_queue", tr("toolbar.task_queue"), self.signals.task_queue_requested.emit),
            ], priority=35),
            ToolGroup("search", tr("toolbar.group.search"), [
                ToolActionSpec("global_search", tr("toolbar.global_search"), self.signals.global_search.emit),
                ToolActionSpec("filter", tr("toolbar.filter"), self.signals.filter.emit),
            ], priority=40),
            ToolGroup("semantic", tr("toolbar.group.semantic"), [
                ToolActionSpec("edit_tags", tr("toolbar.edit_tags"), self.signals.edit_tags.emit, icon_key="tag_edit"),
                ToolActionSpec("edit_bundle", tr("toolbar.edit_bundle"), self.signals.edit_bundle.emit, icon_key="bundle_attribute"),
                ToolActionSpec("custom_bundle", tr("toolbar.custom_bundle"), self.signals.custom_bundle.emit, icon_key="bundle_type_schema"),
                ToolActionSpec("manage_tags", tr("toolbar.manage_tags"), self.signals.manage_tags.emit, icon_key="tag_manager_distinct"),
            ], priority=50),
            ToolGroup("project", tr("toolbar.group.project"), [
                ToolActionSpec("project_dashboard", tr("toolbar.project_dashboard"), self.signals.project_dashboard.emit),
                ToolActionSpec("project_category", tr("toolbar.project_category"), self.signals.project_category_manager.emit),
            ], priority=60),
            ToolGroup("extensions", tr("toolbar.group.extensions"), [
                ToolActionSpec("graph_map", tr("toolbar.graph_map"), self.signals.graph_map.emit),
                ToolActionSpec("markdown_editor", tr("toolbar.markdown_editor"), self.signals.markdown_editor.emit),
            ], priority=65),
            ToolGroup("settings", tr("toolbar.group.settings"), [
                ToolActionSpec("open_with_settings", tr("toolbar.open_with_settings"), self.signals.open_with_settings.emit),
                ToolActionSpec("shortcut_settings", tr("toolbar.shortcut_settings"), self.signals.shortcut_settings.emit),
                ToolActionSpec("settings_center", tr("toolbar.settings_center"), self.signals.settings_center.emit),
                ToolActionSpec("about", tr("about.title"), self.signals.about.emit),
            ], priority=70),
        ]

    def _build_contributed_groups(self):
        if self.contribution_registry is None:
            return []
        group_rows = self.contribution_registry.list("toolbar.group")
        action_rows = self.contribution_registry.list("toolbar.action")
        if not group_rows:
            return []
        groups_by_id = {}
        for row in group_rows:
            group_id = str(row.get("group_id") or row.get("id") or "").strip()
            if not group_id or group_id in groups_by_id:
                continue
            title_key = row.get("title_key") or ""
            title = tr(title_key) if title_key else str(row.get("title") or group_id)
            groups_by_id[group_id] = ToolGroup(
                group_id,
                title,
                [],
                priority=int(row.get("priority", row.get("order", 0)) or 0),
            )
        sorted_actions = sorted(action_rows, key=lambda item: (str(item.get("group_id", "")), int(item.get("order", 0) or 0)))
        for row in sorted_actions:
            group_id = str(row.get("group_id") or "").strip()
            group = groups_by_id.get(group_id)
            if group is None:
                continue
            key = str(row.get("key") or row.get("id") or row.get("command_id") or "").strip()
            if not key:
                continue
            title_key = row.get("title_key") or ""
            tip = tr(title_key) if title_key else str(row.get("title") or key)
            group.actions.append(
                ToolActionSpec(
                    key=key,
                    tip=tip,
                    callback=None,
                    command_id=str(row.get("command_id") or "").strip(),
                    icon_key=str(row.get("icon") or key).strip(),
                )
            )
        return sorted(groups_by_id.values(), key=lambda group: group.priority)

    def _apply_saved_order(self):
        order = self._config_get("toolbar_group_order", []) or []
        collapsed = set(self._config_get("toolbar_group_collapsed", []) or [])
        group_by_id = {group.group_id: group for group in self._groups}
        ordered = [group_by_id[group_id] for group_id in order if group_id in group_by_id]
        ordered.extend(group for group in self._groups if group.group_id not in order)
        self._groups = ordered
        for group in self._groups:
            group.collapsed = group.group_id in collapsed

    def _render_groups(self):
        self.clear()
        self._group_widgets = {}
        for group in self._groups:
            for spec in group.actions:
                key = spec.icon_key or spec.key
                if key not in self.icons:
                    self.icons[key] = self.icon_theme.icon(key)
            widget = ToolGroupWidget(group, self.icons, self)
            widget.order_changed.connect(self._move_group)
            self._group_widgets[group.group_id] = widget
            self.addWidget(widget)
        spacer = QWidget(self)
        spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.addWidget(spacer)
        self._auto_collapse()

    def _move_group(self, group_id: str, delta: int):
        index = next((idx for idx, group in enumerate(self._groups) if group.group_id == group_id), -1)
        if index < 0:
            return
        new_index = max(0, min(len(self._groups) - 1, index + delta))
        if new_index == index:
            return
        group = self._groups.pop(index)
        self._groups.insert(new_index, group)
        self._config_set("toolbar_group_order", [item.group_id for item in self._groups])
        self._render_groups()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._auto_collapse()

    def _auto_collapse(self):
        width = max(1, self.width())
        threshold = 860
        very_small = 680
        collapsed_ids = set(self._config_get("toolbar_group_collapsed", []) or [])
        for group in self._groups:
            auto = width < threshold and group.priority >= 50
            auto = auto or (width < very_small and group.priority >= 30)
            collapsed = group.group_id in collapsed_ids or auto
            widget = self._group_widgets.get(group.group_id)
            if widget is not None:
                widget.set_collapsed(collapsed)
