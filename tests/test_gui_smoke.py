from __future__ import annotations

import os
import uuid

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")


def test_gui_constructs_tray_and_hides_on_close(monkeypatch):
    from PySide6.QtCore import QSize
    from PySide6.QtWidgets import QApplication, QLabel, QStatusBar, QWidget

    from miplug_sync.gui import app as gui_app

    suffix = uuid.uuid4().hex
    monkeypatch.setattr(gui_app, "SERVER_NAME", f"MiPlugSyncTest_{suffix}")
    monkeypatch.setattr(gui_app, "MUTEX_NAME", f"Local\\MiPlugSyncTest_{suffix}")

    app, server, window, tray, controller = gui_app.create_gui(minimized=True)
    try:
        assert app.quitOnLastWindowClosed() is False
        assert tray.isVisible()
        assert not window.isVisible()
        assert window.minimumSize() == QSize(840, 560)
        assert window.windowTitle() == "MiPlugSync"
        assert window.findChild(QStatusBar) is None
        assert not any(label.text() == "关闭窗口时隐藏至托盘" for label in window.findChildren(QLabel))
        sidebar = window.findChild(QWidget, "Sidebar")
        assert sidebar is not None and sidebar.width() == 216
        assert sidebar.layout().contentsMargins().top() == 14
        from miplug_sync import __version__
        version_label = window.findChild(QLabel, "BrandVersion")
        assert version_label is not None and version_label.text() == f"v{__version__}"
        window.service_pill.set_running(True)
        assert "#34d399" in window.service_pill.dot.styleSheet().lower()
        assert window.dashboard_page.health_grid.columnStretch(0) == 1
        assert window.dashboard_page.health_grid.columnStretch(1) == 1
        actions = [action for action in tray._menu.actions() if not action.isSeparator()]
        assert len(actions) == 2
        window.show_main()
        app.processEvents()
        assert window.isVisible()
        assert sidebar.geometry().top() == 0
        assert sidebar.height() == window.height()
        assert window.dashboard_page.power_button.isVisible()
        assert window.dashboard_page.power_button.height() == 84
        assert window.dashboard_page.power_button.width() == 84
        assert window.title_bar.minimize_button.isVisible()
        assert window.title_bar.maximize_button.isVisible()
        assert window.title_bar.close_button.isVisible()
        assert window.title_bar.height() == 34
        assert window.title_bar.close_button.height() == 34
        assert window.dashboard_page.dashboard_scroll.widget().layout().contentsMargins().top() == 18
        window.close()
        assert not window.isVisible()
    finally:
        controller.shutdown()
        tray.hide()
        window.hide()
        server.close()
        app.processEvents()


def test_second_instance_wakes_existing_window(monkeypatch):
    from miplug_sync.gui import app as gui_app

    suffix = uuid.uuid4().hex
    monkeypatch.setattr(gui_app, "SERVER_NAME", f"MiPlugSyncTest_{suffix}")
    monkeypatch.setattr(gui_app, "MUTEX_NAME", f"Local\\MiPlugSyncTest_{suffix}")

    first = gui_app.SingleInstanceServer()
    assert first.try_start()
    wakes = []
    first.wake_requested.connect(lambda: wakes.append(True))
    second = gui_app.SingleInstanceServer()
    try:
        assert second.try_start() is False
        QApplication = gui_app.QApplication
        QApplication.processEvents()
        assert wakes == [True]
    finally:
        second.close()
        first.close()


def test_dashboard_power_visual_states(monkeypatch):
    from miplug_sync.gui import app as gui_app

    suffix = uuid.uuid4().hex
    monkeypatch.setattr(gui_app, "SERVER_NAME", f"MiPlugSyncTest_{suffix}")
    monkeypatch.setattr(gui_app, "MUTEX_NAME", f"Local\\MiPlugSyncTest_{suffix}")
    _app, server, window, _tray, controller = gui_app.create_gui(minimized=True)
    try:
        dashboard = window.dashboard_page
        dashboard.request_power.disconnect(controller.set_power)
        power_requests = []
        dashboard.request_power.connect(power_requests.append)
        window.state.set_snapshot({"service_running": True, "plug": {"online": True, "state": True}})
        assert dashboard.power_button.state() == "on"
        assert dashboard.power_state.text() == "插座已通电"
        dashboard.power_button.click()
        assert power_requests[-1] is False
        window.state.set_snapshot({"service_running": True, "plug": {"online": True, "state": False}})
        assert dashboard.power_button.state() == "off"
        assert dashboard.power_state.text() == "插座已断电"
        dashboard.power_button.click()
        assert power_requests[-1] is True
        window.state.set_snapshot({"service_running": True, "plug": {"online": False, "state": True}})
        assert dashboard.power_button.state() == "unknown"
        assert dashboard.power_state.text() == "设备离线"
    finally:
        controller.shutdown()
        server.close()


