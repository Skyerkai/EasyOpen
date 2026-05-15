from PySide6.QtWidgets import QWidget, QHBoxLayout, QLineEdit, QPushButton, QSizePolicy
from PySide6.QtCore import Signal


class SearchBox(QWidget):
    """搜索框组件（V0.3.4：压缩高度）。"""

    search_changed = Signal(str)
    search_cleared = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._setup_ui()
        self._setup_connections()

    def _setup_ui(self):
        self.setMaximumHeight(34)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.setSpacing(4)
        self._search_edit = QLineEdit()
        self._search_edit.setPlaceholderText("搜索文件...")
        self._search_edit.setClearButtonEnabled(True)
        layout.addWidget(self._search_edit)
        self._search_button = QPushButton("搜索")
        self._search_button.setFixedWidth(80)
        layout.addWidget(self._search_button)

    def _setup_connections(self):
        self._search_edit.textChanged.connect(self._on_text_changed)
        self._search_edit.returnPressed.connect(self._on_search)
        self._search_button.clicked.connect(self._on_search)

    def _on_text_changed(self, text: str):
        self.search_changed.emit(text)
        if not text.strip():
            self.search_cleared.emit()

    def _on_search(self):
        text = self._search_edit.text().strip()
        if text:
            self.search_changed.emit(text)
        else:
            self.search_cleared.emit()

    def clear(self):
        self._search_edit.clear()
        self.search_cleared.emit()

    def set_focus(self):
        self._search_edit.setFocus()
        self._search_edit.selectAll()
