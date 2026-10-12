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


@pytest.fixture(scope="session")
def answers():
    """Workbooks for answering a request item with, keyed by what they are.

    Keyed rather than ordered, because these used to be a list indexed by the
    position of the request item - which sent the sales invoices against the
    trial balance item and the trial balance against the invoices one. Every
    test passed anyway, since arrival alone closed a request, and that is
    exactly the defect §6 exists to remove. A list cannot express "answer this
    item with the document it asked for"; a mapping can.

    The pack's own bytes cannot be reused: attaching identical contents twice
    to one case is refused by the checksum guard, which is the point of it.
    """
    _, rows, _ = _build_sales(random.Random(SEED))
    documents = generate_evidence(rows)
    return {
        "SALES_INVOICE": documents["sales_invoices"],
        "TRIAL_BALANCE": documents["trial_balance"],
    }


async def _confirm_sheets(client, case_id) -> dict:
    """Accepts the detected kind for every sheet still awaiting one."""
    response = await client.post(f"/api/cases/{case_id}/investigation/documents/sheets/confirm", json={})
    assert response.status_code == 200, response.text
    return response.json()


async def _upload_pack(client, case_id, pack) -> None:
    await _upload(client, case_id, "VAT_RETURN", "return.xlsx", pack.vat_return)
    await _upload(client, case_id, "SALES_REGISTER", "sales.xlsx", pack.sales_register)
    await _upload(client, case_id, "PURCHASE_REGISTER", "purchases.xlsx", pack.purchase_register)


def _sheet(name: str, rows: list[list]) -> bytes:
    """A one-sheet workbook, for the shapes the demo pack does not produce."""
    from io import BytesIO

    from openpyxl import Workbook

    book = Workbook()
    book.remove(book.active)
    sheet = book.create_sheet(name)
    for row in rows:
        sheet.append(row)
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def _merge_sheets(books: list[tuple[str, bytes]]) -> bytes:
    """One workbook holding each of these as a tab, the way an accountant sends it."""
    from io import BytesIO

    from openpyxl import Workbook, load_workbook

    merged = Workbook()
    merged.remove(merged.active)
    for name, data in books:
        source = load_workbook(BytesIO(data), read_only=True, data_only=True)
        target = merged.create_sheet(name)
        for row in source.worksheets[0].iter_rows(values_only=True):
            target.append(list(row))
        source.close()
    buffer = BytesIO()
    merged.save(buffer)
    return buffer.getvalue()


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


class TestWhatTheReturnSlotReports:
    """A return is summarised by its own boxes, not by one value and one tax."""

    async def test_the_totals_and_the_computation_are_reported(self, client, case_id, pack):
        await _upload(client, case_id, "VAT_RETURN", "return.xlsx", pack.vat_return)

        body = (await client.get(f"/api/cases/{case_id}/investigation/summary")).json()
        slot = next(s for s in body["pack"] if s["document_kind"] == "VAT_RETURN")

        assert [box["code"] for box in slot["return_boxes"]] == ["6", "12", "13", "14", "15", "16"]

    async def test_a_sales_total_carries_both_a_value_and_its_tax(self, client, case_id, pack):
        await _upload(client, case_id, "VAT_RETURN", "return.xlsx", pack.vat_return)

        body = (await client.get(f"/api/cases/{case_id}/investigation/summary")).json()
        slot = next(s for s in body["pack"] if s["document_kind"] == "VAT_RETURN")
        total_sales = next(box for box in slot["return_boxes"] if box["code"] == "6")

        assert total_sales["amount"] is not None
        assert total_sales["vat"] is not None

    async def test_a_computation_box_carries_a_tax_figure_and_no_value(self, client, case_id, pack):
        """Box 16 is a net position. A value against it would be invented."""
        await _upload(client, case_id, "VAT_RETURN", "return.xlsx", pack.vat_return)

        body = (await client.get(f"/api/cases/{case_id}/investigation/summary")).json()
        slot = next(s for s in body["pack"] if s["document_kind"] == "VAT_RETURN")
        net = next(box for box in slot["return_boxes"] if box["code"] == "16")

        assert net["amount"] is None
        assert net["vat"] is not None

    async def test_a_register_slot_reports_no_boxes(self, client, case_id, pack):
        """Boxes belong to the return; a register has none to report."""
        await _upload(client, case_id, "SALES_REGISTER", "sales.xlsx", pack.sales_register)

        body = (await client.get(f"/api/cases/{case_id}/investigation/summary")).json()
        slot = next(s for s in body["pack"] if s["document_kind"] == "SALES_REGISTER")

        assert slot["return_boxes"] == []