def test_dashboard_formats_health_and_time(monkeypatch):
    from miplug_sync.gui import app as gui_app

    suffix = uuid.uuid4().hex
    monkeypatch.setattr(gui_app, "SERVER_NAME", f"MiPlugSyncTest_{suffix}")
    monkeypatch.setattr(gui_app, "MUTEX_NAME", f"Local\\MiPlugSyncTest_{suffix}")
    _app, server, window, _tray, controller = gui_app.create_gui(minimized=True)
    try:
        window.state.set_snapshot(
            {
                "service_running": True,
                "plug": {
                    "online": True,
                    "state": True,
                    "channel": "local",
                    "model": "cuco.plug.v3",
                    "ip": "192.168.1.20",
                    "token_configured": True,
                    "last_elapsed_ms": 203,
                    "last_seen": "2026-12-07T10:53:04.831692+00:00",
                },
                "battery": {"percent": 96, "ac_online": True, "usable": True, "threshold": 15, "protected": False},
                "fast_startup": {"enabled": False},
                "last_result": {"message": "manual_status: status query succeeded"},
            }
        )
        dashboard = window.dashboard_page
        assert dashboard.dashboard_scroll.widget().minimumHeight() >= 590
        for card in (
            dashboard.service_card,
            dashboard.battery_card,
            dashboard.fast_card,
            dashboard.device_card,
        ):
            assert card.minimumHeight() >= 152
        assert "手动刷新状态成功" in dashboard.last_result_label.text()
        assert "manual_status" not in dashboard.last_result_label.text()
        assert "T" not in dashboard.device_seen.text()
        assert "2026-12-07" in dashboard.device_seen.text()
        assert dashboard.fast_switch.isChecked() is False
        dashboard.request_fast_startup.disconnect(controller.set_fast_startup)
        fast_requests = []
        dashboard.request_fast_startup.connect(fast_requests.append)
        dashboard.fast_switch.click()
        assert fast_requests[-1] is True
        window.state.set_snapshot(
            {
                "service_running": True,
                "fast_startup": {"enabled": True},
                "battery": {"percent": 96, "ac_online": True, "usable": True, "threshold": 15, "protected": False},
            }
        )
        assert dashboard.fast_switch.isChecked() is True
        dashboard.fast_switch.click()
        assert fast_requests[-1] is False
        assert "当前电量充足" in dashboard.battery_detail.text()
    finally:
        controller.shutdown()
        server.close()


def test_result_messages_are_humanized():
    from miplug_sync.gui.theme import humanize_result

    assert humanize_result("manual_status: status query succeeded") == "手动刷新状态成功"
    assert humanize_result("manual_on: power command accepted") == "手动通电成功"
    assert "开机检查完成" in humanize_result("startup_already_on: status query succeeded")


def test_stop_check_emits_quit_only_once(monkeypatch):
    from miplug_sync.gui import app as gui_app
    from miplug_sync.gui.gui_service import ServiceInfo

    suffix = uuid.uuid4().hex
    monkeypatch.setattr(gui_app, "SERVER_NAME", f"MiPlugSyncTest_{suffix}")
    monkeypatch.setattr(gui_app, "MUTEX_NAME", f"Local\\MiPlugSyncTest_{suffix}")
    _app, server, window, _tray, controller = gui_app.create_gui(minimized=True)
    window.state.quit_ready.disconnect(window._exit_handler)
    quit_events = []
    window.state.quit_ready.connect(lambda: quit_events.append(True))
    try:
        controller._apply_stop_check(ServiceInfo("stopped", False, True))
        controller._apply_stop_check(ServiceInfo("stopped", False, True))
        assert quit_events == [True]
    finally:
        controller.shutdown()
        server.close()


