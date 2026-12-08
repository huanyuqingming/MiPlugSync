from __future__ import annotations

from miplug_sync import cli


def test_cli_dry_run_is_sent_to_service(monkeypatch, tmp_path, capsys):
    captured = {}

    def fake_call(request, timeout=6.0):
        captured.update(request)
        return {"ok": True, "result": {"channel": "dry_run"}}

    monkeypatch.setattr(cli, "ipc_call", fake_call)
    result = cli.main(["off", "--dry-run", "--data-dir", str(tmp_path)])
    assert result == 0
    assert captured == {"command": "off", "dry_run": True}
    assert "dry_run" in capsys.readouterr().out
