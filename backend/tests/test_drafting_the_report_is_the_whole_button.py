"""Pressing "Draft audit report" produces a report.

It did not. The button opened a modal, the position was marked required, and
nothing was generated until one was chosen - so a penalty that is the last thing
an auditor settles stood in front of the report they wanted in order to settle
it. A screen that withholds work until a question is answered is a screen that
gets that question answered to make it stop asking, which is worse than no
answer at all.

And a valid combination still failed. An auditor choosing "Not applicable" with
no amount - a shape the coherence check passes - got a bare 500 with nothing on
the screen saying which part of their case the drafter could not read.

Two changes, and they are separate:

- The penalty is recorded rather than demanded. The position defaults to "to be
  determined", and it is set afterwards from the report itself. A combination
  that cannot be *stated* - a referral naming no amount, an amount beside a
  position that is not one - is still stored as the auditor gave it and kept off
  the document, with the field saying which half does not hold. The 409 answered
  two questions with one refusal, and only one of them was ever about what a
  document says.
- Nothing the drafter meets on one field can cost the whole report: a resolver
  that raises, a supplied template whose field or section carries no key, a
  narrative model that cannot be reached. Each becomes a field the auditor
  completes, naming what went wrong. That is what NEEDS_AUDITOR_INPUT already
  means, and it is the same rule the rest of the engine follows: a limitation is
  reported against the part it reached, never as a refusal to produce anything.
"""

import pytest

from app.investigation import report as report_service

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


async def _ready(client, case_id) -> None:
    await _confirm_a_finding(client, case_id)
    await _finalize(client, case_id)


class TestTheButtonDrafts:
    async def test_an_empty_body_produces_a_report(self, client, investigated):
        """What the button now sends on a first draft: nothing about a penalty.

        The position defaults to "to be determined", which is a real answer and
        not a missing one - the auditor has not settled it, the report says so,
        and they settle it when they are ready.
        """
        await _ready(client, investigated)

        response = await client.post(f"/api/cases/{investigated}/investigation/report", json={})
        assert response.status_code == 201, response.text
        assert response.json()["penalty_position"] == "TO_BE_DETERMINED"

    async def test_not_applicable_with_no_amount_produces_a_report(self, client, investigated):
        """The exact combination that returned a 500 on a real case."""
        await _ready(client, investigated)

        response = await client.post(
            f"/api/cases/{investigated}/investigation/report",
            json={"penalty_position": "NOT_APPLICABLE"},
        )
        assert response.status_code == 201, response.text
        assert response.json()["penalty_position"] == "NOT_APPLICABLE"

    async def test_referred_with_no_amount_is_no_longer_refused(self, client, investigated):
        """It used to be a 409. A referral whose amount is not yet set is an
        ordinary state of an audit in progress - the report is produced, the
        position is on the row, and the field for it stays the auditor's."""
        await _ready(client, investigated)

        response = await client.post(
            f"/api/cases/{investigated}/investigation/report",
            json={"penalty_position": "REFERRED"},
        )
        assert response.status_code == 201, response.text
        body = response.json()
        assert body["penalty_position"] == "REFERRED"
        assert not body.get("penalty_amount")

    async def test_an_amount_that_contradicts_its_position_is_kept_and_withheld(self, client, investigated):
        """Two different questions, and the 409 answered both with a refusal.

        A figure beside "not applicable" contradicts the sentence next to it, so
        it does not go on a document. But the auditor typed it, and a record that
        quietly loses what they typed is the thing that gets asked about later -
        so the row keeps it, the event log says it was withheld, and the field on
        the report explains which half does not hold.
        """
        await _ready(client, investigated)

        response = await client.post(
            f"/api/cases/{investigated}/investigation/report",
            json={"penalty_position": "NOT_APPLICABLE", "penalty_amount": "50000.00"},
        )
        assert response.status_code == 201, response.text
        body = response.json()
        assert body["penalty_position"] == "NOT_APPLICABLE"
        assert body["penalty_amount"] == "50000.00", "what the auditor gave is on the row"

        penalty = next(
            block
            for section in body["sections"]
            for block in section["blocks"]
            if block["field_source"] == "report.penalty"
        )
        assert penalty["value"] == "", "and not on the document"
        assert "contradicts it" in penalty["guidance"]

        timeline = (await client.get(f"/api/cases/{investigated}/investigation/timeline")).json()
        drafted = [e for e in timeline["entries"] if e["event_type"] == "REPORT_DRAFTED"]
        assert drafted, "drafting a report records an event"
        assert "contradicts it" in str(drafted[-1]["detail"].get("penalty_withheld", ""))

    async def test_a_referral_that_holds_together_is_recorded_whole(self, client, investigated):
        """Nothing above loosens the case that matters. A referred penalty with
        its amount and its reason is stored as given and reaches the report."""
        await _ready(client, investigated)

        response = await client.post(
            f"/api/cases/{investigated}/investigation/report",
            json={
                "penalty_position": "REFERRED",
                "penalty_amount": "50000.00",
                "penalty_reason": "Records not produced despite five letters.",
            },
        )
        assert response.status_code == 201, response.text
        body = response.json()
        assert body["penalty_amount"] == "50000.00"
        assert body["penalty_reason"].startswith("Records not produced")

    async def test_a_model_that_cannot_be_reached_costs_the_prose_not_the_report(
        self, client, investigated, monkeypatch
    ):
        """Offering a first draft of the narrative sections is the one part of
        this that reaches outside the process, and the one part nothing depends
        on: a section it does not write is a section the auditor writes, which is
        where they already were. It must not be able to take the report with it.
        """
        await _ready(client, investigated)

        async def _boom(*args, **kwargs):
            raise RuntimeError("no route to the model")

        monkeypatch.setattr(report_service, "_draft_narratives", _boom)
        response = await client.post(f"/api/cases/{investigated}/investigation/report", json={})
        assert response.status_code == 201, response.text
        assert response.json()["sections"], "the populated sections stand"


