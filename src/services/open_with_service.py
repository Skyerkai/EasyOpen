import os
import subprocess
from pathlib import Path
from typing import Callable, Dict, List, Optional


COMMON_EXTENSIONS = [
    ".txt", ".md", ".markdown", ".pdf", ".doc", ".docx", ".xls", ".xlsx",
    ".ppt", ".pptx", ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".svg",
    ".zip", ".rar", ".7z", ".json", ".csv", ".py", ".html", ".mp4", ".mp3",
]


class OpenWithService:
    """Stores custom open-with commands and runs them for files."""

    CONFIG_KEY = "open_with_config"
    BUILTIN_MARKDOWN_EDITOR_ID = "builtin_markdown_editor"

    def __init__(self, config_manager):
        self.config_manager = config_manager
        self._builtin_handlers: Dict[str, Callable[[str], bool]] = {}
        self._ensure_defaults()
        self._ensure_builtin_markdown_opener()

    def register_builtin_handler(self, opener_id: str, handler: Callable[[str], bool]) -> None:
        """Register app-level opener (e.g. embedded Markdown editor). Called from MainWindow."""
        self._builtin_handlers[opener_id] = handler

    def _ensure_builtin_markdown_opener(self) -> None:
        config = self._load_config()
        changed = False
        entry = {
            "id": self.BUILTIN_MARKDOWN_EDITOR_ID,
            "name": "内置 Markdown 编辑预览",
            "command": "",
            "system": False,
            "builtin": True,
            "icon_source": "builtin",
        }
        for ext in (".md", ".markdown"):
            if ext not in config:
                continue
            entries = config[ext]
            if any(e.get("id") == self.BUILTIN_MARKDOWN_EDITOR_ID for e in entries):
                continue
            insert_at = 1 if entries and (entries[0].get("system") or entries[0].get("id") == "system_default") else 0
            entries.insert(insert_at, dict(entry))
            changed = True
        if changed:
            self._save_config(config)

    def _normalize_ext(self, ext: str) -> str:
        ext = (ext or "").strip().lower()
        if not ext:
            return ""
        return ext if ext.startswith(".") else f".{ext}"

    def _load_config(self) -> Dict[str, List[dict]]:
        config = self.config_manager.get(self.CONFIG_KEY, {}) if self.config_manager else {}
        return config if isinstance(config, dict) else {}

    def _save_config(self, config: Dict[str, List[dict]]):
        if self.config_manager is not None:
            self.config_manager.set(self.CONFIG_KEY, config)

    def get_revision(self) -> int:
        if self.config_manager is None:
            return 0
        try:
            return int(self.config_manager.get("open_with_revision", 0) or 0)
        except Exception:
            return 0

    def _bump_revision(self) -> None:
        if self.config_manager is not None:
            self.config_manager.set("open_with_revision", self.get_revision() + 1)

    def _ensure_defaults(self):
        config = self._load_config()
        changed = False
        for ext in COMMON_EXTENSIONS:
            if ext not in config:
                config[ext] = [self.system_default_entry(ext)]
                changed = True
        if changed:
            self._save_config(config)

    def system_default_entry(self, ext: str = "") -> dict:
        label = "系统默认打开方式"
        app_name = self.get_system_default_app_name(ext)
        if app_name:
            label = f"系统默认打开方式（{app_name}）"
        return {"id": "system_default", "name": label, "command": "", "system": True, "order": 0, "icon_source": "system"}

    def get_system_default_app_name(self, ext: str) -> str:
        if os.name != "nt":
            return ""
        try:
            import winreg
            ext = self._normalize_ext(ext)
            with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, ext) as key:
                prog_id = winreg.QueryValue(key, "")
            if not prog_id:
                return ""
            with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, prog_id) as key:
                return winreg.QueryValue(key, "")
        except Exception:
            return ""

    def get_all(self) -> Dict[str, List[dict]]:
        self._ensure_defaults()
        return self._load_config()

    def set_all(self, config: Dict[str, List[dict]]):
        cleaned = {}
        for ext, entries in (config or {}).items():
            norm = self._normalize_ext(ext)
            if not norm:
                continue
            cleaned[norm] = []
            has_system = False
            for order, entry in enumerate(entries or []):
                if not isinstance(entry, dict):
                    continue
                item = {
                    "id": entry.get("id") or f"custom_{len(cleaned[norm]) + 1}",
                    "name": entry.get("name") or entry.get("command") or "打开方式",
                    "command": entry.get("command", ""),
                    "system": bool(entry.get("system", False)),
                    "order": int(entry.get("order", order) if entry.get("order", order) is not None else order),
                    "icon_source": entry.get("icon_source") or "opener",
                }
                if entry.get("builtin"):
                    item["builtin"] = True
                if item["system"]:
                    has_system = True
                cleaned[norm].append(item)
            if not has_system:
                cleaned[norm].insert(0, self.system_default_entry(norm))
            cleaned[norm].sort(key=lambda item: int(item.get("order", 0) or 0))
            for order, item in enumerate(cleaned[norm]):
                item["order"] = order
        self._save_config(cleaned)
        self._bump_revision()
        self._ensure_defaults()

    def get_openers_for_ext(self, ext: str) -> List[dict]:
        norm = self._normalize_ext(ext)
        if not norm:
            return [self.system_default_entry("")]
        config = self.get_all()
        entries = list(config.get(norm) or [self.system_default_entry(norm)])
        return sorted(entries, key=lambda item: int(item.get("order", 0) or 0))

    def set_openers_for_ext(self, ext: str, ordered_entries: List[dict]) -> None:
        norm = self._normalize_ext(ext)
        if not norm:
            return
        config = self.get_all()
        config[norm] = list(ordered_entries or [])
        self.set_all(config)

    def get_preferred_opener(self, ext: str) -> dict:
        openers = self.get_openers_for_ext(ext)
        return dict(openers[0]) if openers else self.system_default_entry(ext)

    def get_openers_for_path(self, file_path: str) -> List[dict]:
        ext = self._normalize_ext(Path(file_path).suffix)
        if not ext:
            return [self.system_default_entry("")]
        return self.get_openers_for_ext(ext)

    def open_path(self, file_path: str, opener_id: str = "system_default") -> bool:
        if not file_path or not os.path.exists(file_path):
            return False
        openers = self.get_openers_for_path(file_path)
        opener = next((item for item in openers if item.get("id") == opener_id), None)
        if opener is None:
            opener = openers[0] if openers else self.system_default_entry(Path(file_path).suffix)

        opener_id_resolved: Optional[str] = opener.get("id")
        if opener_id_resolved and opener_id_resolved in self._builtin_handlers:
            return bool(self._builtin_handlers[opener_id_resolved](file_path))

        if opener.get("system") or opener.get("id") == "system_default" or not opener.get("command"):
            os.startfile(file_path)
            return True

        command = opener.get("command", "")
        if "{path}" in command:
            subprocess.Popen(command.replace("{path}", file_path), shell=True)
        else:
            subprocess.Popen([command, file_path], shell=False)
        return True
