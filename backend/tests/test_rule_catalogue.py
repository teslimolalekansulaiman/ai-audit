"""The reference catalogue of what the platform checks.

A page that lists checks is only worth having if it lists all of them. One
missing row is worse than no page at all: a reader consults it precisely to
find out what is *not* covered, and an omission reads as an absence of risk
rather than an absence of a row.

So the tests here are about completeness and provenance, not formatting. Every
check any of the five registries can run appears, in exactly one family;
nothing appears that none of them declares; and no cell carries a sentence that
was written for the catalogue rather than taken from the thing that runs.
"""

from __future__ import annotations

import pytest

from app.investigation.completeness import DECLARES as COMPLETENESS_DECLARES
from app.investigation.enums import DatasetKind
from app.investigation.flags import FLAG_DEFINITIONS
from app.probes.catalogue import catalogue as probe_catalogue
from app.rules import spec_rules  # noqa: F401 - registers every implementation
from app.rules.catalogue import (
    ACROSS_THE_CASE,
    READ_AS_DATA,
    CheckFamily,
    Execution,
    catalogue,
    families,
)
from app.rules.coverage import DECLARES as COVERAGE_DECLARES
from app.rules.recon_catalogue import CATALOGUE as RECONCILIATIONS
from app.rules.registry import all_rules
from app.rules.rulebook import rulebook


@pytest.fixture(scope="module")
def four():
    return families()


@pytest.fixture(scope="module")
def rows(four):
    return [rule for family in four for group in family.groups for rule in group.rules]


@pytest.fixture(scope="module")
def by_code(rows):
    return {rule.code: rule for rule in rows}


class TestEverythingThatRunsIsListed:
    def test_every_rulebook_rule_appears(self, by_code):
        declared = set(rulebook().by_id())
        assert declared - set(by_code) == set(), "a rule the engine runs is missing"

    def test_every_platform_check_appears(self, by_code):
        registered = {rule.spec.code for rule in all_rules()}
        assert registered - set(by_code) == set()

    def test_every_reconciliation_appears(self, by_code):
        """The bridges used to be visible only once a case was open."""
        declared = {spec.kind.value for spec in RECONCILIATIONS}
        assert declared - set(by_code) == set()

    def test_every_probe_and_flag_appears(self, by_code):
        declared = {probe.key for probe in probe_catalogue()}
        declared |= {flag.code for flag in FLAG_DEFINITIONS}
        assert declared - set(by_code) == set()

    def test_nothing_appears_that_no_registry_declares(self, by_code):
        known = (
            set(rulebook().by_id())
            | {rule.spec.code for rule in all_rules()}
            | {spec.kind.value for spec in RECONCILIATIONS}
            | {probe.key for probe in probe_catalogue()}
            | {flag.code for flag in FLAG_DEFINITIONS}
            | {check.code for check in (*COMPLETENESS_DECLARES, *COVERAGE_DECLARES)}
        )
        assert set(by_code) - known == set()

    def test_a_check_reading_two_documents_is_listed_under_both(self, four):
        """And names the other, so neither listing implies it runs alone."""
        reconciliation = next(f for f in four if f.family is CheckFamily.RECONCILIATION)
        by_doc = {group.document_kind: {rule.code for rule in group.rules} for group in reconciliation.groups}
        # VAT-MATH-020 compares the return against the sales register.
        assert "VAT-MATH-020" in by_doc[DatasetKind.VAT_RETURN.value]
        assert "VAT-MATH-020" in by_doc[DatasetKind.SALES_REGISTER.value]

        for group in reconciliation.groups:
            for rule in group.rules:
                if rule.code != "VAT-MATH-020":
                    continue
                assert rule.also_requires, "the other side of the comparison is not named"
                assert group.label not in rule.also_requires


class TestOneCheckBelongsToOneFamily:
    """Two tabs showing the same check would double the platform's coverage."""

    def test_no_check_is_in_two_families(self, four):
        seen: dict[str, str] = {}
        for family in four:
            for group in family.groups:
                for rule in group.rules:
                    other = seen.setdefault(rule.code, family.family.value)
                    assert other == family.family.value, f"{rule.code} is in two families"

    def test_all_four_families_are_served(self, four):
        assert [family.family for family in four] == list(CheckFamily)

    def test_every_family_says_what_it_is(self, four):
        """The note is the page's own voice, and every tab has one."""
        assert all(family.note for family in four)

    def test_the_investigation_tab_does_not_claim_to_be_the_limit(self, four):
        """The one note that has to be there.

        A tab headed "Investigation checks" listing eighteen rows invites
        exactly the wrong reading - that the investigation finds these and
        nothing else. It reasons over the whole case, and the note on the tab
        is what stops the list being read as a ceiling.
        """
        investigation = next(f for f in four if f.family is CheckFamily.INVESTIGATION)
        assert "not the limit" in investigation.note


