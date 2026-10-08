"""Shared reading for the spec's rule implementations.

Small, deliberately: anything here is applied by many rules, so a mistake in it
is a mistake in all of them. What lives here is the vocabulary questions - what
counts as a zero-rated supply, what counts as a valid VATIN, which registers a
rule spans - and nothing that decides an outcome.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from decimal import Decimal

from ...domain.documents import DocumentKind
from ...domain.ksa import KSA_PREFIX, VAT_LENGTH, VAT_TAX_TYPE_SEGMENT, normalise_digits
from ...domain.money import quantise
from ...ingest.canonical import CanonicalField
from ...investigation.enums import DatasetKind
from ..registry import RegisterView, RuleContext
from ..rulebook import SpecRule

#: Which register each document kind is.
REGISTER_DATASETS: dict[DocumentKind, DatasetKind] = {
    DocumentKind.SALES_REGISTER: DatasetKind.SALES_REGISTER,
    DocumentKind.PURCHASE_REGISTER: DatasetKind.PURCHASE_REGISTER,
}

#: Supply categories, matched on the words a file actually uses. A file that
#: names its treatment differently leaves the category unknown, which is a
#: reason a rule does not run rather than a reason to assume standard rating.
#:
#: Bounded with lookarounds rather than ``\b``. A word boundary sits between a
#: word character and a non-word one, so a trailing ``\b`` after ``%`` demands a
#: word character *after* the percent sign - which made ``\b15%\b`` fail to match
#: a category of "15%" while matching "15%x". A register whose supply column
#: says just the rate is an ordinary export, and it was reading as a register
#: that states no treatment at all, so every rate check quietly skipped it.
_EDGE = r"(?<!\w){}(?!\w)"
_ZERO_RATED = re.compile(
    _EDGE.format(r"(?:zero[\s\-]?rated|zero[\s\-]?rate|export|0\s?%|صفر)"), re.IGNORECASE
)
_EXEMPT = re.compile(_EDGE.format(r"(?:exempt|معفى|معفاة)"), re.IGNORECASE)
_OUT_OF_SCOPE = re.compile(
    _EDGE.format(r"(?:out[\s\-]?of[\s\-]?scope|not[\s\-]?applicable|n/?a)"), re.IGNORECASE
)
_STANDARD = re.compile(_EDGE.format(r"(?:standard[\s\-]?rated|standard|15\s?%|أساسي)"), re.IGNORECASE)

#: Purchases blocked from recovery under the KSA regulations.
_BLOCKED = re.compile(
    r"\b(entertainment|catering|restaurant|hospitality|recreation|motor\s*vehicle|"
    r"private\s*use|ضيافة|ترفيه)\b",
    re.IGNORECASE,
)


def registers(ctx: RuleContext, rule: SpecRule) -> list[tuple[DocumentKind, RegisterView]]:
    """The registers this rule spans, in a stable order.

    A rule naming both registers checks both. Writing it once over whichever
    registers it applies to is what stops a rule that silently examines only
    half the population.
    """
    found = []
    for document in (DocumentKind.SALES_REGISTER, DocumentKind.PURCHASE_REGISTER):
        if document not in rule.required_documents:
            continue
        view = ctx.register(REGISTER_DATASETS[document])
        if view is not None:
            found.append((document, view))
    return found


def side(document: DocumentKind) -> str:
    """How to name a counterparty on this register, in a sentence."""
    return "customer" if document is DocumentKind.SALES_REGISTER else "supplier"


def field_name(field: CanonicalField) -> str:
    """A canonical field in the words the mapping screen shows for it."""
    return " ".join("VAT" if word == "vat" else word for word in field.name.split("_"))


def vatin_valid(value: str | None) -> bool:
    """Whether a tax identification number has the KSA VAT structure.

    Structure only. Whether the number belongs to a registered taxpayer is a
    question for ZATCA's register, not for a spreadsheet, and a rule that
    claimed to answer it from a file would be claiming something it cannot know.
    """
    if not value:
        return False
    digits = normalise_digits(str(value))
    return (
        len(digits) == VAT_LENGTH and digits.startswith(KSA_PREFIX) and digits.endswith(VAT_TAX_TYPE_SEGMENT)
    )


def is_zero_rated(category: str | None) -> bool:
    return bool(category and _ZERO_RATED.search(category))


def is_exempt(category: str | None) -> bool:
    return bool(category and _EXEMPT.search(category))


def is_out_of_scope(category: str | None) -> bool:
    return bool(category and _OUT_OF_SCOPE.search(category))


def is_standard_rated(category: str | None) -> bool:
    """Standard rating by what the file says, not by what is left over.

    Treating "anything not otherwise labelled" as standard rated would apply
    the 15% arithmetic check to rows whose treatment nobody stated, and report
    every one of them as an exception.
    """
    return bool(category and _STANDARD.search(category))


def is_blocked_expense(description: str | None, category: str | None = None) -> bool:
    """Whether a purchase reads as one the regulations block from recovery."""
    haystack = f"{description or ''} {category or ''}"
    return bool(_BLOCKED.search(haystack))


def money_or_zero(value: Decimal | None) -> Decimal:
    return value if value is not None else Decimal("0.00")


def sar(value: Decimal | int | float | None) -> str:
    """A figure the way an auditor writes one: the currency, and separated thousands.

    Every figure in every finding goes through this. `226874.78` in the middle
    of a sentence is a number the reader has to count the digits of before they
    know whether it is two hundred thousand or two million, and a screen full of
    them is a screen nobody checks the magnitude of. `SAR 226,874.78` is read at
    a glance, which is the whole job of a figure in a sentence.
    """
    if value is None:
        return "SAR 0.00"
    return f"SAR {Decimal(str(value)):,.2f}"


def count_of(value: int) -> str:
    """A count with separated thousands, for the same reason."""
    return f"{value:,}"


def described(values: Iterable[tuple[str, object]]) -> dict[str, str]:
    """The figures behind a failure, as strings, dropping what is absent."""
    return {name: str(value) for name, value in values if value is not None}


def lawful_rates(standard: Decimal) -> tuple[Decimal, ...]:
    """The rates a taxable supply may carry when the file states no treatment.

    A supply is standard rated, zero rated, exempt or outside the scope of the
    tax. The last three carry no VAT, so a line stating none of them is still
    confined to two arithmetic outcomes: the standard rate, or nothing. That is
    the jurisdiction's law rather than an assumption about any file - which is
    what makes it safe to test a line the taxpayer never labelled.

    What it does not settle is *why* a line sits where it does. A rate between
    the two is as consistent with one row aggregating a standard-rated and a
    zero-rated supply as with an error, and the rules that use this say so
    rather than calling the difference tax.
    """
    return (standard, Decimal("0"))


def consistent_rate(
    taxable: Decimal, charged: Decimal, rates: Iterable[Decimal], allows: Callable[[Decimal], bool]
) -> Decimal | None:
    """The lawful rate this line's arithmetic agrees with, if any.

    Compared in money rather than in rates, so the comparison uses the rule's
    own tolerance: a line is consistent with a rate when the VAT it carries is
    what that rate produces on its taxable amount, within what the spec allows.
    """
    for rate in rates:
        if allows(charged - quantise(taxable * rate)):
            return rate
    return None
