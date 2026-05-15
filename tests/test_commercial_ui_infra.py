import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from PySide6.QtWidgets import QApplication

from utils.i18n import I18nManager, set_i18n_manager
from utils.icon_theme import IconThemeManager, set_icon_theme_manager
from utils.icon_provider import IconProvider
from utils.app_info import current_app_info
from services.workbench_layout_presets import WorkbenchLayoutPresetService
from widgets.settings_center_dialog import SettingsCenterDialog
from widgets.tool_bar import ToolBar
from widgets.main_window import MainWindow


class FakeConfig:
    def __init__(self):
        self.data = {
            "language": "zh_CN",
            "icon_theme": "default",
            "file_icon_mode": "theme",
            "user_data_dir": tempfile.mkdtemp(prefix="openlm_cfg_"),
        }

    def get(self, key, default=None):
        return self.data.get(key, default)

    def set(self, key, value):
        self.data[key] = value
        return True

    def get_all(self):
        return dict(self.data)

    def get_config_path(self):
        return str(Path(self.data["user_data_dir"]) / "config.json")

    def set_user_data_dir(self, path):
        self.data["user_data_dir"] = path
        return True


class CommercialUiInfraTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(sys.argv)

    def setUp(self):
        self.config = FakeConfig()
        self.i18n = I18nManager(self.config)
        set_i18n_manager(self.i18n)
        self.icons = IconThemeManager(self.config)
        set_icon_theme_manager(self.icons)
        IconProvider().clear_cache()

    def test_catalogs_have_matching_keys(self):
        catalogs = {}
        for path in sorted((ROOT / "resources" / "i18n").glob("*.json")):
            catalogs[path.stem] = set(json.loads(path.read_text(encoding="utf-8")).keys())
        self.assertIn("zh_CN", catalogs)
        self.assertIn("en_US", catalogs)
        all_keys = set().union(*catalogs.values())
        for keys in catalogs.values():
            self.assertEqual(all_keys, keys)

    def test_i18n_placeholder_and_fallback(self):
        self.assertEqual(self.i18n.tr("app.title", version="1.0"), "Open资料助手 - V1.0")
        self.i18n.set_language("en_US")
        self.assertEqual(self.i18n.tr("common.save"), "Save")
        self.assertEqual(self.i18n.tr("missing.key"), "missing.key")

    def test_icon_theme_resolves_ui_and_file_type_icons(self):
        self.assertTrue(self.icons.resolve_icon_path("settings_center").exists())
        self.assertTrue(self.icons.resolve_icon_path("shortcut_settings").exists())
        self.assertFalse(self.icons.icon("settings_center").isNull())
        self.assertFalse(self.icons.icon("shortcut_settings").isNull())
        self.assertFalse(self.icons.file_type_icon("folder").isNull())
        self.assertFalse(self.icons.file_type_icon("file", ".md").isNull())

    def test_icon_provider_uses_theme_and_system_fallback(self):
        themed = IconProvider(self.icons).get_file_icon(".md")
        self.assertFalse(themed.isNull())
        self.icons.set_file_icon_mode("system")
        system = IconProvider(self.icons).get_file_icon(".md")
        self.assertFalse(system.isNull())

    def test_settings_dialog_persists_appearance_choices(self):
        dialog = SettingsCenterDialog(config_manager=self.config)
        tab_labels = [dialog.tabs.tabText(i) for i in range(dialog.tabs.count())]
        self.assertNotIn(self.i18n.tr("settings.tab.features"), tab_labels)
        self.assertIn(self.i18n.tr("settings.tab.appearance"), tab_labels)
        dialog.language_combo.setCurrentIndex(dialog.language_combo.findData("en_US"))
        dialog.icon_theme_combo.setCurrentIndex(dialog.icon_theme_combo.findData("classic"))
        dialog.file_icon_mode_combo.setCurrentIndex(dialog.file_icon_mode_combo.findData("system"))
        dialog._on_accept()
        self.assertEqual(self.config.get("language"), "en_US")
        self.assertEqual(self.config.get("icon_theme"), "classic")
        self.assertEqual(self.config.get("file_icon_mode"), "system")
        dialog.close()

    def test_toolbar_retranslates(self):
        toolbar = ToolBar(config_manager=self.config)
        group_ids = [group.group_id for group in toolbar._groups]
        self.assertNotIn("file", group_ids)
        self.assertNotIn("edit", group_ids)
        view_group = next(group for group in toolbar._groups if group.group_id == "view")
        self.assertEqual([action.key for action in view_group.actions], ["refresh", "view_layout", "layout_memory"])
        view_widget = toolbar._group_widgets["view"]
        self.assertEqual(len(view_widget.buttons[1].menu().actions()), 4)
        memory_actions = view_widget.buttons[2].menu().actions()
        self.assertEqual(len(memory_actions), 3)
        self.assertIsNotNone(memory_actions[1].menu())
        settings_group = next(group for group in toolbar._groups if group.group_id == "settings")
        self.assertEqual(
            [action.key for action in settings_group.actions],
            ["open_with_settings", "shortcut_settings", "settings_center", "about"],
        )
        self.assertIn("视图", [group.title for group in toolbar._groups])
        self.i18n.set_language("en_US")
        toolbar.retranslate_ui()
        self.assertIn("View", [group.title for group in toolbar._groups])

    def test_workbench_layout_preset_service_roundtrips_state(self):
        service = WorkbenchLayoutPresetService(self.config)
        state = {
            "layout_mode": "hsplit",
            "active_pane_index": 1,
            "panes": [{"resource_tabs": ["C:/tmp"], "resource_tab_settings": [{"view_mode": "detail"}]}],
        }
        preset = service.save_preset("Research", state)
        self.assertEqual(preset["name"], "Research")
        self.assertEqual(preset["layout_mode"], "hsplit")
        self.assertEqual(service.preset_to_state(preset), state)
        self.assertEqual(service.get_preset(preset["id"])["name"], "Research")
        self.assertTrue(service.delete_preset(preset["id"]))
        self.assertEqual(service.list_presets(), [])

    def test_main_window_smoke_english(self):
        with tempfile.TemporaryDirectory(prefix="openlm_main_") as tmp:
            old = os.environ.get("OPENLM_USER_DATA_DIR")
            os.environ["OPENLM_USER_DATA_DIR"] = tmp
            try:
                window = MainWindow()
                window.i18n.set_language("en_US")
                self.app.processEvents()
                self.assertIn("Open Resource Assistant", window.windowTitle())
                self.assertIn("V1.0", window.windowTitle())
                self.assertIsNotNone(window.command_registry.get("core.shortcuts.open"))
                self.assertFalse(hasattr(window, "property_dock"))
                self.assertFalse(hasattr(window, "property_panel"))
                window.close()
            finally:
                if old is None:
                    os.environ.pop("OPENLM_USER_DATA_DIR", None)
                else:
                    os.environ["OPENLM_USER_DATA_DIR"] = old

    def test_app_version_is_v1(self):
        self.assertEqual(current_app_info().version, "1.0")


if __name__ == "__main__":
    unittest.main()
