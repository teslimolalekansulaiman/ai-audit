"""What the Readings tab lists its work under, and in whose words.

The tab used to open on the schedule: a rule number, the article, the rule's text
and three answer definitions before the first thing to settle. All of it was
accurate, and an auditor could not see past it to the work. So each card now
says which part of the file it is about and, in a sentence, what is being asked
- and the schedule's own words stay on the card, behind one click, unchanged.

Two things this must not cost. The title is what a request and a letter call the
check, so it stays what it was; the plain heading is the screen's. And plain is
not a licence to name a taxpayer, a sector or a language - the copy is held to
the guard the questions are.
"""

from __future__ import annotations

import pytest

from app.investigation import readings

FORBIDDEN = ("school", "kindergarten", "arabic", "gift", "party")


class TestEveryCardSaysWhereItIsAndWhatItAsks:
    @pytest.mark.parametrize("card", readings.cards(), ids=lambda card: card.number)
    def test_an_area_a_heading_and_a_summary(self, card):
        assert card.area in readings.AREAS
        assert card.heading.strip()
        assert card.summary.strip()

    @pytest.mark.parametrize("card", readings.cards(), ids=lambda card: card.number)
    def test_the_heading_cites_no_rule(self, card):
        """The rule number and the article are shown beside the heading, from
        the schedule. Written into the heading as well, they would be a second
        transcription to drift from the first."""
        assert "rule" not in card.heading.lower()
        assert "article" not in card.heading.lower()
        assert not any(character.isdigit() for character in card.heading)

    @pytest.mark.parametrize("card", readings.cards(), ids=lambda card: card.number)
    def test_the_plain_words_name_no_taxpayer_sector_or_language(self, card):
        text = f"{card.heading} {card.summary}".lower()
        for word in FORBIDDEN:
            assert word not in text, f"{card.number} names {word!r}"

    @pytest.mark.parametrize("card", readings.cards(), ids=lambda card: card.number)
    def test_the_summary_is_ours_and_the_schedules_text_is_kept(self, card):
        assert card.summary != card.rule_text
        assert card.rule_text.strip()

    def test_the_title_a_letter_uses_is_unchanged(self):
        rule = next(card for card in readings.rules() if card.number == "15")
        assert rule.title == "Expenditure whose input tax may be restricted"
        assert rule.heading != rule.title

    def test_the_books_are_listed_first(self):
        """The comparisons against the books wait on the accounts, so that is
        where the work starts."""
        assert readings.AREAS[0] == readings.BOOKS
        assert readings.classification().area == readings.BOOKS


@pytest.mark.asyncio
class TestItReachesTheScreen:
    async def test_every_card_is_served_with_its_area_heading_and_summary(self, client, case_id):
        got = await client.get(f"/api/cases/{case_id}/investigation/readings")
        assert got.status_code == 200, got.text
        body = got.json()
        for card in [*body["rules"], body["classification"]]:
            assert card["area"] in readings.AREAS
            assert card["heading"] and card["summary"]
        assert body["classification"]["heading"] == "What each account is for"
