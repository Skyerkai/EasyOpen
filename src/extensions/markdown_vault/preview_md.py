"""Markdown to HTML for preview (server-side), aligned with AcademicMarkdownEditor + MathJax."""
from __future__ import annotations

import json
import re
from importlib.util import find_spec
from pathlib import Path
from typing import List, Tuple

import markdown

from .preview_figures import add_image_captions
from .preview_images import embed_local_images
from .security import resolve_under_vault

_WIKI = re.compile(r"\[\[([^\]|#]+)(?:#([^\]]+))?\]\]")

_HAS_PYMDOWN = find_spec("pymdownx.superfences") is not None and find_spec("pymdownx.arithmatex") is not None


def _wikilink_replace(vault: Path, _current_rel: str, m: re.Match[str]) -> str:
    raw = m.group(1).strip()
    if not raw:
        return m.group(0)
    base = raw[:-3] if raw.lower().endswith(".md") else raw
    candidates = [
        f"{base}.md",
        f"{base}.markdown",
        raw if "/" in raw or "\\" in raw else f"{base}",
    ]
    for rel in candidates:
        rel_norm = rel.replace("\\", "/")
        p = resolve_under_vault(vault, rel_norm)
        if p and p.is_file():
            return f'<a href="#" class="wikilink" data-rel="{rel_norm}">{m.group(0)}</a>'
    return f'<span class="wikilink-missing" title="未找到">{m.group(0)}</span>'


def _md_extensions() -> Tuple[List[str], dict]:
    """
    Match extensions/markdown_editor/markdown_editor.py (AcademicMarkdownEditor):
    generic arithmatex + superfences; avoid script-based math (often stripped by WebView on innerHTML).
    """
    exts: List[str] = [
        "tables",
        "toc",
        "sane_lists",
        "attr_list",
        "md_in_html",
        "codehilite",
    ]
    configs: dict = {
        "codehilite": {
            "guess_lang": False,
            "linenums": False,
            "noclasses": False,
        }
    }
    if not _HAS_PYMDOWN:
        return ["fenced_code"] + exts, configs

    exts.extend(["pymdownx.superfences"])
    configs["pymdownx.superfences"] = {}

    if find_spec("pymdownx.highlight") is not None:
        exts.append("pymdownx.highlight")
        configs["pymdownx.highlight"] = {
            "anchor_linenums": True,
            "linenums": False,
            "auto_title": False,
        }

    exts.append("pymdownx.arithmatex")
    configs["pymdownx.arithmatex"] = {
        "generic": True,
        "preview": False,
    }
    return exts, configs


def render_markdown_html(vault: Path, _current_rel: str, source: str) -> str:
    exts, cfg = _md_extensions()
    md = markdown.markdown(
        source,
        extensions=exts,
        extension_configs=cfg,
        output_format="html5",
    )
    html = _WIKI.sub(lambda m: _wikilink_replace(vault, _current_rel, m), md)
    html = embed_local_images(html, vault, _current_rel)
    return add_image_captions(html)


def mathjax_config_script_tag() -> str:
    """Same MathJax options as AcademicMarkdownEditor._build_html_wrapper (JSON, WebView-safe)."""
    cfg = {
        "tex": {
            "inlineMath": [["$", "$"], [r"\(", r"\)"]],
            "displayMath": [["$$", "$$"], [r"\[", r"\]"]],
            "processEscapes": True,
            "processEnvironments": True,
            "tags": "ams",
        },
        "svg": {"fontCache": "global"},
        "options": {
            "processHtmlClass": "arithmatex|mathjax_process",
            "ignoreHtmlClass": "no-mathjax",
            "enableMenu": False,
            "enableEnrichment": False,
            "enableSpeech": False,
            "enableBraille": False,
            "skipHtmlTags": ["noscript", "style", "textarea", "pre", "code"],
            "menuOptions": {
                "settings": {
                    "enrich": False,
                    "speech": False,
                    "braille": False,
                    "collapsible": False,
                    "assistiveMml": False,
                }
            },
        },
    }
    payload = json.dumps(cfg, separators=(",", ":"))
    return f"<script>window.MathJax = {payload};</script>"
