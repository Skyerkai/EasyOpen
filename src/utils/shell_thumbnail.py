# -*- coding: utf-8 -*-
"""Windows ``IShellItemImageFactory`` based thumbnail service (phase 2).

提供后台异步缩略图能力：覆盖视频、Office、PDF 等系统注册了 thumbnail provider 的类型。
线程安全，结果通过 ``request(path, size, callback)`` 异步回调；调用方拿到 ``QPixmap`` 后
负责自行存入 delegate 的缓存并触发 viewport 重绘。

设计目标：
- 后台加载失败、Shell 接口缺失时静默回退到系统图标（不影响主列表响应）。
- 同一 (path, mtime, size_bucket) 不重复请求；批量加载用 ``QThreadPool`` 控制并发。
- 不在 UI 线程触摸 ``QPixmap``：worker 中先生成裸 ARGB32 数据，主线程 ``invokeMethod`` 时再构造 ``QImage``/``QPixmap``。
"""
from __future__ import annotations

import os
import sys
import threading
from typing import Callable, Dict, Optional, Tuple

from PySide6.QtCore import (
    QObject,
    QRunnable,
    QThreadPool,
    Qt,
    Signal,
)
from PySide6.QtGui import QImage, QPixmap


_SUPPORTED_EXTS = {
    # 图片：已在 delegate 一期路径处理，但保留兜底；
    ".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp", ".tif", ".tiff", ".ico",
    # 视频：
    ".mp4", ".mkv", ".mov", ".avi", ".wmv", ".webm", ".flv", ".m4v",
    # Office & PDF：
    ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx",
    # 音频常见也可有缩略：
    ".mp3", ".flac", ".m4a", ".wav",
    # 其它：
    ".psd", ".ai", ".svg", ".eps",
}


def is_supported_for_shell_thumb(path: str) -> bool:
    if not path:
        return False
    try:
        ext = os.path.splitext(path)[1].lower()
    except Exception:
        return False
    return ext in _SUPPORTED_EXTS


_AVAILABLE: Optional[bool] = None


def _check_available() -> bool:
    """惰性探测：仅 Windows 且能加载 ole32/shell32 时启用。"""
    global _AVAILABLE
    if _AVAILABLE is not None:
        return _AVAILABLE
    if sys.platform != "win32":
        _AVAILABLE = False
        return False
    try:
        import ctypes
        ctypes.windll.ole32  # noqa: F841
        ctypes.windll.shell32  # noqa: F841
    except Exception:
        _AVAILABLE = False
        return False
    _AVAILABLE = True
    return True


class _ThumbnailDispatcher(QObject):
    """跨线程结果分发器；缩略图加载完成后通过该 signal 在主线程派发回调。

    回调与 inflight 状态由本对象统一管理，避免外部锁与 dispatcher 锁交叉导致竞态。
    """

    delivered = Signal(str, int, object)  # path, size_bucket, QPixmap | None

    def __init__(self):
        super().__init__()
        self.delivered.connect(self._on_delivered, Qt.QueuedConnection)
        self._callbacks: Dict[Tuple[str, int], list] = {}
        self._inflight: set = set()
        self._lock = threading.Lock()

    def register_or_skip(self, key: Tuple[str, int], cb: Callable[[str, Optional[QPixmap]], None]) -> bool:
        """注册回调；若该 key 已 inflight 返回 False（无需再起 worker）。"""
        with self._lock:
            self._callbacks.setdefault(key, []).append(cb)
            if key in self._inflight:
                return False
            self._inflight.add(key)
            return True

    def _on_delivered(self, path: str, size_bucket: int, pixmap):
        key = (path, int(size_bucket))
        with self._lock:
            cbs = self._callbacks.pop(key, []) or []
            self._inflight.discard(key)
        for cb in cbs:
            try:
                cb(path, pixmap if (pixmap is not None and not pixmap.isNull()) else None)
            except Exception:
                continue


class _ThumbWorker(QRunnable):
    def __init__(self, dispatcher: "_ThumbnailDispatcher", path: str, size_bucket: int):
        super().__init__()
        self.setAutoDelete(True)
        self._dispatcher = dispatcher
        self._path = path
        self._size = int(size_bucket)

    def run(self):
        data = _load_thumbnail_argb_bytes(self._path, self._size)
        pixmap = None
        if data is not None:
            buf, width, height, stride = data
            try:
                image = QImage(
                    bytes(buf), int(width), int(height), int(stride), QImage.Format.Format_ARGB32
                ).copy()
                if not image.isNull():
                    pixmap = QPixmap.fromImage(image)
            except Exception:
                pixmap = None
        try:
            self._dispatcher.delivered.emit(self._path, self._size, pixmap)
        except Exception:
            pass


