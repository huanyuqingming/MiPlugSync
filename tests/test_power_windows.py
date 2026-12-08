from __future__ import annotations

import os
import time

import pytest


@pytest.mark.skipif(os.name != "nt", reason="Windows power notification integration test")
def test_suspend_resume_monitor_registers_and_receives_resume():
    from miplug_sync.power import PBT_APMRESUMEAUTOMATIC, SuspendResumeMonitor

    received = []
    monitor = SuspendResumeMonitor(lambda context, event_type, setting: received.append(event_type))
    try:
        assert monitor.start() is True
        monitor.win32gui.PostMessage(monitor._hwnd, 0x218, PBT_APMRESUMEAUTOMATIC, 0)
        deadline = time.monotonic() + 1.0
        while not received and time.monotonic() < deadline:
            time.sleep(0.01)
        assert received == [PBT_APMRESUMEAUTOMATIC]
    finally:
        monitor.stop()
