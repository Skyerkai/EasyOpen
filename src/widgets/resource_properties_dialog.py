# -*- coding: utf-8 -*-
"""资源管理器风格的「属性」对话框（仅常规页；系统完整标签用下方按钮）。"""
from __future__ import annotations

import os
import sys
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QFileInfo, Qt, QThread, QObject, Signal, QTimer
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
    QFileIconProvider,
)

from utils.folder_stats_worker import FolderStatsWorker
from utils.special_paths import is_this_pc_path, normalize_nav_path, tab_title_for_path


def _format_bytes(n: int) -> str:
    if n < 1024:
        return f"{n} 字节"
    units = ["KB", "MB", "GB", "TB"]
    v = float(n)
    for u in units:
        v /= 1024.0
        if v < 1024.0:
            return f"{v:.2f} {u}（{n:,} 字节）"
    return f"{v:.2f} PB（{n:,} 字节）"


def _format_dt(ts: float) -> str:
    try:
        return datetime.fromtimestamp(ts).strftime("%Y年%m月%d日 %H:%M:%S")
    except (OSError, ValueError, OverflowError):
        return "—"


def _display_name_for_path(path: str) -> str:
    """盘符根等 Path.name 为空时仍给出可读名称。"""
    if is_this_pc_path(path):
        return tab_title_for_path(path)
    ap = os.path.abspath(path)
    base = Path(ap).name
    if base:
        return base
    drive, rest = os.path.splitdrive(ap)
    if drive and (rest.rstrip("\\") or "") == "":
        letter = drive.rstrip(":").upper()
        return f"本地磁盘 ({letter}:)"
    return base or ap


