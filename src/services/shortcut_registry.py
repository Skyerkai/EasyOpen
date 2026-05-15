from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from PySide6.QtGui import QKeyEvent, QKeySequence


GLOBAL_SCOPE = "global"
RESOURCE_SCOPE = "resource"
WORKBENCH_SCOPE = "workbench"


@dataclass(frozen=True)
class ShortcutAction:
    action_id: str
    label: str
    group: str
    default: str
    scope: str = GLOBAL_SCOPE
    customizable: bool = True
    legacy_ids: tuple[str, ...] = ()


SHORTCUT_ACTIONS: tuple[ShortcutAction, ...] = (
    ShortcutAction("core.undo_workspace", "撤销工作区操作", "工作区", "Ctrl+Z", GLOBAL_SCOPE, legacy_ids=("undo_workspace",)),
    ShortcutAction("semantic.edit_tags", "编辑标签", "语义", "Alt+Q", GLOBAL_SCOPE, legacy_ids=("edit_tags",)),
    ShortcutAction("semantic.edit_bundle", "编辑包属性", "语义", "Alt+W", GLOBAL_SCOPE, legacy_ids=("edit_bundle",)),
    ShortcutAction(
        "project.edit_display_real_name",
        "编辑显示名与真实名",
        "项目收藏",
        "Alt+E",
        GLOBAL_SCOPE,
        legacy_ids=("edit_display_real_name",),
    ),
    ShortcutAction("project.bulk_rename", "批量重命名", "项目收藏", "Ctrl+Shift+R", GLOBAL_SCOPE, legacy_ids=("bulk_rename",)),
    ShortcutAction("view.mode.detail", "切换到详情视图", "视图", "Ctrl+Shift+1", GLOBAL_SCOPE, legacy_ids=("view_mode_detail",)),
    ShortcutAction("view.mode.list", "切换到列表视图", "视图", "Ctrl+Shift+2", GLOBAL_SCOPE, legacy_ids=("view_mode_list",)),
    ShortcutAction("view.mode.large_icons", "切换到大图标视图", "视图", "Ctrl+Shift+3", GLOBAL_SCOPE, legacy_ids=("view_mode_card",)),
    ShortcutAction("file.copy", "复制", "文件操作", "Ctrl+C", RESOURCE_SCOPE),
    ShortcutAction("file.cut", "剪切", "文件操作", "Ctrl+X", RESOURCE_SCOPE),
    ShortcutAction("file.paste", "粘贴", "文件操作", "Ctrl+V", RESOURCE_SCOPE),
    ShortcutAction("file.rename", "重命名", "文件操作", "F2", RESOURCE_SCOPE),
    ShortcutAction("file.delete", "删除", "文件操作", "Del", RESOURCE_SCOPE),
    ShortcutAction("file.delete_permanent", "永久删除", "文件操作", "Shift+Del", RESOURCE_SCOPE),
    ShortcutAction("file.refresh", "刷新", "文件操作", "F5", RESOURCE_SCOPE),
    ShortcutAction("file.find_in_folder", "在当前文件夹筛选", "文件操作", "Ctrl+F", RESOURCE_SCOPE),
    ShortcutAction("resource.select_all", "全选", "资源页", "Ctrl+A", RESOURCE_SCOPE),
    ShortcutAction("resource.open", "打开选中项", "资源页", "Return", RESOURCE_SCOPE),
    ShortcutAction("resource.context_menu", "打开右键菜单", "资源页", "Shift+F10", RESOURCE_SCOPE),
    ShortcutAction("resource.preview", "预览选中资源", "资源页", "Shift+Space", GLOBAL_SCOPE, legacy_ids=("bundle_preview",)),
    ShortcutAction("resource.open_builtin_markdown", "内置 Markdown 打开", "资源页", "Space", RESOURCE_SCOPE),
    ShortcutAction("resource.system_properties", "系统属性", "资源页", "Alt+Return", GLOBAL_SCOPE, legacy_ids=("property_panel",)),
    ShortcutAction("nav.back", "后退", "导航", "Alt+Left", RESOURCE_SCOPE),
    ShortcutAction("nav.forward", "前进", "导航", "Alt+Right", RESOURCE_SCOPE),
    ShortcutAction("nav.up", "向上一级", "导航", "Alt+Up", RESOURCE_SCOPE),
    ShortcutAction("nav.parent", "返回上级", "导航", "Backspace", RESOURCE_SCOPE),
    ShortcutAction("nav.focus_path", "聚焦路径栏", "导航", "Ctrl+L", WORKBENCH_SCOPE),
    ShortcutAction("tab.toggle_pin", "固定/取消固定当前页签", "页签", "Ctrl+Shift+P", WORKBENCH_SCOPE),
    ShortcutAction("tab.open_new", "在新标签页打开文件夹", "页签", "Ctrl+T", RESOURCE_SCOPE),
)

