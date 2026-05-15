import os

from PySide6.QtCore import Qt


class DropActionPolicy:
    """Explorer-style copy/move decision for local resource drops."""

    COPY = "copy"
    MOVE = "move"

    @classmethod
    def infer(cls, src_paths, target_dir: str, modifiers) -> str:
        if cls._has_modifier(modifiers, Qt.KeyboardModifier.ControlModifier):
            return cls.COPY
        if cls._has_modifier(modifiers, Qt.KeyboardModifier.ShiftModifier):
            return cls.MOVE
        target_drive = cls._drive_key(target_dir)
        if not target_drive:
            return cls.COPY
        for path in src_paths or []:
            if cls._drive_key(path) != target_drive:
                return cls.COPY
        return cls.MOVE

    @staticmethod
    def _has_modifier(modifiers, flag) -> bool:
        try:
            return bool(modifiers & flag)
        except Exception:
            return False

    @staticmethod
    def _drive_key(path: str) -> str:
        if not path:
            return ""
        try:
            drive = os.path.splitdrive(os.path.abspath(path))[0]
        except Exception:
            return ""
        if not drive:
            return ""
        if drive.startswith("\\\\") or drive.startswith("//"):
            return ""
        return os.path.normcase(drive)
