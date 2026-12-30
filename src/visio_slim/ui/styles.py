"""Modern light-engineering design tokens and centralized PyQt5 QSS (High-DPI safe)."""

from __future__ import annotations

COLORS = {
    "bg_canvas": "#F6F8FA",
    "bg_surface": "#FFFFFF",
    "bg_subtle": "#F1F5F9",
    "bg_hover": "#EEF2F7",
    "border_default": "#E2E8F0",
    "border_strong": "#CBD5E1",
    "text_primary": "#0F172A",
    "text_secondary": "#475569",
    "text_muted": "#94A3B8",
    "primary": "#2563EB",
    "primary_hover": "#1D4ED8",
    "primary_soft": "#EFF6FF",
    "deep": "#0F172A",
    "deep_hover": "#1E293B",
    "success": "#16A34A",
    "success_soft": "#F0FDF4",
    "warning": "#D97706",
    "warning_soft": "#FFFBEB",
    "danger": "#DC2626",
    "danger_soft": "#FEF2F2",
    "teal": "#0891B2",
}

UI_FONT_FAMILIES = ("Microsoft YaHei UI", "Microsoft YaHei", "PingFang SC", "Segoe UI")
UI_FONT_CSS = '"Microsoft YaHei UI", "Microsoft YaHei", "PingFang SC", "Segoe UI", sans-serif'
MONO_FONT_FAMILIES = ("Cascadia Mono", "Consolas", "Microsoft YaHei UI", "Microsoft YaHei")