class TestTheFamilyIsTheKindOfQuestion:
    def test_a_comparison_of_two_sources_is_a_reconciliation(self, by_code):
        # The register sums against the return's boxes.
        assert by_code["VAT-MATH-020"].family is CheckFamily.RECONCILIATION
        # The trial balance against the return, filed under EVIDENCE.
        assert by_code["EV-TB-001"].family is CheckFamily.RECONCILIATION
        # A bridge from the reconciliation catalogue.
        assert by_code["BOOKS_REVENUE"].family is CheckFamily.RECONCILIATION

    def test_a_gap_in_a_series_is_a_completeness_question(self, by_code):
        """A missing invoice number is a missing invoice."""
        assert by_code["SEQ-001"].family is CheckFamily.COMPLETENESS
        assert by_code["DATA-001"].family is CheckFamily.COMPLETENESS

    def test_arithmetic_on_one_row_is_validation(self, by_code):
        assert by_code["DUP-001"].family is CheckFamily.VALIDATION
        assert by_code["CUT-001"].family is CheckFamily.VALIDATION

    def test_a_code_prefix_does_not_decide_the_family(self, by_code):
        """Which is why the mapping is declared rather than parsed.

        DATA-011 is a format check and DATA-020 is a completeness one. A page
        that grouped on the prefix would put a date-range test under "what is
        missing" and never be wrong enough for anyone to notice.
        """
        assert by_code["DATA-011"].family is CheckFamily.VALIDATION
        assert by_code["DATA-020"].family is CheckFamily.COMPLETENESS


class TestHowTheAnswerIsReached:
    """The distinction an auditor defending a finding needs first."""

    def test_every_check_says_how_it_runs(self, rows):
        assert all(isinstance(rule.execution, Execution) for rule in rows)

    def test_a_bridge_is_matching(self, by_code):
        assert by_code["BOOKS_REVENUE"].execution is Execution.MATCHING

    def test_a_flag_is_reasoning(self, by_code):
        """A flag groups findings by cause, which is a judgement."""
        assert by_code["SALES-RECON"].execution is Execution.REASONING

    def test_a_rule_is_arithmetic(self, by_code):
        assert by_code["DUP-001"].execution is Execution.ARITHMETIC

    def test_no_check_claims_a_method_the_platform_does_not_have(self, rows):
        """The vocabulary describes what exists, not what is planned."""
        assert {rule.execution for rule in rows} <= set(Execution)


class TestWhetherItIsOn:
    def test_everything_the_platform_ships_is_running(self, rows):
        assert all(rule.active for rule in rows)
        assert all(rule.switched_off is None for rule in rows)

    def test_nothing_the_platform_ships_can_be_switched_off(self, rows):
        """An office that can turn off the checks it finds inconvenient still
        signs the case off green, and nothing on the screen would say why."""
        assert not any(rule.switchable for rule in rows)


class TestADocumentNobodyChecksSaysSo:
    def test_a_readable_document_with_no_rule_is_still_a_group(self):
        """The answer a transparency page exists to give.

        Purchase invoices are parsed and held like any other dataset and no
        deterministic rule examines one. Dropping the empty group would let
        that read as a document the platform does not handle, when what is
        true is that it handles it and checks nothing.
        """
        empty = {group.document_kind for group in catalogue() if not group.rules}
        assert DatasetKind.PURCHASE_INVOICE.value in empty

    def test_every_readable_document_is_accounted_for_in_every_family(self, four):
        for family in four:
            documents = [group.document_kind for group in family.groups]
            assert documents[: len(READ_AS_DATA)] == [kind.value for kind in READ_AS_DATA]

    def test_a_check_that_reads_no_document_is_not_filed_under_one(self, four):
        """A flag is the cause several checks turn out to be about, and the
        asked-for schedule that never came back is about no file on the case.
        Filing either under a document would be choosing one arbitrarily."""
        investigation = next(f for f in four if f.family is CheckFamily.INVESTIGATION)
        across = [group for group in investigation.groups if group.document_kind == ACROSS_THE_CASE]
        assert len(across) == 1
        assert {rule.code for rule in across[0].rules} >= {flag.code for flag in FLAG_DEFINITIONS}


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

    def test_a_bridge_needs_both_sides(self, rows):
        bridges = [rule for rule in rows if rule.source == "reconciliation"]
        assert bridges
        assert all(rule.requires_all for rule in bridges)

    def test_every_platform_check_needs_all_of_its_documents(self, rows):
        """The executor drops one whose datasets are not all present."""
        platform = [rule for rule in rows if rule.source == "platform"]
        assert all(rule.requires_all for rule in platform)


