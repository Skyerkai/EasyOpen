from __future__ import annotations

import fnmatch
import os
import re
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

from services.resource_service import ResourceService


def normalize_folder_key(path: str) -> str:
    try:
        return os.path.normcase(os.path.abspath(path))
    except Exception:
        return os.path.normcase(path or "")


def split_values(value: Any) -> list[str]:
    if isinstance(value, (list, tuple, set)):
        raw = []
        for item in value:
            raw.extend(split_values(item))
        return raw
    return [item.strip() for item in re.split(r"[,，;；]", str(value or "")) if item.strip()]


def parse_size(value: Any) -> int | None:
    text = str(value or "").strip()
    if not text:
        return None
    match = re.match(r"^([\d.]+)\s*([KMGT]?B?)?$", text, re.I)
    if not match:
        try:
            return int(float(text))
        except ValueError:
            return None
    number, unit = match.groups()
    mult = {
        "": 1,
        "B": 1,
        "K": 1024,
        "KB": 1024,
        "M": 1024**2,
        "MB": 1024**2,
        "G": 1024**3,
        "GB": 1024**3,
        "T": 1024**4,
        "TB": 1024**4,
    }.get((unit or "").upper(), 1)
    return int(float(number) * mult)


def parse_date(value: Any) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M:%S"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def unique_destination_path(path: str) -> str:
    if not os.path.exists(path):
        return path
    folder = os.path.dirname(path)
    stem = Path(path).stem
    suffix = Path(path).suffix
    for i in range(1, 10000):
        candidate = os.path.join(folder, f"{stem} ({i}){suffix}")
        if not os.path.exists(candidate):
            return candidate
    return os.path.join(folder, f"{stem}-{uuid.uuid4().hex[:8]}{suffix}")


