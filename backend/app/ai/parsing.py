"""Reading a JSON object out of what a model actually returned.

The reader itself is :mod:`app.llm.reading`, one layer down, because what a
provider put on the wire is infrastructure and nothing in the parsing knows
what VAT is. It is re-exported here because every stage of the AI layer asks
for JSON and every stage has to cope with not quite getting it, and this is
the name they all import.
"""

from __future__ import annotations

from ..llm.reading import parse_object

__all__ = ["parse_object"]
