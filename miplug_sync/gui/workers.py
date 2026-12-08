from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal


@dataclass
class JobContext:
    kind: str
    operation: str = ""
    data: dict[str, Any] = field(default_factory=dict)


class JobSignals(QObject):
    finished = Signal(object, object, object)


class IpcJob(QRunnable):
    """Run one named-pipe request outside the GUI thread."""

    def __init__(self, command: str, request: dict[str, Any], context: JobContext, timeout: float = 6.0) -> None:
        super().__init__()
        self.command = command
        self.request = {"command": command, **request}
        self.context = context
        self.timeout = timeout
        self.signals = JobSignals()

    def run(self) -> None:
        try:
            # Import lazily so offscreen smoke tests can instantiate every widget
            # even when the Windows runtime dependencies are unavailable.
            from miplug_sync.ipc import ipc_call

            response = ipc_call(self.request, timeout=self.timeout)
        except Exception as exc:  # A broken pipe must never kill a worker.
            response = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        if not isinstance(response, dict):
            response = {"ok": False, "error": "Invalid IPC response"}
        self.signals.finished.emit(self.context, self.command, response)


class CallableJob(QRunnable):
    """Run a service helper and return a result or a serializable error."""

    def __init__(self, context: JobContext, callback: Callable[[], Any]) -> None:
        super().__init__()
        self.context = context
        self.callback = callback
        self.signals = JobSignals()

    def run(self) -> None:
        try:
            result = self.callback()
        except Exception as exc:
            result = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        self.signals.finished.emit(self.context, "service", result)


class WorkerManager(QObject):
    """Owns the shared thread pool and tracks submitted runnables."""

    def __init__(self, parent: QObject | None = None, max_threads: int = 4) -> None:
        super().__init__(parent)
        self.pool = QThreadPool.globalInstance()
        self.pool.setMaxThreadCount(max(2, max_threads))
        self._jobs: set[QRunnable] = set()

    def submit(self, job: QRunnable) -> None:
        self._jobs.add(job)
        self.pool.start(job)

    def finish(self, job: QRunnable) -> None:
        self._jobs.discard(job)
        job.signals.deleteLater()  # type: ignore[attr-defined]
