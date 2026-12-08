from __future__ import annotations

import ctypes
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtGui import QColor, QFont, QIcon, QPalette
from PySide6.QtWidgets import QApplication, QWidget


# Midnight-blue visual system shared by the window, tray and custom controls.
BG = "#0A0F1A"
SIDEBAR = "#0E1525"
CARD = "#131C2E"
CARD_HOVER = "#172338"
INPUT = "#0F1829"
TERMINAL = "#070B14"
TEXT = "#F0F6FF"
MUTED = "#94A3B8"
FAINT = "#64748B"
BORDER = "rgba(148, 197, 255, 0.09)"
BORDER_HOVER = "rgba(56, 217, 245, 0.28)"
BLUE = "#2F80FF"
CYAN = "#38D9F5"
GLOW = "rgba(56, 217, 245, 0.22)"
GREEN = "#34D399"
AMBER = "#F59E0B"
RED = "#F87171"
WHITE = "#FFFFFF"

FONT_STACK = '"Segoe UI Variable", "Segoe UI", "Microsoft YaHei UI", "Microsoft YaHei", sans-serif'
MONO_STACK = '"Cascadia Mono", "Consolas", monospace'


def asset_path(name: str) -> Path:
    if getattr(sys, "frozen", False):
        bundle = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
        candidates = (
            bundle / "assets" / name,
            bundle / name,
            bundle / "miplug_sync" / "assets" / name,
        )
        for path in candidates:
            if path.is_file():
                return path
        return candidates[0]

    package_assets = Path(__file__).resolve().parent / "assets"
    project_root = Path(__file__).resolve().parents[2]
    project_assets = project_root / "assets"
    for path in (project_assets / name, project_root / name, package_assets / name):
        if path.is_file():
            return path
    return project_assets / name


def load_icon() -> QIcon:
    for name in ("logo.ico", "logo.svg"):
        path = asset_path(name)
        if path.is_file():
            icon = QIcon(str(path))
            if not icon.isNull():
                return icon
    return QApplication.style().standardIcon(QApplication.Style.SP_ComputerIcon)


def apply_dark_titlebar(window: QWidget) -> None:
    """Apply Windows 11 dark title/caption colors to a native window."""
    handle = window.windowHandle()
    if handle is None:
        return
    if os.environ.get("QT_QPA_PLATFORM", "").lower() in {"offscreen", "minimal"}:
        return
    hwnd = int(window.winId())
    try:
        dwmapi = ctypes.WinDLL("dwmapi")
        dwmapi.DwmSetWindowAttribute.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.c_void_p,
            ctypes.c_ulong,
        ]
        dwmapi.DwmSetWindowAttribute.restype = ctypes.c_long

        dark = ctypes.c_int(1)
        for attribute in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE
            dwmapi.DwmSetWindowAttribute(hwnd, attribute, ctypes.byref(dark), ctypes.sizeof(dark))

        # #0E1525 -> COLORREF 0x00BBGGRR.
        caption_color = ctypes.c_uint(0x0025150E)
        dwmapi.DwmSetWindowAttribute(
            hwnd, 35, ctypes.byref(caption_color), ctypes.sizeof(caption_color)
        )
        border_color = ctypes.c_uint(0x0025150E)
        dwmapi.DwmSetWindowAttribute(
            hwnd, 34, ctypes.byref(border_color), ctypes.sizeof(border_color)
        )
        text_color = ctypes.c_uint(0x0025150E)
        dwmapi.DwmSetWindowAttribute(
            hwnd, 36, ctypes.byref(text_color), ctypes.sizeof(text_color)
        )
        corner_preference = ctypes.c_int(2)  # DWMWCP_ROUND
        dwmapi.DwmSetWindowAttribute(
            hwnd, 33, ctypes.byref(corner_preference), ctypes.sizeof(corner_preference)
        )

        # Qt may add WS_SYSMENU and an application title even when the widget
        # title is blank. Remove both at the native layer while retaining the
        # window icon used by the taskbar.
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.SetWindowTextW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
        user32.SetWindowTextW.restype = ctypes.c_int
        user32.SetWindowTextW(hwnd, "MiPlugSync")
        user32.GetWindowLongPtrW.argtypes = [ctypes.c_void_p, ctypes.c_int]
        user32.GetWindowLongPtrW.restype = ctypes.c_longlong
        user32.SetWindowLongPtrW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_longlong]
        user32.SetWindowLongPtrW.restype = ctypes.c_longlong
        style = user32.GetWindowLongPtrW(hwnd, -16)
        if style & 0x00080000:  # WS_SYSMENU controls the title-bar icon.
            user32.SetWindowLongPtrW(hwnd, -16, style & ~0x00080000)
        user32.SetWindowPos.argtypes = [
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_uint,
        ]
        user32.SetWindowPos.restype = ctypes.c_int
        user32.SetWindowPos(hwnd, None, 0, 0, 0, 0, 0x0002 | 0x0001 | 0x0004 | 0x0020)
    except (AttributeError, OSError):
        pass


