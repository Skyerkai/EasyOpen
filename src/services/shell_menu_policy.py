import os
import time
from collections import deque


class ShellMenuPolicy:
    """Session policy gate for native shell context menu."""

    SAFE_CLASSIFICATIONS = {"open", "properties", "sendto"}

    def __init__(self, config_manager=None):
        self.config_manager = config_manager
        self._recent = deque(maxlen=8)
        self._session_degraded = False
        self._risk = {}

    def _cfg(self, key, default):
        return self.config_manager.get(key, default) if self.config_manager is not None else default

    def mode(self) -> str:
        value = str(self._cfg("native_shell_menu_mode", "safe") or "safe").strip().lower()
        return value if value in {"safe", "full", "off"} else "safe"

    def timeout_ms(self) -> int:
        try:
            v = int(self._cfg("native_shell_menu_timeout_ms", 1500) or 1500)
        except Exception:
            v = 1500
        return max(600, min(10000, v))

    def should_try_native(self, paths: list[str], selected_count: int = 1):
        m = self.mode()
        if m == "off":
            return False, "mode_off"
        if self._session_degraded and bool(self._cfg("native_shell_menu_auto_fallback", True)):
            return False, "session_degraded"
        if selected_count > 32:
            return False, "too_many_selected"
        for p in paths or []:
            ap = os.path.abspath(p) if p else ""
            if not ap:
                continue
            if ap.startswith("\\\\"):
                return False, "unc_path"
            if len(ap) > 240:
                return False, "long_path"
            if self._risk.get(os.path.normcase(ap), 0) >= 2:
                return False, "path_risky"
        return True, "ok"

    def safe_shell_only(self) -> bool:
        return self.mode() == "safe"

    def begin(self):
        return time.perf_counter()

    def end(self, token, ok=True, had_exception=False, paths=None):
        elapsed_ms = int((time.perf_counter() - token) * 1000)
        timeout = self.timeout_ms()
        unhealthy = had_exception or (not ok) or elapsed_ms > timeout
        self._recent.append(0 if unhealthy else 1)
        if unhealthy and bool(self._cfg("native_shell_menu_auto_fallback", True)):
            self._session_degraded = True
        if unhealthy:
            for p in paths or []:
                ap = os.path.normcase(os.path.abspath(p))
                self._risk[ap] = int(self._risk.get(ap, 0)) + 1
        return unhealthy, elapsed_ms


_POLICY = None


def shell_menu_policy(config_manager=None) -> ShellMenuPolicy:
    global _POLICY
    if _POLICY is None:
        _POLICY = ShellMenuPolicy(config_manager=config_manager)
    elif config_manager is not None and _POLICY.config_manager is None:
        _POLICY.config_manager = config_manager
    return _POLICY
