"""What a deposit is, asked once per wording and settled by an auditor.

The credit side of a bank statement holds transfers between the taxpayer's own
accounts, owner funding, loans, refunds, insurance proceeds and a good deal
else, and only consideration for a supply is comparable with declared sales.
Reading it is what rule 22 waits on.

Three properties are worth a test each, and all three exist because the obvious
alternative fails:

    asked positively    "is this consideration for a supply", not "is this one
                        of these three exclusions". Asked the other way an
                        insurance payout is none of the three, comes back
                        included, and manufactures a difference
    asked once          per wording, not per row. Two identical descriptions
                        cannot land on opposite sides of one comparison
    agreed before used  a model's reading of four thousand narratives driving a
                        Critical unreviewed is what every other confirm gate on
                        this platform exists to prevent
"""

from __future__ import annotations

import pytest

from app.ai.sweep import Label
from app.investigation import receipts
from app.models import Taxpayer

QUESTION = receipts.RECEIPT_QUESTION.label


class Line:
    def __init__(self, description):
        self.description = description


class Verdict:
    def __init__(self, label, reason="because", account_reference=""):
        self.label = label
        self.reason = reason
        self.account_reference = account_reference


class TestTheQuestionIsAskedPositively:
    def test_it_asks_what_the_deposit_is_for(self):
        """Not which of a list of exclusions it matches.

        Asked as a list, an insurance payout is none of them, comes back as a
        sales receipt, and the comparison reports a difference that is a
        payout. Asked this way it comes back as what it is.
        """
        assert "consideration for a supply" in receipts.RECEIPT_QUESTION.criteria

    def test_the_named_exclusions_are_not_the_only_ones(self):
        """The three the rule names are how answers usually group, not a
        ceiling. The fourth disqualifying fact is the open one, it asks the
        model to say what the line appears to be, and it is marked as one the
        rule does not state - so the comparison can show it apart from the
        three it does rather than netting them off together."""
        catch_all = receipts.RECEIPT_QUESTION.exceptions[-1]
        assert "any other reason" in catch_all.fact
        assert "Say in the reason what it appears to be" in catch_all.fact
        assert catch_all.stated is False

    def test_the_three_the_rule_names_are_there(self):
        joined = " ".join(fact.fact for fact in receipts.RECEIPT_QUESTION.exceptions).lower()
        assert "between accounts the taxpayer itself holds" in joined
        assert "owner" in joined
        assert "loan" in joined

    def test_it_carries_no_taxonomy_of_what_a_deposit_may_be(self):
        """A list of categories would be the keyword list one level up."""
        assert not hasattr(receipts, "CATEGORIES")
        assert not hasattr(receipts, "DEPOSIT_KINDS")


class TestOneReadingPerWording:
    def test_repeated_wordings_are_one_question(self):
        lines = [Line("transfer from ABC 800008")] * 5 + [Line("loan repayment")]
        found = receipts.distinct(lines)
        assert [w.text for w in found] == ["transfer from ABC 800008", "loan repayment"]
        assert [w.count for w in found] == [5, 1]

    def test_spacing_and_case_do_not_make_a_second_wording(self):
        found = receipts.distinct([Line("Transfer  From ABC"), Line("transfer from abc")])
        assert len(found) == 1
        assert found[0].count == 2

    def test_digits_do_make_a_second_wording(self):
        """Masking them would merge a transfer from an account the taxpayer
        holds with one from an account nobody has established - which is the
        distinction the accounts list exists to draw."""
        found = receipts.distinct([Line("transfer from 800008"), Line("transfer from 700007")])
        assert len(found) == 2

    def test_a_line_with_no_description_is_not_a_wording(self):
        assert receipts.distinct([Line(""), Line(None), Line("   ")]) == []

    def test_wordings_are_ordered_as_the_statement_writes_them(self):
        found = receipts.distinct([Line("second"), Line("first"), Line("second")])
        assert [w.text for w in found] == ["second", "first"]

    def test_the_classifier_is_given_wordings_and_not_rows(self):
        wordings = receipts.distinct([Line("a")] * 40 + [Line("b")] * 40)
        assert len(receipts.as_lines(wordings)) == 2

    def test_the_line_sent_carries_no_amount(
        self,
    ):
        """The same guarantee the article path keeps, at this entrance."""
        lines = receipts.as_lines(receipts.distinct([Line("a")]))
        assert not hasattr(lines[0], "amount")
        assert lines[0].description == "a"


