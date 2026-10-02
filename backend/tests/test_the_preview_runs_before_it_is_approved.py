"""Approving a sentence is not approving a check. This is what closes that gap.

Two halves, and the second is the one that catches real mistakes.

The first is that what an auditor reads back is **the compiled spec itself**,
rendered by ``Probe.describe()`` from the parsed object, rather than a sentence
about it. A paraphrase and the thing that runs can disagree, and if they do the
auditor approved the paraphrase.

The second is a trial against a real file. A spec can read back perfectly and
still be wrong in the only way that matters:

    0 of 4,912        the filter is wrong, or the register does not carry what
                      the check assumed
    4,912 of 4,912    the filter is not filtering, and approved this raises a
                      finding per row

Neither is visible in the English. Both are visible in one count.

**And there is often no case.** "Create a new rule" sits on All Rules, which is
a sibling of the case workspace, so the ordinary situation is an auditor with a
check in mind and no file open. Three ways that could have been handled, and
only one of them is honest: refuse to read the check until they open a case
(declining where the platform could have answered); run it against nothing and
show a zero (a false clean); or let the check be approved never having been
run, and say so. The last is the engine's own spine turned around - a check
that did not look never reports a pass, so a check that was never tried never
claims it was.

What is tested here is that all four states are reachable and that none of them
can be mistaken for another.
"""

import uuid
from datetime import date
from decimal import Decimal

import pytest

from app.ai.rule_builder import Answer, Missing, Plan
from app.domain.documents import DocumentKind
from app.investigation import rule_trial
from app.investigation.enums import DatasetKind, ParseStatus
from app.investigation.models import Dataset, RegisterRow
from app.investigation.rule_trial import Tried
from app.models import AuditCase, CaseDocument, Taxpayer
from app.probes.spec import CompareOp, Condition, Probe, ProbeField, ProbeShape, Threshold, ThresholdOp
from app.routers.rules import _compiled, _plan_out, _trial_out

pytestmark = pytest.mark.anyio

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

#: Serial, so every case in one test gets a number and a TIN the constraints accept.
_NEXT = [0]


def _probe(
    *,
    shape: ProbeShape = ProbeShape.SUM,
    dataset: DatasetKind = DatasetKind.PURCHASE_REGISTER,
    measure: ProbeField | None = ProbeField.AMOUNT_EXCL_VAT,
    where: tuple[Condition, ...] = (),
    threshold: Threshold | None = None,
    **rest,
) -> Probe:
    return Probe(
        key="awaiting-approval",
        title="A check the auditor wrote",
        question="Everything on the register.",
        dataset=dataset,
        shape=shape,
        measure=measure,
        where=where,
        threshold=threshold,
        **rest,
    )


def _measurable(**rest) -> Plan:
    probe = _probe(**rest)
    return Plan(
        answer=Answer.DETERMINISTIC,
        understood="Sum the register.",
        dataset=probe.dataset,
        probe=probe,
    )


def _semantic(dataset: DatasetKind = DatasetKind.PURCHASE_REGISTER) -> Plan:
    from app.ai.criteria import Criteria

    return Plan(
        answer=Answer.SEMANTIC,
        understood="Read each description.",
        dataset=dataset,
        criteria=Criteria(label="Hospitality", obligation="", criteria="It is hospitality."),
    )


async def _case(
    session,
    *,
    descriptions: list[str] | None = None,
    kind: DatasetKind = DatasetKind.PURCHASE_REGISTER,
    also: DatasetKind | None = None,
    also_rows: int = 3,
    officer: str = "A. Officer",
) -> AuditCase:
    """A case holding a parsed register of `kind`, and optionally a second one."""
    _NEXT[0] += 1
    serial = _NEXT[0]
    taxpayer = Taxpayer(
        name=f"Taxpayer {serial}",
        tin=f"30044{serial:05d}",
        vat_number=f"30044{serial:05d}00003",
        contact_phone="+966500000003",
        contact_address="Riyadh",
        email=f"finance{serial}@example.test",
    )
    session.add(taxpayer)
    await session.flush()
    case = AuditCase(
        case_number=f"VAT-2026-{serial:05d}",
        taxpayer_id=taxpayer.id,
        creation_reason="Rule trial test",
        tax_period_from=date(2025, 4, 1),
        tax_period_to=date(2025, 6, 30),
        audit_manager="B. Manager",
        audit_supervisor="C. Supervisor",
        audit_officer=officer,
    )
    session.add(case)
    await session.flush()

    rows = descriptions if descriptions is not None else ["Office supplies", "Staff lunch", "Fuel"]
    await _dataset(session, case, kind, rows)
    if also is not None:
        await _dataset(session, case, also, [f"row {n}" for n in range(also_rows)])
    await session.flush()
    return case


