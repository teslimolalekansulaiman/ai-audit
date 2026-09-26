"""Two confirmation screens that could not say why they were asking.

Both of them ask once and remember the answer, and both were doing that
correctly. What neither could do was tell an auditor which of two situations
they were looking at - and the two situations mean opposite amounts of work.

**A chart carried forward reads like a chart nobody has touched.** "120 of 120
account(s) still to confirm" is the sentence whether nothing has ever been
decided about any of them or whether every one was settled on this taxpayer's
last case and is sitting filled in, waiting to be accepted. The first is an
afternoon; the second is one click. An auditor who cannot tell them apart reads
the screen as the platform having forgotten what they told it - which is the
same failure as rule 2, one figure standing for two states that mean different
things.

**A layout that moved reads like a layout nobody has answered for.** The
header-row hash exists to catch exactly one thing: a column renamed, inserted or
reordered since the mapping was settled. When it catches it, the screen looked
identical to a first-ever file - so the most valuable signal the design has was
delivered as an ordinary question. Saying how many layouts of this kind have been
confirmed separates them, and says nothing that is not a fact.

Neither change moves a gate. A carried role is still not a confirmed role,
because nobody confirmed it here.
"""

import uuid
from io import BytesIO

import pytest
from openpyxl import Workbook

from app.db import SessionLocal
from app.domain.accounts import AccountRole
from app.investigation import account_roles
from app.investigation.enums import RoleSource

pytestmark = pytest.mark.anyio

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _book(rows: list[list], name: str = "Sheet1") -> bytes:
    book = Workbook()
    book.remove(book.active)
    sheet = book.create_sheet(name)
    for row in rows:
        sheet.append(row)
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()


CHART = [
    ("4000", "Sales revenue", None),
    ("2100", "VAT payable", None),
    ("5000", "Cost of sales", None),
]


def _trial_balance(rows) -> bytes:
    return _book(
        [
            ["Account Code", "Account Name", "Account Type", "Debit", "Credit"],
            *[[code, name, stated or "", "0.00", "1000.00"] for code, name, stated in rows],
        ]
    )


async def _attach_chart(client, case_id: str, rows=CHART) -> None:
    response = await client.post(
        f"/api/cases/{case_id}/investigation/documents",
        data={"document_kind": "TRIAL_BALANCE"},
        files=[("files", ("tb.xlsx", _trial_balance(rows), XLSX))],
    )
    assert response.status_code == 201, response.text
    assert not response.json()["rejected"], response.json()["rejected"]


async def _roles(client, case_id: str) -> dict:
    response = await client.get(f"/api/cases/{case_id}/investigation/documents/account-roles")
    assert response.status_code == 200, response.text
    return response.json()


async def _confirm(client, case_id: str, choices: dict[str, str]) -> None:
    response = await client.post(
        f"/api/cases/{case_id}/investigation/documents/account-roles",
        json={"choices": choices},
    )
    assert response.status_code == 200, response.text


@pytest.fixture
async def case_id(client, case_payload) -> str:
    response = await client.post("/api/cases", json=case_payload)
    assert response.status_code == 201, response.text
    return response.json()["id"]


