import os
import time
from dataclasses import dataclass
from threading import Event
from typing import List, Optional, Tuple

from utils.resource_visibility import is_hidden_resource_name


@dataclass
class EnumeratedEntry:
    path: str
    name: str
    is_dir: bool
    stat_result: object = None


class FileEnumerationToken:
    def __init__(self):
        self._event = Event()

    def cancel(self):
        self._event.set()

    def is_cancelled(self) -> bool:
        return self._event.is_set()


def enumerate_directory(
    folder_path: str,
    include_hidden: bool = False,
    dirs_only: bool = False,
    max_entries: Optional[int] = None,
    timeout_ms: Optional[int] = None,
    token: Optional[FileEnumerationToken] = None,
) -> Tuple[List[EnumeratedEntry], bool, float]:
    started = time.perf_counter()
    rows: List[EnumeratedEntry] = []
    complete = True
    if not folder_path or not os.path.isdir(folder_path):
        return rows, True, 0.0

    try:
        with os.scandir(folder_path) as entries:
            for entry in entries:
                elapsed_ms = (time.perf_counter() - started) * 1000
                if token is not None and token.is_cancelled():
                    complete = False
                    break
                if timeout_ms is not None and elapsed_ms > timeout_ms:
                    complete = False
                    break
                if max_entries is not None and len(rows) >= max_entries:
                    complete = False
                    break
                try:
                    name = entry.name
                    if not include_hidden and is_hidden_resource_name(name):
                        continue
                    is_dir = entry.is_dir(follow_symlinks=False)
                    if dirs_only and not is_dir:
                        continue
                    # 仅列目录时不必 stat，显著加快面包屑等场景的枚举。
                    if dirs_only:
                        rows.append(EnumeratedEntry(entry.path, name, is_dir, None))
                    else:
                        stat_result = entry.stat(follow_symlinks=False)
                        rows.append(EnumeratedEntry(entry.path, name, is_dir, stat_result))
                except OSError:
                    continue
    except OSError:
        rows = []
    rows.sort(key=lambda item: (not item.is_dir, item.name.lower()))
    elapsed = (time.perf_counter() - started) * 1000
    return rows, complete, elapsed
