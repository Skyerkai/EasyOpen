# Markdown 库（PyWry）

以 **库根目录（vault）** 为中心的 Markdown 编辑与预览，主程序通过子进程启动，使用 **系统 WebView**（Windows 上为 [WebView2](https://developer.microsoft.com/microsoft-edge/webview2/)），不再依赖 Qt WebEngine。

## 运行要求

- **Python 3.10+**（与 [PyWry](https://github.com/deeleeramone/PyWry) 一致）。
- 安装依赖：

```bash
pip install -r src/extensions/markdown_vault/requirements-pywry.txt
```

- **Windows**：若本机未安装 WebView2 Runtime，请安装微软提供的运行时，否则窗口可能无法显示。

## 命令行

从仓库 `src` 目录执行：

```bash
python -m extensions.markdown_vault --vault "D:/myvault" --file "D:/myvault/note.md"
```

## 与主程序对接

主程序 [MarkdownEditorPluginManager](../markdown_editor/manager.py) 会执行：

`python -m extensions.markdown_vault --vault <工作区根> [--file <绝对路径.md>]`  

工作目录为 `src`，以便解析 `extensions` 包。

若主程序所用 Python **未**安装 PyWry，可设置环境变量 **`OPENLOCAL_MARKDOWN_VAULT_PYTHON`** 指向已安装依赖的解释器路径。

## 打包（PyInstaller）

- 主程序与 Markdown 库 **建议分开展示**：主程序 bundle 不含 PyWry；另对 `python -m extensions.markdown_vault` 使用 `pywry[freeze]` 按 [PyWry 文档](https://github.com/deeleeramone/PyWry) 打出独立可执行文件，与主程序放在同一安装目录，再将启动器中的 `sys.executable` 换为该可执行文件路径（或通过 `OPENLOCAL_MARKDOWN_VAULT_PYTHON` 配置）。

## 功能说明

- 侧栏：库内 `.md` / `.markdown` / `.mdown` 列表，支持筛选。
- 多标签：在侧栏打开多个文件；保存作用于当前标签。
- 预览：`[[wikilink]]` 解析为库内相对路径链接（点击打开）。
- 最近文件：写入 `%LOCALAPPDATA%/OpenLocal/markdown_vault/markdown_vault_recent.json`。

旧版 **Qt + WebEngine** 实现仍保留在 [../markdown_editor/markdown_editor.py](../markdown_editor/markdown_editor.py)，主流程已不再使用。
