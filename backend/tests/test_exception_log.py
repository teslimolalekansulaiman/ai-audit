"""The exception log over HTTP: what fired, what could not, and what survives a re-run.

The property under test is the one that makes the log usable over the days an
audit actually takes: an auditor's decision about an exception must survive the
rules being re-run, and a finding must not quietly disappear when a file is
replaced.
"""

import pytest

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _files(name: str, data: bytes):
    return [("files", (name, data, XLSX))]


async def _upload(client, case_id, kind, name, data):
    response = await client.post(
        f"/api/cases/{case_id}/investigation/documents",
        data={"document_kind": kind},
        files=_files(name, data),
    )
    assert response.status_code == 201, response.text
    return response.json()


async def _confirm(client, case_id):
    response = await client.post(f"/api/cases/{case_id}/investigation/documents/sheets/confirm", json={})
    assert response.status_code == 200, response.text


async def _confirm_a_finding(client, case_id) -> dict:
    """The route into the findings table: a flag the engine raised, confirmed by a person."""
    flags = (await client.get(f"/api/cases/{case_id}/investigation/flags")).json()["flags"]
    target = next(f for f in flags if f["vat_impact"] is not None)
    response = await client.post(
        f"/api/cases/{case_id}/investigation/flags/{target['flag_id']}/decision",
        json={"decision": "CONFIRM_FINDING", "rationale": "Unexplained after review."},
    )
    assert response.status_code == 201, response.text
    outcome = (await client.get(f"/api/cases/{case_id}/investigation/outcome")).json()
    return next(f for f in outcome["findings"] if f["flag_id"] == target["flag_id"])


async def _log(client, case_id, **params):
    response = await client.get(f"/api/cases/{case_id}/investigation/exceptions", params=params)
    assert response.status_code == 200, response.text
    return response.json()


class TestAnEmptyCase:
    async def test_nothing_has_fired_and_everything_is_waiting(self, client, case_id):
        body = await _log(client, case_id)
        assert body["exceptions"] == []
        assert body["documents_held"] == []
        assert len(body["pending"]) == 63, "every rule should be waiting on an empty case"
        assert body["outcomes"] == []

    def test_the_rulebook_has_not_silently_shrunk(self):
        from app.rules.rulebook import rulebook

        assert len(rulebook().rules) == 63

    async def test_a_pending_rule_names_what_would_unblock_it(self, client, case_id):
        body = await _log(client, case_id)
        waiting = {rule["rule_id"]: rule for rule in body["pending"]}
        assert waiting["REC-OUT-001"]["needs_all"] is True
        assert sorted(waiting["REC-OUT-001"]["waiting_for"]) == ["SALES_REGISTER", "VAT_RETURN"]
        assert waiting["DATA-011"]["needs_all"] is False, "any one document starts a phase-1 rule"

    async def test_nothing_blocks_a_case_with_no_documents(self, client, case_id):
        assert (await _log(client, case_id))["blocking"] == []


class TestOneDocument:
    async def test_uploading_a_sales_register_alone_starts_the_phase_one_rules(
        self, client, case_id, pack
    ):
        await _upload(client, case_id, "SALES_REGISTER", "sales.xlsx", pack.sales_register)
        await _confirm(client, case_id)

        body = await _log(client, case_id, phase=1)
        assert body["documents_held"] == ["SALES_REGISTER"]
        assert len(body["outcomes"]) >= 19, "a register alone should run most of phase 1"

    async def test_a_rule_that_could_not_look_says_why_rather_than_passing(
        self, client, case_id, pack
    ):
        await _upload(client, case_id, "SALES_REGISTER", "sales.xlsx", pack.sales_register)
        await _confirm(client, case_id)

        body = await _log(client, case_id, phase=1)
        skipped = [o for o in body["outcomes"] if o["status"] == "NOT_RUN"]
        for outcome in skipped:
            assert outcome["skipped_reason"], outcome["rule_id"]
            assert outcome["exceptions"] == 0

    async def test_reconciliation_stays_pending_until_the_return_arrives(self, client, case_id, pack):
        await _upload(client, case_id, "SALES_REGISTER", "sales.xlsx", pack.sales_register)
        await _confirm(client, case_id)

        body = await _log(client, case_id, phase=2)
        waiting = {rule["rule_id"] for rule in body["pending"]}
        assert "REC-OUT-001" in waiting
        assert not [o for o in body["outcomes"] if o["rule_id"] == "REC-OUT-001"]


