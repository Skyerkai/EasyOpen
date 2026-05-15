import os
import threading
from typing import Any, List, Optional, Tuple

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QObject, QRunnable, Qt, QThreadPool, Signal

from .file_item import FileItem
from utils.file_system_helper import FileSystemHelper


class _ItemCountDispatcher(QObject):
    """跨线程派发 item_count 结果回主线程，避免在 worker 中触摸 model。"""

    delivered = Signal(str, int)  # path, count

    def __init__(self):
        super().__init__()


_ITEM_COUNT_CACHE: dict = {}
_ITEM_COUNT_INFLIGHT: set = set()
_ITEM_COUNT_LOCK = threading.Lock()
_ITEM_COUNT_DISPATCHER: Optional[_ItemCountDispatcher] = None


def _ensure_item_count_dispatcher() -> Optional[_ItemCountDispatcher]:
    global _ITEM_COUNT_DISPATCHER
    if _ITEM_COUNT_DISPATCHER is not None:
        return _ITEM_COUNT_DISPATCHER
    try:
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance()
        if app is None:
            return None
        _ITEM_COUNT_DISPATCHER = _ItemCountDispatcher()
        _ITEM_COUNT_DISPATCHER.moveToThread(app.thread())
    except Exception:
        _ITEM_COUNT_DISPATCHER = None
    return _ITEM_COUNT_DISPATCHER


class _ItemCountWorker(QRunnable):
    def __init__(self, path: str, dispatcher: _ItemCountDispatcher):
        super().__init__()
        self.setAutoDelete(True)
        self._path = path
        self._dispatcher = dispatcher

    def run(self):
        count = -1
        try:
            with os.scandir(self._path) as it:
                count = sum(1 for _ in it)
        except Exception:
            count = -1
        with _ITEM_COUNT_LOCK:
            if count >= 0:
                _ITEM_COUNT_CACHE[self._path] = count
            _ITEM_COUNT_INFLIGHT.discard(self._path)
        try:
            self._dispatcher.delivered.emit(self._path, int(count))
        except Exception:
            pass


def _request_item_count(path: str, dispatcher: _ItemCountDispatcher) -> Optional[int]:
    """命中缓存返回数值；未命中提交 worker 并返回 None（占位 ``...`` 由 caller 决定）。"""
    if not path:
        return None
    with _ITEM_COUNT_LOCK:
        if path in _ITEM_COUNT_CACHE:
            return _ITEM_COUNT_CACHE[path]
        if path in _ITEM_COUNT_INFLIGHT:
            return None
        _ITEM_COUNT_INFLIGHT.add(path)
    try:
        QThreadPool.globalInstance().start(_ItemCountWorker(path, dispatcher))
    except Exception:
        with _ITEM_COUNT_LOCK:
            _ITEM_COUNT_INFLIGHT.discard(path)
        return None
    return None


def _file_item_signature(file_item: FileItem) -> Tuple:
    """生成 FileItem 用于 dataChanged 判定的轻量签名。

    覆盖在 ``data()`` 中实际显示的字段，避免 Path 对象等不可哈希字段；任何变化都会触发该路径行的 dataChanged。
    """
    try:
        return (
            file_item.real_name or "",
            file_item.display_name or "",
            file_item.is_folder,
            file_item.size or 0,
            file_item.file_type or "",
            file_item.modified_time,
            file_item.created_time,
            file_item.accessed_time,
            file_item.item_count,
            file_item.shell_type_desc or "",
            tuple(sorted((file_item.custom_properties or {}).items())),
            tuple(file_item.tags or []),
            file_item.bundle_enabled,
            file_item.bundle_type or "",
            getattr(file_item, "is_project_favorite", False),
            getattr(file_item, "in_favorite_project_scope", False),
            getattr(file_item, "virtual_kind", ""),
            getattr(file_item, "group_id", ""),
            getattr(file_item, "group_label", ""),
            getattr(file_item, "drive_total", 0),
            getattr(file_item, "drive_free", 0),
            getattr(file_item, "drive_used_ratio", 0.0),
            getattr(file_item, "shell_icon_key", ""),
            getattr(file_item, "navigation_node_id", ""),
        )
    except Exception:
        return (id(file_item),)


def _name_column_display_value(file_item: FileItem) -> str:
    """名称列展示：项目收藏子树内用元数据 display_name，其余用磁盘名。"""
    if getattr(file_item, "in_favorite_project_scope", False):
        return (file_item.display_name or file_item.real_name or os.path.basename(file_item.path or "")).strip()
    return file_item.real_name or os.path.basename(file_item.path or "")


