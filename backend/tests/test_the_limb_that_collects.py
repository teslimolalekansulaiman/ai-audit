"""Limb (g), divided into the kinds an auditor argues about separately.

Article 50 has six limbs that name what they are about - entertainment,
catering, employee cover, three kinds of vehicle expenditure - and one that
collects. (g) is "any goods or services designated for personal use, or for any
purposes other than the purposes of the economic activity", which on a real
register means gifts, an employee's phone bill, a staff party and a dozen things
that fit none of those. Twenty transactions under one heading is twenty
arguments, and an auditor cannot start on them until they know which kind each
one is.

What is locked in here is the three ways a split like this claims more than it
knows.

**It must not invent a provision.** "Gifts" is not a limb of Article 50 and is
never cited as one. A child carries its parent's citation, because the limb is
what reaches the expenditure and the kind is only the shape of the population
under it.

**It must not read for words.** The whole reading layer exists because the check
before it was a regular expression of seven English words that matched nothing
on an Arabic register and reported a pass over seventy-eight unread rows. A
gift-word list would reproduce that failure on the same word, in the same place,
so the sub-classification is asked of a model like every other reading and the
criteria carry no vocabulary to match.

**It must not report work it has not done.** A row nobody has sub-read keeps the
limb's own heading rather than falling into the residual, because "nobody looked
yet" and "looked, and none of the kinds fits" are different answers and only the
second is finished.
"""

import pytest

from app.domain import article_50
from app.investigation import reading_groups as G
from app.investigation.questions import DEDUCTIBILITY_QUESTION_KEY, NON_BUSINESS_QUESTION_KEY

pytestmark = pytest.mark.usefixtures("clean_tables")


def member(reference: str) -> G.Member:
    return G.Member(
        row_id=None,
        source_kind="REGISTER_ROW",
        reference=reference,
        occurred_on=None,
        counterparty="",
        description="",
        wording_key=f"w:{reference}",
    )


def limb_group(*references: str) -> G.Group:
    """The (g) group as `assemble` produces it, before anything divides it."""
    return G.Group(
        key=article_50.NON_BUSINESS_LIMB,
        label=article_50.label_for(article_50.NON_BUSINESS_LIMB),
        kind=G.Kind.ENGAGED,
        members=tuple(member(reference) for reference in references),
        exception=article_50.RESUPPLY_EXCEPTION,
        citation="Implementing Regulations, Article 50(1)(g)",
    )


class TestTheKindsAreNotProvisions:
    def test_no_kind_is_a_limb(self):
        """The one thing that would be a fabricated citation. Article 50 states
        seven limbs and none of them is "gifts"."""
        assert set(article_50.kind_keys()).isdisjoint(article_50.keys())

    def test_a_child_carries_its_parent_s_citation(self):
        divided = G.divide(
            [limb_group("A", "B")],
            article_50.NON_BUSINESS_LIMB,
            lambda row: "A50G_GIFTS" if row.reference == "A" else "A50G_PERSONAL",
        )
        assert {group.key for group in divided} == {"A50G_GIFTS", "A50G_PERSONAL"}
        for group in divided:
            assert group.citation == "Implementing Regulations, Article 50(1)(g)"
            assert group.parent == article_50.NON_BUSINESS_LIMB

    def test_a_child_carries_its_parent_s_exception(self):
        """A gift re-supplied as a taxable supply is deductible like anything
        else. The chapeau reaches the kinds because it reaches the limb, and a
        heading with a count beside it reads as a finding unless something on
        it says otherwise."""
        [gifts] = G.divide([limb_group("A")], article_50.NON_BUSINESS_LIMB, lambda row: "A50G_GIFTS")
        assert gifts.exception == article_50.RESUPPLY_EXCEPTION


