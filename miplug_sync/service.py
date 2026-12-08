from __future__ import annotations

import logging
import os
import queue
import sys
import threading

import win32serviceutil

from . import SERVICE_NAME
from .config import Config
from .controller import RoutedPlugController
from .ipc import IPCServer, dispatch_request
from .logging_setup import configure_logging, event
from .power import (
    PBT_APMRESUMEAUTOMATIC,
    PBT_APMRESUMESUSPEND,
    PBT_APMSUSPEND,
    SuspendResumeMonitor,
    check_service_timeout,
    log_fast_startup_warning,
)
from .runtime import PowerRuntime


class MiPlugService(win32serviceutil.ServiceFramework):
    _svc_name_ = SERVICE_NAME
    _svc_display_name_ = "Mi Plug Sync Service"
    _svc_description_ = "Synchronize PC power state with a Mijia smart plug over the local network."

    def __init__(self, args):
        if os.name != "nt":
            raise RuntimeError("The service can only run on Windows")
        import win32service

        super().__init__(args)
        self.runtime: PowerRuntime | None = None
        self.logger: logging.Logger | None = None
        self.ipc: IPCServer | None = None
        self.monitor: SuspendResumeMonitor | None = None
        self.power_events: queue.Queue[int] = queue.Queue()

    def GetAcceptedControls(self):
        import win32service

        return (
            super().GetAcceptedControls()
            | win32service.SERVICE_ACCEPT_PRESHUTDOWN
            | win32service.SERVICE_ACCEPT_POWEREVENT
        )

    def SvcStop(self):
        if self.runtime:
            self.runtime.request_stop()

    def SvcShutdown(self):
        # Fallback for systems where PRESHUTDOWN was not delivered.
        if self.runtime:
            self.runtime.request_shutdown()

    def SvcOtherEx(self, control, event_type, data):
        import win32service

        if control == win32service.SERVICE_CONTROL_PRESHUTDOWN:
            if self.logger:
                event(self.logger, "preshutdown_received")
            if self.runtime:
                self.runtime.request_shutdown()
            self.ReportServiceStatus(
                win32service.SERVICE_STOP_PENDING,
                waitHint=int(self.runtime.config.shutdown["service_outer_timeout_seconds"] * 1000)
                if self.runtime
                else 4000,
            )
        elif control == win32service.SERVICE_CONTROL_SHUTDOWN:
            if self.logger:
                event(self.logger, "shutdown_control_received")
            if self.runtime:
                self.runtime.request_shutdown()
        elif control == win32service.SERVICE_CONTROL_POWEREVENT:
            self.power_events.put(event_type)

    def _dispatch(self, request):
        runtime = self.runtime
        if runtime is None:
            return {"ok": False, "error": "Service runtime is not ready"}
        command = request.get("command")
        dry_run = request.get("dry_run") is True
        if command == "ping":
            return {"ok": True, "snapshot": runtime.snapshot()}
        if command == "get_config":
            return {"ok": True, "config": runtime.config.public_view()}
        if command == "status":
            result = runtime.manual_status(dry_run=dry_run, force=request.get("force", True) is True)
            return {"ok": result.ok, "result": result.__dict__, "snapshot": runtime.snapshot()}
        if command == "on":
            result = runtime.manual_power(True, dry_run=dry_run)
            return {"ok": result.ok, "result": result.__dict__, "snapshot": runtime.snapshot()}
        if command == "off":
            result = runtime.manual_power(False, dry_run=dry_run)
            return {"ok": result.ok, "result": result.__dict__, "snapshot": runtime.snapshot()}
        if command == "set_bypass":
            enabled = request.get("enabled")
            if not isinstance(enabled, bool):
                return {"ok": False, "error": "enabled must be a boolean"}
            runtime.set_bypass(enabled)
            return {"ok": True, "snapshot": runtime.snapshot()}
        if command == "save_config":
            config = runtime.save_config(request.get("config"))
            return {"ok": True, "config": config, "message": "Configuration saved and reloaded"}
        if command == "update_device":
            token = request.get("token", "")
            if token is None:
                token = ""
            if not isinstance(token, str):
                return {"ok": False, "error": "token must be a string"}
            device = runtime.update_device(
                str(request.get("ip", "")),
                str(request.get("model", "cuco.plug.v3")),
                token,
            )
            return {
                "ok": True,
                "device": {
                    "ip": device["ip"],
                    "model": device["model"],
                    "token_configured": device["token_configured"],
                    "configured": True,
                },
                "config": device["config"],
            }
        if command == "test_connection":
            token = request.get("token", "")
            if token is None:
                token = ""
            if not isinstance(token, str):
                return {"ok": False, "error": "token must be a string"}
            result = runtime.test_connection(
                str(request.get("ip", "")),
                token,
                model=str(request.get("model", "")),
            )
            return {"ok": result.ok, "result": result.__dict__}
        if command == "get_logs":
            logs = runtime.get_logs(str(request.get("level", "ALL")), int(request.get("limit", 500)))
            return {"ok": True, **logs}
        if command == "get_diagnostics":
            return {"ok": True, "text": runtime.get_diagnostics()}
        if command == "set_fast_startup":
            enabled = request.get("enabled")
            if not isinstance(enabled, bool):
                return {"ok": False, "error": "enabled must be a boolean"}
            return {"ok": True, "fast_startup": runtime.change_fast_startup(enabled)}
        if command == "stop_service":
            reason = str(request.get("reason", "gui_exit"))
            event(self.logger, "service_stop_requested", reason=reason)
            timer = threading.Timer(0.5, runtime.request_stop)
            timer.daemon = True
            timer.start()
            return {"ok": True, "message": "Service is stopping"}
        return {"ok": False, "error": f"Unsupported command: {command!r}"}

    def _power_callback(self, context, event_type, setting):
        self.power_events.put(event_type)
        return 0

    def SvcDoRun(self):
        import win32service

        config = Config.load()
        self.logger = configure_logging(config)
        event(self.logger, "service_starting", pid=os.getpid())
        log_fast_startup_warning(config, self.logger)
        check_service_timeout(config, self.logger)
        try:
            controller = RoutedPlugController(config, allow_unconfigured=True)
        except Exception as exc:
            self.logger.critical("SERVICE_CONFIGURATION_ERROR error=%r", exc)
            raise
        self.runtime = PowerRuntime(config, controller, self.logger)
        if not controller.configured:
            event(self.logger, "service_waiting_for_device_config")
        elif controller.local is None:
            self.logger.warning(
                "SHUTDOWN_LOCAL_UNAVAILABLE: cloud-only configuration cannot guarantee shutdown power-off"
            )
        self.ipc = IPCServer(lambda request: dispatch_request(self._dispatch, request), self.logger)
        self.ipc.start()
        self.monitor = SuspendResumeMonitor(self._power_callback)
        if not self.monitor.start():
            self.logger.warning("SUSPEND_RESUME_MONITOR_FAILED: RegisterSuspendResumeNotification failed")
        else:
            event(self.logger, "suspend_resume_monitor_ready")

        self.ReportServiceStatus(win32service.SERVICE_RUNNING)
        event(self.logger, "service_running")
        if controller.configured:
            self.runtime.schedule_startup("service_start")
        try:
            while not self.runtime.stop_event.is_set():
                if self.runtime.shutdown_event.is_set():
                    self.runtime.perform_shutdown()
                    break
                try:
                    power_event = self.power_events.get_nowait()
                except queue.Empty:
                    self.runtime.stop_event.wait(0.2)
                    continue
                if power_event in (PBT_APMRESUMEAUTOMATIC, PBT_APMRESUMESUSPEND):
                    self.runtime.on_resume(str(power_event))
                elif power_event == PBT_APMSUSPEND:
                    self.runtime.on_suspend()
        finally:
            event(self.logger, "service_stopping")
            if self.monitor:
                self.monitor.stop()
            if self.ipc:
                self.ipc.stop()
            for handler in self.logger.handlers:
                try:
                    handler.flush()
                except Exception:
                    pass
            event(self.logger, "service_stopped")