class TestTheOutstandingAccountsSayWhatTheyAre:
    async def test_the_three_parts_account_for_every_outstanding_one(self, client, case_id):
        """Whatever the file and the model between them managed, the breakdown
        has to be the whole of what is outstanding. A part that went missing
        would understate the work in a way nobody could see."""
        await _attach_chart(client, case_id)
        view = await _roles(client, case_id)
        assert view["carried"] + view["proposed"] + view["unproposed"] == view["outstanding"]
        assert view["confirmed"] + view["outstanding"] == view["total"]

    async def test_a_chart_nobody_has_seen_carries_nothing(self, client, case_id):
        await _attach_chart(client, case_id)
        view = await _roles(client, case_id)
        assert view["total"] == len(CHART)
        assert view["carried"] == 0, "nothing was confirmed for this taxpayer before"

    async def test_a_chart_settled_last_case_comes_back_as_carried(self, client, case_id, case_payload):
        """The sentence that read as the platform having forgotten. Every one of
        these was decided, and the screen has to say so rather than counting
        them among the ones nobody has looked at."""
        await _attach_chart(client, case_id)
        await _confirm(
            client,
            case_id,
            {"4000": "REVENUE_TRADING", "2100": "VAT_OUTPUT", "5000": "EXPENSE_OPERATING"},
        )

        # The same taxpayer: they are matched on their registration, so the same
        # payload opens a second case against the same chart.
        second = (await client.post("/api/cases", json=case_payload)).json()["id"]
        await _attach_chart(client, second)

        view = await _roles(client, second)
        assert view["outstanding"] == len(CHART), "inherited is proposed, not confirmed"
        assert view["carried"] == len(CHART)
        assert view["proposed"] == 0
        assert view["unproposed"] == 0

    async def test_the_files_own_stated_type_counts_as_proposed_not_carried(self, client, case_id):
        """A taxpayer's assertion about their own books is worth reading and is
        not an auditor's decision. Counting it as carried would put somebody
        else's word where a confirmation belongs."""
        await _attach_chart(client, case_id, [("4000", "Sales", "REVENUE_TRADING")])
        view = await _roles(client, case_id)
        assert view["proposed"] == 1
        assert view["carried"] == 0

    async def test_an_account_nothing_could_propose_for_is_counted_apart(self, client, case_id):
        """No memory, no stated type, and no model reachable in this
        environment. Those are the only ones that are a question from scratch,
        and folding them in with the proposals would say work was done on them
        that was not."""
        await _attach_chart(client, case_id)
        view = await _roles(client, case_id)
        rows = {row["account_code"]: row for row in view["accounts"]}
        unproposed = [code for code, row in rows.items() if row["proposed_role"] is None]
        assert view["unproposed"] == len(unproposed)


class TestTheGateDoesNotMove:
    async def test_a_carried_role_still_reaches_no_rule(self, client, case_id, case_payload):
        """The whole point of the gate. Splitting the count is a change to what
        the screen says, and must not be a change to what the checks may read."""
        await _attach_chart(client, case_id)
        await _confirm(client, case_id, {"4000": "REVENUE_TRADING"})

        second = (await client.post("/api/cases", json=case_payload)).json()["id"]
        await _attach_chart(client, second)
        await _roles(client, second)  # opening the screen is what proposes

        async with SessionLocal() as session:
            confirmed = await account_roles.confirmed_roles(session, uuid.UUID(second))
            rows = await account_roles.pending(session, uuid.UUID(second))
            await session.commit()

        assert confirmed == {}, "a role carried forward is not a role anybody confirmed here"
        revenue = next(row for row in rows if row.account_code == "4000")
        assert revenue.proposed_from is RoleSource.REMEMBERED
        assert revenue.proposed_role is AccountRole.REVENUE_TRADING
        assert revenue.confirmed_role is None

    async def test_accepting_the_screen_as_it_stands_settles_the_carried_ones(
        self, client, case_id, case_payload
    ):
        """The click the breakdown promises. If accepting the proposals did not
        settle them, telling an auditor they are one click away would be a lie
        about their own screen."""
        await _attach_chart(client, case_id)
        await _confirm(
            client,
            case_id,
            {"4000": "REVENUE_TRADING", "2100": "VAT_OUTPUT", "5000": "EXPENSE_OPERATING"},
        )
        second = (await client.post("/api/cases", json=case_payload)).json()["id"]
        await _attach_chart(client, second)

        view = await _roles(client, second)
        await _confirm(
            client,
            second,
            {row["account_code"]: row["proposed_role"] for row in view["accounts"]},
        )

        settled = await _roles(client, second)
        assert settled["outstanding"] == 0
        assert settled["carried"] == 0
        assert settled["confirmed"] == len(CHART)


