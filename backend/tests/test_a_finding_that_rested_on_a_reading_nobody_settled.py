"""A finding on an unsettled basis stands, says so, and asks rather than confirms.

The round may now be told to proceed on readings an auditor has not agreed. That
is the right default to have made available - the alternative was every check
that depends on a reading declining, so a case where nobody had worked through
sixty-seven Arabic purchase descriptions produced no findings at all - and it
leaves one thing that has to be got right.

``VAT-MATH-011`` computes blocked input VAT. It is in the one rule family that
reaches CRITICAL, and CRITICAL is the grade that refuses sign-off. On a round
run this way the arithmetic is still arithmetic and the population it ran over
was chosen by a model's reading of what each description meant. A Critical
claiming a million riyals on that basis is a claim about a population somebody
agreed, and nobody did.

So four things hold, and this file is them.

**The engine records it as it reads it, per check.** Not declared by a rule and
not inferred from the round: a rule asks for a wording or an account role, and
if what comes back is something nobody settled, that is noted against the check
that asked. The register's VAT arithmetic reads no descriptions and is not
tagged - a caveat on a finding that does not need one is how a real finding
comes to be discounted, which is working rule 2b's failure mode pointing the
other way.

**The grade is held down, not removed.** Something was found; the certainty it
was found at is *indicated* rather than *established*, because what selected the
population was a reading. Not a confidence rating and it could not be one
(working rule 3) - it is the engine saying which of two things it did.

**The recommended action is to ask.** No document on the taxonomy says what a
description meant; an invoice for the same line describes it again in the same
vocabulary. Either the auditor settles the reading, or the taxpayer accounts for
what the line was for. Confirming it is the one thing not available.

**And the ask joins the letter that already exists.** No new path: the drafted
question says the records do not establish what these were for and asks them to
say, in a taxpayer's language rather than the platform's, and it waits in the
case's one pending request like every other ask.
"""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

import pytest

from app.ai.criteria import Label
from app.domain.accounts import AccountRole
from app.domain.documents import DocumentKind
from app.investigation import readings as readings_service
from app.investigation import receipts
from app.investigation.ask_drafting import Material, compose
from app.investigation.enums import (
    DatasetKind,
    ParseStatus,
    RoleSource,
    RoundTrigger,
    RuleStatus,
    Severity,
)
from app.investigation.grading import Certainty, grade
from app.investigation.models import (
    CaseAccountRole,
    Dataset,
    LedgerAccount,
    ReceiptReading,
    RegisterRow,
)
from app.investigation.orchestrator import (
    CONFIRMED_ONLY,
    PROPOSALS_INCLUDED,
    build_rule_context,
    ran_on_proposals,
    run_round,
)
from app.investigation.questions import DEDUCTIBILITY_QUESTION_KEY
from app.investigation.schemas import AskKind
from app.models import AuditCase, CaseDocument, Taxpayer
from app.rules import recon_runner
from app.rules.engine import run as run_spec
from app.rules.registry import LedgerAccountView, LedgerView, execute, get_rule
from app.rules.unsettled import Took, Trusted, Unsettled, says

pytestmark = pytest.mark.anyio

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
_NEXT = [0]

#: One wording nobody has settled, and one the auditor has. Arabic because the
#: gap this whole arrangement exists for showed up on a real register whose
#: descriptions were Arabic, and a test written in English would pass against
#: the closed word list that could not read them.
GIFTS = "هدايا للعملاء"
PARTY = "حفل الموظفين"


async def _case(session, *, officer: str = "A. Officer") -> AuditCase:
    _NEXT[0] += 1
    serial = _NEXT[0]
    taxpayer = Taxpayer(
        name=f"Taxpayer {serial}",
        tin=f"30077{serial:05d}",
        vat_number=f"30077{serial:05d}00003",
        contact_phone="+966500000004",
        contact_address="Riyadh",
        email=f"r{serial}@example.test",
    )
    session.add(taxpayer)
    await session.flush()
    case = AuditCase(
        case_number=f"VAT-2028-{serial:05d}",
        taxpayer_id=taxpayer.id,
        creation_reason="Unsettled basis test",
        tax_period_from=date(2025, 1, 1),
        tax_period_to=date(2025, 3, 31),
        audit_manager="B. Manager",
        audit_supervisor="C. Supervisor",
        audit_officer=officer,
    )
    session.add(case)
    await session.flush()
    return case


