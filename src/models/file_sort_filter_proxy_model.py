import locale
import re
from datetime import datetime, timedelta
from fnmatch import fnmatch
from PySide6.QtCore import QSortFilterProxyModel, QModelIndex

from models.file_table_model import _name_column_display_value


_SIZE_UNIT_MULT = {
    "": 1,
    "B": 1,
    "K": 1024,
    "KB": 1024,
    "M": 1024 ** 2,
    "MB": 1024 ** 2,
    "G": 1024 ** 3,
    "GB": 1024 ** 3,
    "T": 1024 ** 4,
    "TB": 1024 ** 4,
}


def _parse_size_token(token: str):
    """Parse ``>1MB`` / ``<=500K`` / ``=42`` into ``(op, bytes)`` or None."""
    if not token:
        return None
    m = re.match(r"^\s*(>=|<=|>|<|=|==)?\s*([\d.]+)\s*([A-Za-z]*)\s*$", token)
    if not m:
        return None
    op, num, unit = m.groups()
    op = op or ">="
    if op == "==":
        op = "="
    try:
        value = float(num)
    except ValueError:
        return None
    mult = _SIZE_UNIT_MULT.get(unit.upper(), None)
    if mult is None:
        return None
    return op, value * mult


def _parse_relative_days(token: str):
    """Parse ``7d`` / ``today`` / ``>=2024-01-01`` 等的简易表示，返回 ``(op, datetime)`` 或 None。"""
    if not token:
        return None
    s = token.strip().lower()
    if s == "today":
        start = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
        return ">=", start
    m = re.match(r"^(>=|<=|>|<|=|==)?\s*(\d+)\s*d$", s)
    if m:
        op, num = m.groups()
        op = op or ">="
        if op == "==":
            op = "="
        try:
            n = int(num)
        except ValueError:
            return None
        target = datetime.now() - timedelta(days=n)
        # ``mtime:7d`` 期望「最近 7 天」→ 文件 mtime >= 7天前
        if not op or op in ("=", ">="):
            return ">=", target
        return op, target
    m = re.match(r"^(>=|<=|>|<|=|==)?\s*(\d{4})-(\d{1,2})-(\d{1,2})$", s)
    if m:
        op, y, mo, d = m.groups()
        op = op or ">="
        if op == "==":
            op = "="
        try:
            target = datetime(int(y), int(mo), int(d))
        except ValueError:
            return None
        return op, target
    return None


def _compare(op: str, lhs, rhs) -> bool:
    if op == ">":
        return lhs > rhs
    if op == ">=":
        return lhs >= rhs
    if op == "<":
        return lhs < rhs
    if op == "<=":
        return lhs <= rhs
    return lhs == rhs


def _split_csv(text: str) -> list[str]:
    return [item.strip() for item in re.split(r"[,，;；]", text or "") if item.strip()]