class TestPartialData:
    async def test_a_return_alone_skips_the_register_rules(self, client, case_id, pack):
        """A missing register must be reported, never assumed clean.

        And what needs only the return runs on the return alone: its totals
        against their lines, each line's tax against its rate, the tax due
        against its parts. Those run as checks of the copy - a return that does
        not add up is a question about the file the auditor was given, not a
        finding about what was filed - and none of them declines for want of a
        register it never reads. The register rules decline rather than pass.
        """
        await _upload(client, case_id, "VAT_RETURN", "return.xlsx", pack.vat_return)
        await _run_round(client, case_id)

        view = (await client.get(f"/api/cases/{case_id}/investigation/validation")).json()
        results = [r for section in view["sections"] for r in section["results"]]
        by_code = {r["rule_code"]: r for r in results}

        own = ("VR-TOT-001", "VR-TOT-002", "VR-RAT-001", "VR-DUE-001")
        assert all(code in by_code for code in own), "the return's own arithmetic did not run"
        assert not [code for code in own if by_code[code]["status"] == "NOT_RUN"], (
            "a check that reads only the return declined on a case holding the return"
        )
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
            # A flag raised by a comparison no rule measures cites that
            # comparison instead, and says so on the row.
            assert flag["supporting_rules"] or "Reconciliation" in flag["found_by"], (
                f"{flag['flag_code']} cites no rule and no comparison"
            )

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

    async def test_the_created_request_is_then_on_the_evidence_view(self, client, investigated):
        """What the screen the button lives on actually renders.

        The plan and the requests are different things, and nothing else on
        that panel changes when a request is created - the recommendation stays
        approved and the cards re-render identically. If the request does not
        come back on the view, pressing the button is indistinguishable from
        pressing a dead one.
        """
        view = (await client.get(f"/api/cases/{investigated}/investigation/evidence")).json()
        assert view["requests"] == []

        target = view["recommendations"][0]["id"]
        await client.patch(
            f"/api/cases/{investigated}/investigation/recommendations/{target}",
            json={"status": "APPROVED"},
        )
        await client.post(
            f"/api/cases/{investigated}/investigation/requests",
            json={"recommendation_ids": [target], "notes": ""},
        )

        after = (await client.get(f"/api/cases/{investigated}/investigation/evidence")).json()
        assert [r["request_number"] for r in after["requests"]] == ["REQ-001"]
        assert after["requests"][0]["status"] == "DRAFT"

    async def test_the_requests_a_case_holds_do_not_depend_on_a_round(self, session, client, investigated):
        """The two halves of the evidence view are scoped differently.

        A recommendation belongs to the round that proposed it. A request is a
        record of what was asked, and reading it needs no round at all. They
        were being fetched as one thing, so the view returned no requests
        whenever no round resolved - and the endpoint that had just created one
        then could not read it back, which surfaced as a bare StopIteration and
        an unexplained 500.

        Not reachable from the workspace today: clearing the analysis deletes
        the requests too, deliberately. This pins the scoping so it stays that
        way rather than waiting for a path that does reach it.
        """
        import uuid as _uuid

        from app.investigation.service import _requests_view

        view = (await client.get(f"/api/cases/{investigated}/investigation/evidence")).json()
        target = view["recommendations"][0]["id"]
        await client.patch(
            f"/api/cases/{investigated}/investigation/recommendations/{target}",
            json={"status": "APPROVED"},
        )
        await client.post(
            f"/api/cases/{investigated}/investigation/requests",
            json={"recommendation_ids": [target], "notes": ""},
        )

        found = await _requests_view(session, _uuid.UUID(investigated))
        assert [r.request_number for r in found] == ["REQ-001"]
        assert found[0].items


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

    async def test_a_finding_is_not_founded_on_whatever_ranked_first(self, client, investigated):
        """A confirmed finding used to carry the top-scoring retrieved passages
        as its legal basis, and to pass them on to the taxpayer's letter.

        Nobody chose them. Until a reviewed mapping says which article founds
        this finding, the basis must be empty and left for the auditor - an
        empty field they have to fill is honest, and a plausible article nobody
        selected is not.
        """
        flags = (await client.get(f"/api/cases/{investigated}/investigation/flags")).json()["flags"]
        target = flags[0]
        await client.post(
            f"/api/cases/{investigated}/investigation/flags/{target['flag_id']}/decision",
            json={
                "decision": "CONFIRM_FINDING",
                "rationale": "Unexplained after review.",
                "decided_by": "Audit Officer",
            },
        )

        outcome = (await client.get(f"/api/cases/{investigated}/investigation/outcome")).json()
        finding = outcome["findings"][0]
        assert finding["regulatory_reference"] == ""

        # And it stays the auditor's to write, so an empty basis is a field to
        # fill rather than a dead end.
        update = await client.patch(
            f"/api/cases/{investigated}/investigation/findings/{finding['id']}",
            json={"regulatory_reference": "VAT Implementing Regulations, Article 00"},
        )
        assert update.status_code == 200, update.text
        assert update.json()["regulatory_reference"] == "VAT Implementing Regulations, Article 00"

        # Retrieval is untouched and keeps its own job - showing an auditor what
        # a passage says. It simply no longer decides. Covered by
        # TestRegulatoryLayer, which runs with a corpus loaded.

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

    async def test_a_second_register_adds_to_the_population(self, client, case_id, pack):
        """Two registers of a kind are one population, not a replacement.

        A year of trading routinely arrives as one file per quarter. Reading
        only the last one would silently drop the rest of the year.
        """
        await _upload(client, case_id, "SALES_REGISTER", "q1.xlsx", pack.sales_register)
        one = (await client.get(f"/api/cases/{case_id}/investigation/summary")).json()
        alone = next(s for s in one["pack"] if s["document_kind"] == "SALES_REGISTER")

        await _run_round(client, case_id)
        # A fresh workbook: same rows, different bytes, so the checksum guard does not fire.
        await _upload(client, case_id, "SALES_REGISTER", "q2.xlsx", generate_pack().sales_register)

        summary = (await client.get(f"/api/cases/{case_id}/investigation/summary")).json()
        slot = next(s for s in summary["pack"] if s["document_kind"] == "SALES_REGISTER")
        assert [sheet["filename"] for sheet in slot["sheets"]] == ["q1.xlsx", "q2.xlsx"]
        assert slot["invoice_count"] == alone["invoice_count"] * 2
        assert Decimal(slot["total_vat"]) == Decimal(alone["total_vat"]) * 2

        # Every figure stays traceable to the file it came from.
        contributed = [sheet["parsed_rows"] for sheet in slot["sheets"]]
        assert contributed == [alone["invoice_count"], alone["invoice_count"]]
        assert sum(contributed) == slot["invoice_count"]

        # Round 1 still reports the version it analysed.
        pinned = await client.get(f"/api/cases/{case_id}/investigation/validation", params={"round": 1})
        assert pinned.status_code == 200

    async def test_detaching_a_workbook_rebuilds_without_it(self, client, case_id, pack):
        first = await _upload(client, case_id, "SALES_REGISTER", "q1.xlsx", pack.sales_register)
        await _upload(client, case_id, "SALES_REGISTER", "q2.xlsx", generate_pack().sales_register)
        document_id = first["accepted"][0]["id"]

        removed = await client.delete(f"/api/cases/{case_id}/investigation/documents/{document_id}")
        assert removed.status_code == 200, removed.text
        assert removed.json()["detached"] == "q1.xlsx"

        summary = (await client.get(f"/api/cases/{case_id}/investigation/summary")).json()
        slot = next(s for s in summary["pack"] if s["document_kind"] == "SALES_REGISTER")
        assert [sheet["filename"] for sheet in slot["sheets"]] == ["q2.xlsx"]


