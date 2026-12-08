from __future__ import annotations

import ctypes
import os
import sys
import threading
import time
from typing import Any

from PySide6.QtCore import QCoreApplication, QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QCloseEvent, QFont
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from miplug_sync import __version__
from miplug_sync.appid import set_app_user_model_id

from .controller import GuiController
from .pages import DashboardPage, LogsPage, SettingsPage
from .resize import FramelessWindowResizer
from .state import GuiState
from .theme import apply_dark_titlebar, apply_theme, load_icon
from .tray import TrayIcon
from .widgets import NavButton, ServiceStatusPill, TitleBar


SERVER_NAME = "MiPlugSyncGui"
MUTEX_NAME = r"Local\MiPlugSyncGui"


class SingleInstanceServer(QObject):
    """Wake-up endpoint; a second process sends ``show`` and exits."""

    wake_requested = Signal()
    exit_requested = Signal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.server = QLocalServer(self)
        self.server.newConnection.connect(self._accept_connections)
        self._mutex = None
        self._kernel32 = None

    def _acquire_mutex(self) -> bool:
        if sys.platform != "win32":
            return True
        self._kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
        self._kernel32.CreateMutexW.restype = ctypes.c_void_p
        self._kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        self._mutex = self._kernel32.CreateMutexW(None, False, MUTEX_NAME)
        if not self._mutex:
            raise RuntimeError(f"Unable to create GUI mutex: {ctypes.WinError(ctypes.get_last_error())}")
        return ctypes.get_last_error() != 183  # ERROR_ALREADY_EXISTS

    def _release_mutex(self) -> None:
        if self._mutex and self._kernel32:
            self._kernel32.CloseHandle(self._mutex)
        self._mutex = None
        self._kernel32 = None

    def close(self) -> None:
        for child in self.server.findChildren(QLocalSocket):
            child.abort()
        self.server.close()
        self._release_mutex()

    def _wake_existing(self, socket: QLocalSocket) -> bool:
        try:
            socket.connectToServer(SERVER_NAME)
            if not socket.waitForConnected(400):
                return False
            socket.write(b"show")
            socket.flush()
            socket.waitForBytesWritten(300)
            socket.disconnectFromServer()
            return True
        finally:
            socket.abort()
            socket.deleteLater()

    def try_start(self) -> bool:
        if not self._acquire_mutex():
            for _attempt in range(5):
                if self._wake_existing(QLocalSocket(self)):
                    self._release_mutex()
                    return False
                time.sleep(0.1)
            self._release_mutex()
            return False

        # We own the mutex, so any leftover local server belongs to a crashed
        # process and can be removed safely.
        QLocalServer.removeServer(SERVER_NAME)
        if self.server.listen(SERVER_NAME):
            return True
        if self._wake_existing(QLocalSocket(self)):
            self._release_mutex()
            return False
        self._release_mutex()
        raise RuntimeError("Unable to start the MiPlugSync GUI wake-up server")

    def _accept_connections(self) -> None:
        while True:
            socket = self.server.nextPendingConnection()
            if socket is None:
                break
            socket.readyRead.connect(lambda s=socket: self._read_wakeup(s))
            socket.disconnected.connect(socket.deleteLater)
            self._read_wakeup(socket)

    def _read_wakeup(self, socket: QLocalSocket) -> None:
        if socket.property("wakeHandled"):
            return
        socket.setProperty("wakeHandled", True)
        payload = bytes(socket.readAll()) if socket.bytesAvailable() else b""
        if payload == b"exit":
            self.exit_requested.emit()
        else:
            self.wake_requested.emit()


