import os
import re
import hashlib
import sqlite3
import threading
import time
from collections import deque
from pathlib import Path
from typing import List, Tuple

from utils.resource_visibility import is_hidden_resource_name
from utils.runtime_paths import indexes_dir

try:
    from watchdog.events import FileSystemEventHandler
    from watchdog.observers import Observer
    WATCHDOG_AVAILABLE = True
except Exception:
    FileSystemEventHandler = object
    Observer = None
    WATCHDOG_AVAILABLE = False


class _IndexEventHandler(FileSystemEventHandler):
    def __init__(self, service):
        super().__init__()
        self.service = service

    def on_created(self, event):
        self.service.request_path_update(event.src_path)

    def on_modified(self, event):
        self.service.request_path_update(event.src_path)

    def on_deleted(self, event):
        self.service.request_path_update(event.src_path, deleted=True)

    def on_moved(self, event):
        self.service.request_path_update(event.src_path, deleted=True)
        self.service.request_path_update(event.dest_path)


class FileIndexService:
    """Background SQLite index for workspace files.

    Search uses SQLite FTS5 when available. Filesystem sync prefers watchdog,
    which uses native Windows ReadDirectoryChangesW on Windows, with a slower
    full-scan fallback when watchdog is not installed.
    """

    def __init__(self, interval_seconds: float = 60.0, metadata_service=None):
        self.interval_seconds = interval_seconds
        self.metadata_service = metadata_service
        self.root_path = ""
        self.db_path = ""
        self._conn = None
        self._lock = threading.RLock()
        self._queue_lock = threading.RLock()
        self._stop_event = threading.Event()
        self._task_event = threading.Event()
        self._cancel_event = threading.Event()
        self._thread = None
        self._generation = 0
        self._task_queue = deque()
        self._observer = None
        self._change_listeners = set()
        self._change_listener_lock = threading.RLock()
        self._io_pause_seconds = 0.003
        self._flush_batch_size = 250
        self._status = {"running": False, "task": "idle", "path": "", "queue_length": 0, "scanned": 0}

    def start(self, root_path: str):
        root_path = os.path.abspath(root_path) if root_path else ""
        if not root_path or not os.path.isdir(root_path):
            return
        if self.root_path == root_path and self._thread and self._thread.is_alive():
            self.request_rescan()
            return
        self.stop()
        if self._thread and self._thread.is_alive():
            return
        self.root_path = root_path
        digest = hashlib.sha1(root_path.encode("utf-8", errors="ignore")).hexdigest()[:16]
        safe_name = re.sub(r"[^A-Za-z0-9_.-]+", "_", os.path.basename(root_path.rstrip(os.sep)) or "root")
        self.db_path = str(indexes_dir() / f"{safe_name}_{digest}.db")
        self._generation += 1
        generation = self._generation
        self._stop_event.clear()
        self._cancel_event.clear()
        if not self._open_database():
            return
        self._start_observer()
        self._thread = threading.Thread(target=self._run, args=(generation,), name="OpenLocalFileIndex", daemon=True)
        self._thread.start()
        self.request_rescan()

    def stop(self):
        self._generation += 1
        self._stop_observer()
        self._stop_event.set()
        self._cancel_event.set()
        self._task_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=0.25)
        thread_still_running = bool(self._thread and self._thread.is_alive())
        if thread_still_running:
            return
        self._thread = None
        acquired = self._lock.acquire(timeout=0.1)
        if not acquired:
            return
        try:
            if self._conn is not None:
                self._conn.close()
                self._conn = None
        finally:
            self._lock.release()

    def request_rescan(self):
        with self._queue_lock:
            self._cancel_event.clear()
            self._task_queue.clear()
            self._task_queue.append(("rescan", self.root_path, False))
            self._update_queue_status_locked()
        self._task_event.set()
        self._notify_change_listeners([self.root_path])

    def request_path_update(self, path: str, deleted: bool = False):
        if not path or self._is_internal_path(path):
            return
        abs_path = os.path.abspath(path)
        with self._queue_lock:
            self._cancel_event.clear()
            self._task_queue.append(("path", abs_path, bool(deleted)))
            self._update_queue_status_locked()
        self._task_event.set()
        self._notify_change_listeners([abs_path, os.path.dirname(abs_path)])

    def add_change_listener(self, callback):
        if callback is None:
            return
        with self._change_listener_lock:
            self._change_listeners.add(callback)

    def remove_change_listener(self, callback):
        with self._change_listener_lock:
            self._change_listeners.discard(callback)

    def _notify_change_listeners(self, paths):
        cleaned = []
        seen = set()
        for path in paths or []:
            if not path:
                continue
            try:
                item = os.path.abspath(path)
            except Exception:
                item = path
            key = os.path.normcase(item)
            if key in seen:
                continue
            seen.add(key)
            cleaned.append(item)
        if not cleaned:
            return
        with self._change_listener_lock:
            listeners = list(self._change_listeners)
        for callback in listeners:
            try:
                callback(list(cleaned))
            except Exception:
                pass

    def cancel(self):
        self._cancel_event.set()
        with self._queue_lock:
            self._task_queue.clear()
            self._update_queue_status_locked()
        self._set_status(running=False, task="canceled", path="", scanned=0)

    def get_status(self):
        with self._queue_lock:
            return dict(self._status)

    def _set_status(self, **fields):
        with self._queue_lock:
            self._status.update(fields)
            self._status["queue_length"] = len(self._task_queue)

    def _update_queue_status_locked(self):
        self._status["queue_length"] = len(self._task_queue)

    def search(self, text: str, limit: int = 200, scope_path: str = "", filter_config: dict = None) -> List[Tuple[str, str, int]]:
        text = (text or "").strip()
        filter_config = filter_config or {}
        has_filters = any(
            filter_config.get(key)
            for key in ("type", "extension", "tags", "bundle_type", "project_category")
        )
        if (not text and not has_filters and not scope_path) or not self.db_path or not os.path.exists(self.db_path):
            return []
        try:
            with sqlite3.connect(self.db_path, timeout=0.25) as conn:
                conn.execute("PRAGMA query_only=ON")
                rows = self._search_fts(conn, text, int(limit), scope_path, filter_config) if text else []
                if rows:
                    return rows
                return self._search_files(conn, text, int(limit), scope_path, filter_config)
        except sqlite3.Error:
            return []

    def _search_fts(self, conn, text: str, limit: int, scope_path: str = "", filter_config: dict = None):
        query = self._to_fts_query(text)
        if not query:
            return []
        where, params = self._build_search_where(scope_path, filter_config or {}, alias="f")
        sql = f"""
            SELECT f.path, f.name, f.is_folder
            FROM files_fts s
            JOIN files f ON f.path = s.path
            WHERE files_fts MATCH ? {where}
            ORDER BY rank, f.is_folder DESC, f.name COLLATE NOCASE
            LIMIT ?
            """
        rows = conn.execute(sql, [query, *params, limit]).fetchall()
        return [(row[0], row[1], int(row[2])) for row in rows]

    def _search_files(self, conn, text: str, limit: int, scope_path: str = "", filter_config: dict = None):
        where, params = self._build_search_where(scope_path, filter_config or {}, alias="")
        text_where = ""
        text_params = []
        if text:
            pattern = f"%{text.lower()}%"
            text_where = " AND (lower(name) LIKE ? OR lower(path) LIKE ? OR lower(tags) LIKE ? OR lower(bundle_summary) LIKE ? OR lower(project_category) LIKE ?)"
            text_params = [pattern, pattern, pattern, pattern, pattern]
        rows = conn.execute(
            f"""
            SELECT path, name, is_folder
            FROM files
            WHERE 1=1 {where} {text_where}
            ORDER BY is_folder DESC, name COLLATE NOCASE
            LIMIT ?
            """,
            [*params, *text_params, limit],
        ).fetchall()
        return [(row[0], row[1], int(row[2])) for row in rows]

    def _field(self, name: str, alias: str = ""):
        return f"{alias}.{name}" if alias else name

    def _build_search_where(self, scope_path: str, filter_config: dict, alias: str = ""):
        clauses = []
        params = []
        if scope_path:
            scope = os.path.abspath(scope_path)
            field = self._field("path", alias)
            clauses.append(f"({field} = ? OR {field} LIKE ?)")
            params.extend([scope, scope + os.sep + "%"])
        file_type = filter_config.get("type", "")
        if file_type in ("文件夹", "folder"):
            clauses.append(f"{self._field('is_folder', alias)} = 1")
        elif file_type in ("文件", "file"):
            clauses.append(f"{self._field('is_folder', alias)} = 0")
        extension = (filter_config.get("extension") or "").strip().lower().lstrip(".")
        if extension:
            clauses.append(f"{self._field('ext', alias)} = ?")
            params.append("." + extension)
        bundle_type = filter_config.get("bundle_type") or ""
        if bundle_type:
            clauses.append(f"{self._field('bundle_type', alias)} = ?")
            params.append(bundle_type)
        tags = (filter_config.get("tags") or "").strip()
        for tag in [item.strip() for item in re.split(r"[,，;；]", tags) if item.strip()]:
            clauses.append(f"{self._field('tags', alias)} LIKE ?")
            params.append(f"%{tag}%")
        project_category = filter_config.get("project_category") or ""
        if project_category:
            clauses.append(f"{self._field('project_category', alias)} = ?")
            params.append(project_category)
        return (" AND " + " AND ".join(clauses)) if clauses else "", params

    def _to_fts_query(self, text: str):
        tokens = [token for token in re.split(r"\W+", text, flags=re.UNICODE) if token]
        if not tokens:
            return ""
        return " ".join(f'"{token}"*' for token in tokens[:8])

    def _open_database(self):
        try:
            with self._lock:
                self._conn = sqlite3.connect(self.db_path, timeout=1.0, check_same_thread=False)
                self._initialize_schema()
            return True
        except sqlite3.Error:
            with self._lock:
                if self._conn is not None:
                    try:
                        self._conn.close()
                    except Exception:
                        pass
                self._conn = None
            return False

    def _initialize_schema(self):
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=NORMAL")
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS files (
                path TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                parent TEXT NOT NULL,
                is_folder INTEGER NOT NULL,
                size INTEGER NOT NULL,
                modified REAL NOT NULL,
                ext TEXT NOT NULL,
                tags TEXT NOT NULL DEFAULT '',
                primary_tag TEXT NOT NULL DEFAULT '',
                bundle_type TEXT NOT NULL DEFAULT '',
                bundle_summary TEXT NOT NULL DEFAULT '',
                project_category TEXT NOT NULL DEFAULT '',
                indexed_at REAL NOT NULL
            )
            """
        )
        self._ensure_columns()
        self._conn.execute("CREATE INDEX IF NOT EXISTS idx_files_name ON files(name)")
        self._conn.execute("CREATE INDEX IF NOT EXISTS idx_files_parent ON files(parent)")
        self._conn.execute("CREATE INDEX IF NOT EXISTS idx_files_ext ON files(ext)")
        self._ensure_fts_table()
        self._rebuild_fts_if_needed()
        self._conn.commit()

    def _ensure_columns(self):
        columns = {row[1] for row in self._conn.execute("PRAGMA table_info(files)").fetchall()}
        additions = {
            "tags": "TEXT NOT NULL DEFAULT ''",
            "primary_tag": "TEXT NOT NULL DEFAULT ''",
            "bundle_type": "TEXT NOT NULL DEFAULT ''",
            "bundle_summary": "TEXT NOT NULL DEFAULT ''",
            "project_category": "TEXT NOT NULL DEFAULT ''",
        }
        for name, ddl in additions.items():
            if name not in columns:
                self._conn.execute(f"ALTER TABLE files ADD COLUMN {name} {ddl}")

    def _ensure_fts_table(self):
        expected = ["name", "path", "parent", "ext", "tags", "primary_tag", "bundle_type", "bundle_summary", "project_category"]
        existing = []
        try:
            existing = [row[1] for row in self._conn.execute("PRAGMA table_info(files_fts)").fetchall()]
        except sqlite3.Error:
            existing = []
        if existing and existing != expected:
            self._conn.execute("DROP TABLE IF EXISTS files_fts")
        self._conn.execute(
            """
            CREATE VIRTUAL TABLE IF NOT EXISTS files_fts
            USING fts5(name, path, parent, ext, tags, primary_tag, bundle_type, bundle_summary, project_category, tokenize='unicode61')
            """
        )

    def _rebuild_fts_if_needed(self):
        try:
            file_count = self._conn.execute("SELECT COUNT(*) FROM files").fetchone()[0]
            fts_count = self._conn.execute("SELECT COUNT(*) FROM files_fts").fetchone()[0]
            if file_count and not fts_count:
                self._conn.execute(
                    """
                    INSERT INTO files_fts(name, path, parent, ext, tags, primary_tag, bundle_type, bundle_summary, project_category)
                    SELECT name, path, parent, ext, tags, primary_tag, bundle_type, bundle_summary, project_category
                    FROM files
                    """
                )
        except sqlite3.Error:
            pass

    def _start_observer(self):
        if not WATCHDOG_AVAILABLE or Observer is None or not self.root_path:
            return
        try:
            self._observer = Observer()
            self._observer.schedule(_IndexEventHandler(self), self.root_path, recursive=True)
            self._observer.daemon = True
            self._observer.start()
        except Exception:
            self._observer = None

    def _stop_observer(self):
        observer = self._observer
        self._observer = None
        if observer is not None:
            try:
                observer.stop()
                observer.join(timeout=0.25)
            except Exception:
                pass

    def _run(self, generation: int):
        self._set_current_thread_background_priority()
        while not self._stop_event.is_set() and generation == self._generation:
            self._task_event.wait(self.interval_seconds)
            self._task_event.clear()
            if self._stop_event.is_set() or generation != self._generation:
                break
            tasks = self._drain_tasks()
            if not tasks:
                self._scan_once(generation)
                continue
            for task_type, path, deleted in tasks:
                if self._stop_event.is_set() or generation != self._generation:
                    break
                if self._cancel_event.is_set():
                    self._set_status(running=False, task="canceled", path="", scanned=0)
                    break
                if task_type == "rescan":
                    self._set_status(running=True, task="rescan", path=path or self.root_path, scanned=0)
                    self._scan_once(generation)
                elif task_type == "path":
                    self._set_status(running=True, task="update", path=path, scanned=0)
                    self._apply_path_update(path, deleted, generation)
            if not self._cancel_event.is_set():
                self._set_status(running=False, task="idle", path="", scanned=0)

    def _drain_tasks(self):
        with self._queue_lock:
            tasks = list(self._task_queue)
            self._task_queue.clear()
            return tasks

    def _apply_path_update(self, path: str, deleted: bool, generation: int):
        if self._conn is None or self._is_internal_path(path):
            return
        if deleted or not os.path.exists(path):
            self._delete_path_prefix(path)
            parent = os.path.dirname(path)
            if parent and os.path.isdir(parent):
                self._scan_directory_level(parent)
        elif os.path.isdir(path):
            self._scan_subtree(path, generation)
            self._scan_directory_level(path)
        else:
            row = self._row_for_path(path, os.path.dirname(path), False, time.time())
            if row:
                self._flush([row])
            parent = os.path.dirname(path)
            if parent and os.path.isdir(parent):
                self._scan_directory_level(parent)

    def _scan_once(self, generation: int):
        if not self.root_path or self._conn is None:
            return
        now = time.time()
        seen = set()
        rows = []
        for current_root, dirs, files in os.walk(self.root_path):
            if self._stop_event.is_set() or self._cancel_event.is_set() or generation != self._generation:
                return
            self._set_status(running=True, task="rescan", path=current_root, scanned=len(seen))
            dirs[:] = [
                name for name in dirs
                if name != ".open_localmanager" and not is_hidden_resource_name(name)
            ]
            for name in dirs:
                path = os.path.join(current_root, name)
                row = self._row_for_path(path, current_root, True, now)
                if row:
                    seen.add(os.path.normcase(os.path.abspath(path)))
                    rows.append(row)
            for name in files:
                if is_hidden_resource_name(name):
                    continue
                path = os.path.join(current_root, name)
                row = self._row_for_path(path, current_root, False, now)
                if row:
                    seen.add(os.path.normcase(os.path.abspath(path)))
                    rows.append(row)
            if len(rows) >= self._flush_batch_size:
                self._flush(rows)
                rows = []
                self._yield_io()
        self._flush(rows)
        self._delete_missing(seen)

    def _scan_subtree(self, root: str, generation: int):
        rows = []
        now = time.time()
        for current_root, dirs, files in os.walk(root):
            if self._stop_event.is_set() or self._cancel_event.is_set() or generation != self._generation:
                return
            self._set_status(running=True, task="update", path=current_root, scanned=len(rows))
            dirs[:] = [name for name in dirs if name != ".open_localmanager" and not is_hidden_resource_name(name)]
            row = self._row_for_path(current_root, os.path.dirname(current_root), True, now)
            if row:
                rows.append(row)
            for name in files:
                if is_hidden_resource_name(name):
                    continue
                path = os.path.join(current_root, name)
                row = self._row_for_path(path, current_root, False, now)
                if row:
                    rows.append(row)
            if len(rows) >= self._flush_batch_size:
                self._flush(rows)
                rows = []
                self._yield_io()
        self._flush(rows)

    def _scan_directory_level(self, folder: str):
        rows = []
        now = time.time()
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    if entry.name == ".open_localmanager" or is_hidden_resource_name(entry.name):
                        continue
                    row = self._row_for_path(entry.path, folder, entry.is_dir(), now)
                    if row:
                        rows.append(row)
        except OSError:
            return
        self._flush(rows)

    def _yield_io(self):
        if self._io_pause_seconds > 0:
            time.sleep(self._io_pause_seconds)

    def _set_current_thread_background_priority(self):
        if os.name != "nt":
            return
        try:
            import ctypes

            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            thread_handle = kernel32.GetCurrentThread()
            thread_mode_background_begin = 0x00010000
            if not kernel32.SetThreadPriority(thread_handle, thread_mode_background_begin):
                thread_priority_lowest = -2
                kernel32.SetThreadPriority(thread_handle, thread_priority_lowest)
        except Exception:
            pass

    def _row_for_path(self, path: str, parent: str, is_folder: bool, indexed_at: float):
        if self._is_internal_path(path):
            return None
        try:
            stat = os.stat(path)
            return (
                os.path.abspath(path),
                os.path.basename(path),
                os.path.abspath(parent),
                1 if is_folder else 0,
                0 if is_folder else int(stat.st_size),
                float(stat.st_mtime),
                "" if is_folder else Path(path).suffix.lower(),
                *self._metadata_fields(path),
                indexed_at,
            )
        except OSError:
            return None

    def _metadata_fields(self, path: str):
        tags = []
        primary_tag = ""
        bundle_type = ""
        bundle_summary = ""
        project_category = ""
        service = self.metadata_service
        if service is None:
            return "", "", "", "", ""
        try:
            record = service.get_record(path, create=False)
            if record is not None:
                tags = list(record.tags or [])
                primary_tag = record.primary_tag or ""
                bundle_type = record.bundle_type or ""
                bundle_summary = self._bundle_summary(record.bundle_payload)
            project_path = self._top_level_project(path)
            if project_path:
                project_record = service.get_record(project_path, create=False)
                if project_record is not None:
                    project_category = project_record.custom_properties.get("project_category", "")
        except Exception:
            pass
        return " ".join(tags), primary_tag, bundle_type, bundle_summary, project_category

    def _bundle_summary(self, payload):
        if not isinstance(payload, dict):
            return ""
        values = []
        summary = payload.get("summary")
        if summary:
            values.append(str(summary))
        for key, value in payload.items():
            if key == "summary" or value in ("", None, [], {}):
                continue
            values.append(str(value))
        return " ".join(values)[:2000]

    def _top_level_project(self, path: str):
        if not self.root_path:
            return ""
        try:
            root = os.path.abspath(self.root_path)
            target = os.path.abspath(path)
            if target == root or not target.startswith(root + os.sep):
                return ""
            first = os.path.relpath(target, root).split(os.sep)[0]
            candidate = os.path.join(root, first)
            return candidate if os.path.isdir(candidate) else ""
        except Exception:
            return ""

    def _flush(self, rows):
        if not rows or self._conn is None:
            return
        with self._lock:
            try:
                self._conn.executemany(
                    """
                    INSERT INTO files(path, name, parent, is_folder, size, modified, ext, tags, primary_tag, bundle_type, bundle_summary, project_category, indexed_at)
                    VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(path) DO UPDATE SET
                        name=excluded.name,
                        parent=excluded.parent,
                        is_folder=excluded.is_folder,
                        size=excluded.size,
                        modified=excluded.modified,
                        ext=excluded.ext,
                        tags=excluded.tags,
                        primary_tag=excluded.primary_tag,
                        bundle_type=excluded.bundle_type,
                        bundle_summary=excluded.bundle_summary,
                        project_category=excluded.project_category,
                        indexed_at=excluded.indexed_at
                    """,
                    rows,
                )
                self._conn.executemany("DELETE FROM files_fts WHERE path = ?", [(row[0],) for row in rows])
                self._conn.executemany(
                    "INSERT INTO files_fts(name, path, parent, ext, tags, primary_tag, bundle_type, bundle_summary, project_category) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    [(row[1], row[0], row[2], row[6], row[7], row[8], row[9], row[10], row[11]) for row in rows],
                )
                self._conn.commit()
            except sqlite3.Error:
                pass

    def _delete_path_prefix(self, path: str):
        path = os.path.abspath(path)
        like_prefix = path + os.sep + "%"
        with self._lock:
            try:
                rows = self._conn.execute(
                    "SELECT path FROM files WHERE path = ? OR path LIKE ?",
                    (path, like_prefix),
                ).fetchall()
                if rows:
                    self._conn.executemany("DELETE FROM files WHERE path = ?", rows)
                    self._conn.executemany("DELETE FROM files_fts WHERE path = ?", rows)
                    self._conn.commit()
            except sqlite3.Error:
                pass

    def _delete_missing(self, seen):
        if self._conn is None:
            return
        with self._lock:
            try:
                existing = self._conn.execute("SELECT path FROM files").fetchall()
                missing = [(path,) for (path,) in existing if os.path.normcase(os.path.abspath(path)) not in seen]
                if missing:
                    self._conn.executemany("DELETE FROM files WHERE path = ?", missing)
                    self._conn.executemany("DELETE FROM files_fts WHERE path = ?", missing)
                    self._conn.commit()
            except sqlite3.Error:
                pass

    def _is_internal_path(self, path: str):
        try:
            parts = Path(path).parts
            return ".open_localmanager" in parts
        except Exception:
            return False
