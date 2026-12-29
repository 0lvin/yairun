"""Tests for workspace skill discovery and activation."""

import json

import http_mock

from yairun_cli.client import GeminiClient
from yairun_cli.skills import SkillManager


def test_skill_manager_discovery(tmp_path):
    # Setup .agents/sample-skill/SKILL.md
    """Test skill manager discovery."""
    skill_dir = tmp_path / ".agents" / "sample-skill"
    skill_dir.mkdir(parents=True)
    skill_file = skill_dir / "SKILL.md"
    skill_file.write_text(
        "Description: A test skill for unit testing.\n\nDo test things.",
        encoding="utf-8",
    )

    manager = SkillManager(workspace_root=str(tmp_path))
    skills = manager.list_skills()
    assert len(skills) == 1
    assert skills[0].name == "sample-skill"
    assert "A test skill for unit testing" in skills[0].description
    assert skills[0].path == ".agents/sample-skill/SKILL.md"

    # Test get_skill and activate_skill
    skill = manager.get_skill("sample-skill")
    assert skill is not None

    activated = manager.activate_skill("sample-skill")
    assert activated is not None
    assert "sample-skill" in manager.active_skills

    instructions = manager.get_activated_instructions()
    assert '<activated_skill name="sample-skill">' in instructions
    assert "Do test things." in instructions


def test_skill_manager_reload(tmp_path):
    """Test skill manager reload."""
    manager = SkillManager(workspace_root=str(tmp_path))
    assert len(manager.list_skills()) == 0

    # Add skill dynamically
    skill_dir = tmp_path / "skills" / "my-skill"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        "# My Skill\nDescription: Dynamic skill.", encoding="utf-8"
    )

    reloaded = manager.reload()
    assert "my-skill" in reloaded
    assert len(manager.list_skills()) == 1


def test_function_calling_activate_skill(tmp_path):
    """Test function calling activate skill."""
    skill_dir = tmp_path / ".agents" / "expert-skill"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text("Expert skill instructions.", encoding="utf-8")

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
                                            "name": "activate_skill",
                                            "args": {"name": "expert-skill"},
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
            assert "Expert skill instructions." in instruction
            return http_mock.Response(
                200,
                json={
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {"text": "Skill activated successfully by model."}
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
        client.aiml_manager.respond = lambda *args, **kwargs: None
        res = client.chat("Activate expert-skill")
        assert res == "Skill activated successfully by model."
        assert calls == 2
        assert "expert-skill" in client.skill_manager.active_skills


def test_cli_skills_commands(monkeypatch, capsys, tmp_path):
    """Test cli skills commands."""
    skill_dir = tmp_path / ".agents" / "cli-skill"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text("CLI skill instructions.", encoding="utf-8")

    inputs = iter(
        [
            "/skills",
            "/skills list",
            "/skills reload",
            "/skills info cli-skill",
            "/skills activate cli-skill",
            "exit",
        ]
    )
    monkeypatch.setattr("builtins.input", lambda prompt="": next(inputs))
    monkeypatch.setenv("GEMINI_API_KEY", "fake-key")

    class MockGeminiClient:
        """Minimal Gemini client double for CLI tests."""

        def __init__(self, *args, **kwargs):
            """Initialize the test double."""
            self.history = []
            from yairun_cli.skills import SkillManager

            self.skill_manager = SkillManager(workspace_root=str(tmp_path))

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
    assert "cli-skill" in captured.out
    assert "Reloaded" in captured.out
    assert "Activated skill: cli-skill" in captured.out


def test_code_validation_skill():
    """Test code validation skill."""
    manager = SkillManager()
    skill = manager.get_skill("code-validation")
    assert skill is not None
    assert skill.name == "code-validation"
    assert "Run pre-commit checks and pytest" in skill.description
    assert "pre-commit run --all-files" in skill.content
    assert "pytest" in skill.content

    # Test alias lookup with space
    space_skill = manager.get_skill("code validation")
    assert space_skill is not None
    assert space_skill.name == "code-validation"
