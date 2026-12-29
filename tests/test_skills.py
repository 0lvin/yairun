"""Tests for workspace skill discovery and activation."""

import json
import os

import http_mock

from yairun_cli.cli import main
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


def test_skill_reload_refreshes_and_removes_active_skills(tmp_path):
    """Reload refreshes active instructions and removes deleted skills."""
    directory = tmp_path / "skills"
    first = directory / "first" / "SKILL.md"
    second = directory / "second" / "SKILL.md"
    first.parent.mkdir(parents=True)
    second.parent.mkdir(parents=True)
    first.write_text("Old instructions", encoding="utf-8")
    second.write_text("Second instructions", encoding="utf-8")
    manager = SkillManager(workspace_root=str(tmp_path))
    manager.activate_skill("first")
    manager.activate_skill("second")
    assert len(manager.active_skills) == 2
    first.write_text("Updated instructions", encoding="utf-8")
    second.unlink()
    manager.reload()
    assert list(manager.active_skills) == ["first"]
    assert manager.active_skills["first"].content == "Updated instructions"
    assert manager.deactivate_skill("first")
    assert not manager.deactivate_skill("first")


def test_invalid_higher_priority_skill_blocks_fallback(tmp_path, caplog):
    """Invalid skill overrides cannot silently restore lower-priority skills."""
    earlier = tmp_path / ".agents" / "skills" / "reviewer" / "SKILL.md"
    later = tmp_path / "skills" / "different" / "SKILL.md"
    earlier.parent.mkdir(parents=True)
    later.parent.mkdir(parents=True)
    earlier.write_text("Lower-priority instructions", encoding="utf-8")
    later.write_bytes(b"\xff")
    manager = SkillManager(workspace_root=str(tmp_path))
    assert manager.get_skill("reviewer") is None
    assert manager.reload_had_errors
    assert "Cannot load skill" in caplog.text
    assert "Discarding lower-priority skills" in caplog.text
    later.write_text("Valid higher-priority instructions", encoding="utf-8")
    manager.reload()
    assert manager.get_skill("reviewer").content == "Lower-priority instructions"
    assert not manager.reload_had_errors


def test_unreadable_skill_directory_blocks_fallback(tmp_path, monkeypatch, caplog):
    """Unreadable later layers are errors, not successful empty layers."""
    earlier = tmp_path / ".agents" / "skills" / "reviewer" / "SKILL.md"
    earlier.parent.mkdir(parents=True)
    earlier.write_text("Lower priority", encoding="utf-8")
    later = tmp_path / "skills"
    later.mkdir()
    listdir = os.listdir

    def failing_listdir(path):
        """Simulate an inaccessible skill directory."""
        if os.fspath(path) == str(later):
            raise PermissionError("access denied")
        return listdir(path)

    monkeypatch.setattr("yairun_cli.skills.os.listdir", failing_listdir)
    manager = SkillManager(workspace_root=str(tmp_path))
    assert manager.get_skill("reviewer") is None
    assert manager.reload_had_errors
    assert "Cannot list skill directory" in caplog.text


def test_broken_skill_link_blocks_fallback(tmp_path, caplog):
    """A broken higher-priority skill file is reported and blocks fallback."""
    earlier = tmp_path / ".agents" / "skills" / "reviewer" / "SKILL.md"
    earlier.parent.mkdir(parents=True)
    earlier.write_text("Lower priority", encoding="utf-8")
    later = tmp_path / "skills" / "reviewer" / "SKILL.md"
    later.parent.mkdir(parents=True)
    later.symlink_to(later.parent / "missing")
    manager = SkillManager(workspace_root=str(tmp_path))
    assert manager.get_skill("reviewer") is None
    assert manager.reload_had_errors
    assert "Cannot load skill" in caplog.text


def test_skill_reload_does_not_activate_a_different_source(tmp_path):
    """An override from another source must be activated explicitly."""
    earlier = tmp_path / ".agents" / "skills" / "reviewer" / "SKILL.md"
    later = tmp_path / "skills" / "reviewer" / "SKILL.md"
    earlier.parent.mkdir(parents=True)
    later.parent.mkdir(parents=True)
    earlier.write_text("Earlier", encoding="utf-8")
    later.write_text("Later", encoding="utf-8")
    manager = SkillManager(workspace_root=str(tmp_path))
    manager.activate_skill("reviewer")
    later.unlink()
    manager.reload()
    assert manager.get_skill("reviewer").content == "Earlier"
    assert not manager.active_skills


