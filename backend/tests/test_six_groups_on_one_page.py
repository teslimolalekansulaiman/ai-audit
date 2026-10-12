"""The consolidated findings page: six groups, one shape, nothing new decided.

What it is for: an auditor working a case had five screens, each owning one
engine's output and each with its own idea of what an item is. All five are the
same act - something was noticed, here is what it rests on, what do you want to
do - and splitting them by which engine noticed made the auditor assemble the
case out of five pages.

What it must not be: a sixth opinion. Every item here is read out of the
service that already decided it, so a page that disagrees with the section it
came from is a bug in this layer, never a second view of the truth. That is
what most of the tests below check.

The page is additive. Validation, Readings, Reconciliation, Completeness and
Investigation all still exist and still answer exactly as they did; this reads
from them.
"""

import uuid

import pytest

pytestmark = pytest.mark.anyio

#: The rail's groups, in the order they are read. Readings lead because several
#: checks cannot conclude until somebody has settled what the file's own words
#: mean; limits of the file close, because reading them first would have an
#: auditor discount findings they do not qualify.
ORDER = [
    "READINGS",
    "VALIDATION",
    "RECONCILIATION",
    "COMPLETENESS",
    "INVESTIGATION",
    "FILE_LIMITS",
]


async def page(client, case_id: str) -> dict:
    response = await client.get(f"/api/cases/{case_id}/investigation/findings-page")
    assert response.status_code == 200, response.text
    return response.json()


def items(body: dict, source: str | None = None) -> list[dict]:
    return [
        item
        for group in body["groups"]
        if source is None or group["source"] == source
        for item in group["items"]
    ]


class TestTheRail:
    """Six groups, always, whether or not any of them has anything in it."""

    async def test_the_six_groups_are_there_in_order(self, client, investigated):
        body = await page(client, investigated)

        assert [group["source"] for group in body["groups"]] == ORDER

    async def test_a_group_with_nothing_in_it_is_still_a_group(self, client, case_id):
        """The point rule 2 makes about a check, applied to a rail. A group that
        vanishes when it has nothing to say cannot be told apart from one that
        was never run, and an auditor reading five headings does not know a
        sixth existed."""
        body = await page(client, case_id)

        assert [group["source"] for group in body["groups"]] == ORDER
        assert items(body) == []

    async def test_every_group_says_what_it_is(self, client, investigated):
        """The blurb is the difference between a heading and a label. "Readings"
        means nothing to somebody meeting it; "read by the model from the file's
        own words, and settled by you" is the whole idea."""
        body = await page(client, investigated)

        assert all(group["label"] and group["blurb"] for group in body["groups"])

    async def test_a_case_with_no_round_is_an_empty_page_not_an_error(self, client, case_id):
        body = await page(client, case_id)

        # No round: null, not 0. Round 0 is planning, a round like any other.
        assert body["round_number"] is None
        assert body["counts"]["to_decide"] == 0

    async def test_an_unknown_case_is_not_found(self, client):
        response = await client.get(f"/api/cases/{uuid.uuid4()}/investigation/findings-page")

        assert response.status_code == 404


class TestEveryItem:
    """The shape that makes six groups readable as one page."""

    async def test_nothing_reaches_the_page_ungraded_and_unexplained(self, client, investigated):
        """Either a severity with its reasons, or no severity with the reason
        there is none. A third state - a blank - is the one a screen renders as
        LOW, and a property of somebody's export sorted in among the findings is
        what working rule 2b exists to prevent."""
        for item in items(await page(client, investigated)):
            grade = item["grade"]

            assert grade["severity"] is not None or grade["ungraded_because"], item["key"]
            assert grade["because"], item["key"]

    async def test_a_graded_item_says_which_three_measurements_produced_it(self, client, investigated):
        """The whole reason the grade is computed rather than declared. "Because
        the spec says so" is the same shape of answer as a model's confidence
        score, and no better for being deterministic."""
        graded = [i for i in items(await page(client, investigated)) if i["grade"]["severity"]]
        assert graded, "the demo pack carries planted faults; something should be graded"

        for item in graded:
            lines = item["grade"]["because"]

            assert len(lines) == 3, item["key"]
            assert lines[0].startswith("Exposure")
            assert lines[1].startswith("Certainty")
            assert lines[2].startswith("Coverage")

    async def test_no_confidence_number_anywhere_on_the_page(self, client, investigated):
        """Working rule 3, checked over the whole payload rather than per field:
        an auditor can argue with an action and a reason, and a number attached
        to either is fake precision they cannot."""
        body = await page(client, investigated)

        for item in items(body):
            assert "confidence" not in item
            assert "confidence" not in item["grade"]
            joined = " ".join(item["grade"]["because"]).lower()
            assert "confiden" not in joined

    async def test_every_signal_carries_one_recommended_action_and_its_reason(self, client, investigated):
        """Four buttons with nothing to choose between them is a worse screen
        than two. The reason is what makes the recommendation arguable."""
        for item in items(await page(client, investigated)):
            if item["kind"] != "SIGNAL":
                continue

            assert item["advice"] is not None, item["key"]
            assert item["advice"]["because"].strip(), item["key"]

    async def test_a_recommendation_is_never_a_decision(self, client, investigated):
        """Said as a test because it is the confusion the vocabulary exists to
        prevent: the engine may recommend confirming a finding and may never
        record one. Nothing on this page has a decision on it at all."""
        for item in items(await page(client, investigated)):
            assert "decision" not in item
            assert item["kind"] in {"SIGNAL", "FINDING", "OBSERVATION"}

    async def test_every_item_has_a_key_that_says_where_it_came_from(self, client, investigated):
        keys = [item["key"] for item in items(await page(client, investigated))]

        assert len(keys) == len(set(keys)), "a rail cannot select between two rows with one key"
        assert all(":" in key for key in keys)


