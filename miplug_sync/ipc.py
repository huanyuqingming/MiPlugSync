from __future__ import annotations

import json
import logging
import os
import threading
import time
from typing import Any, Callable

from . import PIPE_NAME
from .logging_setup import event
from .windows import named_pipe_security_attributes


class IPCServer:
    def __init__(self, dispatcher: Callable[[dict[str, Any]], dict[str, Any]], logger: logging.Logger):
        self.dispatcher = dispatcher
        self.logger = logger
        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=self._serve, name="named-pipe", daemon=True)

    def start(self) -> None:
        self.thread.start()

    def stop(self) -> None:
        self.stop_event.set()

    def _serve(self) -> None:
        for index in range(4):
            if self.stop_event.is_set() or not self._spawn_instance(first=index == 0):
                break
        self.stop_event.wait()

    def _spawn_instance(self, *, first: bool = False) -> bool:
        import pywintypes
        import win32pipe

        access = win32pipe.PIPE_ACCESS_DUPLEX
        pipe_mode = win32pipe.PIPE_TYPE_MESSAGE | win32pipe.PIPE_READMODE_MESSAGE | win32pipe.PIPE_WAIT
        flags = access | (win32pipe.FILE_FLAG_FIRST_PIPE_INSTANCE if first else 0)
        try:
            handle = win32pipe.CreateNamedPipe(
                PIPE_NAME,
                flags,
                pipe_mode,
                4,
                65536,
                65536,
                0,
                named_pipe_security_attributes(),
            )
        except pywintypes.error as exc:
            if exc.winerror == 5:
                event(self.logger, "ipc_acl_error", error=repr(exc))
            else:
                event(self.logger, "ipc_create_failed", error=repr(exc))
            return False
        threading.Thread(
            target=self._connection,
            args=(handle,),
            name="ipc-client",
            daemon=True,
        ).start()
        return True

    def _connection(self, handle: int) -> None:
        import pywintypes
        import win32file
        import win32pipe

        try:
            try:
                win32pipe.ConnectNamedPipe(handle, None)
            except pywintypes.error as exc:
                if exc.winerror != 535:  # ERROR_PIPE_CONNECTED
                    raise
            _hr, data = win32file.ReadFile(handle, 65536)
            if len(data) > 65536:
                raise ValueError("IPC request too large")
            request = json.loads(data.decode("utf-8"))
            if not isinstance(request, dict):
                raise ValueError("IPC request must be an object")
            response = self.dispatcher(request)
            payload = json.dumps(response, ensure_ascii=False).encode("utf-8")
            if len(payload) > 65536:
                raise ValueError("IPC response too large")
            win32file.WriteFile(handle, payload)
        except (pywintypes.error, OSError, ValueError, UnicodeError, json.JSONDecodeError) as exc:
            event(self.logger, "ipc_client_error", error=repr(exc))
        except Exception as exc:
            event(self.logger, "ipc_dispatch_exception", error=repr(exc))
        finally:
            try:
                win32file.CloseHandle(handle)
            except Exception:
                pass
            if not self.stop_event.is_set():
                self._spawn_instance()


def dispatch_request(dispatcher: Callable[[dict[str, Any]], dict[str, Any]], request: dict[str, Any]) -> dict[str, Any]:
    command = request.get("command")
    allowed = {
        "ping",
        "status",
        "on",
        "off",
        "set_bypass",
        "get_config",
        "save_config",
        "update_device",
        "test_connection",
        "get_logs",
        "get_diagnostics",
        "set_fast_startup",
        "stop_service",
    }
    if command not in allowed:
        return {"ok": False, "error": f"Unsupported command: {command!r}"}
    try:
        return dispatcher(request)
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def ipc_call(request: dict[str, Any], timeout: float = 6.0) -> dict[str, Any]:
    if os.name != "nt":
        raise RuntimeError("IPC is only supported on Windows")
    result: dict[str, Any] = {}

    def worker() -> None:
        try:
            import win32file
            import win32pipe

            handle = win32file.CreateFile(
                PIPE_NAME,
                win32file.GENERIC_READ | win32file.GENERIC_WRITE,
                0,
                None,
                win32file.OPEN_EXISTING,
                0,
                None,
            )
            try:
                win32pipe.SetNamedPipeHandleState(
                    handle, win32pipe.PIPE_READMODE_MESSAGE, None, None
                )
                win32file.WriteFile(handle, json.dumps(request).encode("utf-8"))
                _hr, data = win32file.ReadFile(handle, 65536)
                result.update(json.loads(data.decode("utf-8")))
            finally:
                win32file.CloseHandle(handle)
        except Exception as exc:
            result.update(ok=False, error=f"{type(exc).__name__}: {exc}")

    thread = threading.Thread(target=worker, name="ipc-request", daemon=True)
    thread.start()
    thread.join(timeout)
    if thread.is_alive():
        return {"ok": False, "error": f"IPC request timed out after {timeout:.1f}s"}
    return result or {"ok": False, "error": "Empty IPC response"}
