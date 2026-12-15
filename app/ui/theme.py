"""Bảng màu và QSS cho giao diện tối."""

BG = "#0b0f14"
PANEL = "#121923"
PANEL_ALT = "#16202c"
BORDER = "#22303f"
TEXT = "#e7eef7"
MUTED = "#8ba0b6"
ACCENT = "#35d0ba"
ACCENT_DARK = "#1f8f7e"
DANGER = "#ff5d5d"
WARNING = "#ffb74d"
OK = "#63e6be"
INFO = "#7cc4ff"

LEVEL_COLORS = {
    "ok": OK,
    "watch": INFO,
    "warning": WARNING,
    "critical": DANGER,
    "info": INFO,
    "error": DANGER,
    "action": "#c792ea",
}

STYLESHEET = f"""
QWidget {{
    background-color: {BG};
    color: {TEXT};
    font-family: "Segoe UI", "Inter", "Noto Sans", sans-serif;
    font-size: 13px;
}}
QMainWindow, QDialog {{ background-color: {BG}; }}

QFrame#Sidebar, QFrame#RightPanel, QFrame#ParamPanel {{
    background-color: {PANEL};
    border: 1px solid {BORDER};
    border-radius: 12px;
}}
QLabel#Brand {{
    font-size: 17px;
    font-weight: 700;
    letter-spacing: 1px;
    color: {TEXT};
}}
QLabel#BrandSub, QLabel#Muted {{ color: {MUTED}; font-size: 11px; }}
QLabel#SectionTitle {{
    color: {MUTED};
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 1px;
}}
QLabel#PanelTitle {{ font-size: 14px; font-weight: 600; }}

QListWidget {{
    background: transparent;
    border: none;
    outline: none;
}}
QListWidget::item {{
    background-color: {PANEL_ALT};
    border: 1px solid transparent;
    border-radius: 8px;
    padding: 9px 11px;
    margin: 3px 0;
    color: {TEXT};
}}
QListWidget::item:hover {{ border-color: {BORDER}; }}
QListWidget::item:selected {{
    background-color: {ACCENT_DARK};
    border-color: {ACCENT};
    color: #04120f;
    font-weight: 600;
}}

QComboBox, QLineEdit, QSpinBox, QDoubleSpinBox, QTimeEdit {{
    background-color: {PANEL_ALT};
    border: 1px solid {BORDER};
    border-radius: 8px;
    padding: 6px 8px;
    color: {TEXT};
    selection-background-color: {ACCENT_DARK};
}}
QComboBox:focus, QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QTimeEdit:focus {{
    border-color: {ACCENT};
}}
QComboBox::drop-down {{ border: none; width: 18px; }}
QComboBox QAbstractItemView {{
    background-color: {PANEL_ALT};
    border: 1px solid {BORDER};
    selection-background-color: {ACCENT_DARK};
    color: {TEXT};
}}

QPushButton {{
    background-color: {PANEL_ALT};
    border: 1px solid {BORDER};
    border-radius: 8px;
    padding: 7px 12px;
    color: {TEXT};
}}
QPushButton:hover {{ border-color: {ACCENT}; color: {ACCENT}; }}
QPushButton:pressed {{ background-color: {ACCENT_DARK}; color: #04120f; }}
QPushButton#Primary {{
    background-color: {ACCENT};
    border: none;
    color: #04120f;
    font-weight: 600;
}}
QPushButton#Primary:hover {{ background-color: #4ee3cd; }}
QPushButton:disabled {{ color: {MUTED}; border-color: {BORDER}; }}

QCheckBox {{ spacing: 7px; color: {TEXT}; }}
QCheckBox::indicator {{
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 1px solid {BORDER};
    background-color: {PANEL_ALT};
}}
QCheckBox::indicator:checked {{
    background-color: {ACCENT};
    border-color: {ACCENT};
}}

QSlider::groove:horizontal {{
    height: 5px;
    background: {PANEL_ALT};
    border-radius: 3px;
}}
QSlider::sub-page:horizontal {{
    background: {ACCENT};
    border-radius: 3px;
}}
QSlider::handle:horizontal {{
    background: {TEXT};
    width: 13px;
    height: 13px;
    margin: -5px 0;
    border-radius: 7px;
}}
QSlider::handle:horizontal:hover {{ background: {ACCENT}; }}

QPlainTextEdit {{
    background-color: {PANEL_ALT};
    border: 1px solid {BORDER};
    border-radius: 8px;
    color: {MUTED};
    font-family: "Cascadia Mono", "Consolas", monospace;
    font-size: 11px;
}}

QStatusBar {{
    background-color: {PANEL};
    color: {MUTED};
    border-top: 1px solid {BORDER};
}}
QScrollBar:vertical {{
    background: transparent;
    width: 9px;
    margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: {BORDER};
    border-radius: 4px;
    min-height: 30px;
}}
QScrollBar::handle:vertical:hover {{ background: {MUTED}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
QScrollBar:horizontal {{ height: 9px; background: transparent; }}
QScrollBar::handle:horizontal {{ background: {BORDER}; border-radius: 4px; }}

QToolTip {{
    background-color: {PANEL_ALT};
    color: {TEXT};
    border: 1px solid {BORDER};
    padding: 5px;
}}
"""