# ------------------------------------- and the other screen, for the other half
#: A sales register carrying two columns that both read as the customer's VAT
#: registration. Nothing in the headers separates them, so the mapper refuses to
#: choose - which is the case that puts this screen in front of an auditor.
AMBIGUOUS = [
    ["Invoice No.", "Invoice Date", "Tax Number", "VAT Number", "Net", "VAT", "Total"],
    ["SI-0001", "2025-01-15", "3087654321", "300000000000003", "1000.00", "150.00", "1150.00"],
    ["SI-0002", "2025-02-11", "3087654321", "300000000000003", "2000.00", "300.00", "2300.00"],
]

#: The same register with one column inserted. Same questions, different hash -
#: so a mapping settled against the first cannot apply to this one.
MOVED = [
    ["Invoice No.", "Branch", "Invoice Date", "Tax Number", "VAT Number", "Net", "VAT", "Total"],
    ["SI-0001", "Riyadh", "2025-01-15", "3087654321", "300000000000003", "1000.00", "150.00", "1150.00"],
    ["SI-0002", "Riyadh", "2025-02-11", "3087654321", "300000000000003", "2000.00", "300.00", "2300.00"],
]


async def _upload(client, case_id: str, kind: str, name: str, data: bytes) -> None:
    response = await client.post(
        f"/api/cases/{case_id}/investigation/documents",
        data={"document_kind": kind},
        files=[("files", (name, data, XLSX))],
    )
    assert response.status_code == 201, response.text


async def _confirm_sheets(client, case_id: str) -> None:
    response = await client.post(f"/api/cases/{case_id}/investigation/documents/sheets/confirm", json={})
    assert response.status_code == 200, response.text


async def _mappings(client, case_id: str) -> dict:
    response = await client.get(f"/api/cases/{case_id}/investigation/documents/mappings")
    assert response.status_code == 200, response.text
    return response.json()


async def _ask_and_answer(client, case_id: str, rows: list[list]) -> dict | None:
    """Uploads a register, and settles whatever the mapper could not.

    Returns the sheet as it was put to the auditor, or ``None`` if this build's
    mapper resolved the file on its own - in which case there is no question to
    say anything about.
    """
    await _upload(client, case_id, "SALES_REGISTER", "register.xlsx", _book(rows))
    await _confirm_sheets(client, case_id)
    view = await _mappings(client, case_id)
    if not view["sheets"]:
        return None
    sheet = view["sheets"][0]
    response = await client.post(
        f"/api/cases/{case_id}/investigation/documents/mappings/{sheet['sheet_id']}",
        json={
            "choices": {b["field"]: b["candidates"][0]["column_index"] for b in sheet["needs_confirmation"]}
        },
    )
    assert response.status_code == 200, response.text
    return sheet


class TestAMappingQuestionSaysWhetherItHasBeenAnsweredBefore:
    async def test_a_layout_nobody_has_answered_for_says_so(self, client, case_id):
        """The ordinary case: a new client, a new accounting system, a first
        quarter. There is nothing to have missed."""
        await _upload(client, case_id, "SALES_REGISTER", "q1.xlsx", _book(AMBIGUOUS))
        await _confirm_sheets(client, case_id)
        view = await _mappings(client, case_id)
        if not view["sheets"]:
            pytest.skip("this build's mapper resolved the file without asking")
        assert all(sheet["known_layouts"] == 0 for sheet in view["sheets"])

    async def test_a_layout_that_moved_since_it_was_settled_is_distinguishable(
        self, client, case_id, case_payload
    ):
        """The signal the header-row hash exists to produce, and the one that
        was being delivered as an ordinary question. A column inserted since the
        mapping was confirmed is exactly what silently corrupts a quarter of
        analysis, and the screen now has the fact it needs to say so."""
        answered = await _ask_and_answer(client, case_id, AMBIGUOUS)
        if answered is None:
            pytest.skip("this build's mapper resolved the file without asking")

        second = (await client.post("/api/cases", json=case_payload)).json()["id"]
        await _upload(client, second, "SALES_REGISTER", "q2.xlsx", _book(MOVED))
        await _confirm_sheets(client, second)
        view = await _mappings(client, second)
        if not view["sheets"]:
            pytest.skip("this build's mapper resolved the changed layout on its own")

        assert view["sheets"][0]["fingerprint"] != answered["fingerprint"], (
            "a changed layout must miss the stored hash, or there is nothing to report"
        )
        assert view["sheets"][0]["known_layouts"] >= 1

    async def test_the_count_is_of_layouts_not_of_this_case(self, client, case_id):
        """A layout belongs to an export, not to a taxpayer: a practice sends the
        same file for every client on the same system, which is the whole reason
        confirming one is worth remembering. Scoping the count to the case would
        report nothing on precisely the second file it was meant to help with."""
        from sqlalchemy import func, select

        from app.domain.documents import DocumentKind
        from app.investigation.models import MappingProfile

        if await _ask_and_answer(client, case_id, AMBIGUOUS) is None:
            pytest.skip("this build's mapper resolved the file without asking")

        async with SessionLocal() as session:
            stored = await session.scalar(
                select(func.count())
                .select_from(MappingProfile)
                .where(MappingProfile.document_kind == DocumentKind.SALES_REGISTER)
            )
        assert stored and stored >= 1, "the confirmed layout was not remembered at all"


