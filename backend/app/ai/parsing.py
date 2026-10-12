"""Reading a JSON object out of what a model actually returned.

The reader itself is :mod:`app.llm.reading`, one layer down, because what a
provider put on the wire is infrastructure and nothing in the parsing knows
what VAT is. It is re-exported here because every stage of the AI layer asks
for JSON and every stage has to cope with not quite getting it, and this is
the name they all import.

Beside it, :func:`clip`: every stage also caps the text fields it keeps, and
how a field is cut is part of reading it.
"""

from __future__ import annotations

from ..llm.reading import parse_object

#: Put where a field was cut, so a reader can tell a shortened answer from a
#: finished one.
CUT = " …"

#: Where a sentence ends, in either script the fields are written in.
_STOPS = (". ", "? ", "! ", "؟ ", "۔ ")


def clip(value: object, limit: int) -> str:
    """One field of a model's answer, on one line, cut where a sentence ends.

    A cap guards against a runaway answer; it is not an editor. Cut by
    characters, it ended case 8's observation on "nothing on file evidences the
    period actua" - mid-word, with nothing to tell the auditor that more had
    been written. So whole sentences are kept up to the cap, whole words where
    even the first sentence is longer, and the cut is marked either way.
    """
    text = " ".join(str(value or "").split())
    if len(text) <= limit:
        return text
    room = max(limit - len(CUT), 1)
    end = max(text.rfind(stop, 0, room) for stop in _STOPS)
    if end >= room // 2:
        return text[: end + 1] + CUT
    space = text.rfind(" ", 0, room + 1)
    return (text[:space] if space > 0 else text[:room]).rstrip(" ,;:-") + CUT


__all__ = ["CUT", "clip", "parse_object"]
