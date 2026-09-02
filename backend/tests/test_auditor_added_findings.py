"""Findings the auditor writes themselves, against no flag.

An audit finds things the rulebook does not look for. Until this existed the
only route into the findings table was confirming a flag, so anything the
checks did not raise either fell out of the file or got forced onto whichever
rule half fitted - and that second outcome is the worse one, because it puts a
measured population behind a conclusion that was reached by judgement.

What is locked in here is the separation. An auditor-added finding is stored,
reported and labelled as the auditor's, never as a measured result; it does not
settle a flag it has no relationship with; and a finding they recorded as a
question does not become an assessment against the taxpayer because a total
summed everything in the table.
"""

import pytest

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _files(name, data, content_type=XLSX):
    return [("files", (name, data, content_type))]


async def _add(client, case_id, **fields) -> dict:
    payload = {
        "title": "Hospitality recovered on staff entertainment",
        "statement": "Input tax was recovered on three staff dinners in November.",
        **fields,
    }
    response = await client.post(f"/api/cases/{case_id}/investigation/findings", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


async def _findings(client, case_id) -> list[dict]:
    response = await client.get(f"/api/cases/{case_id}/investigation/findings")
    assert response.status_code == 200, response.text
    return response.json()


async def _confirm_a_flag(client, case_id) -> dict:
    """The other route in: a flag the engine raised, confirmed by a person."""
    flags = (await client.get(f"/api/cases/{case_id}/investigation/flags")).json()["flags"]
    target = next(f for f in flags if f["vat_impact"] is not None)
    await client.post(
        f"/api/cases/{case_id}/investigation/flags/{target['flag_id']}/decision",
        json={"decision": "CONFIRM_FINDING", "rationale": "Unexplained after review."},
    )
    outcome = (await client.get(f"/api/cases/{case_id}/investigation/outcome")).json()
    return next(f for f in outcome["findings"] if f["flag_id"] == target["flag_id"])


class TestWritingOne:
    async def test_a_title_and_a_description_are_enough(self, client, investigated):
        """Everything else the audit may not know yet, and demanding it would
        push the auditor to enter a figure they have not established."""
        finding = await _add(client, investigated)
        assert finding["origin"] == "AUDITOR_ADDED"
        assert finding["flag_id"] is None
        assert finding["flag_code"] == ""
        assert finding["vat_impact"] is None
        assert finding["amount"] is None

    async def test_it_defaults_to_a_question_rather_than_a_conclusion(self, client, investigated):
        """An auditor noticing something mid-audit is usually recording a lead.
        Defaulting to CONFIRMED would assess it on their behalf."""
        finding = await _add(client, investigated)
        assert finding["status"] == "POTENTIAL_ISSUE"
        assert finding["status_label"] == "Potential issue"

    async def test_every_field_the_auditor_offered_is_kept(self, client, investigated):
        finding = await _add(
            client,
            investigated,
            status="CONFIRMED",
            category="PURCHASE",
            rationale="Blocked under the entertainment restriction.",
            amount="12000.00",
            vat_impact="1800.00",
            period_from="2025-11-01",
            period_to="2025-11-30",
            related_reference="Invoice INV-88213",
            regulatory_reference="Article 50",
            regulation_article="50",
            supporting_evidence=["purchase-register row 412"],
            auditor_comment="Raised with the supervisor before recording.",
        )
        assert finding["category"] == "PURCHASE"
        assert finding["vat_impact"] == "1800.00"
        assert finding["period_from"] == "2025-11-01"
        assert finding["period_to"] == "2025-11-30"
        assert finding["related_reference"] == "Invoice INV-88213"
        assert finding["regulatory_reference"] == "Article 50"
        assert finding["supporting_evidence"] == ["purchase-register row 412"]

    async def test_a_finding_with_nothing_written_in_it_is_refused(self, client, investigated):
        response = await client.post(
            f"/api/cases/{investigated}/investigation/findings",
            json={"title": "   ", "statement": "Something happened."},
        )
        assert response.status_code == 422

    async def test_it_records_who_wrote_it(self, client, investigated):
        """There is no decision row behind it carrying a name, so the finding
        carries one itself - an unattributable finding is not reviewable."""
        finding = await _add(client, investigated)
        assert finding["created_by"]

    async def test_nothing_was_seeded_so_nothing_was_overridden(self, client, investigated):
        finding = await _add(client, investigated)
        assert finding["auditor_edited"] is False


class TestItSitsBesideTheSystemsOwn:
    async def test_both_routes_reach_the_same_list(self, client, investigated):
        confirmed = await _confirm_a_flag(client, investigated)
        added = await _add(client, investigated)
        listed = {f["id"]: f for f in await _findings(client, investigated)}
        assert confirmed["id"] in listed
        assert added["id"] in listed
        assert listed[confirmed["id"]]["origin"] == "SYSTEM_CONFIRMED"
        assert listed[added["id"]]["origin"] == "AUDITOR_ADDED"

    async def test_the_outcome_carries_it_too(self, client, investigated):
        """The findings screen reads the outcome. A finding missing from there
        is a finding the auditor cannot see, whatever the table holds."""
        added = await _add(client, investigated)
        view = (await client.get(f"/api/cases/{investigated}/investigation/outcome")).json()
        assert added["id"] in {f["id"] for f in view["findings"]}

    async def test_one_written_before_any_round_is_still_on_the_outcome(self, client, case_id):
        """Noticing something on day one is a legitimate moment, and the outcome
        must not report zero findings on a case that has one.

        Found by using it: the no-round branch of the outcome returned an empty
        findings list, because nothing the engine produces can exist before a
        round. Nothing the *auditor* writes obeys that, and the findings screen
        showed an empty state over a finding that had just been saved.
        """
        added = await _add(client, case_id, status="CONFIRMED", vat_impact="900.00")
        view = (await client.get(f"/api/cases/{case_id}/investigation/outcome")).json()
        assert view["round_number"] == 0
        assert [f["id"] for f in view["findings"]] == [added["id"]]
        assert view["counters"]["findings"] == 1
        assert view["counters"]["confirmed_vat_impact"] == "900.00"

    async def test_a_flagless_finding_is_not_dropped_by_the_join(self, client, investigated):
        """The defect this exists to prevent: findings_for inner-joined the flag
        table, so a finding with no flag vanished without a word - and the ones
        that vanish are precisely the ones no check raised."""
        await _add(client, investigated)
        await _add(client, investigated, title="Second", statement="Another one.")
        assert len(await _findings(client, investigated)) == 2

    async def test_it_settles_no_flag(self, client, investigated):
        """It answers no flag, so it must not quietly close one. An issue the
        engine still has open stays open."""
        before = (await client.get(f"/api/cases/{investigated}/investigation/outcome")).json()
        await _add(client, investigated, status="CONFIRMED")
        after = (await client.get(f"/api/cases/{investigated}/investigation/outcome")).json()
        assert after["counters"]["open_flags"] == before["counters"]["open_flags"]
        assert len(after["unresolved_issues"]) == len(before["unresolved_issues"])


class TestWhatCountsAsAssessed:
    async def test_a_potential_issue_is_not_added_to_the_confirmed_total(self, client, investigated):
        """A figure against a question is not an assessment. Summing the whole
        findings table would propose one the auditor never reached."""
        await _add(client, investigated, vat_impact="5000.00")
        view = (await client.get(f"/api/cases/{investigated}/investigation/outcome")).json()
        assert view["counters"]["confirmed_vat_impact"] is None
        assert view["counters"]["findings"] == 0

    async def test_confirming_it_brings_the_figure_in(self, client, investigated):
        finding = await _add(client, investigated, vat_impact="5000.00")
        await client.patch(
            f"/api/cases/{investigated}/investigation/findings/{finding['id']}",
            json={"status": "CONFIRMED"},
        )
        view = (await client.get(f"/api/cases/{investigated}/investigation/outcome")).json()
        assert view["counters"]["confirmed_vat_impact"] == "5000.00"
        assert view["counters"]["findings"] == 1

    async def test_requires_further_investigation_is_also_not_assessed(self, client, investigated):
        await _add(
            client,
            investigated,
            vat_impact="5000.00",
            status="REQUIRES_FURTHER_INVESTIGATION",
        )
        view = (await client.get(f"/api/cases/{investigated}/investigation/outcome")).json()
        assert view["counters"]["confirmed_vat_impact"] is None

    async def test_leaving_one_unconcluded_is_warned_about_at_sign_off(self, client, investigated):
        """It does not block - nothing here does - but finalizing would leave
        the auditor's own note out of the report, and silence about that is
        how work gets lost."""
        await _add(client, investigated)
        view = (await client.get(f"/api/cases/{investigated}/investigation/outcome")).json()
        codes = {w["code"] for w in view["warnings"]}
        assert "FINDINGS_NOT_CONCLUDED" in codes


class TestEditingAndRemoving:
    async def test_it_is_editable_like_any_other(self, client, investigated):
        finding = await _add(client, investigated)
        response = await client.patch(
            f"/api/cases/{investigated}/investigation/findings/{finding['id']}",
            json={
                "title": "Entertainment input tax",
                "status": "CONFIRMED",
                "category": "PURCHASE",
                "vat_impact": "1800.00",
                "related_reference": "INV-88213",
            },
        )
        assert response.status_code == 200, response.text
        edited = response.json()
        assert edited["title"] == "Entertainment input tax"
        assert edited["status"] == "CONFIRMED"
        assert edited["category"] == "PURCHASE"
        assert edited["related_reference"] == "INV-88213"
        assert edited["auditor_edited"] is True

    async def test_a_field_sent_as_null_is_erased_and_an_absent_one_is_not(self, client, investigated):
        """The two arrive as the same value and mean opposite things.

        Found by using it: clearing one end of a period did nothing, because a
        null period_from was read as "not supplied" the way an omitted one is.
        The request knows which it sent, so that is what decides.
        """
        finding = await _add(
            client,
            investigated,
            period_from="2025-11-01",
            period_to="2025-11-30",
            vat_impact="1800.00",
        )
        edited = (
            await client.patch(
                f"/api/cases/{investigated}/investigation/findings/{finding['id']}",
                json={"period_from": None},
            )
        ).json()
        assert edited["period_from"] is None
        assert edited["period_to"] == "2025-11-30"  # absent, so untouched
        assert edited["vat_impact"] == "1800.00"  # absent, so untouched

    async def test_clearing_a_period_or_a_category_is_explicit(self, client, investigated):
        finding = await _add(
            client, investigated, period_from="2025-11-01", period_to="2025-11-30", category="SALES"
        )
        untouched = (
            await client.patch(
                f"/api/cases/{investigated}/investigation/findings/{finding['id']}",
                json={"title": "Renamed"},
            )
        ).json()
        assert untouched["period_from"] == "2025-11-01"
        assert untouched["category"] == "SALES"

        cleared = (
            await client.patch(
                f"/api/cases/{investigated}/investigation/findings/{finding['id']}",
                json={"clear_period": True, "clear_category": True},
            )
        ).json()
        assert cleared["period_from"] is None
        assert cleared["period_to"] is None
        assert cleared["category"] is None

    async def test_the_auditor_can_remove_their_own(self, client, investigated):
        finding = await _add(client, investigated)
        response = await client.delete(f"/api/cases/{investigated}/investigation/findings/{finding['id']}")
        assert response.status_code == 204
        assert await _findings(client, investigated) == []

    async def test_a_confirmed_finding_is_not_deleted_from_the_side(self, client, investigated):
        """It is the record of a decision somebody made on a flag. Removing it
        would leave that decision standing with nothing to show for it; the way
        back is to decide the flag again."""
        finding = await _confirm_a_flag(client, investigated)
        response = await client.delete(f"/api/cases/{investigated}/investigation/findings/{finding['id']}")
        assert response.status_code == 409
        assert "flag" in response.json()["detail"].lower()


class TestSupportingFiles:
    async def test_a_document_on_the_case_can_stand_behind_it(self, client, investigated):
        documents = (await client.get(f"/api/cases/{investigated}/documents")).json()
        target = documents[0]
        finding = await _add(client, investigated, attachment_document_ids=[target["id"]])
        assert [a["document_id"] for a in finding["attachments"]] == [target["id"]]
        assert finding["attachments"][0]["working_paper"] is False

    async def test_a_document_that_is_not_on_this_case_is_not_linked(self, client, investigated):
        """A finding must never cite a file this taxpayer never had, so an id
        that names nothing on the case is dropped rather than stored."""
        finding = await _add(
            client,
            investigated,
            attachment_document_ids=["00000000-0000-0000-0000-0000000000ff"],
        )
        assert finding["attachments"] == []

    async def test_the_auditors_own_paper_is_stored_as_a_working_paper(self, client, investigated):
        finding = await _add(client, investigated)
        response = await client.post(
            f"/api/cases/{investigated}/investigation/findings/{finding['id']}/attachments",
            files=_files("screenshot.png", b"\x89PNG not really", "image/png"),
        )
        assert response.status_code == 200, response.text
        assert response.json()["rejected"] == []
        attachments = response.json()["finding"]["attachments"]
        assert [a["filename"] for a in attachments] == ["screenshot.png"]
        assert attachments[0]["working_paper"] is True

    async def test_a_working_paper_never_becomes_a_dataset(self, client, investigated):
        """The reason it has its own pack: a screenshot of a ledger extract read
        as the ledger would put a population of nothing behind every check."""
        before = (await client.get(f"/api/cases/{investigated}/investigation/summary")).json()
        finding = await _add(client, investigated)
        await client.post(
            f"/api/cases/{investigated}/investigation/findings/{finding['id']}/attachments",
            files=_files("workpaper.xlsx", b"not a workbook at all", "application/octet-stream"),
        )
        after = (await client.get(f"/api/cases/{investigated}/investigation/summary")).json()
        assert after["pack"] == before["pack"]

    async def test_a_file_already_on_the_case_as_evidence_is_refused(self, client, investigated):
        """What was received and what we made must never be confused. The
        auditor is told to link it rather than upload a second copy."""
        documents = (await client.get(f"/api/cases/{investigated}/documents")).json()
        target = documents[0]
        raw = await client.get(f"/api/cases/{investigated}/documents/{target['id']}/download")
        finding = await _add(client, investigated)
        response = await client.post(
            f"/api/cases/{investigated}/investigation/findings/{finding['id']}/attachments",
            files=_files(target["filename"], raw.content),
        )
        assert response.status_code == 200
        assert response.json()["finding"]["attachments"] == []
        assert "received" in response.json()["rejected"][0]["reason"]

    async def test_detaching_a_working_paper_discards_it(self, client, investigated):
        finding = await _add(client, investigated)
        attached = (
            await client.post(
                f"/api/cases/{investigated}/investigation/findings/{finding['id']}/attachments",
                files=_files("note.png", b"\x89PNG note", "image/png"),
            )
        ).json()["finding"]
        document_id = attached["attachments"][0]["document_id"]

        response = await client.delete(
            f"/api/cases/{investigated}/investigation/findings/{finding['id']}/attachments/{document_id}"
        )
        assert response.status_code == 200
        assert response.json()["finding"]["attachments"] == []
        listed = (await client.get(f"/api/cases/{investigated}/documents")).json()
        assert document_id not in {d["id"] for d in listed}

    async def test_replacing_the_linked_documents_leaves_working_papers_alone(self, client, investigated):
        """They are attached by upload rather than by id, so a replacement list
        that does not mention them must not silently detach them."""
        documents = (await client.get(f"/api/cases/{investigated}/documents")).json()
        finding = await _add(client, investigated, attachment_document_ids=[documents[0]["id"]])
        await client.post(
            f"/api/cases/{investigated}/investigation/findings/{finding['id']}/attachments",
            files=_files("note.png", b"\x89PNG note", "image/png"),
        )
        edited = (
            await client.patch(
                f"/api/cases/{investigated}/investigation/findings/{finding['id']}",
                json={"attachment_document_ids": [documents[1]["id"]]},
            )
        ).json()
        kept = {a["filename"] for a in edited["attachments"] if a["working_paper"]}
        linked = {a["document_id"] for a in edited["attachments"] if not a["working_paper"]}
        assert kept == {"note.png"}
        assert linked == {documents[1]["id"]}


class TestTheReportSaysWhereItCameFrom:
    async def test_a_confirmed_one_reaches_the_report_and_is_labelled(self, client, investigated):
        from tests.test_correspondence_outcome_report import (
            _clear_blocking_exceptions,
            _finalize,
        )

        await _add(
            client,
            investigated,
            status="CONFIRMED",
            vat_impact="1800.00",
            statement="Input tax recovered on staff entertainment.",
        )
        await _clear_blocking_exceptions(client, investigated)
        await _finalize(client, investigated)
        response = await client.post(f"/api/cases/{investigated}/investigation/report", json={})
        assert response.status_code == 201, response.text
        text = str(response.json())
        assert "Input tax recovered on staff entertainment." in text
        assert "not by an automated check" in text

    async def test_an_unconcluded_one_does_not(self, client, investigated):
        """It stays on the file and on the findings screen. Putting it in the
        report would state as concluded something the auditor did not."""
        from tests.test_correspondence_outcome_report import (
            _clear_blocking_exceptions,
            _finalize,
        )

        await _add(
            client,
            investigated,
            statement="A lead worth chasing in the next round.",
        )
        await _clear_blocking_exceptions(client, investigated)
        await _finalize(client, investigated)
        report = (await client.post(f"/api/cases/{investigated}/investigation/report", json={})).json()
        assert "A lead worth chasing" not in str(report)
        assert await _findings(client, investigated)


class TestClearingTheAnalysis:
    async def test_the_auditors_own_finding_survives(self, client, investigated):
        """Clearing removes what the platform concluded. Re-running the engine
        will never reproduce a finding it never raised, so erasing one would
        destroy work rather than reset a computation."""
        await _confirm_a_flag(client, investigated)
        added = await _add(client, investigated)
        response = await client.delete(f"/api/cases/{investigated}/investigation/rounds")
        assert response.status_code == 200, response.text
        remaining = await _findings(client, investigated)
        assert [f["id"] for f in remaining] == [added["id"]]


@pytest.mark.parametrize("status", ["POTENTIAL_ISSUE", "CONFIRMED", "REQUIRES_FURTHER_INVESTIGATION"])
async def test_each_status_the_auditor_may_choose_round_trips(client, investigated, status):
    finding = await _add(client, investigated, status=status)
    assert finding["status"] == status
    assert finding["status_label"]
