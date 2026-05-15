import os
from pathlib import Path

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QWidget, QVBoxLayout, QTableWidget, QTableWidgetItem, QLabel

import sys
sys.path.insert(0, str(Path(__file__).parent.parent))
from utils.resource_visibility import is_hidden_resource_name
from services.project_stats_service import ProjectStatsService


class ProjectOverviewWidget(QWidget):
    """中间区域的项目概览视图（V0.3.12：使用轻量级项目统计）。"""

    project_selected = Signal(str)

    def __init__(self, metadata_service=None, parent=None):
        super().__init__(parent)
        self.metadata_service = metadata_service
        self.stats_service = ProjectStatsService(metadata_service)
        self.workspace_root = ""
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        self.title_label = QLabel("项目概览")
        layout.addWidget(self.title_label)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["项目", "真实目录", "一级文件夹数", "一级文件数", "带标签/包对象数"])
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.cellDoubleClicked.connect(self._on_cell_activated)
        self.table.cellClicked.connect(self._on_cell_activated)
        layout.addWidget(self.table)

    def set_workspace_root(self, workspace_root: str):
        self.workspace_root = workspace_root or ""
        self.stats_service.clear_cache()
        self.reload()

    def reload(self):
        if not self.workspace_root or not os.path.isdir(self.workspace_root):
            self.table.setRowCount(0)
            return
        projects = []
        for entry in sorted(os.listdir(self.workspace_root), key=lambda x: x.lower()):
            if is_hidden_resource_name(entry):
                continue
            full_path = os.path.join(self.workspace_root, entry)
            if os.path.isdir(full_path):
                projects.append(full_path)
        self.table.setRowCount(len(projects))
        for row, project_path in enumerate(projects):
            summary = self.stats_service.summarize_project(project_path)
            values = [
                summary["project_display_name"],
                summary["real_name"],
                str(summary["folder_count"]),
                str(summary["file_count"]),
                str(summary["tagged_count"] + summary["bundle_count"]),
            ]
            for col, value in enumerate(values):
                item = QTableWidgetItem(value)
                if col == 0:
                    item.setData(32, project_path)
                self.table.setItem(row, col, item)

    def _on_cell_activated(self, row: int, _column: int):
        item = self.table.item(row, 0)
        if item is None:
            return
        path = item.data(32)
        if path:
            self.project_selected.emit(path)