class TestAnOpenPack:
    """Whatever the auditor has, in whatever shape it arrived in."""

    async def test_an_unlabelled_workbook_is_classified_sheet_by_sheet(self, client, case_id, pack):
        """No kind is stated, so the engine works out what each file holds."""
        response = await client.post(
            f"/api/cases/{case_id}/investigation/documents",
            files=[
                ("files", ("mystery-a.xlsx", pack.vat_return, XLSX)),
                ("files", ("mystery-b.xlsx", pack.sales_register, XLSX)),
                ("files", ("mystery-c.xlsx", pack.purchase_register, XLSX)),
            ],
        )
        assert response.status_code == 201, response.text
        body = response.json()
        assert not body["rejected"], body["rejected"]

        found = {entry["filename"]: entry["document_kind"] for entry in body["detected"]}
        assert found == {
            "mystery-a.xlsx": "VAT_RETURN",
            "mystery-b.xlsx": "SALES_REGISTER",
            "mystery-c.xlsx": "PURCHASE_REGISTER",
        }
        # Every detection says what it matched on, so nothing is taken on trust.
        assert all(entry["reason"] for entry in body["detected"])

        # Read, named and shown - and analysed by nothing until someone accepts
        # the reading, which is what the readiness line now says.
        summary = (await client.get(f"/api/cases/{case_id}/investigation/summary")).json()
        assert summary["readiness"]["can_run"] is False
        assert summary["unassigned"] == []

        await _confirm_sheets(client, case_id)
        summary = (await client.get(f"/api/cases/{case_id}/investigation/summary")).json()
        assert summary["readiness"]["can_run"] is True

    async def test_one_workbook_can_carry_the_whole_pack(self, client, case_id, pack):
        """Three tabs of one file: reading only the first would drop two."""
        workbook = _merge_sheets(
            [
                ("VAT Return", pack.vat_return),
                ("Sales Register", pack.sales_register),
                ("Purchase Register", pack.purchase_register),
            ]
        )
        response = await client.post(
            f"/api/cases/{case_id}/investigation/documents",
            files=_files("everything.xlsx", workbook),
        )
        assert response.status_code == 201, response.text

        summary = (await client.get(f"/api/cases/{case_id}/investigation/summary")).json()
        held = {slot["document_kind"]: slot for slot in summary["pack"] if slot["sheets"]}
        assert set(held) == {"VAT_RETURN", "SALES_REGISTER", "PURCHASE_REGISTER"}

        # Detected, shown, and analysed by nothing: a reading is a proposal, and
        # until someone accepts it the population is empty rather than assumed.
        assert held["SALES_REGISTER"]["invoice_count"] is None
        assert all(not sheet["confirmed"] for slot in held.values() for sheet in slot["sheets"])

        accepted = await _confirm_sheets(client, case_id)
        assert accepted["confirmed"] == 3
        assert accepted["needs_attention"] == []

        summary = (await client.get(f"/api/cases/{case_id}/investigation/summary")).json()
        held = {slot["document_kind"]: slot for slot in summary["pack"] if slot["sheets"]}
        assert held["SALES_REGISTER"]["invoice_count"] > 0

        # One file, three sheets, three datasets - and the round runs on them.
        round_ = await _run_round(client, case_id)
        assert round_["summary"]["rules_executed"] > 0

    async def test_a_ledger_the_engine_has_no_rules_for_is_still_attached(self, client, case_id):
        """Turning nothing away is the point; saying what will be analysed is
        the honesty that goes with it."""
        book = _sheet("Contracts", [["Contract"], ["Party", "Value"], ["Acme", 100]])
        response = await client.post(
            f"/api/cases/{case_id}/investigation/documents",
            data={"document_kind": "CONTRACT"},
            files=_files("contracts.xlsx", book),
        )
        assert response.status_code == 201, response.text

        summary = (await client.get(f"/api/cases/{case_id}/investigation/summary")).json()
        slot = next(s for s in summary["pack"] if s["document_kind"] == "CONTRACT")
        assert slot["analysed"] is False
        assert [sheet["filename"] for sheet in slot["sheets"]] == ["contracts.xlsx"]

    async def test_an_undecidable_sheet_is_left_for_the_auditor(self, client, case_id):
        """A register naming neither customer nor supplier decides output VAT
        against input VAT. That is not a coin the engine may toss."""
        headers = ["Invoice No", "Date", "Tax ID", "Name", "Amount Excl VAT", "VAT Amount", "Total"]
        rows = [[f"X-{i}", "2025-02-01", "300000000000003", "Someone", 100, 15, 115] for i in range(6)]
        book = _sheet("Ledger", [["Ledger"], [], headers, *rows])

        response = await client.post(
            f"/api/cases/{case_id}/investigation/documents", files=_files("ledger.xlsx", book)
        )
        assert response.status_code == 201, response.text
        assert response.json()["detected"][0]["document_kind"] is None

        summary = (await client.get(f"/api/cases/{case_id}/investigation/summary")).json()
        assert len(summary["unassigned"]) == 1
        pending = summary["unassigned"][0]
        assert "Choose which it is" in pending["detection_reason"]
        assert {alt["document_kind"] for alt in pending["alternatives"]} >= {"PURCHASE_REGISTER"}
        assert summary["readiness"]["unassigned"] == 1

        # The auditor settles it, and the dataset is built on their word.
        assigned = await client.patch(
            f"/api/cases/{case_id}/investigation/documents/sheets/{pending['id']}",
            json={"document_kind": "SALES_REGISTER"},
        )
        assert assigned.status_code == 200, assigned.text
        assert assigned.json()["datasets"][0]["row_count"] == 6

        summary = (await client.get(f"/api/cases/{case_id}/investigation/summary")).json()
        assert summary["unassigned"] == []
        slot = next(s for s in summary["pack"] if s["document_kind"] == "SALES_REGISTER")
        assert slot["sheets"][0]["assigned_by"] == "AUDITOR_CONFIRMED"
        # The engine's own reading is kept beside it rather than overwritten.
        assert slot["sheets"][0]["detected_kind"] is None

    async def test_a_stated_kind_that_contradicts_the_engine_is_not_taken_on_trust(
        self, client, case_id, pack
    ):
        """A file arriving labelled as something the engine reads differently.

        Every upload from the second round onwards answers a request item, and a
        request item supplies the kind. So a mislabelled file is not an exotic
        case here, it is the ordinary path with one wrong value on it - and the
        cost is the whole population: sales invoices summed as purchases put
        every input VAT figure on the wrong side of the business.

        The engine has already read the sheet by this point. Where its reading
        contradicts the label, that is a disagreement between two sources and
        not a fact, so it is held for a person exactly as a near-tie is.
        """
        response = await client.post(
            f"/api/cases/{case_id}/investigation/documents",
            data={"document_kind": "PURCHASE_REGISTER"},
            files=_files("sales-register.xlsx", pack.sales_register),
        )
        assert response.status_code == 201, response.text
        detected = response.json()["detected"][0]

        # Nothing is filed on a label the engine disagrees with.
        assert detected["document_kind"] is None

        # The confidence and the reason describe what was *detected*. Reporting
        # them beside the stated kind would assert the engine was certain of a
        # reading it never made.
        assert detected["detected_kind"] == "SALES_REGISTER"
        assert "customer" in detected["reason"]

        summary = (await client.get(f"/api/cases/{case_id}/investigation/summary")).json()

        # The sheet waits, naming both readings, and no purchase population was
        # built from it.
        assert len(summary["unassigned"]) == 1
        pending = summary["unassigned"][0]
        assert pending["detected_kind"] == "SALES_REGISTER"
        assert {alt["document_kind"] for alt in pending["alternatives"]} >= {"PURCHASE_REGISTER"}

        purchases = [s for s in summary["pack"] if s["document_kind"] == "PURCHASE_REGISTER"]
        assert all(not slot["sheets"] for slot in purchases)

    async def test_a_kind_nobody_chose_is_not_recorded_as_auditor_confirmed(self, client, case_id, pack):
        """AUDITOR_CONFIRMED has to mean an auditor confirmed it.

        The distinction the case file has to keep is between a judgement someone
        made and a reading the engine offered. Selecting the type on upload is
        the former - it is the auditor saying what the file is, which is the
        whole point of asking - so it confirms. A detection is the latter: it is
        recorded with its reason, feeds nothing, and waits.
        """
        chosen = _sheet("Contracts", [["Contract"], ["Party", "Value"], ["Acme", 100]])
        await client.post(
            f"/api/cases/{case_id}/investigation/documents",
            data={"document_kind": "CONTRACT"},
            files=_files("contracts.xlsx", chosen),
        )
        await client.post(
            f"/api/cases/{case_id}/investigation/documents",
            files=_files("mystery.xlsx", pack.sales_register),
        )

        summary = (await client.get(f"/api/cases/{case_id}/investigation/summary")).json()
        stated = next(s for s in summary["pack"] if s["document_kind"] == "CONTRACT")["sheets"][0]
        assert stated["assigned_by"] == "AUDITOR_CONFIRMED"
        assert stated["confirmed"] is True

        detected = next(s for s in summary["pack"] if s["document_kind"] == "SALES_REGISTER")["sheets"][0]
        assert detected["assigned_by"] == "SYSTEM_PROPOSED"
        assert detected["confirmed"] is False
        assert detected["detection_reason"]

    async def test_the_auditor_can_move_a_sheet_to_another_kind(self, client, case_id, pack):
        """Moving a sheet the engine filed, which is the ordinary correction.

        This used to begin by uploading the purchase register labelled as sales
        and relying on the label being taken at its word. It no longer is - such
        a file is held rather than filed - so the sheet is landed the way a real
        one lands, on the engine's own reading, and then moved.
        """
        await _upload(client, case_id, "SALES_REGISTER", "wrong.xlsx", pack.sales_register)
        summary = (await client.get(f"/api/cases/{case_id}/investigation/summary")).json()
        sales = next(s for s in summary["pack"] if s["document_kind"] == "SALES_REGISTER")
        sheet_id = sales["sheets"][0]["id"]

        # The columns name a customer throughout, so the platform says so and
        # asks for a reason rather than filing output VAT as input VAT quietly.
        refused = await client.patch(
            f"/api/cases/{case_id}/investigation/documents/sheets/{sheet_id}",
            json={"document_kind": "PURCHASE_REGISTER"},
        )
        assert refused.status_code == 409
        assert "reads as sales register" in refused.json()["detail"]

        # The auditor still decides. The reason is what joins the record.
        moved = await client.patch(
            f"/api/cases/{case_id}/investigation/documents/sheets/{sheet_id}",
            json={
                "document_kind": "PURCHASE_REGISTER",
                "override_reason": "Supplier rebates invoiced on the sales template.",
            },
        )
        assert moved.status_code == 200, moved.text

        summary = (await client.get(f"/api/cases/{case_id}/investigation/summary")).json()
        sales = next(s for s in summary["pack"] if s["document_kind"] == "SALES_REGISTER")
        purchases = next(s for s in summary["pack"] if s["document_kind"] == "PURCHASE_REGISTER")
        assert sales["sheets"] == []
        assert sales["status"] == "NOT_UPLOADED"
        assert [sheet["filename"] for sheet in purchases["sheets"]] == ["wrong.xlsx"]

    async def test_excluding_a_sheet_leaves_the_file_attached(self, client, case_id, pack):
        await _upload(client, case_id, "SALES_REGISTER", "sales.xlsx", pack.sales_register)
        summary = (await client.get(f"/api/cases/{case_id}/investigation/summary")).json()
        sheet_id = next(s for s in summary["pack"] if s["document_kind"] == "SALES_REGISTER")["sheets"][0][
            "id"
        ]

        excluded = await client.patch(
            f"/api/cases/{case_id}/investigation/documents/sheets/{sheet_id}",
            json={"included": False},
        )
        assert excluded.status_code == 200, excluded.text

        summary = (await client.get(f"/api/cases/{case_id}/investigation/summary")).json()
        assert next(s for s in summary["pack"] if s["document_kind"] == "SALES_REGISTER")["sheets"] == []
        assert len(summary["unassigned"]) == 1
        assert summary["unassigned"][0]["filename"] == "sales.xlsx"

    async def test_the_kinds_on_offer_cover_more_than_the_core_three(self, client, case_id):
        summary = (await client.get(f"/api/cases/{case_id}/investigation/summary")).json()
        values = {option["value"] for option in summary["kind_options"]}
        assert {"VAT_RETURN", "SALES_REGISTER", "PURCHASE_REGISTER"} <= values
        assert {"GENERAL_LEDGER", "BANK_STATEMENT", "TRIAL_BALANCE", "OTHER"} <= values
        assert sum(1 for option in summary["kind_options"] if option["core"]) == 3


