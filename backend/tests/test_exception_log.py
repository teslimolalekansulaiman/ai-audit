"""The exception log over HTTP: what fired, what could not, and what survives a re-run.

The property under test is the one that makes the log usable over the days an
audit actually takes: an auditor's decision about an exception must survive the
rules being re-run, and a finding must not quietly disappear when a file is
replaced.
"""

import pytest

from app.demo.pack import generate_pack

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


async def _log(client, case_id, **params):
    response = await client.get(f"/api/cases/{case_id}/investigation/exceptions", params=params)
    assert response.status_code == 200, response.text
    return response.json()


@pytest.fixture
async def case_id(client, case_payload) -> str:
    response = await client.post("/api/cases", json=case_payload)
    assert response.status_code == 201, response.text
    return response.json()["id"]


@pytest.fixture(scope="session")
def pack():
    return generate_pack()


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
        )
        assert response.status_code == 200, response.text
        assert response.json()["status"] == "IN_PROGRESS"
        assert response.json()["owner"] == "Sara Al-Juhani"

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
        )
        assert response.status_code == 200, response.text
        assert response.json()["resolved_by"] == "Sara Al-Juhani"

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
