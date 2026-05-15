from PySide6.QtWidgets import QMenuBar
from PySide6.QtCore import QObject, Signal
from utils.i18n import tr


class MenuBarSignals(QObject):
    tools_set_path = Signal()


class MenuBar(QMenuBar):
    """V0.3.21 菜单栏：显示隐藏文件已迁移到设置中心。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.signals = MenuBarSignals()
        self._setup_ui()

    def _setup_ui(self):
        self._tools_menu = self.addMenu("")
        self._set_path_action = self._tools_menu.addAction("")
        self._set_path_action.triggered.connect(self.signals.tools_set_path.emit)
        self.retranslate_ui()

    def retranslate_ui(self):
        self._tools_menu.setTitle(tr("menu.tools"))
        self._set_path_action.setText(tr("menu.tools.workspace_and_settings"))
