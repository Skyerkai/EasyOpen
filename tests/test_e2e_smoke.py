import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from commands.copy_command import CopyCommand
from commands.move_command import MoveCommand
from commands.rename_command import RenameCommand
try:
    from PySide6.QtWidgets import QApplication
except Exception:  # pragma: no cover
    QApplication = None
from utils.i18n import I18nManager


class E2ESmokeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if QApplication is None:
            raise unittest.SkipTest("PySide6 not installed")
        cls.app = QApplication.instance() or QApplication(sys.argv)

    def test_startup_switch_dir_and_file_ops_and_language_switch(self):
        self.assertIsNotNone(self.app)
        with tempfile.TemporaryDirectory(prefix="openlm_smoke_") as tmp:
            root = Path(tmp)
            os.chdir(root)

            src = root / "source.txt"
            src.write_text("demo", encoding="utf-8")

            copied = root / "copied.txt"
            moved = root / "moved.txt"
            renamed = root / "renamed.txt"

            self.assertTrue(CopyCommand(str(src), str(copied)).execute())
            self.assertTrue(MoveCommand(str(copied), str(moved)).execute())
            self.assertTrue(RenameCommand(str(moved), str(renamed)).execute())
            self.assertTrue(renamed.exists())

            manager = I18nManager(language="zh_CN")
            self.assertIn("code", manager.available_languages()[0])
            changed = manager.set_language("en_US")
            self.assertTrue(changed)
            _ = manager.tr("app.title")


if __name__ == "__main__":
    unittest.main()
