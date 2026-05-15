# -*- coding: utf-8 -*-
from __future__ import annotations

import importlib.util
import json
import os
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable

from utils.app_info import APP_VERSION
from utils.runtime_paths import user_data_dir


def _version_tuple(value: str) -> tuple[int, ...]:
    parts: list[int] = []
    for token in str(value or "").replace("-", ".").split("."):
        digits = "".join(ch for ch in token if ch.isdigit())
        if digits:
            parts.append(int(digits))
    return tuple(parts or [0])


@dataclass
class ExtensionManifest:
    id: str
    name: str
    version: str = "0.1.0"
    min_app_version: str = "0.0.0"
    entry_point: str = ""
    builtin: bool = False
    enabled_by_default: bool = True
    contributes: dict[str, Any] = field(default_factory=dict)
    permissions: list[str] = field(default_factory=list)
    base_dir: str = ""

    @classmethod
    def from_dict(cls, data: dict[str, Any], base_dir: str = "") -> "ExtensionManifest":
        raw_id = str(data.get("id") or "").strip()
        if not raw_id:
            raise ValueError("Extension manifest missing id")
        name = str(data.get("name") or raw_id).strip()
        contributes = data.get("contributes") or {}
        permissions = data.get("permissions") or []
        return cls(
            id=raw_id,
            name=name,
            version=str(data.get("version") or "0.1.0"),
            min_app_version=str(data.get("min_app_version") or data.get("minAppVersion") or "0.0.0"),
            entry_point=str(data.get("entry_point") or data.get("entryPoint") or ""),
            builtin=bool(data.get("builtin", False)),
            enabled_by_default=bool(data.get("enabled_by_default", data.get("enabledByDefault", True))),
            contributes=dict(contributes) if isinstance(contributes, dict) else {},
            permissions=[str(item) for item in permissions if str(item)],
            base_dir=str(base_dir or data.get("base_dir") or ""),
        )

    def compatible(self, app_version: str = APP_VERSION) -> bool:
        return _version_tuple(app_version) >= _version_tuple(self.min_app_version)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "version": self.version,
            "min_app_version": self.min_app_version,
            "entry_point": self.entry_point,
            "builtin": self.builtin,
            "enabled_by_default": self.enabled_by_default,
            "contributes": dict(self.contributes),
            "permissions": list(self.permissions),
            "base_dir": self.base_dir,
        }


@dataclass
class ExtensionStatus:
    manifest: ExtensionManifest
    status: str = "pending"
    error: str = ""
    traceback: str = ""
    loaded_ms: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        data = self.manifest.to_dict()
        data.update({"status": self.status, "error": self.error, "loaded_ms": self.loaded_ms})
        return data


@dataclass
class CommandSpec:
    command_id: str
    title: str = ""
    handler: Callable[..., Any] | None = None
    extension_id: str = ""
    description: str = ""


class CommandRegistry:
    def __init__(self, metrics=None):
        self.metrics = metrics
        self._commands: dict[str, CommandSpec] = {}

    def register(
        self,
        command_id: str,
        handler: Callable[..., Any] | None = None,
        title: str = "",
        extension_id: str = "",
        description: str = "",
        replace: bool = False,
    ) -> CommandSpec:
        command_id = str(command_id or "").strip()
        if not command_id:
            raise ValueError("command_id is required")
        if command_id in self._commands and not replace:
            raise ValueError(f"Command already registered: {command_id}")
        spec = CommandSpec(
            command_id=command_id,
            title=str(title or command_id),
            handler=handler,
            extension_id=str(extension_id or ""),
            description=str(description or ""),
        )
        self._commands[command_id] = spec
        return spec

    def bind(self, command_id: str, handler: Callable[..., Any]) -> None:
        command_id = str(command_id or "").strip()
        if command_id not in self._commands:
            self.register(command_id, handler=handler)
            return
        self._commands[command_id].handler = handler

    def get(self, command_id: str) -> CommandSpec | None:
        return self._commands.get(str(command_id or "").strip())

    def all(self) -> list[CommandSpec]:
        return list(self._commands.values())

    def execute(self, command_id: str, *args, **kwargs):
        spec = self.get(command_id)
        if spec is None or spec.handler is None:
            raise KeyError(f"Command is not available: {command_id}")
        if self.metrics is not None:
            try:
                self.metrics.start(f"command.{command_id}")
            except Exception:
                pass
        try:
            return spec.handler(*args, **kwargs)
        except Exception as exc:
            if self.metrics is not None:
                try:
                    self.metrics.record("command.error", command_id=command_id, error=str(exc))
                except Exception:
                    pass
            raise
        finally:
            if self.metrics is not None:
                try:
                    self.metrics.finish(f"command.{command_id}", command_id=command_id)
                except Exception:
                    pass


