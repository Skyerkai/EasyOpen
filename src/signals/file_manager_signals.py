
from PySide6.QtCore import QObject, Signal, QPoint, Qt
from typing import List


class FileManagerSignals(QObject):
    """文件管理区信号。"""

    file_selected = Signal(str)
    file_double_clicked = Signal(str)
    open_in_new_tab = Signal(str)
    context_menu_requested = Signal(str, QPoint)
    context_menu_action = Signal(str, str)
    file_drop_requested = Signal(list, str, str)
    # 同应用内拖拽元数据；(src_paths, target_dir, action, meta_items)。
    # meta_items 为列表，每项形如 {"path": str, "tags": [...], "bundle_*": ..., "is_project_favorite": bool}。
    # 跨标签/项目复制时，上层可选择性合并 tags、bundle、收藏属性等到目标。
    file_drop_with_meta = Signal(list, str, str, list)
    sort_changed = Signal(int, Qt.SortOrder)
    filter_changed = Signal(str)
    # copy, cut, paste, delete, delete_permanent, rename, refresh, parent_dir, find_in_folder,
    # history_back, history_forward（鼠标侧键）
    keyboard_file_op = Signal(str)
    inline_rename_requested = Signal(str, str)
    # 选择摘要：(已选项数, 已选总字节, 当前可见项数)；用于状态栏统计反馈。
    selection_summary_changed = Signal(int, int, int)
    # 重命名结果反馈：(old_path, new_basename, ok, reason)
    rename_feedback = Signal(str, str, bool, str)
