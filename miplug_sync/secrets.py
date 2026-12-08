from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from .config import Config


class SecretError(RuntimeError):
    pass


def load_device(config: Config) -> dict[str, Any]:
    values: dict[str, Any] = {}
    if config.device_path.exists():
        try:
            values = json.loads(config.device_path.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError) as exc:
            raise SecretError(f"Cannot read {config.device_path}: {exc}") from exc
        if not isinstance(values, dict):
            raise SecretError("device.json must contain a JSON object")
    merged = {
        "ip": str(values.get("ip") or config.plug.get("ip") or ""),
        "token": str(values.get("token") or config.plug.get("token") or ""),
        "model": str(values.get("model") or config.plug.get("model") or "cuco.plug.v3"),
    }
    config.apply_device(merged)
    return merged


def protect_file(path: Path) -> None:
    if os.name != "nt":
        raise SecretError("Protected file storage is only supported on Windows")
    try:
        import win32security
    except ImportError as exc:
        raise SecretError("pywin32 is required to protect secrets") from exc

    dacl = win32security.ACL()
    for sid, access in (
        (win32security.CreateWellKnownSid(win32security.WinLocalSystemSid), 0x1F01FF),
        (win32security.CreateWellKnownSid(win32security.WinBuiltinAdministratorsSid), 0x1F01FF),
    ):
        dacl.AddAccessAllowedAce(win32security.ACL_REVISION, access, sid)
    try:
        win32security.SetNamedSecurityInfo(
            str(path),
            win32security.SE_FILE_OBJECT,
            win32security.DACL_SECURITY_INFORMATION | win32security.PROTECTED_DACL_SECURITY_INFORMATION,
            None,
            None,
            dacl,
            None,
        )
    except OSError as exc:
        raise SecretError(f"Could not protect {path}: {exc}") from exc


def save_device(config: Config, device: dict[str, Any]) -> None:
    if os.name != "nt":
        raise SecretError("Protected device storage is only supported on Windows")
    try:
        import win32security  # noqa: F401
    except ImportError as exc:
        raise SecretError("pywin32 is required to protect the device token") from exc

    config.data_dir.mkdir(parents=True, exist_ok=True)
    temp = config.device_path.with_suffix(config.device_path.suffix + ".tmp")
    temp.write_text(
        json.dumps(device, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    protect_file(temp)
    os.replace(temp, config.device_path)
    config.apply_device(device)
