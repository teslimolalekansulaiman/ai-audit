"""What is checked after generation, rather than asked for in the prompt.

A prompt instruction is a request. Under length, ambiguity or an unusual case, a
model will sometimes not honour it, and the failure is silent - the output looks
exactly like a compliant one. So the properties that matter here are not
requested. They are verified against the snapshot the model was given, and a
failure is a rejection.

Four things are checked:

* **Numbers.** Any figure in the output must appear in the case context. A model
  that arrives at a total by adding two of ours has produced a number nobody
  measured, and there is no way to tell that from a correct one by reading it.
* **References.** A citation must resolve. An unresolvable reference is not a
  small formatting problem; it is a claim of evidence that does not exist.
* **Citations.** A regulatory reference is only allowed when a configured source
  returned it. With no source bound, any citation is fabricated by definition.
* **Internal vocabulary.** Nothing the platform composes for a taxpayer may
  contain the language auditors use among themselves.

The checks are deliberately blunt about numbers: dates, percentages written as
words, and small ordinals are ignored, because rejecting "the first of three
issues" as an unsourced figure would make the guard useless and it would be
turned off.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from ..investigation.correspondence import internal_leaks
from .context import CaseContext, EvidenceRef
from .regulation import RegulationSource, is_configured

#: Numbers below this are treated as prose rather than as figures. Counts of
#: issues, list positions and small quantities are legitimately written out by a
#: model; they are not the fabricated-total failure this guard exists to catch.
SMALL_NUMBER = 100

#: Any run of digits, with optional thousands separators and decimals.
_NUMBER = re.compile(r"(?<![\w.])-?\d[\d,]*(?:\.\d+)?(?![\w])")

#: Dates in the forms the platform emits them, skipped before number scanning.
_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}/\d{1,2}/\d{2,4}\b")

#: A year on its own, which is a date written at its coarsest.
#:
#: _DATE removes a full date, and every case snapshot carries its tax period as
#: one - but a model writing "the 2026 period" leaves four digits standing, and
#: `numbers()` collects observation values, finding amounts and request totals,
#: not the period. So the year appeared nowhere in the allowed set and every
#: answer that named the audit period was rejected for citing a figure nobody
#: measured. On a VAT audit that is most answers, which is the failure this
#: module's own docstring warns about: a guard that rejects ordinary output is
#: a guard somebody turns off.
#:
#: Narrow deliberately. Four digits, no thousands separator, no decimal, inside
#: a range a tax period can occupy. "2,026" and "2026.00" are money-shaped and
#: still checked, so a fabricated amount has to be written as a bare integer
#: that also reads as a year to slip through.
_YEAR = re.compile(r"^\d{4}$")
_YEAR_RANGE = range(1900, 2200)

#: A reference as EvidenceRef renders it. The key may contain dots but cannot
#: end on one, so a reference closing a sentence is not read as including the
#: full stop - which would reject every correctly-cited sentence.
#:
#: Matched without regard to case, because everything else that reads a
#: reference already is: `EvidenceRef.parse` lower-cases the kind, and the
#: citation filter accepts `RECON:SALES@r2` for `recon:SALES@r2`. While this
#: pattern alone was case-sensitive, a model writing a reference in capitals
#: was not examined at all - so an unresolvable one in the body of an answer
#: passed the guard and reached the auditor looking exactly like a citation.
_REF = re.compile(
    r"\b(?:rule|probe|recon|flag|finding|request|doc):"
    r"[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*(?:@r\d+)?",
    re.IGNORECASE,
)


class GuardKind(StrEnum):
    UNSOURCED_NUMBER = "UNSOURCED_NUMBER"
    UNKNOWN_REFERENCE = "UNKNOWN_REFERENCE"
    FABRICATED_CITATION = "FABRICATED_CITATION"
    INTERNAL_VOCABULARY = "INTERNAL_VOCABULARY"
    ALTERED_ASSERTION = "ALTERED_ASSERTION"


@dataclass(frozen=True, slots=True)
class Breach:
    kind: GuardKind
    detail: str

    def as_dict(self) -> dict:
        return {"kind": self.kind.value, "detail": self.detail}


@dataclass(frozen=True, slots=True)
class GuardReport:
    """The outcome of checking one piece of generated output."""

    breaches: tuple[Breach, ...] = ()

    @property
    def clean(self) -> bool:
        return not self.breaches

    def summary(self) -> str:
        if self.clean:
            return "clean"
        return "; ".join(f"{breach.kind.value}: {breach.detail}" for breach in self.breaches)

    def as_dict(self) -> dict:
        return {
            "clean": self.clean,
            "breaches": [breach.as_dict() for breach in self.breaches],
        }

    def merge(self, other: GuardReport) -> GuardReport:
        return GuardReport(self.breaches + other.breaches)


def check_numbers(text: str, context: CaseContext, *, extra: Iterable[str] = ()) -> GuardReport:
    """Rejects figures that appear nowhere in what the model was shown.

    ``extra`` admits figures the caller supplied outside the snapshot - a
    deadline in a letter, a figure from a tool result the model has just been
    handed - so the check stays about invention rather than about bookkeeping.
    """
    allowed = set(context.numbers())
    for value in extra:
        allowed.update(_renderings(value))

    breaches = []
    for token in _figures(text):
        if token in allowed or token.replace(",", "") in allowed:
            continue
        breaches.append(
            Breach(
                GuardKind.UNSOURCED_NUMBER,
                f"'{token}' does not appear in the case data this was generated from.",
            )
        )
    return GuardReport(tuple(breaches))


def check_references(text: str, context: CaseContext) -> GuardReport:
    """Rejects citations of evidence that does not exist."""
    known = context.known_refs()
    breaches = []
    for match in _REF.finditer(text):
        raw = match.group(0)
        if raw in known:
            continue
        parsed = EvidenceRef.parse(raw)
        # A reference without a round is accepted when the key is one we hold:
        # findings and requests are not round-scoped, and a model writing
        # `finding:...` without a round has not invented anything.
        if parsed is not None and any(ref.startswith(f"{parsed.kind.value}:{parsed.key}") for ref in known):
            continue
        breaches.append(
            Breach(GuardKind.UNKNOWN_REFERENCE, f"'{raw}' does not resolve to anything in this case.")
        )
    return GuardReport(tuple(breaches))


def check_citation(
    reference: str | None, source: RegulationSource, allowed: Iterable[str] = ()
) -> GuardReport:
    """Rejects a regulatory reference the configured source did not return.

    With no source bound this rejects every citation, which is the intended
    behaviour: there is nowhere a real one could have come from.
    """
    text = (reference or "").strip()
    if not text:
        return GuardReport()

    if not is_configured(source):
        return GuardReport(
            (
                Breach(
                    GuardKind.FABRICATED_CITATION,
                    f"'{text}' was cited but {source.describe().lower()}, so it cannot have been retrieved.",
                ),
            )
        )

    permitted = {item.strip() for item in allowed if item and item.strip()}
    if text not in permitted:
        return GuardReport(
            (
                Breach(
                    GuardKind.FABRICATED_CITATION,
                    f"'{text}' was not among the passages the regulation source returned.",
                ),
            )
        )
    return GuardReport()


def check_taxpayer_facing(text: str) -> GuardReport:
    """Rejects internal audit vocabulary in anything a taxpayer will read."""
    leaks = internal_leaks(text)
    if not leaks:
        return GuardReport()
    return GuardReport(
        (
            Breach(
                GuardKind.INTERNAL_VOCABULARY,
                f"Internal terms in taxpayer-facing text: {', '.join(leaks)}.",
            ),
        )
    )


def check_assertions(text: str, frozen: Sequence[str]) -> GuardReport:
    """Rejects output that altered a block it was told to reproduce verbatim.

    The whole basis for letting a model compose a taxpayer letter is that the
    assertions pass through it untouched. This is where that is established, and
    it is a string comparison rather than a judgement for exactly that reason.
    """
    breaches = []
    for block in frozen:
        needle = block.strip()
        if needle and needle not in text:
            excerpt = needle if len(needle) <= 60 else f"{needle[:57]}..."
            breaches.append(
                Breach(GuardKind.ALTERED_ASSERTION, f"Required text was changed or dropped: '{excerpt}'.")
            )
    return GuardReport(tuple(breaches))


def check_generated(
    payload: Mapping[str, Any] | str,
    context: CaseContext,
    *,
    extra_numbers: Iterable[str] = (),
    citation: str | None = None,
    source: RegulationSource | None = None,
    citations_allowed: Iterable[str] = (),
    taxpayer_facing: bool = False,
    frozen: Sequence[str] = (),
) -> GuardReport:
    """Runs every applicable check over one generated output."""
    text = payload if isinstance(payload, str) else json.dumps(payload, default=str)

    report = check_numbers(text, context, extra=extra_numbers)
    report = report.merge(check_references(text, context))
    if source is not None:
        report = report.merge(check_citation(citation, source, citations_allowed))
    if taxpayer_facing:
        report = report.merge(check_taxpayer_facing(text))
    if frozen:
        report = report.merge(check_assertions(text, frozen))
    return report


# --------------------------------------------------------------------- helpers
def _figures(text: str) -> list[str]:
    """Numeric tokens worth checking, with dates and small counts removed."""
    scrubbed = _DATE.sub(" ", text)
    scrubbed = _REF.sub(" ", scrubbed)

    found = []
    for match in _NUMBER.finditer(scrubbed):
        token = match.group(0)
        try:
            magnitude = abs(float(token.replace(",", "")))
        except ValueError:
            continue
        if magnitude < SMALL_NUMBER and "." not in token:
            continue
        # A trailing comma belongs to the sentence, not the number: "in 2025,
        # output tax fell" captures "2025," and a year test that does not
        # allow for it exempts a year at the end of a clause and no other.
        # An internal separator is left alone, so "2,026" stays money-shaped.
        bare = token.rstrip(",")
        if _YEAR.match(bare) and int(bare) in _YEAR_RANGE:
            continue
        found.append(token)
    return found


def _renderings(value: str) -> set[str]:
    """The forms one figure might reasonably be written in."""
    raw = str(value).strip()
    if not raw:
        return set()
    forms = {raw, raw.replace(",", "")}
    try:
        from decimal import Decimal

        number = Decimal(raw.replace(",", ""))
    except Exception:
        return forms
    forms.add(format(number, "f"))
    forms.add(f"{number:,}")
    try:
        forms.add(f"{number:,.2f}")
        forms.add(format(number, ".2f"))
    except (ValueError, ArithmeticError):
        pass
    return forms