def test_successful_stop_ack_quits_gui_immediately(monkeypatch):
    from miplug_sync.gui import app as gui_app

    suffix = uuid.uuid4().hex
    monkeypatch.setattr(gui_app, "SERVER_NAME", f"MiPlugSyncTest_{suffix}")
    monkeypatch.setattr(gui_app, "MUTEX_NAME", f"Local\\MiPlugSyncTest_{suffix}")
    _app, server, window, _tray, controller = gui_app.create_gui(minimized=True)
    window.state.quit_ready.disconnect(window._exit_handler)
    quit_events = []
    window.state.quit_ready.connect(lambda: quit_events.append(True))
    try:
        controller._finish_stop({"ok": True, "message": "stopping"})
        assert quit_events == [True]
        assert controller._stop_waiting is False
    finally:
        controller.shutdown()
        server.close()


def test_stop_timeout_resets_busy_state(monkeypatch):
    from miplug_sync.gui import app as gui_app

    suffix = uuid.uuid4().hex
    monkeypatch.setattr(gui_app, "SERVER_NAME", f"MiPlugSyncTest_{suffix}")
    monkeypatch.setattr(gui_app, "MUTEX_NAME", f"Local\\MiPlugSyncTest_{suffix}")
    _app, server, window, _tray, controller = gui_app.create_gui(minimized=True)
    controller.stop_failed.disconnect(window.show_stop_failed)
    failures = []
    controller.stop_failed.connect(failures.append)
    try:
        controller._shutting_down = True
        window.state.set_busy("stop", True)
        controller._on_stop_timeout()
        assert controller._shutting_down is False
        assert window.state.is_busy("stop") is False
        assert failures
    finally:
        controller.shutdown()
        server.close()


