"""The groups, the row an auditor takes out, and the decision, over HTTP.

Everything below this was already built and tested without a database. This is
the layer that puts it on a screen, and it has three failure modes of its own -
each one a way for the API to be more permissive than the rule it is serving:

**A rule that raises an observation must not be able to confirm a finding.**
Rule 16 is Article 49 and rule 22's second question is an observation about
receipts nobody could trace. The buttons a screen draws are not the enforcement;
the route is.

**A group nobody has read is not a population to decide about.** Neither is one
the criteria never reached. The API says so rather than leaving it to whoever
draws the page.

**An exclusion with no reason is not an audit trail.** Required here as it is in
the database, because a row taken out comes back in a report with nothing to say
for itself.

And the two bank-side questions have to arrive on the same route as the three
register ones. They have services of their own - the generic reading runner
knows nothing about accounts, ownership or a sales register - and a screen that
had to know which question came from where would be a screen that grows a branch
per rule.
"""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import select

from app.ai.criteria import Label
from app.domain.documents import DocumentKind
from app.investigation import counterparty, receipts, receipts_service, taxpayer_names
from app.investigation.enums import DatasetKind, GroupDecision, ParseStatus
from app.investigation.models import BankLine, Dataset, ReceiptReading, RegisterRow
from app.investigation.questions import INTERNAL_TRANSFER, OWNER_FUNDING
from app.models import AuditCase, CaseDocument, Taxpayer

API = "/api/cases/{case}/investigation"


async def _bank_case(session, *, deposits, sales=()):
    """A case with a statement, optional sales, and whatever readings are given.

    ``deposits`` is (narrative, amount, exclusion or None, counterparty name).
    """
    taxpayer = Taxpayer(
        name="XYZ Trading Co.",
        tin="3011223355",
        vat_number="301122335500103",
        contact_phone="+966500000000",
        contact_address="Riyadh",
        email="t@example.invalid",
    )
    session.add(taxpayer)
    await session.flush()
    case = AuditCase(
        case_number=f"VAT-2026-{uuid.uuid4().int % 100000:05d}",
        taxpayer_id=taxpayer.id,
        creation_reason="Group routes",
        tax_period_from=date(2025, 1, 1),
        tax_period_to=date(2025, 12, 31),
        audit_manager="B. Manager",
        audit_supervisor="C. Supervisor",
        audit_officer="A. Officer",
    )
    session.add(case)
    await session.flush()

    async def dataset_of(kind: DocumentKind, dataset_kind: DatasetKind) -> Dataset:
        document = CaseDocument(
            case_id=case.id,
            document_kind=kind,
            filename="f.xlsx",
            content_type="application/vnd.ms-excel",
            size_bytes=1,
            sha256=uuid.uuid4().hex,
            data=b"x",
        )
        session.add(document)
        await session.flush()
        held = Dataset(
            case_id=case.id,
            document_id=document.id,
            kind=dataset_kind,
            version=1,
            checksum=uuid.uuid4().hex,
            parse_status=ParseStatus.PARSED,
            is_current=True,
        )
        session.add(held)
        await session.flush()
        return held

    statement = await dataset_of(DocumentKind.BANK_STATEMENT, DatasetKind.BANK_STATEMENT)
    for index, (described, amount, under, party) in enumerate(deposits, start=1):
        session.add(
            BankLine(
                dataset_id=statement.id,
                row_number=index,
                transaction_date=date(2025, 3, index),
                description=described,
                deposit_amount=Decimal(amount),
            )
        )
        if under is not None:
            session.add(
                ReceiptReading(
                    taxpayer_id=taxpayer.id,
                    question=receipts.RECEIPT_QUESTION_KEY,
                    fingerprint=receipts.fingerprint(described),
                    wording=described,
                    label=Label.NOT_ENGAGED.value,
                    reason="settled",
                    disqualifier=under,
                    counterparty_name=party or "",
                    confirmed=True,
                )
            )
    if sales:
        register = await dataset_of(DocumentKind.SALES_REGISTER, DatasetKind.SALES_REGISTER)
        for index, name in enumerate(sales, start=1):
            session.add(
                RegisterRow(
                    dataset_id=register.id,
                    row_number=index,
                    invoice_number=f"INV-{index}",
                    invoice_date=date(2025, 2, index),
                    counterparty_name=name,
                    description="consulting",
                    amount_excl_vat=Decimal("1000.00"),
                    vat_charged=Decimal("150.00"),
                    total_incl_vat=Decimal("1150.00"),
                )
            )
    await taxpayer_names.adopt_from_registration(session, taxpayer.id)
    await session.flush()
    return case


