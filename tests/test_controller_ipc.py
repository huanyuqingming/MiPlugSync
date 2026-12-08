from __future__ import annotations

import sys
import threading
import time
import types

from miplug_sync.controller import LocalPlugController, PlugResult
from miplug_sync.ipc import dispatch_request


def test_local_miot_timeout_is_hard_bounded(monkeypatch):
    class BlockingDevice:
        def __init__(self, **kwargs):
            pass

        def send(self, command, parameters, retry_count=0):
            time.sleep(0.5)
            return [True]

        def close(self):
            pass

    class DeviceException(Exception):
        pass

    monkeypatch.setitem(sys.modules, "miio", types.SimpleNamespace(Device=BlockingDevice))
    monkeypatch.setitem(sys.modules, "miio.exceptions", types.SimpleNamespace(DeviceException=DeviceException))
    controller = LocalPlugController.__new__(LocalPlugController)
    controller.ip = "192.0.2.1"
    controller.token = "0" * 32
    controller.model = "cuco.plug.v3"
    started = time.monotonic()
    result = controller.status(0.1)
    elapsed = time.monotonic() - started
    assert result.ok is False
    assert "deadline" in result.message
    assert elapsed < 0.3


def test_ipc_rejects_unknown_command():
    response = dispatch_request(lambda request: {"ok": True}, {"command": "execute_shell"})
    assert response["ok"] is False


def test_ipc_dispatches_allowed_command():
    response = dispatch_request(lambda request: {"ok": True, "command": request["command"]}, {"command": "ping"})
    assert response == {"ok": True, "command": "ping"}


def test_ipc_allows_gui_management_commands():
    for command in (
        "get_config",
        "save_config",
        "update_device",
        "test_connection",
        "get_logs",
        "get_diagnostics",
        "set_fast_startup",
        "stop_service",
    ):
        response = dispatch_request(lambda request: {"ok": True}, {"command": command})
        assert response["ok"] is True


def test_routed_controller_reuses_fresh_status_cache():
    from miplug_sync.controller import RoutedPlugController

    class Local:
        def __init__(self):
            self.calls = 0

        def status(self, timeout):
            self.calls += 1
            return PlugResult(True, "local", 0.01, True)

    routed = RoutedPlugController.__new__(RoutedPlugController)
    routed.mode = "local"
    routed.local = Local()
    routed.controller = routed.local
    routed.config = type("Cfg", (), {"data": {"cloud": {"request_timeout_seconds": 1.0}}})()
    routed._op_lock = threading.Lock()
    routed._cache_lock = threading.Lock()
    routed._cached_status = None
    routed._cached_at = 0.0
    first = routed.status(0.2)
    second = routed.status(0.2)
    assert first.ok and second.ok
    assert routed.local.calls == 1
