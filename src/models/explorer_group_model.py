from __future__ import annotations

from collections import OrderedDict
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt


GROUP_HEADER_ROLE = int(Qt.ItemDataRole.UserRole) + 301
GROUP_KEY_ROLE = int(Qt.ItemDataRole.UserRole) + 302
GROUP_COLLAPSED_ROLE = int(Qt.ItemDataRole.UserRole) + 303
GROUP_ITEM_INDEX_ROLE = int(Qt.ItemDataRole.UserRole) + 304
GROUP_FIRST_ITEM_ROLE = int(Qt.ItemDataRole.UserRole) + 305


_LABEL_NONE = ""
_LABEL_TODAY = "\u4eca\u5929"
_LABEL_YESTERDAY = "\u6628\u5929"
_LABEL_EARLIER_THIS_WEEK = "\u672c\u5468\u65e9\u4e9b\u65f6\u5019"
_LABEL_LAST_WEEK = "\u4e0a\u5468"
_LABEL_EARLIER_THIS_MONTH = "\u672c\u6708\u65e9\u4e9b\u65f6\u5019"
_LABEL_EARLIER_THIS_YEAR = "\u4eca\u5e74\u65e9\u4e9b\u65f6\u5019"
_LABEL_EARLIER = "\u66f4\u65e9"
_LABEL_FOLDERS = "\u6587\u4ef6\u5939"
_LABEL_FILES = "\u6587\u4ef6"
_LABEL_UNSPECIFIED = "\u672a\u6307\u5b9a"
_LABEL_SMALL = "\u5c0f"
_LABEL_MEDIUM = "\u4e2d"
_LABEL_LARGE = "\u5927"
_LABEL_HUGE = "\u8d85\u5927"


