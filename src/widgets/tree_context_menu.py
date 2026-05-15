import os
from typing import List

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import QMenu, QApplication

from utils.i18n import tr
from utils.special_paths import is_this_pc_path
from utils.native_shell_menu import NativeMenuItem
from services.shortcut_registry import ShortcutRegistry


MENU_TEXT_KEYS = {
    "打开": "common.open",
    "打开(&O)": "common.open",
    "复制": "common.copy",
    "复制(&C)": "common.copy",
    "剪切": "common.cut",
    "剪切(&T)": "common.cut",
    "粘贴": "common.paste",
    "粘贴(&P)": "common.paste",
    "删除": "common.delete",
    "删除(&D)": "common.delete",
    "重命名": "common.rename",
    "重命名(&M)": "common.rename",
    "刷新": "common.refresh",
    "刷新(&E)": "common.refresh",
    "属性": "common.properties",
    "属性(&R)": "common.properties",
    "新建文件夹": "toolbar.new_folder",
    "文件夹(&F)": "common.folder",
    "在新标签页中打开(&T)": "tree.open_new_tab",
    "在新资源标签页打开": "tree.open_new_tab",
    "使用系统默认应用打开(&D)": "tree.open_external",
    "使用系统默认程序打开": "tree.open_external",
    "在资源管理器中显示(&I)": "tree.reveal",
    "在资源管理器中显示": "tree.reveal",
    "复制路径(&A)": "tree.copy_path",
    "复制路径": "tree.copy_path",
    "永久删除": "tree.delete_permanent",
    "展开": "tree.expand",
    "收起": "tree.collapse",
    "固定到快速访问(&Q)": "tree.pin_quick_access",
    "从快速访问取消固定(&Q)": "tree.unpin_quick_access",
    "添加到项目收藏(&J)": "tree.add_project_favorite",
    "从项目收藏移除(&V)": "tree.remove_project_favorite",
}


def _menu_text(text: str) -> str:
    key = MENU_TEXT_KEYS.get(text)
    return tr(key) if key else text