class TestTheWholePack:
    @pytest.fixture
    async def loaded(self, client, case_id, pack):
        await _upload(client, case_id, "VAT_RETURN", "return.xlsx", pack.vat_return)
        await _upload(client, case_id, "SALES_REGISTER", "sales.xlsx", pack.sales_register)
        await _upload(client, case_id, "PURCHASE_REGISTER", "purchases.xlsx", pack.purchase_register)
        await _confirm(client, case_id)
        return case_id

    async def test_three_documents_unblock_the_return_reconciliations(self, client, loaded):
        body = await _log(client, loaded)
        ran = {outcome["rule_id"] for outcome in body["outcomes"]}
        assert "REC-OUT-001" in ran
        assert "VAT-MATH-020" in ran

    async def test_what_is_still_pending_needs_the_bank_or_the_ledger(self, client, loaded):
        body = await _log(client, loaded)
        for rule in body["pending"]:
            assert set(rule["waiting_for"]) & {"BANK_STATEMENT", "TRIAL_BALANCE"}, rule

    async def test_every_exception_carries_what_the_spec_asks_for(self, client, loaded):
        body = await _log(client, loaded)
        assert body["exceptions"], "the demo pack is built with faults in it"
        for found in body["exceptions"]:
            assert found["rule_id"]
            assert found["description"]
            assert found["severity"]
            assert found["evidence_ref"], "a finding with no pointer back is a statistic"
            assert found["required_documents"]
            assert found["status"] == "OPEN"

    async def test_the_worst_exception_is_first(self, client, loaded):
        body = await _log(client, loaded)
        order = ["CRITICAL", "HIGH", "MEDIUM", "LOW", "INFO"]
        ranks = [order.index(f["severity"]) for f in body["exceptions"]]
        assert ranks == sorted(ranks)

    async def test_the_counts_add_up(self, client, loaded):
        body = await _log(client, loaded)
        assert body["counts"]["total"] == len(body["exceptions"])
        assert body["counts"]["blocking"] == len(body["blocking"])


class TestTheAuditorsDecision:
    @pytest.fixture
    async def one(self, client, case_id, pack):
        await _upload(client, case_id, "SALES_REGISTER", "sales.xlsx", pack.sales_register)
        await _confirm(client, case_id)
        body = await _log(client, case_id, phase=1)
        assert body["exceptions"], "expected the demo register to raise something"
        return case_id, body["exceptions"][0]

    async def test_a_decision_is_recorded(self, client, one):
        case_id, found = one
        response = await client.patch(
            f"/api/cases/{case_id}/investigation/exceptions/{found['id']}",
            json={"status": "IN_PROGRESS", "owner": "Sara Al-Juhani"},
            headers={"x-goog-authenticated-user-email": "s.aljuhani@zatca.test"},
        )
        assert response.status_code == 200, response.text
        assert response.json()["status"] == "IN_PROGRESS"
        # The body said "Sara Al-Juhani"; what is recorded is who signed in.
        assert response.json()["owner"] == "s.aljuhani@zatca.test"

    async def test_a_decision_survives_the_rules_being_re_run(self, client, one):
        """The property the whole table exists for."""
        case_id, found = one
        await client.patch(
            f"/api/cases/{case_id}/investigation/exceptions/{found['id']}",
            json={"status": "RESOLVED", "owner": "Sara Al-Juhani", "note": "Corrected at source."},
        )
        body = await _log(client, case_id, phase=1)
        again = next(f for f in body["exceptions"] if f["id"] == found["id"])
        assert again["status"] == "RESOLVED"
        assert again["note"] == "Corrected at source."
        assert again["resolved_at"]
        assert again["description"] == found["description"], "the finding is refreshed, not replaced"

    async def test_accepting_an_exception_requires_a_reason(self, client, one):
        case_id, found = one
        response = await client.patch(
            f"/api/cases/{case_id}/investigation/exceptions/{found['id']}",
            json={"status": "ACCEPTED", "owner": "Sara Al-Juhani"},
            headers={"x-goog-authenticated-user-email": "s.aljuhani@zatca.test"},
        )
        assert response.status_code == 422, response.text

    async def test_accepting_with_a_reason_is_allowed(self, client, one):
        case_id, found = one
        response = await client.patch(
            f"/api/cases/{case_id}/investigation/exceptions/{found['id']}",
            json={
                "status": "ACCEPTED",
                "owner": "Sara Al-Juhani",
                "note": "Immaterial; taxpayer to correct in the next return.",
            },
            headers={"x-goog-authenticated-user-email": "s.aljuhani@zatca.test"},
        )
        assert response.status_code == 200, response.text
        assert response.json()["resolved_by"] == "s.aljuhani@zatca.test"

    async def test_a_decision_on_another_cases_exception_is_not_found(self, client, one, case_payload):
        _, found = one
        other = (await client.post("/api/cases", json=case_payload)).json()["id"]
        response = await client.patch(
            f"/api/cases/{other}/investigation/exceptions/{found['id']}",
            json={"status": "RESOLVED"},
        )
        assert response.status_code == 404


