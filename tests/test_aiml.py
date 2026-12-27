import os

import httpx

from yairun_cli import GeminiClient
from yairun_cli.aiml import AIMLManager


def test_aiml_manager_discovery_and_respond(tmp_path):
    aiml_dir = tmp_path / ".agents" / "aiml"
    aiml_dir.mkdir(parents=True, exist_ok=True)

    sample_aiml = aiml_dir / "test.aiml"
    sample_aiml.write_text(
        """<?xml version="1.0" encoding="UTF-8"?>
<aiml version="1.0.1">
    <category>
        <pattern>HELLO</pattern>
        <template>Hello human! How can I help you today?</template>
    </category>
    <category>
        <pattern>WHAT IS YOUR NAME</pattern>
        <template>I am Yairun AIML Bot.</template>
    </category>
</aiml>
""",
        encoding="utf-8",
    )

    manager = AIMLManager(workspace_root=str(tmp_path))
    assert "test.aiml" in [os.path.basename(f) for f in manager.loaded_files]

    # Test exact match responses (case-insensitive usually handled by aiml parser or uppercase patterns)
    resp = manager.respond("HELLO")
    assert resp == "Hello human! How can I help you today?"

    resp_name = manager.respond("WHAT IS YOUR NAME")
    assert resp_name == "I am Yairun AIML Bot."

    # Test no match (returns empty string)
    assert manager.respond("UNKNOWN QUERY THAT DOES NOT MATCH ANY PATTERN") == ""
    assert manager.respond("") == ""


def test_gemini_client_aiml_hit_and_fallback(tmp_path):
    aiml_dir = tmp_path / ".agents" / "aiml"
    aiml_dir.mkdir(parents=True, exist_ok=True)

    sample_aiml = aiml_dir / "test.aiml"
    sample_aiml.write_text(
        """<?xml version="1.0" encoding="UTF-8"?>
<aiml version="1.0.1">
    <category>
        <pattern>PING</pattern>
        <template>PONG</template>
    </category>
</aiml>
""",
        encoding="utf-8",
    )

    def mock_handler(request: httpx.Request) -> httpx.Response:
        response_data = {
            "candidates": [
                {"content": {"parts": [{"text": "Gemini fallback response"}]}}
            ]
        }
        return httpx.Response(200, json=response_data)

    transport = httpx.MockTransport(mock_handler)
    with GeminiClient(
        api_key="fake-key", transport=transport, workspace_root=str(tmp_path)
    ) as client:
        # 1. AIML hit (should not call Gemini API)
        res1 = client.chat("PING")
        assert res1 == "PONG"
        assert len(client.history) == 2
        assert client.history[0]["role"] == "user"
        assert client.history[1]["role"] == "model"
        assert client.history[1]["parts"][0]["text"] == "PONG"

        # 2. AIML miss -> Gemini fallback
        res2 = client.chat("Complex prompt for Gemini")
        assert res2 == "Gemini fallback response"
        # History should now include PING/PONG turns + user prompt + Gemini model response
        assert len(client.history) == 4
        assert client.history[2]["role"] == "user"
        assert client.history[2]["parts"][0]["text"] == "Complex prompt for Gemini"
        assert client.history[3]["role"] == "model"
        assert client.history[3]["parts"][0]["text"] == "Gemini fallback response"
