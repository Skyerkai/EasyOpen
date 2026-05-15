# -*- coding: utf-8 -*-
"""Windows 系统级文件操作封装。

通过 ``SHFileOperationW`` 让本程序的删除/移动/复制/重命名走 Windows Shell：
    - 自动支持 UAC 提权、回收站、覆盖确认对话框、跨设备复制；
    - 操作落入 Shell 的撤销栈（Ctrl+Z 在 Explorer 中可用）；
    - 失败/取消不会抛异常，统一返回 ``(ok, aborted, message)``。

非 Windows 上所有方法都返回 ``(False, False, "not supported")``，调用方应回退到现有
``services.file_service`` / ``services.folder_service``。
"""

from __future__ import annotations

import logging
import os
import sys
from typing import Iterable, List, Optional, Tuple

_LOG = logging.getLogger(__name__)

WINDOWS_SHELL_OPS_AVAILABLE = sys.platform == "win32"

# 操作返回类型：``(ok, aborted, error_msg)``
ShellOpResult = Tuple[bool, bool, str]


def _join_paths(paths: Iterable[str]) -> str:
    """Build the SHFileOperation double-null-terminated string."""
    parts: List[str] = []
    for p in paths or []:
        if not p:
            continue
        ap = os.path.abspath(p)
        parts.append(ap)
    if not parts:
        return ""
    return "\0".join(parts) + "\0\0"


if WINDOWS_SHELL_OPS_AVAILABLE:
    import ctypes
    from ctypes import POINTER, Structure, c_int, c_void_p, c_wchar_p
    from ctypes import wintypes

    HWND = wintypes.HWND
    UINT = wintypes.UINT
    DWORD = wintypes.DWORD
    BOOL = wintypes.BOOL
    LPCWSTR = wintypes.LPCWSTR
    LPVOID = c_void_p
    INT_PTR = ctypes.c_ssize_t

    shell32 = ctypes.windll.shell32

    FO_MOVE = 0x0001
    FO_COPY = 0x0002
    FO_DELETE = 0x0003
    FO_RENAME = 0x0004

    FOF_MULTIDESTFILES = 0x0001
    FOF_SILENT = 0x0004
    FOF_RENAMEONCOLLISION = 0x0008
    FOF_NOCONFIRMATION = 0x0010
    FOF_WANTMAPPINGHANDLE = 0x0020
    FOF_ALLOWUNDO = 0x0040
    FOF_FILESONLY = 0x0080
    FOF_SIMPLEPROGRESS = 0x0100
    FOF_NOCONFIRMMKDIR = 0x0200
    FOF_NOERRORUI = 0x0400
    FOF_NOCOPYSECURITYATTRIBS = 0x0800
    FOF_NORECURSION = 0x1000
    FOF_NO_UI = FOF_SILENT | FOF_NOCONFIRMATION | FOF_NOERRORUI | FOF_NOCONFIRMMKDIR

    class SHFILEOPSTRUCTW(Structure):
        _fields_ = [
            ("hwnd", HWND),
            ("wFunc", UINT),
            ("pFrom", LPCWSTR),
            ("pTo", LPCWSTR),
            ("fFlags", wintypes.WORD),
            ("fAnyOperationsAborted", BOOL),
            ("hNameMappings", LPVOID),
            ("lpszProgressTitle", LPCWSTR),
        ]

    shell32.SHFileOperationW.argtypes = [POINTER(SHFILEOPSTRUCTW)]
    shell32.SHFileOperationW.restype = c_int

    def _run(op: int, sources: Iterable[str], destination: Optional[str], hwnd: int = 0,
             allow_undo: bool = True, confirm: bool = True) -> ShellOpResult:
        from_buf = _join_paths(sources)
        if not from_buf:
            return False, False, "empty source list"
        to_buf = ""
        if destination is not None:
            to_buf = _join_paths([destination])
        flags = 0
        if allow_undo:
            flags |= FOF_ALLOWUNDO
        if not confirm:
            flags |= FOF_NOCONFIRMATION | FOF_NOCONFIRMMKDIR
        struct = SHFILEOPSTRUCTW(
            hwnd=hwnd,
            wFunc=op,
            pFrom=from_buf,
            pTo=to_buf or None,
            fFlags=flags,
            fAnyOperationsAborted=False,
            hNameMappings=None,
            lpszProgressTitle=None,
        )
        try:
            rc = shell32.SHFileOperationW(ctypes.byref(struct))
        except Exception as e:  # noqa: BLE001
            _LOG.warning("SHFileOperationW failed: %s", e, exc_info=True)
            return False, False, str(e)
        aborted = bool(struct.fAnyOperationsAborted)
        if rc == 0 and not aborted:
            return True, False, ""
        if aborted:
            return False, True, "user aborted"
        return False, False, f"SHFileOperation rc=0x{rc & 0xFFFFFFFF:08X}"

else:  # pragma: no cover

    def _run(*_args, **_kw) -> ShellOpResult:
        return False, False, "not supported"


def shell_delete(paths: List[str], hwnd: int = 0, allow_recycle: bool = True, confirm: bool = True) -> ShellOpResult:
    """Send paths to recycle bin (or permanently delete with allow_recycle=False)."""
    if not WINDOWS_SHELL_OPS_AVAILABLE:
        return False, False, "not supported"
    return _run(FO_DELETE, paths, None, hwnd=hwnd, allow_undo=allow_recycle, confirm=confirm)


def shell_move(sources: List[str], destination: str, hwnd: int = 0, confirm: bool = True) -> ShellOpResult:
    if not WINDOWS_SHELL_OPS_AVAILABLE:
        return False, False, "not supported"
    return _run(FO_MOVE, sources, destination, hwnd=hwnd, allow_undo=True, confirm=confirm)


def shell_copy(sources: List[str], destination: str, hwnd: int = 0, confirm: bool = True) -> ShellOpResult:
    if not WINDOWS_SHELL_OPS_AVAILABLE:
        return False, False, "not supported"
    return _run(FO_COPY, sources, destination, hwnd=hwnd, allow_undo=True, confirm=confirm)


def shell_rename(old_path: str, new_path: str, hwnd: int = 0, confirm: bool = True) -> ShellOpResult:
    """SHFileOperation 的 ``FO_RENAME`` 仅限同目录改名；跨目录请用 shell_move。"""
    if not WINDOWS_SHELL_OPS_AVAILABLE:
        return False, False, "not supported"
    if os.path.dirname(os.path.abspath(old_path)) != os.path.dirname(os.path.abspath(new_path)):
        return shell_move([old_path], new_path, hwnd=hwnd, confirm=confirm)
    return _run(FO_RENAME, [old_path], new_path, hwnd=hwnd, allow_undo=True, confirm=confirm)
