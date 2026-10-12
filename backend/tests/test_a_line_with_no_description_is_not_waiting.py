"""A line that states no description is not waiting for the reader.

Case 8's two undescribed purchases sat in a pile headed "Not yet read", marked
"Waiting for the reader". No reader would ever reach them: there was nothing to
read. A pile that says it is waiting tells the auditor to wait; this one has to
be answered from what else the lines show, or put to the taxpayer.

And beside it, the receipts heading that named the platform's own schedule -
"Not payment for a supply, and not an exclusion rule 22 names" - on a screen an
auditor reads and in a letter the taxpayer does.
"""

from __future__ import annotations

import uuid
from dataclasses import replace
from decimal import Decimal

from app.ai.criteria import Criteria
from app.investigation import reading_groups as G
from app.investigation.correspondence import internal_leaks
from app.investigation.enums import ReadingSource
from app.investigation.questions import EXCLUSION_LABELS

PLAIN = Criteria(label="PLAIN", obligation="o", criteria="c")


def member(n: int, *, description: str = "") -> G.Member:
    return G.Member(
        row_id=uuid.UUID(int=n),
        source_kind=ReadingSource.REGISTER_ROW.value,
        reference=f"INV-{n}",
        occurred_on=None,
        counterparty="AAA3M",
        description=description,
        amount=Decimal("591304.35"),
        tax=Decimal("88695.65"),
    )


class TestNothingToRead:
    def test_an_undescribed_line_is_its_own_pile(self):
        [group] = G.assemble(PLAIN, [(replace(member(1), undescribed=True), None)])
        assert group.key == G.UNDESCRIBED
        assert group.label == "No description to read"

    def test_it_is_still_for_the_auditor_to_settle(self):
        [group] = G.assemble(PLAIN, [(replace(member(1), undescribed=True), None)])
        assert group.kind is G.Kind.UNSETTLED

    def test_a_described_line_nothing_has_read_yet_is_still_waiting(self):
        [group] = G.assemble(PLAIN, [(member(2, description="Toner cartridges"), None)])
        assert group.key == G.UNREAD

    def test_the_two_are_not_one_pile(self):
        groups = G.assemble(
            PLAIN,
            [
                (replace(member(1), undescribed=True), None),
                (member(2, description="Toner cartridges"), None),
            ],
        )
        assert sorted(group.key for group in groups) == sorted([G.UNDESCRIBED, G.UNREAD])


class TestTheReceiptsHeadings:
    def test_no_heading_names_the_platforms_schedule(self):
        """Each is read on the screen and in a letter. None may cite "rule 22"."""
        assert {
            label: internal_leaks(label) for label in EXCLUSION_LABELS.values() if internal_leaks(label)
        } == {}