class TestConfirmingWhatEachSheetIs:
    """Nothing is analysed until a person says what it is.

    The open pack made any workbook acceptable, which left the engine's reading
    deciding what a population was. A reading is worth offering and is usually
    right; it is not worth silently treating as a fact, because the one case
    where it is wrong produces a coherent analysis of the wrong data and nothing
    downstream can tell.
    """

    async def test_an_unconfirmed_sheet_feeds_nothing(self, client, case_id, pack):
        await client.post(
            f"/api/cases/{case_id}/investigation/documents",
            files=_files("mystery.xlsx", pack.sales_register),
        )
        summary = (await client.get(f"/api/cases/{case_id}/investigation/summary")).json()
        slot = next(s for s in summary["pack"] if s["document_kind"] == "SALES_REGISTER")
        assert slot["sheets"], "the sheet is attached and visible"
        assert slot["invoice_count"] is None, "and contributes nothing until confirmed"

    async def test_a_round_will_not_run_over_sheets_nobody_has_named(self, client, case_id, pack):
        """Refused, rather than run on the part of the pack that was settled.

        A round that quietly skipped them would report a clean analysis whose
        omissions are invisible in every number it produced.
        """
        await _upload_pack(client, case_id, pack)
        await client.post(
            f"/api/cases/{case_id}/investigation/documents",
            files=_files("extra.xlsx", _merge_sheets([("Sales Register Q2", pack.sales_register)])),
        )
        response = await client.post(
            f"/api/cases/{case_id}/investigation/rounds", json={"trigger": "INITIAL"}
        )
        assert response.status_code == 409
        detail = response.json()["detail"]
        assert "waiting for you to confirm" in detail
        assert "Sales Register Q2" in detail

    async def test_confirming_is_one_action_for_a_whole_workbook(self, client, case_id, pack):
        """Required confirmation would be unusable one sheet at a time."""
        workbook = _merge_sheets(
            [
                ("VAT Return", pack.vat_return),
                ("Sales Register", pack.sales_register),
                ("Purchase Register", pack.purchase_register),
            ]
        )
        await client.post(
            f"/api/cases/{case_id}/investigation/documents", files=_files("everything.xlsx", workbook)
        )
        result = await _confirm_sheets(client, case_id)
        assert result["confirmed"] == 3
        assert result["datasets"]["SALES_REGISTER"] > 0

    async def test_a_bulk_accept_does_not_sweep_up_what_needs_a_person(self, client, case_id, pack):
        """The sheets a bulk action must not decide are exactly the hard ones.

        A sheet the classifier could not name is the case where accepting "the
        detection" means accepting nothing at all, so it is handed back rather
        than confirmed as whatever ranked first.
        """
        blank = _sheet("Notes", [["Prepared by"], ["A. Person"]])
        await client.post(f"/api/cases/{case_id}/investigation/documents", files=_files("notes.xlsx", blank))
        await client.post(
            f"/api/cases/{case_id}/investigation/documents", files=_files("sales.xlsx", pack.sales_register)
        )

        result = await _confirm_sheets(client, case_id)
        assert result["confirmed"] == 1
        assert [sheet["sheet_name"] for sheet in result["needs_attention"]] == ["Notes"]

    async def test_the_structure_is_checked_against_the_chosen_kind(self, client, case_id, pack):
        """The check that makes confirmation worth asking for.

        Naming each sheet removes the guessing. It does not stop a mis-click,
        and a purchase register confirmed as sales would put input VAT on the
        output side of the return, where every later rule would read a perfectly
        coherent register that happens to be the wrong one.
        """
        await _upload(client, case_id, "PURCHASE_REGISTER", "purchases.xlsx", pack.purchase_register)
        summary = (await client.get(f"/api/cases/{case_id}/investigation/summary")).json()
        sheet = next(s for s in summary["pack"] if s["document_kind"] == "PURCHASE_REGISTER")["sheets"][0]
        assert sheet["consistency"] == {}, "an upload states its kind; the check runs on a change"

        refused = await client.patch(
            f"/api/cases/{case_id}/investigation/documents/sheets/{sheet['id']}",
            json={"document_kind": "SALES_REGISTER"},
        )
        assert refused.status_code == 409
        assert "reads as purchase register" in refused.json()["detail"]

    async def test_the_check_is_silent_where_it_has_no_expectation(self, client, case_id):
        """It only speaks when the structure argues positively for something else.

        A contract, a payment confirmation, a schedule someone assembled by
        hand - none has a column layout to check against, and objecting to them
        would make the check something auditors learn to click past.
        """
        book = _sheet("Contracts", [["Contract"], ["Party", "Value"], ["Acme", 100]])
        await client.post(
            f"/api/cases/{case_id}/investigation/documents", files=_files("contracts.xlsx", book)
        )
        summary = (await client.get(f"/api/cases/{case_id}/investigation/summary")).json()
        sheet = next(s for s in summary["unassigned"] if s["filename"] == "contracts.xlsx")
        moved = await client.patch(
            f"/api/cases/{case_id}/investigation/documents/sheets/{sheet['id']}",
            json={"document_kind": "CONTRACT"},
        )
        assert moved.status_code == 200, moved.text

        summary = (await client.get(f"/api/cases/{case_id}/investigation/summary")).json()
        confirmed = next(s for s in summary["pack"] if s["document_kind"] == "CONTRACT")["sheets"][0]
        assert confirmed["consistency"]["verdict"] == "UNVERIFIED"

    async def test_an_override_is_recorded_rather_than_prevented(self, client, case_id, pack):
        """The auditor decides. What changes is that the reason joins the file."""
        await _upload(client, case_id, "SALES_REGISTER", "sales.xlsx", pack.sales_register)
        summary = (await client.get(f"/api/cases/{case_id}/investigation/summary")).json()
        sales = next(s for s in summary["pack"] if s["document_kind"] == "SALES_REGISTER")
        sheet_id = sales["sheets"][0]["id"]

        moved = await client.patch(
            f"/api/cases/{case_id}/investigation/documents/sheets/{sheet_id}",
            json={
                "document_kind": "PURCHASE_REGISTER",
                "override_reason": "Rebates invoiced on the sales template.",
            },
        )
        assert moved.status_code == 200, moved.text

        summary = (await client.get(f"/api/cases/{case_id}/investigation/summary")).json()
        purchases = next(s for s in summary["pack"] if s["document_kind"] == "PURCHASE_REGISTER")
        moved_sheet = purchases["sheets"][0]
        assert moved_sheet["consistency"]["verdict"] == "CONTRADICTED"
        assert moved_sheet["consistency"]["suggests"] == "SALES_REGISTER"
        assert moved_sheet["override_reason"] == "Rebates invoiced on the sales template."

    async def test_the_run_button_and_the_api_agree_about_what_is_ready(self, client, case_id, pack):
        """Readiness has to be the same judgement the round endpoint makes.

        Offering the button and then refusing the request is the same omission
        moved one click later, and it is worse: the auditor has already been
        told the pack was ready.
        """
        await _upload_pack(client, case_id, pack)
        await client.post(
            f"/api/cases/{case_id}/investigation/documents",
            files=_files("extra.xlsx", _merge_sheets([("Sales Register Q2", pack.sales_register)])),
        )
        summary = (await client.get(f"/api/cases/{case_id}/investigation/summary")).json()
        assert summary["readiness"]["can_run"] is False
        assert "waiting for you to confirm" in summary["readiness"]["message"]

        await _confirm_sheets(client, case_id)
        summary = (await client.get(f"/api/cases/{case_id}/investigation/summary")).json()
        assert summary["readiness"]["can_run"] is True
        await _run_round(client, case_id)

    async def test_setting_a_sheet_aside_settles_it(self, client, case_id, pack):
        """A cover note is not evidence, and saying so has to unblock the round.

        Both actions are a person deciding what happens to a worksheet, which is
        the only thing the gate is waiting for. Requiring a *kind* would leave
        the auditor naming sheets they have just said are irrelevant.
        """
        await _upload_pack(client, case_id, pack)
        await client.post(
            f"/api/cases/{case_id}/investigation/documents",
            files=_files("notes.xlsx", _sheet("Notes", [["Prepared by"], ["A. Person"]])),
        )
        summary = (await client.get(f"/api/cases/{case_id}/investigation/summary")).json()
        assert summary["readiness"]["can_run"] is False
        sheet_id = next(s for s in summary["unassigned"] if s["filename"] == "notes.xlsx")["id"]

        aside = await client.patch(
            f"/api/cases/{case_id}/investigation/documents/sheets/{sheet_id}",
            json={"included": False},
        )
        assert aside.status_code == 200, aside.text

        summary = (await client.get(f"/api/cases/{case_id}/investigation/summary")).json()
        assert summary["readiness"]["can_run"] is True
        await _run_round(client, case_id)


