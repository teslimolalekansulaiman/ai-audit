"""One issue per cause, and the auditor's decision applied to all of it.

The failure this exists to fix is not tedium. A register with 78 placeholder
supplier identifiers produced 156 exceptions saying one thing, and a screen of
156 identical rows hides the four findings that are not identical.
"""

import uuid
from decimal import Decimal

import pytest

from app.investigation.consolidation import consolidate, generalise
from app.investigation.enums import ExceptionStatus, Severity
from app.investigation.models import SpecException


def _ex(rule_id, description, ref, *, amount=None, status=ExceptionStatus.OPEN, **kwargs):
    return SpecException(
        id=uuid.uuid4(),
        case_id=uuid.uuid4(),
        rule_id=rule_id,
        phase=kwargs.get("phase", 1),
        domain=kwargs.get("domain", "Duplicate"),
        evidence_ref=ref,
        ordinal=0,
        description=description,
        amount_sar=amount,
        severity=kwargs.get("severity", Severity.CRITICAL),
        required_documents=["SALES_REGISTER"],
        remediation="reverse duplicate",
        detail={},
        status=status,
        owner=kwargs.get("owner", ""),
        note="",
        still_present=kwargs.get("still_present", True),
        unconfirmed_reason=kwargs.get("unconfirmed_reason", ""),
    )


class TestWhatGroupsTogether:
    def test_the_same_cause_over_many_rows_is_one_issue(self):
        rows = [
            _ex("DATA-010", f"The supplier VAT number on PI-{n} ('{n}') is not valid.", f"PI-{n}")
            for n in range(1, 79)
        ]
        issues = consolidate(rows)
        assert len(issues) == 1
        assert issues[0].count == 78

    def test_two_causes_under_one_rule_stay_apart(self):
        """DATA-001 fires for a missing date and for a missing name.

        Those are two things to fix. Grouping by rule alone would merge them
        and the auditor would lose which is which.
        """
        rows = [
            _ex("DATA-001", "Sales line SI-1 is missing invoice date.", "SI-1"),
            _ex("DATA-001", "Sales line SI-2 is missing invoice date.", "SI-2"),
            _ex("DATA-001", "Sales line SI-3 is missing customer name.", "SI-3"),
        ]
        issues = consolidate(rows)
        assert len(issues) == 2
        assert sorted(i.count for i in issues) == [1, 2]

    def test_the_reference_and_the_figures_are_what_vary(self):
        a = generalise("Invoice SI-0001: 1,000.00 net plus 150.00 VAT is 1,150.00.", "SI-0001")
        b = generalise("Invoice SI-9999: 22.50 net plus 3.38 VAT is 25.88.", "SI-9999")
        assert a == b

    def test_a_different_stated_value_does_not_split_the_group(self):
        a = generalise("The VAT number on PI-1 ('1') is not valid.", "PI-1")
        b = generalise("The VAT number on PI-2 ('300123') is not valid.", "PI-2")
        assert a == b


class TestWhatTheIssueSays:
    def test_a_single_transaction_is_named_the_same_way_as_a_hundred(self):
        """It used to keep the rule's own sentence about that row, on the
        reasoning that generalising the one thing that made it findable helps
        nobody. The reasoning was right and the place was wrong: what made it
        findable now travels as the example and the references, which an
        auditor can open, while the title says what the fault is.

        Keeping it in the title had a cost that was easy to miss. The same
        fault read as a row's sentence when it touched one row and as a
        blanked-out sentence when it touched two, so a screen showing both
        looked like two unrelated kinds of problem.
        """
        one = _ex("DUP-001", "Sales invoice SI-0042 appears 2 times (rows 7, 9).", "SI-0042")

        issue = consolidate([one])[0]

        assert issue.headline() == "Duplicate invoice number (1 transaction)"
        # Still findable: the row's own sentence, unaltered, and its reference.
        assert issue.example == "Sales invoice SI-0042 appears 2 times (rows 7, 9)."
        assert list(issue.references) == ["SI-0042"]

    def test_a_group_leads_with_its_scale_and_carries_a_real_example(self):
        rows = [
            _ex("DUP-001", f"Sales invoice SI-{n} appears 2 times.", f"SI-{n}", amount=Decimal("100.00"))
            for n in range(4)
        ]
        issue = consolidate(rows)[0]
        assert "4 transactions" in issue.headline()
        assert "400.00" in issue.headline()
        assert issue.example == "Sales invoice SI-0 appears 2 times."

    def test_exposure_says_how_many_rows_actually_carried_an_amount(self):
        """An exposure over 3 of 78 is not an exposure over 78."""
        rows = [_ex("DUP-001", f"x {n}", f"R{n}", amount=Decimal("10.00")) for n in range(3)]
        rows += [_ex("DUP-001", f"x {n}", f"R{n}") for n in range(3, 78)]
        issue = consolidate(rows)[0]
        assert issue.count == 78
        assert issue.priced == 3
        assert "on the 3 that state an amount" in issue.headline()

    def test_amounts_are_summed_as_magnitudes(self):
        """An understatement and an overstatement are two problems, not one smaller one."""
        rows = [
            _ex("DUP-001", "a", "A", amount=Decimal("-500.00")),
            _ex("DUP-001", "a", "B", amount=Decimal("500.00")),
        ]
        assert consolidate(rows)[0].exposure == Decimal("1000.00")


