from PySide6.QtCore import Signal
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget


class _NoopProjectStats:
    def clear_cache(self):
        pass


class PropertyPanel(QWidget):
    """右侧面板占位；语义编辑通过快捷键对话框完成。"""

    metadata_changed = Signal(str)

    def __init__(self, parent=None, metadata_service=None):
        super().__init__(parent)
        self.metadata_service = metadata_service
        self.current_path = ""
        self.project_stats_service = _NoopProjectStats()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        label = QLabel(
            "右侧面板暂不承载编辑功能。\n"
            "• 标签：Alt+Q\n"
            "• 结构化属性：Alt+W\n"
            "• 项目收藏内的真实名 / 显示名：Alt+E"
        )
        label.setWordWrap(True)
        layout.addWidget(label)
        layout.addStretch(1)

    def load_resource(self, path: str):
        self.current_path = path or ""

    def clear_panel(self):
        self.current_path = ""

    def refresh_bundle_types(self):
        pass

    def refresh_tag_library(self):
        pass

    def _open_preview_dialog(self):
        pass
