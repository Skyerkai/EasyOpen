import os
import time
from pathlib import Path
from typing import Dict, List, Tuple

import sys
sys.path.insert(0, str(Path(__file__).parent.parent))
from utils.resource_visibility import is_hidden_resource_name


class ProjectStatsService:
    """项目统计服务。

    V0.3.14 改进点：
    1. 使用类级缓存，前台/后台线程共享统计结果，减少重复扫描。
    2. 快速摘要仍然只做一级资源扫描，保证打开即响应。
    3. 深度统计增加时间预算与采样上限，大项目不会长时间阻塞。
    4. 为“项目工作台首页”提供更丰富的数据结构。
    """

    _GLOBAL_QUICK_CACHE: Dict[str, dict] = {}
    _GLOBAL_DEEP_CACHE: Dict[str, dict] = {}

    def __init__(self, metadata_service=None):
        self.metadata_service = metadata_service

    def _project_signature(self, project_root: str) -> str:
        project_abs = os.path.abspath(project_root)
        project_mtime = 0.0
        meta_mtime = 0.0
        try:
            project_mtime = os.path.getmtime(project_root)
        except Exception:
            pass
        try:
            if self.metadata_service is not None and getattr(self.metadata_service, "metadata_path", ""):
                meta_path = self.metadata_service.metadata_path
                if meta_path and os.path.exists(meta_path):
                    meta_mtime = os.path.getmtime(meta_path)
        except Exception:
            pass
        return f"{project_abs}::{project_mtime}::{meta_mtime}"

    def clear_cache(self, project_root: str = ""):
        if not project_root:
            self.__class__._GLOBAL_QUICK_CACHE.clear()
            self.__class__._GLOBAL_DEEP_CACHE.clear()
            return
        project_abs = os.path.abspath(project_root)
        for cache in (self.__class__._GLOBAL_QUICK_CACHE, self.__class__._GLOBAL_DEEP_CACHE):
            for key in list(cache.keys()):
                if key.startswith(project_abs + "::"):
                    cache.pop(key, None)

    def _safe_display_name(self, path: str) -> str:
        if self.metadata_service is not None:
            try:
                return self.metadata_service.get_display_name(path)
            except Exception:
                pass
        return os.path.basename(path) or path

    def _format_time(self, ts: float) -> str:
        try:
            return time.strftime("%Y-%m-%d %H:%M", time.localtime(ts))
        except Exception:
            return "-"

    def summarize_project(self, project_root: str) -> dict:
        signature = self._project_signature(project_root)
        cache = self.__class__._GLOBAL_QUICK_CACHE
        if signature in cache:
            return dict(cache[signature])

        folder_count = 0
        file_count = 0
        immediate_entries: List[Tuple[float, str]] = []
        total_size = 0
        try:
            with os.scandir(project_root) as it:
                for entry in it:
                    if is_hidden_resource_name(entry.name):
                        continue
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            folder_count += 1
                        else:
                            file_count += 1
                            total_size += entry.stat(follow_symlinks=False).st_size
                        immediate_entries.append((entry.stat(follow_symlinks=False).st_mtime, entry.path))
                    except Exception:
                        continue
        except Exception:
            pass

        tagged_count = 0
        bundle_count = 0
        recent_items = []
        tag_dist: Dict[str, int] = {}
        bundle_dist: Dict[str, int] = {}
        if self.metadata_service is not None:
            for record in self.metadata_service.get_records_under_root(project_root):
                try:
                    if record.tags:
                        tagged_count += 1
                        for tag in record.tags:
                            tag_dist[tag] = tag_dist.get(tag, 0) + 1
                    if record.bundle_enabled:
                        bundle_count += 1
                    if record.bundle_enabled and record.bundle_type:
                        bundle_dist[record.bundle_type] = bundle_dist.get(record.bundle_type, 0) + 1
                    if record.real_path and os.path.exists(record.real_path):
                        recent_items.append((os.path.getmtime(record.real_path), record.display_name or os.path.basename(record.real_path), record.real_path))
                except Exception:
                    pass

        if not recent_items:
            recent_items = [
                (mtime, self._safe_display_name(path), path)
                for mtime, path in immediate_entries
            ]
        recent_items.sort(reverse=True)
        recent_display = "、".join(name for _, name, _ in recent_items[:5]) if recent_items else "无"

        result = {
            "project_display_name": self._safe_display_name(project_root),
            "real_name": os.path.basename(project_root),
            "folder_count": folder_count,
            "file_count": file_count,
            "tagged_count": tagged_count,
            "bundle_count": bundle_count,
            "tag_distribution": tag_dist,
            "bundle_distribution": bundle_dist,
            "recent_display": recent_display,
            "recent_items": [
                {"name": name, "time": self._format_time(mtime), "path": path}
                for mtime, name, path in recent_items[:8]
            ],
            "shallow_size_bytes": total_size,
            "summary_text": (
                f"一级文件夹 {folder_count} 个；"
                f"一级文件 {file_count} 个；"
                f"带标签对象 {tagged_count} 个；"
                f"带包对象 {bundle_count} 个"
            ),
        }
        cache[signature] = dict(result)
        return result

    def deep_summarize_project(
        self,
        project_root: str,
        max_scan_seconds: float = 2.5,
        max_recent_samples: int = 240,
        max_entries: int = 40000,
    ) -> dict:
        signature = self._project_signature(project_root)
        cache = self.__class__._GLOBAL_DEEP_CACHE
        if signature in cache:
            return dict(cache[signature])

        started = time.monotonic()
        folder_count = 0
        file_count = 0
        scanned_entries = 0
        partial = False
        recent_items: List[Tuple[float, str, str]] = []
        stack = [os.path.abspath(project_root)]

        while stack:
            current_root = stack.pop()
            if time.monotonic() - started > max_scan_seconds or scanned_entries >= max_entries:
                partial = True
                break
            try:
                with os.scandir(current_root) as it:
                    for entry in it:
                        if is_hidden_resource_name(entry.name):
                            continue
                        scanned_entries += 1
                        if scanned_entries >= max_entries:
                            partial = True
                            break
                        try:
                            if entry.is_dir(follow_symlinks=False):
                                folder_count += 1
                                stack.append(entry.path)
                            else:
                                file_count += 1
                                if len(recent_items) < max_recent_samples:
                                    stat = entry.stat(follow_symlinks=False)
                                    recent_items.append((stat.st_mtime, self._safe_display_name(entry.path), entry.path))
                                else:
                                    # 只维持较新的样本，降低大项目排序负担
                                    stat = entry.stat(follow_symlinks=False)
                                    oldest_idx = min(range(len(recent_items)), key=lambda i: recent_items[i][0])
                                    if stat.st_mtime > recent_items[oldest_idx][0]:
                                        recent_items[oldest_idx] = (stat.st_mtime, self._safe_display_name(entry.path), entry.path)
                        except Exception:
                            continue
                        if time.monotonic() - started > max_scan_seconds:
                            partial = True
                            break
            except Exception:
                continue

        tag_dist: Dict[str, int] = {}
        bundle_dist: Dict[str, int] = {}
        tagged_count = 0
        bundle_count = 0
        if self.metadata_service is not None:
            for record in self.metadata_service.get_records_under_root(project_root):
                try:
                    if record.tags:
                        tagged_count += 1
                        for tag in record.tags:
                            tag_dist[tag] = tag_dist.get(tag, 0) + 1
                    if record.bundle_enabled:
                        bundle_count += 1
                        if record.bundle_type:
                            bundle_dist[record.bundle_type] = bundle_dist.get(record.bundle_type, 0) + 1
                except Exception:
                    pass

        recent_items.sort(reverse=True)
        result = {
            "deep_folder_count": folder_count,
            "deep_file_count": file_count,
            "tag_distribution": tag_dist,
            "bundle_distribution": bundle_dist,
            "tagged_count": tagged_count,
            "bundle_count": bundle_count,
            "recent_updates": [name for _, name, _ in recent_items[:10]],
            "recent_update_rows": [
                {"name": name, "time": self._format_time(mtime), "path": path}
                for mtime, name, path in recent_items[:12]
            ],
            "partial": partial,
            "scan_seconds": round(time.monotonic() - started, 3),
            "sampled_entries": scanned_entries,
            "scan_note": "为提升大项目响应速度，本次深度统计采用后台限时扫描。" + ("（结果为快速估算）" if partial else ""),
        }
        cache[signature] = dict(result)
        return result
