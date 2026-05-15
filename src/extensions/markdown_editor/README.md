# Markdown 扩展（启动器）

主程序中的「Markdown 编辑预览」已通过 [MarkdownEditorPluginManager](manager.py) **启动 PyWry 子进程**，入口模块为 [`extensions.markdown_vault`](../markdown_vault/README.md)。

本目录下的 `markdown_editor.py` 与 Qt **WebEngine** 资源为**历史实现**，保留作参考；新开发与安装说明请以 **markdown_vault** 为准。
