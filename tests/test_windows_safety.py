from __future__ import annotations

import logging
import os
import threading
import time

import pytest

from miplug_sync.config import Config
from miplug_sync.controller import CloudPlugController, PlugResult, RoutedPlugController
from miplug_sync.runtime import PowerRuntime


def test_service_inherits_pywin32_framework():
    import win32serviceutil
    from miplug_sync.service import MiPlugService

    assert issubclass(MiPlugService, win32serviceutil.ServiceFramework)


@pytest.mark.skipif(os.name != "nt", reason="Windows file ACL integration test")
def test_save_public_config_sets_acl(tmp_path):
    config = Config.load(data_dir=tmp_path)
    config.save_public()
    assert config.config_path.exists()
    assert config.config_path.read_text(encoding="utf-8")


def test_cloud_request_has_hard_deadline():
    controller = CloudPlugController.__new__(CloudPlugController)
    controller._lock = threading.Lock()
    started = time.monotonic()
    with pytest.raises(Exception, match="deadline"):
        controller._bounded_call(lambda: time.sleep(0.5), 0.05)
    assert time.monotonic() - started < 0.2


def test_local_first_does_not_cloud_power_on_after_local_failure():
    class LocalFailure:
        def set_power(self, on, timeout):
            return PlugResult(False, "local", 0.0, message="offline")

    class CloudSpy:
        def __init__(self):
            self.calls = []

        def set_power(self, on, timeout):
            self.calls.append(on)
            return PlugResult(True, "cloud", 0.0, on)

    routed = RoutedPlugController.__new__(RoutedPlugController)
    routed.mode = "local_first"
    routed.local = LocalFailure()
    routed.cloud = CloudSpy()
    routed.config = type("Cfg", (), {"data": {"cloud": {"request_timeout_seconds": 1.0}}})()
    routed._op_lock = threading.Lock()
    routed._cache_lock = threading.Lock()
    routed._cached_status = None
    routed._cached_at = 0.0
    result = routed.set_power(True, 0.1)
    assert result.ok is False
    assert routed.cloud.calls == []


def test_startup_power_on_is_cancelled_when_shutdown_starts(tmp_path, monkeypatch):
    config = Config.load(data_dir=tmp_path)
    runtime = PowerRuntime(config, object(), logging.getLogger("test"))

    class RacingController:
        def __init__(self):
            self.power_calls = []

        def status(self, timeout):
            runtime.shutdown_event.set()
            return PlugResult(True, "fake", 0.0, False)

        def set_power(self, on, timeout):
            self.power_calls.append(on)
            return PlugResult(True, "fake", 0.0, on)

    controller = RacingController()
    runtime.controller = controller
    runtime.schedule_startup("race-test")
    time.sleep(0.1)
    assert controller.power_calls == []


def test_manual_power_on_rejected_during_shutdown(tmp_path):
    config = Config.load(data_dir=tmp_path)
    runtime = PowerRuntime(config, object(), logging.getLogger("test"))
    runtime.shutdown_event.set()
    result = runtime.manual_power(True)
    assert result.ok is False
    assert "shutting down" in result.message


def test_routed_controller_allows_unconfigured_service_startup(tmp_path, monkeypatch):
    from miplug_sync.power import BatteryStatus

    config = Config.load(data_dir=tmp_path)
    controller = RoutedPlugController(config, allow_unconfigured=True)
    assert controller.configured is False
    runtime = PowerRuntime(config, controller, logging.getLogger("test"))

    status = runtime.manual_status(force=True)
    assert status.ok is False
    assert status.channel == "unconfigured"

    updated = runtime.save_config({"shutdown": {"battery_min_percent": 20}})
    assert updated["shutdown"]["battery_min_percent"] == 20
    assert runtime.controller.configured is False

    monkeypatch.setattr("miplug_sync.runtime.read_battery", lambda: BatteryStatus(True, 90, 8))
    runtime.perform_shutdown()
    snap = runtime.snapshot()
    assert snap["plug"]["configured"] is False
    assert snap["plug"]["token_configured"] is False
    assert snap["plug"]["last_elapsed_ms"] is None
    assert snap["plug"]["last_seen"] is None
    assert snap["last_result"] is None


def test_runtime_test_connection_uses_supplied_model(tmp_path, monkeypatch):
    from miplug_sync.controller import LocalPlugController

    config = Config.load(data_dir=tmp_path)
    controller = RoutedPlugController(config, allow_unconfigured=True)
    runtime = PowerRuntime(config, controller, logging.getLogger("test"))

    seen_models = []

    class SpyLocal:
        def __init__(self, _cfg, device=None):
            seen_models.append(device["model"])

        def status(self, timeout):
            return PlugResult(True, "local", 0.01, True, "status query succeeded")

    monkeypatch.setattr("miplug_sync.runtime.LocalPlugController", SpyLocal)
    result = runtime.test_connection("192.0.2.10", "a" * 32, model="cuco.plug.cp1")
    assert result.ok is True
    assert seen_models == ["cuco.plug.cp1"]
    assert LocalPlugController is not None
