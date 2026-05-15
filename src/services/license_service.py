from __future__ import annotations


class LicenseService:
    """Local license facade prepared for future commercial distribution.

    The current application keeps all existing functionality unlocked. This
    service only provides a stable surface for later license validation.
    """

    def __init__(self, config_manager=None):
        self.config_manager = config_manager

    def current_license(self) -> dict:
        data = self.config_manager.get("license", {}) if self.config_manager is not None else {}
        if isinstance(data, dict) and data:
            result = dict(data)
        else:
            result = {"tier": "local", "status": "unlocked", "valid": True}
        result.setdefault("valid", True)
        result.setdefault("status", "unlocked")
        result.setdefault("tier", "local")
        return result

    def has_feature(self, feature_id: str) -> bool:
        return True
