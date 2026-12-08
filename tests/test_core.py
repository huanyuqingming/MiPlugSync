from __future__ import annotations

import logging
import threading
import time
from pathlib import Path

import pytest

from miplug_sync.config import Config, ConfigError, validate_config
from miplug_sync.controller import PlugResult
from miplug_sync.power import BatteryStatus
from miplug_sync.restart import RESTART, SHUTDOWN, UNKNOWN, classify_shutdown_text, parse_event_1074_xml
from miplug_sync.runtime import PowerRuntime


def make_config(tmp_path: Path, **shutdown) -> Config:
    data = validate_config({"shutdown": shutdown})
    return Config(data, tmp_path, tmp_path / "config.json", tmp_path / "device.json")


def test_config_defaults_and_validation(tmp_path):
    config = Config.load(data_dir=tmp_path)
    assert config.data["mode"] == "local"
    assert config.shutdown["unknown_restart_policy"] == "power_off"
    with pytest.raises(ConfigError):
        validate_config({"shutdown": {"total_budget_seconds": 5}})
    with pytest.raises(ConfigError):
        validate_config({"shutdown": {"service_outer_timeout_seconds": 2}})
    with pytest.raises(ConfigError):
        validate_config({"mode": "invalid"})


def test_restart_text_is_bilingual():
    assert classify_shutdown_text("restart") == RESTART
    assert classify_shutdown_text("Restart without warning") == RESTART
    assert classify_shutdown_text("重新启动") == RESTART
    assert classify_shutdown_text("重启") == RESTART
    assert classify_shutdown_text("power off") == SHUTDOWN
    assert classify_shutdown_text("关机") == SHUTDOWN
    assert classify_shutdown_text("other reason") == UNKNOWN


def test_event_1074_xml_uses_param_names_not_english_only():
    xml = """
    <Event xmlns='http://schemas.microsoft.com/win/2004/08/events/event'>
      <System><EventID>1074</EventID></System>
      <EventData>
        <Data Name='param1'>System</Data>
        <Data Name='param2'>Other (Unplanned)</Data>
        <Data Name='param3'>重新启动</Data>
      </EventData>
    </Event>
    """
    assert parse_event_1074_xml(xml) == RESTART


def test_event_1074_user32_uses_param5_for_shutdown_type():
    xml = """
    <Event xmlns='http://schemas.microsoft.com/win/2004/08/events/event'>
      <EventData>
        <Data Name='param2'>Other (Unplanned)</Data>
        <Data Name='param3'>其他(计划外)</Data>
        <Data Name='param5'>重启</Data>
      </EventData>
    </Event>
    """
    assert parse_event_1074_xml(xml) == RESTART


class FakeController:
    def __init__(self, statuses=None, power_ok=True):
        self.statuses = list(statuses or [True])
        self.power_ok = power_ok
        self.status_calls = 0
        self.power_calls = []
        self.local_only_calls = []

    def status(self, timeout):
        value = self.statuses.pop(0) if len(self.statuses) > 1 else self.statuses[0]
        self.status_calls += 1
        if isinstance(value, PlugResult):
            return value
        if isinstance(value, Exception):
            return PlugResult(False, "fake", 0.0, message=str(value))
        return PlugResult(True, "fake", 0.0, value)

    def set_power(self, on, timeout):
        self.power_calls.append(on)
        return PlugResult(self.power_ok, "fake", 0.0, on, "" if self.power_ok else "failed")

    def set_power_local_only(self, on, timeout):
        self.local_only_calls.append(on)
        return PlugResult(self.power_ok, "local", 0.0, on, "" if self.power_ok else "failed")


def test_shutdown_skips_on_restart(tmp_path, monkeypatch):
    config = make_config(tmp_path)
    controller = FakeController()
    runtime = PowerRuntime(config, controller, logging.getLogger("test"))
    monkeypatch.setattr("miplug_sync.runtime.read_battery", lambda: BatteryStatus(True, 80, 8))
    monkeypatch.setattr("miplug_sync.runtime.classify_restart", lambda *a, **k: (RESTART, "event_1074"))
    runtime.perform_shutdown()
    assert controller.local_only_calls == []


def test_shutdown_battery_guard_and_bypass(tmp_path, monkeypatch):
    config = make_config(tmp_path)
    controller = FakeController()
    runtime = PowerRuntime(config, controller, logging.getLogger("test"))
    monkeypatch.setattr("miplug_sync.runtime.read_battery", lambda: BatteryStatus(False, 14, 0))
    runtime.perform_shutdown()
    assert controller.local_only_calls == []

    monkeypatch.setattr("miplug_sync.runtime.read_battery", lambda: BatteryStatus(True, 80, 8))
    runtime.set_bypass(True)
    runtime.perform_shutdown()
    assert controller.local_only_calls == []
    assert runtime.get_bypass() is False