class TestWhatTheSplitDoesWithWhatItDoesNotKnow:
    def test_a_row_nobody_sub_read_keeps_the_limb_s_heading(self):
        """Not the residual. "Nobody has looked at this for a kind" and "looked,
        and none of the kinds fits" are different answers, and folding the first
        into the second reports work as done."""
        divided = G.divide(
            [limb_group("A", "B")],
            article_50.NON_BUSINESS_LIMB,
            lambda row: "A50G_GIFTS" if row.reference == "A" else "",
        )
        by_key = {group.key: group for group in divided}
        assert by_key["A50G_GIFTS"].total == 1
        assert by_key[article_50.NON_BUSINESS_LIMB].total == 1
        assert by_key[article_50.NON_BUSINESS_LIMB].parent == ""

    def test_the_residual_is_its_own_heading(self):
        """It exists to be chosen. A closed list with no residual files
        everything it has no heading for under the nearest one, which is how a
        taxonomy stops being checkable."""
        [other] = G.divide(
            [limb_group("A")],
            article_50.NON_BUSINESS_LIMB,
            lambda row: article_50.NON_BUSINESS_OTHER,
        )
        assert other.key == article_50.NON_BUSINESS_OTHER
        assert other.label == article_50.NON_BUSINESS_OTHER_LABEL

    def test_nothing_read_leaves_the_limb_alone(self):
        """A split that produced one child holding everything is not a split,
        and replacing the heading with it would lose the limb an auditor is
        arguing about."""
        before = [limb_group("A", "B")]
        assert G.divide(before, article_50.NON_BUSINESS_LIMB, lambda row: "") == before

    def test_a_question_with_no_such_limb_is_untouched(self):
        """Rule 16 and rule 22 ask about other things entirely, and a divider
        that ran over any question would be looking for a limb they do not
        state."""
        other = G.Group(key="SOMETHING_ELSE", label="Other", kind=G.Kind.ENGAGED)
        assert G.divide([other], article_50.NON_BUSINESS_LIMB, lambda row: "A50G_GIFTS") == [other]


class TestTheQuestionAsksRatherThanMatches:
    def test_the_criteria_carry_no_vocabulary_to_match_on(self):
        """The failure this whole layer exists to correct: a list of gift words
        fails in the language it was written for, not only in the ones it was
        not. The kinds are described to a model, never searched for."""
        from app.investigation.deductibility import NON_BUSINESS_QUESTION

        for kind in article_50.NON_BUSINESS_KINDS:
            assert len(kind.text.split()) > 6, f"{kind.key} reads as a keyword rather than a test"
        assert NON_BUSINESS_QUESTION.limb_keys == article_50.kind_keys()

    def test_it_is_a_separate_question_from_the_limb_reading(self):
        """A reading stored under one key answering the other would file a kind
        where a limb belongs."""
        assert NON_BUSINESS_QUESTION_KEY != DEDUCTIBILITY_QUESTION_KEY

    def test_the_question_says_it_settles_nothing(self):
        """A gift is not non-deductible for being a gift. The reading says which
        argument the auditor is having; the invoice settles it."""
        from app.investigation.deductibility import NON_BUSINESS_QUESTION

        assert "settles nothing" in NON_BUSINESS_QUESTION.obligation

    def test_a_line_fitting_no_kind_is_told_to_say_so(self):
        """Rather than being pushed under the nearest heading, which is the
        closed-list failure one level up."""
        from app.investigation.deductibility import NON_BUSINESS_QUESTION

        assert "name no kind" in NON_BUSINESS_QUESTION.criteria


class TestItReachesTheScreen:
    async def test_the_groups_route_carries_the_parent(self, client, investigated):
        response = await client.get(
            f"/api/cases/{investigated}/investigation/readings/15/{DEDUCTIBILITY_QUESTION_KEY}/groups"
        )
        assert response.status_code == 200, response.text
        for group in response.json()["groups"]:
            assert "parent" in group

    async def test_a_register_with_no_g_lines_divides_nothing(self, client, investigated):
        """And says so rather than drawing three empty headings."""
        from app.investigation import reading_service
        from app.investigation.deductibility import DEDUCTIBILITY_QUESTION
        from app.routers.investigation import _question_of

        _, question = _question_of("15", DEDUCTIBILITY_QUESTION_KEY)
        from app.db import SessionLocal

        async with SessionLocal() as session:
            import uuid as _uuid

            groups = await reading_service.groups(
                session, _uuid.UUID(investigated), DEDUCTIBILITY_QUESTION, question.population
            )
        assert all(group.parent == "" for group in groups)


