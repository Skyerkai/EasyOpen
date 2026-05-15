from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

from PySide6.QtCore import QObject, QSize, Signal
from PySide6.QtGui import QIcon

from utils.runtime_paths import icon_themes_dir, icons_dir


DEFAULT_ICON_THEME = "default"
DEFAULT_FILE_ICON_MODE = "theme"

EXTENSION_ICON_KEYS = {
    ".md": "markdown",
    ".markdown": "markdown",
    ".txt": "text",
    ".log": "text",
    ".json": "code",
    ".xml": "code",
    ".yaml": "code",
    ".yml": "code",
    ".py": "code",
    ".js": "code",
    ".ts": "code",
    ".html": "code",
    ".css": "code",
    ".pdf": "pdf",
    ".png": "image",
    ".jpg": "image",
    ".jpeg": "image",
    ".gif": "image",
    ".bmp": "image",
    ".svg": "image",
    ".mp3": "audio",
    ".wav": "audio",
    ".flac": "audio",
    ".mp4": "video",
    ".mov": "video",
    ".avi": "video",
    ".zip": "archive",
    ".7z": "archive",
    ".rar": "archive",
    ".doc": "document",
    ".docx": "document",
    ".xls": "document",
    ".xlsx": "document",
    ".ppt": "document",
    ".pptx": "document",
}


class IconThemeManager(QObject):
    theme_changed = Signal(str)

    def __init__(self, config_manager=None, theme: str = ""):
        super().__init__()
        self.config_manager = config_manager
        self._theme = theme or self._config_get("icon_theme", DEFAULT_ICON_THEME) or DEFAULT_ICON_THEME
        self._manifest_cache: Dict[str, Dict[str, Any]] = {}
        self._icon_cache: Dict[str, QIcon] = {}

    @property
    def theme(self) -> str:
        return self._theme

    @property
    def file_icon_mode(self) -> str:
        return self._config_get("file_icon_mode", DEFAULT_FILE_ICON_MODE) or DEFAULT_FILE_ICON_MODE

    def available_themes(self) -> List[Dict[str, str]]:
        rows: List[Dict[str, str]] = []
        root = icon_themes_dir()
        for path in sorted(root.iterdir()) if root.exists() else []:
            if not path.is_dir():
                continue
            manifest = self._load_manifest(path.name)
            rows.append({"id": path.name, "name": str(manifest.get("name", path.name))})
        if not rows:
            rows.append({"id": DEFAULT_ICON_THEME, "name": "Default"})
        return rows

    def set_theme(self, theme: str) -> bool:
        theme = theme or DEFAULT_ICON_THEME
        if theme == self._theme:
            return False
        self._theme = theme
        self._icon_cache.clear()
        if self.config_manager is not None:
            self.config_manager.set("icon_theme", theme)
        self.theme_changed.emit(theme)
        return True

    def set_file_icon_mode(self, mode: str) -> None:
        mode = mode if mode in {"theme", "system"} else DEFAULT_FILE_ICON_MODE
        if self.config_manager is not None:
            self.config_manager.set("file_icon_mode", mode)
        self._icon_cache.clear()

    def icon(self, name: str) -> QIcon:
        path = self.resolve_icon_path(name)
        cache_key = str(path) if path else f"missing:{name}"
        if cache_key in self._icon_cache:
            return self._icon_cache[cache_key]
        icon = QIcon(str(path)) if path else QIcon()
        self._icon_cache[cache_key] = icon
        return icon

    def file_type_icon(self, kind: str, extension: str = "", force_theme: bool = False) -> QIcon:
        if self.file_icon_mode == "system" and not force_theme:
            return QIcon()
        if kind == "folder":
            path = self.resolve_icon_path("file_types/folder.svg")
        else:
            ext = (extension or "").lower()
            icon_key = EXTENSION_ICON_KEYS.get(ext, "file")
            path = self.resolve_icon_path(f"file_types/{icon_key}.svg")
        return QIcon(str(path)) if path else QIcon()

    def resolve_icon_path(self, name: str) -> Path | None:
        clean = (name or "").replace("\\", "/").lstrip("/")
        if not clean:
            return None
        clean = self._normalize_icon_name(clean)
        for theme in self._theme_chain(self._theme):
            candidate = icon_themes_dir() / theme / clean
            if candidate.exists():
                return candidate
        legacy = icon_themes_dir() / clean
        if legacy.exists():
            return legacy
        default_candidate = icons_dir(DEFAULT_ICON_THEME) / clean
        return default_candidate if default_candidate.exists() else None


    def _normalize_icon_name(self, clean: str) -> str:
        key = clean.lower()
        manifest = self._load_manifest(self._theme)
        aliases = manifest.get("aliases", {}) if isinstance(manifest, dict) else {}
        if isinstance(aliases, dict) and key in aliases:
            clean = str(aliases[key] or clean)
        if not Path(clean).suffix:
            clean = f"{clean}.svg"
        return clean

    def _theme_chain(self, theme: str) -> List[str]:
        chain: List[str] = []
        seen = set()
        current = theme or DEFAULT_ICON_THEME
        while current and current not in seen:
            seen.add(current)
            chain.append(current)
            parent = str(self._load_manifest(current).get("inherits", "") or "")
            current = parent
        if DEFAULT_ICON_THEME not in seen:
            chain.append(DEFAULT_ICON_THEME)
        return chain

    def _load_manifest(self, theme: str) -> Dict[str, Any]:
        if theme in self._manifest_cache:
            return self._manifest_cache[theme]
        path = icon_themes_dir() / theme / "manifest.json"
        data: Dict[str, Any] = {}
        try:
            with open(path, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                data = loaded
        except Exception:
            data = {}
        self._manifest_cache[theme] = data
        return data

    def _config_get(self, key: str, default: Any = None) -> Any:
        return self.config_manager.get(key, default) if self.config_manager is not None else default


_manager: IconThemeManager | None = None


def set_icon_theme_manager(manager: IconThemeManager) -> None:
    global _manager
    _manager = manager


def get_icon_theme_manager() -> IconThemeManager:
    global _manager
    if _manager is None:
        _manager = IconThemeManager()
    return _manager
