from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QColorDialog,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QInputDialog,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
)


class ProjectCategoryManagerDialog(QDialog):
    def __init__(self, metadata_service, parent=None):
        super().__init__(parent)
        self.metadata_service = metadata_service
        self.setWindowTitle("项目分类管理")
        self.resize(420, 420)
        self._setup_ui()
        self._load()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        self.list_widget = QListWidget()
        self.list_widget.setDragDropMode(QListWidget.InternalMove)
        layout.addWidget(self.list_widget, 1)

        row = QHBoxLayout()
        for text, slot in [
            ("新增", self._add),
            ("重命名", self._rename),
            ("颜色", self._color),
            ("删除", self._delete),
            ("上移", lambda: self._move(-1)),
            ("下移", lambda: self._move(1)),
        ]:
            button = QPushButton(text)
            button.clicked.connect(slot)
            row.addWidget(button)
        layout.addLayout(row)

        box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        box.accepted.connect(self._accept)
        box.rejected.connect(self.reject)
        layout.addWidget(box)

    def _load(self):
        self.list_widget.clear()
        for name, definition in self.metadata_service.get_project_categories().items():
            self._add_item(name, definition.get("color", ""))

    def _add_item(self, name, color=""):
        item = QListWidgetItem(name)
        item.setData(256, color or "")
        if color:
            item.setBackground(QColor(color).lighter(155))
        self.list_widget.addItem(item)

    def _current_item(self):
        return self.list_widget.currentItem()

    def _add(self):
        name, ok = QInputDialog.getText(self, "新增分类", "分类名称:")
        if ok and name.strip():
            self._add_item(name.strip(), "#e8f1ff")

    def _rename(self):
        item = self._current_item()
        if item is None:
            return
        name, ok = QInputDialog.getText(self, "重命名分类", "分类名称:", text=item.text())
        if ok and name.strip():
            item.setText(name.strip())

    def _color(self):
        item = self._current_item()
        if item is None:
            return
        color = QColorDialog.getColor(QColor(item.data(256) or "#e8f1ff"), self, "分类颜色")
        if color.isValid():
            item.setData(256, color.name())
            item.setBackground(color.lighter(155))

    def _delete(self):
        row = self.list_widget.currentRow()
        if row >= 0:
            self.list_widget.takeItem(row)

    def _move(self, delta):
        row = self.list_widget.currentRow()
        if row < 0:
            return
        new_row = max(0, min(self.list_widget.count() - 1, row + delta))
        if new_row == row:
            return
        item = self.list_widget.takeItem(row)
        self.list_widget.insertItem(new_row, item)
        self.list_widget.setCurrentRow(new_row)

    def _accept(self):
        categories = []
        for row in range(self.list_widget.count()):
            item = self.list_widget.item(row)
            categories.append({"name": item.text(), "color": item.data(256) or ""})
        self.metadata_service.set_project_categories(categories)
        self.accept()
