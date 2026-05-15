import os
import shutil
import subprocess
import tempfile
from typing import Optional

from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from utils.i18n import tr
from .base_previewer import BasePreviewer
from .pdf_previewer import PDFPreviewer


class OfficePreviewer(BasePreviewer):
    OFFICE_EXTENSIONS = {".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx"}

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.widget = QWidget(parent)
        self.layout = QVBoxLayout(self.widget)
        self.layout.setContentsMargins(0, 0, 0, 0)
        self.message = QLabel(tr("preview.office.empty"), self.widget)
        self.message.setStyleSheet("color: #6b7280; padding: 16px;")
        self.layout.addWidget(self.message)
        self.pdf_previewer = PDFPreviewer(parent)
        self.layout.addWidget(self.pdf_previewer.get_widget(), 1)
        self.pdf_previewer.get_widget().setVisible(False)
        self._temp_dir = tempfile.mkdtemp(prefix="openlocal_office_preview_")

    def can_preview(self, file_path: str) -> bool:
        return os.path.isfile(file_path) and os.path.splitext(file_path)[1].lower() in self.OFFICE_EXTENSIONS

    def preview(self, file_path: str) -> bool:
        if not self.can_preview(file_path):
            return False
        pdf_path = self._convert_to_pdf(file_path)
        if not pdf_path:
            self.pdf_previewer.get_widget().setVisible(False)
            self.message.setVisible(True)
            self.message.setText(tr("preview.office.missing"))
            return True
        self.message.setVisible(False)
        self.pdf_previewer.get_widget().setVisible(True)
        self.pdf_previewer.preview(pdf_path)
        self.current_path = file_path
        return True

    def _convert_to_pdf(self, file_path: str):
        soffice = shutil.which("soffice") or shutil.which("libreoffice")
        if not soffice:
            return ""
        try:
            subprocess.run(
                [
                    soffice,
                    "--headless",
                    "--convert-to",
                    "pdf",
                    "--outdir",
                    self._temp_dir,
                    file_path,
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=45,
            )
            candidate = os.path.join(self._temp_dir, os.path.splitext(os.path.basename(file_path))[0] + ".pdf")
            return candidate if os.path.exists(candidate) else ""
        except Exception:
            return ""

    def clear(self) -> None:
        self.pdf_previewer.clear()
        self.message.setVisible(True)
        self.current_path = None

    def get_widget(self) -> QWidget:
        return self.widget