class TestTheDetailChangesWithTheGroup:
    """The one part of the panel that varies, and it varies by discriminator."""

    async def test_a_validation_item_names_its_transactions(self, client, investigated):
        rows = [i for i in items(await page(client, investigated), "VALIDATION")]
        assert rows, "the demo pack plants faults the phase-1 rules catch"

        for item in rows:
            assert item["shows"]["kind"] == "ROWS"
            assert item["shows"]["columns"]
            # Named, not counted: a request written against named rows asks
            # about those rather than about the register.
            assert item["shows"]["total"] >= len(item["shows"]["rows"])

    async def test_a_reconciliation_item_carries_the_figures_either_side(self, client, investigated):
        for item in items(await page(client, investigated), "RECONCILIATION"):
            detail = item["shows"]

            assert detail["kind"] == "COMPARISON"
            assert len(detail["corners"]) >= 2
            assert detail["edges"]

    async def test_a_completeness_item_carries_what_was_reached(self, client, investigated):
        found = items(await page(client, investigated), "COMPLETENESS")
        assert found, "a round that ran has a coverage to report"

        detail = found[0]["shows"]
        assert detail["kind"] == "COVERAGE"
        assert detail["lines"]

    async def test_a_reading_item_says_what_it_asks_and_what_it_feeds(self, client, investigated):
        for item in items(await page(client, investigated), "READINGS"):
            detail = item["shows"]

            assert detail["kind"] == "READING"
            assert detail["asking"]

    async def test_a_limit_of_the_file_is_never_graded(self, client, investigated):
        """Working rule 2b, on the page. A register whose supplier identifiers
        were replaced fails every identifier check on every row: correct about
        the file, worthless about the taxpayer, and a screen of Criticals
        blocking sign-off if it were graded."""
        for item in items(await page(client, investigated), "FILE_LIMITS"):
            assert item["grade"]["severity"] is None
            assert item["grade"]["ungraded_because"]
            assert item["shows"]["kind"] == "LIMITATION"
            assert item["kind"] == "OBSERVATION"


