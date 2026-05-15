import base64
import binascii
import html
import os
import shutil
import struct
import sys
import tempfile
import unittest
import urllib.parse
import zlib
from pathlib import Path
from xml.etree import ElementTree as ET

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from PySide6.QtCore import QPointF
from PySide6.QtWidgets import QApplication

from widgets.graph_map_window import DEFAULT_GRAPH_STEM, GRAPH_FOLDER_NAME, GRAPH_SCHEMA_VERSION, GraphMapWindow


class GraphDrawioCompatibilityTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(sys.argv)

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="graph_drawio_test_"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _window(self):
        return GraphMapWindow(str(self.tmp))

    def _sample_mxfile(self, cell_id="svg1", title="Embedded"):
        return (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<mxfile host="app.diagrams.net">'
            f'<diagram id="p1" name="Page-1"><mxGraphModel><root><mxCell id="0"/>'
            f'<mxCell id="1" parent="0"/><mxCell id="{cell_id}" value="{title}" '
            'style="rounded=1;whiteSpace=wrap;html=1;" vertex="1" parent="1">'
            '<mxGeometry x="24" y="32" width="120" height="60" as="geometry"/>'
            '</mxCell></root></mxGraphModel></diagram></mxfile>'
        )

    def _png_chunk(self, kind: bytes, payload: bytes):
        return (
            struct.pack(">I", len(payload))
            + kind
            + payload
            + struct.pack(">I", binascii.crc32(kind + payload) & 0xFFFFFFFF)
        )

    def _write_png_with_ztxt(self, path: Path, keyword: bytes, text: str):
        signature = b"\x89PNG\r\n\x1a\n"
        ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0)
        ztxt = keyword + b"\x00\x00" + zlib.compress(text.encode("utf-8"))
        idat = zlib.compress(b"\x00\xff\xff\xff\x00")
        path.write_bytes(
            signature
            + self._png_chunk(b"IHDR", ihdr)
            + self._png_chunk(b"zTXt", ztxt)
            + self._png_chunk(b"IDAT", idat)
            + self._png_chunk(b"IEND", b"")
        )

    def test_imports_diagrams_net_uncompressed_sample(self):
        fixture = ROOT / "tests" / "fixtures" / "diagrams_net_official_uncompressed.drawio"
        shutil.copyfile(fixture, self.tmp / "project_graph.drawio")
        window = self._window()
        shapes = {node.node_id: node.shape_type for node in window.nodes.values()}
        self.assertIn("容器", shapes.values())
        self.assertIn("椭圆", shapes.values())
        self.assertIn("菱形", shapes.values())
        self.assertIn("云", shapes.values())
        self.assertIn("图片", shapes.values())
        child = window.nodes["child1"]
        self.assertEqual(child.group_id, "container1")
        self.assertAlmostEqual(child.pos().x(), 120)
        self.assertAlmostEqual(child.pos().y(), 140)
        image = window.nodes["image1"]
        self.assertEqual(image.path.replace("\\", "/"), "C:/temp/example.png")
        window.close()

    def test_imports_diagrams_net_compressed_diagram(self):
        model = (
            '<mxGraphModel><root><mxCell id="0"/><mxCell id="1" parent="0"/>'
            '<mxCell id="tri1" value="Triangle" style="triangle;whiteSpace=wrap;html=1;" vertex="1" parent="1">'
            '<mxGeometry x="10" y="20" width="90" height="70" as="geometry"/></mxCell>'
            "</root></mxGraphModel>"
        )
        encoded_xml = urllib.parse.quote(model)
        compressor = zlib.compressobj(wbits=-15)
        compressed = compressor.compress(encoded_xml.encode("utf-8")) + compressor.flush()
        diagram_text = base64.b64encode(compressed).decode("ascii")
        (self.tmp / "project_graph.drawio").write_text(
            f'<?xml version="1.0" encoding="UTF-8"?><mxfile host="app.diagrams.net"><diagram id="c1" name="Compressed">{diagram_text}</diagram></mxfile>',
            encoding="utf-8",
        )
        window = self._window()
        self.assertEqual(window.nodes["tri1"].shape_type, "三角形")
        window.close()

    def test_imports_svg_embedded_drawio_content(self):
        mxfile = self._sample_mxfile("svg_node", "SVG Embedded")
        (self.tmp / "project_graph.drawio.svg").write_text(
            f'<svg xmlns="http://www.w3.org/2000/svg" content="{html.escape(mxfile)}"></svg>',
            encoding="utf-8",
        )
        window = self._window()
        self.assertIn("svg_node", window.nodes)
        self.assertEqual(window.nodes["svg_node"].title, "SVG Embedded")
        window.close()

    def test_imports_png_embedded_drawio_metadata(self):
        self._write_png_with_ztxt(self.tmp / "project_graph.png", b"mxfile", self._sample_mxfile("png_node", "PNG Embedded"))
        window = self._window()
        self.assertIn("png_node", window.nodes)
        self.assertEqual(window.nodes["png_node"].title, "PNG Embedded")
        window.close()

    def test_imports_common_mxgraph_shape_libraries(self):
        mxfile = (
            '<?xml version="1.0" encoding="UTF-8"?><mxfile host="app.diagrams.net">'
            '<diagram id="p1" name="Page-1"><mxGraphModel><root><mxCell id="0"/><mxCell id="1" parent="0"/>'
            '<mxCell id="db" value="Database" style="shape=mxgraph.flowchart.database;" vertex="1" parent="1">'
            '<mxGeometry x="0" y="0" width="120" height="70" as="geometry"/></mxCell>'
            '<mxCell id="decision" value="Decision" style="shape=mxgraph.flowchart.decision;" vertex="1" parent="1">'
            '<mxGeometry x="140" y="0" width="120" height="70" as="geometry"/></mxCell>'
            '<mxCell id="aws" value="AWS" style="shape=mxgraph.aws4.resourceIcon;" vertex="1" parent="1">'
            '<mxGeometry x="280" y="0" width="120" height="70" as="geometry"/></mxCell>'
            '</root></mxGraphModel></diagram></mxfile>'
        )
        (self.tmp / "project_graph.drawio").write_text(mxfile, encoding="utf-8")
        window = self._window()
        self.assertEqual(window.nodes["db"].shape_type, "圆柱")
        self.assertEqual(window.nodes["decision"].shape_type, "菱形")
        self.assertEqual(window.nodes["aws"].shape_type, "图片")
        window.close()

    def test_imports_downloaded_jgraph_official_example(self):
        fixture = ROOT / "tests" / "fixtures" / "jgraph_official_WorkflowFlowchart.xml"
        shutil.copyfile(fixture, self.tmp / "project_graph.drawio")
        window = self._window()
        self.assertGreater(len(window.nodes), 0)
        self.assertGreater(len(window.edges), 0)
        self.assertEqual(window.pages[0]["name"], "Page-1")
        window.close()

    def test_imports_jgraph_official_samples_batch(self):
        fixtures = sorted((ROOT / "tests" / "fixtures").glob("jgraph_official_*.xml"))
        self.assertGreaterEqual(len(fixtures), 4)
        for fixture in fixtures:
            with self.subTest(fixture=fixture.name):
                shutil.copyfile(fixture, self.tmp / "project_graph.drawio")
                window = self._window()
                self.assertGreater(len(window.nodes) + len(window.edges), 0)
                window.close()
                (self.tmp / "project_graph.drawio").unlink(missing_ok=True)

    def test_export_writes_drawio_links_and_relative_container_coordinates(self):
        project_file = self.tmp / "image.png"
        project_file.write_bytes(base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/p9sAAAAASUVORK5CYII="))
        window = self._window()
        container = window.add_shape_node("容器", QPointF(100, 100))
        container.set_size(320, 220)
        child = window.add_path_node(str(project_file), QPointF(180, 160))
        window.update_container_membership(child)
        window.save()

        tree = ET.parse(window.drawio_path)
        cells = {cell.get("id"): cell for cell in tree.findall(".//mxCell")}
        child_cell = cells[child.node_id]
        self.assertEqual(child_cell.get("parent"), container.node_id)
        self.assertTrue(child_cell.get("link", "").startswith("file:///"))
        self.assertEqual(child_cell.get("openlm_link_kind"), "file")
        self.assertEqual(child_cell.get("openlm_relative_path"), "image.png")
        self.assertIn("openlm_binding", child_cell.attrib)
        geo = child_cell.find("mxGeometry")
        self.assertAlmostEqual(float(geo.get("x")), 80)
        self.assertAlmostEqual(float(geo.get("y")), 60)
        self.assertIn("shape=image", child_cell.get("style", ""))
        window.close()

    def test_export_svg_and_png_embed_drawio_metadata(self):
        window = self._window()
        node = window.add_shape_node("圆角矩形", QPointF(80, 90))
        node.set_title("Embedded Export")
        svg_target = self.tmp / "graph_export.svg"
        png_target = self.tmp / "graph_export.png"
        window.export_graph_file(str(svg_target))
        window.export_graph_file(str(png_target))

        svg_data = window._load_drawio(str(svg_target))
        png_data = window._load_drawio(str(png_target))
        self.assertEqual(svg_data["pages"][0]["nodes"][0]["title"], "Embedded Export")
        self.assertEqual(png_data["pages"][0]["nodes"][0]["title"], "Embedded Export")
        window.close()

    def test_project_relative_paths_are_exported_and_resolved_on_import(self):
        docs_dir = self.tmp / "docs"
        docs_dir.mkdir()
        project_file = docs_dir / "note.md"
        project_file.write_text("# Note", encoding="utf-8")
        window = self._window()
        node = window.add_path_node(str(project_file), QPointF(40, 60))
        window.save()
        window.close()

        bundle_drawio = self.tmp / GRAPH_FOLDER_NAME / f"{DEFAULT_GRAPH_STEM}.drawio"
        self.assertTrue(bundle_drawio.is_file())
        tree = ET.parse(bundle_drawio)
        cell = tree.find(f'.//mxCell[@id="{node.node_id}"]')
        self.assertEqual(cell.get("openlm_relative_path"), "docs/note.md")
        cell.set("openlm_path", "Z:/missing/note.md")
        tree.write(bundle_drawio, encoding="utf-8", xml_declaration=True)

        imported = self._window()
        self.assertEqual(Path(imported.nodes[node.node_id].path), project_file)
        imported.close()

    def test_migrates_legacy_json_schema(self):
        legacy = {
            "nodes": [{"id": "n1", "path": "", "title": "Old", "x": 1, "y": 2}],
            "edges": [],
            "relation_types": {"关联": "#123456"},
        }
        (self.tmp / ".open_localmanager").mkdir()
        (self.tmp / ".open_localmanager" / "graph_map.json").write_text(
            __import__("json").dumps(legacy, ensure_ascii=False),
            encoding="utf-8",
        )
        window = self._window()
        data = window._serialize()
        self.assertEqual(data["schema_version"], GRAPH_SCHEMA_VERSION)
        self.assertEqual(len(data["pages"]), 1)
        self.assertIn("关联", data["relation_types"])
        self.assertIn("n1", window.nodes)
        window.close()

    def test_save_after_legacy_load_writes_under_graph_folder(self):
        legacy = {
            "nodes": [{"id": "n1", "path": "", "title": "M", "x": 0, "y": 0}],
            "edges": [],
            "relation_types": {},
        }
        (self.tmp / ".open_localmanager").mkdir()
        (self.tmp / ".open_localmanager" / "graph_map.json").write_text(
            __import__("json").dumps(legacy, ensure_ascii=False),
            encoding="utf-8",
        )
        window = self._window()
        self.assertTrue(getattr(window, "_loaded_from_legacy_paths", False))
        window.save()
        bundle_drawio = self.tmp / GRAPH_FOLDER_NAME / f"{DEFAULT_GRAPH_STEM}.drawio"
        bundle_json = self.tmp / GRAPH_FOLDER_NAME / f"{DEFAULT_GRAPH_STEM}.graph.json"
        self.assertTrue(bundle_drawio.is_file())
        self.assertTrue(bundle_json.is_file())
        window.close()


if __name__ == "__main__":
    unittest.main()
