from __future__ import annotations

from typing import Any

from PySide6.QtCore import QTimer, Signal, Slot
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from .state import GuiState
from .theme import load_icon


class TrayIcon(QSystemTrayIcon):
    """Cached-state tray menu.  No IPC is ever performed on the UI thread."""

    open_requested = Signal()
    quit_requested = Signal()

    def __init__(self, state: GuiState, parent: object | None = None) -> None:
        super().__init__(load_icon(), parent)
        self.state = state
        self.setToolTip("MiPlugSync")
        self.activated.connect(self._on_activated)

        menu = QMenu()
        open_action = QAction("打开主窗口", menu)
        open_action.triggered.connect(self.open_requested.emit)
        menu.addAction(open_action)
        quit_action = QAction("退出", menu)
        quit_action.triggered.connect(self._request_quit)
        menu.addAction(quit_action)
        self.setContextMenu(menu)
        self._menu = menu
        menu.aboutToShow.connect(self._menu_about_to_show)
        state.snapshot_changed.connect(self.update_state)
        self.update_state(state.snapshot)

    refresh_requested = Signal()

    @Slot()
    def _request_quit(self) -> None:
        # Let the native tray menu close before hiding the main window. This
        # avoids Windows consuming the first activation while focus changes.
        QTimer.singleShot(0, self.quit_requested.emit)

    def update_state(self, snapshot: dict[str, Any]) -> None:
        plug = snapshot.get("plug")
        is_on = bool(plug.get("state")) if isinstance(plug, dict) else False
        service = "服务在线" if snapshot.get("service_running") else "服务未连接" if snapshot else "正在连接服务"
        self.setToolTip(f"MiPlugSync · {'已通电' if is_on else '已断电'} · {service}")

    def _menu_about_to_show(self) -> None:
        # The parent application connects this once through the public signal
        # below; emitting here keeps menu construction entirely cached.
        self.refresh_requested.emit()

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in {QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick}:
            self.open_requested.emit()
