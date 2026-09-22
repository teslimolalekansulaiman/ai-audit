"""Case workspace: Excel evidence, AI assessments and the trail behind them."""

import io

import pytest
from openpyxl import Workbook

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def workbook(sheets: dict[str, list[list]]) -> bytes:
    wb = Workbook()
    wb.remove(wb.active)
    for name, rows in sheets.items():
        sheet = wb.create_sheet(name)
        for row in rows:
            sheet.append(row)
        if not rows:
            sheet.append([])
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


RETURNS = workbook({"VAT Returns": [["Period", "Output VAT", "Input VAT"], ["2025-Q1", 120000, 84000]]})
LEDGER = workbook({"Sales Ledger": [["Invoice", "Amount"]], "Purchases": [["Ref", "Amount"]]})


def upload(name: str, data: bytes, content_type: str = XLSX):
    return ("files", (name, data, content_type))


@pytest.fixture
async def case(client, case_payload):
    return (await client.post("/api/cases", json=case_payload)).json()


class TestDocumentUpload:
    async def test_attaches_multiple_workbooks_at_once(self, client, case):
        response = await client.post(
            f"/api/cases/{case['id']}/investigation/documents",
            files=[upload("returns.xlsx", RETURNS), upload("ledger.xlsx", LEDGER)],
        )
        assert response.status_code == 201
        body = response.json()
        assert [d["filename"] for d in body["accepted"]] == ["returns.xlsx", "ledger.xlsx"]
        assert body["rejected"] == []

    async def test_extracts_sheet_names_and_row_counts(self, client, case):
        """Read back off the case file rather than the upload's own reply.

        The reply says what happened to each sheet; what the workbook holds is
        a property of the document, and the list is where an auditor sees it.
        """
        await client.post(
            f"/api/cases/{case['id']}/investigation/documents", files=[upload("ledger.xlsx", LEDGER)]
        )

        document = (await client.get(f"/api/cases/{case['id']}/documents")).json()[0]
        assert document["sheet_names"] == ["Sales Ledger", "Purchases"]
        assert document["total_rows"] == 2
        assert document["size_bytes"] > 0

    async def test_rejects_non_excel_without_discarding_the_batch(self, client, case):
        """One bad file must not cost the auditor the valid ones."""
        response = await client.post(
            f"/api/cases/{case['id']}/investigation/documents",
            files=[upload("returns.xlsx", RETURNS), upload("notes.txt", b"plain text", "text/plain")],
        )
        body = response.json()
        assert [d["filename"] for d in body["accepted"]] == ["returns.xlsx"]
        assert body["rejected"][0]["filename"] == "notes.txt"
        # The message names what is accepted, which now includes CSV - a plain
        # .txt is still not a spreadsheet.
        reason = body["rejected"][0]["reason"]
        assert "not a spreadsheet this platform can read" in reason
        assert ".csv" in reason

    async def test_rejects_a_renamed_non_workbook(self, client, case):
        """The extension is not trusted; the file must actually open."""
        response = await client.post(
            f"/api/cases/{case['id']}/investigation/documents",
            files=[upload("fake.xlsx", b"definitely not a workbook")],
        )
        assert response.json()["accepted"] == []
        assert "could not be opened" in response.json()["rejected"][0]["reason"]

    async def test_rejects_legacy_xls_with_guidance(self, client, case):
        response = await client.post(
            f"/api/cases/{case['id']}/investigation/documents", files=[upload("old.xls", RETURNS)]
        )
        assert "Save it as .xlsx" in response.json()["rejected"][0]["reason"]

    async def test_rejects_the_same_workbook_twice(self, client, case):
        await client.post(
            f"/api/cases/{case['id']}/investigation/documents", files=[upload("returns.xlsx", RETURNS)]
        )
        response = await client.post(
            f"/api/cases/{case['id']}/investigation/documents", files=[upload("copy.xlsx", RETURNS)]
        )
        assert response.json()["accepted"] == []
        assert "already been attached" in response.json()["rejected"][0]["reason"]

    async def test_identical_workbook_may_go_on_a_different_case(self, client, case, case_payload):
        import copy as copymod

        await client.post(
            f"/api/cases/{case['id']}/investigation/documents", files=[upload("returns.xlsx", RETURNS)]
        )
        other_payload = copymod.deepcopy(case_payload)
        other_payload["taxpayer"].update(
            {"name": "Hail Cement Co.", "tin": "3011111111", "vat_number": "301111111100103"}
        )
        other = (await client.post("/api/cases", json=other_payload)).json()

        response = await client.post(
            f"/api/cases/{other['id']}/investigation/documents", files=[upload("returns.xlsx", RETURNS)]
        )
        assert len(response.json()["accepted"]) == 1

    async def test_upload_to_unknown_case_is_404(self, client):
        response = await client.post(
            "/api/cases/00000000-0000-0000-0000-000000000000/investigation/documents",
            files=[upload("returns.xlsx", RETURNS)],
        )
        assert response.status_code == 404


