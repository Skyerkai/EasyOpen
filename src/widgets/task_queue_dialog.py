from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from utils.i18n import tr


class TaskQueueDialog(QDialog):
    def __init__(self, task_queue, parent=None):
        super().__init__(parent)
        self.task_queue = task_queue
        self.setModal(False)
        self.setWindowTitle(tr("task_queue.title"))
        self.resize(900, 420)
        self._setup_ui()
        self._setup_connections()
        self.refresh()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        self.table = QTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels(
            [
                tr("task_queue.task"),
                tr("task_queue.type"),
                tr("task_queue.action"),
                tr("task_queue.status"),
                tr("task_queue.progress"),
                tr("task_queue.succeeded"),
                tr("task_queue.failed"),
                tr("task_queue.errors"),
            ]
        )
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(7, QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        layout.addWidget(self.table)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.cancel_button = QPushButton(tr("task_queue.cancel_task"))
        self.refresh_button = QPushButton(tr("common.refresh"))
        self.close_button = QPushButton(tr("common.close"))
        buttons.addWidget(self.cancel_button)
        buttons.addWidget(self.refresh_button)
        buttons.addWidget(self.close_button)
        layout.addLayout(buttons)

    def _setup_connections(self):
        self.refresh_button.clicked.connect(self.refresh)
        self.close_button.clicked.connect(self.close)
        self.cancel_button.clicked.connect(self._cancel_selected)
        if self.task_queue is not None:
            self.task_queue.task_added.connect(lambda _task: self.refresh())
            self.task_queue.task_updated.connect(lambda _task: self.refresh())
            self.task_queue.task_finished.connect(lambda _task: self.refresh())

    def refresh(self):
        tasks = self.task_queue.tasks() if self.task_queue is not None else []
        self.table.setRowCount(0)
        for task in tasks:
            row = self.table.rowCount()
            self.table.insertRow(row)
            progress = f"{task.progress_done}/{task.progress_total}"
            errors = "; ".join(task.errors[:2])
            values = [
                task.title,
                task.type,
                task.action,
                tr(f"task_queue.status.{task.status}") if task.status else "",
                progress,
                str(task.succeeded),
                str(task.failed),
                errors,
            ]
            for col, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                item.setData(Qt.ItemDataRole.UserRole, task.id)
                self.table.setItem(row, col, item)

    def _cancel_selected(self):
        rows = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        if not rows or self.task_queue is None:
            return
        item = self.table.item(rows[0].row(), 0)
        task_id = item.data(Qt.ItemDataRole.UserRole) if item is not None else ""
        if task_id:
            self.task_queue.cancel_task(task_id)
            self.refresh()
