"""Running without the confirm work done, and saying so rather than pretending.

The confirm gates never refused a round. They did something quieter and worse:
the checks inside decline for want of what they ask, so an auditor who ran
before settling anything got a screen of NOT_RUN - accurate, and worth nothing.
The practical effect was a platform that stopped until somebody had worked
through every reading queue, with no partial answer available on the way.

Two things change, and they pull in opposite directions on purpose.

**Nothing stops.** The queues are counted and reported before the round rather
than discovered after it, so the auditor decides knowing what is outstanding -
settle first, or run now and settle from the findings. One refusal survives:
a worksheet nobody has named is parsed into nothing, so there is no population
for a check to run over and nothing for it to decline about either.

**And running on a reading is not agreeing with it.** The round may be told to
proceed on what a model read, and then it reads proposals - but no proposal
becomes a confirmation. The reason is specific and not a principle: a
confirmation is remembered for the *taxpayer* and reused on their later cases,
so one written that nobody gave would settle that taxpayer's chart for every
case after this one, and the next auditor would open it seeing a decision with
no way to tell that nobody made it. There is no undo for that.

So: the round ran on it, the store still says nobody agreed it, and the account
or wording it rested on says which.
"""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.ai.criteria import Label
from app.domain.accounts import AccountRole
from app.domain.documents import DocumentKind
from app.investigation import receipts
from app.investigation.enums import DatasetKind, ParseStatus, RoleSource
from app.investigation.models import (
    CaseAccountRole,
    Dataset,
    LedgerAccount,
    PackSheet,
    ReceiptReading,
    RegisterRow,
)
from app.investigation.orchestrator import build_rule_context
from app.investigation.pending import _WHERE_IS, Kind, Where, what_is_pending
from app.investigation.questions import DEDUCTIBILITY_QUESTION_KEY
from app.models import AuditCase, CaseDocument, Taxpayer, TaxpayerActivity

pytestmark = pytest.mark.anyio

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
_NEXT = [0]


async def _case(session, *, officer: str = "A. Officer") -> AuditCase:
    _NEXT[0] += 1
    serial = _NEXT[0]
    taxpayer = Taxpayer(
        name=f"Taxpayer {serial}",
        tin=f"30099{serial:05d}",
        vat_number=f"30099{serial:05d}00003",
        contact_phone="+966500000003",
        contact_address="Riyadh",
        email=f"f{serial}@example.test",
    )
    # Registered to do something. A taxpayer with no activity is itself
    # outstanding - every reading is asked against the trade - and these tests
    # are about the queues, not about that.
    taxpayer.activities = [TaxpayerActivity(activity_code="46", position=0)]
    session.add(taxpayer)
    await session.flush()
    case = AuditCase(
        case_number=f"VAT-2027-{serial:05d}",
        taxpayer_id=taxpayer.id,
        creation_reason="Proposals test",
        tax_period_from=date(2025, 1, 1),
        tax_period_to=date(2025, 3, 31),
        audit_manager="B. Manager",
        audit_supervisor="C. Supervisor",
        audit_officer=officer,
    )
    session.add(case)
    await session.flush()
    return case


async def _dataset(session, case: AuditCase, kind: DatasetKind) -> Dataset:
    document = CaseDocument(
        case_id=case.id,
        document_kind=DocumentKind(kind.value),
        filename=f"{kind.value.lower()}.xlsx",
        content_type=XLSX,
        size_bytes=1024,
        sha256=uuid.uuid4().hex,
        data=b"x",
    )
    session.add(document)
    await session.flush()
    dataset = Dataset(
        case_id=case.id,
        document_id=document.id,
        kind=kind,
        version=1,
        checksum=uuid.uuid4().hex,
        parse_status=ParseStatus.PARSED,
        is_current=True,
        row_count=1,
    )
    session.add(dataset)
    await session.flush()
    return dataset


async def _trial_balance(session, case: AuditCase, *, confirmed: bool) -> None:
    """One revenue account, read by a model and settled or not."""
    dataset = await _dataset(session, case, DatasetKind.TRIAL_BALANCE)
    session.add(
        LedgerAccount(
            dataset_id=dataset.id,
            row_number=1,
            gl_account_code="4000",
            account_name="Sales revenue",
            account_type="REVENUE",
            period_credit=Decimal("500000.00"),
        )
    )
    session.add(
        CaseAccountRole(
            case_id=case.id,
            dataset_id=dataset.id,
            account_code="4000",
            account_name="Sales revenue",
            proposed_role=AccountRole.REVENUE_TRADING,
            proposed_from=RoleSource.MODEL,
            proposed_reason="The name and the stated type both say revenue.",
            confirmed_role=AccountRole.REVENUE_TRADING if confirmed else None,
            confirmed_by="A. Officer" if confirmed else "",
        )
    )
    await session.flush()


