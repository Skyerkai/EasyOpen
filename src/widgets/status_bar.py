from pathlib import Path

from PySide6.QtWidgets import QStatusBar, QLabel, QWidget, QHBoxLayout, QProgressBar, QPushButton
from PySide6.QtCore import QObject, Signal, Qt

import sys

sys.path.insert(0, str(Path(__file__).parent.parent))
from utils.i18n import tr
from utils.special_paths import THIS_PC_PATH, is_this_pc_path, tab_title_for_path


class StatusBarSignals(QObject):
    """状态栏信号"""

    path_changed = Signal(str)
    file_count_changed = Signal(int)
    selection_changed = Signal(str)
    operation_changed = Signal(str)
    cancel_requested = Signal()


class StatusBar(QStatusBar):
    """状态栏组件"""

    def __init__(self, parent=None):
        """
        初始化状态栏

        Args:
            parent: 父窗口
        """
        super().__init__(parent)
        self.signals = StatusBarSignals()
        self._current_path = ""
        self._current_selection = ""
        self._file_count = 0
        self._operation = ""
        self._setup_ui()

    def _setup_ui(self):
        """设置界面"""
        self._setup_path_label()
        self._setup_file_count_label()
        self._setup_selection_label()
        self._setup_operation_label()
        self._setup_progress_bar()
        self._setup_cancel_button()
        self._setup_skeleton_placeholder()

    def _setup_path_label(self):
        """设置路径标签"""
        self._path_label = QLabel(tr("status.path.unselected"))
        self._path_label.setMinimumWidth(200)
        self.addWidget(self._path_label, 1)

    def _setup_file_count_label(self):
        """设置文件数量标签"""
        self._file_count_label = QLabel(tr("status.file_count", count=0))
        self._file_count_label.setMinimumWidth(100)
        self.addPermanentWidget(self._file_count_label)

    def _setup_selection_label(self):
        """设置选中信息标签"""
        self._selection_label = QLabel(tr("status.selection.none"))
        self._selection_label.setMinimumWidth(150)
        self.addPermanentWidget(self._selection_label)

    def _setup_operation_label(self):
        """设置操作状态标签"""
        self._operation_label = QLabel(tr("common.ready"))
        self._operation_label.setMinimumWidth(100)
        self.addPermanentWidget(self._operation_label)

    def _setup_progress_bar(self):
        """设置进度条"""
        self._progress_bar = QProgressBar()
        self._progress_bar.setMaximumWidth(200)
        self._progress_bar.setVisible(False)
        self.addPermanentWidget(self._progress_bar)

    def set_path(self, path: str):
        """
        设置当前路径

        Args:
            path: 路径
        """
        if path:
            self._current_path = path
            display = tab_title_for_path(path) if is_this_pc_path(path) else path
            self._path_label.setText(tr("status.path", path=display))
            self.signals.path_changed.emit(path)
        else:
            self._current_path = ""
            self._path_label.setText(tr("status.path.unselected"))

    def get_path(self) -> str:
        """
        获取当前路径

        Returns:
            当前路径
        """
        return self._current_path

    def set_file_count(self, count: int):
        """
        设置文件数量

        Args:
            count: 文件数量
        """
        self._file_count = int(count or 0)
        self._file_count_label.setText(tr("status.file_count", count=self._file_count))
        self.signals.file_count_changed.emit(count)

    def set_selection(self, selection: str):
        """
        设置选中信息

        Args:
            selection: 选中信息
        """
        if selection:
            self._current_selection = selection
            self._selection_label.setText(tr("status.selection", selection=selection))
            self.signals.selection_changed.emit(selection)
        else:
            self._current_selection = ""
            self._selection_label.setText(tr("status.selection.none"))

    @staticmethod
    def _format_size(num_bytes: int) -> str:
        if num_bytes is None:
            return ""
        try:
            value = float(num_bytes)
        except (TypeError, ValueError):
            return ""
        for unit in ("B", "KB", "MB", "GB", "TB"):
            if value < 1024.0:
                if unit == "B":
                    return f"{int(value)} B"
                return f"{value:.1f} {unit}"
            value /= 1024.0
        return f"{value:.1f} PB"

    def set_selection_summary(self, selected_count: int, total_size_bytes: int, visible_count: int):
        """
        显示资源区选择摘要：``已选 N 项 / 共 M 项 [/ 总大小]``。

        Args:
            selected_count: 已选条目数
            total_size_bytes: 已选条目的文件总字节（文件夹不计）
            visible_count: 当前过滤后可见的条目总数
        """
        sc = max(0, int(selected_count or 0))
        vc = max(0, int(visible_count or 0))
        if sc <= 0:
            text = tr("status.selection.total", count=vc)
        else:
            size_part = ""
            if total_size_bytes and total_size_bytes > 0:
                size_part = tr("status.selection.size_part", size=self._format_size(total_size_bytes))
            text = tr("status.selection.summary", selected=sc, visible=vc, size_part=size_part)
        self._selection_label.setText(text)

    def get_selection(self) -> str:
        """
        获取选中信息

        Returns:
            选中信息
        """
        return self._current_selection

    def set_operation(self, operation: str):
        """
        设置操作状态

        Args:
            operation: 操作状态
        """
        if operation:
            self._operation = operation
            self._operation_label.setText(operation)
            self.signals.operation_changed.emit(operation)
        else:
            self._operation = ""
            self._operation_label.setText(tr("common.ready"))

    def show_progress(self, value: int, maximum: int = 100):
        """
        显示进度

        Args:
            value: 当前进度
            maximum: 最大进度
        """
        self._progress_bar.setMaximum(maximum)
        self._progress_bar.setValue(value)
        self._progress_bar.setVisible(True)

    def hide_progress(self):
        """隐藏进度条"""
        self._progress_bar.setVisible(False)

    def update_progress(self, value: int):
        """
        更新进度

        Args:
            value: 当前进度
        """
        self._progress_bar.setValue(value)


    def _setup_cancel_button(self):
        self._cancel_button = QPushButton(tr("common.cancel"))
        self._cancel_button.setVisible(False)
        self._cancel_button.clicked.connect(self.signals.cancel_requested.emit)
        self.addPermanentWidget(self._cancel_button)

    def _setup_skeleton_placeholder(self):
        self._placeholder_label = QLabel("…")
        self._placeholder_label.setVisible(False)
        self.addPermanentWidget(self._placeholder_label)

    def set_loading_state(self, loading: bool, text: str = ""):
        self._placeholder_label.setVisible(bool(loading))
        self._cancel_button.setVisible(bool(loading))
        self._operation_label.setText(text or (tr("common.loading") if loading else tr("common.ready")))

    def set_operation_result(self, kind: str, text: str):
        colors = {"error": "#DC2626", "success": "#16A34A", "disabled": "#94A3B8", "active": "#2563EB"}
        self._operation_label.setStyleSheet(f"color: {colors.get(kind, '#0F172A')};")
        self.set_operation(text)

    def clear(self):
        """清除状态栏信息"""
        self._current_path = ""
        self._current_selection = ""
        self._file_count = 0
        self._operation = ""
        self._path_label.setText(tr("status.path.unselected"))
        self._file_count_label.setText(tr("status.file_count", count=0))
        self._selection_label.setText(tr("status.selection.none"))
        self._operation_label.setText(tr("common.ready"))
        self.hide_progress()

    def retranslate_ui(self):
        self.set_path(self._current_path)
        self._file_count_label.setText(tr("status.file_count", count=self._file_count))
        if self._current_selection:
            self._selection_label.setText(tr("status.selection", selection=self._current_selection))
        elif self._selection_label.text():
            self._selection_label.setText(tr("status.selection.none"))
        self._operation_label.setText(self._operation or tr("common.ready"))
