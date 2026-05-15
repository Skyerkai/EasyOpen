"""Rewrite <img src=...> in preview HTML for local files (data URLs) so WebView can display them."""
from __future__ import annotations

import base64
from html import escape as html_escape
from html import unescape as html_unescape
import mimetypes
import re
from pathlib import Path
from typing import Optional
from urllib.parse import unquote, urlparse

_IMG = re.compile(r"<img([^>]*?)\bsrc=(['\"])(.*?)\2([^>]*?)>", re.IGNORECASE | re.DOTALL)
_MAX_EMBED = 2_500_000
_IMAGE_EXT = frozenset({".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".svg"})


def _resolve_image_path(vault: Path, current_rel: str, raw_src: str) -> Optional[Path]:
    s = html_unescape((raw_src or "").strip())
    if not s or s.startswith(("http://", "https://", "data:")):
        return None
    s = s.strip()
    if s.lower().startswith("file:"):
        try:
            parsed = urlparse(s)
            path_part = unquote(parsed.path or "")
            if len(path_part) >= 3 and path_part[0] == "/" and path_part[2] == ":":
                path_part = path_part.lstrip("/")
            p = Path(path_part).resolve()
        except OSError:
            return None
        return p if p.is_file() and p.suffix.lower() in _IMAGE_EXT else None
    # Windows absolute: C:\ or C:/
    if len(s) >= 3 and s[1] == ":" and s[2] in "/\\":
        try:
            p = Path(s).resolve()
        except OSError:
            return None
        return p if p.is_file() and p.suffix.lower() in _IMAGE_EXT else None
    # Relative to current markdown file directory
    rel_md = (current_rel or "").replace("\\", "/").strip()
    base = vault
    if rel_md:
        base = (vault / Path(rel_md)).parent
    try:
        cand = (base / unquote(s.replace("\\", "/"))).resolve()
    except OSError:
        return None
    if cand.is_file() and cand.suffix.lower() in _IMAGE_EXT:
        return cand
    return None


def _to_data_uri(path: Path) -> Optional[str]:
    try:
        size = path.stat().st_size
    except OSError:
        return None
    if size > _MAX_EMBED:
        return None
    try:
        data = path.read_bytes()
    except OSError:
        return None
    mime = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
    b64 = base64.b64encode(data).decode("ascii")
    return f"data:{mime};base64,{b64}"


def embed_local_images(page_html: str, vault: Path, current_rel: str) -> str:
    if not page_html or "img" not in page_html.lower():
        return page_html
    vault = vault.resolve()

    def repl(m: re.Match[str]) -> str:
        pre, q, src, post = m.group(1), m.group(2), m.group(3), m.group(4)
        path = _resolve_image_path(vault, current_rel, src)
        if not path:
            return m.group(0)
        data_uri = _to_data_uri(path)
        if data_uri:
            esc = html_escape(data_uri, quote=True)
            return f"<img{pre}src={q}{esc}{q}{post}>"
        try:
            uri = path.as_uri()
        except ValueError:
            return m.group(0)
        esc = html_escape(uri, quote=True)
        return f"<img{pre}src={q}{esc}{q}{post}>"

    return _IMG.sub(repl, page_html)