def format_local_time(value: Any) -> str:
    if not value:
        return "—"
    try:
        text = str(value).replace("Z", "+00:00")
        parsed = datetime.fromisoformat(text)
        if parsed.tzinfo is not None:
            parsed = parsed.astimezone()
        return parsed.strftime("%Y-%m-%d %H:%M:%S")
    except (ValueError, TypeError):
        return str(value)


def humanize_result(message: Any) -> str:
    text = str(message or "").strip()
    normalized = text.casefold()
    if "not configured" in normalized or "plug ip is empty" in normalized:
        return "设备尚未配置，请先填写插座 IP 与 32 位 Token"
    if "32 hexadecimal" in normalized:
        return "Token 格式错误，请输入 32 位十六进制字符串"
    if "invalid plug ip" in normalized:
        return "插座 IP 格式无效，请检查后重试"
    if "startup_already_on" in normalized:
        return "开机检查完成，插座已处于通电状态"
    if "startup_power_on" in normalized:
        return "开机自动通电成功" if "accepted" in normalized or "ok=true" in normalized else "开机自动通电未完成"
    if "manual_status" in normalized:
        return "手动刷新状态成功" if "succeeded" in normalized or "ok=true" in normalized else "手动刷新状态失败"
    if "manual_on" in normalized:
        return "手动通电成功" if "accepted" in normalized or "ok=true" in normalized else "手动通电失败"
    if "manual_off" in normalized:
        return "手动断电成功" if "accepted" in normalized or "ok=true" in normalized else "手动断电失败"
    if "shutdown_power_off" in normalized:
        return "关机自动断电成功" if "accepted" in normalized or "ok=true" in normalized else "关机自动断电失败"
    if "dry-run" in normalized:
        return "演练模式，未发送真实指令"
    if "status query succeeded" in normalized:
        return "状态查询成功"
    if "power command accepted" in normalized:
        return "电源指令已执行"
    return text or "暂无操作记录"


def channel_text(channel: Any) -> str:
    return {
        "local": "局域网直连",
        "cloud": "云端模式",
        "dry_run": "演练模式",
        "busy": "通道忙碌",
        "none": "未配置本地通道",
        "unconfigured": "待配置设备",
    }.get(str(channel or ""), "未知通道")


