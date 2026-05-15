"""List Markdown files under vault for sidebar."""
from __future__ import annotations

import os
from pathlib import Path
from typing import List, Tuple

SKIP_DIR_NAMES = frozenset(
    {
        ".git",
        "__pycache__",
        ".venv",
        "venv",
        "node_modules",
        ".idea",
        ".vs",
        "dist",
        "build",
    }
)
def _max_files() -> int:
    try:
        n = int(os.environ.get("OPENLOCAL_MARKDOWN_VAULT_MAX_FILES", "2500"))
        return max(100, min(n, 10000))
    except ValueError:
        return 2500


def iter_markdown_files(vault_root: Path) -> List[Tuple[str, str]]:
    """
    Return list of (relative_posix_path, basename) sorted by path.
    Paths use forward slashes for stable JSON in the browser.
    """
    root = vault_root.resolve()
    out: List[Tuple[str, str]] = []
    for dirpath, dirnames, filenames in os.walk(root, topdown=True):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIR_NAMES and not d.startswith(".")]
        for name in filenames:
            ext = Path(name).suffix.lower()
            if ext not in (".md", ".markdown", ".mdown"):
                continue
            full = Path(dirpath) / name
            try:
                rel = full.relative_to(root).as_posix()
            except ValueError:
                continue
            out.append((rel, name))
            if len(out) >= _max_files():
                return sorted(out, key=lambda x: x[0].lower())
    return sorted(out, key=lambda x: x[0].lower())
