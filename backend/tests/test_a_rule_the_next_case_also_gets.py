"""A check an auditor wrote, kept so the audit after this one gets it too.

The builder could read a draft into a plan, compile the measurement into a spec
its own parser validates, and run it against a real file - so what an auditor
approved was a result rather than a sentence. Then the plan died with the
request. ``app/routers/rules.py`` opened with "Nothing here stores anything",
and the spec the planner built carried ``key: "awaiting-approval"``: shaped for
a row nothing wrote. An auditor could author a check, watch it work on their own
file, approve it, and have nothing at all.

Four properties, and each of them is a decision that would look over-built
without the reason beside it.

**The definition is a workflow while every workflow has one step.** A published
rule holds ordered steps, each naming the capability that executes it, what it
reads, what it depends on and what has to be confirmed before the next. One
kind of step compiles today. Storing that single shape instead would mean
migrating every live rule the day the second arrives - and a rule whose stored
form changed underneath it is exactly what versioning exists to prevent.

**A capability the platform cannot compose is refused and named.** Not stored
and left to decline on every case for ever, and not answered with "this
platform cannot do that" when the truth is that it can and the rule builder
cannot reach it yet. Those send an auditor somewhere different.

**A version is a row, and a case keeps the one it got.** The key a case
materialises carries the version, so a case that ran v1 goes on asking v1's
question however often it is re-run, and v2 reaches the cases that had not seen
the rule. Without it, revising a rule moves a figure somebody signed off.

**And nothing is published untried.** The rest of this engine refuses to call a
check passed when it did not look. A rule approved having never run is the same
claim one layer up, and it is refused in the same way.
"""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.domain.documents import DocumentKind
from app.investigation import authored_rules
from app.investigation.authored_rules import Capability, UnsupportedCapability
from app.investigation.enums import DatasetKind, ParseStatus, ProbeOrigin
from app.investigation.models import CaseProbe, Dataset, LedgerAccount, PublishedRule
from app.models import AuditCase, CaseDocument, Taxpayer
from app.probes.spec import (
    CompareOp,
    Condition,
    Probe,
    ProbeField,
    ProbeShape,
    Threshold,
    ThresholdOp,
)

pytestmark = pytest.mark.anyio

_NEXT = [0]

#: What the planner compiles a draft into: a measurement over a register.
SPEC = Probe(
    key="awaiting-approval",
    title="A check the auditor wrote",
    question="Everything on the register.",
    dataset=DatasetKind.PURCHASE_REGISTER,
    shape=ProbeShape.SUM,
    measure=ProbeField.AMOUNT_EXCL_VAT,
).to_json()

#: A trial that ran, as the try endpoint hands it back. Publishing turns on it.
TRIED = {"ran": True, "case_number": "VAT-2032-00001", "rows_evaluated": 120, "rows_matched": 3}


def _definition(spec: dict | None = None) -> authored_rules.Definition:
    return authored_rules.read_definition(
        {
            "steps": [
                {
                    "id": "measure",
                    "capability": Capability.DETERMINISTIC_MEASURE.value,
                    "dataset": DatasetKind.PURCHASE_REGISTER.value,
                    "spec": spec if spec is not None else SPEC,
                }
            ]
        }
    )


async def _publish(session, **rest) -> PublishedRule:
    return await authored_rules.publish(
        session,
        code=rest.pop("code", "AUTH-0001"),
        title=rest.pop("title", "Purchases over the threshold"),
        question=rest.pop("question", "Everything on the register."),
        definition=rest.pop("definition", None) or _definition(),
        trial=rest.pop("trial", TRIED),
        **rest,
    )


