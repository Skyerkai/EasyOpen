from typing import Optional, List

from PySide6.QtCore import QByteArray, QMimeData, QObject, QUrl, Signal
from PySide6.QtGui import QClipboard
from PySide6.QtWidgets import QApplication

# Windows Shell uses MIME-style names through Qt for the standard "Preferred DropEffect"
# clipboard format. 1 = DROPEFFECT_COPY, 2 = DROPEFFECT_MOVE.
_PREFERRED_DROP_EFFECT_MIME = "application/x-qt-windows-mime;value=\"Preferred DropEffect\""
_DROPEFFECT_COPY = 1
_DROPEFFECT_MOVE = 2


def _drop_effect_bytes(action: str) -> QByteArray:
    """Build a 4-byte little-endian DWORD for the Preferred DropEffect format."""
    value = _DROPEFFECT_MOVE if action == "cut" else _DROPEFFECT_COPY
    return QByteArray(value.to_bytes(4, "little"))


def _decode_drop_effect(data: bytes) -> Optional[str]:
    if not data:
        return None
    try:
        value = int.from_bytes(bytes(data[:4]), "little")
    except Exception:
        return None
    if value & _DROPEFFECT_MOVE:
        return "cut"
    if value & _DROPEFFECT_COPY:
        return "copy"
    return None


class ClipboardManager(QObject):
    """剪贴板管理器；同时与 Windows Explorer 互通 copy/cut。"""

    clipboard_changed = Signal()

    def __init__(self):
        super().__init__()
        self.clipboard = QApplication.clipboard()
        self._setup_connections()

    def _setup_connections(self):
        self.clipboard.dataChanged.connect(self._on_clipboard_changed)

    def _on_clipboard_changed(self):
        self.clipboard_changed.emit()

    def set_text(self, text: str) -> bool:
        try:
            self.clipboard.setText(text)
            return True
        except Exception:
            return False

    def get_text(self) -> Optional[str]:
        return self.clipboard.text()

    def set_files(self, file_paths: List[str]) -> bool:
        return self.copy_files_multi(file_paths, action="copy")

    def get_files(self) -> List[str]:
        urls = self.clipboard.mimeData().urls() if self.clipboard.mimeData() else []
        return [url.toLocalFile() for url in urls if url.isLocalFile()]

    def clear(self) -> bool:
        try:
            self.clipboard.clear()
            return True
        except Exception:
            return False

    def has_text(self) -> bool:
        return bool(self.clipboard.text())

    def has_files(self) -> bool:
        mime_data = self.clipboard.mimeData()
        return mime_data is not None and mime_data.hasUrls()

    def copy_text(self, text: str) -> bool:
        return self.set_text(text)

    def copy_files(self, file_paths: List[str]) -> bool:
        return self.copy_files_multi(file_paths, action="copy")

    def paste_text(self) -> Optional[str]:
        return self.get_text()

    def paste_files(self) -> List[str]:
        return self.get_files()

    def get_mime_data(self) -> Optional[QMimeData]:
        return self.clipboard.mimeData()

    def set_mime_data(self, mime_data: QMimeData) -> bool:
        try:
            self.clipboard.setMimeData(mime_data)
            return True
        except Exception:
            return False

    def copy_file(self, file_path: str) -> bool:
        return self.copy_files_multi([file_path], action="copy")

    def copy_files_multi(self, file_paths: List[str], action: str = "copy") -> bool:
        """Push paths and Preferred DropEffect to the clipboard.

        Layout written:
            - text/plain: 一行一个绝对路径，便于粘贴到终端/编辑器；
            - urls(text/uri-list)：用于 Explorer/普通文件管理器；
            - 自定义 ``action:p1|p2``：保留旧版本兼容；
            - Windows ``Preferred DropEffect`` (MIME-mapped)：让 Explorer 识别 cut/copy。
        """
        try:
            valid_paths = [p for p in (file_paths or []) if p]
            if not valid_paths:
                return False
            mime_data = QMimeData()
            mime_data.setUrls([QUrl.fromLocalFile(path) for path in valid_paths])
            mime_data.setText("\n".join(valid_paths))
            paths_legacy = "|".join(valid_paths)
            mime_data.setData(
                "application/x-resource-clipboard-action",
                QByteArray(f"{action}:{paths_legacy}".encode("utf-8")),
            )
            mime_data.setData(_PREFERRED_DROP_EFFECT_MIME, _drop_effect_bytes(action))
            self.clipboard.setMimeData(mime_data)
            return True
        except Exception:
            return False

    def cut_file(self, file_path: str) -> bool:
        return self.copy_files_multi([file_path], action="cut")

    def cut_files(self, file_paths: List[str]) -> bool:
        return self.copy_files_multi(file_paths, action="cut")

    def get_clipboard_data(self) -> Optional[dict]:
        """读取剪贴板的统一表示。

        优先级：Windows ``Preferred DropEffect`` → 自定义私有格式 → 旧式 ``text/plain``。
        返回 ``{"action": "copy"|"cut", "paths": [...]}`` 或 ``None``。
        """
        try:
            mime_data = self.clipboard.mimeData()
            if mime_data is None:
                return None

            action: Optional[str] = None
            paths: List[str] = []

            if mime_data.hasFormat(_PREFERRED_DROP_EFFECT_MIME):
                action = _decode_drop_effect(bytes(mime_data.data(_PREFERRED_DROP_EFFECT_MIME)))

            if mime_data.hasUrls():
                for url in mime_data.urls():
                    if url.isLocalFile():
                        paths.append(url.toLocalFile())

            if action is None and mime_data.hasFormat("application/x-resource-clipboard-action"):
                raw = bytes(mime_data.data("application/x-resource-clipboard-action")).decode("utf-8", "ignore")
                if ":" in raw:
                    head, tail = raw.split(":", 1)
                    if head in ("copy", "cut"):
                        action = head
                        if not paths:
                            paths = [p for p in tail.split("|") if p]

            if action is None:
                text = mime_data.text() or ""
                if text.startswith("copy:") or text.startswith("cut:"):
                    head, tail = text.split(":", 1)
                    action = head
                    if not paths:
                        paths = [p for p in tail.split("|") if p]

            if not paths:
                return None
            if action not in ("copy", "cut"):
                action = "copy"
            return {"action": action, "paths": paths}
        except Exception:
            return None
