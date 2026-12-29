"""Discover and activate agent profiles."""

import json
import logging
import os
import re
from dataclasses import dataclass

logger = logging.getLogger(__name__)


@dataclass
class Agent:
    """Describe an agent loaded from a Markdown file."""

    name: str
    description: str
    path: str
    content: str
    id: str


def _frontmatter_value(key: str, value: str) -> str:
    """Decode a simple quoted frontmatter value."""
    if value.startswith('"'):
        try:
            decoded = json.loads(value)
        except json.JSONDecodeError as error:
            raise ValueError(f"invalid quoted value for {key}") from error
        if not isinstance(decoded, str):
            raise ValueError(f"{key} must be a string")
        return decoded
    if value.startswith("'"):
        if len(value) < 2 or not value.endswith("'"):
            raise ValueError(f"invalid quoted value for {key}")
        return value[1:-1]
    return value


def _parse_frontmatter(content: str) -> tuple[dict[str, str], list[str]]:
    """Parse the supported simple frontmatter and return the body lines."""
    lines = content.splitlines()
    metadata: dict[str, str] = {}
    if not lines or lines[0].strip() != "---":
        return metadata, lines
    try:
        end = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
    except StopIteration:
        raise ValueError("unclosed frontmatter") from None
    for line in lines[1:end]:
        if not line.strip():
            continue
        key, separator, value = line.partition(":")
        key, value = key.strip().lower(), value.strip()
        if (
            not separator
            or not re.fullmatch(r"[a-z][a-z0-9-]*", key)
            or key in metadata
        ):
            raise ValueError(f"invalid or duplicate frontmatter entry: {line!r}")
        metadata[key] = _frontmatter_value(key, value)
    return metadata, lines[end + 1 :]


def _profile_file(directory: str, entry: str) -> tuple[str, str, str | None] | None:
    """Find a profile and optional config for a directory entry."""
    entry_path = os.path.join(directory, entry)
    if os.path.isfile(entry_path) and entry.endswith(".md"):
        return entry_path, entry[:-3], None
    if os.path.isdir(entry_path):
        for filename in ("agent.md", f"{entry}.md"):
            path = os.path.join(entry_path, filename)
            if os.path.isfile(path):
                return path, entry, os.path.join(entry_path, "config.json")
    return None


