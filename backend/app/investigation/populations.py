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
)

IMPORTS_VAT_DEFERRED = Population(
    key="IMPORTS_VAT_DEFERRED",
    label="Import declarations cleared with the tax deferred to the return",
    absent="No import declarations are attached to this case.",
    dataset=DatasetKind.CUSTOMS_IMPORT,
    model=CustomsDeclarationLine,
    money=_customs_money,
    belongs=_vat_was_deferred,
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


async def rows_of(session: AsyncSession, case_id: uuid.UUID, population: Population) -> list[object]:
    """Every row of every current dataset of this kind that the case holds.

    Filtered in Python rather than in SQL where the population has a test,
    because the test is about what the file states and reads the same way the
    bridge's does - one rule for which declarations are under which regime,
    written once.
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
        return []
    model = population.model
    rows = list(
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
    if population.belongs is None:
        return rows
    return [row for row in rows if population.belongs(row)]


__all__ = [
    "IMPORTS_VAT_DEFERRED",
    "IMPORTS_VAT_PAID",
    "LEDGER_ACCOUNTS",
    "PURCHASES",
    "SALES",
    "Money",
    "Population",
    "rows_of",
]
