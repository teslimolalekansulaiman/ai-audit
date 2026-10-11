"""What a question is put to: which rows, and what money rides on each.

Five checks on this platform reach their answer by reading descriptions, and
they differ in two things only - the question, and the rows. Rule 15 asks about
restricted expenditure and reads the purchase register; rule 16 asks whether
what was bought matches what is sold and reads the same register; rules 24 and
26 ask both of those about imported purchases and read the customs
declarations; rule 22 asks what a deposit is and reads a bank statement.

Everything else is identical - distinct wordings, one reading per wording, the
confirm gate, the four outcomes, asking again for whatever came back empty. So
the rows are a parameter rather than a fifth copy of the pipeline. A copy is
not a neutral cost here: the defect that started all of this was a judgement
living in one place it should not have been, and four more pipelines are four
more places for the next one to hide.

**A population knows nothing about the question.** It says where its rows are
and what each one is worth, and the same rows can be put to two questions -
which is exactly what rules 24 and 26 do, since each states both an Article 50
consequence and an Article 49 one.
"""

from __future__ import annotations

import uuid
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..domain.money import ZERO, quantise
from ..rules.import_regime import ImportRegime, import_regime
from .enums import DatasetKind, ReadingSource
from .models import CustomsDeclarationLine, Dataset, LedgerAccount, RegisterRow


@dataclass(frozen=True, slots=True)
class Money:
    """What a wording's rows come to, and the tax riding on them.

    Two figures because an auditor argues in both: the value says how much of
    the population a wording is, and the tax says what it costs. Either may be
    absent - a customs declaration states a value and, where the border
    collected nothing, no tax at all - and absent is carried as zero rather
    than as a guess, with the count of rows beside it so a zero that means
    "nothing stated" can be told from one that means "nil".
    """

    amount: Decimal = ZERO
    tax: Decimal = ZERO


@dataclass(frozen=True, slots=True)
class Population:
    """One set of rows a question can be put to."""

    key: str
    #: What the rows are, for a screen and for the reason line on an empty run.
    label: str
    #: What to say when the case holds none of them.
    absent: str
    #: The dataset these rows live in.
    dataset: DatasetKind
    #: The table, and how to read one row's money.
    model: type
    money: Callable[[Sequence[object]], Money]
    #: Which of the dataset's rows belong to this population. Every row, for
    #: most of them; the import regimes are the exception and say why.
    belongs: Callable[[object], bool] | None = None
    #: What to say when the case holds the document and the test above took
    #: none of its rows. ``absent`` is the wrong sentence there - the document
    #: is attached - and it was the one a case holding ten import declarations
    #: was shown, because a missing file was the only reason the cards knew for
    #: an empty population. Said from the rows, by counting what each states.
    none_belong: Callable[[Sequence[object]], str] | None = None
    #: Whether the rows state the tax riding on them. A declaration stating no
    #: VAT figure carries none, and the zero its money sums to is a figure the
    #: file never gave - so a screen showing this population leads with the
    #: value and says the tax is not stated, rather than printing a nil.
    states_tax: bool = True
    #: Which table a grouped row of this population lives in. Carried because
    #: a row id alone is ambiguous across tables, and an exclusion recorded
    #: against the wrong one would silently take somebody else's row out of a
    #: different question's group.
    source_kind: ReadingSource = ReadingSource.REGISTER_ROW


def _register_money(rows: Sequence[object]) -> Money:
    """A register line states its net and the VAT charged on it."""
    return Money(
        amount=quantise(sum((getattr(r, "amount_excl_vat", None) or ZERO for r in rows), ZERO)),
        tax=quantise(sum((getattr(r, "vat_charged", None) or ZERO for r in rows), ZERO)),
    )


def _customs_money(rows: Sequence[object]) -> Money:
    """A declaration states the value customs assessed, and the VAT collected.

    Duty is not added into either. The border assesses it on top of the value
    and whether the taxpayer put the bare value or the assessed base in the
    return's box is a property of how they complete the form - deciding that
    for them would be inventing an accounting convention.
    """
    return Money(
        amount=quantise(sum((getattr(r, "customs_value", None) or ZERO for r in rows), ZERO)),
        tax=quantise(sum((getattr(r, "import_vat", None) or ZERO for r in rows), ZERO)),
    )


def _account_money(rows: Sequence[object]) -> Money:
    """What a group of accounts moved by, and no tax at all.

    Magnitudes rather than a signed sum, because accounts engaging one question
    need not stand on the same side: an expense debited and a revenue credited
    both hold money, and adding them would net one against the other and report
    a population smaller than either.

    The tax is zero and means nothing was measured, not that nothing was found.
    A trial balance carries no VAT column - the tax on what an account holds
    lives in the control accounts and in the invoices behind it - so a figure
    here would be invented. The row count beside it is what says which of the
    two a zero is.
    """
    return Money(
        amount=quantise(sum((abs(getattr(r, "period_movement", None) or ZERO) for r in rows), ZERO)),
        tax=ZERO,
    )