async def _dataset(session, case: AuditCase, kind: DatasetKind, rows: int = 1) -> Dataset:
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
        row_count=rows,
    )
    session.add(dataset)
    await session.flush()
    return dataset


async def _purchases(session, case: AuditCase, *, confirmed: bool) -> Dataset:
    """Two described lines, each read by a model, settled or not.

    Both claim recoverable input VAT, so ``VAT-MATH-011`` has something to find
    and ``PR-BLK-001`` has something to report. Two wordings rather than one
    because the record is per distinct wording: a register of four hundred lines
    describing eleven things rested on eleven readings, not four hundred.
    """
    dataset = await _dataset(session, case, DatasetKind.PURCHASE_REGISTER, rows=2)
    for number, (wording, invoice) in enumerate(((GIFTS, "INV-1"), (PARTY, "INV-2")), start=1):
        session.add(
            RegisterRow(
                dataset_id=dataset.id,
                row_number=number,
                invoice_number=invoice,
                invoice_date=date(2025, 2, number),
                counterparty_name="Supplier",
                description=wording,
                amount_excl_vat=Decimal("10000.00"),
                vat_charged=Decimal("1500.00"),
                vat_rate=Decimal("15.00"),
            )
        )
        session.add(
            ReceiptReading(
                taxpayer_id=case.taxpayer_id,
                question=DEDUCTIBILITY_QUESTION_KEY,
                fingerprint=receipts.fingerprint(wording),
                wording=wording,
                label=Label.ENGAGES.value,
                reason="Entertainment of a kind Article 50 blocks.",
                confirmed=confirmed,
            )
        )
    await session.flush()
    return dataset


async def _trial_balance(session, case: AuditCase, *, confirmed: bool) -> Dataset:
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
    return dataset


# -------------------------------------------------------------- the recorder
class TestTheRecorder:
    """A count and a question's key, with no sentence built in the rules layer."""

    def test_the_same_wording_read_twice_is_one_thing_it_rested_on(self):
        """Per distinct wording, not per row. A rule reads the same description
        once for every row carrying it, and a register of four hundred lines
        describing eleven things rested on eleven readings."""
        held = Unsettled()
        for _ in range(400):
            held.took_wording(DEDUCTIBILITY_QUESTION_KEY, "f1")
        held.took_wording(DEDUCTIBILITY_QUESTION_KEY, "f2")

        (took,) = held.trusted()

        assert took.count == 2

    def test_nothing_read_is_nothing_recorded(self):
        assert Unsettled().trusted() == ()
        assert not Unsettled().anything

    def test_clearing_forgets_it_so_the_next_check_gets_its_own_record(self):
        held = Unsettled()
        held.took_wording(DEDUCTIBILITY_QUESTION_KEY, "f1")
        held.took_role("4000 Sales revenue")
        held.clear()

        assert held.trusted() == ()

    def test_the_wordings_are_read_before_the_chart(self):
        held = Unsettled()
        held.took_role("4000 Sales revenue")
        held.took_wording(DEDUCTIBILITY_QUESTION_KEY, "f1")

        assert [took.took for took in held.trusted()] == [Took.WORDING, Took.ROLE]

    def test_a_stored_row_this_version_cannot_read_is_passed_over(self):
        """These come back out of a round stored by whatever version ran it. A
        shape this one does not recognise is a row to skip, not a reason to fail
        the page that was asking what the round found."""
        assert Trusted.from_json({"took": "SOMETHING_ELSE"}) is None
        assert Trusted.from_json("not a row") is None
        assert Trusted.from_json({"took": "ROLE", "count": "many"}).count == 0

    def test_a_record_survives_the_trip_through_storage(self):
        took = Trusted(took=Took.WORDING, question=DEDUCTIBILITY_QUESTION_KEY, count=14)

        assert Trusted.from_json(took.to_json()) == took


