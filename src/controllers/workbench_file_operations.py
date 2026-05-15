"""工作区文件粘贴/拖放等操作（从 MainWindow 抽离，便于测试与扩展）。"""
import os
from typing import List, Optional, Tuple

from PySide6.QtWidgets import QProgressDialog, QApplication, QDialog
from PySide6.QtCore import Qt

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from widgets.paste_conflict_dialog import PasteConflictChoice, PasteConflictDialog, unique_destination_path
from utils.performance_metrics import PerformanceMetrics


class WorkbenchFileOperations:
    """封装粘贴与复制/移动（含冲突处理与进度）。"""

    def __init__(self, window):
        self._w = window
        self._perf_metrics = PerformanceMetrics(getattr(window, "config_manager", None))

    def perform_paste(self, target_dir: str) -> bool:
        w = self._w
        if not target_dir or not os.path.isdir(target_dir) or not w._is_within_workspace(target_dir):
            return False
        clipboard_data = w.clipboard_manager.get_clipboard_data()
        if not clipboard_data:
            ext_paths = w.clipboard_manager.paste_files()
            if ext_paths:
                clipboard_data = {"action": "copy", "paths": ext_paths}
        if not clipboard_data:
            return False
        src_paths = [p for p in clipboard_data["paths"] if p]
        action = clipboard_data["action"]
        if not src_paths:
            return False
        return self._paste_paths(src_paths, target_dir, action)

    def _paste_paths(self, src_paths: List[str], target_dir: str, action: str) -> bool:
        self._perf_metrics.count("file_ops.paste.calls", batch_size=len(src_paths or []))
        self._perf_metrics.start("file_ops.paste.elapsed")
        w = self._w
        # 先完成全部冲突对话框（无进度条），避免与 QProgressDialog 同时模态导致无法选择
        planned: List[Tuple[str, str, bool]] = []
        apply_choice: Optional[PasteConflictChoice] = None
        fail_count = 0
        for src_path in src_paths:
            if not os.path.exists(src_path):
                fail_count += 1
                continue
            base = os.path.basename(src_path)
            dst_path = os.path.join(target_dir, base)
            is_dir = os.path.isdir(src_path)
            if os.path.exists(dst_path):
                choice = apply_choice
                if choice is None:
                    dlg = PasteConflictDialog(src_path, dst_path, is_dir, w)
                    if dlg.exec() != int(QDialog.DialogCode.Accepted):
                        fail_count += 1
                        continue
                    choice = dlg.choice()
                    if dlg.apply_to_all():
                        apply_choice = choice
                if choice == PasteConflictChoice.SKIP:
                    continue
                if choice == PasteConflictChoice.RENAME:
                    dst_path = unique_destination_path(target_dir, base, is_dir)
            planned.append((src_path, dst_path, is_dir))

        if not planned:
            w.status_bar.set_operation("粘贴失败或已取消")
            return False

        queue = getattr(w, "file_task_queue", None)
        if queue is not None:
            actual_action = "move" if action in ("move", "cut") else "copy"
            operations = [
                {
                    "source": src_path,
                    "target": dst_path,
                    "action": actual_action,
                    "is_dir": is_dir,
                    "conflict_policy": "overwrite" if os.path.exists(dst_path) else "auto_rename",
                }
                for src_path, dst_path, is_dir in planned
            ]
            task = queue.enqueue(
                "paste",
                "粘贴" if actual_action == "copy" else "移动",
                operations,
                metadata={"target_dir": target_dir, "clear_clipboard_on_success": action == "cut"},
            )
            w._last_queued_file_task_id = task.id
            w.status_bar.set_operation(f"已加入任务队列: {len(operations)} 项")
            self._perf_metrics.finish("file_ops.paste.elapsed", batch_size=len(operations), queued=True)
            return True

        n = len(planned)
        progress = QProgressDialog("正在粘贴…", "取消", 0, max(n, 1), w)
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setMinimumDuration(400)
        success_count = 0
        last_dst_path = None
        for i, (src_path, dst_path, is_dir) in enumerate(planned):
            if progress.wasCanceled():
                break
            progress.setValue(i)
            QApplication.processEvents()
            if not os.path.exists(src_path):
                fail_count += 1
                continue
            try:
                if is_dir:
                    if action == "copy":
                        w.folder_service.copy_folder(src_path, dst_path, overwrite=os.path.exists(dst_path))
                    else:
                        w.folder_service.move_folder(src_path, dst_path, overwrite=os.path.exists(dst_path))
                        w.metadata_service.update_subtree_paths(src_path, dst_path)
                else:
                    if action == "copy":
                        w.file_service.copy_file(src_path, dst_path, overwrite=os.path.exists(dst_path))
                    else:
                        w.file_service.move_file(src_path, dst_path, overwrite=os.path.exists(dst_path))
                        w.metadata_service.update_subtree_paths(src_path, dst_path)
                success_count += 1
                last_dst_path = dst_path
            except Exception:
                fail_count += 1
        progress.setValue(n)
        if success_count > 0:
            if action == "cut":
                w.clipboard_manager.clear()
            w.file_index_service.request_rescan()
            if last_dst_path:
                w._current_selected_path = last_dst_path
                w.sidebar_widget.set_current_focus_path(last_dst_path)
            w._refresh_current_path()
            msg = f"粘贴: {success_count} 成功"
            if fail_count:
                msg += f", {fail_count} 失败"
            if progress.wasCanceled():
                msg += "（已取消）"
            w.status_bar.set_operation(msg)
            self._perf_metrics.finish("file_ops.paste.elapsed", batch_size=n, success=success_count, fail=fail_count, canceled=progress.wasCanceled())
            return True
        w.status_bar.set_operation("粘贴失败或已取消")
        self._perf_metrics.finish("file_ops.paste.elapsed", batch_size=n, success=0, fail=fail_count)
        return False

    def _resolve_dst(
        self,
        src_path: str,
        target_dir: str,
        apply_choice: Optional[PasteConflictChoice],
        set_apply_choice,
    ) -> Optional[str]:
        """返回最终目标路径，SKIP 返回 None。"""
        w = self._w
        base = os.path.basename(src_path)
        dst_path = os.path.join(target_dir, base)
        is_dir = os.path.isdir(src_path)
        if not os.path.exists(dst_path):
            return dst_path
        choice = apply_choice
        if choice is None:
            dlg = PasteConflictDialog(src_path, dst_path, is_dir, w)
            if dlg.exec() != int(QDialog.DialogCode.Accepted):
                return None
            choice = dlg.choice()
            if dlg.apply_to_all():
                set_apply_choice(choice)
        if choice == PasteConflictChoice.SKIP:
            return None
        if choice == PasteConflictChoice.RENAME:
            return unique_destination_path(target_dir, base, is_dir)
        return dst_path

    def copy_or_move_path(self, src_path: str, target_dir: str, action: str) -> bool:
        w = self._w
        if not src_path or not target_dir or not os.path.exists(src_path) or not os.path.isdir(target_dir):
            return False
        if not w._is_within_workspace(src_path) or not w._is_within_workspace(target_dir):
            return False
        src_norm = w._normalize_path(src_path)
        target_norm = w._normalize_path(target_dir)
        if action == "move" and os.path.isdir(src_path) and (
            target_norm == src_norm or target_norm.startswith(src_norm + os.sep)
        ):
            w.status_bar.set_operation("不能将文件夹移动到自身或其子文件夹中")
            return False
        dst_path = os.path.join(target_dir, os.path.basename(src_path))
        if w._normalize_path(dst_path) == src_norm:
            return False
        is_dir = os.path.isdir(src_path)
        state = {"v": None}

        def set_apply(c):
            state["v"] = c

        dst_path = self._resolve_dst(src_path, target_dir, state["v"], set_apply)
        if dst_path is None:
            return False
        queue = getattr(w, "file_task_queue", None)
        if queue is not None:
            actual_action = "move" if action in ("move", "cut") else "copy"
            task = queue.enqueue(
                "file_operation",
                "复制" if actual_action == "copy" else "移动",
                [
                    {
                        "source": src_path,
                        "target": dst_path,
                        "action": actual_action,
                        "is_dir": is_dir,
                        "conflict_policy": "overwrite" if os.path.exists(dst_path) else "auto_rename",
                    }
                ],
                metadata={"target_dir": target_dir},
            )
            w._last_queued_file_task_id = task.id
            w.status_bar.set_operation("已加入任务队列")
            return True
        try:
            if is_dir:
                if action == "copy":
                    w.folder_service.copy_folder(src_path, dst_path, overwrite=os.path.exists(dst_path))
                else:
                    w.folder_service.move_folder(src_path, dst_path, overwrite=os.path.exists(dst_path))
                    w.metadata_service.update_subtree_paths(src_path, dst_path)
            else:
                if action == "copy":
                    w.file_service.copy_file(src_path, dst_path, overwrite=os.path.exists(dst_path))
                else:
                    w.file_service.move_file(src_path, dst_path, overwrite=os.path.exists(dst_path))
                    w.metadata_service.update_subtree_paths(src_path, dst_path)
            w.file_index_service.request_rescan()
            w._current_selected_path = dst_path
            w.sidebar_widget.set_current_focus_path(dst_path)
            w.workbench_container.refresh_all_panes()
            w.sidebar_widget.refresh_tree(selected_path=dst_path if os.path.isdir(dst_path) else target_dir)
            w.status_bar.set_selection(w.resource_service.get_display_name(dst_path))
            w.status_bar.set_operation("复制完成" if action == "copy" else "移动完成")
            return True
        except Exception as e:
            w.status_bar.set_operation(("复制失败: " if action == "copy" else "移动失败: ") + str(e))
            return False

    def copy_or_move_paths_batch(self, src_paths: List[str], target_dir: str, action: str) -> tuple:
        """批量拖放；共享「应用到全部」冲突策略。"""
        self._perf_metrics.count("file_ops.batch.calls", batch_size=len(src_paths or []), action=action)
        self._perf_metrics.start("file_ops.batch.elapsed")
        w = self._w
        if not src_paths or not target_dir:
            self._perf_metrics.finish("file_ops.batch.elapsed", batch_size=0, action=action)
            return 0, 0
        apply_choice = {"v": None}
        ok = 0
        fail = 0
        last_dst = None

        def set_apply(c):
            apply_choice["v"] = c

        # 先解析冲突（无进度条），再执行 I/O，避免与冲突对话框模态重叠
        planned: List[Tuple[str, str, bool]] = []
        for src_path in src_paths:
            if not src_path or not os.path.exists(src_path):
                fail += 1
                continue
            if not w._is_within_workspace(src_path) or not w._is_within_workspace(target_dir):
                fail += 1
                continue
            src_norm = w._normalize_path(src_path)
            target_norm = w._normalize_path(target_dir)
            if action == "move" and os.path.isdir(src_path) and (
                target_norm == src_norm or target_norm.startswith(src_norm + os.sep)
            ):
                fail += 1
                continue
            dst_path = os.path.join(target_dir, os.path.basename(src_path))
            if w._normalize_path(dst_path) == src_norm:
                fail += 1
                continue
            is_dir = os.path.isdir(src_path)
            resolved = self._resolve_dst(src_path, target_dir, apply_choice["v"], set_apply)
            if resolved is None:
                fail += 1
                continue
            planned.append((src_path, resolved, is_dir))

        if not planned:
            self._perf_metrics.finish("file_ops.batch.elapsed", batch_size=0, action=action, success=ok, fail=fail)
            return ok, fail

        queue = getattr(w, "file_task_queue", None)
        if queue is not None:
            actual_action = "move" if action in ("move", "cut") else "copy"
            operations = [
                {
                    "source": src_path,
                    "target": dst_path,
                    "action": actual_action,
                    "is_dir": is_dir,
                    "conflict_policy": "overwrite" if os.path.exists(dst_path) else "auto_rename",
                }
                for src_path, dst_path, is_dir in planned
            ]
            task = queue.enqueue(
                "drag_drop",
                "拖放复制" if actual_action == "copy" else "拖放移动",
                operations,
                metadata={"target_dir": target_dir},
            )
            w._last_queued_file_task_id = task.id
            w.status_bar.set_operation(f"已加入任务队列: {len(operations)} 项")
            self._perf_metrics.finish("file_ops.batch.elapsed", batch_size=len(operations), action=action, queued=True, fail=fail)
            return len(operations), fail

        n = len(planned)
        progress = QProgressDialog("正在复制/移动…", "取消", 0, max(n, 1), w)
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setMinimumDuration(400)
        for i, (src_path, dst_path, is_dir) in enumerate(planned):
            if progress.wasCanceled():
                break
            progress.setValue(i)
            QApplication.processEvents()
            if not os.path.exists(src_path):
                fail += 1
                continue
            try:
                if is_dir:
                    if action == "copy":
                        w.folder_service.copy_folder(src_path, dst_path, overwrite=os.path.exists(dst_path))
                    else:
                        w.folder_service.move_folder(src_path, dst_path, overwrite=os.path.exists(dst_path))
                        w.metadata_service.update_subtree_paths(src_path, dst_path)
                else:
                    if action == "copy":
                        w.file_service.copy_file(src_path, dst_path, overwrite=os.path.exists(dst_path))
                    else:
                        w.file_service.move_file(src_path, dst_path, overwrite=os.path.exists(dst_path))
                        w.metadata_service.update_subtree_paths(src_path, dst_path)
                ok += 1
                last_dst = dst_path
            except Exception:
                fail += 1
        progress.setValue(n)
        if ok > 0:
            w.file_index_service.request_rescan()
            if last_dst:
                w._current_selected_path = last_dst
            w.workbench_container.refresh_all_panes()
            w.sidebar_widget.refresh_tree(selected_path=target_dir)
            w.status_bar.set_operation(f"{'复制' if action == 'copy' else '移动'}: {ok} 成功" + (f", {fail} 失败" if fail else ""))
        self._perf_metrics.finish("file_ops.batch.elapsed", batch_size=n, action=action, success=ok, fail=fail, canceled=progress.wasCanceled())
        return ok, fail
