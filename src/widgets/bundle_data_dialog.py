from PySide6.QtWidgets import (
    QDialog,
    QVBoxLayout,
    QFormLayout,
    QGridLayout,
    QLineEdit,
    QTextEdit,
    QCheckBox,
    QComboBox,
    QDialogButtonBox,
    QToolBox,
    QWidget,
    QMessageBox,
    QLabel,
)


class BundleDataDialog(QDialog):
    """按包类型动态编辑包内容（V0.3.6：支持分组折叠、字段说明、必填校验、多列布局）。"""

    def __init__(self, bundle_definition: dict, payload=None, parent=None):
        super().__init__(parent)
        self.bundle_definition = bundle_definition or {}
        self.payload = dict(payload or {})
        self.editors = {}
        self.setWindowTitle(f"编辑包内容 - {self.bundle_definition.get('type_name', '')}")
        self.resize(760, 560)
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        toolbox = QToolBox()
        groups = {}
        layout_columns = max(1, int(self.bundle_definition.get("layout_columns", 1) or 1))

        for field in self.bundle_definition.get("fields", []):
            if not field.get("visible", True):
                continue
            if not self._field_is_visible(field):
                continue
            group_name = field.get("group", "基础") or "基础"
            if group_name not in groups:
                page = QWidget()
                grid = QGridLayout(page)
                column_forms = []
                for col in range(layout_columns):
                    form = QFormLayout()
                    form.setContentsMargins(0, 0, 0, 0)
                    grid.addLayout(form, 0, col)
                    column_forms.append(form)
                grid.setColumnStretch(layout_columns, 1)
                groups[group_name] = {
                    "page": page,
                    "forms": column_forms,
                    "count": 0,
                }
                toolbox.addItem(page, group_name)

            editor = self._create_editor(field)
            self.editors[field["field_key"]] = (field, editor)
            label_text = field.get("field_name", field["field_key"])
            if field.get("required", False):
                label_text += " *"
            label = QLabel(label_text)
            if field.get("field_description"):
                label.setToolTip(field.get("field_description", ""))
                editor.setToolTip(field.get("field_description", ""))
            group_ref = groups[group_name]
            form_index = group_ref["count"] % layout_columns
            group_ref["forms"][form_index].addRow(label, editor)
            group_ref["count"] += 1

        layout.addWidget(toolbox)
        button_box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        button_box.accepted.connect(self._on_accept)
        button_box.rejected.connect(self.reject)
        layout.addWidget(button_box)


    def _field_is_visible(self, field: dict) -> bool:
        rule = field.get("visible_when", {}) or {}
        if not rule:
            return True
        target_field = rule.get("field", "")
        target_value = str(rule.get("equals", "")).strip()
        current_value = str(self.payload.get(target_field, "")).strip()
        return current_value == target_value

    def _create_editor(self, field: dict):
        field_type = field.get("field_type", "text")
        value = self.payload.get(field["field_key"], field.get("default_value", ""))
        if field_type == "multiline":
            editor = QTextEdit()
            editor.setPlainText(str(value))
            editor.setMinimumHeight(90)
            return editor
        if field_type == "bool":
            editor = QCheckBox()
            editor.setChecked(bool(value))
            return editor
        if field_type == "select":
            editor = QComboBox()
            options = field.get("options", []) or []
            editor.addItems([str(item) for item in options])
            if str(value) in [str(item) for item in options]:
                editor.setCurrentText(str(value))
            return editor
        editor = QLineEdit()
        editor.setText(str(value))
        return editor

    def _collect_value(self, field, editor):
        field_type = field.get("field_type", "text")
        if field_type == "multiline":
            return editor.toPlainText().strip()
        if field_type == "bool":
            return editor.isChecked()
        if field_type == "select":
            return editor.currentText().strip()
        if field_type == "number":
            text = editor.text().strip()
            return float(text) if text else 0.0
        return editor.text().strip()

    def _on_accept(self):
        for field_key, (field, editor) in self.editors.items():
            value = self._collect_value(field, editor)
            if field.get("required", False):
                empty = False
                if isinstance(value, str) and not value.strip():
                    empty = True
                if value is None:
                    empty = True
                if empty:
                    QMessageBox.warning(self, "缺少必填项", f"字段“{field.get('field_name', field_key)}”为必填项。")
                    return
        self.accept()

    def get_payload(self):
        result = {}
        for field_key, (field, editor) in self.editors.items():
            result[field_key] = self._collect_value(field, editor)
        return result
