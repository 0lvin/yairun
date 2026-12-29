"""Tests for Gemini client behavior and workspace tools."""

import json as json_module
import time
import urllib.error

import http_mock
import pytest

from yairun_cli import GeminiClient


@pytest.fixture(autouse=True)
def disable_aiml_responses(monkeypatch):
    """Disable AIML responses so client tests use the mock transport."""
    monkeypatch.setattr(
        "yairun_cli.client.AIMLManager.respond",
        lambda self, user_input, skip_defaults=False: "",
    )


def test_missing_api_key(monkeypatch):
    """Allow the client to start without an API key."""
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    client = GeminiClient()
    assert client.api_key is None
    assert client.chat("unknown") == ""


def test_generate_content_success():
    """Return a decoded candidate from the injected transport."""

    def mock_handler(request: http_mock.Request) -> http_mock.Response:
        """Return a mocked HTTP response for the request."""
        assert "generateContent" in str(request.url)
        assert "key=fake-key" in str(request.url)

        response_data = {
            "candidates": [
                {"content": {"parts": [{"text": "Hello from Gemini mock!"}]}}
            ]
        }
        return http_mock.Response(200, json=response_data)

    transport = http_mock.MockTransport(mock_handler)
    with GeminiClient(api_key="fake-key", transport=transport) as client:
        result = client.generate_content("Hello")
        assert result == "Hello from Gemini mock!"


def test_generate_content_uses_standard_library_http_client(monkeypatch):
    """Send requests with urllib when no custom transport is configured."""

    response_data = {
        "candidates": [{"content": {"parts": [{"text": "Hello from urllib!"}]}}]
    }

    class MockResponse:
        """Response stub for the standard-library request test."""

        def __init__(self):
            """Initialize the test double."""
            self.status = 200
            self.headers = {}

        def __enter__(self):
            """Return this response as a context manager."""
            return self

        def __exit__(self, *_exc_info):
            """Complete the response context."""

        def read(self):
            """Return the mocked JSON response body."""
            return json_module.dumps(response_data).encode("utf-8")

    def mock_urlopen(request, timeout):
        """Return a mocked urllib response and validate the request."""
        assert request.full_url.endswith("generateContent?key=fake-key")
        assert request.get_method() == "POST"
        assert request.headers["Content-type"] == "application/json"
        assert json_module.loads(request.data)["contents"]
        assert timeout == 7
        return MockResponse()

    monkeypatch.setattr("yairun_cli.client.urllib.request.urlopen", mock_urlopen)
    with GeminiClient(api_key="fake-key", timeout=7) as client:
        assert client.generate_content("Hello") == "Hello from urllib!"


def test_generate_content_error():
    """Test generate content error."""

    def mock_handler(request: http_mock.Request) -> http_mock.Response:
        """Return a mocked HTTP response for the request."""
        return http_mock.Response(400, json={"error": {"message": "Bad Request"}})

    transport = http_mock.MockTransport(mock_handler)
    with (
        GeminiClient(api_key="fake-key", transport=transport) as client,
        pytest.raises(urllib.error.HTTPError),
    ):
        client.generate_content("Hello")


def test_file_mention_resolution(tmp_path):
    """Test file mention resolution."""
    test_file = tmp_path / "sample.txt"
    test_file.write_text("Hello from sample file content!", encoding="utf-8")

    captured_requests = []

    def mock_handler(request: http_mock.Request) -> http_mock.Response:
        """Return a mocked HTTP response for the request."""
        captured_requests.append(request)
        response_data = {
            "candidates": [{"content": {"parts": [{"text": "Processed file prompt."}]}}]
        }
        return http_mock.Response(200, json=response_data)

    transport = http_mock.MockTransport(mock_handler)
    with GeminiClient(
        api_key="fake-key", transport=transport, workspace_root=str(tmp_path)
    ) as client:
        res = client.generate_content("Summarize @sample.txt please")
        assert res == "Processed file prompt."

        request_json = captured_requests[0].read()
        import json

        body = json.loads(request_json)
        prompt_sent = body["contents"][0]["parts"][0]["text"]
        assert "--- BEGIN FILE: sample.txt ---" in prompt_sent
        assert "Hello from sample file content!" in prompt_sent


def test_file_mention_not_found(tmp_path):
    """Test file mention not found."""
    transport = http_mock.MockTransport(lambda r: http_mock.Response(200, json={}))
    with (
        GeminiClient(
            api_key="fake-key", transport=transport, workspace_root=str(tmp_path)
        ) as client,
        pytest.raises(FileNotFoundError, match="Mentioned file not found"),
    ):
        client.generate_content("Check @nonexistent.txt")


def test_file_mention_security_traversal(tmp_path):
    """Test file mention security traversal."""
    transport = http_mock.MockTransport(lambda r: http_mock.Response(200, json={}))
    with (
        GeminiClient(
            api_key="fake-key", transport=transport, workspace_root=str(tmp_path)
        ) as client,
        pytest.raises(ValueError, match="Security error: File mention"),
    ):
        client.generate_content("Check @../outside.txt")