def test_exit_action_stops_service_immediately(monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    from miplug_sync.gui import app as gui_app
    from miplug_sync.gui import tray as tray_module

    suffix = uuid.uuid4().hex
    monkeypatch.setattr(gui_app, "SERVER_NAME", f"MiPlugSyncTest_{suffix}")
    monkeypatch.setattr(gui_app, "MUTEX_NAME", f"Local\\MiPlugSyncTest_{suffix}")
    monkeypatch.setattr(tray_module.QTimer, "singleShot", lambda _delay, callback: callback())
    _app, server, window, tray, controller = gui_app.create_gui(minimized=True)
    observed_visibility = []
    controller.stop_service = lambda: observed_visibility.append(window.isVisible())
    try:
        tray._menu.actions()[1].trigger()
        assert observed_visibility == [False]

        visible = [True]
        monkeypatch.setattr(window, "isVisible", lambda: visible[0])
        monkeypatch.setattr(window, "hide", lambda: visible.__setitem__(0, False))
        window.confirm_exit()
        assert visible == [False]
        assert observed_visibility == [False, False]
        assert not any(isinstance(widget, QMessageBox) for widget in _app.topLevelWidgets())
    finally:
        controller.shutdown()
        server.close()


def test_initial_stopped_service_does_not_attempt_ipc(monkeypatch):
    from miplug_sync.gui import app as gui_app
    from miplug_sync.gui.gui_service import ServiceInfo

    suffix = uuid.uuid4().hex
    monkeypatch.setattr(gui_app, "SERVER_NAME", f"MiPlugSyncTest_{suffix}")
    monkeypatch.setattr(gui_app, "MUTEX_NAME", f"Local\\MiPlugSyncTest_{suffix}")
    _app, server, _window, _tray, controller = gui_app.create_gui(minimized=True)
    calls = []
    controller.refresh = lambda **kwargs: calls.append("refresh")
    controller.load_config = lambda: calls.append("config")
    try:
        controller._apply_service(ServiceInfo("stopped", False, True))
        assert calls == []
        assert controller.refresh_timer.isActive()
        controller._apply_service(ServiceInfo("running", True, True))
        assert calls == ["refresh", "config"]
    finally:
        controller.shutdown()
        server.close()


def test_settings_validation_background_and_no_notifications(monkeypatch):
    from PySide6.QtWidgets import QAbstractSpinBox, QScrollArea

    from miplug_sync.gui import app as gui_app

    suffix = uuid.uuid4().hex
    monkeypatch.setattr(gui_app, "SERVER_NAME", f"MiPlugSyncTest_{suffix}")
    monkeypatch.setattr(gui_app, "MUTEX_NAME", f"Local\\MiPlugSyncTest_{suffix}")
    _app, server, window, tray, controller = gui_app.create_gui(minimized=True)
    notifications = []
    tray.showMessage = lambda *args, **kwargs: notifications.append((args, kwargs))
    try:
        settings = window.settings_page
        scroll = settings.findChild(QScrollArea)
        assert scroll is not None
        assert not scroll.viewport().autoFillBackground()
        content = scroll.widget()
        assert content is not None and content.objectName() == "SettingsContent"
        settings.ip_edit.setText("abc")
        assert not settings.ip_edit.hasAcceptableInput()
        settings.ip_edit.setText("192.168.1.20")
        assert settings.ip_edit.hasAcceptableInput()
        settings.token_edit.setText("xyz")
        assert not settings.token_edit.hasAcceptableInput()
        assert settings.threshold_spin.suffix() == "%"
        assert settings.retry_total.suffix() == " 秒"
        assert settings.threshold_spin.buttonSymbols() == QAbstractSpinBox.ButtonSymbols.NoButtons
        assert settings.retry_total.buttonSymbols() == QAbstractSpinBox.ButtonSymbols.NoButtons
        assert settings.strategy_card.status_pill is None
        assert settings.device_card.status_pill is None
        window.state.notice.emit("测试通知", True)
        _app.processEvents()
        assert notifications == []
    finally:
        controller.shutdown()
        server.close()


def test_power_icon_is_centered_in_each_state():
    from PySide6.QtCore import QRectF

    from miplug_sync.gui.widgets import PowerButton

    button = PowerButton()
    for state in ("on", "off", "unknown"):
        button.set_state(state)
        assert button.icon_rect().center() == QRectF(button.rect()).center()


def test_toggle_slider_is_centered_and_spinboxes_ignore_wheel():
    from miplug_sync.gui.widgets import NoWheelDoubleSpinBox, NoWheelSpinBox, ToggleSwitch

    switch = ToggleSwitch()
    for checked in (False, True):
        switch.setChecked(checked)
        assert abs(switch.slider_rect().center().y() - switch.height() / 2) < 0.01

    class WheelEvent:
        def __init__(self):
            self.ignored = False

        def ignore(self):
            self.ignored = True

    for spin in (NoWheelSpinBox(), NoWheelDoubleSpinBox()):
        spin.setValue(10)
        event = WheelEvent()
        spin.wheelEvent(event)
        assert event.ignored
        assert spin.value() == 10


def test_settings_wheel_matches_native_page_scroll_and_does_not_focus_controls():
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtWidgets import QApplication, QLineEdit, QScrollArea, QVBoxLayout, QWidget

    from miplug_sync.gui.pages import SettingsWheelFilter

    app = QApplication.instance() or QApplication([])
    content = QWidget()
    content.setFixedHeight(1000)
    layout = QVBoxLayout(content)
    editor = QLineEdit()
    editor.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
    layout.addWidget(editor)
    layout.addStretch(1)
    scroll = QScrollArea()
    scroll.setWidget(content)
    scroll.resize(320, 300)
    scroll.show()
    app.processEvents()
    wheel_filter = SettingsWheelFilter(scroll)
    editor.installEventFilter(wheel_filter)

    def wheel_event():
        from PySide6.QtGui import QWheelEvent

        return QWheelEvent(
            QPointF(10, 10),
            QPointF(10, 10),
            QPoint(0, 0),
            QPoint(0, 120),
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.NoScrollPhase,
            False,
        )

    bar = scroll.verticalScrollBar()
    assert bar.maximum() > 0
    sent = []
    original_send_event = QApplication.sendEvent
    QApplication.sendEvent = lambda receiver, event: sent.append((receiver, event)) or True
    try:
        event = wheel_event()
        assert wheel_filter.eventFilter(editor, event) is True
    finally:
        QApplication.sendEvent = original_send_event
    assert sent and sent[0][0] is scroll.viewport()
    assert sent[0][1] is event
    assert editor.focusPolicy() == Qt.FocusPolicy.ClickFocus
    scroll.close()


def test_frameless_resize_edge_detection():
    from PySide6.QtCore import QPoint, QRect, Qt

    from miplug_sync.gui.resize import BOTTOM_LEFT, BOTTOM_RIGHT, TOP_LEFT, TOP_RIGHT, edge_for_position

    rect = QRect(100, 100, 500, 300)
    assert edge_for_position(rect, QPoint(102, 200)) == Qt.Edge.LeftEdge
    assert edge_for_position(rect, QPoint(598, 200)) == Qt.Edge.RightEdge
    assert edge_for_position(rect, QPoint(300, 102)) == Qt.Edge.TopEdge
    assert edge_for_position(rect, QPoint(300, 398)) == Qt.Edge.BottomEdge
    assert edge_for_position(rect, QPoint(102, 102)) == TOP_LEFT
    assert edge_for_position(rect, QPoint(102, 398)) == BOTTOM_LEFT
    assert edge_for_position(rect, QPoint(598, 102)) == TOP_RIGHT
    assert edge_for_position(rect, QPoint(598, 398)) == BOTTOM_RIGHT
    assert edge_for_position(rect, QPoint(300, 200)) == Qt.Edge(0)
    assert edge_for_position(rect, QPoint(50, 200)) == Qt.Edge(0)
    assert edge_for_position(rect, QPoint(300, 50)) == Qt.Edge(0)
    assert edge_for_position(rect, QPoint(900, 600)) == Qt.Edge(0)


def test_fast_startup_result_updates_switch_status_and_notice(monkeypatch):
    from miplug_sync.gui import app as gui_app
    from miplug_sync.gui.workers import JobContext

    suffix = uuid.uuid4().hex
    monkeypatch.setattr(gui_app, "SERVER_NAME", f"MiPlugSyncTest_{suffix}")
    monkeypatch.setattr(gui_app, "MUTEX_NAME", f"Local\\MiPlugSyncTest_{suffix}")
    _app, server, window, _tray, controller = gui_app.create_gui(minimized=True)
    controller.refresh = lambda **kwargs: None
    notices = []
    window.state.notice.connect(lambda message, success: notices.append((message, success)))
    try:
        window.state.set_snapshot(
            {"service_running": True, "fast_startup": {"enabled": False, "warning": False}}
        )
        context = JobContext("fast_startup", "fast_startup", {"enabled": True})
        controller._apply_result(
            context,
            "set_fast_startup",
            {"ok": True, "fast_startup": {"enabled": True, "restart_required": True}},
        )
        dashboard = window.dashboard_page
        assert dashboard.fast_switch.isChecked() is True
        assert dashboard.fast_card.status_pill.text() == "已开启"
        assert window.state.snapshot["fast_startup"]["enabled"] is True
        assert notices[-1] == ("快速启动已启用，重启 Windows 后生效", True)

        controller._apply_result(
            JobContext("fast_startup", "fast_startup", {"enabled": False}),
            "set_fast_startup",
            {"ok": False, "error": "写入失败"},
        )
        assert dashboard.fast_switch.isChecked() is True
        assert notices[-1] == ("写入失败", False)
    finally:
        controller.shutdown()
        server.close()


def test_refresh_distinguishes_plug_failure_from_ipc_outage(monkeypatch):
    from miplug_sync.gui import app as gui_app
    from miplug_sync.gui.workers import JobContext

    suffix = uuid.uuid4().hex
    monkeypatch.setattr(gui_app, "SERVER_NAME", f"MiPlugSyncTest_{suffix}")
    monkeypatch.setattr(gui_app, "MUTEX_NAME", f"Local\\MiPlugSyncTest_{suffix}")
    _app, server, window, _tray, controller = gui_app.create_gui(minimized=True)
    notices = []
    window.state.notice.connect(lambda message, success: notices.append((message, success)))
    try:
        window.state.set_service({"status": "running", "running": True, "exists": True})
        window.state.set_snapshot({"service_running": True})
        controller._apply_result(
            JobContext("refresh", "refresh", {"manual": True}),
            "status",
            {
                "ok": False,
                "result": {"ok": False, "message": "MIoT get_properties failed: timeout"},
                "snapshot": {"service_running": True},
            },
        )
        assert notices[-1] == ("MIoT get_properties failed: timeout", False)
        assert window.state.snapshot["service_running"] is True

        controller._apply_result(
            JobContext("refresh", "refresh", {"manual": True}),
            "status",
            {"ok": False, "error": "FileNotFoundError: pipe not found"},
        )
        assert notices[-1] == ("FileNotFoundError: pipe not found", False)
        assert window.state.snapshot["service_running"] is False
    finally:
        controller.shutdown()
        server.close()


def test_tray_menu_contains_only_open_and_exit(monkeypatch):
    from miplug_sync.gui import app as gui_app

    suffix = uuid.uuid4().hex
    monkeypatch.setattr(gui_app, "SERVER_NAME", f"MiPlugSyncTest_{suffix}")
    monkeypatch.setattr(gui_app, "MUTEX_NAME", f"Local\\MiPlugSyncTest_{suffix}")
    _app, server, _window, tray, controller = gui_app.create_gui(minimized=True)
    try:
        actions = [action for action in tray._menu.actions() if not action.isSeparator()]
        assert [action.text() for action in actions] == ["打开主窗口", "退出"]
        _window.state.set_snapshot({"service_running": True, "plug": {"state": True}})
        assert tray.toolTip().startswith("MiPlugSync")
    finally:
        controller.shutdown()
        server.close()


def test_service_control_script_path_supports_frozen_app(monkeypatch, tmp_path):
    import sys

    from miplug_sync.gui import gui_service

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    assert gui_service._project_root() == tmp_path


def test_logs_page_loads_on_first_show(monkeypatch):
    from miplug_sync.gui import app as gui_app

    suffix = uuid.uuid4().hex
    monkeypatch.setattr(gui_app, "SERVER_NAME", f"MiPlugSyncTest_{suffix}")
    monkeypatch.setattr(gui_app, "MUTEX_NAME", f"Local\\MiPlugSyncTest_{suffix}")
    _app, server, window, _tray, controller = gui_app.create_gui(minimized=True)
    logs = window.logs_page
    logs.logs_requested.disconnect(controller.load_logs)
    calls = []
    logs.logs_requested.connect(lambda level, limit: calls.append((level, limit)))
    try:
        window.show_page(2)
        assert calls == [("ALL", 1000)]
    finally:
        controller.shutdown()
        server.close()


def test_settings_never_populate_saved_token(monkeypatch):
    from miplug_sync.gui import app as gui_app

    suffix = uuid.uuid4().hex
    monkeypatch.setattr(gui_app, "SERVER_NAME", f"MiPlugSyncTest_{suffix}")
    monkeypatch.setattr(gui_app, "MUTEX_NAME", f"Local\\MiPlugSyncTest_{suffix}")

    _app, server, window, _tray, controller = gui_app.create_gui(minimized=True)
    try:
        settings = window.settings_page
        settings.token_edit.setText("new-token")
        window.state.set_config({"plug": {"token": "***", "ip": "192.0.2.2", "model": "cuco.plug.v3"}})
        assert settings.token_edit.text() == "new-token"
        settings.token_edit.clear()
        window.state.set_snapshot({"plug": {"token_configured": True}})
        assert settings.token_edit.text() == ""
        assert settings.token_edit.placeholderText() == "已配置，留空则保持不变"
    finally:
        controller.shutdown()
        server.close()


def test_tray_exit_click_works_on_first_click_when_window_is_open(monkeypatch):
    from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QApplication

    from miplug_sync.gui import app as gui_app
    from miplug_sync.gui import tray as tray_module
    from miplug_sync.gui.resize import FramelessWindowResizer

    suffix = uuid.uuid4().hex
    monkeypatch.setattr(gui_app, "SERVER_NAME", f"MiPlugSyncTest_{suffix}")
    monkeypatch.setattr(gui_app, "MUTEX_NAME", f"Local\\MiPlugSyncTest_{suffix}")
    monkeypatch.setattr(tray_module.QTimer, "singleShot", lambda _delay, callback: callback())

    app, server, window, tray, controller = gui_app.create_gui(minimized=False)
    tray.refresh_requested.disconnect(controller.refresh)
    stop_calls = []
    controller.stop_service = lambda: stop_calls.append(True)
    resizer = next(
        child for child in window.children() if isinstance(child, FramelessWindowResizer) and child.window is window
    )
    try:
        window.setGeometry(100, 100, 920, 620)
        app.processEvents()

        # Hover the window edge first to ensure any active edge state is cleared
        # once interaction moves to the tray menu.
        edge_local = QPointF(window.width() - 2, window.height() / 2)
        edge_global = QPointF(window.mapToGlobal(edge_local.toPoint()))
        QApplication.sendEvent(
            window,
            QMouseEvent(
                QEvent.Type.MouseMove,
                edge_local,
                edge_global,
                Qt.MouseButton.NoButton,
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
            ),
        )
        assert resizer._edge == Qt.Edge.RightEdge

        menu = tray._menu
        menu.popup(QPoint(1400, 900))
        app.processEvents()
        quit_action = menu.actions()[1]
        item_pos = menu.actionGeometry(quit_action).center()
        item_global = menu.mapToGlobal(item_pos)

        QApplication.sendEvent(
            menu,
            QMouseEvent(
                QEvent.Type.MouseMove,
                QPointF(item_pos),
                QPointF(item_global),
                Qt.MouseButton.NoButton,
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
            ),
        )
        assert resizer._edge == Qt.Edge(0)

        QApplication.sendEvent(
            menu,
            QMouseEvent(
                QEvent.Type.MouseButtonPress,
                QPointF(item_pos),
                QPointF(item_global),
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            ),
        )
        QApplication.sendEvent(
            menu,
            QMouseEvent(
                QEvent.Type.MouseButtonRelease,
                QPointF(item_pos),
                QPointF(item_global),
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
            ),
        )
        app.processEvents()
        assert stop_calls == [True]
        assert not window.isVisible()
    finally:
        app.removeEventFilter(resizer)
        controller.shutdown()
        tray.hide()
        window.hide()
        server.close()
        app.processEvents()


def test_frameless_resizer_still_resizes_visible_main_window_edge(monkeypatch):
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QApplication

    from miplug_sync.gui import app as gui_app
    from miplug_sync.gui.resize import FramelessWindowResizer

    suffix = uuid.uuid4().hex
    monkeypatch.setattr(gui_app, "SERVER_NAME", f"MiPlugSyncTest_{suffix}")
    monkeypatch.setattr(gui_app, "MUTEX_NAME", f"Local\\MiPlugSyncTest_{suffix}")

    app, server, window, tray, controller = gui_app.create_gui(minimized=False)
    resizer = next(
        child for child in window.children() if isinstance(child, FramelessWindowResizer) and child.window is window
    )
    resize_edges = []
    handle = window.windowHandle()
    assert handle is not None
    monkeypatch.setattr(handle, "startSystemResize", lambda edge: resize_edges.append(edge) or True)
    try:
        window.setGeometry(100, 100, 920, 620)
        app.processEvents()
        edge_local = QPointF(window.width() - 2, window.height() / 2)
        edge_global = QPointF(window.mapToGlobal(edge_local.toPoint()))
        QApplication.sendEvent(
            window,
            QMouseEvent(
                QEvent.Type.MouseMove,
                edge_local,
                edge_global,
                Qt.MouseButton.NoButton,
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
            ),
        )
        assert resizer._edge == Qt.Edge.RightEdge
        QApplication.sendEvent(
            window,
            QMouseEvent(
                QEvent.Type.MouseButtonPress,
                edge_local,
                edge_global,
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            ),
        )
        assert resize_edges == [Qt.Edge.RightEdge]
    finally:
        app.removeEventFilter(resizer)
        controller.shutdown()
        tray.hide()
        window.hide()
        server.close()
        app.processEvents()


def test_dashboard_shows_unconfigured_state(monkeypatch):
    from miplug_sync.gui import app as gui_app

    suffix = uuid.uuid4().hex
    monkeypatch.setattr(gui_app, "SERVER_NAME", f"MiPlugSyncTest_{suffix}")
    monkeypatch.setattr(gui_app, "MUTEX_NAME", f"Local\\MiPlugSyncTest_{suffix}")

    _app, server, window, tray, controller = gui_app.create_gui(minimized=True)
    try:
        window.state.set_snapshot(
            {
                "service_running": True,
                "plug": {"configured": False, "ip": "", "token_configured": False, "online": False},
            }
        )
        dashboard = window.dashboard_page
        assert dashboard.power_state.text() == "设备未配置"
        assert dashboard.device_card.status_pill.text() == "待配置"
        assert not dashboard.power_button.isEnabled()
        assert "策略与设置" in dashboard.last_result_label.text()
    finally:
        controller.shutdown()
        tray.hide()
        server.close()


def test_logs_page_auto_refresh_timer_follows_visibility(monkeypatch):
    from miplug_sync.gui import app as gui_app

    suffix = uuid.uuid4().hex
    monkeypatch.setattr(gui_app, "SERVER_NAME", f"MiPlugSyncTest_{suffix}")
    monkeypatch.setattr(gui_app, "MUTEX_NAME", f"Local\\MiPlugSyncTest_{suffix}")

    app, server, window, tray, controller = gui_app.create_gui(minimized=False)
    logs = window.logs_page
    logs.logs_requested.disconnect(controller.load_logs)
    try:
        window.show_page(2)
        app.processEvents()
        assert logs.timer.isActive()
        logs.auto_check.setChecked(False)
        assert not logs.timer.isActive()
        logs.auto_check.setChecked(True)
        assert logs.timer.isActive()
        window.close()
        app.processEvents()
        assert not logs.timer.isActive()
        window.show_main()
        app.processEvents()
        assert logs.timer.isActive()
        window.show_page(0)
        assert not logs.timer.isActive()
    finally:
        logs.timer.stop()
        controller.shutdown()
        tray.hide()
        window.hide()
        server.close()
        app.processEvents()


def test_settings_test_connection_includes_model(monkeypatch):
    from miplug_sync.gui import app as gui_app

    suffix = uuid.uuid4().hex
    monkeypatch.setattr(gui_app, "SERVER_NAME", f"MiPlugSyncTest_{suffix}")
    monkeypatch.setattr(gui_app, "MUTEX_NAME", f"Local\\MiPlugSyncTest_{suffix}")

    _app, server, window, tray, controller = gui_app.create_gui(minimized=True)
    settings = window.settings_page
    settings.test_connection_requested.disconnect(controller.test_connection)
    requests = []
    settings.test_connection_requested.connect(lambda ip, token, model: requests.append((ip, token, model)))
    try:
        settings.ip_edit.setText("192.0.2.25")
        settings.model_edit.setText("cuco.plug.cp1")
        settings.token_edit.setText("a" * 32)
        settings.test_button.click()
        assert requests == [("192.0.2.25", "a" * 32, "cuco.plug.cp1")]
        assert settings.token_guide_box is not None
        assert "Xiaomi-cloud-tokens-extractor" in settings.token_guide_label.text()
        assert settings.extractor_link_button.isEnabled()
        assert settings.token_doc_button.isEnabled()
    finally:
        controller.shutdown()
        tray.hide()
        server.close()


def test_save_config_button_also_saves_pending_device_info(monkeypatch):
    from miplug_sync.gui import app as gui_app

    suffix = uuid.uuid4().hex
    monkeypatch.setattr(gui_app, "SERVER_NAME", f"MiPlugSyncTest_{suffix}")
    monkeypatch.setattr(gui_app, "MUTEX_NAME", f"Local\\MiPlugSyncTest_{suffix}")

    _app, server, window, tray, controller = gui_app.create_gui(minimized=True)
    settings = window.settings_page
    settings.save_config_requested.disconnect(controller.save_config)
    settings.save_device_requested.disconnect(controller.update_device)
    config_calls = []
    device_calls = []
    notices = []
    settings.save_config_requested.connect(config_calls.append)
    settings.save_device_requested.connect(lambda ip, model, token: device_calls.append((ip, model, token)))
    window.state.notice.connect(lambda message, success: notices.append((message, success)))
    try:
        assert not hasattr(settings, "device_save_button")
        # Without any device input, only strategy config is saved.
        settings.config_save_button.click()
        assert len(config_calls) == 1
        assert device_calls == []

        # Incomplete device input shows a clear error and does not partially save.
        settings.ip_edit.setText("192.0.2.30")
        settings.config_save_button.click()
        assert len(config_calls) == 1
        assert device_calls == []
        assert notices[-1][1] is False

        # When device fields are complete, clicking "保存并生效" saves both.
        settings.model_edit.setText("cuco.plug.v3")
        settings.token_edit.setText("b" * 32)
        settings.config_save_button.click()
        assert len(config_calls) == 2
        assert device_calls == [("192.0.2.30", "cuco.plug.v3", "b" * 32)]
    finally:
        controller.shutdown()
        tray.hide()
        server.close()