class TestWhatItSays:
    """The sentence is composed where the question's own words live."""

    def test_the_question_is_named_in_the_words_the_schedule_uses(self):
        said = readings_service.what_was_trusted(
            [Trusted(took=Took.WORDING, question=DEDUCTIBILITY_QUESTION_KEY, count=14)]
        )

        assert len(said) == 1
        assert "14 wording(s)" in said[0]
        assert "input tax is restricted" in said[0]

    def test_a_question_nothing_knows_about_is_described_without_being_named(self):
        """Thinner, and still true. A key the schedule no longer holds is not a
        reason to render nothing."""
        (said,) = readings_service.what_was_trusted([Trusted(took=Took.WORDING, question="GONE", count=5)])

        assert "5 wording(s)" in said
        assert "nobody has settled those" in said

    def test_the_chart_is_not_filed_under_a_question_of_the_schedule(self):
        (said,) = readings_service.what_was_trusted([Trusted(took=Took.ROLE, count=3)])

        assert "3 trial balance account(s)" in said

    def test_a_question_asked_in_sentence_case_is_set_inside_the_sentence(self):
        """Lower-cased on the first letter only. A blanket lowering would turn
        an article number or "VAT" in a later question into something that reads
        as though the platform did not know what either was."""
        took = Trusted(took=Took.WORDING, question="X", count=1)

        assert "of whether VAT was charged" in says(took, "Whether VAT was charged")
        assert "of whether it engages" in says(took, "Whether it engages.")

    def test_stored_rows_render_the_same_as_live_ones(self):
        took = Trusted(took=Took.WORDING, question=DEDUCTIBILITY_QUESTION_KEY, count=2)

        assert readings_service.what_was_trusted([took]) == readings_service.what_was_trusted(
            [took.to_json()]
        )


# ------------------------------------------------------- the views that hand out
class TestWhatTheViewsRecord:
    async def test_a_rule_asking_for_an_unconfirmed_reading_records_it(self, session):
        case = await _case(session)
        await _purchases(session, case, confirmed=False)
        ctx = await build_rule_context(session, case.id, on_proposals=True)

        ctx.reading(DEDUCTIBILITY_QUESTION_KEY, GIFTS)

        (took,) = ctx.unsettled.trusted()
        assert took.took is Took.WORDING
        assert took.question == DEDUCTIBILITY_QUESTION_KEY

    async def test_a_rule_asking_for_a_confirmed_reading_records_nothing(self, session):
        """The ordinary case, and it has to stay silent. A finding on a reading
        an auditor agreed is a finding on a settled basis."""
        case = await _case(session)
        await _purchases(session, case, confirmed=True)
        ctx = await build_rule_context(session, case.id, on_proposals=True)

        ctx.reading(DEDUCTIBILITY_QUESTION_KEY, GIFTS)

        assert not ctx.unsettled.anything

    async def test_an_account_handed_out_on_a_proposal_is_recorded(self, session):
        case = await _case(session)
        await _trial_balance(session, case, confirmed=False)
        ctx = await build_rule_context(session, case.id, on_proposals=True)

        found = ctx.ledger().by_role(AccountRole.REVENUE_TRADING)

        assert [a.gl_account_code for a in found] == ["4000"]
        assert ctx.unsettled.trusted() == (Trusted(took=Took.ROLE, count=1),)

    async def test_an_account_the_auditor_settled_is_not_recorded(self, session):
        case = await _case(session)
        await _trial_balance(session, case, confirmed=True)
        ctx = await build_rule_context(session, case.id, on_proposals=True)

        ctx.ledger().by_role(AccountRole.REVENUE_TRADING)

        assert not ctx.unsettled.anything

    async def test_the_recorder_reaches_the_ledger_whichever_way_the_context_was_built(self, session):
        """Wired in the context's own ``__post_init__``, because three places
        build one and a guarantee honoured in two of three is not a guarantee."""
        case = await _case(session)
        await _trial_balance(session, case, confirmed=False)
        ctx = await build_rule_context(session, case.id, on_proposals=True)

        assert ctx.ledger().unsettled is ctx.unsettled

    def test_a_view_nobody_gave_a_recorder_records_nothing_rather_than_failing(self):
        """A view built for a test and read directly is not a context."""
        view = LedgerView(
            dataset_id=None,
            accounts=[
                LedgerAccountView(
                    row_id=None,
                    row_number=1,
                    gl_account_code="4000",
                    account_name="Sales revenue",
                    account_type="REVENUE",
                    opening_debit=None,
                    opening_credit=None,
                    period_debit=None,
                    period_credit=Decimal("1.00"),
                    closing_debit=None,
                    closing_credit=None,
                    role=AccountRole.REVENUE_TRADING,
                    settled=False,
                )
            ],
        )

        assert len(view.by_role(AccountRole.REVENUE_TRADING)) == 1


