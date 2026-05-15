import os
from datetime import datetime
from pathlib import Path
from typing import Callable, List, Optional

from models.file_item import FileItem
from services.async_file_enumerator import enumerate_directory
from services.resource_metadata_service import ResourceMetadataService
from services.shell_navigation_service import ShellNavigationService
from utils.special_paths import is_this_pc_path
from utils.project_favorite_scope import is_norm_path_under_roots


class ResourceService:
    """Map the local filesystem into metadata-aware resource items."""

    def __init__(
        self,
        metadata_service: ResourceMetadataService,
        favorite_paths_getter: Optional[Callable[[], List[str]]] = None,
        config_manager=None,
    ):
        self.metadata_service = metadata_service
        self._favorite_paths_getter = favorite_paths_getter
        self._dir_cache = {}
        self.shell_navigation = ShellNavigationService(config_manager, metadata_service)

    @staticmethod
    def _norm_path(p: str) -> str:
        try:
            return os.path.normcase(os.path.abspath(p))
        except Exception:
            return os.path.normcase(p or "")

    def _favorite_norm_roots(self) -> frozenset:
        if not self._favorite_paths_getter:
            return frozenset()
        roots = set()
        for p in self._favorite_paths_getter() or []:
            if p and os.path.isdir(p):
                roots.add(self._norm_path(p))
        return frozenset(roots)

    def _semantic_enabled_for_path(self, path: str) -> bool:
        return self.metadata_service is not None and bool(path)

    def list_resources(self, folder_path: str, include_hidden: bool = False) -> List[FileItem]:
        if is_this_pc_path(folder_path):
            return self._list_this_pc(include_hidden)
        return self._list_resources_dir(folder_path, include_hidden)

    def _list_this_pc(self, include_hidden: bool) -> List[FileItem]:
        now = datetime.now()
        items: List[FileItem] = []
        for node in self.shell_navigation.this_pc_nodes(include_hidden=include_hidden):
            if not node.path or not os.path.exists(node.path):
                continue
            try:
                stat = os.stat(node.path)
                modified = datetime.fromtimestamp(stat.st_mtime)
                created = datetime.fromtimestamp(stat.st_ctime)
            except Exception:
                modified = now
                created = now
            is_drive = node.node_type == "drive"
            real_name = (os.path.splitdrive(node.path)[0] or Path(node.path).name or node.display_name).rstrip("\\/")
            items.append(
                FileItem(
                    path=node.path,
                    name=node.display_name,
                    size=0,
                    modified_time=modified,
                    is_folder=True,
                    file_type="\u672c\u5730\u78c1\u76d8" if is_drive else "\u6587\u4ef6\u5939",
                    created_time=created,
                    real_name=real_name,
                    display_name=node.display_name,
                    item_count=0 if is_drive else -1,
                    shell_type_desc="\u672c\u5730\u78c1\u76d8" if is_drive else "\u6587\u4ef6\u5939",
                    virtual_kind=node.node_type,
                    group_id=node.group_id,
                    group_label=node.group_label,
                    drive_total=node.drive_total,
                    drive_free=node.drive_free,
                    drive_used_ratio=node.drive_used_ratio,
                    shell_icon_key=node.icon_key or node.path,
                    navigation_node_id=node.node_id,
                )
            )
        items.sort(
            key=lambda it: (
                {"this_pc:folders": 0, "this_pc:drives": 1, "this_pc:network": 2}.get(it.group_id, 9),
                (it.display_name or it.name or "").lower(),
            )
        )
        return items
        profile = os.environ.get("USERPROFILE", "")
        extras = [
            ("桌面", os.path.join(profile, "Desktop")),
            ("文档", os.path.join(profile, "Documents")),
            ("下载", os.path.join(profile, "Downloads")),
            ("图片", os.path.join(profile, "Pictures")),
            ("音乐", os.path.join(profile, "Music")),
            ("视频", os.path.join(profile, "Videos")),
            ("3D 对象", os.path.join(profile, "3D Objects")),
        ]
        seen: set[str] = set()
        for label, pth in extras:
            if not pth or pth in seen or not os.path.isdir(pth):
                continue
            if not include_hidden and Path(pth).name.startswith("."):
                continue
            seen.add(pth)
            base = Path(pth).name
            items.append(
                FileItem(
                    path=pth,
                    name=label,
                    size=0,
                    modified_time=now,
                    is_folder=True,
                    file_type="文件夹",
                    created_time=now,
                    real_name=base,
                    display_name=label,
                )
            )
        if os.name == "nt":
            try:
                import ctypes

                mask = ctypes.windll.kernel32.GetLogicalDrives()
                for i in range(26):
                    if not (mask & (1 << i)):
                        continue
                    letter = chr(ord("A") + i)
                    drive = f"{letter}:\\"
                    if not os.path.exists(drive):
                        continue
                    vol = f"本地磁盘 ({letter}:)"
                    items.append(
                        FileItem(
                            path=drive,
                            name=vol,
                            size=0,
                            modified_time=now,
                            is_folder=True,
                            file_type="文件夹",
                            created_time=now,
                            real_name=f"{letter}:",
                            display_name=vol,
                        )
                    )
            except Exception:
                pass

        def _sort_key(it: FileItem) -> tuple:
            p = os.path.abspath(it.path)
            d, rest = os.path.splitdrive(p)
            is_drive = bool(d) and (rest.rstrip("\\") or "") == ""
            return (1 if is_drive else 0, (it.display_name or it.name or "").lower())

        items.sort(key=_sort_key)
        return items

    def _list_resources_dir(self, folder_path: str, include_hidden: bool = False) -> List[FileItem]:
        if not os.path.isdir(folder_path):
            return []

        fav_roots = self._favorite_norm_roots()
        cache_key = (os.path.abspath(folder_path), bool(include_hidden), hash(fav_roots))
        try:
            folder_stat = os.stat(folder_path)
            signature = (folder_stat.st_mtime_ns, folder_stat.st_size)
            cached = self._dir_cache.get(cache_key)
            if cached and cached[0] == signature:
                return list(cached[1])
        except Exception:
            signature = None

        items: List[FileItem] = []
        if self.metadata_service is not None:
            self.metadata_service.begin_bulk_update()
        try:
            entries, _complete, _elapsed = enumerate_directory(folder_path, include_hidden=include_hidden)
            for entry in entries:
                item_path = entry.path
                try:
                    stat = entry.stat_result
                    is_folder = entry.is_dir
                    file_type = "文件夹" if is_folder else (Path(item_path).suffix or "文件")
                    record = None
                    if self._semantic_enabled_for_path(item_path):
                        record = self.metadata_service.get_record(item_path, create=False)
                    display_name = entry.name
                    np = self._norm_path(item_path)
                    is_pf = bool(is_folder and fav_roots and np in fav_roots)
                    in_scope = bool(fav_roots and is_norm_path_under_roots(np, fav_roots))
                    # 项目收藏整棵子树：名称列使用元数据 display_name（可与磁盘名不同）
                    if in_scope and self.metadata_service is not None and self._semantic_enabled_for_path(item_path):
                        display_name = self.metadata_service.get_display_name(item_path)
                    accessed_time = None
                    try:
                        accessed_time = datetime.fromtimestamp(stat.st_atime)
                    except (OSError, ValueError, OverflowError):
                        accessed_time = None
                    items.append(
                        FileItem(
                            path=item_path,
                            name=display_name,
                            size=0 if is_folder else stat.st_size,
                            modified_time=datetime.fromtimestamp(stat.st_mtime),
                            is_folder=is_folder,
                            file_type=file_type,
                            created_time=datetime.fromtimestamp(stat.st_ctime),
                            real_name=entry.name,
                            display_name=display_name,
                            object_id=record.object_id if record is not None else "",
                            custom_properties=record.custom_properties if record is not None else {},
                            tags=record.tags if record is not None else [],
                            primary_tag=record.primary_tag if record is not None else "",
                            tag_color=self.metadata_service.get_effective_tag_color(record) if record is not None else "",
                            bundle_enabled=record.bundle_enabled if record is not None else False,
                            bundle_type=record.bundle_type if record is not None else "",
                            bundle_payload=record.bundle_payload if record is not None else {},
                            is_project_favorite=is_pf,
                            in_favorite_project_scope=in_scope,
                            accessed_time=accessed_time,
                            item_count=-1,
                            shell_type_desc="",
                        )
                    )
                except Exception:
                    continue
        finally:
            if self.metadata_service is not None:
                self.metadata_service.end_bulk_update()

        if signature is not None:
            self._dir_cache[cache_key] = (signature, list(items))
        return items

    def clear_cache(self):
        self._dir_cache.clear()

    def invalidate_paths(self, paths):
        if not paths:
            return
        folders = set()
        for path in paths:
            if not path:
                continue
            try:
                abs_path = os.path.abspath(path)
            except Exception:
                continue
            folders.add(self._norm_path(abs_path))
            parent = os.path.dirname(abs_path)
            if parent:
                folders.add(self._norm_path(parent))
        if not folders:
            return
        for key in list(self._dir_cache.keys()):
            try:
                folder = self._norm_path(key[0])
            except Exception:
                continue
            if folder in folders:
                self._dir_cache.pop(key, None)

    def get_display_name(self, path: str) -> str:
        if is_this_pc_path(path):
            return "\u6b64\u7535\u8111"
        if is_this_pc_path(path):
            return "此电脑"
        if self._semantic_enabled_for_path(path):
            return self.metadata_service.get_display_name(path)
        return Path(path).name or path
