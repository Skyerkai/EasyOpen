import os
from typing import Optional

from PySide6.QtWidgets import QTextBrowser, QVBoxLayout, QWidget

from .base_previewer import BasePreviewer


class MarkdownPreviewer(BasePreviewer):
    MARKDOWN_EXTENSIONS = {".md", ".markdown", ".mdown"}

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.widget = QWidget(parent)
        layout = QVBoxLayout(self.widget)
        layout.setContentsMargins(0, 0, 0, 0)
        self.browser = QTextBrowser(self.widget)
        self.browser.setOpenExternalLinks(True)
        self.browser.setStyleSheet(
            "QTextBrowser { background: #ffffff; color: #111827; font-size: 14px; padding: 14px; }"
        )
        layout.addWidget(self.browser)

    def can_preview(self, file_path: str) -> bool:
        return os.path.isfile(file_path) and os.path.splitext(file_path)[1].lower() in self.MARKDOWN_EXTENSIONS

    def preview(self, file_path: str) -> bool:
        if not self.can_preview(file_path):
            return False
        try:
            content = open(file_path, "r", encoding="utf-8", errors="ignore").read()
            if hasattr(self.browser, "setMarkdown"):
                self.browser.setMarkdown(content)
            else:
                self.browser.setPlainText(content)
            self.current_path = file_path
            return True
        except Exception:
            return False

    def clear(self) -> None:
        self.browser.clear()
        self.current_path = None

    def get_widget(self) -> QWidget:
        return self.widget
