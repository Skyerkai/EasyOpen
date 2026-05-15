import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent, QKeySequence
from PySide6.QtWidgets import QApplication

from services.shortcut_registry import ShortcutRegistry
from widgets.file_manager_widget import FileManagerWidget
from widgets.shortcuts_reference_dialog import DEFAULT_SHORTCUTS, ShortcutsReferenceDialog


class FakeConfig:
    def __init__(self, initial=None):
        self.data = dict(initial or {})

    def get(self, key, default=None):
        return self.data.get(key, default)

    def set(self, key, value):
        self.data[key] = value
        return True


class ShortcutRegistryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(sys.argv)

    def test_registry_contains_main_resource_and_workbench_shortcuts(self):
        registry = ShortcutRegistry(FakeConfig())
        action_ids = {action.action_id for action in registry.actions()}
        self.assertIn("file.copy", action_ids)
        self.assertIn("resource.system_properties", action_ids)
        self.assertIn("nav.focus_path", action_ids)
        self.assertIn("tab.toggle_pin", action_ids)
        self.assertNotIn("property_panel", DEFAULT_SHORTCUTS)
        self.assertNotIn("focus_project_panel", DEFAULT_SHORTCUTS)
        self.assertEqual(registry.effective_sequence("file.delete"), "Del")

    def test_legacy_shortcut_override_is_read_but_saved_as_stable_id(self):
        cfg = FakeConfig({"shortcut_overrides": {"edit_tags": "Ctrl+Alt+T", "focus_project_panel": "Ctrl+I"}})
        registry = ShortcutRegistry(cfg)
        self.assertEqual(registry.effective_sequence("semantic.edit_tags"), "Ctrl+Alt+T")
        merged = registry.merge_overrides({"semantic.edit_tags": "Ctrl+Alt+T"})
        self.assertEqual(merged, {"semantic.edit_tags": "Ctrl+Alt+T"})

    def test_conflict_rules_are_scope_aware(self):
        registry = ShortcutRegistry(FakeConfig())
        sequences = {action.action_id: action.default for action in registry.customizable_actions()}
        sequences["file.copy"] = "Ctrl+K"
        sequences["file.cut"] = "Ctrl+K"
        self.assertTrue(registry.validate_sequences(sequences))

        sequences["file.copy"] = "Ctrl+C"
        sequences["file.cut"] = "Ctrl+X"
        sequences["semantic.edit_tags"] = "Ctrl+C"
        self.assertTrue(registry.validate_sequences(sequences))

        sequences["semantic.edit_tags"] = "Alt+Q"
        sequences["nav.focus_path"] = "Ctrl+C"
        self.assertFalse(registry.validate_sequences(sequences))

    def test_resource_widget_uses_configured_shortcut_match(self):
        cfg = FakeConfig({"shortcut_overrides": {"file.copy": "Ctrl+Alt+C"}})
        widget = FileManagerWidget(config_manager=cfg)
        try:
            old_event = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
            new_event = QKeyEvent(
                QEvent.Type.KeyPress,
                Qt.Key.Key_C,
                Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier,
            )
            self.assertFalse(widget.shortcut_matches("file.copy", old_event))
            self.assertTrue(widget.shortcut_matches("file.copy", new_event))
        finally:
            widget.close()

    def test_shortcuts_dialog_blocks_same_scope_conflict(self):
        cfg = FakeConfig()
        dialog = ShortcutsReferenceDialog(cfg)
        try:
            rows = {action.action_id: edit for action, edit in dialog._rows}
            rows["file.copy"].setKeySequence(QKeySequence("Ctrl+K"))
            rows["file.cut"].setKeySequence(QKeySequence("Ctrl+K"))
            self.assertTrue(dialog.registry.validate_sequences(dialog._collect_sequences()))
        finally:
            dialog.close()


if __name__ == "__main__":
    unittest.main()
