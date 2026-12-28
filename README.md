# Another AI Runner CLI (`yairun`)

A lightweight, clean, dependency-light execution engine for autonomous agents and skills with minimal user interaction and interactive clarification prompts, powered by the Google Gemini API (`httpx`).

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
- **File Reading Tool (`@filename`):** Mention any file in your prompt (e.g., `yairun "Summarize @README.md"`) to automatically read and include the file content securely with workspace containment validation. The engine announces tool execution (`[Tool: Reading file ...]`).
- **Skills Support & `/skills` Commands:** `yairun` automatically discovers skills from `SKILL.md` files located in `.agents/` or `skills/` directories, following the format defined in [agentskills.io specification](https://agentskills.io/specification). In conversation mode, use `/skills` slash commands:
  - `/skills` or `/skills list`: List all available workspace skills and their statuses.
  - `/skills reload`: Reload all skills from disk.
  - `/skills info <name>` (or `show <name>`): View details and instructions for a specific skill.
  - `/skills activate <name>` (or `use <name>` / `<name>`): Activate a skill in the session context.
  - **Model Skill Activation:** The model can also dynamically invoke the `activate_skill` tool function when specialized capabilities are needed.
- **Sub-Agents Support & `/agents` Commands:** `yairun` automatically discovers specialized sub-agents from `.agents/agents/*.md` files, following the [dotagentsprotocol.com](https://dotagentsprotocol.com) specification. In conversation mode, use `/agents` slash commands:
  - `/agents` or `/agents list`: List all available workspace sub-agents and their statuses.
  - `/agents reload`: Reload all sub-agents from disk.
  - `/agents info <name>` (or `show <name>`): View details and instructions for a specific sub-agent.
  - `/agents activate <name>` (or `use <name>`): Activate a sub-agent in the session context.
  - **Model Agent Activation:** The model can dynamically invoke `activate_agent` to delegate tasks to specialized sub-agents.

### AIML responses

The client loads `.aiml` files from `.agents/aiml/` and `aiml/` in filename order.
The standard-library interpreter tries AIML before Gemini; an empty response
falls back to Gemini. A wildcard rule, including `*`, counts as a match. Rules
with the same normalized pattern, previous response, and topic are replaced by
the last loaded rule. Reloading resets AIML conversation state.

The interpreter supports pattern and context wildcards, predicates, topics,
reductions, random and conditional responses, text transformations, history,
and inline `learn`/`eval`. It also supports the corpus's date and HTML
extensions. External-file learning is not supported. Unknown elements and
malformed files are reported; attempting to execute an unknown element raises
an error. Bot predicates default to empty except `name` (`Nameless`); they can
be set on `client.aiml_manager.bot_predicates` before calling `reload()`.
Date locales are not applied. The interpreter is corpus-oriented, not a full
AIML 1.0.1 implementation.

The bundled files have been checked for XML and category structure and for
whole-file duplicates ignoring comments and formatting. No such duplicates
were found. They are **not all valid AIML 1.0.1**: the corpus includes
lowercase or punctuation in pattern expressions, six punctuation-only patterns,
overlapping categories, and nonstandard extensions. The interpreter normalizes
the usable expressions and reports categories with empty match paths. Invalid
wildcard references produce a warning and an empty substitution.
The audit found 434 nonconforming pattern expressions, 17 `that` expressions,
and two category occurrences under a nonconforming topic. For example, see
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
