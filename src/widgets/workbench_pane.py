
import os
import html
import shutil
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QThread, Signal, QEvent, QPoint
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QFrame, QStackedWidget, QComboBox,
    QSizePolicy, QTabWidget, QPlainTextEdit, QToolButton, QPushButton, QTextBrowser, QMenu, QLineEdit,
    QApplication, QColorDialog, QMessageBox, QInputDialog,
)
from PySide6.QtGui import QIcon, QAction, QActionGroup, QColor, QShortcut

import sys
sys.path.insert(0, str(Path(__file__).parent.parent))
from widgets.file_manager_widget import FileManagerWidget, normalize_explorer_view_mode
from widgets.resource_tab_filter_dialog import ResourceTabFilterDialog
from widgets.wrapping_tab_bar import WrappingTabBar
from models.resource_tab_state import ResourceTabDragPayload, ResourceTabState, clean_color, normalize_filter_config
from services.resource_service import ResourceService
from services.async_file_enumerator import enumerate_directory
from services.shortcut_registry import ShortcutRegistry
from utils.i18n import tr
from utils.icon_theme import get_icon_theme_manager
from utils.special_paths import (
    THIS_PC_PATH,
    is_this_pc_path,
    is_windows_drive_root,
    normalize_nav_path,
    tab_title_for_path,
)

SCROLLBAR_QSS = """
QScrollBar:vertical { width: 8px; background: transparent; margin: 2px 0; }
QScrollBar::handle:vertical { background: #c4cbd6; border-radius: 4px; min-height: 22px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }
QScrollBar:horizontal { height: 8px; background: transparent; margin: 0 2px; }
QScrollBar::handle:horizontal { background: #c4cbd6; border-radius: 4px; min-width: 22px; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0px; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QTabBar::tab { padding: 2px 8px; min-height: 18px; }
QTabBar::tab:selected { background: #93c5fd; color: #0f172a; border: 1px solid #1d4ed8; font-weight: 600; }
"""


class ResourceLoadWorker(QObject):
    finished = Signal(int, object, str, str, float)

    def __init__(self, generation: int, path: str, include_hidden: bool, resource_service):
        super().__init__()
        self.generation = generation
        self.path = path
        self.include_hidden = include_hidden
        self.resource_service = resource_service

    def run(self):
        import time
        started = time.perf_counter()
        try:
            files = self.resource_service.list_resources(self.path, include_hidden=self.include_hidden)
            self.finished.emit(self.generation, files, self.path, "", (time.perf_counter() - started) * 1000)
        except Exception as exc:
            self.finished.emit(self.generation, [], self.path, str(exc), (time.perf_counter() - started) * 1000)


class TextEditorPage(QWidget):
    content_saved = Signal(str)

    def __init__(self, file_path: str, parent=None):
        super().__init__(parent)
        self.file_path = os.path.abspath(file_path)
        self._dirty = False
        self._setup_ui()
        self._load_text()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(2, 2, 2, 2)
        layout.setSpacing(4)

        top_row = QHBoxLayout()
        top_row.addStretch(1)
        self.save_button = QPushButton(tr("common.save"))
        self.save_button.setMaximumWidth(64)
        self.save_button.clicked.connect(self.save)
        top_row.addWidget(self.save_button)
        layout.addLayout(top_row)

        self.tab_widget = QTabWidget()
        self.editor = QPlainTextEdit()
        self.editor.setStyleSheet(SCROLLBAR_QSS)
        self.editor.textChanged.connect(self._on_text_changed)
        self.preview = QTextBrowser()
        self.preview.setStyleSheet(SCROLLBAR_QSS)
        self.tab_widget.addTab(self.editor, tr("common.edit"))
        self.tab_widget.addTab(self.preview, tr("common.preview"))
        layout.addWidget(self.tab_widget, 1)

    def retranslate_ui(self):
        self.save_button.setText(tr("common.save"))
        self.tab_widget.setTabText(0, tr("common.edit"))
        self.tab_widget.setTabText(1, tr("common.preview"))

    def _load_text(self):
        text = ""
        for encoding in ("utf-8", "utf-8-sig", "gbk", "gb18030"):
            try:
                text = Path(self.file_path).read_text(encoding=encoding)
                break
            except Exception:
                continue
        if not text:
            try:
                text = Path(self.file_path).read_bytes().decode("utf-8", errors="ignore")
            except Exception:
                text = ""
        self.editor.setPlainText(text)
        self._dirty = False
        self._refresh_preview()

    def _refresh_preview(self):
        text = self.editor.toPlainText()
        ext = Path(self.file_path).suffix.lower()
        if ext in {".md", ".markdown"}:
            try:
                import markdown
                html_text = markdown.markdown(text, extensions=["tables", "fenced_code"])
            except Exception:
                html_text = "<pre>" + html.escape(text) + "</pre>"
        else:
            html_text = "<pre>" + html.escape(text) + "</pre>"
        self.preview.setHtml(html_text)

    def _on_text_changed(self):
        self._dirty = True
        self._refresh_preview()

    def save(self):
        try:
            Path(self.file_path).write_text(self.editor.toPlainText(), encoding="utf-8")
            self._dirty = False
            self.content_saved.emit(self.file_path)
        except Exception:
            pass

    def is_dirty(self):
        return self._dirty


class BreadcrumbPathWidget(QWidget):
    path_selected = Signal(str)
    returnPressed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._path = ""
        self._max_visible_segments = 4
        self._menu_cache = {}
        self._stack = QStackedWidget(self)
        self._crumb_page = QWidget()
        self._crumb_layout = QHBoxLayout(self._crumb_page)
        self._crumb_layout.setContentsMargins(4, 0, 4, 0)
        self._crumb_layout.setSpacing(2)
        self._edit = QLineEdit()
        self._edit.setClearButtonEnabled(True)
        self._edit.setPlaceholderText(tr("workbench.path_placeholder"))
        self._edit.returnPressed.connect(self.returnPressed.emit)
        self._stack.addWidget(self._crumb_page)
        self._stack.addWidget(self._edit)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._stack)
        self.setToolTip(tr("workbench.path_tip"))
        self.setStyleSheet(
            "QToolButton { padding: 4px 6px; border: 1px solid transparent; border-radius: 3px; color: #0f2f57; }"
            "QToolButton:hover { background: #d7eaff; border-color: #92bee9; }"
            "QLabel { color: #53708f; }"
            "QLineEdit { padding: 4px 8px; border: 1px solid #b9c2d0; border-radius: 3px; background: #ffffff; }"
        )
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

    def mouseDoubleClickEvent(self, event):
        self.focus_edit()
        super().mouseDoubleClickEvent(event)

    def set_path(self, path: str):
        if is_this_pc_path(path):
            self._path = THIS_PC_PATH
            self._edit.setText(tr("workbench.this_pc"))
        else:
            self._path = os.path.abspath(path) if path else ""
            self._edit.setText(self._path)
        self._rebuild_crumbs()
        self._stack.setCurrentWidget(self._crumb_page)

    def text(self) -> str:
        return self._edit.text()

    def focus_edit(self):
        if is_this_pc_path(self._path):
            self._edit.setText("此电脑")
        else:
            self._edit.setText(self._path)
        self._stack.setCurrentWidget(self._edit)
        self._edit.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self._edit.selectAll()

    def _clear_crumbs(self):
        while self._crumb_layout.count():
            item = self._crumb_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    def _add_segment(self, label: str, path: str):
        button = QToolButton(self._crumb_page)
        button.setText(label if len(label) <= 18 else label[:15] + "...")
        button.setAutoRaise(True)
        button.setToolTip(path)
        button.setMaximumWidth(170)
        menu = QMenu(button)
        menu.aboutToShow.connect(lambda p=path, m=menu: self._populate_child_menu(p, m))
        button.setMenu(menu)
        # InstantPopup 会吞掉 clicked，路径段无法跳转；主区域跳转、箭头打开子文件夹菜单。
        button.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        button.clicked.connect(lambda _checked=False, p=path: self.path_selected.emit(p))
        self._crumb_layout.addWidget(button)

    def _populate_child_menu(self, path: str, menu: QMenu):
        menu.clear()
        if is_this_pc_path(path):
            menu.addAction(tr("workbench.this_pc")).setEnabled(False)
            return
        if path in self._menu_cache:
            self._fill_child_menu(menu, self._menu_cache[path])
            return
        # 在主线程同步枚举，避免 finished→lambda 在工作线程执行导致菜单无法刷新。
        entries, _complete, _elapsed = enumerate_directory(
            path,
            include_hidden=False,
            dirs_only=True,
            max_entries=200,
            timeout_ms=2500,
        )
        rows = [(entry.name, entry.path) for entry in entries]
        self._menu_cache[path] = list(rows)
        self._fill_child_menu(menu, rows)

    def _fill_child_menu(self, menu: QMenu, rows):
        menu.clear()
        for name, child_path in rows:
            action = menu.addAction(name)
            action.triggered.connect(lambda _checked=False, p=child_path: self.path_selected.emit(p))
        if not rows:
            menu.addAction(tr("workbench.no_subfolders")).setEnabled(False)

    def retranslate_ui(self):
        self._edit.setPlaceholderText(tr("workbench.path_placeholder"))
        self.setToolTip(tr("workbench.path_tip"))
        self._rebuild_crumbs()

    def stop_background_loads(self):
        """保留接口；子文件夹菜单在主线程同步填充，无后台线程。"""
        pass

    def _rebuild_crumbs(self):
        self._clear_crumbs()
        if not self._path:
            self._crumb_layout.addStretch(1)
            return
        if is_this_pc_path(self._path):
            self._add_segment("此电脑", THIS_PC_PATH)
            self._crumb_layout.addStretch(1)
            return
        path = os.path.abspath(self._path)
        drive, rest = os.path.splitdrive(path)
        root = (drive + os.sep) if drive else os.sep
        segments = [(root, root)]
        current = root
        for part in [p for p in rest.strip(os.sep).split(os.sep) if p]:
            sep = "" if current.endswith(os.sep) else os.sep
            current = current + sep + part
            segments.append((part, current))
        visible = segments
        hidden = []
        if len(segments) > self._max_visible_segments:
            hidden = segments[1:len(segments) - (self._max_visible_segments - 1)]
            visible = [segments[0], ("...", "")] + segments[-(self._max_visible_segments - 1):]
        for index, (label, segment_path) in enumerate(visible):
            if index:
                self._crumb_layout.addWidget(QLabel(">"))
            if label == "...":
                button = QToolButton(self._crumb_page)
                button.setText("...")
                button.setAutoRaise(True)
                menu = QMenu(button)
                for hidden_label, hidden_path in hidden:
                    action = menu.addAction(hidden_label)
                    action.triggered.connect(lambda _checked=False, p=hidden_path: self.path_selected.emit(p))
                button.setMenu(menu)
                button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
                self._crumb_layout.addWidget(button)
            else:
                self._add_segment(label, segment_path)
        self._crumb_layout.addStretch(1)