class ResourcePropertiesDialog(QDialog):
    def __init__(self, target_path: str, parent=None):
        super().__init__(parent)
        self._path = normalize_nav_path(target_path or "")
        self._virtual_this_pc = is_this_pc_path(self._path)
        if self._virtual_this_pc:
            self._is_dir = True
        else:
            self._is_dir = os.path.isdir(self._path)
        self._stats_thread: QThread | None = None
        self._stats_worker: QObject | None = None
        self._stats_closing = False
        self._dirty_attrs = False
        self._initial_ro = False
        self._initial_hi = False
        self.setWindowTitle(f"{_display_name_for_path(self._path)} 属性")
        self.setMinimumWidth(460)
        self._build_ui()
        self._load_static_fields()
        if self._is_dir and os.path.isdir(self._path):
            self._start_folder_stats()
        self._apply_button.setEnabled(False)

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.addWidget(self._build_general_tab())

        row = QHBoxLayout()
        self._sys_btn = QPushButton("在系统属性中打开(&S)…")
        self._sys_btn.clicked.connect(self._open_system_properties)
        if sys.platform != "win32":
            self._sys_btn.setVisible(False)
        row.addWidget(self._sys_btn)
        row.addStretch(1)
        layout.addLayout(row)

        self._buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel | QDialogButtonBox.StandardButton.Apply
        )
        self._apply_button = self._buttons.button(QDialogButtonBox.StandardButton.Apply)
        self._apply_button.setEnabled(False)
        self._buttons.accepted.connect(self.accept)
        self._buttons.rejected.connect(self.reject)
        self._buttons.clicked.connect(self._on_button_box_clicked)
        layout.addWidget(self._buttons)

    def _build_general_tab(self) -> QWidget:
        w = QWidget()
        outer = QVBoxLayout(w)

        head = QHBoxLayout()
        self._icon_label = QLabel()
        self._icon_label.setFixedSize(48, 48)
        self._icon_label.setScaledContents(True)
        head.addWidget(self._icon_label)
        self._name_edit = QLineEdit()
        self._name_edit.setReadOnly(True)
        head.addWidget(self._name_edit, 1)
        outer.addLayout(head)

        form = QFormLayout()
        self._type_lbl = QLabel()
        self._loc_lbl = QLabel()
        self._loc_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._size_lbl = QLabel()
        self._disk_lbl = QLabel()
        self._contains_lbl = QLabel()
        self._created_lbl = QLabel()
        self._modified_lbl = QLabel()
        form.addRow("类型:", self._type_lbl)
        form.addRow("位置:", self._loc_lbl)
        form.addRow("大小:", self._size_lbl)
        if self._is_dir:
            form.addRow("占用空间:", self._disk_lbl)
            form.addRow("包含:", self._contains_lbl)
        form.addRow("创建时间:", self._created_lbl)
        if not self._is_dir:
            form.addRow("修改时间:", self._modified_lbl)
        outer.addLayout(form)

        grp = QGroupBox("属性")
        g = QGridLayout(grp)
        self._cb_ro = QCheckBox("只读(&R)")
        self._cb_ro.setTristate(self._is_dir)
        self._cb_hi = QCheckBox("隐藏(&H)")
        self._cb_ro.stateChanged.connect(self._on_attr_changed)
        self._cb_hi.stateChanged.connect(self._on_attr_changed)
        g.addWidget(self._cb_ro, 0, 0)
        g.addWidget(self._cb_hi, 0, 1)
        if self._is_dir:
            hint = QLabel("（文件夹只读表示其下文件均为只读时的系统状态）")
            hint.setStyleSheet("color: #666; font-size: 11px;")
            g.addWidget(hint, 1, 0, 1, 2)
        outer.addWidget(grp)
        outer.addStretch(1)
        return w

    def _load_static_fields(self):
        p = Path(self._path)
        prov = QFileIconProvider()
        ico = prov.icon(QFileInfo(str(p)))
        pix = ico.pixmap(48, 48)
        self._icon_label.setPixmap(pix)
        self._name_edit.setText(_display_name_for_path(self._path))

        if self._virtual_this_pc:
            self._type_lbl.setText("系统位置")
            self._loc_lbl.setText("（虚拟根：驱动器与常用文件夹）")
            self._size_lbl.setText("—")
            self._disk_lbl.setText("—")
            self._contains_lbl.setText("—")
            self._created_lbl.setText("—")
            self._sys_btn.setEnabled(False)
            self._sys_btn.setToolTip("「此电脑」为应用内汇总视图，请在列表中选中具体文件夹后再打开系统属性。")
            self._cb_ro.setEnabled(False)
            self._cb_hi.setEnabled(False)
            return

        if self._is_dir:
            self._type_lbl.setText("文件夹")
            self._loc_lbl.setText(str(p.parent) if p.parent != p else str(p))
            self._size_lbl.setText("计算中…")
            self._disk_lbl.setText("计算中…")
            self._contains_lbl.setText("计算中…")
        else:
            self._type_lbl.setText(f"{p.suffix.upper().lstrip('.') or '文件'} 文件")
            self._loc_lbl.setText(str(p.parent))
            try:
                sz = p.stat().st_size
                self._size_lbl.setText(_format_bytes(sz))
            except OSError:
                self._size_lbl.setText("—")
            self._disk_lbl.hide()
            self._contains_lbl.hide()

        try:
            st = p.stat()
            created = getattr(st, "st_birthtime", st.st_ctime)
            self._created_lbl.setText(_format_dt(created))
            if not self._is_dir:
                self._modified_lbl.setText(_format_dt(st.st_mtime))
        except OSError:
            self._created_lbl.setText("—")

        self._load_win_attrs()

    def _load_win_attrs(self):
        if self._virtual_this_pc:
            return
        if sys.platform != "win32":
            self._cb_ro.setEnabled(False)
            self._cb_hi.setEnabled(False)
            return
        try:
            import ctypes
            from ctypes import wintypes

            FILE_ATTRIBUTE_READONLY = 0x1
            FILE_ATTRIBUTE_HIDDEN = 0x2
            GetFileAttributesW = ctypes.windll.kernel32.GetFileAttributesW
            GetFileAttributesW.argtypes = [wintypes.LPCWSTR]
            GetFileAttributesW.restype = wintypes.DWORD
            INVALID = 0xFFFFFFFF
            attr = GetFileAttributesW(self._path)
            if attr == INVALID:
                return
            self._initial_ro = bool(attr & FILE_ATTRIBUTE_READONLY)
            self._initial_hi = bool(attr & FILE_ATTRIBUTE_HIDDEN)
            self._cb_hi.setChecked(self._initial_hi)
            if self._is_dir:
                self._cb_ro.setCheckState(
                    Qt.CheckState.Checked if self._initial_ro else Qt.CheckState.Unchecked
                )
            else:
                self._cb_ro.setChecked(self._initial_ro)
        except Exception:
            self._cb_ro.setEnabled(False)
            self._cb_hi.setEnabled(False)

    def _on_attr_changed(self, *_args):
        self._dirty_attrs = True
        self._apply_button.setEnabled(True)

    def _start_folder_stats(self):
        self._stats_thread = QThread(self)
        worker = FolderStatsWorker(self._path)
        worker.moveToThread(self._stats_thread)
        th = self._stats_thread
        self._stats_thread.started.connect(worker.run)
        # finished 负载为 (total_bytes, files, dirs, err)；用 object 传递，避免 total 超过 32 位 int 时 shiboken 溢出。
        # 不可将带多整型参数的 finished 直接连到 quit/deleteLater。
        worker.finished.connect(
            lambda payload, dlg=self: dlg._on_folder_stats_done(*payload),
            Qt.ConnectionType.QueuedConnection,
        )
        worker.finished.connect(lambda *_a, t=th: t.quit())
        worker.finished.connect(lambda *_a, wk=worker: wk.deleteLater())
        self._stats_thread.finished.connect(self._stats_thread.deleteLater)
        self._stats_worker = worker
        self._stats_thread.start()

    def _on_folder_stats_done(self, total: int, files: int, dirs: int, err: str):
        if self._stats_closing:
            return
        try:
            self._size_lbl.setText(_format_bytes(total) + (f" {err}" if err else ""))
            cluster = 4096
            on_disk = (total + cluster - 1) // cluster * cluster if total else 0
            self._disk_lbl.setText(_format_bytes(on_disk))
            subfolders = max(0, dirs - 1)
            self._contains_lbl.setText(f"{files:,} 个文件，{subfolders:,} 个文件夹")
        except RuntimeError:
            pass

    def _open_system_properties(self):
        if self._virtual_this_pc:
            QMessageBox.information(
                self,
                "提示",
                "「此电脑」为应用内汇总视图，请在列表中选中具体文件夹或驱动器后再使用「在系统属性中打开」。",
            )
            return
        from utils.shell_context_menu_windows import open_windows_native_properties

        if open_windows_native_properties(self._path):
            # 推迟 accept，让当前事件循环先处理完子进程创建，避免与模态栈叠在一起偶发卡死
            QTimer.singleShot(0, self.accept)
        else:
            QMessageBox.information(self, "提示", "无法打开系统属性对话框（可能非 Windows 或路径无效）。")

    def _on_button_box_clicked(self, button):
        if button == self._apply_button:
            self._apply_attributes()

    def _apply_attributes(self) -> bool:
        if self._virtual_this_pc:
            return True
        if not self._dirty_attrs:
            return True
        if sys.platform != "win32":
            return True
        try:
            import ctypes
            from ctypes import wintypes

            FILE_ATTRIBUTE_READONLY = 0x1
            FILE_ATTRIBUTE_HIDDEN = 0x2
            GetFileAttributesW = ctypes.windll.kernel32.GetFileAttributesW
            SetFileAttributesW = ctypes.windll.kernel32.SetFileAttributesW
            GetFileAttributesW.argtypes = [wintypes.LPCWSTR]
            GetFileAttributesW.restype = wintypes.DWORD
            SetFileAttributesW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD]
            SetFileAttributesW.restype = wintypes.BOOL
            INVALID = 0xFFFFFFFF
            attr = GetFileAttributesW(self._path)
            if attr == INVALID:
                return False
            if self._cb_hi.isChecked():
                attr |= FILE_ATTRIBUTE_HIDDEN
            else:
                attr &= ~FILE_ATTRIBUTE_HIDDEN
            if self._is_dir:
                if self._cb_ro.checkState() == Qt.CheckState.Checked:
                    attr |= FILE_ATTRIBUTE_READONLY
                else:
                    attr &= ~FILE_ATTRIBUTE_READONLY
            else:
                if self._cb_ro.isChecked():
                    attr |= FILE_ATTRIBUTE_READONLY
                else:
                    attr &= ~FILE_ATTRIBUTE_READONLY
            if not SetFileAttributesW(self._path, attr):
                QMessageBox.warning(self, "属性", "无法写入文件属性（权限不足或文件被占用）。")
                return False
            self._dirty_attrs = False
            self._apply_button.setEnabled(False)
            return True
        except Exception as e:
            QMessageBox.warning(self, "属性", str(e))
            return False

    def accept(self):
        if self._dirty_attrs and not self._apply_attributes():
            return
        super().accept()

    def closeEvent(self, event):
        self._stats_closing = True
        th = self._stats_thread
        self._stats_thread = None
        self._stats_worker = None
        if th is not None and th.isRunning():
            th.requestInterruption()
            th.quit()
            # 不在主线程长时间 wait：大目录 os.walk 时 wait(8000) 会导致关闭属性框后主界面假死
            if not th.wait(250):
                th.setParent(None)
                th.finished.connect(th.deleteLater)
        super().closeEvent(event)