def test_rate_limit_retry_success():
    """Test rate limit retry success."""
    attempts = 0

    def mock_handler(request: http_mock.Request) -> http_mock.Response:
        """Return a mocked HTTP response for the request."""
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            return http_mock.Response(
                429,
                json={
                    "error": {
                        "status": "RESOURCE_EXHAUSTED",
                        "message": "Rate limit exceeded",
                    }
                },
            )
        return http_mock.Response(
            200,
            json={
                "candidates": [
                    {"content": {"parts": [{"text": "Success after retry!"}]}}
                ]
            },
        )

    transport = http_mock.MockTransport(mock_handler)
    with GeminiClient(
        api_key="fake-key", transport=transport, max_retries=3, initial_backoff=0.01
    ) as client:
        res = client.generate_content("Retry test")
        assert res == "Success after retry!"
        assert attempts == 3


def test_rate_limit_retry_with_response_delay(monkeypatch):
    # Mock time.sleep to record sleep duration
    """Test rate limit retry with response delay."""
    slept_durations = []
    monkeypatch.setattr(time, "sleep", lambda secs: slept_durations.append(secs))

    attempts = 0

    def mock_handler(request: http_mock.Request) -> http_mock.Response:
        """Return a mocked HTTP response for the request."""
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            # Test Retry-After header
            return http_mock.Response(
                429,
                headers={"retry-after": "5"},
                json={"error": {"message": "Too many requests"}},
            )
        elif attempts == 2:
            # Test error details retryDelay
            return http_mock.Response(
                429,
                json={
                    "error": {
                        "status": "RESOURCE_EXHAUSTED",
                        "details": [{"retryDelay": "2.5s"}],
                    }
                },
            )
        return http_mock.Response(
            200, json={"candidates": [{"content": {"parts": [{"text": "Success!"}]}}]}
        )

    transport = http_mock.MockTransport(mock_handler)
    with GeminiClient(api_key="fake-key", transport=transport, max_retries=3) as client:
        res = client.generate_content("Delay test")
        assert res == "Success!"
        assert attempts == 3
        assert 5.0 in slept_durations
        assert 11.0 in slept_durations


def test_rate_limit_retry_exhaustion():
    """Test rate limit retry exhaustion."""

    def mock_handler(request: http_mock.Request) -> http_mock.Response:
        """Return a mocked HTTP response for the request."""
        return http_mock.Response(
            429,
            json={
                "error": {
                    "status": "RESOURCE_EXHAUSTED",
                    "message": "Rate limit exceeded",
                }
            },
        )

    transport = http_mock.MockTransport(mock_handler)
    with (
        GeminiClient(
            api_key="fake-key", transport=transport, max_retries=2, initial_backoff=0.01
        ) as client,
        pytest.raises(urllib.error.HTTPError),
    ):
        client.generate_content("Exhaustion test")


def test_client_chat_history():
    """Test client chat history."""
    responses = ["Hello there!", "I am doing well, thank you."]
    call_count = 0

    def mock_handler(request: http_mock.Request) -> http_mock.Response:
        """Return a mocked HTTP response for the request."""
        nonlocal call_count
        import json

        body = json.loads(request.read())
        contents = body["contents"]

        if call_count == 0:
            assert len(contents) == 1
            assert contents[0]["role"] == "user"
            assert contents[0]["parts"][0]["text"] == "Hi"
        elif call_count == 1:
            assert len(contents) == 3
            assert contents[0]["role"] == "user"
            assert contents[0]["parts"][0]["text"] == "Hi"
            assert contents[1]["role"] == "model"
            assert contents[1]["parts"][0]["text"] == "Hello there!"
            assert contents[2]["role"] == "user"
            assert contents[2]["parts"][0]["text"] == "How are you?"

        res_text = responses[call_count]
        call_count += 1
        return http_mock.Response(
            200, json={"candidates": [{"content": {"parts": [{"text": res_text}]}}]}
        )

    transport = http_mock.MockTransport(mock_handler)
    with GeminiClient(api_key="fake-key", transport=transport) as client:
        r1 = client.chat("Hi")
        assert r1 == "Hello there!"
        r2 = client.chat("How are you?")
        assert r2 == "I am doing well, thank you."
        assert len(client.history) == 4


def test_cli_conversation_mode(monkeypatch, capsys):
    """Test cli conversation mode."""
    inputs = iter(["What is Python?", "exit"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(inputs))
    monkeypatch.setenv("GEMINI_API_KEY", "fake-key")

    class MockGeminiClient:
        """Minimal Gemini client double for CLI tests."""

        def __init__(self, *args, **kwargs):
            """Initialize the test double."""
            self.history = []

        def chat(self, prompt, system_instruction=None, temperature=0.7):
            """Return a deterministic chat response."""
            return f"Echo: {prompt}"

        def __enter__(self):
            """Return the test double as a context manager."""
            return self

        def __exit__(self, *args):
            """Leave the test double context manager."""

    monkeypatch.setattr("yairun_cli.cli.GeminiClient", MockGeminiClient)
    monkeypatch.setattr("sys.argv", ["yairun"])

    from yairun_cli.cli import main

    main()

    captured = capsys.readouterr()
    assert "Echo: What is Python?" in captured.out
    assert "Conversation mode active" in captured.out


def test_function_calling_read_file(tmp_path):
    """Test function calling read file."""
    test_file = tmp_path / "data.txt"
    test_file.write_text("Secret file content via function call.", encoding="utf-8")

    calls = 0

    def mock_handler(request: http_mock.Request) -> http_mock.Response:
        """Return a mocked HTTP response for the request."""
        nonlocal calls
        calls += 1
        import json

        body = json.loads(request.read())
        contents = body["contents"]

        if calls == 1:
            return http_mock.Response(
                200,
                json={
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {
                                        "functionCall": {
                                            "name": "read_file",
                                            "args": {"file_path": "data.txt"},
                                        }
                                    }
                                ]
                            }
                        }
                    ]
                },
            )
        else:
            assert any(
                "Secret file content via function call." in str(c) for c in contents
            )
            return http_mock.Response(
                200,
                json={
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {
                                        "text": "I read the file and found the secret content."
                                    }
                                ]
                            }
                        }
                    ]
                },
            )

    transport = http_mock.MockTransport(mock_handler)
    with GeminiClient(
        api_key="fake-key", transport=transport, workspace_root=str(tmp_path)
    ) as client:
        res = client.chat("Please read data.txt")
        assert res == "I read the file and found the secret content."
        assert calls == 2


