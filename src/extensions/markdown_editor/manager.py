"""Launch the PyWry Markdown vault as a subprocess (Obsidian-style UI)."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import List, Optional, Tuple

from PySide6.QtWidgets import QMessageBox

from extensions.markdown_vault.vault_custom_css import user_css_file_path
from utils.runtime_paths import metadata_dir, user_data_dir


def _src_dir() -> Path:
    # extensions/markdown_editor/manager.py -> src
    return Path(__file__).resolve().parent.parent.parent


def _vault_python() -> str:
    return os.environ.get("OPENLOCAL_MARKDOWN_VAULT_PYTHON", sys.executable).strip() or sys.executable


def _normalize_dir(path: str) -> str:
    try:
        return os.path.normcase(os.path.abspath(os.path.normpath(path)))
    except OSError:
        return ""


def _dir_from_path(path: str) -> str:
    """Return absolute directory for a file or directory path, or empty if invalid."""
    p = (path or "").strip()
    if not p:
        return ""
    try:
        if os.path.isfile(p):
            return os.path.abspath(os.path.dirname(p))
        if os.path.isdir(p):
            return os.path.abspath(p)
    except OSError:
        return ""
    return ""


def _resolve_active_resource_dir(
    workspace_root: str, filepath: Optional[str], context_path: str
) -> str:
    """
    Prefer main-window selection / status (resource area); else file's parent; else workspace root.
    """
    ctx = _dir_from_path(context_path)
    if ctx:
        return ctx
    fp = (filepath or "").strip()
    if fp and os.path.isfile(fp):
        d = _dir_from_path(fp)
        if d:
            return d
    ws = _normalize_dir(workspace_root) if workspace_root and os.path.isdir(workspace_root) else ""
    return ws


def _pick_vault_for_context(
    workspace_root: str,
    filepath: Optional[str],
    context_path: str,
    favorite_paths: List[str],
) -> Tuple[str, bool, bool]:
    """
    Returns (vault_dir, sidebar_basenames_only, minimal_ui).

    - If the active resource directory lies under a favorite project folder: vault = that
      favorite root (longest match), basenames-only labels, sidebar on (full project .md tree).
    - Otherwise: vault = that active directory only, basenames-only, sidebar on (only .md under
      this folder; empty list if none). minimal_ui is always False so the file list is always shown.
    """
    vault_ws = _normalize_dir(workspace_root) if workspace_root and os.path.isdir(workspace_root) else ""
    if not vault_ws:
        return "", False, False

    favs: List[str] = []
    for p in favorite_paths or []:
        if not p or not isinstance(p, str):
            continue
        try:
            full = os.path.abspath(os.path.normpath(p))
        except OSError:
            continue
        if os.path.isdir(full):
            favs.append(full)

    active = _resolve_active_resource_dir(workspace_root, filepath, context_path)
    if not active:
        return os.path.abspath(os.path.normpath(workspace_root)), True, False

    act_n = _normalize_dir(active)
    best: Optional[str] = None
    best_len = -1
    for fav in favs:
        fav_n = _normalize_dir(fav)
        if not fav_n:
            continue
        if act_n == fav_n or act_n.startswith(fav_n + os.sep):
            if len(fav_n) > best_len:
                best = fav
                best_len = len(fav_n)
    if best:
        return os.path.abspath(best), True, False
    return active, True, False


def _build_cmd(
    vault: str,
    filepath: Optional[str],
    metadata_json: str,
    sidebar_basenames_only: bool,
    minimal_ui: bool,
    custom_css_file: str,
) -> List[str]:
    exe = _vault_python()
    cmd = [
        exe,
        "-m",
        "extensions.markdown_vault",
        "--vault",
        vault,
    ]
    if filepath:
        cmd.extend(["--file", filepath])
    if metadata_json.strip():
        cmd.extend(["--metadata-json", metadata_json])
    if sidebar_basenames_only:
        cmd.append("--sidebar-basenames-only")
    if minimal_ui:
        cmd.append("--minimal-ui")
    if (custom_css_file or "").strip():
        cmd.extend(["--custom-css-file", custom_css_file.strip()])
    return cmd


class MarkdownEditorPluginManager:
    """Starts the PyWry markdown vault process; does not hold Qt editor windows."""

    def __init__(self, parent_window) -> None:
        self._parent = parent_window

    def open_file(self, filepath: Optional[str] = None) -> None:
        w = self._parent
        vault = ""
        if hasattr(w, "_root_path") and w._root_path and os.path.isdir(w._root_path):
            vault = os.path.abspath(w._root_path)
        if not vault:
            QMessageBox.warning(
                w,
                "Markdown 库",
                "未设置有效的工作区根目录，无法打开 Markdown 库。\n请先在侧栏或设置中选择工作区。",
            )
            return

        favs: List[str] = []
        if hasattr(w, "config_manager") and w.config_manager:
            favs = list(w.config_manager.get("favorite_project_paths", []) or [])

        context_path = ""
        if hasattr(w, "_get_selected_path"):
            try:
                context_path = w._get_selected_path() or ""
            except Exception:
                context_path = ""
        if not (context_path or "").strip():
            if hasattr(w, "status_bar") and w.status_bar:
                try:
                    context_path = w.status_bar.get_path() or ""
                except Exception:
                    context_path = ""

        vault_resolved, basenames, minimal_ui = _pick_vault_for_context(vault, filepath, context_path, favs)

        path_arg: Optional[str] = None
        if filepath and os.path.isfile(filepath):
            ext = Path(filepath).suffix.lower()
            if ext in (".md", ".markdown", ".mdown"):
                path_arg = os.path.abspath(filepath)

        meta_json = ""
        if hasattr(w, "config_manager") and w.config_manager:
            try:
                meta_json = os.path.join(w.config_manager.config_dir, "metadata", "resource_metadata.json")
            except Exception:
                meta_json = ""
        if not (meta_json and os.path.isfile(meta_json)):
            alt = str(metadata_dir() / "resource_metadata.json")
            meta_json = alt if os.path.isfile(alt) else ""

        css_path = str(user_css_file_path(user_data_dir()))
        cmd = _build_cmd(vault_resolved, path_arg, meta_json, basenames, minimal_ui, css_path)
        cwd = str(_src_dir())
        try:
            subprocess.Popen(
                cmd,
                cwd=cwd,
                env=os.environ.copy(),
                close_fds=os.name != "nt",
            )
        except OSError as exc:
            QMessageBox.warning(
                w,
                "Markdown 库",
                f"无法启动 Markdown 库进程：\n{exc}\n\n命令：\n{' '.join(cmd)}",
            )
