"""Stdio JSON-RPC round-trip protocol test for `backend/mcp_server.py`."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path


def _send_rpc(proc: subprocess.Popen, payload: dict) -> None:
    line = json.dumps(payload) + "\n"
    assert proc.stdin is not None
    proc.stdin.write(line)
    proc.stdin.flush()


def _read_rpc(proc: subprocess.Popen) -> dict:
    assert proc.stdout is not None
    while True:
        line = proc.stdout.readline()
        if not line:
            stderr_out = proc.stderr.read() if proc.stderr else ""
            raise RuntimeError(f"MCP server exited prematurely. STDERR: {stderr_out}")
        line = line.strip()
        if line.startswith("{"):
            return json.loads(line)


def test_mcp_server_stdio_handshake_and_tools(tmp_path: Path):
    root = Path(__file__).resolve().parent.parent
    env = os.environ.copy()
    env["PYTHONPATH"] = str(root)
    env["GANYAN_DATA_DIR"] = str(tmp_path / "data")
    env["GANYAN_DB_PATH"] = str(tmp_path / "data" / "mcp_test.sqlite")

    proc = subprocess.Popen(
        [sys.executable, str(root / "backend" / "mcp_server.py")],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        env=env,
    )
    try:
        # 1. Initialize handshake
        _send_rpc(
            proc,
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "pytest-client", "version": "1.0"},
                },
            },
        )
        init_resp = _read_rpc(proc)
        assert init_resp.get("id") == 1
        assert "result" in init_resp

        # 2. Initialized notification
        _send_rpc(proc, {"jsonrpc": "2.0", "method": "notifications/initialized"})

        # 3. tools/list
        _send_rpc(proc, {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        tools_resp = _read_rpc(proc)
        tool_names = {t["name"] for t in tools_resp["result"]["tools"]}
        expected = {
            "fetch_daily_program",
            "fetch_race_results",
            "run_race_predictions",
            "generate_optimal_coupons",
            "evaluate_post_mortem",
            "audit_historical_coupons",
            "query_historical_stats",
        }
        assert expected.issubset(tool_names)

        # 4. tools/call on query_historical_stats
        _send_rpc(
            proc,
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "query_historical_stats", "arguments": {"group_by": "track"}},
            },
        )
        call_resp = _read_rpc(proc)
        assert call_resp.get("id") == 3
        content_txt = call_resp["result"]["content"][0]["text"]
        parsed = json.loads(content_txt)
        assert parsed["status"] == "ok"

        # 5. tools/call on audit_historical_coupons
        _send_rpc(
            proc,
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {"name": "audit_historical_coupons", "arguments": {"write_markdown": False}},
            },
        )
        audit_resp = _read_rpc(proc)
        assert audit_resp.get("id") == 4
        audit_parsed = json.loads(audit_resp["result"]["content"][0]["text"])
        assert audit_parsed["status"] == "ok"
        assert "tier_summary" in audit_parsed
        assert "dominance_violations" in audit_parsed
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