class ContributionRegistry:
    def __init__(self):
        self._items: dict[str, list[dict[str, Any]]] = {}

    def register(self, kind: str, contribution: dict[str, Any], extension_id: str = "") -> dict[str, Any]:
        kind = str(kind or "").strip()
        if not kind:
            raise ValueError("Contribution kind is required")
        item = dict(contribution or {})
        item.setdefault("extension_id", extension_id)
        self._items.setdefault(kind, []).append(item)
        return item

    def register_many(self, kind: str, contributions: Iterable[dict[str, Any]], extension_id: str = "") -> None:
        for contribution in contributions or []:
            if isinstance(contribution, dict):
                self.register(kind, contribution, extension_id)

    def list(self, kind: str) -> list[dict[str, Any]]:
        rows = [dict(item) for item in self._items.get(str(kind or "").strip(), [])]
        return sorted(rows, key=lambda item: (int(item.get("priority", item.get("order", 0)) or 0), str(item.get("id", item.get("key", "")))))

    def clear_extension(self, extension_id: str) -> None:
        extension_id = str(extension_id or "")
        for kind, rows in list(self._items.items()):
            self._items[kind] = [row for row in rows if row.get("extension_id") != extension_id]


class ExtensionContext:
    def __init__(
        self,
        manifest: ExtensionManifest,
        services,
        commands: CommandRegistry,
        contributions: ContributionRegistry,
    ):
        self.manifest = manifest
        self.services = services
        self.commands = commands
        self.contributions = contributions

    @property
    def extension_id(self) -> str:
        return self.manifest.id

    @property
    def config_manager(self):
        return getattr(self.services, "config_manager", None)

    def service(self, name: str, default=None):
        return getattr(self.services, name, default)

    def extension_settings(self) -> dict[str, Any]:
        cfg = self.config_manager
        if cfg is None:
            return {}
        all_settings = cfg.get("extension_settings", {}) or {}
        current = all_settings.get(self.extension_id, {})
        return dict(current) if isinstance(current, dict) else {}

    def set_extension_settings(self, settings: dict[str, Any]) -> None:
        cfg = self.config_manager
        if cfg is None:
            return
        all_settings = cfg.get("extension_settings", {}) or {}
        all_settings[self.extension_id] = dict(settings or {})
        cfg.set("extension_settings", all_settings)

    def register_command(self, command_id: str, handler=None, title: str = "", description: str = "") -> CommandSpec:
        return self.commands.register(
            command_id,
            handler=handler,
            title=title,
            extension_id=self.extension_id,
            description=description,
        )

    def bind_command(self, command_id: str, handler) -> None:
        self.commands.bind(command_id, handler)

    def contribute(self, kind: str, contribution: dict[str, Any]) -> dict[str, Any]:
        return self.contributions.register(kind, contribution, self.extension_id)

    def register_previewer(self, previewer_class) -> dict[str, Any]:
        return self.contribute("previewer", {"class": previewer_class, "order": 100})


