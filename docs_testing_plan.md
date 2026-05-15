# Test Priority Checklist

## P0 (first): pure logic and high-risk file operations
- `src/commands/copy_command.py`: execute/undo/redo, overwrite path conflict, exception rollback.
- `src/commands/move_command.py`: move + undo, cross-dir behavior, destination existed.
- `src/commands/rename_command.py`: rename + undo + name collision.
- `src/commands/delete_command.py`: permanent delete/recycle option, undo behavior.
- `src/utils/file_system_helper.py`: path safety and existence checks.
- `src/utils/windows_file_ops.py`: edge paths, fallback branch and errors.
- `src/utils/path_helper.py`: normalization and traversal prevention.
- `src/models/config_model.py`: defaults, type conversion, invalid input fallback.

## P1 (second): state/data models and sorting/filter logic
- `src/models/file_table_model.py`
- `src/models/file_sort_filter_proxy_model.py`
- `src/models/tree_item_model.py`
- `src/utils/file_sorter.py`
- `src/utils/file_filter.py`

## P2 (third): UI-adjacent helper modules
- `src/utils/preview_zoomer.py`
- `src/utils/icon_provider.py`
- `src/utils/clipboard_manager.py`
- `src/utils/i18n.py`

## Execution strategy
1. Build deterministic unit tests for all P0 first.
2. Add mutation-style assertions for P0 exception branches.
3. Keep P1/P2 coverage gates lower initially and raise iteratively.