_ACTION_BY_ID = {action.action_id: action for action in SHORTCUT_ACTIONS}
_LEGACY_TO_ACTION = {
    legacy_id: action.action_id
    for action in SHORTCUT_ACTIONS
    for legacy_id in action.legacy_ids
}
OBSOLETE_SHORTCUT_IDS = {"focus_project_panel", "focus_semantic_panel"}


def _normalize_sequence_text(sequence: str | None) -> str:
    text = (sequence or "").strip()
    if not text:
        return ""
    return QKeySequence(text).toString(QKeySequence.SequenceFormat.PortableText)


class ShortcutRegistry:
    def __init__(self, config_manager=None):
        self.config_manager = config_manager

    def actions(self) -> tuple[ShortcutAction, ...]:
        return SHORTCUT_ACTIONS

    def customizable_actions(self) -> list[ShortcutAction]:
        return [action for action in SHORTCUT_ACTIONS if action.customizable]

    def get(self, action_id: str) -> ShortcutAction | None:
        return _ACTION_BY_ID.get(action_id)

    def _stored_overrides(self) -> dict:
        if self.config_manager is None:
            return {}
        try:
            raw = self.config_manager.get("shortcut_overrides", {}) or {}
        except Exception:
            return {}
        return dict(raw) if isinstance(raw, dict) else {}

    def effective_sequence(self, action_id: str) -> str:
        action = self.get(action_id)
        if action is None:
            return ""
        overrides = self._stored_overrides()
        if action.action_id in overrides:
            return _normalize_sequence_text(overrides.get(action.action_id))
        for legacy_id in action.legacy_ids:
            if legacy_id in overrides:
                return _normalize_sequence_text(overrides.get(legacy_id))
        return _normalize_sequence_text(action.default)

    def key_sequence(self, action_id: str) -> QKeySequence:
        return QKeySequence(self.effective_sequence(action_id))

    def shortcut_text(self, action_id: str) -> str:
        return self.effective_sequence(action_id)

    def matches_event(self, action_id: str, event: QKeyEvent) -> bool:
        expected = self.effective_sequence(action_id)
        if not expected:
            return False
        try:
            actual = QKeySequence(event.keyCombination()).toString(QKeySequence.SequenceFormat.PortableText)
        except Exception:
            return False
        return bool(actual and actual == expected)

    def validate_sequences(self, sequences: dict[str, str]) -> list[str]:
        normalized: list[tuple[ShortcutAction, str]] = []
        for action in self.customizable_actions():
            seq = _normalize_sequence_text(sequences.get(action.action_id, action.default))
            if seq:
                normalized.append((action, seq))

        conflicts: list[str] = []
        for idx, (left, left_seq) in enumerate(normalized):
            for right, right_seq in normalized[idx + 1 :]:
                if left_seq != right_seq:
                    continue
                if left.scope == right.scope or left.scope == GLOBAL_SCOPE or right.scope == GLOBAL_SCOPE:
                    conflicts.append(f"{left.label} / {right.label}: {left_seq}")
        return conflicts

    def merge_overrides(self, sequences: dict[str, str]) -> dict:
        existing = self._stored_overrides()
        known_ids = {action.action_id for action in SHORTCUT_ACTIONS}
        known_ids.update(_LEGACY_TO_ACTION.keys())
        known_ids.update(OBSOLETE_SHORTCUT_IDS)
        merged = {key: value for key, value in existing.items() if key not in known_ids}
        for action in self.customizable_actions():
            seq = _normalize_sequence_text(sequences.get(action.action_id, action.default))
            default = _normalize_sequence_text(action.default)
            if seq != default:
                merged[action.action_id] = seq
        return merged

    @staticmethod
    def legacy_action_id(action_id: str) -> str:
        return _LEGACY_TO_ACTION.get(action_id, action_id)


def shortcut_registry(config_manager=None) -> ShortcutRegistry:
    return ShortcutRegistry(config_manager)