class ExtensionManager:
    def __init__(
        self,
        services,
        commands: CommandRegistry,
        contributions: ContributionRegistry,
        config_manager=None,
        metrics=None,
    ):
        self.services = services
        self.commands = commands
        self.contributions = contributions
        self.config_manager = config_manager or getattr(services, "config_manager", None)
        self.metrics = metrics or getattr(services, "metrics", None)
        self._statuses: dict[str, ExtensionStatus] = {}

    def statuses(self) -> list[ExtensionStatus]:
        return list(self._statuses.values())

    def status_rows(self) -> list[dict[str, Any]]:
        return [status.to_dict() for status in self.statuses()]

    def load_all(self) -> list[ExtensionStatus]:
        self._statuses = {}
        for manifest in builtin_manifests():
            self._load_manifest(manifest, builtin=True)
        for manifest in self.discover_external_manifests():
            self._load_manifest(manifest, builtin=False)
        return self.statuses()

    def discover_external_manifests(self) -> list[ExtensionManifest]:
        manifests: list[ExtensionManifest] = []
        for root in self._external_roots():
            if not root.exists():
                continue
            for manifest_path in sorted([*root.glob("*/extension.json"), *root.glob("*/manifest.json")]):
                try:
                    data = json.loads(manifest_path.read_text(encoding="utf-8"))
                    data["builtin"] = False
                    manifests.append(ExtensionManifest.from_dict(data, base_dir=str(manifest_path.parent)))
                except Exception as exc:
                    fallback = ExtensionManifest(
                        id=f"invalid:{manifest_path}",
                        name=manifest_path.parent.name,
                        builtin=False,
                        base_dir=str(manifest_path.parent),
                    )
                    self._statuses[fallback.id] = ExtensionStatus(fallback, status="error", error=str(exc))
        return manifests

    def _external_roots(self) -> list[Path]:
        roots = [user_data_dir() / "extensions"]
        env_value = os.environ.get("OPENLM_EXTENSION_PATH", "")
        for raw in env_value.split(os.pathsep):
            if raw.strip():
                roots.append(Path(raw.strip()).expanduser())
        deduped: list[Path] = []
        seen: set[str] = set()
        for root in roots:
            key = str(root.resolve()) if root.exists() else str(root)
            if key not in seen:
                seen.add(key)
                deduped.append(root)
        return deduped

    def is_enabled(self, manifest: ExtensionManifest) -> bool:
        if self.config_manager is None:
            return manifest.builtin and manifest.enabled_by_default
        disabled = set(self.config_manager.get("extensions_disabled", []) or [])
        enabled = set(self.config_manager.get("extensions_enabled", []) or [])
        if manifest.id in disabled:
            return False
        if manifest.builtin:
            return manifest.enabled_by_default or manifest.id in enabled
        if not bool(self.config_manager.get("external_extensions_enabled", False)):
            return False
        return manifest.id in enabled

    def _load_manifest(self, manifest: ExtensionManifest, builtin: bool) -> ExtensionStatus:
        manifest.builtin = bool(builtin)
        status = ExtensionStatus(manifest)
        self._statuses[manifest.id] = status
        if not manifest.compatible(APP_VERSION):
            status.status = "incompatible"
            status.error = f"Requires app version {manifest.min_app_version}"
            return status
        if not self.is_enabled(manifest):
            status.status = "disabled"
            return status
        import time

        started = time.perf_counter()
        metric_name = f"extension.load.{manifest.id}"
        if self.metrics is not None:
            try:
                self.metrics.start(metric_name)
            except Exception:
                pass
        try:
            self._register_manifest_contributions(manifest)
            if manifest.entry_point:
                self._load_entry_point(manifest)
            status.status = "loaded"
        except Exception as exc:
            self.commands._commands = {
                key: value for key, value in self.commands._commands.items() if value.extension_id != manifest.id
            }
            self.contributions.clear_extension(manifest.id)
            status.status = "error"
            status.error = str(exc)
            status.traceback = traceback.format_exc()
        finally:
            status.loaded_ms = (time.perf_counter() - started) * 1000
            if self.metrics is not None:
                try:
                    self.metrics.finish(metric_name, extension_id=manifest.id, status=status.status)
                except Exception:
                    pass
        return status

    def _register_manifest_contributions(self, manifest: ExtensionManifest) -> None:
        context = ExtensionContext(manifest, self.services, self.commands, self.contributions)
        contributes = manifest.contributes or {}
        for command in contributes.get("commands", []) or []:
            if not isinstance(command, dict):
                continue
            command_id = str(command.get("id") or "").strip()
            if command_id:
                context.register_command(command_id, title=str(command.get("title") or command_id), description=str(command.get("description") or ""))
        for kind in (
            "toolbar.group",
            "toolbar.action",
            "context_menu.action",
            "settings.page",
            "navigation.provider",
            "task.type",
            "previewer",
        ):
            self.contributions.register_many(kind, contributes.get(kind, []) or [], manifest.id)

    def _load_entry_point(self, manifest: ExtensionManifest) -> None:
        base = Path(manifest.base_dir or "")
        entry = manifest.entry_point
        file_path = base / entry
        if not file_path.exists() and not entry.endswith(".py"):
            file_path = base / (entry.replace(".", os.sep) + ".py")
        if not file_path.exists():
            raise FileNotFoundError(f"Extension entry point not found: {entry}")
        module_name = f"openlm_extension_{manifest.id.replace('.', '_').replace('-', '_')}_{abs(hash(str(file_path)))}"
        spec = importlib.util.spec_from_file_location(module_name, file_path)
        if spec is None or spec.loader is None:
            raise ImportError(f"Cannot load extension entry point: {file_path}")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        context = ExtensionContext(manifest, self.services, self.commands, self.contributions)
        if hasattr(module, "register_extension"):
            module.register_extension(context)
        elif hasattr(module, "activate"):
            module.activate(context)


