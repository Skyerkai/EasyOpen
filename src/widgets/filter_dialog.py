from PySide6.QtWidgets import (
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QFormLayout,
    QLineEdit,
    QCheckBox,
    QComboBox,
    QPushButton,
    QGroupBox,
)
from PySide6.QtCore import Signal


class FilterDialog(QDialog):
    """文件过滤对话框（V0.3.2：补齐标签/包类型/排序过滤）。"""

    filter_applied = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("文件过滤")
        self.setMinimumWidth(460)
        self._setup_ui()
        self._setup_connections()

    def _setup_ui(self):
        layout = QVBoxLayout(self)

        name_group = QGroupBox("名称过滤")
        name_layout = QFormLayout()
        self._name_edit = QLineEdit()
        self._name_edit.setPlaceholderText("输入文件名或显示名...")
        name_layout.addRow("名称:", self._name_edit)
        name_group.setLayout(name_layout)
        layout.addWidget(name_group)

        type_group = QGroupBox("类型过滤")
        type_layout = QFormLayout()
        self._type_combo = QComboBox()
        self._type_combo.addItems(["全部", "文件夹", "文件"])
        self._extension_edit = QLineEdit()
        self._extension_edit.setPlaceholderText("例如: txt, pdf, jpg")
        self._bundle_combo = QComboBox()
        self._bundle_combo.addItem("全部", "")
        type_layout.addRow("文件类型:", self._type_combo)
        type_layout.addRow("扩展名:", self._extension_edit)
        type_layout.addRow("包类型:", self._bundle_combo)
        type_group.setLayout(type_layout)
        layout.addWidget(type_group)

        tag_group = QGroupBox("标签过滤")
        tag_layout = QFormLayout()
        self._tags_edit = QLineEdit()
        self._tags_edit.setPlaceholderText("多个标签用逗号分隔")
        tag_layout.addRow("标签:", self._tags_edit)
        tag_group.setLayout(tag_layout)
        layout.addWidget(tag_group)

        sort_group = QGroupBox("排序")
        sort_layout = QFormLayout()
        self._sort_mode_combo = QComboBox()
        self._sort_mode_combo.addItem("按名称", "name")
        self._sort_mode_combo.addItem("按主标签", "tag")
        self._sort_mode_combo.addItem("按包类型", "bundle_type")
        self._sort_order_combo = QComboBox()
        self._sort_order_combo.addItem("升序", "asc")
        self._sort_order_combo.addItem("降序", "desc")
        sort_layout.addRow("排序方式:", self._sort_mode_combo)
        sort_layout.addRow("排序顺序:", self._sort_order_combo)
        sort_group.setLayout(sort_layout)
        layout.addWidget(sort_group)

        option_group = QGroupBox("选项")
        option_layout = QVBoxLayout()
        self._show_hidden_check = QCheckBox("显示隐藏文件")
        self._show_hidden_check.setChecked(False)
        option_layout.addWidget(self._show_hidden_check)
        self._case_sensitive_check = QCheckBox("区分大小写")
        self._case_sensitive_check.setChecked(False)
        option_layout.addWidget(self._case_sensitive_check)
        option_group.setLayout(option_layout)
        layout.addWidget(option_group)

        button_layout = QHBoxLayout()
        button_layout.addStretch()
        self._ok_button = QPushButton("应用")
        self._cancel_button = QPushButton("取消")
        button_layout.addWidget(self._ok_button)
        button_layout.addWidget(self._cancel_button)
        layout.addLayout(button_layout)

    def set_bundle_type_items(self, items: dict):
        self._bundle_combo.clear()
        self._bundle_combo.addItem("全部", "")
        for type_id, definition in sorted(items.items()):
            self._bundle_combo.addItem(definition.get("type_name", type_id), type_id)

    def _setup_connections(self):
        self._ok_button.clicked.connect(self._on_apply)
        self._cancel_button.clicked.connect(self.reject)

    def _on_apply(self):
        self.filter_applied.emit(self.get_filter_config())
        self.accept()

    def get_filter_config(self) -> dict:
        return {
            'name': self._name_edit.text().strip(),
            'type': self._type_combo.currentText(),
            'extension': self._extension_edit.text().strip(),
            'show_hidden': self._show_hidden_check.isChecked(),
            'case_sensitive': self._case_sensitive_check.isChecked(),
            'tags': self._tags_edit.text().strip(),
            'bundle_type': self._bundle_combo.currentData(),
            'sort_mode': self._sort_mode_combo.currentData(),
            'sort_order': self._sort_order_combo.currentData(),
        }
