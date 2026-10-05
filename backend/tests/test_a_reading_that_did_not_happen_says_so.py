"""The screen that showed 78 transactions, 67 descriptions and no reason.

Rule 15's Article 50 card on a real case drew exactly one group:

    Not yet read     78 transaction(s)   67 description(s)   -571,695.72

Which is true, and is the only true thing on it. Nothing said whether a model
had been called and answered unreadably, been called and not connected, or
never been called at all - three faults fixed in three different places,
rendered identically.

Two causes, and this file covers the one that is testable without a browser.

The reading was started by a component mounted inside a collapsed ``<details>``
*underneath* the groups it produces, and the failure it returned was caught and
discarded - `.catch(() => {})`, with a comment explaining that the view carried
the reason. It did carry it, in the panel nobody had opened.

:func:`reading_service.run` has always named its outcome properly. What it had
no way to do was get that name past the route, which returned the readings and
said nothing about the attempt. So the route now carries it, and this pins that
it does - for the successful case as well as the failing one, because a caller
that can only tell the difference when something goes wrong is a caller that
cannot show progress.
"""

import pytest

from app.investigation.questions import DEDUCTIBILITY_QUESTION_KEY
from app.investigation.reading_service import Outcome

pytestmark = pytest.mark.usefixtures("clean_tables")

READ = f"/investigation/readings/15/{DEDUCTIBILITY_QUESTION_KEY}/read"


class TestTheAttemptIsReported:
    async def test_the_route_says_what_came_of_the_reading(self, client, investigated):
        """The field that did not exist. Every outcome the service names has to
        survive the trip to whatever asked for the reading."""
        response = await client.post(f"/api/cases/{investigated}{READ}")
        assert response.status_code == 200, response.text
        body = response.json()
        assert "reading" in body, "the attempt is reported alongside the readings"
        run = body["reading"]
        assert run["outcome"] in {o.value for o in Outcome}
        assert isinstance(run["read"], int)

    async def test_an_outcome_that_read_nothing_carries_a_reason(self, client, investigated):
        """The whole point. NO_MODEL and NOTHING_TO_READ produce no readings,
        and an auditor looking at an empty population needs to know which."""
        body = (await client.post(f"/api/cases/{investigated}{READ}")).json()
        run = body["reading"]
        if run["outcome"] != Outcome.READ.value:
            assert run["reason"], f"{run['outcome']} said nothing about itself"

    async def test_no_model_is_distinguished_from_nothing_to_read(self, client, case_id):
        """A case with no purchase register at all. Reported as having nothing
        to read rather than as a model fault, because sending an operator to
        check a gateway over a document nobody uploaded wastes the one thing
        the named outcomes exist to save."""
        body = (await client.post(f"/api/cases/{case_id}{READ}")).json()
        run = body["reading"]
        assert run["outcome"] == Outcome.NOTHING_TO_READ.value
        assert run["reason"]
        assert run["read"] == 0

    async def test_a_second_call_is_cheap_and_says_so(self, client, investigated):
        """The screen asks on every open. A wording already carrying a reading
        is not re-read, and the second call reports that rather than looking
        like a reading that found nothing."""
        await client.post(f"/api/cases/{investigated}{READ}")
        again = (await client.post(f"/api/cases/{investigated}{READ}")).json()
        assert again["reading"]["read"] == 0
        assert again["reading"]["outcome"] in {
            Outcome.NOTHING_OUTSTANDING.value,
            Outcome.NO_MODEL.value,
            Outcome.NOTHING_TO_READ.value,
        }


class TestTheGroupsAreNamedForAnAuditor:
    """The headings, which are read nine at a time and were the article's own
    sentences. A provision belongs in the citation and in the exception line;
    a heading is a population, and "Insurance or healthcare services provided
    to the employees of the taxable person and their dependants" is not one."""

    def test_every_limb_has_a_heading_an_auditor_would_use(self):
        from app.domain import article_50

        expected = {
            "A50_ENTERTAINMENT": "Entertainment, sports & cultural",
            "A50_HOSPITALITY": "Catering, food & hospitality",
            "A50_EMPLOYEE_COVER": "Employee insurance & healthcare",
            "A50_VEHICLE_ACQUISITION": "Restricted motor vehicles - purchase or lease",
            "A50_VEHICLE_UPKEEP": "Restricted motor vehicles - insurance, repair & maintenance",
            "A50_VEHICLE_FUEL": "Restricted motor vehicles - fuel",
            "A50_NON_BUSINESS": "Private / non-business goods & services",
        }
        assert {limb.key: limb.label for limb in article_50.LIMBS} == expected

    def test_the_article_s_own_wording_is_still_there(self):
        """Renaming the heading must not lose the provision. It is what the
        classifier is given and what the citation points at, and a heading that
        replaced it would leave the letter quoting a summary we wrote."""
        from app.domain import article_50

        for limb in article_50.LIMBS:
            assert limb.text, limb.key
            assert limb.exception, limb.key
            assert limb.citation.startswith("Implementing Regulations, Article 50(1)(")

    def test_vehicle_insurance_is_named_on_the_heading_it_falls_under(self):
        """Limb (e) covers insurance as well as repair and maintenance, under
        one exception and one citation. A heading reading "repair & maintenance"
        over a motor policy would disagree with the provision printed beside
        it."""
        from app.domain import article_50

        upkeep = article_50.limb("A50_VEHICLE_UPKEEP")
        assert upkeep is not None
        assert "insurance" in upkeep.label.lower()
        assert "insurance" in upkeep.text.lower()

    def test_a_line_nothing_could_place_says_that_rather_than_nothing(self):
        from app.investigation import reading_groups

        assert reading_groups.label_for(reading_groups.UNCLEAR) == "Could not determine"
        assert reading_groups.label_for(reading_groups.UNREAD) == "Not yet read"
        assert reading_groups.label_for(reading_groups.ORDINARY) == "Ordinary business input"
