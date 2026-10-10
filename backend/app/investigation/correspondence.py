"""Composes taxpayer correspondence from what the auditor approved.

Two rules shape this module.

The first is that nothing here may invent a fact. Every sentence is built from
the approved request items, the confirmed findings, and the case record, so the
letter cannot assert a document, a period, an amount or a regulation the case
does not hold. A model is not asked to write the body: a drafting model that
paraphrases a finding can quietly change what the audit asserts, and this text
goes to a taxpayer. The composed draft is the starting point, and the auditor
edits it freely afterwards.

The second is the internal/external boundary. Severity, AI hypotheses, flag
codes, rule codes, sampling rationale and risk language exist on the internal
side and are never written into a letter. What crosses is only what the
taxpayer needs: what is being asked for, or what was found.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import StrEnum
from functools import cache

from ..domain.documents import DocumentKind
from .enums import CorrespondenceType
from .sla import AUDIENCE_LABELS, Audience, Tone

#: Terms that belong to the internal investigation and must never reach a
#: taxpayer letter. Checked, not merely intended - see `internal_leaks`.
INTERNAL_TERMS = (
    "audit flag",
    "flag code",
    "hypothesis",
    "risk score",
    "severity",
    "critical",
    "confidence",
    "rule code",
    "sampling rationale",
    "ai ",
    "llm",
    "model reasoning",
    "not calculable",
    "under review",
)


def internal_leaks(text: str) -> list[str]:
    """Internal vocabulary found in taxpayer-facing text, if any.

    Used as a guard on generated drafts. It cannot police what an auditor
    chooses to type afterwards - that is their call to make - but nothing the
    platform composes should ever trip it.

    A reference to one of the platform's own rules or checks is internal
    vocabulary too. "Rule 15" is a line in the audit's working schedule and
    "PR-BLK-001" is a key in its registry; neither is anything a taxpayer can
    look up, and a letter that cites one cites the platform instead of the law.
    What a taxpayer is pointed to is the article, where one is recorded.
    """
    lowered = text.lower()
    found = [term.strip() for term in INTERNAL_TERMS if term in lowered]
    return found + [reference.lower() for reference in rule_references(text)]


#: "Rule 15", "rule 22", "Rules 8": the audit schedule's own numbering.
_RULE_NUMBER = re.compile(r"\brules?\s+\d+[a-z]?\b", re.IGNORECASE)


@cache
def _check_codes() -> tuple[str, ...]:
    """Every code the platform names its checks by.

    Read from the registries rather than written down here, so a check added
    tomorrow is covered tomorrow. Only codes shaped like identifiers - capitals
    joined by a hyphen or an underscore - because a code that is also an
    ordinary word would turn the guard on every letter that used the word.
    """
    from ..rules import registry
    from . import checks

    codes = {check.code for check in checks.catalogue()} | {rule.spec.code for rule in registry.all_rules()}
    return tuple(
        sorted(
            (
                code
                for code in codes
                if code == code.upper() and ("-" in code or "_" in code) and code[:1].isalpha()
            ),
            key=len,
            reverse=True,
        )
    )


@cache
def _code_pattern(*, joined: bool) -> re.Pattern[str] | None:
    """The check codes as one pattern; ``joined`` takes the separator after one too."""
    codes = _check_codes()
    if not codes:
        return None
    tail = r"\s*(?:[-–—:,]\s*)?" if joined else ""
    return re.compile(r"(?<![\w-])(?:" + "|".join(re.escape(code) for code in codes) + r")(?![\w-])" + tail)


def rule_references(text: str) -> list[str]:
    """The platform's own rule numbers and check codes named in a piece of text."""
    found = [match.group(0) for match in _RULE_NUMBER.finditer(text or "")]
    codes = _code_pattern(joined=False)
    if codes is not None:
        found += [match.group(0) for match in codes.finditer(text or "")]
    return list(dict.fromkeys(found))


#: A rule reference with whatever joined it to the words around it.
_RULE_LEAD = re.compile(r"\brules?\s+\d+[a-z]?\b\s*(?:[-–—:,]\s*)?", re.IGNORECASE)


