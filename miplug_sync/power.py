from __future__ import annotations

import ctypes
import logging
import os
import threading
import winreg
from dataclasses import dataclass

from .config import Config
from .logging_setup import event


FAST_STARTUP_KEY = r"SYSTEM\CurrentControlSet\Control\Session Manager\Power"
FAST_STARTUP_VALUE = "HiberbootEnabled"
PBT_APMSUSPEND = 4
PBT_APMRESUMESUSPEND = 7
PBT_APMRESUMEAUTOMATIC = 18


@dataclass(frozen=True)
class BatteryStatus:
    ac_online: bool | None
    percent: int | None
    flag: int

    @property
    def usable(self) -> bool:
        return self.percent is not None and 0 <= self.percent <= 100


def read_battery() -> BatteryStatus:
    class PowerStatus(ctypes.Structure):
        _fields_ = [
            ("ACLineStatus", ctypes.c_byte),
            ("BatteryFlag", ctypes.c_byte),
            ("BatteryLifePercent", ctypes.c_byte),
            ("SystemStatusFlag", ctypes.c_byte),
            ("BatteryLifeTime", ctypes.c_ulong),
            ("BatteryFullLifeTime", ctypes.c_ulong),
        ]

    status = PowerStatus()
    try:
        if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(status)):
            return BatteryStatus(None, None, 255)
    except (AttributeError, OSError):
        return BatteryStatus(None, None, 255)
    ac = {0: False, 1: True}.get(status.ACLineStatus)
    percent = None if status.BatteryLifePercent == 255 else status.BatteryLifePercent
    return BatteryStatus(ac, percent, status.BatteryFlag)


def fast_startup_enabled() -> bool | None:
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, FAST_STARTUP_KEY) as key:
            value, _ = winreg.QueryValueEx(key, FAST_STARTUP_VALUE)
            return bool(value)
    except FileNotFoundError:
        return False
    except OSError:
        return None


def set_fast_startup(enabled: bool) -> bool:
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, FAST_STARTUP_KEY, 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, FAST_STARTUP_VALUE, 0, winreg.REG_DWORD, 1 if enabled else 0)
    return bool(enabled)


def log_fast_startup_warning(config: Config, logger: logging.Logger) -> None:
    enabled = fast_startup_enabled()
    if enabled is True:
        logger.warning(
            "FAST_STARTUP_ENABLED: normal shutdown may use hybrid shutdown and not send "
            "SERVICE_CONTROL_PRESHUTDOWN. Disable HiberbootEnabled for reliable plug power-off."
        )
    elif enabled is None:
        logger.warning("FAST_STARTUP_UNKNOWN: unable to read HiberbootEnabled")
    event(logger, "fast_startup_check", enabled=enabled)


def check_service_timeout(config: Config, logger: logging.Logger) -> None:
    if os.name != "nt":
        return
    try:
        from .windows import ensure_preshutdown_timeout

        ensure_preshutdown_timeout(config)
    except Exception as exc:
        logger.warning("PRESHUTDOWN_TIMEOUT_CONFIG_FAILED error=%r", exc)


class SuspendResumeMonitor:
    """Receive suspend/resume events through a hidden window in a helper thread."""

    def __init__(self, callback):
        self.callback = callback
        self._ready = threading.Event()
        self._registered = False
        self._handle = None
        self._hwnd = None
        self._thread = None
        self._class_name = f"MiPlugSyncPowerMonitor_{os.getpid()}_{id(self)}"

    def _window_proc(self, hwnd, msg, wparam, lparam):
        if msg == 0x218:  # WM_POWERBROADCAST
            self.callback(None, int(wparam), None)
            return 1
        if msg == 0x0010:  # WM_CLOSE
            self._hwnd = None
            self.win32gui.DestroyWindow(hwnd)
            self.win32gui.PostQuitMessage(0)
            return 0
        return self.win32gui.DefWindowProc(hwnd, msg, wparam, lparam)

    def _run(self) -> None:
        import win32con
        import win32gui

        self.win32con = win32con
        self.win32gui = win32gui
        try:
            wnd_class = win32gui.WNDCLASS()
            wnd_class.lpfnWndProc = self._window_proc
            wnd_class.lpszClassName = self._class_name
            wnd_class.hInstance = win32gui.GetModuleHandle(None)
            win32gui.RegisterClass(wnd_class)
            self._hwnd = win32gui.CreateWindow(
                self._class_name,
                "MiPlugSyncPowerMonitor",
                0,
                0,
                0,
                0,
                0,
                0,
                0,
                wnd_class.hInstance,
                None,
            )
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            user32.RegisterSuspendResumeNotification.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
            user32.RegisterSuspendResumeNotification.restype = ctypes.c_void_p
            self._handle = user32.RegisterSuspendResumeNotification(self._hwnd, 0)
            self._registered = bool(self._handle)
        except Exception:
            self._registered = False
        finally:
            self._ready.set()
        if self._registered:
            win32gui.PumpMessages()

    def start(self) -> bool:
        self._thread = threading.Thread(target=self._run, name="power-monitor", daemon=True)
        self._thread.start()
        self._ready.wait(2.0)
        return self._registered

    def stop(self) -> None:
        if self._handle:
            try:
                user32 = ctypes.WinDLL("user32", use_last_error=True)
                user32.UnregisterSuspendResumeNotification.argtypes = [ctypes.c_void_p]
                user32.UnregisterSuspendResumeNotification.restype = ctypes.c_int
                user32.UnregisterSuspendResumeNotification(self._handle)
            except (AttributeError, OSError):
                pass
            self._handle = None
        if self._hwnd and hasattr(self, "win32gui"):
            try:
                self.win32gui.PostMessage(self._hwnd, 0x0010, 0, 0)
            except Exception:
                pass
        if self._thread:
            self._thread.join(1.0)
        self._registered = False
