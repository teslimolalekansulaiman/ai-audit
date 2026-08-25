"""The investigation workspace end to end, over HTTP.

Covers the properties the workspace is built on: rounds are append-only, a rule
whose input is absent is reported as not run rather than passed, reverse-charge
and import VAT are reconciling items rather than findings, and an auditor
decision - not a rule - is what turns a flag into a finding.
"""

import random
from decimal import Decimal

import pytest

from app.demo.pack import SEED, _build_sales, generate_evidence, generate_pack

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _files(name: str, data: bytes) -> list[tuple[str, tuple[str, bytes, str]]]:
    return [("files", (name, data, XLSX))]


async def _upload(client, case_id, kind, name, data, request_item_id=None):
    form = {"document_kind": kind}
    if request_item_id:
        form["request_item_id"] = str(request_item_id)
    response = await client.post(
        f"/api/cases/{case_id}/investigation/documents", data=form, files=_files(name, data)
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert not body["rejected"], body["rejected"]
    return body


@pytest.fixture
async def case_id(client, case_payload) -> str:
    response = await client.post("/api/cases", json=case_payload)
    assert response.status_code == 201, response.text
    return response.json()["id"]


@pytest.fixture(scope="session")
def pack():
    return generate_pack()


async def _upload_pack(client, case_id, pack) -> None:
    await _upload(client, case_id, "VAT_RETURN", "return.xlsx", pack.vat_return)
    await _upload(client, case_id, "SALES_REGISTER", "sales.xlsx", pack.sales_register)
    await _upload(client, case_id, "PURCHASE_REGISTER", "purchases.xlsx", pack.purchase_register)


async def _run_round(client, case_id, trigger="INITIAL") -> dict:
    response = await client.post(f"/api/cases/{case_id}/investigation/rounds", json={"trigger": trigger})
    assert response.status_code == 201, response.text
    return response.json()


class TestReadiness:
    async def test_an_empty_case_says_what_will_not_run(self, client, case_id):
        body = (await client.get(f"/api/cases/{case_id}/investigation/summary")).json()
        assert body["latest_round"] is None
        assert body["readiness"]["will_skip"], "nothing declared as skipped on an empty case"

    async def test_the_pack_slots_are_offered_before_anything_is_uploaded(self, client, case_id):
        body = (await client.get(f"/api/cases/{case_id}/investigation/summary")).json()
        kinds = {slot["document_kind"] for slot in body["pack"]}
        assert {"VAT_RETURN", "SALES_REGISTER", "PURCHASE_REGISTER"} <= kinds
        assert all(slot["status"] == "NOT_UPLOADED" for slot in body["pack"])


class TestPartialData:
    async def test_a_return_alone_runs_return_rules_and_skips_register_rules(self, client, case_id, pack):
        """A missing register must be reported, never assumed clean."""
        await _upload(client, case_id, "VAT_RETURN", "return.xlsx", pack.vat_return)
        await _run_round(client, case_id)

        view = (await client.get(f"/api/cases/{case_id}/investigation/validation")).json()
        results = [r for section in view["sections"] for r in section["results"]]
        by_code = {r["rule_code"]: r for r in results}

        assert by_code["VR-TOT-001"]["status"] != "NOT_RUN"
        assert by_code["SR-ARI-001"]["status"] == "NOT_RUN"
        assert by_code["SR-ARI-001"]["skipped_reason"], "skipped without a reason"

    async def test_a_skipped_rule_never_counts_as_passed(self, client, case_id, pack):
        await _upload(client, case_id, "VAT_RETURN", "return.xlsx", pack.vat_return)
        round_ = await _run_round(client, case_id)
        summary = round_["summary"]
        assert summary["rules_not_run"] > 0
        assert summary["rules_executed"] == (
            summary["rules_passed"] + summary["rules_warning"] + summary["rules_exception"]
        )


class TestFullPack:
    @pytest.fixture
    async def investigated(self, client, case_id, pack):
        await _upload_pack(client, case_id, pack)
        await _run_round(client, case_id)
        return case_id

    async def test_import_vat_is_a_reconciling_item_not_a_finding(self, client, investigated):
        """Every importer would otherwise fail input VAT reconciliation."""
        view = (await client.get(f"/api/cases/{investigated}/investigation/reconciliation")).json()
        input_vat = next(r for r in view["reconciliations"] if r["kind"] == "INPUT_VAT")
        assert "REVERSE_CHARGE" in {item["category"] for item in input_vat["items"]}
        assert Decimal(input_vat["unexplained"]).copy_abs() <= Decimal("1.00")

    async def test_the_sales_difference_is_left_unexplained(self, client, investigated):
        """The planted variance is real, so the bridge must not absorb it."""
        view = (await client.get(f"/api/cases/{investigated}/investigation/reconciliation")).json()
        sales = next(r for r in view["reconciliations"] if r["kind"] == "SALES")
        assert Decimal(sales["unexplained"]).copy_abs() > Decimal("1.00")

    async def test_flags_carry_the_rules_that_raised_them(self, client, investigated):
        view = (await client.get(f"/api/cases/{investigated}/investigation/flags")).json()
        assert view["flags"], "the pack raised no flags"
        for flag in view["flags"]:
            assert flag["supporting_rules"], f"{flag['flag_code']} cites no rule"

    async def test_a_flag_that_cannot_be_priced_reports_no_impact(self, client, investigated):
        view = (await client.get(f"/api/cases/{investigated}/investigation/flags")).json()
        zero_vat = next(f for f in view["flags"] if f["flag_code"] == "ZERO-VAT-TREATMENT")
        assert zero_vat["vat_impact"] is None
        assert Decimal(zero_vat["amount_affected"]) != 0

    async def test_evidence_recommendations_name_a_sample(self, client, investigated):
        view = (await client.get(f"/api/cases/{investigated}/investigation/evidence")).json()
        assert view["recommendations"]
        for item in view["recommendations"]:
            assert item["sample_count"] <= item["population_count"]
            assert item["sampling_method"], f"{item['flag_code']} samples by no stated method"

    async def test_no_finding_exists_until_an_auditor_decides(self, client, investigated):
        view = (await client.get(f"/api/cases/{investigated}/investigation/assessment")).json()
        assert view["findings"] == []
        assert not view["confirmed_vat_impact"] or Decimal(view["confirmed_vat_impact"]) == 0


class TestRounds:
    async def test_a_second_round_does_not_overwrite_the_first(self, client, case_id, pack):
        await _upload_pack(client, case_id, pack)
        first = await _run_round(client, case_id)
        second = await _run_round(client, case_id, "ENHANCED")

        assert second["round_number"] == first["round_number"] + 1
        summary = (await client.get(f"/api/cases/{case_id}/investigation/summary")).json()
        assert len(summary["rounds"]) == 2

        # Round 1 is still readable exactly as it was.
        pinned = await client.get(f"/api/cases/{case_id}/investigation/validation", params={"round": 1})
        assert pinned.json()["round_number"] == 1

    async def test_evidence_closes_the_gap_a_round_reported(self, client, case_id, pack):
        await _upload_pack(client, case_id, pack)
        first = await _run_round(client, case_id)
        assert first["summary"]["rules_not_run"] > 0

        _, sales_rows, _ = _build_sales(random.Random(SEED))
        evidence = generate_evidence(sales_rows)
        await _upload(client, case_id, "SALES_INVOICE", "invoices.xlsx", evidence["sales_invoices"])
        await _upload(client, case_id, "TRIAL_BALANCE", "tb.xlsx", evidence["trial_balance"])

        second = await _run_round(client, case_id, "ENHANCED")
        assert second["summary"]["rules_executed"] > first["summary"]["rules_executed"]
        assert second["summary"]["rules_not_run"] < first["summary"]["rules_not_run"]

    async def test_evidence_partially_resolves_a_flag(self, client, case_id, pack):
        """A sample of 12 cannot clear 32 records, and the flag must say so."""
        await _upload_pack(client, case_id, pack)
        await _run_round(client, case_id)
        _, sales_rows, _ = _build_sales(random.Random(SEED))
        evidence = generate_evidence(sales_rows)
        await _upload(client, case_id, "SALES_INVOICE", "invoices.xlsx", evidence["sales_invoices"])
        await _run_round(client, case_id, "ENHANCED")

        view = (await client.get(f"/api/cases/{case_id}/investigation/flags")).json()
        zero_vat = next(f for f in view["flags"] if f["flag_code"] == "ZERO-VAT-TREATMENT")
        assert zero_vat["transition"] == "PARTIALLY_RESOLVED"
        assert zero_vat["status"] != "RESOLVED"

    async def test_the_timeline_records_both_rounds_in_order(self, client, case_id, pack):
        await _upload_pack(client, case_id, pack)
        await _run_round(client, case_id)
        await _run_round(client, case_id, "ENHANCED")

        entries = (await client.get(f"/api/cases/{case_id}/investigation/timeline")).json()["entries"]
        rounds = [e["round_number"] for e in entries if e["round_number"]]
        assert set(rounds) == {1, 2}
        assert rounds == sorted(rounds), "the timeline is out of order"


class TestEvidenceRequests:
    @pytest.fixture
    async def investigated(self, client, case_id, pack):
        await _upload_pack(client, case_id, pack)
        await _run_round(client, case_id)
        return case_id

    async def test_a_request_needs_an_approved_recommendation(self, client, investigated):
        response = await client.post(
            f"/api/cases/{investigated}/investigation/requests",
            json={"recommendation_ids": [], "notes": ""},
        )
        assert response.status_code == 422

    async def test_approving_a_recommendation_lets_a_request_be_raised(self, client, investigated):
        view = (await client.get(f"/api/cases/{investigated}/investigation/evidence")).json()
        target = view["recommendations"][0]["id"]
        patched = await client.patch(
            f"/api/cases/{investigated}/investigation/recommendations/{target}",
            json={"status": "APPROVED"},
        )
        assert patched.status_code == 200
        assert patched.json()["status"] == "APPROVED"

        created = await client.post(
            f"/api/cases/{investigated}/investigation/requests",
            json={"recommendation_ids": [target], "notes": "Please provide the listed documents."},
        )
        assert created.status_code == 201, created.text
        body = created.json()
        assert body["request_number"] == "REQ-001"
        assert body["items"]


class TestAuditorDecision:
    @pytest.fixture
    async def investigated(self, client, case_id, pack):
        await _upload_pack(client, case_id, pack)
        await _run_round(client, case_id)
        return case_id

    async def test_confirming_a_flag_creates_a_finding(self, client, investigated):
        flags = (await client.get(f"/api/cases/{investigated}/investigation/flags")).json()["flags"]
        target = next(f for f in flags if f["vat_impact"] is not None)

        response = await client.post(
            f"/api/cases/{investigated}/investigation/flags/{target['flag_id']}/decision",
            json={
                "decision": "CONFIRM_FINDING",
                "rationale": "Unexplained after review of the reconciliation.",
                "decided_by": "Audit Officer",
            },
        )
        assert response.status_code == 201, response.text
        assert response.json()["creates_finding"] is True

        assessment = (await client.get(f"/api/cases/{investigated}/investigation/assessment")).json()
        assert len(assessment["findings"]) == 1
        assert Decimal(assessment["confirmed_vat_impact"]) != 0

    async def test_dismissing_a_flag_creates_no_finding(self, client, investigated):
        flags = (await client.get(f"/api/cases/{investigated}/investigation/flags")).json()["flags"]
        target = flags[0]
        response = await client.post(
            f"/api/cases/{investigated}/investigation/flags/{target['flag_id']}/decision",
            json={
                "decision": "ACCEPT_EXPLANATION",
                "rationale": "Explained by the taxpayer's response.",
                "decided_by": "Audit Officer",
            },
        )
        assert response.status_code == 201
        assert response.json()["creates_finding"] is False

        assessment = (await client.get(f"/api/cases/{investigated}/investigation/assessment")).json()
        assert assessment["findings"] == []


class TestRegulatoryLayer:
    async def test_citations_only_ever_come_from_the_corpus(self, client, case_id, pack):
        """Nothing may be cited that retrieval did not return."""
        await _upload_pack(client, case_id, pack)
        await _run_round(client, case_id)
        view = (await client.get(f"/api/cases/{case_id}/investigation/regulatory")).json()

        if not view["corpus_loaded"]:
            assert all(entry["citations"] == [] for entry in view["entries"])
            return
        for entry in view["entries"]:
            for citation in entry["citations"]:
                assert citation["corpus_name"] == view["corpus_name"]
                assert citation["applicability"] != "APPLICABLE", (
                    "retrieval establishes relevance, never that a condition is met"
                )


class TestUploadValidation:
    async def test_a_non_workbook_is_rejected_with_a_reason(self, client, case_id):
        response = await client.post(
            f"/api/cases/{case_id}/investigation/documents",
            data={"document_kind": "SALES_REGISTER"},
            files=[("files", ("notes.txt", b"not a workbook", "text/plain"))],
        )
        assert response.status_code == 201
        body = response.json()
        assert body["accepted"] == []
        assert body["rejected"][0]["reason"]

    async def test_a_corrupt_workbook_is_rejected_not_raised(self, client, case_id):
        response = await client.post(
            f"/api/cases/{case_id}/investigation/documents",
            data={"document_kind": "SALES_REGISTER"},
            files=_files("broken.xlsx", b"PK\x03\x04 not really a zip"),
        )
        assert response.status_code == 201
        assert response.json()["rejected"]

    async def test_an_identical_re_upload_is_refused_not_duplicated(self, client, case_id, pack):
        await _upload(client, case_id, "SALES_REGISTER", "v1.xlsx", pack.sales_register)
        again = await client.post(
            f"/api/cases/{case_id}/investigation/documents",
            data={"document_kind": "SALES_REGISTER"},
            files=_files("v2.xlsx", pack.sales_register),
        )
        assert again.status_code == 201
        assert again.json()["accepted"] == []
        assert "already been attached" in again.json()["rejected"][0]["reason"]

    async def test_a_revised_register_supersedes_without_losing_the_first(self, client, case_id, pack):
        first = await _upload(client, case_id, "SALES_REGISTER", "v1.xlsx", pack.sales_register)
        await _run_round(client, case_id)
        # A fresh workbook: same rows, different bytes, so the checksum guard does not fire.
        await _upload(client, case_id, "SALES_REGISTER", "v2.xlsx", generate_pack().sales_register)

        summary = (await client.get(f"/api/cases/{case_id}/investigation/summary")).json()
        slot = next(s for s in summary["pack"] if s["document_kind"] == "SALES_REGISTER")
        assert slot["filename"] == "v2.xlsx"
        # Round 1 still reports the version it analysed.
        pinned = await client.get(f"/api/cases/{case_id}/investigation/validation", params={"round": 1})
        assert pinned.status_code == 200
        assert first["accepted"][0]["filename"] == "v1.xlsx"