async def _purchase_reading(session, case: AuditCase, *, confirmed: bool) -> None:
    dataset = await _dataset(session, case, DatasetKind.PURCHASE_REGISTER)
    session.add(
        RegisterRow(
            dataset_id=dataset.id,
            row_number=1,
            invoice_number="INV-1",
            description="هدايا للعملاء",
            amount_excl_vat=Decimal("9000.00"),
            vat_charged=Decimal("1350.00"),
        )
    )
    session.add(
        ReceiptReading(
            taxpayer_id=case.taxpayer_id,
            question=DEDUCTIBILITY_QUESTION_KEY,
            fingerprint=receipts.fingerprint("هدايا للعملاء"),
            wording="هدايا للعملاء",
            label=Label.ENGAGES.value,
            reason="Gifts to customers.",
            confirmed=confirmed,
        )
    )
    await session.flush()


# ------------------------------------------------- A: counted, not enforced
class TestWhatIsPending:
    async def test_a_case_with_nothing_outstanding_says_so(self, session):
        case = await _case(session)
        found = await what_is_pending(session, case.id)

        assert found.settled
        assert found.may_run
        assert found.waiting == 0

    async def test_a_reading_queue_is_reported_and_does_not_stop_the_round(self, session):
        """The whole point. These used not to refuse a round either - they just
        made every check that needed them decline, which an auditor only found
        out afterwards."""
        case = await _case(session)
        await _trial_balance(session, case, confirmed=False)

        found = await what_is_pending(session, case.id)

        assert found.waiting >= 1
        assert found.may_run
        assert not found.blocking
        assert all(item.kind is Kind.READING for item in found.settleable)

    async def test_each_queue_names_what_settling_it_would_let_run(self, session):
        """An auditor deciding whether to spend the time needs to know what the
        time buys. "23 outstanding" on its own does not say."""
        case = await _case(session)
        await _trial_balance(session, case, confirmed=False)

        found = await what_is_pending(session, case.id)
        roles = [item for item in found.items if "account" in item.label.lower()]

        assert roles
        assert roles[0].unlocks
        assert roles[0].settled_on

    async def test_and_names_the_screen_as_a_place_rather_than_as_a_sentence(self, session):
        """A dialog that names a screen and stops there is giving directions,
        and the queue most worth settling is the one the auditor is least
        likely to have found. So the place is a value the screen can send them
        to, and the sentence under it is that same value's name - one table, so
        a reorganisation of the tabs cannot leave correct-sounding directions
        to a section that moved."""
        case = await _case(session)
        await _trial_balance(session, case, confirmed=False)
        session.add(
            PackSheet(
                case_id=case.id,
                document_id=(await _dataset(session, case, DatasetKind.SALES_REGISTER)).document_id,
                sheet_name="Sheet nobody has named",
                position=9,
            )
        )
        await session.flush()

        found = await what_is_pending(session, case.id)
        at = {item.kind: item.settle_at for item in found.items}

        assert at[Kind.DOCUMENT_KIND] is Where.RECEIVED_DOCUMENTS
        assert at[Kind.READING] is Where.READINGS
        # The two cannot disagree: the sentence is derived from the place.
        assert all(item.settled_on == _WHERE_IS[item.settle_at] for item in found.items)

    async def test_a_worksheet_nobody_has_named_is_the_one_that_still_refuses(self, session):
        """Not stubbornness: an unnamed sheet is parsed into nothing, so there
        is no population to run a check over and none to decline about."""
        case = await _case(session)
        session.add(
            PackSheet(
                case_id=case.id,
                document_id=(await _dataset(session, case, DatasetKind.SALES_REGISTER)).document_id,
                sheet_name="Sheet3",
                position=3,
            )
        )
        await session.flush()

        found = await what_is_pending(session, case.id)

        assert not found.may_run
        assert found.blocking
        assert found.blocking[0].kind is Kind.DOCUMENT_KIND
        assert "Sheet3" in found.blocking[0].label

    async def test_the_blocking_one_leads_whatever_else_is_waiting(self, session):
        case = await _case(session)
        await _trial_balance(session, case, confirmed=False)
        session.add(
            PackSheet(
                case_id=case.id,
                document_id=(await _dataset(session, case, DatasetKind.SALES_REGISTER)).document_id,
                sheet_name="Sheet3",
                position=3,
            )
        )
        await session.flush()

        found = await what_is_pending(session, case.id)

        assert found.items[0].blocks_the_round

    async def test_it_counts_the_queues_the_way_the_tab_counts_them(self, session):
        """Two ways of counting one queue is how two screens come to disagree
        about how much work is left, which is the warning the counter it calls
        carries in its own docstring."""
        from app.investigation import readings

        case = await _case(session)
        await _trial_balance(session, case, confirmed=False)

        found = await what_is_pending(session, case.id)
        total = await readings.outstanding(session, case.id)

        assert sum(item.waiting for item in found.settleable) == total

    async def test_the_route_answers_it(self, client, case_id):
        response = await client.get(f"/api/cases/{case_id}/investigation/pending")

        assert response.status_code == 200, response.text
        body = response.json()
        assert body["may_run"] is True
        assert isinstance(body["items"], list)


