"""One Findings list: everything a case raised, in one place, accounted for.

The Findings section used to list the issues a round raised and the findings an
auditor typed in, and nothing else. A platform check with no issue behind it,
the rulebook's exceptions below Critical, a comparison under the threshold, the
investigator's observations and a reading group the auditor confirmed all
stayed on the screen that produced them - and on the seven use cases a third
of the headline items were nowhere in Findings.

What these tests hold the register to:

- **Nothing falls out.** Every output in the database - issue, check result,
  rulebook exception, comparison, observation, finding - is placed by the
  ledger: an item, a part of one, the below-threshold group, the limits band,
  or set aside with its reason. The enumeration below reads the tables
  directly, not the register, so a source the register forgets fails here.
- **Nothing is listed twice.** One item per cause (working rule 4); the rulebook
  table that joins its rules to the platform's is total over the spec.
- **Nothing is decided by the engine.** An untested observation is to
  investigate; only an auditor's decision confirms anything, and the register's
  buttons write the record each item already has.
- **The latest decision wins.** A confirmed issue or observation decided
  otherwise afterwards no longer leaves its finding in the count.
"""

import json
import pathlib
import uuid

import pytest
from sqlalchemy import select

pytestmark = pytest.mark.anyio

BASE = "/api/cases/{case_id}/investigation"

PLACED = {"item", "part", "below", "limit", "set_aside"}


async def register(client, case_id: str) -> dict:
    response = await client.get(f"{BASE.format(case_id=case_id)}/register")
    assert response.status_code == 200, response.text
    return response.json()


async def decide(client, case_id: str, part_key: str, action: str, reason: str = ""):
    return await client.post(
        f"{BASE.format(case_id=case_id)}/register/decision",
        json={"part_key": part_key, "action": action, "reason": reason},
    )


def every_item(body: dict) -> list[dict]:
    return [*body["items"], *body["below"]]


def every_part(body: dict) -> list[dict]:
    return [part for item in every_item(body) for part in item["parts"]]


def item_holding(body: dict, part_key: str) -> dict:
    return next(item for item in every_item(body) if any(p["key"] == part_key for p in item["parts"]))


def refs(body: dict, output: str) -> set[str]:
    return {entry["ref"] for entry in body["ledger"] if entry["output"] == output}


async def _raise(client, case_id: str, statement: str) -> dict:
    response = await client.post(f"{BASE.format(case_id=case_id)}/hypotheses", json={"statement": statement})
    assert response.status_code == 201, response.text
    return response.json()


# =============================================================== completeness
class TestNothingFallsOut:
    async def test_every_output_in_the_database_is_placed(self, client, investigated, session):
        """The guard the register exists for, read from the tables themselves."""
        from app.investigation.enums import ReconciliationStatus, RuleStatus
        from app.investigation.models import (
            AgentFinding,
            AuditFlag,
            Finding,
            Hypothesis,
            InvestigationRound,
            Reconciliation,
            RuleResult,
            SpecException,
        )

        # Something of every kind an auditor adds, beside what the round raised.
        await _raise(client, investigated, "The Riyadh branch stopped invoicing in March.")
        added = await client.post(
            f"{BASE.format(case_id=investigated)}/findings",
            json={"title": "Unrecorded cash sales", "statement": "Seen on site.", "status": "CONFIRMED"},
        )
        assert added.status_code == 201, added.text

        body = await register(client, investigated)
        case = uuid.UUID(investigated)

        flags = {
            str(i)
            for i in (await session.execute(select(AuditFlag.id).where(AuditFlag.case_id == case))).scalars()
        }
        assert flags, "the pack is meant to raise issues"
        assert flags <= refs(body, "issue")

        latest = await session.scalar(
            select(InvestigationRound.id)
            .where(InvestigationRound.case_id == case)
            .order_by(InvestigationRound.round_number.desc())
            .limit(1)
        )
        checks = {
            code
            for code, status in (
                await session.execute(
                    select(RuleResult.rule_code, RuleResult.status).where(RuleResult.round_id == latest)
                )
            ).all()
            if status in (RuleStatus.WARNING, RuleStatus.EXCEPTION, RuleStatus.NOT_RUN)
        }
        assert checks <= refs(body, "check")

        compared = {
            str(kind)
            for kind, status in (
                await session.execute(
                    select(Reconciliation.kind, Reconciliation.status).where(
                        Reconciliation.round_id == latest
                    )
                )
            ).all()
            if status not in (ReconciliationStatus.MATCHED, ReconciliationStatus.EXPLAINED)
        }
        assert compared <= refs(body, "difference")

        observations = {
            str(i)
            for i in (
                await session.execute(select(Hypothesis.id).where(Hypothesis.case_id == case))
            ).scalars()
        }
        assert observations, "an observation was raised above"
        assert observations <= refs(body, "observation")

        findings = {
            str(i)
            for i in (await session.execute(select(Finding.id).where(Finding.case_id == case))).scalars()
        }
        assert findings and findings <= refs(body, "finding")

        agents = {
            str(i)
            for i in (
                await session.execute(select(AgentFinding.id).where(AgentFinding.case_id == case))
            ).scalars()
        }
        assert agents <= refs(body, "agent")

        # Every rulebook exception still on the file sits under a rulebook part.
        present = {
            str(i)
            for i in (
                await session.execute(
                    select(SpecException.id).where(
                        SpecException.case_id == case, SpecException.still_present.is_(True)
                    )
                )
            ).scalars()
        }
        under_parts = {
            member
            for part in every_part(body)
            if part["kind"] == "RULEBOOK"
            for member in part["ids"].get("exception_ids", "").split(",")
            if member
        }
        assert present <= under_parts

    async def test_every_entry_lands_somewhere_that_exists(self, client, investigated):
        body = await register(client, investigated)
        keys = {item["key"] for item in every_item(body)}
        for entry in body["ledger"]:
            assert entry["placed"] in PLACED, entry
            if entry["placed"] in ("item", "part", "below"):
                assert entry["item"] in keys, entry
            if entry["placed"] == "set_aside":
                assert entry["reason"], entry

    async def test_a_case_with_no_round_is_an_answer_not_an_error(self, client, case_id):
        body = await register(client, case_id)
        assert body["round_number"] is None
        assert body["items"] == []