class TestTheInvestigativeAgent:
    """The panel, and what it says when no model is configured.

    That last part is most of what these assert. The platform ships pointed at
    an offline stand-in, so the behaviour a user actually meets today is the
    refusal - and a refusal that reads as "nothing found" would be the worst
    possible outcome of the whole feature.
    """

    async def test_it_will_not_run_before_anything_has_been_measured(self, client, case_id):
        view = (await client.get(f"/api/cases/{case_id}/investigation/agent")).json()
        assert view["run"] is None
        assert "Run an investigation round first" in view["unavailable_reason"]

        response = await client.post(f"/api/cases/{case_id}/investigation/agent", json={})
        assert response.status_code == 409

    async def test_the_panel_counts_anomalies_rather_than_claiming_findings(self, client, case_id, pack):
        """The honest denominator: what was measured as unusual, before anyone
        has decided whether any of it means anything.

        The round now investigates as well as measures, so a run is there - but
        the count beside it is still of what the arithmetic found unusual, not
        of anything the run concluded.
        """
        await _upload_pack(client, case_id, pack)
        await _run_round(client, case_id)

        view = (await client.get(f"/api/cases/{case_id}/investigation/agent")).json()
        assert view["anomalies_open"] > 0
        assert view["run"] is not None

    async def test_no_model_configured_is_reported_not_disguised(self, client, case_id, pack):
        """The offline adapter produces no findings, and says why.

        A run that came back empty and silent would read exactly like a clean
        case. It is not a clean case - it is a case nobody looked at.
        """
        await _upload_pack(client, case_id, pack)
        await _run_round(client, case_id)

        response = await client.post(f"/api/cases/{case_id}/investigation/agent", json={})
        assert response.status_code == 201, response.text
        run = response.json()
        assert run["status"] == "FAILED"
        assert run["stand_in"] is True
        assert run["findings"] == []
        assert "No model was called" in run["error"]
        assert run["anomalies_considered"] > 0, "it did see the anomalies; it could not reason about them"

    async def test_the_run_is_recorded_on_the_timeline(self, client, case_id, pack):
        await _upload_pack(client, case_id, pack)
        await _run_round(client, case_id)
        await client.post(f"/api/cases/{case_id}/investigation/agent", json={})

        timeline = (await client.get(f"/api/cases/{case_id}/investigation/timeline")).json()
        assert any(entry["event_type"] == "INVESTIGATION_RUN" for entry in timeline["entries"])

    async def test_investigating_happens_inside_the_round(self, client, case_id, pack):
        """The reverse of what this file asserted until an auditor used it.

        It held that a round left no run behind - deliberate while the model's
        behaviour on real cases was unverified, so that no round carried one
        unless somebody asked. What that meant in practice was that an auditor
        who ran the analysis and read the result had been shown the half that
        measures and nothing else, with nothing on the screen saying the other
        half existed behind a button two sections away. The round does both.
        """
        await _upload_pack(client, case_id, pack)
        await _run_round(client, case_id)
        assert (await client.get(f"/api/cases/{case_id}/investigation/agent")).json()["run"] is not None


class TestAskingAboutTheCase:
    """The conversation, and what it does when it cannot answer."""

    async def test_the_suggested_questions_come_from_this_case(self, client, case_id, pack):
        """A fixed list teaches the auditor that the panel knows nothing.

        Offering "what documents are still outstanding?" on a case where nothing
        has been requested is the first impression worth avoiding.
        """
        empty = (await client.get(f"/api/cases/{case_id}/investigation/chat")).json()
        assert empty["messages"] == []
        assert "What do you need before the analysis can run?" in empty["suggestions"]
        assert not any("outstanding" in s.lower() for s in empty["suggestions"])

        await _upload_pack(client, case_id, pack)
        await _run_round(client, case_id)
        after = (await client.get(f"/api/cases/{case_id}/investigation/chat")).json()
        assert any("found in this round" in s for s in after["suggestions"])

    async def test_a_question_and_its_answer_are_both_kept(self, client, case_id, pack):
        """Part of the case file, not the browser.

        What an auditor asked and what they were told is part of how the audit
        was conducted; a wrong answer has to be findable afterwards.
        """
        await _upload_pack(client, case_id, pack)
        await _run_round(client, case_id)

        response = await client.post(
            f"/api/cases/{case_id}/investigation/chat",
            json={"question": "Where does this case stand today?"},
        )
        assert response.status_code == 201, response.text
        messages = response.json()["messages"]
        assert [m["role"] for m in messages] == ["auditor", "platform"]
        assert messages[0]["body"] == "Where does this case stand today?"

        # And it survives a reload, because it is on the case rather than in
        # component state.
        again = (await client.get(f"/api/cases/{case_id}/investigation/chat")).json()
        assert len(again["messages"]) == 2

    async def test_with_no_model_it_says_so_rather_than_answering_anyway(self, client, case_id, pack):
        await _upload_pack(client, case_id, pack)
        await _run_round(client, case_id)

        response = await client.post(
            f"/api/cases/{case_id}/investigation/chat",
            json={"question": "What is the total VAT declared?"},
        )
        answer = response.json()["messages"][-1]
        assert answer["unanswered"] is True
        assert "no model configured" in answer["body"].lower()
        assert answer["citations"] == []

    async def test_a_calculation_is_recomputed_even_when_no_model_answers(self, client, case_id, pack):
        """The arithmetic never depended on the model in the first place.

        Which is the point: the exact figure is computed by the platform, and
        the model's only job is explaining a difference it is shown.
        """
        await _upload_pack(client, case_id, pack)
        await _run_round(client, case_id)

        response = await client.post(
            f"/api/cases/{case_id}/investigation/chat",
            json={"question": "I calculated 1500000 * 0.15 and got 250000. Is that right?"},
        )
        answer = response.json()["messages"][-1]
        calls = [call for call in answer["tool_calls"] if call["tool"] == "check_arithmetic"]
        assert calls, "the sum is computed before anything is generated"
        assert calls[0]["result"]["result"] == "225000.00"
        assert calls[0]["result"]["matches"] is False


