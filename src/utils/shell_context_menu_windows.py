# -*- coding: utf-8 -*-
"""
与 Windows 资源管理器完全一致的「右键 Shell 扩展菜单」集成说明与辅助 API
================================================================================

本应用使用 Qt 自绘 QMenu，无法自动出现 Git/Tortoise 等 Shell 扩展项。若要在**不破坏**
现有 Python/Qt 逻辑的前提下接入系统菜单，通常有下列路线（按常见程度排序）：

1) **弹出系统属性表**  
   优先在**子进程**中调用 `SHObjectProperties`（开发环境：`python -c` + argv 传 UTF-8 路径；
   打包：PowerShell `Shell.Application`）。子进程创建**勿**使用 `close_fds=True`，否则在 Qt
   句柄多的进程里可能长时间阻塞主界面。子进程启动失败时再回退到进程内
   `ShellExecuteW` → `startfile` → `SHObjectProperties`。见 `open_windows_native_properties()`。

2) **在指定屏幕坐标弹出与资源管理器相同的上下文菜单**  
   典型实现（纯 ctypes，无需 pywin32）步骤概要：  
   - `SHParseDisplayName` / `ILCreateFromPath` 获取 `PIDL`  
   - `SHBindToParent` 得到 `IShellFolder` 与 child PIDL  
   - `IShellFolder::GetUIObjectOf(..., IID_IContextMenu)`  
   - `IContextMenu::QueryContextMenu` 填充 `HMENU`  
   - `TrackPopupMenu` 模态消息循环，`WM_COMMAND` 时 `IContextMenu::InvokeCommand`  
   - 释放 COM 接口与 PIDL  

   注意：必须在**创建菜单的线程**（一般为 UI 线程）调用 `TrackPopupMenu`；`HWND`
   需为有效顶层或桌面子窗口，否则部分 Shell 扩展行为异常。

3) **进程内嵌入 IExplorerBrowser / IShellView**  
   工作量大，相当于自宿主 Shell 视图，一般不用于仅要右键菜单的场景。

4) **启动 explorer.exe 并发送消息**  
   无法可靠弹出**指定坐标**的右键菜单，不推荐。

5) **使用第三方库**  
   例如 `pywin32` 封装 `win32com.shell` 可缩短样板代码，但增加发行依赖。

当前仓库：**已实现** `open_windows_native_properties`；完整 `IContextMenu` 轨道菜单可作为
后续独立任务加入（建议封装为 C++/小型 DLL 再由 Python 调，以减少 ctypes 维护成本）。
"""
from __future__ import annotations

import base64
import os
import sys
def _open_native_properties_detached(path: str) -> bool:
    """
    在独立子进程中打开系统「属性」，避免 SHObjectProperties 在当前进程 UI 线程上
    进入 Shell 模态循环。

    注意：在 Qt 等句柄很多的进程里对 Popen 使用 close_fds=True 可能导致创建子进程
    时长时间阻塞（主界面「未响应」），因此这里不传 close_fds。
    """
    try:
        import subprocess
    except Exception:
        return False

    popen_kw = {}
    # 1) 开发环境：独立 Python + argv 传 UTF-8 路径（base64），避免环境变量编码导致子进程读不到中文路径。
    #    ShellExecuteW + "properties" 适用于文件、文件夹、驱动器根（F:\）以及 OneDrive 等特殊位置，
    #    比 SHObjectProperties(SHOP_FILEPATH) 更接近资源管理器右键「属性」。
    if not getattr(sys, "frozen", False):
        try:
            b64 = base64.urlsafe_b64encode(path.encode("utf-8")).decode("ascii")
            code = (
                "import os,sys,ctypes,base64,time\n"
                "from ctypes import wintypes\n"
                "p=base64.urlsafe_b64decode(sys.argv[1]).decode('utf-8')\n"
                "if not p or not os.path.exists(p): raise SystemExit(1)\n"
                "ole32=ctypes.windll.ole32\n"
                "ole32.CoInitializeEx(None,0x2|0x4)\n"
                "fn=ctypes.windll.shell32.ShellExecuteW\n"
                "fn.argtypes=[wintypes.HWND,wintypes.LPCWSTR,wintypes.LPCWSTR,"
                "wintypes.LPCWSTR,wintypes.LPCWSTR,ctypes.c_int]\n"
                "fn.restype=wintypes.HINSTANCE\n"
                "ret=fn(None,'properties',p,None,None,5)\n"
                "ok=int(ret) if ret is not None else 0\n"
                "if ok>32:\n"
                "    time.sleep(0.6)\n"
                "    raise SystemExit(0)\n"
                "SHOP_FILEPATH=2\n"
                "fn2=ctypes.windll.shell32.SHObjectProperties\n"
                "fn2.argtypes=[wintypes.HWND,wintypes.DWORD,wintypes.LPCWSTR,wintypes.LPCWSTR]\n"
                "fn2.restype=wintypes.BOOL\n"
                "fn2(None,SHOP_FILEPATH,p,None)\n"
            )
            subprocess.Popen([sys.executable, "-c", code, b64], **popen_kw)
            return True
        except Exception:
            pass

    # 2) 打包或 Python 子进程不可用：PowerShell 单引号内嵌路径（Unicode 安全，避免路径中含 {} 时 format 出错）。
    #    驱动器根目录（如 F:\）的 leaf 为空，需要走 NameSpace($p).Self.InvokeVerb 路径。
    try:
        pes = path.replace("'", "''")
        ps = (
            "$p = '" + pes + "'; "
            "if ((-not $p) -or (-not (Test-Path -LiteralPath $p))) { exit 1 }; "
            "$sh = New-Object -ComObject Shell.Application; "
            "$item = $null; "
            "$leaf = Split-Path -LiteralPath $p -Leaf; "
            "if ([string]::IsNullOrEmpty($leaf)) { "
            "    $ns = $sh.Namespace($p); "
            "    if ($ns -ne $null -and $ns.Self -ne $null) { $item = $ns.Self } "
            "} else { "
            "    $folder = Split-Path -LiteralPath $p; "
            "    $ns = $sh.Namespace($folder); "
            "    if ($ns -ne $null) { $item = $ns.ParseName($leaf) } "
            "}; "
            "if ($item -eq $null) { exit 2 }; "
            "$item.InvokeVerb('properties'); "
            "Start-Sleep -Milliseconds 600"
        )
        subprocess.Popen(
            [
                "powershell.exe",
                "-NoLogo",
                "-NoProfile",
                "-STA",
                "-ExecutionPolicy",
                "Bypass",
                "-Command",
                ps,
            ],
            **popen_kw,
        )
        return True
    except Exception:
        return False


