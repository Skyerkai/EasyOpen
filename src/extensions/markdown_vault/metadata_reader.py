"""Read resource_metadata.json for tags/properties (read-only, sync with main app)."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


def _norm(p: str) -> str:
    try:
        return os.path.normcase(os.path.abspath(os.path.normpath(p)))
    except OSError:
        return ""


def _load_full(metadata_json: Path) -> Optional[Tuple[Dict[str, Any], Dict[str, Any], Dict[str, Any]]]:
    if not metadata_json.is_file():
        return None
    try:
        data = json.loads(metadata_json.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    records = data.get("records") or {}
    if not isinstance(records, dict):
        records = {}
    path_index = data.get("path_index") or {}
    if not isinstance(path_index, dict):
        path_index = {}
    tag_registry = data.get("tag_registry") or {}
    if not isinstance(tag_registry, dict):
        tag_registry = {}
    return records, path_index, tag_registry


def _match_record_from_full(full: Tuple[Dict[str, Any], Dict[str, Any], Dict[str, Any]], abs_path: str) -> Optional[Dict[str, Any]]:
    records, path_index, _tag = full
    target = _norm(abs_path)
    if not target:
        return None

    for raw_path, oid in path_index.items():
        if not isinstance(oid, str):
            continue
        if _norm(str(raw_path)) == target:
            rec = records.get(oid)
            if isinstance(rec, dict):
                return rec

    for rec in records.values():
        if not isinstance(rec, dict):
            continue
        rp = rec.get("real_path") or ""
        if _norm(str(rp)) == target:
            return rec

    try:
        p = Path(abs_path)
        if p.exists():
            target_resolved = _norm(str(p.resolve()))
            if target_resolved != target:
                for rec in records.values():
                    if not isinstance(rec, dict):
                        continue
                    rp = rec.get("real_path") or ""
                    if _norm(str(rp)) == target_resolved:
                        return rec
    except OSError:
        pass

    return None


def read_record_for_path(metadata_json: Path, abs_path: str) -> Optional[Dict[str, Any]]:
    full = _load_full(metadata_json)
    if not full:
        return None
    return _match_record_from_full(full, abs_path)


def read_record_and_tag_registry(metadata_json: Path, abs_path: str) -> Tuple[Optional[Dict[str, Any]], Dict[str, Any]]:
    """Single JSON read for record + tag_registry (startup path)."""
    full = _load_full(metadata_json)
    if not full:
        return None, {}
    _r, _p, tag_registry = full
    return _match_record_from_full(full, abs_path), tag_registry


def read_tag_registry(metadata_json: Path) -> Dict[str, Any]:
    full = _load_full(metadata_json)
    if not full:
        return {}
    return full[2]


def format_properties_html(rec: Optional[Dict[str, Any]], tag_registry: Optional[Dict[str, Any]] = None) -> str:
    tag_registry = tag_registry or {}
    if not rec:
        return "<p class='props-empty'>无主程序元数据（请在主界面为该资源添加标签；若已添加，请点「刷新属性」）</p>"
    tags: List[str] = list(rec.get("tags") or [])
    primary = (rec.get("primary_tag") or "").strip()
    display = (rec.get("display_name") or "").strip()
    btype = (rec.get("bundle_type") or "").strip()
    parts: List[str] = []
    if display:
        parts.append(f"<div class='prop-row'><span class='k'>显示名</span><span class='v'>{_esc(display)}</span></div>")
    if primary:
        parts.append(f"<div class='prop-row'><span class='k'>主标签</span><span class='v'>{_esc(primary)}</span></div>")
    if tags:
        chips = []
        for t in tags:
            reg = tag_registry.get(t)
            reg = reg if isinstance(reg, dict) else {}
            color = (reg.get("color") or "").strip() if isinstance(reg.get("color"), str) else ""
            st = ""
            if color:
                c = _esc(color)
                st = f" style=\"background:{_rgba_from_hex(c)};border-left:3px solid {c};\""
            chips.append(f"<span class='tag'{st}>{_esc(t)}</span>")
        parts.append(f"<div class='prop-row'><span class='k'>标签（主界面）</span><div class='tags'>{''.join(chips)}</div></div>")
    if btype:
        parts.append(f"<div class='prop-row'><span class='k'>结构化包</span><span class='v'>{_esc(btype)}</span></div>")
    if not parts:
        return "<p class='props-empty'>暂无标签等属性（可在主界面侧栏为该文件设置标签）</p>"
    return "".join(parts)


def _rgba_from_hex(hex_color: str) -> str:
    h = hex_color.lstrip("#")
    if len(h) == 6:
        try:
            r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
            return f"rgba({r},{g},{b},0.15)"
        except ValueError:
            pass
    return "rgba(59,130,246,0.15)"


def _esc(s: str) -> str:
    return (
        (s or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )
