from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timedelta, timezone
from xml.etree import ElementTree

from .logging_setup import event


RESTART = "restart_confirmed"
SHUTDOWN = "shutdown_confirmed"
UNKNOWN = "unknown"

_RESTART_WORDS = ("restart", "reboot", "重新启动", "重新啓動", "重启", "重啓")
_SHUTDOWN_WORDS = ("power off", "poweroff", "shutdown", "关机", "關機", "关闭", "關閉")


def classify_shutdown_text(text: str) -> str:
    normalized = text.casefold()
    if any(word in normalized for word in _RESTART_WORDS):
        return RESTART
    if any(word in normalized for word in _SHUTDOWN_WORDS):
        return SHUTDOWN
    return UNKNOWN


def parse_event_1074_xml(xml: str) -> str:
    try:
        root = ElementTree.fromstring(xml)
    except ElementTree.ParseError:
        return UNKNOWN
    candidates: list[str] = []
    for node in root.iter():
        if node.tag.rsplit("}", 1)[-1] != "Data":
            continue
        name = node.attrib.get("Name", "")
        if name in {"param5", "ShutdownType", "shutdown_type"}:
            candidates.insert(0, node.text or "")
        elif name in {"param3", "Type", "type"}:
            candidates.insert(0, node.text or "")
        elif name in {"param2", "Reason", "reason"}:
            candidates.append(node.text or "")
    for value in candidates:
        result = classify_shutdown_text(value)
        if result != UNKNOWN:
            return result
    return UNKNOWN


def _event_time(root: ElementTree.Element) -> datetime | None:
    for node in root.iter():
        if node.tag.rsplit("}", 1)[-1] == "SystemTime" and node.attrib.get("SystemTime"):
            raw = node.attrib["SystemTime"]
            try:
                return datetime.fromisoformat(raw.replace("Z", "+00:00"))
            except ValueError:
                return None
    return None


def query_recent_1074(lookback_seconds: float) -> str:
    import win32evtlog

    query = "*[System[(EventID=1074)]]"
    handle = win32evtlog.EvtQuery("System", win32evtlog.EvtQueryReverseDirection, query)
    if not handle:
        return UNKNOWN
    events = win32evtlog.EvtNext(handle, 1)
    if not events:
        return UNKNOWN
    xml = win32evtlog.EvtRender(events[0], win32evtlog.EvtRenderEventXml)
    root = ElementTree.fromstring(xml)
    timestamp = _event_time(root)
    if timestamp is not None:
        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=timezone.utc)
        age = datetime.now(timezone.utc) - timestamp.astimezone(timezone.utc)
        if age > timedelta(seconds=lookback_seconds) or age < timedelta(seconds=-5):
            return UNKNOWN
    return parse_event_1074_xml(xml)


def classify_restart(
    logger: logging.Logger,
    *,
    query_budget_seconds: float = 0.2,
    lookback_seconds: float = 10.0,
) -> tuple[str, str]:
    """Return (classification, detail), never exceeding the query budget."""
    started = time.monotonic()
    result: dict[str, str] = {"kind": UNKNOWN, "detail": "not_queried"}

    def worker() -> None:
        try:
            kind = query_recent_1074(lookback_seconds)
            result.update(kind=kind, detail="event_1074")
        except Exception as exc:
            result.update(kind=UNKNOWN, detail=f"event_query_failed:{type(exc).__name__}")

    thread = threading.Thread(target=worker, name="restart-1074", daemon=True)
    thread.start()
    thread.join(max(0.0, query_budget_seconds))
    timed_out = thread.is_alive()
    kind = result["kind"]
    detail = result["detail"]
    elapsed = time.monotonic() - started
    if timed_out:
        kind, detail = UNKNOWN, "event_query_timeout"
    event(
        logger,
        "restart_classification",
        result=kind,
        detail=detail,
        elapsed_seconds=round(elapsed, 3),
        budget_seconds=query_budget_seconds,
    )
    return kind, detail
