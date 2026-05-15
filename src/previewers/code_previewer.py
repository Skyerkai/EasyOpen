import os
import re
from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QSyntaxHighlighter, QTextCharFormat
from PySide6.QtWidgets import QPlainTextEdit, QVBoxLayout, QWidget

from .base_previewer import BasePreviewer


class BasicCodeHighlighter(QSyntaxHighlighter):
    KEYWORDS = {
        "def", "class", "return", "if", "else", "elif", "for", "while", "try", "except", "finally",
        "import", "from", "as", "with", "lambda", "yield", "async", "await", "const", "let", "var",
        "function", "true", "false", "null", "None", "True", "False", "public", "private", "static",
    }

    def __init__(self, document):
        super().__init__(document)
        self.keyword_format = QTextCharFormat()
        self.keyword_format.setForeground(QColor("#2563eb"))
        self.keyword_format.setFontWeight(QFont.Weight.Bold)
        self.string_format = QTextCharFormat()
        self.string_format.setForeground(QColor("#047857"))
        self.comment_format = QTextCharFormat()
        self.comment_format.setForeground(QColor("#6b7280"))
        self.number_format = QTextCharFormat()
        self.number_format.setForeground(QColor("#b45309"))

    def highlightBlock(self, text: str):
        for keyword in self.KEYWORDS:
            for match in re.finditer(rf"\b{re.escape(keyword)}\b", text):
                self.setFormat(match.start(), match.end() - match.start(), self.keyword_format)
        for match in re.finditer(r"(['\"])(?:\\.|(?!\1).)*\1", text):
            self.setFormat(match.start(), match.end() - match.start(), self.string_format)
        for match in re.finditer(r"(#|//).*$", text):
            self.setFormat(match.start(), match.end() - match.start(), self.comment_format)
        for match in re.finditer(r"\b\d+(\.\d+)?\b", text):
            self.setFormat(match.start(), match.end() - match.start(), self.number_format)


class CodePreviewer(BasePreviewer):
    CODE_EXTENSIONS = {
        ".py", ".js", ".ts", ".tsx", ".jsx", ".vue", ".html", ".css", ".scss", ".sass", ".less",
        ".json", ".xml", ".yaml", ".yml", ".sql", ".java", ".cpp", ".c", ".h", ".hpp", ".cs",
        ".php", ".rb", ".go", ".rs", ".swift", ".kt", ".bat", ".sh", ".ps1",
    }

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.widget = QWidget(parent)
        layout = QVBoxLayout(self.widget)
        layout.setContentsMargins(0, 0, 0, 0)
        self.editor = QPlainTextEdit(self.widget)
        self.editor.setReadOnly(True)
        self.editor.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.editor.setFont(QFont("Consolas", 10))
        self.editor.setStyleSheet("QPlainTextEdit { background: #0f172a; color: #e5e7eb; padding: 10px; }")
        self.editor.setTabStopDistance(32)
        self.highlighter = BasicCodeHighlighter(self.editor.document())
        layout.addWidget(self.editor)

    def can_preview(self, file_path: str) -> bool:
        return os.path.isfile(file_path) and os.path.splitext(file_path)[1].lower() in self.CODE_EXTENSIONS

    def preview(self, file_path: str) -> bool:
        if not self.can_preview(file_path):
            return False
        try:
            content = open(file_path, "r", encoding="utf-8", errors="ignore").read()
            self.editor.setPlainText(content)
            self.current_path = file_path
            return True
        except Exception:
            return False

    def clear(self) -> None:
        self.editor.clear()
        self.current_path = None

    def get_widget(self) -> QWidget:
        return self.widget