class TestTheOtherThreeDocumentTypes:
    """Bank statements and trial balances, as data rather than as text.

    They were held as untyped rows, which is why twenty-six of the rule spec's
    sixty-three checks could not run against them: you cannot reconcile a
    deposit against a sale, or a VAT control account against a register, on
    text that was never parsed.
    """

    async def test_a_bank_statement_becomes_a_population(self, client, case_id):
        book = _sheet(
            "Statement",
            [
                ["Value Date", "Narrative", "Money In", "Money Out", "Balance"],
                ["2025-01-05", "Deposit from Acme", 11500, None, 61500],
                ["2025-01-09", "Supplier payment", None, 5750, 55750],
                ["TOTAL", None, 11500, 5750, None],
            ],
        )
        await _upload(client, case_id, "BANK_STATEMENT", "bank.xlsx", book)

        summary = (await client.get(f"/api/cases/{case_id}/investigation/summary")).json()
        slot = next(s for s in summary["pack"] if s["document_kind"] == "BANK_STATEMENT")
        assert slot["invoice_count"] == 2, "the totals row is not a transaction"
        assert slot["period_from"] == "2025-01-05"
        assert slot["period_to"] == "2025-01-09"

    async def test_a_trial_balance_becomes_accounts(self, client, case_id):
        book = _sheet(
            "TB",
            [
                ["Account Code", "Account Name", "Debit", "Credit"],
                ["1100", "Trade receivables", 250000, None],
                ["2100", "VAT control", None, 44050.50],
                ["4000", "Revenue", None, 205949.50],
            ],
        )
        await _upload(client, case_id, "TRIAL_BALANCE", "tb.xlsx", book)

        summary = (await client.get(f"/api/cases/{case_id}/investigation/summary")).json()
        slot = next(s for s in summary["pack"] if s["document_kind"] == "TRIAL_BALANCE")
        assert slot["invoice_count"] == 3
        assert slot["parse_status"] == "PARSED"

    async def test_a_csv_is_read_the_same_as_a_workbook(self, client, case_id):
        """Accounting systems export CSV as readily as xlsx, and more readily
        for a large register. Refusing it pushes the auditor into a conversion
        step where a date silently becomes a serial number."""
        csv = (
            b"Account Code,Account Name,Debit,Credit\n1100,Trade receivables,250000,\n4000,Revenue,,250000\n"
        )
        response = await client.post(
            f"/api/cases/{case_id}/investigation/documents",
            data={"document_kind": "TRIAL_BALANCE"},
            files=[("files", ("tb.csv", csv, "text/csv"))],
        )
        assert response.status_code == 201, response.text
        assert not response.json()["rejected"], response.json()["rejected"]

        summary = (await client.get(f"/api/cases/{case_id}/investigation/summary")).json()
        slot = next(s for s in summary["pack"] if s["document_kind"] == "TRIAL_BALANCE")
        assert slot["invoice_count"] == 2

    async def test_a_register_carries_the_fields_the_rules_need(self, client, case_id):
        """supply_category and vat_rate decide which rules can even run.

        Without the category a zero-rated line and an exempt line are the same
        row, and they attract different treatment.
        """
        book = _sheet(
            "Sales",
            [
                [
                    "Invoice No",
                    "Invoice Date",
                    "Customer Name",
                    "Tax Code",
                    "VAT Rate",
                    "Net Amount",
                    "VAT Amount",
                    "Total",
                ],
                ["INV-001", "2025-01-05", "Acme", "Standard", "15%", 1000, 150, 1150],
                ["INV-002", "2025-01-06", "Beta", "Zero-rated", "0%", 2000, 0, 2000],
            ],
        )
        await _upload(client, case_id, "SALES_REGISTER", "sales.xlsx", book)

        summary = (await client.get(f"/api/cases/{case_id}/investigation/summary")).json()
        slot = next(s for s in summary["pack"] if s["document_kind"] == "SALES_REGISTER")
        assert slot["invoice_count"] == 2
        mapped = {m["field"] for m in slot["mapping_confidence"]}
        assert {"supply_category", "vat_rate"} <= mapped


class TestEvidenceCompleteness:
    """Whether what came back actually answers what was asked."""

    @pytest.fixture
    async def sent_request(self, client, case_id, pack):
        """A request for two documents, approved and sent to the taxpayer."""
        await _upload_pack(client, case_id, pack)
        await _run_round(client, case_id)
        view = (await client.get(f"/api/cases/{case_id}/investigation/evidence")).json()
        chosen = [r["id"] for r in view["recommendations"][:2]]
        for recommendation in chosen:
            await client.patch(
                f"/api/cases/{case_id}/investigation/recommendations/{recommendation}",
                json={"status": "APPROVED"},
            )
        created = await client.post(
            f"/api/cases/{case_id}/investigation/requests",
            json={"recommendation_ids": chosen, "notes": ""},
        )
        assert created.status_code == 201, created.text
        request = created.json()
        await client.patch(
            f"/api/cases/{case_id}/investigation/requests/{request['id']}", json={"status": "SENT"}
        )
        return case_id, request

    async def _reload(self, client, case_id, request_id):
        view = (await client.get(f"/api/cases/{case_id}/investigation/evidence")).json()
        return next(r for r in view["requests"] if r["id"] == request_id)

    async def test_a_sent_request_counts_what_is_still_outstanding(self, client, sent_request):
        case_id, request = sent_request
        current = await self._reload(client, case_id, request["id"])
        assert current["progress"]["asked"] == 2
        assert current["progress"]["received"] == 0
        assert current["progress"]["outstanding"] == 2
        assert all(item["outstanding"] for item in current["items"])

    async def test_receiving_a_document_is_not_the_same_as_it_answering(self, client, sent_request, answers):
        case_id, request = sent_request
        item = request["items"][0]
        await _upload(
            client,
            case_id,
            item["document_kind"],
            "answer.xlsx",
            answers[item["document_kind"]],
            item["id"],
        )

        current = await self._reload(client, case_id, request["id"])
        answered = next(i for i in current["items"] if i["id"] == item["id"])
        assert answered["status"] == "RECEIVED"
        assert [s["filename"] for s in answered["submissions"]] == ["answer.xlsx"]
        # Arrived, but nobody has said it answers the question.
        assert answered["submissions"][0]["sufficiency"] == "PENDING_REVIEW"
        assert current["progress"]["received"] == 1
        assert current["progress"]["awaiting_review"] == 1
        assert current["progress"]["sufficient"] == 0
        assert current["status"] == "PARTIALLY_RECEIVED"

    async def test_a_reviewer_can_say_the_evidence_is_sufficient(self, client, sent_request, answers):
        case_id, request = sent_request
        item = request["items"][0]
        await _upload(
            client,
            case_id,
            item["document_kind"],
            "answer.xlsx",
            answers[item["document_kind"]],
            item["id"],
        )
        current = await self._reload(client, case_id, request["id"])
        submission = next(i for i in current["items"] if i["id"] == item["id"])["submissions"][0]

        # The name in the body is the caller's claim about themselves and is
        # ignored: what is recorded is the identity the platform verified.
        reviewed = await client.patch(
            f"/api/cases/{case_id}/investigation/submissions/{submission['id']}",
            json={
                "sufficiency": "SUFFICIENT",
                "reviewed_by": "Mohammed Al-Balawi",
                "review_note": "Covers the sampled invoices in full.",
            },
            headers={"x-goog-authenticated-user-email": "accounts.google.com:m.albalawi@zatca.test"},
        )
        assert reviewed.status_code == 200, reviewed.text
        assert reviewed.json()["sufficiency"] == "SUFFICIENT"
        assert reviewed.json()["reviewed_by"] == "m.albalawi@zatca.test"

        current = await self._reload(client, case_id, request["id"])
        # The reasoning is the part that has to survive: a judgement without one
        # is not reviewable by anybody else.
        kept = next(i for i in current["items"] if i["id"] == item["id"])["submissions"][0]
        assert kept["review_note"] == "Covers the sampled invoices in full."
        assert kept["reviewed_by"] == "m.albalawi@zatca.test"
        assert current["progress"]["sufficient"] == 1
        assert current["progress"]["awaiting_review"] == 0
        assert not next(i for i in current["items"] if i["id"] == item["id"])["outstanding"]

    async def test_insufficient_evidence_leaves_the_item_outstanding(self, client, sent_request, answers):
        """The point of the distinction: a document arrived and did not answer."""
        case_id, request = sent_request
        item = request["items"][0]
        # Deliberately the document some other item asked for. Named here
        # rather than taken by position, so what makes it wrong is visible.
        wrong = next(kind for kind in answers if kind != item["document_kind"])
        await _upload(client, case_id, item["document_kind"], "wrong.xlsx", answers[wrong], item["id"])
        current = await self._reload(client, case_id, request["id"])
        submission = next(i for i in current["items"] if i["id"] == item["id"])["submissions"][0]

        reviewed = await client.patch(
            f"/api/cases/{case_id}/investigation/submissions/{submission['id']}",
            json={"sufficiency": "INSUFFICIENT", "review_note": "Does not cover the sampled lines."},
        )
        assert reviewed.status_code == 200, reviewed.text

        current = await self._reload(client, case_id, request["id"])
        answered = next(i for i in current["items"] if i["id"] == item["id"])
        assert answered["status"] == "INSUFFICIENT"
        assert answered["outstanding"] is True
        assert current["progress"]["received"] == 1
        assert current["progress"]["insufficient"] == 1
        assert current["progress"]["outstanding"] == 2
        # Nothing has been answered, so the request has not moved past sent.
        assert current["status"] == "SENT"

    async def _answer_and_accept(self, client, case_id, request, answers) -> dict:
        """Attaches the document each item asked for, and has it reviewed.

        The review is what closes an item, and it has to be here. What the
        demo pack sends back covers a different set of invoices from the ones
        these requests name, so the match reports it as reaching none of them
        and leaves the item open - which is correct, and is exactly what these
        tests used to be unable to distinguish from a real answer. A person
        reading the document and saying it answers the question is the one
        thing that settles it.
        """
        for index, item in enumerate(request["items"]):
            await _upload(
                client,
                case_id,
                item["document_kind"],
                f"answer-{index}.xlsx",
                answers[item["document_kind"]],
                item["id"],
            )
        current = await self._reload(client, case_id, request["id"])
        for item in current["items"]:
            for submission in item["submissions"]:
                accepted = await client.patch(
                    f"/api/cases/{case_id}/investigation/submissions/{submission['id']}",
                    json={
                        "sufficiency": "SUFFICIENT",
                        "reviewed_by": "Sara Al-Juhani",
                        "review_note": "Answers the question asked.",
                    },
                )
                assert accepted.status_code == 200, accepted.text
        return await self._reload(client, case_id, request["id"])

    async def test_a_request_is_received_only_once_every_item_is(self, client, sent_request, answers):
        case_id, request = sent_request
        current = await self._answer_and_accept(client, case_id, request, answers)
        assert current["status"] == "RECEIVED"
        assert current["progress"]["outstanding"] == 0

    async def test_withdrawing_an_item_is_counted_apart_from_a_failure_to_supply(
        self, client, sent_request, answers
    ):
        """Deciding we no longer need something is not the taxpayer defaulting."""
        case_id, request = sent_request
        keep, drop = request["items"]
        withdrawn = await client.patch(
            f"/api/cases/{case_id}/investigation/requests/items/{drop['id']}",
            json={"status": "WITHDRAWN", "note": "Answered by the register itself."},
        )
        assert withdrawn.status_code == 200, withdrawn.text
        assert withdrawn.json()["status"] == "WITHDRAWN"

        await _upload(
            client,
            case_id,
            keep["document_kind"],
            "answer.xlsx",
            answers[keep["document_kind"]],
            keep["id"],
        )
        current = await self._reload(client, case_id, request["id"])
        assert current["progress"]["withdrawn"] == 1
        assert current["progress"]["outstanding"] == 0
        # Every item still in play has come back, so the request has.
        assert current["status"] == "RECEIVED"

    async def test_a_request_is_overdue_only_while_something_is_missing(self, client, sent_request, answers):
        case_id, request = sent_request
        # The letter carries the deadline, so drafting it is what dates the request.
        drafted = await client.post(
            f"/api/cases/{case_id}/investigation/correspondence/request",
            json={"request_id": request["id"], "due_at": "2020-01-31"},
        )
        assert drafted.status_code == 201, drafted.text

        current = await self._reload(client, case_id, request["id"])
        assert current["due_at"] == "2020-01-31"
        assert current["overdue"] is True

        current = await self._answer_and_accept(client, case_id, request, answers)
        assert current["overdue"] is False, "nothing outstanding, so nothing late"

    async def test_the_review_is_recorded_on_the_timeline(self, client, sent_request, answers):
        case_id, request = sent_request
        item = request["items"][0]
        await _upload(
            client,
            case_id,
            item["document_kind"],
            "answer.xlsx",
            answers[item["document_kind"]],
            item["id"],
        )
        current = await self._reload(client, case_id, request["id"])
        submission = next(i for i in current["items"] if i["id"] == item["id"])["submissions"][0]
        await client.patch(
            f"/api/cases/{case_id}/investigation/submissions/{submission['id']}",
            json={"sufficiency": "SUFFICIENT", "reviewed_by": "Mohammed Al-Balawi"},
            headers={"x-goog-authenticated-user-email": "accounts.google.com:m.albalawi@zatca.test"},
        )

        timeline = (await client.get(f"/api/cases/{case_id}/investigation/timeline")).json()
        reviewed = [e for e in timeline["entries"] if e["event_type"] == "EVIDENCE_REVIEWED"]
        assert reviewed, "the judgement left no trace"
        assert reviewed[0]["actor"] == "m.albalawi@zatca.test"