# ------------------------------------------------- per check, not per round
class TestItIsAttributedToTheCheckThatAsked:
    async def test_the_spec_rule_that_reads_the_descriptions_says_what_it_rested_on(self, session):
        case = await _case(session)
        await _purchases(session, case, confirmed=False)
        ctx = await build_rule_context(session, case.id, on_proposals=True)

        found = {o.rule_id: o for o in run_spec(ctx).outcomes}
        blocked = found["VAT-MATH-011"]

        assert blocked.status is RuleStatus.EXCEPTION
        assert blocked.rested_on
        assert blocked.rested_on[0].question == DEDUCTIBILITY_QUESTION_KEY

    async def test_the_arithmetic_rules_beside_it_are_not_tagged(self, session):
        """The whole reason the record is taken per check. Sixty-two of the
        rulebook's sixty-three read no reading at all, and a caveat on a finding
        that does not need one is how a real finding gets discounted."""
        case = await _case(session)
        await _purchases(session, case, confirmed=False)
        ctx = await build_rule_context(session, case.id, on_proposals=True)

        found = {o.rule_id: o for o in run_spec(ctx).outcomes}

        assert found["VAT-MATH-011"].rested_on
        assert [code for code, o in found.items() if o.rested_on] == ["VAT-MATH-011"]

    async def test_the_registry_rule_on_the_same_question_says_the_same(self, session):
        """The Medium half of the pair. Both halves read one reading, so one
        tagged and the other not would have the two disagreeing about a line."""
        case = await _case(session)
        await _purchases(session, case, confirmed=False)
        ctx = await build_rule_context(session, case.id, on_proposals=True)
        rule = get_rule("PR-BLK-001")

        found = {item.rule.spec.code: item.outcome for item in execute(ctx, [rule])}

        assert found["PR-BLK-001"].rested_on
        assert found["PR-BLK-001"].rested_on[0].count == 2

    async def test_a_round_on_confirmed_readings_tags_nothing(self, session):
        case = await _case(session)
        await _purchases(session, case, confirmed=True)
        ctx = await build_rule_context(session, case.id)

        found = {o.rule_id: o for o in run_spec(ctx).outcomes}

        assert found["VAT-MATH-011"].status is RuleStatus.EXCEPTION
        assert not found["VAT-MATH-011"].rested_on

    async def test_a_comparison_over_the_books_says_it_read_the_chart(self, session):
        case = await _case(session)
        await _trial_balance(session, case, confirmed=False)
        await _dataset(session, case, DatasetKind.VAT_RETURN)
        ctx = await build_rule_context(session, case.id, on_proposals=True)

        rested = [r for r in recon_runner.run(ctx) if r.rested_on]

        assert rested
        assert all(took.took is Took.ROLE for r in rested for took in r.rested_on)

    async def test_a_comparison_that_reads_no_chart_carries_nothing(self, session):
        case = await _case(session)
        await _trial_balance(session, case, confirmed=False)
        await _dataset(session, case, DatasetKind.VAT_RETURN)
        await _purchases(session, case, confirmed=True)
        ctx = await build_rule_context(session, case.id, on_proposals=True)

        results = {r.kind: r for r in recon_runner.run(ctx)}
        reads_the_chart = {kind for kind, r in results.items() if r.rested_on}

        # Not all of them, which is the point: a per-comparison record that
        # tagged every row would be a caveat on figures nothing qualified.
        assert reads_the_chart
        assert reads_the_chart != set(results)