class TestItAgreesWithWhatItReadFrom:
    """A second presentation, never a second opinion."""

    async def test_the_validation_group_is_the_exception_log_s_own_causes(self, client, investigated):
        """One issue per cause, the same causes, the same count. If this page
        consolidated differently an auditor would be told two numbers for one
        thing and have no way to tell which was current."""
        body = await page(client, investigated)
        log = (await client.get(f"/api/cases/{investigated}/investigation/exceptions")).json()
        live = [issue for issue in log["issues"] if issue["still_present"] and issue["phase"] == 1]

        assert len(items(body, "VALIDATION")) == len(live)
        assert {i["reference"] for i in items(body, "VALIDATION")} == {i["rule_id"] for i in live}

    async def test_the_figure_is_the_issue_s_own(self, client, investigated):
        body = await page(client, investigated)
        log = (await client.get(f"/api/cases/{investigated}/investigation/exceptions")).json()
        # Keyed by the cause, not by the rule: consolidation groups by what
        # went wrong, and one rule can produce several causes - SEQ-003 raises
        # a gap and an overlap separately. Joining on the rule id picks an
        # arbitrary one of them and compares two different issues' figures.
        by_key = {f"validation:{issue['key']}": issue for issue in log["issues"] if issue["still_present"]}

        for item in items(body, "VALIDATION"):
            expected = by_key[item["key"]]["exposure"]
            actual = item["at_stake"]

            if expected is None:
                assert actual is None
            else:
                assert float(actual) == pytest.approx(float(expected))

    async def test_the_share_is_read_against_the_return_the_taxpayer_filed(self, client, investigated):
        """Exposure is a share, not a figure, so that SAR 60,000 is not the same
        question for a corner shop and a contractor. The denominator is the
        taxpayer's own declared net VAT - not a figure the engine reconstructed,
        because the question being asked is what share of the tax *they said was
        due* one item puts in doubt."""
        body = await page(client, investigated)
        assert body["net_vat"] is not None, "the demo pack attaches a VAT return"

        for item in items(body):
            grade = item["grade"]
            if grade["share"] is None or grade["tax_at_risk"] is None:
                continue
            implied = abs(float(grade["tax_at_risk"])) / abs(float(body["net_vat"])) * 100

            # Truncated to a tenth, so the screen's figure and its band agree.
            assert float(grade["share"]) == pytest.approx(implied, abs=0.11)

    async def test_the_totals_are_the_sum_of_what_is_shown(self, client, investigated):
        """A headline that does not add up to the rows beneath it is the defect
        the validation screen already had once."""
        body = await page(client, investigated)
        summed = sum(abs(float(item["at_stake"] or 0)) for item in items(body) if item["measures"] == "tax")

        assert float(body["tax_at_risk"]) == pytest.approx(summed, abs=0.01)
        assert body["counts"]["to_decide"] + body["counts"]["asked"] + body["counts"]["decided"] == len(
            items(body)
        )

    async def test_asking_twice_says_the_same_thing(self, client, investigated):
        """Idempotent, which is not the same as side-effect free.

        The page re-runs the rulebook, as every screen that shows the log does:
        one reading a stored ledger while the Validation section re-runs
        disagrees with it the moment a file is replaced, and two numbers for
        one thing with no way to tell which is current is worse than one slow
        page. What it must not do is drift - two reads with nothing between
        them saying different things would mean the grade or the grouping
        depended on something other than the data."""
        before = await page(client, investigated)
        after = await page(client, investigated)

        assert before == after


class TestTheUnitsOfEveryFigure:
    """The part a page like this gets wrong silently.

    ``amount_sar`` is whatever the rule that raised it recorded - a VAT
    difference on one rule, a gross invoice total on the next - and a share of
    net VAT read off a gross figure overstates by roughly the rate. Before this
    was separated it was putting HIGHs on the page that no arithmetic behind
    them supported.
    """

    async def test_nothing_is_banded_unless_its_figure_is_tax(self, client, investigated):
        for item in items(await page(client, investigated)):
            if item["measures"] == "tax":
                continue

            assert item["grade"]["share"] is None, item["key"]
            assert item["grade"]["band"] == "UNPRICED", item["key"]
            assert item["grade"]["tax_at_risk"] is None, item["key"]

    async def test_a_figure_with_no_units_still_travels(self, client, investigated):
        """It is not hidden. An auditor can act on SAR 674,530 of purchases
        carrying no VAT; what is not claimed is that the figure is tax."""
        unstated = [
            item
            for item in items(await page(client, investigated))
            if item["at_stake"] is not None and item["measures"] != "tax"
        ]

        assert unstated, "the demo pack raises figures whose units nothing states"
        assert all(float(item["at_stake"]) != 0 for item in unstated)

    async def test_the_page_counts_what_it_could_not_state(self, client, investigated):
        """Working rule 1: a closed vocabulary must declare itself incomplete.
        The family table covers what it covers, and what it does not reach is a
        number on the page rather than a silent widening of its coverage."""
        body = await page(client, investigated)
        unstated = [
            item for item in items(body) if item["at_stake"] is not None and item["measures"] != "tax"
        ]

        assert body["counts"]["figures_unstated"] == len(unstated)

    async def test_the_group_total_never_adds_a_base_to_a_tax(self, client, investigated):
        """SAR 292,170 of consideration and SAR 44,050 of output tax are not
        SAR 336,220 of anything."""
        for group in (await page(client, investigated))["groups"]:
            tax_only = sum(
                abs(float(item["at_stake"] or 0)) for item in group["items"] if item["measures"] == "tax"
            )

            assert float(group["tax_at_risk"]) == pytest.approx(tax_only, abs=0.01)
