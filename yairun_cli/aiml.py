"""A small, standard-library AIML interpreter for workspace rule files."""

import copy
import html
import logging
import os
import random
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path

logger = logging.getLogger(__name__)

_THAT = "<that>"
_TOPIC = "<topic>"
_SEPARATORS = {_THAT, _TOPIC}
_HTML = {"a", "br", "em", "img", "li", "p", "ul"}
_TEMPLATE_TAGS = {
    "bot",
    "condition",
    "date",
    "eval",
    "formal",
    "get",
    "id",
    "input",
    "learn",
    "li",
    "lowercase",
    "learnf",
    "person",
    "person2",
    "gender",
    "random",
    "request",
    "response",
    "sentence",
    "set",
    "size",
    "sr",
    "srai",
    "star",
    "that",
    "thatstar",
    "think",
    "topicstar",
    "uppercase",
} | _HTML
_SUBSTITUTIONS = {
    "person": {
        "I": "he",
        "ME": "him",
        "MY": "his",
        "MINE": "his",
        "AM": "is",
        "YOU": "he",
        "YOUR": "his",
    },
    "person2": {
        "I": "you",
        "ME": "you",
        "MY": "your",
        "MINE": "yours",
        "AM": "are",
        "YOU": "me",
        "YOUR": "my",
        "YOURS": "mine",
    },
    "gender": {
        "HE": "she",
        "HIM": "her",
        "HIS": "her",
        "SHE": "he",
        "HER": "him",
        "HERS": "his",
    },
}


def _words(text: str, *, pattern: bool = False) -> list[str]:
    """Apply AIML pattern-fitting normalization, retaining pattern wildcards."""
    return "".join(
        char.upper() if char.isalnum() else char if pattern and char in "*_#^$" else " "
        for char in text
    ).split()


def _sentences(text: str) -> list[str]:
    """Split text into normalized non-empty AIML sentences."""
    return [part.strip() for part in re.split(r"[.!?]+", text) if part.strip()]


class _Node:
    """Store one node in the AIML pattern matching trie."""

    __slots__ = ("children", "is_default", "template")

    def __init__(self) -> None:
        """Initialize an empty trie node."""
        self.children: dict[str, _Node] = {}
        self.template: ET.Element | None = None
        self.is_default = False


