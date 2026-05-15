"""判断路径是否处于「项目收藏」某根目录之下（含根自身）。"""
import os
from typing import Collection, FrozenSet


def norm_path_key(p: str) -> str:
    try:
        return os.path.normcase(os.path.abspath(p or ""))
    except OSError:
        return ""


def favorite_norm_roots_from_config(config_manager) -> FrozenSet[str]:
    if config_manager is None:
        return frozenset()
    raw = config_manager.get("favorite_project_paths", []) or []
    roots = set()
    for p in raw:
        if p and os.path.isdir(p):
            roots.add(norm_path_key(p))
    return frozenset(roots)


def is_norm_path_under_roots(norm_item: str, norm_roots: Collection[str]) -> bool:
    if not norm_item or not norm_roots:
        return False
    for root in norm_roots:
        if not root:
            continue
        if norm_item == root:
            return True
        sep = os.sep
        prefix = root if root.endswith(sep) else root + sep
        if norm_item.startswith(prefix):
            return True
    return False


def is_path_under_project_favorites(path: str, config_manager) -> bool:
    if not path:
        return False
    roots = favorite_norm_roots_from_config(config_manager)
    return is_norm_path_under_roots(norm_path_key(path), roots)


def is_path_favorite_project_root(path: str, config_manager) -> bool:
    if not path or config_manager is None:
        return False
    k = norm_path_key(path)
    return k in favorite_norm_roots_from_config(config_manager)