class TestTheDepositsArriveAsGroups:
    async def test_a_claimed_transfer_nobody_established_is_not_filed_as_one(self, session):
        """The whole reason this question needs a group key of its own.

        A heading reading "Inter-account transfers" over a deposit explained by
        the word "internal" reports it as settled, which is the exclusion
        resting on its own claim.
        """
        case = await _bank_case(
            session,
            deposits=[("Internal transfer", "50000.00", INTERNAL_TRANSFER, "")],
        )
        groups = {g.key: g for g in await receipts_service.groups(session, case.id)}
        assert INTERNAL_TRANSFER not in groups
        assert receipts_service.UNSUPPORTED_TRANSFER in groups

    async def test_and_it_is_a_population_the_rule_still_has_to_answer_for(self, session):
        from app.investigation import reading_groups

        case = await _bank_case(
            session,
            deposits=[("Internal transfer", "50000.00", INTERNAL_TRANSFER, "")],
        )
        groups = {g.key: g for g in await receipts_service.groups(session, case.id)}
        held = groups[receipts_service.UNSUPPORTED_TRANSFER]
        assert held.kind is reading_groups.Kind.ENGAGED
        assert reading_groups.decidable(held.kind) is True

    async def test_a_transfer_the_taxpayer_established_is_filed_as_one(self, session):
        case = await _bank_case(
            session,
            deposits=[("Transfer in", "50000.00", INTERNAL_TRANSFER, "XYZ Trading Company")],
        )
        groups = {g.key: g for g in await receipts_service.groups(session, case.id)}
        assert INTERNAL_TRANSFER in groups
        assert receipts_service.UNSUPPORTED_TRANSFER not in groups

    async def test_an_exclusion_that_is_not_about_ownership_is_left_alone(self, session):
        """Only the transfer claim is gated. Asking who a loan came from would
        be asking a question nothing turns on."""
        case = await _bank_case(
            session,
            deposits=[("Shareholder deposit", "80000.00", OWNER_FUNDING, "")],
        )
        groups = {g.key: g for g in await receipts_service.groups(session, case.id)}
        assert OWNER_FUNDING in groups

    async def test_a_line_with_no_narrative_is_its_own_answer(self, session):
        case = await _bank_case(session, deposits=[("", "1200.00", None, "")])
        groups = {g.key: g for g in await receipts_service.groups(session, case.id)}
        # Its own pile, and not "Not yet read": nothing will ever read it.
        member = groups["UNDESCRIBED"].members[0]
        assert "no narrative" in member.reason

    async def test_the_money_is_the_statements_and_no_tax_is_invented(self, session):
        case = await _bank_case(session, deposits=[("Customer payment", "2300.00", None, "")])
        groups = await receipts_service.groups(session, case.id)
        assert sum(g.amount for g in groups) == Decimal("2300.00")
        assert all(g.tax == Decimal("0.00") for g in groups)


