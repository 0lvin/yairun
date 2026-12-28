"""Discover and activate workspace-defined skills."""

import os
from dataclasses import dataclass


@dataclass
class Skill:
    """Describe a skill loaded from a workspace SKILL.md file."""

    name: str
    description: str
    path: str
    content: str


class SkillManager:
    """
    Manages discovery, loading, reloading, and activation of skills from designated skill directories.
    """

    def __init__(
        self,
        workspace_root: str | None = None,
        skill_dirs: list[str] | None = None,
    ):
        """Initialize a skill manager and discover available skills."""
        self.workspace_root = os.path.abspath(workspace_root or os.getcwd())
        self.skill_dirs = skill_dirs or [".agents", ".agents/skills", "skills"]
        self.skills: dict[str, Skill] = {}
        self.active_skills: dict[str, Skill] = {}
        self.reload()

    def reload(self) -> dict[str, Skill]:
        """
        Discovers and reloads all skills from disk across designated skill directories.
        """
        self.skills.clear()
        for d in self.skill_dirs:
            abs_dir = os.path.normpath(os.path.join(self.workspace_root, d))
            if not os.path.exists(abs_dir) or not os.path.isdir(abs_dir):
                continue

            # Check if abs_dir itself contains SKILL.md
            skill_file = os.path.join(abs_dir, "SKILL.md")
            if os.path.isfile(skill_file):
                skill_name = os.path.basename(abs_dir)
                skill = self._load_skill_file(skill_name, skill_file)
                if skill:
                    self._register_skill(skill)

            # Check subdirectories in abs_dir for SKILL.md
            try:
                for entry in sorted(os.listdir(abs_dir)):
                    entry_path = os.path.join(abs_dir, entry)
                    if os.path.isdir(entry_path):
                        sf = os.path.join(entry_path, "SKILL.md")
                        if os.path.isfile(sf):
                            skill = self._load_skill_file(entry, sf)
                            if skill:
                                self._register_skill(skill)
            except Exception:
                pass

        return self.skills

    def _register_skill(self, skill: Skill):
        """Register name variants that can be used to retrieve a skill."""
        self.skills[skill.name] = skill
        self.skills[skill.name.replace(" ", "-")] = skill
        self.skills[skill.name.replace("-", " ")] = skill

    def _load_skill_file(self, name: str, file_path: str) -> Skill | None:
        """Parse skill metadata and instructions from a Markdown file."""
        try:
            with open(file_path, "r", encoding="utf-8") as f:
                content = f.read()

            skill_name = name
            description = f"Skill: {name}"

            # Parse YAML frontmatter if present (agentskills.io spec)
            lines = content.splitlines()
            if lines and lines[0].strip() == "---":
                frontmatter_lines = []
                body_start_idx = -1
                for idx, line in enumerate(lines[1:], start=1):
                    if line.strip() == "---":
                        body_start_idx = idx + 1
                        break
                    frontmatter_lines.append(line)

                if body_start_idx != -1:
                    for fl in frontmatter_lines:
                        if ":" in fl:
                            key, val = fl.split(":", 1)
                            key = key.strip().lower()
                            val = val.strip().strip("\"'")
                            if key == "name":
                                skill_name = val
                            elif key == "description":
                                description = val

            # Fallback parsing for description if not in frontmatter
            if description.startswith("Skill: "):
                for line in lines:
                    if (
                        line.strip()
                        and not line.startswith("#")
                        and not line.startswith("---")
                    ):
                        description = line.strip()
                        break
                    elif line.lower().startswith("description:"):
                        description = line.split(":", 1)[1].strip()
                        break

            rel_path = os.path.relpath(file_path, self.workspace_root)
            return Skill(
                name=skill_name, description=description, path=rel_path, content=content
            )
        except Exception:
            return None

    def list_skills(self) -> list[Skill]:
        """Return each discovered skill once in display form."""
        seen = set()
        unique = []
        for s in self.skills.values():
            if s.name not in seen:
                seen.add(s.name)
                unique.append(s)
        return unique

    def get_skill(self, name: str) -> Skill | None:
        """Find a skill by its name or a space/dash variant."""
        skill = self.skills.get(name)
        if not skill:
            skill = self.skills.get(name.replace("-", " "))
        if not skill:
            skill = self.skills.get(name.replace(" ", "-"))
        return skill

    def activate_skill(self, name: str) -> Skill | None:
        """Activate a skill for inclusion in system instructions."""
        skill = self.get_skill(name)
        if skill:
            self.active_skills[skill.name] = skill
        return skill

    def get_activated_instructions(self) -> str:
        """Render instructions for all currently activated skills."""
        if not self.active_skills:
            return ""
        blocks = []
        for skill in self.active_skills.values():
            blocks.append(
                f'<activated_skill name="{skill.name}">\n{skill.content}\n</activated_skill>'
            )
        return "\n\n".join(blocks)
