from PySide6.QtCore import QObject, Signal, QPoint


class SidebarSignals(QObject):
    """侧边栏信号。"""

    node_expanded = Signal(str)
    node_collapsed = Signal(str)
    node_selected = Signal(str)
    open_in_new_tab_requested = Signal(str)
    context_menu_requested = Signal(str, QPoint)
    context_menu_action = Signal(str, str)
    project_scope_changed = Signal(str)
    tree_mode_changed = Signal(str)
    project_summary_requested = Signal()
