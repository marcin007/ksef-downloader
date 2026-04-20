"""Qt stylesheet for a modern dark business UI."""
from __future__ import annotations


# Color palette (dark, business-oriented)
COLORS = {
    "bg": "#0f1115",
    "panel": "#161a21",
    "panel_alt": "#1b2029",
    "border": "#272d38",
    "text": "#e6e8ee",
    "muted": "#8a93a6",
    "accent": "#4c8bf5",
    "accent_hover": "#5e9bff",
    "accent_pressed": "#3b6fd1",
    "success": "#22c55e",
    "warning": "#eab308",
    "danger": "#ef4444",
    "row_alt": "#141821",
    "row_hover": "#1f2632",
    "header": "#10141b",
}


STYLE_SHEET = f"""
* {{
    color: {COLORS['text']};
    font-family: "Segoe UI", "Inter", "SF Pro Text", Arial;
    font-size: 13px;
}}
QMainWindow, QDialog {{
    background-color: {COLORS['bg']};
}}
QWidget#TopBar {{
    background-color: {COLORS['panel']};
    border-bottom: 1px solid {COLORS['border']};
}}
QWidget#ControlsBar {{
    background-color: {COLORS['panel']};
    border: 1px solid {COLORS['border']};
    border-radius: 8px;
}}
QFrame#Card {{
    background-color: {COLORS['panel']};
    border: 1px solid {COLORS['border']};
    border-radius: 8px;
}}
QLabel {{
    color: {COLORS['text']};
}}
QLabel#SectionLabel {{
    color: {COLORS['muted']};
    font-size: 11px;
    letter-spacing: 0.4px;
    text-transform: uppercase;
}}
QLabel#BrandLabel {{
    color: {COLORS['text']};
    font-size: 18px;
    font-weight: 600;
    letter-spacing: 0.5px;
}}
QLabel#ConnStatusConnected {{
    color: {COLORS['success']};
    font-weight: 600;
}}
QLabel#ConnStatusDisconnected {{
    color: {COLORS['muted']};
    font-weight: 500;
}}
QLabel#ConnStatusError {{
    color: {COLORS['danger']};
    font-weight: 600;
}}

QLineEdit, QDateEdit, QComboBox, QSpinBox, QPlainTextEdit, QTextEdit {{
    background-color: {COLORS['panel_alt']};
    border: 1px solid {COLORS['border']};
    border-radius: 6px;
    padding: 6px 8px;
    selection-background-color: {COLORS['accent']};
    selection-color: #fff;
}}
QLineEdit:focus, QDateEdit:focus, QComboBox:focus, QSpinBox:focus, QPlainTextEdit:focus {{
    border: 1px solid {COLORS['accent']};
}}
QComboBox::drop-down {{
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 18px;
    border-left: 1px solid {COLORS['border']};
}}
QComboBox QAbstractItemView {{
    background: {COLORS['panel_alt']};
    border: 1px solid {COLORS['border']};
    selection-background-color: {COLORS['accent']};
}}
QPushButton {{
    background-color: {COLORS['panel_alt']};
    border: 1px solid {COLORS['border']};
    border-radius: 6px;
    padding: 7px 14px;
    color: {COLORS['text']};
}}
QPushButton:hover {{
    background-color: {COLORS['row_hover']};
    border-color: {COLORS['accent']};
}}
QPushButton:pressed {{
    background-color: {COLORS['accent_pressed']};
}}
QPushButton[role="primary"] {{
    background-color: {COLORS['accent']};
    color: #ffffff;
    border: none;
    font-weight: 600;
}}
QPushButton[role="primary"]:hover {{
    background-color: {COLORS['accent_hover']};
}}
QPushButton[role="primary"]:pressed {{
    background-color: {COLORS['accent_pressed']};
}}
QPushButton:disabled {{
    color: {COLORS['muted']};
    background-color: {COLORS['panel']};
}}

QTableView {{
    background-color: {COLORS['panel']};
    alternate-background-color: {COLORS['row_alt']};
    gridline-color: {COLORS['border']};
    selection-background-color: {COLORS['accent']};
    selection-color: #ffffff;
    border: 1px solid {COLORS['border']};
    border-radius: 8px;
}}
QHeaderView::section {{
    background-color: {COLORS['header']};
    color: {COLORS['muted']};
    padding: 6px 8px;
    border: none;
    border-right: 1px solid {COLORS['border']};
    border-bottom: 1px solid {COLORS['border']};
    font-weight: 600;
    text-transform: uppercase;
    font-size: 11px;
    letter-spacing: 0.4px;
}}
QTableCornerButton::section {{
    background-color: {COLORS['header']};
    border: none;
    border-right: 1px solid {COLORS['border']};
    border-bottom: 1px solid {COLORS['border']};
}}

QPlainTextEdit#Log, QTextEdit#Log {{
    background-color: #0b0d12;
    color: #c8d0e0;
    font-family: "Cascadia Mono", "JetBrains Mono", "Menlo", monospace;
    font-size: 12px;
    border-radius: 8px;
}}
QSplitter::handle {{ background-color: {COLORS['border']}; }}
QStatusBar {{
    background: {COLORS['panel']};
    color: {COLORS['muted']};
    border-top: 1px solid {COLORS['border']};
}}
QScrollBar:vertical, QScrollBar:horizontal {{
    background: {COLORS['bg']};
    border: none;
}}
QScrollBar:vertical {{ width: 12px; }}
QScrollBar:horizontal {{ height: 12px; }}
QScrollBar::handle {{
    background: {COLORS['border']};
    border-radius: 6px;
    min-height: 24px;
    min-width: 24px;
}}
QScrollBar::handle:hover {{ background: {COLORS['accent']}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}

QCheckBox {{ spacing: 6px; }}
QCheckBox::indicator {{
    width: 16px; height: 16px;
    border: 1px solid {COLORS['border']};
    background: {COLORS['panel_alt']};
    border-radius: 3px;
}}
QCheckBox::indicator:checked {{
    background: {COLORS['accent']};
    border: 1px solid {COLORS['accent']};
}}

QToolTip {{
    background-color: {COLORS['panel_alt']};
    color: {COLORS['text']};
    border: 1px solid {COLORS['border']};
    padding: 6px 8px;
}}
"""