class ExplorerGroupModel(QAbstractTableModel):
    """Presentation model that inserts Explorer-like group header rows.

    The source model remains responsible for filtering and sorting. This model
    only groups the already-visible rows so grouping and sorting stay separate.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._source_model = None
        self._group_key = ""
        self._group_order = Qt.SortOrder.AscendingOrder
        self._collapsed_groups = set()
        self._entries: List[Dict[str, Any]] = []

    def setSourceModel(self, source_model):
        if self._source_model is source_model:
            return
        if self._source_model is not None:
            for signal_name in (
                "modelReset",
                "layoutChanged",
                "rowsInserted",
                "rowsRemoved",
                "dataChanged",
            ):
                try:
                    getattr(self._source_model, signal_name).disconnect(self._reset_from_source)
                except Exception:
                    pass
        self.beginResetModel()
        self._source_model = source_model
        if self._source_model is not None:
            for signal_name in (
                "modelReset",
                "layoutChanged",
                "rowsInserted",
                "rowsRemoved",
                "dataChanged",
            ):
                try:
                    getattr(self._source_model, signal_name).connect(self._reset_from_source)
                except Exception:
                    pass
        self._rebuild_entries()
        self.endResetModel()

    def sourceModel(self):
        return self._source_model

    def set_group_by(self, key: str, order: Qt.SortOrder = Qt.SortOrder.AscendingOrder):
        normalized = (key or "").strip().lower()
        if normalized in ("none", "no", "off"):
            normalized = ""
        if normalized == "modified":
            normalized = "mtime"
        if normalized not in ("", "name", "mtime", "type", "size", "virtual_group"):
            normalized = ""
        if self._group_key == normalized and self._group_order == order:
            return
        self.beginResetModel()
        self._group_key = normalized
        self._group_order = order
        self._rebuild_entries()
        self.endResetModel()

    def group_key(self) -> str:
        return self._group_key

    def group_order(self) -> Qt.SortOrder:
        return self._group_order

    def collapsed_groups(self) -> List[str]:
        return sorted(self._collapsed_groups)

    def set_collapsed_groups(self, groups):
        self.beginResetModel()
        self._collapsed_groups = {str(g) for g in (groups or []) if str(g)}
        self._rebuild_entries()
        self.endResetModel()

    def _reset_from_source(self, *_args):
        self.beginResetModel()
        self._rebuild_entries()
        self.endResetModel()

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._entries)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        if parent.isValid() or self._source_model is None:
            return 0
        try:
            return self._source_model.columnCount()
        except Exception:
            return 0

    def flags(self, index: QModelIndex) -> Qt.ItemFlag:
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        entry = self._entry(index)
        if not entry:
            return Qt.ItemFlag.NoItemFlags
        if entry["kind"] == "group":
            return Qt.ItemFlag.ItemIsEnabled
        source_index = self.map_to_source_index(index)
        if source_index.isValid() and self._source_model is not None:
            return self._source_model.flags(source_index)
        return Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        entry = self._entry(index)
        if not entry:
            return None
        if role == GROUP_HEADER_ROLE:
            return entry["kind"] == "group"
        if role == GROUP_KEY_ROLE and entry["kind"] == "group":
            return entry.get("group_id", "")
        if role == GROUP_COLLAPSED_ROLE and entry["kind"] == "group":
            return entry.get("group_id", "") in self._collapsed_groups
        if role == GROUP_ITEM_INDEX_ROLE and entry["kind"] == "item":
            return int(entry.get("group_item_index", -1))
        if role == GROUP_FIRST_ITEM_ROLE and entry["kind"] == "item":
            return int(entry.get("group_item_index", -1)) == 0
        if entry["kind"] == "group":
            if role == Qt.ItemDataRole.DisplayRole and index.column() == 0:
                return entry.get("label", "")
            if role == Qt.ItemDataRole.TextAlignmentRole:
                return Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
            return None
        source_index = self.map_to_source_index(index)
        if not source_index.isValid() or self._source_model is None:
            return None
        return self._source_model.data(source_index, role)

    def headerData(
        self,
        section: int,
        orientation: Qt.Orientation,
        role: int = Qt.ItemDataRole.DisplayRole,
    ) -> Any:
        if self._source_model is None:
            return None
        return self._source_model.headerData(section, orientation, role)

    def sort(self, column: int, order: Qt.SortOrder = Qt.SortOrder.AscendingOrder):
        if self._source_model is not None:
            self._source_model.sort(column, order)
        self._reset_from_source()

    def is_group_header(self, index: QModelIndex) -> bool:
        entry = self._entry(index)
        return bool(entry and entry["kind"] == "group")

    def group_id_for_index(self, index: QModelIndex) -> str:
        entry = self._entry(index)
        return str(entry.get("group_id", "")) if entry else ""

    def toggle_group_at_row(self, row: int) -> bool:
        if row < 0 or row >= len(self._entries):
            return False
        entry = self._entries[row]
        if entry.get("kind") != "group":
            return False
        group_id = str(entry.get("group_id", ""))
        if not group_id:
            return False
        self.beginResetModel()
        if group_id in self._collapsed_groups:
            self._collapsed_groups.remove(group_id)
        else:
            self._collapsed_groups.add(group_id)
        self._rebuild_entries()
        self.endResetModel()
        return True

    def map_to_source_index(self, index: QModelIndex) -> QModelIndex:
        if self._source_model is None or not index.isValid():
            return QModelIndex()
        entry = self._entry(index)
        if not entry or entry.get("kind") != "item":
            return QModelIndex()
        return self._source_model.index(int(entry["source_row"]), index.column())

    def file_item_for_index(self, index: QModelIndex):
        source_index = self.map_to_source_index(index)
        if not source_index.isValid() or self._source_model is None:
            return None
        model = self._source_model
        if hasattr(model, "file_item_for_index"):
            return model.file_item_for_index(source_index)
        if hasattr(model, "mapToSource") and hasattr(model, "sourceModel"):
            mapped = model.mapToSource(source_index)
            source = model.sourceModel()
            if hasattr(source, "get_file"):
                return source.get_file(mapped)
        if hasattr(model, "get_file"):
            return model.get_file(source_index)
        return None

    def group_header_rows(self) -> List[int]:
        return [idx for idx, entry in enumerate(self._entries) if entry.get("kind") == "group"]

    def _entry(self, index: QModelIndex) -> Optional[Dict[str, Any]]:
        if not index.isValid():
            return None
        row = index.row()
        if row < 0 or row >= len(self._entries):
            return None
        return self._entries[row]

    def _rebuild_entries(self):
        self._entries = []
        source = self._source_model
        if source is None:
            return
        try:
            row_count = source.rowCount()
        except Exception:
            row_count = 0
        if not self._group_key:
            self._entries = [{"kind": "item", "source_row": row} for row in range(row_count)]
            return

        groups: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
        for row in range(row_count):
            index = source.index(row, 0)
            file_item = self._file_item_for_source_index(index)
            label, group_id, rank = self._group_for_file_item(file_item)
            bucket = groups.get(group_id)
            if bucket is None:
                bucket = {"label": label, "group_id": group_id, "rank": rank, "rows": []}
                groups[group_id] = bucket
            bucket["rows"].append(row)

        ordered_groups = sorted(groups.values(), key=self._group_sort_key)
        if self._group_order == Qt.SortOrder.DescendingOrder:
            ordered_groups.reverse()
        for group in ordered_groups:
            group_id = str(group["group_id"])
            rows = list(group["rows"])
            self._entries.append(
                {
                    "kind": "group",
                    "label": f"{group['label']} ({len(rows)})",
                    "group_id": group_id,
                }
            )
            if group_id in self._collapsed_groups:
                continue
            for item_index, source_row in enumerate(rows):
                self._entries.append({
                    "kind": "item",
                    "source_row": source_row,
                    "group_id": group_id,
                    "group_item_index": item_index,
                })

    def _group_sort_key(self, group: Dict[str, Any]) -> Tuple:
        rank = group.get("rank")
        label = str(group.get("label", "")).casefold()
        if isinstance(rank, (int, float)):
            return (rank, label)
        return (10_000, label)

    def _file_item_for_source_index(self, index: QModelIndex):
        if self._source_model is None or not index.isValid():
            return None
        model = self._source_model
        if hasattr(model, "mapToSource") and hasattr(model, "sourceModel"):
            mapped = model.mapToSource(index)
            source = model.sourceModel()
            if hasattr(source, "get_file"):
                return source.get_file(mapped)
        if hasattr(model, "get_file"):
            return model.get_file(index)
        return None

    def _group_for_file_item(self, file_item) -> Tuple[str, str, Any]:
        if file_item is None:
            return _LABEL_UNSPECIFIED, "missing", 10_000
        if self._group_key == "mtime":
            return self._mtime_group(file_item)
        if self._group_key == "virtual_group":
            label = getattr(file_item, "group_label", "") or _LABEL_UNSPECIFIED
            group_id = getattr(file_item, "group_id", "") or "virtual:unspecified"
            rank = {"this_pc:folders": 0, "this_pc:drives": 1, "this_pc:network": 2}.get(group_id, 99)
            return str(label), str(group_id), rank
        if self._group_key == "type":
            label = _LABEL_FOLDERS if getattr(file_item, "is_folder", False) else (
                getattr(file_item, "shell_type_desc", "") or getattr(file_item, "file_type", "") or _LABEL_FILES
            )
            group_id = "type:" + str(label).casefold()
            return str(label), group_id, str(label).casefold()
        if self._group_key == "size":
            return self._size_group(file_item)
        if self._group_key == "name":
            name = (
                getattr(file_item, "display_name", "")
                or getattr(file_item, "real_name", "")
                or getattr(file_item, "name", "")
                or ""
            ).strip()
            first = name[:1].upper() if name else "#"
            if not first.isalnum():
                first = "#"
            return first, "name:" + first.casefold(), first.casefold()
        return _LABEL_NONE, "", 0

    def _mtime_group(self, file_item) -> Tuple[str, str, int]:
        mt = getattr(file_item, "modified_time", None)
        if not isinstance(mt, datetime):
            return _LABEL_UNSPECIFIED, "mtime:missing", 99
        now = datetime.now()
        today = now.replace(hour=0, minute=0, second=0, microsecond=0)
        item_day = mt.replace(hour=0, minute=0, second=0, microsecond=0)
        if item_day >= today:
            return _LABEL_TODAY, "mtime:today", 0
        if item_day == today - timedelta(days=1):
            return _LABEL_YESTERDAY, "mtime:yesterday", 1
        week_start = today - timedelta(days=today.weekday())
        if item_day >= week_start:
            return _LABEL_EARLIER_THIS_WEEK, "mtime:this_week", 2
        last_week_start = week_start - timedelta(days=7)
        if item_day >= last_week_start:
            return _LABEL_LAST_WEEK, "mtime:last_week", 3
        month_start = today.replace(day=1)
        if item_day >= month_start:
            return _LABEL_EARLIER_THIS_MONTH, "mtime:this_month", 4
        year_start = today.replace(month=1, day=1)
        if item_day >= year_start:
            return _LABEL_EARLIER_THIS_YEAR, "mtime:this_year", 5
        return _LABEL_EARLIER, "mtime:earlier", 6

    def _size_group(self, file_item) -> Tuple[str, str, int]:
        if getattr(file_item, "is_folder", False):
            return _LABEL_FOLDERS, "size:folders", 0
        size = int(getattr(file_item, "size", 0) or 0)
        if size < 1024 * 1024:
            return _LABEL_SMALL, "size:small", 1
        if size < 128 * 1024 * 1024:
            return _LABEL_MEDIUM, "size:medium", 2
        if size < 1024 * 1024 * 1024:
            return _LABEL_LARGE, "size:large", 3
        return _LABEL_HUGE, "size:huge", 4
