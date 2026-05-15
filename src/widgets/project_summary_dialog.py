import os
from pathlib import Path

from PySide6.QtWidgets import QDialog, QVBoxLayout, QTableWidget, QTableWidgetItem, QPushButton

import sys
sys.path.insert(0, str(Path(__file__).parent.parent))
from utils.resource_visibility import is_hidden_resource_name
from services.project_stats_service import ProjectStatsService


class ProjectSummaryDialog(QDialog):
    """项目汇总视图（V0.3.12：使用轻量级统计，避免深层扫描卡顿）。"""

    def __init__(self, workspace_root: str, metadata_service=None, parent=None):
        super().__init__(parent)
        self.workspace_root = workspace_root
        self.metadata_service = metadata_service
        self.stats_service = ProjectStatsService(metadata_service)
        self.setWindowTitle("项目汇总")
        self.resize(760, 500)
        self._setup_ui()
        self._load_projects()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["项目显示名", "真实目录名", "一级文件夹数", "一级文件数", "带标签/包对象数"])
        self.table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(self.table)
        close_button = QPushButton("关闭")
        close_button.clicked.connect(self.accept)
        layout.addWidget(close_button)

    def _load_projects(self):
        if not self.workspace_root or not os.path.isdir(self.workspace_root):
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
                self.table.setItem(row, col, QTableWidgetItem(value))
