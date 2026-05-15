from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass
from typing import Callable, Deque, Optional

from PySide6.QtCore import QObject, QTimer


@dataclass
class _ScheduledWork:
    callback: Callable[[], None]
    key: str = ""
    generation: int = 0
    name: str = ""


class UiWorkScheduler(QObject):
    """Small cooperative scheduler for non-critical UI follow-up work.

    It keeps mouse/key event handling responsive by moving expensive but
    deferrable work out of the immediate signal stack and processing it in
    short batches during event-loop idle time.
    """

    def __init__(self, parent=None, metrics=None, budget_ms: int = 7, max_tasks: int = 12):
        super().__init__(parent)
        self.metrics = metrics
        self.budget_ms = max(1, int(budget_ms or 7))
        self.max_tasks = max(1, int(max_tasks or 12))
        self._queue: Deque[_ScheduledWork] = deque()
        self._generations: dict[str, int] = {}
        self._scheduled = False

    def schedule(
        self,
        callback: Callable[[], None],
        *,
        key: str = "",
        delay_ms: int = 0,
        name: str = "",
    ) -> None:
        if not callable(callback):
            return
        generation = 0
        if key:
            generation = self._generations.get(key, 0) + 1
            self._generations[key] = generation
        self._queue.append(_ScheduledWork(callback=callback, key=key, generation=generation, name=name or key))
        self._arm(delay_ms)

    def clear(self, key: Optional[str] = None) -> None:
        if key is None:
            self._queue.clear()
            self._generations.clear()
            return
        self._generations[key] = self._generations.get(key, 0) + 1

    def _arm(self, delay_ms: int = 0) -> None:
        if self._scheduled:
            return
        self._scheduled = True
        QTimer.singleShot(max(0, int(delay_ms or 0)), self._drain)

    def _drain(self) -> None:
        self._scheduled = False
        started = time.perf_counter()
        processed = 0
        while self._queue and processed < self.max_tasks:
            if (time.perf_counter() - started) * 1000 >= self.budget_ms:
                break
            work = self._queue.popleft()
            if work.key and self._generations.get(work.key, 0) != work.generation:
                continue
            task_start = time.perf_counter()
            try:
                work.callback()
            except Exception as exc:
                if self.metrics is not None:
                    self.metrics.record("ui_work_error", task=work.name or work.key, error=str(exc))
            else:
                elapsed_ms = (time.perf_counter() - task_start) * 1000
                if self.metrics is not None and elapsed_ms >= 12:
                    self.metrics.record("ui_work_slow_task", task=work.name or work.key, elapsed_ms=elapsed_ms)
            processed += 1
        if self._queue:
            self._arm(0)
