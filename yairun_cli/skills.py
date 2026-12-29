"""Discover and activate workspace-defined skills."""

import json
import logging
import os
import re
import stat
from dataclasses import dataclass

logger = logging.getLogger(__name__)


@dataclass
class Skill:
    """Describe a skill loaded from a workspace SKILL.md file."""

    name: str
    description: str
    path: str
    content: str


def _scalar_value(key: str, value: str) -> str:
    """Read a supported single-line string scalar."""
    if value.startswith('"'):
        try:
            result = json.loads(value)
        except json.JSONDecodeError as error:
            raise ValueError(
                f"invalid or unsupported quoted value for {key}"
            ) from error
        if not isinstance(result, str):
            raise ValueError(f"{key} must be a string")
        return result
    if value.startswith("'"):
        if len(value) < 2 or not value.endswith("'"):
            raise ValueError(f"invalid or unsupported quoted value for {key}")
        result = value[1:-1]
        if not re.fullmatch(r"(?:[^']|'')*", result):
            raise ValueError(f"invalid quoted value for {key}")
        return result.replace("''", "'")
    value = re.split(r"\s+#", value, maxsplit=1)[0].strip()
    if not value:
        raise ValueError(f"invalid or unsupported scalar for {key}")
    invalid_syntax = (
        value[0] in "[]{}|>!&*%@`\"'#"
        or value.startswith(("- ", "? ", ": "))
        or re.search(r":(?:\s|$)", value)
    )
    non_string = value.lower() in {"true", "false", "null", "~"} or re.fullmatch(
        r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)", value
    )
    if invalid_syntax or non_string:
        raise ValueError(f"invalid or unsupported scalar for {key}")
    return value


def _skill_metadata(lines: list[str], directory_name: str) -> tuple[str, str]:
    """Validate the supported subset of Agent Skills frontmatter."""
    try:
        end = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
    except StopIteration:
        raise ValueError("unclosed frontmatter") from None
    metadata: dict[str, str] = {}
    supported = {"name", "description", "license", "compatibility", "allowed-tools"}
    for line in lines[1:end]:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, separator, value = line.partition(":")
        if not separator or key != key.strip() or key not in supported:
            raise ValueError(f"invalid or unsupported frontmatter entry: {line!r}")
        if key in metadata:
            raise ValueError(f"duplicate frontmatter field: {key}")
        metadata[key] = _scalar_value(key, value.strip())
    name = metadata.get("name", "")
    description = metadata.get("description", "")
    if (
        len(name) > 64
        or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name)
        or name != directory_name
    ):
        raise ValueError(
            "name must be a valid lowercase skill name matching its directory"
        )
    if not description.strip() or len(description) > 1024:
        raise ValueError("description must contain 1-1024 characters")
    compatibility = metadata.get("compatibility")
    if compatibility is not None and (
        not compatibility.strip() or len(compatibility) > 500
    ):
        raise ValueError("compatibility must contain 1-500 characters")
    return name, description


def _is_skill_file(path: str) -> bool:
    """Distinguish a missing optional file from an unreadable or broken link."""
    try:
        return stat.S_ISREG(os.stat(path).st_mode)
    except FileNotFoundError:
        if os.path.islink(path):
            raise
        return False