class TestBlocking:
    async def test_an_open_critical_blocks_and_accepting_it_does_not(self, client, case_id, pack):
        await _upload(client, case_id, "SALES_REGISTER", "sales.xlsx", pack.sales_register)
        await _confirm(client, case_id)
        body = await _log(client, case_id, phase=1)

        blocking = body["blocking"]
        if not blocking:
            pytest.skip("the demo register raised no blocking exception in this build")

        first = blocking[0]
        assert first["severity"] == "CRITICAL"
        await client.patch(
            f"/api/cases/{case_id}/investigation/exceptions/{first['id']}",
            json={"status": "ACCEPTED", "owner": "Reem Al-Ghamdi", "note": "Accepted on review."},
            headers={"x-goog-authenticated-user-email": "r.alghamdi@zatca.test"},
        )
        after = await _log(client, case_id, phase=1)
        assert first["id"] not in {f["id"] for f in after["blocking"]}
        assert first["id"] in {f["id"] for f in after["exceptions"]}, "accepted, not deleted"


class TestPhaseScoping:
    async def test_re_running_validation_does_not_withdraw_a_reconciliation_finding(
        self, client, case_id, pack
    ):
        """A rule that was not re-tested has said nothing about its earlier findings."""
        await _upload(client, case_id, "VAT_RETURN", "return.xlsx", pack.vat_return)
        await _upload(client, case_id, "SALES_REGISTER", "sales.xlsx", pack.sales_register)
        await _confirm(client, case_id)

        both = await _log(client, case_id)
        phase_two = [f for f in both["exceptions"] if f["phase"] == 2]
        if not phase_two:
            pytest.skip("the demo pack reconciled cleanly in this build")

        await _log(client, case_id, phase=1)
        after = await _log(client, case_id, rerun=False)
        kept = {f["id"]: f for f in after["exceptions"]}
        for found in phase_two:
            assert kept[found["id"]]["still_present"] is True