class TestDocumentLifecycle:
    async def test_lists_newest_first(self, client, case):
        await client.post(
            f"/api/cases/{case['id']}/investigation/documents", files=[upload("first.xlsx", RETURNS)]
        )
        await client.post(
            f"/api/cases/{case['id']}/investigation/documents", files=[upload("second.xlsx", LEDGER)]
        )
        listed = (await client.get(f"/api/cases/{case['id']}/documents")).json()
        assert [d["filename"] for d in listed] == ["second.xlsx", "first.xlsx"]

    async def test_downloads_the_original_bytes(self, client, case):
        created = (
            await client.post(
                f"/api/cases/{case['id']}/investigation/documents", files=[upload("returns.xlsx", RETURNS)]
            )
        ).json()["accepted"][0]

        response = await client.get(f"/api/cases/{case['id']}/documents/{created['id']}/download")
        assert response.status_code == 200
        assert response.content == RETURNS
        assert 'filename="returns.xlsx"' in response.headers["content-disposition"]

    async def test_download_sanitises_the_filename_header(self, client, case):
        created = (
            await client.post(
                f"/api/cases/{case['id']}/investigation/documents",
                files=[upload('we"ird;name.xlsx', RETURNS)],
            )
        ).json()["accepted"][0]
        response = await client.get(f"/api/cases/{case['id']}/documents/{created['id']}/download")
        disposition = response.headers["content-disposition"]
        assert '"' not in disposition.split("filename=")[1][1:-1]

    async def test_deletes_a_document(self, client, case):
        created = (
            await client.post(
                f"/api/cases/{case['id']}/investigation/documents", files=[upload("returns.xlsx", RETURNS)]
            )
        ).json()["accepted"][0]

        assert (await client.delete(f"/api/cases/{case['id']}/documents/{created['id']}")).status_code == 204
        assert (await client.get(f"/api/cases/{case['id']}/documents")).json() == []

    async def test_deleting_twice_is_404(self, client, case):
        created = (
            await client.post(
                f"/api/cases/{case['id']}/investigation/documents", files=[upload("returns.xlsx", RETURNS)]
            )
        ).json()["accepted"][0]
        await client.delete(f"/api/cases/{case['id']}/documents/{created['id']}")
        assert (await client.delete(f"/api/cases/{case['id']}/documents/{created['id']}")).status_code == 404


