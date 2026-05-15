import os
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from PySide6.QtCore import QRect, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit, QListView, QSplitter, QStyleOptionViewItem, QTreeWidgetItem

from models.file_item import FileItem
from models.resource_tab_state import ResourceTabState
from services.auto_organize_rule_service import AutoOrganizeRuleService
from services.drop_action_policy import DropActionPolicy
from services.file_service import FileService
from services.file_operation_task_queue import FileOperationTaskQueue
from services.resource_service import ResourceService
from services.shell_navigation_service import NavigationNode, ShellNavigationService, normalize_node_path
from utils.special_paths import THIS_PC_PATH
from widgets.file_manager_widget import FileManagerWidget, normalize_explorer_view_mode
from widgets.local_navigation_tree import LocalNavigationTree
from widgets.workbench_container import WorkbenchContainer
from widgets.workbench_pane import WorkbenchPane
from widgets.wrapping_tab_bar import WrappingTabBar


class FakeConfig:
    def __init__(self, initial=None):
        self.data = dict(initial or {})

    def get(self, key, default=None):
        return self.data.get(key, default)

    def set(self, key, value):
        self.data[key] = value
        return True


class SimpleFileService:
    def copy_file(self, src_path, dst_path, overwrite=False):
        if overwrite and os.path.exists(dst_path):
            os.remove(dst_path)
        shutil.copy2(src_path, dst_path)
        return True

    def move_file(self, src_path, dst_path, overwrite=False):
        if overwrite and os.path.exists(dst_path):
            os.remove(dst_path)
        shutil.move(src_path, dst_path)
        return True


class SimpleFolderService:
    def copy_folder(self, src_path, dst_path, overwrite=False):
        shutil.copytree(src_path, dst_path, dirs_exist_ok=overwrite)
        return True

    def move_folder(self, src_path, dst_path, overwrite=False):
        if overwrite and os.path.exists(dst_path):
            shutil.rmtree(dst_path)
        shutil.move(src_path, dst_path)
        return True


class SimpleMetadataService:
    def get_display_name(self, path):
        return os.path.basename(os.path.abspath(path).rstrip("\\/")) or path

    def update_subtree_paths(self, src_path, dst_path):
        self.last_move = (src_path, dst_path)


class FakeShellProvider:
    def __init__(self, paths):
        self.paths = dict(paths)

    def known_folders(self):
        return {
            "desktop": self.paths.get("desktop", ""),
            "downloads": self.paths.get("downloads", ""),
            "documents": self.paths.get("documents", ""),
            "pictures": self.paths.get("pictures", ""),
            "music": self.paths.get("music", ""),
            "videos": self.paths.get("videos", ""),
            "objects3d": self.paths.get("objects3d", ""),
        }

    def one_drive_paths(self):
        return [self.paths.get("onedrive", "")]

    def drive_paths(self):
        return [self.paths.get("drive", "")]

    def drive_usage(self, path):
        return (1000, 250, 0.75)

    def drive_label(self, path):
        return "Work (X:)"


class ExplorerResourceCompatTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(sys.argv)

    def tearDown(self):
        self.app.processEvents()

    def _fake_shell_service(self, cfg, base):
        paths = {}
        for name in ("desktop", "downloads", "documents", "pictures", "music", "videos", "objects3d", "onedrive", "drive", "app"):
            path = os.path.join(base, name)
            os.makedirs(path, exist_ok=True)
            paths[name] = path
        service = ShellNavigationService(cfg, SimpleMetadataService())
        service.system_provider = FakeShellProvider(paths)
        return service, paths

    def test_shell_navigation_quick_access_system_first_with_app_dedupe(self):
        with tempfile.TemporaryDirectory(prefix="openlm_shellnav_") as tmp:
            cfg = FakeConfig()
            service, paths = self._fake_shell_service(cfg, tmp)
            cfg.set("quick_access_paths", [paths["downloads"], paths["app"]])

            root = service.quick_access_root()
            child_paths = [child.path for child in root.children]

            self.assertEqual(child_paths[:4], [paths["desktop"], paths["downloads"], paths["documents"], paths["pictures"]])
            self.assertEqual(child_paths.count(paths["downloads"]), 1)
            self.assertIn(paths["app"], child_paths)

    def test_shell_navigation_hidden_nodes_filter_and_restore(self):
        with tempfile.TemporaryDirectory(prefix="openlm_shellhide_") as tmp:
            cfg = FakeConfig()
            service, paths = self._fake_shell_service(cfg, tmp)
            onedrive_id = f"onedrive:{normalize_node_path(paths['onedrive'])}"
            drive_id = f"drive:{paths['drive']}"
            cfg.set("navigation_hidden_nodes", [onedrive_id, drive_id, "network"])

            roots = service.navigation_roots(tmp)
            self.assertNotIn("onedrive", [node.node_type for node in roots])
            self.assertNotIn("network_root", [node.node_type for node in roots])
            this_pc = next(node for node in roots if node.node_type == "this_pc")
            self.assertNotIn("drive", [node.node_type for node in this_pc.children])

            service.set_node_hidden("network", False)
            self.assertNotIn("network", service.hidden_node_ids())

    def test_resource_service_this_pc_returns_grouped_virtual_items(self):
        with tempfile.TemporaryDirectory(prefix="openlm_thispc_") as tmp:
            cfg = FakeConfig()
            service, paths = self._fake_shell_service(cfg, tmp)
            resource_service = ResourceService(None, config_manager=cfg)
            resource_service.shell_navigation = service

            items = resource_service.list_resources(THIS_PC_PATH)

            self.assertTrue(any(item.group_id == "this_pc:folders" for item in items))
            drive = next(item for item in items if item.virtual_kind == "drive")
            self.assertEqual(drive.group_id, "this_pc:drives")
            self.assertEqual(drive.drive_total, 1000)
            self.assertEqual(drive.drive_free, 250)
            self.assertEqual(drive.navigation_node_id, f"drive:{paths['drive']}")

    def test_workbench_this_pc_uses_configured_tiles_view(self):
        pane = WorkbenchPane("1", config_manager=FakeConfig({"this_pc_view_mode": "tiles"}))
        try:
            widget = pane.get_current_resource_widget()
            pane._load_into_widget(widget, THIS_PC_PATH, push_history=False)
            meta = pane._resource_meta(widget)
            self.assertEqual(meta["path"], THIS_PC_PATH)
            self.assertEqual(meta["view_mode"], "tiles")
        finally:
            pane.stop_background_loads()
            pane.close()

    def test_local_navigation_tree_uses_shell_service_root_order_and_hidden_restore_list(self):
        with tempfile.TemporaryDirectory(prefix="openlm_localnav_") as tmp:
            cfg = FakeConfig()
            service, paths = self._fake_shell_service(cfg, tmp)
            cfg.set("navigation_hidden_nodes", ["network"])
            tree = LocalNavigationTree(config_manager=cfg, metadata_service=SimpleMetadataService())
            try:
                tree.navigation_service = service
                tree.load_tree(tmp)
                labels = [tree.tree_widget.topLevelItem(i).text(0) for i in range(tree.tree_widget.topLevelItemCount())]
                self.assertEqual(labels[0], "快速访问")
                self.assertIn("此电脑", labels)
                self.assertIn("项目收藏", labels)
                self.assertNotIn("网络", labels)

                one_drive_item = tree.find_item_by_path(paths["onedrive"])
                self.assertIsNotNone(one_drive_item)
                node = one_drive_item.data(0, Qt.ItemDataRole.UserRole)
                tree._hide_navigation_node(node)
                self.assertIn(f"onedrive:{normalize_node_path(paths['onedrive'])}", cfg.get("navigation_hidden_nodes"))
            finally:
                tree.stop_background_loads()
                tree.close()

    def test_local_navigation_tree_timeout_shows_retry_placeholder(self):
        with tempfile.TemporaryDirectory(prefix="openlm_nav_timeout_") as tmp:
            cfg = FakeConfig({"navigation_expand_timeout_ms": 10})
            parent = os.path.join(tmp, "parent")
            os.makedirs(parent, exist_ok=True)
            os.makedirs(os.path.join(parent, "child"), exist_ok=True)
            tree = LocalNavigationTree(config_manager=cfg, metadata_service=SimpleMetadataService())
            try:
                item = tree._make_item(
                    tree.tree_widget,
                    NavigationNode(node_id="folder:parent", node_type="folder", path=parent, display_name="parent", lazy=True),
                )
                tree._apply_children(item, parent, [], complete=False, elapsed_ms=20.0, reason="timeout")
                self.assertEqual(item.childCount(), 1)
                placeholder = item.child(0)
                self.assertIn("重试加载", placeholder.text(0))
                self.assertEqual(placeholder.data(0, Qt.ItemDataRole.UserRole + 1), "retry_load")
            finally:
                tree.stop_background_loads()
                tree.close()

    def test_local_navigation_tree_empty_and_permission_denied_states_are_consistent(self):
        with tempfile.TemporaryDirectory(prefix="openlm_nav_states_") as tmp:
            cfg = FakeConfig()
            parent = os.path.join(tmp, "parent")
            os.makedirs(parent, exist_ok=True)
            tree = LocalNavigationTree(config_manager=cfg, metadata_service=SimpleMetadataService())
            try:
                item = tree._make_item(
                    tree.tree_widget,
                    NavigationNode(node_id="folder:parent", node_type="folder", path=parent, display_name="parent", lazy=True),
                )
                tree._apply_children(item, parent, [], complete=True, elapsed_ms=1.0, reason="")
                self.assertEqual(item.childCount(), 0)

                tree._apply_children(item, parent, [], complete=False, elapsed_ms=1.0, reason="max_entries")
                self.assertEqual(item.childCount(), 1)
                self.assertIn("结果较多", item.child(0).text(0))
            finally:
                tree.stop_background_loads()
                tree.close()

    def test_normalizes_supported_view_modes(self):
        self.assertEqual(normalize_explorer_view_mode("card"), "large_icons")
        self.assertEqual(normalize_explorer_view_mode("tiles"), "tiles")
        self.assertEqual(normalize_explorer_view_mode("unknown"), "detail")

    def test_new_resource_tab_uses_configured_default_view_mode(self):
        cfg = FakeConfig({"view_mode": "large_icons"})
        pane = WorkbenchPane("1", config_manager=cfg)
        try:
            widget = pane.get_current_resource_widget()
            self.assertIsNotNone(widget)
            self.assertEqual(widget.current_view_mode, "large_icons")
            self.assertEqual(pane._resource_meta(widget)["view_mode"], "large_icons")
        finally:
            pane.stop_background_loads()
            pane.close()

    def test_view_mode_switch_persists_and_seeds_new_tabs(self):
        cfg = FakeConfig({"view_mode": "detail"})
        pane = WorkbenchPane("1", config_manager=cfg)
        with tempfile.TemporaryDirectory(prefix="openlm_view_") as tmp:
            try:
                pane.set_view_mode("tiles")
                self.assertEqual(cfg.get("view_mode"), "tiles")
                widget = pane._create_resource_tab(tmp, load=False, select=False)
                self.assertEqual(widget.current_view_mode, "tiles")
                self.assertEqual(pane._resource_meta(widget)["view_mode"], "tiles")
            finally:
                pane.stop_background_loads()
                pane.close()

    def test_detail_name_column_width_survives_rebuild_and_icon_mode(self):
        cfg = FakeConfig()
        first = FileManagerWidget(config_manager=cfg)
        try:
            first.set_view_mode("detail")
            first.table_view.setColumnWidth(0, 420)
            first._save_column_config()
        finally:
            first.close()

        restored = FileManagerWidget(config_manager=cfg)
        try:
            restored.resize(900, 480)
            restored.set_view_mode("detail")
            restored.load_files([FileItem("C:/tmp/a.txt", "a.txt", 1, datetime.now(), False, ".txt")])
            QTest.qWait(60)
            self.assertEqual(restored.table_view.columnWidth(0), 420)

            restored.set_view_mode("large_icons")
            restored.set_view_mode("detail")
            self.assertEqual(restored.table_view.columnWidth(0), 420)
        finally:
            restored.close()

    def test_local_navigation_ctrl_click_requests_new_tab_only(self):
        tree = LocalNavigationTree(config_manager=FakeConfig())
        try:
            with tempfile.TemporaryDirectory(prefix="openlm_nav_ctrl_") as tmp:
                item = QTreeWidgetItem()
                item.setData(
                    0,
                    Qt.ItemDataRole.UserRole,
                    NavigationNode(node_id="folder:test", node_type="folder", path=tmp, display_name="test"),
                )
                selected = []
                new_tabs = []
                tree.signals.node_selected.connect(selected.append)
                tree.signals.open_in_new_tab_requested.connect(new_tabs.append)

                with patch.object(QApplication, "keyboardModifiers", return_value=Qt.KeyboardModifier.ControlModifier):
                    tree._on_item_clicked(item, 0)
                self.assertEqual(new_tabs, [tmp])
                self.assertEqual(selected, [])

                with patch.object(QApplication, "keyboardModifiers", return_value=Qt.KeyboardModifier.NoModifier):
                    tree._on_item_clicked(item, 0)
                self.assertEqual(selected, [tmp])
        finally:
            tree.stop_background_loads()
            tree.close()

    def test_grid_layout_places_first_two_panes_on_top_row(self):
        container = WorkbenchContainer(config_manager=FakeConfig({"view_mode": "detail"}))
        try:
            with tempfile.TemporaryDirectory(prefix="openlm_grid_order_") as tmp:
                left = os.path.join(tmp, "left")
                right = os.path.join(tmp, "right")
                os.makedirs(left)
                os.makedirs(right)
                container.set_workspace_root(tmp)
                container.restore_state({
                    "layout_mode": "hsplit",
                    "active_pane_index": 1,
                    "panes": [
                        {"mode": "resource", "resource_tabs": [left], "active_resource_index": 0},
                        {"mode": "resource", "resource_tabs": [right], "active_resource_index": 0},
                    ],
                })
                container.set_layout_mode("grid")

                self.assertEqual(os.path.normcase(container.panes[0].get_current_path()), os.path.normcase(left))
                self.assertEqual(os.path.normcase(container.panes[1].get_current_path()), os.path.normcase(right))
                outer = container.layout().itemAt(0).widget()
                self.assertIsInstance(outer, QSplitter)
                self.assertEqual(outer.orientation(), Qt.Orientation.Vertical)
                top = outer.widget(0)
                self.assertIs(top.widget(0), container.panes[0])
                self.assertIs(top.widget(1), container.panes[1])
        finally:
            container.stop_background_loads()
            container.close()

    def test_resource_tab_state_keeps_independent_view_filter_and_pin(self):
        cfg = FakeConfig({"view_mode": "detail"})
        pane = WorkbenchPane("1", config_manager=cfg)
        with tempfile.TemporaryDirectory(prefix="openlm_tab_a_") as a, tempfile.TemporaryDirectory(prefix="openlm_tab_b_") as b:
            try:
                first = pane.get_current_resource_widget()
                pane._resource_meta(first)["path"] = a
                pane._resource_meta(first)["view_mode"] = "detail"
                pane._resource_meta(first)["pinned"] = True
                first.set_current_dir(a)
                first.set_view_mode("detail")
                first.set_folder_filter_text("alpha")

                second = pane._create_resource_tab(b, load=False, select=True)
                pane._resource_meta(second)["view_mode"] = "large_icons"
                second.set_view_mode("large_icons")
                second.set_folder_filter_text("beta")

                state = pane.export_state()
                self.assertEqual(state["active_resource_index"], 1)
                self.assertEqual(state["resource_tabs"], [a, b])
                self.assertEqual(state["resource_tab_settings"][0]["view_mode"], "detail")
                self.assertEqual(state["resource_tab_settings"][0]["filter_text"], "alpha")
                self.assertEqual(state["resource_tab_settings"][0]["filter_config"]["name"], "alpha")
                self.assertTrue(state["resource_tab_settings"][0]["pinned"])
                self.assertEqual(state["resource_tab_settings"][1]["view_mode"], "large_icons")
                self.assertEqual(state["resource_tab_settings"][1]["filter_text"], "beta")
                self.assertEqual(state["resource_tab_settings"][1]["filter_config"]["name"], "beta")
            finally:
                pane.stop_background_loads()
                pane.close()

    def test_resource_tab_filter_menu_helpers_focus_and_clear_filter(self):
        pane = WorkbenchPane("1", config_manager=FakeConfig())
        try:
            widget = pane.get_current_resource_widget()
            pane._focus_resource_tab_filter(widget)
            self.assertFalse(widget.folder_filter_edit.isHidden())
            widget.set_folder_filter_text("needle")
            pane._clear_resource_tab_filter(widget)
            self.assertEqual(widget.get_folder_filter_line_text(), "")
            self.assertEqual(pane._resource_meta(widget)["filter_text"], "")
        finally:
            pane.stop_background_loads()
            pane.close()

    def test_resource_tab_filter_config_applies_exports_and_restores(self):
        pane = WorkbenchPane("1", config_manager=FakeConfig())
        with tempfile.TemporaryDirectory(prefix="openlm_filter_cfg_") as tmp:
            try:
                widget = pane.get_current_resource_widget()
                pane._resource_meta(widget)["path"] = tmp
                config = {"name": "report", "type": "file", "extension": "txt", "show_hidden": True}
                pane._apply_resource_tab_filter_config(widget, config)
                state = pane.export_state()
                settings = state["resource_tab_settings"][0]
                self.assertEqual(settings["filter_text"], "report")
                self.assertEqual(settings["filter_config"]["type"], "file")
                self.assertTrue(settings["filter_config"]["show_hidden"])

                restored = WorkbenchPane("2", config_manager=FakeConfig())
                try:
                    restored.restore_state(state)
                    restored_widget = restored.get_current_resource_widget()
                    restored_meta = restored._resource_meta(restored_widget)
                    self.assertEqual(restored_meta["filter_config"]["name"], "report")
                    self.assertEqual(restored_widget.get_filter_config()["extension"], "txt")
                finally:
                    restored.stop_background_loads()
                    restored.close()
            finally:
                pane.stop_background_loads()
                pane.close()

    def test_resource_tab_state_migrates_legacy_filter_text(self):
        state = ResourceTabState.from_parts("C:/tmp", {"filter_text": "needle"})
        self.assertEqual(state.filter_text, "needle")
        self.assertEqual(state.filter_config["name"], "needle")

    def test_pinned_tab_title_uses_pin_emoji(self):
        pane = WorkbenchPane("1", config_manager=FakeConfig())
        with tempfile.TemporaryDirectory(prefix="openlm_pin_") as tmp:
            try:
                widget = pane.get_current_resource_widget()
                pane._resource_meta(widget)["path"] = tmp
                pane._resource_meta(widget)["pinned"] = True
                title = pane._tab_title_for_widget(widget)
                self.assertTrue(title.startswith("📍 "))
            finally:
                pane.stop_background_loads()
                pane.close()

    def test_resource_tab_color_state_exports_and_restores(self):
        pane = WorkbenchPane("1", config_manager=FakeConfig())
        with tempfile.TemporaryDirectory(prefix="openlm_color_") as tmp:
            try:
                widget = pane.get_current_resource_widget()
                pane._resource_meta(widget)["path"] = tmp
                pane._resource_meta(widget)["tab_bg_color"] = "#ffeeaa"
                pane._resource_meta(widget)["tab_fg_color"] = "#123456"
                state = pane.export_state()
                settings = state["resource_tab_settings"][0]
                self.assertEqual(settings["tab_bg_color"], "#ffeeaa")
                self.assertEqual(settings["tab_fg_color"], "#123456")

                restored = WorkbenchPane("2", config_manager=FakeConfig())
                try:
                    restored.restore_state(state)
                    restored_widget = restored.get_current_resource_widget()
                    meta = restored._resource_meta(restored_widget)
                    self.assertEqual(meta["tab_bg_color"], "#ffeeaa")
                    self.assertEqual(meta["tab_fg_color"], "#123456")
                finally:
                    restored.stop_background_loads()
                    restored.close()
            finally:
                pane.stop_background_loads()
                pane.close()

    def test_resource_tab_group_metadata_exports_and_restores(self):
        pane = WorkbenchPane("1", config_manager=FakeConfig())
        with tempfile.TemporaryDirectory(prefix="openlm_group_state_") as tmp:
            try:
                widget = pane.get_current_resource_widget()
                meta = pane._resource_meta(widget)
                meta["path"] = tmp
                meta["group_id"] = "grp-alpha"
                meta["group_name"] = "Alpha"
                meta["group_bg_color"] = "#abcdef"
                meta["group_fg_color"] = "#112233"
                meta["group_header_pinned"] = True
                state = pane.export_state()
                settings = state["resource_tab_settings"][0]
                self.assertEqual(settings["group_id"], "grp-alpha")
                self.assertEqual(settings["group_name"], "Alpha")
                self.assertEqual(settings["group_bg_color"], "#abcdef")
                self.assertEqual(settings["group_fg_color"], "#112233")
                self.assertTrue(settings["group_header_pinned"])

                restored = WorkbenchPane("2", config_manager=FakeConfig())
                try:
                    restored.restore_state(state)
                    restored_widget = restored.get_current_resource_widget()
                    restored_meta = restored._resource_meta(restored_widget)
                    self.assertEqual(restored_meta["group_id"], "grp-alpha")
                    self.assertEqual(restored_meta["group_name"], "Alpha")
                    self.assertEqual(restored_meta["group_bg_color"], "#abcdef")
                    self.assertEqual(restored_meta["group_fg_color"], "#112233")
                    self.assertTrue(restored_meta["group_header_pinned"])
                finally:
                    restored.stop_background_loads()
                    restored.close()
            finally:
                pane.stop_background_loads()
                pane.close()

    def test_resource_tab_drag_payload_copies_state_between_panes(self):
        source = WorkbenchPane("1", config_manager=FakeConfig())
        target = WorkbenchPane("2", config_manager=FakeConfig())
        with tempfile.TemporaryDirectory(prefix="openlm_drag_") as tmp:
            try:
                widget = source.get_current_resource_widget()
                source._resource_meta(widget)["path"] = tmp
                source._resource_meta(widget)["view_mode"] = "large_icons"
                source._resource_meta(widget)["tab_fg_color"] = "#123456"
                source._resource_meta(widget)["group_id"] = "grp-1"
                source._resource_meta(widget)["group_name"] = "Group 1"
                widget.set_current_dir(tmp)
                widget.set_view_mode("large_icons")
                widget.set_folder_filter_text("alpha")
                payload = source._resource_tab_drag_payload(0)
                target._on_resource_tab_payload_dropped(payload, 0, "copy")
                copied = target.get_current_resource_widget()
                copied_meta = target._resource_meta(copied)
                self.assertEqual(copied_meta["path"], tmp)
                self.assertEqual(copied.current_view_mode, "large_icons")
                self.assertEqual(copied.get_folder_filter_line_text(), "alpha")
                self.assertEqual(copied_meta["tab_fg_color"], "#123456")
                self.assertEqual(copied_meta["group_id"], "grp-1")
                self.assertEqual(copied_meta["group_name"], "Group 1")
            finally:
                source.stop_background_loads()
                target.stop_background_loads()
                source.close()
                target.close()

    def test_group_batch_close_and_close_other_groups(self):
        pane = WorkbenchPane("1", config_manager=FakeConfig())
        with tempfile.TemporaryDirectory(prefix="openlm_group_close_") as d1, tempfile.TemporaryDirectory(prefix="openlm_group_close_") as d2:
            try:
                w1 = pane.get_current_resource_widget()
                pane._resource_meta(w1)["path"] = d1
                pane._resource_meta(w1)["group_id"] = "g1"
                w2 = pane._open_resource_tab(d2, select=False)
                pane._resource_meta(w2)["group_id"] = "g1"
                w3 = pane._open_resource_tab(d1, select=False)
                pane._resource_meta(w3)["group_id"] = "g2"
                pane._close_group_tabs(w1)
                remaining_group_ids = [pane._resource_meta(pane.resource_tabs.widget(i)).get("group_id") for i in range(pane.resource_tabs.count())]
                self.assertIn("g2", remaining_group_ids)
                self.assertLessEqual(remaining_group_ids.count("g1"), 1)
                pane._close_other_groups(w3)
                remaining_group_ids = [pane._resource_meta(pane.resource_tabs.widget(i)).get("group_id") for i in range(pane.resource_tabs.count())]
                self.assertTrue(all(gid == "g2" for gid in remaining_group_ids))
            finally:
                pane.stop_background_loads()
                pane.close()

    def test_drop_action_policy_matches_explorer_rules_and_views_share_it(self):
        cfg = FakeConfig()
        widget = FileManagerWidget(config_manager=cfg)
        try:
            def drive_key(path):
                if not path or ":" not in path:
                    return ""
                return path.split(":", 1)[0].lower() + ":"

            with patch.object(DropActionPolicy, "_drive_key", side_effect=drive_key):
                self.assertEqual(DropActionPolicy.infer(["C:/a.txt"], "C:/target", Qt.KeyboardModifier.NoModifier), "move")
                self.assertEqual(DropActionPolicy.infer(["C:/a.txt"], "D:/target", Qt.KeyboardModifier.NoModifier), "copy")
                self.assertEqual(DropActionPolicy.infer(["C:/a.txt"], "C:/target", Qt.KeyboardModifier.ControlModifier), "copy")
                self.assertEqual(DropActionPolicy.infer(["C:/a.txt"], "D:/target", Qt.KeyboardModifier.ShiftModifier), "move")
                self.assertEqual(DropActionPolicy.infer(["network/share/a"], "C:/target", Qt.KeyboardModifier.NoModifier), "copy")
                self.assertEqual(
                    widget.table_view._infer_drop_action(Qt.KeyboardModifier.NoModifier, ["C:/a.txt"], "C:/target"),
                    widget.list_view._infer_drop_action(Qt.KeyboardModifier.NoModifier, ["C:/a.txt"], "C:/target"),
                )
        finally:
            widget.close()

    def test_inline_rename_delegate_submits_empty_name_for_validation(self):
        widget = FileManagerWidget(config_manager=FakeConfig())
        try:
            item = FileItem("C:/tmp/demo.txt", "demo.txt", 1, datetime.now(), False, ".txt")
            widget.load_files([item])
            committed = []
            widget.signals.inline_rename_requested.connect(lambda old_path, new_name: committed.append((old_path, new_name)))
            index = widget.group_model.index(0, 0)
            editor = QLineEdit()
            editor.setText("")
            widget._file_delegate.setModelData(editor, widget.group_model, index)
            QTest.qWait(20)
            self.assertEqual(committed, [("C:/tmp/demo.txt", "")])
        finally:
            widget.close()

    def test_file_service_allows_case_only_rename(self):
        service = FileService()
        with tempfile.TemporaryDirectory(prefix="openlm_case_rename_") as tmp:
            old_path = os.path.join(tmp, "demo.txt")
            new_path = os.path.join(tmp, "DEMO.txt")
            Path(old_path).write_text("demo", encoding="utf-8")
            self.assertTrue(service.rename_file(old_path, new_path))
            self.assertTrue(os.path.exists(new_path))

    def test_resource_service_invalidates_changed_parent_cache(self):
        service = ResourceService(None)
        with tempfile.TemporaryDirectory(prefix="openlm_resource_cache_") as tmp:
            child = os.path.join(tmp, "a.txt")
            Path(child).write_text("a", encoding="utf-8")
            service.list_resources(tmp)
            self.assertTrue(service._dir_cache)
            service.invalidate_paths([child])
            self.assertFalse(service._dir_cache)

    def test_workbench_pane_refreshes_current_tab_and_marks_hidden_tabs_stale(self):
        pane = WorkbenchPane("1", config_manager=FakeConfig())
        try:
            with tempfile.TemporaryDirectory(prefix="openlm_stale_") as tmp:
                current_dir = os.path.join(tmp, "current")
                hidden_dir = os.path.join(tmp, "hidden")
                os.makedirs(current_dir)
                os.makedirs(hidden_dir)
                current_widget = pane.get_current_resource_widget()
                pane._resource_meta(current_widget)["path"] = current_dir
                pane._resource_meta(current_widget)["loaded"] = True
                hidden_widget = pane._create_resource_tab(hidden_dir, load=False, select=False)
                pane._resource_meta(hidden_widget)["path"] = hidden_dir
                pane._resource_meta(hidden_widget)["loaded"] = True

                refreshed = []
                with patch.object(pane, "_load_into_widget", side_effect=lambda widget, path, push_history=True: refreshed.append(path)):
                    pane.refresh_changed_paths([os.path.join(current_dir, "a.txt"), os.path.join(hidden_dir, "b.txt")])

                self.assertIn(current_dir, refreshed)
                self.assertTrue(pane._resource_meta(hidden_widget)["stale"])
        finally:
            pane.stop_background_loads()
            pane.close()

    def test_last_resource_tab_is_not_removed_by_external_move_completion(self):
        pane = WorkbenchPane("1", config_manager=FakeConfig())
        try:
            pane._on_resource_tab_external_move_completed(0)
            self.assertEqual(pane.resource_tabs.count(), 1)
        finally:
            pane.stop_background_loads()
            pane.close()

    def test_wrapping_tab_bar_uses_compact_width_with_legacy_floor(self):
        bar = WrappingTabBar(tab_width=70)
        try:
            self.assertEqual(bar.tabSizeHint(0).width(), 88)
            bar.set_tab_width(128)
            self.assertEqual(bar.tabSizeHint(0).width(), 128)
        finally:
            bar.close()

    def test_wrapping_tab_bar_adaptively_uses_row_space(self):
        bar = WrappingTabBar(tab_width=128)
        try:
            for idx in range(8):
                bar.addTab(f"Tab {idx}")
            bar.resize(500, 80)
            bar._rebuild_layout()

            first_width = bar.tabRect(0).width()
            self.assertGreaterEqual(first_width, 88)
            self.assertLess(first_width, 128)

            first_row_y = bar.tabRect(0).top()
            first_row = [
                bar.tabRect(i)
                for i in range(bar.count())
                if bar.tabRect(i).top() == first_row_y
            ]
            self.assertEqual(len(first_row), 4)
            used_right = max(rect.x() + rect.width() for rect in first_row)
            self.assertLess(500 - used_right, 88)
            self.assertEqual(bar.tabAt(bar.tabRect(4).center()), 4)
        finally:
            bar.close()

    def test_wrapping_tab_bar_fills_small_row_tail_space(self):
        bar = WrappingTabBar(tab_width=128)
        try:
            for idx in range(6):
                bar.addTab(f"Tab {idx}")
            bar.resize(470, 80)
            bar._rebuild_layout()

            first_row_y = bar.tabRect(0).top()
            first_row = [
                bar.tabRect(i)
                for i in range(bar.count())
                if bar.tabRect(i).top() == first_row_y
            ]
            widths = [rect.width() for rect in first_row]
            self.assertEqual(len(first_row), 3)
            self.assertGreater(widths[0], 128)
            self.assertLessEqual(max(widths) - min(widths), 1)
            used_right = max(rect.x() + rect.width() for rect in first_row)
            self.assertEqual(used_right, 470)
            for idx in range(3):
                self.assertEqual(bar.tabAt(bar.tabRect(idx).center()), idx)
        finally:
            bar.close()

    def test_density_profiles_affect_row_height_tab_height_and_columns(self):
        expected_tab_heights = {"compact": 24, "standard": 28, "comfortable": 32}
        for density in ("compact", "standard", "comfortable"):
            widget = FileManagerWidget(config_manager=FakeConfig({"resource_density": density}))
            bar = WrappingTabBar(tab_width=128)
            try:
                widget.set_view_mode("detail")
                row_height = widget.table_view.verticalHeader().defaultSectionSize()
                min_expected = {"compact": 34, "standard": 34, "comfortable": 36}[density]
                self.assertGreaterEqual(row_height, min_expected)

                widget.set_view_mode("large_icons")
                visible_icons = [
                    col for col in range(widget.table_model.columnCount())
                    if not widget.table_view.isColumnHidden(col)
                ]
                self.assertEqual(visible_icons, [0])

                bar.set_density(density)
                self.assertEqual(bar.tabSizeHint(0).height(), expected_tab_heights[density])
            finally:
                widget.close()
                bar.close()

    def test_column_visibility_matches_explorer_view_modes(self):
        widget = FileManagerWidget(config_manager=FakeConfig())
        try:
            widget.set_view_mode("detail")
            self.assertIs(widget.active_resource_view(), widget.table_view)
            self.assertFalse(widget.table_view.horizontalHeader().isHidden())
            visible_detail = [
                col for col in range(widget.table_model.columnCount())
                if not widget.table_view.isColumnHidden(col)
            ]
            self.assertEqual(visible_detail, [0, 1, 2, 3])

            widget.set_view_mode("large_icons")
            self.assertIs(widget.active_resource_view(), widget.list_view)
            self.assertEqual(widget.list_view.viewMode(), QListView.ViewMode.IconMode)
            self.assertTrue(widget.list_view.isWrapping())
            self.assertTrue(widget.table_view.horizontalHeader().isHidden())
            visible_icons = [
                col for col in range(widget.table_model.columnCount())
                if not widget.table_view.isColumnHidden(col)
            ]
            self.assertEqual(visible_icons, [0])
        finally:
            widget.close()

    def test_column_catalog_uses_stable_explorer_ids(self):
        widget = FileManagerWidget(config_manager=FakeConfig())
        try:
            self.assertEqual(
                [widget.table_model.column_id(i) for i in range(4)],
                ["name", "date_modified", "type", "size"],
            )
            self.assertEqual(widget.table_model.default_column_indexes(), [0, 1, 2, 3])
            common_ids = [
                widget.table_model.column_id(i)
                for i in widget.table_model.common_column_indexes()
            ]
            self.assertEqual(
                common_ids,
                ["name", "date_modified", "type", "size", "date_created", "authors", "tags", "title"],
            )
        finally:
            widget.close()

    def test_icon_view_names_wrap_to_multiple_lines(self):
        widget = FileManagerWidget(config_manager=FakeConfig())
        try:
            widget.set_view_mode("large_icons")
            delegate = widget._list_delegate
            text = "印凯-英小论文-20260421-长文件名示例.docx"
            lines = delegate._wrap_text_lines(widget.list_view.fontMetrics(), text, 120, 4)
            self.assertGreater(len(lines), 1)
            self.assertFalse(lines[0].endswith("..."))
        finally:
            widget.close()

    def test_grouped_icon_view_has_full_width_headers_and_item_tiles(self):
        now = datetime.now()
        widget = FileManagerWidget(config_manager=FakeConfig())
        try:
            widget.set_view_mode("large_icons")
            widget.load_files([
                FileItem("C:/tmp/a.txt", "a.txt", 12, now, False, ".txt"),
                FileItem("C:/tmp/b.txt", "b.txt", 12, now, False, ".txt"),
            ])
            widget.set_group_by("mtime", Qt.SortOrder.AscendingOrder)
            self.assertFalse(widget.list_view.gridSize().isValid())
            option = QStyleOptionViewItem()
            option.rect = QRect(0, 0, 640, 200)
            group_index = widget.group_model.index(widget.group_model.group_header_rows()[0], 0)
            item_index = widget.group_model.index(widget.group_model.group_header_rows()[0] + 1, 0)
            group_hint = widget._list_delegate.sizeHint(option, group_index)
            item_hint = widget._list_delegate.sizeHint(option, item_index)
            self.assertGreaterEqual(group_hint.width(), 640)
            self.assertLess(item_hint.width(), group_hint.width())
        finally:
            widget.close()

    def test_modified_date_grouping_inserts_explorer_headers(self):
        now = datetime.now()
        today = now.replace(hour=12, minute=0, second=0, microsecond=0)
        last_week = today - timedelta(days=today.weekday() + 3)
        widget = FileManagerWidget(config_manager=FakeConfig())
        try:
            widget.load_files([
                FileItem("C:/tmp/today.txt", "today.txt", 12, today, False, ".txt"),
                FileItem("C:/tmp/last_week.txt", "last_week.txt", 12, last_week, False, ".txt"),
            ])
            widget.set_group_by("mtime", Qt.SortOrder.AscendingOrder)
            labels = [
                widget.group_model.data(widget.group_model.index(row, 0), Qt.ItemDataRole.DisplayRole)
                for row in widget.group_model.group_header_rows()
            ]
            self.assertIn("\u4eca\u5929 (1)", labels)
            self.assertIn("\u4e0a\u5468 (1)", labels)
            first_group = widget.group_model.group_header_rows()[0]
            self.assertTrue(widget.group_model.toggle_group_at_row(first_group))
            self.assertLess(widget.group_model.rowCount(), 4)
        finally:
            widget.close()

    def test_modified_date_grouping_has_earlier_this_year_bucket(self):
        now = datetime.now()
        if now.month == 1:
            self.skipTest("Earlier-this-year bucket needs a date before this month in the current year.")
        earlier_this_year = now.replace(month=1, day=2, hour=12, minute=0, second=0, microsecond=0)
        widget = FileManagerWidget(config_manager=FakeConfig())
        try:
            widget.load_files([
                FileItem("C:/tmp/year.txt", "year.txt", 12, earlier_this_year, False, ".txt"),
            ])
            widget.set_group_by("mtime", Qt.SortOrder.AscendingOrder)
            labels = [
                widget.group_model.data(widget.group_model.index(row, 0), Qt.ItemDataRole.DisplayRole)
                for row in widget.group_model.group_header_rows()
            ]
            self.assertIn("\u4eca\u5e74\u65e9\u4e9b\u65f6\u5019 (1)", labels)
        finally:
            widget.close()

    def test_resource_tab_state_exports_sort_and_group(self):
        pane = WorkbenchPane("1", config_manager=FakeConfig({"view_mode": "detail"}))
        try:
            widget = pane.get_current_resource_widget()
            pane.sort_active_resource_by_column(1)
            widget.set_group_by("mtime", Qt.SortOrder.DescendingOrder)
            state = pane.export_state()
            settings = state["resource_tab_settings"][0]
            self.assertEqual(settings["sort_state"], {"column": 1, "order": "desc"})
            self.assertEqual(settings["group_state"]["key"], "mtime")
            self.assertEqual(settings["group_state"]["order"], "desc")
        finally:
            pane.stop_background_loads()
            pane.close()

    def test_explorer_sort_default_order(self):
        pane = WorkbenchPane("1", config_manager=FakeConfig())
        try:
            widget = pane.get_current_resource_widget()
            pane.sort_active_resource_by_column(1)
            header = widget.table_view.horizontalHeader()
            self.assertEqual(header.sortIndicatorSection(), 1)
            self.assertEqual(header.sortIndicatorOrder(), Qt.SortOrder.DescendingOrder)

            pane.sort_active_resource_by_column(0)
            self.assertEqual(header.sortIndicatorSection(), 0)
            self.assertEqual(header.sortIndicatorOrder(), Qt.SortOrder.AscendingOrder)
        finally:
            pane.stop_background_loads()
            pane.close()

    def test_resource_tabs_restore_column_preset_and_widths_after_reopen(self):
        cfg = FakeConfig({"view_mode": "detail"})
        pane = WorkbenchPane("1", config_manager=cfg)
        try:
            w1 = pane.get_current_resource_widget()
            w1.apply_column_preset("minimal")
            w1.table_view.setColumnWidth(0, 333)
            pane._open_resource_tab(os.getcwd(), select=False)
            w2 = pane.resource_tabs.widget(1)
            w2.apply_column_preset("dev")
            w2.table_view.setColumnWidth(0, 444)
            state = pane.export_state()
        finally:
            pane.stop_background_loads()
            pane.close()

        pane2 = WorkbenchPane("2", config_manager=cfg)
        try:
            pane2.restore_state(state)
            rw1 = pane2.resource_tabs.widget(0)
            rw2 = pane2.resource_tabs.widget(1)
            self.assertEqual(rw1.get_column_state().get("preset_id"), "minimal")
            self.assertEqual(rw2.get_column_state().get("preset_id"), "dev")
            self.assertEqual(rw1.table_view.columnWidth(0), 333)
            self.assertEqual(rw2.table_view.columnWidth(0), 444)
        finally:
            pane2.stop_background_loads()
            pane2.close()

    def test_auto_organize_preview_matches_rules_without_moving_files(self):
        cfg = FakeConfig()
        service = AutoOrganizeRuleService(cfg)
        with tempfile.TemporaryDirectory(prefix="openlm_org_") as tmp:
            doc = Path(tmp) / "report.txt"
            image = Path(tmp) / "photo.png"
            doc.write_text("hello", encoding="utf-8")
            image.write_text("png", encoding="utf-8")
            rules = service.save_rules(
                tmp,
                [
                    {
                        "name": "Docs",
                        "priority": 1,
                        "match": {"extensions": "txt,md", "item_type": "file"},
                        "target_folder": "Docs",
                    }
                ],
            )
            preview = service.preview(tmp, rules)
            self.assertEqual(len(preview), 1)
            self.assertEqual(Path(preview[0]["source"]).name, "report.txt")
            self.assertFalse((Path(tmp) / "Docs").exists())
            self.assertTrue(doc.exists())

    def test_file_operation_task_queue_moves_files_and_records_progress(self):
        with tempfile.TemporaryDirectory(prefix="openlm_queue_") as tmp:
            src = Path(tmp) / "a.txt"
            dst = Path(tmp) / "out" / "a.txt"
            src.write_text("hello", encoding="utf-8")
            queue = FileOperationTaskQueue(
                file_service=SimpleFileService(),
                folder_service=SimpleFolderService(),
                metadata_service=SimpleMetadataService(),
            )
            task = queue.enqueue(
                "test",
                "Move test",
                [{"source": str(src), "target": str(dst), "action": "move", "is_dir": False}],
            )
            self.assertTrue(queue.wait_until_idle(3.0))
            self.assertFalse(src.exists())
            self.assertTrue(dst.exists())
            self.assertEqual(task.status, "completed")
            self.assertEqual(task.progress_done, 1)
            self.assertEqual(task.succeeded, 1)


if __name__ == "__main__":
    unittest.main()