class TestWhatARunSaysAboutAnEarlierFinding:
    """Three outcomes, and only one of them is a withdrawal.

    The dangerous one is the middle: a rule that could not run has not
    contradicted its earlier findings. Treating that as a withdrawal would let
    a file replaced with an unparseable one clear a Critical exception and open
    the sign-off gate.
    """

    async def test_a_rule_that_ran_and_found_nothing_withdraws_its_finding(self, client, case_id):
        from datetime import date
        from decimal import Decimal

        from app.db import SessionLocal
        from app.investigation import exception_log
        from app.rules.rulebook import Phase
        from tests.spec_fixtures import case as build_case
        from tests.spec_fixtures import row

        duplicated = [row("INV-1"), row("INV-1")]
        async with SessionLocal() as session:
            first = await exception_log.rebuild(
                session, _uuid(case_id), build_case(sales=duplicated), phase=Phase.STANDALONE
            )
            raised = [f for f in first.exceptions if f.rule_id == "DUP-001"]
            assert raised, "expected the duplicate to be raised"

            second = await exception_log.rebuild(
                session,
                _uuid(case_id),
                build_case(sales=[row("INV-1"), row("INV-2", invoice_date=date(2025, 2, 1))]),
                phase=Phase.STANDALONE,
            )
            same = next(f for f in second.exceptions if f.id == raised[0].id)
            assert same.still_present is False, "the rule ran and did not raise it"
            assert same.unconfirmed_reason == ""
            assert Decimal("0") == Decimal("0")

    async def test_a_rule_that_could_not_run_keeps_its_finding_blocking(self, client, case_id):
        from app.db import SessionLocal
        from app.investigation import exception_log
        from app.rules.rulebook import Phase
        from tests.spec_fixtures import case as build_case
        from tests.spec_fixtures import row

        async with SessionLocal() as session:
            first = await exception_log.rebuild(
                session,
                _uuid(case_id),
                build_case(sales=[row("INV-1"), row("INV-1")]),
                phase=Phase.STANDALONE,
            )
            raised = next(f for f in first.exceptions if f.rule_id == "DUP-001")
            assert raised in first.blocking

            # The register is gone. DUP-001 cannot look, so it withdraws nothing.
            second = await exception_log.rebuild(
                session, _uuid(case_id), build_case(purchases=[row("PI-1")]), phase=Phase.STANDALONE
            )
            same = next(f for f in second.exceptions if f.id == raised.id)
            assert same.still_present is True, "a rule that could not look withdraws nothing"
            assert "sales register" in same.unconfirmed_reason.lower()
            assert same.id in {f.id for f in second.blocking}, "it must keep blocking sign-off"

    async def test_an_untouched_withdrawal_is_counted_rather_than_shipped(self, client, case_id):
        """A run that fixes a misfiring rule can withdraw thousands at once."""
        from app.db import SessionLocal
        from app.investigation import exception_log
        from app.rules.rulebook import Phase
        from tests.spec_fixtures import case as build_case
        from tests.spec_fixtures import row

        async with SessionLocal() as session:
            await exception_log.rebuild(
                session,
                _uuid(case_id),
                build_case(sales=[row("INV-1"), row("INV-1")]),
                phase=Phase.STANDALONE,
            )
            after = await exception_log.rebuild(
                session, _uuid(case_id), build_case(sales=[row("INV-1")]), phase=Phase.STANDALONE
            )
            withdrawn = [f for f in after.exceptions if not f.still_present]
            assert withdrawn, "expected the duplicate finding to be withdrawn"
            assert not [f for f in exception_log.for_display(after.exceptions) if not f.still_present]
            assert after.counts()["withdrawn"] == len(withdrawn)

    async def test_a_withdrawal_the_auditor_touched_stays_on_screen(self, client, case_id):
        from app.db import SessionLocal
        from app.investigation import exception_log
        from app.investigation.enums import ExceptionStatus
        from app.rules.rulebook import Phase
        from tests.spec_fixtures import case as build_case
        from tests.spec_fixtures import row

        async with SessionLocal() as session:
            first = await exception_log.rebuild(
                session,
                _uuid(case_id),
                build_case(sales=[row("INV-1"), row("INV-1")]),
                phase=Phase.STANDALONE,
            )
            raised = next(f for f in first.exceptions if f.rule_id == "DUP-001")
            await exception_log.set_status(
                session, raised.id, status=ExceptionStatus.ACCEPTED, note="Reviewed.", actor="Sara"
            )
            after = await exception_log.rebuild(
                session, _uuid(case_id), build_case(sales=[row("INV-1")]), phase=Phase.STANDALONE
            )
            shown = {f.id for f in exception_log.for_display(after.exceptions)}
            assert raised.id in shown, "the auditor's work must not disappear"


def _uuid(value: str):
    import uuid

    return uuid.UUID(value)