def parse_filter_query(text: str):
    """解析查询字符串为结构化字典。

    支持以下记号（空格分隔，与 Explorer 直觉一致）：
        - ``foo`` → 名称包含 foo
        - ``"foo bar"`` → 名称包含 ``foo bar``（带空格）
        - ``*.md`` / ``*.tar.gz`` → glob 名称匹配
        - ``ext:md`` 或 ``ext:md,pdf`` → 扩展名集合
        - ``tag:work`` → 标签匹配（支持子标签）
        - ``size:>1MB`` / ``size:<=500k`` → 大小范围
        - ``mtime:7d`` / ``mtime:today`` / ``mtime:>=2024-01-01`` → 修改时间
        - ``is:folder`` / ``is:file`` → 类型筛选
        - ``-foo`` → 排除关键字（NOT）
        - ``bundle:work`` → 包类型匹配
    """
    if not text:
        return {"raw": "", "tokens": []}
    tokens = []
    # 简单分词：保留双引号内整体
    parts = re.findall(r'"[^"]*"|\S+', text)
    for raw in parts:
        if raw.startswith('"') and raw.endswith('"') and len(raw) >= 2:
            tokens.append({"kind": "name", "value": raw[1:-1].strip(), "negate": False})
            continue
        negate = False
        if raw.startswith("-") and len(raw) > 1:
            negate = True
            raw = raw[1:]
        if not raw:
            continue
        lower = raw.lower()
        if ":" in raw:
            key, value = raw.split(":", 1)
            key = key.strip().lower()
            value = value.strip()
            if not value:
                tokens.append({"kind": "unknown", "raw": raw, "negate": negate, "reason": "empty"})
                continue
            if key in ("ext", "type"):
                exts = [v.strip().lstrip(".").lower() for v in re.split(r"[,，]", value) if v.strip()]
                if exts:
                    tokens.append({"kind": "ext", "exts": exts, "negate": negate})
                continue
            if key == "tag":
                tokens.append({"kind": "tag", "value": value, "negate": negate})
                continue
            if key == "size":
                parsed = _parse_size_token(value)
                if parsed is not None:
                    tokens.append({"kind": "size", "op": parsed[0], "bytes": parsed[1], "negate": negate})
                else:
                    tokens.append({"kind": "unknown", "raw": raw, "negate": negate, "reason": "size"})
                continue
            if key in ("mtime", "modified"):
                parsed = _parse_relative_days(value)
                if parsed is not None:
                    tokens.append({"kind": "mtime", "op": parsed[0], "ts": parsed[1], "negate": negate})
                else:
                    tokens.append({"kind": "unknown", "raw": raw, "negate": negate, "reason": "mtime"})
                continue
            if key in ("ctime", "created"):
                parsed = _parse_relative_days(value)
                if parsed is not None:
                    tokens.append({"kind": "ctime", "op": parsed[0], "ts": parsed[1], "negate": negate})
                else:
                    tokens.append({"kind": "unknown", "raw": raw, "negate": negate, "reason": "ctime"})
                continue
            if key == "is":
                v = value.lower()
                if v in ("folder", "dir", "directory"):
                    tokens.append({"kind": "is", "value": "folder", "negate": negate})
                elif v in ("file",):
                    tokens.append({"kind": "is", "value": "file", "negate": negate})
                else:
                    tokens.append({"kind": "unknown", "raw": raw, "negate": negate, "reason": "is"})
                continue
            if key == "bundle":
                tokens.append({"kind": "bundle", "value": value, "negate": negate})
                continue
            # 未知前缀：当作普通名称 token
            tokens.append({"kind": "unknown", "raw": raw, "negate": negate, "reason": "prefix"})
            continue
        if "*" in raw or "?" in raw:
            tokens.append({"kind": "glob", "value": lower, "negate": negate})
            continue
        tokens.append({"kind": "name", "value": raw, "negate": negate})
    return {"raw": text, "tokens": tokens}


def _ensure_collate_locale() -> None:
    if getattr(_ensure_collate_locale, "_done", False):
        return
    for loc in ("", "zh_CN.UTF-8", "Chinese_China.utf8", "Chinese_China.936"):
        try:
            if loc:
                locale.setlocale(locale.LC_COLLATE, loc)
            else:
                locale.setlocale(locale.LC_COLLATE, "")
            break
        except Exception:
            continue
    _ensure_collate_locale._done = True


_SORT_KEY_CACHE: dict = {}
_SORT_KEY_CACHE_MAX = 8192
LARGE_DATASET_ROWS = 20000


def _explorer_name_sort_key(name: str) -> str:
    """与中文 Windows 资源管理器接近的名称排序键（区域 + 大小写折叠）。

    大目录排序时该函数在 ``lessThan`` 中被高频调用，``locale.strxfrm`` 较慢，按 name 缓存
    结果显著降低 N log N 排序耗时；缓存上限 ``_SORT_KEY_CACHE_MAX``，到顶时整体清空。
    """
    s = (name or "").strip()
    if not s:
        return ""
    cached = _SORT_KEY_CACHE.get(s)
    if cached is not None:
        return cached
    _ensure_collate_locale()
    try:
        key = locale.strxfrm(s.casefold())
    except Exception:
        key = s.casefold()
    if len(_SORT_KEY_CACHE) >= _SORT_KEY_CACHE_MAX:
        _SORT_KEY_CACHE.clear()
    _SORT_KEY_CACHE[s] = key
    return key


