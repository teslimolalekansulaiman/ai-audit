"""What a taxpayer appears to sell, and what it appears to buy.

Rule 16's reading says which individual lines an auditor would ask about. What
it never produced is the thing they want first: a picture of the business.
Twelve lines flagged out of four hundred says nothing about whether the four
hundred look like a retailer, a contractor or a holding company.

Two things this file holds, and they are the two ways the profile could lie.

Every figure is Python's. The model places a wording in a group it names and is
never shown an amount; the shares are summed from the rows afterwards. A
percentage a model estimated would be a figure nobody could check, printed
beside ones anybody can.

And what it could not place is a slice with a name. Descriptions nobody could
group, and rows carrying no description at all, are counted and shown - as two
different slices, because one is a limit of the reading and the other a limit of
the file, and only the second is something an auditor can do anything about.
"""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

from app.domain.documents import DocumentKind
from app.investigation import activity_profile
from app.investigation.activity_profile import Side
from app.investigation.enums import DatasetKind, GroupDecision, ParseStatus
from app.investigation.models import ActivityProfileEntry, Dataset, RegisterRow
from app.investigation.readings import rules
from app.models import AuditCase, CaseDocument, Taxpayer


async def register(session, *, lines, kind=DatasetKind.SALES_REGISTER, grouped=None):
    """A register of (description, amount) with optional groupings already read."""
    from app.investigation import receipts

    taxpayer = Taxpayer(
        name="Qassim Electronics Co.",
        tin="3044556677",
        vat_number="304455667700103",
        contact_phone="+966500000000",
        contact_address="Buraydah",
        email="t@example.invalid",
    )
    session.add(taxpayer)
    await session.flush()
    case = AuditCase(
        case_number=f"VAT-2026-{uuid.uuid4().int % 100000:05d}",
        taxpayer_id=taxpayer.id,
        creation_reason="Profile test",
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
        document_kind=(
            DocumentKind.SALES_REGISTER
            if kind is DatasetKind.SALES_REGISTER
            else DocumentKind.PURCHASE_REGISTER
        ),
        filename="r.xlsx",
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
        kind=kind,
        version=1,
        checksum=uuid.uuid4().hex,
        parse_status=ParseStatus.PARSED,
        is_current=True,
    )
    session.add(dataset)
    await session.flush()
    for index, (described, amount) in enumerate(lines, start=1):
        session.add(
            RegisterRow(
                dataset_id=dataset.id,
                row_number=index,
                invoice_number=f"INV-{index}",
                counterparty_name="A Customer",
                description=described,
                amount_excl_vat=Decimal(amount),
                vat_charged=Decimal(amount) * Decimal("0.15"),
                total_incl_vat=Decimal(amount) * Decimal("1.15"),
            )
        )
    side = Side.SALES if kind is DatasetKind.SALES_REGISTER else Side.PURCHASES
    for described, group in (grouped or {}).items():
        session.add(
            ActivityProfileEntry(
                case_id=case.id,
                side=side.value,
                fingerprint=receipts.fingerprint(described),
                wording=described,
                group_label=group,
                reason="read",
            )
        )
    await session.flush()
    return case


class TestEveryFigureIsPythons:
    async def test_the_shares_are_summed_from_the_rows(self, session):
        case = await register(
            session,
            lines=[("Television", "6000.00"), ("Phone case", "2000.00"), ("Repair", "2000.00")],
            grouped={
                "Television": "Electronics",
                "Phone case": "Mobile accessories",
                "Repair": "Repair and services",
            },
        )
        found = await activity_profile.profile(session, case.id, Side.SALES)
        by_label = {s.label: s for s in found.slices}
        assert by_label["Electronics"].share == 60.0
        assert by_label["Mobile accessories"].share == 20.0
        assert by_label["Repair and services"].share == 20.0
        assert found.amount == Decimal("10000.00")

    async def test_no_amount_is_ever_stored_on_a_grouping(self):
        """The grouping and the money cannot drift, because only one exists."""
        columns = {c.name for c in ActivityProfileEntry.__table__.columns}
        assert not columns & {"amount", "share", "value", "tax", "total"}

    async def test_the_model_is_never_shown_an_amount(self):
        from app.ai.prompts import ACTIVITY_PROFILE

        assert "carry no amounts" in ACTIVITY_PROFILE.system_prompt
        assert "asked for none" in ACTIVITY_PROFILE.system_prompt
        # And the lines it is given are the description and nothing else.
        assert "{lines}" in ACTIVITY_PROFILE.user_prompt
        assert "amount" not in ACTIVITY_PROFILE.user_prompt.lower()

    async def test_the_shares_of_everything_come_to_a_hundred(self, session):
        case = await register(
            session,
            lines=[("Television", "5000.00"), ("Unreadable", "3000.00"), ("", "2000.00")],
            grouped={"Television": "Electronics"},
        )
        found = await activity_profile.profile(session, case.id, Side.SALES)
        assert round(sum(s.share for s in found.slices), 1) == 100.0