# -------------------------------------------------------------- the grade
class TestTheGradeIsHeldDownNotRemoved:
    def test_an_established_finding_on_an_unsettled_basis_cannot_refuse_sign_off(self):
        """The reason this exists. CRITICAL is the grade that blocks sign-off and
        it has to mean a figure was proved wrong on a population somebody
        agreed."""
        settled = grade(
            tax_at_risk=Decimal("60000"),
            net_vat=Decimal("100000"),
            certainty=Certainty.ESTABLISHED,
            coverage=Decimal("100"),
        )
        rested = grade(
            tax_at_risk=Decimal("60000"),
            net_vat=Decimal("100000"),
            certainty=Certainty.ESTABLISHED,
            coverage=Decimal("100"),
            rested_on=("14 wording(s) were taken as a model read them.",),
        )

        assert settled.severity is Severity.CRITICAL
        assert settled.blocks_sign_off
        assert rested.severity is Severity.HIGH
        assert not rested.blocks_sign_off
        assert rested.held_back

    def test_it_is_still_graded_because_something_was_found(self):
        """Not the limitation treatment. A property of the file makes a finding
        meaningless about the taxpayer; this one is about them and the basis
        under it is a reading."""
        rested = grade(
            tax_at_risk=Decimal("60000"),
            net_vat=Decimal("100000"),
            certainty=Certainty.ESTABLISHED,
            rested_on=("something",),
        )

        assert rested.graded
        assert not rested.ungraded_because

    def test_the_certainty_is_the_vocabulary_this_module_already_had(self):
        rested = grade(
            tax_at_risk=None,
            net_vat=None,
            certainty=Certainty.ESTABLISHED,
            rested_on=("something",),
        )

        assert rested.certainty is Certainty.INDICATED

    def test_a_check_that_was_never_established_is_not_lowered_further(self):
        rested = grade(
            tax_at_risk=Decimal("60000"),
            net_vat=Decimal("100000"),
            certainty=Certainty.RAISED,
            rested_on=("something",),
        )

        assert rested.certainty is Certainty.RAISED
        assert not rested.held_back
        assert rested.rested_on

    def test_the_basis_is_one_of_the_stated_reasons_for_the_grade(self):
        """Derived and arguable, never a score. An auditor can disagree with
        "the population was chosen by a reading"; they cannot disagree with a
        number."""
        rested = grade(
            tax_at_risk=Decimal("60000"),
            net_vat=Decimal("100000"),
            certainty=Certainty.ESTABLISHED,
            coverage=Decimal("100"),
            rested_on=("something",),
        )

        said = " ".join(rested.because)
        assert "reading nobody has settled" in said
        assert "held at indicated" in said

    def test_a_limit_of_the_file_still_wins_over_it(self):
        """Working rule 2b first. A finding the file cannot answer has no
        severity to hold down."""
        both = grade(
            tax_at_risk=Decimal("60000"),
            net_vat=Decimal("100000"),
            certainty=Certainty.ESTABLISHED,
            limitation="Every supplier identifier on this register was replaced.",
            rested_on=("something",),
        )

        assert not both.graded
        assert both.rested_on


