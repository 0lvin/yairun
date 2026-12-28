# Minimal Python Gemini Client Plan & Agentic Roadmap

## 1. Project Structure & Setup
Create a lightweight Python package structure:
```
gemini-client-py/
├── pyproject.toml         # Project metadata & dependencies (pytest)
├── PLAN.md                # This architectural plan & agentic roadmap
├── README.md              # Usage instructions & setup guide
├── gemini_client/
│   ├── __init__.py        # Package exports
│   ├── client.py          # Core Gemini API client using urllib
│   ├── agent.py           # Multi-step agent loop & tool orchestrator (Roadmap)
│   ├── tools.py           # Function calling / tool definitions (Roadmap)
│   ├── skills.py          # Skill loading & execution framework (Roadmap)
│   └── cli.py             # Command-line interface using argparse
└── tests/
    └── test_client.py     # Unit tests using a mock transport / pytest
```

---

## 2. Core Components (Implemented)

### A. Dependencies (`pyproject.toml`)
- **Runtime:** Python standard library (`urllib`)
- **Development/Testing:** `pytest >= 7.0.0`

### B. Core API Client (`gemini_client/client.py`)
- **Authentication:** Retrieve API key from environment variables (`GEMINI_API_KEY` or `GOOGLE_API_KEY`).
- **Endpoint Structure:** `POST /models/{model}:generateContent?key={api_key}`
- **Client Features:**
  - `GeminiClient` class wrapping Python's standard-library HTTP client.
  - `@` file mention parsing (`@filename`) with workspace security boundary enforcement.
  - Rate-limit retry handling (429 / `RESOURCE_EXHAUSTED`) with `Retry-After` header extraction, `retryDelay` parsing, and exponential backoff fallback.

### C. CLI Interface (`gemini_client/cli.py`)
- `argparse` entry point supporting prompt execution, temperature, model selection, system instructions, and additional functionality of printing usage metadata on exit (including `usageMetadata` token statistics such as `promptTokenCount`, `candidatesTokenCount`, `totalTokenCount`, and `promptTokensDetails` with modality and token counts, e.g.:
  ```json
  "usageMetadata": {
      "promptTokenCount": 1104,
      "candidatesTokenCount": 1629,
      "totalTokenCount": 2733,
      "promptTokensDetails": [
        {
          "modality": "TEXT",
          "tokenCount": 1104
        }
      ]
  }
  ```).

### D. Testing (`tests/test_client.py`)
- Unit tests using an injected mock transport covering success, errors, file mentions, security traversal, and rate-limit retries.

---

## 3. Advanced Roadmap: Agentic Capabilities & Multi-Step Execution

To evolve the client into an autonomous agent capable of multi-step execution, tool invocation, and skill loading, the following roadmap components are required:

### A. Function Calling & Tool Use (`gemini_client/tools.py`)
- **Tool Registry:** Define decorators (`@tool`) to register Python functions as executable tools for the Gemini model.
- **Schema Generation:** Automatically generate JSON schemas from Python function signatures and docstrings.
- **Payload Integration:** Pass `tools` and `tool_config` parameters in the Gemini `generateContent` API request payload.

### B. Multi-Turn Conversation History & State (`gemini_client/client.py` enhancement)
- **Chat Session Management:** Add `ChatSession` class maintaining message history (`contents` array of alternating user/model turns) across multiple interaction rounds.

### C. Agent Loop Orchestration (`yairun_cli/client.py`) (Implemented)
- **ReAct / Plan-Act-Observe Loop:** Implement an agent runner that:
  1. Sends prompt + available tools to Gemini.
  2. Receives model response (text or function call requests).
  3. Executes requested tool functions locally.
  4. Feeds tool execution results back into the conversation context.
  5. Repeats until a final text answer is reached.