class TestTheCounterpartiesArriveAsGroups:
    async def test_one_group_per_party_not_one_per_receipt(self, session):
        case = await _bank_case(
            session,
            deposits=[
                ("Payment from ABC Trading", "1000.00", None, ""),
                ("Payment from ABC Trading", "2000.00", None, ""),
            ],
        )
        for line in (await session.execute(select(BankLine))).scalars().all():
            line.counterparty_ref = "ABC Trading"
        await session.flush()
        groups = await counterparty.groups(session, case.id)
        assert len(groups) == 1
        assert groups[0].total == 2
        assert groups[0].amount == Decimal("3000.00")

    async def test_receipts_naming_nobody_are_one_group_not_forty(self, session):
        case = await _bank_case(
            session,
            deposits=[("Credit", "10.00", None, ""), ("Deposit", "20.00", None, "")],
        )
        groups = {g.key: g for g in await counterparty.groups(session, case.id)}
        assert counterparty.UNNAMED in groups
        assert groups[counterparty.UNNAMED].total == 2

    async def test_a_group_key_fits_the_column_a_decision_is_filed_under(self, session):
        from app.investigation.models import ReadingGroupDecision

        width = ReadingGroupDecision.__table__.c.group_key.type.length
        assert len(counterparty.group_key("a" * 400)) <= width

    async def test_two_long_names_sharing_a_prefix_are_two_groups(self):
        shared = "the very long trading and contracting establishment of riyadh"
        assert counterparty.group_key(shared + " north") != counterparty.group_key(shared + " south")

    async def test_a_traced_party_is_not_a_population_to_decide_about(self, session):
        from app.investigation import reading_groups

        case = await _bank_case(
            session,
            deposits=[("Payment from ABC Trading", "1000.00", None, "")],
            sales=["ABC Trading"],
        )
        for line in (await session.execute(select(BankLine))).scalars().all():
            line.counterparty_ref = "ABC Trading"
        await session.flush()
        groups = await counterparty.groups(session, case.id)
        assert [g.kind for g in groups] == [reading_groups.Kind.ORDINARY]
        assert reading_groups.decidable(groups[0].kind) is False


class TestTheRouteServesEveryQuestion:
    async def test_the_three_register_questions_answer(self, client, case_id):
        for number, key in (("15", "PR-BLK"), ("16", "RULE-16"), ("24", "PR-BLK")):
            got = await client.get(f"{API.format(case=case_id)}/readings/{number}/{key}/groups")
            assert got.status_code == 200, f"{number}/{key}: {got.text}"

    async def test_and_so_do_the_two_bank_ones(self, client, case_id):
        """The route that :func:`_asking` refuses, because these have services
        of their own. A group is a group whichever service produced it."""
        for key in ("RULE-22", counterparty.COUNTERPARTY_QUESTION_KEY):
            got = await client.get(f"{API.format(case=case_id)}/readings/22/{key}/groups")
            assert got.status_code == 200, f"{key}: {got.text}"

    async def test_a_question_the_rule_does_not_ask_is_a_404(self, client, case_id):
        got = await client.get(f"{API.format(case=case_id)}/readings/15/RULE-22/groups")
        assert got.status_code == 404

    async def test_an_empty_page_says_why_it_is_empty(self, client, case_id):
        got = await client.get(f"{API.format(case=case_id)}/readings/22/RULE-22/groups")
        body = got.json()
        assert body["available"] is False
        assert body["reason"], "an empty page with no reason is the false pass rule 2 refuses"

    async def test_it_carries_what_the_rule_permits_not_what_a_screen_offers(self, client, case_id):
        got = await client.get(f"{API.format(case=case_id)}/readings/16/RULE-16/groups")
        assert got.json()["decisions"] == [
            GroupDecision.REQUEST_INFORMATION.value,
            GroupDecision.DISREGARD.value,
        ]
        got = await client.get(f"{API.format(case=case_id)}/readings/15/PR-BLK/groups")
        assert GroupDecision.CONFIRM_FINDING.value in got.json()["decisions"]

    async def test_the_groups_route_calls_no_model(self, client, case_id, monkeypatch):
        import app.llm.service as llm_service

        async def refuse(*args, **kwargs):  # pragma: no cover - must not run
            raise AssertionError("the groups route reached a model")

        monkeypatch.setattr(llm_service.LLMService, "complete", refuse, raising=False)
        got = await client.get(f"{API.format(case=case_id)}/readings/15/PR-BLK/groups")
        assert got.status_code == 200