# ----------------------------------------------------------- the basis read back
class TestTheRoundRemembersWhatItRanOn:
    async def test_a_round_told_to_proceed_records_that_it_did(self, session):
        case = await _case(session)
        await _purchases(session, case, confirmed=False)

        round_ = await run_round(session, case.id, trigger=RoundTrigger.INITIAL, on_proposals=True)

        assert round_.policy["basis"] == PROPOSALS_INCLUDED
        assert await ran_on_proposals(session, case.id)

    async def test_an_ordinary_round_records_the_ordinary_basis(self, session):
        case = await _case(session)
        await _purchases(session, case, confirmed=False)

        round_ = await run_round(session, case.id, trigger=RoundTrigger.INITIAL)

        assert round_.policy["basis"] == CONFIRMED_ONLY
        assert not await ran_on_proposals(session, case.id)

    async def test_a_case_with_no_round_is_the_ordinary_basis(self, session):
        """False is the safe answer: a check that sees only what an auditor
        agreed declines rather than concluding, and declining is visible."""
        case = await _case(session)

        assert not await ran_on_proposals(session, case.id)

    async def test_the_round_stores_what_each_check_rested_on(self, session):
        case = await _case(session)
        await _purchases(session, case, confirmed=False)

        round_ = await run_round(session, case.id, trigger=RoundTrigger.INITIAL, on_proposals=True)
        stored = await _rule_results(session, round_.id)

        assert stored["PR-BLK-001"]
        assert stored["PR-BLK-001"][0]["question"] == DEDUCTIBILITY_QUESTION_KEY

    async def test_what_a_check_rested_on_is_stored_rather_than_recomputed(self, session):
        """The difference from a limitation, which is a property of the file and
        is still there next time anybody looks. An auditor who settles the
        readings afterwards has not changed what the round did."""
        case = await _case(session)
        await _purchases(session, case, confirmed=False)
        round_ = await run_round(session, case.id, trigger=RoundTrigger.INITIAL, on_proposals=True)

        for reading in await _stored_readings(session, case.taxpayer_id):
            reading.confirmed = True
        await session.flush()
        stored = await _rule_results(session, round_.id)

        assert stored["PR-BLK-001"]


async def _rule_results(session, round_id) -> dict[str, list]:
    from sqlalchemy import select

    from app.investigation.models import RuleResult

    rows = (await session.execute(select(RuleResult).where(RuleResult.round_id == round_id))).scalars().all()
    return {row.rule_code: list(row.rested_on or []) for row in rows}


async def _stored_readings(session, taxpayer_id):
    from sqlalchemy import select

    return (
        (await session.execute(select(ReceiptReading).where(ReceiptReading.taxpayer_id == taxpayer_id)))
        .scalars()
        .all()
    )


# ------------------------------------------------------- what reaches the screen
class TestWhatTheFindingSays:
    async def test_the_issue_on_screen_names_the_reading_it_rested_on(self, session):
        from app.investigation import service

        case = await _case(session)
        await _purchases(session, case, confirmed=False)
        await run_round(session, case.id, trigger=RoundTrigger.INITIAL, on_proposals=True)

        log = await service.exception_log(session, case.id, phase=None, rerun=True)
        blocked = [i for i in log.issues if i.rule_id == "VAT-MATH-011"]

        assert blocked
        assert blocked[0].rested_on
        assert "input tax is restricted" in blocked[0].rested_on[0]

    async def test_a_round_on_confirmed_readings_leaves_the_issue_unqualified(self, session):
        from app.investigation import service

        case = await _case(session)
        await _purchases(session, case, confirmed=True)
        await run_round(session, case.id, trigger=RoundTrigger.INITIAL)

        log = await service.exception_log(session, case.id, phase=None, rerun=True)
        blocked = [i for i in log.issues if i.rule_id == "VAT-MATH-011"]

        assert blocked
        assert not blocked[0].rested_on

    async def test_the_rerun_uses_the_basis_the_round_ran_on(self, session):
        """Otherwise the auditor's decision at the pre-flight has no visible
        effect on the page they took it for: the round finds the exceptions and
        the screen re-runs confirmed-only and shows the declines."""
        from app.investigation import service

        case = await _case(session)
        await _purchases(session, case, confirmed=False)
        await run_round(session, case.id, trigger=RoundTrigger.INITIAL, on_proposals=True)

        log = await service.exception_log(session, case.id, phase=None, rerun=True)
        blocked = {o.rule_id: o for o in log.outcomes}["VAT-MATH-011"]

        assert blocked.status is RuleStatus.EXCEPTION
        assert blocked.rested_on

    async def test_the_finding_itself_reads_the_right_basis_onto_the_row(self, session):
        """The row used to say "confirmed by an auditor" on every reading it
        used, which on a round running this way is the platform attributing its
        own answer to them."""
        from app.investigation import service

        case = await _case(session)
        await _purchases(session, case, confirmed=False)
        await run_round(session, case.id, trigger=RoundTrigger.INITIAL, on_proposals=True)

        log = await service.exception_log(session, case.id, phase=None, rerun=True)
        rows = [e for e in log.exceptions if e.rule_id == "VAT-MATH-011"]

        assert rows
        read_from = [str(r.detail.get("read from", "")) for r in rows]
        assert any("nobody has confirmed yet" in said for said in read_from)
        assert not any("confirmed by an auditor" in said for said in read_from)


