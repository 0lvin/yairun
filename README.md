# Another AI Runner CLI (`yairun`)

A lightweight, clean, dependency-light execution engine for autonomous agents and skills with minimal user interaction and interactive clarification prompts, powered by the Google Gemini API.

## Installation

Install in editable mode with development dependencies:

```bash
pip install -e .[dev]
```

## Usage

### Python API

```python
from yairun import GeminiClient

# Initialize client (looks for GEMINI_API_KEY or GOOGLE_API_KEY environment variable)
with GeminiClient(api_key="your-api-key") as client:
    response = client.generate_content("Explain quantum computing in one sentence.")
    print(response)
```

### CLI Usage

Set your API key:
```bash
export GEMINI_API_KEY="your-api-key"
```

Run queries from the command line:
```bash
yairun "Write a haiku about coding." --temperature 0.5
```

### Conversation Mode, File Reading Tool, Skills, & Sub-Agents Support
- **Conversation Mode:** Run `yairun` without a prompt to start an interactive multi-turn conversation session. Type `exit`, `quit`, or `q` to stop.
- **Tool calls:** When a model response requests multiple tools, the client executes them in order and returns all results together before requesting the next response.
- **File Reading Tool (`@filename`):** Mention any file in your prompt (e.g., `yairun "Summarize @README.md"`) to automatically read and include the file content securely with workspace containment validation. The engine announces tool execution (`[Tool: Reading file ...]`).
- **File Comparison Tool (`compare_files`):** Compare two workspace files exactly or after ignoring whitespace and/or C/C++/ASL or Python comments. Both files remain inside the workspace and must be UTF-8 text.
- **Duplicate Finder Tool (`find_code_duplicates`):** Find normalized duplicates of a reference file within a workspace directory, optionally ignoring comments and formatting while skipping symlinked directories and `.git`.
- **Code Block Tool (`list_code_blocks`):** Inspect C/C++/ASL-style brace blocks with balanced-delimiter validation, line ranges, source offsets, headers, previews, and normalized hashes. Braces in comments and literals are ignored.
- **Comment Restoration Tool (`restore_comments`):** Restore comments and formatting from equivalent C-like reference blocks. Whole-file or unique top-level-block matches are required, ambiguous blocks are skipped, and the tool is dry-run by default.
- **Skills Support & `/skills` Commands:** `yairun` discovers workspace `SKILL.md` files under `.agents/`, `.agents/skills/`, and `skills/`; later directories take precedence by name. In conversation mode, use `/skills` slash commands:
  - `/skills` or `/skills list`: List all available workspace skills and their statuses.
  - `/skills reload`: Reload skills and refresh active instructions; remove an active skill if it disappears or its source changes.
  - `/skills info <name>` (or `show <name>`): View details and instructions for a specific skill.
  - `/skills activate <name>` (or `use <name>` / `<name>`): Activate a skill in the session context. Multiple skills may be active.
  - `/skills deactivate <name>`: Remove an active skill.
  - **Model Skill Activation:** The model can also dynamically invoke the `activate_skill` tool function when specialized capabilities are needed.