class MainWindow(QMainWindow):
    exit_requested = Signal()

    def __init__(self, state: GuiState, controller: GuiController,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.state = state
        self.controller = controller
        self._close_hint_shown = False
        self.setWindowTitle("MiPlugSync")
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)
        self.setWindowFlag(Qt.WindowType.WindowSystemMenuHint, False)
        self.setWindowIcon(load_icon())
        self.resize(920, 620)
        self.setMinimumSize(840, 560)

        root = QWidget()
        root.setObjectName("Root")
        root.setMouseTracking(True)
        self.setCentralWidget(root)
        root_layout = QHBoxLayout(root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        self.title_bar = TitleBar(self)
        self.title_bar.minimize_requested.connect(self.showMinimized)
        self.title_bar.maximize_requested.connect(self.toggle_maximize)
        self.title_bar.close_requested.connect(self.close)

        sidebar = QWidget()
        sidebar.setObjectName("Sidebar")
        sidebar.setMouseTracking(True)
        sidebar.setFixedWidth(216)
        side_layout = QVBoxLayout(sidebar)
        side_layout.setContentsMargins(16, 14, 16, 18)
        side_layout.setSpacing(10)
        brand = QHBoxLayout()
        brand.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        brand.setSpacing(11)
        logo = QLabel()
        logo.setFixedSize(36, 36)
        logo.setPixmap(load_icon().pixmap(36, 36))
        brand.addWidget(logo)
        brand_text = QVBoxLayout()
        brand_text.setSpacing(2)
        app_title = QLabel("MiPlugSync")
        app_title.setObjectName("AppTitle")
        version = QLabel(f"v{__version__}")
        version.setObjectName("BrandVersion")
        brand_text.addWidget(app_title)
        brand_text.addWidget(version)
        brand.addLayout(brand_text)
        brand.addStretch(1)
        side_layout.addLayout(brand)
        side_layout.addSpacing(20)

        self.dashboard_page = DashboardPage(state)
        self.settings_page = SettingsPage(state)
        self.logs_page = LogsPage(state)
        self.pages = QStackedWidget()
        self.pages.addWidget(self.dashboard_page)
        self.pages.addWidget(self.settings_page)
        self.pages.addWidget(self.logs_page)

        self.nav_buttons: list[NavButton] = []
        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        for index, (text, icon_name) in enumerate(
            (("状态总览", "dashboard"), ("策略与设置", "settings"), ("运行日志", "logs"))
        ):
            button = NavButton(text, icon_name)
            button.clicked.connect(lambda _checked=False, page=index: self.show_page(page))
            self.nav_group.addButton(button, index)
            self.nav_buttons.append(button)
            side_layout.addWidget(button)
        side_layout.addStretch(1)

        self.notice_label = QLabel("")
        self.notice_label.setObjectName("SidebarNotice")
        self.notice_label.setWordWrap(True)
        side_layout.addWidget(self.notice_label)
        self.service_pill = ServiceStatusPill()
        side_layout.addWidget(self.service_pill)
        root_layout.addWidget(sidebar)

        right_panel = QWidget()
        right_panel.setObjectName("RightPanel")
        right_layout = QVBoxLayout(right_panel)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(0)
        right_layout.addWidget(self.title_bar)
        right_layout.addWidget(self.pages, 1)
        root_layout.addWidget(right_panel, 1)
        self.status_notice_timer = QTimer(self)
        self.status_notice_timer.setSingleShot(True)
        self.status_notice_timer.setInterval(7000)
        self.status_notice_timer.timeout.connect(self._clear_notice)

        self.dashboard_page.request_refresh.connect(lambda: controller.refresh(force=True))
        self.dashboard_page.request_power.connect(controller.set_power)
        self.dashboard_page.request_bypass.connect(controller.set_bypass)
        self.dashboard_page.request_service_control.connect(controller.control_service)
        self.dashboard_page.request_fast_startup.connect(controller.set_fast_startup)
        self.settings_page.save_config_requested.connect(controller.save_config)
        self.settings_page.save_device_requested.connect(controller.update_device)
        self.settings_page.test_connection_requested.connect(controller.test_connection)
        self.logs_page.logs_requested.connect(controller.load_logs)
        self.logs_page.diagnostics_requested.connect(controller.copy_diagnostics)
        self.pages.currentChanged.connect(self._page_changed)
        state.notice.connect(self.show_notice)
        state.busy_changed.connect(self._busy_changed)
        state.service_changed.connect(self._service_changed)
        state.snapshot_changed.connect(self._snapshot_changed)
        self.show_page(0)
        self._snapshot_changed(state.snapshot)
        self._service_changed(state.service)

    def show_page(self, index: int) -> None:
        self.pages.setCurrentIndex(index)
        for button_index, button in enumerate(self.nav_buttons):
            button.setChecked(button_index == index)

    def _page_changed(self, index: int) -> None:
        self.logs_page.set_active(index == 2)

    def show_main(self) -> None:
        self.show()
        self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        self.raise_()
        self.activateWindow()
        apply_dark_titlebar(self)

    def toggle_maximize(self) -> None:
        if self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()
        self.title_bar.set_maximized(self.isMaximized())

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802 (Qt API)
        if event.type() == QEvent.Type.WindowStateChange and hasattr(self, "title_bar"):
            self.title_bar.set_maximized(self.isMaximized())
        super().changeEvent(event)

    def showEvent(self, event) -> None:  # noqa: N802 (Qt API)
        super().showEvent(event)
        apply_dark_titlebar(self)

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 (Qt API)
        event.ignore()
        self.hide()
        if not self._close_hint_shown:
            self._close_hint_shown = True
            self.notice_label.setText("已隐藏到托盘，可从托盘菜单退出")
            self.status_notice_timer.start()

    def confirm_exit(self) -> None:
        # Hide an open main panel before the service-stop handshake so exit does
        # not wait behind a visible, actively repainting window.
        if self.isVisible():
            self.hide()
        self.controller.stop_service()

    def show_stop_failed(self, message: str) -> None:
        box = QMessageBox(self)
        box.setWindowTitle("服务停止失败")
        box.setIcon(QMessageBox.Icon.Critical)
        box.setText(message)
        retry = box.addButton("重试", QMessageBox.ButtonRole.AcceptRole)
        elevated = box.addButton("管理员权限停止", QMessageBox.ButtonRole.ActionRole)
        cancel = box.addButton("返回", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(retry)
        box.exec()
        clicked = box.clickedButton()
        if clicked is retry or (clicked is not None and clicked.text() == "重试"):
            self.controller.retry_stop()
        elif clicked is elevated or (clicked is not None and clicked.text() == "管理员权限停止"):
            self.controller.stop_service_elevated()
        else:
            self.controller.cancel_stop()

    def show_notice(self, message: str, success: bool) -> None:
        prefix = "" if success else "提示："
        self.notice_label.setText(prefix + message)
        self.notice_label.setProperty("tone", "success" if success else "error")
        self.notice_label.style().unpolish(self.notice_label)
        self.notice_label.style().polish(self.notice_label)
        self.status_notice_timer.start()

    def _clear_notice(self) -> None:
        self.notice_label.setText("")

    def _busy_changed(self, operation: str, busy: bool) -> None:
        if busy:
            labels = {
                "refresh": "正在刷新状态…",
                "service_query": "正在查询服务状态…",
                "power": "正在发送电源指令…",
                "bypass": "正在更新关机选项…",
                "config_save": "正在保存配置…",
                "device_update": "正在保存设备信息…",
                "connection_test": "正在测试设备连接…",
                "logs": "正在读取日志…",
                "diagnostics": "正在生成诊断信息…",
                "stop": "正在停止后台服务…",
                "service_control": "等待管理员授权…",
            }
            if operation in labels:
                self.notice_label.setText(labels[operation])
                self.status_notice_timer.stop()
        else:
            self._clear_notice()

    def _snapshot_changed(self, snapshot: dict[str, Any]) -> None:
        self._update_service_capsule()

    def _service_changed(self, service: dict[str, Any]) -> None:
        self._update_service_capsule()

    def _update_service_capsule(self) -> None:
        running = bool(self.state.snapshot.get("service_running")) or bool(self.state.service.get("running"))
        self.service_pill.set_running(running)


def request_existing_instance_exit(timeout_ms: int = 1500) -> bool:
    app = QCoreApplication.instance() or QCoreApplication([])
    socket = QLocalSocket()
    socket.connectToServer(SERVER_NAME)
    if not socket.waitForConnected(timeout_ms):
        return False
    socket.write(b"exit")
    socket.flush()
    socket.waitForBytesWritten(timeout_ms)
    socket.disconnectFromServer()
    return True


def create_gui(*, minimized: bool = False) -> tuple[QApplication, SingleInstanceServer, MainWindow, TrayIcon, GuiController]:
    """Construct the complete GUI without performing background IPC.

    This factory is intentionally usable by offscreen smoke tests.  Call
    ``controller.start()`` after the event loop begins to enable live updates.
    """
    # Set this before QApplication or any top-level window is created so the
    # taskbar uses MiPlugSync's identity instead of grouping under pythonw/Spyder.
    set_app_user_model_id()
    # Qt 6 enables high-DPI scaling by default.
    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setApplicationName("MiPlugSync")
    app.setApplicationDisplayName("MiPlugSync")
    app.setOrganizationName("MiPlugSync")
    app.setDesktopFileName("MiPlugSync")
    app.setQuitOnLastWindowClosed(False)
    app.setFont(QFont("Microsoft YaHei UI", 10))
    app.setWindowIcon(load_icon())
    apply_theme(app)

    server = SingleInstanceServer()
    if not server.try_start():
        raise RuntimeError("MiPlugSync GUI is already running")

    state = GuiState(app)
    controller = GuiController(state, app)
    window = MainWindow(state, controller)
    resizer = FramelessWindowResizer(window, window)
    app.installEventFilter(resizer)
    tray = TrayIcon(state, window)
    tray.refresh_requested.connect(controller.refresh)
    tray.open_requested.connect(window.show_main)
    tray.quit_requested.connect(window.confirm_exit)

    window.exit_requested.connect(window.confirm_exit)

    def exit_application() -> None:
        controller.shutdown()
        tray.hide()
        window.hide()
        server.close()
        fallback = threading.Timer(0.0, lambda: os._exit(0))
        fallback.daemon = True
        fallback.start()
        app.quit()

    window._exit_handler = exit_application
    state.quit_ready.connect(exit_application)
    controller.stop_failed.connect(window.show_stop_failed)
    server.wake_requested.connect(window.show_main)
    server.exit_requested.connect(window.confirm_exit)
    app.aboutToQuit.connect(controller.shutdown)
    app.aboutToQuit.connect(server.close)
    tray.show()
    if minimized:
        window.hide()
    else:
        window.show_main()
    return app, server, window, tray, controller


def run_gui(minimized: bool = False) -> int:
    """Run the desktop frontend and return a process exit code."""
    try:
        app, _server, _window, _tray, controller = create_gui(minimized=minimized)
    except RuntimeError as exc:
        if "already running" in str(exc):
            return 0
        raise
    QTimer.singleShot(0, controller.start)
    return app.exec()