# ------------------------- B: a basis the round runs on, never a confirmation
class TestAnUnsettledRoleIsABasisAndNotAWall:
    async def test_by_default_a_proposal_reaches_no_rule(self, session):
        """Unchanged, and it has to be: this is what every round does unless an
        auditor decides otherwise at the warning."""
        case = await _case(session)
        await _trial_balance(session, case, confirmed=False)

        ctx = await build_rule_context(session, case.id)
        ledger = ctx.datasets[DatasetKind.TRIAL_BALANCE]

        assert ledger.by_role(AccountRole.REVENUE_TRADING) == []
        assert len(ledger.awaiting_a_role) == 1
        assert ctx.on_proposals is False

    async def test_told_to_proceed_it_reads_the_proposal(self, session):
        case = await _case(session)
        await _trial_balance(session, case, confirmed=False)

        ctx = await build_rule_context(session, case.id, on_proposals=True)
        ledger = ctx.datasets[DatasetKind.TRIAL_BALANCE]

        assert len(ledger.by_role(AccountRole.REVENUE_TRADING)) == 1
        assert ledger.awaiting_a_role == []
        assert ctx.on_proposals is True

    async def test_and_the_account_says_nobody_settled_it(self, session):
        """Ran on it is not agreed with it, and the account carries which."""
        case = await _case(session)
        await _trial_balance(session, case, confirmed=False)

        ctx = await build_rule_context(session, case.id, on_proposals=True)
        ledger = ctx.datasets[DatasetKind.TRIAL_BALANCE]

        [account] = ledger.by_role(AccountRole.REVENUE_TRADING)
        assert account.settled is False
        assert [a.gl_account_code for a in ledger.taken_on_a_proposal] == ["4000"]

    async def test_a_confirmed_role_is_settled_either_way(self, session):
        case = await _case(session)
        await _trial_balance(session, case, confirmed=True)

        for on_proposals in (False, True):
            ctx = await build_rule_context(session, case.id, on_proposals=on_proposals)
            ledger = ctx.datasets[DatasetKind.TRIAL_BALANCE]
            [account] = ledger.by_role(AccountRole.REVENUE_TRADING)
            assert account.settled is True
            assert ledger.taken_on_a_proposal == []

    async def test_an_account_nothing_has_read_is_still_absent(self, session):
        """Proceeding does not conjure a reading. An account no model got to
        has no proposal to take, and the absence is the answer - counting it as
        an unsettled basis would report a chart nobody read as one half-read."""
        case = await _case(session)
        dataset = await _dataset(session, case, DatasetKind.TRIAL_BALANCE)
        session.add(
            LedgerAccount(
                dataset_id=dataset.id,
                row_number=1,
                gl_account_code="9999",
                account_name="Suspense",
                period_credit=Decimal("1000.00"),
            )
        )
        await session.flush()

        ctx = await build_rule_context(session, case.id, on_proposals=True)
        ledger = ctx.datasets[DatasetKind.TRIAL_BALANCE]

        assert len(ledger.awaiting_a_role) == 1
        assert ledger.taken_on_a_proposal == []
        assert ledger.accounts[0].settled is True


