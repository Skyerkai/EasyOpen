import os

from PySide6.QtCore import QThread, QTimer, Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from widgets.filter_dialog import FilterDialog
from widgets.preview_dialog import PreviewDialog


class SearchWorker(QThread):
    result_ready = Signal(int, object)

    def __init__(self, request_id: int, file_index_service, text: str, scope_paths, filter_config: dict, parent=None):
        super().__init__(parent)
        self.request_id = request_id
        self.file_index_service = file_index_service
        self.text = text
        self.scope_paths = scope_paths
        self.filter_config = dict(filter_config or {})

    def run(self):
        if isinstance(self.scope_paths, (list, tuple, set)):
            rows = []
            seen = set()
            for scope_path in self.scope_paths:
                batch = self.file_index_service.search(
                    self.text,
                    limit=400,
                    scope_path=scope_path,
                    filter_config=self.filter_config,
                )
                for row in batch:
                    path = row[0]
                    if path in seen:
                        continue
                    seen.add(path)
                    rows.append(row)
                    if len(rows) >= 400:
                        break
                if len(rows) >= 400:
                    break
        else:
            rows = self.file_index_service.search(
                self.text,
                limit=400,
                scope_path=self.scope_paths,
                filter_config=self.filter_config,
            )
        self.result_ready.emit(self.request_id, rows)