class AgentManager:
    """Discover agent profiles and manage the active session role."""

    def __init__(
        self,
        workspace_root: str | None = None,
        agent_dirs: list[str] | None = None,
        include_global_agents: bool = False,
    ):
        """Initialize an agent manager and discover available agents."""
        self.workspace_root = os.path.abspath(workspace_root or os.getcwd())
        self.agent_dirs = (
            agent_dirs if agent_dirs is not None else [".agents/agents", "agents"]
        )
        self.include_global_agents = include_global_agents
        self.agents: dict[str, Agent] = {}
        self.active_agents: dict[str, Agent] = {}
        self.reload_had_errors = False
        self.reload()

    def _load_directory(self, directory: str) -> tuple[dict[str, Agent | None], bool]:
        """Load a single profile layer and report whether it had errors."""
        profiles: dict[str, Agent | None] = {}
        if not os.path.isdir(directory):
            return profiles, False
        try:
            entries = sorted(os.listdir(directory))
        except OSError as error:
            logger.warning("Cannot list agent directory %s: %s", directory, error)
            return profiles, True
        had_errors = False
        for entry in entries:
            profile = _profile_file(directory, entry)
            if profile is None:
                continue
            path, name, config_path = profile
            try:
                agent, enabled = self._load_agent_file(name, path, config_path)
            except (OSError, UnicodeError, ValueError) as error:
                logger.warning("Cannot load agent profile %s: %s", path, error)
                had_errors = True
                continue
            profiles[agent.id] = agent if enabled else None
        return profiles, had_errors

    def reload(self) -> dict[str, Agent]:
        """Reload profiles, with workspace definitions overriding global IDs."""
        active_paths = {agent.id: agent.path for agent in self.active_agents.values()}
        profiles: dict[str, Agent | None] = {}
        directories = []
        if self.include_global_agents:
            directories.append(os.path.expanduser("~/.agents/agents"))
        directories.extend(
            os.path.join(self.workspace_root, d) for d in self.agent_dirs
        )
        self.reload_had_errors = False
        for directory in directories:
            layer, had_errors = self._load_directory(directory)
            if had_errors:
                if profiles:
                    logger.warning(
                        "Discarding lower-priority agent profiles because %s has errors",
                        directory,
                    )
                profiles.clear()
                self.reload_had_errors = True
            profiles.update(layer)
        self.agents.clear()
        for agent in profiles.values():
            if agent is not None:
                self.agents[agent.id] = agent
        for agent in profiles.values():
            if agent is None:
                continue
            for alias in (
                agent.name,
                agent.name.replace(" ", "-"),
                agent.name.replace("-", " "),
            ):
                if alias in self.agents and self.agents[alias].id != agent.id:
                    logger.warning(
                        "Agent alias %r is ambiguous; keeping %s",
                        alias,
                        self.agents[alias].id,
                    )
                    continue
                self.agents[alias] = agent
        self.active_agents = {
            agent.name: agent
            for agent in profiles.values()
            if agent is not None and active_paths.get(agent.id) == agent.path
        }
        return self.agents

    def _load_agent_file(
        self, name: str, file_path: str, config_path: str | None
    ) -> tuple[Agent, bool]:
        """Parse the supported simple-frontmatter profile subset."""
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()
        metadata, body = _parse_frontmatter(content)

        unsupported = metadata.keys() - {
            "id",
            "name",
            "description",
            "enabled",
            "role",
            "connection-type",
        }
        if unsupported:
            raise ValueError(f"unsupported settings: {', '.join(sorted(unsupported))}")
        if metadata.get("role", "delegation-target") != "delegation-target":
            raise ValueError("only role: delegation-target is supported")
        if metadata.get("connection-type", "internal") != "internal":
            raise ValueError("only connection-type: internal is supported")
        enabled = metadata.get("enabled", "true").lower()
        if enabled not in {"true", "false"}:
            raise ValueError("enabled must be true or false")
        agent_id = metadata.get("id", name)
        agent_name = metadata.get("name", name)
        if not agent_id.strip() or not agent_name.strip():
            raise ValueError("id and name must not be empty")
        if enabled == "true" and config_path and os.path.isfile(config_path):
            with open(config_path, "r", encoding="utf-8") as f:
                config = json.load(f)
            if not isinstance(config, dict) or config:
                raise ValueError("agent config.json settings are not supported")
        description = metadata.get("description") or next(
            (
                line.strip()
                for line in body
                if line.strip() and not line.startswith("#")
            ),
            f"Agent: {name}",
        )
        return (
            Agent(
                name=agent_name,
                description=description,
                path=os.path.relpath(file_path, self.workspace_root),
                content=content,
                id=agent_id,
            ),
            enabled == "true",
        )

    def list_agents(self) -> list[Agent]:
        """Return each discovered agent once."""
        return list({agent.id: agent for agent in self.agents.values()}.values())

    def get_agent(self, name: str) -> Agent | None:
        """Find an agent by ID, name, or space/dash variant."""
        return self.agents.get(name)

    def activate_agent(self, name: str) -> Agent | None:
        """Replace the active session role with the selected profile."""
        agent = self.get_agent(name)
        if agent:
            self.active_agents = {agent.name: agent}
        return agent

    def deactivate_agent(self, name: str) -> bool:
        """Deactivate a currently active profile."""
        agent = self.get_agent(name)
        if (
            agent
            and agent.name in self.active_agents
            and self.active_agents[agent.name].id == agent.id
        ):
            del self.active_agents[agent.name]
            return True
        return False

    def get_activated_instructions(self) -> str:
        """Render instructions for the active session role."""
        return "\n\n".join(
            f'<activated_agent name="{agent.name}">\n{agent.content}\n</activated_agent>'
            for agent in self.active_agents.values()
        )

    def get_global_agent_instructions(self) -> str:
        """Load workspace-wide agent instructions."""
        instructions = []
        for path in (
            os.path.join(self.workspace_root, ".agents", "AGENTS.md"),
            os.path.join(self.workspace_root, "AGENTS.md"),
        ):
            if os.path.isfile(path):
                try:
                    with open(path, "r", encoding="utf-8") as f:
                        content = f.read().strip()
                    if content:
                        instructions.append(content)
                except (OSError, UnicodeError) as error:
                    logger.warning("Cannot read agent instructions %s: %s", path, error)
        return "\n\n".join(instructions)
