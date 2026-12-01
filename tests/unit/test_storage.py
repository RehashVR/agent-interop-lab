"""Tests for local JSON result storage."""

from __future__ import annotations

import time

import pytest

from agent_interop_lab.core.exceptions import StorageError
from agent_interop_lab.core.results import RunResult
from agent_interop_lab.storage.local import LocalStorage


def test_save_load_roundtrip(tmp_path):
    storage = LocalStorage(tmp_path / "runs")
    result = RunResult(
        workflow_id="wf",
        workflow_name="Wf",
        adapter="mock",
        interop_version="0.1.0",
        python_version="3.12.0",
        timeout_seconds=10,
    )
    path = storage.save(result)
    assert path.is_file()
    loaded = storage.load(result.run_id)
    assert loaded.run_id == result.run_id
    assert loaded.workflow_id == "wf"
    assert loaded.adapter == "mock"


def test_list_newest_first(tmp_path):
    storage = LocalStorage(tmp_path / "runs")
    a = storage.save(
        RunResult(
            workflow_id="a",
            workflow_name="A",
            adapter="mock",
            interop_version="0.1.0",
            python_version="3.12.0",
            timeout_seconds=1,
        )
    )
    time.sleep(0.05)
    b = storage.save(
        RunResult(
            workflow_id="b",
            workflow_name="B",
            adapter="mock",
            interop_version="0.1.0",
            python_version="3.12.0",
            timeout_seconds=1,
        )
    )
    files = storage.list()
    assert files[0].stem == b.stem
    assert files[1].stem == a.stem


def test_latest_and_missing(tmp_path):
    storage = LocalStorage(tmp_path / "runs")
    assert storage.latest() is None
    result = storage.save(
        RunResult(
            workflow_id="a",
            workflow_name="A",
            adapter="mock",
            interop_version="0.1.0",
            python_version="3.12.0",
            timeout_seconds=1,
        )
    )
    assert storage.latest().stem == result.stem


def test_load_missing_raises(tmp_path):
    storage = LocalStorage(tmp_path / "runs")
    with pytest.raises(StorageError):
        storage.load("no-such-run")
