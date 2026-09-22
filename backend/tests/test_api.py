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
            # The end of the ladder, and last on purpose. Without it every
            # completed audit sits at "Audit Report Creation" for the rest of
            # time, and a finished case and one still being drafted are the
            # same row in the caseload.
            "CASE_CLOSED",
        ]
        assert [item["step"] for item in body] == [1, 2, 3, 4, 5, 6, 7]
        assert body[2]["label"] == "Auditor Requested Documents"

    async def test_team_roster_carries_titles_and_caseloads(self, client):
        response = await client.get("/api/team/roster")
        assert response.status_code == 200
        body = response.json()
        assert all(person["title"] for person in body["officers"])
        # Every officer is in one segment or the other, and says which.
        assert all(person["caseload"] in {"SMALL_MEDIUM", "LARGE"} for person in body["officers"])
        assert {person["caseload"] for person in body["officers"]} == {"SMALL_MEDIUM", "LARGE"}
        # Managers and supervisors oversee both, so they hold neither.
        assert all(person["caseload"] == "" for person in body["managers"] + body["supervisors"])

    async def test_validation_rule_catalogue(self, client):
        """The reference page's data, over the wire.

        Asserted as "every check the engines declare" rather than as a count, so
        adding one does not fail this and removing one from the page does.
        """
        from app.investigation.flags import FLAG_DEFINITIONS
        from app.probes.catalogue import catalogue as probe_catalogue
        from app.rules import spec_rules  # noqa: F401 - registers implementations
        from app.rules.recon_catalogue import CATALOGUE as RECONCILIATIONS
        from app.rules.registry import all_rules
        from app.rules.rulebook import rulebook

        response = await client.get("/api/validation-rules")
        assert response.status_code == 200
        body = response.json()

        listed = {
            rule["code"]
            for family in body["families"]
            for group in family["groups"]
            for rule in group["rules"]
        }
        declared = (
            set(rulebook().by_id())
            | {rule.spec.code for rule in all_rules()}
            | {spec.kind.value for spec in RECONCILIATIONS}
            | {probe.key for probe in probe_catalogue()}
            | {flag.code for flag in FLAG_DEFINITIONS}
        )
        assert declared - listed == set()

        # The four tabs, each saying what kind of question it holds.
        assert [family["family"] for family in body["families"]] == [
            "VALIDATION",
            "COMPLETENESS",
            "RECONCILIATION",
            "INVESTIGATION",
        ]
        assert all(family["note"] for family in body["families"])

        # A document the platform reads and checks nothing on is still a group,
        # because that is the answer the page exists to give.
        assert any(group["rules"] == [] for group in body["groups"])

        # And every row says how it is reached and whether it is running.
        rows = [rule for family in body["families"] for group in family["groups"] for rule in group["rules"]]
        assert all(rule["execution"] in {"ARITHMETIC", "MATCHING", "REASONING"} for rule in rows)
        assert all(rule["active"] and rule["switched_off"] is None for rule in rows)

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
        names = {role: {person["name"] for person in people} for role, people in roster.items()}

        suggestion = (await client.get("/api/team/auto-assign")).json()
        assert suggestion["manager"] in names["managers"]
        assert suggestion["supervisor"] in names["supervisors"]
        assert suggestion["officer"] in names["officers"]

    async def test_auto_assign_offers_an_officer_who_may_take_the_taxpayer(self, client):
        """A suggestion the auditor has to correct teaches them to ignore it."""
        roster = (await client.get("/api/team/roster")).json()
        segment = {person["name"]: person["caseload"] for person in roster["officers"]}

        for size, expected in (("LARGE", "LARGE"), ("SMALL", "SMALL_MEDIUM"), ("MEDIUM", "SMALL_MEDIUM")):
            for _ in range(12):  # the choice is random; one pass proves nothing
                suggestion = (await client.get(f"/api/team/auto-assign?size={size}")).json()
                assert segment[suggestion["officer"]] == expected


class TestCaseloadSegregation:
    """An officer holds small/medium taxpayers or large ones, never both.

    Checked when the case is created rather than flagged on a screen later,
    because a case already opened against the wrong officer is one somebody has
    to notice, unpick and reassign.
    """

    async def test_a_large_taxpayer_is_refused_to_a_small_medium_officer(self, client, case_payload):
        case_payload["taxpayer"]["size"] = "LARGE"
        case_payload["team"]["officer"] = "Mohammed Al-Balawi"

        response = await client.post("/api/cases", json=case_payload)
        assert response.status_code == 409, response.text
        detail = response.json()["detail"]
        assert "Mohammed Al-Balawi" in detail
        assert "small and medium" in detail.lower()
        assert "never both" in detail.lower()

    async def test_a_medium_taxpayer_is_refused_to_a_large_officer(self, client, case_payload):
        case_payload["taxpayer"]["size"] = "MEDIUM"
        case_payload["team"]["officer"] = "Sara Al-Juhani"

        response = await client.post("/api/cases", json=case_payload)
        assert response.status_code == 409, response.text
        assert "large taxpayers" in response.json()["detail"].lower()

    async def test_the_matching_assignment_goes_through(self, client, case_payload):
        case_payload["taxpayer"]["size"] = "LARGE"
        case_payload["team"]["officer"] = "Sara Al-Juhani"

        response = await client.post("/api/cases", json=case_payload)
        assert response.status_code == 201, response.text
        assert response.json()["team"]["officer"] == "Sara Al-Juhani"

    async def test_the_list_filters_to_one_officer(self, client, case_payload):
        case_payload["team"]["officer"] = "Turki Al-Malki"
        assert (await client.post("/api/cases", json=case_payload)).status_code == 201

        mine = (await client.get("/api/cases?officer=Turki Al-Malki")).json()
        assert mine, "the officer's own case did not come back"
        assert all(case["team"]["officer"] == "Turki Al-Malki" for case in mine)

        others = (await client.get("/api/cases?officer=Omar Al-Sudairi")).json()
        assert all(case["team"]["officer"] == "Omar Al-Sudairi" for case in others)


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

    async def test_accepts_a_taxpayer_with_no_activity_recorded(self, client, case_payload):
        """The sector is optional: a case may be raised before it is classified."""
        case_payload["taxpayer"]["activity_codes"] = []

        response = await client.post("/api/cases", json=case_payload)

        assert response.status_code == 201
        assert response.json()["taxpayer"]["activity_codes"] == []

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


def test_no_schema_name_is_defined_twice() -> None:
    """A shadowed schema class type checks and fails at the first request.

    `schemas.py` is long enough that a name added at the bottom can quietly
    replace one near the top: `LegOut` was a reconciliation leg and became an
    enquiry leg, and every reconciliation view broke at serialisation rather
    than at import. Python has no warning for this and neither did ruff, so it
    is checked here - against the file's text rather than the module, because a
    module only ever holds the survivor.
    """
    import ast
    from pathlib import Path

    source = Path(__file__).resolve().parents[1] / "app" / "investigation" / "schemas.py"
    names = [node.name for node in ast.parse(source.read_text()).body if isinstance(node, ast.ClassDef)]
    duplicated = sorted({name for name in names if names.count(name) > 1})

    assert duplicated == [], f"defined more than once in schemas.py: {', '.join(duplicated)}"
