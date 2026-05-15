from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLineEdit,
    QTextEdit,
    QVBoxLayout,
)


class CaseDefinitionDialog(QDialog):
    """算例定义弹窗（V0.1 简化版）。"""

    def __init__(self, case_meta=None, parent=None):
        super().__init__(parent)
        self.case_meta = dict(case_meta or {})
        self.setWindowTitle("算例定义")
        self.resize(520, 420)
        self._setup_ui()
        self._load_data()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.case_name_edit = QLineEdit()
        self.template_edit = QLineEdit()
        self.tags_edit = QLineEdit()
        self.summary_edit = QTextEdit()
        self.condition_edit = QTextEdit()

        self.summary_edit.setPlaceholderText("请输入算例摘要")
        self.condition_edit.setPlaceholderText("请输入工况/条件说明")

        form.addRow("算例名称", self.case_name_edit)
        form.addRow("模板名称", self.template_edit)
        form.addRow("标签（逗号分隔）", self.tags_edit)
        form.addRow("摘要", self.summary_edit)
        form.addRow("条件说明", self.condition_edit)

        layout.addLayout(form)

        button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        button_box.accepted.connect(self.accept)
        button_box.rejected.connect(self.reject)
        layout.addWidget(button_box)

    def _load_data(self):
        self.case_name_edit.setText(self.case_meta.get("case_name", ""))
        self.template_edit.setText(self.case_meta.get("template_name", ""))
        self.tags_edit.setText(", ".join(self.case_meta.get("tags", [])))
        self.summary_edit.setPlainText(self.case_meta.get("summary", ""))
        self.condition_edit.setPlainText(self.case_meta.get("condition", ""))

    def get_case_meta(self):
        tags = [item.strip() for item in self.tags_edit.text().split(',') if item.strip()]
        return {
            "case_name": self.case_name_edit.text().strip(),
            "template_name": self.template_edit.text().strip(),
            "tags": tags,
            "summary": self.summary_edit.toPlainText().strip(),
            "condition": self.condition_edit.toPlainText().strip(),
        }
