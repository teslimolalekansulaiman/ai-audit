"""Reading a JSON object out of what a model actually returned.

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

    for candidate in (raw, _unfence(raw), _outermost(raw)):
        if not candidate:
            continue
        try:
            parsed = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            return parsed
    return None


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


def _outermost(text: str) -> str:
    """The outermost brace-balanced object, for an answer wrapped in prose.

    Scanned rather than matched with a regular expression, because braces nest
    and a string value may contain one. Quotes and escapes are tracked so a
    brace inside a value cannot close the object early - which is exactly the
    case a naive first-brace-to-last-brace slice gets wrong, and it gets it
    wrong silently by returning something that still parses.
    """
    start = text.find("{")
    if start == -1:
        return ""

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
                return text[start : index + 1]
    return ""
