"""PyWry Markdown vault application entry."""
from __future__ import annotations

import argparse
import html
import json
import logging
import os
import sys
import webbrowser
from pathlib import Path
from typing import Any, Dict, Optional

from pywry import PyWry
from pywry.models import ThemeMode
from pywry.toolbar import Button, Toolbar

from .metadata_reader import (
    format_properties_html,
    read_record_and_tag_registry,
    read_record_for_path,
    read_tag_registry,
)
from .outline import outline_html
from .preview_md import render_markdown_html
from .scan import iter_markdown_files
from .security import resolve_under_vault
from .tree_labels import build_sidebar_rows
from .ui_shell import build_html
from .vault_custom_css import (
    DEFAULT_USER_CSS_SNIPPET,
    STYLE_REFERENCE_ZH,
    read_user_css,
    user_css_file_path,
    write_user_css,
)

_LOG = logging.getLogger(__name__)

# HTTPS CDN default: avoids file:// script blocking; embedding ~1.8MB tex-svg.js in HTML freezes/black-screens WebView2.
_DEFAULT_MATHJAX_CDN = "https://cdn.jsdelivr.net/npm/mathjax@3.2.2/es5/tex-svg.js"


def _default_user_data_root() -> Path:
    """Resolve user data root for `preview_user.css` when `--custom-css-file` is omitted."""
    try:
        from utils.runtime_paths import user_data_dir

        return user_data_dir()
    except Exception:
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
        if base:
            return Path(base) / "OpenLM"
        return Path.home() / "OpenLM"


def _read_note_text(path: Path) -> str:
    for enc in ("utf-8", "utf-8-sig", "gbk"):
        try:
            return path.read_text(encoding=enc)
        except UnicodeDecodeError:
            continue
    return path.read_text(encoding="utf-8", errors="replace")


def _write_note_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _read_mathjax_bundle_text() -> str:
    """Optional ~1.8MB inline bundle; only when OPENLOCAL_MARKDOWN_MATHJAX_EMBED=1 (can break WebView)."""
    here = Path(__file__).resolve().parent
    mj = here.parent / "markdown_editor" / "assets" / "mathjax" / "tex-svg.js"
    if not mj.is_file():
        return ""
    try:
        return mj.read_text(encoding="utf-8")
    except OSError as exc:
        _LOG.warning("MathJax bundle not readable: %s", exc)
        return ""


def _resolve_mathjax_for_page() -> tuple[str, str]:
    """
    Returns (cdn_url, inline_js).
    Default: HTTPS CDN only (fast, small HTML). Inline only if OPENLOCAL_MARKDOWN_MATHJAX_EMBED is truthy.
    Override CDN: OPENLOCAL_MATHJAX_URL.
    """
    embed = os.environ.get("OPENLOCAL_MARKDOWN_MATHJAX_EMBED", "").strip().lower() in ("1", "true", "yes")
    if embed:
        return "", _read_mathjax_bundle_text()
    url = (os.environ.get("OPENLOCAL_MATHJAX_URL") or "").strip() or _DEFAULT_MATHJAX_CDN
    return url, ""


def _emit_right_rail(handle: Any, metadata_json: Optional[Path], vault: Path, rel_path: Optional[str], md_source: str) -> None:
    outline = outline_html(md_source)
    abs_cur = ""
    rp = (rel_path or "").strip().replace("\\", "/")
    if rp:
        p = resolve_under_vault(vault, rp)
        if p and p.is_file():
            abs_cur = str(p.resolve())
    rec = read_record_for_path(metadata_json, abs_cur) if metadata_json else None
    tag_reg = read_tag_registry(metadata_json) if metadata_json else {}
    props = format_properties_html(rec, tag_reg)
    pj = json.dumps(props, ensure_ascii=False)
    oj = json.dumps(outline, ensure_ascii=False)
    handle.eval_js(f"window.__vaultSetRightRail({pj}, {oj});")


