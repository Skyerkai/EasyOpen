import sys
from pathlib import Path
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QIcon
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtSvgWidgets import QSvgWidget

sys.path.insert(0, str(Path(__file__).parent))
from widgets.main_window import MainWindow
from utils.app_info import current_app_info
from utils.runtime_paths import app_ico_path, icons_dir


def main():
    app = QApplication(sys.argv)
    app_info = current_app_info()
    app.setApplicationName(app_info.name)
    app.setApplicationVersion(app_info.version)
    app.setOrganizationName(app_info.organization)
    app.setStyle('Fusion')
    ico = app_ico_path()
    if ico.exists():
        app.setWindowIcon(QIcon(str(ico)))
    else:
        svg = icons_dir() / "app_logo.svg"
        if svg.exists():
            app.setWindowIcon(QIcon(str(svg)))
    main_window = MainWindow()
    main_window.show()
    sys.exit(app.exec())


if __name__ == '__main__':
    main()
