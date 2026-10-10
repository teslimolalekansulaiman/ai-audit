"""What is checked after generation, rather than asked for in the prompt.

A prompt instruction is a request. Under length, ambiguity or an unusual case, a
model will sometimes not honour it, and the failure is silent - the output looks
exactly like a compliant one. So the properties that matter here are not
requested. They are verified against the snapshot the model was given, and a
failure is a rejection.

Five things are checked:

* **Numbers.** Any figure in the output must appear in the case context. A model
  that arrives at a total by adding two of ours has produced a number nobody
  measured, and there is no way to tell that from a correct one by reading it.
* **What a figure measures.** A figure quoted correctly can still be described
  as the wrong thing. Consideration and the VAT on it are the same token in a
  prompt, and calling the first one tax overstates the exposure roughly
  sixfold while every number in the sentence checks out.
* **References.** A citation must resolve. An unresolvable reference is not a
  small formatting problem; it is a claim of evidence that does not exist.
* **Citations.** A regulatory reference is only allowed when a configured source
  returned it. With no source bound, any citation is fabricated by definition.
* **Provisions named in prose.** The check above reads one reference on a
  structured field. An answer is a paragraph, and a provision named inside one
  is the same claim wearing different clothes: it will be read, followed and
  quoted back to a taxpayer.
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
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any

from ..investigation.correspondence import internal_leaks
from .context import Basis, CaseContext, EvidenceRef, RefKind
from .regulation import RegulationSource, is_configured

#: Numbers below this are treated as prose rather than as figures. Counts of
#: issues, list positions and small quantities are legitimately written out by a
#: model; they are not the fabricated-total failure this guard exists to catch.
SMALL_NUMBER = 100

#: Any run of digits, with optional thousands separators and decimals.
_NUMBER = re.compile(r"(?<![\w.])-?\d[\d,]*(?:\.\d+)?(?![\w])")

#: What follows a small decimal and makes it a claim rather than prose.
#:
#: A decimal point used to be enough on its own: a token under SMALL_NUMBER was
#: skipped only if it had none. That was reasonable and it rejected real answers.
#: "a ratio of 1.2", "1.5 times the declared figure", "0.7 of the register" are
#: how anybody describes a relationship, and none of them is a figure a model
#: could have fabricated a total with - but each cost an entire answer, because
#: one breach withholds the whole of it.
#:
#: Two things that look the same and are not, so both stay checked at any size:
#:
#: A **rate**. "purchases rose 12.5 percent" is a computed figure and the engine
#: computes it; a model that arrived at it by itself has made a claim about the
#: taxpayer, and the size of the percentage says nothing about how wrong it is.
#:
#: A **scale word**. "1.2 million" is a token under a hundred naming a figure
#: over a million. Skipping it by magnitude would exempt the largest figures in
#: an answer for being written the shortest way, which is the opposite of what
#: a threshold is for.
_SMALL_STILL_COUNTS = re.compile(
    r"\s*(?:%|per\s?cent\b|percent\w*|pp\b|"
    r"(?:m|bn|k)\b|million\w*|billion\w*|thousand\w*|trillion\w*)",
    re.IGNORECASE,
)

#: A percentage, for telling a proportion from a computed rate.
_PERCENT = re.compile(r"\s*(?:%|per\s?cent\b|percent\w*)", re.IGNORECASE)

#: The largest proportion there is.
WHOLE = 100


def _is_proportion(token: str, text: str, end: int) -> bool:
    """Whether a percentage is a share of something rather than a rate.

    The two are written identically and only one is a figure. "100% of the
    lines carried no description" and "all 3 of 3 (100%)" are how anybody says
    *all*; "purchases rose 155.9 percent" is a growth rate, which the engine
    computes and a model must not arrive at by itself.

    A whole number from nought to a hundred is a share - it cannot be anything
    else, because a proportion has nowhere above a hundred to go. Fractional, or
    above a hundred, and it is a measurement: 12.5% of a register is a count
    divided by a total, and both came from somewhere.

    This is the boundary that refused an answer for saying 100%. A hundred is
    not below the small-number threshold - it is the threshold - so it was
    examined as a figure, and a case that does not happen to hold the number one
    hundred withheld the whole reply.
    """
    if not _PERCENT.match(text, end):
        return False
    try:
        value = float(token.replace(",", ""))
    except ValueError:
        return False
    return value.is_integer() and 0 <= value <= WHOLE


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
#: Built from the vocabulary rather than typed out beside it. The kinds are a
#: closed set on purpose, and a pattern that listed six of them while the enum
#: held nine would not reject the other three - it would not examine them at
#: all, which is how an unresolvable reference reaches an auditor looking
#: exactly like a citation.
_REF = re.compile(
    r"\b(?:" + "|".join(kind.value for kind in RefKind) + r"):"
    r"[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*(?:@r\d+)?",
    re.IGNORECASE,
)

#: A figure, with the currency the platform writes in front of it.
_AMOUNT = r"(?:SAR\s*)?(-?\d[\d,]*(?:\.\d+)?)"

#: The words that name the tax itself rather than what it is charged on.
_TAX_WORD = r"(?:VAT|output tax|input tax|tax)"

#: The compounds where those words name a document or an identifier instead of
#: an amount. "The VAT return is 1,500,000.00" is a figure off a return, not a
#: figure of tax.
#:
#: A closed list, and an incomplete one: it holds the compounds this platform
#: writes, and a phrasing it does not know will be examined as though the tax
#: word stood alone. That fails towards rejecting a correct sentence rather
#: than passing a wrong one, which is the direction to fail in - the model is
#: told which figure was refused and gets one attempt to say it differently.
_NOT_AN_AMOUNT = r"(?:return|registration|number|group|period|law|regulation|invoice|certificate|rate)"

#: What may stand between the tax word and the figure: a few ordinary words of
#: qualification - "at risk", "impact", "at stake on this question" - and never
#: a digit or a sentence boundary, because the pattern has to stay an
#: apposition rather than become a proximity test.
_QUALIFIER = r"(?:\s+[A-Za-z][\w'-]*){0,5}"

#: A figure being called the tax, in either order.
#:
#: The connectors are tight on purpose. "VAT was charged on invoices totalling
#: 1,234,000.00" states a base and mentions the tax, and a pattern loose enough
#: to join them would reject the ordinary sentence - which is the failure this
#: module's own docstring warns about, a guard that rejects correct output
#: being a guard somebody turns off.
_AS_TAX = re.compile(
    rf"{_TAX_WORD}\b(?!\s+{_NOT_AN_AMOUNT}\b){_QUALIFIER}\s*(?:of|is|was|are|were|:|=)\s*{_AMOUNT}"
    rf"|{_AMOUNT}\s*(?:of|in)\s+{_TAX_WORD}\b",
    re.IGNORECASE,
)


class GuardKind(StrEnum):
    UNSOURCED_NUMBER = "UNSOURCED_NUMBER"
    #: A provision named in prose that nothing in this conversation retrieved.
    UNRETRIEVED_PROVISION = "UNRETRIEVED_PROVISION"
    #: A figure the case holds, described as something the case does not say
    #: it is. The number checks out; the sentence around it does not.
    UNSTATED_BASIS = "UNSTATED_BASIS"
    UNKNOWN_REFERENCE = "UNKNOWN_REFERENCE"
    FABRICATED_CITATION = "FABRICATED_CITATION"
    INTERNAL_VOCABULARY = "INTERNAL_VOCABULARY"
    ALTERED_ASSERTION = "ALTERED_ASSERTION"


@dataclass(frozen=True, slots=True)
class Breach:
    kind: GuardKind
    detail: str
    #: What the breach is about - the figure, the article, the reference. Set
    #: where there is one, so a report can be written as prose rather than as a
    #: list of sentences somebody has to read the enum name off.
    subject: str = ""

    def as_dict(self) -> dict:
        return {"kind": self.kind.value, "detail": self.detail, "subject": self.subject}


#: How each kind reads to somebody who does not work on this platform.
#:
#: The enum name is precise and it is addressed to a model, which can act on
#: `UNSTATED_BASIS` because the prompt that produced the answer used the same
#: word. An auditor cannot, and the panel was showing them both names and the
#: internal vocabulary of the snapshot - "the case holds it as MOVEMENT,
#: UNSTATED" - at exactly the moment they most needed to know what to do next.
_IN_ENGLISH: dict[GuardKind, str] = {
    GuardKind.UNSOURCED_NUMBER: "quoted {subject}, which is not a figure this case holds",
    GuardKind.UNSTATED_BASIS: ("called {subject} tax, and this case does not record that figure as tax"),
    GuardKind.UNRETRIEVED_PROVISION: (
        "named Article {subject} without retrieving it, so there is no text behind it"
    ),
    GuardKind.UNKNOWN_REFERENCE: "cited {subject}, which does not point at anything in this case",
    GuardKind.FABRICATED_CITATION: "cited {subject}, which no regulation search returned",
    GuardKind.INTERNAL_VOCABULARY: "used wording meant for this platform rather than for a reader",
    GuardKind.ALTERED_ASSERTION: "changed or dropped text that had to stay as it was",
}


@dataclass(frozen=True, slots=True)
class GuardReport:
    """The outcome of checking one piece of generated output."""

    breaches: tuple[Breach, ...] = ()

    def __post_init__(self) -> None:
        """One complaint per cause, not one per occurrence.

        `check_numbers` walks the figures in the text, so an answer that writes
        the same invented number in two sentences produced the same complaint
        twice - and the panel showed it twice, which reads as two things having
        gone wrong. Deduplicated here rather than in each check, because the
        property belongs to the report: `merge` combines four of them, and
        `check_numbers` and `check_basis` can each reach the same figure.
        """
        object.__setattr__(self, "breaches", tuple(dict.fromkeys(self.breaches)))

    @property
    def clean(self) -> bool:
        return not self.breaches

    def summary(self) -> str:
        """For the model. The enum name is the vocabulary its prompt uses."""
        if self.clean:
            return "clean"
        return "; ".join(f"{breach.kind.value}: {breach.detail}" for breach in self.breaches)

    def explain(self) -> str:
        """For the auditor. What the draft did, in words they can argue with.

        No enum names and no internal vocabulary. Each breach becomes one line
        saying what the answer did with what - which is the thing an auditor can
        check against the case and disagree with, where "UNSTATED_BASIS" is a
        thing they can only take on trust.
        """
        lines = []
        for breach in self.breaches:
            pattern = _IN_ENGLISH.get(breach.kind)
            if pattern is None:
                lines.append(breach.detail)
                continue
            subject = breach.subject or "a figure"
            lines.append(f"It {pattern.format(subject=subject)}.")
        return "\n".join(lines)

    def as_dict(self) -> dict:
        return {
            "clean": self.clean,
            "breaches": [breach.as_dict() for breach in self.breaches],
        }

    def merge(self, other: GuardReport) -> GuardReport:
        return GuardReport(self.breaches + other.breaches)


def check_numbers(text: str, context: CaseContext, *, extra: Iterable[Any] = ()) -> GuardReport:
    """Rejects figures that appear nowhere in what the model was shown.

    ``extra`` admits figures the caller supplied outside the snapshot - a
    deadline in a letter, a figure from a tool result the model has just been
    handed - so the check stays about invention rather than about bookkeeping.

    Nested structures are walked rather than stringified. A tool result is a
    dict of rows, and admitting only its top-level scalars is what made this
    guard reject the figures the platform itself had just returned - which is
    not a stricter guard, it is a broken one: it rejects the answers that did
    look things up and passes the ones that did not need to.
    """
    allowed = set(context.numbers())
    shown = list(scalars(extra))
    for value in shown:
        allowed.update(renderings(value))

    # A reference quoted whole is a reference, not a figure. Read digit by digit,
    # "2025-11-000168" - an invoice the purchase register holds - is the figure
    # 000168, which nothing measured, and an answer naming the invoice the
    # auditor asked about was withheld for it.
    held = _held_references([*shown, *scalars(context.as_prompt_dict())])

    breaches = []
    for token in _figures(_without(text, held)):
        if token in allowed or token.replace(",", "") in allowed:
            continue
        breaches.append(
            Breach(
                GuardKind.UNSOURCED_NUMBER,
                f"'{token}' does not appear in the case data this was generated from.",
                subject=token,
            )
        )
    return GuardReport(tuple(breaches))


#: A provision as this platform writes one: `Article 53`, `Articles 49 and 50`.
#:
#: The form is the corpus's own. :func:`app.rag.citations.reference` composes
#: every retrieved passage as `<document> - Article N(p)` whatever language the
#: source text was in, because the Arabic ordinals are resolved to numbers at
#: ingestion. So this reads the platform's output rather than imposing English
#: on the regulation.
#:
#: Incomplete, and the limits are worth stating. A provision referred to by
#: description rather than by number - "the registration article" - is not
#: examined. Neither is a paragraph inside an article that was retrieved: the
#: granularity here is the article, because that is what can be looked up. Nor
#: is the interior of a range, so "Articles 24 to 26" checks the two ends.
#:
#: Three digits at most. Not a claim about how many articles an instrument has
#: - that would be an assumption about one body of law - but a way of telling a
#: provision from a year or an amount, because "Article 14, 2025 version" names
#: one article and a date, and demanding that somebody retrieve Article 2025
#: would reject a correct sentence.
_NUM = r"(?<!\d)\d{1,3}[A-Za-z]?(?!\d)"
_PROVISIONS = re.compile(
    rf"\bArticles?\s+({_NUM}(?:\s*\([^)]{{1,12}}\))?"
    rf"(?:\s*(?:,|and|&|to)\s*{_NUM}(?:\s*\([^)]{{1,12}}\))?)*)",
    re.IGNORECASE,
)
_PARAGRAPH = re.compile(r"\([^)]*\)")
_PROVISION_NUMBER = re.compile(_NUM)


def provisions(text: str) -> frozenset[str]:
    """Every article number a piece of text names.

    Paragraphs are dropped before the numbers are read. Article 53(5) names one
    provision; reading the 5 as a second one would have the guard demanding
    that somebody retrieve Article 5 before its own corpus's reference format
    could be quoted back.
    """
    found: set[str] = set()
    for run in _PROVISIONS.findall(text or ""):
        found.update(number.upper() for number in _PROVISION_NUMBER.findall(_PARAGRAPH.sub(" ", run)))
    return frozenset(found)


def check_regulation(text: str, shown: str) -> GuardReport:
    """Rejects a provision the model was never shown.

    ``shown`` is everything that reached it: the case snapshot, what the
    regulation tool returned this turn, the auditor's own question and the
    conversation so far. A provision the auditor names is theirs to name, and
    rejecting the answer to *does Article 50 apply here?* would make the guard
    useless at exactly the moment it is asked a regulatory question.

    What is left is the failure worth catching. A model asked about deduction
    will produce an article number without searching for one, fluently and with
    the wrong number, and every other guard passes it: the figures are real,
    the references resolve, and the citation check only ever looked at a
    structured field the conversational path does not fill.

    It catches a fabricated *citation*, not a fabricated *reading* of a real
    one. Nothing here can tell whether the model has described Article 50
    correctly - only whether anybody retrieved it. The prompt is what asks for
    the search; this is what makes skipping it visible.
    """
    allowed = provisions(shown)
    breaches = [
        Breach(
            GuardKind.UNRETRIEVED_PROVISION,
            f"Article {number} is named, but nothing in this case or this "
            "conversation retrieved it - so there is no text behind it.",
            subject=str(number),
        )
        for number in sorted(provisions(text) - allowed)
    ]
    return GuardReport(tuple(breaches))


#: The key a producer states a figure's basis under, in the snapshot and in a
#: tool result alike.
#:
#: One convention rather than two because the model is told what it means once,
#: and because a guard that understood only the snapshot's spelling is how a
#: figure the taxpayer filed as VAT came to be refused for being called tax.
MEASURES = "measures"


def declared_bases(payload: Any) -> Iterator[tuple[str, Basis]]:
    """Every figure a result states the basis of, with that basis.

    The convention is local: a mapping under ``measures`` names the basis of its
    siblings, so ``{"amount": "56594.40", "vat": "8489.16", "measures":
    {"amount": "BASE", "vat": "TAX"}}`` says which of those two is the tax. A
    tool opts in by stating it; nothing here reads a column's name, which is
    what :class:`Basis` forbids and is the whole reason the basis has to be
    stated rather than worked out.

    Anything else is ignored rather than guessed at. A result that says nothing
    about what its figures measure contributes nothing, and the figure is judged
    on the snapshot alone exactly as before.
    """
    if isinstance(payload, dict):
        stated = payload.get(MEASURES)
        if isinstance(stated, Mapping):
            for field_, basis_name in stated.items():
                try:
                    basis = Basis(str(basis_name))
                except ValueError:
                    continue
                value = payload.get(field_)
                if value is None or isinstance(value, (dict, list, tuple)):
                    continue
                for rendering in renderings(str(value)):
                    yield rendering, basis
        for item in payload.values():
            yield from declared_bases(item)
    elif isinstance(payload, (list, tuple, set, frozenset)):
        for item in payload:
            yield from declared_bases(item)


def check_basis(text: str, context: CaseContext, *, extra: Iterable[Any] = ()) -> GuardReport:
    """Rejects a figure called the tax that the case never said was tax.

    The failure this exists for passes every other guard. A hypothesis carries
    what its signal put at stake, read out of whichever pocket the signal
    filled - a rule's VAT impact on one question, a gross line total on the
    next - and the figure is quoted exactly as the snapshot holds it. Nothing
    about the number says which it is, so "the VAT at risk is 674,530.00" reads
    as a measured statement and is a several-fold overstatement of the
    taxpayer's exposure.

    Only figures the snapshot holds are examined. One it does not hold is
    :func:`check_numbers`' to reject, and reporting it twice would tell the
    auditor two things went wrong when one did.
    """
    stated = {key: set(value) for key, value in context.bases().items()}
    # A basis a tool stated joins the snapshot's rather than replacing it, the
    # same way a figure stated twice in the snapshot collects both. That is what
    # settles the case this was failing: the VAT return files 8,489.16 in a VAT
    # column, and a rule elsewhere carries the same value under no basis at all.
    # Both are true, and the guard's own asymmetry then applies - the risk is a
    # consideration described as tax, never a tax figure described too
    # cautiously - so one producer calling it tax is enough to allow it.
    for rendering, basis in declared_bases(list(extra)):
        stated.setdefault(rendering, set()).add(basis)

    breaches = []
    for match in _AS_TAX.finditer(text):
        # A percentage is a rate, not an amount: "VAT is 15%" is the standard
        # rate being named, and it is neither a claim about a figure in this
        # case nor something the snapshot could support or refuse.
        if text[match.end() : match.end() + 1] == "%":
            continue
        token = next(group for group in match.groups() if group is not None)
        found = stated.get(token) or stated.get(token.replace(",", ""))
        if found is None or Basis.TAX in found:
            continue
        measures = ", ".join(sorted(basis.value for basis in found))
        breaches.append(
            Breach(
                GuardKind.UNSTATED_BASIS,
                f"'{token}' is described as tax, but the case holds it as {measures} - "
                "no VAT figure in this case is that number.",
                subject=token,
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
            Breach(
                GuardKind.UNKNOWN_REFERENCE,
                f"'{raw}' does not resolve to anything in this case.",
                subject=raw,
            )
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
                    subject=text,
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
                    subject=text,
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

    # `check_citation` reads the one structured field a finding cites from.
    # The statement beside it is prose, it becomes the paragraph a taxpayer
    # reads, and an article named there is the same claim in a place the
    # citation check never looks.
    shown = json.dumps(context.as_prompt_dict(), default=str, ensure_ascii=False)
    shown = "\n".join([shown, *(item for item in citations_allowed if item)])

    report = check_numbers(text, context, extra=extra_numbers)
    report = report.merge(check_regulation(text, shown))
    # Here as well as on the conversational path, and for the stronger reason:
    # what the investigator writes becomes a finding, and a finding becomes a
    # letter to the taxpayer. A base figure called tax in a sentence whose
    # every digit checks out is a claim nobody can catch by reading it.
    report = report.merge(check_basis(text, context))
    report = report.merge(check_references(text, context))
    if source is not None:
        report = report.merge(check_citation(citation, source, citations_allowed))
    if taxpayer_facing:
        report = report.merge(check_taxpayer_facing(text))
    if frozen:
        report = report.merge(check_assertions(text, frozen))
    return report


def figures_in(text: str) -> list[str]:
    """The figures in a piece of text that this module would check.

    For a caller holding what a model was given as text rather than as a
    snapshot - a prompt it built itself - and checking an answer against that.
    The same tokens the checks above examine, so what counts as a figure is
    decided in one place: a date, a year, a share and a small count are prose
    here exactly as they are there.
    """
    return _figures(text)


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
        # A share of something, not a figure. Checked before the threshold
        # because the one that refused an answer - 100% - sits exactly on it.
        if _is_proportion(token, scrubbed, match.end()):
            continue
        if magnitude < SMALL_NUMBER and not _SMALL_STILL_COUNTS.match(scrubbed, match.end()):
            # Below the threshold and nothing marks it as a rate or scales it:
            # prose. A decimal point alone no longer keeps a small number in,
            # which is what made "a ratio of 1.2" cost a whole answer.
            #
            # Only ever skips more than before, never less. An integer under the
            # threshold was already prose whatever followed it, and this cannot
            # turn something that passed into a breach.
            continue
        # A trailing comma belongs to the sentence, not the number: "in 2025,
        # output tax fell" captures "2025," and a year test that does not
        # allow for it exempts a year at the end of a clause and no other.
        # An internal separator is left alone, so "2,026" stays money-shaped.
        bare = token.rstrip(",")
        if _YEAR.match(bare) and int(bare) in _YEAR_RANGE:
            continue
        # The bare figure, so a refusal names "000168" rather than "000168,"
        # and reads "It quoted 000168, which..." instead of doubling the comma.
        found.append(bare)
    return found


#: The longest piece of held text worth looking for whole in an answer. Past
#: this it is a paragraph, and an answer quoting a paragraph verbatim is not
#: where a fabricated figure hides.
_LONGEST_REFERENCE = 200


def _held_references(values: Iterable[Any]) -> list[str]:
    """The text the model was shown that carries digits and is not a figure.

    Invoice numbers, declaration numbers, account codes - anything a result
    holds as text with digits in it. A value that reads as a number is not one
    of these: it is judged as a figure, in every rendering, by the check itself.
    Longest first, so a reference that contains another is matched whole.
    """
    found: set[str] = set()
    for value in values:
        if not isinstance(value, str):
            continue
        text = value.strip()
        if len(text) < 3 or len(text) > _LONGEST_REFERENCE or not any(c.isdigit() for c in text):
            continue
        try:
            Decimal(text.replace(",", ""))
        except (ArithmeticError, ValueError):
            found.add(text)
    return sorted(found, key=len, reverse=True)


def _without(text: str, references: Sequence[str]) -> str:
    """The text with every whole quotation of a held reference taken out.

    Whole only: bounded on both sides by something that is not a letter or a
    digit, so a held "INV-0001" does not swallow the front of "INV-00015000"
    and leave the rest of a figure nobody can account for.
    """
    if not references:
        return text
    pattern = re.compile(
        r"(?<![0-9A-Za-z])(?:"
        + "|".join(re.escape(reference) for reference in references)
        + r")(?![0-9A-Za-z])"
    )
    return pattern.sub(" ", text)


def scalars(value: Any) -> Iterator[Any]:
    """Every leaf inside a nested result, in no particular order.

    Here because a caller that walked one level is how a guard meant to catch
    invention came to reject the taxpayer's own declared figures. Every tool
    that returns more than one of anything returns it as a list of rows -
    `boxes`, `exceptions`, `rows`, `readings` - so flattening `result.values()`
    produced one opaque string per list, and a membership test against it could
    never match a figure inside. A model that read the VAT return and quoted
    what the taxpayer declared was told the case does not hold it.

    So the walk lives beside the check rather than at each call site. A caller
    hands over whatever shape it has and cannot get this wrong again.
    """
    if isinstance(value, dict):
        for item in value.values():
            yield from scalars(item)
    elif isinstance(value, (list, tuple, set, frozenset)):
        for item in value:
            yield from scalars(item)
    else:
        yield value


def renderings(value: str) -> set[str]:
    """The forms one figure might reasonably be written in.

    Exact forms only. A whole amount is also admitted without its zero
    halalas - 368,543,500.00 written as 368,543,500 is the same figure - but
    nothing is rounded: 368.5 million is a different number, and admitting it
    would let a guard about invention pass an approximation of anything.
    """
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
        if number == number.to_integral_value():
            whole = int(number)
            forms.add(str(whole))
            forms.add(f"{whole:,}")
    except (ValueError, ArithmeticError):
        pass
    return forms