EXPLORER_COLUMN_CATALOG = (
    {"id": "name", "title": "\u540d\u79f0"},
    {"id": "date_modified", "title": "\u4fee\u6539\u65e5\u671f"},
    {"id": "type", "title": "\u7c7b\u578b"},
    {"id": "size", "title": "\u5927\u5c0f"},
    {"id": "date_created", "title": "\u521b\u5efa\u65e5\u671f"},
    {"id": "date_accessed", "title": "\u8bbf\u95ee\u65e5\u671f"},
    {"id": "item_count", "title": "\u9879\u76ee\u6570"},
    {"id": "extension", "title": "\u6269\u5c55\u540d"},
    {"id": "shell_type", "title": "Shell \u7c7b\u578b"},
    {"id": "authors", "title": "\u4f5c\u8005"},
    {"id": "tags", "title": "\u6807\u8bb0"},
    {"id": "title", "title": "\u6807\u9898"},
    {"id": "app.tags", "title": "\u5e94\u7528\u6807\u7b7e"},
    {"id": "app.bundle", "title": "\u7ed3\u6784\u5316\u5305"},
    {"id": "app.favorite", "title": "\u9879\u76ee\u6536\u85cf"},
)
DEFAULT_EXPLORER_COLUMN_IDS = ("name", "date_modified", "type", "size")
EXPLORER_COLUMN_PRESETS = (
    {"id": "general", "title": "General", "column_ids": ("name", "date_modified", "type", "size")},
    {"id": "dev", "title": "Dev", "column_ids": ("name", "date_modified", "type", "size", "extension", "authors", "tags")},
    {"id": "media", "title": "Media", "column_ids": ("name", "date_modified", "type", "size", "date_created", "tags", "title")},
    {"id": "minimal", "title": "Minimal", "column_ids": ("name",)},
)
EXPLORER_COMMON_COLUMN_IDS = (
    "name",
    "date_modified",
    "type",
    "size",
    "date_created",
    "authors",
    "tags",
    "title",
)


def _format_custom_property(value) -> str:
    if value in (None, "", [], {}, ()):
        return ""
    if isinstance(value, (list, tuple, set)):
        return ", ".join(str(item) for item in value if str(item))
    return str(value)


def _file_custom_property(file_item: FileItem, *keys: str) -> str:
    props = getattr(file_item, "custom_properties", None) or {}
    if not isinstance(props, dict):
        return ""
    for key in keys:
        if key in props:
            value = _format_custom_property(props.get(key))
            if value:
                return value
    return ""


