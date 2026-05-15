import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from PySide6.QtWidgets import QApplication, QLabel

from extensions.runtime import (
    CommandRegistry,
    ContributionRegistry,
    ExtensionManager,
    ExtensionManifest,
)
from previewers.base_previewer import BasePreviewer
from previewers.plugin_registry import PreviewerPluginRegistry
from services.app_services import AppServices
from services.feature_gate_service import FeatureGateService
from services.license_service import LicenseService
from utils.app_info import APP_VERSION
from utils.i18n import I18nManager, set_i18n_manager
from utils.icon_theme import IconThemeManager, set_icon_theme_manager
from widgets.settings_center_dialog import SettingsCenterDialog
from widgets.tool_bar import ToolBar


class FakeConfig:
    def __init__(self, root: str):
        self.data = {
            "user_data_dir": root,
            "language": "zh_CN",
            "icon_theme": "default",
            "file_icon_mode": "theme",
            "extensions_enabled": [],
            "extensions_disabled": [],
            "extension_settings": {},
            "external_extensions_enabled": False,
            "feature_gates": {},
        }

    def get(self, key, default=None):
        return self.data.get(key, default)

    def set(self, key, value):
        self.data[key] = value
        return True

    def get_config_path(self):
        return str(Path(self.data["user_data_dir"]) / "config.json")

    def set_user_data_dir(self, path):
        self.data["user_data_dir"] = path
        return True


class TinyPreviewer(BasePreviewer):
    TEXT_EXTENSIONS = [".tiny"]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.widget = QLabel("tiny")

    def can_preview(self, file_path: str) -> bool:
        return file_path.endswith(".tiny")

    def preview(self, file_path: str) -> bool:
        self.current_path = file_path
        return True

    def clear(self) -> None:
        self.current_path = None

    def get_widget(self):
        return self.widget


class ExtensionPlatformTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(sys.argv)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="openlm_ext_")
        os.environ["OPENLM_USER_DATA_DIR"] = self.tmp.name
        self.config = FakeConfig(self.tmp.name)
        set_i18n_manager(I18nManager(self.config))
        set_icon_theme_manager(IconThemeManager(self.config))

    def tearDown(self):
        self.tmp.cleanup()

    def _manager(self):
        services = AppServices(config_manager=self.config)
        commands = CommandRegistry()
        contributions = ContributionRegistry()
        return ExtensionManager(services, commands, contributions, config_manager=self.config), commands, contributions

    def test_manifest_version_and_command_duplicates(self):
        manifest = ExtensionManifest.from_dict({"id": "sample", "name": "Sample", "min_app_version": "0.1.0"})
        self.assertTrue(manifest.compatible(APP_VERSION))
        self.assertFalse(manifest.compatible("0.0.1"))

        commands = CommandRegistry()
        commands.register("sample.run", lambda: "ok")
        self.assertEqual(commands.execute("sample.run"), "ok")
        with self.assertRaises(ValueError):
            commands.register("sample.run", lambda: "again")

    def test_builtin_extensions_register_toolbar_contributions(self):
        manager, commands, contributions = self._manager()
        manager.load_all()
        status_by_id = {row.manifest.id: row.status for row in manager.statuses()}
        version_by_id = {row.manifest.id: row.manifest.version for row in manager.statuses()}
        self.assertEqual(status_by_id["core.file_management"], "loaded")
        self.assertEqual(status_by_id["extension.markdown"], "loaded")
        self.assertEqual(version_by_id["core.file_management"], APP_VERSION)
        self.assertIsNotNone(commands.get("core.refresh"))
        self.assertIsNotNone(commands.get("core.shortcuts.open"))

        toolbar = ToolBar(
            config_manager=self.config,
            contribution_registry=contributions,
            command_registry=commands,
        )
        group_ids = [group.group_id for group in toolbar._groups]
        self.assertEqual(group_ids, ["view", "file_tasks", "search", "semantic", "project", "extensions", "settings"])
        actions_by_group = {group.group_id: [action.key for action in group.actions] for group in toolbar._groups}
        self.assertEqual(actions_by_group["view"], ["refresh", "view_layout", "layout_memory"])
        self.assertEqual(actions_by_group["settings"], ["open_with_settings", "shortcut_settings", "settings_center", "about"])
        self.assertNotIn("workbench_layout", actions_by_group["view"])

        semantic_icons = {
            action.key: action.icon_key
            for group in toolbar._groups
            if group.group_id == "semantic"
            for action in group.actions
        }
        self.assertEqual(len(set(semantic_icons.values())), 4)
        self.assertNotEqual(semantic_icons["edit_bundle"], semantic_icons["custom_bundle"])
        toolbar.close()

    def test_external_extension_requires_explicit_enable(self):
        ext_dir = Path(self.tmp.name) / "extensions" / "sample_ext"
        ext_dir.mkdir(parents=True)
        (ext_dir / "extension.json").write_text(
            '{"id":"sample.external","name":"Sample External","version":"1.0.0","entry_point":"main.py"}',
            encoding="utf-8",
        )
        (ext_dir / "main.py").write_text(
            "def register_extension(context):\n"
            "    context.register_command('sample.external.hello', lambda: 'hello', title='Hello')\n"
            "    context.contribute('toolbar.group', {'group_id': 'sample', 'title': 'Sample', 'priority': 90})\n",
            encoding="utf-8",
        )

        manager, commands, contributions = self._manager()
        manager.load_all()
        status = {row.manifest.id: row.status for row in manager.statuses()}
        self.assertEqual(status["sample.external"], "disabled")
        self.assertIsNone(commands.get("sample.external.hello"))

        self.config.set("external_extensions_enabled", True)
        self.config.set("extensions_enabled", ["sample.external"])
        manager, commands, contributions = self._manager()
        manager.load_all()
        status = {row.manifest.id: row.status for row in manager.statuses()}
        self.assertEqual(status["sample.external"], "loaded")
        self.assertEqual(commands.execute("sample.external.hello"), "hello")
        self.assertEqual(contributions.list("toolbar.group")[-1]["group_id"], "sample")

    def test_previewer_contribution_and_feature_gate_defaults(self):
        contributions = ContributionRegistry()
        contributions.register("previewer", {"class": TinyPreviewer}, "sample")
        previewers = PreviewerPluginRegistry(None, contributions).build_previewers()
        self.assertTrue(any(isinstance(item, TinyPreviewer) for item in previewers))

        license_service = LicenseService(self.config)
        gates = FeatureGateService(self.config, license_service)
        self.assertTrue(license_service.current_license()["valid"])
        self.assertTrue(gates.is_enabled("future.enterprise_space"))
        gates.set_enabled("future.enterprise_space", False)
        self.assertFalse(gates.is_enabled("future.enterprise_space"))

    def test_settings_center_lists_extensions(self):
        manager, _commands, _contributions = self._manager()
        manager.load_all()
        dialog = SettingsCenterDialog(config_manager=self.config, extension_manager=manager)
        self.assertGreater(dialog.extensions_list.count(), 0)
        self.assertFalse(dialog.external_extensions_checkbox.isChecked())
        dialog.external_extensions_checkbox.setChecked(True)
        dialog._on_accept()
        self.assertTrue(self.config.get("external_extensions_enabled"))
        dialog.close()


if __name__ == "__main__":
    unittest.main()