async def _dataset(session, case: AuditCase, kind: DatasetKind, descriptions: list[str]) -> None:
    document = CaseDocument(
        case_id=case.id,
        document_kind=DocumentKind(kind.value),
        filename=f"{kind.value.lower()}.xlsx",
        content_type=XLSX,
        size_bytes=1024,
        sha256=uuid.uuid4().hex,
        data=b"not a real workbook",
    )
    session.add(document)
    await session.flush()
    dataset = Dataset(
        case_id=case.id,
        document_id=document.id,
        kind=kind,
        version=1,
        checksum=uuid.uuid4().hex,
        parse_status=ParseStatus.PARSED,
        is_current=True,
        # The candidate listing reads this, so a helper that left it at zero
        # would make every case look like one holding an empty file.
        row_count=len(descriptions),
    )
    session.add(dataset)
    await session.flush()
    session.add_all(
        [
            RegisterRow(
                dataset_id=dataset.id,
                row_number=index + 1,
                invoice_number=f"INV-{index + 1}",
                description=text,
                amount_excl_vat=Decimal("1000.00"),
                vat_charged=Decimal("150.00"),
            )
            for index, text in enumerate(descriptions)
        ]
    )
    await session.flush()


# ------------------------------------------- the spec itself, not a sentence about it
class TestTheReadBackIsTheCompiledSpec:
    def test_it_is_rendered_from_the_parsed_object(self):
        """`Probe.describe()` reads the dataclass, so the sentence cannot drift
        from the thing that runs. A hand-written summary beside the spec can."""
        plan = _measurable(
            where=(Condition(field=ProbeField.VAT_RATE, op=CompareOp.EQ, value=Decimal("0")),),
            threshold=Threshold(op=ThresholdOp.GT, value=Decimal("0")),
        )
        out = _compiled(plan)

        assert out is not None
        assert plan.probe is not None
        assert out.says == plan.probe.describe()
        assert "vat rate is 0" in out.says

    def test_every_column_the_spec_names_is_listed(self):
        """ "What data it will use" is a question about columns. A document name
        alone would let a check read a column nobody looked at."""
        plan = _measurable(
            shape=ProbeShape.CONCENTRATION,
            group_by=ProbeField.COUNTERPARTY_NAME,
            where=(Condition(field=ProbeField.INVOICE_DATE, op=CompareOp.NOT_NULL),),
        )
        out = _compiled(plan)

        assert out is not None
        assert out.columns == ["amount_excl_vat", "counterparty_name", "invoice_date"]

    def test_each_filter_says_what_it_does_in_words(self):
        plan = _measurable(
            where=(
                Condition(field=ProbeField.VAT_RATE, op=CompareOp.EQ, value=Decimal("0")),
                Condition(field=ProbeField.COUNTERPARTY_TAX_ID, op=CompareOp.IS_NULL),
            )
        )
        out = _compiled(plan)

        assert out is not None
        assert [c.says for c in out.where] == ["vat rate is 0", "counterparty tax id is absent"]

    def test_a_check_stating_no_threshold_shows_none_rather_than_a_default(self):
        """A threshold nobody wrote is an invented rule, so it is reported as an
        absence rather than filled in with something plausible."""
        out = _compiled(_measurable())

        assert out is not None
        assert out.threshold == ""

    def test_the_threshold_is_in_the_unit_the_shape_measures(self):
        share = _compiled(
            _measurable(shape=ProbeShape.SHARE, threshold=Threshold(op=ThresholdOp.GT, value=Decimal("0.4")))
        )
        assert share is not None
        assert "%" in share.threshold

    def test_a_comparison_describes_its_other_side(self):
        from app.probes.spec import Side

        plan = _measurable(
            shape=ProbeShape.COMPARE,
            against=Side(dataset=DatasetKind.TRIAL_BALANCE, measure=ProbeField.PERIOD_CREDIT),
        )
        out = _compiled(plan)

        assert out is not None
        assert "trial balance" in out.against

    def test_a_semantic_plan_has_no_spec_to_read_back(self):
        assert _compiled(_semantic()) is None
        out = _plan_out(_semantic())
        assert out.probe is None
        assert out.criteria == "It is hospitality."


