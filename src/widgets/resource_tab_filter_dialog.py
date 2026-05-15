from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

from models.resource_tab_state import normalize_filter_config
from utils.i18n import tr


class ResourceTabFilterDialog(QDialog):
    filter_applied = Signal(dict)
    filter_cleared = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setModal(False)
        self.setWindowTitle(tr("resource_filter.title"))
        self.setMinimumWidth(520)
        self._setup_ui()
        self._setup_connections()

    def _setup_ui(self):
        layout = QVBoxLayout(self)

        name_group = QGroupBox(tr("resource_filter.name_group"))
        name_layout = QFormLayout()
        self._name_edit = QLineEdit()
        self._name_edit.setPlaceholderText(tr("resource_filter.name_placeholder"))
        name_layout.addRow(tr("resource_filter.name"), self._name_edit)
        name_group.setLayout(name_layout)
        layout.addWidget(name_group)

        type_group = QGroupBox(tr("resource_filter.type_group"))
        type_layout = QFormLayout()
        self._type_combo = QComboBox()
        self._type_combo.addItem(tr("resource_filter.type_all"), "all")
        self._type_combo.addItem(tr("resource_filter.type_folder"), "folder")
        self._type_combo.addItem(tr("resource_filter.type_file"), "file")
        self._extension_edit = QLineEdit()
        self._extension_edit.setPlaceholderText("pdf, docx, md")
        self._bundle_combo = QComboBox()
        self._bundle_combo.addItem(tr("resource_filter.all"), "")
        self._shell_type_edit = QLineEdit()
        self._shell_type_edit.setPlaceholderText(tr("resource_filter.shell_type_placeholder"))
        type_layout.addRow(tr("resource_filter.type"), self._type_combo)
        type_layout.addRow(tr("resource_filter.extension"), self._extension_edit)
        type_layout.addRow(tr("resource_filter.bundle_type"), self._bundle_combo)
        type_layout.addRow(tr("resource_filter.shell_type"), self._shell_type_edit)
        type_group.setLayout(type_layout)
        layout.addWidget(type_group)

        meta_group = QGroupBox(tr("resource_filter.meta_group"))
        meta_layout = QFormLayout()
        self._tags_edit = QLineEdit()
        self._tags_edit.setPlaceholderText(tr("resource_filter.tags_placeholder"))
        self._size_edit = QLineEdit()
        self._size_edit.setPlaceholderText(">1MB, <=500KB")
        self._modified_edit = QLineEdit()
        self._modified_edit.setPlaceholderText("7d, today, >=2026-01-01")
        self._created_edit = QLineEdit()
        self._created_edit.setPlaceholderText("30d, >=2026-01-01")
        meta_layout.addRow(tr("resource_filter.tags"), self._tags_edit)
        meta_layout.addRow(tr("resource_filter.size"), self._size_edit)
        meta_layout.addRow(tr("resource_filter.modified"), self._modified_edit)
        meta_layout.addRow(tr("resource_filter.created"), self._created_edit)
        meta_group.setLayout(meta_layout)
        layout.addWidget(meta_group)

        option_group = QGroupBox(tr("resource_filter.options"))
        option_layout = QVBoxLayout()
        self._show_hidden_check = QCheckBox(tr("resource_filter.show_hidden"))
        self._case_sensitive_check = QCheckBox(tr("resource_filter.case_sensitive"))
        option_layout.addWidget(self._show_hidden_check)
        option_layout.addWidget(self._case_sensitive_check)
        option_group.setLayout(option_layout)
        layout.addWidget(option_group)

        sort_group = QGroupBox(tr("resource_filter.sort_group"))
        sort_layout = QFormLayout()
        self._sort_mode_combo = QComboBox()
        self._sort_mode_combo.addItem(tr("resource_filter.sort_name"), "name")
        self._sort_mode_combo.addItem(tr("resource_filter.sort_tag"), "tag")
        self._sort_mode_combo.addItem(tr("resource_filter.sort_bundle"), "bundle_type")
        self._sort_order_combo = QComboBox()
        self._sort_order_combo.addItem(tr("resource_filter.sort_asc"), "asc")
        self._sort_order_combo.addItem(tr("resource_filter.sort_desc"), "desc")
        sort_layout.addRow(tr("resource_filter.sort_mode"), self._sort_mode_combo)
        sort_layout.addRow(tr("resource_filter.sort_order"), self._sort_order_combo)
        sort_group.setLayout(sort_layout)
        layout.addWidget(sort_group)

        button_layout = QHBoxLayout()
        button_layout.addStretch(1)
        self._help_button = QPushButton(tr("common.help"))
        self._clear_button = QPushButton(tr("common.clear"))
        self._apply_button = QPushButton(tr("common.apply"))
        self._close_button = QPushButton(tr("common.close"))
        button_layout.addWidget(self._help_button)
        button_layout.addWidget(self._clear_button)
        button_layout.addWidget(self._apply_button)
        button_layout.addWidget(self._close_button)
        layout.addLayout(button_layout)

    def _setup_connections(self):
        self._apply_button.clicked.connect(lambda: self.filter_applied.emit(self.get_filter_config()))
        self._clear_button.clicked.connect(self._on_clear)
        self._help_button.clicked.connect(self._show_help)
        self._close_button.clicked.connect(self.close)

    def _on_clear(self):
        self.set_filter_config({})
        self.filter_cleared.emit()

    def _show_help(self):
        QMessageBox.information(
            self,
            tr("workbench.tab_filter_help_title"),
            tr("workbench.tab_filter_help_text"),
        )

    def set_bundle_type_items(self, items: dict):
        current = self._bundle_combo.currentData()
        self._bundle_combo.clear()
        self._bundle_combo.addItem(tr("resource_filter.all"), "")
        for type_id, definition in sorted((items or {}).items()):
            self._bundle_combo.addItem(definition.get("type_name", type_id), type_id)
        idx = self._bundle_combo.findData(current)
        if idx >= 0:
            self._bundle_combo.setCurrentIndex(idx)

    def set_filter_config(self, config: dict):
        config = normalize_filter_config(config or {})
        self._name_edit.setText(config.get("name", ""))
        idx = self._type_combo.findData(config.get("type") or "all")
        self._type_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self._extension_edit.setText(config.get("extension", ""))
        idx = self._bundle_combo.findData(config.get("bundle_type") or "")
        self._bundle_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self._shell_type_edit.setText(config.get("shell_type", ""))
        self._tags_edit.setText(config.get("tags", ""))
        self._size_edit.setText(config.get("size", ""))
        self._modified_edit.setText(config.get("modified", ""))
        self._created_edit.setText(config.get("created", ""))
        self._show_hidden_check.setChecked(bool(config.get("show_hidden")))
        self._case_sensitive_check.setChecked(bool(config.get("case_sensitive")))
        idx = self._sort_mode_combo.findData(config.get("sort_mode") or "name")
        self._sort_mode_combo.setCurrentIndex(idx if idx >= 0 else 0)
        idx = self._sort_order_combo.findData(config.get("sort_order") or "asc")
        self._sort_order_combo.setCurrentIndex(idx if idx >= 0 else 0)

    def get_filter_config(self) -> dict:
        return normalize_filter_config(
            {
                "name": self._name_edit.text().strip(),
                "type": self._type_combo.currentData() or "all",
                "extension": self._extension_edit.text().strip(),
                "tags": self._tags_edit.text().strip(),
                "bundle_type": self._bundle_combo.currentData() or "",
                "size": self._size_edit.text().strip(),
                "modified": self._modified_edit.text().strip(),
                "created": self._created_edit.text().strip(),
                "shell_type": self._shell_type_edit.text().strip(),
                "show_hidden": self._show_hidden_check.isChecked(),
                "case_sensitive": self._case_sensitive_check.isChecked(),
                "sort_mode": self._sort_mode_combo.currentData() or "name",
                "sort_order": self._sort_order_combo.currentData() or "asc",
            }
        )
