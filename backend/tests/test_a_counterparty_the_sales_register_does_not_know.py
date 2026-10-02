"""Receipts from parties the sales register has never heard of.

The check the audit team asked for as "rule 23", which is a number the schedule
already uses - it is the customs import comparison under Article 49. All
twenty-seven of the schedule's numbers are taken, so this is rule 22's second
question instead: same document, same Article 14, and the sequencing falls out
for free because a second question is only put to what the first one left in.

That sequencing is most of what these tests are about. An owner's deposit that
rule 22 has settled must never arrive here as "the owner is not in the sales
register"; a transfer resting on the word "internal" and nothing else must.

And the answer is never a finding. An untraced receipt is a receipt that needs
an explanation, and financing, a refund, a reimbursement and an account nobody
listed are all explanations. The check says what it could not trace.
"""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

from app.ai.criteria import Label
from app.domain.documents import DocumentKind
from app.investigation import counterparty, receipts, taxpayer_names
from app.investigation.counterparty import Customer, trace
from app.investigation.enums import DatasetKind, MatchState, ParseStatus
from app.investigation.models import BankLine, Dataset, ReceiptReading, RegisterRow
from app.investigation.questions import FINANCING, INTERNAL_TRANSFER, OWNER_FUNDING
from app.investigation.readings import rules
from app.models import AuditCase, CaseDocument, Taxpayer


def customers(*names):
    from app.domain import identity

    return {
        identity.normalise(n): Customer(
            name=n, key=identity.normalise(n), invoiced=Decimal("1000.00"), invoices=1
        )
        for n in names
    }


class TestItIsNotRuleTwentyThree:
    def test_the_schedule_already_uses_that_number(self):
        from app.domain import rule_schedule

        row = rule_schedule.row("23")
        assert "imports" in row.document.lower()
        assert row.articles == ("Article 49",)

    def test_it_is_rule_22s_second_question(self):
        rule = next(r for r in rules() if r.number == "22")
        assert [q.key for q in rule.questions] == ["RULE-22", counterparty.COUNTERPARTY_QUESTION_KEY]

    def test_it_cites_the_article_the_schedule_gives_rule_22(self):
        rule = next(r for r in rules() if r.number == "22")
        assert rule.article == "Article 14"

    def test_it_cannot_raise_a_finding(self):
        """An untraced receipt is not undeclared sales."""
        from app.investigation.enums import GroupDecision

        rule = next(r for r in rules() if r.number == "22")
        question = next(q for q in rule.questions if q.key == counterparty.COUNTERPARTY_QUESTION_KEY)
        assert GroupDecision.CONFIRM_FINDING not in question.decisions
        assert GroupDecision.REQUEST_INFORMATION in question.decisions

    def test_its_check_code_is_the_platforms_and_not_the_schedules(self):
        assert counterparty.CHECK_CODE == "BANK-CP-001"


class TestTracingOneCounterparty:
    def test_a_customer_in_the_register_is_matched(self):
        state, customer, basis, _ = trace(
            "ABC Trading", "Incoming transfer - ABC Trading", customers("ABC Trading Co."), {}
        )
        assert state is MatchState.MATCHED
        assert customer == "ABC Trading Co."
        assert "is a customer in the sales register" in basis

    def test_a_quoted_invoice_number_matches_even_where_the_name_does_not(self):
        """The strongest evidence there is: it names the supply, not the party."""
        state, customer, basis, _ = trace(
            "Al Rajhi Bank",
            "TRANSFER REF INV-4412 SETTLEMENT",
            customers("ABC Trading Co."),
            {"inv-4412": "ABC Trading Co."},
        )
        assert state is MatchState.MATCHED
        assert customer == "ABC Trading Co."
        assert "INV-4412".casefold() in basis.casefold()

    def test_a_close_name_is_partial_and_never_matched(self):
        state, customer, basis, _ = trace(
            "Mohammad Trading Establishment", "", customers("Mohammed Trading Est."), {}
        )
        assert state is MatchState.PARTIAL
        assert customer == "Mohammed Trading Est."
        assert "not established" in basis

    def test_a_party_nobody_knows_is_unmatched(self):
        state, customer, basis, _ = trace(
            "DEF LLC", "Incoming transfer - DEF LLC", customers("ABC Trading Co."), {}
        )
        assert state is MatchState.UNMATCHED
        assert customer == ""
        # The wording the audit team asked for, and nothing stronger.
        assert "no corresponding customer or identifiable transaction was found" in basis

    def test_a_narrative_naming_nobody_is_not_unmatched(self):
        """Nothing was looked for, so nothing was not found. Reporting it beside
        the receipts that were looked for would inflate what has to be explained."""
        state, _, basis, key = trace("", "DEPOSIT", customers("ABC Trading Co."), {})
        assert state is MatchState.NOT_READ
        assert key == ""
        assert "nothing to look for" in basis

    def test_arabic_and_english_names_are_not_transliterated_into_a_match(self):
        state, _, _, _ = trace("شركة إكس واي زد للتجارة", "", customers("XYZ Trading Co."), {})
        assert state is MatchState.UNMATCHED


