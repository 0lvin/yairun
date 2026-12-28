"""Tests for live shell command output display."""

import logging

from yairun_cli.client import GeminiClient


def test_run_shell_command_live_replace(tmp_path):
    """Test run shell command live replace."""
    client = GeminiClient(api_key="test-key", workspace_root=str(tmp_path))
    res = client._execute_run_shell_command("echo line1")
    print(res)
    assert res["exit_code"] == 0
    assert "line1" in res["stdout"]
    client.close()


def test_run_shell_command_logging(tmp_path, caplog):
    """Test run shell command logging."""
    with caplog.at_level(logging.DEBUG):
        client = GeminiClient(api_key="test-key", workspace_root=str(tmp_path))
        res = client._execute_run_shell_command("echo hello_debug")
        client.close()

    assert res["exit_code"] == 0
    assert "hello_debug" in res["stdout"]
    assert any("hello_debug" in record.message for record in caplog.records)


def test_run_shell_command_stderr(tmp_path):
    """Test run shell command stderr."""
    client = GeminiClient(api_key="test-key", workspace_root=str(tmp_path))
    res = client._execute_run_shell_command(
        "python3 -c \"import sys; sys.stderr.write('error_msg\\n')\""
    )
    print(res)
    assert res["exit_code"] == 0
    assert "error_msg" in res["stderr"]
    client.close()
