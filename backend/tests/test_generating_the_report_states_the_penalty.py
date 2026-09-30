"""Pressing generate produces a document that states the penalty.

The end of the whole feature, tested the way it is used rather than in parts.
Everything else about the penalty is checked in
``test_the_penalty_is_the_auditors_and_the_report_says_so`` - what is checked
here is that the act an auditor performs produces the artefact they expect.

It exists because that failed once in a way nothing caught. The three columns
were stored on the row, shown on the screen and written to the event log, and
reached no section block - and ``export_docx`` writes out section blocks. An
auditor could set a referral of fifty thousand, press Download as Word, and
receive a document silent about it. Every part was working and the feature was
not, which is the class of fault only an end-to-end test sees.

So this posts what the screen posts, including the amount as a string because
that is what crosses the wire, and then reads the figure back out of the
generated .docx.
"""

import io
import zipfile

import pytest

pytestmark = pytest.mark.anyio


async def _confirm_a_finding(client, case_id) -> None:
    flags = (await client.get(f"/api/cases/{case_id}/investigation/flags")).json()["flags"]
    target = next(f for f in flags if f["vat_impact"] is not None)
    await client.post(
        f"/api/cases/{case_id}/investigation/flags/{target['flag_id']}/decision",
        json={"decision": "CONFIRM_FINDING", "rationale": "Unexplained after review."},
    )


async def _finalize(client, case_id) -> None:
    response = await client.post(
        f"/api/cases/{case_id}/investigation/outcome/finalize",
        json={"acknowledge_warnings": True, "finalized_by": "Sara Al-Juhani"},
    )
    assert response.status_code == 201, response.text


def _docx_text(payload: bytes) -> str:
    """Every run of text in the document, as one string."""
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        return archive.read("word/document.xml").decode("utf-8")


#: What the screen sends. The amount is a string on purpose: the column is
#: Numeric(18,2) and a JS number would round the largest figures anybody enters.
REFERRED = {
    "template_key": None,
    "penalty_position": "REFERRED",
    "penalty_amount": "50000.00",
    "penalty_reason": "Records not produced despite the full standard; assessed on available information.",
}


