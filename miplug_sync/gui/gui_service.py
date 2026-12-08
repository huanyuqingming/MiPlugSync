from __future__ import annotations

import ctypes
import os
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from miplug_sync import SERVICE_NAME


@dataclass(frozen=True)
class ServiceInfo:
    status: str
    running: bool
    exists: bool | None
    message: str = ""

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


_STATUS_NAMES = {
    1: "stopped",
    2: "start_pending",
    3: "stop_pending",
    4: "running",
    5: "continue_pending",
    6: "pause_pending",
    7: "paused",
}


def query_service_status(service_name: str = SERVICE_NAME) -> ServiceInfo:
    """Read the Windows SCM without attempting to change the service."""
    if os.name != "nt":
        return ServiceInfo("unavailable", False, None, "Windows service control is only available on Windows")
    try:
        import win32service

        manager = win32service.OpenSCManager(None, None, win32service.SC_MANAGER_CONNECT)
        try:
            try:
                handle = win32service.OpenService(
                    manager, service_name, win32service.SERVICE_QUERY_STATUS
                )
            except Exception as exc:
                if getattr(exc, "winerror", None) == 1060:
                    return ServiceInfo("not_installed", False, False, "服务尚未安装")
                raise
            try:
                status = win32service.QueryServiceStatusEx(handle)
                state = int(status["CurrentState"])
                return ServiceInfo(
                    _STATUS_NAMES.get(state, f"state_{state}"),
                    state == 4,
                    True,
                )
            finally:
                win32service.CloseServiceHandle(handle)
        finally:
            win32service.CloseServiceHandle(manager)
    except Exception as exc:
        return ServiceInfo(
            "unknown", False, None, f"无法查询服务状态：{type(exc).__name__}: {exc}"
        )


def _project_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parents[2]


def launch_elevated_service_control(action: str) -> dict[str, Any]:
    """Ask UAC to run scripts/service_control.ps1 and return immediately.

    ShellExecuteExW supplies the SEE_MASK_NOCLOSEPROCESS handle only so it can
    be closed cleanly.  Completion is observed through subsequent SCM queries.
    """
    if action not in {"Start", "Restart", "Stop"}:
        raise ValueError("action must be Start, Restart, or Stop")
    if os.name != "nt":
        return {"ok": False, "error": "Elevated service control is only available on Windows"}

    script = _project_root() / "scripts" / "service_control.ps1"
    if not script.is_file():
        return {"ok": False, "error": f"缺少服务控制脚本：{script}"}

    class ShellExecuteInfo(ctypes.Structure):
        _fields_ = [
            ("cbSize", ctypes.c_ulong),
            ("fMask", ctypes.c_ulong),
            ("hwnd", ctypes.c_void_p),
            ("lpVerb", ctypes.c_wchar_p),
            ("lpFile", ctypes.c_wchar_p),
            ("lpParameters", ctypes.c_wchar_p),
            ("lpDirectory", ctypes.c_wchar_p),
            ("nShow", ctypes.c_int),
            ("hInstApp", ctypes.c_void_p),
            ("lpIDList", ctypes.c_void_p),
            ("lpClass", ctypes.c_wchar_p),
            ("hkeyClass", ctypes.c_void_p),
            ("dwHotKey", ctypes.c_ulong),
            ("hIconOrMonitor", ctypes.c_void_p),
            ("hProcess", ctypes.c_void_p),
        ]

    info = ShellExecuteInfo()
    info.cbSize = ctypes.sizeof(info)
    info.fMask = 0x00000040  # SEE_MASK_NOCLOSEPROCESS
    info.lpVerb = "runas"
    info.lpFile = "powershell.exe"
    info.lpParameters = (
        f'-NoLogo -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "{script}" -Action {action}'
    )
    info.lpDirectory = str(_project_root())
    info.nShow = 0  # SW_HIDE: keep the elevated helper console invisible.
    shell32 = ctypes.windll.shell32
    shell32.ShellExecuteExW.argtypes = [ctypes.POINTER(ShellExecuteInfo)]
    shell32.ShellExecuteExW.restype = ctypes.c_int
    if not shell32.ShellExecuteExW(ctypes.byref(info)):
        code = ctypes.get_last_error()
        if code == 1223:
            return {"ok": False, "error": "已取消管理员授权"}
        return {"ok": False, "error": f"无法请求管理员授权（错误 {code}）"}
    if info.hProcess:
        ctypes.windll.kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        ctypes.windll.kernel32.CloseHandle(info.hProcess)
    action_text = {"Start": "启动", "Restart": "重启", "Stop": "停止"}[action]
    return {
        "ok": True,
        "message": f"已请求管理员权限，正在{action_text}服务",
    }
