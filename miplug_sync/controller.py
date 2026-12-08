from __future__ import annotations

import os
import re
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Iterator, Protocol

from .config import Config
from .secrets import load_device


class PlugError(RuntimeError):
    pass


class PlugConfigurationError(PlugError):
    pass


@dataclass(frozen=True)
class PlugResult:
    ok: bool
    channel: str
    elapsed_seconds: float
    value: bool | None = None
    message: str = ""


class PlugController(Protocol):
    def status(self, timeout: float) -> PlugResult: ...

    def set_power(self, on: bool, timeout: float) -> PlugResult: ...


def validate_local_identity(ip: str, token: str) -> None:
    if not ip:
        raise PlugConfigurationError("Plug IP is empty; run setup first")
    if not re.fullmatch(r"[0-9a-fA-F]{32}", token or ""):
        raise PlugConfigurationError("Plug token must contain exactly 32 hexadecimal characters")


class LocalPlugController:
    channel = "local"

    def __init__(self, config: Config, device: dict[str, str] | None = None):
        device = device or load_device(config)
        self.ip = device["ip"]
        self.token = device["token"]
        self.model = device["model"]
        validate_local_identity(self.ip, self.token)

    def _send(self, command: str, parameters: list[dict], timeout: float) -> tuple[object, float]:
        started = time.monotonic()
        outcome: dict[str, object] = {}

        def worker() -> None:
            try:
                from miio import Device
                from miio.exceptions import DeviceException
            except ImportError as exc:
                outcome["error"] = PlugError(f"python-miio import failed: {exc}")
                return
            remaining = timeout - (time.monotonic() - started)
            if remaining <= 0:
                outcome["error"] = PlugError("Request deadline expired before MIoT send")
                return
            try:
                device = Device(
                    ip=self.ip,
                    token=self.token,
                    model=self.model,
                    timeout=max(1, int(remaining)),
                )
                try:
                    outcome["value"] = device.send(command, parameters, retry_count=0)
                except DeviceException as exc:
                    outcome["error"] = PlugError(f"MIoT {command} failed: {exc}")
                finally:
                    close = getattr(device, "close", None)
                    if close:
                        try:
                            close()
                        except Exception:
                            pass
            except Exception as exc:
                outcome["error"] = PlugError(f"MIoT {command} failed: {exc}")

        thread = threading.Thread(target=worker, name="miot-request", daemon=True)
        thread.start()
        thread.join(max(0.0, timeout - (time.monotonic() - started)))
        if thread.is_alive():
            raise PlugError(f"MIoT {command} exceeded the {timeout:.2f}s deadline")
        if "error" in outcome:
            raise outcome["error"]  # type: ignore[misc]
        return outcome.get("value"), time.monotonic() - started

    def status(self, timeout: float) -> PlugResult:
        started = time.monotonic()
        try:
            value, elapsed = self._send("get_properties", [{"did": "2-1", "siid": 2, "piid": 1}], timeout)
            if not isinstance(value, list) or not value:
                raise PlugError(f"Unexpected MIoT status response: {value!r}")
            raw = value[0]
            if isinstance(raw, dict):
                if raw.get("code", 0) not in (0, None):
                    raise PlugError(f"MIoT status returned code {raw.get('code')}")
                raw = raw.get("value")
            if isinstance(raw, bool):
                state = raw
            elif isinstance(raw, (int, str)) and str(raw).casefold() in {"0", "1", "true", "false", "on", "off"}:
                state = str(raw).casefold() in {"1", "true", "on"}
            else:
                raise PlugError(f"Unexpected power value: {raw!r}")
            return PlugResult(True, self.channel, elapsed, state, "status query succeeded")
        except Exception as exc:
            return PlugResult(False, self.channel, time.monotonic() - started, message=str(exc))

    def set_power(self, on: bool, timeout: float) -> PlugResult:
        started = time.monotonic()
        try:
            response, elapsed = self._send(
                "set_properties",
                [{"did": "set-2-1", "siid": 2, "piid": 1, "value": bool(on)}],
                timeout,
            )
            if isinstance(response, list):
                for item in response:
                    if isinstance(item, dict) and item.get("code", 0) not in (0, None):
                        raise PlugError(f"MIoT set_prop returned code {item.get('code')}")
            return PlugResult(True, self.channel, elapsed, bool(on), "power command accepted")
        except Exception as exc:
            return PlugResult(False, self.channel, time.monotonic() - started, message=str(exc))


