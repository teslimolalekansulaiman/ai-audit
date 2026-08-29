"""Integration tests for the HTTP API."""

import copy

import pytest


class TestReferenceEndpoints:
    async def test_health(self, client):
        response = await client.get("/health")
        assert response.status_code == 200
        assert response.json() == {"status": "ok"}

    async def test_activities_catalogue(self, client):
        response = await client.get("/api/activities")
        assert response.status_code == 200
        body = response.json()
        assert len(body["sections"]) == 21
        assert len(body["activities"]) == 87
        assert {"code": "G", "label": body["sections"][6]["label"]}["code"] == "G"
        assert all(activity["section"] for activity in body["activities"])

    async def test_statuses_in_workflow_order(self, client):
        response = await client.get("/api/statuses")
        assert response.status_code == 200
        body = response.json()
        assert [item["value"] for item in body] == [
            "CASE_OPENED",
            "INITIAL_ASSESSMENT",
            "AUDITOR_REQUESTED_DOCUMENTS",
            "DOCUMENTS_RECEIVED_ANALYSIS",
            "TECHNICAL_ASSESSMENT",
            "AUDIT_REPORT_CREATION",
        ]
        assert [item["step"] for item in body] == [1, 2, 3, 4, 5, 6]
        assert body[2]["label"] == "Auditor Requested Documents"

    async def test_validation_rule_catalogue(self, client):
        """The reference page's data, over the wire.

        Asserted as "every rule the engines declare" rather than as a count, so
        adding a rule does not fail this and removing one from the page does.
        """
        from app.rules import spec_rules  # noqa: F401 - registers implementations
        from app.rules.registry import all_rules
        from app.rules.rulebook import rulebook

        response = await client.get("/api/validation-rules")
        assert response.status_code == 200
        groups = response.json()["groups"]

        listed = {rule["code"] for group in groups for rule in group["rules"]}
        declared = set(rulebook().by_id()) | {rule.spec.code for rule in all_rules()}
        assert declared - listed == set()

        # A document the platform reads and checks nothing on is still a group,
        # because that is the answer the page exists to give.
        assert any(group["rules"] == [] for group in groups)

    async def test_taxpayer_sizes(self, client):
        response = await client.get("/api/taxpayer-sizes")
        assert response.status_code == 200
        assert response.json() == [
            {"value": "SMALL", "label": "Small"},
            {"value": "MEDIUM", "label": "Medium"},
            {"value": "LARGE", "label": "Large"},
        ]

    async def test_team_roster_and_auto_assign(self, client):
        roster = (await client.get("/api/team/roster")).json()
        assert roster["managers"] and roster["supervisors"] and roster["officers"]

        suggestion = (await client.get("/api/team/auto-assign")).json()
        assert suggestion["manager"] in roster["managers"]
        assert suggestion["supervisor"] in roster["supervisors"]
        assert suggestion["officer"] in roster["officers"]


class TestCreateCase:
    async def test_creates_case_with_allocated_number(self, client, case_payload):
        response = await client.post("/api/cases", json=case_payload)
        assert response.status_code == 201, response.text
        body = response.json()

        assert body["case_number"].startswith("VAT-")
        assert body["status"] == "CASE_OPENED"
        assert body["status_label"] == "Case Opened"
        assert body["days_since_status_update"] == 0
        assert body["tax_type"] == "VAT"
        assert body["place_of_audit"] == "DESK_AUDIT"
        assert body["taxpayer"]["activity_codes"] == ["10", "46"]
        assert body["taxpayer"]["size"] == "MEDIUM"
        assert body["taxpayer"]["size_label"] == "Medium"
        assert body["team"]["manager"] == "Faisal Al-Harbi"

    async def test_honours_explicit_case_number(self, client, case_payload):
        case_payload["case_number"] = "VAT-2026-04242"
        response = await client.post("/api/cases", json=case_payload)
        assert response.status_code == 201
        assert response.json()["case_number"] == "VAT-2026-04242"

    async def test_rejects_duplicate_case_number(self, client, case_payload):
        case_payload["case_number"] = "VAT-2026-04242"
        assert (await client.post("/api/cases", json=case_payload)).status_code == 201

        second = copy.deepcopy(case_payload)
        second["taxpayer"]["tin"] = "3011111111"
        second["taxpayer"]["vat_number"] = "301111111100103"
        response = await client.post("/api/cases", json=second)
        assert response.status_code == 409
        assert "already in use" in response.json()["detail"]

    async def test_allocates_sequential_numbers(self, client, case_payload):
        first = (await client.post("/api/cases", json=case_payload)).json()

        second = copy.deepcopy(case_payload)
        second["taxpayer"]["tin"] = "3011111111"
        second["taxpayer"]["vat_number"] = "301111111100103"
        second_body = (await client.post("/api/cases", json=second)).json()

        assert int(second_body["case_number"][-5:]) == int(first["case_number"][-5:]) + 1

    async def test_next_number_endpoint_matches_allocation(self, client, case_payload):
        predicted = (await client.get("/api/cases/next-number")).json()["case_number"]
        created = (await client.post("/api/cases", json=case_payload)).json()
        assert created["case_number"] == predicted

    async def test_reuses_taxpayer_across_cases(self, client, case_payload):
        first = (await client.post("/api/cases", json=case_payload)).json()
        second = (await client.post("/api/cases", json=case_payload)).json()
        assert first["taxpayer"]["id"] == second["taxpayer"]["id"]
        assert first["case_number"] != second["case_number"]

    async def test_clears_findings_when_not_audited_before(self, client, case_payload):
        case_payload["audited_before"] = False
        response = await client.post("/api/cases", json=case_payload)
        assert response.status_code == 201
        assert response.json()["previous_findings"] == ""


