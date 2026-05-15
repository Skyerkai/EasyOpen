"""User-saved custom CSS for Markdown vault preview + built-in style reference text."""
from __future__ import annotations

from pathlib import Path

STYLE_REFERENCE_ZH = """/* ========== 内置预览样式说明（可对照修改下方「自定义」区域）==========
 * 选择器作用范围均在 .preview-pane .md-preview 内（或 .mathjax_process）。
 *
 * 1) 页面与正文
 *    .preview-pane — 预览外层容器（背景色由主题变量 --preview-bg / --preview-fg 控制）
 *    .md-preview p — 段落间距
 *
 * 2) 标题
 *    .md-preview h1, h2, h3 — 标题层级与上外边距
 *
 * 3) 代码
 *    .md-preview pre / .codehilite — 代码块背景（--preview-code-bg）
 *    .md-preview code — 行内代码字体
 *
 * 4) 链接与维基链接
 *    .md-preview a — 普通链接颜色
 *    .wikilink / .wikilink-missing — 内部 [[链接]] 样式
 *
 * 5) 表格
 *    .md-preview table, th, td — 表格边框与内边距
 *
 * 5b) 图片标题（![说明](url)）
 *    .md-preview figure.md-figure — 图与标题块
 *    .md-preview figcaption.md-figcaption — 显示在图下方的说明文字
 *
 * 6) 数学公式
 *    .md-preview .arithmatex — MathJax 行内/块容器（建议保留 overflow-x:auto）
 *
 * 7) 主题变量（明暗切换会改变）
 *    在 body[data-ui-theme="light"] 下，同一选择器可覆盖亮色下的颜色。
 * ==================================================================== */


"""

DEFAULT_USER_CSS_SNIPPET = """/* 在此编写自定义 CSS，将追加到内置样式之后生效。保存后写入用户数据目录。 */

.md-preview img {
  max-width: 100%;
  height: auto;
}
"""


def user_css_file_path(base_dir: Path) -> Path:
    d = base_dir / "markdown_vault"
    return d / "preview_user.css"


def read_user_css(path: Path) -> str:
    if not path.is_file():
        return STYLE_REFERENCE_ZH + DEFAULT_USER_CSS_SNIPPET
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return STYLE_REFERENCE_ZH + DEFAULT_USER_CSS_SNIPPET


def write_user_css(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")