class TestCoverage:
    """The tab has to say what it did not look at, not just what passed."""

    async def test_the_scope_statement_names_what_was_examined(self, client, case_id, pack):
        await _upload_pack(client, case_id, pack)
        await _run_round(client, case_id)

        view = (await client.get(f"/api/cases/{case_id}/investigation/validation")).json()
        completeness = view["completeness"]
        assert "This round examined" in completeness["statement"]
        for label in ("VAT return", "sales register", "purchase register"):
            assert label in completeness["statement"], completeness["statement"]
        # The full initial pack still does not run everything: the evidence
        # rules are dormant until the taxpayer supplies what they read. Saying
        # so is the whole point of the panel.
        assert completeness["checks_ran"] < completeness["checks_total"]
        assert "sales invoices" in completeness["statement"]
        assert "trial balance" in completeness["statement"]

    async def test_a_partial_pack_names_the_documents_it_wanted(self, client, case_id, pack):
        """The point of the panel: 'nothing failed' must not read as 'all clear'."""
        await _upload(client, case_id, "SALES_REGISTER", "sales.xlsx", pack.sales_register)
        await _run_round(client, case_id)

        view = (await client.get(f"/api/cases/{case_id}/investigation/validation")).json()
        completeness = view["completeness"]
        assert completeness["gaps"], "a pack this thin left no gaps"
        assert completeness["checks_ran"] < completeness["checks_total"]
        # The missing inputs come from each rule's own declaration, not from
        # reading its message back.
        assert "for want of the" in completeness["statement"]
        assert "VAT return" in completeness["statement"], completeness["statement"]
        assert "purchase register" in completeness["statement"]
        # And every gap still names its own reason, for the drill-down.
        assert all(gap["reason"] for gap in completeness["gaps"])

    async def test_the_data_it_worked_from_is_listed_with_its_sources(self, client, case_id, pack):
        await _upload(client, case_id, "SALES_REGISTER", "q1.xlsx", pack.sales_register)
        await _upload(client, case_id, "SALES_REGISTER", "q2.xlsx", generate_pack().sales_register)
        await _run_round(client, case_id)

        view = (await client.get(f"/api/cases/{case_id}/investigation/validation")).json()
        sales = next(d for d in view["completeness"]["datasets"] if d["document_kind"] == "SALES_REGISTER")
        assert len(sales["sources"]) == 2
        assert "q1.xlsx" in sales["sources"][0]
        assert sales["rows"] > 0

    async def test_the_analytical_rules_are_shown(self, client, case_id, pack):
        """They ran on every round and were rendered nowhere."""
        await _upload_pack(client, case_id, pack)
        await _run_round(client, case_id)

        view = (await client.get(f"/api/cases/{case_id}/investigation/validation")).json()
        analytical = next(s for s in view["sections"] if s["key"] == "analytical")
        codes = {r["rule_code"] for r in analytical["results"]}
        assert {"AN-RAT-001", "AN-RAT-002", "AN-ZRO-001", "AN-REF-001"} <= codes

    async def test_outstanding_evidence_is_stated_beside_the_results(self, client, case_id, pack):
        await _upload_pack(client, case_id, pack)
        await _run_round(client, case_id)
        view = (await client.get(f"/api/cases/{case_id}/investigation/evidence")).json()
        chosen = [view["recommendations"][0]["id"]]
        await client.patch(
            f"/api/cases/{case_id}/investigation/recommendations/{chosen[0]}",
            json={"status": "APPROVED"},
        )
        created = await client.post(
            f"/api/cases/{case_id}/investigation/requests",
            json={"recommendation_ids": chosen, "notes": ""},
        )
        await client.patch(
            f"/api/cases/{case_id}/investigation/requests/{created.json()['id']}",
            json={"status": "SENT"},
        )
        # A round only reports the requests it knew about, so the outstanding
        # item shows once the investigation has been re-run over it.
        await _run_round(client, case_id, "ENHANCED")

        validation = (await client.get(f"/api/cases/{case_id}/investigation/validation")).json()
        completeness = validation["completeness"]
        assert completeness["requests_sent"] == 1
        assert completeness["items_outstanding"] == completeness["items_asked"]
        assert "remain outstanding" in completeness["statement"]

    async def test_an_earlier_round_reports_its_own_scope(self, client, case_id, pack):
        """A pinned round describes what it analysed, not what the case holds now."""
        await _upload(client, case_id, "SALES_REGISTER", "sales.xlsx", pack.sales_register)
        await _run_round(client, case_id)
        await _upload(client, case_id, "VAT_RETURN", "return.xlsx", pack.vat_return)
        await _upload(client, case_id, "PURCHASE_REGISTER", "purchases.xlsx", pack.purchase_register)
        await _run_round(client, case_id, "ENHANCED")

        first = (
            await client.get(f"/api/cases/{case_id}/investigation/validation", params={"round": 1})
        ).json()["completeness"]
        latest = (await client.get(f"/api/cases/{case_id}/investigation/validation")).json()["completeness"]

        assert [d["document_kind"] for d in first["datasets"]] == ["SALES_REGISTER"]
        assert {d["document_kind"] for d in latest["datasets"]} >= {
            "VAT_RETURN",
            "SALES_REGISTER",
            "PURCHASE_REGISTER",
        }
        assert first["checks_ran"] < latest["checks_ran"]
        assert "VAT return" in first["statement"], first["statement"]