class TreeContextMenu(QObject):
    """Shared context menu for sidebar and resource browser."""

    action_triggered = Signal(str, str)

    def __init__(
        self,
        parent=None,
        show_expand_collapse=True,
        show_properties=True,
        opener_provider=None,
        use_explorer_background_menu=False,
        config_manager=None,
    ):
        super().__init__(parent)
        self.show_expand_collapse = bool(show_expand_collapse)
        self.show_properties = bool(show_properties)
        self.opener_provider = opener_provider
        self.use_explorer_background_menu = bool(use_explorer_background_menu)
        self._config_manager = config_manager

    def _shortcut_text(self, action_id: str) -> str:
        return ShortcutRegistry(self._config_manager).shortcut_text(action_id)

    def _set_shortcut(self, action: QAction, action_id: str):
        text = self._shortcut_text(action_id)
        if text:
            action.setShortcut(QKeySequence(text))

    def _with_shortcut(self, label: str, action_id: str) -> str:
        text = self._shortcut_text(action_id)
        return f"{label}\t{text}" if text else label

    def _apply_native_shortcuts(self, items: List[NativeMenuItem]) -> List[NativeMenuItem]:
        for item in items:
            if item.submenu:
                self._apply_native_shortcuts(item.submenu)
            shortcut_action = self._shortcut_action_for_menu_action(item.action_id)
            if shortcut_action and item.label:
                label = item.label.split("\t", 1)[0]
                item.label = self._with_shortcut(label, shortcut_action)
        return items

    @staticmethod
    def _shortcut_action_for_menu_action(action_type: str) -> str:
        mapping = {
            "copy": "file.copy",
            "cut": "file.cut",
            "paste": "file.paste",
            "rename": "file.rename",
            "delete": "file.delete",
            "delete_permanent": "file.delete_permanent",
            "refresh": "file.refresh",
            "properties": "resource.system_properties",
            "undo_workspace": "core.undo_workspace",
            "open_new_tab": "tab.open_new",
            "bulk_rename": "project.bulk_rename",
            "edit_tags": "semantic.edit_tags",
            "edit_bundle": "semantic.edit_bundle",
        }
        return mapping.get(action_type, "")

    @staticmethod
    def _norm_quick_key(path: str) -> str:
        try:
            return os.path.normcase(os.path.abspath(path or ""))
        except OSError:
            return ""

    def _is_quick_access_pinned(self, path: str) -> bool:
        if not path or not self._config_manager or is_this_pc_path(path):
            return False
        key = self._norm_quick_key(path)
        if not key:
            return False
        for p in self._config_manager.get("quick_access_paths", []) or []:
            if p and self._norm_quick_key(p) == key:
                return True
        return False

    def _is_project_favorite(self, path: str) -> bool:
        if not path or not self._config_manager or is_this_pc_path(path):
            return False
        key = self._norm_quick_key(path)
        if not key:
            return False
        for p in self._config_manager.get("favorite_project_paths", []) or []:
            if p and self._norm_quick_key(p) == key:
                return True
        return False

    def _append_more_options_menu(self, menu: QMenu, path: str, *, include_undo: bool):
        """与 Windows 11「显示更多选项」类似：次要操作放入子菜单。"""
        more = menu.addMenu(tr("tree.more_options"))
        if include_undo:
            undo = QAction(tr("tree.undo_workspace"), more)
            self._set_shortcut(undo, "core.undo_workspace")
            undo.triggered.connect(lambda _c=False, p=path: self.action_triggered.emit("undo_workspace", p))
            more.addAction(undo)
        valid = bool(path and not is_this_pc_path(path) and os.path.exists(path))
        if include_undo and valid:
            more.addSeparator()
        if valid:
            ux = self._add_action(more, tr("tree.copy_unix_path"), "copy_path_unix", path)
            ux.setToolTip("使用正斜杠（Path.as_posix），便于 Git、WSL、跨平台脚本与配置。")
            wsl = self._add_action(more, tr("tree.copy_wsl_path"), "copy_path_wsl", path)
            wsl.setToolTip("转换为 /mnt/<盘符>/... 形式；UNC 为 //server/share/...，便于在 WSL、bash 中粘贴。")
            qq = self._add_action(more, tr("tree.copy_quoted_path"), "copy_path_quoted", path)
            qq.setToolTip("使用 JSON 风格双引号与转义，便于粘贴到源码或配置文件。")
            more.addSeparator()
            ps = self._add_action(more, tr("tree.open_powershell_here"), "open_powershell_here", path)
            ps.setToolTip("优先 PowerShell 7 (pwsh)，否则使用 Windows PowerShell；工作目录为当前文件夹。")
            term = self._add_action(more, tr("tree.open_terminal_here"), "open_terminal_here", path)
            term.setToolTip("优先 Windows Terminal (wt.exe)；未安装时回退命令提示符。")
            cmd_here = self._add_action(more, tr("tree.open_cmd_here"), "open_cmd_here", path)
            cmd_here.setToolTip("打开 cmd.exe（经典命令提示符），工作目录为当前文件夹。")
            bash_here = self._add_action(more, tr("tree.open_git_bash_here"), "open_git_bash_here", path)
            bash_here.setToolTip("使用 Git for Windows 的 bash（需已安装）；优先 CHERE_INVOKING 留在当前目录。")
        else:
            hint = QAction("（路径类扩展操作需针对磁盘上的文件或文件夹）", more)
            hint.setEnabled(False)
            more.addAction(hint)

    def _add_action(self, menu: QMenu, text: str, action_type: str, path: str):
        action = QAction(_menu_text(text), menu)
        shortcut_action = self._shortcut_action_for_menu_action(action_type)
        if shortcut_action:
            self._set_shortcut(action, shortcut_action)
        action.triggered.connect(lambda checked=False, a=action_type, p=path: self.action_triggered.emit(a, p))
        menu.addAction(action)
        return action

    def _get_openers(self, path: str):
        if self.opener_provider is None:
            return [{"id": "system_default", "name": tr("tree.open_external")}]
        try:
            return self.opener_provider(path) or [{"id": "system_default", "name": tr("tree.open_external")}]
        except Exception:
            return [{"id": "system_default", "name": tr("tree.open_external")}]

    @staticmethod
    def _clipboard_can_paste_to_folder() -> bool:
        md = QApplication.clipboard().mimeData()
        if md is None:
            return False
        if md.hasUrls():
            for url in md.urls():
                if url.isLocalFile() and url.toLocalFile():
                    return True
        text = md.text() or ""
        if text.startswith("copy:") or text.startswith("cut:"):
            return True
        return False

    def _build_resource_background_explorer_menu(self, menu: QMenu, path: str, current_view_mode: str):
        view_menu = menu.addMenu(tr("tree.view"))
        for mode, label in (
            ("xlarge_icons", "超大图标(&X)"),
            ("large_icons", "大图标(&R)"),
            ("medium_icons", "中等图标(&M)"),
            ("small_icons", "小图标(&N)"),
            ("list", "列表(&L)"),
            ("detail", "详细信息(&D)"),
            ("tiles", "平铺(&S)"),
            ("content", "内容(&T)"),
        ):
            act = QAction(label, view_menu)
            act.triggered.connect(
                lambda _checked=False, m=mode, p=path: self.action_triggered.emit(f"view_mode:{m}", p)
            )
            view_menu.addAction(act)

        sort_menu = menu.addMenu(tr("tree.sort_by"))
        # 列定义对齐 Explorer：0=名称 1=修改日期 2=类型 3=大小 4=创建日期 5=访问日期 7=扩展名
        for col, label in (
            (0, "名称(&N)"),
            (1, "修改日期(&M)"),
            (2, "类型(&T)"),
            (3, "大小(&S)"),
            (4, "创建日期(&R)"),
            (7, "扩展名(&E)"),
        ):
            self._add_action(sort_menu, label, f"sort_column:{col}", path)

        self._add_action(menu, "刷新(&E)", "refresh", path)
        menu.addSeparator()

        paste = self._add_action(menu, "粘贴(&P)", "paste", path)
        paste.setEnabled(self._clipboard_can_paste_to_folder())

        ps = QAction("粘贴快捷方式(&S)", menu)
        ps.setEnabled(False)
        ps.setToolTip("在工作区内暂不支持创建 .lnk 快捷方式")
        menu.addAction(ps)

        undo = QAction("撤销(&U)", menu)
        self._set_shortcut(undo, "core.undo_workspace")
        undo.triggered.connect(lambda _c=False, p=path: self.action_triggered.emit("undo_workspace", p))
        menu.addAction(undo)

        menu.addSeparator()

        from utils.blank_file_factory import NEW_FILE_MENU_ITEMS

        new_menu = menu.addMenu(tr("tree.new"))
        self._add_action(new_menu, "文件夹(&F)", "new_folder", path)
        new_menu.addSeparator()
        for kind_id, label, _stem, _ext in NEW_FILE_MENU_ITEMS:
            self._add_action(new_menu, label, f"new_blank_file:{kind_id}", path)

        menu.addSeparator()
        if path and not is_this_pc_path(path) and os.path.isdir(path) and os.path.exists(path):
            if self._is_quick_access_pinned(path):
                self._add_action(menu, "从快速访问取消固定(&Q)", "unpin_quick_access", path)
            else:
                self._add_action(menu, "固定到快速访问(&Q)", "pin_quick_access", path)
            if self._is_project_favorite(path):
                self._add_action(menu, "从项目收藏移除(&V)", "remove_project_favorite", path)
            else:
                self._add_action(menu, "添加到项目收藏(&J)", "add_project_favorite", path)
        self._append_more_options_menu(menu, path, include_undo=False)

        menu.addSeparator()
        if self.show_properties:
            self._add_action(menu, "属性(&R)", "properties", path)

    def _build_resource_item_explorer_menu(
        self,
        menu: QMenu,
        path: str,
        is_folder: bool,
        multi: bool,
        _current_view_mode: str,
    ):
        """资源区选中项菜单：分组与文案贴近 Windows 11 资源管理器（首轮一致性优化）。"""
        # —— 打开 / 浏览 ——
        open_act = self._add_action(menu, "打开(&O)", "open", path)
        if multi:
            open_act.setToolTip("多项选中时，将使用当前焦点项执行打开（与资源管理器行为类似）。")

        if is_folder and not multi:
            self._add_action(menu, "在新标签页中打开(&T)", "open_new_tab", path)

        if not multi:
            open_with_menu = menu.addMenu(tr("tree.open_with"))
            for opener in self._get_openers(path):
                opener_id = opener.get("id", "system_default")
                self._add_action(
                    open_with_menu,
                    opener.get("name", "打开方式"),
                    f"open_with:{opener_id}",
                    path,
                )

        if not multi:
            ext = self._add_action(menu, "使用系统默认应用打开(&D)", "open_external", path)
            ext.setToolTip("使用系统为该类型注册的默认程序打开。")
            rev = self._add_action(menu, "在资源管理器中显示(&I)", "reveal", path)
            rev.setToolTip("打开 Windows 资源管理器并定位到该项。")
        else:
            ow = QAction("打开方式(&H)", menu)
            ow.setEnabled(False)
            ow.setToolTip("多项选中时不支持在此处统一选择打开方式。")
            menu.addAction(ow)
            d0 = QAction("使用系统默认应用打开(&D)", menu)
            d0.setEnabled(False)
            menu.addAction(d0)
            i0 = QAction("在资源管理器中显示(&I)", menu)
            i0.setEnabled(False)
            menu.addAction(i0)

        # —— 固定到快速访问（与资源管理器一致）——
        if not multi and path and not is_this_pc_path(path) and os.path.exists(path):
            if self._is_quick_access_pinned(path):
                self._add_action(menu, "从快速访问取消固定(&Q)", "unpin_quick_access", path)
            else:
                self._add_action(menu, "固定到快速访问(&Q)", "pin_quick_access", path)
            if is_folder:
                if self._is_project_favorite(path):
                    self._add_action(menu, "从项目收藏移除(&V)", "remove_project_favorite", path)
                else:
                    self._add_action(menu, "添加到项目收藏(&J)", "add_project_favorite", path)

        menu.addSeparator()

        # —— 剪贴板 ——
        cut = self._add_action(menu, "剪切(&T)", "cut", path)
        self._set_shortcut(cut, "file.cut")
        copy = self._add_action(menu, "复制(&C)", "copy", path)
        self._set_shortcut(copy, "file.copy")

        if is_folder:
            paste = self._add_action(menu, "粘贴(&P)", "paste", path)
            self._set_shortcut(paste, "file.paste")
            paste.setEnabled(self._clipboard_can_paste_to_folder())

        self._add_action(menu, "复制路径(&A)", "copy_path", path)

        menu.addSeparator()

        # —— 新建（与空白处逻辑一致，仅对文件夹项展示）——
        if is_folder and not multi:
            from utils.blank_file_factory import NEW_FILE_MENU_ITEMS

            new_menu = menu.addMenu("新建(&W)")
            self._add_action(new_menu, "文件夹(&F)", "new_folder", path)
            new_menu.addSeparator()
            for kind_id, label, _stem, _ext in NEW_FILE_MENU_ITEMS:
                self._add_action(new_menu, label, f"new_blank_file:{kind_id}", path)
            menu.addSeparator()

        # —— 组织 ——
        if not multi:
            rename = self._add_action(menu, "重命名(&M)", "rename", path)
            self._set_shortcut(rename, "file.rename")
        else:
            rename = QAction("重命名(&M)", menu)
            rename.setEnabled(False)
            rename.setToolTip("多项选中时请在资源管理器中逐项重命名。")
            menu.addAction(rename)
            self._add_action(menu, "批量编辑标签(&Q)", "edit_tags", path)
            self._add_action(menu, "批量设置包类型(&W)", "edit_bundle", path)

        delete = self._add_action(menu, "删除(&D)", "delete", path)
        self._set_shortcut(delete, "file.delete")
        perm = self._add_action(menu, "永久删除", "delete_permanent", path)
        self._set_shortcut(perm, "file.delete_permanent")
        perm.setToolTip("不经过回收站直接删除，不可恢复（与资源管理器 Shift+Delete 一致）。")

        menu.addSeparator()

        # —— 查看（与空白处相同能力，便于在列表内快速切换）——
        view_menu = menu.addMenu(tr("tree.view"))
        for mode, label in (
            ("xlarge_icons", "超大图标(&X)"),
            ("large_icons", "大图标(&R)"),
            ("medium_icons", "中等图标(&M)"),
            ("small_icons", "小图标(&N)"),
            ("list", "列表(&L)"),
            ("detail", "详细信息(&D)"),
            ("tiles", "平铺(&S)"),
            ("content", "内容(&T)"),
        ):
            act = QAction(label, view_menu)
            act.triggered.connect(
                lambda _checked=False, m=mode, p=path: self.action_triggered.emit(f"view_mode:{m}", p)
            )
            view_menu.addAction(act)

        sort_menu = menu.addMenu(tr("tree.sort_by"))
        # 列定义对齐 Explorer：0=名称 1=修改日期 2=类型 3=大小 4=创建日期 5=访问日期 7=扩展名
        for col, label in (
            (0, "名称(&N)"),
            (1, "修改日期(&U)"),
            (2, "类型(&T)"),
            (3, "大小(&S)"),
            (4, "创建日期(&R)"),
            (7, "扩展名(&E)"),
        ):
            self._add_action(sort_menu, label, f"sort_column:{col}", path)

        self._add_action(menu, "刷新(&E)", "refresh", path)

        menu.addSeparator()
        self._append_more_options_menu(menu, path, include_undo=True)

        menu.addSeparator()

        if self.show_properties:
            props = self._add_action(menu, "属性(&R)", "properties", path)
            self._set_shortcut(props, "resource.system_properties")

    # ------------------------------------------------------------------
    # Native shell menu top-section descriptors
    # ------------------------------------------------------------------
    def build_native_app_items(
        self,
        path: str,
        is_folder: bool,
        multi: bool,
        is_background: bool,
    ) -> List[NativeMenuItem]:
        """构建注入到 Win32 原生右键菜单顶部的本软件命令。

        刻意不重复 Windows 资源管理器已有的 打开/剪切/复制/粘贴/重命名/删除/属性 等：
        这些条目由 Shell IContextMenu 在底部自动注入。本方法只放本软件特有命令，
        例如多工作区标签页、项目收藏、跨平台路径复制、终端集成等。
        """
        items: List[NativeMenuItem] = []
        valid_disk_path = bool(path and not is_this_pc_path(path) and os.path.exists(path))
        if is_background:
            if valid_disk_path:
                items.append(NativeMenuItem(action_id="refresh", label="刷新视图(&E)\tF5"))
                items.append(NativeMenuItem(action_id="undo_workspace", label="撤销工作区操作(&U)\tCtrl+Z"))
                items.append(NativeMenuItem(is_separator=True))
                if self._is_quick_access_pinned(path):
                    items.append(NativeMenuItem(action_id="unpin_quick_access", label="从快速访问取消固定(&Q)"))
                else:
                    items.append(NativeMenuItem(action_id="pin_quick_access", label="固定到快速访问(&Q)"))
                if self._is_project_favorite(path):
                    items.append(NativeMenuItem(action_id="remove_project_favorite", label="从项目收藏移除(&V)"))
                else:
                    items.append(NativeMenuItem(action_id="add_project_favorite", label="添加到项目收藏(&J)"))
                items.append(NativeMenuItem(is_separator=True))
                items.append(self._build_terminal_submenu_item(path))
                items.append(self._build_copy_path_submenu_item(path))
            return self._apply_native_shortcuts(items)

        # Item / multi-item menu
        # 文件夹默认 Open 映射为本软件「在当前标签页打开」（覆盖 Shell 默认 Explorer 启动）
        if is_folder and not multi:
            items.append(NativeMenuItem(action_id="open", label="在本程序中打开(&O)\t双击", is_default=True))
            items.append(NativeMenuItem(action_id="open_new_tab", label="在新标签页中打开(&T)\tCtrl+T"))
        if not multi and valid_disk_path:
            if self._is_quick_access_pinned(path):
                items.append(NativeMenuItem(action_id="unpin_quick_access", label="从快速访问取消固定(&Q)"))
            else:
                items.append(NativeMenuItem(action_id="pin_quick_access", label="固定到快速访问(&Q)"))
            if is_folder:
                if self._is_project_favorite(path):
                    items.append(NativeMenuItem(action_id="remove_project_favorite", label="从项目收藏移除(&V)"))
                else:
                    items.append(NativeMenuItem(action_id="add_project_favorite", label="添加到项目收藏(&J)"))
        if items:
            items.append(NativeMenuItem(is_separator=True))
        if not multi and valid_disk_path:
            items.append(self._build_copy_path_submenu_item(path))
            items.append(self._build_terminal_submenu_item(path))
        if multi and valid_disk_path:
            if items and not items[-1].is_separator:
                items.append(NativeMenuItem(is_separator=True))
            items.append(NativeMenuItem(
                action_id="bulk_rename",
                label="批量重命名(&B)\tCtrl+Shift+R",
            ))
            items.append(NativeMenuItem(action_id="edit_tags", label="批量编辑标签(&Q)\tAlt+Q"))
            items.append(NativeMenuItem(action_id="edit_bundle", label="批量设置包类型(&W)\tAlt+W"))
        return self._apply_native_shortcuts(items)

    def _build_copy_path_submenu_item(self, path: str) -> NativeMenuItem:
        return NativeMenuItem(
            label="复制路径(扩展)(&A)",
            submenu=[
                NativeMenuItem(action_id="copy_path", label="原始路径(&C)"),
                NativeMenuItem(action_id="copy_path_unix", label="Unix 风格路径(&X)"),
                NativeMenuItem(action_id="copy_path_wsl", label="WSL 路径(&W)"),
                NativeMenuItem(action_id="copy_path_quoted", label="带引号路径(&Q)"),
            ],
        )

    def _build_terminal_submenu_item(self, _path: str) -> NativeMenuItem:
        return NativeMenuItem(
            label="在此处打开终端(&K)",
            submenu=[
                NativeMenuItem(action_id="open_terminal_here", label="Windows Terminal(&T)"),
                NativeMenuItem(action_id="open_powershell_here", label="PowerShell(&P)"),
                NativeMenuItem(action_id="open_cmd_here", label="命令提示符(&C)"),
                NativeMenuItem(action_id="open_git_bash_here", label="Git Bash(&B)"),
            ],
        )

    def show_menu(
        self,
        global_position,
        path: str,
        is_folder: bool = False,
        is_background: bool = False,
        selected_count: int = 1,
        current_view_mode: str = "detail",
    ):
        menu = QMenu()

        if self.use_explorer_background_menu and is_background and is_folder and path:
            self._build_resource_background_explorer_menu(menu, path, current_view_mode or "detail")
            menu.exec(global_position)
            return

        multi = not is_background and selected_count > 1

        if self.use_explorer_background_menu and not is_background and path:
            self._build_resource_item_explorer_menu(menu, path, is_folder, multi, current_view_mode or "detail")
            menu.exec(global_position)
            return

        if not is_background:
            self._add_action(menu, "打开", "open", path)
            if is_folder:
                self._add_action(menu, "在新资源标签页打开", "open_new_tab", path)
            else:
                open_with_menu = menu.addMenu(tr("tree.open_with"))
                for opener in self._get_openers(path):
                    opener_id = opener.get("id", "system_default")
                    self._add_action(open_with_menu, opener.get("name", "打开方式"), f"open_with:{opener_id}", path)
            self._add_action(menu, "使用系统默认程序打开", "open_external", path)
            self._add_action(menu, "在资源管理器中显示", "reveal", path)
            menu.addSeparator()

        if is_folder:
            self._add_action(menu, "新建文件夹", "new_folder", path)
            menu.addSeparator()

        if not is_background:
            self._add_action(menu, "复制", "copy", path)
            self._add_action(menu, "剪切", "cut", path)
        if is_folder:
            self._add_action(menu, "粘贴", "paste", path)
        if not is_background:
            self._add_action(menu, "复制路径", "copy_path", path)
        menu.addSeparator()

        if not is_background:
            rename_action = self._add_action(menu, "重命名", "rename", path)
            rename_action.setEnabled(not multi)
            if multi:
                rename_action.setToolTip("多项选中时请在资源管理器中逐项重命名")
            self._add_action(menu, "删除", "delete", path)
            menu.addSeparator()

        if is_folder and self.show_expand_collapse:
            self._add_action(menu, "展开", "expand", path)
            self._add_action(menu, "收起", "collapse", path)
            menu.addSeparator()

        self._add_action(menu, "刷新", "refresh", path)
        if self.show_properties:
            self._add_action(menu, "属性", "properties", path)

        menu.exec(global_position)
