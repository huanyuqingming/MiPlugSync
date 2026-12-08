from __future__ import annotations

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer


_PATHS: dict[str, str] = {
    "dashboard": """
        <rect x="3" y="3" width="7" height="7" rx="1.6"/>
        <rect x="14" y="3" width="7" height="7" rx="1.6"/>
        <rect x="3" y="14" width="7" height="7" rx="1.6"/>
        <rect x="14" y="14" width="7" height="7" rx="1.6"/>
    """,
    "settings": """
        <path d="M12 8.2a3.8 3.8 0 1 0 0 7.6 3.8 3.8 0 0 0 0-7.6Z"/>
        <path d="M19.4 15a1.7 1.7 0 0 0 .34 1.88l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.7 1.7 0 0 0-1.88-.34 1.7 1.7 0 0 0-1.03 1.56V21a2 2 0 1 1-4 0v-.09A1.7 1.7 0 0 0 8.9 19.3a1.7 1.7 0 0 0-1.88.34l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06A1.7 1.7 0 0 0 4.7 15a1.7 1.7 0 0 0-1.56-1.03H3a2 2 0 1 1 0-4h.09A1.7 1.7 0 0 0 4.7 8.9a1.7 1.7 0 0 0-.34-1.88l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06A1.7 1.7 0 0 0 9 4.7a1.7 1.7 0 0 0 1.03-1.56V3a2 2 0 1 1 4 0v.09A1.7 1.7 0 0 0 15.1 4.7a1.7 1.7 0 0 0 1.88-.34l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06A1.7 1.7 0 0 0 19.3 9c.14.6.66 1.03 1.28 1.03H21a2 2 0 1 1 0 4h-.09A1.7 1.7 0 0 0 19.4 15Z"/>
    """,
    "logs": """
        <path d="M6 3h9l4 4v14H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2Z"/>
        <path d="M14 3v5h5M8 12h8M8 16h6"/>
    """,
    "refresh": """
        <path d="M20 7v5h-5M4 17v-5h5"/>
        <path d="M6.1 8a7 7 0 0 1 11.55-2.6L20 8M4 16l2.35 2.6A7 7 0 0 0 17.9 16"/>
    """,
    "power": """
        <path d="M12 2v9"/>
        <path d="M6.2 5.7a8 8 0 1 0 11.6 0"/>
    """,
    "service": """
        <rect x="3" y="4" width="18" height="6" rx="2"/>
        <rect x="3" y="14" width="18" height="6" rx="2"/>
        <path d="M7 7h.01M7 17h.01M11 7h6M11 17h6"/>
    """,
    "battery": """
        <rect x="2.5" y="6.5" width="17" height="11" rx="2.2"/>
        <path d="M22 10v4M6 10v4M10 10v4M14 10v4"/>
    """,
    "fast": """
        <path d="M13 2 4.5 13.2H11L10 22l8.5-11.2H12L13 2Z"/>
    """,
    "device": """
        <rect x="4" y="3" width="16" height="18" rx="3"/>
        <path d="M8 7h8M8 11h8M9 18h6"/>
    """,
    "check": """
        <path d="m5 12 4 4L19 6"/>
    """,
    "warning": """
        <path d="M10.3 4.1 2.6 18a2 2 0 0 0 1.7 3h15.4a2 2 0 0 0 1.7-3L13.7 4.1a2 2 0 0 0-3.4 0Z"/>
        <path d="M12 9v4M12 17h.01"/>
    """,
    "error": """
        <circle cx="12" cy="12" r="9"/>
        <path d="M15 9l-6 6M9 9l6 6"/>
    """,
    "folder": """
        <path d="M3 7a2 2 0 0 1 2-2h5l2 2h7a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7Z"/>
    """,
    "copy": """
        <rect x="8" y="8" width="12" height="12" rx="2"/>
        <path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2"/>
    """,
    "save": """
        <path d="M5 3h12l4 4v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2Z"/>
        <path d="M7 3v6h9V3M7 21v-8h10v8"/>
    """,
    "test": """
        <path d="M9 3h6M10 3v6l-5 9a2 2 0 0 0 1.7 3h10.6a2 2 0 0 0 1.7-3l-5-9V3"/>
        <path d="M8 15h8"/>
    """,
    "chevron": """
        <path d="m9 18 6-6-6-6"/>
    """,
    "minimize": """
        <path d="M5 12h14"/>
    """,
    "maximize": """
        <rect x="5" y="5" width="14" height="14" rx="1.5"/>
    """,
    "restore": """
        <rect x="7" y="7" width="12" height="12" rx="1.5"/>
        <path d="M17 7V5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v10a2 2 0 0 0 2 2h2"/>
    """,
    "close": """
        <path d="m6 6 12 12M18 6 6 18"/>
    """,
}


def _svg(name: str, color: str, size: int) -> bytes:
    body = _PATHS.get(name, _PATHS["dashboard"])
    svg = f"""
    <svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" viewBox="0 0 24 24"
         fill="none" stroke="{color}" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">
      {body}
    </svg>
    """
    return svg.encode("utf-8")


def svg_pixmap(name: str, color: str, size: int = 16) -> QPixmap:
    scale = 2
    pixmap = QPixmap(size * scale, size * scale)
    pixmap.fill(Qt.GlobalColor.transparent)
    renderer = QSvgRenderer(QByteArray(_svg(name, color, size * scale)))
    painter = QPainter(pixmap)
    renderer.render(painter, QRectF(0, 0, pixmap.width(), pixmap.height()))
    painter.end()
    pixmap.setDevicePixelRatio(scale)
    return pixmap


def svg_icon(name: str, color: str, size: int = 16) -> QIcon:
    return QIcon(svg_pixmap(name, color, size))
