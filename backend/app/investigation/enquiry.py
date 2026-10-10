"""Questions the figures raise that nothing predefined asks.

Every other way a hypothesis opens needs somebody to have written the question
down first. A rule fired, so its author knew to look. A bridge left a residual,
so somebody had decided those two populations belong together. An article
demands something, so the corpus holds it. A description was worth reading, so a
reader went looking through the text.

None of those reaches the thing an auditor does in the first minute with a file
in front of them, which is to look at the totals and ask why one is so much
bigger than another. Purchases running forty per cent above sales breaks no
rule, reconciles to the riyal and states a perfectly correct amount of VAT. It
is still the first question worth asking, and the answer - stock was being built
up, or sales were not all declared - decides whether there is an audit here at
all.

So this shows the model the figures and asks it for questions. The figures are
the case's whole arithmetic, not one document's: the registers, the bank, the
declarations both ways, every box the return states, and the books broken down
by what each account is for. That last one is what lets a question reach past
the documents into the accounting - revenue that moved by more than the sales
register accounts for, a work-in-progress addition no purchase explains, an
output VAT control moving against the return - none of which is visible in a
trial balance's two grand totals, and none of which any predefined rule asks.

Four properties hold it to something an auditor can argue with.

**The figures are Python's and the question is the model's.** What it is shown
is counted from the parsed documents; what it returns is a sentence ending in a
question mark. Any number in its answer is discarded rather than trusted, and a
signal raised here carries no amount at all until a probe measures one - which
is the same split every other model-facing layer keeps, applied where the
temptation to do the arithmetic in prose is strongest.

**It asks; it does not conclude.** The question opens a hypothesis at PROPOSED
and nothing more. From there it meets the investigator, a probe that has to
actually execute, the challenger, and an auditor - the same gate as a signal
from a rule. A question that turns out to be nothing is a question that was
answered, and an auditor can dismiss it.

**It is capped, and the cap is the point.** A model asked for questions about a
page of figures will produce as many as it is allowed to. Three is enough to
carry the ones worth asking and few enough that the list stays readable beside
the signals that were measured.

**It never duplicates what something else already raised.** A question about a
difference a bridge already computed is that bridge's signal arriving twice
under a vaguer name, and the auditor has to work out they are the same thing.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from decimal import Decimal

from ..ai.agents import AnalyticalEnquiryAgent
from ..ai.parsing import parse_object
from ..domain.accounts import ROLES
from ..domain.vat_return import VAT_BOXES
from ..llm import LLMService
from ..rules.registry import LedgerAccountView, LedgerView, RuleContext
from .enums import DatasetKind, Severity, SignalOrigin
from .signals import Signal

#: How many questions one round may open this way. A model given a page of
#: figures will fill whatever room it is given; what an auditor can read beside
#: the measured signals is a handful.
MAX_QUESTIONS = 3

#: Characters of one question kept. Long enough for a real sentence, short
#: enough that nothing arrives as an essay.
_LIMIT = 300

#: Anything that looks like a figure in a returned question. Stripped rather
#: than trusted: the model was shown the totals and has no business restating
#: them, and a restated total is one an auditor might read as measured.
_NUMBERS = re.compile(r"\d[\d,]*(?:\.\d+)?")

ZERO = Decimal("0.00")

#: How a trial balance figure is signed when it is put in front of the model.
#: Debits positive, so a revenue balance arrives negative and a credit movement
#: reduces one. Said once here rather than in forty labels: one convention
#: repeated on every line is forty lines the question has to be found among.
_DEBIT_POSITIVE = (
    "Trial balance amounts are stated debits-positive: a credit balance arrives as a negative "
    "figure, so revenue, payables and the output VAT control normally sit below zero."
)


@dataclass(frozen=True, slots=True)
class Figure:
    """One counted thing about the case, and where it came from."""

    label: str
    value: Decimal
    source: str

    def line(self) -> str:
        return f"- {self.label}: {self.value:,.2f} ({self.source})"


@dataclass(frozen=True, slots=True)
class Count:
    label: str
    rows: int
    source: str

    def line(self) -> str:
        return f"- {self.label}: {self.rows} row(s) ({self.source})"


@dataclass(slots=True)
class Picture:
    """What the case looks like in figures, before anybody interprets it.

    Deliberately totals rather than rows. The question this layer exists to
    reach is about the shape of the file - one population against another - and
    a model handed thousands of lines answers about the lines.
    """

    figures: list[Figure] = field(default_factory=list)
    counts: list[Count] = field(default_factory=list)
    #: How the figures are to be read, and what they do not cover. Prose, and
    #: counted in Python like everything else here.
    #:
    #: It carries the half of working rule 2 that is easy to forget. A
    #: population shown without saying what it left out is a population a
    #: reader takes for the whole: nine unclassified accounts inside the
    #: trial balance totals but under none of its headings turn "revenue
    #: barely moved" into a statement about the file rather than about the
    #: taxpayer, and only a note saying so lets anyone tell which.
    notes: list[str] = field(default_factory=list)
    #: What has already been raised, so a question does not arrive twice.
    already_asked: tuple[str, ...] = ()

    @property
    def usable(self) -> bool:
        """Whether there is enough here for a relationship to exist at all.

        One document states figures; it does not relate them to anything. A
        question drawn from a single total would be about a number rather than
        about a relationship, and this layer has nothing to say about one
        number.
        """
        return len({figure.source for figure in self.figures}) >= 2

    def render(self) -> str:
        parts = ["The figures counted from this case:", *(f.line() for f in self.figures)]
        if self.counts:
            parts += ["", "How much is in each document:", *(c.line() for c in self.counts)]
        if self.notes:
            parts += [
                "",
                "How to read these figures, and what they do not cover:",
                *(f"- {note}" for note in self.notes),
            ]
        if self.already_asked:
            parts += [
                "",
                "Already raised by other means, so do not ask about these:",
                *(f"- {line}" for line in self.already_asked),
            ]
        return "\n".join(parts)


@dataclass(frozen=True, slots=True)
class Question:
    """One thing worth asking, and why."""

    key: str
    question: str
    why: str
    #: Which documents the model says would bear on it. Names only - nothing
    #: here fetches anything, and the investigator decides what to actually
    #: test.
    would_look_at: tuple[str, ...] = ()


@dataclass(slots=True)
class Enquiry:
    """What one pass produced, including the nothing."""

    questions: list[Question] = field(default_factory=list)
    #: Why no question was asked, where none was.
    declined: str = ""
    #: Returned by the model and refused here.
    discarded: int = 0


def picture(ctx: RuleContext, *, already_asked: tuple[str, ...] = ()) -> Picture:
    """The case in totals, counted from the documents the round parsed.

    Everything below is arithmetic over parsed rows. Nothing is read, inferred
    or described, which is what makes the figures safe to show a model that is
    going to be asked to reason about them.
    """
    found = Picture(already_asked=already_asked)

    for kind, name in (
        (DatasetKind.SALES_REGISTER, "sales register"),
        (DatasetKind.PURCHASE_REGISTER, "purchase register"),
        (DatasetKind.TAXPAYER_IMPORTS, "imports, taxpayer's own listing"),
        (DatasetKind.TAXPAYER_EXPORTS, "exports, taxpayer's own listing"),
        (DatasetKind.EXEMPT_PURCHASES, "exempt purchases, taxpayer's own listing"),
        (DatasetKind.REVERSE_CHARGE_PURCHASES, "reverse-charge purchases, taxpayer's own listing"),
    ):
        register = ctx.register(kind)
        if register is None:
            continue
        found.figures.append(Figure(f"{name}, value excluding VAT", register.total_amount, name))
        found.figures.append(Figure(f"{name}, VAT", register.total_vat, name))
        found.counts.append(Count(name, len(register.rows), name))

    bank = ctx.bank()
    if bank is not None:
        deposits = sum((line.deposit_amount or Decimal("0.00") for line in bank.lines), Decimal("0.00"))
        withdrawals = sum((line.withdrawal_amount or Decimal("0.00") for line in bank.lines), Decimal("0.00"))
        found.figures.append(Figure("money in, bank statement", deposits, "bank statement"))
        found.figures.append(Figure("money out, bank statement", withdrawals, "bank statement"))
        found.counts.append(Count("bank statement", len(bank.lines), "bank statement"))

    ledger = ctx.ledger()
    if ledger is not None:
        _books(ledger, found)

    for kind, name in (
        (DatasetKind.CUSTOMS_IMPORT, "import declarations"),
        (DatasetKind.CUSTOMS_EXPORT, "export declarations"),
    ):
        customs = ctx.customs(kind)
        if customs is None:
            continue
        found.figures.append(Figure(f"{name}, customs value", customs.total_value, name))
        if kind is DatasetKind.CUSTOMS_IMPORT:
            found.figures.append(Figure(f"{name}, VAT at the border", customs.total_vat, name))
        found.counts.append(Count(name, len(customs.lines), name))

    vat_return = ctx.vat_return()
    if vat_return is not None:
        # Every box the return states, named as the form names it, rather than
        # three picked by hand. Two reasons, and the second is the one that
        # matters. A hand-picked list is a list of the comparisons somebody
        # thought of in advance, and working rule 1 is that the class of gap
        # gets fixed rather than the instance. And one of the three was keyed
        # `zero_rated_sales`, which is the canonical *column* name and not a
        # box key at all - so that figure resolved to nothing on every case
        # ever run through here, silently, which is exactly what a list
        # maintained by hand beside a registry does.
        for box in VAT_BOXES:
            stated = vat_return.amount(box.key)
            if stated is not None:
                found.figures.append(Figure(f"return, box {box.code} {box.label}", stated, "VAT return"))
            tax = vat_return.vat(box.key) if box.has_vat else None
            if tax is not None:
                found.figures.append(
                    Figure(f"return, box {box.code} {box.label}, the VAT on it", tax, "VAT return")
                )

    return found


def _books(ledger: LedgerView, found: Picture) -> None:
    """The trial balance, by what each account is for rather than as two totals.

    Until this, the books reached the model as total debits, total credits and
    a row count - three figures which agree with each other on every trial
    balance that balances, and so raise nothing. Every question worth asking of
    a set of books is about a *part* of them: revenue that moved by more than
    the sales register can account for, work in progress that took an addition
    no purchase explains, an output VAT control that moved the wrong way
    against the return. None of those is visible in a grand total, and a model
    that cannot see something cannot ask about it.

    Two things keep this from overstating what is known.

    **Only roles an auditor confirmed.** :meth:`LedgerView.by_role` returns
    settled accounts and nothing else, so a heading here is the auditor's
    classification rather than a model's proposal. That gate is the whole
    reason the taxonomy exists, and reasoning about a role nobody signed would
    walk straight around it.

    **What is not under a heading is said, not dropped.** Confirmation is per
    account, and a real file is part-way through it for most of its life. The
    unconfirmed accounts stay inside the totals - the file's own control, which
    is a fact about the file - and a note names how many of them there are.
    Working rule 1: a classification kept as a fast path reports how much of
    the population it could not place, because an incompleteness that is
    visible is a limitation and a silent one is a false pass.
    """
    found.figures.append(Figure("trial balance, total debits", ledger.total_debits, "trial balance"))
    found.figures.append(Figure("trial balance, total credits", ledger.total_credits, "trial balance"))
    found.counts.append(Count("trial balance", len(ledger.accounts), "trial balance"))

    placed = False
    for spec in ROLES:
        accounts = ledger.by_role(spec.role)
        if not accounts:
            continue
        for tier, value in _tiers(accounts):
            placed = True
            found.figures.append(Figure(f"{spec.label.lower()} in the books, {tier}", value, "trial balance"))

    awaiting = ledger.awaiting_a_role
    if placed:
        found.notes.append(_DEBIT_POSITIVE)
    if awaiting and placed:
        subject = "account is" if len(awaiting) == 1 else "accounts are"
        found.notes.append(
            f"{len(awaiting)} of {len(ledger.accounts)} trial balance {subject} not classified yet. "
            "Those accounts are inside the trial balance totals but under none of the headings "
            "for a kind of account, so a heading may be missing part of its population."
        )
    elif awaiting:
        found.notes.append(
            f"No account on the trial balance has been classified yet ({len(ledger.accounts)} in "
            "all), so the books are stated only as their totals. Nothing here says what any one "
            "of those accounts is for."
        )


#: Each tier of a trial balance, in the order an auditor reads one: where the
#: accounts started, what was posted to them, where they ended.
#:
#: The two period columns are reported apart rather than netted, because their
#: difference is not the movement being asked about: a receivable billed a
#: million and collected a million moved by nothing, and a question about the
#: net would never be asked of it.
#:
#: The net line beneath them is for the files that state only that. It is the
#: same figure those two would have been netted into, which is exactly why it
#: is labelled as a net rather than shown as a movement: a file writing it has
#: already done the cancelling, and reading it as either side would be reading
#: an answer the taxpayer's system did not give. A file stating both columns
#: never carries it, so the line does not appear twice.
_TIERS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("opening balance", ("opening_debit", "opening_credit")),
    ("debits posted in the period", ("period_debit",)),
    ("credits posted in the period", ("period_credit",)),
    ("movement for the period, stated net of its two sides", ("period_net",)),
    ("closing balance", ("closing_debit", "closing_credit")),
)


def _tiers(accounts: list[LedgerAccountView]):
    """Each tier the file states for these accounts, skipping the empty ones.

    A tier no column in the file carries, and a tier that nets to nothing,
    raise the same question, which is none. Leaving them out is what keeps a
    file with twenty roles in it to a readable page rather than eighty lines
    of zeroes with six figures hidden among them.
    """
    for label, columns in _TIERS:
        value = _net(accounts, *columns) if len(columns) == 2 else _side(accounts, columns[0])
        if value:
            yield label, value


def _net(accounts: list[LedgerAccountView], debit: str, credit: str) -> Decimal | None:
    """One tier of these accounts, debits less credits. None where unstated."""
    stated = [
        account
        for account in accounts
        if getattr(account, debit) is not None or getattr(account, credit) is not None
    ]
    if not stated:
        return None
    return sum(((getattr(a, debit) or ZERO) - (getattr(a, credit) or ZERO) for a in stated), ZERO)


def _side(accounts: list[LedgerAccountView], column: str) -> Decimal | None:
    """One column of these accounts. None where the file does not carry it."""
    stated = [getattr(account, column) for account in accounts if getattr(account, column) is not None]
    if not stated:
        return None
    return sum(stated, ZERO)


def period_of(ctx: RuleContext) -> str:
    """The period the questions are asked about, taken from the case.

    Working rule 2: facts about the file come from the case, not from a
    document that may be absent. The period is also what separates an ordinary
    movement from one worth asking about - revenue doubling over a year and
    revenue doubling over a month are different questions - so a model told
    only "the period under audit" is being asked to judge a rate with the
    denominator withheld.
    """
    start, end = ctx.period_from, ctx.period_to
    if start and end:
        return f"{start.isoformat()} to {end.isoformat()}"
    if end:
        return f"the period ending {end.isoformat()}"
    if start:
        return f"the period from {start.isoformat()}"
    return ""


async def ask(llm: LLMService, *, case_ref: str, found: Picture, period: str = "") -> Enquiry:
    """Puts the figures to the model and keeps the questions that survive.

    Refuses to run on a picture with only one document in it, and says so. The
    honest reason is in :meth:`Picture.usable`: there is no relationship to ask
    about, and a model asked anyway will invent one out of a single total.
    """
    if not found.usable:
        return Enquiry(
            declined=(
                "Only one document states figures on this case, so there is no relationship "
                "between two of them to ask about."
            )
        )

    raw = await AnalyticalEnquiryAgent(llm).run(
        case_id=case_ref,
        figures=found.render(),
        period=period or "the period under audit",
        limit=str(MAX_QUESTIONS),
    )
    return accept(raw, already_asked=found.already_asked)


def accept(raw: str, *, already_asked: tuple[str, ...] = ()) -> Enquiry:
    """Everything the model returned that survives, and a count of what did not.

    Separate from :func:`ask` so the guards can be tested against a reply
    without a model, which is the only way to test that an invented figure is
    actually stripped rather than merely discouraged in a prompt.
    """
    enquiry = Enquiry()
    # Read the way every other stage reads a reply: a model that wraps its JSON
    # in a fence or a sentence has still answered, and refusing it here threw
    # away a round's only questions on a formatting habit.
    parsed = parse_object(raw) if isinstance(raw, str) else None
    if parsed is None:
        try:
            parsed = json.loads(raw)
        except (TypeError, ValueError):
            enquiry.declined = "The reply could not be read as the shape this asks for."
            return enquiry

    entries = parsed.get("questions") if isinstance(parsed, dict) else parsed
    if not isinstance(entries, list):
        enquiry.declined = "The reply carried no questions."
        return enquiry

    seen: set[str] = set()
    asked = {_slug(line) for line in already_asked}
    for entry in entries:
        if not isinstance(entry, dict):
            enquiry.discarded += 1
            continue
        text = _clean(entry.get("question"))
        if not text:
            enquiry.discarded += 1
            continue
        key = _key(text)
        if key in seen or _slug(text) in asked:
            enquiry.discarded += 1
            continue
        seen.add(key)
        enquiry.questions.append(
            Question(
                key=key,
                question=text,
                why=_clean(entry.get("why")),
                would_look_at=tuple(_strings(entry.get("would_look_at"))[:4]),
            )
        )
        if len(enquiry.questions) == MAX_QUESTIONS:
            break

    if not enquiry.questions and not enquiry.declined:
        enquiry.declined = "Nothing in the figures raised a question worth opening."
    return enquiry


def to_signals(enquiry: Enquiry) -> list[Signal]:
    """One signal per question, carrying no amount.

    The absent amount is the design. Every other signal states one because
    something measured it; this one has measured nothing, and putting a figure
    here - even one lifted from the picture the model was shown - would let a
    question be ranked and reported as though it had been tested. The amount
    arrives when a probe produces it.
    """
    return [
        Signal(
            origin=SignalOrigin.ANALYTICAL_ENQUIRY,
            key=question.key,
            statement=question.question,
            severity=Severity.MEDIUM,
            amount=None,
            detail={
                "why": question.why,
                "would_look_at": ", ".join(question.would_look_at),
                "raised_by": "the figures, with no rule or bridge behind it",
            },
        )
        for question in enquiry.questions
    ]


def _clean(value: object) -> str:
    """One field of a reply, with any figure in it removed.

    A model shown totals will restate them, and a restated total on a screen
    beside measured signals reads as measured. Stripping is blunt and it is the
    right kind of blunt: nothing downstream needs a number from here, so
    removing every one costs nothing and closes the hole completely.
    """
    text = " ".join(str(value or "").split())[:_LIMIT]
    return _NUMBERS.sub("a stated amount", text).strip()


def _strings(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    return [" ".join(str(item).split())[:80] for item in value if str(item).strip()]


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def _key(text: str) -> str:
    """A key that is the same next round for the same question.

    Derived from the words rather than from a counter, so round two's phrasing
    of the same enquiry lands on round one's hypothesis and keeps everything
    established about it, instead of presenting one question as two.
    """
    digest = hashlib.sha256(_slug(text).encode()).hexdigest()[:10]
    return f"enquiry-{digest}"