# ============================================================ one per cause
class TestTheRulebookIsPlacedWhole:
    def _spec_ids(self) -> set[str]:
        here = pathlib.Path(__file__).resolve().parents[1]
        spec = json.loads((here / "app" / "spec" / "audit_rules_spec.json").read_text(encoding="utf-8"))
        return {rule["id"] for rule in spec["rules"]}

    def test_every_rulebook_rule_is_joined_or_stands_alone(self):
        """A closed table over a closed set. A rule added to the spec must be
        placed before the build passes - otherwise it could duplicate an issue,
        or be joined to nothing, without anybody seeing."""
        from app.investigation.register_causes import RULEBOOK_JOINS, RULEBOOK_STANDALONE

        ids = self._spec_ids()
        assert set(RULEBOOK_JOINS) | RULEBOOK_STANDALONE == ids
        assert not set(RULEBOOK_JOINS) & RULEBOOK_STANDALONE

    def test_every_join_names_something_the_platform_has(self):
        from app.investigation.enums import ReconciliationKind
        from app.investigation.flags import DEFINITIONS_BY_CODE
        from app.investigation.register_causes import RULEBOOK_JOINS
        from app.rules import registry

        rules = {rule.spec.code for rule in registry.all_rules()}
        kinds = {kind.value for kind in ReconciliationKind}
        for spec_rule, targets in RULEBOOK_JOINS.items():
            assert targets, spec_rule
            for target in targets:
                head, _, rest = target.partition(":")
                if head == "flag":
                    assert rest in DEFINITIONS_BY_CODE, (spec_rule, target)
                elif head == "rule":
                    assert rest in rules, (spec_rule, target)
                else:
                    assert head == "recon" and rest in kinds, (spec_rule, target)

    async def test_no_cause_is_two_items(self, client, investigated):
        body = await register(client, investigated)
        keys = [item["key"] for item in every_item(body)]
        assert len(keys) == len(set(keys))
        parts = [part["key"] for part in every_part(body)]
        assert len(parts) == len(set(parts))


# ================================================================ observations
class TestObservations:
    async def test_an_untested_observation_is_to_investigate_never_a_finding(self, client, case_id):
        opened = await _raise(client, case_id, "Unbilled intercompany recharges.")
        body = await register(client, case_id)
        item = item_holding(body, f"observation:{opened['id']}")
        assert item["bucket"] == "TO_INVESTIGATE"
        assert item["kind"] == "OBSERVATION"
        assert "INVESTIGATION" in item["sources"]

    async def test_a_confirmed_observation_is_listed_with_its_finding(self, client, case_id):
        """It was counted and reported, and listed nowhere."""
        opened = await _raise(client, case_id, "Unbilled intercompany recharges.")
        response = await decide(
            client, case_id, f"observation:{opened['id']}", "CONFIRM", "On the contracts."
        )
        assert response.status_code == 200, response.text

        body = await register(client, case_id)
        item = item_holding(body, f"observation:{opened['id']}")
        assert item["bucket"] == "CONFIRMED"
        assert any(
            p["kind"] == "FINDING" and p["ids"]["origin"] == "INVESTIGATION_CONFIRMED" for p in item["parts"]
        )

    async def test_dismissing_a_confirmed_observation_withdraws_its_finding(self, client, case_id):
        opened = await _raise(client, case_id, "Unbilled intercompany recharges.")
        await decide(client, case_id, f"observation:{opened['id']}", "CONFIRM", "On the contracts.")
        await decide(
            client, case_id, f"observation:{opened['id']}", "NOT_A_FINDING", "The contracts were void."
        )

        findings = (await client.get(f"{BASE.format(case_id=case_id)}/findings")).json()
        assert findings == []
        body = await register(client, case_id)
        assert item_holding(body, f"observation:{opened['id']}")["bucket"] == "NOT_A_FINDING"


