"""Gemini API client with workspace tools, skills, and agent support."""

import fnmatch
import io
import json
import logging
import os
import pathlib
import re
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from .agents import AgentManager
from .aiml import AIMLManager
from .code_tools import (
    CodeToolError,
    compare_files,
    find_code_duplicates,
    list_code_blocks,
    restore_comments,
)
from .skills import SkillManager

logger = logging.getLogger(__name__)


@dataclass
class _HttpResponse:
    """Normalized HTTP response used by the Gemini request loop."""

    status_code: int
    headers: Mapping[str, str]
    body: bytes
    url: str

    @property
    def text(self) -> str:
        """Decode the response body as UTF-8."""
        return self.body.decode("utf-8", errors="replace")

    def json(self) -> Any:
        """Parse the response body as JSON."""
        return json.loads(self.text)

    def raise_for_status(self) -> None:
        """Raise urllib's standard HTTP error for unsuccessful responses."""
        if self.status_code >= 400:
            raise urllib.error.HTTPError(
                self.url,
                self.status_code,
                self.text,
                self.headers,
                io.BytesIO(self.body),
            )


HttpTransport = Callable[[urllib.request.Request], tuple[int, Mapping[str, str], bytes]]


TOOLS = {
    "functionDeclarations": [
        {
            "name": "compare_files",
            "description": "Compare two text files exactly and after optional comment and whitespace normalization.",
            "parameters": {
                "type": "object",
                "properties": {
                    "reference_path": {
                        "type": "string",
                        "description": "Reference file path relative to workspace root.",
                    },
                    "candidate_path": {
                        "type": "string",
                        "description": "Candidate file path relative to workspace root.",
                    },
                    "ignore_comments": {
                        "type": "boolean",
                        "description": "Ignore C/C++/ASL or Python comments before comparison.",
                    },
                    "ignore_whitespace": {
                        "type": "boolean",
                        "description": "Collapse whitespace before comparison.",
                    },
                    "language": {
                        "type": "string",
                        "description": "Optional syntax: auto, plain, python, c, cpp, h, hpp, or asl.",
                    },
                },
                "required": ["reference_path", "candidate_path"],
            },
        },
        {
            "name": "find_code_duplicates",
            "description": "Find workspace text files with content equal to a reference after optional comment and whitespace normalization.",
            "parameters": {
                "type": "object",
                "properties": {
                    "reference_path": {
                        "type": "string",
                        "description": "Reference file path relative to workspace root.",
                    },
                    "dir_path": {
                        "type": "string",
                        "description": "Directory to scan relative to workspace root.",
                    },
                    "ignore_comments": {
                        "type": "boolean",
                        "description": "Ignore source comments before matching.",
                    },
                    "ignore_whitespace": {
                        "type": "boolean",
                        "description": "Ignore formatting whitespace before matching.",
                    },
                    "language": {
                        "type": "string",
                        "description": "Optional syntax: auto, plain, python, c, cpp, h, hpp, or asl.",
                    },
                    "limit": {
                        "type": "integer",
                        "description": "Maximum number of matching files to return (1-1000).",
                    },
                },
                "required": ["reference_path"],
            },
        },
        {
            "name": "list_code_blocks",
            "description": "List balanced brace blocks in C-like source with headers, line ranges, source offsets, and normalized hashes.",
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {
                        "type": "string",
                        "description": "C-like source file relative to workspace root.",
                    },
                    "language": {
                        "type": "string",
                        "description": "Optional C-like syntax: c, cpp, h, hpp, or asl.",
                    },
                    "limit": {
                        "type": "integer",
                        "description": "Maximum number of blocks to return (1-1000).",
                    },
                },
                "required": ["file_path"],
            },
        },
        {
            "name": "restore_comments",
            "description": "Restore comments and formatting from a C-like reference into uniquely equivalent whole files or top-level blocks. Dry-run by default.",
            "parameters": {
                "type": "object",
                "properties": {
                    "reference_path": {
                        "type": "string",
                        "description": "C-like reference file containing preferred comments.",
                    },
                    "candidate_path": {
                        "type": "string",
                        "description": "C-like candidate file to inspect or update.",
                    },
                    "dry_run": {
                        "type": "boolean",
                        "description": "Preview changes without modifying the candidate (defaults to true).",
                    },
                    "language": {
                        "type": "string",
                        "description": "Optional C-like syntax: c, cpp, h, hpp, or asl.",
                    },
                },
                "required": ["reference_path", "candidate_path"],
            },
        },
        {
            "name": "edit_file",
            "description": "Replace text within a file in the workspace (optionally restricted to start_line and end_line).",
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {
                        "type": "string",
                        "description": "Path to the file to modify relative to workspace root.",
                    },
                    "old_string": {
                        "type": "string",
                        "description": "The exact literal text to replace.",
                    },
                    "new_string": {
                        "type": "string",
                        "description": "The exact literal text to replace old_string with.",
                    },
                    "allow_multiple": {
                        "type": "boolean",
                        "description": "If true, replace all occurrences of old_string. If false, fails if not exactly one occurrence is found.",
                    },
                    "start_line": {
                        "type": "integer",
                        "description": "Optional 1-based line number to start editing within.",
                    },
                    "end_line": {
                        "type": "integer",
                        "description": "Optional 1-based line number to end editing within (inclusive).",
                    },
                },
                "required": ["file_path", "old_string", "new_string"],
            },
        },
        {
            "name": "apply_patch",
            "description": "Apply SEARCH/REPLACE block patches or unified diffs to one or more files in the workspace.",
            "parameters": {
                "type": "object",
                "properties": {
                    "patch_content": {
                        "type": "string",
                        "description": "Patch content containing file targets and SEARCH/REPLACE blocks or unified diff.",
                    }
                },
                "required": ["patch_content"],
            },
        },
        {
            "name": "read_file",
            "description": "Read the contents of a file in the workspace on demand (optionally with start_line and end_line).",
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {
                        "type": "string",
                        "description": "Path to the file to read relative to workspace root.",
                    },
                    "start_line": {
                        "type": "integer",
                        "description": "Optional 1-based line number to start reading from.",
                    },
                    "end_line": {
                        "type": "integer",
                        "description": "Optional 1-based line number to end reading at (inclusive).",
                    },
                },
                "required": ["file_path"],
            },
        },
        {
            "name": "write_file",
            "description": "Write complete content to a file in the workspace, creating missing parent directories.",
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {
                        "type": "string",
                        "description": "Path to the file to write relative to workspace root.",
                    },
                    "content": {
                        "type": "string",
                        "description": "The complete content to write into the file.",
                    },
                },
                "required": ["file_path", "content"],
            },
        },
        {
            "name": "list_directory",
            "description": "List the names of files and subdirectories directly within a specified directory path.",
            "parameters": {
                "type": "object",
                "properties": {
                    "dir_path": {
                        "type": "string",
                        "description": "Path to the directory to list relative to workspace root (defaults to '.').",
                    }
                },
                "required": [],
            },
        },
        {
            "name": "search_files",
            "description": "Search for a regular expression pattern within file contents in the workspace (optionally with limit, offset, and ignore_files).",
            "parameters": {
                "type": "object",
                "properties": {
                    "pattern": {
                        "type": "string",
                        "description": "Regular expression pattern to search for within file contents.",
                    },
                    "dir_path": {
                        "type": "string",
                        "description": "Optional subdirectory to search within relative to workspace root.",
                    },
                    "limit": {
                        "type": "integer",
                        "description": "Optional maximum number of matches to return (defaults to 100).",
                    },
                    "offset": {
                        "type": "integer",
                        "description": "Optional 0-based offset of matches to start returning from (defaults to 0).",
                    },
                    "ignore_files": {
                        "type": "boolean",
                        "description": "Optional boolean to ignore files mentioned in .gitignore and in .git folder (defaults to true).",
                    },
                },
                "required": ["pattern"],
            },
        },
        {
            "name": "run_shell_command",
            "description": "Execute a given shell command in the workspace.",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {
                        "type": "string",
                        "description": "Exact bash command to execute.",
                    }
                },
                "required": ["command"],
            },
        },
        {
            "name": "execute_script",
            "description": "Execute a script file (Python or shell script) in the workspace.",
            "parameters": {
                "type": "object",
                "properties": {
                    "script_path": {
                        "type": "string",
                        "description": "Path to the script file relative to workspace root.",
                    },
                    "args": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Optional command-line arguments to pass to the script.",
                    },
                },
                "required": ["script_path"],
            },
        },
        {
            "name": "activate_skill",
            "description": "Activate a specialized skill by name to load its instructions and capabilities into the session context.",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {
                        "type": "string",
                        "description": "The name of the skill to activate (e.g. 'agent', 'skill-name').",
                    }
                },
                "required": ["name"],
            },
        },
        {
            "name": "activate_agent",
            "description": "Replace the active session role with an agent profile. This does not delegate a task.",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {
                        "type": "string",
                        "description": "The name of the agent to activate (e.g. 'codebase-investigator').",
                    }
                },
                "required": ["name"],
            },
        },
        {
            "name": "delegate_agent",
            "description": "Run a task with an agent profile in a separate, text-only conversation. The agent has no tools or access to the parent conversation.",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Agent name or ID."},
                    "task": {
                        "type": "string",
                        "description": "Complete task and any context needed by the agent.",
                    },
                },
                "required": ["name", "task"],
            },
        },
        {
            "name": "investigate_codebase",
            "description": "Investigate a codebase problem, bug root-cause, or architectural question using the codebase_investigator agent, returning a structured summary report.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "The investigation query, bug description, or architectural question.",
                    }
                },
                "required": ["query"],
            },
        },
    ]
}


