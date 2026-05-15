"""Shortcut reference and customization dialog."""

from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
    QKeySequenceEdit,
)

from services.shortcut_registry import ShortcutAction, ShortcutRegistry, SHORTCUT_ACTIONS


DEFAULT_SHORTCUTS = {action.action_id: action.default for action in SHORTCUT_ACTIONS}


class ShortcutsReferenceDialog(QDialog):
    def __init__(self, config_manager=None, parent=None):
        super().__init__(parent)
        self.config_manager = config_manager
        self.registry = ShortcutRegistry(config_manager)
        self.setWindowTitle("快捷键自定义")
        self.resize(760, 520)
        layout = QVBoxLayout(self)
        layout.addWidget(
            QLabel(
                "主界面、资源页、页签和工作区常用操作都可在这里自定义。"
                "同一作用域内不能重复；全局快捷键会与所有作用域冲突。"
            )
        )

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["分组", "功能", "快捷键", "默认值"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.table.verticalHeader().setVisible(False)
        layout.addWidget(self.table)

        self._rows: list[tuple[ShortcutAction, QKeySequenceEdit]] = []
        for action in self.registry.customizable_actions():
            self._add_row(action)

        tools = QHBoxLayout()
        clear_button = QPushButton("清空选中")
        clear_button.clicked.connect(self._clear_selected)
        reset_button = QPushButton("重置选中")
        reset_button.clicked.connect(self._reset_selected)
        reset_all_button = QPushButton("全部重置")
        reset_all_button.clicked.connect(self._reset_all)
        tools.addWidget(clear_button)
        tools.addWidget(reset_button)
        tools.addWidget(reset_all_button)
        tools.addStretch(1)
        layout.addLayout(tools)

        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Close)
        box.button(QDialogButtonBox.StandardButton.Save).setText("保存")
        box.accepted.connect(self._save)
        box.rejected.connect(self.reject)
        layout.addWidget(box)

    def _add_row(self, action: ShortcutAction):
        row = self.table.rowCount()
        self.table.insertRow(row)
        self.table.setItem(row, 0, QTableWidgetItem(action.group))
        self.table.setItem(row, 1, QTableWidgetItem(action.label))
        edit = QKeySequenceEdit()
        edit.setKeySequence(QKeySequence(self.registry.effective_sequence(action.action_id)))
        cell = QWidget()
        h = QHBoxLayout(cell)
        h.setContentsMargins(4, 2, 4, 2)
        h.addWidget(edit)
        self.table.setCellWidget(row, 2, cell)
        self.table.setItem(row, 3, QTableWidgetItem(action.default))
        self._rows.append((action, edit))

    def _selected_row_indexes(self) -> list[int]:
        rows = {index.row() for index in self.table.selectedIndexes()}
        current = self.table.currentRow()
        if current >= 0:
            rows.add(current)
        return sorted(row for row in rows if 0 <= row < len(self._rows))

    def _clear_selected(self):
        for row in self._selected_row_indexes():
            self._rows[row][1].clear()

    def _reset_selected(self):
        for row in self._selected_row_indexes():
            action, edit = self._rows[row]
            edit.setKeySequence(QKeySequence(action.default))

    def _reset_all(self):
        for action, edit in self._rows:
            edit.setKeySequence(QKeySequence(action.default))

    def _collect_sequences(self) -> dict[str, str]:
        sequences: dict[str, str] = {}
        for action, edit in self._rows:
            sequences[action.action_id] = edit.keySequence().toString(QKeySequence.SequenceFormat.PortableText)
        return sequences

    def _save(self):
        if self.config_manager is None:
            self.accept()
            return
        sequences = self._collect_sequences()
        conflicts = self.registry.validate_sequences(sequences)
        if conflicts:
            QMessageBox.warning(self, "快捷键冲突", "请先解决以下冲突：\n" + "\n".join(conflicts[:8]))
            return
        self.config_manager.set("shortcut_overrides", self.registry.merge_overrides(sequences))
        self.accept()

