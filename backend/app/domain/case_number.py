"""Audit case numbers.

Format ``VAT-2026-00001``: the fixed tax type, the year the case was opened,
and a zero-padded sequence within that year.
"""

import re
from collections.abc import Iterable
from datetime import date

PREFIX = "VAT"
SEQUENCE_WIDTH = 5
CASE_NUMBER_PATTERN = re.compile(r"^VAT-\d{4}-\d{5}$")


def is_valid_case_number(value: str) -> bool:
    return bool(CASE_NUMBER_PATTERN.fullmatch((value or "").strip().upper()))


def next_case_number(existing: Iterable[str], year: int | None = None) -> str:
    """Next free sequence for ``year``, given the case numbers already in use."""
    year = year or date.today().year
    year_prefix = f"{PREFIX}-{year}-"
    highest = 0
    for number in existing:
        if not number or not number.startswith(year_prefix):
            continue
        tail = number[len(year_prefix) :]
        if tail.isdigit():
            highest = max(highest, int(tail))
    return f"{year_prefix}{highest + 1:0{SEQUENCE_WIDTH}d}"
