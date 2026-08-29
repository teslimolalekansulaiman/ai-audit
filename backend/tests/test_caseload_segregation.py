"""An auditor holds one segment of taxpayer, never both.

Large-taxpayer audits are a different discipline from small and medium ones -
different materiality, different scrutiny, a different set of people qualified
to run them. An officer holding one of each is not a busy officer, it is a
misassignment, and the case has to be unpicked and reassigned once anybody
notices.

So the rule is enforced where a case is assigned rather than reported on a
screen afterwards, and the tests are about the assignment refusing rather than
about the screen colouring it red.
"""

from __future__ import annotations

import pytest

from app.domain.status import TaxpayerSize
from app.domain.team import (
    AUDIT_MANAGERS,
    AUDIT_OFFICERS,
    AUDIT_SUPERVISORS,
    Caseload,
    auto_assign,
    find,
    may_audit,
    officers_for,
)


class TestTheRosterItself:
    def test_every_officer_holds_exactly_one_segment(self):
        for officer in AUDIT_OFFICERS:
            assert officer.caseload is not None, f"{officer.name} has no caseload"

    def test_no_segment_admits_a_size_the_other_does(self):
        """The two segments partition the sizes. No size is in both, none in neither."""
        small_medium = Caseload.SMALL_MEDIUM.sizes
        large = Caseload.LARGE.sizes
        assert small_medium & large == frozenset()
        assert small_medium | large == set(TaxpayerSize)

    def test_both_segments_are_staffed(self):
        """A segment with nobody in it makes every case of that size unassignable."""
        for size in TaxpayerSize:
            assert officers_for(size), f"no officer may take a {size.value} taxpayer"

    def test_staff_who_oversee_rather_than_work_a_case_hold_no_segment(self):
        for person in AUDIT_MANAGERS + AUDIT_SUPERVISORS:
            assert person.caseload is None

    def test_everybody_has_a_title(self):
        """The screen shows it beside the name, so an empty one is a blank box."""
        for person in AUDIT_MANAGERS + AUDIT_SUPERVISORS + AUDIT_OFFICERS:
            assert person.title.strip()


class TestWhoMayTakeWhat:
    @pytest.mark.parametrize("size", [TaxpayerSize.SMALL, TaxpayerSize.MEDIUM])
    def test_a_small_medium_officer_takes_small_and_medium(self, size):
        assert may_audit("Mohammed Al-Balawi", size)

    def test_and_never_a_large_one(self):
        assert not may_audit("Mohammed Al-Balawi", TaxpayerSize.LARGE)

    def test_a_large_officer_takes_large(self):
        assert may_audit("Sara Al-Juhani", TaxpayerSize.LARGE)

    @pytest.mark.parametrize("size", [TaxpayerSize.SMALL, TaxpayerSize.MEDIUM])
    def test_and_never_a_smaller_one(self, size):
        assert not may_audit("Sara Al-Juhani", size)

    def test_a_name_the_roster_does_not_know_is_permitted(self):
        """The roster is a convenience for this deployment, not an identity system.

        Refusing an unknown name would make this module the authority on who
        exists, which it is not - and would reject a real auditor the moment
        staff changed ahead of the file.
        """
        assert may_audit("Someone Not On The Roster", TaxpayerSize.LARGE)

    def test_the_lookup_is_whitespace_tolerant(self):
        assert find("  Sara Al-Juhani  ") is not None


class TestTheSuggestionRespectsIt:
    """A suggestion that has to be corrected teaches the auditor to ignore it."""

    @pytest.mark.parametrize("size", list(TaxpayerSize))
    def test_the_officer_offered_may_take_the_taxpayer(self, size):
        for _ in range(40):  # the choice is random; one pass proves nothing
            assert may_audit(auto_assign(size)["officer"], size)

    def test_a_suggestion_with_no_size_yet_still_names_somebody(self):
        team = auto_assign()
        assert team["officer"] and team["manager"] and team["supervisor"]


class TestTheSeededDemoObeysIt:
    """The demo is the first thing anyone sees, and a broken example teaches the rule wrong."""

    def test_no_seeded_case_crosses_the_segments(self):
        from app.seed_data import SEED_CASES

        crossings = [
            f"{case['name']} ({case['size']}) -> {case['officer']}"
            for case in SEED_CASES
            if not may_audit(case["officer"], TaxpayerSize(case["size"]))
        ]
        assert crossings == []

    def test_no_officer_holds_both_segments_across_the_demo(self):
        """The rule stated the other way round, which is how it would be noticed."""
        from collections import defaultdict

        from app.seed_data import SEED_CASES

        held: dict[str, set[TaxpayerSize]] = defaultdict(set)
        for case in SEED_CASES:
            held[case["officer"]].add(TaxpayerSize(case["size"]))

        for officer, sizes in held.items():
            large = TaxpayerSize.LARGE in sizes
            smaller = bool(sizes & {TaxpayerSize.SMALL, TaxpayerSize.MEDIUM})
            assert not (large and smaller), f"{officer} holds both segments"
