# Supported AIML subset

This document defines the AIML subset implemented by `yairun_cli.aiml`.
It is an implementation specification, not a replacement for the AIML drafts.
The interpreter is intended to process the bundled historical ALICE corpus
while accepting selected backwards-compatible AIML 2.0 and 2.1 syntax.

## References

- AIML 1.0.1: `AIML 1.0.1 (A.L.I.C.E. AI Foundation).txt`
- AIML 2.0: `https://raw.githubusercontent.com/AIML-Foundation/AIML-2.0-Spec/refs/heads/master/aiml.md`
- AIML 2.1: `https://raw.githubusercontent.com/AIML-Foundation/AIML-2.1-Spec/refs/heads/master/DOCUMENTATION.md`

Both 2.0 and 2.1 remain working drafts. Their examples and prose sometimes
clarify or extend the BNF; this implementation follows the stated pattern
matching order and backwards-compatibility rules.

## File and category structure

| Feature | Introduced | Status |
| --- | --- | --- |
| XML `<aiml>` file | 1.0 | Supported |
| Versions `0.9`, `1.0`, `1.1`, `2.0`, `2.1` | 0.9-2.1 | Parsed without version-specific rejection |
| Top-level `<category>` | 1.0 | Supported |
| Topic wrapper `<topic name="...">` | 1.0 | Supported |
| Category-level `<topic>` | 2.0 | Supported |
| Category pattern, optional `that`, optional topic, then template | 1.0/2.0 | Supported |
| `<intent>` as a pattern alias | 2.1 | Not supported |
| AIML Intermediate Format | 2.0 | Not supported |

Malformed XML is reported and skipped. An invalid category is reported and
skipped. Files are loaded in sorted directory and filename order. For duplicate
pattern paths, the last loaded category replaces the earlier template.

## Pattern syntax and matching

| Feature | Introduced | Status |
| --- | --- | --- |
| Case-insensitive matching | Clarified in 2.0; retained in 2.1 | Supported |
| `*` and `_` one-or-more wildcards | 1.0 | Supported |
| `#` and `^` zero-or-more wildcards | 2.0 prose and matching definition | Supported |
| `$WORD` priority word | 2.0 | Supported |
| Pattern-side `<bot>` | 1.0.1 | Supported with attribute form |
| Exact-word matching | 1.0 | Supported |
| Pattern-side AIML set `<set>` | 2.0 | Not supported |
| Dynamic child form of `<bot><name>...` | 2.0 | Not supported |
| `<intent>` | 2.1 | Not supported |

Priority is:

1. `$word`
2. `#`
3. `_`
4. exact word
5. `^`
6. `*`

AIML sets would sit between exact-word and `^` matching, but sets are not
implemented. Input, `that`, and topic are normalized by removing punctuation,
uppercasing words, and collapsing spacing for matching. Wildcards preserve
their original input spelling and punctuation for captures. Wildcards are
matched non-greedily.

A zero-length `#` or `^` capture uses the `nullstar` bot property. Its
implementation default is the empty string.

## Template tags

The following template functionality is implemented:

### AIML 1.0 / 1.0.1

- `star`, `thatstar`, `topicstar`
- `get`, `bot`, and `set`
- `condition`
- `random` and `li`
- `srai` and `sr`
- `think`
- `uppercase`, `lowercase`, `formal`, and `sentence`
- `person`, `person2`, and `gender`
- `input`, `that`, `id`, and `size`

Unsupported 1.0 functionality includes `gossip`, `system`, and JavaScript.
AIML 2.0 intentionally drops the requirement to support gossip and JavaScript.

### AIML 2.0

- `date`
- `request` and `response`
- Inline category learning and local-file `learn`/`learnf`
- Persistent `learnf` categories
- Category-level `topic`
- `#`, `^`, and `$` matching
- Sentence-oriented `input` and `that` history

The AIML 2.0 dynamic child form for attribute values is not supported.
The interpreter still requires attribute syntax for `name`, `index`, `format`,
and similar values.

The following AIML 2.0 features are not implemented:

- AIML sets and maps
- Local variables with `var`
- Loops
- `sraix`
- `normalize`, `denormalize`, `explode`, and `interval`
- `vocabulary` and `program`
- OOB tags
- AIML Intermediate Format
- External set/map/property configuration

### AIML 2.1

The implementation accepts version `2.1` syntax common to earlier AIML versions,
including mixed-case patterns and the AIML 2.0 additions listed above.
It does not implement:

- `<intent>`
- Rich-media `button`, `reply`, `link`, `image`, `video`, `card`, `carousel`,
  `delay`, or `split` tags

## History semantics

The request-level history and sentence-level history are separate:

- `input` indexes individual input sentences newest first.
- `request` indexes complete client requests newest first.
- `that index="response,sentence"` indexes output sentences, counting
  sentences in each response from newest to oldest.
- `response` indexes complete bot responses newest first.

History unavailable at the requested index returns an empty string.

## Corpus compatibility

The bundled files are historical AIML 1.0 content and still declare version
`1.0`. AIML 2.0 and 2.1 case-invariance makes their mixed-case patterns valid.
The corpus also contains punctuation, abnormal spacing, punctuation-only
patterns, malformed topic names, and legacy custom template tags. Those remain
outside the documented subset and are either normalized, reported, or skipped.

Compatibility aliases for corpus-only XML-looking tags are limited to:

- Lowercase HTML-style output tags: `a`, `br`, `em`, `img`, `li`, `p`, `ul`

They are passed through as output markup and are not claimed as AIML-standard
template tags.

## Error behavior

- No matching category returns an empty string so the caller can fall back.
- Unsupported tags are logged while loading and raise when an activated
  template actually tries to render them.
- Missing wildcard captures are logged and render as an empty string.
- Recursive reductions are limited to 64 levels.
- Reloading resets conversation history and session-learned categories.
