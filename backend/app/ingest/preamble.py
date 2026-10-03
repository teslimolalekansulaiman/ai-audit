"""What a statement says about itself, above its table.

A bank statement opens with a block naming the bank, the account and whose
account it is, and until now the parser read past all of it. The table is what
the rules consume, so the reader scored its way to the header row and started
there; everything above it was decoration.

It is not decoration. :mod:`app.investigation.taxpayer_names` had already
written down what the absence cost, and it is the whole of rule 22's
inter-account exclusion:

    A bank statement's account holder would be the strongest source of all,
    and it is absent: nothing parses one.

A deposit described as ``تحويل داخلي`` - an internal transfer - naming a sender
``ABC`` is only out of the comparison against declared sales if ABC is the
taxpayer. The statement says, in its own header, that the account belongs to
AAAA. With the header unread there was nothing to put ABC beside, so every such
deposit sat in the honest third state - claimed, unestablished, and left for an
auditor to settle by hand. On a real file that was 94% of the quarter's credits.

**The word is still never the evidence.** "Internal" means internal to the
bank, and a transfer inside one bank is still internal when it lands in somebody
else's account there. What this module adds is not a better reading of the word
but the other side of the comparison: who the account belongs to, in the file's
own words, so the party a line names can be put against it.

**What it does not recognise, it hands back.** The labels below are a closed
vocabulary and say so: every labelled pair above the table that no alias matched
comes out as :attr:`Preamble.unread`, so a statement written in words nobody
listed is a visible gap rather than a silent one. That is working rule 1 applied
to a lookup table - the alternative is a header this platform cannot read
producing exactly the screen a header it read produces.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import StrEnum

from .mapper import normalise_header

__all__ = ["Field", "Preamble", "read"]

#: How far above the table to look. The preamble of a statement is a handful of
#: rows; scanning further would start reading the table of a file whose header
#: was found late, and a figure column's title is not a label.
SCAN = 20

#: Values that are a placeholder rather than an answer.
#:
#: A statement that prints a dash where the account number goes has not given
#: one, and storing "-" as the taxpayer's account number would put a row on the
#: established list that matches nothing and claims to be evidence. Tested after
#: normalising, which also catches the ones that are punctuation alone: a dash
#: normalises to nothing at all, so a membership test by itself would let it
#: through.
_EMPTY = frozenset({"n a", "na", "none", "nil", "لا يوجد", "غير متوفر"})


def _is_empty(value: str) -> bool:
    folded = normalise_header(value)
    return not folded or folded in _EMPTY


class Field(StrEnum):
    """What a preamble can establish that this platform reads."""

    #: Whose account it is. The strongest evidence there is about whether a
    #: party a line names is the taxpayer.
    HOLDER = "HOLDER"
    #: The account the statement covers. One of the taxpayer's, by definition -
    #: it is their statement.
    ACCOUNT = "ACCOUNT"
    #: Which bank. Read because "internal transfer" means internal to a bank,
    #: so an auditor reading the exclusion wants to know which one.
    BANK = "BANK"


#: The labels each field is written under, in both languages.
#:
#: Matched on the normalised label, so punctuation, case and the Arabic
#: variants ``normalise_header`` folds are already handled. Deliberately a short
#: list of the plain forms rather than a long one of guesses: a label this does
#: not know comes back as unread and is visible, which is a better failure than
#: a wide pattern matching the wrong cell confidently.
_ALIASES: dict[Field, tuple[str, ...]] = {
    Field.HOLDER: (
        "الاسم",
        "اسم العميل",
        "اسم صاحب الحساب",
        "اسم الحساب",
        "account name",
        "account holder",
        "customer name",
        "name",
        "holder",
    ),
    Field.ACCOUNT: (
        "رقم الحساب",
        "الحساب",
        "رقم الايبان",
        "ايبان",
        "account number",
        "account no",
        "account",
        "iban",
    ),
    Field.BANK: (
        "اسم البنك",
        "البنك",
        "bank name",
        "bank",
    ),
}

#: Label to field, built once from the aliases above.
_BY_LABEL: dict[str, Field] = {
    normalise_header(alias): name for name, aliases in _ALIASES.items() for alias in aliases
}

#: A label reads as a label. A cell that is mostly digits is a figure, and a
#: statement whose first column holds row numbers would otherwise offer every
#: one of them as a label to look up.
_MOSTLY_DIGITS = re.compile(r"^[\d\s.,\-/]+$")


@dataclass(frozen=True, slots=True)
class Preamble:
    """What the rows above the table said, as the file wrote it.

    The three fields are carried verbatim rather than normalised: they are shown
    to an auditor and stored as what the document says, and the comparing is
    done where the comparison is - in :mod:`app.investigation.ownership`, which
    normalises both sides under one rule.
    """

    holder: str = ""
    account: str = ""
    bank: str = ""
    #: Labelled pairs above the table that no alias recognised, in the order
    #: they appeared. The incompleteness, made visible.
    unread: tuple[tuple[str, str], ...] = field(default_factory=tuple)

    @property
    def says_anything(self) -> bool:
        return bool(self.holder or self.account or self.bank or self.unread)


def _value_at(row: list[object], after: int) -> tuple[int, str] | None:
    """The first cell with something in it to the right of the label, and where.

    To the right in the sheet's own terms, not the script's. A right-to-left
    workbook still stores column A before column B, and openpyxl hands them back
    in that order whichever way the sheet is displayed - so reading rightwards
    here reads the cell the auditor sees beside the label.

    The position comes back with it because the caller has to remember which
    cells it has spent: a value read for one label must not be offered as a
    label for the next.
    """
    for offset, cell in enumerate(row[after + 1 :], start=after + 1):
        text = "" if cell is None else str(cell).strip()
        if text:
            return offset, text
    return None


def read(rows: list[list[object]], header_index: int | None) -> Preamble:
    """Everything labelled above the table, and the three fields this reads.

    ``header_index`` is where the table starts, so what is scanned is what the
    parser was already throwing away. ``None`` - no header row found at all -
    reads nothing: a sheet the parser could not find a table in is not one whose
    top rows are reliably a preamble.

    The first value for a label wins. A statement that repeats a label further
    down is repeating it beneath a second account, and reading the later one
    would attribute the whole file to the wrong holder.
    """
    if header_index is None or header_index <= 0:
        return Preamble()

    found: dict[Field, str] = {}
    unread: list[tuple[str, str]] = []
    for row in rows[: min(header_index, SCAN)]:
        # Cells already read as somebody's value. A row written
        # "period | from | <date> | to | <date>" holds two labelled facts, and
        # without this "from" is read as the value of "period" and then again as
        # a label of its own - one row arriving as three pairs, two of them not
        # pairs at all.
        taken: set[int] = set()
        for index, cell in enumerate(row):
            label = "" if cell is None else str(cell).strip()
            if not label or index in taken or _MOSTLY_DIGITS.match(label):
                continue
            at = _value_at(row, index)
            if at is None:
                continue
            where, value = at
            if _is_empty(value):
                continue
            taken.add(where)
            name = _BY_LABEL.get(normalise_header(label))
            # Two labels side by side are a row of column titles that survived
            # above the header, not a labelled fact: a cell that is itself a
            # label is nobody's value. Reading the second as the first's answer
            # is how "Account Number | Bank Name" put the string "Bank Name"
            # onto the taxpayer's established accounts - a row matching nothing
            # and claiming to be the evidence a transfer exclusion rests on,
            # which is the placeholder defect with a plausible value.
            #
            # A pair whose *first* cell is not a label falls through to be
            # reported, because that is a shape this reader does not understand
            # rather than a title row it is right to pass over.
            if name is not None and normalise_header(value) in _BY_LABEL:
                continue
            if name is None:
                unread.append((label, value))
                continue
            found.setdefault(name, value)

    return Preamble(
        holder=found.get(Field.HOLDER, ""),
        account=found.get(Field.ACCOUNT, ""),
        bank=found.get(Field.BANK, ""),
        unread=tuple(unread),
    )
