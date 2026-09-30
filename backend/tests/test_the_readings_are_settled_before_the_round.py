"""What is outstanding before an investigation runs, counted across all of it.

The readings are the last thing established about a file and the first thing
the analysis reads: every check that turns on what a description means declines
until an auditor has settled it. So the order is upload, read, confirm, run -
and the control that runs it says what is still unsettled, because running
early is a real choice and a silent one is not.

That sentence needs a true number. It used to be two queues added together, the
purchase descriptions and the bank deposits, which was right when those were
the only two panels. Rule 16's coherence, both import regimes, the bank
counterparties and the chart of accounts joined them, and none of the four was
counted - so a case with four descriptions outstanding and a hundred and
eighteen unclassified accounts reported four. An understated count is not a
smaller version of the right answer; it is the false pass this engine exists to
refuse, arriving as a reassurance.
"""

import uuid
from io import BytesIO

import pytest
from openpyxl import Workbook

from app.db import SessionLocal
from app.investigation import readings

pytestmark = pytest.mark.anyio

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

#: A chart nobody has classified, which is every chart at the moment it arrives.
TRIAL_BALANCE = [
    ("1000", "Cash at bank"),
    ("1100", "Trade receivables"),
    ("4000", "Sales revenue"),
    ("4900", "Miscellaneous"),
    ("2100", "Output VAT control"),
]


def _workbook(rows) -> bytes:
    book = Workbook()
    book.remove(book.active)
    sheet = book.create_sheet("TB")
    sheet.append(["Account Code", "Account Name", "Debit", "Credit"])
    for code, name in rows:
        sheet.append([code, name, 0, 0])
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()


async def _attach_trial_balance(client, case_id) -> None:
    response = await client.post(
        f"/api/cases/{case_id}/investigation/documents",
        data={"document_kind": "TRIAL_BALANCE"},
        files=[("files", ("tb.xlsx", _workbook(TRIAL_BALANCE), XLSX))],
    )
    assert response.status_code == 201, response.text
    assert not response.json()["rejected"], response.json()["rejected"]


class TestEveryQueueIsCounted:
    async def test_the_classification_is_in_the_total(self, client, case_id):
        """The one that was most wrong to leave out. A chart of accounts is
        hundreds of rows and every comparison against the books declines until
        it is settled, and it contributed nothing to the number on the badge."""
        await _attach_trial_balance(client, case_id)
        async with SessionLocal() as session:
            total = await readings.outstanding(session, uuid.UUID(case_id))
            card = await readings.classification_view(session, uuid.UUID(case_id))

        waiting = sum(question.awaiting for question in card.questions)
        assert waiting > 0, "the fixture should leave accounts unclassified"
        assert total >= waiting, "the accounts the classification is waiting on are in the total"

    async def test_it_agrees_with_what_the_section_shows(self, client, case_id):
        """The invariant the number rests on: one routing, so the chip above the
        section and the counts inside it cannot disagree. Two tallies computed
        separately is how a screen once said "All settled" over five unread
        accounts and three hundred and sixty-eight million riyals."""
        await _attach_trial_balance(client, case_id)
        async with SessionLocal() as session:
            total = await readings.outstanding(session, uuid.UUID(case_id))
            cards = [*await readings.view(session, uuid.UUID(case_id))]
            cards.append(await readings.classification_view(session, uuid.UUID(case_id)))

        # Deduplicated the same way: neither the question nor the population is
        # an identity on its own, and a queue counted twice would pass a test
        # that only summed.
        seen: set[tuple[str, str]] = set()
        shown = 0
        for card in cards:
            for question in card.questions:
                key = (question.key, question.population_key)
                if key in seen:
                    continue
                seen.add(key)
                shown += question.awaiting
        assert total == shown

    async def test_a_case_with_no_documents_is_waiting_on_nothing(self, client, case_id):
        """Not a queue of zero-length queues: nothing has been given to read, so
        nothing is outstanding. The distinction matters because the run control
        reads this number, and "settle 0 readings first" over an empty case is
        an instruction nobody can follow."""

        async with SessionLocal() as session:
            assert await readings.outstanding(session, uuid.UUID(case_id)) == 0

    async def test_the_summary_carries_it(self, client, case_id):
        """End to end, because the badge and the run control read the summary
        rather than calling the readings module themselves."""
        await _attach_trial_balance(client, case_id)
        summary = (await client.get(f"/api/cases/{case_id}/investigation/summary")).json()

        pending = summary["pending_decisions"]
        assert pending["readings"] > 0
        assert pending["readings"] >= pending["purchase_descriptions"] + pending["bank_deposits"], (
            "the two named queues are inside the total, not beside it"
        )