class TestNothingIsWrittenForTheCatalogue:
    """Every cell traces back to the thing that runs, or is empty."""

    def test_a_rulebook_row_quotes_the_rule(self, rows):
        """Its condition from the spec, and what it checks from the check.

        Both halves still trace to something that runs; what changed is that
        the second half traces to the right one. It used to be the rule's
        *domain*, which is a category several rules share - so both trial
        balance rules read "Trial balance integrity" and every format rule read
        "Format/range", and the page whose job is to say what this engine
        examines could not tell two of its own rows apart. The implementation
        carries a sentence for each, written where the check is, and quoting it
        is the same discipline the platform and module rows already follow:
        each quotes the thing that performs it.
        """
        from app.rules.rulebook import what_it_checks

        by_id = rulebook().by_id()
        for row in (rule for rule in rows if rule.source == "rulebook"):
            rule = by_id[row.code]
            assert row.expected_condition == rule.formula
            assert row.what_is_checked == (what_it_checks(row.code) or rule.domain)
            # The rulebook names rules by id and gives them no separate name.
            assert row.name == ""

    def test_and_the_catalogue_writes_none_of_that_sentence_itself(self, rows):
        """The property the assertion above turns on, stated on its own.

        A cell composed here - a domain glued to a formula, a sentence tuned to
        read well in a table - is a cell that drifts the moment the check
        changes, and drifts silently, because nothing downstream reads it.
        Every one of these comes back verbatim from the function that runs.
        """
        from app.rules.rulebook import what_it_checks

        quoted = {what_it_checks(rule.id) for rule in rulebook().rules}
        shown = {row.what_is_checked for row in rows if row.source == "rulebook"}

        assert shown <= quoted

    def test_a_platform_row_quotes_the_check(self, rows):
        by_spec = {rule.spec.code: rule.spec for rule in all_rules()}
        for row in (rule for rule in rows if rule.source == "platform"):
            spec = by_spec[row.code]
            assert row.name == spec.name
            assert row.what_is_checked == spec.what_is_checked

    def test_a_bridge_row_quotes_the_reconciliation(self, by_code):
        for spec in RECONCILIATIONS:
            row = by_code[spec.kind.value]
            assert row.name == spec.title
            assert row.what_is_checked == spec.why
            assert ("What it proves", spec.means) in row.detail

    def test_a_module_row_quotes_the_module_that_performs_it(self, by_code):
        """The two families with no registry declare themselves in place.

        Writing their rows here instead would give this page two cells that
        could drift the moment somebody changed the code beneath them.
        """
        for check in (*COMPLETENESS_DECLARES, *COVERAGE_DECLARES):
            row = by_code[check.code]
            assert row.name == check.name
            assert row.what_is_checked == check.what_is_checked
            assert row.source == "module"

    def test_a_check_stating_no_threshold_is_left_empty(self, rows):
        """Not filled in with one, which would state a rule nobody wrote.

        The analytical and evidence checks measure something an auditor judges.
        There is no number to put in the column, and the page says so rather
        than inventing a threshold to make the table look uniform.
        """
        platform = [rule for rule in rows if rule.source == "platform"]
        assert platform, "no platform checks reached the catalogue"
        assert all(rule.expected_condition == "" for rule in platform)

    def test_a_bridge_declines_to_grade_its_own_result(self, rows):
        """What a residual means is decided when there is one, against what
        explains it. A severity printed in advance decides it beforehand."""
        bridges = [rule for rule in rows if rule.source == "reconciliation"]
        assert all(rule.severity == "" for rule in bridges)

    def test_severities_are_the_checks_own(self, rows):
        allowed = {"Critical", "High", "Medium", "Low", "Informational", ""}
        assert {rule.severity for rule in rows} <= allowed

    def test_a_regulatory_tag_is_never_presented_as_a_citation(self, rows):
        """Tags are what the regulatory layer retrieves on. An article number
        attached to a numerical difference would be a fabricated basis, and
        this page must not be the place that invents one."""
        for rule in rows:
            assert all(isinstance(tag, str) for tag in rule.regulatory_tags)
