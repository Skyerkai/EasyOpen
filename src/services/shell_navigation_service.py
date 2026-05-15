# -*- coding: utf-8 -*-
from __future__ import annotations

import os
import string
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, List, Sequence

from utils.known_folders import get_known_folder_paths
from utils.special_paths import THIS_PC_PATH


_LABEL_QUICK_ACCESS = "\u5feb\u901f\u8bbf\u95ee"
_LABEL_THIS_PC = "\u6b64\u7535\u8111"
_LABEL_NETWORK = "\u7f51\u7edc"
_LABEL_PROJECT_FAVORITES = "\u9879\u76ee\u6536\u85cf"
_LABEL_FOLDERS = "\u6587\u4ef6\u5939"
_LABEL_DEVICES = "\u8bbe\u5907\u548c\u9a71\u52a8\u5668"
_LABEL_NETWORK_LOCATIONS = "\u7f51\u7edc\u4f4d\u7f6e"
_LABEL_LOCAL_DISK = "\u672c\u5730\u78c1\u76d8"


KNOWN_FOLDER_SPECS: Sequence[tuple[str, str, str, int]] = (
    ("desktop", "\u684c\u9762", "known:desktop", 10),
    ("downloads", "\u4e0b\u8f7d", "known:downloads", 20),
    ("documents", "\u6587\u6863", "known:documents", 30),
    ("pictures", "\u56fe\u7247", "known:pictures", 40),
    ("music", "\u97f3\u4e50", "known:music", 50),
    ("videos", "\u89c6\u9891", "known:videos", 60),
    ("objects3d", "3D \u5bf9\u8c61", "known:objects3d", 70),
)

QUICK_ACCESS_KEYS = ("desktop", "downloads", "documents", "pictures")
THIS_PC_FOLDER_KEYS = ("objects3d", "videos", "pictures", "documents", "downloads", "music", "desktop")


@dataclass
class NavigationNode:
    node_id: str
    node_type: str
    path: str = ""
    display_name: str = ""
    icon_source: str = "shell"
    icon_key: str = ""
    icon_path: str = ""
    pinned: bool = False
    hidden: bool = False
    order: int = 0
    capabilities: tuple[str, ...] = field(default_factory=tuple)
    lazy: bool = False
    children_loaded: bool = False
    children: list["NavigationNode"] = field(default_factory=list)
    group_id: str = ""
    group_label: str = ""
    drive_total: int = 0
    drive_free: int = 0
    drive_used_ratio: float = 0.0

    @property
    def label(self) -> str:
        return self.display_name


def normalize_node_path(path: str) -> str:
    if not path:
        return ""
    if path == THIS_PC_PATH or path.startswith("network://"):
        return path
    try:
        return os.path.normcase(os.path.abspath(path))
    except Exception:
        return os.path.normcase(path)


def _config_get(config_manager, key: str, default):
    return config_manager.get(key, default) if config_manager is not None else default


def _norm_existing_path(path: str) -> str:
    if not path:
        return ""
    try:
        return os.path.abspath(path)
    except Exception:
        return path


