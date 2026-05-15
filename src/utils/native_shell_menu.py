# -*- coding: utf-8 -*-
"""
Native Windows context menu bridge.

将本程序自定义命令（顶部）与 Windows Shell 原生 IContextMenu（底部）融合在同一张 HMENU
中弹出，外观与行为接近 Windows 资源管理器，并自然显示 Git/WinRAR/Defender/WPS/「发送到」
等 Shell 扩展项。

仅 Windows 可用；非 Windows、虚拟路径（如「此电脑」）、初始化失败等情况下应回退到
现有的 Qt QMenu 实现。

设计要点：
- 顶部使用本程序的 action_id（命令 ID 范围 1..1000）。
- 底部由 ``IContextMenu::QueryContextMenu`` 注入（命令 ID 起始 1001，上限 0x7FFF）。
- ``TrackPopupMenuEx`` 取得用户选择后：
  * <= 1000 -> 返回 ``("app", action_id)`` 让上层走原有动作分发；
  * >= 1001 -> ``IContextMenu::InvokeCommand`` 由 Shell 自身执行；返回 ``("shell", "")``。
- 创建一个隐藏 helper 顶层窗口承载菜单消息，WndProc 将
  ``WM_INITMENUPOPUP/WM_DRAWITEM/WM_MEASUREITEM/WM_MENUCHAR`` 转发给 IContextMenu2/3，
  这样 Shell 的延迟填充子菜单（如「发送到」）和 owner-drawn 项可正常工作。
"""
from __future__ import annotations

import logging
import os
import sys
import threading
import time
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

_LOG = logging.getLogger(__name__)

NATIVE_MENU_AVAILABLE = sys.platform == "win32"

RESULT_APP = "app"
RESULT_SHELL = "shell"
RESULT_DISMISS = "dismiss"

_APP_CMD_FIRST = 1
_APP_CMD_LAST = 1000
_SHELL_CMD_FIRST = 1001
_SHELL_CMD_LAST = 0x7FFF


@dataclass
class NativeMenuItem:
    """A single entry in the app-command top section.

    若 ``is_separator`` 为真则忽略其它字段；
    若 ``submenu`` 非空则作为弹出子菜单（``label`` 为子菜单标题）。
    """

    action_id: str = ""
    label: str = ""
    enabled: bool = True
    is_separator: bool = False
    is_default: bool = False
    submenu: List["NativeMenuItem"] = field(default_factory=list)


@dataclass
class NativeMenuCallOutcome:
    """Interruptible wrapper outcome for native shell context menu invocation."""

    result: Optional[Tuple[str, str]]
    elapsed_ms: int = 0
    timed_out: bool = False
    risk: bool = False
    stage: str = ""
    reason: str = ""


def show_native_menu(
    hwnd_owner: int,
    x: int,
    y: int,
    paths: List[str],
    is_background: bool,
    app_items: List[NativeMenuItem],
    background_folder: Optional[str] = None,
    extended_verbs: bool = False,
    allowed_shell_classifications: Optional[set[str]] = None,
) -> Optional[Tuple[str, str]]:
    """Show the merged native context menu and dispatch the selected command.

    Args:
        hwnd_owner: 调用方的 HWND（仅作位置参考，实际消息走内部 helper 窗口）。
        x, y: 屏幕坐标。
        paths: 选中项的绝对路径（item 菜单时必填，且应在同一父目录下）。
        is_background: 是否为文件夹空白处右键。
        app_items: 顶部本软件命令描述符。
        background_folder: 背景菜单时的目标文件夹（``is_background`` 为真时必填）。
        extended_verbs: 是否附加 ``CMF_EXTENDEDVERBS``（按住 Shift 时为真，类似资源管理器）。

    Returns:
        ``("app", action_id)`` 用户选择本软件命令；
        ``("shell", "")`` 用户选择 Shell 命令并已成功调用；
        ``("dismiss", "")`` 用户取消（点击菜单外或 ESC）；
        ``None`` 原生菜单不可用或初始化失败，调用方应回退到 Qt 菜单。
    """
    if not NATIVE_MENU_AVAILABLE:
        return None
    co_token = _co_init_apartment()
    try:
        if is_background:
            if not background_folder or not os.path.isdir(background_folder):
                return None
            return _impl_show_background(int(hwnd_owner or 0), int(x), int(y), background_folder, list(app_items), bool(extended_verbs), allowed_shell_classifications)
        if not paths:
            return None
        return _impl_show_items(int(hwnd_owner or 0), int(x), int(y), list(paths), list(app_items), bool(extended_verbs), allowed_shell_classifications)
    except Exception:  # noqa: BLE001
        _LOG.warning("native shell menu failed", exc_info=True)
        return None
    finally:
        _co_uninit_apartment(co_token)


