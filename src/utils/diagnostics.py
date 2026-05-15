from __future__ import annotations

import json
import os
import platform
import uuid
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any

from config.log_config import LogConfig
from utils.app_info import current_app_info
from utils.runtime_paths import logs_dir, user_data_dir

PATH_LIST_KEYS = {
    "quick_access_paths",
    "favorite_project_paths",
    "indexed_paths",
    "recent_workspace_paths",
}


def _summarize_config(config: dict[str, Any]) -> dict[str, Any]:
    summary: dict[str, Any] = {}
    for key, value in config.items():
        if key in PATH_LIST_KEYS and isinstance(value, list):
            summary[key] = {"count": len(value)}
        elif key.endswith("_path") or key.endswith("_dir"):
            summary[key] = bool(value)
        elif key in {"workbench_state"}:
            summary[key] = {"present": bool(value)}
        else:
            summary[key] = value
    return summary


def _diagnostic_meta() -> dict[str, Any]:
    log_cfg = LogConfig()
    return {
        "trace_id": uuid.uuid4().hex,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "log_file": str(log_cfg.log_file()),
    }


def export_diagnostics(config_manager=None, destination_dir: str = "") -> Path:
    app = current_app_info()
    base = Path(destination_dir).expanduser() if destination_dir else user_data_dir() / "diagnostics"
    base.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    target = base / f"openlm-diagnostics-{stamp}.zip"

    config = config_manager.get_all() if config_manager is not None and hasattr(config_manager, "get_all") else {}
    environment = {
        "app": app.__dict__,
        "python": platform.python_version(),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "executable_frozen": bool(getattr(__import__("sys"), "frozen", False)),
        "cwd_exists": os.path.isdir(os.getcwd()),
        "diagnostic": _diagnostic_meta(),
    }

    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("environment.json", json.dumps(environment, indent=2, ensure_ascii=False))
        zf.writestr("config_summary.json", json.dumps(_summarize_config(config), indent=2, ensure_ascii=False))
        log_root = logs_dir()
        if log_root.exists():
            for path in sorted(log_root.glob("*.log"))[-5:]:
                try:
                    zf.write(path, f"logs/{path.name}")
                except Exception:
                    continue
    return target
