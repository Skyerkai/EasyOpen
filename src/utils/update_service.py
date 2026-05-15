from __future__ import annotations

import json
import re
import urllib.request
from pathlib import Path
from typing import Dict, Tuple

from utils.app_info import APP_VERSION


def _version_tuple(value: str) -> Tuple[int, ...]:
    parts = [int(item) for item in re.findall(r"\d+", value or "")]
    return tuple(parts or [0])


class UpdateService:
    def __init__(self, config_manager=None):
        self.config_manager = config_manager

    def check_for_updates(self) -> Dict[str, object]:
        manifest_ref = ""
        if self.config_manager is not None:
            manifest_ref = self.config_manager.get("update_manifest_url", "") or ""
        if not manifest_ref:
            return {"status": "not_configured"}
        manifest = self._load_manifest(manifest_ref)
        latest = str(manifest.get("version", "") or "")
        if latest and _version_tuple(latest) > _version_tuple(APP_VERSION):
            return {"status": "available", "version": latest, "url": manifest.get("url", ""), "notes": manifest.get("notes", "")}
        return {"status": "current", "version": APP_VERSION}

    def _load_manifest(self, manifest_ref: str) -> Dict[str, object]:
        if manifest_ref.startswith(("http://", "https://")):
            with urllib.request.urlopen(manifest_ref, timeout=8) as response:
                data = response.read().decode("utf-8")
        else:
            data = Path(manifest_ref).expanduser().read_text(encoding="utf-8")
        loaded = json.loads(data)
        return loaded if isinstance(loaded, dict) else {}
