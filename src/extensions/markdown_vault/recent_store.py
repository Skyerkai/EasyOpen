"""Recent files for Markdown vault (JSON on disk, no Qt)."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import List

RECENT_FILENAME = "markdown_vault_recent.json"
RECENT_MAX = 30


def _appdata_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA") or str(Path.home())
    d = Path(base) / "OpenLocal" / "markdown_vault"
    d.mkdir(parents=True, exist_ok=True)
    return d


def recent_path() -> Path:
    return _appdata_dir() / RECENT_FILENAME


def read_recent() -> List[str]:
    p = recent_path()
    if not p.is_file():
        return []
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    if not isinstance(data, list):
        return []
    return [str(x) for x in data if isinstance(x, str)]


def push_recent(abs_path: str) -> None:
    p = Path(abs_path)
    try:
        key = str(p.resolve())
    except OSError:
        key = abs_path
    items = [x for x in read_recent() if x != key]
    items.insert(0, key)
    items = items[:RECENT_MAX]
    recent_path().write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
