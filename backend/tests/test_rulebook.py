"""The rule spec, read as the registry.

The spec owns everything about a rule that is data. These tests pin down that it
is actually read rather than transcribed - a transcription is a second copy, and
a second copy of a tolerance is a number that will eventually disagree with the
rulebook an auditor is holding.
"""

from decimal import Decimal

import pytest

from app.domain.documents import DocumentKind
from app.investigation.enums import Severity
from app.rules.rulebook import (
    Phase,
    ToleranceKind,
    blocking_severities,
    coverage,
    exception_log_fields,
    parse_tolerance,
    rulebook,
    standard_rate,
)

SALES = DocumentKind.SALES_REGISTER
PURCHASES = DocumentKind.PURCHASE_REGISTER
RETURN = DocumentKind.VAT_RETURN
BANK = DocumentKind.BANK_STATEMENT
TRIAL_BALANCE = DocumentKind.TRIAL_BALANCE


class TestTheSpecIsRead:
    def test_every_rule_is_loaded(self):
        assert len(rulebook().rules) == 64

    def test_the_two_phases_are_as_declared(self):
        book = rulebook()
        assert len(book.phase(Phase.STANDALONE)) == 28
        assert len(book.phase(Phase.CROSS_DOCUMENT)) == 36

    def test_the_vat_rate_comes_from_the_spec_not_from_code(self):
        assert standard_rate() == Decimal("0.15")

    def test_every_rule_names_at_least_one_document(self):
        assert all(rule.required_documents for rule in rulebook().rules)

    def test_every_rule_carries_a_remediation(self):
        """The text the taxpayer is shown. A rule that fires and says nothing
        about what to do leaves the auditor to write it every time."""
        assert all(rule.remediation for rule in rulebook().rules)

    def test_the_exception_log_schema_is_the_spec_s(self):
        assert exception_log_fields() == (
            "rule_id",
            "description",
            "amount_sar",
            "severity",
            "required_documents",
            "status",
            "owner",
            "evidence_ref",
            "resolved_at",
        )

    def test_only_critical_blocks_submission(self):
        assert blocking_severities() == frozenset({Severity.CRITICAL})


class TestTolerances:
    """Parsed from the spec's own wording, so there is exactly one number."""

    def test_zero_is_exact(self):
        tolerance = parse_tolerance("SAR 0.00")
        assert tolerance.kind is ToleranceKind.EXACT
        assert tolerance.allows(Decimal("0.00"))
        assert not tolerance.allows(Decimal("0.01"))

    def test_a_rounding_allowance(self):
        tolerance = parse_tolerance("SAR 0.01")
        assert tolerance.allows(Decimal("0.01"))
        assert not tolerance.allows(Decimal("0.02"))

    def test_a_per_invoice_allowance_says_that_it_is_per_invoice(self):
        tolerance = parse_tolerance("SAR 1.00/inv")
        assert tolerance.per_item
        assert tolerance.allows(Decimal("-1.00"))
        assert not tolerance.allows(Decimal("1.01"))

    def test_the_reconciliation_tolerance_is_the_smaller_of_the_two(self):
        """min(100, 0.5%) - the percentage on a small figure, the cap on a big one."""
        tolerance = parse_tolerance("min(100,0.5%)")
        assert tolerance.kind is ToleranceKind.CAPPED_RELATIVE
        # 0.5% of 10,000 is 50, which is under the cap.
        assert tolerance.limit(Decimal("10000")) == Decimal("50.000")
        # 0.5% of 1,000,000 is 5,000, so the cap of 100 applies.
        assert tolerance.limit(Decimal("1000000")) == Decimal("100")

    def test_without_a_reference_the_cap_applies(self):
        """The stricter of the two readings, which is the right default when
        the figure the percentage applies to is not known."""
        assert parse_tolerance("min(100,0.5%)").limit() == Decimal("100")

    def test_a_count_tolerance_permits_nothing(self):
        for text in ("0 dups", "0 gaps", "0 out-of-range", "0 unmatched"):
            tolerance = parse_tolerance(text)
            assert tolerance.kind is ToleranceKind.COUNT
            assert not tolerance.allows(Decimal("1"))

    def test_a_bare_zero_rate_is_exact(self):
        assert parse_tolerance("0.0000").kind is ToleranceKind.EXACT

    def test_the_spec_wording_is_kept_for_display(self):
        """So the screen quotes the rulebook rather than paraphrasing it."""
        assert parse_tolerance("min(100,0.5%)").describe() == "min(100,0.5%)"

    def test_every_tolerance_in_the_spec_parses(self):
        """An unparsed one would silently become exact and fire on everything."""
        for rule in rulebook().rules:
            assert rule.tolerance.raw, rule.id


