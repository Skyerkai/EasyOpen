from __future__ import annotations

import json
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
THEMES = ROOT / "resources" / "icons"


def main() -> int:
    failed = False
    for theme_dir in sorted(path for path in THEMES.iterdir() if path.is_dir()):
        manifest = theme_dir / "manifest.json"
        if not manifest.exists():
            print(f"{theme_dir.name}: missing manifest.json")
            failed = True
            continue
        data = json.loads(manifest.read_text(encoding="utf-8"))
        if data.get("id") != theme_dir.name:
            print(f"{theme_dir.name}: manifest id mismatch")
            failed = True
    default = THEMES / "default"
    for required in ("app_logo.svg", "new_folder.svg", "settings_center.svg", "file_types/folder.svg", "file_types/file.svg"):
        if not (default / required).exists():
            print(f"default: missing {required}")
            failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