Skills support a limited subset of [Agent Skills frontmatter](https://agentskills.io/specification): single-line plain, JSON-double-quoted, or single-quoted string values for `name`, `description`, `license`, `compatibility`, and `allowed-tools`. Names must match their directory and use lowercase ASCII letters, digits, and single hyphens; description and compatibility length limits are checked. `allowed-tools` is informational and does not change tool permissions. Nested metadata, multiline values, and other YAML features or fields are not supported and are reported rather than silently interpreted. Plain Markdown without frontmatter remains supported as a legacy format. Invalid or unreadable skills are logged; if a discovery directory has errors, all lower-priority skills are discarded for that reload because the invalid skill's name may be unknown. No user-level skills are searched by default.
- **Agent profiles & `/agents` commands:** Profiles are discovered from workspace `.agents/agents/` and `agents/`, as `*.md` or `<directory>/agent.md` (also `<directory>/<directory>.md`). Add `--global-agents` (or use `GeminiClient(include_global_agents=True)`) to also discover `~/.agents/agents/`. Global profile names and descriptions are then included in model requests. Later directories override earlier profiles by ID. Alias collisions keep the first alias; IDs take precedence over names.
  - `/agents` or `/agents list`: List available profiles and their statuses.
  - `/agents reload`: Reload profiles; refresh the active role or remove it if its source changes or is unavailable.
  - `/agents info <name>` (or `show <name>`): View profile details.
  - `/agents activate <name>` (or `use <name>`): Replace the current session role.
  - `/agents deactivate <name>`: Remove the active role.
  - **Model tools:** `activate_agent` changes the parent session role. `delegate_agent(name, task)` instead sends the task and profile to the same Gemini model in a separate, single-request conversation and returns its result. Supply all needed context explicitly: parent history, active roles, skills and workspace tools are not shared. Delegates cannot call tools or access files, run commands, or delegate further through this client. Requests use the configured HTTP timeout and at most 2,048 output tokens; incomplete results are reported as errors. This is context and tool isolation, not an operating-system sandbox.

Agent profiles support a subset of the draft [`.agents` protocol](https://dotagentsprotocol.com): simple `key: value` frontmatter with `id`, `name`, `description`, `enabled`, `role: delegation-target`, and `connection-type: internal`. IDs and names default to the file or directory name; `enabled` defaults to true. A disabled workspace profile masks the same global ID. Unsupported fields, nonempty per-agent `config.json`, invalid metadata, and unreadable profiles are logged and skipped; model, connection, and tool settings in `config.json` are not implemented. If a directory has an invalid profile or cannot be read, all lower-priority profiles are discarded for that reload because the invalid profile's ID may be unknown; valid profiles in that directory and later ones remain available. Profile content is sent as instructions, so only use trusted profiles.

### AIML responses

The client loads `.aiml` files from `.agents/aiml/` and `aiml/` in filename order.
The standard-library interpreter tries AIML before Gemini; an empty response
falls back to Gemini when an API key is configured. Catch-all default rules can
be skipped with `manager.respond(prompt, skip_defaults=True)`. The client does
this automatically when an API key is available so Gemini handles otherwise
unmatched prompts. Without an API key, the client runs AIML only and retains
default-rule fallback. A wildcard rule, including `*`, counts as a match. Rules
with the same normalized pattern, previous response, and topic are replaced by
the last loaded rule. Reloading resets AIML conversation state.

The interpreter supports pattern and context wildcards, predicates, topics,
reductions, random and conditional responses, text transformations, history,
inline category learning with `<learn>`/`<learnf>`, local AIML-file learning,
and `<eval>`. Persistent `<learnf>` categories are stored in `learnf.aiml` and
restored on reload. Unknown elements and
malformed files are reported; attempting to execute an unknown element raises
an error. Bot predicates default to empty except `name` (`Nameless`); they can
be set on `client.aiml_manager.bot_predicates` before calling `reload()`.
Date locales are not applied. The interpreter is corpus-oriented, not a full
AIML 1.0.1 implementation. It also supports selected AIML 2.0 syntax documented
in [.agents/specs/aiml-supported-subset.md](.agents/specs/aiml-supported-subset.md),
including category-level topics, `$`, `#`, and `^` matching.

The bundled files have been checked for XML and category structure and for
whole-file duplicates ignoring comments and formatting. No such duplicates
were found. They are **not all valid AIML 1.0.1**: the corpus includes
punctuation and abnormal spacing in pattern expressions, six punctuation-only
patterns, overlapping categories, and nonstandard extensions. AIML 2.0 and 2.1
explicitly accept mixed-case patterns, so those expressions were retained.
The interpreter normalizes usable expressions and reports categories with empty
match paths. Invalid wildcard references produce a warning and an empty
substitution.
The AIML 2.0-format audit found 233 invalid pattern expressions, 4 invalid
`that` expressions, and one invalid topic name affecting two categories. For example, see
[biography.aiml](.agents/aiml/biography.aiml),
[alice.aiml](.agents/aiml/alice.aiml), and
[badanswer.aiml](.agents/aiml/badanswer.aiml). There are also 497 repeated
raw pattern/`that`/topic keys; these are not necessarily duplicate files or
equivalent responses.

## Testing

Run tests with `pytest`:

```bash
pytest
```
