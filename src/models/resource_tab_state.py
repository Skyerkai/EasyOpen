from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


def clean_color(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    if not text.startswith("#"):
        return ""
    if len(text) not in (4, 7, 9):
        return ""
    hexdigits = text[1:]
    if not all(ch in "0123456789abcdefABCDEF" for ch in hexdigits):
        return ""
    return "#" + hexdigits.lower()


def normalize_filter_config(value: Any, fallback_text: str = "") -> dict:
    config = dict(value) if isinstance(value, dict) else {}
    if fallback_text and not str(config.get("name") or "").strip():
        config["name"] = str(fallback_text or "").strip()
    keys = (
        "name",
        "type",
        "extension",
        "show_hidden",
        "case_sensitive",
        "tags",
        "bundle_type",
        "sort_mode",
        "sort_order",
        "size",
        "modified",
        "created",
        "shell_type",
    )
    normalized = {}
    for key in keys:
        if key in ("show_hidden", "case_sensitive"):
            normalized[key] = bool(config.get(key, False))
        else:
            normalized[key] = str(config.get(key) or "").strip()
    normalized["type"] = normalized["type"] or "all"
    normalized["sort_mode"] = normalized["sort_mode"] or "name"
    normalized["sort_order"] = normalized["sort_order"] or "asc"
    return normalized


@dataclass
class TabColorStyle:
    background: str = ""
    foreground: str = ""

    @classmethod
    def from_dict(cls, data: dict | None) -> "TabColorStyle":
        data = data or {}
        return cls(
            background=clean_color(data.get("tab_bg_color") or data.get("background")),
            foreground=clean_color(data.get("tab_fg_color") or data.get("foreground")),
        )

    def to_settings(self) -> dict:
        return {
            "tab_bg_color": clean_color(self.background),
            "tab_fg_color": clean_color(self.foreground),
        }


@dataclass
class ResourceTabState:
    path: str = ""
    view_mode: str = "detail"
    filter_text: str = ""
    filter_config: dict = field(default_factory=dict)
    pinned: bool = False
    sort_state: dict = field(default_factory=lambda: {"column": 0, "order": "asc"})
    group_state: dict = field(default_factory=lambda: {"key": "", "order": "asc", "collapsed": []})
    column_preset_id: str = "general"
    column_overrides: dict = field(default_factory=dict)
    tab_bg_color: str = ""
    tab_fg_color: str = ""
    group_id: str = ""
    group_name: str = ""
    group_bg_color: str = ""
    group_fg_color: str = ""
    group_header_pinned: bool = False

    @classmethod
    def from_parts(cls, path: str, settings: dict | None) -> "ResourceTabState":
        settings = settings or {}
        colors = TabColorStyle.from_dict(settings)
        filter_text = str(settings.get("filter_text") or "")
        filter_config = normalize_filter_config(settings.get("filter_config"), filter_text)
        return cls(
            path=str(path or ""),
            view_mode=str(settings.get("view_mode") or "detail"),
            filter_text=str(filter_config.get("name") or filter_text or ""),
            filter_config=filter_config,
            pinned=bool(settings.get("pinned")),
            sort_state=dict(settings.get("sort_state") or {"column": 0, "order": "asc"}),
            group_state=dict(settings.get("group_state") or {"key": "", "order": "asc", "collapsed": []}),
            column_preset_id=str(settings.get("column_preset_id") or "general"),
            column_overrides=dict(settings.get("column_overrides") or {}),
            tab_bg_color=colors.background,
            tab_fg_color=colors.foreground,
            group_id=str(settings.get("group_id") or ""),
            group_name=str(settings.get("group_name") or ""),
            group_bg_color=clean_color(settings.get("group_bg_color")),
            group_fg_color=clean_color(settings.get("group_fg_color")),
            group_header_pinned=bool(settings.get("group_header_pinned")),
        )

    @classmethod
    def from_dict(cls, data: dict | None) -> "ResourceTabState":
        data = data or {}
        settings = dict(data)
        return cls.from_parts(str(data.get("path") or ""), settings)

    def to_settings(self) -> dict:
        filter_config = normalize_filter_config(self.filter_config, self.filter_text)
        return {
            "view_mode": self.view_mode or "detail",
            "filter_text": str(filter_config.get("name") or self.filter_text or ""),
            "filter_config": filter_config,
            "pinned": bool(self.pinned),
            "sort_state": dict(self.sort_state or {"column": 0, "order": "asc"}),
            "group_state": dict(self.group_state or {"key": "", "order": "asc", "collapsed": []}),
            "column_preset_id": str(self.column_preset_id or "general"),
            "column_overrides": dict(self.column_overrides or {}),
            "tab_bg_color": clean_color(self.tab_bg_color),
            "tab_fg_color": clean_color(self.tab_fg_color),
            "group_id": str(self.group_id or ""),
            "group_name": str(self.group_name or ""),
            "group_bg_color": clean_color(self.group_bg_color),
            "group_fg_color": clean_color(self.group_fg_color),
            "group_header_pinned": bool(self.group_header_pinned),
        }

    def to_dict(self) -> dict:
        return {"path": self.path or "", **self.to_settings()}


@dataclass
class ResourceTabDragPayload:
    schema_version: int
    source_pane_id: str
    source_tab_index: int
    tab_state: ResourceTabState
    can_move: bool = True

    def to_dict(self) -> dict:
        return {
            "schema_version": int(self.schema_version),
            "source_pane_id": str(self.source_pane_id or ""),
            "source_tab_index": int(self.source_tab_index),
            "can_move": bool(self.can_move),
            "tab_state": self.tab_state.to_dict(),
        }

    @classmethod
    def from_dict(cls, data: dict | None) -> "ResourceTabDragPayload | None":
        if not isinstance(data, dict):
            return None
        tab_state = ResourceTabState.from_dict(data.get("tab_state") or {})
        if not tab_state.path:
            return None
        return cls(
            schema_version=int(data.get("schema_version") or 1),
            source_pane_id=str(data.get("source_pane_id") or ""),
            source_tab_index=int(data.get("source_tab_index") or 0),
            can_move=bool(data.get("can_move", True)),
            tab_state=tab_state,
        )
