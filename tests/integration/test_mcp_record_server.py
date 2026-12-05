"""Tests for the deterministic MCP record test server (M2.2 Phase 2).

Tests create_test_record, get_test_record, and get_execution_status tools
against a local subprocess server over STDIO.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import sys
from pathlib import Path

import pytest

SERVER_SCRIPT = Path(__file__).resolve().parents[1] / "mcp_server" / "mcp_record_server_fixture.py"
TMP_DATA_DIR = Path(__file__).resolve().parents[1] / "test_data_tmp"


async def _spawn_server():
    return await asyncio.create_subprocess_exec(
        sys.executable,
        str(SERVER_SCRIPT),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=dict(
            os.environ,
            AGENT_INTEROP_TEST_DIR=str(TMP_DATA_DIR),
        ),
    )


async def _send(proc, obj: dict) -> None:
    assert proc.stdin
    line = (json.dumps(obj) + "\n").encode()
    proc.stdin.write(line)
    await proc.stdin.drain()


async def _recv(proc, timeout: float = 15) -> dict:
    assert proc.stdout
    line = await asyncio.wait_for(proc.stdout.readline(), timeout=timeout)
    if not line:
        raise RuntimeError("MCP server closed stdout unexpectedly")
    return json.loads(line.decode())


async def _request(
    proc,
    method: str,
    params: dict | None = None,
    request_id: int = 1,
) -> dict:
    await _send(
        proc,
        {
            "jsonrpc": "2.0",
            "id": request_id,
            "method": method,
            "params": params or {},
        },
    )
    return await _recv(proc)


def _cleanup_tmp_dir() -> None:
    if TMP_DATA_DIR.exists():
        shutil.rmtree(TMP_DATA_DIR, ignore_errors=True)


def _setup_tmp_dir() -> None:
    _cleanup_tmp_dir()
    TMP_DATA_DIR.mkdir(parents=True, exist_ok=True)


@pytest.mark.asyncio
async def test_mcp_record_server_startup():
    """Server starts and responds to initialize."""
    _setup_tmp_dir()
    proc = await _spawn_server()
    try:
        resp = await _request(
            proc,
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "test", "version": "1.0"},
            },
        )
        assert resp.get("result") is not None
    finally:
        proc.terminate()
        await proc.wait()
        _cleanup_tmp_dir()


@pytest.mark.asyncio
async def test_mcp_record_server_tool_discovery():
    """Server lists create_test_record, get_test_record, get_execution_status."""
    _setup_tmp_dir()
    proc = await _spawn_server()
    try:
        await _request(
            proc,
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "test", "version": "1.0"},
            },
            request_id=1,
        )
        resp = await _request(proc, "tools/list", {}, request_id=2)
        result = resp.get("result") or {}
        tools = result.get("tools") or []
        names = {t.get("name") for t in tools}
        assert {"create_test_record", "get_test_record", "get_execution_status"} <= names
    finally:
        proc.terminate()
        await proc.wait()
        _cleanup_tmp_dir()


@pytest.mark.asyncio
async def test_create_and_get_test_record():
    """Create a record then retrieve it - verifies persistent storage."""
    _setup_tmp_dir()

    exec_id = "exec_test_001"
    rec_id = "rec_test_001"
    payload = {"project": "Agent Interop Lab", "milestone": "M2.2"}

    proc = await _spawn_server()
    try:
        await _request(
            proc,
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "test", "version": "1.0"},
            },
            request_id=1,
        )

        # Create record
        resp = await _request(
            proc,
            "tools/call",
            {
                "name": "create_test_record",
                "arguments": {
                    "execution_id": exec_id,
                    "record_id": rec_id,
                    "payload": payload,
                },
            },
            request_id=2,
        )
        result = resp.get("result") or {}
        content = str(result.get("content") or "")
        assert rec_id in content or "create_test_record" in content

        # Retrieve record
        resp2 = await _request(
            proc,
            "tools/call",
            {"name": "get_test_record", "arguments": {"record_id": rec_id}},
            request_id=3,
        )
        result2 = resp2.get("result") or {}
        content2 = str(result2.get("content") or "")
        assert exec_id in content2
        assert rec_id in content2
        assert "Agent Interop Lab" in content2
    finally:
        proc.terminate()
        await proc.wait()
        _cleanup_tmp_dir()


@pytest.mark.asyncio
async def test_get_test_record_missing():
    """Retrieving a non-existent record returns null/not found."""
    _setup_tmp_dir()

    proc = await _spawn_server()
    try:
        await _request(
            proc,
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "test", "version": "1.0"},
            },
            request_id=1,
        )

        resp = await _request(
            proc,
            "tools/call",
            {"name": "get_test_record", "arguments": {"record_id": "does_not_exist"}},
            request_id=2,
        )
        result = resp.get("result") or {}
        content = str(result.get("content") or "")
        # Should indicate not found (null or empty)
        assert "None" in content or "null" in content.lower() or len(content) == 0
    finally:
        proc.terminate()
        await proc.wait()
        _cleanup_tmp_dir()


@pytest.mark.asyncio
async def test_duplicate_record_id_handled_safely():
    """Creating a record with the same ID overwrites safely (no crash)."""
    _setup_tmp_dir()

    exec_id = "exec_dup_001"
    rec_id = "rec_dup_001"

    proc = await _spawn_server()
    try:
        await _request(
            proc,
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "test", "version": "1.0"},
            },
            request_id=1,
        )

        # Create first record
        await _request(
            proc,
            "tools/call",
            {
                "name": "create_test_record",
                "arguments": {
                    "execution_id": exec_id,
                    "record_id": rec_id,
                    "payload": {"version": 1},
                },
            },
            request_id=2,
        )

        # Create second record with same ID - should not crash
        resp = await _request(
            proc,
            "tools/call",
            {
                "name": "create_test_record",
                "arguments": {
                    "execution_id": exec_id,
                    "record_id": rec_id,
                    "payload": {"version": 2},
                },
            },
            request_id=3,
        )
        result = resp.get("result") or {}
        # No error should be returned
        assert result.get("isError") is not True

        # Retrieve - should have the second version
        resp2 = await _request(
            proc,
            "tools/call",
            {"name": "get_test_record", "arguments": {"record_id": rec_id}},
            request_id=4,
        )
        result2 = resp2.get("result") or {}
        content2 = str(result2.get("content") or "")
        assert "version" in content2
    finally:
        proc.terminate()
        await proc.wait()
        _cleanup_tmp_dir()


@pytest.mark.asyncio
async def test_get_execution_status():
    """get_execution_status returns evidence for an execution ID."""
    _setup_tmp_dir()

    exec_id = "exec_status_001"
    rec_id = "rec_status_001"

    proc = await _spawn_server()
    try:
        await _request(
            proc,
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "test", "version": "1.0"},
            },
            request_id=1,
        )

        await _request(
            proc,
            "tools/call",
            {
                "name": "create_test_record",
                "arguments": {
                    "execution_id": exec_id,
                    "record_id": rec_id,
                    "payload": {"project": "Agent Interop Lab"},
                },
            },
            request_id=2,
        )

        resp = await _request(
            proc,
            "tools/call",
            {"name": "get_execution_status", "arguments": {"execution_id": exec_id}},
            request_id=3,
        )
        result = resp.get("result") or {}
        content = str(result.get("content") or "")
        assert exec_id in content
    finally:
        proc.terminate()
        await proc.wait()
        _cleanup_tmp_dir()
