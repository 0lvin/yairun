"""Tests for normalized and structural code tools."""

from yairun_cli.client import GeminiClient
from yairun_cli.code_tools import (
    compare_files,
    find_code_duplicates,
    list_code_blocks,
    normalize_code,
    restore_comments,
)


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


def test_find_code_duplicates_uses_normalized_content(tmp_path):
    """Find a duplicate with different comments and formatting."""
    (tmp_path / "reference.c").write_text(
        "int result(void) {\nreturn 42;\n}\n", encoding="utf-8"
    )
    duplicate = tmp_path / "ported"
    duplicate.mkdir()
    (duplicate / "copy.c").write_text(
        "int result(void){/* port note */return 42;}\n", encoding="utf-8"
    )
    (duplicate / "different.c").write_text(
        "int result(void){return 41;}\n", encoding="utf-8"
    )

    result = find_code_duplicates(str(tmp_path), "reference.c")

    assert result["matches"] == [
        {
            "file_path": "ported/copy.c",
            "normalized_hash": result["reference_normalized_hash"],
            "size": len((duplicate / "copy.c").read_bytes()),
        }
    ]


def test_find_code_duplicates_respects_limit(tmp_path):
    """Stop scanning after the configured number of matches."""
    (tmp_path / "reference.txt").write_text("same", encoding="utf-8")
    (tmp_path / "a.txt").write_text("same", encoding="utf-8")
    (tmp_path / "b.txt").write_text("same", encoding="utf-8")
    (tmp_path / "binary.bin").write_bytes(b"\xff\xfe")

    result = find_code_duplicates(
        str(tmp_path), "reference.txt", language="plain", limit=1
    )

    assert result["match_count"] == 1
    assert result["matches"][0]["file_path"] == "a.txt"
    assert result["scanned_files"] == 1
    assert result["skipped"] == []


def test_find_code_duplicates_tool_rejects_directory_escape(tmp_path):
    """Reject a scan rooted outside the workspace."""
    (tmp_path / "reference.c").write_text("int value;\n", encoding="utf-8")
    client = GeminiClient(api_key="test", workspace_root=str(tmp_path))

    result = client._execute_find_code_duplicates("reference.c", dir_path="..")

    assert "outside workspace root" in result["error"]


def test_list_code_blocks_reports_nested_ranges_and_ignores_literals(tmp_path):
    """Return nested blocks while ignoring braces inside literals and comments."""
    source = tmp_path / "blocks.c"
    source.write_text(
        """
int run(void) {
    char *text = "{not a block}";
    // }
    if (text != NULL) {
        return 1;
    }
    return 0;
}
""".lstrip(),
        encoding="utf-8",
    )

    result = list_code_blocks(str(tmp_path), "blocks.c")

    assert result["block_count"] == 2
    assert result["blocks"][0]["header"] == "int run(void)"
    assert result["blocks"][0]["start_line"] == 1
    assert result["blocks"][0]["end_line"] == 8
    assert result["blocks"][1]["header"] == "if (text != NULL)"
    assert result["blocks"][1]["depth"] == 1


def test_list_code_blocks_rejects_unbalanced_source(tmp_path):
    """Report malformed delimiters rather than returning a partial result."""
    (tmp_path / "broken.c").write_text("int run(void) {", encoding="utf-8")
    client = GeminiClient(api_key="test", workspace_root=str(tmp_path))

    result = client._execute_list_code_blocks("broken.c")

    assert "Unclosed opening brace" in result["error"]


def test_restore_comments_dry_run_then_apply_equivalent_file(tmp_path):
    """Preview and then apply whole-file restoration for equivalent C code."""
    reference = tmp_path / "reference.c"
    candidate = tmp_path / "candidate.c"
    source = "/* license */\nint run(void) {\n    return 1;\n}\n"
    reference.write_text(source, encoding="utf-8")
    candidate.write_text("int run(void){return 1;// generated\n}\n", encoding="utf-8")

    preview = restore_comments(str(tmp_path), "reference.c", "candidate.c")

    assert preview["dry_run"] is True
    assert preview["changed"] is True
    assert preview["changes"][0]["kind"] == "whole_file"
    assert "license" not in candidate.read_text(encoding="utf-8")

    applied = restore_comments(
        str(tmp_path), "reference.c", "candidate.c", dry_run=False
    )
    assert applied["applied"] is True
    assert candidate.read_text(encoding="utf-8") == source


def test_restore_comments_matches_only_equivalent_top_level_blocks(tmp_path):
    """Restore a matching function while leaving a changed function untouched."""
    (tmp_path / "reference.c").write_text(
        "/* add note */\nint add(int n) { return n + 1; }\n"
        "int keep(int n) { return n * 2; }\n",
        encoding="utf-8",
    )
    candidate = tmp_path / "candidate.c"
    candidate.write_text(
        "int add(int n){return n+1;}\nint keep(int n){return n*3;}\n",
        encoding="utf-8",
    )

    result = restore_comments(
        str(tmp_path), "reference.c", "candidate.c", dry_run=False
    )

    assert result["change_count"] == 1
    assert result["changes"][0]["header"] == "int add(int n)"
    assert candidate.read_text(encoding="utf-8") == (
        "/* add note */\nint add(int n) { return n + 1; }\n"
        "int keep(int n){return n*3;}\n"
    )


def test_restore_comments_skips_ambiguous_reference_blocks(tmp_path):
    """Skip candidates when multiple reference blocks have the same code hash."""
    (tmp_path / "reference.c").write_text(
        "if (ready) { run(); }\nif (ready) { run(); }\n",
        encoding="utf-8",
    )
    candidate = tmp_path / "candidate.c"
    candidate.write_text("if (ready){/*candidate*/run();}\n", encoding="utf-8")
    client = GeminiClient(api_key="test", workspace_root=str(tmp_path))

    result = client._execute_restore_comments("reference.c", "candidate.c")

    assert result["change_count"] == 0
    assert result["ambiguous_blocks"] == 1
