import sys
import os
from pathlib import Path


def app_runtime_root() -> Path:
    """
    开发环境：
        返回项目根目录
    PyInstaller 打包环境：
        返回 sys._MEIPASS（通常对应 dist/OpenLM/_internal）
    """
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parents[2]


def resources_dir() -> Path:
    return app_runtime_root() / "resources"


def icon_themes_dir() -> Path:
    return resources_dir() / "icons"


def icons_dir(theme_name: str = "default") -> Path:
    """
    Return the active icon theme directory shape used by the commercial UI layer.

    Backward compatibility: older code expects resources/icons/*.svg. After the
    theme migration, those icons live in resources/icons/default/*.svg, so the
    default call returns that directory when present.
    """
    root = icon_themes_dir()
    themed = root / (theme_name or "default")
    if themed.exists():
        return themed
    return root


def i18n_dir() -> Path:
    return resources_dir() / "i18n"


def app_ico_path() -> Path:
    """主窗口 / 任务栏图标（若不存在则回退到 SVG）。"""
    return resources_dir() / "app.ico"


def default_user_data_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA") or str(Path.home())
    return Path(base) / "OpenLM"


def legacy_user_data_dir() -> Path:
    base = os.environ.get("APPDATA", os.path.expanduser("~"))
    return Path(base) / "OpenLocalManager"


def user_data_dir(custom_path: str = "") -> Path:
    configured = custom_path or os.environ.get("OPENLM_USER_DATA_DIR", "")
    target = Path(configured).expanduser() if configured else default_user_data_dir()
    target.mkdir(parents=True, exist_ok=True)
    return target


def cache_dir(custom_path: str = "") -> Path:
    target = user_data_dir(custom_path) / "cache"
    target.mkdir(parents=True, exist_ok=True)
    return target


def indexes_dir(custom_path: str = "") -> Path:
    target = user_data_dir(custom_path) / "indexes"
    target.mkdir(parents=True, exist_ok=True)
    return target


def metadata_dir(custom_path: str = "") -> Path:
    target = user_data_dir(custom_path) / "metadata"
    target.mkdir(parents=True, exist_ok=True)
    return target


def logs_dir(custom_path: str = "") -> Path:
    target = user_data_dir(custom_path) / "logs"
    target.mkdir(parents=True, exist_ok=True)
    return target
