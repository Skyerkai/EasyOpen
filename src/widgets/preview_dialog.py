import os

from PySide6.QtWidgets import QDialog, QLabel, QVBoxLayout

from services.preview_service import PreviewService


class PreviewDialog(QDialog):
    """Popup preview window for the selected resource."""

    def __init__(self, file_path: str, parent=None):
        super().__init__(parent)
        self.file_path = file_path
        self.setWindowTitle(f"预览 - {os.path.basename(file_path)}")
        self.resize(900, 680)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)

        if not file_path or not os.path.isfile(file_path):
            label = QLabel("当前选择不是可预览文件。")
            label.setStyleSheet("color: #6b7280;")
            layout.addWidget(label)
            return

        self.preview_service = PreviewService(self)
        layout.addWidget(self.preview_service.get_widget(), 1)
        if not self.preview_service.preview_file(file_path):
            self.preview_service.no_preview_label.setText("该文件类型暂不支持内置预览，可使用右键菜单中的打开方式。")
