"""What a description says structurally, without pretending to understand it.

A transaction narrative carries two different kinds of information and they
belong in different layers.

Some of it is **structural**: a percentage, a duration, a date, a document
reference. These are patterns, not meaning. "60%" is sixty per cent in every
language a register might be written in, and extracting it is parsing rather
than comprehension. That is what this module does, and it is deterministic
because it has to be - the arithmetic that follows from "the first instalment,
60%" must be done by Python, not asserted by a model.

The rest of it is **semantic**: whether a purchase is hospitality, whether two
lines describe the same work, whether a narrative explains an anomaly away. No
regex settles those. The engine used to try, with a closed list of eight
English words and two Arabic ones, and on a register written in Arabic it
matched nothing while reporting a pass. Growing that list is not the fix - the
list is unbounded and the next file will be in a language or an idiom nobody
listed. Semantics is the investigator's work, and this module's job is to hand
it the structure so its hypotheses can be tested rather than believed.

Nothing here decides anything. It reads.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation

#: Arabic-Indic and Extended Arabic-Indic digits, folded before anything else.
#: A duration written ١٢ شهر is twelve months, and a parser that cannot read the
#: numeral cannot read the sentence.
_EASTERN = {ord(c): str(i % 10) for i, c in enumerate("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹")}

#: Month names. A bounded, well-defined set rather than a judgement: every
#: calendar has twelve and they do not change with the taxpayer.
_MONTHS: dict[str, int] = {}
for index, names in enumerate(
    (
        ("january", "jan", "يناير", "كانون الثاني"),
        ("february", "feb", "فبراير", "شباط"),
        ("march", "mar", "مارس", "آذار"),
        ("april", "apr", "أبريل", "ابريل", "نيسان"),
        ("may", "مايو", "أيار"),
        ("june", "jun", "يونيو", "حزيران"),
        ("july", "jul", "يوليو", "تموز"),
        ("august", "aug", "أغسطس", "اغسطس", "آب"),
        ("september", "sep", "sept", "سبتمبر", "أيلول"),
        ("october", "oct", "أكتوبر", "اكتوبر", "تشرين الأول"),
        ("november", "nov", "نوفمبر", "تشرين الثاني"),
        ("december", "dec", "ديسمبر", "كانون الأول"),
    ),
    start=1,
):
    for name in names:
        _MONTHS[name] = index

#: Units a duration can be stated in. Also bounded and also not a judgement.
_UNITS: dict[str, str] = {
    "day": "day",
    "days": "day",
    "يوم": "day",
    "أيام": "day",
    "ايام": "day",
    "week": "week",
    "weeks": "week",
    "أسبوع": "week",
    "اسبوع": "week",
    "month": "month",
    "months": "month",
    "شهر": "month",
    "أشهر": "month",
    "شهور": "month",
    "year": "year",
    "years": "year",
    "سنة": "year",
    "سنوات": "year",
    "عام": "year",
}

_PERCENT = re.compile(r"(\d{1,3}(?:\.\d+)?)\s*%")
_DURATION = re.compile(r"(\d{1,4})\s*(" + "|".join(sorted(_UNITS, key=len, reverse=True)) + r")\b", re.I)
_ISO_DATE = re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b")
_DMY_DATE = re.compile(r"\b(\d{1,2})[-/](\d{1,2})[-/](\d{4})\b")
_MONTH_YEAR = re.compile(r"(" + "|".join(sorted(_MONTHS, key=len, reverse=True)) + r")\s*/?\s*(\d{4})?", re.I)
#: A document reference the narrative actually gives: "#12345", "no. 4471".
_REFERENCE = re.compile(r"#\s*([A-Za-z0-9][\w\-/]*)")
#: A reference the narrative announces and then does not give: "#", "# -".
_REFERENCE_ABSENT = re.compile(r"#\s*(?:-\s*)?(?=$|[^\w\-/])")


@dataclass(frozen=True, slots=True)
class Signals:
    """Everything structural one description carries.

    Empty tuples throughout when it carries none, which is the common case and
    is not a defect - most narratives are a noun phrase.
    """

    #: Percentages stated anywhere in the text, in the order written.
    percentages: tuple[Decimal, ...] = ()
    #: Durations as (amount, unit), unit normalised to day/week/month/year.
    durations: tuple[tuple[int, str], ...] = ()
    #: Full dates written out in the narrative, whatever the format.
    dates: tuple[date, ...] = ()
    #: Month references, as (year or None, month). A narrative saying "for
    #: March 2025" is naming a period, and that is what cut-off turns on.
    months: tuple[tuple[int | None, int], ...] = ()
    #: Document references the narrative gives.
    references: tuple[str, ...] = ()
    #: True when it announces a reference and then gives none - "invoice #-".
    #: The voucher number is in its own column and is always present, so this
    #: is the only place a missing supplier invoice number is visible.
    reference_announced_absent: bool = False

    @property
    def empty(self) -> bool:
        return not (
            self.percentages
            or self.durations
            or self.dates
            or self.months
            or self.references
            or self.reference_announced_absent
        )

    def as_dict(self) -> dict:
        return {
            "percentages": [str(p) for p in self.percentages],
            "durations": [f"{n} {unit}" for n, unit in self.durations],
            "dates": [d.isoformat() for d in self.dates],
            "months": [f"{year or '?'}-{month:02d}" for year, month in self.months],
            "references": list(self.references),
            "reference_announced_absent": self.reference_announced_absent,
        }


def extract(description: str | None) -> Signals:
    """The structure in one narrative. Never its meaning."""
    if not description:
        return Signals()
    text = unicodedata.normalize("NFKC", str(description)).translate(_EASTERN)

    return Signals(
        percentages=_percentages(text),
        durations=_durations(text),
        dates=_dates(text),
        months=_months(text),
        references=tuple(dict.fromkeys(m.group(1) for m in _REFERENCE.finditer(text))),
        reference_announced_absent=bool(_REFERENCE_ABSENT.search(text)),
    )


def _percentages(text: str) -> tuple[Decimal, ...]:
    found = []
    for match in _PERCENT.finditer(text):
        try:
            value = Decimal(match.group(1))
        except InvalidOperation:
            continue
        if 0 < value <= 100:
            found.append(value)
    return tuple(found)


def _durations(text: str) -> tuple[tuple[int, str], ...]:
    found = []
    for match in _DURATION.finditer(text):
        unit = _UNITS.get(match.group(2).lower())
        if unit:
            found.append((int(match.group(1)), unit))
    return tuple(found)


def _dates(text: str) -> tuple[date, ...]:
    """Dates written into the narrative, in either order.

    Day-first is assumed for the ambiguous ``d/m/yyyy`` form, which is what a
    KSA register writes. A value that cannot be a day settles it either way.
    """
    found = []
    for match in _ISO_DATE.finditer(text):
        found.append(_safe_date(int(match.group(1)), int(match.group(2)), int(match.group(3))))
    for match in _DMY_DATE.finditer(text):
        first, second, year = (int(match.group(i)) for i in (1, 2, 3))
        day, month = (first, second) if first > 12 or second <= 12 else (second, first)
        found.append(_safe_date(year, month, day))
    return tuple(d for d in found if d is not None)


def _safe_date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _months(text: str) -> tuple[tuple[int | None, int], ...]:
    """Month references, with the year where the narrative gives one.

    "for March 2025" names a period; "in March" names one relative to whatever
    period the file covers, and the year is left None rather than guessed.
    """
    found = []
    lowered = text.lower()
    for match in _MONTH_YEAR.finditer(lowered):
        month = _MONTHS.get(match.group(1))
        if month is None:
            continue
        year = int(match.group(2)) if match.group(2) else None
        if year is not None and not 1990 <= year <= 2100:
            year = None
        found.append((year, month))
    return tuple(dict.fromkeys(found))