# ------------------------------------------------------- the import regimes
#
# Which regime a declaration is under is read from whether the border collected
# tax on it: a figure the file states, not a judgement about what the goods
# were. A line stating nothing at all is in neither - the file has not said -
# and it belongs to no population rather than being folded into the larger one,
# because a blank silently read as a nil would move value into the deferred
# regime and put it under a rule the taxpayer never engaged.
#
# The same test the reconciliation bridge applies, imported rather than
# restated: restated, the two disagreed the moment one of them learned that
# nothing collected is a deferral only where something was due, and rule 26
# was asked about goods the box-9 comparison never counted.
def _vat_was_collected(line: object) -> bool:
    return import_regime(line) is ImportRegime.PAID


def _vat_was_deferred(line: object) -> bool:
    return import_regime(line) is ImportRegime.DEFERRED


def _vat_unstated(line: object) -> bool:
    return import_regime(line) is ImportRegime.UNSTATED


#: What a line under each regime states, singular and plural, for a sentence
#: that counts them: what the border did first, then what the file leaves out.
_REGIME_SAYS: tuple[tuple[ImportRegime, str, str], ...] = (
    (ImportRegime.PAID, "had VAT collected at the border", "had VAT collected at the border"),
    (ImportRegime.DEFERRED, "was cleared with the tax deferred", "were cleared with the tax deferred"),
    (ImportRegime.NOTHING_DUE, "states that no tax was due", "state that no tax was due"),
    (ImportRegime.UNSTATED, "states no VAT figure at all", "state no VAT figure at all"),
    (
        ImportRegime.OTHER,
        "carries a negative VAT figure, a reversal or a correction",
        "carry a negative VAT figure, reversals or corrections",
    ),
)


def _stated(rows: Sequence[object]) -> str:
    """What the lines state about their VAT, counted, as one clause."""
    counts = Counter(import_regime(row) for row in rows)
    parts = [
        f"{counts[regime]} {one if counts[regime] == 1 else many}"
        for regime, one, many in _REGIME_SAYS
        if counts[regime]
    ]
    return parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} and {parts[-1]}"


def _none_under(clause: str) -> Callable[[Sequence[object]], str]:
    """Why a regime's card holds nothing on a case whose declarations are attached.

    The count of what the lines do state, because that is what the auditor can
    act on: ten lines stating no VAT figure is a file to ask about, and ten paid
    at the border is the other card. A line stating nothing is not left hanging
    either - the card that asks about those is named.
    """

    def said(rows: Sequence[object]) -> str:
        if not rows:
            return "Import declarations are attached to this case, and they hold no lines."
        sentence = (
            f"The import declarations attached hold {len(rows)} line(s), and {clause}: {_stated(rows)}."
        )
        if any(_vat_unstated(row) for row in rows):
            sentence += (
                " A line stating no VAT figure is under neither regime, and those are asked the "
                "same questions on the card for imports whose VAT the file does not state."
            )
        return sentence

    return said


def _every_one_stated(rows: Sequence[object]) -> str:
    """Why the card for unstated VAT holds nothing on a case whose declarations are attached."""
    if not rows:
        return "Import declarations are attached to this case, and they hold no lines."
    return (
        f"The import declarations attached hold {len(rows)} line(s), and every one states a VAT "
        f"figure: {_stated(rows)}."
    )


PURCHASES = Population(
    key="PURCHASES",
    label="Purchase register descriptions",
    absent="No purchase register is attached to this case.",
    dataset=DatasetKind.PURCHASE_REGISTER,
    model=RegisterRow,
    money=_register_money,
)

#: Read for what the taxpayer actually sells, not for a verdict of its own.
#: Rule 16 compares purchases against supplies, and the supplies have to come
#: from somewhere; this is that somewhere.
SALES = Population(
    key="SALES",
    label="Sales register descriptions",
    absent="No sales register is attached to this case.",
    dataset=DatasetKind.SALES_REGISTER,
    model=RegisterRow,
    money=_register_money,
)

IMPORTS_VAT_PAID = Population(
    key="IMPORTS_VAT_PAID",
    label="Import declarations on which the border collected tax",
    absent="No import declarations are attached to this case.",
    dataset=DatasetKind.CUSTOMS_IMPORT,
    model=CustomsDeclarationLine,
    money=_customs_money,
    belongs=_vat_was_collected,
    none_belong=_none_under("the border collected tax on none of them"),
)

IMPORTS_VAT_DEFERRED = Population(
    key="IMPORTS_VAT_DEFERRED",
    label="Import declarations cleared with the tax deferred to the return",
    absent="No import declarations are attached to this case.",
    dataset=DatasetKind.CUSTOMS_IMPORT,
    model=CustomsDeclarationLine,
    money=_customs_money,
    belongs=_vat_was_deferred,
    none_belong=_none_under("none was cleared with the tax deferred"),
)

