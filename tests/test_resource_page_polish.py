import os
import sys
import unittest
from datetime import datetime
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from PySide6.QtCore import QRect, Qt
from PySide6.QtWidgets import QApplication, QStyleOptionViewItem

from models.file_item import FileItem
from services.open_with_icon_resolver import OpenWithIconResolver
from services.open_with_service import OpenWithService
from widgets.file_manager_widget import FileManagerWidget
from widgets.open_with_settings_dialog import OpenWithSettingsDialog
from models.file_sort_filter_proxy_model import parse_filter_query


class FakeConfig:
    def __init__(self, initial=None):
        self.data = dict(initial or {})

    def get(self, key, default=None):
        return self.data.get(key, default)

    def set(self, key, value):
        self.data[key] = value
        return True


class ResourcePagePolishTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_detail_view_row_height_follows_font_metrics(self):
        widget = FileManagerWidget(config_manager=FakeConfig({"resource_detail_row_density": "normal"}))
        try:
            widget.set_view_mode("detail")
            row_height = widget.table_view.verticalHeader().defaultSectionSize()
            self.assertGreaterEqual(row_height, widget.table_view.fontMetrics().lineSpacing() + 10)
            self.assertGreaterEqual(row_height, 34)
        finally:
            widget.close()

    def test_resource_badges_are_positioned_and_carry_filter_payloads(self):
        widget = FileManagerWidget(config_manager=FakeConfig())
        try:
            now = datetime.now()
            item = FileItem(
                "C:/tmp/demo.md",
                "demo.md",
                10,
                now,
                False,
                ".md",
                tags=["research/sfd"],
                primary_tag="research/sfd",
                tag_color="#60a5fa",
                bundle_enabled=True,
                bundle_type="paper",
                in_favorite_project_scope=True,
            )
            option = QStyleOptionViewItem()
            option.rect = QRect(0, 0, 520, 38)
            option.font = widget.table_view.font()
            option.fontMetrics = widget.table_view.fontMetrics()
            delegate = widget._file_delegate
            delegate.set_view_mode("detail")
            badges = delegate._badge_rects(option, item, QRect(8, 11, 16, 16))
            kinds = [badge.kind for badge in badges]
            self.assertIn("tag", kinds)
            self.assertIn("bundle", kinds)
            self.assertIn("project", kinds)
            self.assertIn("research/sfd", [badge.payload for badge in badges])
            self.assertIn("paper", [badge.payload for badge in badges])
        finally:
            widget.close()

    def test_open_with_service_preserves_priority_order_and_revision(self):
        cfg = FakeConfig()
        service = OpenWithService(cfg)
        before = service.get_revision()
        entries = [
            {"id": "custom_a", "name": "A", "command": "a.exe", "system": False},
            service.system_default_entry(".abc"),
            {"id": "custom_b", "name": "B", "command": "b.exe", "system": False},
        ]
        service.set_openers_for_ext(".abc", entries)
        self.assertGreater(service.get_revision(), before)
        self.assertEqual(service.get_preferred_opener(".abc")["id"], "custom_a")
        self.assertEqual([item["id"] for item in service.get_openers_for_ext(".abc")], ["custom_a", "system_default", "custom_b"])

    def test_open_with_dialog_move_buttons_persist_priority(self):
        cfg = FakeConfig({
            "open_with_config": {
                ".abc": [
                    {"id": "system_default", "name": "System", "command": "", "system": True, "order": 0},
                    {"id": "custom_a", "name": "A", "command": "a.exe", "system": False, "order": 1},
                ]
            }
        })
        service = OpenWithService(cfg)
        dialog = OpenWithSettingsDialog(service)
        try:
            for row in range(dialog.ext_list.count()):
                if dialog.ext_list.item(row).data(256) == ".abc":
                    dialog.ext_list.setCurrentRow(row)
                    break
            dialog.openers_list.setCurrentRow(1)
            dialog._move_opener("top")
            dialog._accept()
            self.assertEqual(service.get_preferred_opener(".abc")["id"], "custom_a")
        finally:
            dialog.close()

    def test_open_with_icon_resolver_uses_cache_key_revision(self):
        cfg = FakeConfig()
        service = OpenWithService(cfg)
        resolver = OpenWithIconResolver(service, config_manager=cfg)
        resolver.icon_for_extension(".txt")
        self.assertIn((".txt", service.get_revision(), "system_default"), resolver._cache)
        service.set_openers_for_ext(".txt", [
            {"id": "custom_txt", "name": "Text Tool", "command": "", "system": False},
            service.system_default_entry(".txt"),
        ])
        resolver.icon_for_extension(".txt")
        self.assertIn((".txt", service.get_revision(), "custom_txt"), resolver._cache)

    def test_filter_query_chips_sync_with_complex_query(self):
        widget = FileManagerWidget(config_manager=FakeConfig())
        try:
            widget.show_folder_filter()
            query = 'ext:md,pdf -tag:"work/urgent" mtime:>=2024-01-01 is:file size:>1MB foo badkey:bar'
            widget.set_folder_filter_text(query)
            parsed = parse_filter_query(query)
            token_kinds = [t.get("kind") for t in parsed.get("tokens", [])]
            self.assertIn("ext", token_kinds)
            self.assertIn("mtime", token_kinds)
            self.assertIn("is", token_kinds)
            self.assertIn("unknown", token_kinds)
            chip_labels = [widget._query_chips_layout.itemAt(i).widget().text() for i in range(widget._query_chips_layout.count() - 1)]
            self.assertTrue(any("未识别" in s for s in chip_labels))
            before = widget.get_folder_filter_line_text()
            widget._remove_query_chip(0)
            after = widget.get_folder_filter_line_text()
            self.assertNotEqual(before, after)
        finally:
            widget.close()


if __name__ == "__main__":
    unittest.main()