async def _case(session, *, documents: tuple[DatasetKind, ...] = ()) -> AuditCase:
    _NEXT[0] += 1
    serial = _NEXT[0]
    taxpayer = Taxpayer(
        name=f"Authored {serial}",
        tin=f"30099{serial:05d}",
        vat_number=f"30099{serial:05d}00003",
        contact_phone="+966500000009",
        contact_address="Riyadh",
        email=f"a{serial}@example.test",
    )
    session.add(taxpayer)
    await session.flush()
    case = AuditCase(
        case_number=f"VAT-2032-{serial:05d}",
        taxpayer_id=taxpayer.id,
        creation_reason="an authored rule",
        tax_period_from=date(2024, 1, 1),
        tax_period_to=date(2024, 3, 31),
        audit_manager="M",
        audit_supervisor="S",
        audit_officer="O",
    )
    session.add(case)
    await session.flush()
    for kind in documents:
        document = CaseDocument(
            case_id=case.id,
            document_kind=DocumentKind.PURCHASE_REGISTER,
            filename="register.xlsx",
            content_type="application/vnd.ms-excel",
            size_bytes=16,
            sha256=uuid.uuid4().hex,
            data=b"x",
        )
        session.add(document)
        await session.flush()
        session.add(
            Dataset(
                case_id=case.id,
                document_id=document.id,
                kind=kind,
                version=1,
                checksum=uuid.uuid4().hex,
                parse_status=ParseStatus.PARSED,
                is_current=True,
            )
        )
    await session.flush()
    return case


class TestItIsActuallyKept:
    async def test_a_published_rule_is_a_row(self, session):
        """The whole of what was missing. Everything below rests on it."""
        record = await _publish(session)

        assert record.code == "AUTH-0001"
        assert record.version == 1
        assert record.retired_at is None
        held = await authored_rules.current(session, "AUTH-0001")
        assert held is not None and held.id == record.id

    async def test_it_keeps_both_halves(self, session):
        """The business definition an auditor reads, and the thing that runs.

        A store holding only the first is the saved description this was built
        to stop being; only the second and nobody can say why the rule exists.
        """
        record = await _publish(
            session, understood="Sum the register.", regulation="Article 50", family="Validation"
        )

        assert record.question and record.understood and record.regulation
        assert record.definition["steps"][0]["capability"] == Capability.DETERMINISTIC_MEASURE.value
        assert record.documents == [DatasetKind.PURCHASE_REGISTER.value]

    async def test_and_the_trial_that_justified_it(self, session):
        record = await _publish(session)

        assert record.trial["case_number"] == "VAT-2032-00001"
        assert record.trial["rows_evaluated"] == 120


class TestNothingIsPublishedUntried:
    async def test_a_rule_nothing_ran_is_refused(self, session):
        """The engine's own spine, one layer up: a check that did not look
        never reports a pass, so a rule nobody watched run is not approved."""
        with pytest.raises(ValueError, match="has not been run"):
            await _publish(session, trial={"ran": False})

    async def test_and_so_is_one_with_no_trial_at_all(self, session):
        with pytest.raises(ValueError, match="has not been run"):
            await _publish(session, trial=None)


class TestAVersionIsARowAndNeverAnEdit:
    async def test_publishing_a_change_writes_the_next_version(self, session):
        first = await _publish(session, title="As first written")
        second = await _publish(session, title="As revised")

        assert (first.version, second.version) == (1, 2)
        assert first.retired_at is not None
        assert second.retired_at is None

    async def test_the_earlier_version_is_still_there_to_explain_a_round(self, session):
        """ "What runs now" and "what ran on that case last quarter" are
        different questions, and a store that could only answer the first would
        make a signed-off round unexplainable."""
        await _publish(session, title="As first written")
        await _publish(session, title="As revised")

        live = await authored_rules.register(session)
        everything = await authored_rules.register(session, retired=True)

        assert [r.version for r in live] == [2]
        assert [r.version for r in everything] == [2, 1]

    async def test_a_case_already_running_a_version_is_not_moved_onto_the_next(self, session):
        """The guarantee the whole design turns on. An auditor revising a rule
        must not change a figure somebody has already signed off."""
        case = await _case(session, documents=(DatasetKind.PURCHASE_REGISTER,))
        await _publish(session, title="As first written")
        await authored_rules.materialise(session, case.id)

        await _publish(session, title="As revised")
        await authored_rules.materialise(session, case.id)

        keys = sorted(
            (await session.execute(select(CaseProbe.key).where(CaseProbe.case_id == case.id))).scalars()
        )
        assert keys == ["AUTH-0001-v1-measure"], keys

    async def test_but_a_case_that_had_not_seen_it_gets_the_new_one(self, session):
        await _publish(session, title="As first written")
        await _publish(session, title="As revised")
        case = await _case(session, documents=(DatasetKind.PURCHASE_REGISTER,))

        await authored_rules.materialise(session, case.id)

        keys = list(
            (await session.execute(select(CaseProbe.key).where(CaseProbe.case_id == case.id))).scalars()
        )
        assert keys == ["AUTH-0001-v2-measure"]