def _validate_function_arguments(name: str, args: Any, parameters: dict) -> str | None:
    """Validate function arguments against the declared tool schema."""
    if not isinstance(args, dict):
        return f"Arguments for {name} must be an object."
    missing = [key for key in parameters["required"] if key not in args]
    if missing:
        return f"Missing required arguments for {name}: {', '.join(missing)}"
    unknown = [key for key in args if key not in parameters["properties"]]
    if unknown:
        return f"Unexpected arguments for {name}: {', '.join(unknown)}"
    types = {"string": str, "integer": int, "boolean": bool, "array": list}
    for key, schema in parameters["properties"].items():
        if key not in args:
            continue
        value = args[key]
        expected = schema["type"]
        if not isinstance(value, types[expected]) or (
            expected == "integer" and isinstance(value, bool)
        ):
            return f"Argument {key} for {name} must be {expected}."
        if expected == "array" and not all(isinstance(item, str) for item in value):
            return f"Argument {key} for {name} must contain strings."
    return None


def _load_gitignore(workspace_root: str) -> list[str]:
    patterns = []
    gitignore_path = os.path.join(workspace_root, ".gitignore")
    if os.path.exists(gitignore_path):
        try:
            with open(gitignore_path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line and not line.startswith("#"):
                        patterns.append(line)
        except Exception:
            pass
    return patterns


def _is_ignored(rel_path: str, patterns: list[str]) -> bool:
    parts = pathlib.Path(rel_path).parts

    # Always ignore .git folder and its contents
    if ".git" in parts or any(p.startswith(".git") for p in parts):
        return True

    for pat in patterns:
        clean_pat = pat.rstrip("/")
        if not clean_pat:
            continue

        if "/" not in clean_pat:
            if fnmatch.fnmatch(os.path.basename(rel_path), clean_pat):
                return True
            if any(fnmatch.fnmatch(part, clean_pat) for part in parts):
                return True
        else:
            if clean_pat.startswith("/"):
                match_pat = clean_pat[1:]
            else:
                match_pat = clean_pat

            if fnmatch.fnmatch(rel_path, match_pat) or fnmatch.fnmatch(
                rel_path, "*/" + match_pat
            ):
                return True
            path_obj = pathlib.Path(rel_path)
            for parent in path_obj.parents:
                if str(parent) != "." and (
                    fnmatch.fnmatch(str(parent), match_pat)
                    or fnmatch.fnmatch(parent.name, clean_pat)
                ):
                    return True
    return False


class GeminiClient:
    """
    A minimal, robust Python client for the Google Gemini API built with urllib.

    Features:
    - Synchronous generation with Gemini models (default: gemini-3.5-flash-lite).
    - '@' file mention support (@filename) with automatic workspace safety validation.
    - Intelligent rate-limit handling (429 / RESOURCE_EXHAUSTED) supporting Retry-After headers,
      error details (retryDelay), and fallback exponential backoff.
    """

    DEFAULT_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
    DEFAULT_MODEL = "gemini-3.5-flash-lite"
    # DEFAULT_MODEL = "gemini-4-hydrogen"

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        base_url: str | None = None,
        timeout: float = 30.0,
        max_retries: int = 3,
        initial_backoff: float = 1.0,
        transport: HttpTransport | None = None,
        workspace_root: str | None = None,
        temp_dir: str | None = None,
        thoughts: bool = False,
        thinking_level: str | int | None = None,
        thinkingLevel: str | int | None = None,
        include_global_agents: bool = False,
        ephemeral_pruning: bool = True,
        keep_recent_tool_turns: int = 2,
    ):
        """
        Initialize the Gemini client.

        Args:
            api_key: Optional Google Gemini API key. If not provided, checks
                GEMINI_API_KEY or GOOGLE_API_KEY; without a key only AIML is used.
            model: Model name to use (defaults to gemini-3.5-flash-lite).
            base_url: Base URL for Gemini API (defaults to v1beta endpoint).
            timeout: Request timeout in seconds.
            max_retries: Maximum number of retry attempts for rate-limit errors.
            initial_backoff: Initial backoff duration in seconds for fallback retries.
            transport: Optional request callable (useful for mocking during tests).
            workspace_root: Root directory for resolving @file mentions securely.
            thoughts: Whether to enable returning/showing model thoughts/reasoning.
            thinking_level: Thinking level for model reasoning (e.g. LOW, MEDIUM, HIGH or budget).
            include_global_agents: Discover profiles under ~/.agents/agents.
            ephemeral_pruning: Whether to prune older tool outputs to save context tokens.
            keep_recent_tool_turns: Number of recent tool response turns to keep raw.
        """
        self.api_key = (
            api_key or os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
        )
        self.model = model or self.DEFAULT_MODEL
        self.base_url = base_url or self.DEFAULT_BASE_URL
        self.timeout = timeout
        self.max_retries = max_retries
        self.initial_backoff = initial_backoff
        self.workspace_root = os.path.abspath(workspace_root or os.getcwd())
        self.temp_dir = temp_dir or os.getenv("YAIRUN_TEMP_DIR") or "/tmp"
        self.thoughts = thoughts
        self.thinking_level = (
            thinking_level if thinking_level is not None else thinkingLevel
        )
        self.ephemeral_pruning = ephemeral_pruning
        self.keep_recent_tool_turns = keep_recent_tool_turns
        self.skill_manager = SkillManager(workspace_root=self.workspace_root)
        self.agent_manager = AgentManager(
            workspace_root=self.workspace_root,
            include_global_agents=include_global_agents,
        )
        self.aiml_manager = AIMLManager(workspace_root=self.workspace_root)
        self.history: list[dict[str, Any]] = []
        self._transport = transport

    def _post_json(
        self, url: str, params: Mapping[str, str], payload: dict[str, Any]
    ) -> _HttpResponse:
        """Send a JSON POST request with urllib or the configured test transport."""
        request_url = f"{url}?{urllib.parse.urlencode(params)}"
        request = urllib.request.Request(
            request_url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )

        if self._transport is not None:
            status_code, headers, body = self._transport(request)
            return _HttpResponse(
                status_code,
                headers,
                body,
                request_url,
            )

        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as raw_response:
                return _HttpResponse(
                    raw_response.status,
                    raw_response.headers,
                    raw_response.read(),
                    request_url,
                )
        except urllib.error.HTTPError as error:
            return _HttpResponse(
                error.code,
                error.headers,
                error.read(),
                request_url,
            )

    def _build_system_instruction(self, system_instruction: str | None = None) -> str:
        """
        Builds the system instruction, announcing the built-in tool capabilities,
        available skills, available agents, and activated components to the model.
        """
        tool_announcement = (
            "System Tool Capability: You have access to built-in tools for file system and execution: "
            "'read_file', 'write_file', 'edit_file', 'apply_patch', 'list_directory', 'search_files', 'compare_files', 'find_code_duplicates', 'list_code_blocks', 'restore_comments', 'run_shell_command', 'execute_script', 'activate_skill', 'activate_agent', 'delegate_agent', and 'investigate_codebase'. "
            "You can call these functions to work in the workspace, activate instructions, or delegate a text-only task."
        )
        parts = [tool_announcement]

        global_agent_instructions = self.agent_manager.get_global_agent_instructions()
        if global_agent_instructions:
            parts.append(global_agent_instructions)

        available_skills = self.skill_manager.list_skills()
        if available_skills:
            skill_summaries = ", ".join(
                [f"'{s.name}' ({s.description})" for s in available_skills]
            )
            parts.append(
                f"Available Skills in Workspace: {skill_summaries}. Use activate_skill(name) to activate any skill."
            )

        available_agents = self.agent_manager.list_agents()
        if available_agents:
            agent_summaries = ", ".join(
                [f"'{a.name}' (ID: {a.id}; {a.description})" for a in available_agents]
            )
            parts.append(
                f"Available Agent Profiles: {agent_summaries}. Use activate_agent(name) to replace the session role, or delegate_agent(name, task) for a separate text-only task; include all necessary context."
            )

        activated_skills = self.skill_manager.get_activated_instructions()
        if activated_skills:
            parts.append(activated_skills)

        activated_agents = self.agent_manager.get_activated_instructions()
        if activated_agents:
            parts.append(activated_agents)

        if system_instruction:
            parts.append(system_instruction)

        return "\n\n".join(parts)

    def _execute_activate_skill(self, name: str) -> dict[str, Any]:
        """Activate a skill for the session."""
        if not isinstance(name, str) or not name.strip():
            return {"error": "Skill name must be a non-empty string."}
        print(f"[Tool Execution: activate_skill('{name}')]")
        skill = self.skill_manager.activate_skill(name)
        if skill:
            return {
                "success": True,
                "activated_skill": skill.name,
                "description": skill.description,
            }
        return {
            "error": f"Skill '{name}' not found. Available skills: {list(self.skill_manager.skills.keys())}"
        }

    def _execute_activate_agent(self, name: str) -> dict[str, Any]:
        """Activate an agent profile as the session role."""
        if not isinstance(name, str) or not name.strip():
            return {"error": "Agent name must be a non-empty string."}
        print(f"[Tool Execution: activate_agent('{name}')]")
        agent = self.agent_manager.activate_agent(name)
        if agent:
            return {
                "success": True,
                "activated_agent": agent.name,
                "description": agent.description,
            }
        return {
            "error": f"Agent '{name}' not found. Available agents: {list(self.agent_manager.agents.keys())}"
        }

    def _execute_delegate_agent(
        self, name: str, task: str, temperature: float
    ) -> dict[str, Any]:
        """Run one tool-free model request without sharing the parent history."""
        if not isinstance(name, str) or not name.strip():
            return {"error": "Agent name must be a non-empty string."}
        if not isinstance(task, str) or not task.strip():
            return {"error": "Delegated task must be a non-empty string."}
        agent = self.agent_manager.get_agent(name)
        if agent is None:
            return {"error": f"Agent '{name}' not found."}
        if not self.api_key:
            return {"error": "Delegation requires a Gemini API key."}

        payload = {
            "contents": [{"role": "user", "parts": [{"text": task}]}],
            "systemInstruction": {"parts": [{"text": agent.content}]},
            "generationConfig": {"temperature": temperature, "maxOutputTokens": 2048},
        }
        try:
            response = self._post_json(
                f"{self.base_url}/models/{self.model}:generateContent",
                {"key": self.api_key},
                payload,
            )
            response.raise_for_status()
            data = response.json()
            if not isinstance(data, dict):
                return {"error": "Delegated agent returned an invalid response."}
            candidates = data.get("candidates", [])
            if (
                not isinstance(candidates, list)
                or not candidates
                or not isinstance(candidates[0], dict)
            ):
                return {"error": "Delegated agent returned no candidates."}
            candidate = candidates[0]
            if candidate.get("finishReason") not in (None, "STOP"):
                return {
                    "error": f"Delegated agent did not complete: {candidate['finishReason']}"
                }
            content = candidate.get("content")
            if not isinstance(content, dict):
                return {"error": "Delegated agent returned invalid content."}
            parts = content.get("parts", [])
            if not isinstance(parts, list) or any(
                not isinstance(part, dict) for part in parts
            ):
                return {"error": "Delegated agent returned invalid parts."}
            if any("functionCall" in part for part in parts):
                return {
                    "error": "Delegated agent attempted to call a tool; no tools are permitted."
                }
            texts = [
                part["text"]
                for part in parts
                if isinstance(part.get("text"), str)
                and not (part.get("thought") or part.get("type") == "THOUGHT")
            ]
            if not texts or not any(text.strip() for text in texts):
                return {"error": "Delegated agent returned no text."}
            return {"success": True, "agent": agent.name, "result": "\n".join(texts)}
        except (
            urllib.error.URLError,
            TimeoutError,
            OSError,
            ValueError,
            TypeError,
            KeyError,
        ) as error:
            return {"error": f"Delegated agent failed: {error}"}

    def _execute_investigate_codebase(self, query: str) -> dict[str, Any]:
        """
        Programmatically investigate codebase issues by searching files for query terms
        and inspecting recent git history, without calling an LLM.
        """
        if not isinstance(query, str) or not query.strip():
            return {"error": "Query must be a non-empty string."}
        print(f"[Tool Execution: investigate_codebase('{query}')]")

        report_parts = [f"# Codebase Investigation Report for: {query}\n"]

        # 1. Git history / status
        try:
            import subprocess

            git_log = subprocess.run(
                ["git", "log", "-n", "5", "--oneline"],
                capture_output=True,
                text=True,
                cwd=self.workspace_root,
                timeout=5,
            )
            if git_log.returncode == 0 and git_log.stdout.strip():
                report_parts.append("## Recent Git Commits")
                report_parts.append("```text\n" + git_log.stdout.strip() + "\n```\n")

            git_diff_stat = subprocess.run(
                ["git", "diff", "HEAD~1", "--stat"],
                capture_output=True,
                text=True,
                cwd=self.workspace_root,
                timeout=5,
            )
            if git_diff_stat.returncode == 0 and git_diff_stat.stdout.strip():
                report_parts.append("## Recent Changes (HEAD~1 --stat)")
                report_parts.append(
                    "```text\n" + git_diff_stat.stdout.strip() + "\n```\n"
                )
        except Exception:
            pass

        # 2. Search files for query terms
        search_results = []
        try:
            terms = [t for t in re.findall(r"\w+", query) if len(t) > 2]
            if not terms:
                terms = [query.strip()]

            for term in terms[:3]:
                search_res = self._execute_search_files(
                    pattern=term, dir_path=".", limit=10
                )
                if search_res.get("matches"):
                    search_results.extend(search_res["matches"])
        except Exception:
            search_results = []

        if search_results:
            report_parts.append("## Code Search Matches")
            seen = set()
            count = 0
            for m in search_results:
                key = (m["file_path"], m["line_number"])
                if key in seen:
                    continue
                seen.add(key)
                report_parts.append(
                    f"- **{m['file_path']}:{m['line_number']}** - `{m['line']}`"
                )
                count += 1
                if count >= 30:
                    report_parts.append("\n*(Results truncated to 30 matches)*")
                    break
            report_parts.append("")
        else:
            report_parts.append(
                "## Code Search Matches\nNo matching code patterns found for query terms.\n"
            )

        report = "\n".join(report_parts)
        return {
            "success": True,
            "query": query,
            "report": report,
        }

    def _execute_function_call(
        self, name: str, args: Any, temperature: float
    ) -> dict[str, Any]:
        """Validate and dispatch one model-requested function call."""
        declaration = next(
            (tool for tool in TOOLS["functionDeclarations"] if tool["name"] == name),
            None,
        )
        if declaration is None:
            return {"error": f"Unknown function: {name}"}
        error = _validate_function_arguments(name, args, declaration["parameters"])
        if error:
            return {"error": error}
        handlers: dict[str, Callable[..., dict[str, Any]]] = {
            "compare_files": self._execute_compare_files,
            "find_code_duplicates": self._execute_find_code_duplicates,
            "list_code_blocks": self._execute_list_code_blocks,
            "restore_comments": self._execute_restore_comments,
            "read_file": self._execute_read_file,
            "write_file": self._execute_write_file,
            "edit_file": self._execute_edit_file,
            "apply_patch": self._execute_apply_patch,
            "list_directory": self._execute_list_directory,
            "search_files": self._execute_search_files,
            "run_shell_command": self._execute_run_shell_command,
            "execute_script": self._execute_execute_script,
            "activate_skill": self._execute_activate_skill,
            "activate_agent": self._execute_activate_agent,
            "delegate_agent": self._execute_delegate_agent,
            "investigate_codebase": self._execute_investigate_codebase,
        }
        handler = handlers.get(name)
        if handler is None:
            return {"error": f"Function is not implemented: {name}"}
        if name == "delegate_agent":
            return handler(**args, temperature=temperature)
        return handler(**args)

    def _execute_compare_files(
        self,
        reference_path: str,
        candidate_path: str,
        ignore_comments: bool = False,
        ignore_whitespace: bool = False,
        language: str | None = None,
    ) -> dict[str, Any]:
        """Compare two workspace files with optional source normalization."""
        print(
            f"[Tool Execution: compare_files('{reference_path}', '{candidate_path}')]"
        )
        try:
            if language is not None and language.lower() == "auto":
                language = None
            return compare_files(
                self.workspace_root,
                reference_path,
                candidate_path,
                ignore_comments,
                ignore_whitespace,
                language,
            )
        except CodeToolError as error:
            return {"error": str(error)}

    def _execute_find_code_duplicates(
        self,
        reference_path: str,
        dir_path: str = ".",
        ignore_comments: bool = True,
        ignore_whitespace: bool = True,
        language: str | None = None,
        limit: int = 100,
    ) -> dict[str, Any]:
        """Find normalized duplicates of a file within the workspace."""
        print(f"[Tool Execution: find_code_duplicates('{reference_path}')]")
        try:
            if language is not None and language.lower() == "auto":
                language = None
            return find_code_duplicates(
                self.workspace_root,
                reference_path,
                dir_path,
                ignore_comments,
                ignore_whitespace,
                language,
                limit,
            )
        except CodeToolError as error:
            return {"error": str(error)}

    def _execute_list_code_blocks(
        self,
        file_path: str,
        language: str | None = None,
        limit: int = 100,
    ) -> dict[str, Any]:
        """List balanced C-like blocks in a workspace source file."""
        print(f"[Tool Execution: list_code_blocks('{file_path}')]")
        try:
            return list_code_blocks(
                self.workspace_root,
                file_path,
                language,
                limit,
            )
        except CodeToolError as error:
            return {"error": str(error)}

    def _execute_restore_comments(
        self,
        reference_path: str,
        candidate_path: str,
        dry_run: bool = True,
        language: str | None = None,
    ) -> dict[str, Any]:
        """Restore comments from equivalent C-like source blocks."""
        print(
            f"[Tool Execution: restore_comments('{reference_path}', "
            f"'{candidate_path}', dry_run={dry_run})]"
        )
        try:
            return restore_comments(
                self.workspace_root,
                reference_path,
                candidate_path,
                dry_run,
                language,
            )
        except (CodeToolError, OSError) as error:
            return {"error": str(error)}

    def _execute_read_file(
        self,
        file_path: str,
        start_line: int | None = None,
        end_line: int | None = None,
    ) -> dict[str, Any]:
        """
        Executes the read_file tool securely within the workspace root,
        supporting optional start_line and end_line ranges.
        """
        abs_path = os.path.normpath(os.path.join(self.workspace_root, file_path))
        if not abs_path.startswith(self.workspace_root):
            return {
                "error": f"Security error: File path '{file_path}' resolves outside workspace root."
            }

        if not os.path.exists(abs_path) or not os.path.isfile(abs_path):
            return {"error": f"File not found: {file_path}"}

        try:
            print(
                f"[Tool Execution: read_file('{file_path}'{f', start_line={start_line}' if start_line is not None else ''}{f', end_line={end_line}' if end_line is not None else ''})]"
            )
            with open(abs_path, "r", encoding="utf-8") as f:
                lines = f.readlines()

            if start_line is not None or end_line is not None:
                start_idx = max(0, int(start_line) - 1) if start_line is not None else 0
                end_idx = (
                    min(len(lines), int(end_line))
                    if end_line is not None
                    else len(lines)
                )
                selected_lines = lines[start_idx:end_idx]
                content = "".join(selected_lines)
            else:
                content = "".join(lines)

            return {"content": content}
        except Exception as e:
            return {"error": f"Failed to read file '{file_path}': {e}"}

    def _execute_write_file(self, file_path: str, content: str) -> dict[str, Any]:
        """
        Executes the write_file tool securely within the workspace root.
        """
        abs_path = os.path.normpath(os.path.join(self.workspace_root, file_path))
        if not abs_path.startswith(self.workspace_root):
            return {
                "error": f"Security error: File path '{file_path}' resolves outside workspace root."
            }
        try:
            print(f"[Tool Execution: write_file('{file_path}')]")
            os.makedirs(os.path.dirname(abs_path), exist_ok=True)
            with open(abs_path, "w", encoding="utf-8") as f:
                f.write(content)
            return {"success": True, "file_path": file_path}
        except Exception as e:
            return {"error": f"Failed to write file '{file_path}': {e}"}

    def _execute_edit_file(
        self,
        file_path: str,
        old_string: str,
        new_string: str,
        allow_multiple: bool = False,
        start_line: int | None = None,
        end_line: int | None = None,
    ) -> dict[str, Any]:
        """
        Executes the edit_file tool securely within the workspace root,
        optionally restricted to a line range (start_line, end_line).
        """
        abs_path = os.path.normpath(os.path.join(self.workspace_root, file_path))
        if not abs_path.startswith(self.workspace_root):
            return {
                "error": f"Security error: File path '{file_path}' resolves outside workspace root."
            }
        if not os.path.exists(abs_path) or not os.path.isfile(abs_path):
            return {"error": f"File not found: {file_path}"}
        try:
            print(
                f"[Tool Execution: edit_file('{file_path}'{f', start_line={start_line}' if start_line is not None else ''}{f', end_line={end_line}' if end_line is not None else ''})]"
            )
            with open(abs_path, "r", encoding="utf-8") as f:
                lines = f.readlines()

            if start_line is not None or end_line is not None:
                start_idx = max(0, int(start_line) - 1) if start_line is not None else 0
                end_idx = (
                    min(len(lines), int(end_line))
                    if end_line is not None
                    else len(lines)
                )

                target_content = "".join(lines[start_idx:end_idx])
                count = target_content.count(old_string)
                if count == 0:
                    return {
                        "error": f"old_string not found in specified line range ({start_line}-{end_line}) of file '{file_path}'."
                    }
                if not allow_multiple and count > 1:
                    return {
                        "error": f"old_string occurs {count} times in specified line range of file '{file_path}' (ambiguous). Set allow_multiple=True to replace all."
                    }
                new_target_content = target_content.replace(old_string, new_string)
                new_target_lines = new_target_content.splitlines(keepends=True)
                lines[start_idx:end_idx] = new_target_lines
                new_content = "".join(lines)
                replacements = count
            else:
                full_content = "".join(lines)
                count = full_content.count(old_string)
                if count == 0:
                    return {"error": f"old_string not found in file '{file_path}'."}
                if not allow_multiple and count > 1:
                    return {
                        "error": f"old_string occurs {count} times in file '{file_path}' (ambiguous). Set allow_multiple=True to replace all."
                    }
                new_content = full_content.replace(old_string, new_string)
                replacements = count

            with open(abs_path, "w", encoding="utf-8") as f:
                f.write(new_content)
            return {
                "success": True,
                "file_path": file_path,
                "replacements": replacements,
            }
        except Exception as e:
            return {"error": f"Failed to edit file '{file_path}': {e}"}

    def _execute_apply_patch(self, patch_content: str) -> dict[str, Any]:
        """
        Executes the apply_patch tool supporting SEARCH/REPLACE blocks or unified diffs.
        """
        try:
            print("[Tool Execution: apply_patch]")
            if "<<<<<<< SEARCH" in patch_content:
                lines = patch_content.splitlines()
                current_file = None
                i = 0
                applied_files = []

                while i < len(lines):
                    line = lines[i]
                    if line.startswith(("--- ", "+++ ")):
                        parts = line.split(maxsplit=1)
                        if len(parts) == 2:
                            pc = parts[1].strip()
                            if pc and pc != "/dev/null":
                                current_file = pc.removeprefix("a/").removeprefix("b/")
                        i += 1
                        continue
                    elif line.startswith("file:"):
                        current_file = line[5:].strip()
                        i += 1
                        continue

                    if line.startswith("<<<<<<< SEARCH"):
                        if not current_file:
                            return {
                                "error": "SEARCH block found without an active file path header."
                            }

                        search_lines = []
                        i += 1
                        while i < len(lines) and not lines[i].startswith("======="):
                            search_lines.append(lines[i])
                            i += 1
                        if i < len(lines) and lines[i].startswith("======="):
                            i += 1

                        replace_lines = []
                        while i < len(lines) and not lines[i].startswith(
                            ">>>>>>> REPLACE"
                        ):
                            replace_lines.append(lines[i])
                            i += 1
                        if i < len(lines) and lines[i].startswith(">>>>>>> REPLACE"):
                            i += 1

                        old_str = "\n".join(search_lines)
                        new_str = "\n".join(replace_lines)

                        abs_path = os.path.normpath(
                            os.path.join(self.workspace_root, current_file)
                        )
                        if not abs_path.startswith(self.workspace_root):
                            return {
                                "error": f"Security error: File path '{current_file}' resolves outside workspace root."
                            }
                        if not os.path.exists(abs_path) or not os.path.isfile(abs_path):
                            return {"error": f"File not found: {current_file}"}

                        with open(abs_path, "r", encoding="utf-8") as f:
                            file_content = f.read()

                        if old_str not in file_content:
                            return {
                                "error": f"SEARCH block content not found in file '{current_file}'."
                            }

                        file_content = file_content.replace(old_str, new_str, 1)
                        with open(abs_path, "w", encoding="utf-8") as f:
                            f.write(file_content)

                        if current_file not in applied_files:
                            applied_files.append(current_file)
                    else:
                        i += 1

                return {"success": True, "modified_files": applied_files}
            else:
                import subprocess

                res = subprocess.run(
                    ["git", "apply", "-"],
                    input=patch_content,
                    capture_output=True,
                    text=True,
                    cwd=self.workspace_root,
                )
                if res.returncode == 0:
                    return {
                        "success": True,
                        "output": "Patch applied successfully via git apply.",
                    }
                else:
                    return {
                        "error": f"Failed to apply patch via git apply: {res.stderr}"
                    }
        except Exception as e:
            return {"error": f"Failed to apply patch: {e}"}

    def _execute_list_directory(self, dir_path: str = ".") -> dict[str, Any]:
        """
        Executes the list_directory tool securely within the workspace root.
        """
        abs_path = os.path.normpath(os.path.join(self.workspace_root, dir_path))
        if not abs_path.startswith(self.workspace_root):
            return {
                "error": f"Security error: Directory path '{dir_path}' resolves outside workspace root."
            }
        if not os.path.exists(abs_path) or not os.path.isdir(abs_path):
            return {"error": f"Directory not found: {dir_path}"}
        try:
            print(f"[Tool Execution: list_directory('{dir_path}')]")
            entries = sorted(os.listdir(abs_path))
            items = []
            for entry in entries:
                full_entry_path = os.path.join(abs_path, entry)
                is_dir = os.path.isdir(full_entry_path)
                items.append({"name": entry, "is_directory": is_dir})
            return {"directory": dir_path, "items": items}
        except Exception as e:
            return {"error": f"Failed to list directory '{dir_path}': {e}"}

    def _execute_search_files(
        self,
        pattern: str,
        dir_path: str = ".",
        limit: int | None = None,
        offset: int | None = None,
        ignore_files: bool | None = None,
        ignore_gitignore: bool | None = None,
        respect_gitignore: bool | None = None,
        ignore_git: bool | None = None,
    ) -> dict[str, Any]:
        """
        Executes the search_files tool (grep search) within the workspace root,
        supporting optional limit, offset, and ignore_files filtering.
        """
        abs_path = os.path.normpath(os.path.join(self.workspace_root, dir_path))
        if not abs_path.startswith(self.workspace_root):
            return {
                "error": f"Security error: Directory path '{dir_path}' resolves outside workspace root."
            }
        if not os.path.exists(abs_path) or not os.path.isdir(abs_path):
            return {"error": f"Directory not found: {dir_path}"}
        try:
            should_ignore = True
            for arg in (ignore_files, ignore_gitignore, respect_gitignore, ignore_git):
                if arg is not None:
                    should_ignore = bool(arg)
                    break

            print(
                f"[Tool Execution: search_files('{pattern}', '{dir_path}'{f', limit={limit}' if limit is not None else ''}{f', offset={offset}' if offset is not None else ''}{f', ignore_files={should_ignore}' if ignore_files is not None or ignore_gitignore is not None or respect_gitignore is not None or ignore_git is not None else ''})]"
            )
            regex = re.compile(pattern)
            all_matches = []
            max_limit = limit if limit is not None else 100
            start_offset = offset if offset is not None else 0
            needed_count = start_offset + max_limit

            patterns = _load_gitignore(self.workspace_root) if should_ignore else []

            for root, dirs, files in os.walk(abs_path):
                rel_root = os.path.relpath(root, self.workspace_root)
                if should_ignore and rel_root != ".":
                    if _is_ignored(rel_root, patterns):
                        dirs[:] = []
                        continue

                if should_ignore:
                    dirs[:] = [
                        d
                        for d in dirs
                        if not _is_ignored(
                            os.path.relpath(os.path.join(root, d), self.workspace_root),
                            patterns,
                        )
                    ]

                for file in files:
                    file_abs = os.path.join(root, file)
                    rel_path = os.path.relpath(file_abs, self.workspace_root)
                    if should_ignore and _is_ignored(rel_path, patterns):
                        continue
                    try:
                        with open(
                            file_abs, "r", encoding="utf-8", errors="ignore"
                        ) as f:
                            for line_num, line in enumerate(f, 1):
                                if regex.search(line):
                                    all_matches.append(
                                        {
                                            "file_path": rel_path,
                                            "line_number": line_num,
                                            "line": line.strip(),
                                        }
                                    )
                                    if len(all_matches) >= needed_count:
                                        break
                    except Exception:
                        pass
                    if len(all_matches) >= needed_count:
                        break

            matches = all_matches[start_offset : start_offset + max_limit]
            return {"pattern": pattern, "matches": matches}
        except Exception as e:
            return {"error": f"Failed to search files: {e}"}

    def _execute_run_shell_command(self, command: str) -> dict[str, Any]:
        """
        Executes a shell command in the workspace root, displaying a progress
        spinner while capturing stdout and stderr separately and logging the
        full output to logging.debug.
        """
        try:
            print(f"[Tool Execution: run_shell_command('{command}')]")
            import selectors
            import subprocess

            process = subprocess.Popen(
                command,
                shell=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                stdin=subprocess.PIPE,
                text=True,
                cwd=self.workspace_root,
                bufsize=1,
            )

            stdout_lines = []
            stderr_lines = []
            spinner_chars = ["|", "/", "-", "\\"]
            spinner_idx = 0

            sel = selectors.DefaultSelector()
            if process.stdout:
                sel.register(process.stdout, selectors.EVENT_READ, data="stdout")
            if process.stderr:
                sel.register(process.stderr, selectors.EVENT_READ, data="stderr")

            while sel.get_map():
                events = sel.select(timeout=0.1)
                for key, mask in events:
                    stream = key.fileobj
                    line = stream.readline()
                    if not line:
                        sel.unregister(stream)
                        continue
                    if key.data == "stdout":
                        stdout_lines.append(line)
                    else:
                        stderr_lines.append(line)

                    spinner_char = spinner_chars[spinner_idx % len(spinner_chars)]
                    spinner_idx += 1
                    sys.stdout.write(f"\r\033[K[Running...] {spinner_char}")
                    sys.stdout.flush()

                if process.poll() is not None and not sel.get_map():
                    break

            returncode = process.wait()
            sys.stdout.write(f"\r\033[K[Completed with exit code {returncode}]\n")
            sys.stdout.flush()

            full_stdout = "".join(stdout_lines)
            full_stderr = "".join(stderr_lines)

            logger.debug(
                "Shell command output for %r (exit code %d):\nStdout:\n%s\nStderr:\n%s",
                command,
                returncode,
                full_stdout,
                full_stderr,
            )

            os.makedirs(self.temp_dir, exist_ok=True)
            stdout_file_fd, stdout_file_path = tempfile.mkstemp(
                dir=self.temp_dir, prefix="shell_stdout_", suffix=".log"
            )
            os.close(stdout_file_fd)
            with open(stdout_file_path, "w", encoding="utf-8") as f:
                f.write(full_stdout)

            stderr_file_fd, stderr_file_path = tempfile.mkstemp(
                dir=self.temp_dir, prefix="shell_stderr_", suffix=".log"
            )
            os.close(stderr_file_fd)
            with open(stderr_file_path, "w", encoding="utf-8") as f:
                f.write(full_stderr)

            def _truncate_stream(text: str, file_path: str) -> tuple[str, bool]:
                lines = text.splitlines(keepends=True)
                if len(lines) <= 100:
                    return text, False
                head = "".join(lines[:50])
                tail = "".join(lines[-50:])
                omitted = len(lines) - 100
                truncation_msg = f"\n[... Output truncated: {omitted} lines omitted (50 head / 50 tail shown). Full output saved to {file_path} ...]\n"
                return head + truncation_msg + tail, True

            truncated_stdout, stdout_truncated = _truncate_stream(
                full_stdout, stdout_file_path
            )
            truncated_stderr, stderr_truncated = _truncate_stream(
                full_stderr, stderr_file_path
            )

            return {
                "exit_code": returncode,
                "stdout": truncated_stdout,
                "stderr": truncated_stderr,
                "stdout_file": stdout_file_path,
                "stderr_file": stderr_file_path,
                "stdout_truncated": stdout_truncated,
                "stderr_truncated": stderr_truncated,
            }
        except Exception as e:
            return {"error": f"Failed to execute shell command '{command}': {e}"}

    def _execute_execute_script(
        self, script_path: str, args: list[str] | None = None
    ) -> dict[str, Any]:
        """
        Executes a script file (Python or shell script) in the workspace root.
        """
        abs_path = os.path.normpath(os.path.join(self.workspace_root, script_path))
        if not abs_path.startswith(self.workspace_root):
            return {
                "error": f"Security error: Script path '{script_path}' resolves outside workspace root."
            }
        if not os.path.exists(abs_path) or not os.path.isfile(abs_path):
            return {"error": f"Script not found: {script_path}"}
        try:
            print(f"[Tool Execution: execute_script('{script_path}')]")
            import subprocess

            cmd = (
                [sys.executable, abs_path]
                if script_path.endswith(".py")
                else [abs_path]
            )
            if args:
                cmd.extend(args)
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                cwd=self.workspace_root,
                timeout=60,
            )
            return {
                "exit_code": result.returncode,
                "stdout": result.stdout,
                "stderr": result.stderr,
            }
        except Exception as e:
            return {"error": f"Failed to execute script '{script_path}': {e}"}

    def _resolve_and_read_mentions(self, prompt: str) -> tuple[str, list[str]]:
        """
        Scans the user prompt for '@filename' or '@filename:start-end' patterns,
        reads the file contents (or specified line ranges) securely within the workspace root,
        and prepends them as structured context blocks.

        Args:
            prompt: The raw user prompt containing zero or more @file references.

        Returns:
            A tuple of (enriched_prompt, list_of_referenced_file_paths).

        Raises:
            ValueError: If a file mention resolves outside the workspace root (directory traversal protection).
            FileNotFoundError: If a referenced file does not exist.
            RuntimeError: If reading the file fails.
        """
        # Regex pattern matching @path/to/file optionally followed by :start-end, :start-, or :start
        pattern = r"@([a-zA-Z0-9_\-\./]+)(?::([0-9]+)(?:-([0-9]*)?)?)?"

        file_contents = []
        referenced_files = set()

        def replace_mention(match: re.Match) -> str:
            """Replace one workspace mention with a reference marker."""
            file_path = match.group(1)
            start_str = match.group(2)
            end_str = match.group(3)

            referenced_files.add(file_path)

            # Resolve absolute path and enforce workspace containment security check
            abs_path = os.path.normpath(os.path.join(self.workspace_root, file_path))
            if not abs_path.startswith(self.workspace_root):
                raise ValueError(
                    f"Security error: File mention '{file_path}' resolves outside workspace root."
                )

            if not os.path.exists(abs_path) or not os.path.isfile(abs_path):
                raise FileNotFoundError(f"Mentioned file not found: {file_path}")

            try:
                with open(abs_path, "r", encoding="utf-8") as f:
                    lines = f.readlines()

                start_line = int(start_str) if start_str is not None else None
                end_line = None

                if start_str is not None:
                    if end_str == "":  # e.g. file.txt:10-
                        end_line = None
                    elif end_str is not None:  # e.g. file.txt:10-20
                        end_line = int(end_str)
                    else:  # e.g. file.txt:10 (single line)
                        end_line = start_line

                if start_line is not None or end_line is not None:
                    start_idx = max(0, start_line - 1) if start_line is not None else 0
                    end_idx = (
                        min(len(lines), end_line)
                        if end_line is not None
                        else len(lines)
                    )
                    selected_lines = lines[start_idx:end_idx]
                    content = "".join(selected_lines)
                    range_desc = f" (lines {start_line}-{end_line if end_line is not None else len(lines)})"
                else:
                    content = "".join(lines)
                    range_desc = ""

                print(f"[Tool: Reading file '{file_path}'{range_desc}]")
                # Wrap file contents in clear delimiter blocks for the model
                file_contents.append(
                    f"--- BEGIN FILE: {file_path}{range_desc} ---\n{content}\n--- END FILE: {file_path}{range_desc} ---"
                )
                return f"[File: {file_path}{range_desc}]"
            except Exception as e:
                raise RuntimeError(
                    f"Failed to read mentioned file '{file_path}': {e}"
                ) from e

        enriched_prompt = re.sub(pattern, replace_mention, prompt)

        # Prepend accumulated file contexts if any files were referenced
        if file_contents:
            files_block = "\n\n".join(file_contents)
            final_prompt = f"{files_block}\n\nUser Request:\n{enriched_prompt}"
        else:
            final_prompt = enriched_prompt

        return final_prompt, list(referenced_files)

    def _is_rate_limit_error(self, response: _HttpResponse) -> bool:
        """
        Determines whether an HTTP response indicates a rate limit or quota exhaustion error.
        Checks for HTTP 429 status code or RESOURCE_EXHAUSTED status / rate limit messages in JSON body.
        """
        if response.status_code == 429:
            return True
        try:
            data = response.json()
            error = data.get("error", {})
            status = error.get("status", "")
            message = error.get("message", "")
            if (
                status == "RESOURCE_EXHAUSTED"
                or "rate limit" in message.lower()
                or "quota" in message.lower()
            ):
                return True
        except Exception:
            pass
        return False

    def _get_retry_delay(
        self, response: _HttpResponse, fallback_backoff: float
    ) -> float:
        """
        Extracts the precise retry delay specified by the API error response.

        Priority order:
        1. 'Retry-After' HTTP response header.
        2. 'retryDelay' field inside error details (Google API RetryInfo format).
        3. Parsed retry duration from error message text (e.g., "retry in 44s").
        4. Fallback exponential backoff value.
        """
        # 1. Check Retry-After HTTP header
        retry_after = response.headers.get("retry-after")
        if retry_after:
            try:
                return max(fallback_backoff + 1, float(retry_after))
            except ValueError:
                pass

        # 2. Inspect response JSON body for structured details or message hints
        try:
            data = response.json()
            error = data.get("error", {})

            # Check error details list for retryDelay
            details = error.get("details", [])
            for detail in details:
                retry_delay_str = detail.get("retryDelay") or detail.get("retry_delay")
                if retry_delay_str:
                    match = re.search(r"([0-9\.]+)", str(retry_delay_str))
                    if match:
                        return max(fallback_backoff + 1, float(match.group(1)))

            # Parse retry duration from error message text
            message = error.get("message", "")
            match = re.search(
                r"retry\s+(?:in|after)\s+([0-9\.]+)\s*s?", message, re.IGNORECASE
            )
            if match:
                return max(fallback_backoff + 1, float(match.group(1)))
        except Exception:
            pass

        # 3. Fall back to exponential backoff
        return fallback_backoff

    def generate_content(
        self,
        prompt: str,
        system_instruction: str | None = None,
        temperature: float = 0.7,
    ) -> str:
        """
        Generates content using the Gemini API (stateless wrapper around chat).
        """
        old_history = list(self.history)
        self.history = []
        try:
            return self.chat(
                prompt=prompt,
                system_instruction=system_instruction,
                temperature=temperature,
            )
        finally:
            self.history = old_history

    def compress_history(self, temperature: float = 0.7) -> str:
        """
        Compresses the current conversation history by summarizing it using the Gemini model,
        replacing self.history with the summary turn.
        """
        if not self.history:
            return "No conversation history to compress."

        old_history = list(self.history)
        summary_prompt = (
            "Please summarize the key context, user requests, decisions, actions, tool executions, "
            "and current state of our conversation history so far into a concise, comprehensive summary."
        )

        self.history = list(old_history)
        try:
            summary_text = self.chat(summary_prompt, temperature=temperature)
        except Exception:
            self.history = old_history
            raise

        self.history = [
            {
                "role": "user",
                "parts": [{"text": f"[Previous conversation summary]\n{summary_text}"}],
            },
            {
                "role": "model",
                "parts": [
                    {
                        "text": "Understood. I have internalized the summary of our previous conversation and am ready to continue."
                    }
                ],
            },
        ]
        return summary_text

    def clear_history(self) -> None:
        """
        Clears the conversation history.
        """
        self.history.clear()

    def _prune_history(self, history: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """
        Prune older functionResponse payloads in conversation history,
        keeping the last `keep_recent_tool_turns` tool response turns intact
        to optimize token usage while preserving recent context and thoughts.
        """
        if not self.ephemeral_pruning or not history:
            return history

        tool_resp_indices = []
        for i, msg in enumerate(history):
            if msg.get("role") == "user":
                parts = msg.get("parts", [])
                if any("functionResponse" in p for p in parts):
                    tool_resp_indices.append(i)

        if (
            len(tool_resp_indices) <= self.keep_recent_tool_turns
            and len(json.dumps(history)) < 1024 * 1024
        ):
            return history

        print(f"[Prune hisitory {len(json.dumps(history))} bytes]")

        indices_to_prune = set(tool_resp_indices[: -self.keep_recent_tool_turns])

        pruned_history = []
        for i, msg in enumerate(history):
            if i in indices_to_prune:
                new_msg = {
                    "role": msg.get("role"),
                    "parts": [],
                }
                for p in msg.get("parts", []):
                    if "functionResponse" in p:
                        fr = p["functionResponse"]
                        name = fr.get("name", "tool")
                        fr_id = fr.get("id")
                        new_fr = {
                            "name": name,
                            "response": {
                                "output": f"[Truncated: tool '{name}' output pruned to save context. Re-read if needed]"
                            },
                        }
                        if fr_id:
                            new_fr["id"] = fr_id
                        new_msg["parts"].append({"functionResponse": new_fr})
                    else:
                        new_msg["parts"].append(p)
                pruned_history.append(new_msg)
            else:
                pruned_history.append(msg)

        return pruned_history

    def chat(
        self,
        prompt: str,
        system_instruction: str | None = None,
        temperature: float = 0.7,
    ) -> str:
        """
        Sends a message in a multi-turn chat session, maintaining conversation history,
        supporting function calling (tool execution like read_file on demand).
        """
        processed_prompt, _ = self._resolve_and_read_mentions(prompt)

        # Check AIML first
        aiml_response = self.aiml_manager.respond(
            processed_prompt, skip_defaults=self.api_key is not None
        )
        if aiml_response:
            self.history.append({"role": "user", "parts": [{"text": processed_prompt}]})
            self.history.append({"role": "model", "parts": [{"text": aiml_response}]})
            return aiml_response
        if not self.api_key:
            return ""

        # Append user message to history for Gemini API
        user_message = {"role": "user", "parts": [{"text": processed_prompt}]}
        self.history.append(user_message)

        url = f"{self.base_url}/models/{self.model}:generateContent"
        params = {"key": self.api_key}

        # Agent loop for handling multi-turn generation and function calls
        while True:
            gen_config: dict[str, Any] = {"temperature": temperature}
            thinking_config: dict[str, Any] = {}
            if self.thoughts:
                thinking_config["includeThoughts"] = True
            if self.thinking_level is not None:
                thinking_config["thinkingLevel"] = self.thinking_level
            if thinking_config:
                gen_config["thinkingConfig"] = thinking_config

            payload: dict[str, Any] = {
                "contents": self._prune_history(self.history),
                "generationConfig": gen_config,
                "tools": [TOOLS],
                "systemInstruction": {
                    "parts": [
                        {"text": self._build_system_instruction(system_instruction)}
                    ]
                },
            }

            last_exception = None
            backoff = self.initial_backoff
            response_data = None

            for attempt in range(self.max_retries + 1):
                try:
                    logger.debug(
                        "Requested %s bytes delay %s:\n%s",
                        len(json.dumps(payload, indent=2)),
                        backoff,
                        json.dumps(payload, indent=2),
                    )
                    response = self._post_json(url, params, payload)

                    if (
                        self._is_rate_limit_error(response)
                        and attempt < self.max_retries
                    ):
                        backoff = self._get_retry_delay(response, backoff)
                        if backoff < 300:
                            time.sleep(backoff)
                            backoff *= 2
                            continue
                        else:
                            attempt = self.max_retries

                    response.raise_for_status()
                    response_data = response.json()
                    logger.debug(
                        "Response %s bytes delay %s:\n%s",
                        len(json.dumps(response_data, indent=2)),
                        backoff,
                        json.dumps(response_data, indent=2),
                    )
                    break

                except urllib.error.HTTPError as e:
                    logger.exception("Call failed on %s retry", attempt)
                    last_exception = e
                    error_body = e.read().decode("utf-8", errors="replace")
                    if (
                        self._is_rate_limit_error(response)
                        and attempt < self.max_retries
                    ):
                        backoff = self._get_retry_delay(response, backoff)
                        if backoff < 300:
                            time.sleep(backoff)
                            backoff *= 2
                            continue
                        else:
                            attempt = self.max_retries
                    print(f"\nAPI Error Response text: {error_body}", file=sys.stderr)
                    if attempt >= self.max_retries:
                        if self.history and self.history[-1].get("role") == "user":
                            self.history.pop()
                        raise
                except (urllib.error.URLError, TimeoutError, OSError) as e:
                    last_exception = e
                    if attempt >= self.max_retries:
                        if self.history and self.history[-1].get("role") == "user":
                            self.history.pop()
                        raise
                except ValueError, KeyError, TypeError:
                    if self.history and self.history[-1].get("role") == "user":
                        self.history.pop()
                    raise

            if not response_data and last_exception:
                if self.history and self.history[-1].get("role") == "user":
                    self.history.pop()
                raise last_exception

            candidates = response_data.get("candidates", [])
            if not candidates:
                if self.history and self.history[-1].get("role") == "user":
                    self.history.pop()
                raise ValueError(f"No candidates returned in response: {response_data}")

            content = candidates[0].get("content", {})
            parts = content.get("parts", [])

            function_calls = [p["functionCall"] for p in parts if "functionCall" in p]
            if function_calls:
                if any(
                    not isinstance(call, dict)
                    or not isinstance(call.get("name"), str)
                    or not call["name"]
                    or ("id" in call and not isinstance(call["id"], str))
                    for call in function_calls
                ):
                    if self.history and self.history[-1] is user_message:
                        self.history.pop()
                    raise ValueError("Invalid function call in model response")

                self.history.append({**content, "role": "model"})
                responses = []
                for call in function_calls:
                    result = self._execute_function_call(
                        call["name"], call.get("args", {}), temperature
                    )
                    function_response = {"name": call["name"], "response": result}
                    if "id" in call:
                        function_response["id"] = call["id"]
                    responses.append({"functionResponse": function_response})
                self.history.append({"role": "user", "parts": responses})
                continue

            # Standard text response
            if not parts:
                if self.history and self.history[-1].get("role") == "user":
                    self.history.pop()
                raise ValueError(f"No parts returned in candidate content: {content}")

            self.history.append({"role": "model", "parts": parts})

            thought_texts = [
                p.get("text", "")
                for p in parts
                if (p.get("thought") or p.get("type") == "THOUGHT") and "text" in p
            ]
            response_texts = [
                p.get("text", "")
                for p in parts
                if not (p.get("thought") or p.get("type") == "THOUGHT") and "text" in p
            ]

            response_text = (
                "\n".join(response_texts)
                if response_texts
                else (parts[0].get("text", "") if parts else "")
            )

            if self.thoughts and thought_texts:
                thoughts_combined = "\n".join(thought_texts)
                return f"[Thoughts:\n{thoughts_combined}\n]\n\n{response_text}"

            return response_text

    def close(self):
        """Close the client (urllib does not retain an open connection)."""

    def __enter__(self):
        """Return the client for use as a context manager."""
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        """Close the client when leaving a context manager."""
        self.close()
