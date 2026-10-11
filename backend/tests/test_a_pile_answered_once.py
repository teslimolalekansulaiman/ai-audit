"""A group of descriptions, answered once rather than description by description.

A reading is settled per description and has to stay so: two identical
descriptions must not be answered two ways. But that is the unit a reading is
stored in, not the unit an auditor works in. Nobody reads sixty-one lines of raw
material and power one description at a time to agree that they are ordinary
inputs - they look at the pile the reader made of them and say so once, and a
screen that made them do it sixty-one times was a screen whose proposals were
agreed without being read.

So a group is answered in one action, and the action writes exactly what
answering each description would have written. Agreeing agrees each reading as
it stands; an answer of the auditor's own is recorded as theirs on every
description the reading put another way. Nothing else differs, and the tests are
about that: the same store, the same two acts, and only over the rows the
auditor left in.
"""

from __future__ import annotations

import io
import uuid
from datetime import datetime

import pytest
from openpyxl import Workbook
from sqlalchemy import select

from app.investigation import reading_groups, receipts
from app.investigation.models import ReceiptReading
from app.models import AuditCase

from .conftest import attach

API = "/api/cases/{case}/investigation/readings/15/PR-BLK"

REGISTER = [
    "Invoice Number",
    "Invoice Date",
    "Supplier Name",
    "Supplier VAT Number",
    "Description",
    "Net Amount",
    "VAT Amount",
    "Total Amount",
]

#: Six lines, five descriptions: one the reader reached, two it did not, one it
#: could not tell, and one nothing has read.
LINES = [
    ["P-1", datetime(2025, 1, 5), "Supplier 1", "", "Hotel booking", 1000, 150, 1150],
    ["P-2", datetime(2025, 1, 6), "Supplier 2", "", "Raw material", 5000, 750, 5750],
    ["P-3", datetime(2025, 2, 6), "Supplier 2", "", "Raw material", 7000, 1050, 8050],
    ["P-4", datetime(2025, 2, 9), "Supplier 3", "", "Factory power", 2000, 300, 2300],
    ["P-5", datetime(2025, 3, 1), "Supplier 4", "", "Staff medical cover", 800, 120, 920],
    ["P-6", datetime(2025, 3, 2), "Supplier 5", "", "Office rent", 3000, 450, 3450],
]

READ = {
    "Hotel booking": "ENGAGES",
    "Raw material": "NOT_ENGAGED",
    "Factory power": "NOT_ENGAGED",
    "Staff medical cover": "UNCLEAR",
}


def _book(rows: list[list]) -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    for line in rows:
        sheet.append(line)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


@pytest.fixture
async def register(client, case_id, session) -> str:
    """The register attached, and four of its five descriptions read and not yet agreed."""
    await attach(client, case_id, "PURCHASE_REGISTER", "purchases.xlsx", _book([REGISTER, *LINES]))
    case = await session.get(AuditCase, uuid.UUID(case_id))
    for said, label in READ.items():
        session.add(
            ReceiptReading(
                taxpayer_id=case.taxpayer_id,
                question="PR-BLK",
                fingerprint=receipts.fingerprint(said),
                wording=said,
                label=label,
                reason=f"The reader's reason for {said}.",
                confirmed=False,
            )
        )
    await session.commit()
    return case_id


async def _groups(client, case_id) -> dict[str, dict]:
    response = await client.get(f"{API.format(case=case_id)}/groups")
    assert response.status_code == 200, response.text
    return {group["key"]: group for group in response.json()["groups"]}


async def _answer(client, case_id, group: str, answer: str, reason: str = ""):
    return await client.post(
        f"{API.format(case=case_id)}/groups/{group}/answer", json={"answer": answer, "reason": reason}
    )


async def _stored(session, said: str) -> ReceiptReading:
    session.expire_all()
    return (
        await session.execute(
            select(ReceiptReading).where(
                ReceiptReading.question == "PR-BLK", ReceiptReading.fingerprint == receipts.fingerprint(said)
            )
        )
    ).scalar_one()


@pytest.mark.asyncio
class TestAGroupSaysWhatItIsProposedAs:
    async def test_each_group_carries_the_answer_its_readings_gave(self, client, register):
        groups = await _groups(client, register)
        assert groups[reading_groups.ORDINARY]["proposed"] == "NOT_ENGAGED"
        assert groups[reading_groups.ENGAGED_UNPLACED]["proposed"] == "ENGAGES"
        assert groups[reading_groups.UNCLEAR]["proposed"] == "UNCLEAR"

    async def test_and_each_row_the_answer_its_own_reading_gave(self, client, register):
        groups = await _groups(client, register)
        assert {member["label"] for member in groups[reading_groups.ORDINARY]["members"]} == {"NOT_ENGAGED"}

    async def test_a_group_nothing_has_read_is_proposed_as_nothing(self, client, register):
        """There is nothing to agree with, so nothing is offered as agreeing."""
        unread = (await _groups(client, register))[reading_groups.UNREAD]
        assert unread["proposed"] == ""
        assert {member["label"] for member in unread["members"]} == {""}