class TestItReachesTheCasesItAppliesTo:
    async def test_a_case_holding_the_document_gets_it(self, session):
        await _publish(session)
        case = await _case(session, documents=(DatasetKind.PURCHASE_REGISTER,))

        assert await authored_rules.materialise(session, case.id) == 1

    async def test_a_case_without_it_does_not(self, session):
        """A rule reading a register the case was never given would decline on
        every round and report that it could not look - true, and noise on a
        case that was never going to answer it."""
        await _publish(session)
        case = await _case(session, documents=(DatasetKind.SALES_REGISTER,))

        assert await authored_rules.materialise(session, case.id) == 0

    async def test_it_is_written_as_the_auditor_s_own_question(self, session):
        """The origin reserved for exactly this. A reader checking a clean
        round is entitled to know which questions were shipped and which an
        auditor added."""
        await _publish(session)
        case = await _case(session, documents=(DatasetKind.PURCHASE_REGISTER,))
        await authored_rules.materialise(session, case.id)

        probe = (await session.execute(select(CaseProbe).where(CaseProbe.case_id == case.id))).scalar_one()
        assert probe.origin is ProbeOrigin.AUDITOR
        assert probe.spec["key"] == "AUTH-0001-v1-measure"

    async def test_and_what_is_stored_is_what_executes(self, session):
        """Read back through the parser, not the words for it. The probe runner
        takes this spec and nothing rebuilds it from the rule's description."""
        await _publish(session)
        case = await _case(session, documents=(DatasetKind.PURCHASE_REGISTER,))
        await authored_rules.materialise(session, case.id)

        probe = (await session.execute(select(CaseProbe).where(CaseProbe.case_id == case.id))).scalar_one()
        assert Probe.from_json(probe.spec).describe()

    async def test_materialising_twice_writes_once(self, session):
        case = await _case(session, documents=(DatasetKind.PURCHASE_REGISTER,))
        await _publish(session)

        assert await authored_rules.materialise(session, case.id) == 1
        assert await authored_rules.materialise(session, case.id) == 0


class TestACapabilityThatCannotBeComposedIsNamed:
    def test_a_capability_the_platform_has_but_cannot_drive_says_so(self):
        """Different from "this platform cannot do that", and it sends an
        auditor somewhere different: the capability exists, and the rule
        builder cannot reach it yet."""
        with pytest.raises(UnsupportedCapability) as raised:
            _definition_with("SEMANTIC_CLASSIFICATION")

        said = str(raised.value)
        assert "The platform does this" in said
        assert "has not been published" in said

    def test_a_capability_nobody_has_says_that_instead(self):
        with pytest.raises(UnsupportedCapability) as raised:
            _definition_with("READ_THE_TAXPAYERS_MIND")

        assert "not a capability this platform has" in str(raised.value)

    def test_and_a_measurement_that_will_not_compile_is_refused_before_it_is_stored(self):
        """Parsed at the moment somebody is reading the refusal, rather than on
        a case months later with nobody watching."""
        with pytest.raises(ValueError, match="does not compile"):
            _definition({"shape": "SUM", "measure": "NOT_A_COLUMN"})


def _definition_with(capability: str):
    return authored_rules.read_definition(
        {
            "steps": [
                {
                    "id": "step",
                    "capability": capability,
                    "dataset": DatasetKind.PURCHASE_REGISTER.value,
                    "spec": {},
                }
            ]
        }
    )


