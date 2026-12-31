"""Standard-library helpers for structural and normalized code tools."""

import hashlib
import os
import pathlib
import stat
import tempfile
from bisect import bisect_right
from typing import Any


class CodeToolError(ValueError):
    """Report an invalid or unsafe code-tool request."""


def _workspace_file(workspace_root: str, file_path: str) -> pathlib.Path:
    """Resolve and validate a file beneath the workspace root."""
    if not isinstance(file_path, str) or not file_path.strip():
        raise CodeToolError("File path must be a non-empty string.")
    root = pathlib.Path(workspace_root).resolve()
    candidate = (root / file_path).resolve()
    try:
        candidate.relative_to(root)
    except ValueError as error:
        raise CodeToolError(
            f"Security error: File path '{file_path}' resolves outside workspace root."
        ) from error
    if not candidate.is_file():
        raise CodeToolError(f"File not found: {file_path}")
    return candidate


def _workspace_directory(workspace_root: str, dir_path: str) -> pathlib.Path:
    """Resolve and validate a directory beneath the workspace root."""
    if not isinstance(dir_path, str) or not dir_path.strip():
        raise CodeToolError("Directory path must be a non-empty string.")
    root = pathlib.Path(workspace_root).resolve()
    candidate = (root / dir_path).resolve()
    try:
        candidate.relative_to(root)
    except ValueError as error:
        raise CodeToolError(
            f"Security error: Directory path '{dir_path}' resolves outside workspace root."
        ) from error
    if not candidate.is_dir():
        raise CodeToolError(f"Directory not found: {dir_path}")
    return candidate


def _infer_language(file_path: str, language: str | None) -> str:
    """Infer a supported comment syntax from an explicit language or extension."""
    if language:
        normalized = language.lower().lstrip(".")
        aliases = {
            "plain": "plain",
            "py": "python",
            "python": "python",
            "c": "c",
            "h": "c",
            "cc": "c",
            "cpp": "c",
            "cxx": "c",
            "hpp": "c",
            "asl": "c",
        }
        if normalized not in aliases:
            raise CodeToolError(
                "Language must be auto, plain, python, or a C-like language."
            )
        return aliases[normalized]
    return "python" if pathlib.Path(file_path).suffix.lower() == ".py" else "c"


def _remove_comments(text: str, language: str) -> str:
    """Remove line and block comments while preserving quoted literals."""
    if language == "plain":
        return text

    result: list[str] = []
    index = 0
    quote: str | None = None
    triple_quote = False
    escaped = False

    while index < len(text):
        char = text[index]
        if quote is not None:
            result.append(char)
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif triple_quote and text.startswith(quote * 3, index):
                result.extend(text[index + 1 : index + 3])
                index += 3
                quote = None
                triple_quote = False
                continue
            elif not triple_quote and char == quote:
                quote = None
            index += 1
            continue

        if char in {"'", '"'}:
            if language == "python" and text.startswith(char * 3, index):
                quote = char
                triple_quote = True
                result.extend(char * 3)
                index += 3
                continue
            quote = char
            result.append(char)
            index += 1
            continue

        if language == "python" and char == "#":
            end = text.find("\n", index)
            if end == -1:
                result.append("\n")
                break
            result.append("\n")
            index = end + 1
            continue

        if language == "c" and text.startswith("//", index):
            end = text.find("\n", index + 2)
            if end == -1:
                break
            result.append("\n")
            index = end + 1
            continue

        if language == "c" and text.startswith("/*", index):
            end = text.find("*/", index + 2)
            if end == -1:
                result.append(" ")
                break
            result.append(" ")
            index = end + 2
            continue

        result.append(char)
        index += 1

    return "".join(result)