def test_multiple_function_calls_preserve_order_and_metadata(tmp_path):
    """Return all tool results together and preserve the original model parts."""
    skill_dir = tmp_path / "skills" / "expert"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text("Expert instructions.", encoding="utf-8")
    agent_dir = tmp_path / "agents"
    agent_dir.mkdir()
    (agent_dir / "reviewer.md").write_text("Reviewer instructions.", encoding="utf-8")
    parts = [
        {"text": "Using tools."},
        {
            "functionCall": {
                "id": "write-1",
                "name": "write_file",
                "args": {"file_path": "data.txt", "content": "first"},
            },
            "thoughtSignature": "signature",
        },
        {
            "functionCall": {
                "id": "read-1",
                "name": "read_file",
                "args": {"file_path": "data.txt"},
            }
        },
        {
            "functionCall": {
                "id": "read-2",
                "name": "read_file",
                "args": {"file_path": "missing.txt"},
            }
        },
        {"functionCall": {"name": "activate_skill", "args": {"name": "expert"}}},
        {"functionCall": {"name": "activate_agent", "args": {"name": "reviewer"}}},
    ]
    calls = 0

    def mock_handler(request: http_mock.Request) -> http_mock.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return http_mock.Response(
                200, json={"candidates": [{"content": {"parts": parts}}]}
            )
        body = json_module.loads(request.read())
        assert body["contents"][-2] == {"role": "model", "parts": parts}
        responses = body["contents"][-1]
        assert responses["role"] == "user"
        results = [part["functionResponse"] for part in responses["parts"]]
        assert [result.get("id") for result in results] == [
            "write-1",
            "read-1",
            "read-2",
            None,
            None,
        ]
        assert results[0]["response"]["success"]
        assert results[1]["response"]["content"] == "first"
        assert "File not found" in results[2]["response"]["error"]
        assert results[3]["response"]["activated_skill"] == "expert"
        assert results[4]["response"]["activated_agent"] == "reviewer"
        instruction = body["systemInstruction"]["parts"][0]["text"]
        assert "Expert instructions." in instruction
        assert "Reviewer instructions." in instruction
        return http_mock.Response(
            200, json={"candidates": [{"content": {"parts": [{"text": "Done."}]}}]}
        )

    client = GeminiClient(
        api_key="fake-key",
        transport=http_mock.MockTransport(mock_handler),
        workspace_root=str(tmp_path),
    )
    assert client.chat("Use several tools") == "Done."
    assert calls == 2


def test_multiple_function_calls_report_invalid_arguments_and_continue(tmp_path):
    """Invalid and unknown calls return errors without suppressing later calls."""
    target = tmp_path / "data.txt"
    target.write_text("unchanged", encoding="utf-8")
    calls = 0

    def mock_handler(request: http_mock.Request) -> http_mock.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return http_mock.Response(
                200,
                json={
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {"functionCall": {"name": "read_file", "args": []}},
                                    {
                                        "functionCall": {
                                            "name": "write_file",
                                            "args": {"file_path": "data.txt"},
                                        }
                                    },
                                    {
                                        "functionCall": {
                                            "name": "read_file",
                                            "args": {"file_path": 42},
                                        }
                                    },
                                    {"functionCall": {"name": "unknown", "args": {}}},
                                    {
                                        "functionCall": {
                                            "name": "read_file",
                                            "args": {"file_path": "data.txt"},
                                        }
                                    },
                                ]
                            }
                        }
                    ]
                },
            )
        responses = json_module.loads(request.read())["contents"][-1]["parts"]
        results = [part["functionResponse"]["response"] for part in responses]
        assert "must be an object" in results[0]["error"]
        assert "Missing required arguments" in results[1]["error"]
        assert "must be string" in results[2]["error"]
        assert "Unknown function" in results[3]["error"]
        assert results[4]["content"] == "unchanged"
        return http_mock.Response(
            200, json={"candidates": [{"content": {"parts": [{"text": "Done."}]}}]}
        )

    client = GeminiClient(
        api_key="fake-key",
        transport=http_mock.MockTransport(mock_handler),
        workspace_root=str(tmp_path),
    )
    assert client.chat("Use several tools") == "Done."
    assert target.read_text(encoding="utf-8") == "unchanged"
    assert calls == 2


