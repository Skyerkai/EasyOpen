from __future__ import annotations

import re
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PATTERN = re.compile(r'(QLabel|QPushButton|QCheckBox|QGroupBox|QAction|setWindowTitle|setToolTip)\("([^"]*[\u4e00-\u9fff][^"]*)"')


def main() -> int:
    fail_on_match = "--fail-on-match" in sys.argv
    matches = []
    for path in sorted((ROOT / "src").rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        for lineno, line in enumerate(text.splitlines(), 1):
            if PATTERN.search(line):
                matches.append((path.relative_to(ROOT), lineno, line.strip()))
    for path, lineno, line in matches:
        print(f"{path}:{lineno}: {line}")
    if matches:
        print(f"\nFound {len(matches)} hardcoded UI text candidates.")
    return 1 if matches and fail_on_match else 0


if __name__ == "__main__":
    raise SystemExit(main())
