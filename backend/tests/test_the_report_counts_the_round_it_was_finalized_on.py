"""The report's procedures are the finalized round's, not the latest round's.

``report_extras`` read the latest round on the case whatever round the outcome
had been finalized from. A report drafted after a further round had been run
counted that round's checks - checks the finalized outcome never saw - and a
report drafted before any round had finished counted none. The outcome knows
its round; the router passes it.
"""

import uuid
from datetime import date

from app.investigation.enums import RoundStatus, RoundTrigger, RuleCategory, RuleStatus, Severity
from app.investigation.models import InvestigationRound, RuleResult
from app.investigation.service import report_extras
from app.models import AuditCase, Taxpayer


async def _case(session) -> uuid.UUID:
    tin = f"30{uuid.uuid4().int % 10**8:08d}"
    taxpayer = Taxpayer(
        name="Round Counting Co.",
        tin=tin,
        vat_number=f"{tin}00103",
        contact_phone="+966500000000",
        contact_address="Riyadh",
        email="t@example.invalid",
    )
    session.add(taxpayer)
    await session.flush()
    case = AuditCase(
        case_number=f"VAT-2026-{uuid.uuid4().int % 100000:05d}",
        taxpayer_id=taxpayer.id,
        creation_reason="Round counting test",
        tax_period_from=date(2025, 10, 1),
        tax_period_to=date(2025, 12, 31),
        audit_manager="B. Manager",
        audit_supervisor="C. Supervisor",
        audit_officer="A. Officer",
    )
    session.add(case)
    await session.flush()
    return case.id


async def _round(session, case_id, number) -> InvestigationRound:
    round_ = InvestigationRound(
        case_id=case_id, round_number=number, trigger=RoundTrigger.INITIAL, status=RoundStatus.COMPLETED
    )
    session.add(round_)
    await session.flush()
    return round_


class TestTheProceduresAreTheNamedRounds:
    async def test_the_named_round_is_counted_and_the_latest_is_not(self, session):
        case_id = await _case(session)
        first = await _round(session, case_id, 1)
        await _round(session, case_id, 2)
        session.add(
            RuleResult(
                round_id=first.id,
                rule_code="SR-001",
                rule_name="A sales check",
                category=RuleCategory.SALES,
                status=RuleStatus.PASSED,
                severity=Severity.LOW,
                records_evaluated=3,
            )
        )
        await session.flush()

        assert (await report_extras(session, case_id, 1))["procedures"] == ["1 sales check(s) performed."]
        # The latest round ran nothing, and the old default read it.
        assert (await report_extras(session, case_id))["procedures"] == []

    async def test_the_router_names_the_outcomes_round(self):
        """Read rather than run: the route needs a finalized case, and what it
        has to get right is one argument."""
        import inspect

        from app.routers import investigation

        source = inspect.getsource(investigation.draft_report)
        assert "report_extras(session, case_id, finalized.round_number)" in source
