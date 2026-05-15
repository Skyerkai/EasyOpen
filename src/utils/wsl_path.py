# -*- coding: utf-8 -*-
"""Windows 本地路径与 WSL 常用 /mnt/<盘符>/ 形式的转换（剪贴板用）。"""
from __future__ import annotations

import os
from pathlib import Path


def windows_path_to_wsl_posix(path: str) -> str | None:
    """
    将 Windows 绝对路径转为典型 WSL 路径。
    例如 ``F:\\工作\\项目`` -> ``/mnt/f/工作/项目``。
    UNC 路径 ``\\\\server\\share\\a`` -> ``//server/share/a``（小写主机与共享名首段）。
    非 Windows 或非盘符/UNC 时返回 posix 等价或 None。
    """
    if not path:
        return None
    try:
        abs_path = os.path.abspath(path)
    except (OSError, ValueError):
        return None
    if os.name != "nt":
        try:
            return str(Path(abs_path).resolve().as_posix())
        except OSError:
            return None
    if len(abs_path) >= 2 and abs_path[1] == ":" and abs_path[0].isalpha():
        drive = abs_path[0].lower()
        tail = abs_path[2:].replace("\\", "/").strip("/")
        if tail:
            return f"/mnt/{drive}/{tail}"
        return f"/mnt/{drive}"
    unc = abs_path
    if unc.startswith("\\\\"):
        body = unc[2:].replace("\\", "/")
        parts = [p for p in body.split("/") if p]
        if not parts:
            return None
        host = parts[0].lower()
        if len(parts) == 1:
            return f"//{host}"
        share = parts[1].lower()
        rest = "/".join(parts[2:])
        if rest:
            return f"//{host}/{share}/{rest}"
        return f"//{host}/{share}"
    return None