#: The declarations neither regime can take, because the file states no VAT
#: figure on them - an extract carrying the value and the description and no
#: tax column, which is a common shape for one.
#:
#: Put to the same questions rather than to none. All three are read from the
#: description - whether Article 50 reaches the goods, whether they fit what the
#: taxpayer sells, and what kind of goods they are - and none of them turns on
#: how the border dealt with the tax. Leaving them out asked nothing of
#: declarations the checks downstream go on to read - the Article 50 finding and
#: the fixed-asset comparison take every declaration - so those checks waited on
#: readings no card would ever request. They are kept apart from both regimes
#: rather than folded into either, for the reason the regimes are: a blank read
#: as a nil would put them under a rule the file never said applies.
IMPORTS_VAT_UNSTATED = Population(
    key="IMPORTS_VAT_UNSTATED",
    label="Import declarations that state no VAT figure",
    absent="No import declarations are attached to this case.",
    dataset=DatasetKind.CUSTOMS_IMPORT,
    model=CustomsDeclarationLine,
    money=_customs_money,
    belongs=_vat_unstated,
    none_belong=_every_one_stated,
    states_tax=False,
)


#: The chart of accounts, read for what the account names say rather than for
#: what the figures do.
#:
#: The books answer a question the registers cannot. A purchase register lists
#: what was bought; a trial balance names the places the money landed, and some
#: of those names are the answer on their own - an account called "gifts to
#: customers" or "عينات مجانية" is a statement about the nature of what is in
#: it. So the same question already put to the registers is put here, rather
#: than a second card being built beside it: the question is what the money was
#: for, and only the rows change.
#:
#: Every account, not a filtered set. Which of them engage a provision is the
#: reading's answer and not this population's: a filter here would be a keyword
#: list deciding the question before anybody was asked it, which is the defect
#: the readings exist to replace.
LEDGER_ACCOUNTS = Population(
    key="LEDGER_ACCOUNTS",
    label="Trial balance account names",
    absent="No trial balance is attached to this case.",
    dataset=DatasetKind.TRIAL_BALANCE,
    model=LedgerAccount,
    money=_account_money,
    source_kind=ReadingSource.LEDGER_ACCOUNT,
)


async def _held(session: AsyncSession, case_id: uuid.UUID, population: Population) -> list[object] | None:
    """Every row of every current dataset of this kind, before any test is applied.

    None where the case holds no such dataset, which is a different answer from
    a dataset with no rows - and both are different again from rows that the
    population's test took none of. Three reasons for one empty population, and
    a card that can tell them apart only if this does.
    """
    datasets = (
        (
            await session.execute(
                select(Dataset.id).where(
                    Dataset.case_id == case_id,
                    Dataset.kind == population.dataset,
                    Dataset.is_current.is_(True),
                )
            )
        )
        .scalars()
        .all()
    )
    if not datasets:
        return None
    model = population.model
    return list(
        (
            await session.execute(
                select(model)
                .where(model.dataset_id.in_(list(datasets)))
                .order_by(model.dataset_id, model.row_number)
            )
        )
        .scalars()
        .all()
    )


async def rows_of(session: AsyncSession, case_id: uuid.UUID, population: Population) -> list[object]:
    """Every row of every current dataset of this kind that the case holds.

    Filtered in Python rather than in SQL where the population has a test,
    because the test is about what the file states and reads the same way the
    bridge's does - one rule for which declarations are under which regime,
    written once.
    """
    rows = await _held(session, case_id, population)
    if rows is None:
        return []
    if population.belongs is None:
        return rows
    return [row for row in rows if population.belongs(row)]


async def why_empty(session: AsyncSession, case_id: uuid.UUID, population: Population) -> str:
    """Why this population holds nothing on this case, in words an auditor can act on.

    Empty where it holds something. Otherwise the population's own sentence for
    a missing document, unless the document is attached - then what its rows
    state instead, counted. "No import declarations are attached" over a case
    holding ten of them sent an auditor looking for a file that was already
    there, when what was missing was the VAT column on it.
    """
    rows = await _held(session, case_id, population)
    if rows is None:
        return population.absent
    held = rows if population.belongs is None else [row for row in rows if population.belongs(row)]
    if held:
        return ""
    if population.none_belong is None:
        return population.absent
    return population.none_belong(rows)


__all__ = [
    "IMPORTS_VAT_DEFERRED",
    "IMPORTS_VAT_PAID",
    "IMPORTS_VAT_UNSTATED",
    "LEDGER_ACCOUNTS",
    "PURCHASES",
    "SALES",
    "Money",
    "Population",
    "rows_of",
    "why_empty",
]
