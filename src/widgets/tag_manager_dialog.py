from pathlib import Path
import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QVBoxLayout,
    QTreeWidget,
    QTreeWidgetItem,
    QFormLayout,
    QLineEdit,
    QPushButton,
    QColorDialog,
    QMessageBox,
    QLabel,
    QDialogButtonBox,
)

import sys
sys.path.insert(0, str(Path(__file__).parent.parent))
from utils.resource_visibility import is_hidden_resource_name


class TagBatchAssignDialog(QDialog):
    def __init__(self, metadata_service, tag_name: str, parent=None):
        super().__init__(parent)
        self.metadata_service = metadata_service
        self.tag_name = tag_name
        self.setWindowTitle(f"批量赋值标签 - {tag_name}")
        self.resize(620, 560)
        layout = QVBoxLayout(self)
        tip = QLabel("从当前工作区树中选择要批量添加该标签的资源对象：")
        layout.addWidget(tip)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setSelectionMode(QTreeWidget.SelectionMode.MultiSelection)
        layout.addWidget(self.tree)
        self._load_tree()
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _display_name(self, path: str) -> str:
        record = self.metadata_service.get_record(path, create=os.path.exists(path))
        if record:
            return record.display_name
        return os.path.basename(path) or path

    def _add_children(self, parent_item, parent_path: str):
        try:
            entries = sorted(os.listdir(parent_path), key=lambda x: x.lower())
        except Exception:
            return
        for entry in entries:
            if is_hidden_resource_name(entry):
                continue
            full_path = os.path.join(parent_path, entry)
            item = QTreeWidgetItem(parent_item)
            item.setText(0, self._display_name(full_path))
            item.setData(0, Qt.ItemDataRole.UserRole, full_path)
            if os.path.isdir(full_path):
                self._add_children(item, full_path)

    def _load_tree(self):
        self.tree.clear()
        root_path = self.metadata_service.workspace_root
        if not root_path or not os.path.isdir(root_path):
            return
        root_item = QTreeWidgetItem(self.tree)
        root_item.setText(0, self._display_name(root_path))
        root_item.setData(0, Qt.ItemDataRole.UserRole, root_path)
        self._add_children(root_item, root_path)
        self.tree.expandToDepth(1)

    def get_selected_paths(self):
        return [item.data(0, Qt.ItemDataRole.UserRole) for item in self.tree.selectedItems() if item.data(0, Qt.ItemDataRole.UserRole)]