# ================================================================== decisions
class TestDecisionsFromTheRegister:
    async def test_not_a_finding_needs_a_reason(self, client, investigated):
        body = await register(client, investigated)
        part = next(p for p in every_part(body) if "NOT_A_FINDING" in p["actions"])
        response = await decide(client, investigated, part["key"], "NOT_A_FINDING", "  ")
        assert response.status_code == 409
        assert "why" in response.json()["detail"].lower()

    async def test_a_check_set_aside_moves_and_comes_back(self, client, investigated):
        body = await register(client, investigated)
        part = next(
            (
                p
                for p in every_part(body)
                if p["kind"] in ("CHECK", "DIFFERENCE") and "NOT_A_FINDING" in p["actions"]
            ),
            None,
        )
        if part is None:
            pytest.skip("The pack raised no check or difference without an issue behind it.")
        await decide(client, investigated, part["key"], "NOT_A_FINDING", "Explained by the branch transfer.")
        after = await register(client, investigated)
        moved = next(p for p in every_part(after) if p["key"] == part["key"])
        assert moved["bucket"] == "NOT_A_FINDING"
        assert "REOPEN" in moved["actions"]

        await decide(client, investigated, part["key"], "REOPEN")
        back = next(p for p in every_part(await register(client, investigated)) if p["key"] == part["key"])
        assert back["bucket"] != "NOT_A_FINDING"

    async def test_confirming_a_rulebook_cause_writes_one_finding_naming_it(self, client, investigated):
        body = await register(client, investigated)
        part = next(
            (p for p in every_part(body) if p["kind"] == "RULEBOOK" and "CONFIRM" in p["actions"]),
            None,
        )
        assert part is not None, "the pack is meant to raise rulebook exceptions"
        for _ in range(2):
            response = await decide(client, investigated, part["key"], "CONFIRM", "Seen on the invoices.")
            assert response.status_code == 200, response.text

        findings = (await client.get(f"{BASE.format(case_id=investigated)}/findings")).json()
        named = [f for f in findings if f["source_check"].startswith("spec:")]
        assert len(named) == 1
        assert named[0]["status"] == "CONFIRMED"
        after = await register(client, investigated)
        assert item_holding(after, part["key"])["bucket"] == "CONFIRMED"

    async def test_a_rulebook_cause_set_aside_accepts_its_exceptions(self, client, investigated):
        body = await register(client, investigated)
        part = next(
            p for p in every_part(body) if p["kind"] == "RULEBOOK" and "NOT_A_FINDING" in p["actions"]
        )
        response = await decide(
            client, investigated, part["key"], "NOT_A_FINDING", "Agreed with the taxpayer's ledger."
        )
        assert response.status_code == 200, response.text
        after = await register(client, investigated)
        moved = next(p for p in every_part(after) if p["key"] == part["key"])
        assert moved["state"] == "Accepted"
        assert moved["bucket"] == "NOT_A_FINDING"

    async def test_confirming_an_issue_here_is_the_issue_decision(self, client, investigated):
        body = await register(client, investigated)
        part = next(p for p in every_part(body) if p["kind"] == "ISSUE" and "CONFIRM" in p["actions"])
        response = await decide(client, investigated, part["key"], "CONFIRM", "Confirmed on the registers.")
        assert response.status_code == 200, response.text

        findings = (await client.get(f"{BASE.format(case_id=investigated)}/findings")).json()
        assert any(
            f["flag_id"] == part["ids"]["flag_id"] and f["origin"] == "SYSTEM_CONFIRMED" for f in findings
        )
        assert item_holding(await register(client, investigated), part["key"])["bucket"] == "CONFIRMED"