def builtin_manifests() -> list[ExtensionManifest]:
    return [
        ExtensionManifest.from_dict(_core_manifest(), base_dir=""),
        ExtensionManifest.from_dict(_semantic_manifest(), base_dir=""),
        ExtensionManifest.from_dict(_project_manifest(), base_dir=""),
        ExtensionManifest.from_dict(_tasks_manifest(), base_dir=""),
        ExtensionManifest.from_dict(_shell_navigation_manifest(), base_dir=""),
        ExtensionManifest.from_dict(_graph_manifest(), base_dir=""),
        ExtensionManifest.from_dict(_markdown_manifest(), base_dir=""),
    ]


def _core_manifest() -> dict[str, Any]:
    return {
        "id": "core.file_management",
        "name": "Core File Management",
        "version": APP_VERSION,
        "builtin": True,
        "contributes": {
            "commands": [
                {"id": "core.refresh", "title": "Refresh"},
                {"id": "core.global_search", "title": "Global Search"},
                {"id": "core.filter", "title": "Filter"},
                {"id": "core.open_with_settings", "title": "Open With Settings"},
                {"id": "core.shortcuts.open", "title": "Shortcut Settings"},
                {"id": "core.settings.open", "title": "Settings Center"},
                {"id": "core.about.open", "title": "About"},
            ],
            "toolbar.group": [
                {"group_id": "view", "title_key": "toolbar.group.view", "priority": 30},
                {"group_id": "search", "title_key": "toolbar.group.search", "priority": 40},
                {"group_id": "settings", "title_key": "toolbar.group.settings", "priority": 70},
            ],
            "toolbar.action": [
                {"group_id": "view", "key": "refresh", "title_key": "common.refresh", "icon": "refresh", "command_id": "core.refresh", "order": 10},
                {"group_id": "view", "key": "view_layout", "title_key": "toolbar.view_layout", "icon": "view_layout", "order": 20},
                {"group_id": "view", "key": "layout_memory", "title_key": "toolbar.layout_memory", "icon": "layout_memory", "order": 30},
                {"group_id": "search", "key": "global_search", "title_key": "toolbar.global_search", "icon": "global_search", "command_id": "core.global_search", "order": 10},
                {"group_id": "search", "key": "filter", "title_key": "toolbar.filter", "icon": "filter", "command_id": "core.filter", "order": 20},
                {"group_id": "settings", "key": "open_with_settings", "title_key": "toolbar.open_with_settings", "icon": "open_with_settings", "command_id": "core.open_with_settings", "order": 10},
                {"group_id": "settings", "key": "shortcut_settings", "title_key": "toolbar.shortcut_settings", "icon": "shortcut_settings", "command_id": "core.shortcuts.open", "order": 20},
                {"group_id": "settings", "key": "settings_center", "title_key": "toolbar.settings_center", "icon": "settings_center", "command_id": "core.settings.open", "order": 30},
                {"group_id": "settings", "key": "about", "title_key": "about.title", "icon": "about", "command_id": "core.about.open", "order": 40},
            ],
        },
    }