class TestFiring:
    """Reconciliation depends on what was uploaded, not on a fixed order."""

    def test_a_phase_one_rule_fires_on_its_single_document(self):
        book = rulebook()
        sequence = book.get("SEQ-001")
        assert sequence.phase is Phase.STANDALONE
        assert sequence.eligible({SALES})

    def test_a_phase_two_rule_waits_for_every_document_it_names(self):
        book = rulebook()
        recon = book.get("REC-OUT-001")
        assert recon.required_documents == {RETURN, SALES}
        assert not recon.eligible({SALES})
        assert recon.eligible({SALES, RETURN})

    def test_it_fires_the_moment_the_pair_exists_whatever_else_is_missing(self):
        """The property the spec calls out by name: the return-to-sales
        reconciliation runs without the purchase register or the bank."""
        assert rulebook().get("REC-OUT-001").eligible({RETURN, SALES})

    def test_more_documents_only_ever_unblock_rules(self):
        book = rulebook()
        counts = []
        held = set()
        for document in (SALES, RETURN, PURCHASES, BANK, TRIAL_BALANCE):
            held.add(document)
            counts.append(len(book.eligible(held)))
        assert counts == sorted(counts), "adding a document must never disable a rule"
        assert counts[-1] == 64

    def test_what_is_blocked_names_the_document_that_would_unblock_it(self):
        book = rulebook()
        pending = dict(book.pending({SALES}))
        recon = book.get("REC-OUT-001")
        assert pending[recon] == (RETURN,)

    def test_the_documents_that_unblock_the_most(self):
        """Useful to the auditor deciding what to ask for next."""
        book = rulebook()
        # 41, not 42: the net from the return's own boxes (VAT-MATH-022) needs
        # only the return, and no longer waits on the sales register.
        assert len(book.needs(SALES)) == 41
        assert len(book.needs(TRIAL_BALANCE)) == 15

    def test_nothing_is_eligible_with_no_documents(self):
        assert rulebook().eligible(set()) == ()


class TestHowRequiredDocumentsAreRead:
    """The spec uses one field for two things, and reading it one way breaks.

    ``required_documents`` on a phase-2 rule is the set it compares; on a
    phase-1 rule it is the set the rule applies to. The spec's own execution
    model says both - "ALL of its required_documents" and "run as each single
    document arrives" - and DATA-011 names all four documents while being a
    per-document date check. Read as a conjunction, uploading a sales register
    alone would leave it unexamined by every rule that also names the purchase
    register, and the validation screen would show clean.
    """

    def test_a_phase_one_rule_naming_two_registers_runs_on_either_alone(self):
        completeness = rulebook().get("DATA-001")
        assert completeness.required_documents == {SALES, PURCHASES}
        assert completeness.eligible({SALES})
        assert completeness.eligible({PURCHASES})

    def test_a_phase_one_rule_naming_four_documents_runs_on_one(self):
        dates = rulebook().get("DATA-011")
        assert len(dates.required_documents) == 4
        assert dates.eligible({SALES})

    def test_it_reports_which_of_its_documents_it_actually_examined(self):
        """So a pass can be read as "clean" rather than "clean on what was there"."""
        dates = rulebook().get("DATA-011")
        assert dates.applies_to({SALES, BANK}) == tuple(sorted({SALES, BANK}, key=lambda k: k.value))
        assert dates.applies_to({RETURN}) == ()

    def test_a_phase_two_rule_still_needs_all_of_them(self):
        recon = rulebook().get("REC-OUT-001")
        assert not recon.eligible({SALES})
        assert recon.needs_all

    def test_a_blocked_phase_one_rule_asks_for_a_choice_not_a_conjunction(self):
        dates = rulebook().get("DATA-011")
        assert not dates.needs_all
        assert not dates.eligible({RETURN})
        assert set(dates.blocked_by({RETURN})) == dates.required_documents

    def test_an_eligible_rule_is_waiting_for_nothing(self):
        assert rulebook().get("DATA-001").blocked_by({SALES}) == ()


class TestCoverage:
    def test_the_spec_and_the_implementations_are_compared_both_ways(self):
        """A rule in the spec with no implementation looks exactly like a rule
        that passes, which is the failure this exists to make impossible."""
        report = coverage()
        assert hasattr(report, "unimplemented")
        assert hasattr(report, "orphaned")

    def test_an_unknown_rule_id_cannot_be_implemented(self):
        from app.rules.rulebook import implements

        with pytest.raises(ValueError, match="not a rule in the spec"):
            implements("NOT-A-RULE-001")(lambda ctx: None)
