"""Seedance MCP retries only on connection drop and does not inbox-wait."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from pipeline.higgsfield import (
    McpUnavailable,
    _invoke_mcp,
    _submit_seedance_draft,
    is_mcp_connection_drop,
)


def test_connection_drop_detected_but_job_fail_is_not() -> None:
    assert is_mcp_connection_drop(httpx.ConnectError("connection reset"))
    assert is_mcp_connection_drop(ConnectionError("10054"))
    assert not is_mcp_connection_drop(
        McpUnavailable("MCP-Job abc failed: prompt")
    )


def test_submit_retries_after_connection_drop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = tmp_path / "run"
    (run / "raw").mkdir(parents=True)
    (run / "meta").mkdir()
    payload = {"save_as": str(run / "raw" / "loop.mp4")}
    calls = {"n": 0}

    class FakeClient:
        def call_tool(self, name, args, timeout=180.0):
            calls["n"] += 1
            if calls["n"] == 1:
                raise httpx.ConnectError("connection reset")
            return {"content": [{"type": "text", "text": "job 11111111-1111-1111-1111-111111111111"}]}

    fake = FakeClient()
    monkeypatch.setattr("pipeline.higgsfield._mcp_client", lambda: fake)
    job_id = _submit_seedance_draft(fake, {"params": {}}, payload)  # type: ignore[arg-type]
    assert job_id == "11111111-1111-1111-1111-111111111111"
    assert calls["n"] == 2
    saved = (run / "meta" / "seedance_draft_request_id.txt").read_text(encoding="utf-8").strip()
    assert saved == job_id


def test_loop_drop_without_job_id_does_not_inbox_wait(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = tmp_path / "run"
    (run / "raw").mkdir(parents=True)
    (run / "meta").mkdir()
    out = run / "raw" / "loop.mp4"
    polls = {"n": 0}

    def boom(kind, payload):
        raise httpx.ConnectError("server disconnected")

    def no_poll(*_a, **_k):
        polls["n"] += 1
        raise AssertionError("inbox poll must not run")

    monkeypatch.setattr("pipeline.higgsfield._MCP_EXECUTOR", boom)
    monkeypatch.setattr("pipeline.higgsfield._ensure_default_mcp_executor", lambda: None)
    monkeypatch.setattr("pipeline.higgsfield._poll_mcp_inbox", no_poll)

    with pytest.raises(McpUnavailable, match="nicht registriert"):
        _invoke_mcp(
            "loop",
            {"save_as": str(out)},
            run,
            out,
            allow_inbox_claim=False,
        )
    assert polls["n"] == 0