def run_service() -> None:
    import servicemanager

    servicemanager.PrepareToHostSingle(MiPlugService)
    servicemanager.StartServiceCtrlDispatcher()


def _open_manager(access: int):
    import win32service

    manager = win32service.OpenSCManager(None, None, access)
    if not manager:
        raise RuntimeError("Unable to open Windows Service Control Manager")
    return manager


def install_service() -> None:
    import sys
    import win32service
    import winreg

    if not getattr(sys, "frozen", False):
        raise RuntimeError("Service installation is supported from the packaged MiPlugSyncService.exe")
    manager = _open_manager(win32service.SC_MANAGER_CREATE_SERVICE)
    handle = None
    try:
        handle = win32service.CreateService(
            manager,
            SERVICE_NAME,
            "MiPlugSync Service",
            win32service.SERVICE_ALL_ACCESS,
            win32service.SERVICE_WIN32_OWN_PROCESS,
            win32service.SERVICE_AUTO_START,
            win32service.SERVICE_ERROR_NORMAL,
            f'"{sys.executable}"',
            None,
            0,
            None,
            None,
            None,
        )
        if not handle:
            raise RuntimeError("CreateService failed")
        try:
            win32service.ChangeServiceConfig2(
                handle,
                win32service.SERVICE_CONFIG_DESCRIPTION,
                MiPlugService._svc_description_,
            )
        except Exception:
            pass
        with winreg.CreateKey(
            winreg.HKEY_LOCAL_MACHINE,
            rf"SYSTEM\CurrentControlSet\Services\{SERVICE_NAME}",
        ) as key:
            winreg.SetValueEx(key, "PreshutdownTimeout", 0, winreg.REG_DWORD, 4000)
        print(f"Service installed: {SERVICE_NAME}")
    finally:
        if handle:
            win32service.CloseServiceHandle(handle)
        win32service.CloseServiceHandle(manager)