@pytest.mark.asyncio
class TestAgreeingAGroup:
    async def test_agrees_each_description_under_it_as_it_stands(self, client, session, register):
        response = await _answer(client, register, reading_groups.ORDINARY, "AGREE")
        assert response.status_code == 200, response.text
        assert response.json() == {
            "group": reading_groups.ORDINARY,
            "agreed": 2,
            "answered": 0,
            "unread": 0,
        }

        for said in ("Raw material", "Factory power"):
            stored = await _stored(session, said)
            assert (stored.label, stored.confirmed) == ("NOT_ENGAGED", True)
            assert stored.reason == f"The reader's reason for {said}.", "agreed as it stood, not rewritten"

    async def test_and_the_group_then_reads_as_settled(self, client, register):
        await _answer(client, register, reading_groups.ORDINARY, "AGREE")
        ordinary = (await _groups(client, register))[reading_groups.ORDINARY]
        assert ordinary["settled"] == ordinary["total"] == 3

    async def test_it_touches_nothing_outside_the_group(self, client, session, register):
        await _answer(client, register, reading_groups.ORDINARY, "AGREE")
        assert (await _stored(session, "Hotel booking")).confirmed is False
        assert (await _stored(session, "Staff medical cover")).confirmed is False

    async def test_answering_as_the_reader_did_is_agreeing_not_rewriting(self, client, session, register):
        response = await _answer(client, register, reading_groups.ORDINARY, "NOT_ENGAGED")
        assert (response.json()["agreed"], response.json()["answered"]) == (2, 0)
        assert (await _stored(session, "Raw material")).reason == "The reader's reason for Raw material."


@pytest.mark.asyncio
class TestAnsweringAGroupDifferently:
    async def test_is_the_auditors_answer_on_each_description(self, client, session, register):
        response = await _answer(
            client, register, reading_groups.ENGAGED_UNPLACED, "NOT_ENGAGED", "Staff training venue."
        )
        assert response.status_code == 200, response.text
        assert (response.json()["agreed"], response.json()["answered"]) == (0, 1)

        stored = await _stored(session, "Hotel booking")
        assert (stored.label, stored.confirmed) == ("NOT_ENGAGED", True)

    async def test_and_its_rows_move_to_the_group_that_answer_files_them_under(self, client, register):
        await _answer(
            client, register, reading_groups.ENGAGED_UNPLACED, "NOT_ENGAGED", "Staff training venue."
        )
        groups = await _groups(client, register)
        assert reading_groups.ENGAGED_UNPLACED not in groups
        assert "P-1" in {member["reference"] for member in groups[reading_groups.ORDINARY]["members"]}

    async def test_a_group_nothing_read_can_still_be_answered(self, client, session, register):
        """A check is never held on the model alone. The auditor's answer is
        recorded as a reading of their own, as the per-description answer is."""
        response = await _answer(client, register, reading_groups.UNREAD, "UNCLEAR")
        assert (response.json()["answered"], response.json()["unread"]) == (1, 0)
        stored = await _stored(session, "Office rent")
        assert (stored.label, stored.confirmed) == ("UNCLEAR", True)

    async def test_but_agreeing_with_nothing_writes_nothing_and_says_so(self, client, session, register):
        response = await _answer(client, register, reading_groups.UNREAD, "AGREE")
        assert response.status_code == 200, response.text
        assert (response.json()["agreed"], response.json()["unread"]) == (0, 1)
        session.expire_all()
        written = (
            await session.execute(
                select(ReceiptReading).where(
                    ReceiptReading.fingerprint == receipts.fingerprint("Office rent")
                )
            )
        ).scalar_one_or_none()
        assert written is None


@pytest.mark.asyncio
class TestOnlyTheRowsTheAuditorLeftIn:
    async def test_a_description_taken_out_of_the_group_is_not_answered(self, client, session, register):
        """Taking a row out says this decision is not about it, and an answer
        over the group is a decision about the group."""
        ordinary = (await _groups(client, register))[reading_groups.ORDINARY]
        power = next(member for member in ordinary["members"] if member["description"] == "Factory power")
        excluded = await client.post(
            f"{API.format(case=register)}/rows/{power['row_id']}/override",
            json={"action": "EXCLUDE", "reason": "Under a separate contract."},
        )
        assert excluded.status_code == 200, excluded.text

        response = await _answer(client, register, reading_groups.ORDINARY, "AGREE")
        assert response.json()["agreed"] == 1
        assert (await _stored(session, "Factory power")).confirmed is False
        assert (await _stored(session, "Raw material")).confirmed is True


@pytest.mark.asyncio
class TestWhatIsRefused:
    @pytest.mark.parametrize("answer", ["EXCLUDED", "MAYBE", ""])
    async def test_an_answer_that_is_not_one_of_the_four(self, client, register, answer):
        response = await _answer(client, register, reading_groups.ORDINARY, answer)
        assert response.status_code == 422

    async def test_a_group_the_question_does_not_produce(self, client, register):
        response = await _answer(client, register, "A50_HOSPITALITY", "AGREE")
        assert response.status_code == 404

    async def test_the_trial_balance_is_settled_by_approving_its_groups(self, client, case_id):
        """An account's reading and its role are confirmed together there."""
        response = await client.post(
            f"/api/cases/{case_id}/investigation/readings/TB/TB-ROLE/groups/REVENUE/answer",
            json={"answer": "AGREE"},
        )
        assert response.status_code == 404

    async def test_a_question_read_by_a_service_of_its_own(self, client, case_id):
        response = await client.post(
            f"/api/cases/{case_id}/investigation/readings/22/RULE-22/groups/UNREAD/answer",
            json={"answer": "AGREE"},
        )
        assert response.status_code == 404