# ----------------------------------------------------- the trial, four outcomes
class TestTheTrialAgainstARealFile:
    async def test_a_filter_that_matches_nothing_says_nothing_of_everything(self, session):
        """The reading that catches a wrong filter, and the one no amount of
        reading the English would have caught."""
        case = await _case(session)
        plan = _measurable(
            where=(Condition(field=ProbeField.VAT_RATE, op=CompareOp.EQ, value=Decimal("99")),)
        )
        trial = await rule_trial.try_it(session, plan, case.id)

        assert trial.outcome is Tried.MEASURED
        assert trial.rows_evaluated == 3
        assert trial.rows_matched == 0
        assert "0 of 3" in trial.note

    async def test_a_filter_that_matches_everything_says_so_too(self, session):
        """Approved, this raises a finding per row."""
        case = await _case(session)
        trial = await rule_trial.try_it(session, _measurable(), case.id)

        assert trial.outcome is Tried.MEASURED
        assert trial.rows_matched == trial.rows_evaluated == 3
        assert "3 of 3" in trial.note

    async def test_the_figures_are_the_cases_and_the_note_says_so(self, session):
        """A number on a screen beside a rule reads as a property of the rule.
        A check matching nothing on one taxpayer's file is not a broken check."""
        case = await _case(session)
        trial = await rule_trial.try_it(session, _measurable(), case.id)

        assert trial.case_number == case.case_number
        assert f"{case.case_number}'s, not the check's" in trial.note

    async def test_passing_the_threshold_is_reported_as_what_would_happen(self, session):
        case = await _case(session)
        plan = _measurable(threshold=Threshold(op=ThresholdOp.GT, value=Decimal("1")))
        trial = await rule_trial.try_it(session, plan, case.id)

        assert trial.triggered is True
        assert "would be flagged" in trial.note

    async def test_staying_inside_it_is_reported_the_same_way(self, session):
        case = await _case(session)
        plan = _measurable(threshold=Threshold(op=ThresholdOp.GT, value=Decimal("99999999")))
        trial = await rule_trial.try_it(session, plan, case.id)

        assert trial.triggered is False
        assert "would not be flagged" in trial.note

    async def test_no_threshold_reports_the_figure_rather_than_a_verdict(self, session):
        case = await _case(session)
        trial = await rule_trial.try_it(session, _measurable(), case.id)

        assert trial.triggered is False
        assert "states no threshold" in trial.note

    async def test_a_case_that_does_not_hold_the_document_is_not_a_clean_zero(self, session):
        """The engine's own answer, carried rather than restated: a question
        asked of a file nobody supplied has not been answered."""
        case = await _case(session, kind=DatasetKind.SALES_REGISTER)
        trial = await rule_trial.try_it(session, _measurable(), case.id)

        assert trial.outcome is Tried.NOTHING_TO_READ
        assert trial.rows_matched == 0
        assert trial.note
        assert "purchase" in trial.note.lower()

    async def test_before_any_trial_it_says_it_has_never_been_run(self):
        trial = rule_trial.before_any_trial(_measurable())

        assert trial.outcome is Tried.NOT_TRIED
        assert not trial.ran
        assert "has not been run against any file" in trial.note

    async def test_a_check_that_could_not_be_expressed_has_nothing_to_run(self):
        """Different from "not yet run": running it is not the missing step."""
        trial = rule_trial.before_any_trial(
            Plan(answer=Answer.NOT_EXPRESSIBLE, missing=Missing.NO_TEST, reason="no measurement")
        )

        assert trial.outcome is Tried.NOT_TRIED
        assert "There is nothing to run" in trial.note

    async def test_a_case_that_has_gone_is_said_rather_than_crashed(self, session):
        trial = await rule_trial.try_it(session, _measurable(), uuid.uuid4())

        assert trial.outcome is Tried.NOT_TRIED
        assert "no longer on the system" in trial.note


