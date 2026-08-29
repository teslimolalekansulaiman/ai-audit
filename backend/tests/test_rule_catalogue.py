"""The reference catalogue of what the platform deterministically checks.

A page that lists rules is only worth having if it lists all of them. One
missing row is worse than no page at all: a reader consults it precisely to
find out what is *not* covered, and an omission reads as an absence of risk
rather than an absence of a row.

So the tests here are about completeness and provenance, not formatting. Every
rule either registry can run appears; nothing appears that neither declares; and
no cell carries a sentence that was written for the catalogue rather than taken
from the rule.
"""

from __future__ import annotations

import pytest

from app.investigation.enums import DatasetKind
from app.rules import spec_rules  # noqa: F401 - registers every implementation
from app.rules.catalogue import READ_AS_DATA, catalogue
from app.rules.registry import all_rules
from app.rules.rulebook import rulebook


@pytest.fixture(scope="module")
def groups():
    return catalogue()


@pytest.fixture(scope="module")
def rows(groups):
    return [rule for group in groups for rule in group.rules]


class TestEverythingThatRunsIsListed:
    def test_every_rulebook_rule_appears(self, rows):
        listed = {rule.code for rule in rows if rule.source == "rulebook"}
        declared = set(rulebook().by_id())
        assert declared - listed == set(), "a rule the engine runs is missing from the catalogue"

    def test_every_platform_check_appears(self, rows):
        listed = {rule.code for rule in rows if rule.source == "platform"}
        registered = {rule.spec.code for rule in all_rules()}
        assert registered - listed == set()

    def test_nothing_appears_that_neither_registry_declares(self, rows):
        known = set(rulebook().by_id()) | {rule.spec.code for rule in all_rules()}
        assert {rule.code for rule in rows} - known == set()

    def test_a_rule_reading_two_documents_is_listed_under_both(self, groups):
        """And names the other, so neither listing implies it runs alone."""
        by_doc = {group.document_kind: {rule.code for rule in group.rules} for group in groups}
        # VAT-MATH-020 compares the return against the sales register.
        assert "VAT-MATH-020" in by_doc[DatasetKind.VAT_RETURN.value]
        assert "VAT-MATH-020" in by_doc[DatasetKind.SALES_REGISTER.value]

        for group in groups:
            for rule in group.rules:
                if rule.code != "VAT-MATH-020":
                    continue
                assert rule.also_requires, "the other side of the comparison is not named"
                assert group.label not in rule.also_requires


class TestNeedingADocumentAndApplyingToOneAreDifferentClaims:
    """The spec reads ``required_documents`` two ways, and so must the page.

    A reconciliation has no half: it waits until both documents are there. A
    completeness or format rule names every document it covers and runs over
    whichever of them arrived. Printing "also needs" on the second kind would
    tell a reader that a check which is running is blocked - the opposite of
    what the catalogue is for.
    """

    def test_a_rule_that_merely_covers_several_documents_does_not_need_them(self, rows):
        # DATA-011 tests dates on all four documents that carry one.
        covers = [rule for rule in rows if rule.code == "DATA-011"]
        assert covers, "DATA-011 is missing from the catalogue"
        assert all(not rule.requires_all for rule in covers)
        assert any(rule.also_requires for rule in covers)

    def test_a_reconciliation_needs_both_sides(self, rows):
        both = [rule for rule in rows if rule.code == "REC-OUT-001"]
        assert both
        assert all(rule.requires_all for rule in both)

    def test_every_platform_check_needs_all_of_its_documents(self, rows):
        """The executor drops one whose datasets are not all present."""
        platform = [rule for rule in rows if rule.source == "platform"]
        assert all(rule.requires_all for rule in platform)


class TestADocumentNobodyChecksSaysSo:
    def test_a_readable_document_with_no_rule_is_still_a_group(self, groups):
        """The answer a transparency page exists to give.

        Purchase invoices are parsed and held like any other dataset and no
        deterministic rule examines one. Dropping the empty group would let that
        read as a document the platform does not handle, when what is true is
        that it handles it and checks nothing.
        """
        empty = {group.document_kind for group in groups if not group.rules}
        assert DatasetKind.PURCHASE_INVOICE.value in empty

    def test_every_readable_document_is_accounted_for(self, groups):
        assert [group.document_kind for group in groups] == [kind.value for kind in READ_AS_DATA]


class TestNothingIsWrittenForTheCatalogue:
    """Every cell traces back to a registry, or is empty."""

    def test_a_rulebook_row_quotes_the_rule(self, rows):
        by_id = rulebook().by_id()
        for row in (rule for rule in rows if rule.source == "rulebook"):
            rule = by_id[row.code]
            assert row.expected_condition == rule.formula
            assert row.what_is_checked == rule.domain
            # The rulebook names rules by id and gives them no separate name.
            assert row.name == ""

    def test_a_platform_row_quotes_the_check(self, rows):
        by_code = {rule.spec.code: rule.spec for rule in all_rules()}
        for row in (rule for rule in rows if rule.source == "platform"):
            spec = by_code[row.code]
            assert row.name == spec.name
            assert row.what_is_checked == spec.what_is_checked

    def test_a_check_stating_no_threshold_is_left_empty(self, rows):
        """Not filled in with one, which would state a rule nobody wrote.

        The analytical and evidence checks measure something an auditor judges.
        There is no number to put in the column, and the page says so rather
        than inventing a threshold to make the table look uniform.
        """
        platform = [rule for rule in rows if rule.source == "platform"]
        assert platform, "no platform checks reached the catalogue"
        assert all(rule.expected_condition == "" for rule in platform)

    def test_severities_are_the_rules_own(self, rows):
        allowed = {"Critical", "High", "Medium", "Low", "Informational"}
        assert {rule.severity for rule in rows} <= allowed
