"""Reading a JSON object out of what a model actually returned.

Infrastructure rather than audit logic: this is about what a provider put on
the wire, and nothing in it knows what VAT is. It lives here so the
capability probe can ask its question with the same reader the agents use -
a probe that parsed more strictly than the platform would report a failure
where the platform copes, which is the same false alarm it exists to remove.

:mod:`app.ai.parsing` re-exports it, so every call site above reads the same.

Every stage of the AI layer asks for JSON and every stage has to cope with not
quite getting it. Models wrap their answer in a markdown fence, open with "Here
is the JSON:", or close with a sentence explaining themselves - none of which is
a failure of the answer, and all of which defeat a strict parse. Smaller and
locally-hosted models do it constantly, and refusing them would mean the
platform only works against the handful of models with strict JSON modes.

The line this draws matters more than the leniency: it is tolerant of
*formatting* and not of *content*. It will find an object wrapped in prose. It
will not repair malformed JSON, fill in a missing field, coerce a string into a
number, or guess at what was meant. A model that returned something structurally
broken returns None here, and the caller treats that as the refusal it is -
because the alternative is a value nobody produced entering an audit file.
"""

from __future__ import annotations

import json
from typing import Any

#: Fences a model may wrap its answer in, longest first so ```json is stripped
#: before the bare ``` it starts with.
_FENCES = ("```json", "```JSON", "```")


def parse_object(text: str | None) -> dict[str, Any] | None:
    """The JSON object in ``text``, or None if there is not one.

    Returns None rather than raising: at every call site a model that did not
    answer in the requested shape is an ordinary outcome to be reported, not an
    exceptional condition to be caught.
    """
    raw = (text or "").strip()
    if not raw:
        return None

    # The whole answer, as sent or with its fence taken off. Either way there
    # is nothing to choose between, so whatever it parses to is the answer.
    for candidate in (raw, _unfence(raw)):
        if not candidate:
            continue
        try:
            parsed = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        # Valid JSON that is not an object is an answer in the wrong shape, not
        # an object hiding inside one. Reaching into a list for its first entry
        # returned a fragment of an answer as though it were the whole of one.
        return parsed if isinstance(parsed, dict) else None

    # Prose around the answer, which is the case this is tolerant of. Only
    # where there is one object to find: a model that restates the shape it was
    # asked for and then answers has written two, and picking the first took
    # the example rather than the answer - silently, and into an audit file.
    found = _objects(raw)
    return found[0] if len(found) == 1 else None


def _unfence(text: str) -> str:
    """The contents of a markdown code fence, if the text is one."""
    if not text.startswith("```"):
        return ""
    for fence in _FENCES:
        if text.startswith(fence):
            body = text[len(fence) :]
            closing = body.rfind("```")
            return (body[:closing] if closing != -1 else body).strip()
    return ""


def _objects(text: str) -> list[dict[str, Any]]:
    """Every brace-balanced object in ``text`` that parses, left to right.

    Scanned rather than matched with a regular expression, because braces nest
    and a string value may contain one. Quotes and escapes are tracked so a
    brace inside a value cannot close the object early - which is exactly the
    case a naive first-brace-to-last-brace slice gets wrong, and it gets it
    wrong silently by returning something that still parses.

    All of them rather than the first, because the count is what decides
    whether the answer is findable at all. One is an answer wrapped in prose.
    Two is a model that showed its working, and there is no way to tell which
    it meant.
    """
    found: list[dict[str, Any]] = []
    index = 0
    while True:
        start = text.find("{", index)
        if start == -1:
            return found
        end = _closes_at(text, start)
        if end == -1:
            return found
        try:
            parsed = json.loads(text[start : end + 1])
        except json.JSONDecodeError:
            index = start + 1
            continue
        if isinstance(parsed, dict):
            found.append(parsed)
        index = end + 1


def _closes_at(text: str, start: int) -> int:
    """Where the object opening at ``start`` closes, or -1 if it never does."""
    depth, in_string, escaped = 0, False, False
    for index in range(start, len(text)):
        char = text[index]
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return index
    return -1
