"""Tests for normalized and structural code tools."""

from yairun_cli.client import GeminiClient
from yairun_cli.code_tools import compare_files, normalize_code


def test_normalize_c_code_preserves_strings_while_removing_comments():
    """Remove C comments without changing comment markers inside strings."""
    source = """
    value = "http://example.test"; /* stale comment */
    // remove this line
    return value;
    """
    normalized = normalize_code(source, "c", True, True)

    assert normalized == 'value="http://example.test";return value;'


def test_normalize_python_comments():
    """Remove Python comments while preserving hash characters in strings."""
    source = 'value = "#not-a-comment"  # stale\nreturn value\n'

    assert (
        normalize_code(source, "python", True, True)
        == 'value="#not-a-comment"return value'
    )


def test_compare_files_reports_normalized_match(tmp_path):
    """Report equivalence after comments and formatting are normalized."""
    (tmp_path / "source.c").write_text(
        "int run(void) {\n    return 1; /* source */\n}\n", encoding="utf-8"
    )
    (tmp_path / "candidate.c").write_text(
        "int run(void){return 1;// ported\n}\n", encoding="utf-8"
    )

    result = compare_files(
        str(tmp_path),
        "source.c",
        "candidate.c",
        ignore_comments=True,
        ignore_whitespace=True,
    )

    assert result["exact_match"] is False
    assert result["normalized_match"] is True
    assert result["reference_normalized_hash"] == result["candidate_normalized_hash"]


def test_compare_files_rejects_path_escape(tmp_path):
    """Reject source paths resolved outside the workspace."""
    outside = tmp_path.parent / "outside-code-tools.c"
    outside.write_text("int value;\n", encoding="utf-8")
    (tmp_path / "inside.c").write_text("int value;\n", encoding="utf-8")
    client = GeminiClient(api_key="test", workspace_root=str(tmp_path))

    result = client._execute_compare_files(
        "../outside-code-tools.c", "inside.c", language="c"
    )

    assert "outside workspace root" in result["error"]