def normalize_code(
    text: str,
    language: str = "c",
    ignore_comments: bool = False,
    ignore_whitespace: bool = False,
) -> str:
    """Normalize code for deterministic comment and formatting comparisons."""
    normalized = _remove_comments(text, language) if ignore_comments else text
    if ignore_whitespace:
        collapsed: list[str] = []
        quote: str | None = None
        triple_quote = False
        escaped = False
        pending_space = False
        index = 0
        while index < len(normalized):
            char = normalized[index]
            if quote is not None:
                if pending_space:
                    collapsed.append(" ")
                    pending_space = False
                collapsed.append(char)
                if escaped:
                    escaped = False
                elif char == "\\":
                    escaped = True
                elif triple_quote and normalized.startswith(quote * 3, index):
                    collapsed.extend(normalized[index + 1 : index + 3])
                    index += 3
                    quote = None
                    triple_quote = False
                    continue
                elif not triple_quote and char == quote:
                    quote = None
                index += 1
                continue
            if char.isspace():
                pending_space = True
                index += 1
                continue
            if char in {"'", '"'}:
                if language == "python" and normalized.startswith(char * 3, index):
                    quote = char
                    triple_quote = True
                    collapsed.extend(char * 3)
                    pending_space = False
                    index += 3
                    continue
                if pending_space and collapsed and collapsed[-1][-1].isalnum():
                    collapsed.append(" ")
                pending_space = False
                quote = char
                collapsed.append(char)
                index += 1
                continue
            if (
                pending_space
                and collapsed
                and (collapsed[-1][-1].isalnum() or collapsed[-1][-1] == "_")
                and (char.isalnum() or char in {"_", "$"})
            ):
                collapsed.append(" ")
            pending_space = False
            collapsed.append(char)
            index += 1
        normalized = "".join(collapsed)
    return normalized


def compare_files(
    workspace_root: str,
    reference_path: str,
    candidate_path: str,
    ignore_comments: bool = False,
    ignore_whitespace: bool = False,
    language: str | None = None,
) -> dict[str, Any]:
    """Compare two workspace files exactly and after optional normalization."""
    reference_file = _workspace_file(workspace_root, reference_path)
    candidate_file = _workspace_file(workspace_root, candidate_path)
    try:
        reference_text = reference_file.read_text(encoding="utf-8")
        candidate_text = candidate_file.read_text(encoding="utf-8")
    except UnicodeError as error:
        raise CodeToolError(f"Files must contain valid UTF-8 text: {error}") from error

    syntax = _infer_language(reference_path, language)
    normalized_reference = normalize_code(
        reference_text, syntax, ignore_comments, ignore_whitespace
    )
    normalized_candidate = normalize_code(
        candidate_text, syntax, ignore_comments, ignore_whitespace
    )
    return {
        "success": True,
        "reference_path": reference_path,
        "candidate_path": candidate_path,
        "language": syntax,
        "exact_match": reference_text == candidate_text,
        "normalized_match": normalized_reference == normalized_candidate,
        "reference_normalized_hash": hashlib.sha256(
            normalized_reference.encode("utf-8")
        ).hexdigest(),
        "candidate_normalized_hash": hashlib.sha256(
            normalized_candidate.encode("utf-8")
        ).hexdigest(),
        "reference_size": len(reference_text.encode("utf-8")),
        "candidate_size": len(candidate_text.encode("utf-8")),
    }


def find_code_duplicates(
    workspace_root: str,
    reference_path: str,
    dir_path: str = ".",
    ignore_comments: bool = True,
    ignore_whitespace: bool = True,
    language: str | None = None,
    limit: int = 100,
) -> dict[str, Any]:
    """Find workspace files with content normalized like a reference file."""
    if limit < 1 or limit > 1000:
        raise CodeToolError("Limit must be between 1 and 1000.")
    reference_file = _workspace_file(workspace_root, reference_path)
    directory = _workspace_directory(workspace_root, dir_path)
    root = pathlib.Path(workspace_root).resolve()
    try:
        reference_text = reference_file.read_text(encoding="utf-8")
    except UnicodeError as error:
        raise CodeToolError(
            f"Reference file must contain valid UTF-8 text: {error}"
        ) from error

    syntax = _infer_language(reference_path, language)
    normalized_reference = normalize_code(
        reference_text, syntax, ignore_comments, ignore_whitespace
    )
    reference_hash = hashlib.sha256(normalized_reference.encode("utf-8")).hexdigest()
    matches: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []
    scanned = 0

    for current_root, directories, filenames in os.walk(directory):
        directories[:] = sorted(
            name
            for name in directories
            if name != ".git" and not (pathlib.Path(current_root) / name).is_symlink()
        )
        for filename in sorted(filenames):
            candidate = pathlib.Path(current_root) / filename
            if candidate.resolve() == reference_file:
                continue
            scanned += 1
            try:
                relative = candidate.resolve().relative_to(root).as_posix()
                if not candidate.is_file():
                    continue
                candidate_text = candidate.read_text(encoding="utf-8")
            except ValueError:
                skipped.append(
                    {"path": str(candidate), "reason": "outside workspace root"}
                )
                continue
            except (OSError, UnicodeError) as error:
                skipped.append({"path": filename, "reason": str(error)})
                continue
            normalized_candidate = normalize_code(
                candidate_text, syntax, ignore_comments, ignore_whitespace
            )
            if normalized_candidate != normalized_reference:
                continue
            matches.append(
                {
                    "file_path": relative,
                    "normalized_hash": reference_hash,
                    "size": len(candidate_text.encode("utf-8")),
                }
            )
            if len(matches) >= limit:
                break
        if len(matches) >= limit:
            break

    return {
        "success": True,
        "reference_path": reference_path,
        "dir_path": dir_path,
        "language": syntax,
        "reference_normalized_hash": reference_hash,
        "matches": matches,
        "match_count": len(matches),
        "scanned_files": scanned,
        "skipped": skipped,
    }


