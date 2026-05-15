from pathlib import Path

from PySide6.QtCore import QFileInfo
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QFileIconProvider

from utils.icon_theme import get_icon_theme_manager


class IconProvider:
    """Shared file icon provider with process-wide icon cache."""

    _shared_cache = {}
    _shared_provider = None

    def __init__(self, icon_theme_manager=None, open_with_icon_resolver=None):
        if IconProvider._shared_provider is None:
            IconProvider._shared_provider = QFileIconProvider()
        self.icon_provider = IconProvider._shared_provider
        self._icon_cache = IconProvider._shared_cache
        self.icon_theme_manager = icon_theme_manager or get_icon_theme_manager()
        self.open_with_icon_resolver = open_with_icon_resolver

    def get_icon(self, file_path: str) -> QIcon:
        if Path(file_path).is_dir():
            return self.get_folder_icon()
        if self.open_with_icon_resolver is not None:
            resolved = self.open_with_icon_resolver.icon_for_extension(Path(file_path).suffix)
            if resolved is not None and not resolved.isNull():
                return resolved
        if self.icon_theme_manager.file_icon_mode == "theme":
            themed = self.icon_theme_manager.file_type_icon("file", Path(file_path).suffix)
            if not themed.isNull():
                return themed
        if file_path in self._icon_cache:
            return self._icon_cache[file_path]
        file_info = QFileInfo(file_path)
        icon = self.icon_provider.icon(file_info)
        self._icon_cache[file_path] = icon
        return icon

    def get_folder_icon(self) -> QIcon:
        if self.icon_theme_manager.file_icon_mode == "theme":
            themed = self.icon_theme_manager.file_type_icon("folder")
            if not themed.isNull():
                return themed
        cache_key = "folder"
        if cache_key in self._icon_cache:
            return self._icon_cache[cache_key]
        icon = self.icon_provider.icon(QFileIconProvider.IconType.Folder)
        if icon.isNull():
            icon = self.icon_theme_manager.file_type_icon("folder", force_theme=True)
        self._icon_cache[cache_key] = icon
        return icon

    def get_file_icon(self, extension: str) -> QIcon:
        suffix = (extension or ".txt").lower()
        if self.open_with_icon_resolver is not None:
            resolved = self.open_with_icon_resolver.icon_for_extension(suffix)
            if resolved is not None and not resolved.isNull():
                return resolved
        if self.icon_theme_manager.file_icon_mode == "theme":
            themed = self.icon_theme_manager.file_type_icon("file", suffix)
            if not themed.isNull():
                return themed
        cache_key = f"file_{suffix}"
        if cache_key in self._icon_cache:
            return self._icon_cache[cache_key]
        icon = self.icon_provider.icon(QFileInfo(f"file{suffix}"))
        if icon.isNull():
            icon = self.icon_theme_manager.file_type_icon("file", suffix, force_theme=True)
        self._icon_cache[cache_key] = icon
        return icon

    def get_shell_icon(self, path_or_known_id: str) -> QIcon:
        """Return a system/Shell icon for Explorer navigation nodes.

        Unlike normal file icons, special navigation nodes intentionally prefer
        the platform icon provider so the sidebar can align with File Explorer
        even when themed file icons are enabled for regular resources.
        """
        key = (path_or_known_id or "").strip()
        cache_key = f"shell:{key}"
        if cache_key in self._icon_cache:
            return self._icon_cache[cache_key]
        icon = QIcon()
        known = key.lower()
        try:
            if key and Path(key).exists():
                icon = self.icon_provider.icon(QFileInfo(key))
            elif known in {"computer", "this_pc"} and hasattr(QFileIconProvider.IconType, "Computer"):
                icon = self.icon_provider.icon(QFileIconProvider.IconType.Computer)
            elif known == "network" and hasattr(QFileIconProvider.IconType, "Network"):
                icon = self.icon_provider.icon(QFileIconProvider.IconType.Network)
            elif known == "drive" and hasattr(QFileIconProvider.IconType, "Drive"):
                icon = self.icon_provider.icon(QFileIconProvider.IconType.Drive)
            elif known in {"desktop"} and hasattr(QFileIconProvider.IconType, "Desktop"):
                icon = self.icon_provider.icon(QFileIconProvider.IconType.Desktop)
        except Exception:
            icon = QIcon()
        if icon.isNull():
            if known in {"computer", "this_pc"}:
                icon = self.icon_theme_manager.icon("tree_mode_resource")
            elif known == "network":
                icon = self.icon_theme_manager.file_type_icon("folder", force_theme=True)
            elif known in {"quick_access", "project_favorites"}:
                icon = self.icon_theme_manager.file_type_icon("folder", force_theme=True)
            else:
                icon = self.get_folder_icon()
        self._icon_cache[cache_key] = icon
        return icon

    def warmup_for_paths(self, paths, limit: int = 256) -> None:
        self.get_folder_icon()
        seen_extensions = set()
        count = 0
        for path in paths or []:
            if count >= limit:
                break
            count += 1
            suffix = Path(path).suffix.lower() or ".txt"
            if suffix in seen_extensions:
                continue
            seen_extensions.add(suffix)
            self.get_file_icon(suffix)

    def get_icon_for_type(self, file_type: str) -> QIcon:
        if file_type == "folder":
            return self.get_folder_icon()
        return self.get_file_icon(".txt")

    def clear_cache(self) -> None:
        self._icon_cache.clear()
        if self.open_with_icon_resolver is not None:
            self.open_with_icon_resolver.clear_cache()

    def get_icon_size(self) -> int:
        return 32