class TestTheDefinitionIsStepShapedFromTheStart:
    def test_a_step_carries_what_a_later_one_will_need(self):
        """Nothing emits a dependency or a gate yet. They are in the stored
        shape so the rule that eventually has one is the same shape as the
        rules already published - the alternative is migrating live rules, and
        a rule whose stored form changed is what versioning exists to prevent."""
        definition = authored_rules.read_definition(
            {
                "steps": [
                    {
                        "id": "measure",
                        "capability": Capability.DETERMINISTIC_MEASURE.value,
                        "dataset": DatasetKind.PURCHASE_REGISTER.value,
                        "spec": SPEC,
                        "depends_on": [],
                        "gate": "",
                    }
                ]
            }
        )
        step = definition.steps[0]

        assert (step.depends_on, step.gate) == ((), "")
        assert definition.to_json()["steps"][0]["depends_on"] == []

    def test_a_dependency_on_a_step_that_does_not_come_first_is_refused(self):
        with pytest.raises(ValueError, match="does not come before it"):
            authored_rules.read_definition(
                {
                    "steps": [
                        {
                            "id": "measure",
                            "capability": Capability.DETERMINISTIC_MEASURE.value,
                            "dataset": DatasetKind.PURCHASE_REGISTER.value,
                            "spec": SPEC,
                            "depends_on": ["classify"],
                        }
                    ]
                }
            )

    def test_the_documents_are_derived_from_the_steps(self):
        """Never stated beside them, so a definition cannot claim to need a
        document no step reads - which would make it inapplicable to cases it
        could have answered."""
        assert _definition().documents == (DatasetKind.PURCHASE_REGISTER,)


class TestThroughTheApi:
    """The two endpoints an auditor's screen calls, and what they refuse."""

    async def _body(self, **rest) -> dict:
        body = {
            "name": "Purchases over the threshold",
            "what_should_be_checked": "Everything on the register.",
            "document": DatasetKind.PURCHASE_REGISTER.value,
            "probe": SPEC,
            "trial": TRIED,
            "understood": "Sum the register.",
            "regulation": "Article 50",
            "family": "Validation",
        }
        body.update(rest)
        return body

    async def test_publishing_returns_the_rule_and_what_runs(self, client):
        made = await client.post("/api/rules/published", json=await self._body())

        assert made.status_code == 201, made.text
        body = made.json()
        assert body["code"].startswith("AUTH-")
        assert body["version"] == 1
        # Read back through the parser rather than off the JSON, so what an
        # auditor sees in the register is what would execute.
        assert body["steps"][0]["capability"] == Capability.DETERMINISTIC_MEASURE.value
        assert body["steps"][0]["says"]
        assert body["documents"] == [DatasetKind.PURCHASE_REGISTER.value]
        assert body["tried_on"] == "VAT-2032-00001"

    async def test_it_is_in_the_register_afterwards(self, client):
        await client.post("/api/rules/published", json=await self._body())

        listed = (await client.get("/api/rules/published")).json()

        assert [r["title"] for r in listed] == ["Purchases over the threshold"]

    async def test_a_rule_nothing_ran_is_refused_with_the_reason(self, client):
        refused = await client.post("/api/rules/published", json=await self._body(trial={"ran": False}))

        assert refused.status_code == 409
        assert "has not been run" in refused.json()["detail"]

    async def test_a_measurement_that_will_not_compile_is_refused(self, client):
        """Parsed a second time here by the same parser, so a spec edited in
        transit into one naming a column the document does not carry is refused
        exactly as it would have been in the preview."""
        refused = await client.post(
            "/api/rules/published",
            json=await self._body(probe={**SPEC, "measure": "NOT_A_COLUMN"}),
        )

        assert refused.status_code == 422
        assert "cannot be published as written" in refused.json()["detail"]

    async def test_a_second_publish_of_the_same_code_is_the_next_version(self, client):
        first = (await client.post("/api/rules/published", json=await self._body())).json()

        second = (
            await client.post(
                "/api/rules/published",
                json=await self._body(code=first["code"], name="As revised"),
            )
        ).json()

        assert (first["version"], second["version"]) == (1, 2)
        live = (await client.get("/api/rules/published")).json()
        assert [r["version"] for r in live] == [2]
        everything = (await client.get("/api/rules/published?include_retired=true")).json()
        assert [(r["version"], r["retired"]) for r in everything] == [(2, False), (1, True)]