def test_invalid_function_call_metadata_does_not_execute_batch(tmp_path):
    """Reject an unmatchable call before any calls in the batch execute."""
    parts = [
        {
            "functionCall": {
                "name": "write_file",
                "args": {"file_path": "data.txt", "content": "written"},
            }
        },
        {"functionCall": {"args": {}}},
    ]

    def mock_handler(_request: http_mock.Request) -> http_mock.Response:
        return http_mock.Response(
            200, json={"candidates": [{"content": {"parts": parts}}]}
        )

    client = GeminiClient(
        api_key="fake-key",
        transport=http_mock.MockTransport(mock_handler),
        workspace_root=str(tmp_path),
    )
    with pytest.raises(ValueError, match="Invalid function call"):
        client.chat("Use several tools")
    assert not (tmp_path / "data.txt").exists()
    assert not client.history


def test_invalid_later_batch_preserves_previous_tool_results(tmp_path):
    """A malformed subsequent batch does not remove earlier tool responses."""
    calls = 0

    def mock_handler(_request: http_mock.Request) -> http_mock.Response:
        nonlocal calls
        calls += 1
        call = {"name": "list_directory", "args": {}} if calls == 1 else {"args": {}}
        return http_mock.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"functionCall": call}]}}]},
        )

    client = GeminiClient(
        api_key="fake-key",
        transport=http_mock.MockTransport(mock_handler),
        workspace_root=str(tmp_path),
    )
    with pytest.raises(ValueError, match="Invalid function call"):
        client.chat("Use tools")
    assert (
        client.history[-1]["parts"][0]["functionResponse"]["name"] == "list_directory"
    )


def test_function_calling_write_file(tmp_path):
    """Test function calling write file."""
    calls = 0

    def mock_handler(request: http_mock.Request) -> http_mock.Response:
        """Return a mocked HTTP response for the request."""
        nonlocal calls
        calls += 1
        if calls == 1:
            return http_mock.Response(
                200,
                json={
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {
                                        "functionCall": {
                                            "name": "write_file",
                                            "args": {
                                                "file_path": "output.txt",
                                                "content": "Written by tool!",
                                            },
                                        }
                                    }
                                ]
                            }
                        }
                    ]
                },
            )
        else:
            return http_mock.Response(
                200,
                json={
                    "candidates": [
                        {"content": {"parts": [{"text": "File written successfully."}]}}
                    ]
                },
            )

    transport = http_mock.MockTransport(mock_handler)
    with GeminiClient(
        api_key="fake-key", transport=transport, workspace_root=str(tmp_path)
    ) as client:
        res = client.chat("Write output.txt")
        assert res == "File written successfully."
        assert calls == 2
        assert (tmp_path / "output.txt").read_text(
            encoding="utf-8"
        ) == "Written by tool!"


def test_function_calling_edit_file(tmp_path):
    """Test function calling edit file."""
    test_file = tmp_path / "config.txt"
    test_file.write_text("DEBUG = True\n", encoding="utf-8")

    calls = 0

    def mock_handler(request: http_mock.Request) -> http_mock.Response:
        """Return a mocked HTTP response for the request."""
        nonlocal calls
        calls += 1
        if calls == 1:
            return http_mock.Response(
                200,
                json={
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {
                                        "functionCall": {
                                            "name": "edit_file",
                                            "args": {
                                                "file_path": "config.txt",
                                                "old_string": "DEBUG = True",
                                                "new_string": "DEBUG = False",
                                            },
                                        }
                                    }
                                ]
                            }
                        }
                    ]
                },
            )
        else:
            return http_mock.Response(
                200,
                json={
                    "candidates": [
                        {"content": {"parts": [{"text": "File edited successfully."}]}}
                    ]
                },
            )

    transport = http_mock.MockTransport(mock_handler)
    with GeminiClient(
        api_key="fake-key", transport=transport, workspace_root=str(tmp_path)
    ) as client:
        res = client.chat("Disable debug")
        assert res == "File edited successfully."
        assert calls == 2
        assert "DEBUG = False" in test_file.read_text(encoding="utf-8")


def test_function_calling_list_directory(tmp_path):
    """Test function calling list directory."""
    (tmp_path / "file1.txt").write_text("a")
    (tmp_path / "subdir").mkdir()

    calls = 0

    def mock_handler(request: http_mock.Request) -> http_mock.Response:
        """Return a mocked HTTP response for the request."""
        nonlocal calls
        calls += 1
        if calls == 1:
            return http_mock.Response(
                200,
                json={
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {
                                        "functionCall": {
                                            "name": "list_directory",
                                            "args": {"dir_path": "."},
                                        }
                                    }
                                ]
                            }
                        }
                    ]
                },
            )
        else:
            return http_mock.Response(
                200,
                json={
                    "candidates": [
                        {"content": {"parts": [{"text": "Listed directory."}]}}
                    ]
                },
            )

    transport = http_mock.MockTransport(mock_handler)
    with GeminiClient(
        api_key="fake-key", transport=transport, workspace_root=str(tmp_path)
    ) as client:
        res = client.chat("List workspace")
        assert res == "Listed directory."
        assert calls == 2


def test_function_calling_search_files(tmp_path):
    """Test function calling search files."""
    (tmp_path / "search_target.py").write_text(
        "def target_function():\n    pass\n", encoding="utf-8"
    )

    calls = 0

    def mock_handler(request: http_mock.Request) -> http_mock.Response:
        """Return a mocked HTTP response for the request."""
        nonlocal calls
        calls += 1
        if calls == 1:
            return http_mock.Response(
                200,
                json={
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {
                                        "functionCall": {
                                            "name": "search_files",
                                            "args": {"pattern": "target_function"},
                                        }
                                    }
                                ]
                            }
                        }
                    ]
                },
            )
        else:
            return http_mock.Response(
                200,
                json={
                    "candidates": [
                        {"content": {"parts": [{"text": "Found search results."}]}}
                    ]
                },
            )

    transport = http_mock.MockTransport(mock_handler)
    with GeminiClient(
        api_key="fake-key", transport=transport, workspace_root=str(tmp_path)
    ) as client:
        res = client.chat("Search for target_function")
        assert res == "Found search results."
        assert calls == 2


