from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from models.resource_tab_state import clean_color


@dataclass
class TabGroupModel:
    group_id: str = ""
    name: str = ""
    color: str = ""
    collapsed: bool = False
    order: int = 0
    tab_ids: list[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, data: dict | None) -> "TabGroupModel":
        data = data or {}
        return cls(
            group_id=str(data.get("group_id") or ""),
            name=str(data.get("name") or ""),
            color=clean_color(data.get("color")),
            collapsed=bool(data.get("collapsed")),
            order=int(data.get("order") or 0),
            tab_ids=[str(v or "") for v in (data.get("tab_ids") or []) if str(v or "").strip()],
        )

    def to_dict(self) -> dict:
        return {
            "group_id": str(self.group_id or ""),
            "name": str(self.name or ""),
            "color": clean_color(self.color),
            "collapsed": bool(self.collapsed),
            "order": int(self.order),
            "tab_ids": [str(v or "") for v in self.tab_ids if str(v or "").strip()],
        }
