from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QFileInfo
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QFileIconProvider

from services.open_with_service import OpenWithService
from utils.icon_theme import get_icon_theme_manager


class OpenWithIconResolver:
    """Resolve resource file icons from the first configured opener per type."""

    def __init__(self, open_with_service: OpenWithService, config_manager=None, icon_theme_manager=None):
        self.open_with_service = open_with_service
        self.config_manager = config_manager
        self.icon_theme_manager = icon_theme_manager or get_icon_theme_manager()
        self._provider = QFileIconProvider()
        self._cache: dict[tuple[str, int, str], QIcon] = {}

    def clear_cache(self) -> None:
        self._cache.clear()

    def icon_for_extension(self, extension: str) -> Optional[QIcon]:
        if self.config_manager is not None:
            source = self.config_manager.get("file_icon_source", "open_with_first")
            if source != "open_with_first":
                return None
        ext = self._normalize_ext(extension)
        if not ext:
            return None
        revision = self.open_with_service.get_revision() if self.open_with_service else 0
        opener = self.open_with_service.get_preferred_opener(ext) if self.open_with_service else None
        opener_id = str((opener or {}).get("id") or "system_default")
        cache_key = (ext, int(revision), opener_id)
        cached = self._cache.get(cache_key)
        if cached is not None:
            return cached if not cached.isNull() else None
        icon = self._icon_for_opener(ext, opener or {})
        self._cache[cache_key] = icon
        return icon if not icon.isNull() else None

    def _icon_for_opener(self, ext: str, opener: dict) -> QIcon:
        opener_id = str(opener.get("id") or "")
        if opener_id == OpenWithService.BUILTIN_MARKDOWN_EDITOR_ID or opener.get("builtin"):
            icon = self.icon_theme_manager.icon("markdown_editor")
            if not icon.isNull():
                return icon
        command = str(opener.get("command") or "").strip()
        if command:
            exe = self._command_executable(command)
            if exe and os.path.exists(exe):
                icon = self._provider.icon(QFileInfo(exe))
                if not icon.isNull():
                    return icon
        return self._provider.icon(QFileInfo(f"file{ext}"))

    @staticmethod
    def _normalize_ext(ext: str) -> str:
        ext = (ext or "").strip().lower()
        if not ext:
            return ""
        return ext if ext.startswith(".") else f".{ext}"

    @staticmethod
    def _command_executable(command: str) -> str:
        command = (command or "").strip()
        if not command:
            return ""
        if command.startswith('"'):
            end = command.find('"', 1)
            if end > 1:
                return command[1:end]
        if "{path}" in command:
            command = command.replace("{path}", "").strip()
        first = command.split()[0] if command.split() else command
        return str(Path(first).expanduser())
