"""Standard-library helpers for structural and normalized code tools."""

import hashlib
import os
import pathlib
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
