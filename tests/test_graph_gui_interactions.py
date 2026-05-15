import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from widgets.graph_map_window import GraphMapWindow, RibbonGroupFrame


class GraphGuiInteractionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(sys.argv)

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="graph_gui_test_")
        self.window = GraphMapWindow(self.tmp)
        self.window.show()
        self.app.processEvents()

    def tearDown(self):
        self.window.close()

    def test_ribbon_groups_can_be_reordered_by_drag(self):
        groups = self.window.findChildren(RibbonGroupFrame)
        self.assertGreaterEqual(len(groups), 2)
        first = groups[0]
        row = first._ribbon_layout
        original_index = row.indexOf(first)
        QTest.mousePress(first, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(12, 12))
        QTest.mouseMove(first, QPoint(100, 12), delay=20)
        QTest.mouseRelease(first, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(100, 12))
        self.assertGreater(row.indexOf(first), original_index)

    def test_minimap_can_resize_and_center_view(self):
        minimap = self.window.minimap
        before = minimap.size()
        QTest.mousePress(minimap, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(minimap.width() - 4, minimap.height() - 4))
        QTest.mouseMove(minimap, QPoint(minimap.width() + 36, minimap.height() + 24), delay=20)
        QTest.mouseRelease(minimap, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(minimap.width() + 36, minimap.height() + 24))
        self.assertGreaterEqual(minimap.width(), before.width())
        self.assertGreaterEqual(minimap.height(), before.height())

    def test_edge_endpoint_can_rebind_to_another_node(self):
        source = self.window.add_shape_node("矩形", QPointF(0, 0))
        target = self.window.add_shape_node("矩形", QPointF(220, 0))
        replacement = self.window.add_shape_node("矩形", QPointF(220, 180))
        edge = self.window.create_edge(source, target, push_undo=False)
        edge._drag_endpoint = "target"
        edge._points[-1] = replacement.scene_center()
        edge._rebind_endpoint(replacement.scene_center())
        self.assertIs(edge.target, replacement)
        self.assertNotIn(edge, target.edges)
        self.assertIn(edge, replacement.edges)

    def test_drag_zoom_container_and_page_switch_release_flow(self):
        node = self.window.add_shape_node("矩形", QPointF(0, 0))
        self.app.processEvents()
        start = self.window.view.mapFromScene(node.scene_center())
        QTest.mousePress(self.window.view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start)
        QTest.mouseMove(self.window.view.viewport(), start + QPoint(88, 44), delay=30)
        QTest.mouseRelease(self.window.view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start + QPoint(88, 44))
        self.app.processEvents()
        self.assertGreaterEqual(node.pos().x(), 60)

        before_zoom = self.window.view._zoom
        self.window.view.zoom_by(1.25)
        self.assertGreater(self.window.view._zoom, before_zoom)

        container = self.window.add_shape_node("容器", QPointF(-40, -40))
        container.set_size(260, 180)
        node.setPos(QPointF(40, 40))
        self.window.update_container_membership(node)
        self.assertEqual(node.group_id, container.node_id)

        self.window.add_page()
        self.assertEqual(self.window.current_page_index, 1)
        self.window.page_combo.setCurrentIndex(0)
        self.app.processEvents()
        self.assertEqual(self.window.current_page_index, 0)


if __name__ == "__main__":
    unittest.main()
