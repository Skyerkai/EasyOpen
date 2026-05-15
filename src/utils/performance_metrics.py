import json
import time
from contextlib import contextmanager
from pathlib import Path

from utils.runtime_paths import logs_dir


class PerformanceMetrics:
    def __init__(self, config_manager=None):
        self.config_manager = config_manager
        self._starts = {}

    def enabled(self) -> bool:
        if self.config_manager is None:
            return True
        return bool(self.config_manager.get("performance_metrics_enabled", True))

    def start(self, name: str):
        if self.enabled():
            self._starts[name] = time.perf_counter()

    def finish(self, name: str, **fields):
        if not self.enabled():
            return
        started = self._starts.pop(name, None)
        if started is None:
            return
        self.record(name, elapsed_ms=(time.perf_counter() - started) * 1000, **fields)

    def record(self, name: str, **fields):
        if not self.enabled():
            return
        payload = {
            "ts": time.time(),
            "metric": name,
            **fields,
        }
        try:
            path = logs_dir() / "performance_metrics.jsonl"
            with open(path, "a", encoding="utf-8") as f:
                f.write(json.dumps(payload, ensure_ascii=False) + "\n")
        except Exception:
            pass

    @contextmanager
    def measure(self, name: str, **fields):
        self.start(name)
        try:
            yield
        finally:
            self.finish(name, **fields)

    def count(self, name: str, value: int = 1, **fields):
        self.record(name, count=int(value), **fields)
