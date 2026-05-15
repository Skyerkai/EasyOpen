from PySide6.QtWidgets import QDialog, QVBoxLayout, QTreeWidget, QTreeWidgetItem, QDialogButtonBox
from PySide6.QtCore import Qt


class TagLibrarySelectDialog(QDialog):
    """标签库多选对话框。"""

    def __init__(self, metadata_service, selected_tags=None, parent=None):
        super().__init__(parent)
        self.metadata_service = metadata_service
        self.selected_tags = set(selected_tags or [])
        self.setWindowTitle("从标签库选择")
        self.resize(460, 520)
        self._setup_ui()
        self._load_tree()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setSelectionMode(QTreeWidget.SelectionMode.MultiSelection)
        layout.addWidget(self.tree)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _load_tree(self):
        self.tree.clear()
        items_by_path = {}
        for tag in sorted(self.metadata_service.get_tag_registry().keys()):
            parts = tag.split('/')
            current_path = []
            parent_item = None
            for idx, part in enumerate(parts):
                current_path.append(part)
                joined = '/'.join(current_path)
                if joined not in items_by_path:
                    item = QTreeWidgetItem(parent_item or self.tree)
                    item.setText(0, part)
                    item.setData(0, Qt.ItemDataRole.UserRole, joined)
                    items_by_path[joined] = item
                parent_item = items_by_path[joined]
            if tag in self.selected_tags:
                parent_item.setSelected(True)

    def get_selected_tags(self):
        result = []
        for item in self.tree.selectedItems():
            value = item.data(0, Qt.ItemDataRole.UserRole)
            if value:
                result.append(value)
        return sorted(set(result))