def test_function_calling_run_shell_command(tmp_path):
    """Test function calling run shell command."""
    calls = 0

    def mock_handler(request: http_mock.Request) -> http_mock.Response:
        """Return a mocked HTTP response for the request."""
        nonlocal calls
        calls += 1
        if calls == 1:
            return http_mock.Response(
                200,
                json={
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {
                                        "functionCall": {
                                            "name": "run_shell_command",
                                            "args": {"command": "echo 'Hello Shell'"},
                                        }
                                    }
                                ]
                            }
                        }
                    ]
                },
            )
        else:
            return http_mock.Response(
                200,
                json={
                    "candidates": [
                        {"content": {"parts": [{"text": "Command executed."}]}}
                    ]
                },
            )

    transport = http_mock.MockTransport(mock_handler)
    with GeminiClient(
        api_key="fake-key", transport=transport, workspace_root=str(tmp_path)
    ) as client:
        res = client.chat("Run shell echo")
        assert res == "Command executed."
        assert calls == 2


def test_function_calling_execute_script(tmp_path):
    """Test function calling execute script."""
    script = tmp_path / "hello.py"
    script.write_text("print('Hello from script')", encoding="utf-8")

    calls = 0

    def mock_handler(request: http_mock.Request) -> http_mock.Response:
        """Return a mocked HTTP response for the request."""
        nonlocal calls
        calls += 1
        if calls == 1:
            return http_mock.Response(
                200,
                json={
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {
                                        "functionCall": {
                                            "name": "execute_script",
                                            "args": {"script_path": "hello.py"},
                                        }
                                    }
                                ]
                            }
                        }
                    ]
                },
            )
        else:
            return http_mock.Response(
                200,
                json={
                    "candidates": [
                        {"content": {"parts": [{"text": "Script executed."}]}}
                    ]
                },
            )

    transport = http_mock.MockTransport(mock_handler)
    with GeminiClient(
        api_key="fake-key", transport=transport, workspace_root=str(tmp_path)
    ) as client:
        res = client.chat("Execute hello.py")
        assert res == "Script executed."
        assert calls == 2


def test_function_calling_apply_patch(tmp_path):
    """Test function calling apply patch."""
    patch_target = tmp_path / "app.py"
    patch_target.write_text("def hello():\n    return 'old'\n", encoding="utf-8")

    patch_content = (
        "--- app.py\n"
        "<<<<<<< SEARCH\ndef hello():\n    return 'old'\n=======\ndef hello():\n    return 'new'\n>>>>>>> REPLACE"
    )

    calls = 0

    def mock_handler(request: http_mock.Request) -> http_mock.Response:
        """Return a mocked HTTP response for the request."""
        nonlocal calls
        calls += 1
        if calls == 1:
            return http_mock.Response(
                200,
                json={
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {
                                        "functionCall": {
                                            "name": "apply_patch",
                                            "args": {"patch_content": patch_content},
                                        }
                                    }
                                ]
                            }
                        }
                    ]
                },
            )
        else:
            return http_mock.Response(
                200,
                json={
                    "candidates": [{"content": {"parts": [{"text": "Patch applied."}]}}]
                },
            )

    transport = http_mock.MockTransport(mock_handler)
    with GeminiClient(
        api_key="fake-key", transport=transport, workspace_root=str(tmp_path)
    ) as client:
        res = client.chat("Apply patch")
        assert res == "Patch applied."
        assert calls == 2
        assert "return 'new'" in patch_target.read_text(encoding="utf-8")


def test_cli_log_level_argument(monkeypatch):
    """Test cli log level argument."""
    inputs = iter(["exit"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(inputs))
    monkeypatch.setenv("GEMINI_API_KEY", "fake-key")
    monkeypatch.setattr("sys.argv", ["yairun", "--log-level", "DEBUG", "Hello"])

    class MockGeminiClient:
        """Minimal Gemini client double for CLI tests."""

        def __init__(self, *args, **kwargs):
            """Initialize the test double."""
            self.history = []

        def chat(self, prompt, system_instruction=None, temperature=0.7):
            """Return a deterministic chat response."""
            return f"Echo: {prompt}"

        def __enter__(self):
            """Return the test double as a context manager."""
            return self

        def __exit__(self, *args):
            """Leave the test double context manager."""

    monkeypatch.setattr("yairun_cli.cli.GeminiClient", MockGeminiClient)

    from yairun_cli.cli import main

    main()


def test_thoughts_disabled_by_default():
    """Test thoughts disabled by default."""
    captured_requests = []

    def mock_handler(request: http_mock.Request) -> http_mock.Response:
        """Return a mocked HTTP response for the request."""
        captured_requests.append(request)
        return http_mock.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {"thought": True, "text": "Internal reasoning..."},
                                {"text": "Final answer."},
                            ]
                        }
                    }
                ]
            },
        )

    transport = http_mock.MockTransport(mock_handler)
    with GeminiClient(
        api_key="fake-key", transport=transport, thoughts=False
    ) as client:
        res = client.generate_content("Question")
        # Since thoughts=False, thought parts are ignored and only response text is returned
        assert res == "Final answer."

        import json

        body = json.loads(captured_requests[0].read())
        gen_config = body.get("generationConfig", {})
        assert "thinkingConfig" not in gen_config