class TestRollingUpTheAuditorsWork:
    def test_an_issue_is_open_while_any_row_under_it_is(self):
        rows = [
            _ex("DUP-001", "x", "A", status=ExceptionStatus.RESOLVED),
            _ex("DUP-001", "x", "B", status=ExceptionStatus.OPEN),
        ]
        issue = consolidate(rows)[0]
        assert issue.status is ExceptionStatus.OPEN
        assert issue.open_count == 1

    def test_an_issue_is_settled_only_when_all_of_it_is(self):
        rows = [_ex("DUP-001", "x", r, status=ExceptionStatus.RESOLVED) for r in "AB"]
        assert consolidate(rows)[0].status is ExceptionStatus.RESOLVED

    def test_accepted_throughout_reads_as_accepted_not_resolved(self):
        """Corrected and lived-with are different decisions and must not merge."""
        rows = [_ex("DUP-001", "x", r, status=ExceptionStatus.ACCEPTED) for r in "AB"]
        assert consolidate(rows)[0].status is ExceptionStatus.ACCEPTED

    def test_a_mix_of_settled_states_is_not_reported_as_accepted(self):
        rows = [
            _ex("DUP-001", "x", "A", status=ExceptionStatus.ACCEPTED),
            _ex("DUP-001", "x", "B", status=ExceptionStatus.RESOLVED),
        ]
        assert consolidate(rows)[0].status is ExceptionStatus.RESOLVED

    def test_owners_travel_with_the_issue(self):
        rows = [
            _ex("DUP-001", "x", "A", owner="Sara"),
            _ex("DUP-001", "x", "B", owner="Reem"),
        ]
        assert consolidate(rows)[0].owners == ("Reem", "Sara")


class TestOrdering:
    def test_worst_first_then_widest(self):
        rows = [_ex("DUP-001", "critical", "A", severity=Severity.CRITICAL)]
        rows += [
            _ex("SEQ-002", f"high {n}", f"B{n}", severity=Severity.HIGH, domain="Sequence") for n in range(9)
        ]
        rows += [_ex("DATA-014", "medium", "C", severity=Severity.MEDIUM, domain="Format/range")]
        issues = consolidate(rows)
        assert [i.severity for i in issues] == [Severity.CRITICAL, Severity.HIGH, Severity.MEDIUM]

    def test_a_withdrawn_issue_sinks_below_the_live_ones(self):
        rows = [
            _ex("DUP-001", "gone", "A", still_present=False, severity=Severity.CRITICAL),
            _ex("SEQ-002", "here", "B", severity=Severity.MEDIUM, domain="Sequence"),
        ]
        issues = consolidate(rows)
        assert issues[0].rule_id == "SEQ-002"
        assert issues[1].still_present is False

    def test_an_unconfirmed_reason_surfaces_on_the_issue(self):
        rows = [_ex("DUP-001", "x", "A", unconfirmed_reason="No sales register has been attached.")]
        assert "sales register" in consolidate(rows)[0].unconfirmed_reason


class TestNothing:
    def test_an_empty_log_consolidates_to_nothing(self):
        assert consolidate([]) == []

    @pytest.mark.parametrize("text", ["", "   "])
    def test_a_blank_description_does_not_crash_the_grouping(self, text):
        assert consolidate([_ex("DUP-001", text, "A")])[0].count == 1
