"""A wire field the screen declares in a shape that never arrives.

``investigationApi`` camelises every key of every response before anything sees
it, because the server speaks snake_case and the application reads camelCase.
That conversion is deliberate and tested. What nothing checked was the other
half of the contract: the hand-written interfaces in ``investigation/types.ts``
describe what arrives *after* it, so a field declared there in the wire's own
spelling describes a shape that is never produced.

TypeScript cannot catch it. The interface and the code reading it agree
perfectly - they are both wrong in the same direction - so the compiler has
nothing to disagree with, and the property reads ``undefined`` at runtime with
no error anywhere.

``PendingBeforeRunning`` carried three of them, and what they cost says why this
is worth a rule rather than a fix:

    may_run             ``!pending.may_run`` is ``!undefined``, so every case
                        read as blocked. The dialog said "The round cannot run
                        yet" over a queue that stops nothing, and hid both of
                        the buttons that run it - the auditor could not start
                        an investigation from it at all
    blocks_the_round    so the one queue that really does stop the round was
                        never marked as doing so, and read as a warning like
                        the rest
    settled_on          so the line saying where to go to settle it never
                        rendered, and the dialog named no screen at all

Three visible faults, one cause, and nothing in the build said a word.

**The exemption is derived, not listed.** ``OPAQUE_KEYS`` names the fields whose
values are data dictionaries rather than objects with field names - a bag of
counts keyed by the wire's own spelling - and those are left alone by the
conversion on purpose. So an interface reached through one of those keys is
*correct* to be written in snake_case, and this finds that out by reading the
same set the client reads rather than by keeping a second copy of it here. A
list of exceptions maintained by hand is how a guard becomes a record of the
things it no longer checks.

Read rather than run, like this repository's other source-level rules: there is
no frontend test runner, and inventing one to hold a forty-line rule would cost
more than the rule is worth.
"""

from __future__ import annotations

import pathlib
import re

SRC = pathlib.Path(__file__).resolve().parents[2] / "frontend" / "src"
TYPES = SRC / "investigation" / "types.ts"
CLIENT = SRC / "investigation" / "api.ts"

#: ``export interface Name {`` through to the closing brace at column zero.
_INTERFACE = re.compile(r"^export interface (\w+)[^{]*\{(.*?)^\}", re.M | re.S)

#: A property declaration: a name, an optional ``?``, then a colon. Anchored to
#: the start of a line or to a semicolon, so a word inside a comment or a union
#: member cannot be read as one - and so that the several fields this file
#: routinely writes on one line are each seen, which is where the rule would
#: otherwise have a hole exactly as wide as the habit.
_PROPERTY = re.compile(r"(?:^\s{2,}|;\s*)(\w+)\??:", re.M)

_SNAKE = re.compile(r"[a-z0-9]_[a-z0-9]")


def _opaque_keys() -> set[str]:
    """The wire keys whose values the client deliberately does not camelise."""
    body = CLIENT.read_text(encoding="utf-8")
    block = re.search(r"const OPAQUE_KEYS = new Set\(\[(.*?)\]\)", body, re.S)
    assert block is not None, "OPAQUE_KEYS is no longer where this rule reads it"
    return set(re.findall(r"'([^']+)'", block.group(1)))


def _camel(key: str) -> str:
    """The client's own conversion, which it applies to every key it receives."""
    head, *rest = key.split("_")
    return head + "".join(part[:1].upper() + part[1:] for part in rest)


def _without_opaque_values(block: str, opaque: set[str]) -> str:
    """The interface body with the inline types of opaque fields taken out.

    The conversion renames the key and leaves the value alone, so
    ``mapping_confidence`` arrives as ``mappingConfidence`` carrying entries
    still written the way the server wrote them. A field spelled one way whose
    contents are spelled the other is not a contradiction - it is exactly what
    that exemption produces - so what is inside one is not this rule's business.
    """
    for key in opaque:
        inline = rf"(?:^\s{{2,}}|;\s*){re.escape(_camel(key))}\??:\s*\{{[^}}]*\}}"
        block = re.sub(inline, "", block, flags=re.M)
    return block


def _reached_opaquely(body: str, name: str, opaque: set[str]) -> bool:
    """Whether some field of an opaque key's name is declared to be this type.

    ``readiness: Readiness`` beside ``'readiness'`` in the set is the whole
    shape of a legitimate exemption: the value arrives as the server wrote it,
    so the interface describing it is right to be written the same way.
    """
    for key in opaque:
        if re.search(rf"(?:^\s+|;\s*){re.escape(key)}\??:\s*{re.escape(name)}\b", body, re.M):
            return True
    return False


def test_no_wire_type_is_declared_in_a_shape_that_never_arrives():
    body = TYPES.read_text(encoding="utf-8")
    opaque = _opaque_keys()

    offenders: list[str] = []
    for name, block in _INTERFACE.findall(body):
        readable = _without_opaque_values(block, opaque)
        snake = [field for field in _PROPERTY.findall(readable) if _SNAKE.search(field)]
        if not snake or _reached_opaquely(body, name, opaque):
            continue
        offenders.append(f"{name}: {', '.join(sorted(snake))}")

    assert not offenders, (
        "These are declared in the wire's spelling and arrive camelised, so every "
        "one of them reads as undefined with nothing in the build to say so:\n  " + "\n  ".join(offenders)
    )


def test_the_rule_can_tell_the_two_cases_apart():
    """A guard that passed on an empty read would be worth nothing.

    So: the exemption must actually fire on the one interface that has it, and
    the check must actually find a snake_case field when one is there.
    """
    body = TYPES.read_text(encoding="utf-8")
    opaque = _opaque_keys()

    assert "readiness" in opaque
    assert _reached_opaquely(body, "Readiness", opaque)
    assert not _reached_opaquely(body, "Outstanding", opaque)

    found = dict(_INTERFACE.findall(body))
    assert "Outstanding" in found, "the interface this rule was written for is gone"
    assert [f for f in _PROPERTY.findall(found["Readiness"]) if _SNAKE.search(f)]

    # And the nested case: an opaque field's contents stay in the server's
    # spelling by design, so what the rule reads of PackSlot is what is left
    # once mappingConfidence's own entries are taken out.
    assert "source_header" in found["PackSlot"]
    assert "source_header" not in _without_opaque_values(found["PackSlot"], opaque)