def _load_thumbnail_argb_bytes(path: str, size_bucket: int):
    """Worker 线程内调用 ``IShellItemImageFactory.GetImage`` 取 HBITMAP 转 ARGB 字节流。

    返回 ``(bytes, width, height, stride)`` 或 None。所有错误被捕获以避免崩溃 worker。
    """
    if not _check_available():
        return None
    try:
        import ctypes
        from ctypes import wintypes
    except Exception:
        return None
    ole32 = ctypes.windll.ole32
    shell32 = ctypes.windll.shell32
    gdi32 = ctypes.windll.gdi32

    COINIT_APARTMENTTHREADED = 0x2
    COINIT_DISABLE_OLE1DDE = 0x4
    S_OK = 0
    SIIGBF_RESIZETOFIT = 0x00
    SIIGBF_BIGGERSIZEOK = 0x01

    hr_init = ole32.CoInitializeEx(None, COINIT_APARTMENTTHREADED | COINIT_DISABLE_OLE1DDE)
    try:
        # IID_IShellItemImageFactory: {bcc18b79-ba16-442f-80c4-8a59c30c463b}
        class GUID(ctypes.Structure):
            _fields_ = [
                ("Data1", ctypes.c_ulong),
                ("Data2", ctypes.c_ushort),
                ("Data3", ctypes.c_ushort),
                ("Data4", ctypes.c_ubyte * 8),
            ]
        IID_IShellItemImageFactory = GUID(
            0xbcc18b79, 0xba16, 0x442f,
            (ctypes.c_ubyte * 8)(0x80, 0xc4, 0x8a, 0x59, 0xc3, 0x0c, 0x46, 0x3b),
        )

        SHCreateItemFromParsingName = shell32.SHCreateItemFromParsingName
        SHCreateItemFromParsingName.argtypes = [
            wintypes.LPCWSTR,
            ctypes.c_void_p,
            ctypes.POINTER(GUID),
            ctypes.POINTER(ctypes.c_void_p),
        ]
        SHCreateItemFromParsingName.restype = ctypes.c_long  # HRESULT

        ppv = ctypes.c_void_p(0)
        hr = SHCreateItemFromParsingName(path, None, ctypes.byref(IID_IShellItemImageFactory), ctypes.byref(ppv))
        if hr != S_OK or not ppv.value:
            return None

        try:
            # IShellItemImageFactory vtable: 0=QueryInterface,1=AddRef,2=Release,3=GetImage(SIZE size, SIIGBF flags, HBITMAP* phbm)
            class SIZE(ctypes.Structure):
                _fields_ = [("cx", ctypes.c_long), ("cy", ctypes.c_long)]
            vtable = ctypes.cast(ppv, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
            # GetImage: HRESULT (*)(IShellItemImageFactory *This, SIZE size, int flags, HBITMAP *phbm)
            GetImageProto = ctypes.WINFUNCTYPE(
                ctypes.c_long, ctypes.c_void_p, SIZE, ctypes.c_int, ctypes.POINTER(wintypes.HBITMAP)
            )
            ReleaseProto = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)
            GetImage = GetImageProto(vtable[3])
            Release = ReleaseProto(vtable[2])
            try:
                hbm = wintypes.HBITMAP()
                size = SIZE(int(size_bucket), int(size_bucket))
                hr = GetImage(ppv, size, SIIGBF_RESIZETOFIT, ctypes.byref(hbm))
                if hr != S_OK or not hbm:
                    return None
                try:
                    return _hbitmap_to_argb_bytes(hbm, gdi32)
                finally:
                    try:
                        gdi32.DeleteObject(hbm)
                    except Exception:
                        pass
            finally:
                try:
                    Release(ppv)
                except Exception:
                    pass
        except Exception:
            return None
    except Exception:
        return None
    finally:
        try:
            if hr_init in (S_OK, 1):  # S_OK/S_FALSE 都需要 CoUninitialize
                ole32.CoUninitialize()
        except Exception:
            pass


