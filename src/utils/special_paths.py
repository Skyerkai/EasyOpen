# -*- coding: utf-8 -*-
"""应用内虚拟导航路径（与真实文件系统路径区分）。"""
from __future__ import annotations

import os

# 资源面板「此电脑」根视图（列出驱动器与常用用户文件夹）
THIS_PC_PATH = "__THIS_PC__"


def is_this_pc_path(path: str | None) -> bool:
    return bool(path) and path == THIS_PC_PATH


def normalize_nav_path(path: str | None) -> str:
    if not path:
        return ""
    if is_this_pc_path(path):
        return THIS_PC_PATH
    return os.path.abspath(path)


def is_windows_drive_root(path: str) -> bool:
    if os.name != "nt":
        return False
    p = os.path.abspath(path)
    drive, rest = os.path.splitdrive(p)
    if not drive:
        return False
    return (rest.rstrip("\\") or "") == ""


def tab_title_for_path(path: str) -> str:
    if is_this_pc_path(path):
        return "此电脑"
    return os.path.basename(path.rstrip(os.sep)) or "资源"
