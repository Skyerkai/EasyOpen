"""Resolve paths strictly under a vault root (no path traversal)."""
from __future__ import annotations

import os
from pathlib import Path


def resolve_under_vault(vault_root: Path, *relative_parts: str) -> Path | None:
    root = vault_root.resolve()
    if not root.is_dir():
        return None
    rel = Path(*relative_parts) if relative_parts else Path()
    if rel.is_absolute():
        return None
    candidate = (root / rel).resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        return None
    return candidate
