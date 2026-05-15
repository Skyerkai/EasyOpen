# controllers 目录说明

- **`workbench_file_operations.py`**：当前主流程使用的「工作区文件操作」实现（粘贴含冲突处理与进度、拖放批量复制/移动）。`MainWindow` 将相关逻辑委托给 `WorkbenchFileOperations`，便于单测与后续扩展。
- **内置 Markdown 库（Obsidian 向）**：由主程序启动 **PyWry 子进程** `python -m extensions.markdown_vault`（工作区根为 vault）。说明与依赖见 `extensions/markdown_vault/README.md` 与 `requirements-pywry.txt`；可选环境变量 `OPENLOCAL_MARKDOWN_VAULT_PYTHON` 指定解释器。旧 Qt WebEngine 实现仍留在 `extensions/markdown_editor/markdown_editor.py` 供参考。
- **`main_window_controller.py` / `file_manager_controller.py` 等**：历史/预留的 MVC 骨架，**主界面未接线**。新功能请优先接在 `WorkbenchFileOperations` 或 `widgets/` 与 `services/` 上；若后续统一架构，再逐步迁移并删除废弃控制器，避免双轨实现。