class TestWhatItCouldNotPlace:
    async def test_a_description_nobody_grouped_is_a_named_slice(self, session):
        case = await register(
            session,
            lines=[("Television", "5000.00"), ("Misc", "5000.00")],
            grouped={"Television": "Electronics"},
        )
        found = await activity_profile.profile(session, case.id, Side.SALES)
        by_label = {s.label: s for s in found.slices}
        assert activity_profile.UNGROUPED in by_label
        assert by_label[activity_profile.UNGROUPED].share == 50.0
        assert by_label[activity_profile.UNGROUPED].placed is False

    async def test_not_yet_grouped_is_not_could_not_be_placed(self, session):
        """The one a screenshot found, and the reason the third name exists.

        A register nobody had grouped drew as 100% "could not be placed", which
        reads as a file nothing could make sense of rather than as work nobody
        has done - and the button beside it offered to "group what is new" over
        a register where nothing was old.
        """
        case = await register(
            session,
            lines=[("Television", "5000.00"), ("Misc", "5000.00")],
            grouped={"Television": ""},
        )
        found = await activity_profile.profile(session, case.id, Side.SALES)
        labels = {s.label for s in found.slices}
        # Read, and the description did not settle it; and never read at all.
        assert activity_profile.UNPLACED in labels
        assert activity_profile.UNGROUPED in labels

    async def test_a_row_with_no_description_is_a_different_slice(self, session):
        """One is a limit of the reading; the other a limit of the file, and
        only the second is something an auditor can do anything about."""
        case = await register(
            session,
            lines=[("Television", "6000.00"), ("Misc", "2000.00"), ("", "2000.00")],
            grouped={"Television": "Electronics"},
        )
        found = await activity_profile.profile(session, case.id, Side.SALES)
        labels = {s.label for s in found.slices}
        assert activity_profile.UNGROUPED in labels
        assert activity_profile.UNDESCRIBED in labels

    async def test_the_two_residues_come_last_however_large(self, session):
        """A screen led by what it could not say reads as a failure rather than
        as a limit stated."""
        case = await register(
            session,
            lines=[("Television", "1000.00"), ("Misc", "9000.00")],
            grouped={"Television": "Electronics"},
        )
        found = await activity_profile.profile(session, case.id, Side.SALES)
        assert found.slices[0].label == "Electronics"
        assert found.slices[-1].placed is False

    async def test_a_register_nobody_has_read_says_so(self, session):
        case = await register(session, lines=[("Television", "1000.00")])
        found = await activity_profile.profile(session, case.id, Side.SALES)
        assert [s.label for s in found.slices] == [activity_profile.UNGROUPED]

    async def test_no_register_says_so_rather_than_showing_nothing(self, session):
        case = await register(session, lines=[("Television", "1000.00")])
        found = await activity_profile.profile(session, case.id, Side.PURCHASES)
        assert not found.available
        assert found.reason


class TestTheTwoProfilesAreNotAComparison:
    async def test_the_note_says_a_mismatch_is_not_a_finding(self, session):
        case = await register(session, lines=[("Television", "1000.00")])
        both = await activity_profile.both(session, case.id)
        note = both["note"]
        assert "not a comparison" in note
        assert "is not a finding" in note
        # The examples the audit team gave, so the reason is on the screen.
        assert "consultancy" in note and "manufacturer" in note

    async def test_the_note_is_pythons_and_not_a_models(self, session):
        """Prose a model wrote about arithmetic it never saw."""
        case = await register(session, lines=[("Television", "1000.00")])
        first = (await activity_profile.both(session, case.id))["note"]
        second = (await activity_profile.both(session, case.id))["note"]
        assert first == second

    async def test_it_is_not_gated_on_the_taxpayer_being_a_retailer(self, session):
        """A hardcoded sector gate would be the assumption CLAUDE.md forbids."""
        case = await register(
            session,
            lines=[("Structural steel fabrication", "1000.00")],
            grouped={"Structural steel fabrication": "Fabrication"},
        )
        found = await activity_profile.profile(session, case.id, Side.SALES)
        assert found.available


class TestRuleSixteenRaisesNoFinding:
    def test_the_question_offers_only_asking_and_dropping(self):
        rule = next(r for r in rules() if r.number == "16")
        [question] = rule.questions
        assert GroupDecision.CONFIRM_FINDING not in question.decisions
        assert set(question.decisions) == {
            GroupDecision.REQUEST_INFORMATION,
            GroupDecision.DISREGARD,
        }

    def test_its_action_is_still_the_schedules_own(self):
        rule = next(r for r in rules() if r.number == "16")
        assert "raise an observation" in rule.action
        assert rule.article == "Article 49"