class TestWhatTheRouteRefuses:
    async def test_a_rule_that_raises_an_observation_cannot_confirm_a_finding(self, client, case_id):
        got = await client.post(
            f"{API.format(case=case_id)}/readings/16/RULE-16/groups/ENGAGED/decision",
            json={"decision": "CONFIRM_FINDING"},
        )
        assert got.status_code == 422
        assert "does not offer" in got.json()["detail"]

    async def test_and_so_does_the_counterparty_question(self, client, case_id):
        got = await client.post(
            f"{API.format(case=case_id)}/readings/22/RULE-22-CP/groups/ENGAGED/decision",
            json={"decision": "CONFIRM_FINDING"},
        )
        assert got.status_code == 422

    async def test_a_decision_nobody_named_is_refused(self, client, case_id):
        got = await client.post(
            f"{API.format(case=case_id)}/readings/15/PR-BLK/groups/ENGAGED/decision",
            json={"decision": "IGNORE_IT"},
        )
        assert got.status_code == 422

    async def test_a_group_that_does_not_exist_is_a_404(self, client, case_id):
        got = await client.post(
            f"{API.format(case=case_id)}/readings/15/PR-BLK/groups/A50_HOSPITALITY/decision",
            json={"decision": "CONFIRM_FINDING"},
        )
        assert got.status_code == 404

    async def test_an_exclusion_with_no_reason_is_refused(self, client, case_id):
        got = await client.post(
            f"{API.format(case=case_id)}/readings/15/PR-BLK/rows/{uuid.uuid4()}/override",
            json={"action": "EXCLUDE", "reason": "   "},
        )
        assert got.status_code == 422
        assert "reason" in got.json()["detail"].lower()

    async def test_a_row_this_question_is_not_put_to_is_a_404(self, client, case_id):
        got = await client.post(
            f"{API.format(case=case_id)}/readings/15/PR-BLK/rows/{uuid.uuid4()}/override",
            json={"action": "EXCLUDE", "reason": "settled by contract"},
        )
        assert got.status_code == 404


class TestTheAuditorTakesOneRowOut:
    async def _case_with_two_receipts(self, session):
        case = await _bank_case(
            session,
            deposits=[
                ("Payment from ABC Trading", "1000.00", None, ""),
                ("Payment from ABC Trading", "2000.00", None, ""),
            ],
        )
        for line in (await session.execute(select(BankLine))).scalars().all():
            line.counterparty_ref = "ABC Trading"
        await session.flush()
        return case

    async def test_the_group_still_holds_the_row_and_the_figure_does_not(self, session):
        from app.investigation import group_store
        from app.investigation.enums import OverrideAction, ReadingSource

        case = await self._case_with_two_receipts(session)
        groups = await counterparty.groups(session, case.id)
        taken = groups[0].members[0]
        await group_store.override(
            session,
            case.id,
            counterparty.COUNTERPARTY_QUESTION_KEY,
            source_kind=ReadingSource.BANK_LINE,
            row_id=taken.row_id,
            action=OverrideAction.EXCLUDE,
            reason="settled by a credit note the taxpayer sent",
        )
        groups = await counterparty.groups(session, case.id)
        assert groups[0].total == 2
        assert len(groups[0].selected) == 1
        assert groups[0].amount == Decimal("3000.00") - taken.amount

    async def test_the_reason_travels_with_the_row(self, session):
        from app.investigation import group_store
        from app.investigation.enums import OverrideAction, ReadingSource

        case = await self._case_with_two_receipts(session)
        groups = await counterparty.groups(session, case.id)
        await group_store.override(
            session,
            case.id,
            counterparty.COUNTERPARTY_QUESTION_KEY,
            source_kind=ReadingSource.BANK_LINE,
            row_id=groups[0].members[0].row_id,
            action=OverrideAction.EXCLUDE,
            reason="settled by a credit note the taxpayer sent",
        )
        groups = await counterparty.groups(session, case.id)
        out = groups[0].excluded[0]
        assert out.exclusion_reason == "settled by a credit note the taxpayer sent"


class TestWhatABankGroupCarries:
    async def test_every_row_names_the_statement_line_it_came_from(self, session):
        case = await _bank_case(session, deposits=[("Customer payment", "900.00", None, "")])
        groups = await receipts_service.groups(session, case.id)
        member = groups[0].members[0]
        assert member.reference == "Row 1"
        assert member.occurred_on == date(2025, 3, 1)
        assert member.source_kind == "BANK_LINE"


