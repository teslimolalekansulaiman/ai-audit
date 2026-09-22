"""Rules 24 and 26, and the column that tells them apart.

An auditor looked at the Readings screen and said rules 24 and 26 were exactly
the same and one of them should be removed. On what the screen was showing,
they were right: identical test, identical action, identical articles. The only
thing separating the two was a title we wrote ourselves.

They are not the same rule. The schedule states the test once and applies it
twice, to two populations that are mutually exclusive and that a VAT auditor
treats differently:

    24  Standard-rated imports with VAT **paid** at Customs
    26  Standard-rated imports with VAT **deferred** at Customs

The tax was collected at the border on one and self-accounted in the return on
the other. The question put to both - whether the nature of what was imported
relates to the business activity, and whether Article 50 blocks the deduction -
is the same question; the declarations it is put to, and the consequence of the
answer, are not. Deleting either would stop a whole regime's imports being
looked at, silently, because the rule that looked at them would be gone.

What was actually wrong: ``ScheduleRow.document`` - the schedule's own column,
transcribed from the start - was read by nothing. So the tests here are less
about rules 24 and 26 than about the class of defect: **two rules that present
identically on screen are one rule as far as anybody using it is concerned**,
whatever the code knows about their populations.
"""

import pytest

from app.domain import rule_schedule
from app.investigation import populations, readings

pytestmark = pytest.mark.anyio


class TestTheScheduleItself:
    """A transcription, and its columns are load-bearing."""

    def test_twenty_four_and_twenty_six_state_the_same_test_word_for_word(self):
        """Not a defect - the schedule really does state it twice. Pinned so
        that a later reader meeting these two does not 'fix' the transcription
        to make them look different from each other."""
        paid = rule_schedule.row("24")
        deferred = rule_schedule.row("26")

        assert paid.rule == deferred.rule
        assert paid.action == deferred.action
        assert paid.articles == deferred.articles

    def test_and_differ_in_the_only_column_that_matters(self):
        paid = rule_schedule.row("24")
        deferred = rule_schedule.row("26")

        assert paid.document != deferred.document
        assert "paid at Customs" in paid.document
        assert "deferred at Customs" in deferred.document

    def test_the_same_holds_of_twenty_three_and_twenty_five(self):
        """The comparison pair, one regime each, on the same pattern. Here so
        that the next person to notice a duplicate finds the answer rather than
        repeating the investigation."""
        assert rule_schedule.row("23").rule == rule_schedule.row("25").rule
        assert rule_schedule.row("23").document != rule_schedule.row("25").document

    def test_every_row_says_what_it_is_applied_to(self):
        """A blank here is a bad transcription, and now that the column is on
        screen it would also be a blank line on it."""
        blank = [row.number for row in rule_schedule.schedule() if not row.document.strip()]

        assert blank == []


class TestTheRulesAreDistinguishable:
    """The guard that would have caught this."""

    def test_no_two_reading_rules_present_the_same_schedule_content(self):
        """What the screen shows of the schedule, compared.

        The title is deliberately **not** in this tuple. It is ours, not the
        schedule's, and including it would make this pass on the very bug it
        exists to catch: rules 24 and 26 already had different titles, and an
        auditor reading two cards with the same rule text, the same action and
        the same articles under them still concluded - reasonably - that one
        was a duplicate to be deleted. What has to differ is the schedule's own
        statement of what each rule is applied to.
        """
        seen: dict[tuple[str, ...], str] = {}
        for rule in readings.rules():
            shown = (rule.document, rule.rule_text, rule.action, rule.article)
            duplicate = seen.get(shown)

            assert duplicate is None, f"rules {duplicate} and {rule.number} show the same schedule content"
            seen[shown] = rule.number

    def test_and_that_guard_is_load_bearing(self):
        """Proof the tuple above is not merely unique by luck.

        Take `document` out and rules 24 and 26 collide - which is exactly what
        the screen was doing, and why the fix was to show that column rather
        than to delete a rule.
        """
        without_document = [(rule.rule_text, rule.action, rule.article) for rule in readings.rules()]

        assert len(without_document) != len(set(without_document))

    def test_the_two_import_rules_read_different_populations(self):
        """The substance behind the labels. Same question, disjoint rows: one
        regime's declarations are the ones the border collected tax on, the
        other's are the ones cleared with it deferred to the return."""
        paid = next(rule for rule in readings.rules() if rule.number == "24")
        deferred = next(rule for rule in readings.rules() if rule.number == "26")

        asked = {question.key for question in paid.questions}
        assert asked == {question.key for question in deferred.questions}

        paid_populations = {q.population.key for q in paid.questions if q.population}
        deferred_populations = {q.population.key for q in deferred.questions if q.population}

        assert paid_populations == {populations.IMPORTS_VAT_PAID.key}
        assert deferred_populations == {populations.IMPORTS_VAT_DEFERRED.key}
        assert paid_populations.isdisjoint(deferred_populations)

    def test_a_declaration_belongs_to_one_regime_or_neither(self):
        """Why deleting one rule would lose rows rather than duplicate them.
        The two tests are mutually exclusive, so the populations never overlap
        and one rule cannot stand in for the other."""
        assert populations.IMPORTS_VAT_PAID.belongs is not populations.IMPORTS_VAT_DEFERRED.belongs

        class Line:
            def __init__(self, vat):
                self.vat_amount = vat

        for vat in (None, 0, 1500):
            line = Line(vat)
            collected = populations.IMPORTS_VAT_PAID.belongs(line)
            deferred = populations.IMPORTS_VAT_DEFERRED.belongs(line)

            assert not (collected and deferred), f"VAT {vat} lands in both regimes"


class TestItReachesTheScreen:
    """Transcribing a column and never showing it is the same as not having it."""

    async def test_the_readings_tab_says_which_regime_each_rule_is_about(self, client, investigated):
        body = (await client.get(f"/api/cases/{investigated}/investigation/readings")).json()
        by_number = {rule["number"]: rule for rule in body["rules"]}

        assert "paid at Customs" in by_number["24"]["document"]
        assert "deferred at Customs" in by_number["26"]["document"]

    async def test_every_rule_on_the_tab_carries_it(self, client, investigated):
        body = (await client.get(f"/api/cases/{investigated}/investigation/readings")).json()

        assert all(rule["document"].strip() for rule in body["rules"])
