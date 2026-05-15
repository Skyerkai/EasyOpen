# EasyOpen 架构基线（唯一主流程）

> 生效日期：2026-05-15。本文定义 `src/` 下当前唯一主流程，历史 MVC 控制器仅作兼容保留。

## 1. 启动入口（唯一）

1. `src/main.py:main()` 创建 `QApplication`。
2. 设置应用名、版本、组织、图标。
3. 实例化 `widgets.main_window.MainWindow` 并 `show()`。
4. 进入 `app.exec()` 事件循环。

## 2. 主窗口装配（唯一）

`MainWindow.__init__` 的固定装配链：

- `_setup_window()`：窗口基础信息。
- `_setup_config_manager()`：配置与主题/i18n 管理器。
- `_setup_services()`：组装核心服务与任务队列。
- `_setup_search_bar()` / `_setup_ui()`：主界面组件树。
- `_setup_menu_bar()` / `_setup_tool_bar()` / `_setup_status_bar()` / `_setup_shortcuts()`：交互入口。
- `load_config()`：恢复状态。

其中，文件操作控制面统一通过：

- `controllers/workbench_file_operations.py`（UI 到编排层适配）
- `commands/`（命令对象，例如重命名命令）
- `services/file_operation_task_queue.py`（可排队执行的 I/O）

## 3. 文件操作编排（唯一）

### 3.1 UI 入口

`MainWindow` 只暴露少量入口：

- `_perform_paste(target_dir)`
- `_copy_or_move_path(src_path, target_dir, action)`
- `_copy_or_move_paths_batch(src_paths, target_dir, action)`

这些入口全部委托到 `WorkbenchFileOperations`，而不是在 UI 层分散直接调用。

### 3.2 编排链路

`WorkbenchFileOperations` 负责：

1. 工作区边界校验。
2. 剪贴板数据读取与标准化。
3. 冲突策略决策（跳过/覆盖/重命名）。
4. 优先入 `FileOperationTaskQueue`（异步任务流）。
5. 无队列时降级为同步执行。
6. 统一刷新索引/侧栏焦点/状态栏文案。

## 4. 预览链路（唯一）

- 主链路：`MainWindow` + `workbench_container` + `previewers/plugin_registry`。
- 扩展链路：`extensions/` 提供贡献点（例如 markdown 相关能力）。
- 历史 `PreviewController` 不在主链路中，不再作为新功能接入点。

## 5. 历史模块策略

以下模块均视为历史兼容层（不再接入新特性）：

- `controllers/main_window_controller.py`
- `controllers/file_manager_controller.py`
- `controllers/preview_controller.py`
- `controllers/sidebar_controller.py`

策略：

- **当前状态**：保留源码以避免外部引用立即断裂。
- **允许用途**：兼容老脚本/老测试引用。
- **删除窗口**：自本文起 **两个版本后清理**（目标：`v0.3.7`）。
