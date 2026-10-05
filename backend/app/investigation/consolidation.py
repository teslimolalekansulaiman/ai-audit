"""One issue per underlying cause, not one per row.

A register with 78 placeholder supplier identifiers produced 156 exceptions,
and every one of them said the same thing. An auditor cannot work that, and the
important consequence is not tedium: a screen of 156 identical rows hides the
four findings that are not identical. Consolidation is not a display
convenience, it is what makes the rest of the log readable.

Grouping is by **cause**, which is finer than by rule. DATA-001 fires for a
missing date and for a missing VAT amount, and those are two things to fix, not
one. So the key is the shape of the finding's own sentence with the row-specific
parts removed - the reference, the quoted value, the figures. Two exceptions
group when a rule said the same thing about them, which is exactly the
definition an auditor would use.

This is computed from the stored exceptions rather than stored beside them. A
second table would be a second copy of the same facts, free to drift from the
auditor's dispositions underneath it; a view cannot. Drill-down is therefore
free - the members are the rows themselves.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal

from ..investigation.enums import ExceptionStatus, Severity
from .models import SpecException

#: Statuses that no longer need the auditor's attention.
SETTLED = (ExceptionStatus.RESOLVED, ExceptionStatus.ACCEPTED)

#: How many affected records travel with an issue before it is truncated. The
#: full set is always reachable by drilling into the issue; this is what a
#: summary carries so a case with thousands of rows does not ship all of them.
SAMPLE = 20

#: The row-specific parts of a description, replaced to leave the cause behind.
#: Order matters: quoted values before bare numbers, or the quotes survive.
_VARIABLE = (
    # Not preceded by a word character, or the apostrophe in "supplier's"
    # opens a quote that runs to the next real one and swallows the sentence
    # between them. "the supplier's VAT number is shown as '121212'" became
    # "the supplier'…'" - and because the grouping key is built from this
    # text, two different faults could collapse into one cause.
    (re.compile(r"(?<!\w)'[^']*'"), "'…'"),
    (re.compile(r"\b\d[\d,]*\.\d{2}\b"), "…"),
    (re.compile(r"\b\d{4}-\d{2}-\d{2}\b"), "…"),
    (re.compile(r"\b\d+(?:\.\d+)?%"), "…%"),
    (re.compile(r"\b\d[\d,]*\b"), "…"),
)


@dataclass(slots=True)
class ConsolidatedIssue:
    """One cause, and every transaction it affected."""

    key: str
    rule_id: str
    domain: str
    severity: Severity
    phase: int
    #: The rule's own sentence, with the row-specific parts generalised.
    description: str
    remediation: str
    required_documents: tuple[str, ...]
    #: Which document this issue is about, where it is about one. Empty on a
    #: comparison, which is what files it under "Cross document signals".
    document_kind: str = ""
    #: Every exception grouped under this cause, worst first.
    members: list[SpecException] = field(default_factory=list)

    @property
    def count(self) -> int:
        return len(self.members)

    @property
    def exposure(self) -> Decimal | None:
        """What the affected transactions add up to, where they say.

        Summed as magnitudes. An understatement and an overstatement are two
        problems, not one smaller one, and a signed total of a mixed group
        reads as though they cancelled.
        """
        amounts = [abs(m.amount_sar) for m in self.members if m.amount_sar is not None]
        return sum(amounts, Decimal("0.00")) if amounts else None

    @property
    def priced(self) -> int:
        """How many members carry an amount. An exposure over 3 of 78 is not one."""
        return sum(1 for m in self.members if m.amount_sar is not None)

    @property
    def open_count(self) -> int:
        return sum(1 for m in self.members if m.status not in SETTLED)

    @property
    def status(self) -> ExceptionStatus:
        """The issue's state, taken from the least-settled member.

        An issue is only done when every transaction under it is, and the
        auditor should not see "resolved" over a group where one row is still
        open.
        """
        if self.open_count == 0:
            settled = {m.status for m in self.members}
            return (
                ExceptionStatus.ACCEPTED
                if settled == {ExceptionStatus.ACCEPTED}
                else ExceptionStatus.RESOLVED
            )
        if any(m.status is ExceptionStatus.IN_PROGRESS for m in self.members):
            return ExceptionStatus.IN_PROGRESS
        return ExceptionStatus.OPEN

    @property
    def still_present(self) -> bool:
        return any(m.still_present for m in self.members)

    @property
    def unconfirmed_reason(self) -> str:
        for member in self.members:
            if member.unconfirmed_reason:
                return member.unconfirmed_reason
        return ""

    @property
    def owners(self) -> tuple[str, ...]:
        return tuple(sorted({m.owner for m in self.members if m.owner}))

    @property
    def references(self) -> tuple[str, ...]:
        """A sample of the affected records, for the summary line."""
        return tuple(m.evidence_ref for m in self.members[:SAMPLE] if m.evidence_ref)

    @property
    def example(self) -> str:
        """One member's own sentence, unaltered.

        The generalised cause is what groups the rows; it is not what an
        auditor opens. A sentence with the invoice number taken out of it names
        nothing they can go and look at, so one real one travels alongside.
        """
        return self.members[0].description if self.members else ""

    def headline(self) -> str:
        """What went wrong, named, and then over how much of the file.

        The rule's own title for its finding - "Duplicate invoice number",
        "VAT number in the wrong format" - which is a thing an auditor
        scanning the rail can read without opening anything.

        Twice before this it was something else. First the *domain* and the
        scale, "Input VAT: 3 transactions carrying SAR 642,749.56", which named
        the category and not the fault. Then one finding's own sentence with
        the parts naming a row blanked out, which produced "Line … gives the
        supplier's VAT number as '…'" - legible only to somebody who already
        knew what the rule was. And because the blanking only happened when
        there was more than one row to generalise across, a single-row issue
        kept its full sentence: two findings of the same kind read nothing
        alike depending on how many rows they happened to touch.

        The row's own sentence is still carried - :attr:`example` is one
        member's, unaltered, and the panel prints it. It is an example of the
        fault rather than the name of it, and those are different jobs.

        A rule naming no title falls back to what this did before, which is
        thinner than a title and never blank.
        """
        where = f"{self.count} transaction" + ("s" if self.count != 1 else "")
        if self.priced and self.exposure:
            where += f", SAR {self.exposure:,.2f}"
            if self.priced < self.count:
                where += f" on the {self.priced} that state an amount"

        from ..rules.rulebook import fault_of

        named = fault_of(self.rule_id)
        if named:
            return f"{named} ({where})"

        if self.count == 1:
            return self.members[0].description
        fault = _first_sentence(self.description)
        if not fault:
            return f"{self.domain}: {where}."
        return f"{fault} ({where})"


def consolidate(exceptions: list[SpecException]) -> list[ConsolidatedIssue]:
    """The exception log grouped by what actually went wrong.

    Ordered worst first, then by how much of the file each issue touched - an
    auditor works down severity, and within a severity the thing affecting a
    thousand rows before the thing affecting one.
    """
    grouped: dict[str, ConsolidatedIssue] = {}
    for found in exceptions:
        shape = generalise(found.description, found.evidence_ref)
        # The document is part of the cause. The same fault on the sales
        # register and on the purchase register is two issues, not one: they
        # are answered from different files, by different people often enough,
        # and a single issue spanning both produces a request to the taxpayer
        # naming rows from two documents at once. A comparison carries no
        # document and all of its findings group together as they did.
        document = found.document_kind or ""
        key = f"{found.rule_id}|{document}|{shape}"
        issue = grouped.get(key)
        if issue is None:
            issue = ConsolidatedIssue(
                key=key,
                rule_id=found.rule_id,
                domain=found.domain,
                severity=found.severity,
                phase=found.phase,
                description=shape,
                remediation=found.remediation,
                required_documents=tuple(found.required_documents or ()),
                document_kind=document,
            )
            grouped[key] = issue
        issue.members.append(found)

    order = {
        Severity.CRITICAL: 0,
        Severity.HIGH: 1,
        Severity.MEDIUM: 2,
        Severity.LOW: 3,
        Severity.INFO: 4,
    }
    issues = list(grouped.values())
    for issue in issues:
        issue.members.sort(key=lambda m: (m.status in SETTLED, m.evidence_ref, m.ordinal))
    issues.sort(
        key=lambda i: (
            not i.still_present,
            i.status in SETTLED,
            order.get(i.severity, 9),
            -i.count,
            i.rule_id,
        )
    )
    return issues


#: Where one sentence ends and the next begins: a full stop with whitespace or
#: the end of the text after it. That alone is enough - the stop inside
#: "226,874.78" is followed by a digit, so it never matches.
_SENTENCE_END = re.compile(r"\.(?:\s|$)")


def _first_sentence(text: str) -> str:
    """The fault, out of a sentence that also explains it.

    Every finding says what the row shows, then what was expected, then what
    follows. The first of those three is the headline; a rail row carrying all
    three is a paragraph in a list, which nobody reads.
    """
    stripped = (text or "").strip()
    if not stripped:
        return ""
    match = _SENTENCE_END.search(stripped)
    first = stripped[: match.start()] if match else stripped
    first = first.strip().rstrip(".").strip()
    # A clause with nothing left in it but placeholders says less than the
    # domain does, so the caller falls back rather than printing "… claims …".
    return "" if first.replace("…", "").strip(" ',-") == "" else first


def generalise(description: str, evidence_ref: str = "") -> str:
    """One finding's sentence with the parts that name a row removed.

    Two exceptions belong together when the rule said the same thing about
    them, so what identifies the cause is the sentence minus the reference,
    the quoted value and the figures. Everything else - which field was
    missing, which treatment was claimed - survives, which is what keeps
    "missing invoice date" apart from "missing customer name".
    """
    text = description or ""
    if evidence_ref:
        text = text.replace(evidence_ref, "…")
    for pattern, placeholder in _VARIABLE:
        text = pattern.sub(placeholder, text)
    return re.sub(r"\s+", " ", text).strip()
