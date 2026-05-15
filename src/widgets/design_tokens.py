from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class DesignTokens:
    color_bg: str = "#F8FAFC"
    color_surface: str = "#FFFFFF"
    color_text: str = "#0F172A"
    color_muted: str = "#64748B"
    color_border: str = "#CBD5E1"
    color_primary: str = "#2563EB"
    color_success: str = "#16A34A"
    color_error: str = "#DC2626"
    color_warning: str = "#F59E0B"
    color_disabled: str = "#94A3B8"
    color_hover: str = "#EFF6FF"
    color_active: str = "#DBEAFE"

    font_family: str = "'Segoe UI', 'Microsoft YaHei', sans-serif"
    font_size_sm: int = 12
    font_size_md: int = 13

    radius_sm: int = 6
    radius_md: int = 8

    space_xs: int = 4
    space_sm: int = 8
    space_md: int = 12

    shadow_sm: str = "0 1px 2px rgba(15, 23, 42, 0.10)"

    motion_fast_ms: int = 120
    motion_base_ms: int = 180
    motion_slow_ms: int = 260


TOKENS = DesignTokens()


def build_core_component_stylesheet() -> str:
    t = TOKENS
    return f"""
    QWidget {{
        font-family: {t.font_family};
        color: {t.color_text};
    }}
    QToolBar, QStatusBar, QFrame, QListView, QTableView {{
        background: {t.color_surface};
        border: 1px solid {t.color_border};
        border-radius: {t.radius_sm}px;
    }}
    QToolButton, QPushButton {{
        border: 1px solid {t.color_border};
        border-radius: {t.radius_sm}px;
        padding: {t.space_xs}px {t.space_sm}px;
        background: {t.color_surface};
    }}
    QToolButton:hover, QPushButton:hover {{ background: {t.color_hover}; }}
    QToolButton:pressed, QPushButton:pressed {{ background: {t.color_active}; }}
    QToolButton:disabled, QPushButton:disabled {{
        color: {t.color_disabled};
        border-color: {t.color_disabled};
        background: {t.color_bg};
    }}
    QProgressBar {{
        border: 1px solid {t.color_border};
        border-radius: {t.radius_sm}px;
        text-align: center;
        min-height: 14px;
    }}
    QProgressBar::chunk {{ background: {t.color_primary}; border-radius: {t.radius_sm}px; }}
    """
