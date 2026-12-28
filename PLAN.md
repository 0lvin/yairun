# Minimal Python Gemini Client Plan & Agentic Roadmap

## 1. Project Structure & Setup
Current package structure:
```
yairun/
├── pyproject.toml         # Project metadata & dependencies (pytest)
├── PLAN.md                # This architectural plan & agentic roadmap
├── README.md              # Usage instructions & setup guide
├── yairun_cli/
│   ├── __init__.py        # Package exports
│   ├── client.py          # Core Gemini API client using urllib
│   ├── agents.py          # Agent profile discovery and activation
│   ├── aiml.py            # AIML interpreter
│   ├── skills.py          # Skill discovery and activation
│   └── cli.py             # Command-line interface using argparse
└── tests/
    └── test_*.py          # Client, CLI, skill, agent, and AIML tests
```

---

## 2. Core Components

### A. Dependencies (`pyproject.toml`)
- **Runtime:** Python standard library (`urllib`); keep runtime dependencies minimal.
- **Development/Testing:** `pytest >= 7.0.0`

### B. Core API Client (`yairun_cli/client.py`) (Partially implemented)
- **Authentication:** Retrieve API key from environment variables (`GEMINI_API_KEY` or `GOOGLE_API_KEY`).
- **Endpoint Structure:** `POST /models/{model}:generateContent?key={api_key}`
- **Client Features:**
  - `GeminiClient` class wrapping Python's standard-library HTTP client.
  - `@` file mention parsing (`@filename` and line ranges); containment checks need strengthening as described below.
  - Rate-limit retry handling (429 / `RESOURCE_EXHAUSTED`) with `Retry-After` header extraction, `retryDelay` parsing, and exponential backoff fallback.

### C. CLI Interface (`yairun_cli/cli.py`) (Partially implemented)
- **Implemented:** `argparse` entry point, interactive conversation, model, temperature, system instruction, thinking and logging options.
- **Planned:** Capture and display API usage metadata on exit, including token counts and modality details when returned.

### D. Testing (`tests/test_client.py`)
- Unit tests using an injected mock transport covering success, errors, file mentions, security traversal, and rate-limit retries.

---

## 3. Advanced Roadmap: Agentic Capabilities & Multi-Step Execution

To evolve the client into an autonomous agent capable of multi-step execution, tool invocation, and skill loading, the following roadmap components are required:

### A. Function Calling & Tool Use (`yairun_cli/client.py`) (Partially implemented)
- **Implemented:** Static tool declarations are sent in the Gemini payload; local file, search, shell, script, skill, and agent functions are dispatched by name.
- **Planned:** Add a registry and schema generation from functions, configurable tool policies, and `tool_config` support.
- **Planned:** Add `/tools` and `/tools desc` commands to inspect available tools and descriptions.
- **Planned:** Process every function call in a model response and return a corresponding result for each, preserving API-required message and signature metadata.

### B. Multi-Turn Conversation History & State (`yairun_cli/client.py`) (Partially implemented)
- **Implemented:** `GeminiClient.chat` retains conversation history; `/clear` resets it and `/compress` manually summarizes it.
- **Planned:** Automatic compaction to save context and tokens; consider a separate `ChatSession` abstraction if needed.

### C. Agent Loop Orchestration (`yairun_cli/client.py`) (Partially implemented)
- **ReAct / Plan-Act-Observe Loop:** Implement an agent runner that:
  1. Sends prompt + available tools to Gemini.
  2. Receives model response (text or function call requests).
  3. Executes requested tool functions locally.
  4. Feeds tool execution results back into the conversation context.
  5. Repeats until a final text answer is reached.

