from __future__ import annotations

import os
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Iterable

from PySide6.QtCore import QObject, Signal

from services.auto_organize_rule_service import unique_destination_path


@dataclass
class FileOperationTask:
    id: str
    type: str
    title: str
    sources: list[str] = field(default_factory=list)
    target: str = ""
    action: str = "move"
    status: str = "queued"
    progress_total: int = 0
    progress_done: int = 0
    succeeded: int = 0
    failed: int = 0
    errors: list[str] = field(default_factory=list)
    cancel_requested: bool = False
    operations: list[dict] = field(default_factory=list)
    metadata: dict = field(default_factory=dict)


class FileOperationTaskQueue(QObject):
    task_added = Signal(object)
    task_updated = Signal(object)
    task_finished = Signal(object)
    queue_changed = Signal()

    def __init__(self, file_service=None, folder_service=None, metadata_service=None, parent=None):
        super().__init__(parent)
        self.file_service = file_service
        self.folder_service = folder_service
        self.metadata_service = metadata_service
        self._tasks: list[FileOperationTask] = []
        self._lock = threading.RLock()
        self._worker: threading.Thread | None = None

    def tasks(self) -> list[FileOperationTask]:
        with self._lock:
            return list(self._tasks)

    def get_task(self, task_id: str) -> FileOperationTask | None:
        with self._lock:
            return next((task for task in self._tasks if task.id == task_id), None)

    def enqueue(self, task_type: str, title: str, operations: Iterable[dict], metadata: dict | None = None) -> FileOperationTask:
        ops = [dict(op) for op in (operations or []) if op and op.get("source") and op.get("target")]
        sources = [op.get("source", "") for op in ops]
        targets = [op.get("target", "") for op in ops]
        try:
            common_target = os.path.commonpath(targets) if targets else ""
        except ValueError:
            common_target = ""
        task = FileOperationTask(
            id=uuid.uuid4().hex,
            type=str(task_type or "file_operation"),
            title=str(title or "File operation"),
            sources=sources,
            target=common_target,
            action=str(ops[0].get("action") if ops else "move"),
            progress_total=len(ops),
            operations=ops,
            metadata=dict(metadata or {}),
        )
        with self._lock:
            self._tasks.append(task)
        self.task_added.emit(task)
        self.queue_changed.emit()
        self._ensure_worker()
        return task

    def cancel_task(self, task_id: str) -> bool:
        task = self.get_task(task_id)
        if task is None:
            return False
        task.cancel_requested = True
        if task.status == "queued":
            task.status = "canceled"
        self.task_updated.emit(task)
        self.queue_changed.emit()
        return True

    def set_task_metadata(self, task_id: str, key: str, value) -> bool:
        task = self.get_task(task_id)
        if task is None:
            return False
        task.metadata[str(key)] = value
        self.task_updated.emit(task)
        return True

    def wait_until_idle(self, timeout: float = 5.0) -> bool:
        deadline = time.time() + timeout
        while time.time() < deadline:
            with self._lock:
                worker = self._worker
                pending = any(task.status in ("queued", "running") for task in self._tasks)
            if not pending and (worker is None or not worker.is_alive()):
                return True
            time.sleep(0.02)
        return False

    def _ensure_worker(self):
        with self._lock:
            if self._worker is not None and self._worker.is_alive():
                return
            self._worker = threading.Thread(target=self._run_loop, daemon=True)
            self._worker.start()

    def _next_task(self) -> FileOperationTask | None:
        with self._lock:
            for task in self._tasks:
                if task.status == "queued":
                    return task
        return None

    def _run_loop(self):
        while True:
            task = self._next_task()
            if task is None:
                with self._lock:
                    self._worker = None
                self.queue_changed.emit()
                return
            self._run_task(task)

    def _run_task(self, task: FileOperationTask):
        task.status = "running"
        self.task_updated.emit(task)
        for op in list(task.operations):
            if task.cancel_requested:
                task.status = "canceled"
                break
            try:
                self._run_operation(op)
                task.succeeded += 1
            except Exception as exc:
                task.failed += 1
                task.errors.append(str(exc))
            finally:
                task.progress_done += 1
                self.task_updated.emit(task)
        if task.status != "canceled":
            task.status = "completed" if task.failed == 0 else "failed"
        self.task_updated.emit(task)
        self.task_finished.emit(task)
        self.queue_changed.emit()

    def _run_operation(self, op: dict):
        src = op.get("source") or ""
        dst = op.get("target") or ""
        action = str(op.get("action") or "move").lower()
        is_dir = bool(op.get("is_dir", os.path.isdir(src)))
        conflict_policy = str(op.get("conflict_policy") or "auto_rename").lower()
        if not src or not os.path.exists(src):
            raise FileNotFoundError(src)
        if not dst:
            raise ValueError("Missing target path")
        if action == "move":
            src_norm = os.path.normcase(os.path.abspath(src))
            dst_norm = os.path.normcase(os.path.abspath(dst))
            if is_dir and (dst_norm == src_norm or dst_norm.startswith(src_norm + os.sep)):
                raise ValueError("Cannot move a folder into itself")
        if os.path.exists(dst):
            if conflict_policy == "skip":
                return
            if conflict_policy == "auto_rename":
                dst = unique_destination_path(dst)
        target_dir = os.path.dirname(dst)
        if target_dir:
            os.makedirs(target_dir, exist_ok=True)
        if is_dir:
            if self.folder_service is None:
                raise RuntimeError("Folder service is not available")
            if action == "copy":
                self.folder_service.copy_folder(src, dst, overwrite=os.path.exists(dst))
            else:
                self.folder_service.move_folder(src, dst, overwrite=os.path.exists(dst))
                if self.metadata_service is not None:
                    self.metadata_service.update_subtree_paths(src, dst)
        else:
            if self.file_service is None:
                raise RuntimeError("File service is not available")
            if action == "copy":
                self.file_service.copy_file(src, dst, overwrite=os.path.exists(dst))
            else:
                self.file_service.move_file(src, dst, overwrite=os.path.exists(dst))
                if self.metadata_service is not None:
                    self.metadata_service.update_subtree_paths(src, dst)
