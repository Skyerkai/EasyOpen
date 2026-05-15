from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from utils.app_info import current_app_info
from utils.diagnostics import export_diagnostics
from utils.i18n import tr
from utils.runtime_paths import resources_dir
from utils.update_service import UpdateService


class AboutDialog(QDialog):
    def __init__(self, config_manager=None, parent=None):
        super().__init__(parent)
        self.config_manager = config_manager
        self.setWindowTitle(tr("about.title"))
        self.resize(680, 500)
        self._setup_ui()

    def _setup_ui(self):
        app = current_app_info()
        layout = QVBoxLayout(self)

        header = QLabel(f"<h2>{tr('app.name')}</h2><p>{tr('about.version', version=app.version, build=app.build)}</p>")
        header.setTextFormat(Qt.TextFormat.RichText)
        layout.addWidget(header)

        tabs = QTabWidget(self)
        tabs.addTab(self._text_tab("LICENSE_NOTICE.md"), tr("about.license"))
        tabs.addTab(self._text_tab("PRIVACY.md"), tr("about.privacy"))
        tabs.addTab(self._text_tab("THIRD_PARTY_NOTICES.md"), tr("about.third_party"))
        tabs.addTab(self._diagnostics_tab(), tr("about.diagnostics"))
        layout.addWidget(tabs, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _text_tab(self, name: str) -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        text = QTextBrowser(page)
        path = resources_dir() / "commercial" / name
        try:
            text.setMarkdown(path.read_text(encoding="utf-8"))
        except Exception:
            text.setPlainText("")
        layout.addWidget(text)
        return page

    def _diagnostics_tab(self) -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        row = QHBoxLayout()
        self.check_updates_button = QPushButton(tr("about.check_updates"), page)
        self.export_diagnostics_button = QPushButton(tr("about.export_diagnostics"), page)
        self.check_updates_button.clicked.connect(self._check_updates)
        self.export_diagnostics_button.clicked.connect(self._export_diagnostics)
        row.addWidget(self.check_updates_button)
        row.addWidget(self.export_diagnostics_button)
        row.addStretch(1)
        layout.addLayout(row)
        self.diagnostics_message = QLabel("", page)
        self.diagnostics_message.setWordWrap(True)
        layout.addWidget(self.diagnostics_message)
        layout.addStretch(1)
        return page

    def _check_updates(self):
        try:
            result = UpdateService(self.config_manager).check_for_updates()
            status = result.get("status")
            if status == "not_configured":
                message = tr("update.no_manifest")
            elif status == "available":
                message = tr("update.available", version=result.get("version", ""))
            else:
                message = tr("update.current")
        except Exception as exc:
            message = str(exc)
        self.diagnostics_message.setText(message)

    def _export_diagnostics(self):
        try:
            path = export_diagnostics(self.config_manager)
            message = tr("diagnostics.exported", path=str(path))
        except Exception as exc:
            message = tr("diagnostics.failed", error=str(exc))
        self.diagnostics_message.setText(message)
        QMessageBox.information(self, tr("about.diagnostics"), message)
