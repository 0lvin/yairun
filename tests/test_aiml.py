"""Tests for the standard-library AIML interpreter."""

import hashlib
import logging
import os
import xml.etree.ElementTree as ET
from pathlib import Path

import http_mock
import pytest

from yairun_cli import GeminiClient
from yairun_cli.aiml import AIMLManager


def test_aiml_manager_discovery_and_respond(tmp_path):
    """Test aiml manager discovery and respond."""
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

    # The AIML parser treats exact patterns as case-insensitive.
    resp = manager.respond("HELLO")
    assert resp == "Hello human! How can I help you today?"

    resp_name = manager.respond("WHAT IS YOUR NAME")
    assert resp_name == "I am Yairun AIML Bot."

    # Test no match (returns empty string)
    assert manager.respond("UNKNOWN QUERY THAT DOES NOT MATCH ANY PATTERN") == ""
    assert manager.respond("") == ""


def test_gemini_client_aiml_hit_and_fallback(tmp_path):
    """Test gemini client aiml hit and fallback."""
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

    def mock_handler(_request: http_mock.Request) -> http_mock.Response:
        """Return a mocked HTTP response for the request."""
        response_data = {
            "candidates": [
                {"content": {"parts": [{"text": "Gemini fallback response"}]}}
            ]
        }
        return http_mock.Response(200, json=response_data)

    transport = http_mock.MockTransport(mock_handler)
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


def test_aiml_default_rules_can_be_skipped(tmp_path):
    """Return no response for a catch-all rule when defaults are disabled."""
    manager = make_manager(
        tmp_path,
        """
        <category>
            <pattern>HELLO</pattern>
            <template>Exact response</template>
        </category>
        <category>
            <pattern>*</pattern>
            <template>Default response</template>
        </category>
        """,
    )

    assert manager.respond("unknown") == "Default response"
    assert manager.respond("unknown", skip_defaults=True) == ""
    assert manager.respond("HELLO", skip_defaults=True) == "Exact response"


def test_gemini_key_bypasses_aiml_default_rule(tmp_path):
    """Use Gemini for prompts matched only by an AIML catch-all."""
    manager_dir = tmp_path / ".agents" / "aiml"
    manager_dir.mkdir(parents=True)
    (manager_dir / "rules.aiml").write_text(
        """<aiml version="1.0.1">
        <category><pattern>*</pattern><template>AIML default</template></category>
        </aiml>""",
        encoding="utf-8",
    )

    transport = http_mock.MockTransport(
        lambda _request: http_mock.Response(
            200,
            json={
                "candidates": [{"content": {"parts": [{"text": "Gemini response"}]}}]
            },
        )
    )
    with GeminiClient(
        api_key="fake-key", transport=transport, workspace_root=str(tmp_path)
    ) as client:
        assert client.chat("unknown") == "Gemini response"


def test_missing_gemini_key_uses_only_aiml(tmp_path, monkeypatch):
    """Do not make Gemini calls when no API key is configured."""
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    manager_dir = tmp_path / ".agents" / "aiml"
    manager_dir.mkdir(parents=True)
    (manager_dir / "rules.aiml").write_text(
        """<aiml version="1.0.1">
        <category><pattern>HELLO</pattern><template>AIML exact</template></category>
        <category><pattern>*</pattern><template>AIML default</template></category>
        </aiml>""",
        encoding="utf-8",
    )

    with GeminiClient(workspace_root=str(tmp_path)) as client:
        assert client.chat("HELLO") == "AIML exact"
        assert client.chat("unknown") == "AIML default"

    (manager_dir / "rules.aiml").write_text(
        """<aiml version="1.0.1">
        <category><pattern>HELLO</pattern><template>AIML exact</template></category>
        </aiml>""",
        encoding="utf-8",
    )
    with GeminiClient(workspace_root=str(tmp_path)) as client:
        assert client.chat("unknown") == ""


def make_manager(tmp_path, categories, version="1.0.1"):
    """Create an AIML manager populated from the supplied categories."""
    aiml_dir = tmp_path / ".agents" / "aiml"
    aiml_dir.mkdir(parents=True)
    (aiml_dir / "rules.aiml").write_text(
        f'<aiml version="{version}">{categories}</aiml>', encoding="utf-8"
    )
    return AIMLManager(workspace_root=str(tmp_path))


def test_pattern_priority_wildcards_and_normalization(tmp_path):
    """Test pattern priority wildcards and normalization."""
    manager = make_manager(
        tmp_path,
        """
        <category><pattern>_ WORLD</pattern><template>underscore <star/></template></category>
        <category><pattern>HELLO WORLD</pattern><template>exact</template></category>
        <category><pattern>HELLO FRIEND</pattern><template>exact friend</template></category>
        <category><pattern>HELLO *</pattern><template>star <star/></template></category>
        <category><pattern>PAIR * AND *</pattern>
          <template><star index="2"/> / <star/></template>
        </category>
        """,
    )
    assert manager.respond("Hello, world!") == "underscore Hello"
    assert manager.respond("hello friend") == "exact friend"
    assert manager.respond("hello there") == "star there"
    assert manager.respond("hello Jean-Luc") == "star Jean-Luc"
    assert manager.respond("pair one and two words") == "two words / one"
    assert manager.respond("hello") == ""