class TestSignOff:
    """An open Critical blocks sign-off until the investigation has concluded something.

    Two different states reach the sign-off screen with Criticals on it, and
    they are not the same audit. One is a case nobody has read: the engine
    raised exceptions, no finding has been confirmed, and freezing that as a
    version would put an auditor's name behind a screen rather than behind a
    conclusion. That is refused, and no acknowledgement gets past it - the way
    through is a finding, or the exception itself.

    The other is an audit that reached a conclusion and did not answer
    everything. A confirmed finding is the auditor stating what the report will
    carry, and from there the Criticals still standing are theirs to weigh, the
    same as outstanding evidence is. They stop blocking and become a warning -
    counted, named, put back to the auditor before the finalize goes through,
    and written into the version that results.
    """

    @pytest.fixture
    async def with_criticals(self, client, case_id, pack):
        await _upload(client, case_id, "SALES_REGISTER", "sales.xlsx", pack.sales_register)
        await _confirm(client, case_id)
        body = await _log(client, case_id, phase=1)
        assert body["blocking"], "expected the demo register to raise a Critical"
        return case_id, body["blocking"]

    @pytest.fixture
    async def investigated_with_criticals(self, client, with_criticals):
        """The same case with a round run, so there is something to confirm."""
        case_id, blocking = with_criticals
        assert (
            await client.post(
                f"/api/cases/{case_id}/investigation/rounds", json={"trigger": "INITIAL"}
            )
        ).status_code == 201
        return case_id, blocking

    async def test_an_open_critical_blocks_finalizing(self, client, with_criticals):
        case_id, blocking = with_criticals
        outcome = (await client.get(f"/api/cases/{case_id}/investigation/outcome")).json()
        assert outcome["can_finalize"] is False
        assert outcome["blockers"], "the gate must name what is blocking"
        blocker = outcome["blockers"][0]
        assert blocker["code"] == "OPEN_CRITICAL_EXCEPTIONS"
        assert blocker["count"] == len(blocking)
        assert blocker["rule_ids"]

    async def test_the_gate_names_every_route_through_it(self, client, with_criticals):
        """A gate that lists two of the three ways past it sends the auditor to
        accept seventy-eight rows they could have concluded on instead."""
        case_id, _ = with_criticals
        outcome = (await client.get(f"/api/cases/{case_id}/investigation/outcome")).json()
        message = outcome["blockers"][0]["message"]
        assert "Confirm a finding" in message
        assert "resolved" in message
        assert "accept" in message

    async def test_acknowledging_warnings_does_not_get_past_a_blocker(self, client, with_criticals):
        case_id, _ = with_criticals
        response = await client.post(
            f"/api/cases/{case_id}/investigation/outcome/finalize",
            json={"finalized_by": "Auditor", "acknowledge_warnings": True},
        )
        body = response.json()
        assert body.get("finalized") is not True, body
        outcome = (await client.get(f"/api/cases/{case_id}/investigation/outcome")).json()
        assert outcome["status"] != "FINALIZED"

    async def test_one_confirmed_finding_opens_the_gate(self, client, investigated_with_criticals):
        """The auditor has concluded something. What is still open is theirs to weigh."""
        case_id, blocking = investigated_with_criticals
        await _confirm_a_finding(client, case_id)

        outcome = (await client.get(f"/api/cases/{case_id}/investigation/outcome")).json()
        assert outcome["blockers"] == []
        assert outcome["can_finalize"] is True

    async def test_what_blocked_becomes_a_warning_rather_than_disappearing(
        self, client, investigated_with_criticals
    ):
        """The exceptions did not go away. Only who decides about them changed."""
        case_id, blocking = investigated_with_criticals
        await _confirm_a_finding(client, case_id)

        outcome = (await client.get(f"/api/cases/{case_id}/investigation/outcome")).json()
        warning = next(w for w in outcome["warnings"] if w["code"] == "OPEN_CRITICAL_EXCEPTIONS")
        assert warning["count"] == len(blocking)
        assert "SAR" in warning["message"], "the figure at stake is still on screen"
        assert outcome["warnings"][0]["code"] == "OPEN_CRITICAL_EXCEPTIONS", (
            "buried under the softer warnings is the same as not shown"
        )

    async def test_finalizing_still_puts_them_to_the_auditor_first(self, client, investigated_with_criticals):
        """A warning is acknowledged, not skipped. The first attempt asks."""
        case_id, _ = investigated_with_criticals
        await _confirm_a_finding(client, case_id)

        asked = await client.post(
            f"/api/cases/{case_id}/investigation/outcome/finalize",
            json={"finalized_by": "Sara Al-Juhani"},
        )
        body = asked.json()
        assert body["finalized"] is False
        assert body["requires_confirmation"] is True
        assert "OPEN_CRITICAL_EXCEPTIONS" in [w["code"] for w in body["warnings"]]

        signed = await client.post(
            f"/api/cases/{case_id}/investigation/outcome/finalize",
            json={"finalized_by": "Sara Al-Juhani", "acknowledge_warnings": True},
        )
        assert signed.status_code == 201, signed.text
        assert signed.json()["finalized"] is True
        assert "OPEN_CRITICAL_EXCEPTIONS" in [w["code"] for w in signed.json()["unresolved"]]

    async def test_the_version_records_which_criticals_were_carried_open(
        self, client, session, investigated_with_criticals
    ):
        """ "Six were carried open" without saying which six leaves the next
        reader to go and guess at them."""
        from sqlalchemy import select

        from app.investigation.models import InvestigationOutcome

        case_id, blocking = investigated_with_criticals
        await _confirm_a_finding(client, case_id)
        signed = await client.post(
            f"/api/cases/{case_id}/investigation/outcome/finalize",
            json={"finalized_by": "Sara Al-Juhani", "acknowledge_warnings": True},
        )
        assert signed.status_code == 201, signed.text

        record = await session.scalar(
            select(InvestigationOutcome).where(InvestigationOutcome.case_id == _uuid(case_id))
        )
        carried = [o for o in record.overrides if o["basis"] == "CARRIED_OPEN"]
        assert len(carried) == len(blocking)
        assert {o["rule_id"] for o in carried} == {f["rule_id"] for f in blocking}
        assert all(o["accepted_by"] == "" for o in carried), (
            "nobody decided these, and the record must not imply somebody did"
        )

    async def test_an_unconfirmed_finding_is_not_a_conclusion(self, client, investigated_with_criticals):
        """A finding the auditor wrote as a question does not reach the report,
        so it cannot be what a sign-off stands on either."""
        case_id, _ = investigated_with_criticals
        response = await client.post(
            f"/api/cases/{case_id}/investigation/findings",
            json={
                "title": "Possible hospitality recovery",
                "statement": "Three dinners in November look like staff entertainment.",
                "status": "POTENTIAL_ISSUE",
            },
        )
        assert response.status_code == 201, response.text

        outcome = (await client.get(f"/api/cases/{case_id}/investigation/outcome")).json()
        assert outcome["blockers"], "a question is not a conclusion"
        assert outcome["can_finalize"] is False

    async def test_dealing_with_every_critical_clears_the_gate(self, client, with_criticals):
        case_id, blocking = with_criticals
        # Finalizing also needs a round to finalize; the gate is what is under
        # test, so the round is here to take the other reason off the table.
        assert (
            await client.post(
                f"/api/cases/{case_id}/investigation/rounds", json={"trigger": "INITIAL"}
            )
        ).status_code == 201

        blocked = (await client.get(f"/api/cases/{case_id}/investigation/outcome")).json()
        assert blocked["can_finalize"] is False, "a Critical must block even with a round run"

        for found in blocking:
            response = await client.patch(
                f"/api/cases/{case_id}/investigation/exceptions/{found['id']}",
                json={
                    "status": "ACCEPTED",
                    "owner": "Reem Al-Ghamdi",
                    "note": "Reviewed with the taxpayer; corrected in the next return.",
                },
            )
            assert response.status_code == 200, response.text

        outcome = (await client.get(f"/api/cases/{case_id}/investigation/outcome")).json()
        assert outcome["blockers"] == []
        assert outcome["can_finalize"] is True

    async def test_the_override_is_attributable(self, client, with_criticals):
        """An unattributed checkbox at the end is not a decision anyone can stand behind."""
        case_id, blocking = with_criticals
        first = blocking[0]
        await client.patch(
            f"/api/cases/{case_id}/investigation/exceptions/{first['id']}",
            json={"status": "ACCEPTED", "owner": "Reem Al-Ghamdi", "note": "Accepted on review."},
            headers={"x-goog-authenticated-user-email": "r.alghamdi@zatca.test"},
        )
        body = await _log(client, case_id, phase=1)
        accepted = next(f for f in body["exceptions"] if f["id"] == first["id"])
        assert accepted["resolved_by"] == "r.alghamdi@zatca.test"
        assert accepted["note"] == "Accepted on review."
        assert accepted["resolved_at"]


