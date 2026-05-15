import os
from enum import Enum, auto

from PySide6.QtWidgets import QCheckBox, QDialog, QVBoxLayout, QLabel, QDialogButtonBox, QPushButton


class PasteConflictChoice(Enum):
    SKIP = auto()
    REPLACE = auto()
    RENAME = auto()


def unique_destination_path(target_dir: str, base_name: str, is_folder: bool) -> str:
    stem, ext = os.path.splitext(base_name)
    candidate = os.path.join(target_dir, base_name)
    n = 0
    while os.path.exists(candidate):
        n += 1
        if is_folder or not ext:
            candidate = os.path.join(target_dir, f"{base_name} ({n})")
        else:
            candidate = os.path.join(target_dir, f"{stem} ({n}){ext}")
    return candidate


class PasteConflictDialog(QDialog):
    """目标已存在时：跳过 / 替换 / 自动重命名；可选「对所有后续冲突使用相同选择」。"""

    def __init__(self, src_path: str, dst_path: str, is_folder: bool, parent=None):
        super().__init__(parent)
        self.setWindowTitle("目标已存在")
        self._choice = PasteConflictChoice.SKIP
        self.apply_all_checkbox = QCheckBox("对所有后续冲突使用相同选择")
        layout = QVBoxLayout(self)
        kind = "文件夹" if is_folder else "文件"
        layout.addWidget(
            QLabel(
                f"已存在同名{kind}：\n{dst_path}\n\n"
                f"来源：\n{src_path}\n\n请选择处理方式。"
            )
        )
        layout.addWidget(self.apply_all_checkbox)
        box = QDialogButtonBox()
        skip_btn = QPushButton("跳过")
        rep_btn = QPushButton("替换")
        ren_btn = QPushButton("自动重命名")
        box.addButton(skip_btn, QDialogButtonBox.ButtonRole.ActionRole)
        box.addButton(rep_btn, QDialogButtonBox.ButtonRole.ActionRole)
        box.addButton(ren_btn, QDialogButtonBox.ButtonRole.ActionRole)
        skip_btn.clicked.connect(lambda: self._pick(PasteConflictChoice.SKIP))
        rep_btn.clicked.connect(lambda: self._pick(PasteConflictChoice.REPLACE))
        ren_btn.clicked.connect(lambda: self._pick(PasteConflictChoice.RENAME))
        layout.addWidget(box)

    def _pick(self, c: PasteConflictChoice):
        self._choice = c
        self.accept()

    def choice(self) -> PasteConflictChoice:
        return self._choice

    def apply_to_all(self) -> bool:
        return self.apply_all_checkbox.isChecked()
