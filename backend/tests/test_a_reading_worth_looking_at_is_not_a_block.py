"""A reading that a purchase is worth looking at is logged as that, not as a block.

The Article 50 question's answer reads "Worth looking at": the screen chose those
words because the reading is an observation, not a disallowance. A school's
employee medical-insurance instalments were read that way - the line did not say
a law required the cover - and the rulebook's blocked-expense rule logged them as
Critical "Recoverable VAT on a blocked purchase", asked the auditor to reverse
the claim, and refused sign-off over them.

Exempt is different. A purchase the file itself treats as exempt, or that the
taxpayer's own exempt listing carries, claimed as recoverable is a figure proved
wrong, and stays the Critical the rule is for. What a reading or the word list
raises is re-cast one grade down, as a finding resting on a reading is held
(working rule 5): still logged and priced, a question to put rather than a
claim to reverse, and not a wall in front of sign-off.
"""

from __future__ import annotations

from decimal import Decimal

import app.rules.spec_rules  # noqa: F401 - registers the spec implementations
from app.ai.criteria import Label
from app.investigation.deductibility import DEDUCTIBILITY_QUESTION_KEY
from app.investigation.enums import RuleStatus, Severity
from app.investigation.receipts import Reading, fingerprint
from app.rules.engine import run

from .spec_fixtures import case, row

D = Decimal

INSURANCE = "سداد الدفعة الثالثة 25% من عقد للتأمين الطبي"


def _line(description: str, number: str = "MISC/0001", **kwargs):
    return row(
        number,
        description=description,
        amount_excl_vat=D("1000.00"),
        vat_charged=D("150.00"),
        total_incl_vat=D("1150.00"),
        **kwargs,
    )


def _read(text: str, label: Label) -> dict:
    return {
        DEDUCTIBILITY_QUESTION_KEY: {
            fingerprint(text): Reading(
                wording=text,
                key=fingerprint(text),
                label=label,
                reason="read against the criteria",
                confirmed=True,
            )
        }
    }


def _run(ctx):
    return run(ctx, only=["VAT-MATH-011"])


class TestAReadingIsAnObservation:
    def setup_method(self):
        self.result = _run(case(purchases=[_line(INSURANCE)], readings=_read(INSURANCE, Label.ENGAGES)))

    def test_it_is_still_found_and_priced(self):
        [outcome] = self.result.outcomes
        assert outcome.status is RuleStatus.EXCEPTION
        assert outcome.failures[0].amount_sar == D("150.00")

    def test_it_is_logged_one_grade_down_and_does_not_refuse_sign_off(self):
        """The defect: a Critical blocking sign-off over "worth looking at"."""
        [logged] = self.result.exceptions()

        assert logged.severity is Severity.HIGH
        assert self.result.blocking() == []

    def test_it_says_what_was_read_and_asks_rather_than_reverses(self):
        [failure] = self.result.outcomes[0].failures

        assert "may restrict" in failure.description
        assert "a question to put to the taxpayer rather than a claim to reverse" in failure.description
        assert failure.remediation.startswith("Establish what the purchase was for")

    def test_the_word_list_is_held_the_same_way(self):
        result = _run(case(purchases=[_line("Client entertainment at a restaurant")]))
        [logged] = result.exceptions()

        assert logged.severity is Severity.HIGH


class TestAnExemptPurchaseIsAFigureProvedWrong:
    def test_it_stays_critical_and_refuses_sign_off(self):
        result = _run(case(purchases=[_line("Residential rent", supply_category="Exempt")]))
        [logged] = result.exceptions()

        assert logged.severity is Severity.CRITICAL
        assert result.blocking() == [logged]

    def test_exempt_wins_over_a_reading_of_the_same_line(self):
        result = _run(
            case(
                purchases=[_line(INSURANCE, supply_category="Exempt")],
                readings=_read(INSURANCE, Label.ENGAGES),
            )
        )
        [logged] = result.exceptions()

        assert logged.severity is Severity.CRITICAL
        assert "reads as an exempt supply" in logged.description