class TagManagerDialog(QDialog):
    """独立标签管理界面（V0.3.8：树形界面 + 树节点批量操作）。"""

    def __init__(self, metadata_service, parent=None):
        super().__init__(parent)
        self.metadata_service = metadata_service
        self._selected_original_name = ""
        self.setWindowTitle("标签管理")
        self.resize(760, 520)
        self._setup_ui()
        self._load_tags()

    def _setup_ui(self):
        layout = QHBoxLayout(self)
        self.tag_tree = QTreeWidget()
        self.tag_tree.setHeaderHidden(True)
        self.tag_tree.currentItemChanged.connect(self._on_tag_selected)
        layout.addWidget(self.tag_tree, 3)

        right = QVBoxLayout()
        form = QFormLayout()
        self.tag_name_edit = QLineEdit()
        self.tag_name_edit.setPlaceholderText("例如：需求/背景")
        self.color_label = QLabel("未设置")
        self.color_label.setMinimumHeight(22)
        self.pick_color_button = QPushButton("选择颜色")
        self.pick_color_button.setToolTip("为当前标签设置颜色。")
        self.pick_color_button.clicked.connect(self._pick_color)
        form.addRow("标签名", self.tag_name_edit)
        form.addRow("颜色", self.color_label)
        form.addRow("", self.pick_color_button)
        right.addLayout(form)

        tip = QLabel("支持以 / 表示层级标签，例如：研究/背景/需求。\n重命名父标签时可同步重命名整个子树。")
        tip.setWordWrap(True)
        right.addWidget(tip)

        btn_row = QHBoxLayout()
        self.new_button = QPushButton("新建")
        self.save_button = QPushButton("保存")
        self.delete_button = QPushButton("删除")
        btn_row.addWidget(self.new_button)
        btn_row.addWidget(self.save_button)
        btn_row.addWidget(self.delete_button)
        right.addLayout(btn_row)

        batch_row = QHBoxLayout()
        self.batch_assign_button = QPushButton("批量赋值")
        self.batch_assign_button.setToolTip("从当前工作区树中多选资源对象，批量添加当前标签。")
        self.batch_rename_button = QPushButton("子树重命名")
        batch_row.addWidget(self.batch_assign_button)
        batch_row.addWidget(self.batch_rename_button)
        right.addLayout(batch_row)

        self.close_button = QPushButton("关闭")
        right.addWidget(self.close_button)
        right.addStretch(1)
        layout.addLayout(right, 4)

        self.new_button.clicked.connect(self._new_tag)
        self.save_button.clicked.connect(self._save_tag)
        self.delete_button.clicked.connect(self._delete_tag)
        self.batch_assign_button.clicked.connect(self._batch_assign)
        self.batch_rename_button.clicked.connect(self._batch_rename)
        self.close_button.clicked.connect(self.accept)

    def _load_tags(self):
        self.registry = self.metadata_service.get_tag_registry()
        self.tag_tree.clear()
        items = {}
        for full_name in sorted(self.registry.keys()):
            parts = full_name.split('/')
            parent = None
            cur = []
            for part in parts:
                cur.append(part)
                joined = '/'.join(cur)
                if joined not in items:
                    item = QTreeWidgetItem(parent or self.tag_tree)
                    item.setText(0, part)
                    item.setData(0, Qt.ItemDataRole.UserRole, joined)
                    items[joined] = item
                parent = items[joined]
        self.tag_tree.expandAll()

    def _set_color_preview(self, color_hex: str):
        self.color_label.setText(color_hex or "未设置")
        if color_hex:
            self.color_label.setStyleSheet(f"background:{color_hex}; border:1px solid #999; padding:4px;")
        else:
            self.color_label.setStyleSheet("")

    def _pick_color(self):
        color = QColorDialog.getColor(parent=self)
        if color.isValid():
            self._set_color_preview(color.name())

    def _new_tag(self):
        self.tag_tree.clearSelection()
        self._selected_original_name = ""
        self.tag_name_edit.clear()
        self._set_color_preview("")

    def _on_tag_selected(self, current, _previous=None):
        if current is None:
            return
        tag_name = current.data(0, Qt.ItemDataRole.UserRole) or current.text(0)
        self._selected_original_name = tag_name
        definition = self.registry.get(tag_name, {})
        self.tag_name_edit.setText(tag_name)
        self._set_color_preview(definition.get("color", ""))

    def _save_tag(self):
        tag_name = self.tag_name_edit.text().strip()
        if not tag_name:
            QMessageBox.warning(self, "保存失败", "标签名不能为空。")
            return
        color = self.color_label.text() if self.color_label.text() != "未设置" else ""
        if self._selected_original_name and self._selected_original_name != tag_name:
            has_children = any(name.startswith(self._selected_original_name + '/') for name in self.registry.keys())
            if has_children:
                reply = QMessageBox.question(self, "重命名标签子树", "当前标签包含子标签，是否一并重命名整个子树？")
                if reply == QMessageBox.StandardButton.Yes:
                    self.metadata_service.rename_tag_subtree(self._selected_original_name, tag_name)
                else:
                    self.metadata_service.rename_tag_definition(self._selected_original_name, tag_name)
            else:
                self.metadata_service.rename_tag_definition(self._selected_original_name, tag_name)
        self.metadata_service.save_tag_definition(tag_name, color)
        self._load_tags()
        self._selected_original_name = tag_name

    def _delete_tag(self):
        tag_name = self.tag_name_edit.text().strip()
        if not tag_name:
            return
        self.metadata_service.delete_tag_definition(tag_name)
        self._load_tags()
        self._new_tag()

    def _batch_assign(self):
        tag_name = self.tag_name_edit.text().strip()
        if not tag_name:
            QMessageBox.information(self, "提示", "请先选择一个标签。")
            return
        dialog = TagBatchAssignDialog(self.metadata_service, tag_name, self)
        if dialog.exec():
            paths = dialog.get_selected_paths()
            self.metadata_service.assign_tag_to_paths(tag_name, paths)
            QMessageBox.information(self, "批量赋值", f"已为 {len(paths)} 个资源对象添加标签。")

    def _batch_rename(self):
        tag_name = self.tag_name_edit.text().strip()
        if not tag_name:
            return
        new_prefix = self.tag_name_edit.text().strip()
        if not self._selected_original_name or self._selected_original_name == new_prefix:
            QMessageBox.information(self, "提示", "请先在上方修改标签名，再执行子树重命名。")
            return
        self.metadata_service.rename_tag_subtree(self._selected_original_name, new_prefix)
        self._load_tags()
        self._selected_original_name = new_prefix