class AIMLManager:
    """Discover and process AIML rules, maintaining one conversation per manager."""

    def __init__(
        self,
        workspace_root: str | None = None,
        aiml_dirs: list[str] | None = None,
    ):
        """Initialize the manager and load rules from the workspace."""
        self.workspace_root = os.path.abspath(workspace_root or os.getcwd())
        self.aiml_dirs = (
            aiml_dirs if aiml_dirs is not None else [".agents/aiml", "aiml"]
        )
        self.loaded_files: list[str] = []
        self.bot_predicates = {"name": "Nameless"}
        self.reload()

    def reload(self) -> list[str]:
        """Reload rules and reset conversation state."""
        self._root = _Node()
        self._size = 0
        self._predicates: dict[str, str] = {}
        self._inputs: list[list[str]] = []
        self._input_sentences: list[str] = []
        self._outputs: list[list[str]] = []
        self._current_output: list[str] = []
        self._that = ""
        self.loaded_files.clear()

        for directory in self.aiml_dirs:
            path = Path(self.workspace_root, directory)
            if not path.exists():
                continue
            if not path.is_dir():
                logger.warning("AIML path is not a directory: %s", path)
                continue
            for file in sorted(path.glob("*.aiml")):
                if not file.is_file():
                    continue
                try:
                    root = ET.parse(file).getroot()
                except (ET.ParseError, OSError) as exc:
                    logger.error("Cannot load AIML file %s: %s", file, exc)
                    continue
                if root.tag != "aiml":
                    logger.error("Invalid AIML root in %s: %s", file, root.tag)
                    continue
                self._load_document(root, str(file))
                self.loaded_files.append(os.path.relpath(file, self.workspace_root))
        return self.loaded_files

    def _load_document(self, root: ET.Element, source: str) -> None:
        """Load categories and topics from one parsed AIML document."""
        unsupported: set[str] = set()
        for element in root:
            if element.tag == "category":
                self._add_category(element, "*", source, unsupported)
            elif element.tag == "topic":
                topic = element.get("name")
                if not topic:
                    logger.warning("AIML topic without a name in %s", source)
                    continue
                for category in element:
                    if category.tag == "category":
                        self._add_category(category, topic, source, unsupported)
                    else:
                        logger.warning(
                            "Unexpected <%s> in AIML topic in %s", category.tag, source
                        )
            else:
                logger.warning(
                    "Unexpected <%s> in AIML root in %s", element.tag, source
                )
        if unsupported:
            logger.warning(
                "Unsupported AIML elements in %s: %s",
                source,
                ", ".join(sorted(unsupported)),
            )

    def _add_category(
        self, category: ET.Element, topic: str, source: str, unsupported: set[str]
    ) -> None:
        """Add one validated category to the pattern matching trie."""
        tags = [child.tag for child in category]
        allowed = (
            ["pattern", "template"],
            ["pattern", "that", "template"],
            ["pattern", "topic", "template"],
            ["pattern", "that", "topic", "template"],
        )
        if tags not in allowed:
            logger.warning("Invalid AIML category in %s: %s", source, tags)
            return
        pattern = category.find("pattern")
        template = category.find("template")
        assert pattern is not None and template is not None
        pattern_parts = [pattern.text or ""]
        for child in pattern:
            if child.tag != "bot" or not child.get("name"):
                logger.warning(
                    "Unsupported AIML pattern element <%s> in %s", child.tag, source
                )
                return
            pattern_parts.extend(
                (self.bot_predicates.get(child.get("name", ""), ""), child.tail or "")
            )
        pattern_words = _words("".join(pattern_parts), pattern=True)
        is_default = bool(
            pattern_words and all(w in {"*", "_", "#", "^"} for w in pattern_words)
        )
        if is_default:
            logger.debug(
                "Found default/fallback AIML rule with pattern '%s' in %s that will be called as default when no other patterns match",
                pattern.text or "",
                source,
            )
        that = category.find("that")
        that_words = (
            _words("".join(that.itertext()), pattern=True)
            if that is not None
            else ["*"]
        )
        category_topic = category.find("topic")
        topic_words = _words(
            "".join(category_topic.itertext()) if category_topic is not None else topic,
            pattern=True,
        )
        if not pattern_words or not that_words or not topic_words:
            logger.warning("Empty AIML match path in %s", source)
            return
        unsupported.update(
            element.tag
            for element in template.iter()
            if element.tag != "template"
            and element.tag not in _TEMPLATE_TAGS
            and element.tag not in {"category", "pattern"}
        )
        node = self._root
        for word in (*pattern_words, _THAT, *that_words, _TOPIC, *topic_words):
            child = node.children.get(word)
            if child is None:
                child = _Node()
                node.children[word] = child
            node = child
        if node.template is None:
            self._size += 1
        node.template = template
        node.is_default = is_default

    def _match(
        self, text: str, skip_defaults: bool = False
    ) -> tuple[ET.Element, list[list[str]]] | None:
        """Find the highest-priority template and wildcard captures for text."""
        sources = (text, self._that, self._predicates.get("topic", ""))
        matches = [list(re.finditer(r"[^\W_]+", source)) for source in sources]
        if not matches[0]:
            return None
        tokens = [
            [match.group().upper() for match in group] or ["*"] for group in matches
        ]
        words = [*tokens[0], _THAT, *tokens[1], _TOPIC, *tokens[2]]
        offsets = (0, len(tokens[0]) + 1, len(tokens[0]) + len(tokens[1]) + 2)

        def walk(
            node: _Node, pos: int, section: int, captures: list[list[str]]
        ) -> tuple[ET.Element, list[list[str]]] | None:
            """Walk the trie while collecting wildcard capture groups."""
            if pos == len(words):
                if node.template is not None and not (
                    skip_defaults and node.is_default
                ):
                    return node.template, captures
                return None
            word = words[pos]
            if word in _SEPARATORS:
                for key in ("#", "^"):
                    child = node.children.get(key)
                    if child is not None:
                        groups = [group.copy() for group in captures]
                        groups[section].append(self.bot_predicates.get("nullstar", ""))
                        match = walk(child, pos, section, groups)
                        if match:
                            return match
                child = node.children.get(word)
                return walk(child, pos + 1, section + 1, captures) if child else None
            priority = f"${word}"
            keys = (priority, "#", "_", word, "^", "*")
            for key in keys:
                child = node.children.get(key)
                if child is None:
                    continue
                if key not in {"#", "_", "^", "*"}:
                    match = walk(child, pos + 1, section, captures)
                    if match:
                        return match
                    continue
                end = pos
                if key in {"#", "^"}:
                    groups = [group.copy() for group in captures]
                    groups[section].append(self.bot_predicates.get("nullstar", ""))
                    match = walk(child, end, section, groups)
                    if match:
                        return match
                while end < len(words) and words[end] not in _SEPARATORS:
                    end += 1
                    groups = [group.copy() for group in captures]
                    if matches[section]:
                        start_match = matches[section][pos - offsets[section]]
                        end_match = matches[section][end - offsets[section] - 1]
                        value = sources[section][start_match.start() : end_match.end()]
                    else:
                        value = "*"
                    groups[section].append(value)
                    match = walk(child, end, section, groups)
                    if match:
                        return match
            return None

        return walk(self._root, 0, 0, [[], [], []])

    def respond(self, user_input: str, skip_defaults: bool = False) -> str:
        """Return a rule response, optionally ignoring catch-all default rules."""
        sentences = _sentences(user_input)
        if not sentences:
            return ""
        self._inputs.insert(0, sentences)
        self._current_output = []
        for sentence in sentences:
            self._input_sentences.insert(0, sentence)
            response = self._respond_sentence(sentence, 0, skip_defaults)
            if response:
                self._current_output.append(response)
                self._that = (
                    _sentences(response)[-1] if _sentences(response) else response
                )
        result = " ".join(self._current_output)
        self._outputs.insert(0, self._current_output)
        self._current_output = []
        return result

    def _respond_sentence(
        self, text: str, depth: int, skip_defaults: bool = False
    ) -> str:
        """Match and render a single sentence, enforcing reduction limits."""
        if depth >= 64:
            raise RuntimeError("AIML symbolic reduction exceeded 64 levels")
        match = self._match(text, skip_defaults)
        if match is None:
            return ""
        template, captures = match
        return " ".join(
            self._render_contents(template, captures, depth, skip_defaults).split()
        )

    def _render_contents(
        self,
        element: ET.Element,
        captures: list[list[str]],
        depth: int,
        skip_defaults: bool = False,
    ) -> str:
        """Render an element's text and child elements."""
        parts = [element.text or ""]
        for child in element:
            parts.append(self._render(child, captures, depth, skip_defaults))
            parts.append(child.tail or "")
        return "".join(parts)

    @staticmethod
    def _capture(element: ET.Element, values: list[str]) -> str:
        """Return a one-based wildcard capture value."""
        index = int(element.get("index", "1"))
        if index < 1:
            raise ValueError(f"Invalid AIML <{element.tag}> index {index}")
        if index > len(values):
            logger.warning("AIML <%s> index %s is out of range", element.tag, index)
            return ""
        return values[index - 1]

    @staticmethod
    def _history(element: ET.Element, entries: list[list[str]]) -> str:
        """Resolve an indexed request or response history entry."""
        index = element.get("index", "1").split(",")
        if len(index) > 2:
            raise ValueError(f"Invalid AIML history index: {element.get('index')}")
        turn = int(index[0])
        sentence = index[1] if len(index) == 2 else "1"
        sentence_number = int(sentence) if sentence != "*" else None
        if turn < 1 or (sentence_number is not None and sentence_number < 1):
            raise ValueError(f"Invalid AIML history index: {element.get('index')}")
        if turn > len(entries):
            return ""
        if sentence_number is None:
            return " ".join(entries[turn - 1])
        if sentence_number > len(entries[turn - 1]):
            return ""
        return entries[turn - 1][sentence_number - 1]

    def _render(
        self,
        element: ET.Element,
        captures: list[list[str]],
        depth: int,
        skip_defaults: bool = False,
    ) -> str:
        """Render one supported AIML template element."""
        tag = element.tag

        def contents() -> str:
            """Render the current element's child contents."""
            return self._render_contents(element, captures, depth, skip_defaults)

        if tag in {"star", "thatstar", "topicstar"}:
            return self._capture(
                element, captures[{"star": 0, "thatstar": 1, "topicstar": 2}[tag]]
            )
        if tag in {"get", "bot"}:
            name = element.attrib["name"]
            return (self.bot_predicates if tag == "bot" else self._predicates).get(
                name, ""
            )
        if tag == "set":
            value = " ".join(contents().split())
            self._predicates[element.attrib["name"]] = value
            return value
        if tag == "think":
            contents()
            return ""
        if tag in {"srai", "sr"}:
            value = contents() if tag == "srai" else self._capture(element, captures[0])
            return self._respond_sentence(value, depth + 1, skip_defaults)
        if tag == "random":
            choices = [child for child in element if child.tag == "li"]
            if not choices:
                raise ValueError("AIML <random> has no <li> choices")
            return self._render_contents(
                random.choice(choices), captures, depth, skip_defaults
            )
        if tag == "condition":
            name, value = element.get("name"), element.get("value")
            if name is not None and value is not None:
                return contents() if self._condition_matches(name, value) else ""
            for child in element:
                if child.tag != "li":
                    raise ValueError(f"Unexpected <{child.tag}> in AIML <condition>")
                child_value = child.get("value")
                if child_value is None:
                    return self._render_contents(child, captures, depth, skip_defaults)
                child_name = child.get("name", name)
                if child_name is None:
                    raise ValueError("AIML condition item has no predicate name")
                if self._condition_matches(child_name, child_value):
                    return self._render_contents(child, captures, depth, skip_defaults)
            return ""
        if tag in {"uppercase", "lowercase", "formal", "sentence"}:
            value = contents()
            if tag == "uppercase":
                return value.upper()
            if tag == "lowercase":
                return value.lower()
            if tag == "formal":
                return value.title()
            return re.sub(
                r"(^|\.\s*)(\w)", lambda m: m.group(1) + m.group(2).upper(), value
            )
        if tag in _SUBSTITUTIONS:
            value = (
                contents()
                if list(element) or element.text
                else self._capture(element, captures[0])
            )
            return re.sub(
                r"\b\w+\b",
                lambda m: _SUBSTITUTIONS[tag].get(m.group().upper(), m.group()),
                value,
            )
        if tag == "input":
            return self._single_history(element, self._input_sentences)
        if tag == "request":
            return self._history(element, [[" ".join(turn)] for turn in self._inputs])
        if tag == "that":
            return self._that_history(element)
        if tag == "response":
            outputs = (
                [self._current_output] if self._current_output else []
            ) + self._outputs
            return self._history(element, [[" ".join(turn)] for turn in outputs])
        if tag == "size":
            return str(self._size)
        if tag == "id":
            return "_global"
        if tag == "date":
            offset = element.get("timezone")
            zone = timezone(timedelta(hours=float(offset))) if offset else None
            if element.get("locale"):
                logger.warning(
                    "AIML date locale is not supported: %s", element.get("locale")
                )
            return datetime.now(zone).strftime(element.get("format", "%c"))
        if tag == "learn":
            self._learn(element, captures, depth, skip_defaults)
            return ""
        if tag == "learnf":
            self._learn(element, captures, depth, skip_defaults, persistent=True)
            return ""
        if tag in _HTML:
            attrs = "".join(
                f' {name}="{html.escape(value, quote=True)}"'
                for name, value in element.attrib.items()
            )
            body = contents()
            return f"<{tag}{attrs}>{body}</{tag}>" if body else f"<{tag}{attrs}/>"
        raise ValueError(f"Unsupported AIML element <{tag}>")

    @staticmethod
    def _single_history(element: ET.Element, entries: list[str]) -> str:
        """Resolve a one-based sentence history index."""
        index = int(element.get("index", "1"))
        if index < 1:
            raise ValueError(f"Invalid AIML history index: {element.get('index')}")
        return entries[index - 1] if index <= len(entries) else ""

    def _that_history(self, element: ET.Element) -> str:
        """Resolve AIML 2.0 response and sentence coordinates for that."""
        index = element.get("index", "1").split(",")
        if len(index) > 2:
            raise ValueError(f"Invalid AIML history index: {element.get('index')}")
        turn = int(index[0])
        sentence = int(index[1]) if len(index) == 2 and index[1] != "*" else 1
        if turn < 1 or sentence < 1:
            raise ValueError(f"Invalid AIML history index: {element.get('index')}")
        responses = (
            [self._current_output] if self._current_output else []
        ) + self._outputs
        if turn > len(responses):
            return ""
        output = responses[turn - 1]
        sentences = [
            part for value in reversed(output) for part in reversed(_sentences(value))
        ]
        if index[-1] == "*":
            return " ".join(reversed(sentences))
        return sentences[sentence - 1] if sentence <= len(sentences) else ""

    def _condition_matches(self, name: str, pattern: str) -> bool:
        """Return whether a predicate matches an AIML wildcard pattern."""
        tokens = _words(pattern, pattern=True)
        regex = r"\s+".join(
            r".+" if token in {"*", "_"} else re.escape(token) for token in tokens
        )
        return bool(
            regex
            and re.fullmatch(regex, " ".join(_words(self._predicates.get(name, ""))))
        )

    def _learn(
        self,
        element: ET.Element,
        captures: list[list[str]],
        depth: int,
        skip_defaults: bool = False,
        persistent: bool = False,
    ) -> None:
        """Evaluate and register categories contained in a learn element."""
        if element.text and element.text.strip():
            self._learn_external(element.text.strip(), persistent)
            return
        for category in element:
            if category.tag != "category":
                raise ValueError(f"Unsupported <{category.tag}> in AIML <learn>")
            learned = copy.deepcopy(category)
            for parent in learned.iter():
                for child in list(parent):
                    if child.tag == "eval":
                        value = self._render_contents(
                            child, captures, depth, skip_defaults
                        )
                        index = list(parent).index(child)
                        if index:
                            previous = parent[index - 1]
                            previous.tail = (
                                (previous.tail or "") + value + (child.tail or "")
                            )
                        else:
                            parent.text = (
                                (parent.text or "") + value + (child.tail or "")
                            )
                        parent.remove(child)
            unsupported: set[str] = set()
            self._add_category(learned, "*", "<learn>", unsupported)
            if unsupported:
                logger.warning(
                    "Unsupported learned AIML elements: %s",
                    ", ".join(sorted(unsupported)),
                )
            if persistent:
                self._persist_learned_category(learned)

    def _learn_external(self, reference: str, persistent: bool) -> None:
        """Load categories from a local AIML file named by learn or learnf."""
        candidates = [Path(reference)]
        if not candidates[0].is_absolute():
            candidates = [
                Path(self.workspace_root, reference),
                *[
                    Path(self.workspace_root, directory, reference)
                    for directory in self.aiml_dirs
                ],
            ]
        path = next(
            (candidate for candidate in candidates if candidate.is_file()), None
        )
        if path is None:
            raise ValueError(f"AIML external-file <learn> not found: {reference}")
        try:
            root = ET.parse(path).getroot()
        except (ET.ParseError, OSError) as exc:
            raise ValueError(
                f"Cannot load AIML external-file <learn> {reference}: {exc}"
            ) from exc
        if root.tag != "aiml":
            raise ValueError(
                f"Invalid AIML root in external-file <learn> {reference}: {root.tag}"
            )
        unsupported: set[str] = set()
        for element in root:
            if element.tag == "category":
                learned = copy.deepcopy(element)
                self._add_category(learned, "*", str(path), unsupported)
                if persistent:
                    self._persist_learned_category(learned)
            elif element.tag == "topic":
                topic = element.get("name")
                if not topic:
                    logger.warning("AIML topic without a name in %s", path)
                    continue
                for category in element:
                    if category.tag == "category":
                        learned = copy.deepcopy(category)
                        self._add_category(learned, topic, str(path), unsupported)
                        if persistent:
                            self._persist_learned_category(learned, topic)
        if unsupported:
            logger.warning(
                "Unsupported learned AIML elements: %s",
                ", ".join(sorted(unsupported)),
            )

    def _persist_learned_category(
        self, category: ET.Element, topic: str | None = None
    ) -> None:
        """Append a learned category to the persistent learnf AIML file."""
        directory = next(
            (
                Path(self.workspace_root, aiml_dir)
                for aiml_dir in self.aiml_dirs
                if (Path(self.workspace_root, aiml_dir)).is_dir()
            ),
            None,
        )
        if directory is None:
            directory = Path(self.workspace_root, self.aiml_dirs[0])
            directory.mkdir(parents=True, exist_ok=True)
        path = directory / "learnf.aiml"
        if path.exists():
            try:
                root = ET.parse(path).getroot()
            except (ET.ParseError, OSError) as exc:
                raise ValueError(
                    f"Cannot update persistent AIML learnf file {path}: {exc}"
                ) from exc
            if root.tag != "aiml":
                raise ValueError(
                    f"Invalid persistent AIML learnf root in {path}: {root.tag}"
                )
        else:
            root = ET.Element("aiml", {"version": "2.1"})
        learned = copy.deepcopy(category)
        if topic and learned.find("topic") is None:
            scope = ET.Element("topic", {"name": topic})
            scope.append(learned)
            root.append(scope)
        else:
            root.append(learned)
        ET.indent(root, space="  ")
        path.write_bytes(
            b'<?xml version="1.0" encoding="UTF-8"?>\n'
            + ET.tostring(root, encoding="utf-8")
        )