class TestProbes:
    """Questions asked of one case's data, apart from the rule catalogue."""

    @pytest.fixture
    async def investigated(self, client, case_id, pack):
        await _upload_pack(client, case_id, pack)
        await _run_round(client, case_id)
        return case_id

    async def _probes(self, client, case_id, round_=None):
        params = {"round": round_} if round_ else {}
        view = (await client.get(f"/api/cases/{case_id}/investigation/validation", params=params)).json()
        return {probe["key"]: probe for probe in view["probes"]}

    async def test_a_round_answers_every_accepted_question(self, client, investigated):
        probes = await self._probes(client, investigated)
        assert probes, "the round asked nothing"
        for probe in probes.values():
            assert probe["summary"], probe["key"]
            assert probe["status"] in ("WITHIN", "FLAGGED", "MEASURED", "NOT_RUN")
            assert probe["origin"] == "CATALOGUE"

    async def test_the_planted_concentration_is_found_and_named(self, client, investigated):
        """Zero-rating is mis-applied per relationship, so the probe asks per
        relationship - and the answer names the customer."""
        probe = (await self._probes(client, investigated))["zero-rated-concentration"]
        assert probe["status"] == "FLAGGED"
        assert Decimal(probe["measured"]) > Decimal("0.25")
        assert probe["detail"][0]["reference"] == "399100200300103"
        # And says what would settle it, rather than leaving a bare number.
        assert "EXPORT_DOCUMENTATION" in probe["needs"]

    async def test_a_probe_reads_back_as_a_sentence(self, client, investigated):
        probe = (await self._probes(client, investigated))["zero-rated-concentration"]
        assert "sales register" in probe["specification"].lower()
        assert "25.00%" in probe["specification"], probe["specification"]
        assert probe["rationale"]

    async def test_a_probe_never_reports_a_vat_impact(self, client, investigated):
        """A measure past a threshold is something to explain, not a finding."""
        for probe in (await self._probes(client, investigated)).values():
            assert "vat_impact" not in probe

    async def test_the_same_question_measures_the_same_in_a_later_round(self, client, investigated):
        """The spec is stored and re-executed, not regenerated."""
        first = await self._probes(client, investigated, round_=1)
        await _run_round(client, investigated, "ENHANCED")
        second = await self._probes(client, investigated, round_=2)

        assert set(first) == set(second)
        for key, probe in first.items():
            assert second[key]["measured"] == probe["measured"], key
            assert second[key]["summary"] == probe["summary"], key

    async def test_a_probe_whose_data_is_absent_is_not_run(self, client, case_id, pack):
        await _upload(client, case_id, "SALES_REGISTER", "sales.xlsx", pack.sales_register)
        await _run_round(client, case_id)

        purchases = [
            probe
            for probe in (await self._probes(client, case_id)).values()
            if probe["document_kind"] == "PURCHASE_REGISTER"
        ]
        assert purchases, "no purchase-side question was asked"
        for probe in purchases:
            assert probe["status"] == "NOT_RUN"
            assert "Purchase Register" in probe["skipped_reason"]

    async def test_a_dismissed_question_stops_being_asked(self, client, investigated):
        probes = await self._probes(client, investigated)
        target = probes["single-day-sales"]

        dismissed = await client.patch(
            f"/api/cases/{investigated}/investigation/probes/{target['id']}",
            json={"status": "DISMISSED"},
        )
        assert dismissed.status_code == 200, dismissed.text

        await _run_round(client, investigated, "ENHANCED")
        after = await self._probes(client, investigated, round_=2)
        assert "single-day-sales" not in after
        # The earlier round keeps what it measured: dismissing is not deleting.
        assert "single-day-sales" in await self._probes(client, investigated, round_=1)

    async def test_dismissing_is_recorded_on_the_timeline(self, client, investigated):
        target = (await self._probes(client, investigated))["credit-note-share"]
        await client.patch(
            f"/api/cases/{investigated}/investigation/probes/{target['id']}",
            json={"status": "DISMISSED"},
        )
        timeline = (await client.get(f"/api/cases/{investigated}/investigation/timeline")).json()
        assert [e for e in timeline["entries"] if e["event_type"] == "PROBE_UPDATED"]

    async def test_uploading_the_pack_creates_no_requested_or_received_count(self, client, case_id, pack):
        """The auditor's own workbooks are inputs, not answers.

        Nothing was asked for, so there is no denominator: a "received" count
        drawn from the initial pack would be a ratio that does not exist.
        """
        await _upload_pack(client, case_id, pack)
        await _run_round(client, case_id)

        completeness = (await client.get(f"/api/cases/{case_id}/investigation/validation")).json()[
            "completeness"
        ]
        assert completeness["requests_sent"] == 0
        assert completeness["items_asked"] == 0
        assert completeness["items_received"] == 0
        assert completeness["items_outstanding"] == 0
        # And the statement says nothing about the taxpayer at all.
        assert "requested from the taxpayer" not in completeness["statement"]
        assert "outstanding" not in completeness["statement"]

    async def test_a_round_reports_the_requests_it_knew_about(self, client, case_id, pack, answers):
        """A request sent after a round was not known to it.

        This is the same pinning the data block gets: reporting today's answers
        against an earlier round would say the audit held evidence it did not.
        """
        await _upload_pack(client, case_id, pack)
        await _run_round(client, case_id)

        # Only now is anything asked of the taxpayer, and answered.
        view = (await client.get(f"/api/cases/{case_id}/investigation/evidence")).json()
        chosen = [view["recommendations"][0]["id"]]
        await client.patch(
            f"/api/cases/{case_id}/investigation/recommendations/{chosen[0]}",
            json={"status": "APPROVED"},
        )
        created = await client.post(
            f"/api/cases/{case_id}/investigation/requests",
            json={"recommendation_ids": chosen, "notes": ""},
        )
        request = created.json()
        await client.patch(
            f"/api/cases/{case_id}/investigation/requests/{request['id']}", json={"status": "SENT"}
        )
        item = request["items"][0]
        await _upload(
            client,
            case_id,
            item["document_kind"],
            "answer.xlsx",
            answers[item["document_kind"]],
            item["id"],
        )
        await _confirm_sheets(client, case_id)
        await _run_round(client, case_id, "ENHANCED")

        first = (
            await client.get(f"/api/cases/{case_id}/investigation/validation", params={"round": 1})
        ).json()["completeness"]
        latest = (await client.get(f"/api/cases/{case_id}/investigation/validation")).json()["completeness"]

        assert first["requests_sent"] == 0, "round 1 predates the request"
        assert first["items_asked"] == 0
        assert first["items_received"] == 0
        assert latest["requests_sent"] == 1
        assert latest["items_asked"] == 1
        assert latest["items_received"] == 1