def test_skill_directories_and_alias_collisions(tmp_path, caplog):
    """Empty directory selection stays empty and exact names win over aliases."""
    root = tmp_path / "skills"
    for name in ("code-review", "code review"):
        skill = root / name / "SKILL.md"
        skill.parent.mkdir(parents=True)
        skill.write_text(name, encoding="utf-8")
    assert not SkillManager(workspace_root=str(tmp_path), skill_dirs=[]).list_skills()
    manager = SkillManager(workspace_root=str(tmp_path))
    assert len(manager.list_skills()) == 2
    assert manager.get_skill("code-review").content == "code-review"
    assert manager.get_skill("code review").content == "code review"
    assert "Skill alias" in caplog.text


def test_skill_frontmatter_validation(tmp_path, caplog):
    """Support simple string fields and report unsupported or invalid YAML."""
    skill_file = tmp_path / "skills" / "demo" / "SKILL.md"
    skill_file.parent.mkdir(parents=True)
    skill_file.write_text(
        '---\nname: demo\ndescription: "A skill: yes"\n'
        "license: MIT\ncompatibility: Python 3\nallowed-tools: Read\n---\nBody",
        encoding="utf-8",
    )
    manager = SkillManager(workspace_root=str(tmp_path))
    assert manager.get_skill("demo").description == "A skill: yes"
    for frontmatter in (
        "---\nname: other\ndescription: Wrong directory\n---",
        "---\nname: demo\n---",
        "---\nname: demo\ndescription: \n---",
        "---\nname: demo\ndescription: " + "x" * 1025 + "\n---",
        "---\nname: demo\ndescription: one\ndescription: two\n---",
        "---\nname: demo\ndescription: |\n  multiline\n---",
        "---\nname: demo\ndescription: test\nmetadata:\n  author: test\n---",
        "---\nname: demo\ndescription: [one, two]\n---",
        "---\nname: demo\ndescription: unclosed",
    ):
        skill_file.write_text(frontmatter, encoding="utf-8")
        manager.reload()
        assert manager.get_skill("demo") is None
        assert manager.reload_had_errors
    assert "unsupported" in caplog.text


def test_skill_frontmatter_length_boundaries(tmp_path):
    """Enforce exact name, description, and compatibility length limits."""
    name = "a" * 64
    skill_file = tmp_path / "skills" / name / "SKILL.md"
    skill_file.parent.mkdir(parents=True)
    description = "d" * 1024
    compatibility = "c" * 500
    skill_file.write_text(
        f"---\nname: {name}\ndescription: {description}\n"
        f"compatibility: {compatibility}\n---\nBody",
        encoding="utf-8",
    )
    manager = SkillManager(workspace_root=str(tmp_path))
    assert manager.get_skill(name).description == description
    skill_file.write_text(
        f"---\nname: {name}\ndescription: short\n"
        f"compatibility: {compatibility}c\n---\nBody",
        encoding="utf-8",
    )
    manager.reload()
    assert manager.get_skill(name) is None
    assert manager.reload_had_errors
    oversized_name = "a" * 65
    oversized = tmp_path / "skills" / oversized_name / "SKILL.md"
    oversized.parent.mkdir()
    oversized.write_text(
        f"---\nname: {oversized_name}\ndescription: valid\n---\nBody",
        encoding="utf-8",
    )
    manager.reload()
    assert manager.get_skill(oversized_name) is None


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
            "/skills deactivate cli-skill",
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

    main()

    captured = capsys.readouterr()
    assert "cli-skill" in captured.out
    assert "Reloaded 1 skills successfully" in captured.out
    assert "Activated skill: cli-skill" in captured.out
    assert "Deactivated skill: cli-skill" in captured.out


def test_cli_skill_reload_reports_warnings(monkeypatch, capsys, tmp_path):
    """Reload reports invalid skills rather than claiming success."""
    directory = tmp_path / "skills" / "broken"
    directory.mkdir(parents=True)
    (directory / "SKILL.md").write_text("---\nname: broken", encoding="utf-8")
    inputs = iter(["/skills reload", "exit"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(inputs))
    monkeypatch.setattr("sys.argv", ["yairun"])
    monkeypatch.chdir(tmp_path)
    main()
    output = capsys.readouterr().out
    assert "Reloaded 0 skills with warnings:" in output
    assert "skills successfully" not in output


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