def apply_theme(app: QApplication) -> None:
    app.setStyle("Fusion")
    app.setFont(QFont("Microsoft YaHei UI", 10))
    app.setPalette(
        QPalette(
            windowColor=QColor(BG),
            windowTextColor=QColor(TEXT),
            baseColor=QColor(INPUT),
            alternateBaseColor=QColor(CARD),
            textColor=QColor(TEXT),
            buttonColor=QColor(CARD),
            buttonTextColor=QColor(TEXT),
            highlightColor=QColor(BLUE),
            highlightedTextColor=QColor(WHITE),
            toolTipBaseColor=QColor(CARD_HOVER),
            toolTipTextColor=QColor(TEXT),
            linkColor=QColor(CYAN),
            placeholderTextColor=QColor(FAINT),
        )
    )
    app.setStyleSheet(
        f"""
        QWidget {{
            color: {TEXT};
            font-family: {FONT_STACK};
            font-size: 13px;
        }}
        QMainWindow, QWidget#Root {{ background: {BG}; }}
        QWidget#Body {{ background: {BG}; }}
        QWidget#RightPanel {{ background: {BG}; }}
        QWidget#TitleBar {{
            background: {BG};
            border: none;
        }}
        QWidget#Sidebar {{
            background: {SIDEBAR};
            border-right: 1px solid rgba(148, 197, 255, 0.08);
        }}
        QLabel#AppTitle {{ font-size: 15px; font-weight: 700; color: {TEXT}; }}
        QLabel#BrandVersion {{
            font-family: {MONO_STACK};
            font-size: 11px;
            color: {FAINT};
        }}
        QLabel#BrandSubtitle, QLabel#Muted, QLabel#Subtitle {{ color: {MUTED}; }}
        QLabel#Faint {{ color: {FAINT}; }}
        QLabel#PageTitle {{ font-size: 22px; font-weight: 700; color: {TEXT}; }}
        QLabel#Subtitle {{ font-size: 13px; }}
        QLabel#CardTitle {{ font-size: 12px; font-weight: 600; color: {MUTED}; }}
        QLabel#StatusPill {{
            border-radius: 10px;
            padding: 3px 8px;
            font-size: 11px;
            font-weight: 600;
            background: rgba(148, 197, 255, 0.06);
            border: 1px solid rgba(148, 197, 255, 0.10);
            color: {MUTED};
        }}
        QLabel#StatusPill[tone="success"] {{
            color: {GREEN};
            background: rgba(52, 211, 153, 0.08);
            border-color: rgba(52, 211, 153, 0.18);
        }}
        QLabel#StatusPill[tone="warning"] {{
            color: {AMBER};
            background: rgba(245, 158, 11, 0.08);
            border-color: rgba(245, 158, 11, 0.18);
        }}
        QLabel#StatusPill[tone="error"] {{
            color: {RED};
            background: rgba(248, 113, 113, 0.08);
            border-color: rgba(248, 113, 113, 0.18);
        }}
        QLabel#StatusPill[tone="info"] {{
            color: {CYAN};
            background: rgba(56, 217, 245, 0.08);
            border-color: rgba(56, 217, 245, 0.18);
        }}
        QLabel#Value {{ font-size: 17px; font-weight: 650; color: {TEXT}; }}
        QLabel#PowerState {{ font-size: 20px; font-weight: 700; color: {TEXT}; }}
        QLabel#HeroTitle {{ font-size: 13px; font-weight: 600; color: {TEXT}; }}
        QLabel#HeroHint {{ font-size: 12px; color: {MUTED}; }}
        QLabel#BatteryValue {{ font-size: 24px; font-weight: 700; color: {TEXT}; }}
        QLabel#Mono {{ font-family: {MONO_STACK}; font-size: 12px; color: {TEXT}; }}
        QLabel#MonoMuted {{ font-family: {MONO_STACK}; font-size: 12px; color: {MUTED}; }}
        QFrame#Card {{
            background: {CARD};
            border: 1px solid {BORDER};
            border-radius: 12px;
        }}
        QFrame#Card:hover {{ border-color: {BORDER_HOVER}; }}
        QFrame#GuideBox {{
            background: {INPUT};
            border: 1px solid rgba(56, 217, 245, 0.14);
            border-radius: 10px;
        }}
        QFrame#PowerCard {{
            background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
                        stop:0 #162238, stop:1 #10192A);
            border: 1px solid rgba(56, 217, 245, 0.16);
            border-radius: 16px;
        }}
        QFrame#Divider {{ background: rgba(148, 197, 255, 0.10); }}
        QFrame#ServicePill {{
            background: rgba(52, 211, 153, 0.08);
            border: 1px solid rgba(52, 211, 153, 0.18);
            border-radius: 10px;
        }}
        QFrame#ServicePill[stopped="true"] {{
            background: rgba(248, 113, 113, 0.08);
            border: 1px solid rgba(248, 113, 113, 0.18);
        }}
        QLabel#ServiceDot {{ font-size: 15px; color: {GREEN}; }}
        QFrame#ServicePill[stopped="true"] QLabel#ServiceDot {{ color: {RED}; }}
        QLabel#ServiceText {{ font-size: 12px; font-weight: 600; color: {TEXT}; }}
        QLabel#SidebarNotice {{ color: {MUTED}; font-size: 11px; }}
        QLabel#SidebarNotice[tone="success"] {{ color: {GREEN}; }}
        QLabel#SidebarNotice[tone="error"] {{ color: {RED}; }}
        QPushButton {{
            background: #1A253A;
            border: 1px solid rgba(148, 197, 255, 0.12);
            border-radius: 7px;
            padding: 7px 13px;
            min-height: 18px;
            color: {TEXT};
        }}
        QPushButton:hover {{
            background: #20304A;
            border-color: rgba(56, 217, 245, 0.42);
        }}
        QPushButton:pressed {{ background: #152033; }}
        QPushButton:disabled {{
            color: #526176;
            background: #121B2B;
            border-color: rgba(148, 197, 255, 0.06);
        }}
        QPushButton#PowerButton {{
            min-width: 84px;
            max-width: 84px;
            min-height: 84px;
            max-height: 84px;
            padding: 0px;
            border: none;
            background: transparent;
        }}
        QPushButton#TitleBarButton {{
            background: transparent;
            border: none;
            border-radius: 0px;
            min-width: 46px;
            max-width: 46px;
            min-height: 34px;
            max-height: 34px;
            padding: 0px;
            color: {MUTED};
        }}
        QPushButton#TitleBarButton:hover {{
            background: rgba(255, 255, 255, 0.08);
            border: none;
        }}
        QPushButton#TitleBarClose {{
            border-radius: 8px;
        }}
        QPushButton#TitleBarClose:hover {{
            background: #E81123;
            color: {WHITE};
        }}
        QPushButton#Primary {{
            background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                        stop:0 {BLUE}, stop:1 {CYAN});
            border: 1px solid rgba(56, 217, 245, 0.45);
            color: #06111F;
            font-weight: 700;
        }}
        QPushButton#Primary:hover {{
            background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                        stop:0 #4890FF, stop:1 #62E5FA);
        }}
        QPushButton#Nav {{
            text-align: left;
            border: none;
            background: transparent;
            padding: 9px 12px 9px 16px;
            border-radius: 8px;
            color: {MUTED};
            min-height: 22px;
        }}
        QPushButton#Nav:hover {{ background: rgba(148, 197, 255, 0.05); color: {TEXT}; }}
        QPushButton#Nav:checked {{
            background: rgba(47, 128, 255, 0.14);
            color: {TEXT};
        }}
        QPushButton#Filter {{
            background: transparent;
            border: none;
            border-radius: 12px;
            padding: 5px 12px;
            color: {MUTED};
            min-height: 16px;
        }}
        QPushButton#Filter:checked {{
            background: rgba(47, 128, 255, 0.18);
            color: {CYAN};
        }}
        QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
            background: {INPUT};
            border: 1px solid rgba(148, 197, 255, 0.12);
            border-radius: 7px;
            padding: 7px 9px;
            selection-background-color: {BLUE};
            min-height: 20px;
        }}
        QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{
            border-color: {CYAN};
        }}
        QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled {{
            color: #526176;
            background: #0C1421;
        }}
        QLineEdit#Mono {{ font-family: {MONO_STACK}; }}
        QComboBox::drop-down {{ border: none; width: 26px; }}
        QComboBox QAbstractItemView {{
            background: {CARD};
            border: 1px solid {BORDER_HOVER};
            selection-background-color: rgba(47, 128, 255, 0.25);
            outline: none;
        }}
        QCheckBox {{ spacing: 8px; }}
        QPlainTextEdit#LogEditor {{
            background: transparent;
            border: none;
            padding: 0;
            font-family: {MONO_STACK};
            font-size: 12px;
            selection-background-color: rgba(47, 128, 255, 0.30);
        }}
        QFrame#Terminal {{
            background: {TERMINAL};
            border: 1px solid rgba(148, 197, 255, 0.08);
            border-radius: 12px;
        }}
        QScrollArea {{ border: none; background: transparent; }}
        QScrollArea > QWidget > QWidget {{ background: {BG}; }}
        QStackedWidget {{ background: {BG}; }}
        QWidget#SettingsContent {{ background: {BG}; }}
        QWidget#DashboardContent {{ background: {BG}; }}
        QScrollBar:vertical {{
            background: transparent;
            width: 8px;
            margin: 2px 2px 2px 0;
        }}
        QScrollBar::handle:vertical {{
            background: rgba(148, 197, 255, 0.16);
            min-height: 28px;
            border-radius: 4px;
        }}
        QScrollBar::handle:vertical:hover {{ background: rgba(56, 217, 245, 0.30); }}
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
        QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
        QScrollBar:horizontal {{
            background: transparent;
            height: 8px;
            margin: 0 2px 2px 2px;
        }}
        QScrollBar::handle:horizontal {{
            background: rgba(148, 197, 255, 0.16);
            min-width: 28px;
            border-radius: 4px;
        }}
        QScrollBar::handle:horizontal:hover {{ background: rgba(56, 217, 245, 0.30); }}
        QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}
        QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{ background: transparent; }}
        QToolTip {{
            color: {TEXT};
            background: {CARD_HOVER};
            border: 1px solid {BORDER_HOVER};
            padding: 6px 8px;
        }}
        QMenu {{
            background: {CARD};
            border: 1px solid {BORDER_HOVER};
            padding: 5px;
        }}
        QMenu::item {{ padding: 7px 22px 7px 10px; border-radius: 5px; }}
        QMenu::item:selected {{ background: rgba(47, 128, 255, 0.20); }}
        QMenu::indicator {{ width: 14px; height: 14px; }}
        QMessageBox {{ background: {BG}; }}
        """
    )