def test_aiml_2_zero_wildcards_priority_and_category_topic(tmp_path):
    """Test AIML 2.0 matching extensions and inline topic syntax."""
    manager = make_manager(
        tmp_path,
        """
        <category><pattern>HELLO #</pattern><template>sharp <star/></template></category>
        <category><pattern>_ WORLD</pattern><template>underscore <star/></template></category>
        <category><pattern>$HELLO WORLD</pattern><template>priority</template></category>
        <category><pattern>CARE ^ END</pattern><template>caret <star/></template></category>
        <category><pattern>START</pattern>
          <template><think><set name="topic">travel</set></think>started</template></category>
        <category><pattern>WHERE</pattern><topic>TRAVEL</topic>
          <template>category topic</template></category>
        """,
        version="2.0",
    )
    assert manager.respond("hello") == "sharp"
    assert manager.respond("hello world") == "priority"
    assert manager.respond("hello there") == "sharp there"
    assert manager.respond("care end") == "caret"
    assert manager.respond("start") == "started"
    assert manager.respond("where") == "category topic"


def test_aiml_2_1_accepts_mixed_case_patterns(tmp_path):
    """Test mixed-case pattern syntax clarified by AIML 2.0 and 2.1."""
    manager = make_manager(
        tmp_path,
        "<category><pattern>Who is Here</pattern><template>mixed case</template></category>",
        version="2.1",
    )
    assert manager.respond("WHO IS HERE") == "mixed case"


def test_context_predicates_conditions_and_history(tmp_path):
    """Test context predicates conditions and history."""
    manager = make_manager(
        tmp_path,
        """
        <category><pattern>CALL ME *</pattern>
          <template><think><set name="name"><star/></set>
            <set name="topic">SPACE</set></think>Hello <get name="name"/>.</template>
        </category>
        <topic name="SPACE">
          <category><pattern>YES</pattern><that>HELLO *</that>
            <template><thatstar/> <condition name="name">
              <li value="ADA">known</li><li>unknown</li></condition></template>
          </category>
        </topic>
        <category><pattern>YES</pattern><template>generic</template></category>
        <category><pattern>HISTORY</pattern>
          <template><input index="2"/> / <that index="1"/></template></category>
        """,
    )
    assert manager.respond("Call me Ada") == "Hello Ada."
    assert manager.respond("yes") == "Ada known"
    assert manager.respond("history") == "yes / Ada known"
    manager.reload()
    assert manager.respond("yes") == "generic"


def test_aiml_2_sentence_and_response_history(tmp_path):
    """Test AIML 2.0 input, request, response and that indexing."""
    manager = make_manager(
        tmp_path,
        """
        <category><pattern>FIRST</pattern><template>one. two. three.</template></category>
        <category><pattern>SECOND</pattern>
          <template><input/>|<input index="2"/>|<request/>|
            <that/>|<that index="1,2"/>|<response/>. final.</template>
        </category>
        <category><pattern>PAIR * *</pattern>
          <template><star/>|<star index="2"/></template></category>
        """,
    )
    assert manager.respond("first") == "one. two. three."
    assert manager.respond("second") == (
        "second|first|second| three|two|one. two. three.. final."
    )
    assert manager.respond("pair one two three") == "one|two three"


def test_reductions_template_processing_and_inline_learning(tmp_path):
    """Test reductions template processing and inline learning."""
    manager = make_manager(
        tmp_path,
        """
        <category><pattern>HELLO *</pattern>
          <template>Hello <formal><star/></formal></template></category>
        <category><pattern>HI *</pattern><template><srai>HELLO <star/></srai></template></category>
        <category><pattern>REMEMBER *</pattern><template>
          <learn><category><pattern>RECALL</pattern>
            <template><eval><star/></eval></template></category></learn>Saved
        </template></category>
        <category><pattern>LOOP</pattern><template><srai>LOOP</srai></template></category>
        """,
    )
    assert manager.respond("hi world") == "Hello World"
    assert manager.respond("remember apples") == "Saved"
    assert manager.respond("recall") == "apples"
    with pytest.raises(RuntimeError, match="symbolic reduction"):
        manager.respond("loop")
    manager.reload()
    assert manager.respond("recall") == ""


def test_learnf_persists_inline_categories_across_reload(tmp_path):
    """Persist learned categories in a learnf AIML file."""
    manager = make_manager(
        tmp_path,
        """
        <category><pattern>REMEMBER FOREVER *</pattern><template>
          <learnf><category><pattern>RECALL FOREVER</pattern>
            <template><eval><star/></eval></template></category></learnf>Saved forever
        </template></category>
        """,
        version="2.1",
    )

    assert manager.respond("remember forever apples") == "Saved forever"
    assert manager.respond("recall forever") == "apples"
    manager.reload()
    assert manager.respond("recall forever") == "apples"
    assert (tmp_path / ".agents" / "aiml" / "learnf.aiml").is_file()


