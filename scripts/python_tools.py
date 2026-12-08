from __future__ import annotations

import json
import struct
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def validate_base() -> None:
    print(sys.executable)
    print(sys.version)
    if sys.version_info < (3, 10):
        raise RuntimeError("Python 3.10 or newer is required")
    if struct.calcsize("P") != 8:
        raise RuntimeError("64-bit Python is required")


def check_runtime() -> None:
    import miio
    import requests
    import win32api
    import win32event
    import win32security
    import win32service
    import win32serviceutil

    print(f"runtime imports OK; python-miio={miio.__version__}; requests={requests.__version__}")


def check_gui() -> None:
    from PySide6 import __version__ as pyside_version
    from PySide6.QtWidgets import QApplication

    print(f"GUI imports OK; PySide6={pyside_version}; Qt={QApplication.instance()}")


def init_config() -> None:
    from miplug_sync.config import Config

    config = Config.load()
    config.save_public()
    print(f"config initialized: {config.config_path}")


def load_sanitized_device():
    from miplug_sync.config import Config
    from miplug_sync.secrets import load_device

    config = Config.load()
    device = load_device(config)
    return config, {"ip": device["ip"], "token_configured": bool(device["token"])}


def check_device() -> None:
    from miplug_sync.controller import RoutedPlugController

    config, sanitized = load_sanitized_device()
    print(json.dumps(sanitized, ensure_ascii=False))
    RoutedPlugController(config)
    print("controller initialization OK")


def diagnose() -> None:
    from miplug_sync.config import Config
    from miplug_sync.controller import RoutedPlugController

    try:
        config, sanitized = load_sanitized_device()
        print(json.dumps(config.public_view(), ensure_ascii=False, indent=2))
        print(json.dumps(sanitized, ensure_ascii=False))
        RoutedPlugController(config)
        print("controller initialization OK")
    except Exception:
        traceback.print_exc()
        raise


def main() -> int:
    commands = {
        "validate-base": validate_base,
        "check-runtime": check_runtime,
        "check-gui": check_gui,
        "init-config": init_config,
        "check-device": check_device,
        "diagnose": diagnose,
    }
    if len(sys.argv) != 2 or sys.argv[1] not in commands:
        print(f"Usage: {Path(sys.argv[0]).name} {{{','.join(commands)}}}", file=sys.stderr)
        return 2
    commands[sys.argv[1]]()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
