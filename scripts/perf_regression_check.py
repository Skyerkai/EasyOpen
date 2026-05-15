from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from commands.copy_command import CopyCommand
from commands.move_command import MoveCommand
from commands.rename_command import RenameCommand


def run_case() -> dict[str, float]:
    with tempfile.TemporaryDirectory(prefix="openlm_perf_") as tmp:
        root = Path(tmp)
        src = root / "a.txt"
        src.write_text("x" * 1024, encoding="utf-8")

        t0 = time.perf_counter()
        CopyCommand(str(src), str(root / "b.txt")).execute()
        t1 = time.perf_counter()
        MoveCommand(str(root / "b.txt"), str(root / "c.txt")).execute()
        t2 = time.perf_counter()
        RenameCommand(str(root / "c.txt"), str(root / "d.txt")).execute()
        t3 = time.perf_counter()

    return {
        "copy_ms": (t1 - t0) * 1000,
        "move_ms": (t2 - t1) * 1000,
        "rename_ms": (t3 - t2) * 1000,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--baseline", required=True)
    parser.add_argument("--threshold", type=float, default=0.2)
    args = parser.parse_args()

    baseline = json.loads(Path(args.baseline).read_text(encoding="utf-8"))
    current = run_case()

    failed = []
    for key, value in current.items():
        base = float(baseline[key])
        if value > base * (1 + args.threshold):
            failed.append((key, value, base))

    print(json.dumps({"current": current, "baseline": baseline}, indent=2, ensure_ascii=False))
    if failed:
        for key, cur, base in failed:
            print(f"REGRESSION: {key} current={cur:.2f}ms baseline={base:.2f}ms", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
