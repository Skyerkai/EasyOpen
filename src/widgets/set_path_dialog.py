from pathlib import Path

from PySide6.QtWidgets import (
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QFileDialog,
    QListWidget,
    QMessageBox,
    QGroupBox,
)


def compress_path(path: str, max_len: int = 56) -> str:
    if len(path) <= max_len:
        return path
    return path[:24] + " ... " + path[-24:]


class SetPathDialog(QDialog):
    """设置工作区路径对话框，并提供元数据导入/导出/备份入口。"""

    def __init__(self, current_path: str = "", config_manager=None, metadata_service=None, parent=None):
        super().__init__(parent)
        self.current_path = current_path or ""
        self.config_manager = config_manager
        self.metadata_service = metadata_service
        self.selected_path = current_path or ""
        self.setWindowTitle("设置工作区路径")
        self.resize(760, 520)
        self._setup_ui()
        self._load_recent_paths()
        self._refresh_metadata_info()

    def _setup_ui(self):
        layout = QVBoxLayout(self)

        current_group = QGroupBox("当前工作区")
        current_layout = QVBoxLayout(current_group)
        self.current_path_label = QLabel(self.current_path or "未设置")
        self.current_path_label.setWordWrap(True)
        current_layout.addWidget(self.current_path_label)
        layout.addWidget(current_group)

        select_group = QGroupBox("选择工作区路径")
        select_layout = QHBoxLayout(select_group)
        self.path_edit = QLineEdit(self.selected_path)
        self.browse_button = QPushButton("浏览...")
        self.use_recent_button = QPushButton("使用所选最近路径")
        select_layout.addWidget(self.path_edit, 1)
        select_layout.addWidget(self.browse_button)
        select_layout.addWidget(self.use_recent_button)
        layout.addWidget(select_group)

        recent_group = QGroupBox("最近使用路径")
        recent_layout = QVBoxLayout(recent_group)
        self.recent_list = QListWidget()
        recent_layout.addWidget(self.recent_list)
        layout.addWidget(recent_group)

        meta_group = QGroupBox("工作区元数据")
        meta_layout = QVBoxLayout(meta_group)
        self.metadata_path_label = QLabel("-")
        self.metadata_path_label.setWordWrap(True)
        meta_layout.addWidget(self.metadata_path_label)
        meta_btn_row = QHBoxLayout()
        self.export_button = QPushButton("导出元数据")
        self.import_button = QPushButton("导入元数据")
        self.backup_button = QPushButton("备份元数据")
        meta_btn_row.addWidget(self.export_button)
        meta_btn_row.addWidget(self.import_button)
        meta_btn_row.addWidget(self.backup_button)
        meta_layout.addLayout(meta_btn_row)
        layout.addWidget(meta_group)

        bottom = QHBoxLayout()
        bottom.addStretch(1)
        self.ok_button = QPushButton("确定")
        self.cancel_button = QPushButton("取消")
        bottom.addWidget(self.ok_button)
        bottom.addWidget(self.cancel_button)
        layout.addLayout(bottom)

        self.browse_button.clicked.connect(self._browse_folder)
        self.use_recent_button.clicked.connect(self._use_recent)
        self.ok_button.clicked.connect(self.accept)
        self.cancel_button.clicked.connect(self.reject)
        self.export_button.clicked.connect(self._export_metadata)
        self.import_button.clicked.connect(self._import_metadata)
        self.backup_button.clicked.connect(self._backup_metadata)

    def _load_recent_paths(self):
        recent_paths = []
        if self.config_manager is not None:
            recent_paths = self.config_manager.get("recent_workspace_paths", []) or []
        self.recent_list.clear()
        for path in recent_paths:
            item_text = compress_path(path)
            self.recent_list.addItem(item_text)
            self.recent_list.item(self.recent_list.count() - 1).setData(32, path)

    def _refresh_metadata_info(self):
        if self.metadata_service is None:
            self.metadata_path_label.setText("未连接元数据服务")
            return
        self.metadata_path_label.setText(self.metadata_service.get_metadata_path())

    def _browse_folder(self):
        path = QFileDialog.getExistingDirectory(self, "选择工作区路径", self.path_edit.text() or self.current_path or str(Path.home()))
        if path:
            self.path_edit.setText(path)
            self.selected_path = path

    def _use_recent(self):
        item = self.recent_list.currentItem()
        if item is None:
            return
        full_path = item.data(32) or item.text()
        self.path_edit.setText(full_path)
        self.selected_path = full_path

    def _export_metadata(self):
        if self.metadata_service is None:
            return
        target, _ = QFileDialog.getSaveFileName(self, "导出元数据", "resource_metadata_export.json", "JSON Files (*.json)")
        if not target:
            return
        ok = self.metadata_service.export_metadata(target)
        QMessageBox.information(self, "导出元数据", "导出成功" if ok else "导出失败")

    def _import_metadata(self):
        if self.metadata_service is None:
            return
        source, _ = QFileDialog.getOpenFileName(self, "导入元数据", "", "JSON Files (*.json)")
        if not source:
            return
        ok = self.metadata_service.import_metadata(source)
        self._refresh_metadata_info()
        QMessageBox.information(self, "导入元数据", "导入成功" if ok else "导入失败")

    def _backup_metadata(self):
        if self.metadata_service is None:
            return
        backup_path = self.metadata_service.backup_metadata()
        QMessageBox.information(self, "备份元数据", backup_path or "备份失败")

    def get_selected_path(self):
        return self.path_edit.text().strip()
