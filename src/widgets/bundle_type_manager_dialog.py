from PySide6.QtWidgets import (
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QListWidget,
    QFormLayout,
    QLineEdit,
    QTextEdit,
    QPushButton,
    QMessageBox,
    QComboBox,
    QCheckBox,
    QGroupBox,
    QFileDialog,
)

FIELD_TYPES = ["text", "multiline", "number", "bool", "select"]
FIELD_TEMPLATES = {
    "summary_required": {
        "field_key": "summary",
        "field_name": "摘要",
        "field_type": "multiline",
        "required": True,
        "visible": True,
        "group": "基础",
        "field_description": "必填。该内容会显示在右侧属性面板的包摘要区域。",
        "default_value": "",
        "options": [],
        "visible_when": {},
    },
    "description": {
        "field_key": "description",
        "field_name": "说明",
        "field_type": "multiline",
        "required": False,
        "visible": True,
        "group": "基础",
        "field_description": "补充说明。",
        "default_value": "",
        "options": [],
        "visible_when": {},
    },
    "status_select": {
        "field_key": "status",
        "field_name": "状态",
        "field_type": "select",
        "required": False,
        "visible": True,
        "group": "基础",
        "field_description": "状态选择字段。",
        "default_value": "",
        "options": ["未开始", "进行中", "已完成"],
        "visible_when": {},
    },
}