class SkillManager:
    """Discover, reload, and activate workspace skills."""

    def __init__(
        self,
        workspace_root: str | None = None,
        skill_dirs: list[str] | None = None,
    ):
        """Initialize a skill manager and discover available skills."""
        self.workspace_root = os.path.abspath(workspace_root or os.getcwd())
        self.skill_dirs = (
            skill_dirs
            if skill_dirs is not None
            else [".agents", ".agents/skills", "skills"]
        )
        self.skills: dict[str, Skill] = {}
        self.active_skills: dict[str, Skill] = {}
        self.reload_had_errors = False
        self.reload()

    def _load_skill_file(self, name: str, file_path: str) -> Skill:
        """Parse a skill definition, retaining legacy Markdown support."""
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()
        lines = content.splitlines()
        if lines and lines[0].strip() == "---":
            skill_name, description = _skill_metadata(lines, name)
        else:
            skill_name = name
            description = next(
                (
                    line.strip()
                    for line in lines
                    if line.strip() and not line.startswith("#")
                ),
                f"Skill: {name}",
            )
        return Skill(
            name=skill_name,
            description=description,
            path=os.path.relpath(file_path, self.workspace_root),
            content=content,
        )

    def _load_directory(self, directory: str) -> tuple[dict[str, Skill], bool]:
        """Load a discovery layer and report malformed or unreadable files."""
        skills: dict[str, Skill] = {}
        try:
            entries = sorted(os.listdir(directory))
        except FileNotFoundError as error:
            if not os.path.islink(directory):
                return skills, False
            logger.warning("Cannot list skill directory %s: %s", directory, error)
            return skills, True
        except OSError as error:
            logger.warning("Cannot list skill directory %s: %s", directory, error)
            return skills, True
        candidates = [
            (os.path.basename(directory), os.path.join(directory, "SKILL.md"))
        ]
        candidates.extend(
            (entry, os.path.join(directory, entry, "SKILL.md"))
            for entry in entries
            if os.path.isdir(os.path.join(directory, entry))
        )
        had_errors = False
        for name, path in candidates:
            try:
                if not _is_skill_file(path):
                    continue
                skill = self._load_skill_file(name, path)
            except (OSError, UnicodeError, ValueError) as error:
                logger.warning("Cannot load skill %s: %s", path, error)
                had_errors = True
                continue
            skills[skill.name] = skill
        return skills, had_errors

    def reload(self) -> dict[str, Skill]:
        """Reload skills, refreshing active definitions only from the same path."""
        active_paths = {skill.path for skill in self.active_skills.values()}
        definitions: dict[str, Skill] = {}
        self.reload_had_errors = False
        for directory in self.skill_dirs:
            layer, had_errors = self._load_directory(
                os.path.normpath(os.path.join(self.workspace_root, directory))
            )
            if had_errors:
                if definitions:
                    logger.warning(
                        "Discarding lower-priority skills because %s has errors",
                        directory,
                    )
                definitions.clear()
                self.reload_had_errors = True
            definitions.update(layer)

        self.skills.clear()
        self.skills.update(definitions)
        for skill in definitions.values():
            for alias in (skill.name.replace(" ", "-"), skill.name.replace("-", " ")):
                if alias in self.skills and self.skills[alias].name != skill.name:
                    logger.warning(
                        "Skill alias %r is ambiguous; keeping %s",
                        alias,
                        self.skills[alias].name,
                    )
                    continue
                self.skills[alias] = skill
        self.active_skills = {
            skill.name: skill
            for skill in definitions.values()
            if skill.path in active_paths
        }
        return self.skills

    def list_skills(self) -> list[Skill]:
        """Return each discovered skill once."""
        return list({skill.name: skill for skill in self.skills.values()}.values())

    def get_skill(self, name: str) -> Skill | None:
        """Find a skill by its name or a space/dash variant."""
        return self.skills.get(name)

    def activate_skill(self, name: str) -> Skill | None:
        """Activate a skill for inclusion in system instructions."""
        skill = self.get_skill(name)
        if skill:
            self.active_skills[skill.name] = skill
        return skill

    def deactivate_skill(self, name: str) -> bool:
        """Deactivate a currently active skill."""
        skill = self.get_skill(name)
        if skill and skill.name in self.active_skills:
            del self.active_skills[skill.name]
            return True
        return False

    def get_activated_instructions(self) -> str:
        """Render instructions for all currently activated skills."""
        return "\n\n".join(
            f'<activated_skill name="{skill.name}">\n{skill.content}\n</activated_skill>'
            for skill in self.active_skills.values()
        )
