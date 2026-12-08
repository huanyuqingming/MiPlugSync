from __future__ import annotations

import copy
import ipaddress
import json
import logging
import re
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from . import __version__
from .config import Config, validate_config
from .controller import DryRunController, LocalPlugController, PlugResult, RoutedPlugController
from .logging_setup import event
from .power import fast_startup_enabled, read_battery, set_fast_startup
from .restart import RESTART, SHUTDOWN, UNKNOWN, classify_restart
from .secrets import load_device, save_device


@dataclass(frozen=True)
class ActionResult:
    ok: bool
    message: str
    channel: str = ""
    value: bool | None = None
    elapsed_seconds: float = 0.0


class PowerRuntime:
    def __init__(self, config: Config, controller: RoutedPlugController, logger: logging.Logger):
        self.config = config
        self.controller = controller
        self.logger = logger
        self.stop_event = threading.Event()
        self.shutdown_event = threading.Event()
        self._control_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._startup_lock = threading.Lock()
        self._startup_generation = 0
        self._bypass = False
        self._last_result: ActionResult | None = None
        self._last_status: PlugResult | None = None
        self._last_communication_at: float | None = None
        self._device_info = load_device(config)

    def request_stop(self) -> None:
        self.stop_event.set()

    def request_shutdown(self) -> None:
        self.shutdown_event.set()

    def set_bypass(self, enabled: bool) -> None:
        with self._state_lock:
            self._bypass = bool(enabled)
        event(self.logger, "bypass_changed", enabled=bool(enabled), persistent=False)

    def get_bypass(self) -> bool:
        with self._state_lock:
            return self._bypass

    def _remember(self, result: PlugResult, prefix: str) -> ActionResult:
        action = ActionResult(
            result.ok,
            f"{prefix}: {result.message}",
            result.channel,
            result.value,
            result.elapsed_seconds,
        )
        with self._state_lock:
            self._last_result = action
            self._last_communication_at = time.time()
            if result.ok and result.value is not None:
                self._last_status = result
        return action

    def schedule_startup(self, reason: str) -> None:
        if self.stop_event.is_set() or self.shutdown_event.is_set():
            return
        with self._startup_lock:
            self._startup_generation += 1
            generation = self._startup_generation
        threading.Thread(
            target=self._startup_loop,
            args=(reason, generation),
            name=f"startup-{reason}",
            daemon=True,
        ).start()

    def _startup_loop(self, reason: str, generation: int) -> None:
        event(self.logger, "startup_begin", reason=reason, generation=generation)
        network = self.config.data["network"]
        deadline = time.monotonic() + network["retry_total_seconds"]
        delay = network["retry_initial_seconds"]
        attempt = 0
        while not self.stop_event.is_set() and not self.shutdown_event.is_set():
            with self._startup_lock:
                if generation != self._startup_generation:
                    event(self.logger, "startup_superseded", reason=reason, generation=generation)
                    return
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                event(self.logger, "startup_timeout", reason=reason, attempts=attempt)
                return
            attempt += 1
            timeout = min(self.config.plug["request_timeout_seconds"], remaining)
            try:
                with self._control_lock:
                    result = self.controller.status(timeout)
                event(
                    self.logger,
                    "startup_status_attempt",
                    reason=reason,
                    attempt=attempt,
                    channel=result.channel,
                    ok=result.ok,
                    value=result.value,
                    elapsed_seconds=round(result.elapsed_seconds, 3),
                    error="" if result.ok else result.message,
                )
                if result.ok:
                    if result.value is False:
                        with self._control_lock:
                            if self.shutdown_event.is_set() or self.stop_event.is_set():
                                event(self.logger, "startup_power_on_cancelled", reason=reason)
                                return
                            remaining = max(0.05, deadline - time.monotonic())
                            power = self.controller.set_power(
                                True, min(self.config.plug["request_timeout_seconds"], remaining)
                            )
                        action = self._remember(power, "startup_power_on")
                        if power.ok:
                            event(
                                self.logger,
                                "startup_complete",
                                reason=reason,
                                ok=True,
                                channel=power.channel,
                                elapsed_seconds=round(power.elapsed_seconds, 3),
                            )
                            return
                        event(
                            self.logger,
                            "startup_power_on_attempt_failed",
                            reason=reason,
                            channel=power.channel,
                            elapsed_seconds=round(power.elapsed_seconds, 3),
                            error=power.message,
                        )
                        self.logger.warning("STARTUP_POWER_ON_FAILED error=%r", power.message)
                    else:
                        self._remember(result, "startup_already_on")
                        event(self.logger, "startup_complete", reason=reason, ok=True, already_on=True)
                        return
            except Exception as exc:
                event(self.logger, "startup_attempt_exception", reason=reason, attempt=attempt, error=repr(exc))
            if self.stop_event.wait(delay):
                return
            delay = min(network["retry_max_seconds"], delay * 1.5)

    def on_resume(self, reason: str = "resume") -> None:
        event(self.logger, "resume_event", reason=reason)
        if self.config.shutdown["respond_to_resume"]:
            self.schedule_startup(reason)

    def on_suspend(self) -> None:
        event(self.logger, "suspend_event", action="ignored")
        if self.config.shutdown["power_off_on_suspend"]:
            threading.Thread(
                target=self._suspend_power_off,
                name="suspend-power-off",
                daemon=True,
            ).start()

    def _suspend_power_off(self) -> None:
        with self._control_lock:
            if self.shutdown_event.is_set() or self.stop_event.is_set():
                return
            result = self.controller.set_power_local_only(False, self.config.plug["request_timeout_seconds"])
        event(
            self.logger,
            "suspend_power_off",
            ok=result.ok,
            elapsed_seconds=round(result.elapsed_seconds, 3),
            error="" if result.ok else result.message,
        )

    def perform_shutdown(self) -> None:
        started = time.monotonic()
        budget = self.config.shutdown["total_budget_seconds"]
        deadline = started + budget
        battery = read_battery()
        event(
            self.logger,
            "shutdown_begin",
            battery_percent=battery.percent,
            ac_online=battery.ac_online,
            battery_flag=battery.flag,
            total_budget_seconds=budget,
        )
        bypass = self.get_bypass()
        if bypass:
            self.set_bypass(False)
            event(self.logger, "shutdown_skipped", reason="bypass_requested", battery_percent=battery.percent)
            return
        threshold = self.config.shutdown["battery_min_percent"]
        if not battery.usable or battery.percent < threshold:  # type: ignore[operator]
            event(
                self.logger,
                "shutdown_skipped",
                reason="battery_guard",
                battery_percent=battery.percent,
                threshold=threshold,
            )
            return

        kind, detail = classify_restart(
            self.logger,
            query_budget_seconds=self.config.shutdown["restart_event_query_seconds"],
            lookback_seconds=self.config.shutdown["restart_event_lookback_seconds"],
        )
        if kind == RESTART:
            event(self.logger, "shutdown_skipped", reason="restart_confirmed", detail=detail)
            return
        if kind == UNKNOWN and self.config.shutdown["unknown_restart_policy"] == "keep_on":
            event(self.logger, "shutdown_skipped", reason="unknown_restart_keep_on", detail=detail)
            return
        if not getattr(self.controller, "configured", True):
            event(self.logger, "shutdown_skipped", reason="device_unconfigured")
            return

        remaining = deadline - time.monotonic()
        if remaining <= 0:
            event(self.logger, "shutdown_skipped", reason="budget_expired", classification=kind)
            return
        lock_wait = max(0.0, min(self.config.plug["request_timeout_seconds"], deadline - time.monotonic() - 0.3))
        acquired = self._control_lock.acquire(timeout=lock_wait)
        if not acquired:
            # A local MIoT call is hard-bounded by request_timeout_seconds. If
            # the lock is still held, it is a cloud/manual operation; local I/O
            # is idle, so proceed without letting cloud traffic suppress OFF.
            event(self.logger, "shutdown_control_lock_bypassed", classification=kind)
        try:
            result = self.controller.set_power_local_only(
                False, max(0.01, min(self.config.plug["request_timeout_seconds"], deadline - time.monotonic()))
            )
            action = self._remember(result, "shutdown_power_off")
            event(
                self.logger,
                "shutdown_complete",
                ok=result.ok,
                channel=result.channel,
                elapsed_seconds=round(result.elapsed_seconds, 3),
                total_elapsed_seconds=round(time.monotonic() - started, 3),
                battery_percent=battery.percent,
                restart_classification=kind,
                restart_detail=detail,
                error="" if result.ok else result.message,
            )
            if not result.ok:
                self.logger.warning("SHUTDOWN_POWER_OFF_FAILED error=%r", result.message)
        except Exception as exc:
            event(
                self.logger,
                "shutdown_exception",
                error=repr(exc),
                total_elapsed_seconds=round(time.monotonic() - started, 3),
            )
        finally:
            if acquired:
                self._control_lock.release()
            for handler in self.logger.handlers:
                try:
                    handler.flush()
                except Exception:
                    pass

    def manual_power(self, on: bool, *, dry_run: bool = False) -> ActionResult:
        started = time.monotonic()
        if not getattr(self.controller, "configured", True):
            return ActionResult(False, "Device IP or token is not configured yet", "unconfigured")
        if on and (self.shutdown_event.is_set() or self.stop_event.is_set()):
            return ActionResult(False, "Power-on rejected because the service is shutting down")
        try:
            controller = DryRunController(self.controller) if dry_run else self.controller
            with self._control_lock:
                if on and (self.shutdown_event.is_set() or self.stop_event.is_set()):
                    return ActionResult(False, "Power-on rejected because the service is shutting down")
                result = controller.set_power(on, self.config.plug["request_timeout_seconds"])
            return self._remember(result, "manual_on" if on else "manual_off")
        except Exception as exc:
            result = PlugResult(False, "unknown", time.monotonic() - started, message=str(exc))
            return self._remember(result, "manual_exception")

    def manual_status(self, *, dry_run: bool = False, force: bool = True) -> ActionResult:
        started = time.monotonic()
        if not getattr(self.controller, "configured", True):
            return ActionResult(False, "Device IP or token is not configured yet", "unconfigured")
        try:
            controller = DryRunController(self.controller) if dry_run else self.controller
            with self._control_lock:
                if dry_run:
                    result = controller.status(self.config.plug["request_timeout_seconds"])
                else:
                    result = self.controller.status(
                        self.config.plug["request_timeout_seconds"],
                        use_cache=not force,
                    )
            return self._remember(result, "manual_status")
        except Exception as exc:
            result = PlugResult(False, "unknown", time.monotonic() - started, message=str(exc))
            return self._remember(result, "manual_status_exception")

    _CONFIG_PATHS = (
        ("mode",),
        ("dry_run",),
        ("plug", "request_timeout_seconds"),
        ("network", "retry_initial_seconds"),
        ("network", "retry_max_seconds"),
        ("network", "retry_total_seconds"),
        ("shutdown", "battery_min_percent"),
        ("shutdown", "unknown_restart_policy"),
        ("shutdown", "respond_to_resume"),
        ("shutdown", "power_off_on_suspend"),
    )

    @classmethod
    def _apply_config_patch(cls, base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
        updated = copy.deepcopy(base)
        for path in cls._CONFIG_PATHS:
            value: Any = patch
            for key in path:
                if not isinstance(value, dict) or key not in value:
                    break
                value = value[key]
            else:
                target = updated
                for key in path[:-1]:
                    target = target[key]
                target[path[-1]] = value
        return validate_config(updated)

    def save_config(self, patch: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(patch, dict):
            raise ValueError("config patch must be an object")
        new_data = self._apply_config_patch(self.config.data, patch)
        new_config = Config(
            new_data,
            self.config.data_dir,
            self.config.config_path,
            self.config.device_path,
        )
        try:
            new_controller = RoutedPlugController(new_config, allow_unconfigured=True)
        except TypeError:
            new_controller = RoutedPlugController(new_config)
        new_config.save_public()
        with self._control_lock:
            self.config = new_config
            self.controller = new_controller
            self._device_info = load_device(new_config)
        event(self.logger, "config_reloaded", mode=new_config.data["mode"])
        return new_config.public_view()

    def update_device(self, ip: str, model: str, token: str = "") -> dict[str, Any]:
        try:
            ipaddress.ip_address(ip)
        except ValueError as exc:
            raise ValueError("Invalid plug IP address") from exc
        if not model:
            raise ValueError("Plug model cannot be empty")
        current = load_device(self.config)
        device = {
            "ip": ip,
            "model": model,
            "token": token.strip() or current["token"],
        }
        if not re.fullmatch(r"[0-9a-fA-F]{32}", device["token"]):
            raise ValueError("Plug token must contain exactly 32 hexadecimal characters")
        new_config = Config(
            copy.deepcopy(self.config.data),
            self.config.data_dir,
            self.config.config_path,
            self.config.device_path,
        )
        new_config.apply_device(device)
        new_controller = RoutedPlugController(new_config, device=device)
        save_device(new_config, device)
        with self._control_lock:
            self.config = new_config
            self.controller = new_controller
            self._device_info = dict(device)
        event(self.logger, "device_config_reloaded", ip=ip, model=model, token_configured=True)
        return {
            "ip": ip,
            "model": model,
            "token_configured": True,
            "config": new_config.public_view(),
        }

    def test_connection(self, ip: str = "", token: str = "", *, model: str = "") -> PlugResult:
        current = load_device(self.config)
        device = {
            "ip": ip.strip() or current["ip"],
            "model": model.strip() or current["model"],
            "token": token.strip() or current["token"],
        }
        temp_config = Config(
            copy.deepcopy(self.config.data),
            self.config.data_dir,
            self.config.config_path,
            self.config.device_path,
        )
        temp_config.apply_device(device)
        with self._control_lock:
            controller = LocalPlugController(temp_config, device=device)
            return controller.status(self.config.plug["request_timeout_seconds"])

    def get_logs(self, level: str = "ALL", limit: int = 300) -> dict[str, Any]:
        level = level.upper()
        if level not in {"ALL", "INFO", "WARNING", "ERROR"}:
            raise ValueError("level must be ALL, INFO, WARNING, or ERROR")
        limit = max(1, min(int(limit), 300))
        path = self.config.data_dir / "logs" / "miplug_sync.log"
        if not path.exists():
            return {"lines": [], "path": str(path)}
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()[-limit:]
        if level == "WARNING":
            lines = [line for line in lines if " WARNING " in line or " ERROR " in line or " CRITICAL " in line]
        elif level == "ERROR":
            lines = [line for line in lines if " ERROR " in line or " CRITICAL " in line]
        elif level == "INFO":
            lines = [line for line in lines if " INFO " in line]
        return {"lines": lines[-limit:], "path": str(path)}

    def get_diagnostics(self) -> str:
        snapshot = self.snapshot()
        recent_errors = self.get_logs("ERROR", 20)["lines"]
        diagnostics = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "version": __version__,
            "snapshot": snapshot,
            "recent_errors": recent_errors,
        }
        return json.dumps(diagnostics, ensure_ascii=False, indent=2)

    def change_fast_startup(self, enabled: bool) -> dict[str, Any]:
        set_fast_startup(enabled)
        event(self.logger, "fast_startup_changed", enabled=bool(enabled), restart_required=True)
        return {"enabled": bool(enabled), "restart_required": True}

    def snapshot(self) -> dict[str, Any]:
        with self._state_lock:
            last = self._last_result
            last_status = self._last_status
            last_communication_at = self._last_communication_at
        battery = read_battery()
        threshold = self.config.shutdown["battery_min_percent"]
        protected = not battery.usable or battery.percent < threshold  # type: ignore[operator]
        fast_enabled = fast_startup_enabled()
        online = bool(
            last
            and last.ok
            and last_communication_at is not None
            and time.time() - last_communication_at <= 60.0
        )
        device = self._device_info
        configured = bool(device.get("ip")) and bool(device.get("token"))
        return {
            "service_running": True,
            "version": __version__,
            "dry_run": self.config.data.get("dry_run", False),
            "mode": self.config.data["mode"],
            "bypass_next_shutdown": self.get_bypass(),
            "plug": {
                "model": device.get("model", self.config.plug.get("model", "cuco.plug.v3")),
                "ip": device.get("ip", self.config.plug.get("ip", "")),
                "token_configured": bool(device.get("token")),
                "configured": configured,
                "state": last_status.value if last_status and last_status.ok else None,
                "online": online,
                "channel": last.channel if last else "",
                "last_elapsed_ms": round(last.elapsed_seconds * 1000, 1) if last else None,
                "last_seen": datetime.fromtimestamp(last_communication_at, timezone.utc).isoformat()
                if last_communication_at
                else None,
            },
            "battery": {
                "percent": battery.percent,
                "ac_online": battery.ac_online,
                "usable": battery.usable,
                "threshold": threshold,
                "protected": protected,
            },
            "fast_startup": {
                "enabled": fast_enabled,
                "warning": fast_enabled is True,
            },
            "last_result": None
            if last is None
            else {
                "ok": last.ok,
                "message": last.message,
                "channel": last.channel,
                "value": last.value,
                "elapsed_seconds": round(last.elapsed_seconds, 3),
            },
            "config": self.config.public_view(),
        }