APP_QSS = f"""
QWidget {{
    font-family: {UI_FONT_CSS};
    font-size: 9.5pt;
    color: {COLORS['text_primary']};
}}

QMainWindow, QWidget#RootCanvas {{
    background-color: {COLORS['bg_canvas']};
}}

QLabel, QPushButton, QTableView, QHeaderView, QCheckBox, QComboBox, QLineEdit, QMenu, QToolTip, QStatusBar, QTabBar {{
    font-family: {UI_FONT_CSS};
}}

QToolTip {{
    background-color: {COLORS['text_primary']};
    color: #FFFFFF;
    border: none;
    border-radius: 4px;
    padding: 5px 8px;
    font-size: 9pt;
}}

QMenu {{
    background-color: {COLORS['bg_surface']};
    border: 1px solid {COLORS['border_strong']};
    border-radius: 6px;
    padding: 4px;
}}

QMenu::item {{
    padding: 6px 14px;
    border-radius: 4px;
}}

QMenu::item:selected {{
    background-color: {COLORS['primary_soft']};
    color: {COLORS['primary']};
}}

QFrame#TopHeader {{
    background-color: {COLORS['bg_surface']};
    border-bottom: 1px solid {COLORS['border_default']};
}}

QLabel#BrandTitle {{
    font-size: 12pt;
    font-weight: 700;
    color: {COLORS['text_primary']};
}}

QLabel#HeaderFileLabel {{
    font-size: 9.5pt;
    font-weight: 600;
    color: {COLORS['text_primary']};
}}

QLabel#HeaderMetaPill {{
    background-color: {COLORS['bg_subtle']};
    color: {COLORS['text_secondary']};
    border: 1px solid {COLORS['border_default']};
    border-radius: 10px;
    padding: 3px 10px;
    font-size: 8.5pt;
    font-weight: 600;
}}

QFrame#SurfaceCard, QFrame#KpiCard, QFrame#ConfigPanel, QFrame#DropZoneCard, QFrame#CompletionBanner {{
    background-color: {COLORS['bg_surface']};
    border: 1px solid {COLORS['border_default']};
    border-radius: 10px;
}}

QFrame#DropZoneInner {{
    background-color: {COLORS['bg_canvas']};
    border: 2px dashed {COLORS['border_strong']};
    border-radius: 10px;
}}

QFrame#DropZoneInner[dragActive="true"] {{
    background-color: {COLORS['primary_soft']};
    border: 2px dashed {COLORS['primary']};
}}

QFrame#ModeHintBox {{
    background-color: {COLORS['bg_canvas']};
    border: 1px solid {COLORS['border_default']};
    border-radius: 8px;
}}

QLabel#KpiTitle {{
    font-size: 9pt;
    font-weight: 500;
    color: {COLORS['text_secondary']};
}}

QLabel#KpiValue {{
    font-size: 15pt;
    font-weight: 700;
    color: {COLORS['text_primary']};
}}

QLabel#KpiSub {{
    font-size: 8.5pt;
    color: {COLORS['text_muted']};
}}

QLabel#SectionHeading {{
    font-size: 9.5pt;
    font-weight: 700;
    color: {COLORS['text_primary']};
}}

QLabel#MutedHint {{
    font-size: 8.5pt;
    color: {COLORS['text_secondary']};
}}

QLabel#SafetyPill {{
    background-color: {COLORS['success_soft']};
    color: {COLORS['success']};
    border: 1px solid #BBF7D0;
    border-radius: 10px;
    padding: 3px 12px;
    min-height: 18px;
    font-size: 8.5pt;
    font-weight: 600;
}}

QFrame#RiskNoticeCard {{
    background-color: {COLORS['warning_soft']};
    border: 1px solid #FDE68A;
    border-radius: 8px;
}}

QPushButton {{
    background-color: {COLORS['bg_surface']};
    color: {COLORS['text_primary']};
    border: 1px solid {COLORS['border_strong']};
    border-radius: 6px;
    min-height: 28px;
    padding: 4px 12px;
    font-size: 9pt;
    font-weight: 600;
}}

QPushButton:hover {{
    background-color: {COLORS['bg_hover']};
    border-color: #94A3B8;
}}

QPushButton:disabled {{
    background-color: {COLORS['bg_subtle']};
    color: {COLORS['text_muted']};
    border-color: {COLORS['border_default']};
}}

QPushButton[variant="primary"] {{
    background-color: {COLORS['primary']};
    color: #FFFFFF;
    border: 1px solid {COLORS['primary']};
    min-height: 36px;
    padding: 6px 16px;
    font-size: 9.5pt;
    font-weight: 600;
}}

QPushButton[variant="primary"]:hover {{
    background-color: {COLORS['primary_hover']};
    border-color: {COLORS['primary_hover']};
}}

QPushButton[variant="primary"]:disabled {{
    background-color: #93C5FD;
    border-color: #93C5FD;
    color: #FFFFFF;
}}

QPushButton[variant="deep"] {{
    background-color: {COLORS['deep']};
    color: #FFFFFF;
    border: 1px solid {COLORS['deep']};
    min-height: 36px;
    padding: 6px 16px;
    font-size: 9.5pt;
    font-weight: 600;
}}

QPushButton[variant="deep"]:hover {{
    background-color: {COLORS['deep_hover']};
    border-color: {COLORS['deep_hover']};
}}

QPushButton[variant="deep"]:disabled {{
    background-color: #94A3B8;
    border-color: #94A3B8;
    color: #FFFFFF;
}}

QPushButton[variant="success"] {{
    background-color: {COLORS['success']};
    color: #FFFFFF;
    border: 1px solid {COLORS['success']};
    min-height: 28px;
    padding: 4px 14px;
}}

QPushButton[variant="success"]:hover {{
    background-color: #15803D;
}}

QPushButton[variant="ghost"] {{
    background-color: transparent;
    border: 1px solid transparent;
    color: {COLORS['primary']};
    min-height: 26px;
    padding: 3px 8px;
}}

QPushButton[variant="ghost"]:hover {{
    background-color: {COLORS['primary_soft']};
}}

QPushButton[variant="danger"] {{
    background-color: {COLORS['danger_soft']};
    color: {COLORS['danger']};
    border: 1px solid #FECACA;
    min-height: 30px;
    padding: 4px 12px;
}}

QPushButton[variant="danger"]:hover {{
    background-color: #FEE2E2;
}}

QLineEdit, QComboBox {{
    background-color: {COLORS['bg_surface']};
    color: {COLORS['text_primary']};
    border: 1px solid {COLORS['border_strong']};
    border-radius: 6px;
    min-height: 28px;
    padding: 2px 8px;
    font-size: 9pt;
}}

QLineEdit:focus, QComboBox:focus {{
    border-color: {COLORS['primary']};
}}

QCheckBox {{
    spacing: 8px;
    color: {COLORS['text_primary']};
    font-size: 9pt;
}}

QCheckBox::indicator {{
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 1px solid {COLORS['border_strong']};
    background-color: {COLORS['bg_surface']};
}}

QCheckBox::indicator:hover {{
    border-color: {COLORS['primary']};
}}

QCheckBox::indicator:checked {{
    background-color: {COLORS['primary']};
    border-color: {COLORS['primary']};
}}

QCheckBox::indicator:checked:hover {{
    background-color: {COLORS['primary_hover']};
    border-color: {COLORS['primary_hover']};
}}

QCheckBox::indicator:disabled {{
    background-color: {COLORS['bg_subtle']};
    border-color: {COLORS['border_default']};
}}

QCheckBox::indicator:checked:disabled {{
    background-color: #93C5FD;
    border-color: #93C5FD;
}}

QTabWidget::pane {{
    border: 1px solid {COLORS['border_default']};
    border-radius: 10px;
    background-color: {COLORS['bg_surface']};
    top: -1px;
}}

QTabBar::tab {{
    background-color: transparent;
    color: {COLORS['text_secondary']};
    padding: 7px 14px;
    margin-right: 4px;
    border-bottom: 2px solid transparent;
    font-weight: 600;
    font-size: 9pt;
}}

QTabBar::tab:selected {{
    color: {COLORS['primary']};
    border-bottom: 2px solid {COLORS['primary']};
}}

QTabBar::tab:hover:!selected {{
    color: {COLORS['text_primary']};
    background-color: {COLORS['bg_hover']};
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
}}

QTableView {{
    background-color: {COLORS['bg_surface']};
    border: 1px solid {COLORS['border_default']};
    border-radius: 6px;
    gridline-color: {COLORS['bg_subtle']};
    selection-background-color: {COLORS['primary_soft']};
    selection-color: {COLORS['text_primary']};
    alternate-background-color: #FAFBFD;
}}

QHeaderView::section {{
    background-color: {COLORS['bg_subtle']};
    color: {COLORS['text_secondary']};
    border: none;
    border-bottom: 1px solid {COLORS['border_default']};
    padding: 6px 8px;
    font-size: 8.5pt;
    font-weight: 600;
}}

QProgressBar {{
    background-color: {COLORS['bg_subtle']};
    border: 1px solid {COLORS['border_default']};
    border-radius: 6px;
    text-align: center;
    min-height: 18px;
    font-size: 8.5pt;
    color: {COLORS['text_primary']};
}}

QProgressBar::chunk {{
    background-color: {COLORS['primary']};
    border-radius: 5px;
}}

QStatusBar {{
    background-color: {COLORS['bg_surface']};
    border-top: 1px solid {COLORS['border_default']};
    color: {COLORS['text_secondary']};
    font-size: 8.5pt;
}}

QScrollArea {{
    border: none;
    background: transparent;
}}
"""