class TestADecisionTakenOverHttp:
    """The whole path, committed, so the route sees what the fixture built."""

    async def _committed(self, session, **kwargs):
        case = await _bank_case(session, **kwargs)
        await session.commit()
        return case

    async def _engaged(self, client, case):
        got = await client.get(f"{API.format(case=case.id)}/readings/22/RULE-22/groups")
        assert got.status_code == 200, got.text
        return next(g for g in got.json()["groups"] if g["key"] == receipts_service.UNSUPPORTED_TRANSFER)

    async def test_disregarding_needs_no_round_and_comes_back_decided(self, session, client):
        case = await self._committed(
            session, deposits=[("Internal transfer", "50000.00", INTERNAL_TRANSFER, "")]
        )
        group = await self._engaged(client, case)
        got = await client.post(
            f"{API.format(case=case.id)}/readings/22/RULE-22/groups/{group['key']}/decision",
            json={"decision": "DISREGARD", "note": "Statement for the second account obtained."},
        )
        assert got.status_code == 200, got.text
        assert got.json()["group"]["decision"] == "DISREGARD"
        assert got.json()["recommendation_id"] == ""

    async def test_asking_on_a_case_with_no_round_is_a_conflict_not_a_fault(self, session, client):
        """And nothing is recorded. A decision saying "information requested"
        with no request behind it is worse than a refusal."""
        case = await self._committed(
            session, deposits=[("Internal transfer", "50000.00", INTERNAL_TRANSFER, "")]
        )
        group = await self._engaged(client, case)
        got = await client.post(
            f"{API.format(case=case.id)}/readings/22/RULE-22/groups/{group['key']}/decision",
            json={"decision": "REQUEST_INFORMATION"},
        )
        assert got.status_code == 409
        assert "round" in got.json()["detail"].lower()
        again = await self._engaged(client, case)
        assert again["decision"] == ""

    async def test_with_a_round_it_raises_one_request_in_the_central_plan(self, session, client):
        from datetime import UTC, datetime

        from app.investigation.enums import RoundStatus, RoundTrigger
        from app.investigation.models import EvidenceRecommendation, InvestigationRound

        case = await self._committed(
            session, deposits=[("Internal transfer", "50000.00", INTERNAL_TRANSFER, "")]
        )
        when = datetime.now(UTC)
        session.add(
            InvestigationRound(
                case_id=case.id,
                round_number=1,
                trigger=RoundTrigger.INITIAL,
                status=RoundStatus.COMPLETED,
                started_at=when,
                finished_at=when,
            )
        )
        await session.commit()
        group = await self._engaged(client, case)
        got = await client.post(
            f"{API.format(case=case.id)}/readings/22/RULE-22/groups/{group['key']}/decision",
            json={"decision": "REQUEST_INFORMATION", "note": "Whose account is this?"},
        )
        assert got.status_code == 200, got.text
        assert got.json()["recommendation_id"]
        rows = (await session.execute(select(EvidenceRecommendation))).scalars().all()
        assert len(rows) == 1
        # Read from the recommendation, never copied. That is the whole of the
        # synchronisation the brief asks for.
        assert got.json()["group"]["request_status"] == rows[0].status.value

    async def test_a_population_nobody_read_is_not_one_to_decide_about(self, session, client):
        case = await self._committed(session, deposits=[("Customer payment", "900.00", None, "")])
        got = await client.get(f"{API.format(case=case.id)}/readings/22/RULE-22/groups")
        unread = next(g for g in got.json()["groups"] if g["key"] == "UNREAD")
        assert unread["decidable"] is False
        refused = await client.post(
            f"{API.format(case=case.id)}/readings/22/RULE-22/groups/UNREAD/decision",
            json={"decision": "DISREGARD"},
        )
        assert refused.status_code == 422
        assert "read" in refused.json()["detail"]

    async def test_a_row_taken_out_over_http_leaves_the_figure_behind(self, session, client):
        case = await self._committed(
            session,
            deposits=[
                ("Internal transfer", "50000.00", INTERNAL_TRANSFER, ""),
                ("Internal transfer to branch", "20000.00", INTERNAL_TRANSFER, ""),
            ],
        )
        group = await self._engaged(client, case)
        assert group["total"] == 2
        row = group["members"][0]
        got = await client.post(
            f"{API.format(case=case.id)}/readings/22/RULE-22/rows/{row['row_id']}/override",
            json={"action": "EXCLUDE", "reason": "The second statement covers it."},
        )
        assert got.status_code == 200, got.text
        after = next(g for g in got.json()["groups"] if g["key"] == receipts_service.UNSUPPORTED_TRANSFER)
        assert after["total"] == 2
        assert after["selected"] == 1
        assert after["excluded"] == 1
        assert Decimal(after["amount"]) == Decimal("70000.00") - Decimal(row["amount"])

    async def test_and_can_be_put_back(self, session, client):
        case = await self._committed(
            session, deposits=[("Internal transfer", "50000.00", INTERNAL_TRANSFER, "")]
        )
        group = await self._engaged(client, case)
        row = group["members"][0]
        await client.post(
            f"{API.format(case=case.id)}/readings/22/RULE-22/rows/{row['row_id']}/override",
            json={"action": "EXCLUDE", "reason": "Mistake."},
        )
        got = await client.delete(
            f"{API.format(case=case.id)}/readings/22/RULE-22/rows/{row['row_id']}/override"
        )
        assert got.status_code == 200
        assert got.json()["cleared"] is True
        after = next(g for g in got.json()["groups"] if g["key"] == receipts_service.UNSUPPORTED_TRANSFER)
        assert after["excluded"] == 0

    async def test_a_receipt_cannot_be_moved_to_another_payers_group(self, session, client):
        """The group is a party the statement named, not a classification
        somebody chose."""
        case = await self._committed(session, deposits=[("Payment from ABC Trading", "1000.00", None, "")])
        got = await client.get(f"{API.format(case=case.id)}/readings/22/RULE-22-CP/groups")
        row = got.json()["groups"][0]["members"][0]
        refused = await client.post(
            f"{API.format(case=case.id)}/readings/22/RULE-22-CP/rows/{row['row_id']}/override",
            json={"action": "MOVE", "reason": "Wrong payer.", "to_group": "SOMEWHERE"},
        )
        assert refused.status_code == 422
        assert "counterparty" in refused.json()["detail"].lower()


