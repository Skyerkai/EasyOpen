# -*- coding: utf-8 -*-
from __future__ import annotations

import os
from pathlib import Path


def _first_existing(paths: list[str]) -> str:
    for p in paths:
        if p and os.path.exists(p):
            return os.path.abspath(p)
    return ""


def get_known_folder_paths() -> dict[str, str]:
    """Best-effort known folders for Explorer-like sidebar roots."""
    home = str(Path.home())
    user_profile = os.environ.get("USERPROFILE", home)
    desktop = _first_existing(
        [
            os.path.join(user_profile, "Desktop"),
            os.path.join(home, "Desktop"),
        ]
    )
    docs = _first_existing([os.path.join(user_profile, "Documents"), os.path.join(home, "Documents")])
    downloads = _first_existing([os.path.join(user_profile, "Downloads"), os.path.join(home, "Downloads")])
    pictures = _first_existing([os.path.join(user_profile, "Pictures"), os.path.join(home, "Pictures")])
    music = _first_existing([os.path.join(user_profile, "Music"), os.path.join(home, "Music")])
    videos = _first_existing([os.path.join(user_profile, "Videos"), os.path.join(home, "Videos")])
    objects3d = _first_existing([os.path.join(user_profile, "3D Objects"), os.path.join(home, "3D Objects")])
    one_drive = _first_existing(
        [
            os.environ.get("OneDrive", ""),
            os.environ.get("OneDriveCommercial", ""),
            os.path.join(user_profile, "OneDrive"),
        ]
    )
    return {
        "profile": os.path.abspath(user_profile) if user_profile and os.path.exists(user_profile) else "",
        "desktop": desktop,
        "documents": docs,
        "downloads": downloads,
        "pictures": pictures,
        "music": music,
        "videos": videos,
        "objects3d": objects3d,
        "onedrive": one_drive,
    }