def run_app(
    vault: Path,
    initial_file: Optional[Path],
    theme: str,
    *,
    metadata_json: Optional[Path] = None,
    sidebar_basenames_only: bool = False,
    minimal_ui: bool = False,
    custom_css_path: Optional[Path] = None,
) -> int:
    vault = vault.resolve()
    if not vault.is_dir():
        print("Vault is not a directory:", vault, file=sys.stderr)
        return 2

    initial_rel: Optional[str] = None
    initial_text = ""
    if initial_file and initial_file.is_file():
        try:
            initial_resolved = initial_file.resolve()
            initial_rel = str(initial_resolved.relative_to(vault).as_posix())
        except ValueError:
            initial_rel = None
        if initial_rel:
            p = resolve_under_vault(vault, initial_rel)
            if p and p.is_file():
                initial_text = _read_note_text(p)

    if minimal_ui and initial_rel:
        name = Path(initial_rel).name
        tree = [(initial_rel, name)]
    else:
        tree = iter_markdown_files(vault)
    rows = build_sidebar_rows(tree, sidebar_basenames_only)
    mj_url, mj_inline = _resolve_mathjax_for_page()
    ui_theme = "light" if theme == "light" else "dark"
    abs_initial = ""
    if initial_rel:
        ip = resolve_under_vault(vault, initial_rel)
        if ip and ip.is_file():
            abs_initial = str(ip.resolve())
    rec0, tag0 = None, {}
    if metadata_json and abs_initial:
        rec0, tag0 = read_record_and_tag_registry(metadata_json, abs_initial)
    elif metadata_json:
        tag0 = read_tag_registry(metadata_json)
    props0 = format_properties_html(rec0, tag0)
    outline0 = outline_html(initial_text)
    css_file = (custom_css_path or user_css_file_path(_default_user_data_root())).resolve()
    initial_css = read_user_css(css_file)
    default_css_template = STYLE_REFERENCE_ZH + DEFAULT_USER_CSS_SNIPPET
    default_css_js = json.dumps(default_css_template, ensure_ascii=False)
    html_page = build_html(
        vault,
        rows,
        initial_rel,
        initial_text,
        initial_props_html=props0,
        initial_outline_html=outline0,
        initial_ui_theme=ui_theme,
        mathjax_src_url=mj_url,
        mathjax_inline_js=mj_inline,
        minimal_ui=minimal_ui,
        initial_user_css=initial_css,
        style_help_escaped=html.escape(STYLE_REFERENCE_ZH, quote=True),
        default_user_css_js_literal=default_css_js,
    )

    app = PyWry()
    app.theme = ThemeMode.LIGHT if theme == "light" else ThemeMode.DARK

    state: Dict[str, Any] = {
        "handle": None,
        "app": app,
        "ui_theme": ui_theme,
        "custom_css_path": css_file,
    }

    toolbar = Toolbar(
        position="top",
        items=[
            Button(label="保存", event="vault:request-save"),
            Button(label="明暗", event="vault:toggle-theme"),
            Button(label="分栏", event="vault:view-split"),
            Button(label="编辑", event="vault:view-edit"),
            Button(label="预览", event="vault:view-preview"),
            Button(label="刷新属性", event="vault:refresh-meta"),
            Button(label="预览样式", event="vault:toggle-css-dock"),
            Button(label="关闭窗口", event="vault:close"),
        ],
    )

    def _emit_preview(rel_path: Optional[str], source: str) -> None:
        h = state.get("handle")
        if not h:
            return
        rel_key = (rel_path or "").strip().replace("\\", "/") or ""
        try:
            body = render_markdown_html(vault, rel_key, source)
            wrapped = f'<div class="mathjax_process md-preview">{body}</div>'
            h.emit("pywry:set-content", {"id": "preview", "html": wrapped})
            h.eval_js("window.__vaultTypeset && window.__vaultTypeset(true);")
            _emit_right_rail(h, metadata_json, vault, rel_key or None, source)
        except Exception as exc:  # pragma: no cover
            _LOG.exception("preview failed")
            h.emit("pywry:set-content", {"id": "preview", "html": f"<pre>预览错误: {exc}</pre>"})

    def on_preview(data: dict, _et: str, _lb: str) -> None:
        if not isinstance(data, dict):
            return
        rel = data.get("relPath")
        text = data.get("text") or ""
        if not isinstance(text, str):
            text = ""
        _emit_preview(rel if isinstance(rel, str) else None, text)

    def on_save_payload(data: dict, _et: str, _lb: str) -> None:
        if not isinstance(data, dict):
            return
        rel = data.get("relPath")
        text = data.get("text")
        h = state.get("handle")
        if not h:
            return
        if not rel or not isinstance(text, str):
            h.emit("pywry:alert", {"message": "没有打开的笔记可保存", "type": "info"})
            return
        path = resolve_under_vault(vault, str(rel).replace("\\", "/"))
        if not path:
            h.emit("pywry:alert", {"message": "非法路径", "type": "error"})
            return
        try:
            _write_note_text(path, text)
            h.eval_js(
                """
                (function(){
                  const t = window.__TABS && window.__TABS[window.__activeTab];
                  if (t) { t.dirty = false; }
                  if (typeof renderTabs === 'function') renderTabs();
                })();
                """
            )
            h.emit(
                "pywry:alert",
                {"message": f"已保存: {path.name}", "type": "info", "duration": 2000},
            )
            _emit_right_rail(h, metadata_json, vault, str(rel).replace("\\", "/"), text)
        except OSError as exc:
            h.emit("pywry:alert", {"message": f"保存失败: {exc}", "type": "error"})

    def on_request_save(_data: dict, _et: str, _lb: str) -> None:
        h = state.get("handle")
        if not h:
            return
        h.eval_js(
            """
            (function(){
              const t = window.__TABS && window.__TABS[window.__activeTab];
              if (!t) {
                window.pywry.emit('vault:save', { relPath: '', text: '' });
                return;
              }
              t.text = document.getElementById('editor').value;
              window.pywry.emit('vault:save', { relPath: t.rel, text: t.text });
            })();
            """
        )

    def on_load(data: dict, _et: str, _lb: str) -> None:
        if not isinstance(data, dict):
            return
        rel = data.get("relPath")
        if not rel:
            return
        path = resolve_under_vault(vault, str(rel).replace("\\", "/"))
        h = state.get("handle")
        if not path or not path.is_file() or not h:
            if h:
                h.emit("pywry:alert", {"message": f"无法打开: {rel}", "type": "error"})
            return
        text = _read_note_text(path)
        rel_json = json.dumps(str(rel).replace("\\", "/"), ensure_ascii=False)
        text_json = json.dumps(text, ensure_ascii=False)
        h.eval_js(f"window.__vaultApplyLoad({rel_json}, {text_json});")
        _emit_right_rail(h, metadata_json, vault, str(rel).replace("\\", "/"), text)

    def on_close(_data: dict, _et: str, _lb: str) -> None:
        h = state.get("handle")
        if h:
            h.close()

    def on_toggle_theme(_data: dict, _et: str, _lb: str) -> None:
        h = state.get("handle")
        app_obj = state.get("app")
        if not h or not app_obj:
            return
        cur = state.get("ui_theme") or "dark"
        nxt = "light" if cur == "dark" else "dark"
        state["ui_theme"] = nxt
        app_obj.theme = ThemeMode.LIGHT if nxt == "light" else ThemeMode.DARK
        tj = json.dumps(nxt, ensure_ascii=False)
        h.eval_js(f"window.__vaultSetUiTheme({tj});")

    def on_refresh_meta(_data: dict, _et: str, _lb: str) -> None:
        h = state.get("handle")
        if not h:
            return
        h.eval_js(
            """
            (function(){
              const t = window.__TABS && window.__TABS[window.__activeTab];
              if (!t || !window.pywry || !window.pywry.emit) return;
              window.pywry.emit('vault:preview', { relPath: t.rel, text: document.getElementById('editor').value });
            })();
            """
        )

    def _emit_view_mode(mode: str) -> None:
        h = state.get("handle")
        if h:
            m = json.dumps(mode, ensure_ascii=False)
            h.eval_js(f"window.__vaultSetViewMode && window.__vaultSetViewMode({m});")

    def on_view_split(_d: dict, _e: str, _l: str) -> None:
        _emit_view_mode("split")

    def on_view_edit(_d: dict, _e: str, _l: str) -> None:
        _emit_view_mode("edit")

    def on_view_preview(_d: dict, _e: str, _l: str) -> None:
        _emit_view_mode("preview")

    def on_toggle_css_dock(_d: dict, _e: str, _l: str) -> None:
        h = state.get("handle")
        if h:
            h.eval_js("window.__vaultToggleCssDock && window.__vaultToggleCssDock();")

    def on_save_custom_css(data: dict, _et: str, _lb: str) -> None:
        h = state.get("handle")
        if not h or not isinstance(data, dict):
            return
        css = data.get("css")
        if not isinstance(css, str):
            return
        path = state.get("custom_css_path")
        if not path:
            return
        try:
            write_user_css(path, css)
        except OSError as exc:
            h.emit("pywry:alert", {"message": f"保存样式失败: {exc}", "type": "error"})
            return
        cj = json.dumps(css, ensure_ascii=False)
        h.eval_js(f"window.__vaultSetUserCssLayer({cj});")
        h.emit(
            "pywry:alert",
            {"message": "预览样式已保存到用户数据目录", "type": "info", "duration": 2000},
        )

    def on_open_external(data: dict, _et: str, _lb: str) -> None:
        if not isinstance(data, dict):
            return
        url = (data.get("url") or "").strip()
        if not url.startswith(("http://", "https://", "mailto:")):
            return
        try:
            webbrowser.open(url)
        except Exception as exc:  # pragma: no cover
            _LOG.warning("open browser failed: %s", exc)

    callbacks = {
        "vault:preview": on_preview,
        "vault:load": on_load,
        "vault:save": on_save_payload,
        "vault:request-save": on_request_save,
        "vault:close": on_close,
        "vault:toggle-theme": on_toggle_theme,
        "vault:refresh-meta": on_refresh_meta,
        "vault:view-split": on_view_split,
        "vault:view-edit": on_view_edit,
        "vault:view-preview": on_view_preview,
        "vault:toggle-css-dock": on_toggle_css_dock,
        "vault:save-custom-css": on_save_custom_css,
        "vault:open-external": on_open_external,
    }

    handle = app.show(
        html_page,
        title=f"Markdown 库 — {vault.name}",
        width=1360,
        height=820,
        toolbars=[toolbar],
        callbacks=callbacks,
    )
    state["handle"] = handle

    app.block()
    return 0


def parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="OpenLocal Markdown vault (PyWry)")
    p.add_argument("--vault", required=True, help="Vault root directory")
    p.add_argument("--file", default="", help="Optional initial .md file (absolute path)")
    p.add_argument("--theme", choices=("dark", "light"), default="dark")
    p.add_argument("--metadata-json", default="", help="resource_metadata.json (sync tags with main app)")
    p.add_argument(
        "--sidebar-basenames-only",
        action="store_true",
        help="Show only file names in sidebar (vault should be project folder)",
    )
    p.add_argument(
        "--minimal-ui",
        action="store_true",
        help="Hide library sidebar (opened file not under a favorite project folder)",
    )
    p.add_argument(
        "--custom-css-file",
        default="",
        help="User-saved preview CSS path (default: under OpenLM user data / markdown_vault/)",
    )
    return p.parse_args(argv)


def main(argv: Optional[list[str]] = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    args = parse_args(argv)
    vault = Path(args.vault)
    initial = Path(args.file) if args.file.strip() else None
    meta = Path(args.metadata_json) if (args.metadata_json or "").strip() else None
    basenames = bool(args.sidebar_basenames_only)
    minimal = bool(args.minimal_ui)
    css_arg = (args.custom_css_file or "").strip()
    custom_css = Path(css_arg) if css_arg else None
    return run_app(
        vault,
        initial,
        args.theme,
        metadata_json=meta,
        sidebar_basenames_only=basenames,
        minimal_ui=minimal,
        custom_css_path=custom_css,
    )