class TestItActuallyRunsOnTheNextCase:
    """The acceptance criterion, measured through a real round.

    Publishing a rule is worth nothing until a case that never heard of it
    executes it and records what it found. This is that, end to end: publish
    through the endpoint, run a round on a case built by the ordinary
    fixtures, and read the result off the round.
    """

    async def test_a_case_that_never_saw_the_rule_runs_it_and_records_the_answer(self, client, case_id, pack):
        from app.investigation.models import InvestigationRound, ProbeResult

        made = await client.post(
            "/api/rules/published",
            json={
                "name": "Everything the purchase register carries",
                "what_should_be_checked": "Sum the register.",
                "document": DatasetKind.PURCHASE_REGISTER.value,
                "probe": SPEC,
                "trial": TRIED,
            },
        )
        assert made.status_code == 201, made.text
        code = made.json()["code"]

        from tests.conftest import attach  # the same upload path the app uses

        await attach(client, case_id, "VAT_RETURN", "return.xlsx", pack.vat_return)
        await attach(client, case_id, "PURCHASE_REGISTER", "purchases.xlsx", pack.purchase_register)
        ran = await client.post(f"/api/cases/{case_id}/investigation/rounds", json={"trigger": "INITIAL"})
        assert ran.status_code == 201, ran.text

        from sqlalchemy import select as sa_select

        from app.db import SessionLocal

        async with SessionLocal() as read:
            probe = (
                await read.execute(sa_select(CaseProbe).where(CaseProbe.key == f"{code}-v1-measure"))
            ).scalar_one()
            round_ = (
                await read.execute(
                    sa_select(InvestigationRound)
                    .where(InvestigationRound.case_id == uuid.UUID(case_id))
                    .order_by(InvestigationRound.round_number.desc())
                    .limit(1)
                )
            ).scalar_one()
            result = (
                await read.execute(
                    sa_select(ProbeResult).where(
                        ProbeResult.probe_id == probe.id, ProbeResult.round_id == round_.id
                    )
                )
            ).scalar_one()

        # It ran, over the case's own rows, and the answer is on the round.
        assert result.rows_evaluated > 0
        assert result.status.value != "NOT_RUN"


#: A measure that reads what a classification settled: the accounts an auditor
#: confirmed are revenue. Before they confirm, `account_role` is empty on every
#: row - so this reads nothing and reports a clean zero, which is the whole
#: reason the step declares what it waits for.
GATED_SPEC = Probe(
    key="awaiting-approval",
    title="What the books say revenue moved by",
    question="Sum the accounts confirmed as revenue.",
    dataset=DatasetKind.TRIAL_BALANCE,
    shape=ProbeShape.SUM,
    measure=ProbeField.PERIOD_CREDIT,
    where=(Condition(field=ProbeField.ACCOUNT_ROLE, op=CompareOp.EQ, value="REVENUE_TRADING"),),
).to_json()


def _gated_steps(gate: str = "TB-ROLE") -> list[dict]:
    return [
        {
            "id": "measure",
            "capability": Capability.DETERMINISTIC_MEASURE.value,
            "dataset": DatasetKind.TRIAL_BALANCE.value,
            "spec": GATED_SPEC,
            "gate": gate,
        }
    ]


async def _accounts(session, case: AuditCase) -> None:
    """A chart with accounts nobody has classified, which is what TB-ROLE asks about."""
    dataset = (
        await session.execute(
            select(Dataset).where(Dataset.case_id == case.id, Dataset.kind == DatasetKind.TRIAL_BALANCE)
        )
    ).scalar_one()
    for index, (code, name) in enumerate(
        (("411101", "ايرادات مبيعات محلية"), ("511101", "تكلفة البضاعة المباعة")), start=1
    ):
        session.add(
            LedgerAccount(
                dataset_id=dataset.id,
                row_number=index,
                gl_account_code=code,
                account_name=name,
                period_debit=Decimal("0.00"),
                period_credit=Decimal("1000.00"),
            )
        )
    await session.flush()