class TestNothingIsEverWrittenAsConfirmed:
    """The one thing that cannot be undone, so the one thing most worth pinning.

    A confirmation is remembered for the taxpayer and reused on their later
    cases. One written that nobody gave settles that taxpayer's chart for every
    case after this, and no later auditor can tell it from a real decision.
    """

    async def test_running_on_a_proposed_role_leaves_it_proposed(self, session):
        case = await _case(session)
        await _trial_balance(session, case, confirmed=False)

        await build_rule_context(session, case.id, on_proposals=True)

        row = await session.scalar(select(CaseAccountRole).where(CaseAccountRole.case_id == case.id))
        assert row is not None
        assert row.confirmed_role is None
        assert row.confirmed_by == ""
        assert row.proposed_role is AccountRole.REVENUE_TRADING

    async def test_running_on_an_unconfirmed_reading_leaves_it_unconfirmed(self, session):
        case = await _case(session)
        await _purchase_reading(session, case, confirmed=False)

        await build_rule_context(session, case.id, on_proposals=True)

        row = await session.scalar(
            select(ReceiptReading).where(ReceiptReading.taxpayer_id == case.taxpayer_id)
        )
        assert row is not None
        assert row.confirmed is False

    async def test_a_reading_taken_on_a_proposal_still_says_nobody_agreed(self, session):
        """Which is what lets anything that rested on it name what it rested on."""
        case = await _case(session)
        await _purchase_reading(session, case, confirmed=False)

        ctx = await build_rule_context(session, case.id, on_proposals=True)
        taken = [read for readings in ctx.receipt_readings.values() for read in readings.values()]

        assert taken
        assert all(read.confirmed is False for read in taken)

    async def test_and_by_default_it_is_not_taken_at_all(self, session):
        case = await _case(session)
        await _purchase_reading(session, case, confirmed=False)

        ctx = await build_rule_context(session, case.id)

        assert all(not readings for readings in ctx.receipt_readings.values())


class TestTheStoreAnswersBothWays:
    def test_held_takes_the_confirmed_ones_or_all_of_them(self):
        agreed = receipts.Reading(wording="a", key="a", label=Label.ENGAGES, reason="", confirmed=True)
        proposed = receipts.Reading(wording="b", key="b", label=Label.ENGAGES, reason="")
        held = receipts.Held({"a": agreed, "b": proposed})

        assert set(held.taken(on_proposals=False)) == {"a"}
        assert set(held.taken(on_proposals=True)) == {"a", "b"}

    def test_taking_them_does_not_change_the_store(self):
        proposed = receipts.Reading(wording="b", key="b", label=Label.ENGAGES, reason="")
        held = receipts.Held({"b": proposed})

        held.taken(on_proposals=True)

        assert held.readings["b"].confirmed is False
        assert held.confirmed == {}


class TestTheRoundRecordsWhatItRanOn:
    async def test_a_round_says_which_basis_it_used(self, client, case_id, pack):
        """Asked months later about a round nobody remembers, and the policy is
        where the rest of what a round ran under already lives."""
        from app.investigation.models import InvestigationRound

        from .conftest import attach

        await attach(client, case_id, "SALES_REGISTER", "sales.xlsx", pack.sales_register)
        response = await client.post(
            f"/api/cases/{case_id}/investigation/rounds",
            json={"trigger": "INITIAL", "on_proposals": True},
        )
        assert response.status_code == 201, response.text

        from app.db import SessionLocal

        async with SessionLocal() as handle:
            round_ = await handle.scalar(
                select(InvestigationRound).where(InvestigationRound.case_id == uuid.UUID(str(case_id)))
            )
            assert round_ is not None
            assert round_.policy["basis"] == "PROPOSALS_INCLUDED"

    async def test_and_an_ordinary_round_says_the_other(self, client, case_id, pack):
        from app.investigation.models import InvestigationRound

        from .conftest import attach

        await attach(client, case_id, "SALES_REGISTER", "sales.xlsx", pack.sales_register)
        response = await client.post(
            f"/api/cases/{case_id}/investigation/rounds", json={"trigger": "INITIAL"}
        )
        assert response.status_code == 201, response.text

        from app.db import SessionLocal

        async with SessionLocal() as handle:
            round_ = await handle.scalar(
                select(InvestigationRound).where(InvestigationRound.case_id == uuid.UUID(str(case_id)))
            )
            assert round_ is not None
            assert round_.policy["basis"] == "CONFIRMED_ONLY"