class AutoOrganizeRuleService:
    def __init__(self, config_manager=None, metadata_service=None):
        self.config_manager = config_manager
        self.metadata_service = metadata_service

    def _config_get(self) -> dict:
        if self.config_manager is None:
            return {}
        data = self.config_manager.get("auto_organize_rules_by_folder", {}) or {}
        return dict(data) if isinstance(data, dict) else {}

    def _config_set(self, data: dict) -> None:
        if self.config_manager is not None:
            self.config_manager.set("auto_organize_rules_by_folder", dict(data or {}))

    def list_rules(self, folder: str) -> list[dict]:
        key = normalize_folder_key(folder)
        rows = self._config_get().get(key, []) or []
        return [self.normalize_rule(row, idx) for idx, row in enumerate(rows) if isinstance(row, dict)]

    def save_rules(self, folder: str, rules: Iterable[dict]) -> list[dict]:
        key = normalize_folder_key(folder)
        normalized = [self.normalize_rule(row, idx) for idx, row in enumerate(rules or [])]
        data = self._config_get()
        data[key] = normalized
        self._config_set(data)
        return normalized

    def normalize_rule(self, rule: dict, index: int = 0) -> dict:
        rule = dict(rule or {})
        match = dict(rule.get("match") or {})
        return {
            "id": str(rule.get("id") or uuid.uuid4().hex),
            "name": str(rule.get("name") or f"Rule {index + 1}").strip(),
            "enabled": bool(rule.get("enabled", True)),
            "priority": int(rule.get("priority", index + 1) or index + 1),
            "match": {
                "name_contains": str(match.get("name_contains") or "").strip(),
                "glob": str(match.get("glob") or "").strip(),
                "regex": str(match.get("regex") or "").strip(),
                "extensions": split_values(match.get("extensions")),
                "item_type": str(match.get("item_type") or "any").strip().lower(),
                "min_size": str(match.get("min_size") or "").strip(),
                "max_size": str(match.get("max_size") or "").strip(),
                "modified_after": str(match.get("modified_after") or "").strip(),
                "modified_before": str(match.get("modified_before") or "").strip(),
                "tags": split_values(match.get("tags")),
                "bundle_type": str(match.get("bundle_type") or "").strip(),
                "shell_type": str(match.get("shell_type") or "").strip(),
            },
            "action": str(rule.get("action") or "move").strip().lower(),
            "target_folder": str(rule.get("target_folder") or rule.get("name") or f"Rule {index + 1}").strip(),
            "conflict_policy": str(rule.get("conflict_policy") or "auto_rename").strip().lower(),
        }

    def preview(self, folder: str, rules: Iterable[dict] | None = None) -> list[dict]:
        if not folder or not os.path.isdir(folder):
            return []
        rules = list(rules) if rules is not None else self.list_rules(folder)
        indexed_rules = [(idx, self.normalize_rule(rule, idx)) for idx, rule in enumerate(rules)]
        sorted_rules = [row for _idx, row in sorted(indexed_rules, key=lambda pair: (pair[1].get("priority", 0), pair[0]))]
        resource_service = ResourceService(self.metadata_service)
        rows = []
        for item in resource_service.list_resources(folder, include_hidden=True):
            src = item.path
            if not src or normalize_folder_key(os.path.dirname(src)) != normalize_folder_key(folder):
                continue
            for rule in sorted_rules:
                if not rule.get("enabled", True):
                    continue
                if not self.matches(rule, item):
                    continue
                target_dir = self.resolve_target_folder(folder, rule.get("target_folder", ""))
                target = os.path.join(target_dir, os.path.basename(src))
                if rule.get("conflict_policy") == "auto_rename":
                    target = unique_destination_path(target)
                rows.append(
                    {
                        "source": src,
                        "target": target,
                        "target_folder": target_dir,
                        "action": rule.get("action") or "move",
                        "conflict_policy": rule.get("conflict_policy") or "auto_rename",
                        "rule_id": rule.get("id", ""),
                        "rule_name": rule.get("name", ""),
                        "is_dir": bool(item.is_folder),
                        "status": "planned",
                    }
                )
                break
        return rows

    def resolve_target_folder(self, folder: str, target_folder: str) -> str:
        target = str(target_folder or "").strip() or "Organized"
        if os.path.isabs(target):
            return os.path.abspath(target)
        return os.path.abspath(os.path.join(folder, target))

    def matches(self, rule: dict, item) -> bool:
        match = (rule or {}).get("match") or {}
        name = (getattr(item, "real_name", "") or getattr(item, "name", "") or "").strip()
        display = (getattr(item, "display_name", "") or name).strip()
        haystack = f"{name} {display}".lower()
        name_contains = str(match.get("name_contains") or "").strip().lower()
        if name_contains and name_contains not in haystack:
            return False
        glob = str(match.get("glob") or "").strip()
        if glob and not (fnmatch.fnmatch(name, glob) or fnmatch.fnmatch(display, glob)):
            return False
        regex = str(match.get("regex") or "").strip()
        if regex:
            try:
                if not (re.search(regex, name) or re.search(regex, display)):
                    return False
            except re.error:
                return False
        item_type = str(match.get("item_type") or "any").lower()
        if item_type in ("file", "files") and getattr(item, "is_folder", False):
            return False
        if item_type in ("folder", "dir", "directory") and not getattr(item, "is_folder", False):
            return False
        exts = [ext.strip().lstrip(".").lower() for ext in split_values(match.get("extensions"))]
        if exts:
            if getattr(item, "is_folder", False):
                return False
            current = str(getattr(item, "file_type", "") or "").lstrip(".").lower()
            if current not in exts:
                return False
        min_size = parse_size(match.get("min_size"))
        max_size = parse_size(match.get("max_size"))
        size = int(getattr(item, "size", 0) or 0)
        if min_size is not None and size < min_size:
            return False
        if max_size is not None and size > max_size:
            return False
        modified = getattr(item, "modified_time", None)
        after = parse_date(match.get("modified_after"))
        before = parse_date(match.get("modified_before"))
        if after and (not isinstance(modified, datetime) or modified < after):
            return False
        if before and (not isinstance(modified, datetime) or modified > before):
            return False
        tags = [tag.lower() for tag in split_values(match.get("tags"))]
        if tags:
            current_tags = [str(tag).lower() for tag in (getattr(item, "tags", []) or [])]
            if not all(tag in current_tags for tag in tags):
                return False
        bundle_type = str(match.get("bundle_type") or "").strip()
        if bundle_type and str(getattr(item, "bundle_type", "") or "") != bundle_type:
            return False
        shell_type = str(match.get("shell_type") or "").strip().lower()
        if shell_type and shell_type not in str(getattr(item, "shell_type_desc", "") or "").lower():
            return False
        return True

    def preview_to_operations(self, preview_rows: Iterable[dict]) -> list[dict]:
        operations = []
        for row in preview_rows or []:
            src = row.get("source") or ""
            dst = row.get("target") or ""
            if not src or not dst:
                continue
            operations.append(
                {
                    "source": src,
                    "target": dst,
                    "action": row.get("action") or "move",
                    "is_dir": bool(row.get("is_dir")),
                    "conflict_policy": row.get("conflict_policy") or "auto_rename",
                }
            )
        return operations
