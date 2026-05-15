import os

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
)

from widgets.bundle_data_dialog import BundleDataDialog
from widgets.tag_selector_widget import TagSelectorWidget


class TagEditDialog(QDialog):
    def __init__(self, path, metadata_service, parent=None):
        super().__init__(parent)
        self.paths = [p for p in (path if isinstance(path, (list, tuple, set)) else [path]) if p and os.path.exists(p)]
        self.path = self.paths[0] if self.paths else ""
        self.metadata_service = metadata_service
        self.setWindowTitle("编辑标签")
        self.resize(520, 320)
        self._setup_ui()
        self._load()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        self.path_label = QLabel(self.path if len(self.paths) <= 1 else f"{len(self.paths)} selected items")
        self.path_label.setWordWrap(True)
        layout.addWidget(self.path_label)
        self.tag_selector = TagSelectorWidget(self)
        self.tag_selector.set_metadata_service(self.metadata_service)
        self.tag_selector.tags_changed.connect(self._refresh_primary_tags)
        layout.addWidget(self.tag_selector)
        form = QFormLayout()
        self.mode_combo = QComboBox()
        self.mode_combo.addItem("追加", "append")
        self.mode_combo.addItem("替换", "replace")
        self.mode_combo.addItem("仅填空", "fill_empty")
        self.primary_combo = QComboBox()
        form.addRow("写入模式", self.mode_combo)
        form.addRow("主标签", self.primary_combo)
        layout.addLayout(form)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _load(self):
        self.tag_selector.set_available_tags(sorted(self.metadata_service.get_tag_registry().keys()))
        records = [self.metadata_service.get_record(path, create=False) for path in self.paths]
        records = [record for record in records if record]
        if records:
            common_tags = set(records[0].tags)
            for record in records[1:]:
                common_tags &= set(record.tags)
            self.tag_selector.set_selected_tags(sorted(common_tags))
        else:
            self.tag_selector.set_selected_tags([])
        self._refresh_primary_tags()
        primary = records[0].primary_tag if records and all(record.primary_tag == records[0].primary_tag for record in records) else ""
        if primary:
            index = self.primary_combo.findData(primary)
            self.primary_combo.setCurrentIndex(max(index, 0))

    def _refresh_primary_tags(self):
        current = self.primary_combo.currentData()
        self.primary_combo.clear()
        self.primary_combo.addItem("未设置", "")
        for tag in self.tag_selector.get_selected_tags():
            self.primary_combo.addItem(tag, tag)
        index = self.primary_combo.findData(current)
        self.primary_combo.setCurrentIndex(max(index, 0))

    def _on_accept(self):
        tags = self.tag_selector.get_selected_tags()
        primary = self.primary_combo.currentData() or ""
        mode = self.mode_combo.currentData() or "append"
        self.metadata_service.begin_bulk_update()
        try:
            for path in self.paths:
                record = self.metadata_service.get_record(path, create=os.path.exists(path))
                if record is None:
                    continue
                if mode == "replace":
                    next_tags = list(tags)
                    next_primary = primary
                elif mode == "fill_empty":
                    if record.tags:
                        continue
                    next_tags = list(tags)
                    next_primary = primary
                else:
                    next_tags = list(record.tags or [])
                    for tag in tags:
                        if tag not in next_tags:
                            next_tags.append(tag)
                    next_primary = record.primary_tag or primary
                self.metadata_service.update_record(path, tags=next_tags, primary_tag=next_primary)
        finally:
            self.metadata_service.end_bulk_update()
        self.accept()


class BundleEditDialog(QDialog):
    def __init__(self, path, metadata_service, parent=None):
        super().__init__(parent)
        self.paths = [p for p in (path if isinstance(path, (list, tuple, set)) else [path]) if p and os.path.exists(p)]
        self.path = self.paths[0] if self.paths else ""
        self.metadata_service = metadata_service
        self.current_payload = {}
        self.setWindowTitle("编辑结构化属性")
        self.resize(560, 260)
        self._setup_ui()
        self._load()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        path_label = QLabel(self.path if len(self.paths) <= 1 else f"{len(self.paths)} selected items")
        path_label.setWordWrap(True)
        layout.addWidget(path_label)
        form = QFormLayout()
        self.mode_combo = QComboBox()
        self.mode_combo.addItem("追加", "append")
        self.mode_combo.addItem("替换", "replace")
        self.mode_combo.addItem("仅填空", "fill_empty")
        self.enabled_check = QCheckBox("启用结构化属性")
        self.type_combo = QComboBox()
        self.edit_payload_button = QPushButton("编辑属性内容")
        self.edit_payload_button.clicked.connect(self._edit_payload)
        form.addRow("写入模式", self.mode_combo)
        form.addRow("状态", self.enabled_check)
        form.addRow("类型", self.type_combo)
        form.addRow("", self.edit_payload_button)
        layout.addLayout(form)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _load(self):
        self.type_combo.clear()
        for type_id, definition in sorted(self.metadata_service.get_bundle_type_registry().items()):
            self.type_combo.addItem(definition.get("type_name", type_id), type_id)
        record = self.metadata_service.get_record(self.path, create=False)
        if record:
            self.enabled_check.setChecked(record.bundle_enabled)
            self.current_payload = dict(record.bundle_payload)
            index = self.type_combo.findData(record.bundle_type)
            if index >= 0:
                self.type_combo.setCurrentIndex(index)

    def _edit_payload(self):
        bundle_type = self.type_combo.currentData()
        definition = self.metadata_service.get_bundle_type_definition(bundle_type)
        if not definition:
            return
        dialog = BundleDataDialog(definition, self.current_payload, self)
        if dialog.exec():
            self.current_payload = dialog.get_payload()
            self.enabled_check.setChecked(True)

    def _on_accept(self):
        enabled = self.enabled_check.isChecked()
        bundle_type = self.type_combo.currentData() if enabled else ""
        payload = self.current_payload if enabled else {}
        mode = self.mode_combo.currentData() or "append"
        self.metadata_service.begin_bulk_update()
        try:
            for path in self.paths:
                record = self.metadata_service.get_record(path, create=os.path.exists(path))
                if record is None:
                    continue
                if mode == "fill_empty" and record.bundle_enabled:
                    continue
                next_payload = dict(payload)
                if mode == "append" and record.bundle_enabled and isinstance(record.bundle_payload, dict):
                    next_payload = dict(record.bundle_payload)
                    next_payload.update(payload)
                self.metadata_service.update_record(
                    path,
                    bundle_enabled=enabled if mode == "replace" else (enabled or record.bundle_enabled),
                    bundle_type=bundle_type if enabled else ("" if mode == "replace" else record.bundle_type),
                    bundle_payload=next_payload if (enabled or mode != "replace") else {},
                )
        finally:
            self.metadata_service.end_bulk_update()
        self.accept()
