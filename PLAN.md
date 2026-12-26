# Minimal Python Gemini Client Plan (`httpx`) & Agentic Roadmap

## 1. Project Structure & Setup
Create a lightweight Python package structure:
```
gemini-client-py/
├── pyproject.toml         # Project metadata & dependencies (httpx, pytest)
├── PLAN.md                # This architectural plan & agentic roadmap
├── README.md              # Usage instructions & setup guide
├── gemini_client/
│   ├── __init__.py        # Package exports
│   ├── client.py          # Core Gemini API client using httpx
│   ├── agent.py           # Multi-step agent loop & tool orchestrator (Roadmap)
│   ├── tools.py           # Function calling / tool definitions (Roadmap)
│   ├── skills.py          # Skill loading & execution framework (Roadmap)
│   └── cli.py             # Command-line interface using argparse
└── tests/
    └── test_client.py     # Unit tests using httpx MockTransport / pytest
```

---

## 2. Core Components (Implemented)

### A. Dependencies (`pyproject.toml`)
- **Runtime:** `httpx >= 0.24.0`
- **Development/Testing:** `pytest >= 7.0.0`

### B. Core API Client (`gemini_client/client.py`)
- **Authentication:** Retrieve API key from environment variables (`GEMINI_API_KEY` or `GOOGLE_API_KEY`).
- **Endpoint Structure:** `POST /models/{model}:generateContent?key={api_key}`
- **Client Features:**
  - `GeminiClient` class wrapping `httpx.Client`.
  - `@` file mention parsing (`@filename`) with workspace security boundary enforcement.
  - Rate-limit retry handling (429 / `RESOURCE_EXHAUSTED`) with `Retry-After` header extraction, `retryDelay` parsing, and exponential backoff fallback.

### C. CLI Interface (`gemini_client/cli.py`)
- `argparse` entry point supporting prompt execution, temperature, model selection, and system instructions.

### D. Testing (`tests/test_client.py`)
- Unit tests using `httpx.MockTransport` covering success, errors, file mentions, security traversal, and rate-limit retries.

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

### F. AIML (ALICE) Integration (`gemini_client/aiml.py` & `.agents/aiml/*.aiml`)
- **AIML Parser / Engine:** Integrate an AIML (Artificial Intelligence Markup Language / ALICE) parser or interpreter engine to load and process AIML bot files located in `.agents/aiml/*.aiml`.
- **Hybrid Conversation & Fallback:** Integrate AIML pattern matching alongside Gemini LLM generation, allowing deterministic AIML responses for patterned intents or fallback handling.
- **AIML Tool / Skill:** Expose AIML bot querying as a tool or skill to the Gemini agent or CLI interface.
