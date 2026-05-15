import copy
import os
import uuid

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
)


class OpenWithSettingsDialog(QDialog):
    """Manage per-extension open-with commands and priority order."""

    def __init__(self, open_with_service, parent=None):
        super().__init__(parent)
        self.open_with_service = open_with_service
        self._config = copy.deepcopy(open_with_service.get_all())
        self.setWindowTitle("文件打开方式")
        self.resize(840, 480)
        self._setup_ui()
        self._load_extensions()

    def _setup_ui(self):
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        left = QVBoxLayout()
        self.ext_list = QListWidget()
        self.ext_list.currentItemChanged.connect(self._on_ext_changed)
        left.addWidget(self.ext_list, 1)
        ext_buttons = QHBoxLayout()
        add_ext = QPushButton("新增格式")
        remove_ext = QPushButton("删除格式")
        add_ext.clicked.connect(self._add_extension)
        remove_ext.clicked.connect(self._remove_extension)
        ext_buttons.addWidget(add_ext)
        ext_buttons.addWidget(remove_ext)
        left.addLayout(ext_buttons)
        layout.addLayout(left, 1)

        right = QVBoxLayout()
        form = QFormLayout()
        self.ext_edit = QLineEdit()
        self.ext_edit.setReadOnly(True)
        form.addRow("当前格式", self.ext_edit)
        right.addLayout(form)

        self.openers_list = QListWidget()
        self.openers_list.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.openers_list.setDefaultDropAction(Qt.MoveAction)
        right.addWidget(self.openers_list, 1)

        opener_buttons = QHBoxLayout()
        add_opener = QPushButton("新增打开方式")
        edit_opener = QPushButton("编辑")
        remove_opener = QPushButton("删除")
        move_top = QPushButton("置顶")
        move_up = QPushButton("上移")
        move_down = QPushButton("下移")
        move_bottom = QPushButton("置底")
        add_opener.clicked.connect(self._add_opener)
        edit_opener.clicked.connect(self._edit_opener)
        remove_opener.clicked.connect(self._remove_opener)
        move_top.clicked.connect(lambda: self._move_opener("top"))
        move_up.clicked.connect(lambda: self._move_opener("up"))
        move_down.clicked.connect(lambda: self._move_opener("down"))
        move_bottom.clicked.connect(lambda: self._move_opener("bottom"))
        for btn in (add_opener, edit_opener, remove_opener, move_top, move_up, move_down, move_bottom):
            opener_buttons.addWidget(btn)
        right.addLayout(opener_buttons)

        button_box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        button_box.accepted.connect(self._accept)
        button_box.rejected.connect(self.reject)
        right.addWidget(button_box)
        layout.addLayout(right, 2)

    def _normalize_ext(self, ext):
        ext = (ext or "").strip().lower()
        if not ext:
            return ""
        return ext if ext.startswith(".") else f".{ext}"

    def _load_extensions(self, select_ext=""):
        current = select_ext or self._current_ext()
        self.ext_list.clear()
        for ext in sorted(self._config.keys()):
            item = QListWidgetItem(ext)
            item.setData(256, ext)
            self.ext_list.addItem(item)
            if ext == current:
                self.ext_list.setCurrentItem(item)
        if self.ext_list.currentItem() is None and self.ext_list.count():
            self.ext_list.setCurrentRow(0)

    def _current_ext(self):
        item = self.ext_list.currentItem()
        return item.data(256) if item else ""

    def _on_ext_changed(self, current, previous):
        if previous is not None:
            self._sync_openers_from_list(previous.data(256))
        ext = current.data(256) if current else ""
        self.ext_edit.setText(ext)
        self._load_openers(ext)

    def _load_openers(self, ext):
        self.openers_list.clear()
        for opener in sorted(self._config.get(ext, []), key=lambda item: int(item.get("order", 0) or 0)):
            label = opener.get("name") or opener.get("command") or "打开方式"
            if opener.get("system"):
                label = f"{label} [系统]"
            elif opener.get("builtin"):
                label = f"{label} [应用内]"
            item = QListWidgetItem(label)
            item.setData(256, opener.get("id"))
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsDragEnabled | Qt.ItemFlag.ItemIsDropEnabled)
            self.openers_list.addItem(item)

    def _sync_openers_from_list(self, ext=""):
        ext = ext or self._current_ext()
        if not ext:
            return
        by_id = {item.get("id"): dict(item) for item in self._config.get(ext, [])}
        ordered = []
        for row in range(self.openers_list.count()):
            opener_id = self.openers_list.item(row).data(256)
            item = by_id.get(opener_id)
            if item is None:
                continue
            item["order"] = row
            ordered.append(item)
        if ordered:
            self._config[ext] = ordered

    def _add_extension(self):
        ext, ok = QInputDialog.getText(self, "新增格式", "请输入扩展名，例如 .zip 或 zip:")
        if not ok:
            return
        ext = self._normalize_ext(ext)
        if not ext:
            return
        self._config.setdefault(ext, [self.open_with_service.system_default_entry(ext)])
        self._load_extensions(select_ext=ext)

    def _remove_extension(self):
        ext = self._current_ext()
        if not ext:
            return
        self._config.pop(ext, None)
        self._load_extensions()

    def _opener_dialog(self, opener=None):
        opener = opener or {}
        name, ok = QInputDialog.getText(self, "打开方式名称", "请输入名称:", text=opener.get("name", ""))
        if not ok or not name.strip():
            return None
        command, ok = QFileDialog.getOpenFileName(
            self,
            "选择程序",
            opener.get("command", "") or os.path.expanduser("~"),
            "Programs (*.exe);;All Files (*)",
        )
        if not ok or not command:
            return None
        return {
            "id": opener.get("id") or f"custom_{uuid.uuid4().hex[:8]}",
            "name": name.strip(),
            "command": command,
            "system": False,
            "icon_source": "opener",
        }

    def _add_opener(self):
        ext = self._current_ext()
        if not ext:
            return
        self._sync_openers_from_list(ext)
        opener = self._opener_dialog()
        if opener:
            entries = self._config.setdefault(ext, [self.open_with_service.system_default_entry(ext)])
            opener["order"] = len(entries)
            entries.append(opener)
            self._load_openers(ext)
            self.openers_list.setCurrentRow(self.openers_list.count() - 1)

    def _selected_opener(self):
        ext = self._current_ext()
        item = self.openers_list.currentItem()
        if not ext or item is None:
            return "", None
        self._sync_openers_from_list(ext)
        opener_id = item.data(256)
        for opener in self._config.get(ext, []):
            if opener.get("id") == opener_id:
                return ext, opener
        return ext, None

    def _edit_opener(self):
        ext, opener = self._selected_opener()
        if not opener or opener.get("system") or opener.get("builtin"):
            return
        updated = self._opener_dialog(opener)
        if not updated:
            return
        updated["order"] = opener.get("order", 0)
        entries = self._config.get(ext, [])
        for idx, item in enumerate(entries):
            if item.get("id") == opener.get("id"):
                entries[idx] = updated
                break
        self._load_openers(ext)

    def _remove_opener(self):
        ext, opener = self._selected_opener()
        if not opener or opener.get("system"):
            return
        self._config[ext] = [item for item in self._config.get(ext, []) if item.get("id") != opener.get("id")]
        self._reindex(ext)
        self._load_openers(ext)

    def _move_opener(self, direction: str):
        ext = self._current_ext()
        row = self.openers_list.currentRow()
        if not ext or row < 0:
            return
        self._sync_openers_from_list(ext)
        entries = list(self._config.get(ext, []))
        if row >= len(entries):
            return
        if direction == "top":
            target = 0
        elif direction == "bottom":
            target = len(entries) - 1
        elif direction == "up":
            target = max(0, row - 1)
        else:
            target = min(len(entries) - 1, row + 1)
        if target == row:
            return
        item = entries.pop(row)
        entries.insert(target, item)
        self._config[ext] = entries
        self._reindex(ext)
        self._load_openers(ext)
        self.openers_list.setCurrentRow(target)

    def _reindex(self, ext: str):
        for order, item in enumerate(self._config.get(ext, [])):
            item["order"] = order

    def _accept(self):
        self._sync_openers_from_list()
        self.open_with_service.set_all(self._config)
        self.accept()