class TestCreateCaseValidation:
    @pytest.mark.parametrize(
        "field,value",
        [
            ("tin", "1087654321"),
            ("tin", "30876"),
            ("vat_number", "308765432100104"),
            ("vat_number", "30876543210010"),
            ("contact_phone", "+14155552671"),
            ("email", "not-an-email"),
            ("activity_codes", []),
            ("activity_codes", ["ZZ"]),
            ("size", "ENORMOUS"),
            ("name", ""),
        ],
    )
    async def test_rejects_bad_taxpayer_field(self, client, case_payload, field, value):
        case_payload["taxpayer"][field] = value
        response = await client.post("/api/cases", json=case_payload)
        assert response.status_code == 422, response.text

    async def test_rejects_vat_not_matching_tin(self, client, case_payload):
        case_payload["taxpayer"]["vat_number"] = "399999999900103"
        response = await client.post("/api/cases", json=case_payload)
        assert response.status_code == 422
        assert "match the taxpayer TIN" in response.text

    async def test_rejects_inverted_tax_period(self, client, case_payload):
        case_payload["tax_period_from"] = "2025-12-31"
        case_payload["tax_period_to"] = "2025-01-01"
        response = await client.post("/api/cases", json=case_payload)
        assert response.status_code == 422
        assert "on or after the start date" in response.text

    async def test_requires_findings_when_audited_before(self, client, case_payload):
        case_payload["previous_findings"] = "   "
        response = await client.post("/api/cases", json=case_payload)
        assert response.status_code == 422
        assert "previous audit found" in response.text

    async def test_rejects_malformed_case_number(self, client, case_payload):
        case_payload["case_number"] = "CASE-1"
        response = await client.post("/api/cases", json=case_payload)
        assert response.status_code == 422

    async def test_deduplicates_activity_codes(self, client, case_payload):
        case_payload["taxpayer"]["activity_codes"] = ["46", "10", "46"]
        response = await client.post("/api/cases", json=case_payload)
        assert response.status_code == 201
        assert response.json()["taxpayer"]["activity_codes"] == ["46", "10"]


class TestListAndFilter:
    async def _seed_two(self, client, case_payload):
        await client.post("/api/cases", json=case_payload)
        other = copy.deepcopy(case_payload)
        other["taxpayer"].update(
            {"name": "Hail Cement Co.", "tin": "3011111111", "vat_number": "301111111100103"}
        )
        await client.post("/api/cases", json=other)

    async def test_lists_all_cases(self, client, case_payload):
        await self._seed_two(client, case_payload)
        response = await client.get("/api/cases")
        assert response.status_code == 200
        assert len(response.json()) == 2

    async def test_searches_by_company_name(self, client, case_payload):
        await self._seed_two(client, case_payload)
        body = (await client.get("/api/cases", params={"search": "hail"})).json()
        assert [case["taxpayer"]["name"] for case in body] == ["Hail Cement Co."]

    async def test_searches_by_tin(self, client, case_payload):
        await self._seed_two(client, case_payload)
        body = (await client.get("/api/cases", params={"search": "308 765 4321"})).json()
        assert [case["taxpayer"]["tin"] for case in body] == ["3087654321"]

    async def test_searches_by_case_number(self, client, case_payload):
        await self._seed_two(client, case_payload)
        number = (await client.get("/api/cases")).json()[0]["case_number"]
        body = (await client.get("/api/cases", params={"search": number})).json()
        assert len(body) == 1

    async def test_filters_by_status(self, client, case_payload):
        await self._seed_two(client, case_payload)
        assert len((await client.get("/api/cases", params={"status": "CASE_OPENED"})).json()) == 2
        assert len((await client.get("/api/cases", params={"status": "TECHNICAL_ASSESSMENT"})).json()) == 0

    async def test_rejects_unknown_status_filter(self, client):
        assert (await client.get("/api/cases", params={"status": "NOPE"})).status_code == 422


class TestStatusTransitions:
    async def test_moves_case_forward(self, client, case_payload):
        created = (await client.post("/api/cases", json=case_payload)).json()
        response = await client.patch(
            f"/api/cases/{created['id']}/status",
            json={"status": "AUDITOR_REQUESTED_DOCUMENTS", "note": "Notice 1 issued."},
        )
        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "AUDITOR_REQUESTED_DOCUMENTS"
        assert body["status_label"] == "Auditor Requested Documents"
        assert body["days_since_status_update"] == 0

    async def test_rejects_no_op_transition(self, client, case_payload):
        created = (await client.post("/api/cases", json=case_payload)).json()
        response = await client.patch(f"/api/cases/{created['id']}/status", json={"status": "CASE_OPENED"})
        assert response.status_code == 409
        assert "already at status" in response.json()["detail"]

    async def test_unknown_case_returns_404(self, client):
        response = await client.patch(
            "/api/cases/00000000-0000-0000-0000-000000000000/status",
            json={"status": "INITIAL_ASSESSMENT"},
        )
        assert response.status_code == 404

    async def test_fetches_single_case(self, client, case_payload):
        created = (await client.post("/api/cases", json=case_payload)).json()
        response = await client.get(f"/api/cases/{created['id']}")
        assert response.status_code == 200
        assert response.json()["case_number"] == created["case_number"]