class TestTheFindingsPage:
    async def test_the_item_names_it_and_the_grade_is_held_back(self, session):
        from app.investigation import findings_page

        case = await _case(session)
        await _purchases(session, case, confirmed=False)
        await run_round(session, case.id, trigger=RoundTrigger.INITIAL, on_proposals=True)

        page = await findings_page.build(session, case.id)
        items = [
            item
            for group in page.groups
            if group.source is findings_page.Source.VALIDATION
            for item in group.items
            if item.reference == "VAT-MATH-011"
        ]

        assert items
        assert items[0].rested_on
        assert items[0].grade.severity is not Severity.CRITICAL

    async def test_the_recommended_action_is_to_ask_rather_than_to_confirm(self, session):
        """No document on the taxonomy says what a description meant - an
        invoice for the same line describes it again in the same vocabulary."""
        from app.investigation import findings_page
        from app.investigation.enums import RecommendedAction

        case = await _case(session)
        await _purchases(session, case, confirmed=False)
        await run_round(session, case.id, trigger=RoundTrigger.INITIAL, on_proposals=True)

        page = await findings_page.build(session, case.id)
        items = [item for group in page.groups for item in group.items if item.reference == "VAT-MATH-011"]

        assert items
        advice = items[0].advice
        assert advice is not None
        assert advice.action is RecommendedAction.ASK_FOR_INFORMATION
        assert "nobody has settled" in advice.because
        assert "Readings tab" in advice.because

    async def test_the_same_finding_on_a_settled_basis_is_recommended_differently(self, session):
        from app.investigation import findings_page
        from app.investigation.enums import RecommendedAction

        case = await _case(session)
        await _purchases(session, case, confirmed=True)
        await run_round(session, case.id, trigger=RoundTrigger.INITIAL)

        page = await findings_page.build(session, case.id)
        items = [item for group in page.groups for item in group.items if item.reference == "VAT-MATH-011"]

        assert items
        assert items[0].advice is not None
        assert items[0].advice.action is not RecommendedAction.ASK_FOR_INFORMATION


class TestTheAdviceOnAComparison:
    """A recommendation and the sentence that produced it have to agree."""

    def test_a_comparison_on_an_unsettled_chart_is_recommended_as_an_ask(self):
        from app.investigation.enums import RecommendedAction, ReconciliationStatus
        from app.investigation.findings_page import _advice_for_recon

        advice = _advice_for_recon(
            _Recon(rested_on=["3 trial balance account(s) were taken as a model proposed."]),
            blocked=False,
        )

        assert advice.action is RecommendedAction.ASK_FOR_INFORMATION
        assert ReconciliationStatus  # the import is the shape the caller passes

    def test_the_reason_names_both_ways_out_rather_than_only_one(self):
        """The action is an ask. A reason saying only "settle those" would
        recommend one thing and argue for another, which is the one thing this
        module's contract forbids."""
        from app.investigation.findings_page import _advice_for_recon

        advice = _advice_for_recon(_Recon(rested_on=["3 trial balance account(s)."]), blocked=False)

        assert "ask the taxpayer" in advice.because
        assert "Settle it yourself" in advice.because

    def test_a_comparison_on_a_settled_chart_keeps_the_catalogue_s_own_words(self):
        from app.investigation.findings_page import _advice_for_recon

        advice = _advice_for_recon(_Recon(request="Ask for the fixed asset register."), blocked=False)

        assert advice.because == "Ask for the fixed asset register."