def show_native_menu_guarded(
    *,
    hwnd_owner: int,
    x: int,
    y: int,
    paths: List[str],
    is_background: bool,
    app_items: List[NativeMenuItem],
    background_folder: Optional[str] = None,
    extended_verbs: bool = False,
    allowed_shell_classifications: Optional[set[str]] = None,
    timeout_ms: int = 900,
    watchdog_ms: int = 1200,
    max_shell_objects: int = 100,
    chunk_size: int = 100,
) -> NativeMenuCallOutcome:
    """Guarded native menu call with pre-build split, fast-fail and watchdog timer.

    将 PIDL/上下文对象构建与 UI 交互阶段拆分：先做轻量前置校验，随后在 watchdog 下执行高风险阶段。
    """
    started = time.perf_counter()

    if not NATIVE_MENU_AVAILABLE:
        return NativeMenuCallOutcome(result=None, stage="prepare", reason="native_unavailable")
    if is_background:
        if not background_folder or not os.path.isdir(background_folder):
            return NativeMenuCallOutcome(result=None, stage="prepare", reason="invalid_background")
        prepared_paths: List[str] = []
    else:
        prepared_paths = [p for p in (paths or []) if p and os.path.exists(p)]
        if not prepared_paths:
            return NativeMenuCallOutcome(result=None, stage="prepare", reason="no_valid_paths")

    # 多选/跨目录/背景场景统一走独立限制逻辑：严控 shell 对象数量并分块。
    limited_paths = prepared_paths[: max(1, int(max_shell_objects))]
    chunks = [limited_paths[i:i + max(1, int(chunk_size))] for i in range(0, len(limited_paths), max(1, int(chunk_size)))] or [[]]

    co_token = _co_init_apartment()
    try:
        best_result: Optional[Tuple[str, str]] = None
        for chunk in chunks:
            stage = "ui_interaction"
            worker_result: dict = {"value": None, "done": False}

            def _run_call():
                try:
                    worker_result["value"] = show_native_menu(
                        hwnd_owner=hwnd_owner,
                        x=x,
                        y=y,
                        paths=chunk,
                        is_background=is_background,
                        app_items=app_items,
                        background_folder=background_folder,
                        extended_verbs=extended_verbs,
                        allowed_shell_classifications=allowed_shell_classifications,
                    )
                finally:
                    worker_result["done"] = True

            th = threading.Thread(target=_run_call, daemon=True)
            th.start()
            th.join(max(0.01, float(timeout_ms) / 1000.0))
            elapsed_ms = int((time.perf_counter() - started) * 1000)
            if th.is_alive():
                return NativeMenuCallOutcome(
                    result=None,
                    elapsed_ms=elapsed_ms,
                    timed_out=True,
                    risk=True,
                    stage=stage,
                    reason="timeout",
                )
            if elapsed_ms >= int(watchdog_ms):
                return NativeMenuCallOutcome(
                    result=None,
                    elapsed_ms=elapsed_ms,
                    timed_out=False,
                    risk=True,
                    stage=stage,
                    reason="watchdog_risk",
                )
            best_result = worker_result["value"]
            if best_result is not None:
                break
        return NativeMenuCallOutcome(result=best_result, elapsed_ms=int((time.perf_counter() - started) * 1000), stage="done")
    finally:
        _co_uninit_apartment(co_token)


