"""Markdown heading outline (for right panel)."""
from __future__ import annotations

import html
import re
from typing import List, Tuple

_HEAD = re.compile(r"^(#{1,6})\s+(.+?)\s*$", re.MULTILINE)


def outline_entries(md: str) -> List[Tuple[int, str, int]]:
    """Return (level, title, start_line_index 0-based) for each ATX heading."""
    lines = md.splitlines()
    joined = "\n".join(lines)
    entries: List[Tuple[int, str, int]] = []
    for m in _HEAD.finditer(joined):
        line_no = joined[: m.start()].count("\n")
        level = len(m.group(1))
        title = m.group(2).strip()
        entries.append((level, title, line_no))
    return entries


def outline_html(md: str) -> str:
    entries = outline_entries(md)
    if not entries:
        return "<p class='outline-empty'>无标题大纲</p>"
    parts = ["<ul class='outline-list'>"]
    for level, title, line_no in entries:
        t = html.escape(title, quote=True)
        parts.append(
            f'<li class="ol-l{level}"><a href="#" data-line="{line_no}" class="outline-jump">{t}</a></li>'
        )
    parts.append("</ul>")
    return "".join(parts)