def _dedupe_paths(paths: Iterable[str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for path in paths or []:
        if not path:
            continue
        ap = _norm_existing_path(str(path))
        key = normalize_node_path(ap)
        if not key or key in seen:
            continue
        seen.add(key)
        result.append(ap)
    return result


class SystemShellProvider:
    """Best-effort Windows Explorer navigation provider.

    The implementation intentionally avoids pywin32/comtypes. Windows Shell APIs
    are used only where ctypes keeps the call small; otherwise the provider
    falls back to known folders, environment variables, and logical drives.
    """

    def known_folders(self) -> dict[str, str]:
        return get_known_folder_paths()

    def one_drive_paths(self) -> list[str]:
        candidates = [
            os.environ.get("OneDrive", ""),
            os.environ.get("OneDriveCommercial", ""),
            os.environ.get("OneDriveConsumer", ""),
        ]
        profile = os.environ.get("USERPROFILE", str(Path.home()))
        try:
            for child in sorted(Path(profile).glob("OneDrive*")):
                candidates.append(str(child))
        except Exception:
            pass
        return [path for path in _dedupe_paths(candidates) if os.path.isdir(path)]

    def drive_paths(self) -> list[str]:
        if os.name != "nt":
            return ["/"] if os.path.exists("/") else []
        drives: list[str] = []
        try:
            import ctypes

            mask = ctypes.windll.kernel32.GetLogicalDrives()
            for i, letter in enumerate(string.ascii_uppercase):
                if mask & (1 << i):
                    path = f"{letter}:\\"
                    if os.path.exists(path):
                        drives.append(path)
            return drives
        except Exception:
            return [f"{letter}:\\" for letter in string.ascii_uppercase if os.path.exists(f"{letter}:\\")]

    def drive_usage(self, path: str) -> tuple[int, int, float]:
        try:
            usage = os.statvfs(path) if os.name != "nt" else None
            if usage is not None:
                total = int(usage.f_frsize * usage.f_blocks)
                free = int(usage.f_bavail * usage.f_frsize)
            else:
                disk = os.stat(path)  # touch inaccessible drives early
                _ = disk
                import shutil

                du = shutil.disk_usage(path)
                total = int(du.total)
                free = int(du.free)
            used_ratio = 0.0 if total <= 0 else max(0.0, min(1.0, (total - free) / total))
            return total, free, used_ratio
        except Exception:
            return 0, 0, 0.0

    def drive_label(self, path: str) -> str:
        drive = (os.path.splitdrive(os.path.abspath(path))[0] or path).rstrip("\\/")
        letter = drive.rstrip(":").upper()
        volume = ""
        if sys.platform == "win32":
            try:
                import ctypes

                buf = ctypes.create_unicode_buffer(260)
                ok = ctypes.windll.kernel32.GetVolumeInformationW(
                    ctypes.c_wchar_p(path),
                    buf,
                    ctypes.sizeof(buf) // ctypes.sizeof(ctypes.c_wchar),
                    None,
                    None,
                    None,
                    None,
                    0,
                )
                if ok:
                    volume = (buf.value or "").strip()
            except Exception:
                volume = ""
        prefix = volume or _LABEL_LOCAL_DISK
        return f"{prefix} ({letter}:)" if letter else (volume or path)


class AppQuickAccessProvider:
    def __init__(self, config_manager=None):
        self.config_manager = config_manager

    def paths(self) -> list[str]:
        configured = _config_get(self.config_manager, "quick_access_paths", []) or []
        recent = _config_get(self.config_manager, "recent_workspace_paths", []) or []
        return [path for path in _dedupe_paths([*configured, *recent]) if os.path.exists(path)]


class ProjectFavoriteProvider:
    def __init__(self, config_manager=None):
        self.config_manager = config_manager

    def paths(self) -> list[str]:
        configured = _config_get(self.config_manager, "favorite_project_paths", []) or []
        return [path for path in _dedupe_paths(configured) if os.path.isdir(path)]


class ShellNavigationService:
    def __init__(self, config_manager=None, metadata_service=None):
        self.config_manager = config_manager
        self.metadata_service = metadata_service
        self.system_provider = SystemShellProvider()
        self.quick_provider = AppQuickAccessProvider(config_manager)
        self.project_provider = ProjectFavoriteProvider(config_manager)

    def hidden_node_ids(self) -> set[str]:
        raw = _config_get(self.config_manager, "navigation_hidden_nodes", []) or []
        return {str(item) for item in raw if str(item)}

    def set_node_hidden(self, node_id: str, hidden: bool) -> None:
        if self.config_manager is None or not node_id:
            return
        hidden_ids = self.hidden_node_ids()
        if hidden:
            hidden_ids.add(str(node_id))
        else:
            hidden_ids.discard(str(node_id))
        self.config_manager.set("navigation_hidden_nodes", sorted(hidden_ids))

    def clear_hidden_nodes(self) -> None:
        if self.config_manager is not None:
            self.config_manager.set("navigation_hidden_nodes", [])

    def navigation_roots(self, root_path: str = "") -> list[NavigationNode]:
        hidden = self.hidden_node_ids()
        roots = [
            self.quick_access_root(hidden),
            *self.one_drive_roots(hidden),
            self.this_pc_root(hidden),
            self.network_root(hidden),
            self.project_favorites_root(hidden, root_path),
        ]
        return [node for node in roots if node is not None and not node.hidden]

    def quick_access_root(self, hidden: set[str] | None = None) -> NavigationNode:
        hidden = hidden or self.hidden_node_ids()
        children: list[NavigationNode] = []
        known = self.system_provider.known_folders()
        by_key = {key: (label, node_id, order) for key, label, node_id, order in KNOWN_FOLDER_SPECS}
        for key in QUICK_ACCESS_KEYS:
            label, node_id, order = by_key[key]
            path = known.get(key) or ""
            if path and os.path.exists(path):
                children.append(self._known_folder_node(key, label, node_id, path, order, hidden, pinned=True))
        app_paths = self.quick_provider.paths()
        seen = {normalize_node_path(node.path) for node in children}
        for offset, path in enumerate(app_paths, start=200):
            norm = normalize_node_path(path)
            if norm in seen:
                continue
            seen.add(norm)
            node_id = f"quick:{norm}"
            children.append(
                NavigationNode(
                    node_id=node_id,
                    node_type="quick",
                    path=path,
                    display_name=self.display_name_for_path(path),
                    icon_key=path,
                    pinned=True,
                    hidden=node_id in hidden,
                    order=offset,
                    capabilities=("open", "open_new_tab", "hide", "pin_project", "unpin_quick"),
                    lazy=os.path.isdir(path),
                )
            )
        return NavigationNode(
            node_id="quick_access",
            node_type="root",
            display_name=_LABEL_QUICK_ACCESS,
            icon_key="quick_access",
            order=10,
            children=sorted([c for c in children if not c.hidden], key=lambda n: n.order),
            children_loaded=True,
        )

    def one_drive_roots(self, hidden: set[str] | None = None) -> list[NavigationNode]:
        hidden = hidden or self.hidden_node_ids()
        nodes: list[NavigationNode] = []
        for index, path in enumerate(self.system_provider.one_drive_paths()):
            norm = normalize_node_path(path)
            node_id = f"onedrive:{norm}"
            nodes.append(
                NavigationNode(
                    node_id=node_id,
                    node_type="onedrive",
                    path=path,
                    display_name=self.display_name_for_path(path, fallback="OneDrive"),
                    icon_key=path,
                    hidden=node_id in hidden,
                    order=20 + index,
                    capabilities=("open", "open_new_tab", "hide", "pin_quick", "pin_project"),
                    lazy=True,
                )
            )
        return [node for node in nodes if not node.hidden]

    def this_pc_root(self, hidden: set[str] | None = None) -> NavigationNode:
        hidden = hidden or self.hidden_node_ids()
        children = [node for node in [*self.this_pc_folder_nodes(hidden), *self.drive_nodes(hidden)] if not node.hidden]
        return NavigationNode(
            node_id="this_pc",
            node_type="this_pc",
            path=THIS_PC_PATH,
            display_name=_LABEL_THIS_PC,
            icon_key="computer",
            order=40,
            capabilities=("open", "open_new_tab"),
            children=children,
            children_loaded=True,
        )

    def network_root(self, hidden: set[str] | None = None) -> NavigationNode | None:
        hidden = hidden or self.hidden_node_ids()
        node_id = "network"
        if node_id in hidden:
            return None
        return NavigationNode(
            node_id=node_id,
            node_type="network_root",
            path="network://",
            display_name=_LABEL_NETWORK,
            icon_key="network",
            order=50,
            capabilities=("hide",),
            lazy=True,
        )

    def project_favorites_root(self, hidden: set[str] | None = None, root_path: str = "") -> NavigationNode:
        hidden = hidden or self.hidden_node_ids()
        children: list[NavigationNode] = []
        for index, path in enumerate(self.project_provider.paths()):
            norm = normalize_node_path(path)
            node_id = f"project:{norm}"
            children.append(
                NavigationNode(
                    node_id=node_id,
                    node_type="project",
                    path=path,
                    display_name=self.display_name_for_path(path),
                    icon_key=path,
                    hidden=node_id in hidden,
                    order=index,
                    capabilities=("open", "open_new_tab", "hide", "unpin_project"),
                    lazy=True,
                )
            )
        return NavigationNode(
            node_id="project_favorites",
            node_type="root",
            display_name=_LABEL_PROJECT_FAVORITES,
            icon_key="project_favorites",
            order=60,
            children=[node for node in children if not node.hidden],
            children_loaded=True,
        )

    def this_pc_folder_nodes(self, hidden: set[str] | None = None) -> list[NavigationNode]:
        hidden = hidden or self.hidden_node_ids()
        known = self.system_provider.known_folders()
        specs = {key: (label, node_id, order) for key, label, node_id, order in KNOWN_FOLDER_SPECS}
        nodes: list[NavigationNode] = []
        for rank, key in enumerate(THIS_PC_FOLDER_KEYS):
            label, node_id, _order = specs[key]
            path = known.get(key) or ""
            if not path or not os.path.exists(path):
                continue
            node = self._known_folder_node(key, label, node_id, path, rank, hidden, pinned=False)
            node.group_id = "this_pc:folders"
            node.group_label = _LABEL_FOLDERS
            nodes.append(node)
        return nodes

    def drive_nodes(self, hidden: set[str] | None = None) -> list[NavigationNode]:
        hidden = hidden or self.hidden_node_ids()
        nodes: list[NavigationNode] = []
        for index, path in enumerate(self.system_provider.drive_paths()):
            node_id = f"drive:{path}"
            total, free, used_ratio = self.system_provider.drive_usage(path)
            nodes.append(
                NavigationNode(
                    node_id=node_id,
                    node_type="drive",
                    path=path,
                    display_name=self.system_provider.drive_label(path),
                    icon_key=path,
                    hidden=node_id in hidden,
                    order=100 + index,
                    capabilities=("open", "open_new_tab", "hide", "pin_quick"),
                    lazy=True,
                    group_id="this_pc:drives",
                    group_label=_LABEL_DEVICES,
                    drive_total=total,
                    drive_free=free,
                    drive_used_ratio=used_ratio,
                )
            )
        return nodes

    def this_pc_nodes(self, include_hidden: bool = False) -> list[NavigationNode]:
        hidden = set() if include_hidden else self.hidden_node_ids()
        return [node for node in [*self.this_pc_folder_nodes(hidden), *self.drive_nodes(hidden)] if include_hidden or not node.hidden]

    def _known_folder_node(
        self,
        key: str,
        label: str,
        node_id: str,
        path: str,
        order: int,
        hidden: set[str],
        *,
        pinned: bool,
    ) -> NavigationNode:
        return NavigationNode(
            node_id=node_id,
            node_type="known_folder",
            path=path,
            display_name=label,
            icon_key=path,
            pinned=pinned,
            hidden=node_id in hidden,
            order=order,
            capabilities=("open", "open_new_tab", "hide", "pin_quick", "pin_project"),
            lazy=True,
        )

    def display_name_for_path(self, path: str, fallback: str = "") -> str:
        if self.metadata_service is not None and path:
            try:
                value = self.metadata_service.get_display_name(path)
                if value:
                    return value
            except Exception:
                pass
        name = os.path.basename(os.path.abspath(path).rstrip("\\/")) if path else ""
        return name or fallback or path


THIS_PC_GROUP_LABELS = {
    "this_pc:folders": _LABEL_FOLDERS,
    "this_pc:drives": _LABEL_DEVICES,
    "this_pc:network": _LABEL_NETWORK_LOCATIONS,
}