def without_rule_references(text: str) -> str:
    """The same words with the platform's rule numbers and check codes taken out.

    For text the platform composes from what a screen sent it. A subject that
    arrives as "Rule 15 - Expenditure whose input tax may be restricted" says
    what it is about after the dash, and the dash and the number before it are
    the working schedule's, not the taxpayer's. Structure only: a rule number
    and a registry code are patterns, and nothing about what the words mean is
    decided here.
    """
    cleaned = _RULE_LEAD.sub("", text or "")
    codes = _code_pattern(joined=True)
    if codes is not None:
        cleaned = codes.sub("", cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip()
    return cleaned.strip(" -–—:,")


def _money(value: Decimal | None) -> str | None:
    if value is None:
        return None
    return f"SAR {value:,.2f}"


def _period(from_: date | None, to: date | None) -> str | None:
    if from_ and to:
        return f"{from_.isoformat()} to {to.isoformat()}"
    if from_:
        return f"from {from_.isoformat()}"
    if to:
        return f"to {to.isoformat()}"
    return None


@dataclass(slots=True)
class RequestLine:
    """One thing being asked for, already approved by the auditor.

    Either a document or a question. A question carries no document kind, and
    the letter puts the two under separate headings - a taxpayer reading "3.
    Bank statement" and "4. What were the six credit notes in March for?" in one
    numbered list has to work out which of them is a file and which is a reply.
    """

    document_kind: DocumentKind | None
    kind_label: str
    description: str
    period_from: date | None = None
    period_to: date | None = None
    transaction_refs: list[str] = field(default_factory=list)
    scope_note: str = ""
    #: Which heading this belongs under. Stated rather than inferred from a
    #: missing document kind: a document line has always been allowed to carry
    #: no kind and render from its label alone, and reading that absence as "a
    #: question" would silently move every such line into the wrong section.
    is_question: bool = False


class ChaseReason(StrEnum):
    """Why one item is being chased. What the letter says turns on it.

    Kept separate because they are two different asks. "You have not sent this"
    and "you sent this and two columns were missing" call for different
    sentences, and a letter that merges them into "please resupply the
    following" makes a taxpayer who supplied nine of eleven documents read it as
    an accusation that they supplied none.
    """

    NOT_RECEIVED = "NOT_RECEIVED"
    #: It arrived, and it arrived short of the schedule that was sent.
    RETURNED_SHORT = "RETURNED_SHORT"
    #: Something arrived against it and turned out to be a different document.
    #:
    #: A third sentence for the same reason the first two are separate. "You
    #: have not sent this" is wrong about the exchange when they sent a file
    #: and it was the return rather than the register, and a taxpayer who did
    #: answer reads that as an accusation. Naming what arrived also saves the
    #: round trip: they can see which file to replace.
    WRONG_DOCUMENT = "WRONG_DOCUMENT"


@dataclass(slots=True)
class ChaseLine:
    """One thing still outstanding, and what the record already says about it."""

    what: str
    reason: ChaseReason
    #: Columns the returned schedule is missing, where that is the problem.
    columns: list[str] = field(default_factory=list)
    #: For a WRONG_DOCUMENT line: the file that arrived, and what it reads as.
    #: Named rather than described, so the taxpayer can find it on their side.
    arrived: str = ""
    reads_as: str = ""
    #: Which file and sheet it was found in, for a RETURNED_SHORT line.
    where: str = ""
    #: What the taxpayer already told us about this item, as a stance rather
    #: than their words. A letter that re-asks blankly for something they have
    #: already said they cannot produce is one an auditor has to apologise for.
    #: Their exact wording is deliberately not quoted back: it is on the case
    #: file where it belongs, and a formal letter quoting a taxpayer's own email
    #: at them reads as an accusation rather than an acknowledgement.
    already_said: str = ""


@dataclass(frozen=True, slots=True)
class RetrievedProvision:
    """A provision as the corpus returned it, ready to be quoted in a letter.

    Carried in rather than looked up here, and never composed. A reference
    written into this module would be a citation nobody retrieved, and article
    numbering is the Board's to change: 64(1) and 64(2) were themselves amended
    in 2024. Where the retrieval returns nothing, the caller passes nothing and
    the letter simply has no such paragraph - which is the correct answer. An
    issue is allowed to have no regulatory basis; it is not allowed to have one
    we made up.
    """

    reference: str
    text: str
    citation_id: str = ""


@dataclass(slots=True)
class FindingLine:
    """One confirmed finding, in the auditor's own words."""

    title: str
    statement: str
    amount: Decimal | None = None
    vat_impact: Decimal | None = None
    regulatory_reference: str = ""
    action_required: str = ""


@dataclass(slots=True)
class CaseHeader:
    case_number: str
    taxpayer_name: str
    tax_period_from: date | None
    tax_period_to: date | None
    manager: str = ""
    officer: str = ""
    supervisor: str = ""


class BlockKind(StrEnum):
    """Whether a passage may be rewritten.

    The split is between what a letter *asserts* and how it is *framed*. A
    figure, a deadline, an item the taxpayer must produce, a finding as the
    auditor confirmed it - these are assertions, and a letter that states one
    wrongly is a legal problem in a statutory process rather than a quality
    problem. The framing around them is judgement: why we are asking, what to
    lead with, how a third request after two missed deadlines should read
    against a first one to a taxpayer who has cooperated throughout.
    """

    #: Reproduced exactly. Checked byte-for-byte after any generation.
    ASSERTION = "ASSERTION"
    #: May be rewritten, reordered, or replaced.
    FRAME = "FRAME"


@dataclass(frozen=True, slots=True)
class Block:
    key: str
    kind: BlockKind
    text: str

    @property
    def frozen(self) -> bool:
        return self.kind is BlockKind.ASSERTION


@dataclass(slots=True)
class Draft:
    subject: str
    #: The deterministic composition. Always present, always usable, and the
    #: fallback whenever generation is unavailable or fails a check.
    body: str
    provenance: dict
    #: The same letter as its parts, for a generator to compose around.
    blocks: tuple[Block, ...] = ()

    def frozen_text(self) -> tuple[str, ...]:
        return tuple(block.text for block in self.blocks if block.frozen and block.text.strip())


def _signature(case: CaseHeader) -> str:
    """The audit team as it is recorded on the case, and nothing beyond it."""
    lines = ["Regards,"]
    if case.officer:
        lines.append(f"{case.officer}, Audit Officer")
    if case.manager:
        lines.append(f"{case.manager}, Audit Manager")
    lines.append("VAT Audit Team")
    lines.append("Zakat, Tax and Customs Authority")
    return "\n".join(lines)


def _period_phrase(case: CaseHeader) -> str:
    span = _period(case.tax_period_from, case.tax_period_to)
    return span or "under audit"


def _render(blocks: list[Block]) -> str:
    """The blocks as one letter, in the order given, separated by a blank line."""
    return "\n\n".join(block.text.strip() for block in blocks if block.text.strip())


def compose_information_request(
    case: CaseHeader,
    lines: list[RequestLine],
    *,
    kind: CorrespondenceType = CorrespondenceType.INFORMATION_REQUEST,
    due_at: date | None = None,
    request_number: str = "",
    round_number: int | None = None,
    auditor_note: str = "",
) -> Draft:
    """A request letter listing exactly the approved items, and nothing else."""
    period = _period_phrase(case)
    # Anything that is not the opening request opens by acknowledging what has
    # already been provided. Tested against the opening kind rather than for a
    # later one, so a kind added to the request family reads correctly on the
    # day it is added rather than the day somebody notices.
    further = kind is not CorrespondenceType.INFORMATION_REQUEST

    subject = (
        f"{'Further request' if further else 'Request'} for information and supporting "
        f"documentation - VAT audit {period}"
    )

    opening = (
        f"As part of the ongoing VAT audit for the period {period}, "
        "please provide the information and supporting documentation listed below "
        "to support the review."
    )
    if further:
        opening = (
            f"Further to the information already provided in relation to the VAT audit for "
            f"the period {period}, please provide the additional information and supporting "
            "documentation listed below."
        )

    # Two headings, one numbering. The headings because a file and a question
    # are different work for whoever answers this; the single sequence because
    # a taxpayer replying about "item 7" has to mean one thing.
    documents = [line for line in lines if not line.is_question]
    questions = [line for line in lines if line.is_question]

    items: list[str] = []
    index = 0
    if documents:
        items.extend(["Documents requested", ""])
        for line in documents:
            index += 1
            items.append(f"{index}. {line.kind_label}")
            span = _period(line.period_from, line.period_to)
            if span:
                items.append(f"   - Period / transactions: {span}")
            if line.transaction_refs:
                shown = ", ".join(line.transaction_refs[:10])
                more = len(line.transaction_refs) - 10
                if more > 0:
                    shown += f", and {more} further reference(s) listed in the attached schedule"
                items.append(f"   - Selected transactions: {shown}")
            if line.description:
                items.append(f"   - Details required: {line.description}")
            if line.scope_note:
                items.append(f"   - Scope: {line.scope_note}")
            items.append("")
    if questions:
        items.extend(["Information requested", ""])
        for line in questions:
            index += 1
            # The question itself, in the auditor's words and unedited. A
            # question rephrased is a different question, and a taxpayer
            # answering the improved one has answered nothing.
            items.append(f"{index}. {line.description}")
            span = _period(line.period_from, line.period_to)
            if span:
                items.append(f"   - Period / transactions: {span}")
            if line.transaction_refs:
                items.append(f"   - Relates to: {', '.join(line.transaction_refs[:10])}")
            items.append("")

    deadline = (
        f"Please provide the requested information and documentation by {due_at.isoformat()}."
        if due_at
        else "Please provide the requested information and documentation in due course."
    )

    blocks = [
        # The salutation names the taxpayer, which is an assertion of identity.
        Block("salutation", BlockKind.ASSERTION, f"Dear {case.taxpayer_name},"),
        # Where the judgement lives: why we are asking, and how firmly.
        Block("opening", BlockKind.FRAME, opening),
        # The ask itself. Order and wording both carry meaning here: an item
        # rephrased is a different item, and a taxpayer producing the wrong
        # thing because the letter was improved is the failure to avoid.
        Block("items", BlockKind.ASSERTION, "\n".join(items).rstrip()),
    ]
    if auditor_note:
        # The auditor's own words. Ours to place, never ours to rewrite.
        blocks.append(Block("auditor_note", BlockKind.ASSERTION, auditor_note))
    blocks.extend(
        [
            Block("deadline", BlockKind.ASSERTION, deadline),
            Block(
                "closing",
                BlockKind.FRAME,
                "Should any of the requested information be unavailable, please provide the "
                "relevant explanation or supporting clarification.",
            ),
            Block("signature", BlockKind.ASSERTION, _signature(case)),
        ]
    )

    return Draft(
        subject=subject,
        body=_render(blocks),
        blocks=tuple(blocks),
        provenance={
            "composed_from": "approved_request_items",
            "item_count": len(lines),
            "request_number": request_number,
            "round_number": round_number,
            "due_at": due_at.isoformat() if due_at else None,
            "generator": "deterministic_template",
        },
    )


#: How each stance the taxpayer took reads back to them in a letter. Statements
#: about our own record - what they told us and what has arrived since - and
#: nothing about what we make of it.
_ACKNOWLEDGED: dict[str, str] = {
    "SENDING": "Your earlier response indicated that this would follow. It has not yet reached us.",
    "WITHHELD": (
        "We note the position stated in your earlier response. Please either provide the "
        "documentation or confirm that position in writing."
    ),
    "ANSWERED": "We note your earlier response on this point.",
    "ADDRESSED": "Your earlier response referred to this item.",
}


def _chase_sections(lines: Sequence[ChaseLine]) -> list[str]:
    """The outstanding items, in the three groups that ask different things.

    One builder for every letter that chases, because the groups are the point.
    "You have not sent this" is wrong about the exchange when the taxpayer sent
    a file and it was the return rather than the register, and a taxpayer who
    did answer reads it as an accusation. A second copy of this logic in the
    reminder composer would drift from this one, and the letter that drifts is
    the one that goes out after two missed deadlines.
    """
    missing = [line for line in lines if line.reason is ChaseReason.NOT_RECEIVED]
    short = [line for line in lines if line.reason is ChaseReason.RETURNED_SHORT]
    misfiled = [line for line in lines if line.reason is ChaseReason.WRONG_DOCUMENT]

    body: list[str] = []
    if missing:
        body.append("Not yet received")
        body.append("")
        for index, line in enumerate(missing, start=1):
            body.append(f"{index}. {line.what}")
            if line.already_said:
                body.append(f"   - {_ACKNOWLEDGED.get(line.already_said, '')}".rstrip(" -"))
            body.append("")

    if short:
        body.append("Received, but not in the form requested")
        body.append("")
        for index, line in enumerate(short, start=1):
            body.append(f"{index}. {line.what}")
            if line.where:
                body.append(f"   - Received as: {line.where}")
            if line.columns:
                shown = ", ".join(line.columns[:12])
                more = len(line.columns) - 12
                if more > 0:
                    shown += f", and {more} further column(s)"
                body.append(f"   - Columns not present in what was returned: {shown}")
            if line.already_said:
                body.append(f"   - {_ACKNOWLEDGED.get(line.already_said, '')}".rstrip(" -"))
            body.append("")

    if misfiled:
        body.append("Received, but not the document requested")
        body.append("")
        for index, line in enumerate(misfiled, start=1):
            body.append(f"{index}. {line.what}")
            if line.arrived:
                received = f"   - We received: {line.arrived}"
                if line.reads_as:
                    received += f", which reads as {line.reads_as}"
                body.append(received)
            if line.already_said:
                body.append(f"   - {_ACKNOWLEDGED.get(line.already_said, '')}".rstrip(" -"))
            body.append("")

    return body


def compose_completeness_follow_up(
    case: CaseHeader,
    lines: list[ChaseLine],
    *,
    due_at: date | None = None,
    round_number: int | None = None,
    auditor_note: str = "",
) -> Draft:
    """A follow-up asking only for what the record shows is still outstanding.

    Composed from the completeness comparison rather than from a request the
    auditor has built by hand, which is what makes it worth having: the screen
    already knows which three of eleven items have not arrived and which
    schedule came back two columns short, and retyping that into a letter is
    where a chase for something already received comes from.

    Every sentence is still built from the case record. The two sections are
    what the comparison measured; the acknowledgement lines are what the
    taxpayer themselves told us, in our words rather than theirs. Nothing here
    asserts a figure, a period or a regulation, because a completeness letter
    has no business asserting any of them.
    """
    period = _period_phrase(case)
    missing = [line for line in lines if line.reason is ChaseReason.NOT_RECEIVED]
    short = [line for line in lines if line.reason is ChaseReason.RETURNED_SHORT]

    subject = f"Outstanding information - VAT audit {period}"

    opening = (
        f"Further to our previous correspondence in relation to the VAT audit for the period "
        f"{period}, and having reviewed what has been received to date, the following items "
        "remain outstanding."
    )

    body = _chase_sections(lines)

    deadline = (
        f"Please provide the outstanding items by {due_at.isoformat()}."
        if due_at
        else "Please provide the outstanding items in due course."
    )

    blocks = [
        Block("salutation", BlockKind.ASSERTION, f"Dear {case.taxpayer_name},"),
        Block("opening", BlockKind.FRAME, opening),
        # The list itself is what the comparison found. An item rephrased is a
        # different item, and a taxpayer producing the wrong thing because the
        # letter was improved is the failure to avoid.
        Block("items", BlockKind.ASSERTION, "\n".join(body).rstrip()),
    ]
    if auditor_note:
        blocks.append(Block("auditor_note", BlockKind.ASSERTION, auditor_note))
    blocks.extend(
        [
            Block("deadline", BlockKind.ASSERTION, deadline),
            Block(
                "closing",
                BlockKind.FRAME,
                "Should any of the outstanding information be unavailable, please provide the "
                "relevant explanation or supporting clarification.",
            ),
            Block("signature", BlockKind.ASSERTION, _signature(case)),
        ]
    )

    return Draft(
        subject=subject,
        body=_render(blocks),
        blocks=tuple(blocks),
        provenance={
            "composed_from": "completeness_comparison",
            "not_received": len(missing),
            "returned_short": len(short),
            "round_number": round_number,
            "due_at": due_at.isoformat() if due_at else None,
            "generator": "deterministic_template",
        },
    )


def _salutation(case: CaseHeader, audience: Audience) -> str:
    """Who the letter opens to.

    The taxpayer's own name where it goes to the company. An executive letter
    goes to a person whose name this platform does not hold - it holds a company
    and an audit - so it addresses the office rather than inventing a name, and
    the auditor puts theirs in when they send it.
    """
    if audience is Audience.TAXPAYER:
        return f"Dear {case.taxpayer_name},"
    return f"To {AUDIENCE_LABELS[audience]}, {case.taxpayer_name},"


def compose_reminder(
    case: CaseHeader,
    lines: list[ChaseLine],
    *,
    number: int,
    name: str = "",
    tone: Tone = Tone.GENTLE,
    audience: Audience = Audience.TAXPAYER,
    request_number: str = "",
    request_sent_on: date | None = None,
    previous_reminders: Sequence[tuple[int, date]] = (),
    due_at: date | None = None,
    provisions: Sequence[RetrievedProvision] = (),
    auditor_note: str = "",
) -> Draft:
    """A reminder against the service standard, chasing only what is still out.

    The same three groups as the completeness follow-up, from the same builder,
    because what is outstanding is the one thing a reminder must not get wrong.
    A chase for a document that already arrived is the most damaging letter in
    this process, and the list here is computed at the moment of drafting.

    Two things separate this from a plain follow-up. It knows which rung of the
    ladder it is answering, so the letter can say that the earlier letters went
    out on given dates and went unanswered - facts the taxpayer can check and
    dispute. And from the escalation rungs it carries the taxpayer's obligation
    to cooperate, quoted from what the retrieval returned.

    The tone decides how it reads, not the number. A gentle reminder assumes the
    first letter reached the wrong mailbox; an escalation says what happens if
    nothing arrives; an executive letter is addressed to somebody who was not
    party to the correspondence and has to be told what it concerns before being
    told it is late. Keyed on the tone rather than on the rung because the ladder
    is configuration - a department that drops a rung would otherwise silently
    change which letter gets the provisions.

    Four rules the wording keeps:

    * **Nothing implies the day counts came from the Regulations.** The letter
      names dates, never intervals, because "you have had twenty days" next to a
      quoted provision reads as a statutory deadline and there is not one.
    * **The consequence is what the Regulations allow, not a threat.** The audit
      may be concluded on the information available. No penalty is mentioned at
      any rung, because whether one arises is not settled by silence and is not
      this letter's to assert - not even in the letter to the chief executive,
      where the temptation is greatest.
    * **A provision that was not retrieved does not appear.** Passing none
      leaves the letter with no such paragraph at all, rather than a heading
      over an apology.
    * **An executive letter says what it is about before it says it is late.**
      The recipient has not seen the request, the reminders, or the items. A
      letter that opens by escalating at somebody who does not know what it
      concerns is one the department has to explain afterwards.
    """
    if number < 1:
        raise ValueError(f"A rung is numbered from one; got {number}.")

    period = _period_phrase(case)
    name = name or f"Reminder {number}"
    subject = f"{name} - outstanding information, VAT audit {period}"

    reference = f"our information request {request_number}" if request_number else "our information request"
    if request_sent_on:
        reference += f" of {request_sent_on.isoformat()}"
    earlier = [f"our reminder of {sent.isoformat()}" for _, sent in sorted(previous_reminders)]
    opening = f"We refer to {reference}"
    if earlier:
        opening += " and to " + ", and to ".join(earlier)
    opening += (
        f", in relation to the VAT audit of {case.taxpayer_name} for the period {period}. "
        "The following items remain outstanding."
    )

    blocks = [
        Block("salutation", BlockKind.ASSERTION, _salutation(case, audience)),
    ]

    # The context paragraph an executive letter opens with, and the ordinary
    # letters do not need. Its reader has not seen the request, the reminders or
    # the items, and escalating at somebody who does not yet know what the
    # letter concerns is how a department ends up explaining itself afterwards.
    if tone is Tone.EXECUTIVE:
        blocks.append(
            Block(
                "context",
                BlockKind.ASSERTION,
                f"This letter concerns a VAT audit of {case.taxpayer_name} for the period "
                f"{period}. Information requested for that audit has not been provided, and "
                "earlier correspondence to the company has not resolved it. It is addressed to "
                "you because of your position in the company, not because of anything you are "
                "personally said to have done.",
            )
        )

    blocks += [
        # An assertion, not framing: it states which letters went out and when,
        # and the taxpayer is entitled to check those dates against their own
        # record. A generator free to rephrase it is free to get them wrong.
        Block("opening", BlockKind.ASSERTION, opening),
        Block("items", BlockKind.ASSERTION, "\n".join(_chase_sections(lines)).rstrip()),
        Block(
            "trace",
            BlockKind.FRAME,
            "If any of the above has already been sent, please tell us when and how it was "
            "sent and we will trace it at our end.",
        ),
    ]

    if provisions:
        quoted = ["Obligation to cooperate", ""]
        for provision in provisions:
            quoted.append(f"{provision.reference} - {provision.text}".strip(" -"))
            quoted.append("")
        blocks.append(Block("provisions", BlockKind.ASSERTION, "\n".join(quoted).rstrip()))

    if auditor_note:
        blocks.append(Block("auditor_note", BlockKind.ASSERTION, auditor_note))

    blocks.append(
        Block(
            "deadline",
            BlockKind.ASSERTION,
            f"Please provide the outstanding items by {due_at.isoformat()}."
            if due_at
            else "Please provide the outstanding items without further delay.",
        )
    )

    # Said from the escalation rungs on, and not before. At the first gentle
    # reminder the likeliest cause is a letter that reached the wrong mailbox,
    # and answering an administrative slip with a consequence spends the
    # escalation that the later rungs need.
    if tone is not Tone.GENTLE:
        blocks.append(
            Block(
                "consequence",
                BlockKind.ASSERTION,
                "If no response is received, the audit may be concluded on the information available.",
            )
        )

    blocks.extend(
        [
            Block(
                "closing",
                BlockKind.FRAME,
                "Should any of the outstanding information be unavailable, please provide the "
                "relevant explanation or supporting clarification.",
            ),
            Block("signature", BlockKind.ASSERTION, _signature(case)),
        ]
    )

    return Draft(
        subject=subject,
        body=_render(blocks),
        blocks=tuple(blocks),
        provenance={
            "composed_from": "response_standard",
            "reminder_number": number,
            "rung_name": name,
            "tone": tone.value,
            "audience": audience.value,
            "request_number": request_number,
            "request_sent_on": request_sent_on.isoformat() if request_sent_on else None,
            "previous_reminders": [sent.isoformat() for _, sent in sorted(previous_reminders)],
            "outstanding": len(lines),
            "due_at": due_at.isoformat() if due_at else None,
            # Which provisions were quoted, by the id the corpus minted. Empty
            # is a real value: it says the retrieval found nothing, which is
            # different from nobody having asked.
            "citations": [p.citation_id for p in provisions if p.citation_id],
            "generator": "deterministic_template",
        },
    )


@dataclass(slots=True)
class NoticeRequest:
    """One request the notice rests on, as the record stands."""

    request_number: str
    sent_on: date | None
    items_asked: int
    items_outstanding: int
    #: What went out chasing it: the rung's name, and the date it was sent.
    #: Named rather than counted, because "five reminders" and "two reminders,
    #: an escalation and two letters to officers of the company" are the same
    #: number and not the same record.
    letters: list[tuple[str, date]] = field(default_factory=list)


@dataclass(slots=True)
class NoticeBasis:
    """That a decision on one unanswered request was recorded, and when.

    The date and nothing else. What the auditor decided - the treatment, the
    penalty position, the limb - is the internal vocabulary of the
    determination screen, and a published document is the last place it
    belongs. What publication rests on is that a person took a position on the
    silence on a stated day, which is what this says.
    """

    request_number: str
    decided_on: date | None
    decided_by: str = ""


def compose_public_notice(
    case: CaseHeader,
    *,
    allegation: str,
    requests: Sequence[NoticeRequest] = (),
    basis: Sequence[NoticeBasis] = (),
) -> Draft:
    """A notice about the taxpayer, assembled for somebody else to publish.

    Every other letter in this module is addressed to a reader who is party to
    the audit. This one is not addressed to anybody: it is a statement about a
    taxpayer, meant to appear where the public can read it, and that changes
    two things.

    **Every block is an ASSERTION, and there are no FRAME blocks at all.** The
    split that licenses a model to write the framing of a reminder works there
    because a reminder has framing that is not a claim - "if any of the above
    has already been sent, please tell us when and we will trace it" is
    courtesy. A notice published about a named taxpayer has no courtesy in it.
    Every sentence is an assertion about a person, in public, so there is
    nothing for a generator to operate on that would not be a claim. And the
    fallback is silent by design: a model failure lands on the template and
    only provenance records it, which is right for a chase and indefensible
    where the wording of a published allegation would depend on whether a model
    happened to answer.

    **The characterisation is the auditor's, and is required.** What the
    taxpayer is said to have failed to do is not seeded, not suggested and not
    derived from the record: the record shows letters that went out and items
    that did not arrive, and whether that amounts to something worth publishing
    is a judgement with consequences for a named company. The platform
    assembles what it can prove and holds the pen out.

    What is assembled is therefore everything except the accusation: which
    audit this is, what was asked for and when, what is still outstanding,
    which letters went out and to whom, and that a decision on the silence was
    recorded. Each of those is a line somebody can check.

    No penalty is stated, at any point, for the same reason no rung of the
    ladder states one: whether a penalty arises is not settled by silence, the
    amount follows a classification this platform does not hold, and a figure
    in a published document is a figure that gets quoted.
    """
    if not allegation.strip():
        raise ValueError("A public notice states what the taxpayer is said to have failed to do.")

    period = _period_phrase(case)
    subject = f"Notice concerning {case.taxpayer_name} - VAT audit {period}"

    blocks = [
        Block("heading", BlockKind.ASSERTION, f"NOTICE CONCERNING {case.taxpayer_name.upper()}"),
        Block(
            "audit",
            BlockKind.ASSERTION,
            f"This notice concerns a VAT audit of {case.taxpayer_name} for the period {period}, "
            f"under audit case {case.case_number}.",
        ),
        # The auditor's words, reproduced and not touched. It leads, because a
        # notice that opens with a schedule of dates and reaches what it is
        # about in the fifth paragraph is one nobody reads to the end.
        Block("statement", BlockKind.ASSERTION, allegation.strip()),
    ]

    if requests:
        lines = ["The record of what was requested:", ""]
        for item in requests:
            asked = f"{item.request_number}"
            if item.sent_on:
                asked += f", issued {item.sent_on.isoformat()}"
            asked += (
                f": {item.items_outstanding} of {item.items_asked} item(s) remain outstanding."
                if item.items_asked
                else ": no itemised list was recorded against it."
            )
            lines.append(asked)
            for name, sent in sorted(item.letters, key=lambda pair: pair[1]):
                lines.append(f"    {name}, sent {sent.isoformat()}")
            lines.append("")
        blocks.append(Block("requests", BlockKind.ASSERTION, "\n".join(lines).rstrip()))

    if basis:
        lines = ["A decision on the absence of a response was recorded:", ""]
        for item in basis:
            recorded = item.decided_on.isoformat() if item.decided_on else "on a date not recorded"
            line = f"    {item.request_number}: {recorded}"
            if item.decided_by:
                line += f", by {item.decided_by}"
            lines.append(line)
        blocks.append(Block("basis", BlockKind.ASSERTION, "\n".join(lines).rstrip()))

    blocks.append(
        Block(
            "authority",
            BlockKind.ASSERTION,
            "Zakat, Tax and Customs Authority\nVAT Audit",
        )
    )

    return Draft(
        subject=subject,
        body=_render(blocks),
        blocks=tuple(blocks),
        provenance={
            "composed_from": "public_notice",
            "requests": [item.request_number for item in requests],
            "letters_sent": sum(len(item.letters) for item in requests),
            "determinations": [item.request_number for item in basis],
            # Said explicitly rather than left to be inferred from the absence
            # of a generation record. A reader asking who wrote a published
            # allegation gets an answer on the row rather than from a silence.
            "characterisation": "auditor",
            "generator": "deterministic_template",
        },
    )


def compose_findings_communication(
    case: CaseHeader,
    findings: list[FindingLine],
    *,
    outcome_version: int | None = None,
    due_at: date | None = None,
    auditor_note: str = "",
) -> Draft:
    """A findings letter built only from confirmed findings.

    Anything the auditor did not confirm - an open flag, a resolved issue, an
    unquantifiable difference - has no place here and is not written.
    """
    period = _period_phrase(case)
    subject = f"VAT audit findings - {period}"

    blocks = [
        Block("salutation", BlockKind.ASSERTION, f"Dear {case.taxpayer_name},"),
        Block(
            "opening",
            BlockKind.FRAME,
            f"Following the review conducted in relation to the VAT audit for the period {period}, "
            "please find below the matters identified through the audit review.",
        ),
    ]

    if not findings:
        blocks.append(
            Block(
                "no_findings",
                BlockKind.ASSERTION,
                "The review did not identify any matters requiring adjustment for the period.",
            )
        )

    # One block per finding, whole. A finding is what the auditor confirmed, in
    # the words they confirmed it in; rewording an allegation is the single
    # thing a generator must never be able to do here.
    for index, finding in enumerate(findings, start=1):
        part = [f"Finding {index} - {finding.title}", "", "Observation:", finding.statement]
        amount, impact = _money(finding.amount), _money(finding.vat_impact)
        if amount or impact:
            part.extend(["", "Amount / VAT impact:"])
            if amount:
                part.append(f"Amount concerned: {amount}")
            if impact:
                part.append(f"VAT impact: {impact}")
        if finding.regulatory_reference:
            part.extend(["", "Relevant VAT requirement:", finding.regulatory_reference])
        if finding.action_required:
            part.extend(["", "Action required:", finding.action_required])
        blocks.append(Block(f"finding_{index}", BlockKind.ASSERTION, "\n".join(part)))

    if auditor_note:
        blocks.append(Block("auditor_note", BlockKind.ASSERTION, auditor_note))

    blocks.append(
        Block(
            "deadline",
            BlockKind.ASSERTION,
            f"Please provide your response to the matters set out above by {due_at.isoformat()}."
            if due_at
            else (
                "Please provide your response to the matters set out above, together with any "
                "supporting documentation you wish to be considered."
            ),
        )
    )
    blocks.append(Block("signature", BlockKind.ASSERTION, _signature(case)))

    quantified = [f for f in findings if f.vat_impact is not None]
    total = sum((f.vat_impact or Decimal("0")) for f in quantified)

    return Draft(
        subject=subject,
        body=_render(blocks),
        blocks=tuple(blocks),
        provenance={
            "composed_from": "confirmed_findings",
            "finding_count": len(findings),
            "quantified_count": len(quantified),
            # Stated only where every included finding could be quantified, so
            # the letter never implies a total it cannot support.
            "total_vat_impact": str(total) if quantified else None,
            "outcome_version": outcome_version,
            "generator": "deterministic_template",
        },
    )
