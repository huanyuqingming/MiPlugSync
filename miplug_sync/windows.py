from __future__ import annotations

import ctypes
import os

from . import SERVICE_NAME
from .config import Config


class ServicePresutdownInfo(ctypes.Structure):
    _fields_ = [("dwPreshutdownTimeout", ctypes.c_ulong)]


def ensure_preshutdown_timeout(config: Config) -> None:
    if os.name != "nt":
        return
    timeout_ms = max(1000, int(config.shutdown["service_outer_timeout_seconds"] * 1000))
    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    advapi32.OpenSCManagerW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_ulong]
    advapi32.OpenSCManagerW.restype = ctypes.c_void_p
    advapi32.OpenServiceW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_ulong]
    advapi32.OpenServiceW.restype = ctypes.c_void_p
    advapi32.ChangeServiceConfig2W.argtypes = [
        ctypes.c_void_p,
        ctypes.c_ulong,
        ctypes.c_void_p,
    ]
    advapi32.ChangeServiceConfig2W.restype = ctypes.c_int
    advapi32.CloseServiceHandle.argtypes = [ctypes.c_void_p]

    scm = advapi32.OpenSCManagerW(None, None, 0x0001)
    if not scm:
        raise ctypes.WinError(ctypes.get_last_error())
    service = None
    try:
        service = advapi32.OpenServiceW(scm, SERVICE_NAME, 0x0002)
        if not service:
            raise ctypes.WinError(ctypes.get_last_error())
        info = ServicePresutdownInfo(timeout_ms)
        if not advapi32.ChangeServiceConfig2W(service, 7, ctypes.byref(info)):
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        if service:
            advapi32.CloseServiceHandle(service)
        advapi32.CloseServiceHandle(scm)


def named_pipe_security_attributes():
    if os.name != "nt":
        raise RuntimeError("Named pipes are only supported on Windows")
    import pywintypes
    import win32security

    # SDDL: full control for SYSTEM and Administrators; generic read/write for
    # authenticated users and the interactive SID. Remote pipe clients are not
    # enabled by the server flags.
    sddl = (
        "D:(A;;GA;;;SY)(A;;GA;;;BA)"
        "(A;;GRGW;;;AU)(A;;GRGW;;;IU)"
    )
    sd = win32security.ConvertStringSecurityDescriptorToSecurityDescriptor(sddl, 1)
    attributes = pywintypes.SECURITY_ATTRIBUTES()
    attributes.SECURITY_DESCRIPTOR = sd
    attributes.bInheritHandle = 0
    return attributes
