from __future__ import annotations


class FeatureGateService:
    """Commercial feature switches with permissive defaults.

    Empty config means every existing feature remains available. Future paid or
    enterprise capabilities can opt into explicit gates without changing callers.
    """

    def __init__(self, config_manager=None, license_service=None):
        self.config_manager = config_manager
        self.license_service = license_service

    def is_enabled(self, feature_id: str) -> bool:
        gates = self.config_manager.get("feature_gates", {}) if self.config_manager is not None else {}
        if isinstance(gates, dict) and feature_id in gates:
            return bool(gates.get(feature_id))
        return True

    def set_enabled(self, feature_id: str, enabled: bool) -> None:
        if self.config_manager is None or not feature_id:
            return
        gates = self.config_manager.get("feature_gates", {}) or {}
        gates[str(feature_id)] = bool(enabled)
        self.config_manager.set("feature_gates", gates)
