from __future__ import annotations

import copy
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any


DEFAULT_CONFIG: dict[str, Any] = {
    "schema_version": 1,
    "data_dir": r"%ProgramData%\MiPlugSync",
    "mode": "local",
    "dry_run": False,
    "plug": {
        "ip": "",
        "token": "",
        "model": "cuco.plug.v3",
        "request_timeout_seconds": 1.8,
    },
    "network": {
        "retry_initial_seconds": 1.0,
        "retry_max_seconds": 2.0,
        "retry_total_seconds": 60.0,
    },
    "shutdown": {
        "total_budget_seconds": 2.5,
        "service_outer_timeout_seconds": 4.0,
        "restart_event_query_seconds": 0.2,
        "restart_event_lookback_seconds": 10.0,
        "unknown_restart_policy": "power_off",
        "battery_min_percent": 15,
        "respond_to_resume": True,
        "power_off_on_suspend": False,
    },
    "cloud": {
        "username": "",
        "password": "",
        "region": "cn",
        "device_id": "",
        "request_timeout_seconds": 3.0,
    },
}


class ConfigError(ValueError):
    pass


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def _number(section: dict[str, Any], key: str, default: float, low: float, high: float) -> None:
    value = section.get(key, default)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ConfigError(f"{key} must be a number")
    if not low <= value <= high:
        raise ConfigError(f"{key} must be between {low} and {high}")
    section[key] = float(value)


def validate_config(data: dict[str, Any]) -> dict[str, Any]:
    merged = _deep_merge(DEFAULT_CONFIG, data)
    if merged.get("mode") not in {"local", "cloud", "local_first"}:
        raise ConfigError("mode must be local, cloud, or local_first")
    merged["dry_run"] = bool(merged.get("dry_run", False))

    plug = merged["plug"]
    _number(plug, "request_timeout_seconds", 1.8, 0.2, 3.0)
    if not isinstance(plug.get("token", ""), str):
        raise ConfigError("plug.token must be a string")

    network = merged["network"]
    _number(network, "retry_initial_seconds", 1.0, 0.2, 10.0)
    _number(network, "retry_max_seconds", 2.0, 0.2, 30.0)
    _number(network, "retry_total_seconds", 60.0, 5.0, 300.0)
    if network["retry_max_seconds"] < network["retry_initial_seconds"]:
        raise ConfigError("retry_max_seconds cannot be less than retry_initial_seconds")

    shutdown = merged["shutdown"]
    _number(shutdown, "total_budget_seconds", 2.5, 0.5, 3.5)
    _number(shutdown, "service_outer_timeout_seconds", 4.0, 1.0, 4.5)
    _number(shutdown, "restart_event_query_seconds", 0.2, 0.0, 0.25)
    _number(shutdown, "restart_event_lookback_seconds", 10.0, 1.0, 60.0)
    if shutdown["service_outer_timeout_seconds"] <= shutdown["total_budget_seconds"]:
        raise ConfigError("service_outer_timeout_seconds must exceed total_budget_seconds")
    if shutdown["unknown_restart_policy"] not in {"power_off", "keep_on"}:
        raise ConfigError("unknown_restart_policy must be power_off or keep_on")
    battery = shutdown.get("battery_min_percent", 15)
    if isinstance(battery, bool) or not isinstance(battery, int) or not 0 <= battery <= 100:
        raise ConfigError("battery_min_percent must be an integer from 0 to 100")
    shutdown["battery_min_percent"] = battery
    shutdown["respond_to_resume"] = bool(shutdown.get("respond_to_resume", True))
    shutdown["power_off_on_suspend"] = bool(shutdown.get("power_off_on_suspend", False))

    cloud = merged["cloud"]
    _number(cloud, "request_timeout_seconds", 3.0, 0.5, 15.0)
    for key in ("username", "password", "region", "device_id"):
        if not isinstance(cloud.get(key, ""), str):
            raise ConfigError(f"cloud.{key} must be a string")
    return merged


def default_data_dir() -> Path:
    value = os.environ.get("MIPLUGSYNC_DATA_DIR")
    if value:
        return Path(value).expanduser().resolve()
    return Path(os.path.expandvars(r"%ProgramData%\MiPlugSync"))


@dataclass
class Config:
    data: dict[str, Any]
    data_dir: Path
    config_path: Path
    device_path: Path

    @classmethod
    def load(cls, path: Path | None = None, data_dir: Path | None = None) -> "Config":
        directory = (data_dir or default_data_dir()).resolve()
        config_path = path or directory / "config.json"
        values: dict[str, Any] = {}
        if config_path.exists():
            try:
                values = json.loads(config_path.read_text(encoding="utf-8-sig"))
            except (OSError, json.JSONDecodeError) as exc:
                raise ConfigError(f"Cannot read {config_path}: {exc}") from exc
            if not isinstance(values, dict):
                raise ConfigError("config.json must contain a JSON object")
        return cls(
            data=validate_config(values),
            data_dir=directory,
            config_path=config_path,
            device_path=directory / "device.json",
        )

    @classmethod
    def defaults(cls, data_dir: Path | None = None) -> "Config":
        return cls.load(data_dir=data_dir or default_data_dir())

    @property
    def plug(self) -> dict[str, Any]:
        return self.data["plug"]

    @property
    def shutdown(self) -> dict[str, Any]:
        return self.data["shutdown"]

    def public_view(self) -> dict[str, Any]:
        view = json.loads(json.dumps(self.data))
        view["plug"]["token"] = "***"
        view["cloud"]["password"] = "***" if view["cloud"].get("password") else ""
        view["data_dir"] = str(self.data_dir)
        return view

    def save_public(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        values = json.loads(json.dumps(self.data))
        values["plug"]["token"] = ""
        values["cloud"]["password"] = ""
        _write_json_atomic(self.config_path, values)
        _allow_read_to_users(self.config_path)

    def apply_device(self, device: dict[str, Any]) -> None:
        for key in ("ip", "token", "model"):
            if key in device:
                self.plug[key] = str(device[key])
        validate_config(self.data)


def _write_json_atomic(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temp, path)


def _allow_read_to_users(path: Path) -> None:
    if os.name != "nt":
        return
    import win32file
    import win32security

    dacl = win32security.ACL()
    for sid, access in (
        (win32security.CreateWellKnownSid(win32security.WinLocalSystemSid), 0x1F01FF),
        (win32security.CreateWellKnownSid(win32security.WinBuiltinAdministratorsSid), 0x1F01FF),
        (win32security.CreateWellKnownSid(win32security.WinWorldSid), win32file.FILE_GENERIC_READ),
    ):
        dacl.AddAccessAllowedAce(win32security.ACL_REVISION, access, sid)
    sd = win32security.SECURITY_DESCRIPTOR()
    sd.SetSecurityDescriptorDacl(True, dacl, False)
    win32security.SetNamedSecurityInfo(
        str(path),
        win32security.SE_FILE_OBJECT,
        win32security.DACL_SECURITY_INFORMATION | win32security.PROTECTED_DACL_SECURITY_INFORMATION,
        None,
        None,
        dacl,
        None,
    )