### D. Skill Loading & Execution Framework (`gemini_client/skills.py`)
- **Skill Discovery & Registry:** Scan designated skill directories (e.g., `.agents/`, workspace `skills/`, or user config paths) for `SKILL.md` instruction files following the format defined in [agentskills.io specification](https://raw.githubusercontent.com/agentskills/agentskills/refs/heads/main/docs/client-implementation/adding-skills-support.mdx).
- **Skill Activation Tool (`activate_skill`):** Provide an `activate_skill` tool function exposed to the model, allowing dynamic discovery and activation of specialized skills by name.
- **Instruction & Resource Injection:** Dynamically parse `SKILL.md` files upon activation, wrapping instructions in `<activated_skill>` tags and injecting them into the model's system instructions or conversation context.
- **Skill Script Execution:** Support running skill-specific scripts or helper utilities defined within activated skills securely inside the workspace sandbox.

### E. Sub-Agent Delegation & Orchestration (`yairun_cli/agents.py`) (Implemented)
- **Specialized Expert Sub-Agents:** Define modular sub-agents (e.g., codebase investigator, generalist, test runner) with targeted capabilities following the [dotagentsprotocol.com](https://dotagentsprotocol.com) specification.
- **Delegation Protocol:** Enable the orchestrator agent to delegate focused sub-tasks or complex investigations to sub-agents, consolidating execution histories and returning structured reports via `activate_agent`.

### F. Tasks (`yairun_cli/tasks.py`)
- **Task Runner / Workflow Automation (`/tasks`):** Support definition, discovery, and execution of structured multi-step tasks or workflows (e.g., build, test, lint, deploy pipelines) within the workspace.

### G. Lifecycle & Event Hooks (`yairun_cli/hooks.py`)
- **Lifecycle & Event Hooks (`/hooks`):** Implement hook mechanisms (pre-tool, post-tool, pre-agent, post-agent, session start/end) allowing custom Python scripts or actions to intercept, validate, or modify agent executions and tool calls.

### H. AIML (ALICE) Integration & Model Thought Verification (`gemini_client/aiml.py` & `.agents/aiml/*.aiml`)
- **AIML Parser / Engine & Initial Response Fallback:** Integrate an AIML (Artificial Intelligence Markup Language / ALICE) parser or engine to load and process AIML bot files located in `.agents/aiml/*.aiml`, serving as deterministic initial responses or pattern-matched defaults before LLM engagement.
- **Hybrid Conversation & Fallback:** Integrate AIML pattern matching alongside Gemini LLM generation, allowing deterministic AIML responses for patterned intents or fallback handling.
- **AIML Tool / Skill:** Expose AIML bot querying as a tool or skill to the Gemini agent or CLI interface.
- **Model Thought & Reasoning Verification:** Ensure model internal thought processes, reasoning blocks, and chain-of-thought outputs are properly captured, validated, and unsilenced in logging or display modes.

### I. Advanced Unified AI CLI Capabilities
- **Model Provider Agnosticism & Multi-Backend Routing (`yairun_cli/providers.py`):** Abstract LLM backends to support interchangeable providers (OpenAI, Anthropic Claude, Groq, Mistral, Ollama / Local LLMs) alongside Gemini.
- **Dynamic Model Selection & Fallback (`yairun_cli/models.py`):** Automatic model discovery, priority-based fallback for unavailable models, and cost-efficient lightweight model selection when full-power models are unnecessary.
- **Retrieval-Augmented Generation (RAG) & Vector Search (`yairun_cli/rag.py`):** Local vector database indexing and semantic search tools (`search_codebase` / `vector_query`) for repository code and documentation exploration.

### J. Model Context Protocol (MCP) Client & Server Support (`yairun_cli/mcp.py`)
- **Model Context Protocol (MCP) Client & Server Support (`yairun_cli/mcp.py`):** Integrate MCP support to dynamically connect with external MCP servers (databases, GitHub, Slack) for standardized tool discovery.
- **Dynamic Tool Limiting & Relevance Detection (`yairun_cli/tools.py`):** Intelligent filtering and scoping of tools passed to the model based on semantic request detection rather than providing the entire tool registry at once.
- **Session Persistence, Export & Checkpointing (`yairun_cli/sessions.py`):** Save, load, resume, and export interactive conversation histories and session transcripts (`--resume`).
- **Interactive UI / TUI & Streaming (`yairun_cli/tui.py`):** Real-time token streaming (`streamGenerateContent`), Rich terminal syntax highlighting, and spinners during tool execution.
- **Interactive Prompt Input & Cursor Movement (`yairun_cli/cli.py`):** Support for advanced prompt input with cursor movement, line editing, and history navigation.
- **Shell Command Progress Bar & Debug Logging (`yairun_cli/client.py`):** Execution of shell commands (`run_shell_command`) displaying a progress bar/spinner instead of raw output, with full command output written to `logging.debug`.
- **Configuration Management & Profiles (`yairun_cli/config.py`):** Global and project-level configuration (`~/.yairun/config.yaml`, `.yairun.yaml`) for default models, profiles, and settings.
- **Security, Sandboxing & Permission Prompts (`yairun_cli/security.py`):** Interactive confirmation prompts (`[y/N]`) for high-impact tools and strict path boundary enforcement.
- **Plugin Ecosystem & Extension Manager (`yairun_cli/plugins.py`):** Dynamic loading and installation of community plugins and custom tool packages.

### Other usability improvemets:
- auto compact conversation to save space and tockens
- syntax tree withput comments compare,
- remove external libs usage.