class TestAStepThatWaitsForADecision:
    """The sequencing the whole workflow shape exists for.

    A measure reading the roles an auditor confirmed cannot run before they
    confirm them. Not because it would fail - it would succeed, read zero
    accounts, and report a clean zero, which is the false pass this engine is
    built to refuse. So the step says what it waits on, and the round enforces
    it against the same counter the screens use.
    """

    def test_a_step_can_declare_what_it_waits_for(self):
        definition = authored_rules.read_definition({"steps": _gated_steps()})

        assert definition.steps[0].gate == "TB-ROLE"

    def test_a_gate_naming_no_question_this_platform_asks_is_refused(self):
        """Named rather than ignored. A gate nothing recognises would let the
        step run on an input nobody settled."""
        with pytest.raises(ValueError, match="not a question this platform asks"):
            authored_rules.read_definition({"steps": _gated_steps("WHATEVER-YOU-LIKE")})

    def test_and_the_refusal_says_which_questions_there_are(self):
        with pytest.raises(ValueError, match="TB-ROLE"):
            authored_rules.read_definition({"steps": _gated_steps("WHATEVER-YOU-LIKE")})

    async def test_the_gate_reaches_the_case(self, session):
        case = await _case(session, documents=(DatasetKind.TRIAL_BALANCE,))
        await _publish(session, definition=authored_rules.read_definition({"steps": _gated_steps()}))
        await authored_rules.materialise(session, case.id)

        probe = (await session.execute(select(CaseProbe).where(CaseProbe.case_id == case.id))).scalar_one()
        assert probe.waits_for == "TB-ROLE"

    async def test_an_unsettled_question_holds_the_step_and_says_why(self, session):
        """The reason names the decision, because the auditor is the one who
        can open it."""
        case = await _case(session, documents=(DatasetKind.TRIAL_BALANCE,))
        await _accounts(session, case)

        open_, why = await authored_rules.gate_is_open(session, case.id, "TB-ROLE")

        assert open_ is False
        assert "outstanding" in why
        assert "clean zero" in why

    async def test_a_question_with_nothing_outstanding_opens_it(self, session):
        """Nothing to settle is settled. A case whose trial balance carries no
        accounts has no classification waiting on anybody, and a gate that
        stayed shut over an empty queue would hold the rule for ever."""
        case = await _case(session)

        open_, why = await authored_rules.gate_is_open(session, case.id, "TB-ROLE")

        assert open_ is True
        assert why == ""

    async def test_a_gate_the_platform_no_longer_asks_stays_shut(self, session):
        """A rule published against a question since withdrawn. Shut, and said:
        letting it open would run the measure over an input nobody settled."""
        case = await _case(session)

        open_, why = await authored_rules.gate_is_open(session, case.id, "A-QUESTION-NOBODY-ASKS")

        assert open_ is False
        assert "nothing can settle it" in why


class TestAWorkflowOfMoreThanOneStep:
    async def test_a_rule_can_be_published_as_several_steps(self, client):
        """What the store was shaped for from the first row. Two steps, the
        second waiting on a decision, stored and read back as a workflow."""
        made = await client.post(
            "/api/rules/published",
            json={
                "name": "Revenue the books recorded, once the chart is settled",
                "what_should_be_checked": "Sum the confirmed revenue accounts.",
                "steps": [
                    {
                        "id": "unclassified",
                        "capability": Capability.DETERMINISTIC_MEASURE.value,
                        "dataset": DatasetKind.TRIAL_BALANCE.value,
                        "spec": {**GATED_SPEC, "where": []},
                    },
                    {
                        "id": "revenue",
                        "capability": Capability.DETERMINISTIC_MEASURE.value,
                        "dataset": DatasetKind.TRIAL_BALANCE.value,
                        "spec": GATED_SPEC,
                        "depends_on": ["unclassified"],
                        "gate": "TB-ROLE",
                    },
                ],
                "trial": TRIED,
            },
        )

        assert made.status_code == 201, made.text
        body = made.json()
        assert [s["id"] for s in body["steps"]] == ["unclassified", "revenue"]
        assert body["steps"][1]["depends_on"] == ["unclassified"]
        assert body["steps"][1]["gate"] == "TB-ROLE"

    async def test_both_shapes_at_once_is_refused(self, client):
        """Two answers to what the rule does is one more than the engine runs."""
        refused = await client.post(
            "/api/rules/published",
            json={
                "name": "Both ways at once",
                "what_should_be_checked": "Sum it.",
                "document": DatasetKind.PURCHASE_REGISTER.value,
                "probe": SPEC,
                "steps": _gated_steps(),
                "trial": TRIED,
            },
        )

        assert refused.status_code == 422
        assert "not as both" in refused.json()["detail"]

    async def test_every_step_reaches_the_case(self, session):
        case = await _case(session, documents=(DatasetKind.TRIAL_BALANCE,))
        definition = authored_rules.read_definition(
            {
                "steps": [
                    {
                        "id": "all",
                        "capability": Capability.DETERMINISTIC_MEASURE.value,
                        "dataset": DatasetKind.TRIAL_BALANCE.value,
                        "spec": {**GATED_SPEC, "where": []},
                    },
                    {
                        "id": "revenue",
                        "capability": Capability.DETERMINISTIC_MEASURE.value,
                        "dataset": DatasetKind.TRIAL_BALANCE.value,
                        "spec": GATED_SPEC,
                        "depends_on": ["all"],
                        "gate": "TB-ROLE",
                    },
                ]
            }
        )
        await _publish(session, definition=definition)

        assert await authored_rules.materialise(session, case.id) == 2
        keys = sorted(
            (await session.execute(select(CaseProbe.key).where(CaseProbe.case_id == case.id))).scalars()
        )
        assert keys == ["AUTH-0001-v1-all", "AUTH-0001-v1-revenue"]