class GlobalSearchDialog(QDialog):
    locate_requested = Signal(str)

    def __init__(
        self,
        file_index_service,
        metadata_service=None,
        initial_filter_config=None,
        parent=None,
        project_paths=None,
    ):
        super().__init__(parent)
        self.file_index_service = file_index_service
        self.metadata_service = metadata_service
        self.project_paths = self._normalize_project_paths(project_paths or [])
        self._filter_config = dict(initial_filter_config or {})
        self._preview_windows = []
        self._worker = None
        self._workers = []
        self._request_id = 0
        self.setWindowTitle("全局毫秒搜索")
        self.resize(1040, 680)
        self._setup_ui()
        self._refresh_project_scope()
        self._schedule_search()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        top = QHBoxLayout()
        self.scope_combo = QComboBox()
        self.scope_combo.setMinimumWidth(220)
        self.scope_combo.currentIndexChanged.connect(self._schedule_search)
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("输入文件名、标签、包摘要、项目分类、扩展名或路径片段...")
        self.search_edit.textChanged.connect(self._schedule_search)
        self.filter_button = QPushButton("过滤")
        self.filter_button.clicked.connect(self._open_filter_dialog)
        self.rescan_button = QPushButton("重新索引")
        self.rescan_button.clicked.connect(self._request_rescan)
        top.addWidget(QLabel("范围"), 0)
        top.addWidget(self.scope_combo)
        top.addWidget(QLabel("搜索"), 0)
        top.addWidget(self.search_edit, 1)
        top.addWidget(self.filter_button)
        top.addWidget(self.rescan_button)
        layout.addLayout(top)

        self.status_label = QLabel("输入关键词后开始搜索。")
        self.status_label.setStyleSheet("color: #6b7280;")
        layout.addWidget(self.status_label)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["名称", "类型", "项目收藏", "路径"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.cellDoubleClicked.connect(self._open_selected)
        layout.addWidget(self.table, 1)

        bottom = QHBoxLayout()
        self.open_button = QPushButton("打开")
        self.reveal_button = QPushButton("在主界面定位")
        self.preview_button = QPushButton("预览")
        self.close_button = QPushButton("关闭")
        self.open_button.clicked.connect(self._open_selected)
        self.reveal_button.clicked.connect(self._reveal_selected)
        self.preview_button.clicked.connect(self._preview_selected)
        self.close_button.clicked.connect(self.accept)
        bottom.addWidget(self.open_button)
        bottom.addWidget(self.reveal_button)
        bottom.addWidget(self.preview_button)
        bottom.addStretch(1)
        bottom.addWidget(self.close_button)
        layout.addLayout(bottom)

        self._debounce_timer = QTimer(self)
        self._debounce_timer.setSingleShot(True)
        self._debounce_timer.setInterval(260)
        self._debounce_timer.timeout.connect(self._start_search)

    def _normalize_project_paths(self, paths):
        result = []
        seen = set()
        for path in paths:
            if not path or not os.path.isdir(path):
                continue
            abs_path = os.path.abspath(path)
            key = os.path.normcase(abs_path)
            if key in seen:
                continue
            seen.add(key)
            result.append(abs_path)
        return result

    def _refresh_project_scope(self):
        self.scope_combo.blockSignals(True)
        self.scope_combo.clear()
        if not self.project_paths:
            self.scope_combo.addItem("暂无项目收藏", [])
        else:
            self.scope_combo.addItem("全部项目收藏", list(self.project_paths))
            for path in sorted(self.project_paths, key=lambda item: os.path.basename(item).lower()):
                name = os.path.basename(path) or path
                display = self.metadata_service.get_display_name(path) if self.metadata_service else name
                self.scope_combo.addItem(display, path)
        self.scope_combo.blockSignals(False)

    def _request_rescan(self):
        self.file_index_service.request_rescan()
        self.status_label.setText("已请求后台重新索引。搜索范围来自项目收藏。")
        self._schedule_search()

    def _open_filter_dialog(self):
        dialog = FilterDialog(self)
        if self.metadata_service is not None:
            dialog.set_bundle_type_items(self.metadata_service.get_bundle_type_registry())
        if dialog.exec():
            self._filter_config = dialog.get_filter_config()
            name = self._filter_config.get("name", "")
            if name:
                self.search_edit.setText(name)
            self._schedule_search()

    def _schedule_search(self):
        self._debounce_timer.start()

    def _start_search(self):
        text = self.search_edit.text().strip()
        filter_config = dict(self._filter_config)
        if text:
            filter_config.pop("name", None)
        elif filter_config.get("name"):
            text = filter_config.get("name", "")
        scope_paths = self.scope_combo.currentData()
        if isinstance(scope_paths, list) and not scope_paths:
            self.table.setRowCount(0)
            self.status_label.setText("暂无项目收藏。请先在左侧项目收藏中添加需要纳入搜索的目录。")
            return
        if not text and not any(filter_config.get(k) for k in ("type", "extension", "tags", "bundle_type")):
            self.table.setRowCount(0)
            self.status_label.setText("输入关键词或设置过滤条件后开始搜索。")
            return
        self._request_id += 1
        request_id = self._request_id
        self.status_label.setText("搜索中...")
        self._worker = SearchWorker(request_id, self.file_index_service, text, scope_paths, filter_config, self)
        self._worker.result_ready.connect(self._on_search_ready)
        self._worker.finished.connect(lambda w=self._worker: self._workers.remove(w) if w in self._workers else None)
        self._workers.append(self._worker)
        self._worker.start()

    def _on_search_ready(self, request_id: int, rows):
        if request_id != self._request_id:
            return
        self._fill_rows(rows)
        self.status_label.setText(f"结果：{len(rows)} 项")

    def _fill_rows(self, rows):
        self.table.setUpdatesEnabled(False)
        self.table.setRowCount(len(rows))
        for row, (path, name, is_folder) in enumerate(rows):
            type_text = "文件夹" if is_folder else (os.path.splitext(path)[1] or "文件")
            project = self._project_name_for_path(path)
            values = [name, type_text, project, path]
            for col, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setToolTip(path)
                item.setData(Qt.ItemDataRole.UserRole, path)
                self.table.setItem(row, col, item)
        self.table.setUpdatesEnabled(True)

    def _project_name_for_path(self, path: str):
        path_norm = os.path.normcase(os.path.abspath(path))
        for project_path in self.project_paths:
            project_norm = os.path.normcase(os.path.abspath(project_path))
            if path_norm == project_norm or path_norm.startswith(project_norm + os.sep):
                name = os.path.basename(project_path) or project_path
                return self.metadata_service.get_display_name(project_path) if self.metadata_service else name
        return ""

    def _selected_path(self):
        row = self.table.currentRow()
        if row < 0:
            return ""
        item = self.table.item(row, 0)
        return item.data(Qt.ItemDataRole.UserRole) if item is not None else ""

    def _open_selected(self):
        path = self._selected_path()
        if path and os.path.exists(path):
            os.startfile(path)

    def _reveal_selected(self):
        path = self._selected_path()
        if path and os.path.exists(path):
            self.locate_requested.emit(path)
            self.accept()

    def _preview_selected(self):
        path = self._selected_path()
        if not path or not os.path.isfile(path):
            return
        dialog = PreviewDialog(path, self)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self._preview_windows.append(dialog)
        dialog.destroyed.connect(lambda _obj=None, w=dialog: self._preview_windows.remove(w) if w in self._preview_windows else None)
        dialog.show()

    def closeEvent(self, event):
        self._debounce_timer.stop()
        self._request_id += 1
        for worker in list(self._workers):
            if worker.isRunning():
                worker.requestInterruption()
                worker.wait(200)
        event.accept()