class CloudPlugController:
    channel = "cloud"

    def __init__(self, config: Config):
        self.config = config
        self.auth_path = config.data_dir / "cloud_auth.json"
        self.device_id = config.data["cloud"].get("device_id", "")
        self.timeout = config.data["cloud"]["request_timeout_seconds"]
        self._lock = threading.Lock()
        self._api = None

    def _client(self):
        if self._api is None:
            try:
                from mijiaAPI import mijiaAPI
            except ImportError as exc:
                raise PlugError("mijiaAPI is not installed; run cloud-login or install requirements-cloud.txt") from exc
            if not self.auth_path.exists():
                raise PlugError("Cloud authentication is missing; run cloud-login first")
            self._api = mijiaAPI(str(self.auth_path))
        return self._api

    def _resolve_device_id(self) -> str:
        if self.device_id:
            return self.device_id
        devices = self._client().get_devices_list()
        for device in devices:
            if device.get("model") == self.config.plug.get("model", "cuco.plug.v3"):
                self.device_id = str(device["did"])
                return self.device_id
        raise PlugError("cuco.plug.v3 was not found in the cloud account")

    @staticmethod
    def _check_code(response: object) -> None:
        code = response.get("code") if isinstance(response, dict) else None
        if code not in (0, None):
            raise PlugError(f"Cloud API returned code {code}")

    @contextmanager
    def _without_proxy(self) -> Iterator[None]:
        keys = ("NO_PROXY", "no_proxy")
        previous = {key: os.environ.get(key) for key in keys}
        for key in keys:
            os.environ[key] = "*"
        try:
            yield
        finally:
            for key, value in previous.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value

    def _bounded_call(self, operation, timeout: float) -> object:
        outcome: dict[str, object] = {}

        def worker() -> None:
            try:
                with self._lock, self._without_proxy():
                    outcome["value"] = operation()
            except Exception as exc:
                outcome["error"] = exc

        thread = threading.Thread(target=worker, name="cloud-request", daemon=True)
        thread.start()
        thread.join(max(0.01, timeout))
        if thread.is_alive():
            raise PlugError(f"Cloud request exceeded the {timeout:.2f}s deadline")
        if "error" in outcome:
            raise outcome["error"]  # type: ignore[misc]
        return outcome.get("value")

    def status(self, timeout: float) -> PlugResult:
        started = time.monotonic()
        try:
            response = self._bounded_call(
                lambda: self._client().get_devices_prop(
                    {"did": self._resolve_device_id(), "siid": 2, "piid": 1}
                ),
                timeout,
            )
            self._check_code(response)
            value = response.get("value") if isinstance(response, dict) else None
            if not isinstance(value, bool):
                raise PlugError(f"Unexpected cloud status response: {response!r}")
            return PlugResult(True, self.channel, time.monotonic() - started, value)
        except Exception as exc:
            return PlugResult(False, self.channel, time.monotonic() - started, message=str(exc))

    def set_power(self, on: bool, timeout: float) -> PlugResult:
        started = time.monotonic()
        try:
            response = self._bounded_call(
                lambda: self._client().set_devices_prop(
                    {
                        "did": self._resolve_device_id(),
                        "siid": 2,
                        "piid": 1,
                        "value": bool(on),
                    }
                ),
                timeout,
            )
            self._check_code(response)
            return PlugResult(True, self.channel, time.monotonic() - started, bool(on))
        except Exception as exc:
            return PlugResult(False, self.channel, time.monotonic() - started, message=str(exc))


class UnconfiguredPlugController:
    """Placeholder controller used when the service starts before device setup."""

    channel = "unconfigured"

    def __init__(self, message: str = "Device IP or token is not configured yet"):
        self.message = message

    def status(self, timeout: float) -> PlugResult:
        return PlugResult(False, self.channel, 0.0, message=self.message)

    def set_power(self, on: bool, timeout: float) -> PlugResult:
        return PlugResult(False, self.channel, 0.0, message=self.message)


class DryRunController:
    channel = "dry_run"

    def __init__(self, delegate: PlugController):
        self.delegate = delegate

    def status(self, timeout: float) -> PlugResult:
        result = self.delegate.status(timeout)
        return PlugResult(result.ok, self.channel, result.elapsed_seconds, result.value, "dry-run read")

    def set_power(self, on: bool, timeout: float) -> PlugResult:
        return PlugResult(True, self.channel, 0.0, bool(on), f"dry-run: would set power={on}")


