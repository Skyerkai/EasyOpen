from __future__ import annotations

from copy import deepcopy
from datetime import datetime
from uuid import uuid4


CONFIG_KEY = "workbench_layout_presets"
SCHEMA_VERSION = 1


class WorkbenchLayoutPresetService:
    """Persist named middle-workbench layouts in the existing app config."""

    def __init__(self, config_manager=None):
        self.config_manager = config_manager

    def list_presets(self) -> list[dict]:
        raw = self._get_config_value()
        if not isinstance(raw, list):
            return []
        presets = [self._normalize_preset(item) for item in raw if isinstance(item, dict)]
        return [item for item in presets if item]

    def get_preset(self, preset_id: str) -> dict | None:
        preset_id = str(preset_id or "")
        for preset in self.list_presets():
            if preset.get("id") == preset_id:
                return preset
        return None

    def save_preset(self, name: str, workbench_state: dict) -> dict:
        name = (name or "").strip()
        if not name:
            raise ValueError("Preset name is required.")
        state = self.state_from_export(workbench_state)
        now = datetime.now().isoformat(timespec="seconds")
        presets = self.list_presets()
        existing = next((item for item in presets if item.get("name") == name), None)
        if existing is None:
            preset = {
                "schema_version": SCHEMA_VERSION,
                "id": uuid4().hex,
                "name": name,
                "created_at": now,
                "updated_at": now,
                **state,
            }
            presets.append(preset)
        else:
            existing.update(state)
            existing["updated_at"] = now
            existing["schema_version"] = SCHEMA_VERSION
            preset = existing
        self._set_config_value(presets)
        return deepcopy(preset)

    def delete_preset(self, preset_id: str) -> bool:
        preset_id = str(preset_id or "")
        presets = self.list_presets()
        kept = [item for item in presets if item.get("id") != preset_id]
        if len(kept) == len(presets):
            return False
        self._set_config_value(kept)
        return True

    def state_from_export(self, workbench_state: dict) -> dict:
        state = deepcopy(workbench_state or {})
        layout_mode = state.get("layout_mode", "single")
        if layout_mode not in ("single", "hsplit", "vsplit", "grid"):
            layout_mode = "single"
        return {
            "layout_mode": layout_mode,
            "active_pane_index": int(state.get("active_pane_index", 0) or 0),
            "panes": deepcopy(state.get("panes", []) or []),
        }

    def preset_to_state(self, preset: dict) -> dict:
        return self.state_from_export(preset or {})

    def _normalize_preset(self, preset: dict) -> dict:
        name = str(preset.get("name") or "").strip()
        preset_id = str(preset.get("id") or "").strip()
        if not name or not preset_id:
            return {}
        state = self.state_from_export(preset)
        return {
            "schema_version": int(preset.get("schema_version", SCHEMA_VERSION) or SCHEMA_VERSION),
            "id": preset_id,
            "name": name,
            "created_at": str(preset.get("created_at") or ""),
            "updated_at": str(preset.get("updated_at") or ""),
            **state,
        }

    def _get_config_value(self):
        if self.config_manager is None:
            return []
        try:
            return self.config_manager.get(CONFIG_KEY, [])
        except Exception:
            return []

    def _set_config_value(self, value: list[dict]) -> None:
        if self.config_manager is None:
            return
        try:
            self.config_manager.set(CONFIG_KEY, value)
        except Exception:
            pass
