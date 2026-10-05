"""A dash between two money figures, in a sentence that is about arithmetic.

Every em dash in this repository became a plain hyphen, which is right
everywhere a person reads one and wrong in a narrow place: between two
currency amounts. The hyphen is the plain-text minus sign, and these findings
are arithmetic - so "SAR 1,200,000.00 - SAR 1,500,000.00 of gross sales, less
SAR 250,000.00 still outstanding" reads as the first operator of the
subtraction the sentence then spells out, and the auditor re-derives a figure
that is wrong.

The em dash was doing appositive work: X, namely Y. What restores that without
bringing the character back is a colon where a breakdown follows and a comma
where one figure qualifies the one before it. Neither can be read as an
operator.

Four sentences had it. What is tested is the class rather than the four,
because the next one somebody writes will be a fifth: no finding may put a
space-hyphen-space immediately between two money figures.
"""

from __future__ import annotations

import pathlib
import re

#: `{sar(...)} - {sar(...)}` in an f-string: a money figure, a hyphen, and
#: another money figure with no word between them to block the minus reading.
MONEY_HYPHEN_MONEY = re.compile(r"sar\([^)]*\)\}\s*-\s*\{sar\(")

#: Where a finding's sentences are written.
WRITTEN = (
    pathlib.Path("app/rules"),
    pathlib.Path("app/investigation"),
)


def _sources() -> list[pathlib.Path]:
    return [path for root in WRITTEN for path in root.rglob("*.py")]


class TestNoFindingReadsAsASubtraction:
    def test_no_sentence_puts_a_hyphen_between_two_money_figures(self):
        offenders = [
            f"{path}:{n}"
            for path in _sources()
            for n, line in enumerate(path.read_text(encoding="utf-8").split("\n"), 1)
            if MONEY_HYPHEN_MONEY.search(line)
        ]

        assert offenders == [], offenders

    def test_the_four_that_had_it_read_as_apposition_now(self):
        """Named individually as well, because the pattern above would also be
        satisfied by deleting the sentences."""
        here = pathlib.Path("app/rules/spec_rules")
        bank = (here / "bank.py").read_text(encoding="utf-8")
        ledger = (here / "ledger.py").read_text(encoding="utf-8")
        math = (here / "vat_math.py").read_text(encoding="utf-8")
        notes = (here / "credit_notes.py").read_text(encoding="utf-8")

        # A colon, where what follows breaks the figure down.
        assert "f\"of {sar(expected)}: {sar(gross)} of gross sales" in bank
        # A comma and a relative clause, where one figure qualifies another.
        assert "gives {sar(expected)}, which is {sar(abs(difference))} apart" in ledger
        assert "on the line reads {sar(row.total_incl_vat)}, which is " in math
        assert "came to {sar(gross)}, which is {sar(excess)} more " in notes

    def test_a_word_between_them_is_left_alone(self):
        """"SAR 1,200.00 - a difference of SAR 50.00" is not ambiguous: the
        article blocks the minus reading. The rule is about figures that abut,
        not about hyphens near money, and a guard that caught these too would
        be rewriting sentences that read perfectly well."""
        math = (pathlib.Path("app/rules/spec_rules") / "vat_math.py").read_text(encoding="utf-8")

        assert "- a difference of" in math
        assert not MONEY_HYPHEN_MONEY.search("f\"{sar(a)} - a difference of {sar(b)}\"")


class TestTheCaptionUnderTheArticles:
    def test_it_does_not_open_with_a_hyphen(self):
        """It sits directly under a row of article chips, so a leading hyphen
        rendered "Article 50 Article 51 - provisions this may engage", which
        reads as a range continuing the citation - the opposite of the
        disclaimer it is."""
        panel = pathlib.Path(
            "../frontend/src/components/investigation/ReconciliationTab.tsx"
        ).read_text(encoding="utf-8")

        assert "- provisions this may engage" not in panel
        assert "provisions this may engage, not a basis for a finding" in panel