class TestAssessments:
    async def test_runs_an_investigation_and_records_provenance(self, client, case):
        response = await client.post(f"/api/cases/{case['id']}/assessments", json={"kind": "INVESTIGATION"})
        assert response.status_code == 201, response.text

        body = response.json()
        assert body["kind"] == "INVESTIGATION"
        assert body["kind_label"] == "Investigation"
        assert body["content"]
        # Provenance is stored with the finding, not looked up later.
        assert body["model_role"] == "AUDIT_REASONING_MODEL"
        assert body["target"] == "echo"
        assert body["model"] == "offline-test-model"
        assert body["prompt_version"] == "1.0.0"

    async def test_document_analysis_requires_text(self, client, case):
        response = await client.post(
            f"/api/cases/{case['id']}/assessments", json={"kind": "DOCUMENT_ANALYSIS"}
        )
        assert response.status_code == 422
        assert "document_text is required" in response.json()["detail"]

    async def test_document_analysis_with_text(self, client, case):
        response = await client.post(
            f"/api/cases/{case['id']}/assessments",
            json={"kind": "DOCUMENT_ANALYSIS", "document_text": "Invoice 001, SAR 4,200 output VAT"},
        )
        assert response.status_code == 201
        assert response.json()["model_role"] == "DOCUMENT_ANALYSIS_MODEL"

    async def test_lists_assessments_newest_first(self, client, case):
        await client.post(f"/api/cases/{case['id']}/assessments", json={"kind": "INVESTIGATION"})
        await client.post(f"/api/cases/{case['id']}/assessments", json={"kind": "REPORT_DRAFT"})
        listed = (await client.get(f"/api/cases/{case['id']}/assessments")).json()
        assert [a["kind"] for a in listed] == ["REPORT_DRAFT", "INVESTIGATION"]

    async def test_unknown_case_is_404(self, client):
        response = await client.post(
            "/api/cases/00000000-0000-0000-0000-000000000000/assessments", json={"kind": "INVESTIGATION"}
        )
        assert response.status_code == 404

    async def test_unsupported_capability_is_reported_as_unprocessable(self, client, case, monkeypatch):
        """A model that cannot do what the agent needs is a distinct, explicit failure."""
        from app.llm import config as llm_config

        llm_config.get_llm_settings.cache_clear()
        monkeypatch.setenv("LLM_CAPABILITIES", "json_output")  # no document_understanding
        try:
            response = await client.post(
                f"/api/cases/{case['id']}/assessments",
                json={"kind": "DOCUMENT_ANALYSIS", "document_text": "some text"},
            )
            assert response.status_code == 422
            assert "document_understanding" in response.json()["detail"]
        finally:
            llm_config.get_llm_settings.cache_clear()


class TestAuditTrail:
    async def test_assessment_writes_a_persistent_trace(self, client, case):
        await client.post(f"/api/cases/{case['id']}/assessments", json={"kind": "INVESTIGATION"})
        traces = (await client.get(f"/api/cases/{case['id']}/traces")).json()

        assert len(traces) == 1
        trace = traces[0]
        assert trace["role"] == "AUDIT_REASONING_MODEL"
        assert trace["agent"] == "vat_investigation"
        assert trace["target"] == "echo"
        assert trace["model"] == "offline-test-model"
        assert trace["latency_ms"] >= 0
        assert trace["error"] is None

    async def test_trace_carries_no_prompt_or_credential_fields(self, client, case):
        await client.post(f"/api/cases/{case['id']}/assessments", json={"kind": "INVESTIGATION"})
        trace = (await client.get(f"/api/cases/{case['id']}/traces")).json()[0]
        assert not {"api_key", "prompt", "messages", "content"} & set(trace)

    async def test_status_history_records_every_transition(self, client, case):
        await client.patch(f"/api/cases/{case['id']}/status", json={"status": "INITIAL_ASSESSMENT"})
        await client.patch(
            f"/api/cases/{case['id']}/status",
            json={"status": "AUDITOR_REQUESTED_DOCUMENTS", "note": "Notice 1 issued."},
        )
        history = (await client.get(f"/api/cases/{case['id']}/status-history")).json()

        assert [event["to_status"] for event in history] == [
            "CASE_OPENED",
            "INITIAL_ASSESSMENT",
            "AUDITOR_REQUESTED_DOCUMENTS",
        ]
        assert history[0]["from_status"] is None
        assert history[-1]["note"] == "Notice 1 issued."
