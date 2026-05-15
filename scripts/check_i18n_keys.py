from __future__ import annotations

import json
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
I18N = ROOT / "resources" / "i18n"


def main() -> int:
    catalogs = {}
    for path in sorted(I18N.glob("*.json")):
        catalogs[path.stem] = set(json.loads(path.read_text(encoding="utf-8")).keys())
    if not catalogs:
        print("No i18n catalogs found.")
        return 1
    all_keys = set().union(*catalogs.values())
    failed = False
    for language, keys in sorted(catalogs.items()):
        missing = sorted(all_keys - keys)
        if missing:
            failed = True
            print(f"{language}: missing {len(missing)} keys")
            for key in missing:
                print(f"  {key}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
