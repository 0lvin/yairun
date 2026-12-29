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


def test_run_shell_command_temp_file_storage(tmp_path):
    """Test that full output is stored in temp files in specified temp_dir."""
    custom_temp = tmp_path / "custom_tmp"
    client = GeminiClient(
        api_key="test-key", workspace_root=str(tmp_path), temp_dir=str(custom_temp)
    )
    res = client._execute_run_shell_command("echo test_temp_file")
    assert res["exit_code"] == 0
    assert "stdout_file" in res
    assert res["stdout_truncated"] is False
    with open(res["stdout_file"], "r", encoding="utf-8") as f:
        content = f.read()
    assert "test_temp_file" in content
    client.close()


def test_run_shell_command_truncation(tmp_path):
    """Test that output exceeding 100 lines is truncated to 50 head and 50 tail lines."""
    client = GeminiClient(api_key="test-key", workspace_root=str(tmp_path))
    cmd = "python3 -c \"for i in range(150): print(f'line {i}')\""
    res = client._execute_run_shell_command(cmd)
    assert res["exit_code"] == 0
    assert res["stdout_truncated"] is True
    assert "stdout_file" in res

    with open(res["stdout_file"], "r", encoding="utf-8") as f:
        full_content = f.read()
    full_lines = full_content.splitlines()
    assert len(full_lines) == 150
    assert "line 0" in full_content
    assert "line 149" in full_content

    truncated_lines = res["stdout"].splitlines()
    assert len(truncated_lines) < 150
    assert "line 0" in res["stdout"]
    assert "line 49" in res["stdout"]
    assert "line 70" not in res["stdout"]
    assert "line 149" in res["stdout"]
    assert "Full output saved to" in res["stdout"]
    assert "50 head / 50 tail shown" in res["stdout"]
    client.close()
