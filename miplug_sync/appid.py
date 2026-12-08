from __future__ import annotations

import ctypes
import sys


APP_USER_MODEL_ID = "MiPlugSync.Desktop"


def set_app_user_model_id() -> None:
    """Set the Windows taskbar/jump-list identity before Qt is imported."""
    if sys.platform != "win32":
        return
    try:
        shell32 = ctypes.WinDLL("shell32", use_last_error=True)
        shell32.SetCurrentProcessExplicitAppUserModelID.argtypes = [ctypes.c_wchar_p]
        shell32.SetCurrentProcessExplicitAppUserModelID.restype = ctypes.c_long
        shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except (AttributeError, OSError):
        pass