class BundleTypeManagerDialog(QDialog):
    """图形化包类型管理器（V0.3.7：补齐布局列数、导入导出、字段模板、选项联动定义）。"""

    def __init__(self, metadata_service, parent=None):
        super().__init__(parent)
        self.metadata_service = metadata_service
        self.current_fields = []
        self.setWindowTitle("自定义包属性")
        self.resize(1160, 760)
        self._setup_ui()
        self._load_registry()
        self._new_type()

    def _setup_ui(self):
        layout = QHBoxLayout(self)
        self.type_list = QListWidget()
        self.type_list.currentTextChanged.connect(self._on_type_selected)
        layout.addWidget(self.type_list, 2)

        right = QVBoxLayout()
        basic_group = QGroupBox("包类型信息")
        basic_form = QFormLayout(basic_group)
        self.type_id_edit = QLineEdit()
        self.type_name_edit = QLineEdit()
        self.description_edit = QTextEdit()
        self.description_edit.setFixedHeight(72)
        self.layout_columns_combo = QComboBox()
        self.layout_columns_combo.addItem("1 列", 1)
        self.layout_columns_combo.addItem("2 列", 2)
        self.layout_columns_combo.addItem("3 列", 3)
        basic_form.addRow("类型ID", self.type_id_edit)
        basic_form.addRow("类型名称", self.type_name_edit)
        basic_form.addRow("描述", self.description_edit)
        basic_form.addRow("编辑列数", self.layout_columns_combo)
        right.addWidget(basic_group)

        field_group = QGroupBox("字段定义")
        field_layout = QHBoxLayout(field_group)
        self.field_list = QListWidget()
        self.field_list.currentRowChanged.connect(self._on_field_selected)
        field_layout.addWidget(self.field_list, 2)

        editor_group = QGroupBox("字段编辑")
        editor_form = QFormLayout(editor_group)
        template_row = QHBoxLayout()
        self.field_template_combo = QComboBox()
        self.field_template_combo.addItem("请选择模板", "")
        for key, value in FIELD_TEMPLATES.items():
            self.field_template_combo.addItem(value.get("field_name", key), key)
        self.apply_template_button = QPushButton("套用模板")
        self.apply_template_button.clicked.connect(self._apply_template)
        template_row.addWidget(self.field_template_combo)
        template_row.addWidget(self.apply_template_button)

        self.field_key_edit = QLineEdit()
        self.field_name_edit = QLineEdit()
        self.field_group_edit = QLineEdit()
        self.field_type_combo = QComboBox()
        self.field_type_combo.addItems(FIELD_TYPES)
        self.field_required_check = QCheckBox("必填")
        self.field_visible_check = QCheckBox("可见")
        self.field_visible_check.setChecked(True)
        self.field_description_edit = QTextEdit()
        self.field_description_edit.setFixedHeight(60)
        self.field_default_edit = QLineEdit()
        self.field_options_edit = QLineEdit()
        self.field_options_edit.setPlaceholderText("select 类型使用，多个选项用逗号分隔")
        self.visible_when_field_edit = QComboBox()
        self.visible_when_field_edit.setEditable(True)
        self.visible_when_field_edit.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.visible_when_value_edit = QLineEdit()
        self.visible_when_value_edit.setPlaceholderText("例如：已完成")
        editor_form.addRow("字段模板", template_row)
        editor_form.addRow("字段键", self.field_key_edit)
        editor_form.addRow("字段名", self.field_name_edit)
        editor_form.addRow("分组", self.field_group_edit)
        editor_form.addRow("字段类型", self.field_type_combo)
        editor_form.addRow("", self.field_required_check)
        editor_form.addRow("", self.field_visible_check)
        editor_form.addRow("字段说明", self.field_description_edit)
        editor_form.addRow("默认值", self.field_default_edit)
        editor_form.addRow("选项", self.field_options_edit)
        editor_form.addRow("联动字段", self.visible_when_field_edit)
        editor_form.addRow("联动取值", self.visible_when_value_edit)

        editor_btn_row = QHBoxLayout()
        self.add_field_button = QPushButton("新增字段")
        self.update_field_button = QPushButton("更新字段")
        self.remove_field_button = QPushButton("删除字段")
        self.field_up_button = QPushButton("上移")
        self.field_down_button = QPushButton("下移")
        for btn in (self.add_field_button, self.update_field_button, self.remove_field_button, self.field_up_button, self.field_down_button):
            editor_btn_row.addWidget(btn)
        editor_form.addRow("", editor_btn_row)
        field_layout.addWidget(editor_group, 4)
        right.addWidget(field_group)

        bottom_row = QHBoxLayout()
        self.new_type_button = QPushButton("新建包类型")
        self.save_type_button = QPushButton("保存包类型")
        self.delete_type_button = QPushButton("删除包类型")
        self.export_types_button = QPushButton("导出包类型")
        self.import_types_button = QPushButton("导入包类型")
        self.close_button = QPushButton("关闭")
        bottom_row.addWidget(self.new_type_button)
        bottom_row.addWidget(self.save_type_button)
        bottom_row.addWidget(self.delete_type_button)
        bottom_row.addWidget(self.export_types_button)
        bottom_row.addWidget(self.import_types_button)
        bottom_row.addStretch(1)
        bottom_row.addWidget(self.close_button)
        right.addLayout(bottom_row)
        layout.addLayout(right, 6)

        self.new_type_button.clicked.connect(self._new_type)
        self.save_type_button.clicked.connect(self._save_type)
        self.delete_type_button.clicked.connect(self._delete_type)
        self.close_button.clicked.connect(self.accept)
        self.add_field_button.clicked.connect(self._add_field)
        self.update_field_button.clicked.connect(self._update_field)
        self.remove_field_button.clicked.connect(self._remove_field)
        self.field_up_button.clicked.connect(lambda: self._move_field(-1))
        self.field_down_button.clicked.connect(lambda: self._move_field(1))
        self.export_types_button.clicked.connect(self._export_types)
        self.import_types_button.clicked.connect(self._import_types)

    def _load_registry(self):
        self.registry = self.metadata_service.get_bundle_type_registry()
        self.type_list.clear()
        for type_id in sorted(self.registry.keys()):
            self.type_list.addItem(type_id)

    def _refresh_field_list(self):
        self.field_list.clear()
        for field in self.current_fields:
            group = field.get("group", "默认")
            visible = "显示" if field.get("visible", True) else "隐藏"
            required = "必填" if field.get("required", False) else "可选"
            linkage = ""
            if field.get("visible_when"):
                linkage = f" 联动:{field['visible_when'].get('field')}={field['visible_when'].get('equals')}"
            self.field_list.addItem(f"[{group}] {field.get('field_name', '')} ({field.get('field_key', '')}) - {required}/{visible}{linkage}")

    def _new_type(self):
        self.type_list.clearSelection()
        self.current_fields = []
        self.type_id_edit.setReadOnly(False)
        self.type_id_edit.clear()
        self.type_name_edit.clear()
        self.description_edit.clear()
        self.layout_columns_combo.setCurrentIndex(0)
        self.delete_type_button.setEnabled(False)
        self._clear_field_editor()
        self._refresh_field_list()

    def _clear_field_editor(self):
        self.field_template_combo.setCurrentIndex(0)
        self.field_key_edit.clear()
        self.field_name_edit.clear()
        self.field_group_edit.setText("基础")
        self.field_type_combo.setCurrentText("text")
        self.field_required_check.setChecked(False)
        self.field_visible_check.setChecked(True)
        self.field_description_edit.clear()
        self.field_default_edit.clear()
        self.field_options_edit.clear()
        self.visible_when_field_edit.clear()
        self._refresh_visible_when_candidates()
        self.visible_when_value_edit.clear()

    def _apply_template(self):
        template_id = self.field_template_combo.currentData()
        if not template_id:
            return
        template = FIELD_TEMPLATES.get(template_id)
        if not template:
            return
        self.field_key_edit.setText(template.get("field_key", ""))
        self.field_name_edit.setText(template.get("field_name", ""))
        self.field_group_edit.setText(template.get("group", "基础"))
        self.field_type_combo.setCurrentText(template.get("field_type", "text"))
        self.field_required_check.setChecked(bool(template.get("required", False)))
        self.field_visible_check.setChecked(bool(template.get("visible", True)))
        self.field_description_edit.setPlainText(template.get("field_description", ""))
        self.field_default_edit.setText(str(template.get("default_value", "")))
        self.field_options_edit.setText(", ".join(template.get("options", [])))
        visible_when = template.get("visible_when", {}) or {}
        idx2 = self.visible_when_field_edit.findText(visible_when.get("field", ""))
        if idx2 >= 0:
            self.visible_when_field_edit.setCurrentIndex(idx2)
        else:
            self.visible_when_field_edit.setEditText(visible_when.get("field", ""))
        self.visible_when_value_edit.setText(str(visible_when.get("equals", "")))

    def _refresh_visible_when_candidates(self):
        current = self.visible_when_field_edit.currentText() if hasattr(self.visible_when_field_edit, "currentText") else ""
        self.visible_when_field_edit.clear()
        self.visible_when_field_edit.addItem("", "")
        for field in self.current_fields:
            key = field.get("field_key", "")
            if key:
                self.visible_when_field_edit.addItem(key, key)
        if current:
            idx = self.visible_when_field_edit.findText(current)
            if idx >= 0:
                self.visible_when_field_edit.setCurrentIndex(idx)
            else:
                self.visible_when_field_edit.setEditText(current)

    def _on_type_selected(self, type_id: str):
        if not type_id:
            return
        definition = self.registry.get(type_id, {})
        self.type_id_edit.setText(definition.get("type_id", type_id))
        self.type_name_edit.setText(definition.get("type_name", ""))
        self.description_edit.setPlainText(definition.get("description", ""))
        idx = self.layout_columns_combo.findData(int(definition.get("layout_columns", 1) or 1))
        self.layout_columns_combo.setCurrentIndex(max(idx, 0))
        self.current_fields = list(definition.get("fields", []))
        self._refresh_field_list()
        self._refresh_visible_when_candidates()
        builtin = bool(definition.get("builtin", False))
        self.type_id_edit.setReadOnly(builtin)
        self.delete_type_button.setEnabled(not builtin)
        self._clear_field_editor()

    def _on_field_selected(self, row: int):
        if row < 0 or row >= len(self.current_fields):
            return
        field = self.current_fields[row]
        self.field_key_edit.setText(field.get("field_key", ""))
        self.field_name_edit.setText(field.get("field_name", ""))
        self.field_group_edit.setText(field.get("group", "基础"))
        self.field_type_combo.setCurrentText(field.get("field_type", "text"))
        self.field_required_check.setChecked(bool(field.get("required", False)))
        self.field_visible_check.setChecked(bool(field.get("visible", True)))
        self.field_description_edit.setPlainText(field.get("field_description", ""))
        self.field_default_edit.setText(str(field.get("default_value", "")))
        self.field_options_edit.setText(", ".join(field.get("options", [])))
        visible_when = field.get("visible_when", {}) or {}
        idx2 = self.visible_when_field_edit.findText(visible_when.get("field", ""))
        if idx2 >= 0:
            self.visible_when_field_edit.setCurrentIndex(idx2)
        else:
            self.visible_when_field_edit.setEditText(visible_when.get("field", ""))
        self.visible_when_value_edit.setText(str(visible_when.get("equals", "")))

    def _build_field_from_editor(self):
        field_key = self.field_key_edit.text().strip()
        field_name = self.field_name_edit.text().strip()
        if not field_key or not field_name:
            raise ValueError("字段键和字段名不能为空")
        options = [item.strip() for item in self.field_options_edit.text().split(',') if item.strip()]
        visible_when = {}
        visible_when_field = self.visible_when_field_edit.currentText().strip()
        if visible_when_field:
            visible_when = {
                "field": visible_when_field,
                "equals": self.visible_when_value_edit.text().strip(),
            }
        return {
            "field_key": field_key,
            "field_name": field_name,
            "field_type": self.field_type_combo.currentText(),
            "required": self.field_required_check.isChecked(),
            "visible": self.field_visible_check.isChecked(),
            "group": self.field_group_edit.text().strip() or "基础",
            "field_description": self.field_description_edit.toPlainText().strip(),
            "default_value": self.field_default_edit.text().strip(),
            "options": options,
            "visible_when": visible_when,
        }

    def _add_field(self):
        try:
            self.current_fields.append(self._build_field_from_editor())
            self._refresh_field_list()
            self._refresh_visible_when_candidates()
            self._clear_field_editor()
        except Exception as e:
            QMessageBox.warning(self, "新增失败", str(e))

    def _update_field(self):
        row = self.field_list.currentRow()
        if row < 0:
            return
        try:
            self.current_fields[row] = self._build_field_from_editor()
            self._refresh_field_list()
            self._refresh_visible_when_candidates()
            self.field_list.setCurrentRow(row)
        except Exception as e:
            QMessageBox.warning(self, "更新失败", str(e))

    def _remove_field(self):
        row = self.field_list.currentRow()
        if row < 0:
            return
        self.current_fields.pop(row)
        self._refresh_field_list()
        self._refresh_visible_when_candidates()
        self._clear_field_editor()

    def _move_field(self, direction: int):
        row = self.field_list.currentRow()
        target = row + direction
        if row < 0 or target < 0 or target >= len(self.current_fields):
            return
        self.current_fields[row], self.current_fields[target] = self.current_fields[target], self.current_fields[row]
        self._refresh_field_list()
        self._refresh_visible_when_candidates()
        self.field_list.setCurrentRow(target)

    def _save_type(self):
        type_id = self.type_id_edit.text().strip()
        type_name = self.type_name_edit.text().strip()
        if not type_id or not type_name:
            QMessageBox.warning(self, "保存失败", "类型ID和类型名称不能为空")
            return
        definition = {
            "type_id": type_id,
            "type_name": type_name,
            "description": self.description_edit.toPlainText().strip(),
            "builtin": self.registry.get(type_id, {}).get("builtin", False),
            "layout_columns": self.layout_columns_combo.currentData(),
            "fields": list(self.current_fields),
        }
        self.metadata_service.save_bundle_type_definition(type_id, definition)
        self._load_registry()
        items = self.type_list.findItems(type_id, 0)
        if items:
            self.type_list.setCurrentItem(items[0])

    def _delete_type(self):
        type_id = self.type_id_edit.text().strip()
        if not type_id:
            return
        self.metadata_service.delete_bundle_type_definition(type_id)
        self._load_registry()
        self._new_type()

    def _export_types(self):
        target, _ = QFileDialog.getSaveFileName(self, "导出包类型", "bundle_types.json", "JSON Files (*.json)")
        if not target:
            return
        ok = self.metadata_service.export_bundle_types(target)
        QMessageBox.information(self, "导出包类型", "导出成功" if ok else "导出失败")

    def _import_types(self):
        source, _ = QFileDialog.getOpenFileName(self, "导入包类型", "", "JSON Files (*.json)")
        if not source:
            return
        ok = self.metadata_service.import_bundle_types(source)
        QMessageBox.information(self, "导入包类型", "导入成功" if ok else "导入失败")
        self._load_registry()