def test_thoughts_enabled():
    """Test thoughts enabled."""
    captured_requests = []

    def mock_handler(request: http_mock.Request) -> http_mock.Response:
        """Return a mocked HTTP response for the request."""
        captured_requests.append(request)
        return http_mock.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {"thought": True, "text": "Step 1: analyze question."},
                                {"text": "Answer is 42."},
                            ]
                        }
                    }
                ]
            },
        )

    transport = http_mock.MockTransport(mock_handler)
    with GeminiClient(api_key="fake-key", transport=transport, thoughts=True) as client:
        res = client.generate_content("What is the meaning of life?")
        assert "[Thoughts:" in res
        assert "Step 1: analyze question." in res
        assert "Answer is 42." in res

        import json

        body = json.loads(captured_requests[0].read())
        gen_config = body.get("generationConfig", {})
        assert gen_config.get("thinkingConfig") == {"includeThoughts": True}


def test_thinking_level():
    """Test thinking level."""
    captured_requests = []

    def mock_handler(request: http_mock.Request) -> http_mock.Response:
        """Return a mocked HTTP response for the request."""
        captured_requests.append(request)
        return http_mock.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {"text": "Thinking result."},
                            ]
                        }
                    }
                ]
            },
        )

    transport = http_mock.MockTransport(mock_handler)
    with GeminiClient(
        api_key="fake-key", transport=transport, thinking_level="MEDIUM"
    ) as client:
        res = client.generate_content("Analyze this.")
        assert res == "Thinking result."

        import json

        body = json.loads(captured_requests[0].read())
        gen_config = body.get("generationConfig", {})
        assert gen_config.get("thinkingConfig") == {"thinkingLevel": "MEDIUM"}


def test_thoughts_and_thinking_level():
    """Test thoughts and thinking level."""
    captured_requests = []

    def mock_handler(request: http_mock.Request) -> http_mock.Response:
        """Return a mocked HTTP response for the request."""
        captured_requests.append(request)
        return http_mock.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {"thought": True, "text": "Reasoning..."},
                                {"text": "Answer."},
                            ]
                        }
                    }
                ]
            },
        )

    transport = http_mock.MockTransport(mock_handler)
    with GeminiClient(
        api_key="fake-key", transport=transport, thoughts=True, thinking_level="HIGH"
    ) as client:
        res = client.generate_content("Complex question.")
        assert "[Thoughts:" in res

        import json

        body = json.loads(captured_requests[0].read())
        gen_config = body.get("generationConfig", {})
        assert gen_config.get("thinkingConfig") == {
            "includeThoughts": True,
            "thinkingLevel": "HIGH",
        }


def test_cli_thinking_level_argument(monkeypatch):
    """Test cli thinking level argument."""
    inputs = iter(["exit"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(inputs))
    monkeypatch.setenv("GEMINI_API_KEY", "fake-key")
    captured_init_kwargs = {}

    class MockGeminiClient:
        """Minimal Gemini client double for CLI tests."""

        def __init__(self, *args, **kwargs):
            """Initialize the test double."""
            captured_init_kwargs.update(kwargs)
            captured_init_kwargs["args"] = args

        def chat(self, prompt, system_instruction=None, temperature=0.7):
            """Return a deterministic chat response."""
            return f"Echo: {prompt}"

        def __enter__(self):
            """Return the test double as a context manager."""
            return self

        def __exit__(self, *args):
            """Leave the test double context manager."""

    monkeypatch.setattr("yairun_cli.cli.GeminiClient", MockGeminiClient)
    monkeypatch.setattr("sys.argv", ["yairun", "Hello", "--thinking-level", "HIGH"])

    from yairun_cli.cli import main

    main()

    assert captured_init_kwargs.get("thinking_level") == "HIGH"


def test_cli_thinking_level_camel_case_argument(monkeypatch):
    """Test cli thinking level camel case argument."""
    inputs = iter(["exit"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(inputs))
    monkeypatch.setenv("GEMINI_API_KEY", "fake-key")
    captured_init_kwargs = {}

    class MockGeminiClient:
        """Minimal Gemini client double for CLI tests."""

        def __init__(self, *args, **kwargs):
            """Initialize the test double."""
            captured_init_kwargs.update(kwargs)
            captured_init_kwargs["args"] = args

        def chat(self, prompt, system_instruction=None, temperature=0.7):
            """Return a deterministic chat response."""
            return f"Echo: {prompt}"

        def __enter__(self):
            """Return the test double as a context manager."""
            return self

        def __exit__(self, *args):
            """Leave the test double context manager."""

    monkeypatch.setattr("yairun_cli.cli.GeminiClient", MockGeminiClient)
    monkeypatch.setattr("sys.argv", ["yairun", "Hello", "--thinkingLevel", "LOW"])

    from yairun_cli.cli import main

    main()

    assert captured_init_kwargs.get("thinking_level") == "LOW"


def test_compress_history_empty():
    """Test compress history empty."""
    transport = http_mock.MockTransport(lambda r: http_mock.Response(200, json={}))
    with GeminiClient(api_key="fake-key", transport=transport) as client:
        res = client.compress_history()
        assert res == "No conversation history to compress."
        assert client.history == []


def test_compress_history_success():
    """Test compress history success."""

    def mock_handler(request: http_mock.Request) -> http_mock.Response:
        """Return a mocked HTTP response for the request."""
        return http_mock.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [{"text": "Summary of previous conversation."}]
                        }
                    }
                ]
            },
        )

    transport = http_mock.MockTransport(mock_handler)
    with GeminiClient(api_key="fake-key", transport=transport) as client:
        client.history = [
            {"role": "user", "parts": [{"text": "Hello"}]},
            {"role": "model", "parts": [{"text": "Hi there!"}]},
        ]
        summary = client.compress_history()
        assert summary == "Summary of previous conversation."
        assert len(client.history) == 2
        assert (
            "[Previous conversation summary]" in client.history[0]["parts"][0]["text"]
        )
        assert (
            "Summary of previous conversation." in client.history[0]["parts"][0]["text"]
        )
        assert client.history[1]["role"] == "model"