class TestEveryColumnItCanAskAboutSaysWhatItIsFor:
    """The third reason the screen was hard to read, and the plainest.

    A field name and a row of the file's own headings is a puzzle; the same thing
    with a sentence under it is a question. The mechanism for that sentence has
    been there since the bank statement needed it - and it was written for the
    bank statement and nothing else, so four fields out of sixty-six carried one
    and every other screen asked `Customer vatin` with nothing beside it.

    That is the failure the first working rule names exactly: the fix was applied
    to the file in front of us rather than to the class of gap. This test is the
    class. A new mappable column added without saying what it is for fails here,
    which is the only way the gap does not reopen.
    """

    def test_no_column_an_auditor_can_be_asked_about_is_unexplained(self):
        from app.ingest.canonical import mappable_fields
        from app.investigation.ingestion import _TABULAR

        unexplained = [
            f"{kind.value}.{field.name}"
            for kind in _TABULAR
            for field in mappable_fields(kind)
            if not field.purpose.strip()
        ]
        assert not unexplained, (
            "a column that can be put to an auditor has to say what it is for: "
            + ", ".join(sorted(unexplained))
        )

    def test_the_sentence_says_something_the_name_does_not(self):
        """A purpose that reads back the field's own name is the appearance of an
        explanation without one, and would satisfy the test above while leaving
        the screen exactly as unreadable."""
        from app.ingest.canonical import mappable_fields
        from app.investigation.ingestion import _TABULAR

        thin = [
            f"{kind.value}.{field.name}"
            for kind in _TABULAR
            for field in mappable_fields(kind)
            if len(field.purpose.split()) < 8
        ]
        assert not thin, "these read as a label rather than a purpose: " + ", ".join(sorted(thin))

    def test_the_return_is_left_out_because_it_has_no_columns_to_bind(self):
        """The boundary, stated rather than assumed. A return is a form: nothing
        about it reaches the confirmation screen, so requiring the copy for a
        screen on its fields would be requiring copy nobody will ever read."""
        from app.domain.documents import DocumentKind
        from app.investigation.ingestion import _TABULAR

        assert DocumentKind.VAT_RETURN not in _TABULAR

    async def test_the_sentence_travels_with_the_question(self, client, case_id):
        """Written on the schema and read onto the screen at the moment of
        asking, rather than stored on every mapping row the platform has ever
        confirmed - where it would go stale and could not be revised."""
        await _upload(client, case_id, "SALES_REGISTER", "q1.xlsx", _book(AMBIGUOUS))
        await _confirm_sheets(client, case_id)
        view = await _mappings(client, case_id)
        if not view["sheets"]:
            pytest.skip("this build's mapper resolved the file without asking")
        asked = view["sheets"][0]["needs_confirmation"]
        assert asked, "a sheet on this screen has at least one open field"
        for binding in asked:
            assert binding["purpose"].strip(), f"{binding['field']} was asked about with no explanation"
