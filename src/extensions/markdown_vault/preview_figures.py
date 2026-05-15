"""Turn Markdown image alt text (![caption](url)) into visible captions under images in preview HTML."""
from __future__ import annotations

import html as html_module
import re

_FIG_OPEN = '<figure class="md-figure">'
_PARA_SOLO_IMG = re.compile(
    r"<p>\s*(<img\b[^>]+>)\s*</p>",
    re.IGNORECASE | re.DOTALL,
)
_IMG_TAG = re.compile(r"<img\b[^>]+>", re.IGNORECASE | re.DOTALL)
_ALT_ATTR = re.compile(r'\balt\s*=\s*(["\'])(.*?)\1', re.IGNORECASE | re.DOTALL)


def _alt_from_img_tag(img_tag: str) -> str:
    m = _ALT_ATTR.search(img_tag)
    if not m:
        return ""
    return html_module.unescape(m.group(2)).strip()


def _inside_open_md_figure(html: str, pos: int) -> bool:
    before = html[:pos]
    i = before.rfind(_FIG_OPEN)
    if i < 0:
        return False
    inner = before[i + len(_FIG_OPEN) :]
    return "</figure>" not in inner


def add_image_captions(page_html: str) -> str:
    if not page_html or "<img" not in page_html.lower():
        return page_html

    def para_repl(m: re.Match[str]) -> str:
        img = m.group(1)
        cap = _alt_from_img_tag(img)
        if not cap:
            return m.group(0)
        esc = html_module.escape(cap, quote=True)
        return f"{_FIG_OPEN}{img}<figcaption class=\"md-figcaption\">{esc}</figcaption></figure>"

    s = _PARA_SOLO_IMG.sub(para_repl, page_html)

    for m in list(_IMG_TAG.finditer(s))[::-1]:
        start, end = m.span()
        if _inside_open_md_figure(s, start):
            continue
        img = m.group(0)
        cap = _alt_from_img_tag(img)
        if not cap:
            continue
        esc = html_module.escape(cap, quote=True)
        wrapped = f"{_FIG_OPEN}{img}<figcaption class=\"md-figcaption\">{esc}</figcaption></figure>"
        s = s[:start] + wrapped + s[end:]
    return s
