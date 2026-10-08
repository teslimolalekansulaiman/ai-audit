"""Relationships between a case's documents, proposed and confirmed.

A project company capitalised far more into its work in progress than its
purchase register, its reverse-charge listing and its import declarations
document between them, and the platform could not put the question: a
comparison side was one file, and the purchases that built a project are
three. A loan drawn through the bank could not be set against the loan the
books carry without filtering the statement on its narrative's words, which is
a keyword list. And a relationship the investigation proposed one round was a
new question when it proposed it again the next.

A side of a comparison may now be several populations; a bank line answers
with what rule 22's reading made of it; financing has roles to be confirmed
as; a proposal is known by what it measures; and the auditor writes, confirms
or sets aside relationships beside the reconciliations. Every figure is still
the engine's.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.ai.criteria import Label
from app.domain.accounts import AccountRole, family
from app.investigation.enums import DatasetKind, RuleStatus
from app.investigation.questions import FINANCING, IN_THE_TRADE, RECEIPT_QUESTION_KEY
from app.investigation.receipts import Reading, fingerprint
from app.probes import engine
from app.probes.spec import Probe, ProbeStatus, SpecError
from app.rules.registry import LinePart, all_rules, execute

from .spec_fixtures import account, bank, bank_line, case, declaration, row, vat_return

D = Decimal

#: What a project capitalised, against everything that documents a purchase.
CAPITALISED = {
    "key": "capitalised",
    "title": "Capitalised against documented",
    "dataset": "TRIAL_BALANCE",
    "shape": "COMPARE",
    "measure": "period_debit",
    "where": [{"field": "account_role", "op": "eq", "value": "WORK_IN_PROGRESS"}],
    "against": {
        "dataset": "PURCHASE_REGISTER",
        "measure": "amount_excl_vat",
        "plus": [
            {"dataset": "REVERSE_CHARGE_PURCHASES", "measure": "amount_excl_vat"},
            {"dataset": "CUSTOMS_IMPORT", "measure": "customs_value"},
        ],
    },
}


def _books():
    return [
        account("1500", "Project in progress", debit=D("500000.00"), role=AccountRole.WORK_IN_PROGRESS),
        account("1510", "Interest capitalised", debit=D("20000.00"), role=AccountRole.WORK_IN_PROGRESS),
        account("2200", "Bank loan", credit=D("300000.00"), role=AccountRole.LOANS_AND_BORROWINGS),
    ]


def _documents(**more):
    return case(
        books=_books(),
        purchases=[row("P-1", amount_excl_vat=D("300000.00"), vat_charged=D("45000.00"))],
        reverse_charge=[row("R-1", amount_excl_vat=D("50000.00"), vat_charged=D("0.00"))],
        declarations=[declaration("BAY-1", customs_value=D("100000.00"))],
        returned=vat_return(),
        **more,
    )


class TestASideOfSeveralPopulations:
    def test_each_population_is_summed_into_its_side(self):
        result = engine.execute(Probe.from_json(CAPITALISED), _documents())
        assert result.status is ProbeStatus.MEASURED
        assert result.metrics["left"] == "520000.00"
        assert result.metrics["right"] == "450000.00"
        assert result.measured == D("70000.00")
        assert "reverse charge purchases: 50,000.00" in result.metrics["right_parts"]

    def test_a_population_the_case_does_not_hold_stops_the_comparison(self):
        """Counted as nil it would be a smaller side and a larger difference,
        reported as measured."""
        ctx = case(
            books=_books(),
            purchases=[row("P-1", amount_excl_vat=D("300000.00"))],
            returned=vat_return(),
        )
        result = engine.execute(Probe.from_json(CAPITALISED), ctx)
        assert result.status is ProbeStatus.NOT_RUN
        assert "Reverse Charge Purchases" in result.summary

    def test_one_population_at_the_period_s_edge_is_not_another_period(self):
        """The reverse-charge listing's single service dated the month before
        does not make the documented side a figure about another quarter."""
        from datetime import date

        ctx = case(
            books=_books(),
            purchases=[row("P-1", amount_excl_vat=D("300000.00"))],
            reverse_charge=[row("R-1", amount_excl_vat=D("50000.00"), invoice_date=date(2024, 12, 20))],
            declarations=[declaration("BAY-1", customs_value=D("100000.00"))],
            returned=vat_return(),
        )
        result = engine.execute(Probe.from_json(CAPITALISED), ctx)
        assert "period_warning" not in result.metrics
        assert "entirely outside" in result.metrics["against_covers"]

    def test_a_side_wholly_in_another_period_is_said_to_be(self):
        from datetime import date

        ctx = case(
            books=_books(),
            purchases=[row("P-1", amount_excl_vat=D("300000.00"), invoice_date=date(2024, 11, 2))],
            reverse_charge=[row("R-1", amount_excl_vat=D("50000.00"), invoice_date=date(2024, 12, 20))],
            declarations=[
                declaration("BAY-1", customs_value=D("100000.00"), declaration_date=date(2024, 10, 5))
            ],
            returned=vat_return(),
        )
        result = engine.execute(Probe.from_json(CAPITALISED), ctx)
        assert "period_warning" in result.metrics

    def test_it_reads_back_as_one_sentence_naming_every_population(self):
        described = Probe.from_json(CAPITALISED).describe()
        assert described.count("plus") == 2

    def test_a_population_added_to_an_added_population_is_refused(self):
        nested = {
            **CAPITALISED,
            "against": {
                **CAPITALISED["against"],
                "plus": [
                    {
                        "dataset": "CUSTOMS_IMPORT",
                        "measure": "customs_value",
                        "plus": [CAPITALISED["against"]],
                    }
                ],
            },
        }
        with pytest.raises(SpecError):
            Probe.from_json(nested)

    def test_only_a_comparison_adds_populations(self):
        with pytest.raises(SpecError):
            Probe.from_json(
                {
                    "key": "sum",
                    "title": "Sum",
                    "dataset": "PURCHASE_REGISTER",
                    "shape": "SUM",
                    "measure": "amount_excl_vat",
                    "plus": [{"dataset": "REVERSE_CHARGE_PURCHASES", "measure": "amount_excl_vat"}],
                }
            )

    def test_a_spec_with_none_added_stores_as_it_always_did(self):
        """A stored spec compared with a new one must not differ by an empty
        key, or every proposal of an old question reads as a new one."""
        plain = {**CAPITALISED, "against": {"dataset": "PURCHASE_REGISTER", "measure": "amount_excl_vat"}}
        stored = Probe.from_json(plain).to_json()
        assert "plus" not in stored
        assert "plus" not in stored["against"]


class TestWhatTheMoneyWasRead:
    def _statement(self):
        drawn = bank_line(row_id="L1", description="facility drawdown", deposit_amount=D("300000.00"))
        paid = bank_line(row_id="L2", description="customer receipt", deposit_amount=D("80000.00"))
        mixed = bank_line(row_id="L3", description="mixed credit", deposit_amount=D("10000.00"))
        unread = bank_line(row_id="L4", description="nobody read this", deposit_amount=D("5000.00"))

        def read(wording, label, under="", business=""):
            return Reading(
                wording=wording,
                key=fingerprint(wording),
                label=label,
                reason="",
                disqualifier=under,
                engaged_under=business,
                confirmed=True,
            )

        readings = {
            fingerprint("facility drawdown"): read("facility drawdown", Label.NOT_ENGAGED, under=FINANCING),
            fingerprint("customer receipt"): read("customer receipt", Label.ENGAGES, business=IN_THE_TRADE),
        }
        parts = {
            "L3": (
                LinePart(D("6000.00"), read("", Label.NOT_ENGAGED, under=FINANCING)),
                LinePart(D("4000.00"), read("", Label.ENGAGES, business=IN_THE_TRADE)),
            )
        }
        return case(
            books=_books(),
            statement=bank([drawn, paid, mixed, unread]),
            readings={RECEIPT_QUESTION_KEY: readings},
            parts=parts,
            returned=vat_return(),
        )

    def _financing(self):
        return Probe.from_json(
            {
                "key": "financing",
                "title": "Financing drawn against the loan",
                "dataset": "BANK_STATEMENT",
                "shape": "COMPARE",
                "measure": "deposit_amount",
                "where": [{"field": "read_as", "op": "eq", "value": FINANCING}],
                "against": {
                    "dataset": "TRIAL_BALANCE",
                    "measure": "period_credit",
                    "where": [{"field": "account_role", "op": "eq", "value": "LOANS_AND_BORROWINGS"}],
                },
            }
        )

    def test_financing_is_selected_by_what_it_was_read_as(self):
        """Never by the narrative: the drawdown, and the financing part of the
        credit the auditor divided."""
        result = engine.execute(self._financing(), self._statement())
        assert result.metrics["left"] == "306000.00"
        assert result.measured == D("6000.00")

    def test_a_credit_nobody_read_answers_as_unread(self):
        probe = Probe.from_json(
            {
                "key": "unread",
                "title": "Unread credits",
                "dataset": "BANK_STATEMENT",
                "shape": "SUM",
                "measure": "deposit_amount",
                "where": [{"field": "read_as", "op": "eq", "value": "UNREAD"}],
            }
        )
        assert engine.execute(probe, self._statement()).measured == D("5000.00")


class TestOneRelationshipWhateverItIsCalled:
    def test_the_same_populations_under_another_name_are_one_relationship(self):
        renamed = {**CAPITALISED, "key": "other-name", "title": "Something else", "question": "Why?"}
        assert Probe.from_json(renamed).identity() == Probe.from_json(CAPITALISED).identity()

    def test_written_in_another_order(self):
        against = CAPITALISED["against"]
        reordered = {
            **CAPITALISED,
            "against": {**against, "plus": list(reversed(against["plus"]))},
        }
        assert Probe.from_json(reordered).identity() == Probe.from_json(CAPITALISED).identity()

    def test_judged_against_another_line_it_is_still_the_same_two_populations(self):
        flagged = {**CAPITALISED, "threshold": {"op": "gt", "value": "1000"}}
        assert Probe.from_json(flagged).identity() == Probe.from_json(CAPITALISED).identity()

    def test_a_different_filter_is_a_different_relationship(self):
        other = {**CAPITALISED, "where": [{"field": "account_role", "op": "eq", "value": "FIXED_ASSETS"}]}
        assert Probe.from_json(other).identity() != Probe.from_json(CAPITALISED).identity()


class TestWhatFinancingCostsAndEarns:
    def test_finance_income_is_other_income(self):
        """So every rule reading other income reads it too."""
        assert AccountRole.FINANCE_INCOME in family(AccountRole.REVENUE_OTHER)

    def test_interest_owed_is_an_accrual(self):
        assert AccountRole.INTEREST_PAYABLE in family(AccountRole.ACCRUALS)

    def test_the_question_about_exempt_supplies_reads_finance_income(self):
        ctx = case(
            books=[
                account("1100", "Bank", debit=D("50000.00"), role=AccountRole.CASH_AND_BANK),
                account("4800", "Deposit interest", credit=D("50000.00"), role=AccountRole.FINANCE_INCOME),
            ],
            returned=vat_return(
                amounts={"exempt_sales": D("0.00")}, vats={"standard_rated_purchases": D("15000.00")}
            ),
        )
        [found] = [
            e.outcome for e in execute(ctx, rules=[r for r in all_rules() if r.spec.code == "EV-EXM-001"])
        ]
        assert found.status is RuleStatus.WARNING
        assert found.amount_affected == D("50000.00")


# ----------------------------------------------------------------- on the case
@pytest.mark.anyio
class TestTheAuditorConfirmsOrWrites:
    async def test_a_relationship_written_is_confirmed_and_measured(self, client, case_id):
        spec = {k: v for k, v in CAPITALISED.items() if k not in ("key", "title")}
        response = await client.post(
            f"/api/cases/{case_id}/investigation/relationships",
            json={"title": "Capitalised against documented", "spec": spec},
        )
        assert response.status_code == 201, response.text
        assert response.json()["status"] == "ACCEPTED"

        view = (await client.get(f"/api/cases/{case_id}/investigation/relationships")).json()
        [shown] = view["relationships"]
        assert shown["origin"] == "AUDITOR"
        assert shown["measured_in"] == "now"
        assert shown["skipped_reason"], "nothing is on the case, so it says what it needs"
        assert {document["dataset"] for document in view["vocabulary"]["documents"]} >= {
            DatasetKind.TRIAL_BALANCE.value
        }

    async def test_the_same_two_sides_twice_is_refused(self, client, case_id):
        spec = {k: v for k, v in CAPITALISED.items() if k not in ("key", "title")}
        url = f"/api/cases/{case_id}/investigation/relationships"
        await client.post(url, json={"title": "First", "spec": spec})
        response = await client.post(url, json={"title": "Second", "spec": spec})
        assert response.status_code == 422
        assert "already measures" in response.text

    async def test_only_a_comparison_is_a_relationship(self, client, case_id):
        response = await client.post(
            f"/api/cases/{case_id}/investigation/relationships",
            json={
                "title": "A total",
                "spec": {"dataset": "PURCHASE_REGISTER", "shape": "SUM", "measure": "amount_excl_vat"},
            },
        )
        assert response.status_code == 422

    async def test_one_set_aside_leaves_the_list(self, client, case_id):
        spec = {k: v for k, v in CAPITALISED.items() if k not in ("key", "title")}
        created = (
            await client.post(
                f"/api/cases/{case_id}/investigation/relationships",
                json={"title": "Capitalised against documented", "spec": spec},
            )
        ).json()
        await client.patch(
            f"/api/cases/{case_id}/investigation/probes/{created['id']}", json={"status": "DISMISSED"}
        )
        view = (await client.get(f"/api/cases/{case_id}/investigation/relationships")).json()
        assert view["relationships"] == []


# ------------------------------------------------- the investigation proposes it
@pytest.mark.anyio
class TestAProposalIsKnownByWhatItMeasures:
    async def test_proposed_again_under_another_name_it_is_the_same_relationship(self, session):
        """A relationship proposed in one round and found again in the next was
        a second probe beside the first, one confirmed and one still waiting."""
        from datetime import date

        from sqlalchemy import func, select

        from app.ai.tools import Capability, ToolContext, invoke
        from app.investigation.models import CaseProbe
        from app.models import AuditCase, Taxpayer

        taxpayer = Taxpayer(
            name="Project Co",
            tin="3009876543",
            vat_number="300987654300003",
            contact_phone="+966500000001",
            contact_address="Riyadh",
            email="project@example.test",
        )
        session.add(taxpayer)
        await session.flush()
        record = AuditCase(
            case_number="VAT-2026-09611",
            taxpayer_id=taxpayer.id,
            creation_reason="Risk selection",
            tax_period_from=date(2025, 4, 1),
            tax_period_to=date(2025, 6, 30),
            audit_manager="B. Manager",
            audit_supervisor="C. Supervisor",
            audit_officer="A. Officer",
        )
        session.add(record)
        await session.flush()
        ctx = ToolContext(session=session, case_id=record.id)
        spec = {k: v for k, v in CAPITALISED.items() if k not in ("key", "title")}

        first = await invoke(ctx, Capability.INVESTIGATOR, "run_probe", {"key": "capex-gap", "spec": spec})
        second = await invoke(
            ctx, Capability.INVESTIGATOR, "run_probe", {"key": "wip-vs-purchases", "spec": spec}
        )

        assert first.ok and second.ok
        assert second.result["key"] == "capex-gap"
        assert second.result["already"] == "PROPOSED"
        held = await session.scalar(
            select(func.count()).select_from(CaseProbe).where(CaseProbe.case_id == record.id)
        )
        assert held == 1
