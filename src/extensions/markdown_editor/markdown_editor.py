import json
import re
import sys
from importlib.util import find_spec
from pathlib import Path
from typing import Callable, List, Optional

import markdown
from PySide6.QtCore import QSettings, QTimer, Qt, QUrl
from PySide6.QtGui import QAction, QFont, QKeySequence, QTextDocument
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QPlainTextEdit,
    QSplitter,
    QToolBar,
    QVBoxLayout,
)

try:
    from pygments.formatters import HtmlFormatter
except Exception:  # pragma: no cover
    HtmlFormatter = None


class BaseEditorWindow(QMainWindow):
    """弹出式编辑器基类：统一定义加载与保存接口。"""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowFlag(Qt.Window, True)
        self.setAttribute(Qt.WA_DeleteOnClose, True)
        self._current_file: Optional[Path] = None

    def load_file(self, filepath: str) -> None:
        raise NotImplementedError

    def save_file(self) -> bool:
        raise NotImplementedError


class FindReplaceDialog(QDialog):
    """查找替换对话框。"""

    def __init__(self, parent: "AcademicMarkdownEditor") -> None:
        super().__init__(parent)
        self.editor_window = parent
        self.setWindowTitle("查找 / 替换")
        self.setModal(False)
        self.resize(520, 220)

        self.find_input = QLineEdit(self)
        self.replace_input = QLineEdit(self)
        self.case_sensitive = QCheckBox("区分大小写", self)
        self.whole_word = QCheckBox("全词匹配", self)
        self.use_regex = QCheckBox("正则表达式", self)

        layout = QVBoxLayout(self)
        form = QGridLayout()
        form.addWidget(QLabel("查找："), 0, 0)
        form.addWidget(self.find_input, 0, 1)
        form.addWidget(QLabel("替换："), 1, 0)
        form.addWidget(self.replace_input, 1, 1)
        layout.addLayout(form)

        option_row = QHBoxLayout()
        option_row.addWidget(self.case_sensitive)
        option_row.addWidget(self.whole_word)
        option_row.addWidget(self.use_regex)
        option_row.addStretch(1)
        layout.addLayout(option_row)

        button_row = QHBoxLayout()
        find_next_btn = QPushButton("查找下一个", self)
        replace_btn = QPushButton("替换当前", self)
        replace_all_btn = QPushButton("全部替换", self)
        close_btn = QPushButton("关闭", self)

        find_next_btn.clicked.connect(self._find_next)
        replace_btn.clicked.connect(self._replace_current)
        replace_all_btn.clicked.connect(self._replace_all)
        close_btn.clicked.connect(self.close)

        button_row.addWidget(find_next_btn)
        button_row.addWidget(replace_btn)
        button_row.addWidget(replace_all_btn)
        button_row.addStretch(1)
        button_row.addWidget(close_btn)
        layout.addLayout(button_row)

    def _get_flags(self) -> QTextDocument.FindFlag:
        flags = QTextDocument.FindFlag(0)
        if self.case_sensitive.isChecked():
            flags |= QTextDocument.FindCaseSensitively
        if self.whole_word.isChecked():
            flags |= QTextDocument.FindWholeWords
        return flags

    def _find_next(self) -> None:
        pattern = self.find_input.text()
        if not pattern:
            return
        ok = self.editor_window.find_next(pattern, self._get_flags(), self.use_regex.isChecked())
        if not ok:
            QMessageBox.information(self, "查找", "未找到更多匹配项。")

    def _replace_current(self) -> None:
        pattern = self.find_input.text()
        if not pattern:
            return
        self.editor_window.replace_current_match(
            pattern,
            self.replace_input.text(),
            self._get_flags(),
            self.use_regex.isChecked(),
        )

    def _replace_all(self) -> None:
        pattern = self.find_input.text()
        if not pattern:
            return
        count = self.editor_window.replace_all_matches(
            pattern,
            self.replace_input.text(),
            self._get_flags(),
            self.use_regex.isChecked(),
        )
        QMessageBox.information(self, "全部替换", f"已替换 {count} 处。")


