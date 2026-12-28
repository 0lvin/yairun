"""Discover and activate workspace-defined AI agent instructions."""

import os
from dataclasses import dataclass


@dataclass
class Agent:
    """Describe an agent loaded from a workspace Markdown file."""

    name: str
    description: str
    path: str
    content: str


class AgentManager:
    """
    Manages discovery, loading, reloading, and activation of sub-agents
    from designated agent directories (e.g. .agents/agents/*.md or .agents/agents/*/agent.md)
    following the dotagentsprotocol.com specification.
    """

    def __init__(
        self,
        workspace_root: str | None = None,
        agent_dirs: list[str] | None = None,
    ):
        """Initialize an agent manager and discover available agents."""
        self.workspace_root = os.path.abspath(workspace_root or os.getcwd())
        self.agent_dirs = agent_dirs or [".agents/agents", "agents"]
        self.agents: dict[str, Agent] = {}
        self.active_agents: dict[str, Agent] = {}
        self.reload()

    def reload(self) -> dict[str, Agent]:
        """
        Discovers and reloads all agents from disk across designated agent directories.
        """
        self.agents.clear()
        for d in self.agent_dirs:
            abs_dir = os.path.normpath(os.path.join(self.workspace_root, d))
            if not os.path.exists(abs_dir) or not os.path.isdir(abs_dir):
                continue

            try:
                for entry in sorted(os.listdir(abs_dir)):
                    entry_path = os.path.join(abs_dir, entry)
                    if os.path.isfile(entry_path) and entry.endswith(".md"):
                        agent_name = entry[:-3]
                        agent = self._load_agent_file(agent_name, entry_path)
                        if agent:
                            self._register_agent(agent)
                    elif os.path.isdir(entry_path):
                        for filename in ["agent.md", f"{entry}.md"]:
                            af = os.path.join(entry_path, filename)
                            if os.path.isfile(af):
                                agent = self._load_agent_file(entry, af)
                                if agent:
                                    self._register_agent(agent)
                                    break
            except Exception:
                pass

        return self.agents

    def _register_agent(self, agent: Agent):
        """Register name variants that can be used to retrieve an agent."""
        self.agents[agent.name] = agent
        self.agents[agent.name.replace(" ", "-")] = agent
        self.agents[agent.name.replace("-", " ")] = agent

    def _load_agent_file(self, name: str, file_path: str) -> Agent | None:
        """Parse an agent definition from a Markdown file."""
        try:
            with open(file_path, "r", encoding="utf-8") as f:
                content = f.read()

            agent_name = name
            description = f"Agent: {name}"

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
                                agent_name = val
                            elif key == "description":
                                description = val

            if description.startswith("Agent: "):
                for line in lines:
                    if (
                        line.strip()
                        and not line.startswith("#")
                        and not line.startswith("---")
                    ):
                        description = line.strip()
                        break
                    if line.lower().startswith("description:"):
                        description = line.split(":", 1)[1].strip()
                        break

            rel_path = os.path.relpath(file_path, self.workspace_root)
            return Agent(
                name=agent_name, description=description, path=rel_path, content=content
            )
        except Exception:
            return None

    def list_agents(self) -> list[Agent]:
        """Return each discovered agent once in display form."""
        seen = set()
        unique = []
        for a in self.agents.values():
            if a.name not in seen:
                seen.add(a.name)
                unique.append(a)
        return unique

    def get_agent(self, name: str) -> Agent | None:
        """Find an agent by its name or a space/dash variant."""
        agent = self.agents.get(name)
        if not agent:
            agent = self.agents.get(name.replace("-", " "))
        if not agent:
            agent = self.agents.get(name.replace(" ", "-"))
        return agent

    def activate_agent(self, name: str) -> Agent | None:
        """Activate an agent for inclusion in system instructions."""
        agent = self.get_agent(name)
        if agent:
            self.active_agents[agent.name] = agent
        return agent

    def get_activated_instructions(self) -> str:
        """Render instructions for all currently activated agents."""
        if not self.active_agents:
            return ""
        blocks = []
        for agent in self.active_agents.values():
            blocks.append(
                f'<activated_agent name="{agent.name}">\n{agent.content}\n</activated_agent>'
            )
        return "\n\n".join(blocks)

    def get_global_agent_instructions(self) -> str:
        """
        Discovers and loads global agent instructions from .agents/AGENTS.md
        or AGENTS.md in the workspace.
        """
        candidate_paths = [
            os.path.join(self.workspace_root, ".agents", "AGENTS.md"),
            os.path.join(self.workspace_root, "AGENTS.md"),
        ]
        instructions = []
        for path in candidate_paths:
            if os.path.isfile(path):
                try:
                    with open(path, "r", encoding="utf-8") as f:
                        content = f.read().strip()
                        if content:
                            instructions.append(content)
                except Exception:
                    pass
        return "\n\n".join(instructions)
