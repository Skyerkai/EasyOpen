import json
import os
import shutil
from typing import Optional, Dict, Any
from pathlib import Path
from utils.runtime_paths import default_user_data_dir, legacy_user_data_dir, user_data_dir


DEFAULT_CONFIG = {
    "config_version": 2,
    "current_path": "",
    "show_hidden": False,
    "window_size": {"width": 1200, "height": 800},
    "language": "zh_CN",
    "icon_theme": "default",
    "file_icon_mode": "theme",
    "view_mode": "detail",
    "this_pc_view_mode": "tiles",
    "resource_density": "standard",
    "resource_detail_row_density": "normal",
    "file_icon_source": "open_with_first",
    "shortcut_overrides": {},
    "open_with_revision": 0,
    "workbench_layout_presets": [],
    "auto_organize_rules_by_folder": {},
    "navigation_hidden_nodes": [],
    "navigation_quick_access_merge_mode": "system_first",
    "extensions_enabled": [],
    "extensions_disabled": [],
    "extension_settings": {},
    "external_extensions_enabled": False,
    "feature_gates": {},
    "update_manifest_url": "",
    "native_shell_menu_mode": "safe",
    "native_shell_menu_timeout_ms": 1500,
    "native_shell_menu_auto_fallback": True,
}


class ConfigManager:
    """配置管理器，负责应用程序配置的加载、保存和管理"""

    def __init__(self, config_file: str = "config.json"):
        """
        初始化配置管理器

        Args:
            config_file: 配置文件名
        """
        self.config_file = config_file
        self.config_dir = self._get_config_dir()
        self.config_path = os.path.join(self.config_dir, self.config_file)
        self._config: Dict[str, Any] = {}
        self._migrate_legacy_config()
        self._load_config()
        configured_dir = self._config.get("user_data_dir", "")
        if configured_dir and os.path.abspath(configured_dir) != os.path.abspath(self.config_dir):
            self.config_dir = str(user_data_dir(configured_dir))
            self.config_path = os.path.join(self.config_dir, self.config_file)
            self._load_config()
        if not self._config.get("user_data_dir"):
            self._config["user_data_dir"] = self.config_dir
            self._save_config()
        changed = False
        for key, value in DEFAULT_CONFIG.items():
            if key not in self._config:
                self._config[key] = value
                changed = True
        if changed:
            self._save_config()
        os.environ["OPENLM_USER_DATA_DIR"] = self.config_dir

    def _get_config_dir(self) -> str:
        """
        获取配置目录

        Returns:
            配置目录路径
        """
        return str(user_data_dir())

    def _migrate_legacy_config(self):
        legacy_path = legacy_user_data_dir() / self.config_file
        target_path = Path(self.config_path)
        if target_path.exists() or not legacy_path.exists():
            return
        try:
            target_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(legacy_path, target_path)
        except Exception:
            pass

    def set_user_data_dir(self, path: str) -> bool:
        target = user_data_dir(path)
        old_config_path = Path(self.config_path)
        bootstrap_path = default_user_data_dir() / self.config_file
        bootstrap_config = dict(self._config)
        bootstrap_config["user_data_dir"] = str(target)
        try:
            bootstrap_path.parent.mkdir(parents=True, exist_ok=True)
            with open(bootstrap_path, "w", encoding="utf-8") as f:
                json.dump(bootstrap_config, f, indent=4, ensure_ascii=False)
        except Exception:
            pass
        self.config_dir = str(target)
        self.config_path = str(target / self.config_file)
        os.environ["OPENLM_USER_DATA_DIR"] = self.config_dir
        self._config["user_data_dir"] = self.config_dir
        try:
            if old_config_path.exists() and not Path(self.config_path).exists():
                shutil.copy2(old_config_path, self.config_path)
        except Exception:
            pass
        self._save_config()
        return True

    def _load_config(self):
        """加载配置"""
        if os.path.exists(self.config_path):
            try:
                with open(self.config_path, 'r', encoding='utf-8') as f:
                    self._config = json.load(f)
            except Exception:
                self._config = {}

    def _save_config(self):
        """保存配置"""
        try:
            with open(self.config_path, 'w', encoding='utf-8') as f:
                json.dump(self._config, f, indent=4, ensure_ascii=False)
        except Exception:
            pass

    def get(self, key: str, default: Any = None) -> Any:
        """
        获取配置值

        Args:
            key: 配置键
            default: 默认值

        Returns:
            配置值
        """
        return self._config.get(key, default)

    def set(self, key: str, value: Any) -> bool:
        """
        设置配置值

        Args:
            key: 配置键
            value: 配置值

        Returns:
            是否成功
        """
        self._config[key] = value
        self._save_config()
        return True

    def get_all(self) -> Dict[str, Any]:
        """
        获取所有配置

        Returns:
            所有配置
        """
        return self._config.copy()

    def set_all(self, config: Dict[str, Any]):
        """
        设置所有配置

        Args:
            config: 配置字典
        """
        self._config = config.copy()
        self._save_config()

    def remove(self, key: str):
        """
        删除配置项

        Args:
            key: 配置键
        """
        if key in self._config:
            del self._config[key]
            self._save_config()

    def clear(self):
        """清空配置"""
        self._config = {}
        self._save_config()

    def has(self, key: str) -> bool:
        """
        检查配置项是否存在

        Args:
            key: 配置键

        Returns:
            是否存在
        """
        return key in self._config

    def get_config_path(self) -> str:
        """
        获取配置文件路径

        Returns:
            配置文件路径
        """
        return self.config_path

    def reload(self):
        """重新加载配置"""
        self._load_config()

    def get_config(self) -> Dict[str, Any]:
        """
        获取配置字典

        Returns:
            配置字典
        """
        return self._config.copy()

    def set_config(self, config: Dict[str, Any]) -> bool:
        """
        设置配置字典

        Args:
            config: 配置字典

        Returns:
            是否成功
        """
        self._config = config.copy()
        self._save_config()
        return True

    def reset_to_default(self) -> bool:
        """
        重置为默认配置

        Returns:
            是否成功
        """
        default_config = dict(DEFAULT_CONFIG)
        self._config = default_config.copy()
        self._save_config()
        return True