# =============================================================================
# Implementation
# =============================================================================
if NATIVE_MENU_AVAILABLE:
    import ctypes
    from ctypes import (
        POINTER,
        Structure,
        WINFUNCTYPE,
        byref,
        c_int,
        c_long,
        c_short,
        c_ssize_t,
        c_ubyte,
        c_uint,
        c_ulong,
        c_void_p,
        c_wchar_p,
        wintypes,
    )

    HRESULT = c_long
    ULONG = c_ulong
    LRESULT = c_ssize_t
    WPARAM = ctypes.c_size_t
    LPARAM = c_ssize_t

    HWND = wintypes.HWND
    UINT = wintypes.UINT
    DWORD = wintypes.DWORD
    HMENU = wintypes.HMENU
    BOOL = wintypes.BOOL
    HANDLE = wintypes.HANDLE
    HINSTANCE = wintypes.HINSTANCE
    HICON = wintypes.HICON
    HBRUSH = wintypes.HBRUSH
    LPCWSTR = wintypes.LPCWSTR
    ATOM = wintypes.ATOM

    ole32 = ctypes.windll.ole32
    shell32 = ctypes.windll.shell32
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32

    # ---- GUIDs ----------------------------------------------------------------
    class GUID(Structure):
        _fields_ = [
            ("Data1", DWORD),
            ("Data2", wintypes.WORD),
            ("Data3", wintypes.WORD),
            ("Data4", c_ubyte * 8),
        ]

    ole32.CLSIDFromString.argtypes = [LPCWSTR, POINTER(GUID)]
    ole32.CLSIDFromString.restype = HRESULT

    def _guid(s: str) -> GUID:
        g = GUID()
        hr = ole32.CLSIDFromString(s, byref(g))
        if hr != 0:
            raise OSError(f"CLSIDFromString failed for {s}: hr=0x{hr & 0xFFFFFFFF:08X}")
        return g

    IID_IShellFolder = _guid("{000214E6-0000-0000-C000-000000000046}")
    IID_IContextMenu = _guid("{000214E4-0000-0000-C000-000000000046}")
    IID_IContextMenu2 = _guid("{000214F4-0000-0000-C000-000000000046}")
    IID_IContextMenu3 = _guid("{BCFCE0A0-EC17-11D0-8D10-00A0C90F2719}")
    IID_IShellItemArray = _guid("{B63EA76D-1F85-456F-A19C-48159EFA858B}")
    IID_IShellItem = _guid("{43826D1E-E718-42EE-BC55-A1E261C37BFE}")
    BHID_SFUIObject = _guid("{3981E225-F559-11D3-8E3A-00C04F6837D5}")

    # ---- Constants ------------------------------------------------------------
    S_OK = 0
    SW_SHOWNORMAL = 1

    CMF_NORMAL = 0
    CMF_EXPLORE = 0x4
    CMF_CANRENAME = 0x10
    CMF_ITEMMENU = 0x80
    CMF_EXTENDEDVERBS = 0x100

    TPM_RETURNCMD = 0x100
    TPM_RIGHTBUTTON = 0x2
    TPM_LEFTBUTTON = 0x0
    TPM_VERPOSANIMATION = 0x1000

    CMIC_MASK_UNICODE = 0x00004000
    CMIC_MASK_PTINVOKE = 0x20000000

    MF_STRING = 0x0
    MF_SEPARATOR = 0x800
    MF_POPUP = 0x10
    MF_GRAYED = 0x1
    MF_DISABLED = 0x2
    MF_BYPOSITION = 0x400
    MF_BYCOMMAND = 0x0
    MFS_DEFAULT = 0x1000

    WM_INITMENUPOPUP = 0x0117
    WM_DRAWITEM = 0x002B
    WM_MEASUREITEM = 0x002C
    WM_MENUCHAR = 0x0120

    GWLP_WNDPROC = -4

    # ---- Win32 function signatures -------------------------------------------
    ole32.CoTaskMemFree.argtypes = [c_void_p]
    ole32.CoTaskMemFree.restype = None

    ole32.CoInitializeEx.argtypes = [c_void_p, DWORD]
    ole32.CoInitializeEx.restype = HRESULT

    ole32.CoUninitialize.argtypes = []
    ole32.CoUninitialize.restype = None

    COINIT_APARTMENTTHREADED = 0x2
    COINIT_DISABLE_OLE1DDE = 0x4
    RPC_E_CHANGED_MODE = 0x80010106 - 0x100000000  # signed HRESULT cast

    def _co_init_apartment() -> int:
        """Returns a token: 1 = need CoUninitialize, 0 = already initialized / different mode."""
        try:
            hr = ole32.CoInitializeEx(None, COINIT_APARTMENTTHREADED | COINIT_DISABLE_OLE1DDE)
        except Exception:  # noqa: BLE001
            return 0
        if hr == 0 or hr == 1:  # S_OK or S_FALSE
            return 1
        return 0

    def _co_uninit_apartment(token: int) -> None:
        if token:
            try:
                ole32.CoUninitialize()
            except Exception:  # noqa: BLE001
                pass

    shell32.SHGetDesktopFolder.argtypes = [POINTER(c_void_p)]
    shell32.SHGetDesktopFolder.restype = HRESULT

    shell32.SHBindToParent.argtypes = [c_void_p, POINTER(GUID), POINTER(c_void_p), POINTER(c_void_p)]
    shell32.SHBindToParent.restype = HRESULT

    shell32.ILCreateFromPathW.argtypes = [LPCWSTR]
    shell32.ILCreateFromPathW.restype = c_void_p

    shell32.ILFindLastID.argtypes = [c_void_p]
    shell32.ILFindLastID.restype = c_void_p

    shell32.ILFree.argtypes = [c_void_p]
    shell32.ILFree.restype = None

    try:
        shell32.SHCreateShellItemArrayFromIDLists.argtypes = [UINT, POINTER(c_void_p), POINTER(c_void_p)]
        shell32.SHCreateShellItemArrayFromIDLists.restype = HRESULT
        _HAS_SHCreateShellItemArrayFromIDLists = True
    except (AttributeError, OSError):
        _HAS_SHCreateShellItemArrayFromIDLists = False

    def _shell_item_array_bind_to_handler(this: int, bhid: GUID, iid: GUID) -> Tuple[int, Optional[int]]:
        """IShellItemArray::BindToHandler(pbc=NULL, bhid, iid, &ppv) → vtable slot 5."""
        fn = _vfn(this, 5, HRESULT, [c_void_p, POINTER(GUID), POINTER(GUID), POINTER(c_void_p)])
        ppv = c_void_p()
        hr = fn(this, None, byref(bhid), byref(iid), byref(ppv))
        return hr, (ppv.value if hr == S_OK and ppv.value else None)

    user32.CreatePopupMenu.argtypes = []
    user32.CreatePopupMenu.restype = HMENU

    user32.DestroyMenu.argtypes = [HMENU]
    user32.DestroyMenu.restype = BOOL

    user32.AppendMenuW.argtypes = [HMENU, UINT, ctypes.c_size_t, LPCWSTR]
    user32.AppendMenuW.restype = BOOL

    user32.InsertMenuW.argtypes = [HMENU, UINT, UINT, ctypes.c_size_t, LPCWSTR]
    user32.InsertMenuW.restype = BOOL

    user32.SetMenuDefaultItem.argtypes = [HMENU, UINT, UINT]
    user32.SetMenuDefaultItem.restype = BOOL

    user32.TrackPopupMenuEx.argtypes = [HMENU, UINT, c_int, c_int, HWND, c_void_p]
    user32.TrackPopupMenuEx.restype = BOOL

    user32.DefWindowProcW.argtypes = [HWND, UINT, WPARAM, LPARAM]
    user32.DefWindowProcW.restype = LRESULT

    user32.LoadCursorW.argtypes = [HINSTANCE, LPCWSTR]
    user32.LoadCursorW.restype = HANDLE

    user32.DestroyWindow.argtypes = [HWND]
    user32.DestroyWindow.restype = BOOL

    kernel32.GetModuleHandleW.argtypes = [LPCWSTR]
    kernel32.GetModuleHandleW.restype = HINSTANCE

    kernel32.GetLastError.argtypes = []
    kernel32.GetLastError.restype = DWORD

    # ---- Helper: COM vtable call ---------------------------------------------
    def _vfn(this: int, slot: int, restype, argtypes):
        vptr = ctypes.cast(this, POINTER(c_void_p))[0]
        fnaddr = ctypes.cast(vptr, POINTER(c_void_p))[slot]
        return WINFUNCTYPE(restype, *([c_void_p] + list(argtypes)))(fnaddr)

    def _release(this: Optional[int]):
        if not this:
            return
        try:
            fn = _vfn(this, 2, ULONG, [])
            fn(this)
        except Exception:  # noqa: BLE001
            pass

    def _qi(this: Optional[int], iid: GUID) -> Optional[int]:
        if not this:
            return None
        try:
            fn = _vfn(this, 0, HRESULT, [POINTER(GUID), POINTER(c_void_p)])
            ppv = c_void_p()
            hr = fn(this, byref(iid), byref(ppv))
            return ppv.value if hr == S_OK and ppv.value else None
        except Exception:  # noqa: BLE001
            return None

    # IShellFolder
    def _isf_BindToObject(this: int, pidl: int, iid: GUID) -> Tuple[int, Optional[int]]:
        fn = _vfn(this, 5, HRESULT, [c_void_p, c_void_p, POINTER(GUID), POINTER(c_void_p)])
        ppv = c_void_p()
        hr = fn(this, pidl, None, byref(iid), byref(ppv))
        return hr, (ppv.value if hr == S_OK and ppv.value else None)

    def _isf_CreateViewObject(this: int, hwnd: int, iid: GUID) -> Tuple[int, Optional[int]]:
        fn = _vfn(this, 8, HRESULT, [HWND, POINTER(GUID), POINTER(c_void_p)])
        ppv = c_void_p()
        hr = fn(this, hwnd, byref(iid), byref(ppv))
        return hr, (ppv.value if hr == S_OK and ppv.value else None)

    def _isf_GetUIObjectOf(this: int, hwnd: int, apidl_array, iid: GUID) -> Tuple[int, Optional[int]]:
        fn = _vfn(
            this,
            10,
            HRESULT,
            [HWND, UINT, POINTER(c_void_p), POINTER(GUID), POINTER(UINT), POINTER(c_void_p)],
        )
        cidl = len(apidl_array)
        arr = (c_void_p * cidl)(*apidl_array)
        ppv = c_void_p()
        hr = fn(this, hwnd, cidl, arr, byref(iid), None, byref(ppv))
        return hr, (ppv.value if hr == S_OK and ppv.value else None)

    # IContextMenu
    def _icm_QueryContextMenu(this: int, hmenu: int, indexMenu: int, idCmdFirst: int, idCmdLast: int, uFlags: int) -> int:
        fn = _vfn(this, 3, HRESULT, [HMENU, UINT, UINT, UINT, UINT])
        return fn(this, hmenu, indexMenu, idCmdFirst, idCmdLast, uFlags)

    def _icm_InvokeCommand(this: int, lpici_ptr) -> int:
        fn = _vfn(this, 4, HRESULT, [c_void_p])
        return fn(this, lpici_ptr)

    GCS_VERBA = 0x0
    GCS_VERBW = 0x4

    def _icm_GetCommandStringW(this: int, idCmd: int, cch: int = 260) -> str:
        try:
            fn = _vfn(
                this,
                5,
                HRESULT,
                [ctypes.c_size_t, UINT, POINTER(UINT), c_void_p, UINT],
            )
            buf = ctypes.create_unicode_buffer(cch)
            hr = fn(this, idCmd, GCS_VERBW, None, ctypes.cast(buf, c_void_p), cch)
            if hr == S_OK:
                return buf.value or ""
        except Exception:  # noqa: BLE001
            return ""
        return ""

    def _icm_GetCommandStringA(this: int, idCmd: int, cch: int = 260) -> str:
        """ANSI verb fallback (some shell extensions only implement GCS_VERBA)."""
        try:
            fn = _vfn(
                this,
                5,
                HRESULT,
                [ctypes.c_size_t, UINT, POINTER(UINT), c_void_p, UINT],
            )
            buf = ctypes.create_string_buffer(cch)
            hr = fn(this, idCmd, GCS_VERBA, None, ctypes.cast(buf, c_void_p), cch)
            if hr == S_OK:
                try:
                    return (buf.value or b"").decode("mbcs", errors="ignore")
                except Exception:  # noqa: BLE001
                    return ""
        except Exception:  # noqa: BLE001
            return ""
        return ""

    user32.GetMenuStringW.argtypes = [HMENU, UINT, c_void_p, c_int, UINT]
    user32.GetMenuStringW.restype = c_int

    def _menu_item_text(hmenu: int, cmd_id: int, cch: int = 260) -> str:
        """通过 GetMenuStringW 取得用户点击的菜单项显示文本（含助记符），用于本地化兜底识别。"""
        try:
            buf = ctypes.create_unicode_buffer(cch)
            n = user32.GetMenuStringW(hmenu, cmd_id, ctypes.cast(buf, c_void_p), cch, MF_BYCOMMAND)
            if n > 0:
                return buf.value or ""
        except Exception:  # noqa: BLE001
            return ""
        return ""

    def _classify_shell_command(verb: str, menu_text: str) -> str:
        """识别 Shell 项动作：返回 'properties' / 'rename' / 'open' / ''。"""
        v = (verb or "").strip().lower()
        if v in ("properties", "rename", "open"):
            return v
        text = (menu_text or "").strip()
        if not text:
            return ""
        # 去除助记符 (&X) 与快捷键提示，只保留可见文本
        cleaned = text
        for ch in ("\t", "(&"):
            idx = cleaned.find(ch)
            if idx >= 0:
                cleaned = cleaned[:idx]
        cleaned = cleaned.replace("&", "").strip()
        lower = cleaned.lower()
        if "属性" in cleaned or "properties" in lower:
            return "properties"
        if "重命名" in cleaned or "rename" in lower:
            return "rename"
        if "打开" in cleaned or lower in ("open", "open in new window"):
            return "open"
        return ""

    # IContextMenu2 / 3 (HandleMenuMsg / HandleMenuMsg2)
    def _icm2_HandleMenuMsg(this: int, msg: int, wparam: int, lparam: int) -> int:
        fn = _vfn(this, 6, HRESULT, [UINT, WPARAM, LPARAM])
        return fn(this, msg, wparam, lparam)

    def _icm3_HandleMenuMsg2(this: int, msg: int, wparam: int, lparam: int) -> Tuple[int, int]:
        fn = _vfn(this, 7, HRESULT, [UINT, WPARAM, LPARAM, POINTER(LRESULT)])
        plres = LRESULT(0)
        hr = fn(this, msg, wparam, lparam, byref(plres))
        return hr, plres.value

    # ---- Structures -----------------------------------------------------------
    class POINT(Structure):
        _fields_ = [("x", c_long), ("y", c_long)]

    class CMINVOKECOMMANDINFOEX(Structure):
        _fields_ = [
            ("cbSize", DWORD),
            ("fMask", DWORD),
            ("hwnd", HWND),
            ("lpVerb", c_void_p),  # LPCSTR or MAKEINTRESOURCEA
            ("lpParameters", ctypes.c_char_p),
            ("lpDirectory", ctypes.c_char_p),
            ("nShow", c_int),
            ("dwHotKey", DWORD),
            ("hIcon", HANDLE),
            ("lpTitle", ctypes.c_char_p),
            ("lpVerbW", LPCWSTR),
            ("lpParametersW", LPCWSTR),
            ("lpDirectoryW", LPCWSTR),
            ("lpTitleW", LPCWSTR),
            ("ptInvoke", POINT),
        ]

    WNDPROC = WINFUNCTYPE(LRESULT, HWND, UINT, WPARAM, LPARAM)

    class WNDCLASSEXW(Structure):
        _fields_ = [
            ("cbSize", UINT),
            ("style", UINT),
            ("lpfnWndProc", WNDPROC),
            ("cbClsExtra", c_int),
            ("cbWndExtra", c_int),
            ("hInstance", HINSTANCE),
            ("hIcon", HICON),
            ("hCursor", HANDLE),
            ("hbrBackground", HBRUSH),
            ("lpszMenuName", LPCWSTR),
            ("lpszClassName", LPCWSTR),
            ("hIconSm", HICON),
        ]

    user32.RegisterClassExW.argtypes = [POINTER(WNDCLASSEXW)]
    user32.RegisterClassExW.restype = ATOM

    user32.CreateWindowExW.argtypes = [
        DWORD,
        LPCWSTR,
        LPCWSTR,
        DWORD,
        c_int,
        c_int,
        c_int,
        c_int,
        HWND,
        HMENU,
        HINSTANCE,
        c_void_p,
    ]
    user32.CreateWindowExW.restype = HWND

    # ---- Helper window for menu message forwarding ---------------------------
    _g_helper_class_atom: Optional[int] = None
    _g_wndproc_keepalive = None  # WNDPROC instance must outlive class registration
    _g_active_ctx_menu: Optional[int] = None  # current IContextMenu* during TrackPopupMenu
    _g_class_name = "OpenLM_NativeShellMenuOwner"

    def _menu_wnd_proc(hwnd, msg, wparam, lparam):
        ctx = _g_active_ctx_menu
        if ctx and msg in (WM_INITMENUPOPUP, WM_DRAWITEM, WM_MEASUREITEM, WM_MENUCHAR):
            icm3 = _qi(ctx, IID_IContextMenu3)
            if icm3:
                try:
                    hr, lres = _icm3_HandleMenuMsg2(icm3, msg, wparam, lparam)
                    if hr == S_OK:
                        if msg == WM_INITMENUPOPUP:
                            return 0
                        return lres
                finally:
                    _release(icm3)
            icm2 = _qi(ctx, IID_IContextMenu2)
            if icm2:
                try:
                    hr = _icm2_HandleMenuMsg(icm2, msg, wparam, lparam)
                    if hr == S_OK:
                        if msg in (WM_DRAWITEM, WM_MEASUREITEM):
                            return 1
                        return 0
                finally:
                    _release(icm2)
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _ensure_helper_class() -> int:
        global _g_helper_class_atom, _g_wndproc_keepalive
        if _g_helper_class_atom is not None:
            return _g_helper_class_atom
        _g_wndproc_keepalive = WNDPROC(_menu_wnd_proc)
        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        wc.style = 0
        wc.lpfnWndProc = _g_wndproc_keepalive
        wc.cbClsExtra = 0
        wc.cbWndExtra = 0
        wc.hInstance = kernel32.GetModuleHandleW(None)
        wc.hIcon = None
        wc.hCursor = user32.LoadCursorW(None, LPCWSTR(32512))  # IDC_ARROW
        wc.hbrBackground = None
        wc.lpszMenuName = None
        wc.lpszClassName = _g_class_name
        wc.hIconSm = None
        atom = user32.RegisterClassExW(byref(wc))
        if not atom:
            err = kernel32.GetLastError()
            ERROR_CLASS_ALREADY_EXISTS = 1410
            if err != ERROR_CLASS_ALREADY_EXISTS:
                raise OSError(f"RegisterClassExW failed: {err}")
            atom = 1
        _g_helper_class_atom = atom
        return atom

    def _create_helper_window() -> int:
        _ensure_helper_class()
        hwnd = user32.CreateWindowExW(
            0,
            _g_class_name,
            "OpenLM Menu Helper",
            0,
            0,
            0,
            0,
            0,
            None,
            None,
            kernel32.GetModuleHandleW(None),
            None,
        )
        if not hwnd:
            raise OSError(f"CreateWindowExW failed: {kernel32.GetLastError()}")
        return hwnd

    # ---- App-command HMENU population ----------------------------------------
    def _populate_app_section(hmenu: int, items: List[NativeMenuItem]) -> Tuple[int, dict, list]:
        """Append app commands at the top. Returns (next_index, id_to_action, owned_submenus).

        id_to_action: cmd id -> action_id 字符串映射。
        owned_submenus: 创建出的子菜单 HMENU 列表（菜单关闭后调用 DestroyMenu 释放）。
        """
        id_to_action: dict = {}
        owned_submenus: list = []
        next_id = _APP_CMD_FIRST
        index = 0
        last_was_separator = True
        for item in items:
            if item.is_separator:
                if not last_was_separator:
                    user32.InsertMenuW(hmenu, index, MF_BYPOSITION | MF_SEPARATOR, 0, None)
                    index += 1
                    last_was_separator = True
                continue
            if item.submenu:
                sub = user32.CreatePopupMenu()
                if not sub:
                    continue
                owned_submenus.append(sub)
                _populate_submenu(sub, item.submenu, id_to_action, [next_id])
                # 由 _populate_submenu 内部递增 next_id；这里用列表传引用解决闭包问题
                # 重新读取下一可用 id：通过 max(id_to_action) 计算
                if id_to_action:
                    next_id = max(id_to_action.keys()) + 1
                flags = MF_BYPOSITION | MF_POPUP
                if not item.enabled:
                    flags |= MF_GRAYED
                user32.InsertMenuW(hmenu, index, flags, sub, item.label or "")
                index += 1
                last_was_separator = False
                continue
            if not item.action_id:
                continue
            cmd = next_id
            next_id += 1
            if next_id > _APP_CMD_LAST:
                _LOG.warning("app menu items exceed %d, truncating", _APP_CMD_LAST)
                break
            id_to_action[cmd] = item.action_id
            flags = MF_BYPOSITION | MF_STRING
            if not item.enabled:
                flags |= MF_GRAYED
            user32.InsertMenuW(hmenu, index, flags, cmd, item.label or "")
            if item.is_default:
                user32.SetMenuDefaultItem(hmenu, cmd, 0)  # by command
            index += 1
            last_was_separator = False
        # 末尾分隔符（与 Shell 区分）
        if index > 0 and not last_was_separator:
            user32.InsertMenuW(hmenu, index, MF_BYPOSITION | MF_SEPARATOR, 0, None)
            index += 1
        return index, id_to_action, owned_submenus

    def _populate_submenu(hmenu: int, items: List[NativeMenuItem], id_to_action: dict, next_id_ref: list) -> None:
        for item in items:
            if item.is_separator:
                user32.AppendMenuW(hmenu, MF_SEPARATOR, 0, None)
                continue
            if item.submenu:
                sub = user32.CreatePopupMenu()
                if not sub:
                    continue
                _populate_submenu(sub, item.submenu, id_to_action, next_id_ref)
                flags = MF_POPUP | (MF_GRAYED if not item.enabled else 0)
                user32.AppendMenuW(hmenu, flags, sub, item.label or "")
                continue
            if not item.action_id:
                continue
            cmd = next_id_ref[0]
            next_id_ref[0] += 1
            if cmd > _APP_CMD_LAST:
                _LOG.warning("app submenu item id exceeds %d, dropping", _APP_CMD_LAST)
                continue
            id_to_action[cmd] = item.action_id
            flags = MF_STRING | (MF_GRAYED if not item.enabled else 0)
            user32.AppendMenuW(hmenu, flags, cmd, item.label or "")

    # ---- Shell command invocation --------------------------------------------
    def _invoke_shell_command(
        ctx_menu: int,
        cmd_index: int,
        hwnd: int,
        directory: str,
        screen_x: int,
        screen_y: int,
    ) -> Tuple[bool, int]:
        ici = CMINVOKECOMMANDINFOEX()
        ici.cbSize = ctypes.sizeof(CMINVOKECOMMANDINFOEX)
        # 注意：若设置 CMIC_MASK_UNICODE，则 Shell 以 lpVerbW / lpDirectoryW 等 Unicode 字段为准；
        # 此前仅填 lpVerb（MAKEINTRESOURCE 序号）且 lpVerbW=NULL，会导致 InvokeCommand 静默失败，
        # 表现为「重命名」「属性」等底部 Shell 项点击无反应。
        ici.fMask = CMIC_MASK_PTINVOKE
        ici.hwnd = hwnd
        # MAKEINTRESOURCEA(cmd_index): 仅低 16 位为命令 index，高 16 位必须为 0；
        # ctypes 中直接写入整数即可，C 侧通过 IS_INTRESOURCE 判定为索引而非字符串指针。
        ici.lpVerb = ctypes.c_void_p(int(cmd_index) & 0xFFFF)
        ici.lpParameters = None
        ici.lpDirectory = None
        ici.nShow = SW_SHOWNORMAL
        ici.dwHotKey = 0
        ici.hIcon = None
        ici.lpTitle = None
        ici.lpVerbW = None
        ici.lpParametersW = None
        ici.lpDirectoryW = None
        ici.lpTitleW = None
        ici.ptInvoke = POINT(screen_x, screen_y)
        try:
            hr = _icm_InvokeCommand(ctx_menu, ctypes.byref(ici))
            return hr == S_OK, int(hr)
        except Exception:  # noqa: BLE001
            _LOG.warning("InvokeCommand failed", exc_info=True)
            return False, -1

    # ---- Cross-parent items via IShellItemArray ------------------------------
    def _impl_show_items_via_array(
        hwnd_owner: int,
        x: int,
        y: int,
        norm_paths: List[str],
        app_items: List[NativeMenuItem],
        extended: bool,
    ) -> Optional[Tuple[str, str]]:
        """跨父目录多选：使用 IShellItemArray.BindToHandler(BHID_SFUIObject, IID_IContextMenu)。"""
        full_pidls: list = []
        item_array = None
        ctx_menu = None
        hwnd_helper = 0
        hmenu = None
        owned_submenus: list = []
        try:
            for ap in norm_paths:
                pidl = shell32.ILCreateFromPathW(ap)
                if not pidl:
                    return None
                full_pidls.append(pidl)
            cidl = len(full_pidls)
            arr_type = (c_void_p * cidl)
            arr = arr_type(*full_pidls)
            psia_ptr = c_void_p()
            hr = shell32.SHCreateShellItemArrayFromIDLists(cidl, arr, byref(psia_ptr))
            if hr != S_OK or not psia_ptr.value:
                return None
            item_array = psia_ptr.value
            hwnd_helper = _create_helper_window()
            hr2, ctx_menu = _shell_item_array_bind_to_handler(item_array, BHID_SFUIObject, IID_IContextMenu)
            if hr2 != S_OK or not ctx_menu:
                return None
            hmenu = user32.CreatePopupMenu()
            if not hmenu:
                return None
            next_index, id_to_action, owned_submenus = _populate_app_section(hmenu, app_items)
            flags = CMF_NORMAL | CMF_EXPLORE | CMF_CANRENAME | CMF_ITEMMENU
            if extended:
                flags |= CMF_EXTENDEDVERBS
            _icm_QueryContextMenu(ctx_menu, hmenu, next_index, _SHELL_CMD_FIRST, _SHELL_CMD_LAST, flags)
            return _track_and_dispatch(
                hmenu,
                ctx_menu,
                hwnd_helper,
                x,
                y,
                id_to_action,
                os.path.dirname(norm_paths[0]),
                primary_path="",  # 多选，不绑定单个 primary_path
            )
        finally:
            if hmenu:
                user32.DestroyMenu(hmenu)
            _ = owned_submenus
            _release(ctx_menu)
            _release(item_array)
            for pidl in full_pidls:
                if pidl:
                    shell32.ILFree(pidl)
            if hwnd_helper:
                user32.DestroyWindow(hwnd_helper)

    # ---- Top-level entry: items menu -----------------------------------------
    def _impl_show_items(
        hwnd_owner: int,
        x: int,
        y: int,
        paths: List[str],
        app_items: List[NativeMenuItem],
        extended: bool,
        allowed_shell_classifications: Optional[set[str]] = None,
    ) -> Optional[Tuple[str, str]]:
        norm_paths = []
        for p in paths:
            try:
                if not p:
                    continue
                ap = os.path.abspath(p)
                if not os.path.exists(ap):
                    continue
                norm_paths.append(ap)
            except OSError:
                continue
        if not norm_paths:
            return None
        # 跨父目录多选：使用 SHCreateShellItemArrayFromIDLists + BindToHandler 路径
        first_parent = os.path.normcase(os.path.dirname(norm_paths[0]))
        cross_parent = any(os.path.normcase(os.path.dirname(p)) != first_parent for p in norm_paths[1:])
        if cross_parent:
            if not _HAS_SHCreateShellItemArrayFromIDLists:
                return None
            return _impl_show_items_via_array(hwnd_owner, x, y, norm_paths, app_items, extended)
        full_pidls: list = []
        ctx_menu = None
        parent_sf = None
        hwnd_helper = 0
        hmenu = None
        owned_submenus: list = []
        try:
            for ap in norm_paths:
                pidl = shell32.ILCreateFromPathW(ap)
                if not pidl:
                    return None
                full_pidls.append(pidl)
            parent_sf_ptr = c_void_p()
            child_first = c_void_p()
            hr = shell32.SHBindToParent(full_pidls[0], byref(IID_IShellFolder), byref(parent_sf_ptr), byref(child_first))
            if hr != S_OK or not parent_sf_ptr.value:
                return None
            parent_sf = parent_sf_ptr.value
            child_pidls = [child_first.value]
            for pidl in full_pidls[1:]:
                child = shell32.ILFindLastID(pidl)
                if not child:
                    return None
                child_pidls.append(child)
            hwnd_helper = _create_helper_window()
            hr, ctx_menu = _isf_GetUIObjectOf(parent_sf, hwnd_helper, child_pidls, IID_IContextMenu)
            if hr != S_OK or not ctx_menu:
                return None
            hmenu = user32.CreatePopupMenu()
            if not hmenu:
                return None
            next_index, id_to_action, owned_submenus = _populate_app_section(hmenu, app_items)
            flags = CMF_NORMAL | CMF_EXPLORE | CMF_CANRENAME | CMF_ITEMMENU
            if extended:
                flags |= CMF_EXTENDEDVERBS
            _icm_QueryContextMenu(ctx_menu, hmenu, next_index, _SHELL_CMD_FIRST, _SHELL_CMD_LAST, flags)
            return _track_and_dispatch(
                hmenu,
                ctx_menu,
                hwnd_helper,
                x,
                y,
                id_to_action,
                os.path.dirname(norm_paths[0]),
                primary_path=norm_paths[0] if len(norm_paths) == 1 else "",
            )
        finally:
            if hmenu:
                user32.DestroyMenu(hmenu)
            _ = owned_submenus  # 子菜单已挂入主菜单，DestroyMenu 会递归释放；保留变量名以表意。
            _release(ctx_menu)
            _release(parent_sf)
            for pidl in full_pidls:
                if pidl:
                    shell32.ILFree(pidl)
            if hwnd_helper:
                user32.DestroyWindow(hwnd_helper)

    # ---- Top-level entry: background menu ------------------------------------
    def _impl_show_background(
        hwnd_owner: int,
        x: int,
        y: int,
        folder: str,
        app_items: List[NativeMenuItem],
        extended: bool,
    ) -> Optional[Tuple[str, str]]:
        ap = os.path.abspath(folder)
        if not os.path.isdir(ap):
            return None
        folder_pidl = None
        folder_sf = None
        ctx_menu = None
        hwnd_helper = 0
        hmenu = None
        try:
            folder_pidl = shell32.ILCreateFromPathW(ap)
            if not folder_pidl:
                return None
            desktop_ptr = c_void_p()
            hr = shell32.SHGetDesktopFolder(byref(desktop_ptr))
            if hr != S_OK or not desktop_ptr.value:
                return None
            desktop = desktop_ptr.value
            try:
                hr2, folder_sf = _isf_BindToObject(desktop, folder_pidl, IID_IShellFolder)
            finally:
                _release(desktop)
            if hr2 != S_OK or not folder_sf:
                return None
            hwnd_helper = _create_helper_window()
            hr3, ctx_menu = _isf_CreateViewObject(folder_sf, hwnd_helper, IID_IContextMenu)
            if hr3 != S_OK or not ctx_menu:
                return None
            hmenu = user32.CreatePopupMenu()
            if not hmenu:
                return None
            next_index, id_to_action, _owned = _populate_app_section(hmenu, app_items)
            flags = CMF_NORMAL | CMF_EXPLORE
            if extended:
                flags |= CMF_EXTENDEDVERBS
            _icm_QueryContextMenu(ctx_menu, hmenu, next_index, _SHELL_CMD_FIRST, _SHELL_CMD_LAST, flags)
            return _track_and_dispatch(
                hmenu, ctx_menu, hwnd_helper, x, y, id_to_action, ap, primary_path=ap, allowed_shell_classifications=allowed_shell_classifications
            )
        finally:
            if hmenu:
                user32.DestroyMenu(hmenu)
            _release(ctx_menu)
            _release(folder_sf)
            if folder_pidl:
                shell32.ILFree(folder_pidl)
            if hwnd_helper:
                user32.DestroyWindow(hwnd_helper)

    # ---- Track + dispatch -----------------------------------------------------
    def _track_and_dispatch(
        hmenu: int,
        ctx_menu: int,
        hwnd_helper: int,
        x: int,
        y: int,
        id_to_action: dict,
        directory: str,
        primary_path: str = "",
        allowed_shell_classifications: Optional[set[str]] = None,
    ) -> Optional[Tuple[str, str]]:
        global _g_active_ctx_menu
        _g_active_ctx_menu = ctx_menu
        try:
            cmd = user32.TrackPopupMenuEx(
                hmenu,
                TPM_RETURNCMD | TPM_RIGHTBUTTON,
                x,
                y,
                hwnd_helper,
                None,
            )
        finally:
            _g_active_ctx_menu = None
        if not cmd:
            return (RESULT_DISMISS, "")
        cmd = int(cmd)
        if _APP_CMD_FIRST <= cmd <= _APP_CMD_LAST:
            action = id_to_action.get(cmd)
            return (RESULT_APP, action) if action else (RESULT_DISMISS, "")
        if cmd >= _SHELL_CMD_FIRST:
            shell_idx = cmd - _SHELL_CMD_FIRST
            verb = _icm_GetCommandStringW(ctx_menu, shell_idx)
            if not verb:
                verb = _icm_GetCommandStringA(ctx_menu, shell_idx)
            menu_text = _menu_item_text(hmenu, cmd)
            classified = _classify_shell_command(verb, menu_text)
            verb_for_log = (verb or menu_text or "").strip()
            # Shell 的 rename verb 依赖 Explorer 视图回调；在我们的 helper 窗口上下文里常静默失败。
            # 统一交给应用层重命名流程（内联编辑/输入框）。
            if primary_path and classified == "rename":
                return (RESULT_APP, "rename")
            # 拦截「属性」类动作：直接交给主程序统一调度（detached 子进程 + 多兜底），
            # 避免 SHObjectProperties 在 helper HWND 上模态阻塞或静默失败。
            if classified == "properties":
                target = primary_path
                if not target and directory:
                    target = directory
                if target:
                    return (RESULT_APP, "properties")
            # 拦截文件夹默认 Open：让本软件在内部新标签/当前标签页打开，避免再启 Explorer
            if primary_path and classified == "open" and os.path.isdir(primary_path):
                return (RESULT_APP, "open")
            if allowed_shell_classifications is not None and classified not in allowed_shell_classifications:
                return (RESULT_DISMISS, "")
            ok, hr = _invoke_shell_command(ctx_menu, shell_idx, hwnd_helper, directory, x, y)
            if ok:
                return (RESULT_SHELL, "")
            # InvokeCommand 失败兜底：若识别为属性，仍交给应用层
            if classified == "properties" and (primary_path or directory):
                return (RESULT_APP, "properties")
            _LOG.warning(
                "Shell InvokeCommand failed: hr=0x%08X verb=%s text=%s path=%s",
                (hr & 0xFFFFFFFF),
                verb_for_log or "<unknown>",
                menu_text or "<no-text>",
                primary_path or directory or "",
            )
            return (RESULT_DISMISS, "")
        return (RESULT_DISMISS, "")

else:
    # Non-Windows stubs to keep imports working
    def _impl_show_items(*_args, **_kw):  # type: ignore[no-redef]
        return None

    def _impl_show_background(*_args, **_kw):  # type: ignore[no-redef]
        return None
