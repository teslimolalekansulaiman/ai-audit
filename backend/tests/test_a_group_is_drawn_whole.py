"""Every check that finds lines together records all of them.

Case 7's "The same amount billed by two suppliers" listed three findings and
drew one invoice each - 26,568,750.00, 23,175,000.00, 14,531,250.00 - so the
auditor read three different amounts and asked where the "same amount" was.
Each finding was a pair: AA13's milestone and AA12's, at one amount. The other
invoice was named only inside a figure called "lines".

The pairs fix had reached the near-duplicate checks and not this one, nor the
trial balance's repeated codes or the customs register's repeated
declarations. So the class is closed here, and a source check keeps it closed:
a finding that lists other lines in its figures carries them as lines.
"""

from __future__ import annotations

import ast
import uuid
from datetime import date
from decimal import Decimal
from pathlib import Path

from app.rules.registry import all_rules, execute

from .spec_fixtures import account, case, declaration, row

D = Decimal
RULES = Path(__file__).resolve().parent.parent / "app" / "rules"


def _outcome(ctx, code):
    [found] = [e.outcome for e in execute(ctx, rules=[r for r in all_rules() if r.spec.code == code])]
    return found


def _milestone(n, supplier, number, when, net, vat, description):
    return row(
        number,
        row_id=uuid.uuid4(),
        row_number=n,
        counterparty_name=supplier,
        counterparty_tax_id=None,
        invoice_date=when,
        amount_excl_vat=D(net),
        vat_charged=D(vat),
        total_incl_vat=D(net) + D(vat),
        description=description,
        invoice_currency="USD",
    )


#: Case 7's six milestone lines, as its register states them.
MILESTONES = [
    _milestone(2, "AA12", "2049", date(2025, 3, 20), "14531250", "2179687.50", "Milestone M4"),
    _milestone(3, "AA12", "2072", date(2025, 4, 9), "26568750", "3985312.50", "Milestone M5"),
    _milestone(4, "AA12", "2073", date(2025, 4, 9), "23175000", "3476250", "Milestone M6"),
    _milestone(5, "AA13", "AA/2025/0000 3", date(2025, 3, 16), "14531250", "2179687.50", "Milestone M4"),
    _milestone(6, "AA13", "AA/2025/0000 4", date(2025, 4, 1), "26568750", "3985312.50", "Milestone M5"),
    _milestone(7, "AA13", "AA/2025/0000 5", date(2025, 4, 9), "23175000", "3476250", "Milestone M6"),
]


class TestTheSameAmountFromTwoSuppliers:
    def test_each_finding_is_both_invoices_of_its_amount(self):
        outcome = _outcome(case(purchases=MILESTONES), "PR-XSP-001")
        by_id = {line.row_id: line for line in MILESTONES}
        for found in outcome.exceptions:
            lines = [by_id[found.row_id], *(by_id[other] for other in found.with_rows)]
            assert len(lines) == 2
            assert {line.counterparty_name for line in lines} == {"AA12", "AA13"}
            assert len({line.amount_excl_vat for line in lines}) == 1, "one amount per finding"

    def test_it_counts_amounts(self):
        """Three amounts billed twice, not three rows."""
        assert _outcome(case(purchases=MILESTONES), "PR-XSP-001").unit == "amount"


class TestRepeatsOnTheOtherDocuments:
    def test_a_trial_balance_code_repeated_draws_every_row_carrying_it(self):
        rows = [
            account("1100", "Bank", debit=D("500.00"), row_id=uuid.uuid4(), row_number=n) for n in (3, 7, 9)
        ]
        outcome = _outcome(case(books=rows), "TB-DUP-001")
        [found] = outcome.exceptions
        assert {found.row_id, *found.with_rows} == {line.row_id for line in rows}
        assert outcome.unit == "code"

    def test_one_code_under_two_names_draws_both_rows(self):
        rows = [
            account("1100", "Bank", debit=D("500.00"), row_id=uuid.uuid4(), row_number=3),
            account("1100", "Cash", debit=D("200.00"), row_id=uuid.uuid4(), row_number=4),
        ]
        [found] = _outcome(case(books=rows), "TB-ACC-001").exceptions
        assert {found.row_id, *found.with_rows} == {line.row_id for line in rows}

    def test_a_declaration_recorded_twice_draws_both_lines(self):
        lines = [declaration("BAY-1", row_id=uuid.uuid4(), row_number=n) for n in (2, 5)]
        outcome = _outcome(case(declarations=lines), "IMP-DUP-001")
        [found] = outcome.exceptions
        assert {found.row_id, *found.with_rows} == {line.row_id for line in lines}
        assert outcome.unit == "declaration"


class TestNoCheckListsLinesItDoesNotDraw:
    """Over the source of every check, so the next one cannot be missed."""

    def test_a_finding_listing_other_lines_carries_them(self):
        offenders = []
        for path in sorted(RULES.rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if not (isinstance(node, ast.Call) and getattr(node.func, "id", "") == "ExceptionRecord"):
                    continue
                keywords = {k.arg: k.value for k in node.keywords if k.arg}
                computed = keywords.get("computed")
                listed = isinstance(computed, ast.Dict) and any(
                    isinstance(key, ast.Constant) and key.value in ("rows", "lines") for key in computed.keys
                )
                if listed and "row_id" in keywords and "with_rows" not in keywords:
                    offenders.append(f"{path.relative_to(RULES)}:{node.lineno}")
        assert offenders == [], f"names other lines in its figures and does not carry them: {offenders}"