class FileSortFilterProxyModel(QSortFilterProxyModel):
    """资源浏览器排序/过滤模型（V0.3.6：标签树父级聚合筛选）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._filter_text = ""
        self._filter_query = {"raw": "", "tokens": []}
        self._show_hidden = False
        self._filter_folders = False
        self._filter_files = False
        self._tags_filter = []
        self._bundle_type_filter = ""
        self._extension_filter = ""
        self._type_filter = "all"
        self._size_filter = None
        self._modified_filter = None
        self._created_filter = None
        self._shell_type_filter = ""
        self._case_sensitive = False
        self._sort_mode = "name"
        self._quick_chip_only_folders = False
        self._quick_chip_only_files = False
        self._quick_chip_with_tags = False
        self._quick_chip_with_bundle = False
        self._quick_chip_recent_days = 0
        self._degrade_mode = False

    def set_filter_text(self, text: str):
        self._filter_text = text.strip()
        self._filter_query = parse_filter_query(self._filter_text)
        self.invalidateFilter()

    def set_sort_mode(self, column: int, order):
        """统一排序入口，兼容右键菜单调用。"""
        try:
            col = int(column)
        except Exception:
            col = 0
        self.sort(max(0, col), order)

    def get_filter_query(self) -> dict:
        return dict(self._filter_query) if isinstance(self._filter_query, dict) else {"raw": "", "tokens": []}

    def set_quick_chips(
        self,
        only_folders: bool = False,
        only_files: bool = False,
        with_tags: bool = False,
        with_bundle: bool = False,
        recent_days: int = 0,
    ):
        """Quick chip 状态改变后触发一次 invalidate。chips 与名称/语法过滤是 ``AND`` 关系。"""
        self._quick_chip_only_folders = bool(only_folders)
        self._quick_chip_only_files = bool(only_files)
        self._quick_chip_with_tags = bool(with_tags)
        self._quick_chip_with_bundle = bool(with_bundle)
        self._quick_chip_recent_days = max(0, int(recent_days or 0))
        self.invalidateFilter()

    def set_show_hidden(self, show: bool):
        self._show_hidden = show
        self.invalidateFilter()

    def set_filter_folders(self, filter_folders: bool):
        self._filter_folders = filter_folders
        self.invalidateFilter()

    def set_filter_files(self, filter_files: bool):
        self._filter_files = filter_files
        self.invalidateFilter()

    def _set_filter_config_legacy(self, config: dict):
        self._extension_filter = config.get('extension', '').strip()
        self._case_sensitive = bool(config.get('case_sensitive', False))
        tag_text = config.get('tags', '').strip()
        self._tags_filter = [item.strip() for item in re.split(r'[,，]', tag_text) if item.strip()]
        self._bundle_type_filter = config.get('bundle_type', '').strip()
        self._sort_mode = config.get('sort_mode', 'name') or 'name'
        self.invalidateFilter()

    def set_filter_config(self, config: dict):
        config = config or {}
        self._filter_text = str(config.get("name") or "").strip()
        self._filter_query = parse_filter_query(self._filter_text)
        self._extension_filter = str(config.get("extension") or "").strip()
        self._case_sensitive = bool(config.get("case_sensitive", False))
        self._tags_filter = _split_csv(str(config.get("tags") or "").strip())
        self._bundle_type_filter = str(config.get("bundle_type") or "").strip()
        self._sort_mode = str(config.get("sort_mode") or "name").strip() or "name"
        self._show_hidden = bool(config.get("show_hidden", self._show_hidden))
        type_value = str(config.get("type") or "all").strip().lower()
        if type_value in ("folder", "folders", "dir", "directory", "文件夹"):
            self._type_filter = "folder"
        elif type_value in ("file", "files", "文件"):
            self._type_filter = "file"
        else:
            self._type_filter = "all"
        self._size_filter = _parse_size_token(str(config.get("size") or "").strip())
        self._modified_filter = _parse_relative_days(str(config.get("modified") or config.get("mtime") or "").strip())
        self._created_filter = _parse_relative_days(str(config.get("created") or config.get("ctime") or "").strip())
        self._shell_type_filter = str(config.get("shell_type") or "").strip()
        self.invalidateFilter()

    def _norm(self, value: str) -> str:
        return value if self._case_sensitive else value.lower()

    def _natural_key(self, value: str):
        value = value or ""
        cache = getattr(self, "_natural_key_cache", None)
        if cache is None:
            cache = {}
            self._natural_key_cache = cache
        cached = cache.get(value)
        if cached is not None:
            return cached
        parts = re.split(r"(\d+)", value.lower())
        key = tuple(int(part) if part.isdigit() else part for part in parts)
        if len(cache) > 8192:
            cache.clear()
        cache[value] = key
        return key

    def _tag_matches(self, current_tags, target_tag: str) -> bool:
        target = self._norm(target_tag)
        for tag in current_tags:
            norm_tag = self._norm(tag)
            if norm_tag == target or norm_tag.startswith(target + '/'):
                return True
        return False

    def _token_matches(self, token: dict, file_item) -> bool:
        kind = token.get("kind")
        real_name = (file_item.real_name or "").strip()
        display_name = (file_item.display_name or file_item.name or "").strip()
        haystack = f"{self._norm(display_name)} {self._norm(real_name)}"
        if kind == "name":
            value = self._norm(token.get("value", ""))
            return bool(value) and value in haystack
        if kind == "glob":
            patt = token.get("value", "")
            return bool(patt) and (
                fnmatch(real_name.lower(), patt) or fnmatch(display_name.lower(), patt)
            )
        if kind == "ext":
            if file_item.is_folder:
                return False
            exts = [e.lower() for e in token.get("exts", []) if e]
            cur = (file_item.file_type or "").lstrip(".").lower()
            return cur in exts
        if kind == "tag":
            return self._tag_matches(list(file_item.tags or []), token.get("value", ""))
        if kind == "size":
            if file_item.is_folder:
                return False
            return _compare(token.get("op", ">="), int(file_item.size or 0), float(token.get("bytes", 0)))
        if kind == "mtime":
            mt = file_item.modified_time
            if not isinstance(mt, datetime):
                return False
            return _compare(token.get("op", ">="), mt, token.get("ts"))
        if kind == "ctime":
            ct = file_item.created_time
            if not isinstance(ct, datetime):
                return False
            return _compare(token.get("op", ">="), ct, token.get("ts"))
        if kind == "is":
            value = token.get("value")
            if value == "folder":
                return bool(file_item.is_folder)
            if value == "file":
                return not file_item.is_folder
            return True
        if kind == "bundle":
            return (file_item.bundle_type or "").lower() == (token.get("value", "")).lower()
        return True

    def _refresh_perf_mode(self):
        source_model = self.sourceModel()
        total = source_model.rowCount() if source_model is not None else 0
        self._degrade_mode = total >= LARGE_DATASET_ROWS

    def filterAcceptsRow(self, source_row: int, source_parent: QModelIndex) -> bool:
        source_model = self.sourceModel()
        if not source_model:
            return False
        if source_row == 0:
            self._refresh_perf_mode()

        index = source_model.index(source_row, 0, source_parent)
        if not index.isValid():
            return False

        file_item = source_model.get_file(index)
        if not file_item:
            return False

        real_name = (file_item.real_name or "").strip()

        if not self._show_hidden and real_name.startswith('.'):
            return False
        if self._type_filter == "folder" and not file_item.is_folder:
            return False
        if self._type_filter == "file" and file_item.is_folder:
            return False
        if self._filter_folders and file_item.is_folder:
            return False
        if self._filter_files and not file_item.is_folder:
            return False

        # Quick chip 过滤（AND 关系）
        if self._quick_chip_only_folders and not file_item.is_folder:
            return False
        if self._quick_chip_only_files and file_item.is_folder:
            return False
        if self._quick_chip_with_tags and not (file_item.tags or file_item.primary_tag):
            return False
        if self._quick_chip_with_bundle and not file_item.bundle_enabled:
            return False
        if self._quick_chip_recent_days > 0:
            mt = file_item.modified_time
            if not isinstance(mt, datetime):
                return False
            cutoff = datetime.now() - timedelta(days=self._quick_chip_recent_days)
            if mt < cutoff:
                return False

        # 解析后的查询语法（每个 token AND 关系；带 ``-`` 的 token 取反）
        tokens = (self._filter_query or {}).get("tokens", [])
        if self._degrade_mode:
            # 大数据集降级：高代价 token 改为后台补偿（当前先跳过保证交互）。
            tokens = [tok for tok in tokens if tok.get("kind") not in ("tag", "mtime", "ctime", "size")]
        for tok in tokens:
            try:
                ok = self._token_matches(tok, file_item)
            except Exception:
                ok = False
            if tok.get("negate"):
                ok = not ok
            if not ok:
                return False

        # 旧式过滤面板字段保持兼容（与 chips/语法 是 AND）
        if self._extension_filter and not file_item.is_folder:
            suffixes = [item.strip().lstrip('.') for item in re.split(r'[,，]', self._extension_filter) if item.strip()]
            current_suffix = file_item.file_type.lstrip('.').lower()
            if suffixes and current_suffix not in [item.lower() for item in suffixes]:
                return False
        if self._size_filter is not None:
            if file_item.is_folder:
                return False
            if not _compare(self._size_filter[0], int(file_item.size or 0), float(self._size_filter[1])):
                return False
        if self._modified_filter is not None:
            mt = file_item.modified_time
            if not isinstance(mt, datetime):
                return False
            if not _compare(self._modified_filter[0], mt, self._modified_filter[1]):
                return False
        if self._created_filter is not None:
            ct = file_item.created_time
            if not isinstance(ct, datetime):
                return False
            if not _compare(self._created_filter[0], ct, self._created_filter[1]):
                return False
        if self._shell_type_filter:
            haystack = self._norm(getattr(file_item, "shell_type_desc", "") or "")
            if self._norm(self._shell_type_filter) not in haystack:
                return False
        if self._tags_filter:
            current_tags = list(file_item.tags or [])
            for tag in self._tags_filter:
                if not self._tag_matches(current_tags, tag):
                    return False
        if self._bundle_type_filter:
            if (file_item.bundle_type or "") != self._bundle_type_filter:
                return False
        return True

    def lessThan(self, source_left: QModelIndex, source_right: QModelIndex) -> bool:
        source_model = self.sourceModel()
        if not source_model:
            return False
        left_item = source_model.get_file(source_left)
        right_item = source_model.get_file(source_right)
        if not left_item or not right_item:
            return False

        if left_item.is_folder != right_item.is_folder:
            return left_item.is_folder

        # 列定义对齐 Windows 资源管理器：0=名称 1=修改日期 2=类型 3=大小 4=创建日期
        # 5=访问日期 6=项目数 7=扩展名 8=Shell 类型
        sort_column = self.sortColumn()
        if self._sort_mode == 'tag':
            left_val = (left_item.primary_tag or '').lower()
            right_val = (right_item.primary_tag or '').lower()
        elif self._sort_mode == 'bundle_type':
            left_val = (left_item.bundle_type or '').lower()
            right_val = (right_item.bundle_type or '').lower()
        elif sort_column == 1:
            left_val = left_item.modified_time
            right_val = right_item.modified_time
        elif sort_column == 2:
            left_val = (left_item.file_type or '').lower()
            right_val = (right_item.file_type or '').lower()
        elif sort_column == 3:
            left_val = left_item.size
            right_val = right_item.size
        elif sort_column == 4:
            left_val = left_item.created_time
            right_val = right_item.created_time
        elif sort_column == 5:
            left_val = getattr(left_item, "accessed_time", None) or 0
            right_val = getattr(right_item, "accessed_time", None) or 0
        elif sort_column == 6:
            left_val = int(getattr(left_item, "item_count", -1) or -1)
            right_val = int(getattr(right_item, "item_count", -1) or -1)
        elif sort_column == 7:
            left_val = _explorer_name_sort_key((left_item.file_type or "").lstrip("."))
            right_val = _explorer_name_sort_key((right_item.file_type or "").lstrip("."))
        elif sort_column == 8:
            left_val = (getattr(left_item, "shell_type_desc", "") or "").lower()
            right_val = (getattr(right_item, "shell_type_desc", "") or "").lower()
        elif sort_column in (9, 10, 11, 12, 13, 14):
            left_val = str(source_model.data(source_left) or "").lower()
            right_val = str(source_model.data(source_right) or "").lower()
        else:
            left_nm = _name_column_display_value(left_item).strip()
            right_nm = _name_column_display_value(right_item).strip()
            left_val = _explorer_name_sort_key(left_nm)
            right_val = _explorer_name_sort_key(right_nm)

        if left_val == right_val:
            left_nm = _name_column_display_value(left_item).strip()
            right_nm = _name_column_display_value(right_item).strip()
            left_val = self._natural_key(left_nm)
            right_val = self._natural_key(right_nm)
        if left_val == right_val:
            left_val = (left_item.path or "").lower()
            right_val = (right_item.path or "").lower()
        return left_val < right_val
