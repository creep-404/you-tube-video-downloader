"""Icon set for Video-Downloader.

SVG templates are rendered to ``QPixmap`` via ``QSvgRenderer`` so they pick up
the active theme color automatically (no binary assets or image plugins needed).
Canonical copies of the same SVGs live in ``assets/icons/``.
"""

from __future__ import annotations

import io
from functools import lru_cache
from typing import Dict

from PySide6.QtCore import Qt, QByteArray
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QToolButton

# ---------------------------------------------------------------------------
# SVG templates (24x24 viewBox, stroke uses the {c} fill-in color)
# ---------------------------------------------------------------------------

def _s(body: str) -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" '
        f'viewBox="0 0 24 24" fill="none" stroke="{{c}}" stroke-width="1.8" '
        f'stroke-linecap="round" stroke-linejoin="round">{body}</svg>'
    )


ICONS: Dict[str, str] = {
    "play": _s('<polygon points="8 5 19 12 8 19 8 5" fill="{c}" stroke="none"/>'),
    "pause": _s('<rect x="7" y="5" width="3.5" height="14" rx="1" fill="{c}" stroke="none"/>'
                '<rect x="13.5" y="5" width="3.5" height="14" rx="1" fill="{c}" stroke="none"/>'),
    "cancel": _s('<circle cx="12" cy="12" r="9"/><path d="M9 9l6 6M15 9l-6 6"/>'),
    "folder": _s('<path d="M3 6a2 2 0 0 1 2-2h4l2 3h8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>'),
    "settings": _s('<circle cx="12" cy="12" r="3"/>'
                   '<path d="M19.4 15a1.7 1.7 0 0 0 .34 1.87l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06'
                   'a1.7 1.7 0 0 0-1.87-.34 1.7 1.7 0 0 0-1 1.55V21a2 2 0 1 1-4 0v-.09'
                   'a1.7 1.7 0 0 0-1-1.55 1.7 1.7 0 0 0-1.87.34l-.06.06a2 2 0 1 1-2.83-2.83'
                   '.06-.06a1.7 1.7 0 0 0 .34-1.87 1.7 1.7 0 0 0-1.55-1H3a2 2 0 1 1 0-4h.09'
                   'a1.7 1.7 0 0 0 1.55-1 1.7 1.7 0 0 0-.34-1.87l-.06-.06a2 2 0 1 1 2.83-2.83'
                   '.06.06a1.7 1.7 0 0 0 1.87.34h0a1.7 1.7 0 0 0 1-1.55V3a2 2 0 1 1 4 0v.09'
                   'a1.7 1.7 0 0 0 1 1.55h0a1.7 1.7 0 0 0 1.87-.34l.06-.06a2 2 0 1 1 2.83 2.83'
                   '.06.06a1.7 1.7 0 0 0-.34 1.87v0a1.7 1.7 0 0 0 1.55 1H21a2 2 0 1 1 0 4h-.09'
                   'a1.7 1.7 0 0 0-1.55 1z"/>'),
    "retry": _s('<path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5"/>'),
    "open": _s('<path d="M14 4h6v6"/><path d="M20 4L10 14"/><path d="M20 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1h5"/>'),
    "paste": _s('<rect x="5" y="4" width="14" height="17" rx="2"/>'
                '<path d="M9 4V3h6v1M9.5 11l2 2 3-4"/>'),
    "app": _s('<path d="M12 3v11"/><path d="M7 9l5 5 5-5"/>'
              '<path d="M4 16v2a3 3 0 0 0 3 3h10a3 3 0 0 0 3-3v-2"/>'),
    "check": _s('<path d="M5 13l4 4L19 7"/>'),
    "video": _s('<rect x="3" y="6" width="13" height="12" rx="2"/>'
                '<path d="M16 10l5-3v10l-5-3z"/>'),
    "audio": _s('<path d="M9 18V6l10-2v12"/><circle cx="6.5" cy="18" r="2.5"/>'
                '<circle cx="16.5" cy="16" r="2.5"/>'),
    "warn": _s('<path d="M12 3l10 18H2z"/><path d="M12 9v5"/><circle cx="12" cy="17" r="0.5" fill="{c}"/>'),
    "trash": _s('<path d="M4 7h16M9 7V5h6v2M6 7l1 13h10l1-13"/>'),
    "hidden": _s('<path d="M3 12s3.5-6 9-6 9 6 9 6-3.5 6-9 6-9-6-9-6z"/>'
                 '<circle cx="12" cy="12" r="2.5"/>'),
}


@lru_cache(maxsize=256)
def _render(name: str, color: str, size: int) -> QPixmap:
    svg = ICONS.get(name, ICONS["app"]).format(c=color).encode("utf-8")
    renderer = QSvgRenderer(QByteArray(svg))
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    painter_ok = bool(renderer.isValid())
    if painter_ok:
        from PySide6.QtGui import QPainter

        painter = QPainter(pm)
        painter.setRenderHint(QPainter.Antialiasing)
        renderer.render(painter)
        painter.end()
    return pm


def pixmap(name: str, color: str, size: int = 20) -> QPixmap:
    return _render(name, color or "#e8eaf0", size)


def icon(name: str, color: str, size: int = 20) -> QIcon:
    return QIcon(pixmap(name, color, size))


def icon_button(name: str, tooltip: str, *, size: int = 20, parent=None) -> QToolButton:
    """A flat, rounded transparent QToolButton carrying one of our icons.

    The icon color follows the app theme via the widget palette.
    """
    btn = QToolButton(parent)
    btn.setObjectName("ghost")
    btn.setToolTip(tooltip)
    btn.setCursor(Qt.PointingHandCursor)
    btn.setFixedSize(size + 12, size + 12)
    btn.setIconSize(btn.size())
    btn.setAutoRaise(True)
    btn.setIcon(theme_icon(name, size, btn))
    return btn


def theme_icon(name: str, size: int = 20, widget=None) -> QIcon:
    """Icon tinted by the active theme (read from the widget's palette)."""
    from PySide6.QtGui import QPalette

    if widget is not None:
        color = widget.palette().color(QPalette.Text).name()
    else:
        color = "#e8eaf0"
    if color in ("#000000", "#10131a"):
        color = "#9aa3b2"
    return icon(name, color, size)


def reload_theme_cache() -> None:
    """Clear the pixmap cache after a theme switch so icons re-tint."""
    _render.cache_clear()