class TestTheGateInARealRound:
    """What the gate is for, measured where it matters.

    A measure over the accounts an auditor confirmed, run before they confirm
    any, does not fail. It reads zero accounts, sums nothing, and reports a
    clean zero - which is indistinguishable from a taxpayer with no revenue.
    That is the false pass this engine refuses everywhere else, and a rule an
    auditor wrote is not exempt from it.
    """

    async def test_the_measure_does_not_run_while_the_chart_is_unclassified(self, client, session):
        from app.investigation.models import InvestigationRound, ProbeResult

        case = await _case(session, documents=(DatasetKind.TRIAL_BALANCE,))
        await _accounts(session, case)
        await session.commit()

        made = await client.post(
            "/api/rules/published",
            json={
                "name": "What the books say revenue moved by",
                "what_should_be_checked": "Sum the accounts confirmed as revenue.",
                "steps": _gated_steps(),
                "trial": TRIED,
            },
        )
        assert made.status_code == 201, made.text
        code = made.json()["code"]

        ran = await client.post(f"/api/cases/{case.id}/investigation/rounds", json={"trigger": "INITIAL"})
        assert ran.status_code == 201, ran.text

        probe = (
            await session.execute(select(CaseProbe).where(CaseProbe.key == f"{code}-v1-measure"))
        ).scalar_one()
        round_ = (
            await session.execute(
                select(InvestigationRound)
                .where(InvestigationRound.case_id == case.id)
                .order_by(InvestigationRound.round_number.desc())
                .limit(1)
            )
        ).scalar_one()
        result = (
            await session.execute(
                select(ProbeResult).where(ProbeResult.probe_id == probe.id, ProbeResult.round_id == round_.id)
            )
        ).scalar_one()

        assert probe.waits_for == "TB-ROLE"
        # Not a zero. Not run, with the decision that is holding it named.
        assert result.status.value == "NOT_RUN"
        assert result.measured is None
        assert "outstanding" in result.skipped_reason


#: A measure that flags on anything, naming the document that would settle it.
#: The threshold is nothing-above-zero so the trigger is the subject of the
#: test rather than the arithmetic reaching it.
ASKING_SPEC = Probe(
    key="awaiting-approval",
    title="Revenue the books recorded",
    question="Sum the period's credits.",
    dataset=DatasetKind.TRIAL_BALANCE,
    shape=ProbeShape.SUM,
    measure=ProbeField.PERIOD_CREDIT,
    threshold=Threshold(op=ThresholdOp.GT, value=Decimal("0")),
    needs=(DocumentKind.GENERAL_LEDGER,),
).to_json()