### D. Skill Loading & Execution Framework (`yairun_cli/skills.py`) (Partially implemented)
- **Implemented:** Discover workspace `SKILL.md` files, list/reload/show/activate them through `/skills`, advertise metadata to the model, and register an `activate_skill` tool. Activated content is included when a subsequent chat builds its system instruction. A generic script tool exists but is not sandboxed.
- **Planned — same-turn activation:** Make activated instructions available to the model immediately in the current tool loop, for both skills and agent profiles.
- **Planned — format compatibility:** Parse YAML frontmatter correctly, including multiline and nested values; validate required fields and naming constraints against the [Agent Skills specification](https://agentskills.io/specification). Report malformed or unreadable files rather than silently ignoring them.
- **Planned — resources:** Expose the skill's root path on activation so relative references, assets, and scripts can be located. Apply tool permissions and containment controls before accessing or executing resources.
- **Planned — lifecycle and discovery:** Refresh or remove active definitions on reload, provide deactivation, define collision precedence, and consider user-level skills and enable/disable controls.

### E. Sub-Agent Delegation & Orchestration (`yairun_cli/agents.py`) (Partially implemented)
- **Implemented:** Discover workspace Markdown agent profiles, expose `/agents` list/reload/show/activate commands and `activate_agent`, and append active profile instructions to the main session on subsequent instruction builds.
- **Not yet delegation:** Activation does not start a separate task or context, enforce agent-specific tools or model settings, or return an agent result. Update documentation to call these session roles unless isolated delegation is implemented.
- **Planned — delegation:** Run focused subtasks in isolated contexts with explicit task input, scoped tools and permissions, and structured results returned to the parent. Define model selection and execution limits.
- **Planned — profile compatibility:** Define the supported subset of the draft [dotagentsprotocol.com](https://dotagentsprotocol.com) format, including `id`, `enabled`, optional `config.json`, and global/workspace precedence; validate and report unsupported or malformed settings.
- **Planned — lifecycle:** Reconcile active profiles on reload and support deactivation; avoid accumulating conflicting roles unintentionally.

### F. Tasks (`yairun_cli/tasks.py`)
- **Task Runner / Workflow Automation (`/tasks`):** Support definition, discovery, and execution of structured multi-step tasks or workflows (e.g., build, test, lint, deploy pipelines) within the workspace.

### G. Lifecycle & Event Hooks (`yairun_cli/hooks.py`)
- **Lifecycle & Event Hooks (`/hooks`):** Implement hook mechanisms (pre-tool, post-tool, pre-agent, post-agent, session start/end) allowing custom Python scripts or actions to intercept, validate, or modify agent executions and tool calls.

### H. AIML (ALICE) Integration & Model Thought Verification (`yairun_cli/aiml.py` & `.agents/aiml/*.aiml`) (Partially implemented)
- **Implemented:** A standard-library AIML interpreter loads workspace files and tries pattern matching before Gemini, falling back when no response is produced. Its supported subset and limitations are documented in the README.
- **Implemented:** Optional model thought display and thinking-level configuration.
- **Planned:** Expose AIML querying as a tool or skill; evaluate additional thought handling where supported.

### I. Advanced Unified AI CLI Capabilities
- **Model Provider Agnosticism & Multi-Backend Routing (`yairun_cli/providers.py`):** Abstract LLM backends to support interchangeable providers (OpenAI, Anthropic Claude, Groq, Mistral, Ollama / Local LLMs) alongside Gemini.
- **Dynamic Model Selection & Fallback (`yairun_cli/models.py`):** Automatic model discovery, priority-based fallback for unavailable models, and cost-efficient lightweight model selection when full-power models are unnecessary.
- **Retrieval-Augmented Generation (RAG) & Vector Search (`yairun_cli/rag.py`):** Local vector database indexing and semantic search tools (`search_codebase` / `vector_query`) for repository code and documentation exploration.

### J. Model Context Protocol (MCP) Client & Server Support (`yairun_cli/mcp.py`)
- **Model Context Protocol (MCP) Client & Server Support (`yairun_cli/mcp.py`):** Integrate MCP support to dynamically connect with external MCP servers (databases, GitHub, Slack) for standardized tool discovery.
- **Dynamic Tool Limiting & Relevance Detection (`yairun_cli/tools.py`):** Intelligent filtering and scoping of tools passed to the model based on semantic request detection rather than providing the entire tool registry at once.
- **Session Persistence, Export & Checkpointing (`yairun_cli/sessions.py`):** Save, load, resume, and export interactive conversation histories and session transcripts (`--resume`).
- **Interactive UI / TUI & Streaming (`yairun_cli/tui.py`):** Real-time token streaming (`streamGenerateContent`) and Rich terminal syntax highlighting.
- **Interactive Prompt Input & Cursor Movement (`yairun_cli/cli.py`):** Support for advanced prompt input with cursor movement, line editing, and history navigation.
- **Shell Command Progress Bar & Debug Logging (`yairun_cli/client.py`) (Implemented):** `run_shell_command` displays a spinner and writes captured output to `logging.debug`. Execution safety and timeout controls remain planned below.
- **Configuration Management & Profiles (`yairun_cli/config.py`):** Global and project-level configuration (`~/.yairun/config.yaml`, `.yairun.yaml`) for default models, profiles, and settings.
- **Security, Sandboxing & Permission Prompts (`yairun_cli/security.py`) (Planned):** Require explicit approval or configured policy for high-impact tools and skill activation; define non-interactive behavior. Enforce workspace boundaries using resolved paths and component-aware containment, including symlinks, for file tools and mentions. Shell commands are currently unrestricted: provide appropriate sandboxing or clearly communicate their host access, and add timeout/cancellation and output limits.
- **Plugin Ecosystem & Extension Manager (`yairun_cli/plugins.py`):** Dynamic loading and installation of community plugins and custom tool packages.

### K. Other Usability Improvements
- **Syntax Tree Comparison:** Compare syntax trees without comments.

## 4. Verification Priorities

1. Cover same-turn skill and agent activation with mocked requests, including resource paths.
2. Cover multiple tool calls, errors, approval decisions, timeouts, path-prefix collisions, and symlink escapes.
3. Cover valid and invalid skill/agent formats, duplicate precedence, and reload/deactivation of active definitions.
4. If delegation is implemented, verify context isolation, tool restrictions, task completion, and structured results.
