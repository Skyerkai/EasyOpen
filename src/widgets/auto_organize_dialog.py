from __future__ import annotations

import os

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QAbstractItemView,
    QComboBox,
    QDialog,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from services.auto_organize_rule_service import AutoOrganizeRuleService
from utils.i18n import tr


class AutoOrganizeDialog(QDialog):
    task_submitted = Signal(object)

    def __init__(self, folder: str, rule_service: AutoOrganizeRuleService, task_queue=None, parent=None):
        super().__init__(parent)
        self.folder = os.path.abspath(folder)
        self.rule_service = rule_service
        self.task_queue = task_queue
        self._rules: list[dict] = []
        self._preview_rows: list[dict] = []
        self.setModal(False)
        self.setWindowTitle(tr("auto_organize.title"))
        self.resize(980, 680)
        self._setup_ui()
        self._setup_connections()
        self._load_rules()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        self.folder_label = QLabel(self.folder)
        self.folder_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.folder_label)

        top = QHBoxLayout()
        rules_group = QGroupBox(tr("auto_organize.rules"))
        rules_layout = QVBoxLayout(rules_group)
        self.rules_table = QTableWidget(0, 5)
        self.rules_table.setHorizontalHeaderLabels(
            [
                tr("auto_organize.enabled"),
                tr("auto_organize.priority"),
                tr("auto_organize.rule_name"),
                tr("auto_organize.target_folder"),
                tr("auto_organize.conflict_policy"),
            ]
        )
        self.rules_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.rules_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.rules_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.rules_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        rules_layout.addWidget(self.rules_table)
        rule_buttons = QHBoxLayout()
        self.add_rule_button = QPushButton(tr("auto_organize.add_rule"))
        self.update_rule_button = QPushButton(tr("auto_organize.update_rule"))
        self.remove_rule_button = QPushButton(tr("auto_organize.remove_rule"))
        self.save_rules_button = QPushButton(tr("auto_organize.save_rules"))
        rule_buttons.addWidget(self.add_rule_button)
        rule_buttons.addWidget(self.update_rule_button)
        rule_buttons.addWidget(self.remove_rule_button)
        rule_buttons.addStretch(1)
        rule_buttons.addWidget(self.save_rules_button)
        rules_layout.addLayout(rule_buttons)
        top.addWidget(rules_group, 2)

        editor_group = QGroupBox(tr("auto_organize.rule_editor"))
        editor_layout = QFormLayout(editor_group)
        self.enabled_check = QCheckBox()
        self.enabled_check.setChecked(True)
        self.priority_spin = QSpinBox()
        self.priority_spin.setRange(1, 999)
        self.priority_spin.setValue(10)
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText(tr("auto_organize.rule_name_placeholder"))
        self.target_edit = QLineEdit()
        self.target_edit.setPlaceholderText(tr("auto_organize.target_placeholder"))
        self.action_combo = QComboBox()
        self.action_combo.addItem(tr("auto_organize.move"), "move")
        self.conflict_combo = QComboBox()
        self.conflict_combo.addItem(tr("auto_organize.auto_rename"), "auto_rename")
        self.conflict_combo.addItem(tr("auto_organize.skip"), "skip")
        editor_layout.addRow(tr("auto_organize.enabled"), self.enabled_check)
        editor_layout.addRow(tr("auto_organize.priority"), self.priority_spin)
        editor_layout.addRow(tr("auto_organize.rule_name"), self.name_edit)
        editor_layout.addRow(tr("auto_organize.target_folder"), self.target_edit)
        editor_layout.addRow(tr("auto_organize.action"), self.action_combo)
        editor_layout.addRow(tr("auto_organize.conflict_policy"), self.conflict_combo)

        match_grid = QGridLayout()
        self.name_contains_edit = QLineEdit()
        self.glob_edit = QLineEdit()
        self.regex_edit = QLineEdit()
        self.extensions_edit = QLineEdit()
        self.item_type_combo = QComboBox()
        self.item_type_combo.addItem(tr("auto_organize.any"), "any")
        self.item_type_combo.addItem(tr("auto_organize.files"), "file")
        self.item_type_combo.addItem(tr("auto_organize.folders"), "folder")
        self.min_size_edit = QLineEdit()
        self.max_size_edit = QLineEdit()
        self.modified_after_edit = QLineEdit()
        self.modified_before_edit = QLineEdit()
        self.tags_edit = QLineEdit()
        self.bundle_edit = QLineEdit()
        self.shell_type_edit = QLineEdit()
        fields = [
            (tr("auto_organize.name_contains"), self.name_contains_edit),
            (tr("auto_organize.glob"), self.glob_edit),
            (tr("auto_organize.regex"), self.regex_edit),
            (tr("auto_organize.extensions"), self.extensions_edit),
            (tr("auto_organize.item_type"), self.item_type_combo),
            (tr("auto_organize.min_size"), self.min_size_edit),
            (tr("auto_organize.max_size"), self.max_size_edit),
            (tr("auto_organize.modified_after"), self.modified_after_edit),
            (tr("auto_organize.modified_before"), self.modified_before_edit),
            (tr("auto_organize.tags"), self.tags_edit),
            (tr("auto_organize.bundle_type"), self.bundle_edit),
            (tr("auto_organize.shell_type"), self.shell_type_edit),
        ]
        for row, (label, widget) in enumerate(fields):
            match_grid.addWidget(QLabel(label), row, 0)
            match_grid.addWidget(widget, row, 1)
        editor_layout.addRow(match_grid)
        top.addWidget(editor_group, 2)
        layout.addLayout(top, 2)

        preview_group = QGroupBox(tr("auto_organize.preview"))
        preview_layout = QVBoxLayout(preview_group)
        self.preview_table = QTableWidget(0, 4)
        self.preview_table.setHorizontalHeaderLabels(
            [
                tr("auto_organize.source"),
                tr("auto_organize.rule_name"),
                tr("auto_organize.target_folder"),
                tr("auto_organize.target"),
            ]
        )
        self.preview_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.preview_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        preview_layout.addWidget(self.preview_table)
        layout.addWidget(preview_group, 2)

        bottom = QHBoxLayout()
        self.status_label = QLabel("")
        self.preview_button = QPushButton(tr("auto_organize.generate_preview"))
        self.execute_button = QPushButton(tr("auto_organize.execute"))
        self.close_button = QPushButton(tr("common.close"))
        bottom.addWidget(self.status_label, 1)
        bottom.addWidget(self.preview_button)
        bottom.addWidget(self.execute_button)
        bottom.addWidget(self.close_button)
        layout.addLayout(bottom)

    def _setup_connections(self):
        self.rules_table.itemSelectionChanged.connect(self._load_selected_rule_into_editor)
        self.add_rule_button.clicked.connect(self._add_rule)
        self.update_rule_button.clicked.connect(self._update_rule)
        self.remove_rule_button.clicked.connect(self._remove_rule)
        self.save_rules_button.clicked.connect(self._save_rules)
        self.preview_button.clicked.connect(self._generate_preview)
        self.execute_button.clicked.connect(self._execute)
        self.close_button.clicked.connect(self.close)

    def _load_rules(self):
        self._rules = self.rule_service.list_rules(self.folder)
        self._render_rules()
        if not self._rules:
            self._seed_example_rule()

    def _seed_example_rule(self):
        self.name_edit.setText(tr("auto_organize.default_rule_name"))
        self.target_edit.setText(tr("auto_organize.default_target"))
        self.extensions_edit.setText("pdf,doc,docx,txt,md")

    def _render_rules(self):
        self.rules_table.setRowCount(0)
        for rule in self._rules:
            row = self.rules_table.rowCount()
            self.rules_table.insertRow(row)
            values = [
                tr("common.ok") if rule.get("enabled", True) else "",
                str(rule.get("priority", "")),
                rule.get("name", ""),
                rule.get("target_folder", ""),
                rule.get("conflict_policy", ""),
            ]
            for col, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setData(Qt.ItemDataRole.UserRole, rule.get("id"))
                self.rules_table.setItem(row, col, item)

    def _selected_rule_index(self) -> int:
        rows = self.rules_table.selectionModel().selectedRows() if self.rules_table.selectionModel() else []
        return rows[0].row() if rows else -1

    def _load_selected_rule_into_editor(self):
        idx = self._selected_rule_index()
        if idx < 0 or idx >= len(self._rules):
            return
        rule = self._rules[idx]
        match = rule.get("match") or {}
        self.enabled_check.setChecked(bool(rule.get("enabled", True)))
        self.priority_spin.setValue(int(rule.get("priority", 10) or 10))
        self.name_edit.setText(rule.get("name", ""))
        self.target_edit.setText(rule.get("target_folder", ""))
        self.action_combo.setCurrentIndex(max(0, self.action_combo.findData(rule.get("action", "move"))))
        self.conflict_combo.setCurrentIndex(max(0, self.conflict_combo.findData(rule.get("conflict_policy", "auto_rename"))))
        self.name_contains_edit.setText(match.get("name_contains", ""))
        self.glob_edit.setText(match.get("glob", ""))
        self.regex_edit.setText(match.get("regex", ""))
        self.extensions_edit.setText(",".join(match.get("extensions") or []))
        self.item_type_combo.setCurrentIndex(max(0, self.item_type_combo.findData(match.get("item_type", "any"))))
        self.min_size_edit.setText(match.get("min_size", ""))
        self.max_size_edit.setText(match.get("max_size", ""))
        self.modified_after_edit.setText(match.get("modified_after", ""))
        self.modified_before_edit.setText(match.get("modified_before", ""))
        self.tags_edit.setText(",".join(match.get("tags") or []))
        self.bundle_edit.setText(match.get("bundle_type", ""))
        self.shell_type_edit.setText(match.get("shell_type", ""))

    def _collect_rule(self) -> dict:
        return self.rule_service.normalize_rule(
            {
                "name": self.name_edit.text().strip() or tr("auto_organize.untitled_rule"),
                "enabled": self.enabled_check.isChecked(),
                "priority": self.priority_spin.value(),
                "match": {
                    "name_contains": self.name_contains_edit.text().strip(),
                    "glob": self.glob_edit.text().strip(),
                    "regex": self.regex_edit.text().strip(),
                    "extensions": self.extensions_edit.text().strip(),
                    "item_type": self.item_type_combo.currentData() or "any",
                    "min_size": self.min_size_edit.text().strip(),
                    "max_size": self.max_size_edit.text().strip(),
                    "modified_after": self.modified_after_edit.text().strip(),
                    "modified_before": self.modified_before_edit.text().strip(),
                    "tags": self.tags_edit.text().strip(),
                    "bundle_type": self.bundle_edit.text().strip(),
                    "shell_type": self.shell_type_edit.text().strip(),
                },
                "action": self.action_combo.currentData() or "move",
                "target_folder": self.target_edit.text().strip() or self.name_edit.text().strip(),
                "conflict_policy": self.conflict_combo.currentData() or "auto_rename",
            },
            len(self._rules),
        )

    def _add_rule(self):
        self._rules.append(self._collect_rule())
        self._render_rules()

    def _update_rule(self):
        idx = self._selected_rule_index()
        if idx < 0:
            self._add_rule()
            return
        current_id = self._rules[idx].get("id")
        rule = self._collect_rule()
        rule["id"] = current_id
        self._rules[idx] = rule
        self._render_rules()
        self.rules_table.selectRow(idx)

    def _remove_rule(self):
        idx = self._selected_rule_index()
        if idx < 0:
            return
        self._rules.pop(idx)
        self._render_rules()

    def _save_rules(self):
        self._rules = self.rule_service.save_rules(self.folder, self._rules)
        self._render_rules()
        self.status_label.setText(tr("auto_organize.rules_saved"))

    def _generate_preview(self):
        self._save_rules()
        self._preview_rows = self.rule_service.preview(self.folder, self._rules)
        self.preview_table.setRowCount(0)
        for row_data in self._preview_rows:
            row = self.preview_table.rowCount()
            self.preview_table.insertRow(row)
            values = [
                os.path.basename(row_data.get("source", "")),
                row_data.get("rule_name", ""),
                row_data.get("target_folder", ""),
                os.path.basename(row_data.get("target", "")),
            ]
            for col, value in enumerate(values):
                self.preview_table.setItem(row, col, QTableWidgetItem(str(value)))
        self.status_label.setText(tr("auto_organize.preview_count", count=len(self._preview_rows)))

    def _execute(self):
        if not self._preview_rows:
            self._generate_preview()
        if not self._preview_rows:
            QMessageBox.information(self, tr("auto_organize.title"), tr("auto_organize.no_preview_rows"))
            return
        if self.task_queue is None:
            QMessageBox.warning(self, tr("auto_organize.title"), tr("auto_organize.no_task_queue"))
            return
        operations = self.rule_service.preview_to_operations(self._preview_rows)
        task = self.task_queue.enqueue(
            "auto_organize",
            tr("auto_organize.task_title", folder=os.path.basename(self.folder) or self.folder),
            operations,
            metadata={"folder": self.folder},
        )
        self.task_submitted.emit(task)
        self.status_label.setText(tr("auto_organize.task_submitted"))