# ----------------------------------- the semantic half: the population, not verdicts
class TestASemanticCheckIsShownWhatItWouldBePutTo:
    async def test_it_reports_the_wordings_rather_than_running_them(self, session):
        """Running criteria means model calls writing unconfirmed readings
        against a live case, for a check nobody has approved."""
        case = await _case(session, descriptions=["Staff lunch", "Staff lunch", "Fuel"])
        trial = await rule_trial.try_it(session, _semantic(), case.id)

        assert trial.outcome is Tried.POPULATION
        assert trial.rows_evaluated == 3
        assert trial.described == 3
        assert trial.wordings == 2
        assert trial.measured is None
        assert trial.rows_matched == 0

    async def test_one_wording_is_read_once_however_many_rows_share_it(self, session):
        case = await _case(session, descriptions=["Staff lunch"] * 40)
        trial = await rule_trial.try_it(session, _semantic(), case.id)

        assert trial.described == 40
        assert trial.wordings == 1
        assert "1 distinct wordings across 40 described rows" in trial.note

    async def test_it_says_nothing_is_written_and_no_verdict_is_produced(self, session):
        case = await _case(session)
        trial = await rule_trial.try_it(session, _semantic(), case.id)

        assert "verdicts are not produced here" in trial.note
        assert "confirmed it" in trial.note

    async def test_a_register_describing_nothing_cannot_answer_and_says_which(self, session):
        """A fact about the export, not about the taxpayer."""
        case = await _case(session, descriptions=["", "", ""])
        trial = await rule_trial.try_it(session, _semantic(), case.id)

        assert trial.outcome is Tried.POPULATION
        assert trial.described == 0
        assert "none carries a description" in trial.note
        assert "about the export, not about the taxpayer" in trial.note

    async def test_a_case_holding_no_rows_of_it_at_all_is_the_other_answer(self, session):
        case = await _case(session, kind=DatasetKind.SALES_REGISTER)
        trial = await rule_trial.try_it(session, _semantic(), case.id)

        assert trial.outcome is Tried.NOTHING_TO_READ
        assert "nothing for the criteria to be put to" in trial.note


# -------------------------------------------- the cases it could be tried against
class TestTheCasesOnOffer:
    async def test_only_the_cases_that_hold_the_document(self, session):
        holds = await _case(session)
        await _case(session, kind=DatasetKind.SALES_REGISTER)

        offered = await rule_trial.candidates(session, _measurable(), officer="")

        assert [c.case_id for c in offered] == [holds.id]
        assert offered[0].rows == 3

    async def test_a_comparison_needs_both_of_its_documents(self, session):
        """A case holding one of the two can run half of a comparison, which is
        to say none of it - and offering it is offering a decline."""
        from app.probes.spec import Side

        both = await _case(session, also=DatasetKind.TRIAL_BALANCE, also_rows=7)
        await _case(session)

        plan = _measurable(
            shape=ProbeShape.COMPARE,
            against=Side(dataset=DatasetKind.TRIAL_BALANCE, measure=ProbeField.PERIOD_CREDIT),
        )
        offered = await rule_trial.candidates(session, plan, officer="")

        assert [c.case_id for c in offered] == [both.id]

    async def test_the_rows_shown_are_the_smaller_side(self, session):
        """Shown so an auditor can pick a file with something in it, and the
        larger side would overstate what the trial has to work with."""
        from app.probes.spec import Side

        await _case(session, descriptions=["a"] * 30, also=DatasetKind.TRIAL_BALANCE, also_rows=4)

        plan = _measurable(
            shape=ProbeShape.COMPARE,
            against=Side(dataset=DatasetKind.TRIAL_BALANCE, measure=ProbeField.PERIOD_CREDIT),
        )
        offered = await rule_trial.candidates(session, plan, officer="")

        assert [c.rows for c in offered] == [4]

    async def test_it_follows_the_case_list_and_narrows_to_one_officer(self, session):
        mine = await _case(session, officer="A. Officer")
        await _case(session, officer="Z. Somebody")

        offered = await rule_trial.candidates(session, _measurable(), officer="A. Officer")

        assert [c.case_id for c in offered] == [mine.id]

    async def test_a_check_that_cannot_be_run_is_offered_no_case(self, session):
        await _case(session)
        plan = Plan(answer=Answer.NOT_EXPRESSIBLE, missing=Missing.NO_TEST, reason="no measurement")

        assert await rule_trial.candidates(session, plan, officer="") == []

    async def test_a_semantic_check_is_offered_cases_holding_its_document(self, session):
        holds = await _case(session)
        offered = await rule_trial.candidates(session, _semantic(), officer="")

        assert [c.case_id for c in offered] == [holds.id]

    async def test_an_empty_file_is_not_a_file_to_try_it_on(self, session):
        """row_count of zero is a parsed document with nothing in it, and a
        trial over it produces a zero that means nothing."""
        case = await _case(session, descriptions=[])

        assert await rule_trial.candidates(session, _measurable(), officer="") == []
        assert case.id