class TestOneFieldCannotTakeTheReportDown:
    """The 500, and what replaces it.

    Every resolver reads the case, the outcome snapshot or the extras, and any of
    them can meet a shape it was not written for. Before this, one such field
    returned no report at all and said nothing about which field or why.
    """

    def test_a_field_whose_source_raises_becomes_one_the_auditor_writes(self, monkeypatch):
        """And it carries what went wrong, so somebody can fix the template or
        the record rather than guessing from a 500."""
        template = _Template(
            [
                {
                    "key": "case",
                    "title": "Case",
                    "fields": [
                        {"key": "taxpayer_name", "label": "Taxpayer", "source": "case.taxpayer_name"},
                        {"key": "explodes", "label": "Explodes", "source": "case.period"},
                    ],
                }
            ]
        )
        real = report_service._resolve

        def _boom(source, *args, **kwargs):
            if source == "case.period":
                raise RuntimeError("the period is not what this expected")
            return real(source, *args, **kwargs)

        monkeypatch.setattr(report_service, "_resolve", _boom)
        sections = report_service.populate(template, _Case(), _Outcome(), {})

        blocks = {b["key"]: b for b in sections[0]["blocks"]}
        assert blocks["taxpayer_name"]["value"] == "Example Trading Co"
        assert blocks["explodes"]["value"] == ""
        assert blocks["explodes"]["source"] == "NEEDS_AUDITOR_INPUT"
        assert "RuntimeError" in blocks["explodes"]["guidance"]
        assert "the period is not what this expected" in blocks["explodes"]["guidance"]

    def test_a_template_field_with_no_key_is_left_out(self):
        """A block with no key is one no edit can ever reach and nothing can be
        stored under. The template is the client's to replace, so a field it
        supplies without one is a limitation of the template - left out, like a
        register column nothing binds, rather than fatal."""
        template = _Template(
            [
                {
                    "key": "case",
                    "title": "Case",
                    "fields": [
                        {"label": "Nameless", "source": "case.case_number"},
                        {"key": "  ", "label": "Blank", "source": "case.case_number"},
                        {"key": "kept", "label": "Kept", "source": "case.case_number"},
                    ],
                }
            ]
        )
        sections = report_service.populate(template, _Case(), _Outcome(), {})
        assert [b["key"] for b in sections[0]["blocks"]] == ["kept"]

    def test_a_section_with_no_key_is_left_out(self):
        """The same rule one level up, and it was the same unguarded subscript.

        A section with no key is one none of its blocks can be addressed under -
        ``PATCH /report`` names a section and a block - so it is left out rather
        than serialised into a report whose fields nothing can save.
        """
        template = _Template(
            [
                {"title": "Nameless", "fields": [{"key": "a", "source": "case.case_number"}]},
                {"key": "kept", "title": "Kept", "fields": [{"key": "b", "source": "case.case_number"}]},
            ]
        )
        sections = report_service.populate(template, _Case(), _Outcome(), {})
        assert [s["key"] for s in sections] == ["kept"]

    def test_a_section_with_no_title_is_shown_under_its_key(self):
        """Survivable, like a field's missing label."""
        template = _Template([{"key": "findings", "fields": [{"key": "a", "source": "case.case_number"}]}])
        sections = report_service.populate(template, _Case(), _Outcome(), {})
        assert sections[0]["title"] == "findings"

    def test_a_field_with_no_label_is_shown_under_its_key(self):
        """Survivable, unlike a missing key: the auditor sees something they can
        act on, and somebody fixes the template."""
        template = _Template(
            [
                {
                    "key": "case",
                    "title": "Case",
                    "fields": [{"key": "case_number", "source": "case.case_number"}],
                }
            ]
        )
        sections = report_service.populate(template, _Case(), _Outcome(), {})
        assert sections[0]["blocks"][0]["label"] == "case_number"


class _Template:
    """Only the attribute populate() reads."""

    def __init__(self, sections):
        self.sections = sections


class _Outcome:
    snapshot: dict = {}
    overrides: list = []


class _Taxpayer:
    name = "Example Trading Co"
    tin = "3001234567"
    vat_number = "300123456700003"
    contact_phone = ""
    contact_address = ""
    email = ""


class _Case:
    """Only what the resolvers above reach for."""

    taxpayer = _Taxpayer()
    case_number = "VAT-2026-30001"
