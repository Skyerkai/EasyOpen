# controllers 目录说明

## 当前定位

- **唯一在用主流程**：`workbench_file_operations.py` + `services/file_operation_task_queue.py` + `commands/`。
- **历史控制器**：`main_window_controller.py`、`file_manager_controller.py`、`preview_controller.py`、`sidebar_controller.py` 仅保留兼容，不再接新功能。

## 控制器接线状态（依据代码实际调用）

| 模块 | 状态 | 说明 |
|---|---|---|
| `workbench_file_operations.py` | 在用 | `widgets/main_window.py` 直接实例化并作为粘贴/复制/移动唯一委托入口。 |
| `main_window_controller.py` | 未接线 | 主入口与主窗口装配链中无实例化调用。 |
| `file_manager_controller.py` | 未接线 | 无主流程调用，方法多为占位实现。 |
| `preview_controller.py` | 仅兼容 | 预览由 `MainWindow + workbench + previewers/plugin_registry` 主链路承担。 |
| `sidebar_controller.py` | 仅兼容 | 侧栏行为由 `widgets/` 与 `services/` 主链路承担。 |

## 架构约束

1. 新增文件操作必须优先落到 `workbench_file_operations.py`。
2. 涉及“可撤销/可组合”的动作，必须落到 `commands/` 命令对象。
3. UI 层（尤其 `widgets/main_window.py`）不得新增直接分散式文件 I/O 调用入口。

## 弃用与删除窗口

- 历史控制器标注为 `DEPRECATED`，仅用于兼容旧引用。
- **删除窗口：两个版本后清理（目标 v0.3.7）**。
- 清理时应先移除外部引用，再删除模块文件，避免破坏插件/脚本兼容。