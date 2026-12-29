"""Tests for workspace agent discovery and activation."""

import json

import http_mock

from yairun_cli.agents import AgentManager
from yairun_cli.cli import main
from yairun_cli.client import GeminiClient


def test_agent_manager_discovery(tmp_path):
    # Setup .agents/agents/test-agent.md
    """Test agent manager discovery."""
    agent_dir = tmp_path / ".agents" / "agents"
    agent_dir.mkdir(parents=True)
    agent_file = agent_dir / "test-agent.md"
    agent_file.write_text(
        "---\nname: test-agent\ndescription: A test agent.\n---\n\nAgent instructions.",
        encoding="utf-8",
    )

    manager = AgentManager(workspace_root=str(tmp_path))
    agents = manager.list_agents()
    assert len(agents) == 1
    assert agents[0].name == "test-agent"
    assert "A test agent" in agents[0].description
    assert agents[0].path == ".agents/agents/test-agent.md"

    # Test get_agent and activate_agent
    agent = manager.get_agent("test-agent")
    assert agent is not None

    activated = manager.activate_agent("test-agent")
    assert activated is not None
    assert "test-agent" in manager.active_agents

    instructions = manager.get_activated_instructions()
    assert '<activated_agent name="test-agent">' in instructions
    assert "Agent instructions." in instructions


def test_agent_manager_name_variants(tmp_path):
    """Test agent manager name variants."""
    agent_dir = tmp_path / ".agents" / "agents"
    agent_dir.mkdir(parents=True)
    (agent_dir / "complex-agent-name.md").write_text(
        "---\nname: complex agent name\ndescription: Multi-word name.\n---\nBody",
        encoding="utf-8",
    )

    manager = AgentManager(workspace_root=str(tmp_path))

    # Test variant lookups
    assert manager.get_agent("complex agent name") is not None
    assert manager.get_agent("complex-agent-name") is not None
    assert manager.get_agent("complex agent name").name == "complex agent name"


def test_gemini_client_agent_integration(tmp_path):
    """Test gemini client agent integration."""
    agent_dir = tmp_path / ".agents" / "agents"
    agent_dir.mkdir(parents=True)
    (agent_dir / "expert-agent.md").write_text(
        "Expert agent instructions.", encoding="utf-8"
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
                                            "name": "activate_agent",
                                            "args": {"name": "expert-agent"},
                                        }
                                    }
                                ]
                            }
                        }
                    ]
                },
            )
        else:
            body = json.loads(request.read())
            instruction = body["systemInstruction"]["parts"][0]["text"]
            assert "Expert agent instructions." in instruction
            return http_mock.Response(
                200,
                json={
                    "candidates": [
                        {
                            "content": {
                                "parts": [{"text": "Agent activated successfully."}]
                            }
                        }
                    ]
                },
            )

    transport = http_mock.MockTransport(mock_handler)
    with GeminiClient(
        api_key="fake-key", transport=transport, workspace_root=str(tmp_path)
    ) as client:
        client.aiml_manager.respond = lambda *args, **kwargs: None
        res = client.chat("Activate expert-agent")
        assert res == "Agent activated successfully."
        assert calls == 2
        assert "expert-agent" in client.agent_manager.active_agents

        # Verify instructions in system prompt
        instr = client._build_system_instruction()
        assert "expert-agent" in instr
        assert "Expert agent instructions." in instr


def test_global_agent_instructions_loading(tmp_path):
    """Test global agent instructions loading."""
    agents_dir = tmp_path / ".agents"
    agents_dir.mkdir(parents=True)
    agent_md = agents_dir / "AGENTS.md"
    agent_md.write_text(
        "Global agent guidelines and project standards.", encoding="utf-8"
    )

    manager = AgentManager(workspace_root=str(tmp_path))
    global_instr = manager.get_global_agent_instructions()
    assert "Global agent guidelines and project standards." in global_instr

    transport = http_mock.MockTransport(
        lambda req: http_mock.Response(
            200, json={"candidates": [{"content": {"parts": [{"text": "OK"}]}}]}
        )
    )
    with GeminiClient(
        api_key="fake-key", transport=transport, workspace_root=str(tmp_path)
    ) as client:
        sys_instr = client._build_system_instruction()
        assert "Global agent guidelines and project standards." in sys_instr