def test_learn_and_learnf_support_local_aiml_files(tmp_path):
    """Load categories from local AIML files for learn and learnf."""
    (tmp_path / "external.aiml").write_text(
        """<aiml version="2.1">
        <category><pattern>EXTERNAL RECALL</pattern><template>External answer</template></category>
        <topic name="EXTERNAL">
          <category><pattern>TOPIC RECALL</pattern><template>Topic answer</template></category>
        </topic>
        </aiml>""",
        encoding="utf-8",
    )
    manager = make_manager(
        tmp_path,
        """
        <category><pattern>LOAD EXTERNAL</pattern>
          <template><learn>external.aiml</learn>Loaded</template></category>
        <category><pattern>LOAD FOREVER</pattern>
          <template><learnf>external.aiml</learnf>Loaded forever</template></category>
        <category><pattern>START TOPIC</pattern>
          <template><think><set name="topic">EXTERNAL</set></think>Ready</template></category>
        """,
        version="2.1",
    )

    assert manager.respond("load external") == "Loaded"
    assert manager.respond("external recall") == "External answer"
    assert manager.respond("load forever") == "Loaded forever"
    assert manager.respond("external recall") == "External answer"
    assert manager.respond("start topic") == "Ready"
    assert manager.respond("topic recall") == "Topic answer"
    manager.reload()
    assert manager.respond("external recall") == "External answer"
    assert manager.respond("start topic") == "Ready"
    assert manager.respond("topic recall") == "Topic answer"


def test_context_wildcards_and_history_extensions(tmp_path):
    """Test context wildcards and history extensions."""
    manager = make_manager(
        tmp_path,
        """
        <category><pattern>BEGIN *</pattern>
          <template><think><set name="topic">ABOUT <star/></set></think>READY <star/></template>
        </category>
        <topic name="ABOUT *">
          <category><pattern>CONTINUE</pattern><that>READY *</that>
            <template><thatstar/> / <topicstar/></template>
          </category>
        </topic>
        <category><pattern>PREVIOUS</pattern><template><that index="2,*"/></template></category>
        """,
    )
    assert manager.respond("begin astronomy") == "READY astronomy"
    assert manager.respond("continue") == "astronomy / astronomy"
    assert manager.respond("previous") == "READY astronomy"


def test_loading_errors_and_unsupported_elements_are_visible(tmp_path, caplog):
    """Test loading errors and unsupported elements are visible."""
    manager = make_manager(
        tmp_path,
        "<category><pattern>BAD</pattern><template><unknown/></template></category>",
    )
    assert "Unsupported AIML elements" in caplog.text
    with pytest.raises(ValueError, match="Unsupported AIML element"):
        manager.respond("bad")
    (tmp_path / ".agents" / "aiml" / "broken.aiml").write_text(
        "<aiml>", encoding="utf-8"
    )
    manager.reload()
    assert "Cannot load AIML file" in caplog.text
    assert len(manager.loaded_files) == 1


def test_missing_capture_is_reported_without_breaking_response(tmp_path, caplog):
    """Test missing capture is reported without breaking response."""
    manager = make_manager(
        tmp_path,
        "<category><pattern>HELLO</pattern><template>Hello <star/>!</template></category>",
    )
    assert manager.respond("hello") == "Hello !"
    assert "AIML <star> index 1 is out of range" in caplog.text


def test_bundled_corpus_structure_and_real_rule():
    """Test bundled corpus structure and real rule."""
    root = Path(__file__).resolve().parents[1]
    directory = root / ".agents" / "aiml"
    digests = {}
    for path in directory.glob("*.aiml"):
        document = ET.parse(path).getroot()
        assert document.tag == "aiml", path
        canonical = ET.canonicalize(from_file=path, strip_text=True)
        digest = hashlib.sha256(canonical.encode()).hexdigest()
        assert digest not in digests, (path, digests.get(digest))
        digests[digest] = path
        for element in document:
            categories = list(element) if element.tag == "topic" else [element]
            for category in categories:
                assert category.tag == "category", path
                assert [child.tag for child in category] in (
                    ["pattern", "template"],
                    ["pattern", "that", "template"],
                ), path
    manager = AIMLManager(workspace_root=str(root))
    assert len(manager.loaded_files) == len(list(directory.glob("*.aiml")))
    assert manager.respond("who created aiml") == "Dr. Richard S. Wallace created AIML."


def test_default_fallback_rule_warning(tmp_path, caplog):
    """Test that parsing a wildcard default rule logs a warning."""
    with caplog.at_level(logging.DEBUG):
        make_manager(
            tmp_path,
            """
           <category><pattern>*</pattern><template>Default fallback</template></category>
           """,
        )
        assert "Found default/fallback AIML rule with pattern '*'" in caplog.text