def _semantic_manifest() -> dict[str, Any]:
    return {
        "id": "semantic.metadata",
        "name": "Semantic Tags and Bundles",
        "version": APP_VERSION,
        "builtin": True,
        "contributes": {
            "commands": [
                {"id": "semantic.edit_tags", "title": "Edit Tags"},
                {"id": "semantic.edit_bundle", "title": "Edit Bundle"},
                {"id": "semantic.bundle_types", "title": "Bundle Types"},
                {"id": "semantic.manage_tags", "title": "Manage Tags"},
            ],
            "toolbar.group": [{"group_id": "semantic", "title_key": "toolbar.group.semantic", "priority": 50}],
            "toolbar.action": [
                {"group_id": "semantic", "key": "edit_tags", "title_key": "toolbar.edit_tags", "icon": "tag_edit", "command_id": "semantic.edit_tags", "order": 10},
                {"group_id": "semantic", "key": "edit_bundle", "title_key": "toolbar.edit_bundle", "icon": "bundle_attribute", "command_id": "semantic.edit_bundle", "order": 20},
                {"group_id": "semantic", "key": "custom_bundle", "title_key": "toolbar.custom_bundle", "icon": "bundle_type_schema", "command_id": "semantic.bundle_types", "order": 30},
                {"group_id": "semantic", "key": "manage_tags", "title_key": "toolbar.manage_tags", "icon": "tag_manager_distinct", "command_id": "semantic.manage_tags", "order": 40},
            ],
        },
    }


def _project_manifest() -> dict[str, Any]:
    return {
        "id": "project.workspace",
        "name": "Project Favorites",
        "version": APP_VERSION,
        "builtin": True,
        "contributes": {
            "commands": [
                {"id": "project.dashboard", "title": "Project Dashboard"},
                {"id": "project.categories", "title": "Project Categories"},
            ],
            "toolbar.group": [{"group_id": "project", "title_key": "toolbar.group.project", "priority": 60}],
            "toolbar.action": [
                {"group_id": "project", "key": "project_dashboard", "title_key": "toolbar.project_dashboard", "icon": "project_dashboard", "command_id": "project.dashboard", "order": 10},
                {"group_id": "project", "key": "project_category", "title_key": "toolbar.project_category", "icon": "project_category", "command_id": "project.categories", "order": 20},
            ],
        },
    }


def _tasks_manifest() -> dict[str, Any]:
    return {
        "id": "tasks.file_operations",
        "name": "File Task Queue",
        "version": APP_VERSION,
        "builtin": True,
        "contributes": {
            "commands": [{"id": "tasks.queue.open", "title": "Task Queue"}],
            "toolbar.group": [{"group_id": "file_tasks", "title_key": "toolbar.group.file_tasks", "priority": 35}],
            "toolbar.action": [
                {"group_id": "file_tasks", "key": "task_queue", "title_key": "toolbar.task_queue", "icon": "task_queue", "command_id": "tasks.queue.open", "order": 10}
            ],
            "task.type": [
                {"id": "file_operation", "title": "File Operation"},
                {"id": "auto_organize", "title": "Auto Organize"},
            ],
        },
    }


def _shell_navigation_manifest() -> dict[str, Any]:
    return {
        "id": "navigation.shell",
        "name": "Windows Shell Navigation",
        "version": APP_VERSION,
        "builtin": True,
        "contributes": {
            "navigation.provider": [
                {"id": "system_shell", "title": "System Shell"},
                {"id": "app_quick_access", "title": "App Quick Access"},
                {"id": "project_favorites", "title": "Project Favorites"},
            ]
        },
    }


def _graph_manifest() -> dict[str, Any]:
    return {
        "id": "extension.graph_map",
        "name": "Graph Map",
        "version": APP_VERSION,
        "builtin": True,
        "contributes": {
            "commands": [{"id": "extension.graph_map.open", "title": "Graph Map"}],
            "toolbar.group": [{"group_id": "extensions", "title_key": "toolbar.group.extensions", "priority": 65}],
            "toolbar.action": [
                {"group_id": "extensions", "key": "graph_map", "title_key": "toolbar.graph_map", "icon": "graph_map", "command_id": "extension.graph_map.open", "order": 10}
            ],
        },
    }


def _markdown_manifest() -> dict[str, Any]:
    return {
        "id": "extension.markdown",
        "name": "Markdown Editor",
        "version": APP_VERSION,
        "builtin": True,
        "contributes": {
            "commands": [{"id": "extension.markdown.open", "title": "Markdown Editor"}],
            "toolbar.group": [{"group_id": "extensions", "title_key": "toolbar.group.extensions", "priority": 65}],
            "toolbar.action": [
                {"group_id": "extensions", "key": "markdown_editor", "title_key": "toolbar.markdown_editor", "icon": "markdown_editor", "command_id": "extension.markdown.open", "order": 20}
            ],
        },
    }
