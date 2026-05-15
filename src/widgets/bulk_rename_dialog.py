# -*- coding: utf-8 -*-
"""批量重命名对话框。

支持模板变量：
    - ``{name}``  原始完整名（含扩展名）
    - ``{stem}``  主名（不含扩展名）
    - ``{ext}``   扩展名（不含点）
    - ``{NNN}``   序号（不足位数补 0），位数由 ``#`` 数量决定
    - ``{N}``     序号原始数值
    - ``{date}``  当前日期 ``YYYY-MM-DD``
    - ``{time}``  当前时间 ``HHMMSS``
    - ``{mtime}`` 文件修改日期 ``YYYY-MM-DD``
    - ``{idx}``   1 起的索引
    - ``{idx0}``  0 起的索引

执行流程：
    1. 用户调整模板/起始值后立即在表格中预览新名；
    2. 检测目标名重复 / 与磁盘冲突，红色高亮并禁用 ``执行``；
    3. 确认后通过 ``rename_executor(old_path, new_basename)`` 真正落盘，所有失败收集后展示。
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterable, List, Optional, Tuple

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)


_TOKEN_HELP = (
    "可用变量：{name} {stem} {ext} {date} {time} {mtime} {idx} {idx0} {N} {NN} {NNN}"
    "（{NNN} 控制序号位数）。"
)


@dataclass
class RenamePlanRow:
    old_path: str
    old_basename: str
    is_folder: bool
    new_basename: str = ""
    error: str = ""


def _format_template(template: str, *, idx: int, idx0: int, num: int, padding: int,
                     stem: str, ext: str, name: str, mtime: Optional[datetime]) -> str:
    """Render a filename from the template. ``num`` is the running counter."""
    now = datetime.now()
    repl = {
        "{name}": name,
        "{stem}": stem,
        "{ext}": ext,
        "{idx}": str(idx),
        "{idx0}": str(idx0),
        "{date}": now.strftime("%Y-%m-%d"),
        "{time}": now.strftime("%H%M%S"),
        "{mtime}": mtime.strftime("%Y-%m-%d") if isinstance(mtime, datetime) else "",
        "{N}": str(num),
    }
    out = template
    for key, value in repl.items():
        out = out.replace(key, value)

    # {NNN} - 任意数量 N 的占位符 → 用 padding 补 0
    def _pad_repl(match: re.Match) -> str:
        token = match.group(0)
        return str(num).zfill(max(padding, len(token) - 2))

    out = re.sub(r"\{N{2,}\}", _pad_repl, out)
    return out


class BulkRenameDialog(QDialog):
    """模板式批量重命名（先预览再执行）。"""

    def __init__(
        self,
        items: Iterable[Tuple[str, bool, Optional[datetime]]],
        rename_executor: Callable[[str, str], Tuple[bool, str]],
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.setWindowTitle("批量重命名")
        self.resize(900, 540)
        self._executor = rename_executor
        self._rows: List[RenamePlanRow] = []
        self._mtimes: List[Optional[datetime]] = []
        for path, is_folder, mtime in items:
            if not path:
                continue
            base = os.path.basename(path) or path
            self._rows.append(RenamePlanRow(
                old_path=path,
                old_basename=base,
                is_folder=bool(is_folder),
            ))
            self._mtimes.append(mtime)
        if not self._rows:
            raise ValueError("批量重命名需要至少一个条目")
        self._setup_ui()
        self._update_preview()

    # ------------------------------------------------------------------
    # UI
    # ------------------------------------------------------------------
    def _setup_ui(self):
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self._template_edit = QLineEdit("{stem}_{NNN}{ext}")
        self._template_edit.setToolTip(_TOKEN_HELP)
        self._template_edit.textChanged.connect(self._update_preview)
        form.addRow("命名模板：", self._template_edit)

        counter_row = QHBoxLayout()
        self._start_spin = QSpinBox()
        self._start_spin.setRange(0, 999_999)
        self._start_spin.setValue(1)
        self._start_spin.valueChanged.connect(self._update_preview)
        self._step_spin = QSpinBox()
        self._step_spin.setRange(1, 100)
        self._step_spin.setValue(1)
        self._step_spin.valueChanged.connect(self._update_preview)
        self._padding_spin = QSpinBox()
        self._padding_spin.setRange(1, 8)
        self._padding_spin.setValue(3)
        self._padding_spin.valueChanged.connect(self._update_preview)
        counter_row.addWidget(QLabel("起始："))
        counter_row.addWidget(self._start_spin)
        counter_row.addSpacing(16)
        counter_row.addWidget(QLabel("步长："))
        counter_row.addWidget(self._step_spin)
        counter_row.addSpacing(16)
        counter_row.addWidget(QLabel("位数："))
        counter_row.addWidget(self._padding_spin)
        counter_row.addStretch(1)
        form.addRow("序号：", self._wrap_layout(counter_row))

        replace_row = QHBoxLayout()
        self._search_edit = QLineEdit()
        self._search_edit.setPlaceholderText("查找（可空）")
        self._search_edit.textChanged.connect(self._update_preview)
        self._replace_edit = QLineEdit()
        self._replace_edit.setPlaceholderText("替换为")
        self._replace_edit.textChanged.connect(self._update_preview)
        self._regex_check = QCheckBox("正则")
        self._regex_check.toggled.connect(self._update_preview)
        replace_row.addWidget(self._search_edit, 2)
        replace_row.addWidget(QLabel("→"))
        replace_row.addWidget(self._replace_edit, 2)
        replace_row.addWidget(self._regex_check)
        form.addRow("查找替换：", self._wrap_layout(replace_row))

        self._keep_ext_check = QCheckBox("结果若没有扩展名则保留原扩展名")
        self._keep_ext_check.setChecked(True)
        self._keep_ext_check.toggled.connect(self._update_preview)
        form.addRow("", self._keep_ext_check)

        layout.addLayout(form)

        self._info_label = QLabel(_TOKEN_HELP)
        self._info_label.setStyleSheet("color:#475569;")
        layout.addWidget(self._info_label)

        self._table = QTableWidget(len(self._rows), 3, self)
        self._table.setHorizontalHeaderLabels(["原名", "→ 新名", "状态"])
        self._table.horizontalHeader().setStretchLastSection(False)
        self._table.setAlternatingRowColors(True)
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.setColumnWidth(0, 320)
        self._table.setColumnWidth(1, 360)
        layout.addWidget(self._table, 1)

        self._summary_label = QLabel("")
        self._summary_label.setStyleSheet("color:#0f172a;")
        layout.addWidget(self._summary_label)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self._execute_button = QPushButton("执行重命名")
        self._execute_button.setDefault(True)
        self._execute_button.clicked.connect(self._on_execute)
        buttons.addButton(self._execute_button, QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    @staticmethod
    def _wrap_layout(inner) -> QWidget:
        w = QWidget()
        w.setLayout(inner)
        return w

    # ------------------------------------------------------------------
    # Preview
    # ------------------------------------------------------------------
    def _update_preview(self):
        template = self._template_edit.text() or "{name}"
        search_pat = self._search_edit.text() or ""
        replace_pat = self._replace_edit.text() or ""
        regex = self._regex_check.isChecked()
        keep_ext = self._keep_ext_check.isChecked()
        start = int(self._start_spin.value())
        step = int(self._step_spin.value())
        padding = int(self._padding_spin.value())

        compiled = None
        regex_error = ""
        if regex and search_pat:
            try:
                compiled = re.compile(search_pat)
            except re.error as e:
                regex_error = str(e)

        plan_names: List[str] = []
        errors: List[str] = []
        used_lower: dict = {}
        for i, row in enumerate(self._rows):
            base = row.old_basename
            if row.is_folder:
                stem, ext = base, ""
            else:
                stem_path = Path(base)
                stem = stem_path.stem
                ext = stem_path.suffix  # contains leading "."
            num = start + i * step
            mtime = self._mtimes[i] if i < len(self._mtimes) else None
            try:
                rendered = _format_template(
                    template,
                    idx=i + 1,
                    idx0=i,
                    num=num,
                    padding=padding,
                    stem=stem,
                    ext=ext.lstrip("."),
                    name=base,
                    mtime=mtime,
                )
            except Exception as e:
                rendered = base
                regex_error = regex_error or f"模板错误：{e}"

            if search_pat:
                try:
                    if compiled is not None:
                        rendered = compiled.sub(replace_pat, rendered)
                    elif not regex:
                        rendered = rendered.replace(search_pat, replace_pat)
                except Exception:
                    pass

            rendered = rendered.strip()
            if not rendered:
                rendered = base
            if keep_ext and not row.is_folder and "." not in rendered and ext:
                rendered = rendered + ext

            error = ""
            if rendered == base:
                error = ""  # 没改名也允许，执行时跳过
            else:
                invalid_chars = set('<>:"/\\|?*')
                if any(ch in rendered for ch in invalid_chars):
                    error = "名称包含非法字符"

            key = rendered.lower()
            if key in used_lower:
                error = error or "与其它行新名重复"
            else:
                used_lower[key] = i
            plan_names.append(rendered)
            row.new_basename = rendered
            row.error = error
            if error:
                errors.append(f"第 {i+1} 行：{error}")

        # 检查与现有磁盘上其它（非自身）项的冲突
        for i, row in enumerate(self._rows):
            if not row.new_basename or row.new_basename == row.old_basename:
                continue
            parent = os.path.dirname(row.old_path)
            target = os.path.join(parent, row.new_basename)
            if os.path.exists(target) and os.path.normcase(target) != os.path.normcase(row.old_path):
                row.error = row.error or "目标文件已存在"
                errors.append(f"第 {i+1} 行：目标文件已存在")

        # 渲染表格
        for i, row in enumerate(self._rows):
            old_item = QTableWidgetItem(row.old_basename)
            new_item = QTableWidgetItem(row.new_basename)
            status_item = QTableWidgetItem(row.error if row.error else "✓")
            if row.error:
                for it in (old_item, new_item, status_item):
                    it.setForeground(QColor("#b91c1c"))
                    it.setBackground(QColor("#fef2f2"))
            elif row.new_basename == row.old_basename:
                for it in (old_item, new_item, status_item):
                    it.setForeground(QColor("#94a3b8"))
            self._table.setItem(i, 0, old_item)
            self._table.setItem(i, 1, new_item)
            self._table.setItem(i, 2, status_item)

        msg_parts = [f"共 {len(self._rows)} 项"]
        renamed = sum(1 for r in self._rows if r.new_basename != r.old_basename and not r.error)
        msg_parts.append(f"待重命名 {renamed}")
        if errors:
            msg_parts.append(f"<span style='color:#dc2626'>错误 {len(errors)}</span>")
        if regex_error:
            msg_parts.append(f"<span style='color:#dc2626'>正则错误：{regex_error}</span>")
        self._summary_label.setText(" / ".join(msg_parts))
        self._execute_button.setEnabled(not errors and not regex_error and renamed > 0)

    # ------------------------------------------------------------------
    # Execution
    # ------------------------------------------------------------------
    def _on_execute(self):
        plan = [
            r for r in self._rows
            if r.new_basename and not r.error and r.new_basename != r.old_basename
        ]
        if not plan:
            QMessageBox.information(self, "无可执行项", "没有需要重命名的项。")
            return
        confirm = QMessageBox.question(
            self,
            "确认批量重命名",
            f"将对 {len(plan)} 个项目执行重命名，是否继续？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if confirm != QMessageBox.StandardButton.Yes:
            return
        succeeded: List[Tuple[str, str]] = []
        failed: List[Tuple[str, str, str]] = []
        for r in plan:
            QApplication.processEvents()
            try:
                ok, reason = self._executor(r.old_path, r.new_basename)
            except Exception as e:
                ok, reason = False, str(e)
            if ok:
                succeeded.append((r.old_path, r.new_basename))
            else:
                failed.append((r.old_path, r.new_basename, reason or "未知错误"))
        msg_lines = [f"成功 {len(succeeded)} 项，失败 {len(failed)} 项。"]
        if failed:
            msg_lines.append("\n失败详情：")
            for old, new, reason in failed[:20]:
                msg_lines.append(f"- {os.path.basename(old)} → {new} : {reason}")
            if len(failed) > 20:
                msg_lines.append(f"...另有 {len(failed) - 20} 项")
        QMessageBox.information(self, "批量重命名结果", "\n".join(msg_lines))
        if not failed:
            self.accept()
        else:
            self._update_preview()
