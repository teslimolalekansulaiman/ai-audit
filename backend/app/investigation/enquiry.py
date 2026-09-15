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

So this shows the model the figures and asks it for questions. Four properties
hold it to something an auditor can argue with.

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
from ..llm import LLMService
from ..rules.registry import RuleContext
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
        found.figures.append(Figure("trial balance, total debits", ledger.total_debits, "trial balance"))
        found.figures.append(Figure("trial balance, total credits", ledger.total_credits, "trial balance"))
        found.counts.append(Count("trial balance", len(ledger.accounts), "trial balance"))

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
        for box, label in (
            ("total_sales", "return, total sales"),
            ("total_purchases", "return, total purchases"),
            ("zero_rated_sales", "return, zero-rated sales"),
        ):
            stated = vat_return.amount(box)
            if stated is not None:
                found.figures.append(Figure(label, stated, "VAT return"))

    return found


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
