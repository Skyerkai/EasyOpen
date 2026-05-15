
from PySide6.QtCore import Signal, QSize
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QListWidget,
    QComboBox,
    QToolButton,
)
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).parent.parent))
from utils.i18n import tr
from utils.icon_theme import get_icon_theme_manager
from widgets.tag_library_select_dialog import TagLibrarySelectDialog


class TagSelectorWidget(QWidget):
    """多选标签控件（V0.3.17：标签区使用 SVG 图标按钮）。"""

    tags_changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._metadata_service = None
        self._setup_ui()

    def _setup_ui(self):
        self._load_icons()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        self.list_widget = QListWidget()
        self.list_widget.setMaximumHeight(70)
        layout.addWidget(self.list_widget)

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        self.input_combo = QComboBox()
        self.input_combo.setEditable(True)
        self.input_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        row.addWidget(self.input_combo, 1)

        self.add_button = QToolButton()
        self.add_button.setIcon(self._add_icon)
        self.add_button.setIconSize(QSize(16, 16))
        self.add_button.setToolTip(tr("tags.add_input"))
        self.add_button.setAutoRaise(True)

        self.pick_button = QToolButton()
        self.pick_button.setIcon(self._pick_icon)
        self.pick_button.setIconSize(QSize(16, 16))
        self.pick_button.setToolTip(tr("tags.pick_library"))
        self.pick_button.setAutoRaise(True)

        self.remove_button = QToolButton()
        self.remove_button.setIcon(self._remove_icon)
        self.remove_button.setIconSize(QSize(16, 16))
        self.remove_button.setToolTip(tr("tags.remove_selected"))
        self.remove_button.setAutoRaise(True)

        row.addWidget(self.add_button)
        row.addWidget(self.pick_button)
        row.addWidget(self.remove_button)
        layout.addLayout(row)

        self.add_button.clicked.connect(self._on_add)
        self.pick_button.clicked.connect(self._on_pick)
        self.remove_button.clicked.connect(self._on_remove)

    def _load_icons(self):
        theme = get_icon_theme_manager()
        self._add_icon = theme.icon("tag_add_distinct")
        self._pick_icon = theme.icon("tag_pick_distinct")
        self._remove_icon = theme.icon("tag_remove_distinct")

    def reload_icons(self):
        self._load_icons()
        self.add_button.setIcon(self._add_icon)
        self.pick_button.setIcon(self._pick_icon)
        self.remove_button.setIcon(self._remove_icon)

    def retranslate_ui(self):
        self.add_button.setToolTip(tr("tags.add_input"))
        self.pick_button.setToolTip(tr("tags.pick_library"))
        self.remove_button.setToolTip(tr("tags.remove_selected"))

    def set_available_tags(self, tags):
        current = self.input_combo.currentText()
        self.input_combo.clear()
        for tag in tags:
            self.input_combo.addItem(tag)
        self.input_combo.setEditText(current)

    def set_selected_tags(self, tags):
        self.list_widget.clear()
        for tag in tags:
            if tag and not self._contains(tag):
                self.list_widget.addItem(tag)
        self.tags_changed.emit()

    def get_selected_tags(self):
        return [self.list_widget.item(i).text() for i in range(self.list_widget.count())]

    def _contains(self, tag: str) -> bool:
        return tag in self.get_selected_tags()

    def _on_add(self):
        text = self.input_combo.currentText().strip()
        if not text or self._contains(text):
            return
        self.list_widget.addItem(text)
        self.input_combo.setEditText("")
        self.tags_changed.emit()

    def _on_remove(self):
        row = self.list_widget.currentRow()
        if row < 0:
            return
        self.list_widget.takeItem(row)
        self.tags_changed.emit()

    def set_metadata_service(self, metadata_service):
        self._metadata_service = metadata_service

    def _on_pick(self):
        if self._metadata_service is None:
            return
        dialog = TagLibrarySelectDialog(self._metadata_service, self.get_selected_tags(), self)
        if dialog.exec():
            for tag in dialog.get_selected_tags():
                if not self._contains(tag):
                    self.list_widget.addItem(tag)
            self.tags_changed.emit()
