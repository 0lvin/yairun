"""Tests for workspace agent discovery and activation."""

import http_mock

from yairun_cli.agents import AgentManager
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
