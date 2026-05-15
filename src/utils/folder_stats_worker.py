"""后台统计文件夹大小与包含项数量（用于属性对话框）。"""
from __future__ import annotations

import os

from PySide6.QtCore import QObject, QThread, Signal


class FolderStatsWorker(QObject):
    # 使用 object 传递元组：total_bytes 常超过 32 位有符号 int，Signal(int,...) 会在 shiboken 层溢出并可能导致界面假死。
    finished = Signal(object)

    def __init__(self, root: str, max_files: int = 500_000):
        super().__init__()
        self._root = os.path.abspath(root) if root else ""
        self._max_files = max(1000, int(max_files))

    def run(self):
        if not self._root or not os.path.isdir(self._root):
            self.finished.emit((0, 0, 0, "路径无效"))
            return
        total = 0
        files = 0
        dirs = 0
        err = ""
        try:
            for dirpath, dirnames, filenames in os.walk(self._root):
                if QThread.currentThread().isInterruptionRequested():
                    err = "（已取消）"
                    self.finished.emit((total, files, dirs, err))
                    return
                dirs += 1
                for name in filenames:
                    if QThread.currentThread().isInterruptionRequested():
                        err = "（已取消）"
                        self.finished.emit((total, files, dirs, err))
                        return
                    if files >= self._max_files:
                        err = f"（已截断：超过 {self._max_files} 个文件）"
                        self.finished.emit((total, files, dirs, err))
                        return
                    fp = os.path.join(dirpath, name)
                    try:
                        total += os.path.getsize(fp)
                    except OSError:
                        pass
                    files += 1
        except Exception as e:
            err = str(e)
        self.finished.emit((total, files, dirs, err))