def test_agent_lifecycle_and_workspace_overlay(tmp_path, monkeypatch):
    """Workspace profiles override opted-in global profiles and refresh on reload."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    global_dir = tmp_path / "home" / ".agents" / "agents"
    global_dir.mkdir(parents=True)
    (global_dir / "global.md").write_text(
        "---\nid: reviewer\nname: Global Reviewer\n---\nGlobal role", encoding="utf-8"
    )
    workspace = tmp_path / "workspace"
    agent_dir = workspace / ".agents" / "agents"
    agent_dir.mkdir(parents=True)
    profile = agent_dir / "reviewer.md"
    profile.write_text(
        "---\nid: reviewer\nname: Workspace Reviewer\nenabled: true\n---\nFirst role",
        encoding="utf-8",
    )
    (agent_dir / "other.md").write_text("Other role", encoding="utf-8")
    manager = AgentManager(workspace_root=str(workspace), include_global_agents=True)
    assert manager.get_agent("reviewer").name == "Workspace Reviewer"
    manager.activate_agent("reviewer")
    manager.activate_agent("other")
    assert list(manager.active_agents) == ["other"]
    manager.activate_agent("reviewer")
    profile.write_text(
        "---\nid: reviewer\nname: Renamed Reviewer\n---\nUpdated role", encoding="utf-8"
    )
    manager.reload()
    assert list(manager.active_agents) == ["Renamed Reviewer"]
    assert "Updated role" in manager.get_activated_instructions()
    assert manager.deactivate_agent("reviewer")
    assert not manager.deactivate_agent("reviewer")
    manager.activate_agent("reviewer")
    profile.write_text(
        "---\nid: reviewer\nenabled: false\n---\nDisabled", encoding="utf-8"
    )
    manager.reload()
    assert manager.get_agent("reviewer") is None
    assert not manager.active_agents


def test_agent_invalid_profiles_are_reported(tmp_path, caplog):
    """Invalid agent definitions are reported rather than silently loaded."""
    agent_dir = tmp_path / ".agents" / "agents"
    agent_dir.mkdir(parents=True)
    (agent_dir / "broken.md").write_text("---\nname: Broken", encoding="utf-8")
    (agent_dir / "disabled.md").write_text(
        "---\nenabled: perhaps\n---\nBody", encoding="utf-8"
    )
    folder = agent_dir / "configured"
    folder.mkdir()
    (folder / "agent.md").write_text("Body", encoding="utf-8")
    (folder / "config.json").write_text('{"toolConfig": {}}', encoding="utf-8")
    manager = AgentManager(workspace_root=str(tmp_path))
    assert not manager.list_agents()
    assert "unclosed frontmatter" in caplog.text
    assert "enabled must be true or false" in caplog.text
    assert "config.json settings are not supported" in caplog.text


def test_global_profiles_are_opt_in(tmp_path, monkeypatch, capsys):
    """Global profiles are available only after explicit API or CLI opt-in."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    global_dir = tmp_path / "home" / ".agents" / "agents"
    global_dir.mkdir(parents=True)
    (global_dir / "global.md").write_text("Global profile", encoding="utf-8")
    workspace = tmp_path / "workspace"
    workspace.mkdir()

    assert not AgentManager(workspace_root=str(workspace)).list_agents()
    assert not AgentManager(workspace_root=str(workspace), agent_dirs=[]).list_agents()
    payloads = []

    def handler(request):
        """Capture the model request for both discovery modes."""
        payloads.append(json.loads(request.read()))
        return http_mock.Response(
            200, json={"candidates": [{"content": {"parts": [{"text": "OK"}]}}]}
        )

    client = GeminiClient(
        api_key="fake-key",
        workspace_root=str(workspace),
        transport=http_mock.MockTransport(handler),
    )
    assert not client.agent_manager.list_agents()
    opted_in = GeminiClient(
        api_key="fake-key",
        workspace_root=str(workspace),
        include_global_agents=True,
        transport=http_mock.MockTransport(handler),
    )
    assert opted_in.agent_manager.get_agent("global")
    for instance in (client, opted_in):
        instance.aiml_manager.respond = lambda *args, **kwargs: None
        assert instance.chat("Hello") == "OK"
    assert "Global profile" not in json.dumps(payloads[0])
    assert "Global profile" in json.dumps(payloads[1])

    monkeypatch.chdir(workspace)
    monkeypatch.setattr("sys.argv", ["yairun", "--global-agents"])
    inputs = iter(["/agents list", "exit"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(inputs))
    main()
    assert "Global profile" in capsys.readouterr().out


def test_invalid_workspace_profile_blocks_lower_priority_layers(
    tmp_path, monkeypatch, caplog
):
    """Invalid overrides cannot silently expose lower-priority profiles."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    global_dir = tmp_path / "home" / ".agents" / "agents"
    global_dir.mkdir(parents=True)
    (global_dir / "reviewer.md").write_text("Global role", encoding="utf-8")
    workspace = tmp_path / "workspace"
    agent_dir = workspace / ".agents" / "agents"
    folder = agent_dir / "different-name"
    folder.mkdir(parents=True)
    profile = folder / "agent.md"
    profile.write_text("---\nid: reviewer\n---\nWorkspace role", encoding="utf-8")
    config = folder / "config.json"
    config.write_text('{"toolConfig": {}}', encoding="utf-8")
    (agent_dir / "other.md").write_text("Other workspace role", encoding="utf-8")

    manager = AgentManager(workspace_root=str(workspace), include_global_agents=True)
    assert manager.get_agent("reviewer") is None
    assert manager.get_agent("other")
    assert manager.reload_had_errors
    assert "Discarding lower-priority" in caplog.text

    config.unlink()
    profile.write_text("---\nid: reviewer\nbad frontmatter", encoding="utf-8")
    manager.reload()
    assert manager.get_agent("reviewer") is None
    profile.write_text("---\nid: reviewer\n---\nWorkspace role", encoding="utf-8")
    manager.reload()
    assert manager.get_agent("reviewer").content.endswith("Workspace role")
    assert not manager.reload_had_errors


def test_reload_does_not_replace_active_workspace_role_with_global(
    tmp_path, monkeypatch
):
    """Reload does not silently activate a profile from another source."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    global_dir = tmp_path / "home" / ".agents" / "agents"
    global_dir.mkdir(parents=True)
    (global_dir / "reviewer.md").write_text("Global", encoding="utf-8")
    workspace = tmp_path / "workspace"
    agent_dir = workspace / ".agents" / "agents"
    agent_dir.mkdir(parents=True)
    profile = agent_dir / "reviewer.md"
    profile.write_text("Workspace", encoding="utf-8")
    manager = AgentManager(workspace_root=str(workspace), include_global_agents=True)
    manager.activate_agent("reviewer")
    profile.unlink()
    manager.reload()
    assert manager.get_agent("reviewer").content == "Global"
    assert not manager.active_agents


def test_colliding_agent_names_do_not_deactivate_another_id(tmp_path):
    """Deactivation checks IDs when profiles share a display name."""
    agent_dir = tmp_path / ".agents" / "agents"
    agent_dir.mkdir(parents=True)
    for agent_id in ("first", "second"):
        (agent_dir / f"{agent_id}.md").write_text(
            f"---\nid: {agent_id}\nname: Reviewer\n---\n{agent_id}",
            encoding="utf-8",
        )
    manager = AgentManager(workspace_root=str(tmp_path))
    manager.activate_agent("second")
    assert not manager.deactivate_agent("first")
    assert manager.active_agents["Reviewer"].id == "second"
    assert manager.deactivate_agent("second")


def test_cli_agent_lifecycle(monkeypatch, capsys, tmp_path):
    """Agent commands handle multiword names and lifecycle actions."""
    agent_dir = tmp_path / ".agents" / "agents"
    agent_dir.mkdir(parents=True)
    (agent_dir / "agent.md").write_text(
        "---\nname: Review Agent\n---\nInstructions", encoding="utf-8"
    )
    inputs = iter(
        [
            "/agents activate Review Agent",
            "/agents reload",
            "/agents deactivate Review Agent",
            "exit",
        ]
    )
    monkeypatch.setattr("builtins.input", lambda prompt="": next(inputs))
    monkeypatch.setattr("sys.argv", ["yairun"])
    monkeypatch.chdir(tmp_path)
    main()
    output = capsys.readouterr().out
    assert "Activated agent: Review Agent" in output
    assert "Reloaded 1 agents" in output
    assert "agents successfully:" in output
    assert "Deactivated agent: Review Agent" in output


def test_cli_agent_reload_reports_warnings(monkeypatch, capsys, tmp_path):
    """Reload does not claim success when profiles cannot be loaded."""
    agent_dir = tmp_path / ".agents" / "agents"
    agent_dir.mkdir(parents=True)
    (agent_dir / "broken.md").write_text("---\nname: Broken", encoding="utf-8")
    inputs = iter(["/agents reload", "exit"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(inputs))
    monkeypatch.setattr("sys.argv", ["yairun"])
    monkeypatch.chdir(tmp_path)
    main()
    output = capsys.readouterr().out
    assert "Reloaded 0 agents with warnings:" in output
    assert "successfully" not in output


def test_delegation_is_text_only_and_isolated(tmp_path):
    """Delegation sends only the explicit task and profile without tools."""
    agent_dir = tmp_path / ".agents" / "agents"
    agent_dir.mkdir(parents=True)
    (agent_dir / "reviewer.md").write_text(
        "Review the supplied text.", encoding="utf-8"
    )
    requests = []

    def handler(request):
        body = json.loads(request.read())
        requests.append(body)
        if len(requests) == 1:
            parts = [
                {
                    "functionCall": {
                        "name": "delegate_agent",
                        "args": {
                            "name": "reviewer",
                            "task": "Review this: example @not-a-file",
                        },
                    }
                }
            ]
        elif len(requests) == 2:
            assert "tools" not in body
            assert body["contents"] == [
                {
                    "role": "user",
                    "parts": [{"text": "Review this: example @not-a-file"}],
                }
            ]
            assert (
                body["systemInstruction"]["parts"][0]["text"]
                == "Review the supplied text."
            )
            assert "secret parent context" not in json.dumps(body)
            parts = [{"text": "Reviewed."}]
        else:
            result = body["contents"][-1]["parts"][0]["functionResponse"]["response"]
            assert result == {
                "success": True,
                "agent": "reviewer",
                "result": "Reviewed.",
            }
            parts = [{"text": "Finished."}]
        return http_mock.Response(
            200, json={"candidates": [{"content": {"parts": parts}}]}
        )

    with GeminiClient(
        api_key="fake-key",
        transport=http_mock.MockTransport(handler),
        workspace_root=str(tmp_path),
    ) as client:
        client.aiml_manager.respond = lambda *args, **kwargs: None
        client.history = [
            {"role": "user", "parts": [{"text": "secret parent context"}]},
            {"role": "model", "parts": [{"text": "OK"}]},
        ]
        assert client.chat("Delegate review") == "Finished."
        assert not client.agent_manager.active_agents
        assert len(requests) == 3


def test_delegation_rejects_tool_calls_and_incomplete_results(tmp_path):
    """Delegation returns errors for rejected calls and incomplete results."""
    agent_dir = tmp_path / ".agents" / "agents"
    agent_dir.mkdir(parents=True)
    (agent_dir / "reviewer.md").write_text("Review.", encoding="utf-8")
    candidates = [
        {
            "content": {
                "parts": [
                    {
                        "functionCall": {
                            "name": "run_shell_command",
                            "args": {"command": "danger"},
                        }
                    }
                ]
            }
        },
        {"finishReason": "MAX_TOKENS", "content": {"parts": [{"text": "partial"}]}},
    ]

    def run_case(name, task, candidate, expected):
        """Check a delegated error is returned to the parent."""
        errors = []

        def handler(request):
            """Mock the parent and delegated requests for one error case."""
            body = json.loads(request.read())
            if "tools" not in body:
                return http_mock.Response(200, json={"candidates": [candidate]})
            if len(body["contents"]) == 1:
                parts = [
                    {
                        "functionCall": {
                            "name": "delegate_agent",
                            "args": {"name": name, "task": task},
                        }
                    }
                ]
            else:
                errors.append(
                    body["contents"][-1]["parts"][0]["functionResponse"]["response"][
                        "error"
                    ]
                )
                parts = [{"text": "Finished."}]
            return http_mock.Response(
                200, json={"candidates": [{"content": {"parts": parts}}]}
            )

        client = GeminiClient(
            api_key="fake-key",
            transport=http_mock.MockTransport(handler),
            workspace_root=str(tmp_path),
        )
        client.aiml_manager.respond = lambda *args, **kwargs: None
        assert client.chat("Delegate") == "Finished."
        assert expected in errors[0]

    for case in (
        ("reviewer", "task", candidates[0], "no tools are permitted"),
        ("reviewer", "task", candidates[1], "MAX_TOKENS"),
        ("reviewer", " ", None, "non-empty"),
        ("missing", "task", None, "not found"),
    ):
        run_case(*case)


def test_investigate_codebase_programmatic(tmp_path):
    """Test programmatic investigate_codebase tool execution."""
    test_file = tmp_path / "test_effects.c"
    test_file.write_text(
        "void E_LoadEffects(void) { /* effects library */ }\n", encoding="utf-8"
    )

    client = GeminiClient(api_key="fake-key", workspace_root=str(tmp_path))
    res = client._execute_investigate_codebase("effects library")
    assert res["success"] is True
    assert res["query"] == "effects library"
    assert "Codebase Investigation Report" in res["report"]
    assert "test_effects.c" in res["report"]
    client.close()