class TestTheLimbsDrawBeforeTheKindsAreAsked:
    """The refinement must not hold back the answer it refines.

    The kinds reading ran at the tail of the reading route, inside the same
    request. So the seven limb groups - finished the moment the first pass
    answered, and the thing an auditor is waiting for - reached nobody until a
    second model pass about gifts had also finished. On a register whose replies
    overrun that is minutes of watching "Not yet read" for work already done,
    and an auditor who timed the screen against last week's was right that it
    had got slower.

    Nothing about the kinds needed that. They subdivide one group of seven; the
    other six are unaffected, and (g) undivided is what the screen showed before
    the kinds existed. So the reading returns, the limbs draw, and this refines
    underneath them - which means two requests, and means the second one failing
    has to leave the first one's answer standing.
    """

    async def test_the_reading_returns_without_asking_about_kinds(self, client, investigated):
        """The property the split exists for. If the reading still asked, the
        wait it was meant to remove would still be there and nothing else here
        would matter."""
        import app.investigation.reading_service as service

        asked: list[str] = []
        original = service.sub_read

        async def watched(*args, **kwargs):
            asked.append("sub_read")
            return await original(*args, **kwargs)

        service.sub_read = watched
        try:
            response = await client.post(
                f"/api/cases/{investigated}/investigation/readings/15/{DEDUCTIBILITY_QUESTION_KEY}/read"
            )
        finally:
            service.sub_read = original

        assert response.status_code == 200, response.text
        assert asked == [], "the reading asked about kinds before returning its own answer"

    async def test_it_says_a_second_pass_would_find_something(self, client, investigated):
        """So the caller makes the second request rather than inferring it from
        the question key, which would put the rule's own shape in the frontend."""
        response = await client.post(
            f"/api/cases/{investigated}/investigation/readings/15/{DEDUCTIBILITY_QUESTION_KEY}/read"
        )
        assert response.status_code == 200, response.text
        assert response.json()["refines"] is True

    async def test_a_question_with_no_collecting_limb_says_so(self, client, investigated):
        """Rule 16 asks about coherence and has no (g). A caller that asks anyway
        gets "nothing to divide" rather than a 404 it would have to special-case
        - the answer is that there is nothing here, not that the route is
        wrong."""
        from app.investigation.questions import COHERENCE_QUESTION_KEY

        response = await client.post(
            f"/api/cases/{investigated}/investigation/readings/16/{COHERENCE_QUESTION_KEY}/kinds"
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["ran"] is False
        assert body["read"] == 0

    async def test_the_kinds_are_their_own_request(self, client, investigated):
        """And it answers for itself. Whatever it comes to - read, nothing to
        read, or no model - it reports that rather than riding back inside the
        reading's outcome, where a sub-population's failure read as the whole
        reading having failed."""
        response = await client.post(
            f"/api/cases/{investigated}/investigation/readings/15/{DEDUCTIBILITY_QUESTION_KEY}/kinds"
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert "outcome" in body and "read" in body

    async def test_kinds_that_answer_nothing_leave_the_limbs_standing(self, client, investigated):
        """The one that matters if the second request fails. No model is
        connected in this environment, so the sub-read comes back having read
        nothing - and the groups an auditor is working must be exactly what they
        were, because (g) undivided is a coherent answer and an empty screen is
        not."""
        before = (
            await client.get(
                f"/api/cases/{investigated}/investigation/readings/15/{DEDUCTIBILITY_QUESTION_KEY}/groups"
            )
        ).json()
        await client.post(
            f"/api/cases/{investigated}/investigation/readings/15/{DEDUCTIBILITY_QUESTION_KEY}/kinds"
        )
        after = (
            await client.get(
                f"/api/cases/{investigated}/investigation/readings/15/{DEDUCTIBILITY_QUESTION_KEY}/groups"
            )
        ).json()

        assert [group["key"] for group in after["groups"]] == [group["key"] for group in before["groups"]]
        assert after["available"] == before["available"]