class AcademicMarkdownEditor(BaseEditorWindow):
    """双栏弹出式 Markdown 编辑器。"""

    DEBOUNCE_MS = 250
    RECENT_FILES_MAX = 20
    _RECENT_QSETTINGS_KEY = "markdown_editor/recent_file_paths_json"

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Markdown 编辑预览")
        self.resize(1280, 820)
        self._assets_root = Path(__file__).resolve().parent / "assets"
        self._mathjax_js_url = self._to_file_url(self._assets_root / "mathjax" / "tex-svg.js")
        self._hljs_css_url = self._to_file_url(
            self._assets_root / "highlight.js" / "styles" / "github.min.css"
        )
        # 浏览器内用独立 UMD 包，避免 ES 模块加载 ../lib/common.js 与 CJS 不兼容
        self._hljs_bundle_url = self._to_file_url(self._assets_root / "vendor" / "highlight.min.js")
        self._find_replace_dialog: Optional[FindReplaceDialog] = None
        self._recent_menu: Optional[QMenu] = None

        self.editor = QPlainTextEdit(self)
        self.preview = QWebEngineView(self)
        self._md_extensions = [
            "fenced_code",
            "tables",
            "toc",
            "sane_lists",
            "attr_list",
            "md_in_html",
            "codehilite",
        ]
        self._md_extension_configs = {
            "codehilite": {
                "guess_lang": False,
                "linenums": False,
                "noclasses": False,
            }
        }
        if find_spec("pymdownx.superfences") is not None:
            self._md_extensions.append("pymdownx.superfences")
        if find_spec("pymdownx.highlight") is not None:
            self._md_extensions.append("pymdownx.highlight")
            self._md_extension_configs["pymdownx.highlight"] = {
                "anchor_linenums": True,
                "linenums": False,
                "auto_title": False,
            }
        if find_spec("pymdownx.arithmatex") is not None:
            self._md_extensions.append("pymdownx.arithmatex")
            self._md_extension_configs["pymdownx.arithmatex"] = {
                "generic": True,
                "preview": False,
            }

        mono_font = QFont("Consolas")
        mono_font.setStyleHint(QFont.Monospace)
        mono_font.setPointSize(11)
        self.editor.setFont(mono_font)

        self.splitter = QSplitter(Qt.Horizontal, self)
        self.splitter.addWidget(self.editor)
        self.splitter.addWidget(self.preview)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setStretchFactor(1, 1)
        self.setCentralWidget(self.splitter)

        self._render_timer = QTimer(self)
        self._render_timer.setSingleShot(True)
        self._render_timer.setInterval(self.DEBOUNCE_MS)
        self._render_timer.timeout.connect(self._render_preview_now)

        self.editor.textChanged.connect(self._schedule_render_preview)

        # 中文注释：监听左侧滚动条变化，按“百分比同步法”驱动右侧网页滚动。
        left_scroll = self.editor.verticalScrollBar()
        left_scroll.valueChanged.connect(self._sync_preview_scroll_by_percent)

        self._build_toolbar()
        self._build_menu_actions()
        self._check_offline_assets()
        self.preview.page().pdfPrintingFinished.connect(self._on_pdf_print_finished)
        self.statusBar().showMessage("Ready")
        self._render_preview_now()
        # 默认让左右面板先平分，后续用户可自行拖动调整。
        QTimer.singleShot(0, self._set_equal_splitter_sizes)

    @staticmethod
    def _to_file_url(path: Path) -> str:
        resolved = path.resolve()
        return resolved.as_uri() if resolved.exists() else ""

    def _check_offline_assets(self) -> None:
        missing = []
        if not self._mathjax_js_url:
            missing.append("assets/mathjax/tex-svg.js")
        if not self._hljs_css_url:
            missing.append("assets/highlight.js/styles/github.min.css")
        if not self._hljs_bundle_url:
            missing.append("assets/vendor/highlight.min.js")
        if missing:
            self.statusBar().showMessage(f"离线资源缺失: {', '.join(missing)}", 8000)

    def _set_equal_splitter_sizes(self) -> None:
        total = max(2, self.width())
        self.splitter.setSizes([total // 2, total - (total // 2)])

    def _build_toolbar(self) -> None:
        toolbar = QToolBar("Editor Tools", self)
        self.addToolBar(toolbar)

        save_action = QAction("保存", self)
        save_action.setShortcut(QKeySequence("Ctrl+S"))
        save_action.setStatusTip("保存当前 Markdown 文件")
        save_action.triggered.connect(self.save_file)
        self.addAction(save_action)
        toolbar.addAction(save_action)

        export_pdf_action = QAction("导出 PDF", self)
        export_pdf_action.setShortcut(QKeySequence("Ctrl+Shift+S"))
        export_pdf_action.setStatusTip("将预览内容导出为 PDF")
        export_pdf_action.triggered.connect(self.export_pdf)
        self.addAction(export_pdf_action)
        toolbar.addAction(export_pdf_action)

        find_action = QAction("查找/替换", self)
        find_action.setShortcut(QKeySequence("Ctrl+F"))
        find_action.triggered.connect(self.show_find_replace_dialog)
        self.addAction(find_action)
        toolbar.addAction(find_action)

        replace_action = QAction("替换", self)
        replace_action.setShortcut(QKeySequence("Ctrl+H"))
        replace_action.triggered.connect(self.show_find_replace_dialog)
        self.addAction(replace_action)
        toolbar.addAction(replace_action)

    def _build_menu_actions(self) -> None:
        file_menu = self.menuBar().addMenu("文件")
        edit_menu = self.menuBar().addMenu("编辑")

        open_action = QAction("打开…", self)
        open_action.setShortcut(QKeySequence.StandardKey.Open)
        open_action.triggered.connect(self._open_file_dialog)
        file_menu.addAction(open_action)

        self._recent_menu = QMenu("最近打开", self)
        file_menu.addMenu(self._recent_menu)
        file_menu.aboutToShow.connect(self._rebuild_recent_files_menu)
        file_menu.addSeparator()

        for action in self.actions():
            text = action.text()
            if text in {"保存", "导出 PDF"}:
                file_menu.addAction(action)
            elif text in {"查找/替换"}:
                edit_menu.addAction(action)
            elif text in {"替换"}:
                edit_menu.addAction(action)

    def _recent_settings(self) -> QSettings:
        return QSettings("OpenLocal", "MarkdownEditor")

    def _read_recent_paths(self) -> List[str]:
        raw = self._recent_settings().value(self._RECENT_QSETTINGS_KEY, "[]")
        if not isinstance(raw, str):
            raw = raw or "[]"
        try:
            data = json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            return []
        if not isinstance(data, list):
            return []
        return [str(p) for p in data if isinstance(p, str) and p.strip()]

    def _write_recent_paths(self, paths: List[str]) -> None:
        trimmed = [p for p in paths if p][: self.RECENT_FILES_MAX]
        self._recent_settings().setValue(self._RECENT_QSETTINGS_KEY, json.dumps(trimmed, ensure_ascii=False))

    def _remember_recent(self, path: Path) -> None:
        try:
            key = str(path.resolve())
        except OSError:
            key = str(path)
        recent = [p for p in self._read_recent_paths() if p != key]
        recent.insert(0, key)
        self._write_recent_paths(recent)

    def _rebuild_recent_files_menu(self) -> None:
        if self._recent_menu is None:
            return
        self._recent_menu.clear()
        paths = self._read_recent_paths()
        if not paths:
            a = QAction("(无)", self)
            a.setEnabled(False)
            self._recent_menu.addAction(a)
            return
        for p in paths:
            if not Path(p).is_file():
                continue
            label = Path(p).name
            act = QAction(label, self)
            act.setStatusTip(p)
            act.triggered.connect(lambda checked=False, fp=p: self.load_file(fp))
            self._recent_menu.addAction(act)

    def _open_file_dialog(self) -> None:
        start = str(self._current_file.parent) if self._current_file else str(Path.cwd())
        selected, _ = QFileDialog.getOpenFileName(
            self,
            "打开 Markdown 文件",
            start,
            "Markdown (*.md *.markdown *.mdown);;All Files (*.*)",
        )
        if selected:
            self.load_file(selected)

    def _schedule_render_preview(self) -> None:
        self._render_timer.start()

    def _sync_preview_scroll_by_percent(self, value: int) -> None:
        # 中文注释：计算左侧当前滚动百分比（当前值 / 最大值）。
        scrollbar = self.editor.verticalScrollBar()
        max_value = scrollbar.maximum()
        percent = 0.0 if max_value <= 0 else float(value) / float(max_value)

        # 中文注释：通过 JS 获取右侧页面可滚动高度，并按相同百分比设置 scrollTop。
        js_code = f"""
        (function() {{
            const percent = {percent};
            const doc = document.documentElement;
            const body = document.body;
            const scrollHeight = Math.max(doc.scrollHeight, body ? body.scrollHeight : 0);
            const clientHeight = doc.clientHeight;
            const maxScroll = Math.max(0, scrollHeight - clientHeight);
            doc.scrollTop = maxScroll * percent;
            if (body) {{
                body.scrollTop = maxScroll * percent;
            }}
        }})();
        """
        self.preview.page().runJavaScript(js_code)

    def _render_preview_now(self) -> None:
        source_text = self.editor.toPlainText()
        html_fragment = markdown.markdown(
            source_text,
            extensions=self._md_extensions,
            extension_configs=self._md_extension_configs,
            output_format="html5",
        )

        # 中文注释：将 markdown 输出片段插入完整 HTML 模板，再传递给 setHtml。
        final_html = self._build_html_wrapper(html_fragment)
        self.preview.setHtml(final_html, self._base_url())

    def _on_pdf_print_finished(self, path: str, success: bool) -> None:
        if success:
            self.statusBar().showMessage(f"PDF 导出成功: {path}", 3500)
        else:
            self.statusBar().showMessage("PDF 导出失败", 3500)

    def _base_url(self) -> QUrl:
        if self._current_file:
            return QUrl.fromLocalFile(str(self._current_file.parent.resolve()) + "/")
        return QUrl.fromLocalFile(str(Path.cwd().resolve()) + "/")

    def _build_html_wrapper(self, body_html: str) -> str:
        # 中文注释：HTML Wrapper 中注入 MathJax 与 Highlight.js，并配置学术阅读风格排版。
        pygments_css = ""
        if HtmlFormatter is not None:
            formatter = HtmlFormatter(style="friendly")
            pygments_css = "\n".join(
                [
                    formatter.get_style_defs(".codehilite"),
                    formatter.get_style_defs(".highlight"),
                ]
            )
        hljs_css_tag = (
            f'<link rel="stylesheet" href="{self._hljs_css_url}" />' if self._hljs_css_url else "<!-- hljs css missing -->"
        )
        mathjax_script_tag = (
            f'<script defer src="{self._mathjax_js_url}"></script>' if self._mathjax_js_url else "<!-- mathjax missing -->"
        )
        hljs_script_tag = (
            f'<script defer src="{self._hljs_bundle_url}"></script>' if self._hljs_bundle_url else "<!-- hljs missing -->"
        )

        return f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />

  <!-- 中文注释：完全离线版，Highlight.js 样式从本地静态资源加载。 -->
  {hljs_css_tag}

  <style>
    :root {{
      color-scheme: light dark;
      --content-width: 980px;
    }}
    html, body {{
      margin: 0;
      padding: 0;
    }}
    body {{
      max-width: var(--content-width);
      margin: 0 auto;
      padding: 28px 34px;
      font-family: "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
      line-height: 1.75;
      font-size: 16px;
      word-break: break-word;
    }}
    h1, h2, h3 {{
      line-height: 1.35;
      margin-top: 1.2em;
    }}
    p {{
      margin: 0.65em 0;
    }}
    pre {{
      padding: 12px 14px;
      border-radius: 8px;
      overflow: auto;
      background: rgba(127, 127, 127, 0.12);
    }}
    code {{
      font-family: "Consolas", "Cascadia Code", monospace;
    }}
    table {{
      border-collapse: collapse;
      display: block;
      overflow-x: auto;
      max-width: 100%;
      margin: 12px 0;
      white-space: nowrap;
    }}
    th, td {{
      border: 1px solid rgba(120, 120, 120, 0.45);
      padding: 8px 10px;
      text-align: left;
      vertical-align: top;
    }}
    blockquote {{
      margin: 12px 0;
      padding: 4px 12px;
      border-left: 4px solid rgba(120, 120, 120, 0.45);
      color: #666;
    }}
    .arithmatex {{
      overflow-x: auto;
      overflow-y: hidden;
    }}
    .codehilite, .highlight {{
      border-radius: 8px;
      overflow: auto;
    }}
    {pygments_css}
  </style>

  <script id="mathjax-config">
    window.MathJax = {{
      tex: {{
        inlineMath: [['$', '$'], ['\\\\(', '\\\\)']],
        displayMath: [['$$', '$$'], ['\\\\[', '\\\\]']],
        processEscapes: true,
        processEnvironments: true
      }},
      svg: {{ fontCache: 'global' }},
      options: {{
        processHtmlClass: 'arithmatex|mathjax_process',
        ignoreHtmlClass: 'no-mathjax',
        enableEnrichment: false,
        enableSpeech: false,
        enableBraille: false,
        menuOptions: {{
          settings: {{
            enrich: false,
            speech: false,
            braille: false,
            collapsible: false,
            assistiveMml: false
          }}
        }}
      }}
    }};
  </script>
  <!-- Highlight.js UMD（与 file:// + QtWebEngine 兼容） -->
  {hljs_script_tag}
  <!-- MathJax：关闭无障碍 worker，避免 file:// 下 speech-worker 加载失败 -->
  {mathjax_script_tag}
  <script>
    window.addEventListener('load', function() {{
      try {{
        if (window.hljs && typeof window.hljs.highlightAll === 'function') {{
          window.hljs.highlightAll();
        }}
      }} catch (e) {{}}
      try {{
        if (window.MathJax && window.MathJax.typesetPromise) {{
          window.MathJax.typesetPromise();
        }}
      }} catch (e) {{}}
    }});
  </script>
</head>
<body>
  {body_html}
</body>
</html>"""

    def show_find_replace_dialog(self) -> None:
        if self._find_replace_dialog is None:
            self._find_replace_dialog = FindReplaceDialog(self)
        self._find_replace_dialog.show()
        self._find_replace_dialog.raise_()
        self._find_replace_dialog.activateWindow()

    def _compile_regex_pattern(self, pattern: str, flags: QTextDocument.FindFlag) -> re.Pattern[str]:
        regex_flags = re.MULTILINE
        if not (flags & QTextDocument.FindCaseSensitively):
            regex_flags |= re.IGNORECASE
        if flags & QTextDocument.FindWholeWords:
            pattern = rf"\b(?:{pattern})\b"
        return re.compile(pattern, regex_flags)

    def find_next(self, pattern: str, flags: QTextDocument.FindFlag, use_regex: bool) -> bool:
        if not use_regex:
            ok = self.editor.find(pattern, flags)
            if ok:
                return True
            cursor = self.editor.textCursor()
            cursor.movePosition(cursor.MoveOperation.Start)
            self.editor.setTextCursor(cursor)
            return self.editor.find(pattern, flags)

        regex = self._compile_regex_pattern(pattern, flags)
        text = self.editor.toPlainText()
        cursor = self.editor.textCursor()
        start = cursor.selectionEnd()
        match = regex.search(text, start)
        if not match:
            match = regex.search(text, 0)
            if not match:
                return False
        cursor.setPosition(match.start())
        cursor.setPosition(match.end(), cursor.MoveMode.KeepAnchor)
        self.editor.setTextCursor(cursor)
        return True

    def replace_current_match(
        self,
        pattern: str,
        replacement: str,
        flags: QTextDocument.FindFlag,
        use_regex: bool,
    ) -> None:
        cursor = self.editor.textCursor()
        selected = cursor.selectedText()
        if not selected:
            if not self.find_next(pattern, flags, use_regex):
                return
            cursor = self.editor.textCursor()
            selected = cursor.selectedText()
        if use_regex:
            regex = self._compile_regex_pattern(pattern, flags)
            replaced = regex.sub(replacement, selected, count=1)
            if replaced == selected:
                if not self.find_next(pattern, flags, True):
                    return
                cursor = self.editor.textCursor()
                selected = cursor.selectedText()
                replaced = regex.sub(replacement, selected, count=1)
            cursor.insertText(replaced)
        else:
            cursor.insertText(replacement)
        self.find_next(pattern, flags, use_regex)

    def replace_all_matches(
        self,
        pattern: str,
        replacement: str,
        flags: QTextDocument.FindFlag,
        use_regex: bool,
    ) -> int:
        text = self.editor.toPlainText()
        if use_regex:
            regex = self._compile_regex_pattern(pattern, flags)
            replaced_text, count = regex.subn(replacement, text)
        else:
            if flags & QTextDocument.FindCaseSensitively:
                if flags & QTextDocument.FindWholeWords:
                    regex = re.compile(rf"\b(?:{re.escape(pattern)})\b")
                    replaced_text, count = regex.subn(replacement, text)
                else:
                    count = text.count(pattern)
                    replaced_text = text.replace(pattern, replacement)
            else:
                expr = re.escape(pattern)
                if flags & QTextDocument.FindWholeWords:
                    expr = rf"\b{expr}\b"
                regex = re.compile(expr, re.IGNORECASE)
                replaced_text, count = regex.subn(replacement, text)
        if count > 0:
            self.editor.setPlainText(replaced_text)
        return count

    def export_pdf(self) -> None:
        default_name = "preview.pdf"
        default_dir = str(Path.cwd())
        if self._current_file:
            default_name = f"{self._current_file.stem}.pdf"
            default_dir = str(self._current_file.parent)
        selected, _ = QFileDialog.getSaveFileName(
            self,
            "导出 PDF",
            str(Path(default_dir) / default_name),
            "PDF Files (*.pdf)",
        )
        if not selected:
            return
        output_path = str(Path(selected).resolve())
        # 确保最新内容已渲染后再打印。
        self._render_preview_now()
        QTimer.singleShot(250, lambda: self.preview.page().printToPdf(output_path))

    def load_file(self, filepath: str) -> None:
        path = Path(filepath).expanduser().resolve()
        content = None
        for enc in ("utf-8", "utf-8-sig", "gbk"):
            try:
                content = path.read_text(encoding=enc)
                break
            except UnicodeDecodeError:
                continue
        if content is None:
            content = path.read_text(encoding="utf-8", errors="replace")

        self._current_file = path
        self.editor.blockSignals(True)
        self.editor.setPlainText(content)
        self.editor.blockSignals(False)
        self._render_preview_now()
        self.setWindowTitle(f"Markdown 编辑预览 - {path.name}")
        self.statusBar().showMessage(f"已加载: {path}", 2500)
        self._remember_recent(path)

    def save_file(self) -> bool:
        path = self._current_file
        if path is None:
            selected, _ = QFileDialog.getSaveFileName(
                self,
                "保存 Markdown 文件",
                str(Path.cwd() / "untitled.md"),
                "Markdown Files (*.md *.markdown);;Text Files (*.txt);;All Files (*.*)",
            )
            if not selected:
                self.statusBar().showMessage("保存已取消", 2000)
                return False
            path = Path(selected).expanduser().resolve()
            self._current_file = path

        path.write_text(self.editor.toPlainText(), encoding="utf-8")
        self.statusBar().showMessage(f"已保存: {path}", 2500)
        self.setWindowTitle(f"Markdown 编辑预览 - {path.name}")
        return True


def launch_editor(filepath: Optional[str] = None) -> int:
    existing_app = QApplication.instance()
    app = existing_app or QApplication(sys.argv)
    window = AcademicMarkdownEditor()
    if filepath:
        window.load_file(filepath)
    window.show()
    if existing_app is None:
        return app.exec()
    return 0


if __name__ == "__main__":
    test_file = sys.argv[1] if len(sys.argv) > 1 else None
    raise SystemExit(launch_editor(test_file))
