"""Populations an auditor can work, and the one row they take back out.

The Readings screen listed descriptions. An auditor's question is not "what does
line forty say" but "how much of this register is hospitality, and what would
take it back out", and the answer was scattered one row at a time across a list
of eighty-seven.

Grouping answers that. It also creates the failure this file is mostly about: a
decision taken over a heading is a decision taken over every row under it, and
the seventeenth catering invoice is the one with a contract behind it. So a
group decision covers the rows still selected when it is taken, a row the
auditor excluded carries their reason, and the classification is untouched -
excluding a row says this decision is not about it, never that the words mean
something else.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

from app.ai.criteria import Criteria, Engager, Label
from app.investigation import reading_groups as G
from app.investigation.enums import GroupDecision, OverrideAction, ReadingSource
from app.investigation.readings import rules

QUESTION = Criteria(
    label="TEST",
    obligation="o",
    criteria="c",
    engaging=(Engager("catering", "A50_HOSPITALITY"), Engager("fuel", "A50_VEHICLE_FUEL")),
    disqualifying=(),
)

PLAIN = Criteria(label="PLAIN", obligation="o", criteria="c")


def reading(label, *, limb="", disqualifier="", reason="r"):
    from app.investigation.receipts import Reading

    return Reading(
        wording="w",
        key="w",
        label=label,
        reason=reason,
        engaged_under=limb,
        disqualifier=disqualifier,
    )


def member(n, *, amount="100.00", tax="15.00", wording="w"):
    return G.Member(
        row_id=uuid.UUID(int=n),
        source_kind=ReadingSource.REGISTER_ROW.value,
        reference=f"INV-{n}",
        occurred_on=None,
        counterparty=f"Supplier {n}",
        description="catering",
        amount=Decimal(amount),
        tax=Decimal(tax),
        wording_key=wording,
    )


#: The limbs the test question declares, as :func:`key_of` receives them.
LIMBS = ("A50_HOSPITALITY", "A50_VEHICLE_FUEL")


class TestWhichGroupAReadingPutsARowIn:
    def test_a_limb_names_the_group(self):
        assert G.key_of(reading(Label.ENGAGES, limb="A50_HOSPITALITY"), limbs=LIMBS) == ("A50_HOSPITALITY")

    def test_engaging_with_no_limb_is_its_own_group_not_a_silence(self):
        """A gap somebody can close by looking, and it has to be visible to be closed."""
        assert G.key_of(reading(Label.ENGAGES), limbs=LIMBS) == G.ENGAGED_UNPLACED

    def test_a_limb_the_question_no_longer_states_is_still_engaged(self):
        """The one the screen found, and the worst of the three to get wrong.

        The sweep drops a limb a model invents, so this is not that. It is a
        limb that was real when the reading was written and has since been
        renamed: the key survives in the database, nothing declares it any
        more, and every branch of the taxonomy falls through to the one that
        reads an unrecognised key as a declared exclusion. That filed a line
        Article 50 reached among the lines it did not - a heading reading
        "outside the criteria" over 128 transactions and SAR 2.8m of them.
        """
        stale = reading(Label.ENGAGES, limb="A50_RESTRICTED_VEHICLE")
        assert G.key_of(stale, limbs=LIMBS) == G.ENGAGED_UNPLACED
        assert G.kind_of(G.key_of(stale, limbs=LIMBS)) is G.Kind.ENGAGED

    def test_a_question_with_no_limbs_has_one_engaged_group(self):
        assert G.key_of(reading(Label.ENGAGES), limbs=()) == G.ENGAGED

    def test_a_declared_exclusion_names_the_group(self):
        assert (
            G.key_of(reading(Label.NOT_ENGAGED, disqualifier="INTERNAL_TRANSFER"), limbs=())
            == "INTERNAL_TRANSFER"
        )

    def test_reached_with_an_exception_is_not_ordinary(self):
        """The fold that had to be undone.

        "Hospitality, but the employer is obliged to provide it" and "raw
        materials" are opposite arguments. One heading over both hides the one
        worth reading.
        """
        assert G.key_of(reading(Label.EXCLUDED), limbs=LIMBS) == G.RESCUED
        assert G.key_of(reading(Label.NOT_ENGAGED), limbs=LIMBS) == G.ORDINARY

    def test_unclear_and_unread_are_two_answers(self):
        assert G.key_of(reading(Label.UNCLEAR), limbs=LIMBS) == G.UNCLEAR
        assert G.key_of(None, limbs=LIMBS) == G.UNREAD


class TestWhatAGroupSays:
    def test_a_limb_carries_its_exception_and_its_citation(self):
        """A heading with a count beside it reads as a finding unless something
        on it says otherwise. This is that something."""
        [group] = G.assemble(QUESTION, [(member(1), reading(Label.ENGAGES, limb="A50_HOSPITALITY"))])
        assert group.label == "Hospitality and catering of food and drink"
        assert "obliges" in group.exception
        assert group.citation == "Implementing Regulations, Article 50(1)(b)"

    def test_a_group_that_is_not_a_provision_cites_nothing(self):
        [group] = G.assemble(PLAIN, [(member(1), reading(Label.UNCLEAR))])
        assert group.citation == ""
        assert group.exception == ""

    def test_the_money_is_the_selected_rows(self):
        groups = G.assemble(
            QUESTION,
            [(member(n), reading(Label.ENGAGES, limb="A50_HOSPITALITY")) for n in (1, 2, 3)],
        )
        assert groups[0].total == 3
        assert groups[0].amount == Decimal("300.00")
        assert groups[0].tax == Decimal("45.00")

    def test_it_counts_the_distinct_descriptions_behind_it(self):
        """Forty rows carrying one wording were settled by one reading, and an
        auditor reviewing the group is reviewing that reading."""
        rows = [(member(n, wording="w"), reading(Label.ENGAGES, limb="A50_VEHICLE_FUEL")) for n in (1, 2)]
        rows.append((member(3, wording="other"), reading(Label.ENGAGES, limb="A50_VEHICLE_FUEL")))
        [group] = G.assemble(QUESTION, rows)
        assert group.total == 3
        assert group.wordings == 2

    def test_worst_first(self):
        """Engaged before unsettled before rescued before ordinary, then by tax."""
        rows = [
            (member(1, tax="5.00"), reading(Label.NOT_ENGAGED)),
            (member(2, tax="90.00"), reading(Label.ENGAGES, limb="A50_HOSPITALITY")),
            (member(3, tax="10.00"), reading(Label.UNCLEAR)),
            (member(4, tax="99.00"), reading(Label.EXCLUDED)),
            (member(5, tax="95.00"), reading(Label.ENGAGES, limb="A50_VEHICLE_FUEL")),
        ]
        got = [g.kind for g in G.assemble(QUESTION, rows)]
        assert got == [G.Kind.ENGAGED, G.Kind.ENGAGED, G.Kind.UNSETTLED, G.Kind.RESCUED, G.Kind.ORDINARY]

    def test_an_empty_population_makes_no_groups(self):
        assert G.assemble(QUESTION, []) == []

    def test_only_an_engaged_or_rescued_group_can_be_decided(self):
        """Nothing to confirm about raw materials, and nothing to do about a
        row nobody has read except read it."""
        assert G.decidable(G.Kind.ENGAGED)
        assert G.decidable(G.Kind.RESCUED)
        assert not G.decidable(G.Kind.ORDINARY)
        assert not G.decidable(G.Kind.UNSETTLED)


class TestTheRowTheAuditorTakesOut:
    """Eighteen catering transactions, seventeen relevant, one with an explanation."""

    def _eighteen(self, overrides=None):
        rows = [(member(n), reading(Label.ENGAGES, limb="A50_HOSPITALITY")) for n in range(1, 19)]
        return G.assemble(QUESTION, rows, overrides=overrides or {})

    def test_without_an_override_every_row_is_selected(self):
        [group] = self._eighteen()
        assert group.total == 18
        assert len(group.selected) == 18
        assert group.excluded == ()

    def test_one_excluded_row_leaves_seventeen(self):
        [group] = self._eighteen(
            {
                uuid.UUID(int=9): G.Override(
                    row_id=uuid.UUID(int=9),
                    excluded=True,
                    reason="Contractual obligation to feed site staff; obtaining the contract.",
                )
            }
        )
        assert group.total == 18
        assert len(group.selected) == 17
        assert len(group.excluded) == 1
        assert "Contractual obligation" in group.excluded[0].exclusion_reason

    def test_the_figure_beside_the_heading_is_what_the_decision_covers(self):
        """Showing the population's total beside a decision covering less of it
        is how a letter comes to claim more than the auditor agreed."""
        [group] = self._eighteen(
            {uuid.UUID(int=9): G.Override(row_id=uuid.UUID(int=9), excluded=True, reason="r")}
        )
        assert group.amount == Decimal("1700.00")
        assert group.tax == Decimal("255.00")

    def test_an_excluded_row_keeps_its_classification(self):
        """Excluding a row is a statement about this decision, not a claim that
        the description means something else."""
        [group] = self._eighteen(
            {uuid.UUID(int=9): G.Override(row_id=uuid.UUID(int=9), excluded=True, reason="r")}
        )
        assert group.excluded[0].wording_key == "w"
        assert group.excluded[0].description == "catering"

    def test_a_moved_row_leaves_the_group_and_says_where_it_came_from(self):
        groups = G.assemble(
            QUESTION,
            [(member(n), reading(Label.ENGAGES, limb="A50_HOSPITALITY")) for n in (1, 2)],
            overrides={
                uuid.UUID(int=2): G.Override(
                    row_id=uuid.UUID(int=2),
                    reason="A works canteen, not entertainment.",
                    to_group="A50_VEHICLE_FUEL",
                )
            },
        )
        by_key = {g.key: g for g in groups}
        assert by_key["A50_HOSPITALITY"].total == 1
        moved = by_key["A50_VEHICLE_FUEL"]
        assert moved.total == 1
        assert moved.members[0].moved_from == "A50_HOSPITALITY"
        # A silent move would read as the model having placed it there, which
        # is a claim the record cannot support.
        assert moved.members[0].selected


class TestWhatEachRuleMayDecide:
    """Declared on the question, not on the screen that draws the buttons."""

    def _question(self, number, key):
        rule = next(r for r in rules() if r.number == number)
        return next(q for q in rule.questions if q.key == key)

    def test_rule_15_may_confirm_a_finding(self):
        assert GroupDecision.CONFIRM_FINDING in self._question("15", "PR-BLK").decisions

    def test_rule_16_may_not(self):
        """Article 49 raises an observation. It does not disallow."""
        offered = self._question("16", "RULE-16").decisions
        assert GroupDecision.CONFIRM_FINDING not in offered
        assert GroupDecision.REQUEST_INFORMATION in offered
        assert GroupDecision.DISREGARD in offered

    def test_every_question_offers_at_least_asking_and_dropping(self):
        for rule in rules():
            for question in rule.questions:
                assert GroupDecision.REQUEST_INFORMATION in question.decisions, question.key
                assert GroupDecision.DISREGARD in question.decisions, question.key


class TestTheStore:
    async def test_an_override_round_trips(self, session, case_id):
        from app.investigation import group_store

        row = uuid.uuid4()
        await group_store.override(
            session,
            uuid.UUID(str(case_id)),
            "PR-BLK",
            source_kind=ReadingSource.REGISTER_ROW,
            row_id=row,
            action=OverrideAction.EXCLUDE,
            reason="Contract obtained.",
            actor="auditor@example.invalid",
        )
        held = await group_store.overrides_for(session, uuid.UUID(str(case_id)), "PR-BLK")
        assert held[row].excluded
        assert held[row].reason == "Contract obtained."

    async def test_a_second_override_replaces_the_first(self, session, case_id):
        """Somebody who excluded a row and then moved it is saying where it
        belongs now, and making them delete the first answer to say so is a
        step that teaches nothing."""
        from app.investigation import group_store

        case = uuid.UUID(str(case_id))
        row = uuid.uuid4()
        await group_store.override(
            session,
            case,
            "PR-BLK",
            source_kind=ReadingSource.REGISTER_ROW,
            row_id=row,
            action=OverrideAction.EXCLUDE,
            reason="first",
        )
        await group_store.override(
            session,
            case,
            "PR-BLK",
            source_kind=ReadingSource.REGISTER_ROW,
            row_id=row,
            action=OverrideAction.MOVE,
            reason="second",
            to_group="A50_VEHICLE_FUEL",
        )
        held = await group_store.overrides_for(session, case, "PR-BLK")
        assert len(held) == 1
        assert not held[row].excluded
        assert held[row].to_group == "A50_VEHICLE_FUEL"
        assert held[row].reason == "second"

    async def test_an_override_is_scoped_to_one_question(self, session, case_id):
        """A purchase is read for Article 50 and again for Article 49, and an
        exclusion from one says nothing about the other."""
        from app.investigation import group_store

        row = uuid.uuid4()
        await group_store.override(
            session,
            uuid.UUID(str(case_id)),
            "PR-BLK",
            source_kind=ReadingSource.REGISTER_ROW,
            row_id=row,
            action=OverrideAction.EXCLUDE,
            reason="r",
        )
        assert await group_store.overrides_for(session, uuid.UUID(str(case_id)), "RULE-16") == {}

    async def test_clearing_puts_the_row_back(self, session, case_id):
        from app.investigation import group_store

        row = uuid.uuid4()
        await group_store.override(
            session,
            uuid.UUID(str(case_id)),
            "PR-BLK",
            source_kind=ReadingSource.REGISTER_ROW,
            row_id=row,
            action=OverrideAction.EXCLUDE,
            reason="r",
        )
        assert await group_store.clear_override(session, uuid.UUID(str(case_id)), "PR-BLK", row)
        assert await group_store.overrides_for(session, uuid.UUID(str(case_id)), "PR-BLK") == {}

    async def test_a_decision_freezes_the_rows_it_covered(self, session, case_id):
        from app.investigation import group_store

        covered = [uuid.uuid4() for _ in range(17)]
        held = await group_store.decide(
            session,
            uuid.UUID(str(case_id)),
            "PR-BLK",
            "A50_HOSPITALITY",
            decision=GroupDecision.CONFIRM_FINDING,
            members=covered,
            note="Seventeen; the eighteenth has a contract.",
            actor="auditor@example.invalid",
        )
        assert len(held.members) == 17

        # Two more rows arrive in a later round. The decision is not a decision
        # over nineteen, and the two are not hidden either.
        added, gone = group_store.drifted(held, [*covered, uuid.uuid4(), uuid.uuid4()])
        assert (added, gone) == (2, 0)

    async def test_a_decision_can_be_amended(self, session, case_id):
        from app.investigation import group_store

        case = uuid.UUID(str(case_id))
        await group_store.decide(
            session,
            case,
            "PR-BLK",
            "A50_HOSPITALITY",
            decision=GroupDecision.CONFIRM_FINDING,
            members=[uuid.uuid4()],
        )
        again = await group_store.decide(
            session,
            case,
            "PR-BLK",
            "A50_HOSPITALITY",
            decision=GroupDecision.DISREGARD,
            members=[],
            note="Withdrawn.",
        )
        assert again.decision is GroupDecision.DISREGARD
        held = await group_store.decisions_for(session, case, "PR-BLK")
        assert len(held) == 1
