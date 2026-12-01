"""Tests for assertion evaluation."""

from __future__ import annotations

from agent_interop_lab.core.assertions import evaluate


def test_output_contains_pass_and_fail():
    assert evaluate("output_contains", "foo", "foo bar").passed is True
    assert evaluate("output_contains", "zzz", "foo bar").passed is False


def test_output_regex_pass_and_fail():
    assert evaluate("output_regex", r"\d+", "abc 123 def").passed is True
    assert evaluate("output_regex", r"ZZZ", "abc 123").passed is False


def test_output_regex_invalid():
    res = evaluate("output_regex", "[", "anything")
    assert res.passed is False
    assert "invalid regex" in res.detail


def test_file_exists(tmp_path):
    (tmp_path / "present.txt").write_text("x", encoding="utf-8")
    assert evaluate("file_exists", "present.txt", "", workdir=str(tmp_path)).passed is True
    assert evaluate("file_exists", "absent.txt", "", workdir=str(tmp_path)).passed is False


def test_file_contains(tmp_path):
    (tmp_path / "world").write_text("world is here", encoding="utf-8")
    assert evaluate("file_contains", "world", "", workdir=str(tmp_path)).passed is True
    # value names a file that does not exist
    assert evaluate("file_contains", "nope", "", workdir=str(tmp_path)).passed is False


def test_json_value_equals_pass_and_fail():
    assert evaluate("json_value_equals", {"status": "ok"}, '{"status": "ok"}').passed is True
    assert evaluate("json_value_equals", {"status": "bad"}, '{"status": "ok"}').passed is False


def test_json_value_equals_invalid_json():
    res = evaluate("json_value_equals", {"a": 1}, "not json")
    assert res.passed is False
    assert "not valid JSON" in res.detail


def test_unknown_assertion_type():
    res = evaluate("not_a_type", "x", "y")
    assert res.passed is False
    assert "unknown assertion type" in res.detail


def test_file_exists_blocks_path_traversal(tmp_path):
    # A file inside the workspace is found.
    (tmp_path / "present.txt").write_text("x", encoding="utf-8")
    assert evaluate("file_exists", "present.txt", "", workdir=str(tmp_path)).passed is True
    # A path escaping the workspace via ".." is rejected.
    assert evaluate("file_exists", "../outside.txt", "", workdir=str(tmp_path)).passed is False
    # An absolute path is rejected.
    assert evaluate("file_exists", "/etc/passwd", "", workdir=str(tmp_path)).passed is False


def test_file_contains_blocks_path_traversal(tmp_path):
    # Per the spec, file_contains treats `value` as both the file path and the
    # substring to find within that file.
    (tmp_path / "note.txt").write_text("note.txt contains a secret", encoding="utf-8")
    assert evaluate("file_contains", "note.txt", "", workdir=str(tmp_path)).passed is True
    # Escaping the workspace via ".." is rejected.
    assert evaluate("file_contains", "../secret.txt", "", workdir=str(tmp_path)).passed is False
    # An absolute path is rejected.
    assert evaluate("file_contains", "/etc/passwd", "", workdir=str(tmp_path)).passed is False
