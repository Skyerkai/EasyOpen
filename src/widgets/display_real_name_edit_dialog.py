"""Alt+E：在项目收藏范围内编辑真实名（磁盘）与显示名（元数据）。"""
import os
import re
from pathlib import Path
from typing import Optional

from PySide6.QtWidgets import (
    QDialog,
    QVBoxLayout,
    QLabel,
    QLineEdit,
    QDialogButtonBox,
    QMessageBox,
    QFormLayout,
)

import sys

sys.path.insert(0, str(Path(__file__).parent.parent))
from commands.rename_with_metadata_command import RenameWithMetadataCommand


_WIN_INVALID = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


class DisplayRealNameEditDialog(QDialog):
    def __init__(self, path: str, main_window, parent=None):
        super().__init__(parent)
        self._mw = main_window
        self._orig_path = os.path.abspath(path)
        self._final_path = self._orig_path
        self.setWindowTitle("真实名与显示名")
        self.setMinimumWidth(420)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(f"路径：\n{self._orig_path}"))
        layout.addWidget(QLabel("（仅「项目收藏」根目录下的子项可使用本对话框）"))

        form = QFormLayout()
        self._real_edit = QLineEdit()
        self._real_edit.setText(os.path.basename(self._orig_path.rstrip(os.sep)))
        form.addRow("真实名（磁盘）", self._real_edit)

        self._disp_edit = QLineEdit()
        disp = os.path.basename(self._orig_path.rstrip(os.sep))
        if main_window.metadata_service is not None:
            try:
                disp = main_window.metadata_service.get_display_name(self._orig_path)
            except Exception:
                pass
        self._disp_edit.setText(disp)
        form.addRow("显示名（列表等）", self._disp_edit)
        layout.addLayout(form)

        layout.addWidget(
            QLabel(
                "• 修改真实名等同于在资源区对该项重命名（F2）。\n"
                "• 显示名保存在元数据中；列表内仅对项目收藏目录下的项生效。"
            )
        )

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def result_path(self) -> str:
        return self._final_path

    def _validate_basename(self, name: str) -> Optional[str]:
        s = (name or "").strip()
        if not s or s in (".", ".."):
            return "名称不能为空。"
        if s.endswith(".") or s.endswith(" "):
            return "名称不能以空格或句点结尾。"
        if _WIN_INVALID.search(s) and os.name == "nt":
            return "名称不能包含下列字符: < > : \" / \\ | ? *"
        return None

    def _on_accept(self):
        parent = os.path.dirname(self._orig_path)
        old_base = os.path.basename(self._orig_path.rstrip(os.sep))
        new_real = self._real_edit.text()
        err = self._validate_basename(new_real)
        if err:
            QMessageBox.warning(self, "真实名无效", err)
            return
        new_real = new_real.strip()
        new_disp = (self._disp_edit.text() or "").strip()
        if not new_disp:
            QMessageBox.warning(self, "显示名无效", "显示名不能为空。")
            return

        target = self._orig_path
        if new_real != old_base:
            new_path = os.path.join(parent, new_real)
            if os.path.exists(new_path):
                QMessageBox.warning(self, "无法重命名", "已存在同名文件或文件夹。")
                return
            cmd = RenameWithMetadataCommand(
                self._orig_path,
                new_path,
                self._mw.metadata_service,
                self._mw.file_service,
                self._mw.folder_service,
            )
            if not self._mw._command_invoker.execute_command(cmd):
                QMessageBox.warning(self, "重命名失败", "无法将项目重命名为该真实名。")
                return
            target = new_path
            self._final_path = target

        try:
            self._mw.metadata_service.ensure_record(target, is_folder=os.path.isdir(target))
            self._mw.metadata_service.update_record(target, display_name=new_disp)
        except Exception as e:
            QMessageBox.warning(self, "保存显示名失败", str(e))
            return

        self.accept()