class TestWhatAReadingMeans:
    def test_engaging_the_criteria_is_a_sales_receipt(self):
        read = receipts.Reading("w", "w", Label.ENGAGES, "customer paid")
        assert read.is_consideration
        assert not read.is_excluded
        assert not read.is_unclear

    @pytest.mark.parametrize("label", [Label.NOT_ENGAGED, Label.EXCLUDED])
    def test_both_negative_labels_are_one_answer_to_this_question(self, label):
        """Asked positively, a line the criteria do not reach and one an
        exception takes back out are the same answer. The difference matters to
        an article and not to this."""
        read = receipts.Reading("w", "w", label, "a loan")
        assert read.is_excluded
        assert not read.is_consideration

    def test_unclear_is_neither(self):
        read = receipts.Reading("w", "w", Label.UNCLEAR, "says only 'transfer'")
        assert not read.is_consideration
        assert not read.is_excluded
        assert read.is_unclear


# ------------------------------------------------------------ against a database
@pytest.fixture
async def taxpayer(session):
    record = Taxpayer(
        name="Example Trading Co",
        tin="3001234567",
        vat_number="300123456700003",
        contact_phone="+966500000000",
        contact_address="Riyadh",
        email="finance@example.test",
    )
    session.add(record)
    await session.flush()
    return record


@pytest.fixture
def wording():
    return receipts.distinct([Line("transfer from ABC 800008")])[0]


class TestNothingCountsUntilItIsAgreed:
    async def test_a_new_reading_is_not_confirmed(self, session, taxpayer, wording):
        await receipts.record(session, taxpayer.id, QUESTION, wording, Verdict(Label.NOT_ENGAGED))
        held = await receipts.held_for(session, taxpayer.id, QUESTION)
        assert held.of("transfer from ABC 800008").confirmed is False
        assert held.confirmed == {}
        assert len(held.awaiting) == 1

    async def test_confirming_it_is_what_lets_it_count(self, session, taxpayer, wording):
        await receipts.record(session, taxpayer.id, QUESTION, wording, Verdict(Label.NOT_ENGAGED))
        changed = await receipts.confirm(session, taxpayer.id, QUESTION, [wording.key], by="A. Auditor")
        assert changed == 1
        held = await receipts.held_for(session, taxpayer.id, QUESTION)
        assert len(held.confirmed) == 1
        assert held.awaiting == ()

    async def test_confirming_twice_changes_nothing_the_second_time(self, session, taxpayer, wording):
        await receipts.record(session, taxpayer.id, QUESTION, wording, Verdict(Label.ENGAGES))
        await receipts.confirm(session, taxpayer.id, QUESTION, [wording.key], by="A")
        assert await receipts.confirm(session, taxpayer.id, QUESTION, [wording.key], by="B") == 0

    async def test_the_auditor_can_disagree_with_the_reading(self, session, taxpayer, wording):
        """Which is the point of showing it to them at all."""
        await receipts.record(session, taxpayer.id, QUESTION, wording, Verdict(Label.ENGAGES))
        await receipts.relabel(
            session,
            taxpayer.id,
            QUESTION,
            wording.key,
            Label.NOT_ENGAGED,
            by="A. Auditor",
            reason="ABC is the taxpayer's own second account",
        )
        read = (await receipts.held_for(session, taxpayer.id, QUESTION)).of(wording.text)
        assert read.label is Label.NOT_ENGAGED
        assert read.confirmed
        assert "own second account" in read.reason