class FileTableModel(QAbstractTableModel):
    """Dense resource table model for local-first browsing plus semantic columns."""

    def __init__(self, files: List[FileItem] = None, parent=None):
        super().__init__(parent)
        self._all_files = list(files or [])
        self._files = []
        self._initial_batch_size = 240
        self._batch_size = 1500
        self._columns = list(EXPLORER_COLUMN_CATALOG)
        self._column_id_to_index = {
            column["id"]: index for index, column in enumerate(self._columns)
        }
        self._headers = [column["title"] for column in self._columns]
        # 大目录性能：item_count 异步加载，命中后回写并对该行 emit dataChanged。
        self._lazy_count_enabled = True
        self._lazy_count_dispatcher = _ensure_item_count_dispatcher()
        if self._lazy_count_dispatcher is not None:
            try:
                self._lazy_count_dispatcher.delivered.connect(
                    self._on_item_count_loaded, Qt.QueuedConnection
                )
            except Exception:
                pass

        if self._all_files:
            self._fetch_batch(notify=False)

    def _on_item_count_loaded(self, path: str, count: int):
        if not path or count < 0:
            return
        for row, fi in enumerate(self._files):
            if fi.path == path and fi.is_folder and fi.item_count != count:
                try:
                    fi.item_count = int(count)
                    idx_left = self.index(row, 6)
                    idx_right = self.index(row, 6)
                    self.dataChanged.emit(idx_left, idx_right)
                except Exception:
                    continue
                break

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return len(self._files)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return len(self._headers)

    def flags(self, index: QModelIndex) -> Qt.ItemFlag:
        if not index.isValid():
            return super().flags(index)
        base = super().flags(index)
        if index.column() == 0:
            return base | Qt.ItemFlag.ItemIsEditable
        return base

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid() or index.row() >= len(self._files):
            return None

        file_item = self._files[index.row()]
        column = index.column()

        if role == Qt.ItemDataRole.EditRole:
            if column == 0:
                return file_item.real_name or os.path.basename(file_item.path or "")

        if role == Qt.ItemDataRole.DisplayRole:
            if column == 0:
                return _name_column_display_value(file_item)
            if column == 1:
                return file_item.get_modified_time_str()
            if column == 2:
                return file_item.file_type
            if column == 3:
                return "" if file_item.is_folder else file_item.get_size_str()
            if column == 4:
                return file_item.get_created_time_str()
            if column == 5:
                return file_item.get_accessed_time_str()
            if column == 6:
                if (
                    file_item.is_folder
                    and (file_item.item_count is None or file_item.item_count < 0)
                    and self._lazy_count_enabled
                    and self._lazy_count_dispatcher is not None
                ):
                    cached = _request_item_count(file_item.path or "", self._lazy_count_dispatcher)
                    if cached is not None:
                        file_item.item_count = int(cached)
                        return file_item.get_item_count_str()
                    return "…"
                return file_item.get_item_count_str()
            if column == 7:
                return "" if file_item.is_folder else (file_item.file_type or "").lstrip(".")
            if column == 8:
                return file_item.shell_type_desc or ""
            if column == 9:
                return _file_custom_property(file_item, "authors", "author", "creator")
            if column == 10:
                return _file_custom_property(file_item, "tags", "keywords", "tag")
            if column == 11:
                return _file_custom_property(file_item, "title", "subject")
            if column == 12:
                return ", ".join(file_item.tags or [])
            if column == 13:
                return file_item.bundle_type if file_item.bundle_enabled else ""
            if column == 14:
                return "\u662f" if getattr(file_item, "is_project_favorite", False) else ""

        if role == Qt.ItemDataRole.TextAlignmentRole:
            if column == 3:  # 大小列右对齐
                return Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            return Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter

        return None

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return self._headers[section]
        return None

    def column_id(self, section: int) -> str:
        if 0 <= section < len(self._columns):
            return self._columns[section]["id"]
        return ""

    def column_index(self, column_id: str) -> int:
        return self._column_id_to_index.get(column_id, -1)

    def default_column_indexes(self) -> List[int]:
        indexes = []
        for column_id in DEFAULT_EXPLORER_COLUMN_IDS:
            index = self.column_index(column_id)
            if index >= 0:
                indexes.append(index)
        return indexes

    def common_column_indexes(self) -> List[int]:
        indexes = []
        for column_id in EXPLORER_COMMON_COLUMN_IDS:
            index = self.column_index(column_id)
            if index >= 0:
                indexes.append(index)
        return indexes

    def refresh(self, files: List[FileItem]) -> None:
        """优先增量刷新（path diff + insert/remove/dataChanged）；否则回退到全量 reset。

        增量刷新可以保留 view 的滚动锚点和 selection（proxy/sm 中按行号引用，受 begin/endInsertRows
        和 begin/endRemoveRows 自动迁移）。仅在路径顺序无法对齐为公共子序列时回退到 reset。
        """
        new_files = list(files or [])
        if self._try_incremental_refresh(new_files):
            return
        self.beginResetModel()
        self._all_files = new_files
        self._files = []
        self._fetch_batch(notify=False)
        self.endResetModel()

    def _try_incremental_refresh(self, new_files: List[FileItem]) -> bool:
        """尝试用 insert/remove/dataChanged 完成与 ``new_files`` 的对齐。失败返回 False。

        约束：现有 ``_all_files`` 与 ``new_files`` 在“公共路径”上必须保持相对顺序一致；
        遇到顺序变化（含排序变更）则放弃增量，让上层回退到 reset。
        """
        old_all = self._all_files
        if not old_all and not new_files:
            return True
        # 首次填充或已清空时直接走 reset，便于复用 fetch batching 行为。
        if not old_all or not new_files:
            return False

        old_path_to_idx = {}
        for i, fi in enumerate(old_all):
            p = fi.path or ""
            if not p:
                return False
            if p in old_path_to_idx:
                return False  # 重复路径：放弃增量。
            old_path_to_idx[p] = i

        new_path_to_idx = {}
        for j, fi in enumerate(new_files):
            p = fi.path or ""
            if not p:
                return False
            if p in new_path_to_idx:
                return False
            new_path_to_idx[p] = j

        # 检查公共路径在两侧的相对顺序：必须严格递增，否则视为重排。
        common_old_positions: List[int] = []
        common_new_positions: List[int] = []
        for j, fi in enumerate(new_files):
            p = fi.path or ""
            if p in old_path_to_idx:
                common_old_positions.append(old_path_to_idx[p])
                common_new_positions.append(j)
        if not all(common_old_positions[i] < common_old_positions[i + 1] for i in range(len(common_old_positions) - 1)):
            return False

        # 先对仅出现在 old 中的项进行 removeRows（自后往前以避免索引漂移）。
        keep_in_old = set(common_old_positions)
        loaded_count = len(self._files)
        # 删除范围按连续段聚合；仅对当前已加载到 _files 的下标段触发 begin/endRemoveRows。
        removed_runs: List[Tuple[int, int]] = []
        i = 0
        while i < len(old_all):
            if i in keep_in_old:
                i += 1
                continue
            start = i
            while i < len(old_all) and i not in keep_in_old:
                i += 1
            removed_runs.append((start, i - 1))
        # 自后往前删除。
        for start, end in reversed(removed_runs):
            visible_start = min(start, loaded_count)
            visible_end = min(end, loaded_count - 1)
            if visible_start <= visible_end and visible_start < loaded_count:
                self.beginRemoveRows(QModelIndex(), visible_start, visible_end)
                # 同步 _files 与 _all_files。
                del self._files[visible_start:visible_end + 1]
                del self._all_files[start:end + 1]
                self.endRemoveRows()
                loaded_count = len(self._files)
            else:
                # 段位于尚未加载的尾部 batch，直接更新 _all_files。
                del self._all_files[start:end + 1]
        # 重新计算 old_path → idx（已删除部分使索引偏移）。
        old_path_to_idx = {fi.path: idx for idx, fi in enumerate(self._all_files)}

        # 对仅出现在 new 中的项，按它们在 new_files 中的位置插入到对应槽位。
        # 因为公共路径已严格递增对齐，此时遍历 new_files 即可逐位推进 _all_files 指针。
        old_idx = 0
        insert_runs: List[Tuple[int, List[FileItem]]] = []
        pending: List[FileItem] = []
        pending_pos: Optional[int] = None
        for fi in new_files:
            p = fi.path or ""
            if p in old_path_to_idx:
                if pending:
                    insert_runs.append((pending_pos if pending_pos is not None else old_idx, pending))
                    pending = []
                    pending_pos = None
                old_idx += 1
            else:
                if pending_pos is None:
                    pending_pos = old_idx
                pending.append(fi)
        if pending:
            insert_runs.append((pending_pos if pending_pos is not None else old_idx, pending))

        for pos, items in insert_runs:
            visible_pos = min(pos, loaded_count)
            if pos <= loaded_count:
                self.beginInsertRows(QModelIndex(), visible_pos, visible_pos + len(items) - 1)
                self._all_files[pos:pos] = items
                self._files[visible_pos:visible_pos] = items
                self.endInsertRows()
                loaded_count = len(self._files)
            else:
                # 插入位置在已加载尾部之外：仅写入 _all_files，等 fetchMore 时随 batch 加载。
                self._all_files[pos:pos] = items

        # 最后逐项比较签名，对内容变化的可见行 emit dataChanged，避免无变化路径白白触发刷新。
        new_path_to_item = {fi.path: fi for fi in new_files}
        cols = max(0, self.columnCount() - 1)
        for row in range(min(len(self._files), len(self._all_files))):
            old_fi = self._files[row]
            new_fi = new_path_to_item.get(old_fi.path)
            if new_fi is None:
                continue
            if _file_item_signature(old_fi) != _file_item_signature(new_fi):
                self._files[row] = new_fi
                self._all_files[row] = new_fi
                top_left = self.index(row, 0)
                bottom_right = self.index(row, cols)
                self.dataChanged.emit(top_left, bottom_right)
            else:
                # 即便签名相同，也用最新对象覆盖以避免持有过期引用。
                self._files[row] = new_fi
                self._all_files[row] = new_fi
        return True

    def canFetchMore(self, parent: QModelIndex = QModelIndex()) -> bool:
        return not parent.isValid() and len(self._files) < len(self._all_files)

    def fetchMore(self, parent: QModelIndex = QModelIndex()) -> None:
        if parent.isValid() or not self.canFetchMore(parent):
            return
        self._fetch_batch(notify=True)

    def _fetch_batch(self, notify: bool = False):
        start = len(self._files)
        batch_size = self._initial_batch_size if start == 0 else self._batch_size
        end = min(start + batch_size, len(self._all_files))
        if end <= start:
            return
        if notify:
            self.beginInsertRows(QModelIndex(), start, end - 1)
        next_files = self._all_files[start:end]
        for fi in next_files:
            snap = FileSystemHelper.get_metadata_snapshot(fi.path, tags=list(fi.tags or []))
            if snap is None:
                continue
            fi.size = snap.size
            fi.file_type = fi.file_type or snap.type_name
        self._files.extend(next_files)
        if notify:
            self.endInsertRows()

    def append_files(self, files: List[FileItem]) -> None:
        if not files:
            return
        self._all_files.extend(files)
        self.fetchMore()

    def get_file(self, index: QModelIndex) -> FileItem:
        if not index.isValid() or index.row() >= len(self._files):
            return None
        return self._files[index.row()]
