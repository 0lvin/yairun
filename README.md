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
from gemini_runner import GeminiClient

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
gemini-runner "Write a haiku about coding." --temperature 0.5
```

### Conversation Mode & Built-in File Reading Tool
- **Conversation Mode:** Run `gemini-runner` without a prompt to start an interactive multi-turn conversation session. Type `exit`, `quit`, or `q` to stop.
- **File Reading Tool (`@filename`):** Mention any file in your prompt (e.g., `gemini-runner "Summarize @README.md"`) to automatically read and include the file content securely with workspace containment validation. The engine announces tool execution (`[Tool: Reading file ...]`).

## Testing

Run tests with `pytest`:

```bash
pytest
```