def test_shutdown_unknown_powers_off_locally(tmp_path, monkeypatch):
    config = make_config(tmp_path)
    controller = FakeController()
    runtime = PowerRuntime(config, controller, logging.getLogger("test"))
    monkeypatch.setattr("miplug_sync.runtime.read_battery", lambda: BatteryStatus(True, 80, 8))
    monkeypatch.setattr("miplug_sync.runtime.classify_restart", lambda *a, **k: (UNKNOWN, "timeout"))
    runtime.perform_shutdown()
    assert controller.local_only_calls == [False]
    assert controller.power_calls == []


def test_shutdown_control_lock_timeout_still_attempts_local_off(tmp_path, monkeypatch):
    config = make_config(tmp_path, total_budget_seconds=0.5, service_outer_timeout_seconds=1.0)
    controller = FakeController()
    runtime = PowerRuntime(config, controller, logging.getLogger("test"))
    monkeypatch.setattr("miplug_sync.runtime.read_battery", lambda: BatteryStatus(True, 80, 8))
    monkeypatch.setattr("miplug_sync.runtime.classify_restart", lambda *a, **k: (UNKNOWN, "test"))
    runtime._control_lock.acquire()
    release = threading.Timer(1.0, runtime._control_lock.release)
    release.start()
    started = time.monotonic()
    runtime.perform_shutdown()
    elapsed = time.monotonic() - started
    release.join()
    assert elapsed < 0.8
    assert controller.local_only_calls == [False]


def test_runtime_snapshot_contains_gui_health_fields(tmp_path, monkeypatch):
    config = make_config(tmp_path)
    runtime = PowerRuntime(config, FakeController(), logging.getLogger("test"))
    monkeypatch.setattr("miplug_sync.runtime.read_battery", lambda: BatteryStatus(True, 80, 8))
    monkeypatch.setattr("miplug_sync.runtime.fast_startup_enabled", lambda: False)
    snapshot = runtime.snapshot()
    assert snapshot["plug"]["token_configured"] is False
    assert snapshot["battery"]["protected"] is False
    assert snapshot["fast_startup"]["enabled"] is False
    assert snapshot["config"]["plug"]["token"] == "***"


def test_runtime_save_config_hot_reloads_without_touching_token(tmp_path, monkeypatch):
    config = make_config(tmp_path)
    runtime = PowerRuntime(config, FakeController(), logging.getLogger("test"))
    monkeypatch.setattr("miplug_sync.runtime.RoutedPlugController", lambda cfg: FakeController())
    public = runtime.save_config({"shutdown": {"battery_min_percent": 25}})
    assert public["shutdown"]["battery_min_percent"] == 25
    assert runtime.config.shutdown["battery_min_percent"] == 25
    assert public["plug"]["token"] == "***"


def test_manual_dry_run_never_sends_power_command(tmp_path):
    config = make_config(tmp_path)
    controller = FakeController()
    runtime = PowerRuntime(config, controller, logging.getLogger("test"))
    result = runtime.manual_power(False, dry_run=True)
    assert result.ok is True
    assert result.channel == "dry_run"
    assert controller.power_calls == []
    assert controller.local_only_calls == []


def test_startup_queries_before_powering_on(tmp_path):
    config = make_config(tmp_path)
    controller = FakeController(statuses=[False])
    runtime = PowerRuntime(config, controller, logging.getLogger("test"))
    runtime.schedule_startup("test")
    deadline = time.monotonic() + 1.0
    while not controller.power_calls and time.monotonic() < deadline:
        time.sleep(0.01)
    assert controller.status_calls >= 1
    assert controller.power_calls == [True]
    runtime.request_stop()


def test_startup_retries_then_succeeds(tmp_path):
    config = make_config(tmp_path)
    controller = FakeController(statuses=[PlugResult(False, "fake", 0.0, message="offline"), False])
    runtime = PowerRuntime(config, controller, logging.getLogger("test"))
    config.data["network"]["retry_initial_seconds"] = 0.01
    runtime.schedule_startup("test")
    deadline = time.monotonic() + 1.0
    while not controller.power_calls and time.monotonic() < deadline:
        time.sleep(0.01)
    assert controller.status_calls >= 2
    assert controller.power_calls == [True]
    runtime.request_stop()