def _hbitmap_to_argb_bytes(hbm, gdi32):
    """将 HBITMAP 取像素数据为 32-bit ARGB 字节流。"""
    try:
        import ctypes
        from ctypes import wintypes

        class BITMAP(ctypes.Structure):
            _fields_ = [
                ("bmType", ctypes.c_long),
                ("bmWidth", ctypes.c_long),
                ("bmHeight", ctypes.c_long),
                ("bmWidthBytes", ctypes.c_long),
                ("bmPlanes", ctypes.c_ushort),
                ("bmBitsPixel", ctypes.c_ushort),
                ("bmBits", ctypes.c_void_p),
            ]

        class BITMAPINFOHEADER(ctypes.Structure):
            _fields_ = [
                ("biSize", ctypes.c_uint),
                ("biWidth", ctypes.c_long),
                ("biHeight", ctypes.c_long),
                ("biPlanes", ctypes.c_ushort),
                ("biBitCount", ctypes.c_ushort),
                ("biCompression", ctypes.c_uint),
                ("biSizeImage", ctypes.c_uint),
                ("biXPelsPerMeter", ctypes.c_long),
                ("biYPelsPerMeter", ctypes.c_long),
                ("biClrUsed", ctypes.c_uint),
                ("biClrImportant", ctypes.c_uint),
            ]

        class BITMAPINFO(ctypes.Structure):
            _fields_ = [
                ("bmiHeader", BITMAPINFOHEADER),
                ("bmiColors", ctypes.c_uint * 3),
            ]

        bm = BITMAP()
        n = ctypes.windll.gdi32.GetObjectW(hbm, ctypes.sizeof(BITMAP), ctypes.byref(bm))
        if not n or bm.bmWidth <= 0 or bm.bmHeight <= 0:
            return None
        width = int(bm.bmWidth)
        height = int(bm.bmHeight)

        bmi = BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = width
        bmi.bmiHeader.biHeight = -height  # top-down
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = 0  # BI_RGB
        bmi.bmiHeader.biSizeImage = width * height * 4

        hdc_screen = ctypes.windll.user32.GetDC(0)
        hdc_mem = ctypes.windll.gdi32.CreateCompatibleDC(hdc_screen)
        try:
            buf = (ctypes.c_ubyte * (width * height * 4))()
            r = ctypes.windll.gdi32.GetDIBits(
                hdc_mem,
                hbm,
                0,
                height,
                buf,
                ctypes.byref(bmi),
                0,  # DIB_RGB_COLORS
            )
            if not r:
                return None
            return bytes(buf), width, height, width * 4
        finally:
            try:
                ctypes.windll.gdi32.DeleteDC(hdc_mem)
            except Exception:
                pass
            try:
                ctypes.windll.user32.ReleaseDC(0, hdc_screen)
            except Exception:
                pass
    except Exception:
        return None


_DISPATCHER: Optional[_ThumbnailDispatcher] = None
_DISPATCHER_LOCK = threading.Lock()


def _ensure_dispatcher() -> Optional[_ThumbnailDispatcher]:
    global _DISPATCHER
    with _DISPATCHER_LOCK:
        if _DISPATCHER is None:
            try:
                from PySide6.QtWidgets import QApplication
                app = QApplication.instance()
                if app is None:
                    return None
                _DISPATCHER = _ThumbnailDispatcher()
                _DISPATCHER.moveToThread(app.thread())
            except Exception:
                _DISPATCHER = None
        return _DISPATCHER


def request(path: str, size_bucket: int, callback: Callable[[str, Optional[QPixmap]], None]) -> bool:
    """请求加载 ``path`` 的 Shell 缩略图。

    - 已在加载中：仅注册 callback，返回 True。
    - 平台不支持或参数无效：返回 False。
    - 提交成功：返回 True，结果通过 ``callback(path, QPixmap|None)`` 在主线程回调。
    """
    if not _check_available() or not is_supported_for_shell_thumb(path):
        return False
    try:
        size_bucket = int(size_bucket)
    except Exception:
        return False
    if size_bucket < 32:
        size_bucket = 32
    dispatcher = _ensure_dispatcher()
    if dispatcher is None:
        return False
    key = (path, size_bucket)
    if not dispatcher.register_or_skip(key, callback):
        return True
    pool = QThreadPool.globalInstance()
    try:
        pool.start(_ThumbWorker(dispatcher, path, size_bucket))
    except Exception:
        # 立即派发一个空结果，让已注册的 callback 不至于永远悬挂。
        try:
            dispatcher.delivered.emit(path, size_bucket, None)
        except Exception:
            pass
        return False
    return True