class TestAskingForWhatWouldSettleIt:
    """The last thing a published rule could not do.

    It could measure, flag, and sit there: the auditor read a figure outside
    its threshold and the document that would have settled it was not on the
    case and nobody asked for it.

    The trigger is arithmetic. The step flagged, which is the threshold it was
    published with; `needs` names what would settle it, which the spec carries;
    and the case either holds that document or does not, which is a row. No
    model decides that evidence is insufficient - here it means the thing that
    would settle it is absent, and that is countable.
    """

    async def _ran(self, client, session):
        case = await _case(session, documents=(DatasetKind.TRIAL_BALANCE,))
        await _accounts(session, case)
        await session.commit()

        made = await client.post(
            "/api/rules/published",
            json={
                "name": "Revenue the books recorded",
                "what_should_be_checked": "Sum the period's credits.",
                "document": DatasetKind.TRIAL_BALANCE.value,
                "probe": ASKING_SPEC,
                "trial": TRIED,
            },
        )
        assert made.status_code == 201, made.text
        ran = await client.post(f"/api/cases/{case.id}/investigation/rounds", json={"trigger": "INITIAL"})
        assert ran.status_code == 201, ran.text
        return case

    async def _asked_for(self, client, case) -> list[dict]:
        """Every item the case's pending request holds for the ledger."""
        view = (await client.get(f"/api/cases/{case.id}/investigation/evidence")).json()
        return [
            item
            for request in view.get("requests", [])
            for item in request.get("items", [])
            if item.get("document_kind") == DocumentKind.GENERAL_LEDGER.value
        ]

    async def test_a_flagged_rule_asks_for_the_document_that_would_settle_it(self, client, session):
        case = await self._ran(client, session)

        asked = await self._asked_for(client, case)

        assert asked, "the rule flagged and asked for nothing"

    async def test_the_ask_says_what_measured_and_why(self, client, session):
        """A bare document name tells the taxpayer nothing about what it is
        for, and tells the auditor reading the letter a month later nothing
        about what asked for it."""
        case = await self._ran(client, session)

        said = " ".join(item["description"] for item in await self._asked_for(client, case))

        assert "outside what the rule allows" in said
        assert "not on the case" in said

    async def test_nothing_is_sent(self, client, session):
        """It joins the case's one pending request and waits with every other
        ask, leaving in the single letter when the review is finished - which
        is what stops a rule that flags on forty cases sending forty emails."""
        case = await self._ran(client, session)

        status = (await client.get(f"/api/cases/{case.id}/investigation/review-status")).json()
        assert status["pending_documents"] >= 1

    async def test_running_the_round_again_asks_once(self, client, session):
        """A rule re-measuring the same gap every round must not put the
        sentence into the letter four times."""
        case = await self._ran(client, session)
        again = await client.post(f"/api/cases/{case.id}/investigation/rounds", json={"trigger": "ENHANCED"})
        assert again.status_code == 201, again.text

        assert len(await self._asked_for(client, case)) == 1

    async def test_a_rule_that_did_not_flag_asks_for_nothing(self, session):
        """The threshold is the whole trigger. A measure inside it has found
        nothing to ask about."""
        case = await _case(session, documents=(DatasetKind.TRIAL_BALANCE,))

        asked = await authored_rules.ask_for_what_would_settle_it(
            session,
            case.id,
            probe=Probe.from_json(ASKING_SPEC),
            flagged=False,
            measured=Decimal("0"),
            round_number=1,
        )

        assert asked == ()

    async def test_and_a_document_already_on_the_case_is_not_asked_for(self, session):
        """One the auditor can already read. Asking the taxpayer to send it
        again is how a letter comes to contain items that make its author look
        as though they had not looked."""
        case = await _case(session, documents=(DatasetKind.TRIAL_BALANCE,))
        held = Probe.from_json({**ASKING_SPEC, "needs": [DocumentKind.TRIAL_BALANCE.value]})

        asked = await authored_rules.ask_for_what_would_settle_it(
            session, case.id, probe=held, flagged=True, measured=Decimal("1"), round_number=1
        )

        assert asked == ()

    async def test_a_rule_naming_nothing_that_would_settle_it_asks_for_nothing(self, session):
        """An authored rule need not say what would settle it, and one that
        does not is not thereby asking for everything."""
        case = await _case(session, documents=(DatasetKind.TRIAL_BALANCE,))
        silent = Probe.from_json({**ASKING_SPEC, "needs": []})

        asked = await authored_rules.ask_for_what_would_settle_it(
            session, case.id, probe=silent, flagged=True, measured=Decimal("1"), round_number=1
        )

        assert asked == ()
