from __future__ import annotations

import copy
from typing import Any

from PySide6.QtCore import QObject, Signal


JsonDict = dict[str, Any]


class GuiState(QObject):
    """Main-thread state shared by the tray, controller, and all pages."""

    snapshot_changed = Signal(object)
    config_changed = Signal(object)
    service_changed = Signal(object)
    logs_changed = Signal(object)
    log_path_changed = Signal(str)
    busy_changed = Signal(str, bool)
    notice = Signal(str, bool)
    quit_ready = Signal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._snapshot: JsonDict = {}
        self._config: JsonDict = {}
        self._service: JsonDict = {"status": "unknown", "running": False, "exists": None}
        self._busy: dict[str, bool] = {}

    @property
    def snapshot(self) -> JsonDict:
        return self._snapshot

    @property
    def config(self) -> JsonDict:
        return self._config

    @property
    def service(self) -> JsonDict:
        return self._service

    def set_snapshot(self, snapshot: dict[str, Any]) -> None:
        if not isinstance(snapshot, dict):
            return
        self._snapshot = copy.deepcopy(snapshot)
        config = snapshot.get("config")
        if isinstance(config, dict):
            self._config = copy.deepcopy(config)
            self.config_changed.emit(self._config)
        self.snapshot_changed.emit(self._snapshot)

    def set_config(self, config: dict[str, Any]) -> None:
        if not isinstance(config, dict):
            return
        self._config = copy.deepcopy(config)
        self.config_changed.emit(self._config)

    def set_service(self, service: dict[str, Any]) -> None:
        self._service = copy.deepcopy(service)
        self.service_changed.emit(self._service)

    def set_logs(self, lines: list[str], path: str = "") -> None:
        self.logs_changed.emit(list(lines))
        if path:
            self.log_path_changed.emit(path)

    def set_busy(self, operation: str, busy: bool) -> None:
        self._busy[operation] = bool(busy)
        self.busy_changed.emit(operation, bool(busy))

    def is_busy(self, operation: str) -> bool:
        return self._busy.get(operation, False)

    @property
    def bypass(self) -> bool:
        return bool(self._snapshot.get("bypass_next_shutdown", False))

    @property
    def power_on(self) -> bool:
        plug = self._snapshot.get("plug")
        return bool(plug.get("state")) if isinstance(plug, dict) else False

    @property
    def service_running(self) -> bool:
        value = self._snapshot.get("service_running")
        return bool(value) if value is not None else bool(self._service.get("running"))

    def optimistic_power(self, enabled: bool) -> bool | None:
        """Set cached power state, returning the previous value for rollback."""
        plug = self._snapshot.get("plug")
        if not isinstance(plug, dict):
            plug = {}
            self._snapshot["plug"] = plug
        previous = plug.get("state")
        plug["state"] = enabled
        self.snapshot_changed.emit(self._snapshot)
        return previous if isinstance(previous, bool) or previous is None else None

    def optimistic_bypass(self, enabled: bool) -> bool:
        previous = self.bypass
        self._snapshot["bypass_next_shutdown"] = enabled
        self.snapshot_changed.emit(self._snapshot)
        return previous