class WorkbenchPane(QFrame):
    activated = Signal(str)
    selection_changed = Signal(str)
    path_changed = Signal(str)
    context_menu_action = Signal(str, str)
    file_drop_requested = Signal(list, str, str)
    file_drop_with_meta = Signal(list, str, str, list)
    file_count_changed = Signal(int)
    content_open_requested = Signal(str, str)
    keyboard_file_operation = Signal(str)
    inline_rename_requested = Signal(str, str)
    auto_organize_requested = Signal(str)
    # 选择摘要：(已选项数, 已选总字节, 当前可见项数)
    selection_summary_changed = Signal(int, int, int)

    def __init__(
        self,
        pane_id: str,
        metadata_service=None,
        parent=None,
        opener_provider=None,
        open_with_icon_resolver=None,
        metrics=None,
        config_manager=None,
        clipboard_manager=None,
    ):
        super().__init__(parent)
        self.pane_id = pane_id
        self.metadata_service = metadata_service
        self.opener_provider = opener_provider
        self.open_with_icon_resolver = open_with_icon_resolver
        self.metrics = metrics
        self.config_manager = config_manager
        self.clipboard_manager = clipboard_manager
        self.resource_service = ResourceService(
            metadata_service,
            favorite_paths_getter=self._favorite_project_paths_list,
            config_manager=config_manager,
        )
        self.workspace_root = ""
        self.current_path = ""
        self.selected_path = ""
        self._show_hidden = False
        self._filter_text = ""
        self._view_mode = self._default_resource_view_mode()
        self._active = False
        self._load_generation = 0
        self._load_threads = []
        self._load_workers = []
        self._pending_load_widgets = {}
        self._resource_filter_dialogs = {}
        self._pane_shortcuts = []
        self._setup_ui()
        self._setup_connections()
        self.set_active(False)

    def _favorite_project_paths_list(self):
        if not self.config_manager:
            return []
        raw = self.config_manager.get("favorite_project_paths", []) or []
        return [os.path.abspath(p) for p in raw if p and os.path.isdir(p)]

    def _default_resource_view_mode(self) -> str:
        if self.config_manager is None:
            return "detail"
        try:
            return normalize_explorer_view_mode(self.config_manager.get("view_mode", "detail"))
        except Exception:
            return "detail"

    def _save_default_resource_view_mode(self, mode: str) -> str:
        mode = normalize_explorer_view_mode(mode)
        if self.config_manager is not None:
            try:
                self.config_manager.set("view_mode", mode)
            except Exception:
                pass
        return mode

    def _setup_ui(self):
        self._load_navigation_icons()

        self.setObjectName(f"pane_{self.pane_id}")
        self.setAcceptDrops(True)
        self.setFrameShape(QFrame.StyledPanel)
        self.setFrameShadow(QFrame.Plain)
        self.setLineWidth(1)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(3)

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(4)

        self.title_label = QLabel(tr("workbench.panel_title", pane_id=self.pane_id))
        self.title_label.setStyleSheet("font-weight: 600;")
        header.addWidget(self.title_label)

        self.mode_label = QLabel(tr("workbench.resource_browse"))
        self.mode_label.setStyleSheet("color: #303846;")
        header.addWidget(self.mode_label)

        self.view_button = QToolButton()
        self.view_button.setIcon(self._view_icon)
        self.view_button.setToolTip(tr("workbench.view_menu_tip"))
        self.view_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self._build_view_menu()
        header.addWidget(self.view_button)

        self.back_button = QToolButton()
        self.back_button.setIcon(self._back_icon)
        self.back_button.setToolTip(tr("workbench.back"))
        self.forward_button = QToolButton()
        self.forward_button.setIcon(self._forward_icon)
        self.forward_button.setToolTip(tr("workbench.forward"))
        self.up_button = QToolButton()
        self.up_button.setIcon(self._up_icon)
        self.up_button.setToolTip(tr("workbench.up"))
        for btn in (self.back_button, self.forward_button, self.up_button):
            btn.setAutoRaise(True)
            header.addWidget(btn)
        for widget in (self.title_label, self.mode_label, self.view_button, self.back_button, self.forward_button, self.up_button):
            widget.setVisible(False)

        header.addStretch(1)
        layout.addLayout(header)

        self.path_bar = QFrame(self)
        self.path_bar.setObjectName("pathBar")
        path_row = QHBoxLayout(self.path_bar)
        path_row.setContentsMargins(6, 4, 6, 4)
        path_row.setSpacing(4)
        self.path_back_button = QToolButton()
        self.path_back_button.setIcon(self._back_icon)
        self.path_back_button.setToolTip(tr("workbench.back"))
        self.path_forward_button = QToolButton()
        self.path_forward_button.setIcon(self._forward_icon)
        self.path_forward_button.setToolTip(tr("workbench.forward"))
        self.path_up_button = QToolButton()
        self.path_up_button.setIcon(self._up_icon)
        self.path_up_button.setToolTip(tr("workbench.up"))
        for btn in (
            self.path_back_button,
            self.path_forward_button,
            self.path_up_button,
        ):
            btn.setAutoRaise(True)
            path_row.addWidget(btn)
        self.path_edit = BreadcrumbPathWidget(self)
        path_row.addWidget(self.path_edit, 1)
        self.breadcrumb_label = self.path_edit
        self.disk_status_label = QLabel("")
        self.disk_status_label.setStyleSheet("color: #4b5563;")
        self.disk_status_label.setVisible(False)
        layout.addWidget(self.path_bar)

        self.stack = QStackedWidget()
        layout.addWidget(self.stack, 1)

        # resource page
        self.resource_page = QWidget()
        resource_layout = QVBoxLayout(self.resource_page)
        resource_layout.setContentsMargins(0, 0, 0, 0)
        resource_layout.setSpacing(2)
        self.resource_tabs = QTabWidget()
        tab_width = 128
        try:
            if self.config_manager is not None:
                tab_width = int(self.config_manager.get("resource_tab_width", 128) or 128)
        except Exception:
            tab_width = 128
        self.resource_tabs.setTabBar(WrappingTabBar(self.resource_tabs, tab_width=tab_width))
        self.resource_tabs.setTabsClosable(True)
        # 多行 tab 布局下系统自带 setMovable 会与我们的拖动排序冲突，故关闭
        self.resource_tabs.setMovable(False)
        self.resource_tabs.setUsesScrollButtons(False)
        self.resource_tabs.setElideMode(Qt.TextElideMode.ElideMiddle)
        self.resource_tabs.tabCloseRequested.connect(self._on_resource_tab_close_requested)
        self.resource_tabs.currentChanged.connect(lambda _idx: self._on_resource_tab_changed())
        res_tab_bar = self.resource_tabs.tabBar()
        density = "standard"
        try:
            if self.config_manager is not None:
                density = self.config_manager.get("resource_density", "standard") or "standard"
        except Exception:
            density = "standard"
        if hasattr(res_tab_bar, "set_density"):
            res_tab_bar.set_density(density)
        if hasattr(res_tab_bar, "set_tab_drag_exporter"):
            res_tab_bar.set_tab_drag_exporter(self._resource_tab_drag_payload)
        if hasattr(res_tab_bar, "tabPayloadDropped"):
            res_tab_bar.tabPayloadDropped.connect(self._on_resource_tab_payload_dropped)
        if hasattr(res_tab_bar, "set_group_provider"):
            res_tab_bar.set_group_provider(self._group_meta_for_tab_index)
        if hasattr(res_tab_bar, "groupHeaderClicked"):
            res_tab_bar.groupHeaderClicked.connect(self._toggle_group_collapsed_by_id)
        if hasattr(res_tab_bar, "groupHeaderContextMenuRequested"):
            res_tab_bar.groupHeaderContextMenuRequested.connect(self._show_group_header_menu)
        if hasattr(res_tab_bar, "tabDroppedToGroup"):
            res_tab_bar.tabDroppedToGroup.connect(self._on_tab_dropped_to_group)
        if hasattr(res_tab_bar, "tabDraggedOutOfGroup"):
            res_tab_bar.tabDraggedOutOfGroup.connect(self._on_tab_dragged_out_of_group)
        if hasattr(res_tab_bar, "externalTabMoveCompleted"):
            res_tab_bar.externalTabMoveCompleted.connect(self._on_resource_tab_external_move_completed)
        res_tab_bar.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        res_tab_bar.customContextMenuRequested.connect(self._on_resource_tab_bar_context_menu)
        resource_layout.addWidget(self.resource_tabs)
        self.stack.addWidget(self.resource_page)

        # preview page
        self.preview_page = QWidget()
        preview_layout = QVBoxLayout(self.preview_page)
        preview_layout.setContentsMargins(0, 0, 0, 0)
        preview_layout.setSpacing(2)
        self.preview_tabs = QTabWidget()
        self.preview_tabs.setTabsClosable(True)
        self.preview_tabs.tabCloseRequested.connect(self._on_preview_tab_close_requested)
        self.preview_placeholder = QLabel(tr("workbench.preview_placeholder"))
        self.preview_placeholder.setAlignment(Qt.AlignCenter)
        self.preview_tabs.addTab(self.preview_placeholder, tr("common.preview"))
        preview_layout.addWidget(self.preview_tabs)
        self.stack.addWidget(self.preview_page)

        self.placeholder_widget = QLabel(tr("workbench.placeholder"))
        self.placeholder_widget.setAlignment(Qt.AlignCenter)
        self.placeholder_widget.setStyleSheet("color: #666;")
        self.stack.addWidget(self.placeholder_widget)

        self._resource_tabs_meta = {}
        self._create_resource_tab("", title=tr("workbench.resource_tab"))
        self._set_mode("resource")
        self._apply_style()

        for widget in [self, self.stack, self.resource_page, self.preview_page, self.placeholder_widget,
                       self.resource_tabs.tabBar(), self.preview_tabs.tabBar()]:
            widget.installEventFilter(self)

    def _build_view_menu(self):
        menu = QMenu(self.view_button)
        for mode, label in [
            ("xlarge_icons", tr("view_mode.xlarge_icons")),
            ("large_icons", tr("view_mode.large_icons")),
            ("medium_icons", tr("view_mode.medium_icons")),
            ("small_icons", tr("view_mode.small_icons")),
            ("list", tr("view_mode.list")),
            ("detail", tr("view_mode.detail")),
            ("tiles", tr("view_mode.tiles")),
            ("content", tr("view_mode.content")),
        ]:
            action = QAction(label, menu)
            action.triggered.connect(lambda checked=False, m=mode: self.set_view_mode(m))
            menu.addAction(action)
        self.view_button.setMenu(menu)

    def _load_navigation_icons(self):
        theme = get_icon_theme_manager()
        self._back_icon = theme.icon("back")
        self._forward_icon = theme.icon("forward")
        self._up_icon = theme.icon("up")
        self._view_icon = theme.icon("view_mode")

    def reload_icons(self):
        self._load_navigation_icons()
        for button, icon in (
            (self.view_button, self._view_icon),
            (self.back_button, self._back_icon),
            (self.forward_button, self._forward_icon),
            (self.up_button, self._up_icon),
            (self.path_back_button, self._back_icon),
            (self.path_forward_button, self._forward_icon),
            (self.path_up_button, self._up_icon),
        ):
            button.setIcon(icon)

    def retranslate_ui(self):
        self.title_label.setText(tr("workbench.panel_title", pane_id=self.pane_id))
        self.mode_label.setText(tr("workbench.resource_browse"))
        self.view_button.setToolTip(tr("workbench.view_menu_tip"))
        self._build_view_menu()
        self.back_button.setToolTip(tr("workbench.back"))
        self.forward_button.setToolTip(tr("workbench.forward"))
        self.up_button.setToolTip(tr("workbench.up"))
        self.path_back_button.setToolTip(tr("workbench.back"))
        self.path_forward_button.setToolTip(tr("workbench.forward"))
        self.path_up_button.setToolTip(tr("workbench.up"))
        if hasattr(self.path_edit, "retranslate_ui"):
            self.path_edit.retranslate_ui()
        self.preview_placeholder.setText(tr("workbench.preview_placeholder"))
        self.preview_tabs.setTabText(0, tr("common.preview"))
        self.placeholder_widget.setText(tr("workbench.placeholder"))

    def eventFilter(self, watched, event):
        if event.type() == QEvent.MouseButtonPress:
            self.activate()
        return super().eventFilter(watched, event)

    def _setup_connections(self):
        self.back_button.clicked.connect(self.navigate_back)
        self.forward_button.clicked.connect(self.navigate_forward)
        self.up_button.clicked.connect(self.navigate_up)
        self.path_back_button.clicked.connect(self.navigate_back)
        self.path_forward_button.clicked.connect(self.navigate_forward)
        self.path_up_button.clicked.connect(self.navigate_up)
        self.path_edit.returnPressed.connect(self._navigate_from_path_edit)
        self.path_edit.path_selected.connect(self.load_path)
        self.rebuild_shortcuts()

    def rebuild_shortcuts(self):
        for shortcut in getattr(self, "_pane_shortcuts", []) or []:
            shortcut.deleteLater()
        self._pane_shortcuts = []
        registry = ShortcutRegistry(self.config_manager)

        def add(action_id: str, handler):
            sequence = registry.key_sequence(action_id)
            if sequence.isEmpty():
                return
            self._pane_shortcuts.append(QShortcut(sequence, self, activated=handler))

        add("nav.focus_path", self.path_edit.focus_edit)
        add("tab.toggle_pin", self._shortcut_toggle_pin_tab)

    def _apply_style(self):
        border = "2px solid #4C89FF" if self._active else "1px solid #C9CDD4"
        self.setStyleSheet(
            f"QFrame#{self.objectName()} {{ border: {border}; border-radius: 4px; background: #ffffff; }}"
            "QFrame#pathBar { background: #e8f3ff; border: 1px solid #a9cbed; border-radius: 4px; }"
            "QTabWidget::pane { border: 1px solid #d8dee8; top: -1px; }"
            "QTabBar::tab { padding: 3px 10px; min-height: 20px; background: #f6f8fb; border: 1px solid #d8dee8; border-bottom: none; }"
            "QTabBar::tab:selected { background: #93c5fd; color: #0f172a; border: 1px solid #1d4ed8; border-bottom: none; border-top: 3px solid #1e40af; font-weight: 600; }"
            "QToolButton { border: 1px solid transparent; padding: 3px; border-radius: 3px; }"
            "QToolButton:hover { background: #edf4ff; border-color: #b7cdf5; }"
            "QFrame#pathBar QToolButton { color: #0f2f57; background: #f7fbff; border-color: #c7ddf2; }"
            "QFrame#pathBar QToolButton:hover { background: #d7eaff; border-color: #92bee9; }"
            f"{SCROLLBAR_QSS}"
        )

    def mousePressEvent(self, event):
        self.activate()
        super().mousePressEvent(event)

    def dragEnterEvent(self, event):
        text = event.mimeData().text().strip() if event.mimeData().hasText() else ""
        if text and os.path.exists(text):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event):
        text = event.mimeData().text().strip() if event.mimeData().hasText() else ""
        if not text or not os.path.exists(text):
            event.ignore()
            return
        self.activate()
        if os.path.isdir(text):
            if self.get_mode() == "resource":
                self.load_path(text)
            else:
                self._open_resource_tab(text, select=True)
        else:
            parent = os.path.dirname(text)
            if self.get_mode() == "preview":
                self.open_content_file(text)
            else:
                if parent and os.path.isdir(parent):
                    self.load_path(parent)
                    self.select_path(text)
                    if Path(text).suffix.lower() in {".md", ".markdown", ".txt"}:
                        self.content_open_requested.emit(text, self.pane_id)
        event.acceptProposedAction()

    def activate(self):
        self.activated.emit(self.pane_id)

    def set_active(self, active: bool):
        self._active = bool(active)
        self._apply_style()

    def _current_resource_widget(self):
        widget = self.resource_tabs.currentWidget()
        return widget if self._is_resource_widget(widget) else None

    def get_current_resource_widget(self):
        return self._current_resource_widget()

    def _is_resource_widget(self, widget):
        return isinstance(widget, FileManagerWidget)

    def sort_active_resource_by_column(self, column: int):
        w = self._current_resource_widget()
        if w is None:
            return
        col = int(column)
        # 名称默认 A→Z；日期列（修改/创建/访问）默认较新在上，与 Explorer 一致
        order = (
            Qt.SortOrder.DescendingOrder
            if col in (1, 4, 5)
            else Qt.SortOrder.AscendingOrder
        )
        w.table_view.sortByColumn(col, order)
        self._resource_meta(w)["sort_state"] = w.get_sort_state() if hasattr(w, "get_sort_state") else {
            "column": col,
            "order": "desc" if order == Qt.SortOrder.DescendingOrder else "asc",
        }

    def _resource_meta(self, widget):
        if widget not in self._resource_tabs_meta:
            self._resource_tabs_meta[widget] = {
                "path": "",
                "history": [],
                "history_index": -1,
                "loaded": False,
                "view_mode": self._view_mode,
                "filter_text": "",
                "filter_config": normalize_filter_config({}),
                "pinned": False,
                "sort_state": {"column": 0, "order": "asc"},
                "group_state": {"key": "", "order": "asc", "collapsed": []},
                "column_preset_id": "general",
                "column_overrides": {},
                "tab_bg_color": "",
                "tab_fg_color": "",
                "group_id": "",
                "group_name": "",
                "group_bg_color": "",
                "group_fg_color": "",
                "group_header_pinned": False,
                "stale": False,
            }
        return self._resource_tabs_meta[widget]

    def _resource_tab_state_for_widget(self, widget) -> ResourceTabState:
        meta = self._resource_meta(widget)
        filter_config = widget.get_filter_config() if hasattr(widget, "get_filter_config") else meta.get("filter_config", {})
        filter_config = normalize_filter_config(filter_config, meta.get("filter_text", ""))
        settings = {
            "view_mode": getattr(widget, "current_view_mode", meta.get("view_mode", "detail")) or "detail",
            "filter_text": filter_config.get("name", ""),
            "filter_config": filter_config,
            "pinned": bool(meta.get("pinned")),
            "sort_state": widget.get_sort_state()
            if hasattr(widget, "get_sort_state")
            else meta.get("sort_state", {"column": 0, "order": "asc"}),
            "group_state": widget.get_group_state()
            if hasattr(widget, "get_group_state")
            else meta.get("group_state", {"key": "", "order": "asc", "collapsed": []}),
            "column_preset_id": (widget.get_column_state() or {}).get("preset_id", "general")
            if hasattr(widget, "get_column_state")
            else meta.get("column_preset_id", "general"),
            "column_overrides": (widget.get_column_state() or {}).get("overrides", {})
            if hasattr(widget, "get_column_state")
            else meta.get("column_overrides", {}),
            "tab_bg_color": meta.get("tab_bg_color", ""),
            "tab_fg_color": meta.get("tab_fg_color", ""),
            "group_id": meta.get("group_id", ""),
            "group_name": meta.get("group_name", ""),
            "group_bg_color": meta.get("group_bg_color", ""),
            "group_fg_color": meta.get("group_fg_color", ""),
            "group_header_pinned": bool(meta.get("group_header_pinned")),
        }
        return ResourceTabState.from_parts(meta.get("path", ""), settings)

    def _resource_tab_drag_payload(self, index: int) -> dict:
        widget = self.resource_tabs.widget(index)
        if not self._is_resource_widget(widget):
            return {}
        payload = ResourceTabDragPayload(
            schema_version=1,
            source_pane_id=self.pane_id,
            source_tab_index=index,
            tab_state=self._resource_tab_state_for_widget(widget),
            can_move=self.resource_tabs.count() > 1,
        )
        return payload.to_dict()

    def _apply_resource_tab_state(self, widget, state) -> None:
        if not self._is_resource_widget(widget):
            return
        if not isinstance(state, ResourceTabState):
            state = ResourceTabState.from_dict(state or {})
        meta = self._resource_meta(widget)
        if state.path:
            meta["path"] = normalize_nav_path(state.path)
            meta["history"] = [meta["path"]]
            meta["history_index"] = 0
            widget.set_current_dir(meta["path"])
        view_mode = normalize_explorer_view_mode(state.view_mode)
        meta["view_mode"] = view_mode
        widget.set_view_mode(view_mode)
        meta["filter_config"] = normalize_filter_config(state.filter_config, state.filter_text)
        meta["filter_text"] = meta["filter_config"].get("name", "")
        if hasattr(widget, "set_filter_config"):
            widget.set_filter_config(meta["filter_config"])
        else:
            widget.set_folder_filter_text(meta["filter_text"])
        meta["pinned"] = bool(state.pinned)
        meta["sort_state"] = dict(state.sort_state or {"column": 0, "order": "asc"})
        if hasattr(widget, "restore_sort_state"):
            widget.restore_sort_state(meta["sort_state"])
        meta["group_state"] = dict(state.group_state or {"key": "", "order": "asc", "collapsed": []})
        if hasattr(widget, "restore_group_state"):
            widget.restore_group_state(meta["group_state"])
        meta["column_preset_id"] = str(state.column_preset_id or "general")
        meta["column_overrides"] = dict(state.column_overrides or {})
        if hasattr(widget, "restore_column_state"):
            widget.restore_column_state({"preset_id": meta["column_preset_id"], "overrides": meta["column_overrides"]})
        meta["tab_bg_color"] = clean_color(state.tab_bg_color)
        meta["tab_fg_color"] = clean_color(state.tab_fg_color)
        meta["group_id"] = str(state.group_id or "")
        meta["group_name"] = str(state.group_name or "")
        meta["group_bg_color"] = clean_color(state.group_bg_color)
        meta["group_fg_color"] = clean_color(state.group_fg_color)
        meta["group_header_pinned"] = bool(state.group_header_pinned)
        meta["stale"] = False
        idx = self.resource_tabs.indexOf(widget)
        if idx >= 0:
            self.resource_tabs.setTabText(idx, self._tab_title_for_widget(widget))
        self._refresh_tab_colors()

    def insert_resource_tab_state(self, state, index: int | None = None, select: bool = True):
        if not isinstance(state, ResourceTabState):
            state = ResourceTabState.from_dict(state or {})
        if not state.path or (not is_this_pc_path(state.path) and not os.path.isdir(state.path)):
            return None
        widget = self._create_resource_tab(state.path, title=tab_title_for_path(state.path), load=False, select=False)
        self._apply_resource_tab_state(widget, state)
        if index is not None:
            cur_idx = self.resource_tabs.indexOf(widget)
            target = max(0, min(int(index), self.resource_tabs.count() - 1))
            if cur_idx >= 0 and target != cur_idx:
                self.resource_tabs.tabBar().moveTab(cur_idx, target)
        if select:
            self.resource_tabs.setCurrentWidget(widget)
        self._refresh_tab_colors()
        return widget

    def _on_resource_tab_payload_dropped(self, payload: dict, index: int, action: str):
        drag_payload = ResourceTabDragPayload.from_dict(payload)
        if drag_payload is None:
            return
        self.activate()
        widget = self.insert_resource_tab_state(drag_payload.tab_state, index=index, select=True)
        if widget is not None and action == "copy":
            self._resource_meta(widget)["pinned"] = bool(drag_payload.tab_state.pinned)
        self.file_count_changed.emit(self.get_visible_count())

    def _on_resource_tab_external_move_completed(self, index: int):
        if self.resource_tabs.count() <= 1:
            return
        index = max(0, min(int(index), self.resource_tabs.count() - 1))
        self._on_resource_tab_close_requested(index)

    def _push_history(self, widget, path):
        meta = self._resource_meta(widget)
        path = normalize_nav_path(path)
        if meta["history"] and meta["history_index"] >= 0 and meta["history"][meta["history_index"]] == path:
            return
        if meta["history_index"] < len(meta["history"]) - 1:
            meta["history"] = meta["history"][: meta["history_index"] + 1]
        meta["history"].append(path)
        meta["history_index"] = len(meta["history"]) - 1

    def _create_resource_tab(self, path="", title="资源", load=True, select=True):
        default_view_mode = self._default_resource_view_mode()
        self._view_mode = default_view_mode
        widget = FileManagerWidget(
            self.resource_tabs,
            opener_provider=self.opener_provider,
            open_with_icon_resolver=self.open_with_icon_resolver,
            metrics=self.metrics,
            config_manager=self.config_manager,
            clipboard_manager=self.clipboard_manager,
        )
        widget.set_view_mode(default_view_mode)
        widget.table_view.setStyleSheet(SCROLLBAR_QSS)
        if hasattr(widget, "list_view"):
            widget.list_view.setStyleSheet(SCROLLBAR_QSS)
        widget.table_view.viewport().installEventFilter(self)
        if hasattr(widget, "list_view"):
            widget.list_view.viewport().installEventFilter(self)
        widget.signals.file_selected.connect(lambda p, w=widget: self._on_resource_selected(w, p))
        widget.signals.file_double_clicked.connect(lambda p, w=widget: self._on_resource_activated(w, p))
        widget.signals.context_menu_action.connect(self._on_context_menu_action)
        widget.signals.open_in_new_tab.connect(self._on_open_folder_in_new_tab)
        widget.signals.file_drop_requested.connect(self._on_file_drop_requested)
        widget.signals.file_drop_with_meta.connect(self.file_drop_with_meta.emit)
        widget.signals.keyboard_file_op.connect(lambda op, w=widget: self._on_file_manager_keyboard_op(op, w))
        widget.signals.inline_rename_requested.connect(self.inline_rename_requested.emit)
        widget.signals.selection_summary_changed.connect(
            lambda count, size, visible, w=widget: self._on_selection_summary_from_widget(w, count, size, visible)
        )
        idx = self.resource_tabs.addTab(widget, title)
        self._resource_tabs_meta[widget] = {
            "path": "",
            "history": [],
            "history_index": -1,
            "loaded": False,
            "view_mode": default_view_mode,
            "filter_text": "",
            "filter_config": normalize_filter_config({}),
            "pinned": False,
            "sort_state": {"column": 0, "order": "asc"},
            "group_state": {"key": "", "order": "asc", "collapsed": []},
            "tab_bg_color": "",
            "tab_fg_color": "",
            "group_id": "",
            "group_name": "",
            "group_bg_color": "",
            "group_fg_color": "",
            "group_header_pinned": False,
            "stale": False,
        }
        if select:
            self.resource_tabs.setCurrentIndex(idx)
        if path and (is_this_pc_path(path) or os.path.isdir(path)):
            if load:
                self._load_into_widget(widget, path, push_history=True)
            else:
                meta = self._resource_meta(widget)
                meta["path"] = normalize_nav_path(path)
                meta["history"] = [meta["path"]]
                meta["history_index"] = 0
                widget.set_current_dir(meta["path"])
                self.resource_tabs.setTabText(idx, self._tab_title_for_widget(widget))
        self._refresh_tab_colors()
        return widget

    def _open_resource_tab(self, path, select=True):
        title = tab_title_for_path(path)
        widget = self._create_resource_tab(path, title=title, load=select, select=select)
        if select:
            self.resource_tabs.setCurrentWidget(widget)
        return widget

    def open_path_in_new_tab(self, path: str):
        if path and (is_this_pc_path(path) or os.path.isdir(path)):
            return self._open_resource_tab(path, select=True)
        return None

    def _on_resource_tab_changed(self):
        widget = self._current_resource_widget()
        if widget is not None:
            meta = self._resource_meta(widget)
            if meta["path"]:
                if not meta.get("loaded"):
                    self._load_into_widget(widget, meta["path"], push_history=False)
                elif meta.get("stale"):
                    self._load_into_widget(widget, meta["path"], push_history=False)
                self.current_path = meta["path"]
                self.selected_path = meta["path"]
                self._update_path_bar(self.current_path)
                self.path_changed.emit(self.current_path)
                self.selection_changed.emit(self.current_path)
                self.file_count_changed.emit(self.get_visible_count())
            self._view_mode = widget.current_view_mode
        self._refresh_tab_colors()

    def _refresh_tab_colors(self):
        colors = ["#1f6feb", "#9a6700", "#1a7f37", "#8250df", "#bf3989", "#0969da"]
        tab_bar = self.resource_tabs.tabBar()
        group_color_index = {}
        next_group_color = 0
        for idx in range(self.resource_tabs.count()):
            widget = self.resource_tabs.widget(idx)
            meta = self._resource_meta(widget) if self._is_resource_widget(widget) else {}
            group_id = str(meta.get("group_id") or "").strip()
            if group_id and group_id not in group_color_index:
                group_color_index[group_id] = colors[next_group_color % len(colors)]
                next_group_color += 1
            group_default_fg = clean_color(meta.get("group_fg_color", "")) or group_color_index.get(group_id, colors[idx % len(colors)])
            group_default_bg = clean_color(meta.get("group_bg_color", ""))
            bg_color = clean_color(meta.get("tab_bg_color", ""))
            fg_color = clean_color(meta.get("tab_fg_color", "")) or group_default_fg
            if hasattr(tab_bar, "set_tab_colors"):
                tab_bar.set_tab_colors(idx, bg_color or group_default_bg, fg_color)
            else:
                tab_bar.setTabTextColor(idx, QColor(fg_color))

    def _reflow_resource_tabs_by_group(self, focus_widget=None):
        """将同组标签整理到相邻位置，接近浏览器分组的连续排布体验。"""
        tab_bar = self.resource_tabs.tabBar()
        if tab_bar is None or self.resource_tabs.count() <= 1:
            return
        current = focus_widget if self._is_resource_widget(focus_widget) else self._current_resource_widget()
        priority = str(self._resource_meta(current).get("group_id") or "").strip() if current else ""
        items = []
        for idx in range(self.resource_tabs.count()):
            w = self.resource_tabs.widget(idx)
            if not self._is_resource_widget(w):
                continue
            meta = self._resource_meta(w)
            gid = str(meta.get("group_id") or "").strip()
            pinned = bool(meta.get("pinned"))
            items.append((idx, w, gid, pinned))

        def _sort_key(entry):
            idx, _w, gid, pinned = entry
            return (
                0 if pinned else 1,
                0 if gid and gid == priority else 1,
                0 if gid else 1,
                gid.casefold() if gid else "",
                idx,
            )

        ordered = sorted(items, key=_sort_key)
        for target_idx, (_old_idx, w, _gid, _pinned) in enumerate(ordered):
            cur_idx = self.resource_tabs.indexOf(w)
            if cur_idx != target_idx and cur_idx >= 0:
                tab_bar.moveTab(cur_idx, target_idx)

    def _set_mode(self, mode):
        self.stack.setCurrentWidget(self.resource_page)
        widget = self._current_resource_widget()
        if widget is not None:
            meta = self._resource_meta(widget)
            if meta["path"]:
                self.current_path = meta["path"]
                self.file_count_changed.emit(self.get_visible_count())

    def _on_mode_combo_changed(self, _index):
        self.activate()
        self._set_mode("resource")

    def set_workspace_root(self, root_path):
        # 验证工作区根目录路径是否有效
        if root_path and os.path.isdir(root_path):
            self.workspace_root = root_path
        else:
            self.workspace_root = ""
        
        widget = self._current_resource_widget()
        if widget and not self._resource_meta(widget)["path"] and self.workspace_root:
            self._load_into_widget(widget, self.workspace_root, push_history=True)

    def set_view_mode(self, mode):
        """仅更新当前资源标签页的视图模式，并写入该页签元数据。"""
        mode = self._save_default_resource_view_mode(mode)
        self._view_mode = mode
        widget = self._current_resource_widget()
        if widget is not None:
            widget.set_view_mode(mode)
            self._resource_meta(widget)["view_mode"] = mode

    def set_show_hidden(self, show):
        self._show_hidden = bool(show)
        for index in range(self.resource_tabs.count()):
            widget = self.resource_tabs.widget(index)
            if self._is_resource_widget(widget):
                widget.set_show_hidden(self._show_hidden)
                meta = self._resource_meta(widget)
                if meta["path"]:
                    self._load_into_widget(widget, meta["path"], push_history=False)

    def set_filter_text(self, text):
        """仅更新当前资源标签页的筛选（名称框 + 代理模型）。"""
        t = (text or "").strip()
        self._filter_text = t
        widget = self._current_resource_widget()
        if widget is not None:
            widget.set_filter_text(t)
            meta = self._resource_meta(widget)
            meta["filter_text"] = t
            meta["filter_config"] = normalize_filter_config(meta.get("filter_config", {}), t)
            meta["filter_config"]["name"] = t
        self.file_count_changed.emit(self.get_visible_count())

    def get_visible_count(self):
        widget = self._current_resource_widget()
        if not widget:
            return 0
        return widget.proxy_model.rowCount()

    def get_current_path(self):
        widget = self._current_resource_widget()
        if widget is not None:
            return self._resource_meta(widget)["path"] or self.workspace_root
        return self.current_path or self.workspace_root

    def _duplicate_current_tab(self):
        path = self.get_current_path()
        if path and (is_this_pc_path(path) or os.path.isdir(path)):
            self._open_resource_tab(path, select=True)

    def _tab_title_for_widget(self, widget) -> str:
        if not self._is_resource_widget(widget):
            return ""
        meta = self._resource_meta(widget)
        p = meta.get("path") or ""
        title = tab_title_for_path(p) if p else "资源"
        return f"📍 {title}" if meta.get("pinned") else title

    def _group_meta_for_tab_index(self, index: int) -> dict:
        widget = self.resource_tabs.widget(index)
        if not self._is_resource_widget(widget):
            return {}
        meta = self._resource_meta(widget)
        return {
            "group_id": str(meta.get("group_id") or "").strip(),
            "group_name": str(meta.get("group_name") or "").strip(),
            "group_bg_color": clean_color(meta.get("group_bg_color", "")),
        }

    def _set_resource_tab_pinned(self, widget, pinned: bool):
        if not self._is_resource_widget(widget):
            return
        meta = self._resource_meta(widget)
        path = meta.get("path") or ""
        if pinned and not (path and (is_this_pc_path(path) or os.path.isdir(path))):
            return
        meta["pinned"] = bool(pinned)
        idx = self.resource_tabs.indexOf(widget)
        if idx >= 0:
            self.resource_tabs.setTabText(idx, self._tab_title_for_widget(widget))

    def _refresh_resource_tab_widget(self, widget):
        if not self._is_resource_widget(widget):
            return
        path = self._resource_meta(widget).get("path") or ""
        if path:
            self._load_into_widget(widget, path, push_history=False)

    def _set_resource_tab_view_mode(self, widget, mode: str):
        if not self._is_resource_widget(widget):
            return
        mode = self._save_default_resource_view_mode(mode)
        widget.set_view_mode(mode)
        self._resource_meta(widget)["view_mode"] = mode
        if widget is self._current_resource_widget():
            self._view_mode = mode

    def _set_resource_tab_sort(self, widget, column_key: str, order: Qt.SortOrder):
        if not self._is_resource_widget(widget):
            return
        key = (column_key or "name").strip().lower()
        # 列定义对齐 Explorer：0=名称 1=修改日期 2=类型 3=大小
        col_map = {"name": 0, "modified": 1, "type": 2, "size": 3}
        col = col_map.get(key, 0)
        if hasattr(widget, "proxy_model") and hasattr(widget.proxy_model, "set_sort_mode"):
            widget.proxy_model.set_sort_mode(col, order)
        else:
            widget.table_view.sortByColumn(col, order)
        if hasattr(widget, "_save_column_config"):
            widget._save_column_config()
        self._resource_meta(widget)["sort_state"] = widget.get_sort_state() if hasattr(widget, "get_sort_state") else {
            "column": col,
            "order": "desc" if order == Qt.SortOrder.DescendingOrder else "asc",
        }

    def _set_resource_tab_group(self, widget, group_key: str, order: Qt.SortOrder):
        if not self._is_resource_widget(widget):
            return
        if hasattr(widget, "set_group_by"):
            widget.set_group_by(group_key, order)
            self._resource_meta(widget)["group_state"] = widget.get_group_state() if hasattr(widget, "get_group_state") else {
                "key": group_key,
                "order": "desc" if order == Qt.SortOrder.DescendingOrder else "asc",
                "collapsed": [],
            }

    def _duplicate_tab_path(self, widget):
        if not self._is_resource_widget(widget):
            return
        path = self._resource_meta(widget).get("path") or ""
        if path and (is_this_pc_path(path) or os.path.isdir(path)):
            self._open_resource_tab(path, select=True)

    def _focus_resource_tab_filter(self, widget):
        if not self._is_resource_widget(widget):
            return
        self.resource_tabs.setCurrentWidget(widget)
        if hasattr(widget, "show_folder_filter"):
            widget.show_folder_filter()
        elif hasattr(widget, "toggle_folder_filter"):
            widget.toggle_folder_filter()
        self._resource_meta(widget)["filter_text"] = (
            widget.get_folder_filter_line_text() if hasattr(widget, "get_folder_filter_line_text") else ""
        )
        self._resource_meta(widget)["filter_config"] = normalize_filter_config(
            self._resource_meta(widget).get("filter_config", {}),
            self._resource_meta(widget).get("filter_text", ""),
        )

    def _clear_resource_tab_filter(self, widget):
        if not self._is_resource_widget(widget):
            return
        if hasattr(widget, "clear_folder_filter"):
            widget.clear_folder_filter()
        else:
            widget.set_filter_text("")
        meta = self._resource_meta(widget)
        meta["filter_text"] = ""
        meta["filter_config"] = normalize_filter_config({})
        self.file_count_changed.emit(self.get_visible_count())

    def _apply_resource_tab_filter_config(self, widget, config: dict):
        if not self._is_resource_widget(widget):
            return
        config = normalize_filter_config(config or {})
        if hasattr(widget, "set_filter_config"):
            widget.set_filter_config(config)
        else:
            widget.set_filter_text(config.get("name", ""))
        meta = self._resource_meta(widget)
        meta["filter_config"] = config
        meta["filter_text"] = config.get("name", "")
        if widget is self._current_resource_widget():
            self.file_count_changed.emit(self.get_visible_count())

    def _open_resource_tab_filter_dialog(self, widget):
        if not self._is_resource_widget(widget):
            return
        self.resource_tabs.setCurrentWidget(widget)
        dialog = self._resource_filter_dialogs.get(widget)
        if dialog is None:
            dialog = ResourceTabFilterDialog(self)
            dialog.filter_applied.connect(lambda config, tw=widget: self._apply_resource_tab_filter_config(tw, config))
            dialog.filter_cleared.connect(lambda tw=widget: self._apply_resource_tab_filter_config(tw, {}))
            dialog.destroyed.connect(lambda _obj=None, tw=widget: self._resource_filter_dialogs.pop(tw, None))
            self._resource_filter_dialogs[widget] = dialog
        try:
            dialog.set_bundle_type_items(self.metadata_service.get_bundle_type_registry() if self.metadata_service else {})
        except Exception:
            dialog.set_bundle_type_items({})
        meta = self._resource_meta(widget)
        dialog.set_filter_config(meta.get("filter_config") or normalize_filter_config({}, meta.get("filter_text", "")))
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    def _show_resource_tab_filter_help(self):
        QMessageBox.information(
            self,
            tr("workbench.tab_filter_help_title"),
            tr("workbench.tab_filter_help_text"),
        )

    def _set_resource_tab_color(self, widget, field: str):
        if not self._is_resource_widget(widget):
            return
        meta = self._resource_meta(widget)
        current = clean_color(meta.get(field, ""))
        if field in {"group_bg_color", "group_fg_color"}:
            title = "设置分组颜色" if field == "group_bg_color" else "设置分组前景色"
        else:
            title_key = "workbench.tab_set_bg_color" if field == "tab_bg_color" else "workbench.tab_set_fg_color"
            title = tr(title_key)
        color = QColorDialog.getColor(QColor(current or "#ffffff"), self, title)
        if not color.isValid():
            return
        meta[field] = color.name()
        self._refresh_tab_colors()

    def command_new_group(self):
        widget = self._current_resource_widget()
        if widget:
            self._assign_resource_tab_group(widget)

    def command_add_selected_tab_to_group(self):
        widget = self._current_resource_widget()
        if widget:
            self._assign_resource_tab_group(widget)

    def command_close_other_groups(self):
        widget = self._current_resource_widget()
        if widget:
            self._close_other_groups(widget)

    def command_save_as_workspace_layout(self):
        if self.main_window and hasattr(self.main_window, "save_session_state"):
            self.main_window.save_session_state()

    def _reset_resource_tab_colors(self, widget):
        if not self._is_resource_widget(widget):
            return
        meta = self._resource_meta(widget)
        meta["tab_bg_color"] = ""
        meta["tab_fg_color"] = ""
        self._refresh_tab_colors()

    def _tabs_in_same_group(self, widget):
        meta = self._resource_meta(widget)
        group_id = str(meta.get("group_id") or "").strip()
        if not group_id:
            return [widget]
        tabs = []
        for i in range(self.resource_tabs.count()):
            tw = self.resource_tabs.widget(i)
            if self._is_resource_widget(tw) and str(self._resource_meta(tw).get("group_id") or "").strip() == group_id:
                tabs.append(tw)
        return tabs or [widget]

    def _close_group_tabs(self, widget):
        tabs = [tw for tw in self._tabs_in_same_group(widget) if not self._resource_meta(tw).get("pinned")]
        for tw in tabs:
            if self.resource_tabs.count() <= 1:
                break
            idx = self.resource_tabs.indexOf(tw)
            if idx >= 0:
                self._on_resource_tab_close_requested(idx)

    def _close_other_groups(self, widget):
        current = set(self._tabs_in_same_group(widget))
        closable = []
        for i in range(self.resource_tabs.count()):
            tw = self.resource_tabs.widget(i)
            if self._is_resource_widget(tw) and tw not in current and not self._resource_meta(tw).get("pinned"):
                closable.append(tw)
        for tw in closable:
            if self.resource_tabs.count() <= 1:
                break
            idx = self.resource_tabs.indexOf(tw)
            if idx >= 0:
                self._on_resource_tab_close_requested(idx)

    def _toggle_group_header_pin(self, widget):
        tabs = self._tabs_in_same_group(widget)
        target = not all(bool(self._resource_meta(tw).get("group_header_pinned")) for tw in tabs)
        for tw in tabs:
            self._resource_meta(tw)["group_header_pinned"] = target

    def _assign_resource_tab_group(self, widget):
        if not self._is_resource_widget(widget):
            return
        meta = self._resource_meta(widget)
        existing_names = []
        seen = set()
        for i in range(self.resource_tabs.count()):
            tw = self.resource_tabs.widget(i)
            if not self._is_resource_widget(tw):
                continue
            m = self._resource_meta(tw)
            gid = str(m.get("group_id") or "").strip()
            gname = str(m.get("group_name") or "").strip()
            candidate = gname or gid
            if candidate and candidate not in seen:
                seen.add(candidate)
                existing_names.append(candidate)
        current_name = str(meta.get("group_name") or meta.get("group_id") or "").strip()
        if current_name and current_name not in seen:
            existing_names.insert(0, current_name)
        text, ok = QInputDialog.getItem(
            self,
            "设置标签分组",
            "分组名称（可直接输入新名称）：",
            existing_names,
            0,
            True,
        )
        if not ok:
            return
        group_name = str(text or "").strip()
        if not group_name:
            return
        norm = group_name.casefold()
        group_id = ""
        for i in range(self.resource_tabs.count()):
            tw = self.resource_tabs.widget(i)
            if not self._is_resource_widget(tw):
                continue
            m = self._resource_meta(tw)
            ex_name = str(m.get("group_name") or "").strip()
            ex_id = str(m.get("group_id") or "").strip()
            if ex_name and ex_name.casefold() == norm:
                group_id = ex_id or ex_name
                break
            if not ex_name and ex_id and ex_id.casefold() == norm:
                group_id = ex_id
                break
        if not group_id:
            group_id = group_name
        meta["group_id"] = group_id
        meta["group_name"] = group_name
        self._reflow_resource_tabs_by_group(widget)
        idx = self.resource_tabs.indexOf(widget)
        if idx >= 0:
            self.resource_tabs.setTabText(idx, self._tab_title_for_widget(widget))
        self._refresh_tab_colors()

    def _clear_resource_tab_group(self, widget):
        if not self._is_resource_widget(widget):
            return
        meta = self._resource_meta(widget)
        meta["group_id"] = ""
        meta["group_name"] = ""
        meta["group_header_pinned"] = False
        self._reflow_resource_tabs_by_group(widget)
        idx = self.resource_tabs.indexOf(widget)
        if idx >= 0:
            self.resource_tabs.setTabText(idx, self._tab_title_for_widget(widget))
        self._refresh_tab_colors()

    def _toggle_group_collapsed_by_id(self, group_id: str):
        group_id = str(group_id or "").strip()
        if not group_id:
            return
        first = None
        active = self._current_resource_widget()
        for i in range(self.resource_tabs.count()):
            tw = self.resource_tabs.widget(i)
            if not self._is_resource_widget(tw):
                continue
            meta = self._resource_meta(tw)
            if str(meta.get("group_id") or "").strip() != group_id:
                continue
            if first is None:
                first = tw
            hidden = self.resource_tabs.tabBar().isTabVisible(i)
            self.resource_tabs.tabBar().setTabVisible(i, not hidden)
        if active and self._is_resource_widget(active) and str(self._resource_meta(active).get("group_id") or "").strip() == group_id:
            idx = self.resource_tabs.indexOf(active)
            if idx >= 0:
                self.resource_tabs.tabBar().setTabVisible(idx, True)
        elif first is not None:
            self.resource_tabs.setCurrentWidget(first)
            idx = self.resource_tabs.indexOf(first)
            if idx >= 0:
                self.resource_tabs.tabBar().setTabVisible(idx, True)

    def _show_group_header_menu(self, group_id: str, global_pos: QPoint):
        group_id = str(group_id or "").strip()
        if not group_id:
            return
        target = None
        for i in range(self.resource_tabs.count()):
            tw = self.resource_tabs.widget(i)
            if self._is_resource_widget(tw) and str(self._resource_meta(tw).get("group_id") or "").strip() == group_id:
                target = tw
                break
        if target is None:
            return
        menu = QMenu(self)
        close_group = menu.addAction("关闭组")
        close_group.triggered.connect(lambda *_: self._close_group_tabs(target))
        move_group = menu.addAction("移动组到末尾")
        move_group.triggered.connect(lambda *_: self._reflow_resource_tabs_by_group(target))
        rename = menu.addAction("重命名组")
        rename.triggered.connect(lambda *_: self._assign_resource_tab_group(target))
        recolor = menu.addAction("组改色")
        recolor.triggered.connect(lambda *_: self._set_resource_tab_color(target, "group_bg_color"))
        menu.exec(global_pos)

    def _on_tab_dropped_to_group(self, source_index: int, group_id: str):
        if not (0 <= int(source_index) < self.resource_tabs.count()):
            return
        widget = self.resource_tabs.widget(int(source_index))
        if not self._is_resource_widget(widget):
            return
        dst_name = group_id
        for i in range(self.resource_tabs.count()):
            tw = self.resource_tabs.widget(i)
            if self._is_resource_widget(tw):
                m = self._resource_meta(tw)
                if str(m.get("group_id") or "").strip() == group_id:
                    dst_name = str(m.get("group_name") or group_id).strip()
                    break
        meta = self._resource_meta(widget)
        meta["group_id"] = group_id
        meta["group_name"] = dst_name
        self._reflow_resource_tabs_by_group(widget)
        self._refresh_tab_colors()

    def _on_tab_dragged_out_of_group(self, source_index: int):
        if not (0 <= int(source_index) < self.resource_tabs.count()):
            return
        widget = self.resource_tabs.widget(int(source_index))
        if self._is_resource_widget(widget):
            self._clear_resource_tab_group(widget)

    def _on_resource_tab_bar_context_menu(self, pos: QPoint):
        tab_bar = self.resource_tabs.tabBar()
        idx = tab_bar.tabAt(pos)
        if idx < 0:
            return
        widget = self.resource_tabs.widget(idx)
        if not self._is_resource_widget(widget):
            return
        self.activate()
        meta = self._resource_meta(widget)
        path = meta.get("path") or ""
        can_path = bool(path and (is_this_pc_path(path) or os.path.isdir(path)))

        menu = QMenu(self)
        act_refresh = QAction("刷新", menu)
        act_refresh.triggered.connect(lambda *_, tw=widget: self._refresh_resource_tab_widget(tw))
        menu.addAction(act_refresh)

        act_filter_tab = QAction(tr("workbench.tab_filter"), menu)
        act_filter_tab.triggered.connect(lambda *_, tw=widget: self._open_resource_tab_filter_dialog(tw))
        menu.addAction(act_filter_tab)
        act_auto_organize = QAction(tr("auto_organize.menu"), menu)
        act_auto_organize.setEnabled(can_path and not is_this_pc_path(path))
        act_auto_organize.triggered.connect(lambda *_a, p=path: self.auto_organize_requested.emit(p))
        menu.addAction(act_auto_organize)
        menu.addSeparator()

        view_menu = menu.addMenu("查看(V)")
        cur_vm = getattr(widget, "current_view_mode", "detail") or "detail"
        view_group = QActionGroup(view_menu)
        view_group.setExclusive(True)
        for mode, label in (
            ("xlarge_icons", "超大图标(X)"),
            ("large_icons", "大图标(R)"),
            ("medium_icons", "中等图标(M)"),
            ("small_icons", "小图标(N)"),
            ("list", "列表(L)"),
            ("detail", "详细信息(D)"),
            ("tiles", "平铺(S)"),
            ("content", "内容(T)"),
        ):
            a = QAction(label, view_menu)
            a.setCheckable(True)
            view_group.addAction(a)
            a.setChecked(cur_vm == mode)
            a.triggered.connect(lambda *_, m=mode, tw=widget: self._set_resource_tab_view_mode(tw, m))
            view_menu.addAction(a)
        sort_menu = menu.addMenu("排序方式(O)")
        sort_group = QActionGroup(sort_menu)
        sort_group.setExclusive(True)
        sort_col = widget.table_view.horizontalHeader().sortIndicatorSection()
        # 列定义对齐 Explorer：0=名称 1=修改日期 2=类型 3=大小
        for key, col, label in (
            ("name", 0, "名称"),
            ("modified", 1, "修改日期"),
            ("type", 2, "类型"),
            ("size", 3, "大小"),
        ):
            a = QAction(label, sort_menu)
            a.setCheckable(True)
            a.setChecked(sort_col == col)
            sort_group.addAction(a)
            a.triggered.connect(lambda *_, k=key, tw=widget: self._set_resource_tab_sort(tw, k, tw.table_view.horizontalHeader().sortIndicatorOrder()))
            sort_menu.addAction(a)
        sort_menu.addSeparator()
        sort_order = widget.table_view.horizontalHeader().sortIndicatorOrder()

        def _key_for_col(c: int) -> str:
            return {0: "name", 1: "modified", 2: "type", 3: "size"}.get(c, "name")

        asc = QAction("递增(A)", sort_menu)
        asc.setCheckable(True)
        asc.setChecked(sort_order == Qt.SortOrder.AscendingOrder)
        asc.triggered.connect(lambda *_: self._set_resource_tab_sort(widget, _key_for_col(sort_col), Qt.SortOrder.AscendingOrder))
        sort_menu.addAction(asc)
        desc = QAction("递减(D)", sort_menu)
        desc.setCheckable(True)
        desc.setChecked(sort_order == Qt.SortOrder.DescendingOrder)
        desc.triggered.connect(lambda *_: self._set_resource_tab_sort(widget, _key_for_col(sort_col), Qt.SortOrder.DescendingOrder))
        sort_menu.addAction(desc)
        sort_menu.addSeparator()
        column_preset_menu = sort_menu.addMenu("列方案")
        cur_preset = "general"
        if hasattr(widget, "get_column_state"):
            cur_preset = str((widget.get_column_state() or {}).get("preset_id") or "general")
        for pid, label in (("general", "General"), ("dev", "Dev"), ("media", "Media"), ("minimal", "Minimal")):
            p = QAction(label, column_preset_menu)
            p.setCheckable(True)
            p.setChecked(cur_preset == pid)
            p.triggered.connect(lambda *_a, tw=widget, preset_id=pid: tw.apply_column_preset(preset_id) if hasattr(tw, "apply_column_preset") else None)
            column_preset_menu.addAction(p)
        sort_menu.addSeparator()
        more_sort = QAction("更多(M)...", sort_menu)
        more_sort.triggered.connect(lambda *_: widget._show_header_menu(widget.table_view.horizontalHeader().pos()))
        sort_menu.addAction(more_sort)

        group_menu = menu.addMenu("分组依据(P)")
        group_group = QActionGroup(group_menu)
        group_group.setExclusive(True)
        cur_group = getattr(widget, "_group_key", "") or ""
        for key, label in (
            ("", "(无)"),
            ("name", "名称"),
            ("mtime", "修改日期"),
            ("type", "类型"),
            ("size", "大小"),
        ):
            a = QAction(label, group_menu)
            a.setCheckable(True)
            a.setChecked(cur_group == key)
            group_group.addAction(a)
            a.triggered.connect(lambda *_, k=key, tw=widget: self._set_resource_tab_group(tw, k, getattr(tw, "_group_order", Qt.SortOrder.AscendingOrder)))
            group_menu.addAction(a)
        group_menu.addSeparator()
        g_asc = QAction("递增(A)", group_menu)
        g_asc.triggered.connect(lambda *_: self._set_resource_tab_group(widget, cur_group, Qt.SortOrder.AscendingOrder))
        group_menu.addAction(g_asc)
        g_desc = QAction("递减(D)", group_menu)
        g_desc.triggered.connect(lambda *_: self._set_resource_tab_group(widget, cur_group, Qt.SortOrder.DescendingOrder))
        group_menu.addAction(g_desc)
        group_menu.addSeparator()
        group_more = QAction("更多(M)...", group_menu)
        group_more.triggered.connect(lambda *_: widget._show_header_menu(widget.table_view.horizontalHeader().pos()))
        group_menu.addAction(group_more)

        pin_act = QAction("固定页签", menu)
        pin_act.setCheckable(True)
        pin_act.setEnabled(can_path)
        pin_act.setChecked(bool(meta.get("pinned")))
        pin_act.triggered.connect(lambda checked=False, tw=widget: self._set_resource_tab_pinned(tw, checked))
        menu.addAction(pin_act)
        set_group = QAction("设置标签分组...", menu)
        set_group.triggered.connect(lambda *_a, tw=widget: self._assign_resource_tab_group(tw))
        menu.addAction(set_group)
        clear_group = QAction("取消标签分组", menu)
        clear_group.setEnabled(bool(str(meta.get("group_id") or "").strip() or str(meta.get("group_name") or "").strip()))
        clear_group.triggered.connect(lambda *_a, tw=widget: self._clear_resource_tab_group(tw))
        menu.addAction(clear_group)
        group_tabs = self._tabs_in_same_group(widget)
        group_id = str(meta.get("group_id") or "").strip()
        group_name = str(meta.get("group_name") or "").strip() or group_id
        close_group = QAction(f"关闭分组标签 ({group_name or '未分组'})", menu)
        close_group.setEnabled(len(group_tabs) > 1 and self.resource_tabs.count() > 1)
        close_group.triggered.connect(lambda *_a, tw=widget: self._close_group_tabs(tw))
        menu.addAction(close_group)
        close_other_groups = QAction("关闭其他分组", menu)
        close_other_groups.setEnabled(self.resource_tabs.count() > len(group_tabs))
        close_other_groups.triggered.connect(lambda *_a, tw=widget: self._close_other_groups(tw))
        menu.addAction(close_other_groups)
        pin_group_header = QAction("固定组头", menu)
        pin_group_header.setCheckable(True)
        pin_group_header.setEnabled(bool(group_id))
        pin_group_header.setChecked(bool(meta.get("group_header_pinned")))
        pin_group_header.triggered.connect(lambda *_a, tw=widget: self._toggle_group_header_pin(tw))
        menu.addAction(pin_group_header)

        color_menu = menu.addMenu(tr("workbench.tab_color_menu"))
        bg_color = QAction(tr("workbench.tab_set_bg_color"), color_menu)
        bg_color.triggered.connect(lambda *_, tw=widget: self._set_resource_tab_color(tw, "tab_bg_color"))
        color_menu.addAction(bg_color)
        fg_color = QAction(tr("workbench.tab_set_fg_color"), color_menu)
        fg_color.triggered.connect(lambda *_, tw=widget: self._set_resource_tab_color(tw, "tab_fg_color"))
        color_menu.addAction(fg_color)
        reset_color = QAction(tr("workbench.tab_reset_colors"), color_menu)
        reset_color.setEnabled(bool(meta.get("tab_bg_color") or meta.get("tab_fg_color")))
        reset_color.triggered.connect(lambda *_, tw=widget: self._reset_resource_tab_colors(tw))
        color_menu.addAction(reset_color)

        act_copy = QAction("复制路径", menu)
        act_copy.setEnabled(bool(path))
        act_copy.triggered.connect(lambda *_a, p=path: QApplication.clipboard().setText(p))
        menu.addAction(act_copy)

        menu.addSeparator()
        act_dup_tab = QAction("复制路径到新标签", menu)
        act_dup_tab.setEnabled(can_path)
        act_dup_tab.triggered.connect(lambda *_a, tw=widget: self._duplicate_tab_path(tw))
        menu.addAction(act_dup_tab)

        act_close = QAction("关闭标签", menu)
        act_close.setEnabled(self.resource_tabs.count() > 1)
        act_close.triggered.connect(lambda *_a, i=idx: self._on_resource_tab_close_requested(i))
        menu.addAction(act_close)

        menu.exec(tab_bar.mapToGlobal(pos))

    def _shortcut_toggle_pin_tab(self):
        """与页签右键「固定页签」一致；无路径栏按钮时由快捷键切换。"""
        self.activate()
        w = self._current_resource_widget()
        if w is None:
            return
        meta = self._resource_meta(w)
        p = meta.get("path") or ""
        if not (p and (is_this_pc_path(p) or os.path.isdir(p))):
            return
        self._set_resource_tab_pinned(w, not bool(meta.get("pinned")))

    def _format_breadcrumb(self, path: str) -> str:
        if not path:
            return ""
        if is_this_pc_path(path):
            return "此电脑"
        drive, rest = os.path.splitdrive(os.path.abspath(path))
        parts = [part for part in rest.strip(os.sep).split(os.sep) if part]
        prefix = drive + os.sep if drive else os.sep
        return "  >  ".join([prefix, *parts]) if parts else prefix

    def _format_disk_status(self, path: str) -> str:
        if is_this_pc_path(path):
            return ""
        try:
            root = os.path.splitdrive(os.path.abspath(path))[0] + os.sep if os.name == "nt" else os.sep
            usage = shutil.disk_usage(root)
            free_gb = usage.free / (1024 ** 3)
            total_gb = usage.total / (1024 ** 3)
            return f"{free_gb:.1f} GB free / {total_gb:.1f} GB"
        except Exception:
            return ""

    def _update_path_bar(self, path: str):
        if hasattr(self, "breadcrumb_label"):
            self.breadcrumb_label.set_path(path)
            self.breadcrumb_label.setToolTip(self._format_breadcrumb(path))
        if hasattr(self, "disk_status_label"):
            self.disk_status_label.setText(self._format_disk_status(path))

    def _navigate_from_path_edit(self):
        path = self.path_edit.text().strip().strip('"')
        if not path:
            return
        if path == THIS_PC_PATH or path == "此电脑":
            self.load_path(THIS_PC_PATH)
            return
        if os.path.isdir(path):
            self.load_path(path)

    def get_selected_path(self):
        return self.selected_path or self.get_current_path()

    def get_selected_paths(self):
        widget = self._current_resource_widget()
        if widget is not None and hasattr(widget, "get_selected_paths"):
            paths = widget.get_selected_paths()
            if paths:
                return paths
        path = self.get_selected_path()
        return [path] if path else []

    def load_path(self, path):
        if not path or (not is_this_pc_path(path) and not os.path.isdir(path)):
            return False
        self.activate()
        widget = self._current_resource_widget() or self._create_resource_tab()
        self._load_into_widget(widget, path, push_history=True)
        return True

    def navigate_back(self):
        widget = self._current_resource_widget()
        if widget is None:
            return
        meta = self._resource_meta(widget)
        if meta["history_index"] > 0:
            meta["history_index"] -= 1
            self._load_into_widget(widget, meta["history"][meta["history_index"]], push_history=False)

    def navigate_forward(self):
        widget = self._current_resource_widget()
        if widget is None:
            return
        meta = self._resource_meta(widget)
        if meta["history_index"] < len(meta["history"]) - 1:
            meta["history_index"] += 1
            self._load_into_widget(widget, meta["history"][meta["history_index"]], push_history=False)

    def navigate_up(self):
        widget = self._current_resource_widget()
        if widget is None:
            return
        path = self._resource_meta(widget)["path"]
        if not path:
            return
        if is_this_pc_path(path):
            return
        if is_windows_drive_root(path):
            self._load_into_widget(widget, THIS_PC_PATH, push_history=True)
            return
        parent = os.path.dirname(path.rstrip(os.sep))
        if parent and parent != path and os.path.isdir(parent):
            self._load_into_widget(widget, parent, push_history=True)

    def refresh(self):
        self.resource_service.clear_cache()
        widget = self._current_resource_widget()
        if widget is not None:
            path = self._resource_meta(widget)["path"]
            if path:
                self._load_into_widget(widget, path, push_history=False)
        self.file_count_changed.emit(self.get_visible_count())

    def refresh_changed_paths(self, paths) -> bool:
        if hasattr(self.resource_service, "invalidate_paths"):
            self.resource_service.invalidate_paths(paths)
        current = self._current_resource_widget()
        refreshed = False
        for idx in range(self.resource_tabs.count()):
            widget = self.resource_tabs.widget(idx)
            if not self._is_resource_widget(widget):
                continue
            meta = self._resource_meta(widget)
            folder = meta.get("path") or ""
            if not folder or not self._paths_affect_resource_folder(folder, paths):
                continue
            if widget is current:
                self._load_into_widget(widget, folder, push_history=False)
                refreshed = True
            else:
                meta["stale"] = True
        if refreshed:
            self.file_count_changed.emit(self.get_visible_count())
        return refreshed

    def _paths_affect_resource_folder(self, folder: str, paths) -> bool:
        if not folder or is_this_pc_path(folder):
            return False
        try:
            folder_norm = os.path.normcase(os.path.abspath(folder))
        except Exception:
            return False
        for path in paths or []:
            if not path:
                continue
            try:
                path_abs = os.path.abspath(path)
                path_norm = os.path.normcase(path_abs)
                parent_norm = os.path.normcase(os.path.abspath(os.path.dirname(path_abs)))
            except Exception:
                continue
            if path_norm == folder_norm or parent_norm == folder_norm:
                return True
        return False

    def select_path(self, path):
        self.selected_path = path or self.selected_path
        widget = self._current_resource_widget()
        if widget is not None and path:
            cur = self._resource_meta(widget)["path"]
            if is_this_pc_path(cur) or os.path.normcase(os.path.dirname(os.path.abspath(path))) == os.path.normcase(
                os.path.abspath(cur)
            ):
                widget.select_file(path)
        self.selection_changed.emit(path)

    def get_mode(self):
        return "resource"

    def set_mode(self, mode):
        self._set_mode("resource")

    def _create_editor_tab(self, file_path):
        editor_page = TextEditorPage(file_path)
        editor_page.content_saved.connect(lambda _path: self.selection_changed.emit(_path))
        return editor_page

    def open_content_file(self, file_path):
        file_path = os.path.abspath(file_path)
        self.selected_path = file_path
        self.selection_changed.emit(file_path)
        self.context_menu_action.emit("open_with:system_default", file_path)
        return True

    def export_state(self):
        resource_tabs = []
        resource_tab_settings = []
        current_resource_index = 0
        for idx in range(self.resource_tabs.count()):
            widget = self.resource_tabs.widget(idx)
            if self._is_resource_widget(widget):
                tab_state = self._resource_tab_state_for_widget(widget)
                resource_tabs.append(tab_state.path)
                resource_tab_settings.append(tab_state.to_settings())
                if idx == self.resource_tabs.currentIndex():
                    current_resource_index = len(resource_tabs) - 1
        open_files = []
        return {
            "mode": "resource",
            "selected_path": self.selected_path,
            "resource_tabs": resource_tabs,
            "resource_tab_settings": resource_tab_settings,
            "active_resource_index": current_resource_index,
            "open_files": open_files,
            "active_preview_index": 0,
        }

    def restore_state(self, state):
        self.set_mode("resource")
        # rebuild resource tabs
        while self.resource_tabs.count() > 0:
            widget = self.resource_tabs.widget(0)
            self.resource_tabs.removeTab(0)
            if widget is not None:
                widget.deleteLater()
        self._resource_tabs_meta = {}
        resource_tabs = state.get("resource_tabs", [])
        
        # 过滤无效的资源路径
        valid_tabs = [path for path in resource_tabs if path and (is_this_pc_path(path) or os.path.isdir(path))]
        tab_settings = state.get("resource_tab_settings") or []

        if not valid_tabs:
            self._create_resource_tab(self.workspace_root or "", title="资源", load=True, select=True)
        else:
            self.resource_tabs.blockSignals(True)
            for j, path in enumerate(valid_tabs):
                title = tab_title_for_path(path)
                self._create_resource_tab(path, title=title, load=False, select=False)
                w = self.resource_tabs.widget(self.resource_tabs.count() - 1)
                if self._is_resource_widget(w) and j < len(tab_settings):
                    self._apply_resource_tab_state(w, ResourceTabState.from_parts(path, tab_settings[j] or {}))
            self.resource_tabs.blockSignals(False)
        idx = min(max(state.get("active_resource_index", 0), 0), self.resource_tabs.count() - 1)
        self.resource_tabs.setCurrentIndex(idx)
        widget = self._current_resource_widget()
        if widget is not None:
            self.current_path = self._resource_meta(widget)["path"]
            if self.current_path and not self._resource_meta(widget).get("loaded"):
                self._load_into_widget(widget, self.current_path, push_history=False)
        self.selected_path = state.get("selected_path", self.current_path)
        self._refresh_tab_colors()

    def _on_resource_selected(self, widget, path):
        self.activate()
        meta = self._resource_meta(widget)
        self.current_path = meta["path"]
        self.selected_path = path
        self.selection_changed.emit(path)

    def _on_selection_summary_from_widget(self, widget, count: int, total_size: int, visible: int):
        if widget is not self._current_resource_widget():
            return
        self.selection_summary_changed.emit(int(count), int(total_size), int(visible))

    def _on_open_folder_in_new_tab(self, path):
        self.activate()
        self._open_resource_tab(path, select=True)

    def _on_resource_activated(self, widget, path):
        self.activate()
        self.selected_path = path
        if os.path.isdir(path):
            self._load_into_widget(widget, path, push_history=True)
        else:
            self.selection_changed.emit(path)
            self.context_menu_action.emit("open_with:system_default", path)

    def _on_file_manager_keyboard_op(self, op: str, widget):
        if self.metrics is not None:
            self.metrics.record("resource_keyboard_operation", op=op)
        self.activate()
        if self._current_resource_widget() is not widget:
            self.resource_tabs.setCurrentWidget(widget)
        if op == "parent_dir":
            self.navigate_up()
        elif op == "refresh":
            self.refresh()
        elif op == "find_in_folder":
            widget.toggle_folder_filter()
        elif op == "history_back":
            self.navigate_back()
        elif op == "history_forward":
            self.navigate_forward()
        else:
            self.keyboard_file_operation.emit(op)

    def try_inline_rename(self) -> bool:
        widget = self._current_resource_widget()
        if widget is None:
            return False
        view = widget.active_resource_view() if hasattr(widget, "active_resource_view") else widget.table_view
        sm = view.selectionModel()
        if sm is None or (not sm.selectedRows(0) and not sm.currentIndex().isValid()):
            return False
        if len(sm.selectedRows(0)) > 1:
            return False
        widget.open_rename_editor()
        return True

    def _on_context_menu_action(self, action_type, path):
        self.activate()
        self.selected_path = path
        self.context_menu_action.emit(action_type, path)

    def _on_file_drop_requested(self, src_paths, target_dir, action):
        self.activate()
        self.file_drop_requested.emit(src_paths, target_dir, action)

    def _load_into_widget(self, widget, path, push_history=True):
        if not path or (not is_this_pc_path(path) and not os.path.isdir(path)):
            return
        norm_path = normalize_nav_path(path)
        meta = self._resource_meta(widget)
        if meta.get("pinned"):
            cur = normalize_nav_path(meta.get("path") or "")
            if cur != norm_path:
                self._open_resource_tab(path, select=True)
                return
        meta["path"] = norm_path
        meta["loaded"] = False
        meta["stale"] = False
        if is_this_pc_path(norm_path):
            mode = "tiles"
            if self.config_manager is not None:
                try:
                    mode = self.config_manager.get("this_pc_view_mode", "tiles") or "tiles"
                except Exception:
                    mode = "tiles"
            meta["view_mode"] = normalize_explorer_view_mode(mode)
        if push_history:
            self._push_history(widget, meta["path"])
        widget.set_current_dir(meta["path"])
        widget.load_files([])
        tidx = self.resource_tabs.indexOf(widget)
        if tidx >= 0:
            self.resource_tabs.setTabText(tidx, self._tab_title_for_widget(widget))
        if widget is self._current_resource_widget():
            self.current_path = meta["path"]
            self.selected_path = self.current_path
            self._update_path_bar(self.current_path)
            self.path_changed.emit(self.current_path)
            self.selection_changed.emit(self.current_path)
        self.file_count_changed.emit(self.get_visible_count())
        self._start_resource_load(widget, meta["path"])

    def _on_resource_tab_close_requested(self, index):
        if self.resource_tabs.count() <= 1:
            return
        widget = self.resource_tabs.widget(index)
        self.resource_tabs.removeTab(index)
        self._resource_tabs_meta.pop(widget, None)
        if widget is not None:
            widget.deleteLater()
        current = self._current_resource_widget()
        if current is not None:
            self.current_path = self._resource_meta(current)["path"]
        self._refresh_tab_colors()
        self.file_count_changed.emit(self.get_visible_count())

    def _start_resource_load(self, widget, path: str):
        self._load_generation += 1
        generation = self._load_generation
        thread = QThread(self)
        worker = ResourceLoadWorker(generation, path, self._show_hidden, self.resource_service)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        self._pending_load_widgets[generation] = widget
        worker.finished.connect(self._on_resource_worker_finished, Qt.ConnectionType.QueuedConnection)
        worker.finished.connect(thread.quit)
        worker.finished.connect(lambda *args, w=worker: self._load_workers.remove(w) if w in self._load_workers else None)
        worker.finished.connect(worker.deleteLater)
        thread.finished.connect(lambda t=thread: self._load_threads.remove(t) if t in self._load_threads else None)
        thread.finished.connect(thread.deleteLater)
        self._load_threads.append(thread)
        self._load_workers.append(worker)
        thread.start()

    def _on_resource_worker_finished(self, generation: int, files, path: str, error: str, elapsed_ms: float):
        widget = self._pending_load_widgets.pop(generation, None)
        self._on_resource_load_finished(generation, files, path, error, elapsed_ms, widget)

    def _on_resource_load_finished(self, generation: int, files, path: str, error: str, elapsed_ms: float, widget):
        if generation != self._load_generation or widget is None:
            return
        if self.resource_tabs.indexOf(widget) < 0:
            return
        if error:
            files = []
        widget.set_current_dir(path)
        meta = self._resource_meta(widget)
        vm = normalize_explorer_view_mode(meta.get("view_mode") or widget.current_view_mode or "detail")
        # 先应用视图模式再装载数据，避免 load_files 之后 set_view_mode 短暂「全部列显示」触发列宽被 Qt 重置
        widget.set_view_mode(vm)
        meta["view_mode"] = widget.current_view_mode
        widget.load_files(files)
        if is_this_pc_path(path):
            widget.set_group_by("virtual_group", Qt.SortOrder.AscendingOrder)
        elif getattr(widget, "get_group_state", lambda: {})().get("key") == "virtual_group":
            widget.set_group_by("", Qt.SortOrder.AscendingOrder)
        meta["loaded"] = True
        # 名称筛选以各标签页控件为准，避免每次刷新目录用 meta 覆盖用户正在输入的内容
        if widget is self._current_resource_widget():
            self._view_mode = widget.current_view_mode
        self.file_count_changed.emit(self.get_visible_count())
        if self.metrics is not None:
            self.metrics.record("directory_first_paint", path=path, elapsed_ms=elapsed_ms, count=len(files), error=error)
            if len(files) >= 10000:
                self.metrics.record("large_directory_10k_ready", path=path, elapsed_ms=elapsed_ms, count=len(files))

    def stop_background_loads(self):
        self._load_generation += 1
        self._pending_load_widgets.clear()
        if hasattr(self.path_edit, "stop_background_loads"):
            self.path_edit.stop_background_loads()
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

    def _on_preview_tab_close_requested(self, index):
        if index <= 0:
            return
        widget = self.preview_tabs.widget(index)
        self.preview_tabs.removeTab(index)
        if widget is not None:
            widget.deleteLater()
        self.file_count_changed.emit(self.get_visible_count())