class RoutedPlugController:
    CACHE_TTL_SECONDS = 2.0

    def __init__(
        self,
        config: Config,
        device: dict[str, str] | None = None,
        *,
        allow_unconfigured: bool = False,
    ):
        self.config = config
        self.mode = config.data["mode"]
        self.local: LocalPlugController | None = None
        self.cloud: CloudPlugController | None = None
        self._op_lock = threading.Lock()
        self._cache_lock = threading.Lock()
        self._cached_status: PlugResult | None = None
        self._cached_at = 0.0
        unconfigured_reason = ""
        if self.mode in {"local", "local_first"}:
            try:
                self.local = LocalPlugController(config, device)
            except PlugConfigurationError:
                if not allow_unconfigured:
                    raise
                unconfigured_reason = "Device IP or token is not configured yet"
        elif self.mode == "cloud":
            device_info = device or load_device(config)
            if device_info["ip"] and device_info["token"]:
                self.local = LocalPlugController(config, device_info)
        if self.mode in {"cloud", "local_first"}:
            self.cloud = CloudPlugController(config)
        self.configured = self.local is not None or self.cloud is not None
        self.controller: PlugController = (
            self.local
            or self.cloud
            or UnconfiguredPlugController(unconfigured_reason or "Device IP or token is not configured yet")
        )
        if config.data.get("dry_run"):
            self.controller = DryRunController(self.controller)

    def _status_uncached(self, timeout: float) -> PlugResult:
        deadline = time.monotonic() + timeout
        if self.mode == "local_first" and self.local:
            result = self.local.status(timeout)
            if result.ok:
                return result
            if self.cloud:
                remaining = max(0.01, deadline - time.monotonic())
                return self.cloud.status(min(self.config.data["cloud"]["request_timeout_seconds"], remaining))
            return result
        return self.controller.status(timeout)

    def status(self, timeout: float, *, use_cache: bool = True) -> PlugResult:
        if use_cache:
            with self._cache_lock:
                if self._cached_status and time.monotonic() - self._cached_at < self.CACHE_TTL_SECONDS:
                    return self._cached_status
        started = time.monotonic()
        if not self._op_lock.acquire(timeout=max(0.0, timeout)):
            return PlugResult(False, "busy", time.monotonic() - started, message="Plug controller is busy")
        try:
            result = self._status_uncached(max(0.01, timeout - (time.monotonic() - started)))
            if result.ok:
                with self._cache_lock:
                    self._cached_status = result
                    self._cached_at = time.monotonic()
            return result
        finally:
            self._op_lock.release()

    def _set_power_uncached(self, on: bool, timeout: float) -> PlugResult:
        deadline = time.monotonic() + timeout
        if self.mode == "local_first" and self.local:
            result = self.local.set_power(on, timeout)
            if result.ok:
                return result
            if self.cloud and not on:
                remaining = max(0.01, deadline - time.monotonic())
                return self.cloud.set_power(on, min(self.config.data["cloud"]["request_timeout_seconds"], remaining))
            return result
        return self.controller.set_power(on, timeout)

    def set_power(self, on: bool, timeout: float) -> PlugResult:
        started = time.monotonic()
        if not self._op_lock.acquire(timeout=max(0.0, timeout)):
            return PlugResult(False, "busy", time.monotonic() - started, message="Plug controller is busy")
        try:
            result = self._set_power_uncached(on, max(0.01, timeout - (time.monotonic() - started)))
            if result.ok:
                with self._cache_lock:
                    self._cached_status = PlugResult(
                        True, result.channel, result.elapsed_seconds, bool(on), "power command accepted"
                    )
                    self._cached_at = time.monotonic()
            return result
        finally:
            self._op_lock.release()

    def set_power_local_only(self, on: bool, timeout: float) -> PlugResult:
        if not self.local:
            return PlugResult(False, "none", 0.0, message="Local MIoT is not configured")
        started = time.monotonic()
        if not self._op_lock.acquire(timeout=max(0.0, timeout)):
            return PlugResult(False, "busy", time.monotonic() - started, message="Plug controller is busy")
        try:
            controller: PlugController = self.local
            if self.config.data.get("dry_run"):
                controller = DryRunController(controller)
            result = controller.set_power(on, max(0.01, timeout - (time.monotonic() - started)))
            if result.ok:
                with self._cache_lock:
                    self._cached_status = PlugResult(
                        True, result.channel, result.elapsed_seconds, bool(on), "power command accepted"
                    )
                    self._cached_at = time.monotonic()
            return result
        finally:
            self._op_lock.release()
