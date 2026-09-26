"""The engine is written for every register, not for the ones we were shown.

These parse the rule engine's own source and fail when it acquires knowledge of
a particular taxpayer, sector, language or export format. They exist because
the alternative is a codebase that gets quietly better at the three files
someone happened to send and no better at the fourth.

Comments and docstrings are excluded from the literal scans, so a module may
*explain* that a register arrived in Arabic while being forbidden from
*matching* on the words that register used.
"""

import ast
from pathlib import Path

import pytest

from app.rules.narrative import extract
from app.rules.profile import profile
from tests.spec_fixtures import case, row

APP = Path(__file__).resolve().parents[1] / "app"

#: Deterministic rule code. Everything a spec rule can reach when it decides.
RULE_LAYER = sorted((APP / "rules").rglob("*.py"))


def _literals(path: Path) -> list[str]:
    """Every string literal in a module, docstrings excluded."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docstrings = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            body = getattr(node, "body", None)
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                if isinstance(body[0].value.value, str):
                    docstrings.add(id(body[0].value))
    return [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings
    ]


class TestNoTaxpayerInTheEngine:
    """Nothing in a rule may know who it is auditing."""

    #: Names, sectors and systems that reached us through a sample file. Any of
    #: these in a rule literal means a rule was tuned to one taxpayer.
    FORBIDDEN = (
        "qassim",
        "dairy",
        "riyadh retail",
        "faisaliah",
        "madinah hospitality",
        "school",
        "مدرسة",
        "kindergarten",
        "رياض الأطفال",
        "sap",
        "oracle",
        "quickbooks",
        "xero",
        "zoho",
        "odoo",
    )

    @pytest.mark.parametrize("path", RULE_LAYER, ids=lambda p: p.name)
    def test_no_rule_names_a_taxpayer_a_sector_or_an_accounting_system(self, path):
        for literal in _literals(path):
            lowered = literal.lower()
            for word in self.FORBIDDEN:
                assert word not in lowered, (
                    f"{path.name} contains {word!r}. A rule that knows the taxpayer it was "
                    "written against has been tuned to one file."
                )


class TestSemanticsDoNotLiveInPython:
    """Meaning is the investigator's; structure is the engine's.

    The engine may parse a percentage out of a narrative in any language. It
    may not decide from a narrative what was bought - that is an open-ended
    judgement, and a closed list attempting it matched nothing on an Arabic
    register while reporting a pass.
    """

    def test_the_narrative_reader_has_no_opinion_about_meaning(self):
        signals = extract("employee float settled to buy end-of-year gifts and flowers")
        assert signals.empty, (
            "the structural reader classified a description. Categorising what was bought "
            "belongs to the investigator, not to a regex."
        )

    def test_it_reads_the_same_structure_whatever_the_language(self):
        """Structure is language-independent, which is what makes it Python's."""
        english = extract("First instalment 60% for 12 months from 14-5-2025, invoice #99")
        arabic = extract("الدفعة الأولى 60% لمدة 12 شهر من 14-5-2025 فاتورة #99")
        assert english.percentages == arabic.percentages
        assert english.durations == arabic.durations
        assert english.dates == arabic.dates
        assert english.references == arabic.references

    def test_a_narrative_carrying_no_structure_yields_nothing_either_way(self):
        for text in ("Goods", "بضائع", "Servicios", "услуги"):
            assert extract(text).empty


class TestNoAssumptionAboutTheFile:
    """A register is whatever the taxpayer's system exported."""

    def test_the_profile_does_not_assume_a_currency_or_a_sign(self):
        """A negative register is reported, not corrected, and not judged."""
        rows = [row(f"PI-{i}", total_incl_vat=-1150) for i in range(20)]
        for observation in profile(case(purchases=rows)):
            assert "error" not in observation.statement.lower()
            assert "wrong" not in observation.statement.lower()

    def test_the_profile_offers_both_readings_rather_than_choosing(self):
        rows = [row(f"PI-{i}", total_incl_vat=-1150) for i in range(20)]
        found = [o for o in profile(case(purchases=rows)) if "NEGATIVE" in o.kind]
        assert found
        assert "convention" in found[0].consequence and "reversals" in found[0].consequence

    def test_nothing_assumes_a_column_order_or_a_header_spelling(self):
        """The mapper binds at runtime; no rule may reach for a position."""
        for path in RULE_LAYER:
            source = path.read_text(encoding="utf-8")
            assert "row[0]" not in source and "row[1]" not in source, (
                f"{path.name} indexes a row by position. Columns are bound by the mapper."
            )


class TestAClosedListDeclaresItself:
    """Where a vocabulary is kept as a fast path, its incompleteness is visible.

    An incompleteness that is reported is a limitation an auditor can act on.
    One that is silent is a false pass, which is the same defect as a rule that
    examined nothing and said it was fine.
    """

    def test_the_blocked_expense_rule_reports_what_it_could_not_classify(self):
        import app.rules.spec_rules  # noqa: F401
        from app.rules.engine import run

        rows = [row(f"PI-{i}", description="مصاريف متنوعة") for i in range(10)]
        outcome = next(o for o in run(case(purchases=rows), only=["VAT-MATH-011"]).outcomes)
        assert outcome.status.value == "NOT_RUN", (
            "a rule whose vocabulary matched nothing reported a verdict on rows it never classified"
        )
        assert outcome.skipped_reason

    def test_the_other_registry_holds_its_vocabulary_to_the_same_rule(self):
        """The registry the spec engine does not reach, checked the same way.

        This is where the defect actually shipped. The check that exists to put
        restricted expenditure in front of an auditor held seven English words,
        and on a register written in Arabic it reported a pass over seventy-eight
        rows it had not read - on a file where thirty-nine of them carried a
        quarter of the refund being claimed. A guarantee enforced in one of two
        rule registries is not a guarantee.
        """
        import app.rules  # noqa: F401
        from app.rules.registry import get_rule

        rows = [row(f"PI-{i}", description="مصاريف متنوعة") for i in range(10)]
        outcome = get_rule("PR-BLK-001").evaluate(case(purchases=rows))
        assert outcome.status.value == "NOT_RUN", (
            "a rule whose vocabulary matched nothing reported a verdict on rows it never classified"
        )
        assert outcome.skipped_reason

    def test_a_vocabulary_never_counts_a_row_it_did_not_match(self):
        """The arithmetic underneath both. ``evaluated`` is what was classified,
        which for a list of words is what it matched - it has a yes and no no."""
        import app.rules  # noqa: F401
        from app.rules.registry import get_rule

        rows = [row("PI-1", description="Catering for the board")] + [
            row(f"PI-{i}", description="مصاريف متنوعة") for i in range(2, 11)
        ]
        outcome = get_rule("PR-BLK-001").evaluate(case(purchases=rows))
        assert outcome.records_evaluated == 1
        assert outcome.metrics["not_classified"] == "9"