def _stop_service_handle(handle) -> None:
    import time
    import win32service

    status = win32service.QueryServiceStatusEx(handle)
    if status["CurrentState"] == win32service.SERVICE_STOPPED:
        return
    if status["CurrentState"] != win32service.SERVICE_STOP_PENDING:
        win32service.ControlService(handle, win32service.SERVICE_CONTROL_STOP)
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        status = win32service.QueryServiceStatusEx(handle)
        if status["CurrentState"] == win32service.SERVICE_STOPPED:
            return
        time.sleep(0.1)
    raise RuntimeError("Timed out waiting for MiPlugSyncSvc to stop")


def uninstall_service() -> None:
    import win32service

    manager = _open_manager(win32service.SC_MANAGER_CONNECT)
    handle = None
    try:
        try:
            handle = win32service.OpenService(
                manager,
                SERVICE_NAME,
                win32service.SERVICE_ALL_ACCESS,
            )
        except Exception as exc:
            if getattr(exc, "winerror", None) == 1060:
                print("Service is not installed")
                return
            raise
        _stop_service_handle(handle)
        win32service.DeleteService(handle)
        print(f"Service uninstalled: {SERVICE_NAME}")
    finally:
        if handle:
            win32service.CloseServiceHandle(handle)
        win32service.CloseServiceHandle(manager)


def start_service() -> None:
    import win32service

    manager = _open_manager(win32service.SC_MANAGER_CONNECT)
    handle = None
    try:
        handle = win32service.OpenService(
            manager,
            SERVICE_NAME,
            win32service.SERVICE_QUERY_STATUS | win32service.SERVICE_START,
        )
        win32service.StartService(handle, None)
        print(f"Service started: {SERVICE_NAME}")
    finally:
        if handle:
            win32service.CloseServiceHandle(handle)
        win32service.CloseServiceHandle(manager)


def stop_service() -> None:
    import win32service

    manager = _open_manager(win32service.SC_MANAGER_CONNECT)
    handle = None
    try:
        handle = win32service.OpenService(
            manager,
            SERVICE_NAME,
            win32service.SERVICE_ALL_ACCESS,
        )
        _stop_service_handle(handle)
        print(f"Service stopped: {SERVICE_NAME}")
    finally:
        if handle:
            win32service.CloseServiceHandle(handle)
        win32service.CloseServiceHandle(manager)


def status_service() -> int:
    import win32service

    state_names = {
        win32service.SERVICE_STOPPED: "Stopped",
        win32service.SERVICE_START_PENDING: "Start Pending",
        win32service.SERVICE_STOP_PENDING: "Stop Pending",
        win32service.SERVICE_RUNNING: "Running",
        win32service.SERVICE_CONTINUE_PENDING: "Continue Pending",
        win32service.SERVICE_PAUSE_PENDING: "Pause Pending",
        win32service.SERVICE_PAUSED: "Paused",
    }
    manager = _open_manager(win32service.SC_MANAGER_CONNECT)
    handle = None
    try:
        try:
            handle = win32service.OpenService(
                manager,
                SERVICE_NAME,
                win32service.SERVICE_QUERY_STATUS,
            )
        except Exception as exc:
            if getattr(exc, "winerror", None) == 1060:
                print(f"Service is not installed: {SERVICE_NAME}")
                return 1
            raise
        state = win32service.QueryServiceStatusEx(handle)["CurrentState"]
        print(f"{SERVICE_NAME}: {state_names.get(state, state)}")
        return 0 if state == win32service.SERVICE_RUNNING else 1
    finally:
        if handle:
            win32service.CloseServiceHandle(handle)
        win32service.CloseServiceHandle(manager)


def service_entry(argv: list[str]) -> int:
    if not argv:
        run_service()
        return 0
    command = argv[0].lower()
    if command == "status":
        return status_service()
    actions = {
        "install": install_service,
        "uninstall": uninstall_service,
        "start": start_service,
        "stop": stop_service,
    }
    if command not in actions:
        print("Usage: MiPlugSyncService.exe [install|uninstall|start|stop|status]", file=sys.stderr)
        return 2
    actions[command]()
    return 0