# --------------------------------------------------------------- what it never does
class TestTheTrialWritesNothing:
    def test_it_does_not_touch_the_session(self):
        """Read-only by construction, not by intention. A trial that filed its
        probe would put an unapproved check's result on a taxpayer's record."""
        from pathlib import Path

        source = Path("app/investigation/rule_trial.py").read_text()
        for write in ("session.add", "session.commit", "session.flush", "session.delete"):
            assert write not in source, write

    async def test_running_it_files_no_probe_against_the_case(self, session):
        from sqlalchemy import func, select

        from app.investigation.models import CaseProbe

        case = await _case(session)
        before = await session.scalar(select(func.count()).select_from(CaseProbe))
        await rule_trial.try_it(session, _measurable(), case.id)
        after = await session.scalar(select(func.count()).select_from(CaseProbe))

        assert before == after == 0

    async def test_the_same_check_on_two_files_is_two_trials_and_one_check(self, session):
        """The figure belongs to the case. Nothing about the plan changes."""
        one = await _case(session, descriptions=["a", "b"])
        two = await _case(session, descriptions=["a", "b", "c", "d"])
        plan = _measurable()

        first = await rule_trial.try_it(session, plan, one.id)
        second = await rule_trial.try_it(session, plan, two.id)

        assert first.rows_evaluated == 2
        assert second.rows_evaluated == 4
        assert plan.probe is not None
        assert plan.probe.describe() == _measurable().probe.describe()


