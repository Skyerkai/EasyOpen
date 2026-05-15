from PySide6.QtCore import QThread, Signal
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).parent.parent))
from services.project_stats_service import ProjectStatsService


class ProjectStatsWorker(QThread):
    """后台项目统计线程。"""

    stats_ready = Signal(str, dict)

    def __init__(self, project_root: str, metadata_service=None, parent=None):
        super().__init__(parent)
        self.project_root = project_root
        self.metadata_service = metadata_service

    def run(self):
        service = ProjectStatsService(self.metadata_service)
        result = service.deep_summarize_project(self.project_root)
        self.stats_ready.emit(self.project_root, result)