class TestDecidingAWholeIssue:
    """One judgement about a cause, written to every transaction under it.

    Accepting seventy-eight rows one at a time is data entry, not review, and
    the reason recorded would be the same seventy-eight times.
    """

    @pytest.fixture
    async def loaded(self, client, case_id, pack):
        await _upload(client, case_id, "SALES_REGISTER", "sales.xlsx", pack.sales_register)
        await _confirm(client, case_id)
        body = await _log(client, case_id, phase=1)
        assert body["issues"], "expected the demo register to raise something"
        return case_id, body

    async def test_the_log_is_far_shorter_read_as_issues(self, client, loaded):
        _, body = loaded
        assert len(body["issues"]) < body["counts"]["total"], (
            f"{body['counts']['total']} exceptions collapsed to only {len(body['issues'])}"
        )

    async def test_every_issue_carries_scale_and_a_real_example(self, client, loaded):
        _, body = loaded
        for issue in body["issues"]:
            assert issue["headline"]
            assert issue["example"], issue["rule_id"]
            assert issue["count"] >= 1
            assert len(issue["member_ids"]) == issue["count"]

    async def test_one_decision_settles_every_row_beneath_it(self, client, loaded):
        case_id, body = loaded
        issue = max(body["issues"], key=lambda i: i["count"])
        assert issue["count"] > 1, "need a grouped issue for this to mean anything"

        response = await client.patch(
            f"/api/cases/{case_id}/investigation/issues/{issue['key']}",
            json={
                "status": "ACCEPTED",
                "owner": "Reem Al-Ghamdi",
                "note": "Reviewed as one matter with the taxpayer.",
            },
        )
        assert response.status_code == 200, response.text
        decided = response.json()
        assert decided["status"] == "ACCEPTED"
        assert decided["open_count"] == 0

        after = await _log(client, case_id, phase=1)
        members = {m for m in issue["member_ids"]}
        for found in after["exceptions"]:
            if found["id"] in members:
                assert found["status"] == "ACCEPTED"
                assert found["note"] == "Reviewed as one matter with the taxpayer."

    async def test_accepting_an_issue_needs_a_reason_too(self, client, loaded):
        case_id, body = loaded
        issue = body["issues"][0]
        response = await client.patch(
            f"/api/cases/{case_id}/investigation/issues/{issue['key']}",
            json={"status": "ACCEPTED", "owner": "Reem Al-Ghamdi"},
        )
        assert response.status_code == 422, response.text

    async def test_an_unknown_issue_is_not_found(self, client, loaded):
        case_id, _ = loaded
        response = await client.patch(
            f"/api/cases/{case_id}/investigation/issues/NOPE-001|nothing",
            json={"status": "RESOLVED"},
        )
        assert response.status_code == 404

    async def test_settling_the_issue_clears_it_from_the_gate(self, client, loaded):
        """A Critical cause accepted once should stop blocking sign-off."""
        case_id, body = loaded
        critical = [i for i in body["issues"] if i["severity"] == "CRITICAL"]
        if not critical:
            pytest.skip("no Critical issue on this register in this build")
        for issue in critical:
            response = await client.patch(
                f"/api/cases/{case_id}/investigation/issues/{issue['key']}",
                json={"status": "ACCEPTED", "owner": "Reem", "note": "Accepted on review."},
            )
            assert response.status_code == 200, response.text
        after = await _log(client, case_id, phase=1)
        assert after["blocking"] == []