class TestTheProfileAndTheNamesReachTheApi:
    async def test_both_registers_come_back_with_the_note_python_wrote(self, client, case_id):
        got = await client.get(f"{API.format(case=case_id)}/activity-profile")
        assert got.status_code == 200, got.text
        body = got.json()
        assert body["sales"]["side"] == "SALES"
        assert body["purchases"]["side"] == "PURCHASES"
        assert "not a comparison" in body["note"]

    async def test_a_register_that_is_absent_says_so_rather_than_drawing_empty(self, client, case_id):
        got = await client.get(f"{API.format(case=case_id)}/activity-profile")
        assert got.json()["sales"]["available"] is False
        assert got.json()["sales"]["reason"]

    async def test_a_side_nobody_named_is_refused(self, client, case_id):
        got = await client.post(f"{API.format(case=case_id)}/activity-profile/EXPENSES/read")
        assert got.status_code == 422

    async def test_the_counterparties_route_answers_and_calls_no_model(self, client, case_id, monkeypatch):
        import app.llm.service as llm_service

        async def refuse(*args, **kwargs):  # pragma: no cover - must not run
            raise AssertionError("the counterparty check reached a model")

        monkeypatch.setattr(llm_service.LLMService, "complete", refuse, raising=False)
        got = await client.get(f"{API.format(case=case_id)}/counterparties")
        assert got.status_code == 200, got.text
        assert got.json()["ran"] is False
        assert got.json()["reason"]

    async def test_an_auditor_can_establish_a_trading_name(self, client, case_id):
        got = await client.post(
            f"{API.format(case=case_id)}/taxpayer-names", json={"name": "XYZ Contracting"}
        )
        assert got.status_code == 200, got.text
        assert got.json()["added"] is True
        again = await client.post(
            f"{API.format(case=case_id)}/taxpayer-names", json={"name": "XYZ Contracting"}
        )
        assert again.json() == {
            "name": "XYZ Contracting",
            "added": False,
            "already_held": True,
            "not_a_name": False,
        }

    async def test_a_legal_form_on_its_own_is_not_a_name(self, client, case_id):
        """ "شركة" names no party, and a row for one would match every company
        at once - which empties the comparison rather than narrowing it."""
        got = await client.post(f"{API.format(case=case_id)}/taxpayer-names", json={"name": "شركة"})
        assert got.json()["added"] is False
        assert got.json()["not_a_name"] is True
        assert got.json()["already_held"] is False