class _Recon:
    """The handful of fields :func:`_advice_for_recon` reads, and nothing else.

    A stand-in rather than a built round, because what is under test is a pure
    function of what it is handed: the same inputs produce the same
    recommendation, which is what makes it arguable in front of a taxpayer and
    testable without a database.
    """

    def __init__(self, *, rested_on: list[str] | None = None, request: str = "") -> None:
        self.rested_on = rested_on or []
        self.blocked_by = ""
        self.guidance = _Guidance(request)


class _Guidance:
    def __init__(self, request: str) -> None:
        self.request_if_unresolved = request


# --------------------------------------------- D: it joins the letter that exists
class TestTheAskThatFollows:
    def test_the_question_asks_what_the_transactions_were_for(self):
        """Which is the thing nothing on the file established. An ask to explain
        a position is answered by restating the position."""
        drafted = compose(
            Material(
                subject="Purchases whose description suggests the input VAT is blocked",
                ask_kind=AskKind.INFORMATION,
                remediation="Obtain the supplier's tax invoice and the business purpose.",
                count=14,
                unsettled=True,
            )
        )

        assert "nature and business purpose" in drafted.question
        assert "do not establish what they were for" in drafted.question
        assert "14 transactions" in drafted.question

    def test_it_is_in_a_taxpayers_language_and_not_the_platforms(self):
        """This text goes out under a statutory process. A taxpayer asked about
        "a reading nobody confirmed" cannot act on it."""
        drafted = compose(
            Material(subject="Something found", ask_kind=AskKind.INFORMATION, count=3, unsettled=True)
        )

        said = drafted.question.lower()
        for ours in ("reading", "unsettled", "proposal", "model", "confirm"):
            assert ours not in said

    def test_a_document_request_asks_for_the_account_of_it_too(self):
        """The document alone does not settle this one: an invoice for the same
        line describes it again in the same words."""
        drafted = compose(
            Material(
                subject="Something found",
                ask_kind=AskKind.DOCUMENT,
                remediation="Obtain the contract.",
                count=3,
                unsettled=True,
            )
        )

        assert "the contract" in drafted.question
        assert "nature and business purpose" in drafted.question

    def test_it_is_never_presented_as_an_opener(self):
        """What is being asked for is established, so a draft calling itself a
        starting sentence would understate how finished it is."""
        drafted = compose(Material(subject="Something found", ask_kind=AskKind.INFORMATION, unsettled=True))

        assert not drafted.opener_only

    def test_a_settled_finding_is_drafted_exactly_as_before(self):
        settled = compose(
            Material(
                subject="Something found",
                ask_kind=AskKind.INFORMATION,
                remediation="Obtain the contract.",
                count=3,
            )
        )

        assert "explain the position" in settled.question
        assert "nature and business purpose" not in settled.question

    async def test_the_ask_joins_the_case_s_one_pending_request(self, client, case_id):
        """No new path, which is the whole of D. It waits with every other ask
        in the case's one pending request until the auditor says the review is
        finished, and leaves in one letter."""
        drafted = await client.post(
            f"/api/cases/{case_id}/investigation/ask/draft",
            json={
                "ask_kind": "INFORMATION",
                "subject": "Purchases whose description suggests the input VAT is blocked",
                "count": 14,
                "unsettled": True,
            },
        )
        assert drafted.status_code == 200, drafted.text
        question = drafted.json()["question"]
        assert "nature and business purpose" in question

        ordinary = await client.post(
            f"/api/cases/{case_id}/investigation/ask",
            json={"ask_kind": "INFORMATION", "question": "Please explain the position on these."},
        )
        assert ordinary.status_code == 201, ordinary.text

        unsettled = await client.post(
            f"/api/cases/{case_id}/investigation/ask",
            json={"ask_kind": "INFORMATION", "question": question},
        )
        assert unsettled.status_code == 201, unsettled.text

        # The same request, not a second one, and the count the auditor is
        # accumulating towards one letter has gone up by one.
        assert unsettled.json()["request_number"] == ordinary.json()["request_number"]
        assert unsettled.json()["pending_items"] == ordinary.json()["pending_items"] + 1
