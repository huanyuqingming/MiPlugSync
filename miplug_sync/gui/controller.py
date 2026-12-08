from __future__ import annotations

from typing import Any

from PySide6.QtCore import QObject, QTimer, Signal

from .gui_service import launch_elevated_service_control, query_service_status
from .state import GuiState
from .theme import humanize_result
from .workers import CallableJob, IpcJob, JobContext, WorkerManager


class GuiController(QObject):
    """Coalesces work and applies all asynchronous results to shared state."""

    stop_failed = Signal(str)

    def __init__(self, state: GuiState, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.state = state
        self.workers = WorkerManager(self)
        self._signal_jobs: dict[Any, IpcJob | CallableJob] = {}
        self.refresh_timer = QTimer(self)
        self.refresh_timer.setInterval(15_000)
        self.refresh_timer.timeout.connect(self._periodic_refresh)
        self._control_polls_left = 0
        self._initialized = False
        self._stop_polls_left = 0
        self._stop_waiting = False
        self._shutting_down = False
        self._quit_emitted = False
        self._stop_timeout_timer = QTimer(self)
        self._stop_timeout_timer.setSingleShot(True)
        self._stop_timeout_timer.setInterval(12_000)
        self._stop_timeout_timer.timeout.connect(self._on_stop_timeout)
        self._diagnostics_text = ""

    def start(self) -> None:
        self.refresh_service()

    def _periodic_refresh(self) -> None:
        if self._shutting_down:
            return
        if self.state.service.get("running") or self.state.snapshot.get("service_running"):
            self.refresh()
        else:
            self.refresh_service()

    def shutdown(self) -> None:
        self._shutting_down = True
        self._stop_timeout_timer.stop()
        self.refresh_timer.stop()

    def _submit(self, job: IpcJob | CallableJob, busy_operation: str) -> None:
        self.state.set_busy(busy_operation, True)
        self._signal_jobs[job.signals] = job
        job.signals.finished.connect(self._on_finished)
        self.workers.submit(job)

    def _ipc(self, command: str, request: dict[str, Any] | None = None, *,
             kind: str, operation: str = "", data: dict[str, Any] | None = None) -> None:
        self._submit(
            IpcJob(command, request or {}, JobContext(kind, operation, data or {})),
            operation or kind,
        )

    def _service_call(self, callback: Any, *, kind: str, operation: str = "",
                      data: dict[str, Any] | None = None) -> None:
        self._submit(
            CallableJob(JobContext(kind, operation, data or {}), callback),
            operation or kind,
        )

    def refresh(self, *, force: bool = False, force_status: bool | None = None) -> None:
        if self._shutting_down:
            return
        if self.state.is_busy("refresh"):
            return
        service_status = str(self.state.service.get("status", ""))
        if force and service_status in {"stopped", "not_installed"}:
            self.state.notice.emit("后台服务已停止，请先在状态总览中启动服务", False)
            return
        plug = self.state.snapshot.get("plug")
        if force and isinstance(plug, dict) and plug.get("configured") is False:
            self.state.notice.emit("设备尚未配置，请先前往「策略与设置」填写 IP 与 Token", False)
            return
        if force:
            self._ipc("status", {"force": True}, kind="refresh", operation="refresh",
                      data={"manual": True})
        else:
            self._ipc("ping", kind="refresh", operation="refresh", data={"manual": False})

    def load_config(self) -> None:
        if self.state.is_busy("config_load"):
            return
        self._ipc("get_config", kind="config_load", operation="config_load")

    def refresh_service(self) -> None:
        if self.state.is_busy("service_query"):
            return
        self._service_call(query_service_status, kind="service_query", operation="service_query")

    def set_power(self, enabled: bool) -> None:
        if self.state.is_busy("power"):
            return
        previous = self.state.optimistic_power(enabled)
        self._ipc(
            "on" if enabled else "off",
            kind="power",
            operation="power",
            data={"previous": previous},
        )

    def set_bypass(self, enabled: bool) -> None:
        if self.state.is_busy("bypass"):
            return
        previous = self.state.optimistic_bypass(enabled)
        self._ipc(
            "set_bypass", {"enabled": enabled}, kind="bypass", operation="bypass",
            data={"previous": previous},
        )

    def save_config(self, patch: dict[str, Any]) -> None:
        if self.state.is_busy("config_save"):
            return
        self._ipc("save_config", {"config": patch}, kind="config_save", operation="config_save")

    def update_device(self, ip: str, model: str, token: str = "") -> None:
        if self.state.is_busy("device_update"):
            return
        request: dict[str, Any] = {"ip": ip, "model": model}
        if token:
            request["token"] = token
        self._ipc("update_device", request, kind="device_update", operation="device_update")

    def test_connection(self, ip: str = "", token: str = "", model: str = "") -> None:
        if self.state.is_busy("connection_test"):
            return
        request: dict[str, Any] = {}
        if ip:
            request["ip"] = ip
        if token:
            request["token"] = token
        if model:
            request["model"] = model
        self._ipc("test_connection", request, kind="connection_test", operation="connection_test")

    def set_fast_startup(self, enabled: bool) -> None:
        if self.state.is_busy("fast_startup"):
            return
        self._ipc(
            "set_fast_startup", {"enabled": enabled}, kind="fast_startup",
            operation="fast_startup", data={"enabled": enabled},
        )

    def load_logs(self, level: str = "ALL", limit: int = 1000) -> None:
        if self.state.is_busy("logs"):
            return
        self._ipc("get_logs", {"level": level, "limit": limit}, kind="logs", operation="logs")

    def copy_diagnostics(self) -> None:
        if self.state.is_busy("diagnostics"):
            return
        self._ipc("get_diagnostics", kind="diagnostics", operation="diagnostics")

    def control_service(self, action: str) -> None:
        if self.state.is_busy("service_control"):
            return
        if action not in {"Start", "Restart"}:
            return
        self._service_call(
            lambda: launch_elevated_service_control(action),
            kind="service_control", operation="service_control", data={"action": action},
        )

    def stop_service(self) -> None:
        if self._shutting_down:
            return
        self._shutting_down = True
        self.refresh_timer.stop()
        self._stop_timeout_timer.start()
        self.state.set_busy("stop", True)
        job = IpcJob("stop_service", {"reason": "User requested exit from GUI"}, JobContext("stop", "stop"))
        self._signal_jobs[job.signals] = job
        job.signals.finished.connect(self._on_finished)
        self.workers.submit(job)

    def stop_service_elevated(self) -> None:
        if self.state.is_busy("service_control"):
            return
        self._shutting_down = True
        self.refresh_timer.stop()
        self._stop_timeout_timer.start()
        self._service_call(
            lambda: launch_elevated_service_control("Stop"),
            kind="service_stop_control",
            operation="service_control",
        )

    def _on_stop_timeout(self) -> None:
        if not self._shutting_down or self._quit_emitted:
            return
        self._shutting_down = False
        self._stop_waiting = False
        self.state.set_busy("stop", False)
        self.state.set_busy("stop_check", False)
        self.stop_failed.emit("停止服务超时。请重试，或使用管理员权限停止服务。")

    def retry_stop(self) -> None:
        self._shutting_down = False
        self._stop_waiting = False
        self._stop_polls_left = 0
        self._stop_timeout_timer.stop()
        self.stop_service()

    def cancel_stop(self) -> None:
        self._shutting_down = False
        self._stop_waiting = False
        self._stop_polls_left = 0
        self._stop_timeout_timer.stop()
        self.state.set_busy("stop", False)
        self.refresh_timer.start()

    def _on_finished(self, context: JobContext, command: str, response: Any) -> None:
        # Every worker signal is queued to this main-thread QObject.
        job = self._signal_jobs.pop(self.sender(), None)
        if job is not None:
            self.workers.finish(job)
        self.state.set_busy(context.operation or context.kind, False)
        if context.kind == "service_query":
            self._apply_service(response)
            return
        if context.kind == "stop_check":
            self._apply_stop_check(response)
            return
        if not isinstance(response, dict):
            self.state.notice.emit("服务返回了无效响应", False)
            return
        snapshot = response.get("snapshot")
        if isinstance(snapshot, dict):
            self.state.set_snapshot(snapshot)
        config = response.get("config")
        if isinstance(config, dict):
            self.state.set_config(config)
        if context.kind == "stop":
            self._finish_stop(response)
            return
        self._apply_result(context, command, response)

    def _apply_service(self, result: Any) -> None:
        if hasattr(result, "as_dict"):
            result = result.as_dict()
        if not isinstance(result, dict):
            self.state.set_service({"status": "unknown", "running": False, "exists": None,
                                    "message": "无效的服务状态响应"})
            return
        was_running = bool(self.state.service.get("running"))
        self.state.set_service(result)
        running = bool(result.get("running"))
        if not self._initialized:
            self._initialized = True
            if running:
                self.refresh()
                self.load_config()
            self.refresh_timer.start()
        elif running and not was_running:
            self.refresh(force=True)
            self.load_config()

    def _apply_result(self, context: JobContext, command: str, response: dict[str, Any]) -> None:
        ok = response.get("ok") is True
        nested = response.get("result")
        result_ok = nested.get("ok", True) is not False if isinstance(nested, dict) else True
        success = ok and result_ok
        kind = context.kind
        if kind == "refresh":
            if ok:
                if not self.state.snapshot:
                    self.state.snapshot_changed.emit({})
            else:
                service_reachable = isinstance(response.get("snapshot"), dict)
                was_running = bool(self.state.snapshot.get("service_running"))
                if not service_reachable:
                    snapshot = dict(self.state.snapshot)
                    snapshot["service_running"] = False
                    self.state.set_snapshot(snapshot)
                service_status = str(self.state.service.get("status", ""))
                if service_status in {"stopped", "not_installed"}:
                    if context.data.get("manual"):
                        self.state.notice.emit("后台服务已停止，请先启动服务", False)
                    return
                nested_message = nested.get("message") if isinstance(nested, dict) else ""
                raw_message = str(nested_message or response.get("error") or "无法连接服务")
                message = humanize_result(raw_message)
                if context.data.get("manual") or was_running:
                    # Repeated background outages stay quiet; the cards still
                    # show the disconnected state and manual refresh reports it.
                    self.state.notice.emit(message, False)
            return
        if kind in {"power", "bypass"}:
            if success:
                self.state.notice.emit(
                    ("插座已通电" if self.state.power_on else "插座已断电")
                    if kind == "power" else
                    ("本次关机将保持通电" if self.state.bypass else "本次关机保持通电已取消"),
                    True,
                )
            else:
                previous = context.data.get("previous")
                if kind == "power":
                    snapshot = dict(self.state.snapshot)
                    plug = dict(snapshot.get("plug") or {})
                    plug["state"] = previous
                    snapshot["plug"] = plug
                    self.state.set_snapshot(snapshot)
                else:
                    self.state.optimistic_bypass(bool(previous))
                self.state.notice.emit(str(response.get("error") or (nested or {}).get("message") or "操作失败"), False)
            return
        if kind == "config_load":
            if not ok:
                self.state.notice.emit(str(response.get("error", "无法读取配置")), False)
            return
        if kind == "config_save":
            if not ok or not self.state.is_busy("device_update"):
                self.state.notice.emit(
                    "配置已保存并生效" if ok else str(response.get("error") or "配置保存失败"),
                    ok,
                )
            return
        if kind == "device_update":
            if ok:
                device = response.get("device")
                if isinstance(device, dict):
                    snapshot = dict(self.state.snapshot)
                    plug = dict(snapshot.get("plug") or {})
                    plug.update({key: value for key, value in device.items() if key != "token"})
                    snapshot["plug"] = plug
                    self.state.set_snapshot(snapshot)
                self.state.notice.emit("设备信息已保存", True)
                QTimer.singleShot(100, lambda: self.refresh(force=True))
            else:
                raw_error = str(response.get("error", "设备信息保存失败"))
                self.state.notice.emit(humanize_result(raw_error), False)
            return
        if kind == "connection_test":
            raw_message = str((nested or {}).get("message") or response.get("error") or "")
            message = humanize_result(raw_message) if raw_message else ("连接成功" if success else "连接失败")
            self.state.notice.emit(message, success)
            return
        if kind == "logs":
            if ok:
                lines = response.get("lines")
                self.state.set_logs(lines if isinstance(lines, list) else [], str(response.get("path", "")))
            else:
                self.state.notice.emit(str(response.get("error", "无法读取日志")), False)
            return
        if kind == "diagnostics":
            if ok:
                from PySide6.QtWidgets import QApplication

                self._diagnostics_text = str(response.get("text", ""))
                QApplication.clipboard().setText(self._diagnostics_text)
                self.state.notice.emit("诊断信息已复制到剪贴板", True)
            else:
                self.state.notice.emit(str(response.get("error", "无法获取诊断信息")), False)
            return
        if kind == "fast_startup":
            fast = response.get("fast_startup")
            if ok and isinstance(fast, dict):
                enabled = bool(fast.get("enabled"))
                snapshot = dict(self.state.snapshot)
                snapshot["fast_startup"] = {"enabled": enabled, "warning": enabled}
                self.state.set_snapshot(snapshot)
                self.state.notice.emit(
                    f"快速启动已{'启用' if enabled else '禁用'}，重启 Windows 后生效",
                    True,
                )
                QTimer.singleShot(300, lambda: self.refresh(force=True))
            else:
                # Re-emit the previous snapshot so the switch rolls back to
                # the authoritative value instead of staying optimistically on.
                self.state.set_snapshot(dict(self.state.snapshot))
                self.state.notice.emit(str(response.get("error", "快速启动设置失败")), False)
            return
        if kind == "service_stop_control":
            if ok:
                self.state.notice.emit("已请求管理员权限，正在停止服务", True)
                self._stop_waiting = True
                self._stop_polls_left = 20
                QTimer.singleShot(1000, self._poll_stop)
            else:
                self._shutting_down = False
                self._stop_timeout_timer.stop()
                self.state.notice.emit(str(response.get("error", "无法请求管理员授权")), False)
            return
        if kind == "service_control":
            if ok:
                self.state.notice.emit(str(response.get("message", "已提交服务操作")), True)
                self._control_polls_left = 20
                QTimer.singleShot(1200, self._poll_after_control)
            else:
                self.state.notice.emit(str(response.get("error", "无法请求管理员授权")), False)
            return
        self.state.notice.emit(str(response.get("error") or response.get("message") or "操作完成"), ok)

    def _poll_after_control(self) -> None:
        if self._control_polls_left <= 0 or self._shutting_down:
            return
        self._control_polls_left -= 1
        self.refresh_service()
        QTimer.singleShot(1500, self._poll_after_control)

    def _emit_quit_once(self) -> None:
        if self._quit_emitted:
            return
        self._quit_emitted = True
        self._stop_timeout_timer.stop()
        self.state.quit_ready.emit()

    def _finish_stop(self, response: dict[str, Any]) -> None:
        if response.get("ok") is True:
            # The service stops itself independently after acknowledging the
            # IPC request. The GUI does not need to wait for SCM polling.
            self._emit_quit_once()
            return
        self._stop_waiting = False
        self._service_call(
            query_service_status, kind="stop_check", operation="stop_check",
            data={"original_error": str(response.get("error", "停止服务失败"))},
        )

    def _poll_stop(self) -> None:
        if self._stop_polls_left <= 0:
            self._stop_waiting = False
            self._shutting_down = False
            self.state.set_busy("stop", False)
            self.stop_failed.emit("服务停止等待超时，请重试。")
            return
        self._stop_polls_left -= 1
        self._service_call(query_service_status, kind="stop_check", operation="stop_check")

    def _apply_stop_check(self, result: Any) -> None:
        info = result.as_dict() if hasattr(result, "as_dict") else result
        running = bool(info.get("running")) if isinstance(info, dict) else False
        status = str(info.get("status", "")) if isinstance(info, dict) else ""
        if running or status in {"start_pending", "stop_pending"}:
            self.state.set_service(info if isinstance(info, dict) else {})
            if self._stop_waiting and self._stop_polls_left > 0:
                QTimer.singleShot(500, self._poll_stop)
                return
            message = "服务仍在运行，请重试停止服务。"
            if status == "stop_pending":
                message = "服务正在停止，请稍后重试。"
            self.stop_failed.emit(message)
        else:
            self._stop_waiting = False
            # Already stopped, not installed, or SCM is unreachable: there is
            # nothing left for this process to manage.
            self._emit_quit_once()