class TestWhatItIsPutTo:
    """The dependency on rule 22, which is the reason it is a second question."""

    async def _case(self, session, *, deposits):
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
            creation_reason="Counterparty test",
            tax_period_from=date(2025, 1, 1),
            tax_period_to=date(2025, 12, 31),
            audit_manager="B. Manager",
            audit_supervisor="C. Supervisor",
            audit_officer="A. Officer",
        )
        session.add(case)
        await session.flush()
        document = CaseDocument(
            case_id=case.id,
            document_kind=DocumentKind.BANK_STATEMENT,
            filename="s.xlsx",
            content_type="application/vnd.ms-excel",
            size_bytes=1,
            sha256=uuid.uuid4().hex,
            data=b"x",
        )
        session.add(document)
        await session.flush()
        dataset = Dataset(
            case_id=case.id,
            document_id=document.id,
            kind=DatasetKind.BANK_STATEMENT,
            version=1,
            checksum=uuid.uuid4().hex,
            parse_status=ParseStatus.PARSED,
            is_current=True,
        )
        session.add(dataset)
        await session.flush()
        for index, (described, amount, under, party) in enumerate(deposits, start=1):
            session.add(
                BankLine(
                    dataset_id=dataset.id,
                    row_number=index,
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
        await taxpayer_names.adopt_from_registration(session, taxpayer.id)
        await session.flush()
        return case

    async def test_an_owners_deposit_never_reaches_it(self, session):
        """ "Owner not found in the sales register" is not a question worth asking."""
        case = await self._case(
            session,
            deposits=[("Capital introduced by owner", "500000.00", OWNER_FUNDING, "Mr Owner")],
        )
        found = await counterparty.view(session, case.id)
        assert found.population.credits == 1
        assert found.population.considered == 0
        assert found.traced == []
        assert "taken out by settled readings" in found.population.reason

    async def test_a_transfer_nobody_established_does_reach_it(self, session):
        """The receipt that most needs explaining is the one the word explained away."""
        case = await self._case(
            session,
            deposits=[("TRANSFER TO ABC TRADING CO", "42500.00", INTERNAL_TRANSFER, "ABC Trading Co.")],
        )
        found = await counterparty.view(session, case.id)
        assert found.population.considered == 1
        assert [t.state for t in found.traced] == [MatchState.UNMATCHED]

    async def test_a_transfer_the_taxpayer_established_does_not(self, session):
        case = await self._case(
            session,
            deposits=[
                ("TRANSFER TO XYZ TRADING COMPANY", "42500.00", INTERNAL_TRANSFER, "XYZ Trading Company")
            ],
        )
        found = await counterparty.view(session, case.id)
        assert found.population.considered == 0

    async def test_an_unconfirmed_reading_settles_nothing(self, session):
        """Consistent with every other confirm gate on this platform."""
        case = await self._case(session, deposits=[("Loan drawdown", "100000.00", None, "")])
        found = await counterparty.view(session, case.id)
        assert found.population.considered == 1

    async def test_the_population_says_what_it_left_out(self, session):
        case = await self._case(
            session,
            deposits=[
                ("Capital introduced", "500000.00", OWNER_FUNDING, ""),
                ("Facility drawdown", "250000.00", FINANCING, ""),
                ("Incoming transfer - DEF LLC", "118000.00", None, ""),
            ],
        )
        found = await counterparty.view(session, case.id)
        assert found.population.credits == 3
        assert found.population.considered == 1
        assert found.population.excluded == 2
        assert set(found.population.excluded_under) == {OWNER_FUNDING, FINANCING}
        assert "1 of 3 credit(s)" in found.population.reason

    async def test_no_statement_means_it_did_not_run(self, session, case_id):
        found = await counterparty.view(session, uuid.UUID(str(case_id)))
        assert not found.ran
        assert "No bank statement" in found.reason


class TestGroupedByCounterparty:
    async def test_three_receipts_from_one_party_are_one_row(self, session):
        """Fifty separate cards is what this exists to stop."""
        case = await TestWhatItIsPutTo()._case(
            session,
            deposits=[
                ("Incoming transfer - DEF LLC", "40000.00", None, ""),
                ("Incoming transfer - DEF LLC", "38000.00", None, ""),
                ("Incoming transfer - DEF LLC", "40000.00", None, ""),
            ],
        )
        # The bank's own counterparty column is preferred where the file has one.
        from sqlalchemy import select

        for line in (await session.execute(select(BankLine))).scalars().all():
            line.counterparty_ref = "DEF LLC"
        await session.flush()

        found = await counterparty.view(session, case.id)
        assert len(found.traced) == 1
        assert found.traced[0].count == 3
        assert found.traced[0].received == Decimal("118000.00")
        assert found.traced[0].state is MatchState.UNMATCHED

    async def test_amounts_are_shown_side_by_side_and_never_netted(self, session):
        """One receipt settles several invoices; one invoice is paid in
        instalments. A figure labelled "difference" invites the conclusion this
        check refuses to draw."""
        case = await TestWhatItIsPutTo()._case(
            session, deposits=[("Incoming transfer - ABC Trading", "42500.00", None, "")]
        )
        document = CaseDocument(
            case_id=case.id,
            document_kind=DocumentKind.SALES_REGISTER,
            filename="s.xlsx",
            content_type="application/vnd.ms-excel",
            size_bytes=1,
            sha256=uuid.uuid4().hex,
            data=b"x",
        )
        session.add(document)
        await session.flush()
        dataset = Dataset(
            case_id=case.id,
            document_id=document.id,
            kind=DatasetKind.SALES_REGISTER,
            version=1,
            checksum=uuid.uuid4().hex,
            parse_status=ParseStatus.PARSED,
            is_current=True,
        )
        session.add(dataset)
        await session.flush()
        session.add(
            RegisterRow(
                dataset_id=dataset.id,
                row_number=1,
                invoice_number="INV-1",
                counterparty_name="ABC Trading Co.",
                description="Goods",
                amount_excl_vat=Decimal("36434.78"),
                vat_charged=Decimal("5465.22"),
                total_incl_vat=Decimal("41900.00"),
            )
        )
        from sqlalchemy import select

        for line in (await session.execute(select(BankLine))).scalars().all():
            line.counterparty_ref = "ABC Trading"
        await session.flush()

        found = await counterparty.view(session, case.id)
        [row] = found.traced
        assert row.state is MatchState.MATCHED
        assert row.received == Decimal("42500.00")
        assert row.invoiced == Decimal("41900.00")
        # No variance anywhere on the row.
        assert not hasattr(row, "difference")

    async def test_every_receipt_naming_nobody_is_one_row_as_well(self, session):
        """The half of this that was missing, and it was the half that showed.

        A statement whose narratives carry no party is one limitation of one
        file. The group layer always collapsed them - UNNAMED says why - and
        the view the screen reads bucketed them per row, so a statement with
        seventy-eight unnamed credits drew one group and seventy-eight
        identical cards all saying "the narrative names no counterparty". That
        is the screen CLAUDE.md rule 4 exists to prevent, and it buried the
        counterparties the check is actually about."""
        case = await TestWhatItIsPutTo()._case(
            session,
            deposits=[
                ("DEPOSIT", "1790000.00", None, ""),
                ("CREDIT", "1409200.00", None, ""),
                ("TRANSFER IN", "1200000.00", None, ""),
            ],
        )

        found = await counterparty.view(session, case.id)

        assert len(found.traced) == 1
        assert found.traced[0].state is MatchState.NOT_READ
        assert found.traced[0].count == 3
        assert found.traced[0].received == Decimal("4399200.00")

    async def test_the_view_and_the_groups_agree_about_the_same_receipts(self, session):
        """Two renderings of one question, and they were disagreeing. Whatever
        the right number of headings is, it cannot be one on one screen and
        three on another about the same three rows."""
        case = await TestWhatItIsPutTo()._case(
            session,
            deposits=[
                ("DEPOSIT", "800000.00", None, ""),
                ("CREDIT", "635000.00", None, ""),
                ("TRANSFER IN", "500000.00", None, ""),
            ],
        )

        found = await counterparty.view(session, case.id)
        grouped = await counterparty.groups(session, case.id)

        assert len(found.traced) == len(grouped) == 1
        assert found.traced[0].count == len(grouped[0].members) == 3
        assert found.traced[0].received == grouped[0].amount

    async def test_the_row_is_named_after_none_of_them(self, session):
        """A narrative carrying a legal form and nothing else normalises away to
        nothing, which is what puts it here. Taking the heading from whichever
        of them came first would label every unnamed receipt after one of
        them, and the one it picked would look like the answer."""
        case = await TestWhatItIsPutTo()._case(
            session,
            deposits=[("Transfer", "99000.00", None, ""), ("Deposit", "290000.00", None, "")],
        )
        from sqlalchemy import select

        lines = (await session.execute(select(BankLine).order_by(BankLine.row_number))).scalars().all()
        lines[0].counterparty_ref = "شركة"
        await session.flush()

        found = await counterparty.view(session, case.id)

        assert len(found.traced) == 1
        assert found.traced[0].name == ""
        assert found.traced[0].key == ""

    async def test_a_named_counterparty_is_still_its_own_row(self, session):
        """Collapsing the unnamed must not collapse anything else: the three
        parties the check is about are the point of it."""
        case = await TestWhatItIsPutTo()._case(
            session,
            deposits=[
                ("Incoming transfer - DEF LLC", "40000.00", None, ""),
                ("Incoming transfer - GHI Co", "30000.00", None, ""),
                ("DEPOSIT", "1000.00", None, ""),
            ],
        )
        from sqlalchemy import select

        lines = (await session.execute(select(BankLine).order_by(BankLine.row_number))).scalars().all()
        lines[0].counterparty_ref = "DEF LLC"
        lines[1].counterparty_ref = "GHI Co"
        await session.flush()

        found = await counterparty.view(session, case.id)

        assert len(found.traced) == 3
        assert sorted(row.count for row in found.traced) == [1, 1, 1]
        assert sum(1 for row in found.traced if row.state is MatchState.NOT_READ) == 1

    async def test_the_unnamed_row_is_never_traced_to_a_blank_customer(self, session):
        """The lookup is done on the name and never on the bucket. A register
        carrying a customer with no name at all normalises to the same empty
        form these receipts do, and matching the two would report a party
        neither document names."""
        case = await TestWhatItIsPutTo()._case(session, deposits=[("DEPOSIT", "1000.00", None, "")])
        document = CaseDocument(
            case_id=case.id,
            document_kind=DocumentKind.SALES_REGISTER,
            filename="s.xlsx",
            content_type="application/vnd.ms-excel",
            size_bytes=1,
            sha256=uuid.uuid4().hex,
            data=b"x",
        )
        session.add(document)
        await session.flush()
        dataset = Dataset(
            case_id=case.id,
            document_id=document.id,
            kind=DatasetKind.SALES_REGISTER,
            version=1,
            checksum=uuid.uuid4().hex,
            parse_status=ParseStatus.PARSED,
            is_current=True,
        )
        session.add(dataset)
        await session.flush()
        session.add(
            RegisterRow(
                dataset_id=dataset.id,
                row_number=1,
                invoice_number="INV-1",
                counterparty_name="",
                description="Goods",
                amount_excl_vat=Decimal("900.00"),
                vat_charged=Decimal("135.00"),
            )
        )
        await session.flush()

        found = await counterparty.view(session, case.id)

        [row] = found.traced
        assert row.state is MatchState.NOT_READ
        assert row.customer == ""
        assert row.invoiced == Decimal("0.00")
        assert row.invoices == 0

    async def test_collapsing_them_does_not_change_what_waits_on_the_auditor(self, session):
        """A receipt naming nobody was never a decision somebody owed, and one
        row of them is not one either."""
        case = await TestWhatItIsPutTo()._case(
            session,
            deposits=[
                ("DEPOSIT", "1000.00", None, ""),
                ("CREDIT", "2000.00", None, ""),
                ("TRANSFER IN", "3000.00", None, ""),
            ],
        )

        assert await counterparty.pending(session, case.id) == 0

    async def test_only_the_untraced_wait_on_the_auditor(self, session):
        case = await TestWhatItIsPutTo()._case(
            session,
            deposits=[
                ("Incoming transfer - DEF LLC", "40000.00", None, ""),
                ("DEPOSIT", "1000.00", None, ""),
            ],
        )
        from sqlalchemy import select

        lines = (await session.execute(select(BankLine).order_by(BankLine.row_number))).scalars().all()
        lines[0].counterparty_ref = "DEF LLC"
        await session.flush()

        # One unmatched counterparty; the receipt naming nobody is a limitation
        # of the statement rather than a decision somebody owes.
        assert await counterparty.pending(session, case.id) == 1