def _open_native_properties_in_process(path: str) -> bool:
    """在当前进程内打开（可能短暂阻塞 UI）；优先 ShellExecute / startfile，最后才 SHObjectProperties。"""
    try:
        import ctypes
        from ctypes import wintypes

        ShellExecuteW = ctypes.windll.shell32.ShellExecuteW
        ShellExecuteW.argtypes = [
            wintypes.HWND,
            wintypes.LPCWSTR,
            wintypes.LPCWSTR,
            wintypes.LPCWSTR,
            wintypes.LPCWSTR,
            ctypes.c_int,
        ]
        ShellExecuteW.restype = wintypes.HINSTANCE
        SW_SHOW = 5
        ret = ShellExecuteW(None, "properties", path, None, None, SW_SHOW)
        if ret is not None and int(ret) > 32:
            return True
    except Exception:
        pass
    try:
        os.startfile(path, "properties")
        return True
    except (OSError, AttributeError, ValueError):
        pass
    try:
        import ctypes
        from ctypes import wintypes

        SHOP_FILEPATH = 2
        SHObjectProperties = ctypes.windll.shell32.SHObjectProperties
        SHObjectProperties.argtypes = [
            wintypes.HWND,
            wintypes.DWORD,
            wintypes.LPCWSTR,
            wintypes.LPCWSTR,
        ]
        SHObjectProperties.restype = wintypes.BOOL
        if SHObjectProperties(None, SHOP_FILEPATH, path, None):
            return True
    except Exception:
        pass
    return False


def open_windows_native_properties(path: str) -> bool:
    """在 Windows 上打开系统自带的「属性」对话框（含安全/共享等标签）。失败返回 False。

    优先在独立子进程中打开（避免 SHObjectProperties 阻塞 UI 线程）；若子进程启动失败，
    再回退到进程内 ShellExecuteW("properties") → os.startfile → SHObjectProperties。
    """
    if sys.platform != "win32" or not path:
        return False
    try:
        abs_path = os.path.abspath(path)
    except Exception:
        return False
    if not os.path.exists(abs_path):
        return False
    if _open_native_properties_detached(abs_path):
        return True
    return _open_native_properties_in_process(abs_path)


def open_windows_native_properties_multi(paths) -> bool:
    """对多个路径逐个打开系统属性对话框（每个走独立子进程，互不阻塞 UI）。

    Args:
        paths: 绝对路径列表；缺失/重复项会被忽略。
    Returns:
        至少一个路径成功启动子进程返回 True；全部失败时返回 False。
    """
    if sys.platform != "win32":
        return False
    seen = set()
    started = 0
    for p in paths or []:
        if not p:
            continue
        try:
            ap = os.path.abspath(p)
        except Exception:
            continue
        if ap in seen or not os.path.exists(ap):
            continue
        seen.add(ap)
        if _open_native_properties_detached(ap):
            started += 1
    return started > 0