# ------------------------------------------------------------------- the routes
class TestTheRoutes:
    async def test_reading_a_draft_needs_no_case_anywhere(self, client):
        """The screen it serves is a sibling of the case workspace. Requiring a
        case here would be the platform declining where it could answer."""
        response = await client.post(
            "/api/rules/drafts/read",
            json={
                "name": "Zero rated sales without an export document",
                "what_should_be_checked": "Any sale at zero per cent to a local customer.",
                "documents": ["SALES_REGISTER"],
            },
        )

        assert response.status_code == 200, response.text
        body = response.json()
        assert body["plan"]["answer"] in {"DETERMINISTIC", "SEMANTIC", "NOT_EXPRESSIBLE", "NOT_READ"}
        assert body["trial"]["outcome"] == "NOT_TRIED"
        assert body["trial"]["ran"] is False

    async def test_with_no_model_configured_it_says_that_and_not_that_the_check_is_bad(self, client):
        """The suite configures no model, so this is the path a test run takes -
        and it has to come back as a fact about the platform. Reported as the
        check being inexpressible, it would tell an auditor their rule was
        impossible when the truth was that nobody looked."""
        response = await client.post(
            "/api/rules/drafts/read",
            json={
                "what_should_be_checked": "Any sale at zero per cent to a local customer.",
                "documents": ["SALES_REGISTER"],
            },
        )

        plan = response.json()["plan"]
        assert plan["answer"] == "NOT_READ"
        assert plan["missing"] == ""
        assert plan["runnable"] is False
        assert "Nothing follows from that about the check itself" in plan["reason"]

    async def test_and_a_check_nothing_read_is_offered_no_case_to_try_it_on(self, client):
        """Which keeps the two apart on the screen as well: a picker beside an
        unread check would read as the thing standing between them and a result."""
        response = await client.post(
            "/api/rules/drafts/read",
            json={"what_should_be_checked": "Anything.", "documents": ["SALES_REGISTER"]},
        )

        assert response.json()["cases"] == []

    async def test_a_document_the_platform_does_not_parse_is_refused(self, client):
        response = await client.post(
            "/api/rules/drafts/read",
            json={"what_should_be_checked": "Something.", "documents": ["CONTRACT"]},
        )

        assert response.status_code == 422
        assert "parses into rows" in response.json()["detail"]

    async def test_trying_it_reparses_the_spec_rather_than_trusting_it(self, client, session):
        """A spec edited in transit into one naming a column the document does
        not carry is refused here exactly as it was refused when it was read."""
        case = await _case(session)
        await session.commit()

        response = await client.post(
            "/api/rules/drafts/try",
            json={
                "case_id": str(case.id),
                "document": "PURCHASE_REGISTER",
                "probe": {
                    "key": "awaiting-approval",
                    "shape": "SUM",
                    "measure": "deposit_amount",
                },
            },
        )

        assert response.status_code == 422
        assert "deposit_amount" in response.json()["detail"]

    async def test_a_sound_spec_runs_and_comes_back_with_the_counts(self, client, session):
        case = await _case(session)
        await session.commit()

        response = await client.post(
            "/api/rules/drafts/try",
            json={
                "case_id": str(case.id),
                "document": "PURCHASE_REGISTER",
                "probe": {"key": "awaiting-approval", "shape": "SUM", "measure": "amount_excl_vat"},
            },
        )

        assert response.status_code == 200, response.text
        body = response.json()
        assert body["outcome"] == "MEASURED"
        assert body["ran"] is True
        assert body["rows_evaluated"] == 3
        assert body["measured"]

    async def test_the_trial_runs_the_spec_the_preview_showed_filters_and_all(self, client, session):
        """The defect this guards against is subtle and was briefly real: the
        read-back renders the filters as English, and English cannot be parsed
        back into a filter. A client rebuilding the trial's probe from what it
        displayed would run the check with no filter at all - which is the
        approving-a-paraphrase problem moved one step later, and it would show
        as a trial matching every row of a check that matches almost none.

        So the preview carries the spec as the parser round-trips it, and this
        asserts the thing that proves it: the same filter that reads back in
        English matches nothing when it runs."""
        case = await _case(session)
        await session.commit()

        plan = _measurable(
            where=(Condition(field=ProbeField.VAT_RATE, op=CompareOp.EQ, value=Decimal("99")),)
        )
        spec = _compiled(plan)
        assert spec is not None
        assert "vat rate is 99" in spec.says

        response = await client.post(
            "/api/rules/drafts/try",
            json={"case_id": str(case.id), "document": "PURCHASE_REGISTER", "probe": spec.spec},
        )

        assert response.status_code == 200, response.text
        body = response.json()
        assert body["outcome"] == "MEASURED"
        assert body["rows_evaluated"] == 3
        # Nothing, because the filter survived. Three, if it had not.
        assert body["rows_matched"] == 0

    async def test_and_the_threshold_survives_the_same_trip(self, client, session):
        case = await _case(session)
        await session.commit()

        plan = _measurable(threshold=Threshold(op=ThresholdOp.GT, value=Decimal("99999999")))
        spec = _compiled(plan)
        assert spec is not None

        response = await client.post(
            "/api/rules/drafts/try",
            json={"case_id": str(case.id), "document": "PURCHASE_REGISTER", "probe": spec.spec},
        )

        body = response.json()
        assert body["triggered"] is False
        assert "would not be flagged" in body["note"]

    async def test_a_measurement_over_a_document_with_no_columns_is_refused_by_the_parser(
        self, client, session
    ):
        """And refused in the parser's own words rather than the route's. The
        route carried a second check for this and it could never fire:
        `_check_fields` turns an unreadable document away before it looks at a
        single field, so the spec never parses in the first place."""
        case = await _case(session)
        await session.commit()

        response = await client.post(
            "/api/rules/drafts/try",
            json={
                "case_id": str(case.id),
                "document": "VAT_RETURN",
                "probe": {"key": "awaiting-approval", "shape": "SUM", "measure": "amount_excl_vat"},
            },
        )

        assert response.status_code == 422
        assert "cannot read vat return" in response.json()["detail"].lower()

    async def test_a_semantic_trial_sends_no_spec_and_gets_the_population(self, client, session):
        case = await _case(session)
        await session.commit()

        response = await client.post(
            "/api/rules/drafts/try",
            json={"case_id": str(case.id), "document": "PURCHASE_REGISTER", "probe": None},
        )

        assert response.status_code == 200, response.text
        body = response.json()
        assert body["outcome"] == "POPULATION"
        assert body["wordings"] == 3
        assert body["measured"] == ""


class TestTheWireShapeCarriesNoConfidence:
    def test_the_plan_has_no_field_one_could_go_in(self):
        out = _plan_out(_measurable())
        named = " ".join(out.model_dump())
        for word in ("confidence", "certainty", "score", "probability"):
            assert word not in named

    def test_nor_does_the_trial(self):
        out = _trial_out(rule_trial.before_any_trial(_measurable()))
        named = " ".join(out.model_dump())
        for word in ("confidence", "certainty", "score", "probability"):
            assert word not in named
