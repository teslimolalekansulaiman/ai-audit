"""What a model's sentence points at, by the names the screens give it.

The investigator and the challenger cite what they read by its evidence
reference - ``rule:PR-DSC-001@r1``, ``recon:BOOKS_INPUT_VAT@r1``,
``probe:input-vat-concentration@r1`` - because that is how the guards hold a
claim to what was measured. On the screen the same reference is the platform's
filing key. Case 8's observations read "flagged by rule:PR-DSC-001@r1 are the
extraneous residual behind recon:PURCHASE@r1 and recon:INPUT_VAT@r1", and a
request drafted for the taxpayer asked for an invoice "at amount_excl_vat
1,347,826.09" - a sentence about the database, sent to someone who has never
seen it.

So, at serve time, each reference is put back as the name of what it points
at, each check's code as the check's name, and each field written as its
identifier as the words it stands for. Serve time rather than storage, for two
reasons: the stored text keeps the exact citation, which is the audit trail of
what the model claimed to have read; and a name improved later reaches a case
that was analysed before it.

All of it is structure. A reference resolves to one name or it is left exactly
as written - a reference nothing on the case answers is not rewritten into a
guess - and an identifier is respelled, never interpreted.
"""

from __future__ import annotations

import re
from collections.abc import Mapping

from ..ai.context import RefKind
from ..rules.registry import get_rule
from .enums import ReconciliationKind, ReconciliationSide
from .recon_labels import BRIDGE_LABELS, SIDE_LABELS

#: A reference as EvidenceRef renders it, in either case, as the guards read it.
_REF = re.compile(
    r"\b(" + "|".join(kind.value for kind in RefKind) + r"):"
    r"([A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*)(?:@r\d+)?",
    re.IGNORECASE,
)

#: A check's code written bare, as a model also cites one: "the PR-ONE-001@r1
#: exception", "RC-PUR-001 and RC-PUR-002 report". Replaced only where the
#: registry holds the code - a token of the same shape that is not one is
#: somebody's invoice number.
_CODE = re.compile(r"\b([A-Z]{2,5}(?:-[A-Z0-9]{2,6}){1,3})(?:@r\d+)?\b")

#: An identifier: lower-case words joined by underscores. No sentence in either
#: language is written this way, so it is the platform's spelling of a field or
#: a measure - ``vat_charged``, ``largest_group_value``. Not one in quotes, and
#: not a file's name: those are the taxpayer's own spelling, quoted.
_IDENTIFIER = re.compile(r"(?<![\w\"'“‘])([a-z][a-z0-9]*(?:_[a-z0-9]+)+)(?![\w\"'”’]|\.\w)")

#: How the words of an identifier are said. Abbreviations an auditor reads in
#: capitals, and the two the schema shortens.
_SAID = {
    "vat": "VAT",
    "excl": "excluding",
    "incl": "including",
    "id": "ID",
    "tin": "TIN",
    "hs": "HS",
    "gl": "GL",
    "fx": "FX",
    "sar": "SAR",
}

#: An account written in square brackets, the way the investigator is shown
#: one. The brackets are the brief's notation, not the taxpayer's.
_BRACKETED = re.compile(r"\[(\d{3,})\]")


def _quoted(name: str) -> str:
    return f"“{name}”"


def _referenced(kind: str, key: str, probes: Mapping[str, str]) -> str | None:
    """The name of what one reference points at, or None where nothing answers it."""
    kind = kind.lower()
    if kind == RefKind.RULE.value:
        found = get_rule(key)
        return _quoted(found.spec.name) if found is not None else None
    if kind == RefKind.RECON.value:
        try:
            return _quoted(BRIDGE_LABELS[ReconciliationKind(key)])
        except (ValueError, KeyError):
            pass
        try:
            return _quoted(SIDE_LABELS[ReconciliationSide(key)])
        except (ValueError, KeyError):
            return None
    if kind == RefKind.PROBE.value:
        title = probes.get(key)
        return _quoted(title) if title else None
    return None


def said(identifier: str) -> str:
    """An identifier as the words it stands for: ``amount_excl_vat`` -> amount excluding VAT."""
    return " ".join(_SAID.get(word, word) for word in identifier.split("_") if word)


def readable(text: str, probes: Mapping[str, str] | None = None) -> str:
    """A model's sentence with the platform's own keys put back as names.

    ``probes`` maps each measurement the case holds to its title; the checks
    and comparisons are named from the registry and the catalogue.
    """
    if not text:
        return text
    known = probes or {}

    def reference(match: re.Match) -> str:
        return _referenced(match.group(1), match.group(2), known) or match.group(0)

    def code(match: re.Match) -> str:
        found = get_rule(match.group(1))
        return _quoted(found.spec.name) if found is not None else match.group(0)

    named = _REF.sub(reference, text)
    named = _CODE.sub(code, named)
    named = _IDENTIFIER.sub(lambda match: said(match.group(1)), named)
    return _BRACKETED.sub(r"\1", named)


__all__ = ["readable", "said"]
