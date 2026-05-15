"""Sidebar display labels: full path vs basename (disambiguate duplicate names)."""
from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import List, Tuple


def build_sidebar_rows(
    tree: List[Tuple[str, str]], basename_only: bool
) -> List[Tuple[str, str]]:
    """
    Input tree: list of (rel_posix, filename).
    Output: list of (rel_posix, label_for_ui).
    """
    if not basename_only:
        return [(rel, rel) for rel, _name in tree]
    names = [name for _rel, name in tree]
    counts = Counter(names)
    out: List[Tuple[str, str]] = []
    for rel, name in tree:
        if counts[name] <= 1:
            out.append((rel, name))
        else:
            parent = Path(rel).parent.as_posix()
            hint = parent if parent not in (".", "") else rel
            out.append((rel, f"{name} · {hint}"))
    return out