def list_code_blocks(
    workspace_root: str,
    file_path: str,
    language: str | None = None,
    limit: int = 100,
) -> dict[str, Any]:
    """List balanced brace blocks with exact source offsets for C-like code."""
    if limit < 1 or limit > 1000:
        raise CodeToolError("Limit must be between 1 and 1000.")
    source_file = _workspace_file(workspace_root, file_path)
    try:
        text = source_file.read_text(encoding="utf-8")
    except UnicodeError as error:
        raise CodeToolError(f"File must contain valid UTF-8 text: {error}") from error

    syntax = _infer_language(file_path, language)
    if syntax != "c":
        raise CodeToolError("list_code_blocks currently supports only C-like syntax.")

    line_starts = [0]
    line_starts.extend(index + 1 for index, char in enumerate(text) if char == "\n")
    stack: list[tuple[int, int, int]] = []
    blocks: list[dict[str, Any]] = []
    quote: str | None = None
    escaped = False
    index = 0

    while index < len(text):
        char = text[index]
        if quote is not None:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
            index += 1
            continue
        if char in {"'", '"'}:
            quote = char
            index += 1
            continue
        if text.startswith("//", index):
            end = text.find("\n", index + 2)
            index = len(text) if end == -1 else end + 1
            continue
        if text.startswith("/*", index):
            end = text.find("*/", index + 2)
            if end == -1:
                raise CodeToolError("Unclosed block comment.")
            index = end + 2
            continue
        if char == "{":
            boundary = max(
                text.rfind(";", 0, index),
                text.rfind("{", 0, index),
                text.rfind("}", 0, index),
            )
            start = boundary + 1
            while start < index and text[start].isspace():
                start += 1
            stack.append((start, index, len(stack)))
            index += 1
            continue
        if char == "}":
            if not stack:
                raise CodeToolError(f"Unmatched closing brace at byte offset {index}.")
            start, opening, depth = stack.pop()
            content = text[start : index + 1]
            header = text[start:opening].strip()
            normalized = normalize_code(content, "c", True, True)
            blocks.append(
                {
                    "start_offset": start,
                    "end_offset": index + 1,
                    "start_line": bisect_right(line_starts, start),
                    "end_line": bisect_right(line_starts, index),
                    "depth": depth,
                    "header": header,
                    "preview": content[:120],
                    "normalized_hash": hashlib.sha256(
                        normalized.encode("utf-8")
                    ).hexdigest(),
                }
            )
            index += 1
            continue
        index += 1

    if quote is not None:
        raise CodeToolError("Unclosed string or character literal.")
    if stack:
        raise CodeToolError(f"Unclosed opening brace at byte offset {stack[-1][1]}.")

    blocks.sort(key=lambda block: (block["start_offset"], -block["end_offset"]))
    total_block_count = len(blocks)
    if len(blocks) > limit:
        blocks = blocks[:limit]
    return {
        "success": True,
        "file_path": file_path,
        "language": syntax,
        "blocks": blocks,
        "block_count": len(blocks),
        "total_block_count": total_block_count,
        "truncated": len(blocks) < total_block_count,
    }