def test_cli_compress_command(monkeypatch):
    """Test cli compress command."""
    inputs = iter(["/compress", "exit"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(inputs))
    monkeypatch.setenv("GEMINI_API_KEY", "fake-key")

    compressed_called = False

    class MockGeminiClient:
        """Minimal Gemini client double for CLI tests."""

        def __init__(self, *args, **kwargs):
            """Initialize the test double."""
            self.history = [{"role": "user", "parts": [{"text": "test"}]}]

        def compress_history(self, temperature=0.7):
            """Return a deterministic compression summary."""
            nonlocal compressed_called
            compressed_called = True
            return "Mock summary."

        def chat(self, prompt, system_instruction=None, temperature=0.7):
            """Return a deterministic chat response."""
            return f"Echo: {prompt}"

        def __enter__(self):
            """Return the test double as a context manager."""
            return self

        def __exit__(self, *args):
            """Leave the test double context manager."""

    monkeypatch.setattr("yairun_cli.cli.GeminiClient", MockGeminiClient)
    monkeypatch.setattr("sys.argv", ["yairun"])

    from yairun_cli.cli import main

    main()

    assert compressed_called


def test_clear_history():
    """Test clear history."""
    transport = http_mock.MockTransport(lambda r: http_mock.Response(200, json={}))
    with GeminiClient(api_key="fake-key", transport=transport) as client:
        client.history = [{"role": "user", "parts": [{"text": "hello"}]}]
        client.clear_history()
        assert client.history == []


def test_cli_clear_command(monkeypatch):
    """Test cli clear command."""
    inputs = iter(["/clear", "exit"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(inputs))
    monkeypatch.setenv("GEMINI_API_KEY", "fake-key")

    cleared_called = False

    class MockGeminiClient:
        """Minimal Gemini client double for CLI tests."""

        def __init__(self, *args, **kwargs):
            """Initialize the test double."""
            self.history = [{"role": "user", "parts": [{"text": "test"}]}]

        def clear_history(self):
            """Clear the test double conversation history."""
            nonlocal cleared_called
            cleared_called = True
            self.history.clear()

        def chat(self, prompt, system_instruction=None, temperature=0.7):
            """Return a deterministic chat response."""
            return f"Echo: {prompt}"

        def __enter__(self):
            """Return the test double as a context manager."""
            return self

        def __exit__(self, *args):
            """Leave the test double context manager."""

    monkeypatch.setattr("yairun_cli.cli.GeminiClient", MockGeminiClient)
    monkeypatch.setattr("sys.argv", ["yairun"])

    from yairun_cli.cli import main

    main()

    assert cleared_called


def test_read_file_with_ranges(tmp_path):
    """Test read file with ranges."""
    test_file = tmp_path / "multiline.txt"
    test_file.write_text("Line 1\nLine 2\nLine 3\nLine 4\nLine 5\n", encoding="utf-8")

    transport = http_mock.MockTransport(lambda r: http_mock.Response(200, json={}))
    with GeminiClient(
        api_key="fake-key", transport=transport, workspace_root=str(tmp_path)
    ) as client:
        res = client._execute_read_file("multiline.txt", start_line=2, end_line=4)
        assert res["content"] == "Line 2\nLine 3\nLine 4\n"


def test_edit_file_with_ranges(tmp_path):
    """Test edit file with ranges."""
    test_file = tmp_path / "multiline.txt"
    test_file.write_text("TODO\nLine 2\nTODO\nLine 4\n", encoding="utf-8")

    transport = http_mock.MockTransport(lambda r: http_mock.Response(200, json={}))
    with GeminiClient(
        api_key="fake-key", transport=transport, workspace_root=str(tmp_path)
    ) as client:
        # Edit only within lines 3 to 4 (where second TODO is located)
        res = client._execute_edit_file(
            "multiline.txt",
            old_string="TODO",
            new_string="DONE",
            start_line=3,
            end_line=4,
        )
        assert res["success"] is True
        content = test_file.read_text(encoding="utf-8")
        # First TODO on line 1 should remain unchanged, second TODO on line 3 should become DONE
        assert content == "TODO\nLine 2\nDONE\nLine 4\n"


def test_file_mention_with_range_resolution(tmp_path):
    """Test file mention with range resolution."""
    test_file = tmp_path / "multiline.txt"
    test_file.write_text("Line 1\nLine 2\nLine 3\nLine 4\nLine 5\n", encoding="utf-8")

    transport = http_mock.MockTransport(lambda r: http_mock.Response(200, json={}))
    with GeminiClient(
        api_key="fake-key", transport=transport, workspace_root=str(tmp_path)
    ) as client:
        enriched, referenced = client._resolve_and_read_mentions(
            "Check @multiline.txt:2-3 please"
        )
        assert "multiline.txt" in referenced
        assert "--- BEGIN FILE: multiline.txt (lines 2-3) ---" in enriched
        assert "Line 2\nLine 3\n" in enriched
        assert "Line 1" not in enriched
        assert "Line 4" not in enriched


def test_search_files_with_limit_offset(tmp_path):
    """Test search files with limit and offset."""
    search_file = tmp_path / "search_test.txt"
    search_file.write_text(
        "match 1\nmatch 2\nmatch 3\nmatch 4\nmatch 5\n", encoding="utf-8"
    )

    transport = http_mock.MockTransport(lambda r: http_mock.Response(200, json={}))
    with GeminiClient(
        api_key="fake-key", transport=transport, workspace_root=str(tmp_path)
    ) as client:
        res = client._execute_search_files("match", limit=2, offset=1)
        assert len(res["matches"]) == 2
        assert res["matches"][0]["line"] == "match 2"
        assert res["matches"][1]["line"] == "match 3"


def test_ephemeral_tool_output_pruning(tmp_path):
    """Test that older tool outputs are pruned while recent ones are kept raw."""
    with GeminiClient(
        api_key="fake-key", workspace_root=str(tmp_path), keep_recent_tool_turns=1
    ) as client:
        # Construct 3 tool response turns in history
        client.history = [
            {"role": "user", "parts": [{"text": "prompt 1"}]},
            {
                "role": "model",
                "parts": [
                    {
                        "functionCall": {
                            "name": "read_file",
                            "args": {"file_path": "a.txt"},
                            "id": "t1",
                        }
                    }
                ],
            },
            {
                "role": "user",
                "parts": [
                    {
                        "functionResponse": {
                            "name": "read_file",
                            "response": {"content": "very long content 1"},
                            "id": "t1",
                        }
                    }
                ],
            },
            {
                "role": "model",
                "parts": [
                    {
                        "functionCall": {
                            "name": "read_file",
                            "args": {"file_path": "b.txt"},
                            "id": "t2",
                        }
                    }
                ],
            },
            {
                "role": "user",
                "parts": [
                    {
                        "functionResponse": {
                            "name": "read_file",
                            "response": {"content": "very long content 2"},
                            "id": "t2",
                        }
                    }
                ],
            },
            {
                "role": "model",
                "parts": [
                    {
                        "functionCall": {
                            "name": "read_file",
                            "args": {"file_path": "c.txt"},
                            "id": "t3",
                        }
                    }
                ],
            },
            {
                "role": "user",
                "parts": [
                    {
                        "functionResponse": {
                            "name": "read_file",
                            "response": {"content": "recent content 3"},
                            "id": "t3",
                        }
                    }
                ],
            },
        ]

        pruned = client._prune_history(client.history)

        # Tool response 1 (t1) should be pruned
        fr1 = pruned[2]["parts"][0]["functionResponse"]
        assert "Truncated" in fr1["response"]["output"]
        assert fr1["id"] == "t1"

        # Tool response 2 (t2) should be pruned (since keep_recent_tool_turns = 1, only the last one is kept raw)
        fr2 = pruned[4]["parts"][0]["functionResponse"]
        assert "Truncated" in fr2["response"]["output"]
        assert fr2["id"] == "t2"

        # Tool response 3 (t3) should be kept raw
        fr3 = pruned[6]["parts"][0]["functionResponse"]
        assert fr3["response"]["content"] == "recent content 3"
        assert fr3["id"] == "t3"


def test_search_files_ignore_files_default(tmp_path):
    """Test search files ignores gitignored files and .git folder by default."""
    (tmp_path / ".gitignore").write_text("ignored_file.txt\n", encoding="utf-8")
    (tmp_path / "ignored_file.txt").write_text("secret_match", encoding="utf-8")
    (tmp_path / "valid_file.txt").write_text("secret_match", encoding="utf-8")

    git_dir = tmp_path / ".git"
    git_dir.mkdir()
    (git_dir / "config").write_text("secret_match", encoding="utf-8")

    transport = http_mock.MockTransport(lambda r: http_mock.Response(200, json={}))
    with GeminiClient(
        api_key="fake-key", transport=transport, workspace_root=str(tmp_path)
    ) as client:
        res = client._execute_search_files("secret_match")
        file_paths = [m["file_path"] for m in res["matches"]]
        assert "valid_file.txt" in file_paths
        assert "ignored_file.txt" not in file_paths
        assert not any(".git" in fp for fp in file_paths)


def test_search_files_ignore_files_false(tmp_path):
    """Test search files includes gitignored files when ignore_files=False."""
    (tmp_path / ".gitignore").write_text("ignored_file.txt\n", encoding="utf-8")
    (tmp_path / "ignored_file.txt").write_text("secret_match", encoding="utf-8")

    transport = http_mock.MockTransport(lambda r: http_mock.Response(200, json={}))
    with GeminiClient(
        api_key="fake-key", transport=transport, workspace_root=str(tmp_path)
    ) as client:
        res = client._execute_search_files("secret_match", ignore_files=False)
        file_paths = [m["file_path"] for m in res["matches"]]
        assert "ignored_file.txt" in file_paths