# ===================================================== the latest decision wins
class TestAnIssueDecidedAgain:
    async def _flag(self, client, case_id: str) -> str:
        flags = (await client.get(f"{BASE.format(case_id=case_id)}/flags")).json()["flags"]
        return flags[0]["flag_id"]

    async def test_closing_without_a_finding_is_no_finding(self, client, investigated):
        flag_id = await self._flag(client, investigated)
        response = await client.post(
            f"{BASE.format(case_id=investigated)}/flags/{flag_id}/decision",
            json={"decision": "CLOSE_WITHOUT_FINDING", "rationale": "Out of scope for this period."},
        )
        assert response.status_code == 201, response.text
        outcome = (await client.get(f"{BASE.format(case_id=investigated)}/outcome")).json()
        row = next(r for r in outcome["outcomes"] if r["flag_id"] == flag_id)
        assert row["outcome"] == "NO_FINDING"

    async def test_deciding_a_confirmed_issue_otherwise_withdraws_its_finding(self, client, investigated):
        flag_id = await self._flag(client, investigated)
        url = f"{BASE.format(case_id=investigated)}/flags/{flag_id}/decision"
        await client.post(url, json={"decision": "CONFIRM_FINDING", "rationale": "Confirmed."})
        await client.post(
            url, json={"decision": "ACCEPT_EXPLANATION", "rationale": "The taxpayer explained it."}
        )

        findings = (await client.get(f"{BASE.format(case_id=investigated)}/findings")).json()
        assert not [f for f in findings if f["flag_id"] == flag_id]
        outcome = (await client.get(f"{BASE.format(case_id=investigated)}/outcome")).json()
        assert outcome["counters"]["findings"] == 0


# ==================================================================== the bands
class TestTheBands:
    async def test_limits_are_never_items_and_never_graded(self, client, investigated):
        body = await register(client, investigated)
        assert all(part["kind"] == "LIMIT" and part["severity"] is None for part in body["limits"])
        assert not [p for p in every_part(body) if p["kind"] == "LIMIT"]

    async def test_checks_that_could_not_run_are_one_limit_per_reason(self, client, investigated):
        body = await register(client, investigated)
        gaps = [limit for limit in body["limits"] if limit["key"].startswith("limit:gap:")]
        titles = [limit["title"] for limit in gaps]
        assert len(titles) == len(set(titles))
        assert all(limit["ids"]["checks"] for limit in gaps)

    async def test_below_the_threshold_is_its_own_group_each_its_own_item(self, client, investigated):
        body = await register(client, investigated)
        threshold = float(body["threshold"])
        for item in body["below"]:
            assert item["below"] is True
            figure = item["amount"] if item["amount"] is not None else item["vat"]
            assert figure is None or abs(float(figure)) < threshold

    async def test_the_refund_is_shown_and_never_added(self, client, investigated):
        body = await register(client, investigated)
        refund = next((item for item in every_item(body) if item["key"] == "flag:REFUND-POSITION"), None)
        if refund is None:
            pytest.skip("The pack's return claims no refund.")
        assert refund["position"] is True
        added = sum(
            abs(float(item["vat"]))
            for item in every_item(body)
            if item["vat"] is not None
            and item["bucket"] == refund["bucket"]
            and not item["position"]
            and not item["derived"]
        )
        key = {"TO_DECIDE": "to_decide", "TO_INVESTIGATE": "to_investigate"}.get(refund["bucket"])
        if key:
            assert abs(float(body["totals"][key]) - added) < 0.01


# ==================================================================== sign-off
class TestSignOff:
    async def test_signing_off_records_what_the_list_left_open(self, client, investigated, session):
        """The finalized version says what was still undecided - every item, not
        only the issues - and none of it reaches the report."""
        from app.investigation.models import InvestigationOutcome

        flags = (await client.get(f"{BASE.format(case_id=investigated)}/flags")).json()["flags"]
        # One confirmed finding opens the Critical gate the pack's rulebook raises.
        await client.post(
            f"{BASE.format(case_id=investigated)}/flags/{flags[0]['flag_id']}/decision",
            json={"decision": "CONFIRM_FINDING", "rationale": "Confirmed."},
        )
        response = await client.post(
            f"{BASE.format(case_id=investigated)}/outcome/finalize",
            json={"acknowledge_warnings": True, "finalized_by": "Auditor"},
        )
        assert response.status_code in (200, 201), response.text

        record = await session.scalar(
            select(InvestigationOutcome)
            .where(InvestigationOutcome.case_id == uuid.UUID(investigated))
            .order_by(InvestigationOutcome.version.desc())
            .limit(1)
        )
        assert record is not None
        undecided = record.snapshot["undecided_items"]
        assert undecided, "the pack leaves items open"
        assert all(item["bucket"] in ("TO_DECIDE", "TO_INVESTIGATE") for item in undecided)
        reported = {f["flag_id"] for f in record.snapshot["findings"]}
        assert flags[0]["flag_id"] in reported