class TestPressingGenerate:
    async def test_it_produces_a_report(self, client, investigated):
        await _confirm_a_finding(client, investigated)
        await _finalize(client, investigated)

        response = await client.post(f"/api/cases/{investigated}/investigation/report", json=REFERRED)
        assert response.status_code == 201, response.text
        report = response.json()
        assert report["penalty_position"] == "REFERRED"
        assert report["penalty_amount"] == "50000.00"
        assert report["penalty_reason"].startswith("Records not produced")

    async def test_and_the_report_it_produces_states_the_penalty(self, client, investigated):
        """On a block, which is what the export writes out. Stored and shown is
        not the same as stated, and this is the difference."""
        await _confirm_a_finding(client, investigated)
        await _finalize(client, investigated)
        report = (await client.post(f"/api/cases/{investigated}/investigation/report", json=REFERRED)).json()

        blocks = [
            block
            for section in report["sections"]
            for block in section["blocks"]
            if block["field_source"] == "report.penalty"
        ]
        assert blocks, "the template offered no field for the penalty on this case"
        assert blocks[0]["label"] == "Penalties imposed"
        assert "SAR 50,000.00" in blocks[0]["value"]
        assert "Records not produced" in blocks[0]["value"]

    async def test_and_the_downloaded_document_says_it(self, client, investigated):
        """The whole point. A figure that reaches the screen and not the file
        is a figure the auditor will be asked about and cannot show."""
        await _confirm_a_finding(client, investigated)
        await _finalize(client, investigated)
        await client.post(f"/api/cases/{investigated}/investigation/report", json=REFERRED)

        exported = await client.get(f"/api/cases/{investigated}/investigation/report/export")
        assert exported.status_code == 200, exported.text
        text = _docx_text(exported.content)
        assert "SAR 50,000.00" in text
        assert "Records not produced" in text

    async def test_not_applicable_generates_the_report_as_it_always_did(self, client, investigated):
        """The commonest case, and the one that must not have changed.

        Most audits raise no penalty question at all. On those the report has
        to come out exactly as it did before any of this existed - the field
        left for the auditor, not carrying a sentence about a penalty nobody
        imposed. "Penalties imposed" asks what was imposed, and "not
        applicable" is the audit saying none was.
        """
        await _confirm_a_finding(client, investigated)
        await _finalize(client, investigated)
        response = await client.post(
            f"/api/cases/{investigated}/investigation/report",
            json={
                "template_key": None,
                "penalty_position": "NOT_APPLICABLE",
                "penalty_amount": None,
                "penalty_reason": "",
            },
        )
        assert response.status_code == 201, response.text
        report = response.json()
        assert report["penalty_position"] == "NOT_APPLICABLE"

        penalty = [
            block
            for section in report["sections"]
            for block in section["blocks"]
            if block["field_source"] == "report.penalty"
        ]
        assert penalty, "the field should still be on the report"
        assert penalty[0]["value"] == "", "nothing was imposed, so nothing is stated"
        assert penalty[0]["source"] == "NEEDS_AUDITOR_INPUT"

    async def test_and_the_document_says_nothing_about_a_penalty(self, client, investigated):
        """Which is the whole of "as it used to be": a report on an audit that
        raised no penalty reads as one."""
        await _confirm_a_finding(client, investigated)
        await _finalize(client, investigated)
        await client.post(
            f"/api/cases/{investigated}/investigation/report",
            json={
                "template_key": None,
                "penalty_position": "NOT_APPLICABLE",
                "penalty_amount": None,
                "penalty_reason": "",
            },
        )
        text = _docx_text(
            (await client.get(f"/api/cases/{investigated}/investigation/report/export")).content
        )
        assert "Not applicable" not in text

    async def test_the_position_is_still_on_the_record(self, client, investigated):
        """Silent in the document is not silent on the file. What the auditor
        chose stays on the row and on the event log, so the question "who said
        no penalty arose, and when" has an answer."""
        await _confirm_a_finding(client, investigated)
        await _finalize(client, investigated)
        await client.post(
            f"/api/cases/{investigated}/investigation/report",
            json={
                "template_key": None,
                "penalty_position": "NOT_APPLICABLE",
                "penalty_amount": None,
                "penalty_reason": "",
            },
        )
        timeline = (await client.get(f"/api/cases/{investigated}/investigation/timeline")).json()
        drafted = [e for e in timeline["entries"] if e["event_type"] == "REPORT_DRAFTED"]
        assert drafted, "generating a report records an event"
        assert drafted[-1]["detail"]["penalty_position"] == "NOT_APPLICABLE"

    async def test_a_position_carrying_no_amount_generates_too(self, client, investigated):
        """ "To be determined" is a real answer, and the commonest one at the
        moment an auditor first generates. It must not be a dead end."""
        await _confirm_a_finding(client, investigated)
        await _finalize(client, investigated)
        response = await client.post(
            f"/api/cases/{investigated}/investigation/report",
            json={
                "template_key": None,
                "penalty_position": "TO_BE_DETERMINED",
                "penalty_amount": None,
                "penalty_reason": "",
            },
        )
        assert response.status_code == 201, response.text
        assert response.json()["penalty_amount"] is None

    async def test_a_self_contradictory_penalty_is_recorded_and_not_stated(self, client, investigated):
        """It used to be a 409, and refusing the report was the wrong half.

        A referral naming no amount cannot be written onto a page that goes out
        - the taxpayer cannot answer a penalty with no figure. But the auditor
        did choose the position, and withholding the whole report over an answer
        they had not finished giving made settling the penalty a precondition of
        producing the document they wanted in order to settle it.

        So: stored as given, kept off the document, and the field says which
        half does not hold.
        """
        await _confirm_a_finding(client, investigated)
        await _finalize(client, investigated)
        response = await client.post(
            f"/api/cases/{investigated}/investigation/report",
            json={
                "template_key": None,
                "penalty_position": "REFERRED",
                "penalty_amount": None,
                "penalty_reason": "Because.",
            },
        )
        assert response.status_code == 201, response.text
        report = response.json()
        assert report["penalty_position"] == "REFERRED"

        penalty = next(
            block
            for section in report["sections"]
            for block in section["blocks"]
            if block["field_source"] == "report.penalty"
        )
        assert penalty["value"] == "", "a referral with no figure states nothing"
        assert penalty["source"] == "NEEDS_AUDITOR_INPUT"
        assert "needs the amount" in penalty["guidance"]

    async def test_and_the_document_carries_neither_half(self, client, investigated):
        """The point of withholding it. A position on a page with no figure
        beside it is the sentence this exists to prevent."""
        await _confirm_a_finding(client, investigated)
        await _finalize(client, investigated)
        await client.post(
            f"/api/cases/{investigated}/investigation/report",
            json={
                "template_key": None,
                "penalty_position": "REFERRED",
                "penalty_amount": None,
                "penalty_reason": "Because.",
            },
        )
        text = _docx_text(
            (await client.get(f"/api/cases/{investigated}/investigation/report/export")).content
        )
        assert "Referred" not in text
        assert "Because." not in text

    async def test_a_redraft_that_restates_the_penalty_keeps_it(self, client, investigated):
        """The screen carries the current version's penalty into the redraft,
        so version two states what version one stated unless it was changed.
        Without that, one click would turn a referral into "to be determined"
        and leave the figure only on a superseded row."""
        await _confirm_a_finding(client, investigated)
        await _finalize(client, investigated)
        await client.post(f"/api/cases/{investigated}/investigation/report", json=REFERRED)

        second = await client.post(f"/api/cases/{investigated}/investigation/report", json=REFERRED)
        assert second.status_code == 201, second.text
        assert second.json()["version"] == 2
        assert second.json()["penalty_amount"] == "50000.00"