def restore_comments(
    workspace_root: str,
    reference_path: str,
    candidate_path: str,
    dry_run: bool = True,
    language: str | None = None,
) -> dict[str, Any]:
    """Restore source formatting and comments into equivalent C-like code."""
    reference_file = _workspace_file(workspace_root, reference_path)
    candidate_file = _workspace_file(workspace_root, candidate_path)
    try:
        reference_text = reference_file.read_text(encoding="utf-8")
        candidate_text = candidate_file.read_text(encoding="utf-8")
    except UnicodeError as error:
        raise CodeToolError(f"Files must contain valid UTF-8 text: {error}") from error

    syntax = _infer_language(reference_path, language)
    if syntax != "c":
        raise CodeToolError("restore_comments currently supports only C-like syntax.")

    if candidate_text == reference_text:
        return {
            "success": True,
            "reference_path": reference_path,
            "candidate_path": candidate_path,
            "dry_run": dry_run,
            "changed": False,
            "change_count": 0,
            "ambiguous_blocks": 0,
            "changes": [],
        }

    ambiguous_blocks = 0
    if normalize_code(reference_text, "c", True, True) == normalize_code(
        candidate_text, "c", True, True
    ):
        changes = [
            {
                "kind": "whole_file",
                "start_line": 1,
                "end_line": candidate_text.count("\n") + 1,
                "reference_path": reference_path,
            }
        ]
        restored_text = reference_text
        applied = False
    else:
        reference_result = list_code_blocks(
            workspace_root, reference_path, "c", limit=1000
        )
        candidate_result = list_code_blocks(
            workspace_root, candidate_path, "c", limit=1000
        )
        if reference_result["truncated"] or candidate_result["truncated"]:
            raise CodeToolError(
                "Cannot restore comments from files containing more than 1000 blocks."
            )

        reference_blocks: dict[str, list[dict[str, Any]]] = {}
        for block in reference_result["blocks"]:
            if block["depth"] == 0:
                reference_blocks.setdefault(block["normalized_hash"], []).append(block)

        edits: list[tuple[int, int, str, dict[str, Any]]] = []
        for block in candidate_result["blocks"]:
            if block["depth"] != 0:
                continue
            sources = reference_blocks.get(block["normalized_hash"], [])
            if not sources:
                continue
            if len(sources) != 1:
                ambiguous_blocks += 1
                continue
            source = sources[0]
            replacement = reference_text[source["start_offset"] : source["end_offset"]]
            current = candidate_text[block["start_offset"] : block["end_offset"]]
            if replacement == current:
                continue
            edits.append(
                (
                    block["start_offset"],
                    block["end_offset"],
                    replacement,
                    {
                        "kind": "block",
                        "start_line": block["start_line"],
                        "end_line": block["end_line"],
                        "header": block["header"],
                    },
                )
            )

        changes = [edit[3] for edit in edits]
        restored_text = candidate_text
        for start, end, replacement, _metadata in sorted(
            edits, reverse=True, key=lambda edit: edit[0]
        ):
            restored_text = restored_text[:start] + replacement + restored_text[end:]
        applied = False

    if changes and not dry_run:
        file_mode = stat.S_IMODE(candidate_file.stat().st_mode)
        descriptor, temporary_name = tempfile.mkstemp(
            dir=candidate_file.parent,
            prefix=f".{candidate_file.name}.",
            suffix=".restore",
            text=True,
        )
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as temporary_file:
                temporary_file.write(restored_text)
            os.chmod(temporary_name, file_mode)
            os.replace(temporary_name, candidate_file)
            applied = True
        except Exception:
            try:
                os.unlink(temporary_name)
            except FileNotFoundError:
                pass
            raise

    return {
        "success": True,
        "reference_path": reference_path,
        "candidate_path": candidate_path,
        "dry_run": dry_run,
        "changed": bool(changes),
        "applied": applied,
        "change_count": len(changes),
        "ambiguous_blocks": ambiguous_blocks,
        "changes": changes,
    }
