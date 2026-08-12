"""Dark and light QSS stylesheets plus shared palette constants."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict


@dataclass
class Palette:
    name: str
    bg: str
    bg_alt: str
    card: str
    border: str
    text: str
    text_secondary: str
    accent: str
    accent_hover: str
    accent_pressed: str
    input_bg: str
    progress_track: str
    progress_fill: str
    hover: str
    enabled: str
    danger: str
    status: Dict[str, str] = field(default_factory=dict)


DARK_PALETTE = Palette(
    name="dark",
    bg="#111318",
    bg_alt="#171a20",
    card="#1d2129",
    border="#2c313d",
    text="#e8eaf0",
    text_secondary="#9aa3b2",
    accent="#e8b03c",
    accent_hover="#f0c056",
    accent_pressed="#d19f2e",
    input_bg="#0e1014",
    progress_track="#2c313d",
    progress_fill="#e8b03c",
    hover="#262b35",
    enabled="#2f6fe4",
    danger="#e05555",
    status={
        "queued": "#8b93a3",
        "downloading": "#2f88e4",
        "processing": "#9b6fe0",
        "paused": "#e8932f",
        "completed": "#3fbf6f",
        "failed": "#e05555",
        "cancelled": "#8b93a3",
        "fetching": "#e8b03c",
    },
)

LIGHT_PALETTE = Palette(
    name="light",
    bg="#f4f5f7",
    bg_alt="#eceef2",
    card="#ffffff",
    border="#d8dce3",
    text="#22262e",
    text_secondary="#6b7480",
    accent="#c8921e",
    accent_hover="#d9a428",
    accent_pressed="#b5831a",
    input_bg="#ffffff",
    progress_track="#e3e6eb",
    progress_fill="#c8921e",
    hover="#e6e9ee",
    enabled="#2f6fe4",
    danger="#c44040",
    status={
        "queued": "#7d8591",
        "downloading": "#2f6fe4",
        "processing": "#7c5cbf",
        "paused": "#d1771e",
        "completed": "#2b9a55",
        "failed": "#c44040",
        "cancelled": "#7d8591",
        "fetching": "#a97c10",
    },
)

PALETTES = {"dark": DARK_PALETTE, "light": LIGHT_PALETTE}


def build_qss(palette: Palette) -> str:
    p = palette
    s = p.status
    return f"""
    * {{
        font-family: "Segoe UI", "Inter", "Helvetica Neue", Arial, sans-serif;
        font-size: 13px;
        color: {p.text};
    }}
    QMainWindow, QDialog, QWidget#root {{
        background-color: {p.bg};
    }}
    QLineEdit, QComboBox, QSpinBox, QTextEdit {{
        background-color: {p.input_bg};
        border: 1px solid {p.border};
        border-radius: 10px;
        padding: 7px 10px;
        selection-background-color: {p.accent};
        selection-color: #111318;
    }}
    QLineEdit:focus, QComboBox:focus, QSpinBox:focus {{
        border: 1px solid {p.accent};
    }}
    QComboBox QAbstractItemView {{
        background-color: {p.card};
        border: 1px solid {p.border};
        border-radius: 8px;
        selection-background-color: {p.hover};
        selection-color: {p.text};
        padding: 4px;
    }}
    QComboBox::drop-down {{ border: none; width: 26px; }}
    QPushButton {{
        background-color: {p.input_bg};
        border: 1px solid {p.border};
        border-radius: 10px;
        padding: 8px 14px;
    }}
    QPushButton:hover {{ background-color: {p.hover}; }}
    QPushButton:pressed {{ background-color: {p.border}; }}
    QPushButton:disabled {{ color: {p.text_secondary}; }}
    QPushButton#primary {{
        background-color: {p.accent};
        color: #14161a;
        border: none;
        font-weight: 600;
    }}
    QPushButton#primary:hover {{ background-color: {p.accent_hover}; }}
    QPushButton#primary:pressed {{ background-color: {p.accent_pressed}; }}
    QPushButton#primary:disabled {{ background-color: {p.border}; color: {p.text_secondary}; }}
    QPushButton#ghost {{ background: transparent; border: none; padding: 6px; }}
    QPushButton#ghost:hover {{ background: {p.hover}; }}
    QPushButton#ghost:disabled {{ background: transparent; }}
    QPushButton#danger {{ color: {p.danger}; border-color: {p.danger}; }}
    QPushButton#danger:hover {{ background-color: rgba(224,85,85,0.12); }}
    QToolButton {{ background: transparent; border: none; border-radius: 8px; padding: 4px; }}
    QToolButton:hover {{ background: {p.hover}; }}
    QToolButton#iconBtn {{
        background: {p.input_bg};
        border: 1px solid {p.border};
        border-radius: 10px;
        padding: 6px;
    }}
    QToolButton#iconBtn:hover {{ border-color: {p.accent}; }}
    QProgressBar {{
        background-color: {p.progress_track};
        border: none;
        border-radius: 6px;
        height: 10px;
        text-align: center;
        color: transparent;
        font-size: 0px;
    }}
    QProgressBar::chunk {{
        background-color: {p.progress_fill};
        border-radius: 6px;
    }}
    QCheckBox {{ spacing: 8px; }}
    QCheckBox::indicator {{
        width: 16px; height: 16px;
        border: 1px solid {p.border};
        border-radius: 5px;
        background: {p.input_bg};
    }}
    QCheckBox::indicator:checked {{
        background-color: {p.accent};
        border-color: {p.accent};
    }}
    QScrollArea {{ border: none; background: transparent; }}
    QScrollBar:vertical {{
        background: transparent; width: 10px; margin: 2px;
    }}
    QScrollBar::handle:vertical {{
        background: {p.border}; border-radius: 5px; min-height: 30px;
    }}
    QScrollBar::handle:vertical:hover {{ background: {p.text_secondary}; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
    QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
    QScrollBar::handle:horizontal {{ background: {p.border}; border-radius: 5px; min-width: 30px; }}
    QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ height: 0; width: 0; }}
    QListWidget {{
        background: transparent;
        border: 1px solid {p.border};
        border-radius: 12px;
        padding: 4px;
    }}
    QListWidget::item {{
        border-radius: 8px;
        margin: 2px;
        padding: 4px;
        color: {p.text};
    }}
    QListWidget::item:selected {{ background: {p.hover}; color: {p.text}; }}
    QToolTip {{
        background-color: {p.card};
        color: {p.text};
        border: 1px solid {p.border};
        border-radius: 6px;
        padding: 6px;
    }}
    QStatusBar {{
        background-color: {p.bg_alt};
        border-top: 1px solid {p.border};
        color: {p.text_secondary};
    }}
    QStatusBar QLabel {{ color: {p.text_secondary}; }}
    QLabel#titleLabel {{ font-size: 16px; font-weight: 600; }}
    QLabel#sectionLabel {{ font-size: 14px; font-weight: 600; color: {p.text}; }}
    QLabel#metaLabel {{ color: {p.text_secondary}; }}
    QLabel#errorLabel {{ color: {p.danger}; }}
    QLabel#noteLabel {{ color: {s['paused']}; }}
    QLabel#statusBadge {{
        border-radius: 9px;
        padding: 3px 10px;
        font-size: 11px;
        font-weight: 600;
    }}
    QLabel#statusBadge[state="queued"] {{ background: {s['queued']}; color: #10131a; }}
    QLabel#statusBadge[state="downloading"] {{ background: {s['downloading']}; color: #ffffff; }}
    QLabel#statusBadge[state="processing"] {{ background: {s['processing']}; color: #ffffff; }}
    QLabel#statusBadge[state="paused"] {{ background: {s['paused']}; color: #10131a; }}
    QLabel#statusBadge[state="completed"] {{ background: {s['completed']}; color: #10131a; }}
    QLabel#statusBadge[state="failed"] {{ background: {s['failed']}; color: #ffffff; }}
    QLabel#statusBadge[state="cancelled"] {{ background: {s['cancelled']}; color: #10131a; }}
    QLabel#statusBadge[state="fetching"] {{ background: {s['fetching']}; color: #10131a; }}
    QGroupBox {{
        border: 1px solid {p.border};
        border-radius: 12px;
        margin-top: 12px;
        padding-top: 8px;
        font-weight: 600;
    }}
    QGroupBox::title {{
        subcontrol-origin: margin;
        left: 12px;
        padding: 0 6px;
    }}
    QSplitter::handle {{ background: {p.border}; }}
    QFrame#card {{
        background-color: {p.card};
        border: 1px solid {p.border};
        border-radius: 14px;
    }}
    QFrame#queueCard {{
        background-color: {p.card};
        border: 1px solid {p.border};
        border-radius: 14px;
    }}
    QLabel#statLabel {{ color: {p.text_secondary}; }}
    """


THEME_QSS = {"dark": build_qss(DARK_PALETTE), "light": build_qss(LIGHT_PALETTE)}


def apply_theme(app, theme: str) -> None:
    """Apply a theme by name ('dark'/'light'/'system'). Returns the palette name."""
    resolved = resolve_theme(theme)
    app.setStyleSheet(THEME_QSS[resolved])


def resolve_theme(theme: str) -> str:
    """Map a settings theme string to an actual palette name."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QGuiApplication

    if theme == "system":
        mode = QGuiApplication.styleHints().colorScheme()
        return "dark" if mode == Qt.ColorScheme.Dark else "light"
    return theme if theme in PALETTES else "dark"


def palette_for(theme: str) -> Palette:
    return PALETTES[resolve_theme(theme)]