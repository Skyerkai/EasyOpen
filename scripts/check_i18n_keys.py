from __future__ import annotations

import json
import re
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
I18N = ROOT / "resources" / "i18n"


def main() -> int:
    catalogs = {}
    values = {}
    for path in sorted(I18N.glob("*.json")):
        raw = json.loads(path.read_text(encoding="utf-8"))
        catalogs[path.stem] = set(raw.keys())
        values[path.stem] = raw
    if not catalogs:
        print("No i18n catalogs found.")
        return 1
    all_keys = set().union(*catalogs.values())
    failed = False
    for language, keys in sorted(catalogs.items()):
        missing = sorted(all_keys - keys)
        orphan = sorted(keys - set.intersection(*(v for k, v in catalogs.items() if k != language))) if len(catalogs) > 1 else []
        if missing:
            failed = True
            print(f"{language}: missing {len(missing)} keys")
            for key in missing:
                print(f"  {key}")
        if orphan:
            failed = True
            print(f"{language}: orphan {len(orphan)} keys")
            for key in orphan:
                print(f"  {key}")
    placeholder_re = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}")
    for key in sorted(all_keys):
        placeholder_sets = {}
        for language in sorted(catalogs):
            value = values[language].get(key)
            if isinstance(value, str):
                placeholder_sets[language] = set(placeholder_re.findall(value))
        if not placeholder_sets:
            continue
        baseline = None
        for lang, pset in placeholder_sets.items():
            if baseline is None:
                baseline = pset
            elif pset != baseline:
                failed = True
                print(f"{key}: placeholder mismatch")
                for row_lang, row_pset in sorted(placeholder_sets.items()):
                    print(f"  {row_lang}: {sorted(row_pset)}")
                break
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
