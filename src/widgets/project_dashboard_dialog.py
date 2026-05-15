import os
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QTableWidget,
    QTableWidgetItem,
    QLabel,
    QPushButton,
    QSplitter,
    QWidget,
    QLineEdit,
    QTextEdit,
    QTabWidget,
    QFrame,
    QHeaderView,
)

import sys
sys.path.insert(0, str(Path(__file__).parent.parent))
from utils.resource_visibility import is_hidden_resource_name
from services.project_stats_service import ProjectStatsService
from services.project_stats_worker import ProjectStatsWorker


class MetricCard(QFrame):
    """工作台指标卡片。"""

    def __init__(self, title: str, parent=None):
        super().__init__(parent)
        self.setFrameShape(QFrame.StyledPanel)
        self.setStyleSheet(
            "QFrame {background: #fafbfc; border: 1px solid #d8dde6; border-radius: 6px;}"
            "QLabel#metricTitle {color: #58606e; font-size: 12px;}"
            "QLabel#metricValue {font-size: 20px; font-weight: 600; color: #1f2937;}"
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(2)
        self.title_label = QLabel(title)
        self.title_label.setObjectName("metricTitle")
        self.value_label = QLabel("-")
        self.value_label.setObjectName("metricValue")
        layout.addWidget(self.title_label)
        layout.addWidget(self.value_label)

    def set_value(self, value):
        self.value_label.setText(str(value))


class ProjectDashboardDialog(QDialog):
    """V0.3.14 项目级工作台首页。

    设计目标：
    - 打开即显示项目列表与快速摘要；
    - 深度统计放到后台线程；
    - 用类级缓存避免重复扫描；
    - 对大项目采用限时扫描，保证界面响应速度。
    """

    def __init__(self, workspace_root: str, metadata_service=None, file_index_service=None, parent=None, project_paths=None):
        super().__init__(parent)
        self.workspace_root = workspace_root
        self.favorite_project_paths = [os.path.abspath(path) for path in (project_paths or []) if path and os.path.isdir(path)]
        self.metadata_service = metadata_service
        self.file_index_service = file_index_service
        self.stats_service = ProjectStatsService(metadata_service)
        self._worker = None
        self._current_project_path = ""
        self._project_paths = []
        self.setWindowTitle("项目仪表盘")
        self.resize(1200, 760)
        self._setup_ui()
        self._load_projects()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        title = QLabel("项目仪表盘")
        title.setStyleSheet("font-size: 20px; font-weight: 600;")
        subtitle = QLabel("面向左侧项目收藏的项目级概览页：项目列表来自用户收藏，不再按工作区一级目录推断。")
        subtitle.setStyleSheet("color: #666;")
        layout.addWidget(title)
        layout.addWidget(subtitle)

        top_row = QHBoxLayout()
        self.workspace_label = QLabel(f"项目收藏数：{len(self.favorite_project_paths)}")
        self.workspace_label.setWordWrap(True)
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("筛选项目（按显示名或真实目录名）...")
        self.search_edit.textChanged.connect(self._apply_project_filter)
        self.refresh_button = QPushButton("刷新当前项目")
        self.refresh_all_button = QPushButton("重载项目列表")
        self.close_button = QPushButton("关闭")
        self.refresh_button.clicked.connect(self._refresh_current)
        self.refresh_all_button.clicked.connect(self._reload_all)
        self.close_button.clicked.connect(self.accept)
        top_row.addWidget(self.workspace_label, 1)
        top_row.addWidget(self.search_edit, 1)
        top_row.addWidget(self.refresh_button)
        top_row.addWidget(self.refresh_all_button)
        top_row.addWidget(self.close_button)
        layout.addLayout(top_row)

        splitter = QSplitter(Qt.Horizontal, self)
        layout.addWidget(splitter, 1)

        # Left panel: project list
        left = QWidget(splitter)
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        self.project_count_label = QLabel("项目数：0")
        left_layout.addWidget(self.project_count_label)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["项目", "一级目录", "一级文件", "标签/包"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeToContents)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setSelectionMode(QTableWidget.SingleSelection)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.cellClicked.connect(self._on_row_selected)
        self.table.cellDoubleClicked.connect(self._on_row_selected)
        left_layout.addWidget(self.table)

        # Right panel: workbench home
        right = QWidget(splitter)
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)

        self.project_title_label = QLabel("请选择一个项目")
        self.project_title_label.setStyleSheet("font-size: 18px; font-weight: 600;")
        self.project_path_label = QLabel("-")
        self.project_path_label.setWordWrap(True)
        self.project_path_label.setStyleSheet("color: #666;")
        self.scan_state_label = QLabel("打开后将先显示快速摘要，深度统计在后台补充。")
        self.scan_state_label.setWordWrap(True)
        self.scan_state_label.setStyleSheet("color: #4b5563;")
        right_layout.addWidget(self.project_title_label)
        right_layout.addWidget(self.project_path_label)
        right_layout.addWidget(self.scan_state_label)

        cards_row = QHBoxLayout()
        cards_row.setSpacing(8)
        self.card_shallow = MetricCard("一级资源")
        self.card_deep = MetricCard("深度资源")
        self.card_tags = MetricCard("标签对象")
        self.card_bundles = MetricCard("包对象")
        self.card_state = MetricCard("统计状态")
        cards_row.addWidget(self.card_shallow)
        cards_row.addWidget(self.card_deep)
        cards_row.addWidget(self.card_tags)
        cards_row.addWidget(self.card_bundles)
        cards_row.addWidget(self.card_state)
        right_layout.addLayout(cards_row)

        self.tabs = QTabWidget()
        self.overview_edit = QTextEdit()
        self.overview_edit.setReadOnly(True)
        self.tag_table = QTableWidget(0, 2)
        self.tag_table.setHorizontalHeaderLabels(["标签", "数量"])
        self.tag_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.tag_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.tag_table.verticalHeader().setVisible(False)
        self.tag_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.bundle_table = QTableWidget(0, 2)
        self.bundle_table.setHorizontalHeaderLabels(["包类型", "数量"])
        self.bundle_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.bundle_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.bundle_table.verticalHeader().setVisible(False)
        self.bundle_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.recent_table = QTableWidget(0, 2)
        self.recent_table.setHorizontalHeaderLabels(["资源", "时间"])
        self.recent_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.recent_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.recent_table.verticalHeader().setVisible(False)
        self.recent_table.setEditTriggers(QTableWidget.NoEditTriggers)

        index_search_widget = QWidget()
        index_search_layout = QVBoxLayout(index_search_widget)
        index_search_layout.setContentsMargins(0, 0, 0, 0)
        index_search_top = QHBoxLayout()
        self.index_search_edit = QLineEdit()
        self.index_search_edit.setPlaceholderText("全局索引搜索：输入文件名、扩展名或路径片段...")
        self.index_search_edit.textChanged.connect(self._search_index)
        self.index_rescan_button = QPushButton("重新索引")
        self.index_rescan_button.clicked.connect(self._request_index_rescan)
        index_search_top.addWidget(self.index_search_edit, 1)
        index_search_top.addWidget(self.index_rescan_button)
        index_search_layout.addLayout(index_search_top)
        self.index_table = QTableWidget(0, 3)
        self.index_table.setHorizontalHeaderLabels(["名称", "类型", "路径"])
        self.index_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.index_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.index_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.index_table.verticalHeader().setVisible(False)
        self.index_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.index_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.index_table.cellDoubleClicked.connect(self._open_index_result)
        index_search_layout.addWidget(self.index_table, 1)

        self.tabs.addTab(self.overview_edit, "概览")
        self.tabs.addTab(self.tag_table, "标签分布")
        self.tabs.addTab(self.bundle_table, "包类型")
        self.tabs.addTab(self.recent_table, "最近更新")
        self.tabs.addTab(index_search_widget, "全局搜索")
        right_layout.addWidget(self.tabs, 1)

        splitter.setStretchFactor(0, 4)
        splitter.setStretchFactor(1, 6)

    def _request_index_rescan(self):
        if self.file_index_service is not None:
            self.file_index_service.request_rescan()
            self._search_index(self.index_search_edit.text())

    def _search_index(self, text: str):
        rows = self.file_index_service.search(text, limit=200) if self.file_index_service is not None else []
        self.index_table.setRowCount(len(rows))
        for row, (path, name, is_folder) in enumerate(rows):
            type_text = "文件夹" if is_folder else (os.path.splitext(path)[1] or "文件")
            for col, value in enumerate([name, type_text, path]):
                item = QTableWidgetItem(value)
                item.setToolTip(path)
                item.setData(Qt.UserRole, path)
                self.index_table.setItem(row, col, item)

    def _open_index_result(self, row: int, _column: int):
        item = self.index_table.item(row, 0)
        if item is None:
            return
        path = item.data(Qt.UserRole)
        if path and os.path.exists(path):
            os.startfile(path)

    def _iter_projects(self):
        return sorted(
            [
                path for path in self.favorite_project_paths
                if os.path.isdir(path) and not is_hidden_resource_name(os.path.basename(path))
            ],
            key=lambda path: os.path.basename(path).lower(),
        )

    def _load_projects(self):
        self._project_paths = self._iter_projects()
        self.project_count_label.setText(f"项目数：{len(self._project_paths)}")
        self.table.setRowCount(len(self._project_paths))
        for row, project_path in enumerate(self._project_paths):
            summary = self.stats_service.summarize_project(project_path)
            values = [
                summary.get("project_display_name", os.path.basename(project_path)),
                str(summary.get("folder_count", 0)),
                str(summary.get("file_count", 0)),
                f"{summary.get('tagged_count', 0)}/{summary.get('bundle_count', 0)}",
            ]
            for col, value in enumerate(values):
                item = QTableWidgetItem(value)
                if col == 0:
                    item.setData(Qt.UserRole, project_path)
                    item.setToolTip(project_path)
                self.table.setItem(row, col, item)
        self._apply_project_filter(self.search_edit.text())
        if self._project_paths:
            self.table.selectRow(0)
            self._show_project(self._project_paths[0])
        else:
            self._clear_detail()

    def _reload_all(self):
        self.stats_service.clear_cache()
        self._load_projects()

    def _apply_project_filter(self, text: str):
        keyword = (text or "").strip().lower()
        visible_count = 0
        for row in range(self.table.rowCount()):
            project_item = self.table.item(row, 0)
            if project_item is None:
                continue
            project_path = project_item.data(Qt.UserRole) or ""
            display_name = project_item.text().lower()
            real_name = os.path.basename(project_path).lower()
            visible = (not keyword) or (keyword in display_name) or (keyword in real_name)
            self.table.setRowHidden(row, not visible)
            if visible:
                visible_count += 1
        self.project_count_label.setText(f"项目数：{visible_count}/{len(self._project_paths)}")

    def _on_row_selected(self, row: int, _column: int):
        item = self.table.item(row, 0)
        if item is None:
            return
        project_path = item.data(Qt.UserRole)
        if project_path:
            self._show_project(project_path)

    def _clear_detail(self):
        self._current_project_path = ""
        self.project_title_label.setText("当前工作区下暂无子项目")
        self.project_path_label.setText("-")
        self.scan_state_label.setText("-")
        for card in (self.card_shallow, self.card_deep, self.card_tags, self.card_bundles, self.card_state):
            card.set_value("-")
        self.overview_edit.setPlainText("")
        self._fill_distribution_table(self.tag_table, {})
        self._fill_distribution_table(self.bundle_table, {})
        self._fill_recent_table([])

    def _show_project(self, project_path: str):
        self._current_project_path = project_path
        quick = self.stats_service.summarize_project(project_path)
        display_name = quick.get("project_display_name", os.path.basename(project_path))
        self.project_title_label.setText(display_name)
        self.project_path_label.setText(project_path)
        self.scan_state_label.setText("已加载快速摘要；正在后台加载深度统计…")
        self.card_shallow.set_value(f"{quick.get('folder_count', 0)} 目录 / {quick.get('file_count', 0)} 文件")
        self.card_deep.set_value("统计中…")
        self.card_tags.set_value(quick.get("tagged_count", 0))
        self.card_bundles.set_value(quick.get("bundle_count", 0))
        self.card_state.set_value("快速")

        overview_lines = [
            f"项目显示名：{display_name}",
            f"项目真实目录：{quick.get('real_name', os.path.basename(project_path))}",
            f"一级资源摘要：{quick.get('summary_text', '-')}",
            f"一级层最近更新：{quick.get('recent_display', '无')}",
            "",
            "说明：为了提升大项目响应速度，工作台会先显示一级快速摘要，再在后台补充深度统计结果。",
        ]
        self.overview_edit.setPlainText("\n".join(overview_lines))
        self._fill_distribution_table(self.tag_table, quick.get("tag_distribution", {}))
        self._fill_distribution_table(self.bundle_table, quick.get("bundle_distribution", {}))
        self._fill_recent_table(quick.get("recent_items", []))
        self._start_worker(project_path)

    def _fill_distribution_table(self, table: QTableWidget, data: dict):
        items = sorted((data or {}).items(), key=lambda x: (-x[1], x[0]))
        table.setRowCount(len(items))
        for row, (name, count) in enumerate(items):
            table.setItem(row, 0, QTableWidgetItem(str(name)))
            table.setItem(row, 1, QTableWidgetItem(str(count)))

    def _fill_recent_table(self, rows):
        rows = rows or []
        self.recent_table.setRowCount(len(rows))
        for row, item in enumerate(rows):
            if isinstance(item, dict):
                name = item.get("name", "")
                text_time = item.get("time", "-")
                path = item.get("path", "")
            else:
                name = str(item)
                text_time = "-"
                path = ""
            name_item = QTableWidgetItem(name)
            if path:
                name_item.setToolTip(path)
            self.recent_table.setItem(row, 0, name_item)
            self.recent_table.setItem(row, 1, QTableWidgetItem(text_time))

    def _start_worker(self, project_path: str):
        if self._worker is not None:
            self._worker.quit()
            self._worker.wait(120)
        self._worker = ProjectStatsWorker(project_path, metadata_service=self.metadata_service, parent=self)
        self._worker.stats_ready.connect(self._on_stats_ready)
        self._worker.start()

    def _on_stats_ready(self, project_root: str, stats: dict):
        if not self._current_project_path or os.path.abspath(project_root) != os.path.abspath(self._current_project_path):
            return
        quick = self.stats_service.summarize_project(project_root)
        partial = bool(stats.get("partial", False))
        note = stats.get("scan_note", "")
        self.scan_state_label.setText(
            f"后台统计完成：扫描 {stats.get('sampled_entries', 0)} 项，耗时 {stats.get('scan_seconds', 0)} s。{note}"
        )
        deep_folder = stats.get("deep_folder_count", 0)
        deep_file = stats.get("deep_file_count", 0)
        self.card_deep.set_value(f"{deep_folder} 目录 / {deep_file} 文件")
        self.card_tags.set_value(stats.get("tagged_count", quick.get("tagged_count", 0)))
        self.card_bundles.set_value(stats.get("bundle_count", quick.get("bundle_count", 0)))
        self.card_state.set_value("估算" if partial else "完整")

        overview_lines = [
            f"项目显示名：{quick.get('project_display_name', os.path.basename(project_root))}",
            f"项目真实目录：{quick.get('real_name', os.path.basename(project_root))}",
            f"一级资源摘要：{quick.get('summary_text', '-')}",
            f"深度统计：目录 {deep_folder} 个；文件 {deep_file} 个",
            f"标签对象：{stats.get('tagged_count', quick.get('tagged_count', 0))} 个；包对象：{stats.get('bundle_count', quick.get('bundle_count', 0))} 个",
            f"扫描状态：{'快速估算' if partial else '完整统计'}",
            f"最近更新：{quick.get('recent_display', '无')}",
            "",
            note,
        ]
        self.overview_edit.setPlainText("\n".join(overview_lines))
        self._fill_distribution_table(self.tag_table, stats.get("tag_distribution", {}))
        self._fill_distribution_table(self.bundle_table, stats.get("bundle_distribution", {}))
        self._fill_recent_table(stats.get("recent_update_rows", []))

    def _refresh_current(self):
        if self._current_project_path:
            self.stats_service.clear_cache(self._current_project_path)
            self._show_project(self._current_project_path)
        else:
            self._reload_all()
