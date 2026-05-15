from PySide6.QtWidgets import QMenuBar
from PySide6.QtCore import QObject, Signal


class MenuBarSignals(QObject):
    tools_set_path = Signal()


class MenuBar(QMenuBar):
    """V0.3.21 菜单栏：显示隐藏文件已迁移到设置中心。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.signals = MenuBarSignals()
        self._setup_ui()

    def _setup_ui(self):
        tools_menu = self.addMenu("工具")
        action = tools_menu.addAction("设置工作区路径 / 设置中心")
        action.triggered.connect(self.signals.tools_set_path.emit)