class TestRememberedAcrossPeriods:
    async def test_a_wording_already_read_is_not_asked_again(self, session, taxpayer, wording):
        await receipts.record(session, taxpayer.id, QUESTION, wording, Verdict(Label.ENGAGES))
        held = await receipts.held_for(session, taxpayer.id, QUESTION)
        assert receipts.unread([wording], held) == []

    async def test_a_wording_never_seen_is(self, session, taxpayer, wording):
        held = await receipts.held_for(session, taxpayer.id, QUESTION)
        assert receipts.unread([wording], held) == [wording]

    async def test_a_reading_is_never_overwritten(self, session, taxpayer, wording):
        """A label the auditor agreed is their decision, and a later round
        finding the same wording does not revise it on their behalf."""
        await receipts.record(session, taxpayer.id, QUESTION, wording, Verdict(Label.ENGAGES))
        await receipts.confirm(session, taxpayer.id, QUESTION, [wording.key], by="A")
        assert (
            await receipts.record(session, taxpayer.id, QUESTION, wording, Verdict(Label.NOT_ENGAGED)) is None
        )
        read = (await receipts.held_for(session, taxpayer.id, QUESTION)).of(wording.text)
        assert read.label is Label.ENGAGES

    async def test_another_question_of_the_same_wording_is_its_own_reading(self, session, taxpayer, wording):
        """Same data, different semantic question. A reading stored without the
        question would answer the second with the first's verdict."""
        await receipts.record(session, taxpayer.id, QUESTION, wording, Verdict(Label.ENGAGES))
        assert (
            await receipts.record(session, taxpayer.id, "RULE-OTHER", wording, Verdict(Label.NOT_ENGAGED))
            is not None
        )
        other = await receipts.held_for(session, taxpayer.id, "RULE-OTHER")
        assert other.of(wording.text).label is Label.NOT_ENGAGED

    async def test_one_taxpayers_readings_are_not_anothers(self, session, taxpayer, wording):
        other = Taxpayer(
            name="Second Co",
            tin="3009999999",
            vat_number="300999999900003",
            contact_phone="+966500000001",
            contact_address="Jeddah",
            email="finance@second.test",
        )
        session.add(other)
        await session.flush()
        await receipts.record(session, taxpayer.id, QUESTION, wording, Verdict(Label.ENGAGES))
        assert (await receipts.held_for(session, other.id, QUESTION)).readings == {}


class TestTheAccountTheWordingNames:
    async def test_it_is_carried_from_the_reading(self, session, taxpayer, wording):
        await receipts.record(
            session,
            taxpayer.id,
            QUESTION,
            wording,
            Verdict(Label.NOT_ENGAGED, account_reference="800008"),
        )
        read = (await receipts.held_for(session, taxpayer.id, QUESTION)).of(wording.text)
        assert read.account_reference == "800008"

    async def test_a_wording_naming_none_carries_none(self, session, taxpayer, wording):
        await receipts.record(session, taxpayer.id, QUESTION, wording, Verdict(Label.ENGAGES))
        read = (await receipts.held_for(session, taxpayer.id, QUESTION)).of(wording.text)
        assert read.account_reference == ""


class TestTheReadingsReachTheRulesTheSameWayTheAccountsDo:
    """A comparison is built from a context, not from a session.

    So a confirmed reading has to arrive on the context the way the taxpayer's
    tax numbers and bank accounts do - as a fact about the case, established
    before anything reads it.
    """

    def test_a_context_with_no_readings_answers_nothing_rather_than_raising(self):
        from app.domain.money import MaterialityPolicy, TolerancePolicy
        from app.rules.registry import RuleContext

        ctx = RuleContext(
            datasets={},
            tolerance=TolerancePolicy(),
            materiality=MaterialityPolicy(),
            round_number=1,
        )
        assert ctx.reading(QUESTION, "transfer from ABC") is None

    def test_a_reading_is_found_by_the_wording_however_it_is_spaced(self):
        from app.domain.money import MaterialityPolicy, TolerancePolicy
        from app.rules.registry import RuleContext

        read = receipts.Reading("Transfer From ABC", "transfer from abc", Label.ENGAGES, "x", confirmed=True)
        ctx = RuleContext(
            datasets={},
            tolerance=TolerancePolicy(),
            materiality=MaterialityPolicy(),
            round_number=1,
            receipt_readings={QUESTION: {"transfer from abc": read}},
        )
        assert ctx.reading(QUESTION, "Transfer  From   ABC") is read
        assert ctx.reading("RULE-OTHER", "Transfer From ABC") is None
