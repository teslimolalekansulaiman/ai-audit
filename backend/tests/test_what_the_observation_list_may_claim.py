"""Four things the observations panel said that the file did not.

A case carrying two registers and a return produced twelve observations beside
its issues. Four of them were wrong in ways the same screen contradicted, and
the other eight were buried among them - which is the damage, because an
auditor who learns to scroll past this list stops reading the two that matter.

**An observation drawn from a comparison that agreed.** The reconciliation tab
reported the sales bridge *Reconciles*; the panel beneath it reported 29
halalas unexplained against the taxpayer, and the purchase bridge 12. The
runner had already concluded MATCHED on both - a residual inside tolerance -
and the observation layer went back to the two figures and re-decided with
``unexplained != 0``. Exact equality standing where a tolerance belongs, and a
second opinion nobody asked for: two definitions of "reconciles" in one
codebase, which will always eventually disagree.

**SAR 0.00 for something that measured SAR 24,305.75.** Two rules describe the
same four credit notes. One reports value; the other reports value *and* a nil
VAT impact, because school fees carry no tax. The signal reader takes the first
figure an observation states, in an order that puts VAT first, so the second
arrived as SAR 0.00 - not a smaller exposure, the same exposure read out of an
empty pocket. It would have mattered more than a wrong label in a moment,
because materiality is tested against exactly this figure.

**A threshold applied to the findings and not to the questions beside them.**
The assessment has always held back what is below materiality. The panel next
to it never did, so one screen judged a SAR 400 difference not worth a finding
while the other asked the auditor about it. Now both use the same threshold,
and what it holds back is counted: a list shortened in silence cannot be told
from a file that had less to say, which is rule 2 one layer up from the rules.

**A reading that cut its own list.** The description sweep keeps six
observations, because past six it has stopped grouping and the auditor is back
to doing the reading themselves. The ceiling is right. Taking it silently was
not: nine found and six shown looks exactly like six found.
"""

import uuid
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.ai.context import (
    EvidenceRef,
    Observation,
    RefKind,
    Unit,
    _reconciliation_observations,
    _reconciliation_sentence,
)
from app.domain.documents import DocumentKind
from app.domain.money import MaterialityPolicy
from app.investigation import discovery
from app.investigation.discovery import Sweep
from app.investigation.enums import (
    DatasetKind,
    ParseStatus,
    ReconciliationKind,
    ReconciliationStatus,
    RoundStatus,
    RoundTrigger,
    Severity,
    SignalOrigin,
)
from app.investigation.models import (
    BusinessProfile,
    Dataset,
    InvestigationRound,
    Reconciliation,
    RegisterRow,
)
from app.investigation.signals import Signal, collect, raised_by_auditor
from app.models import AuditCase, CaseDocument, Taxpayer

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


async def a_case(session, *, name: str, number: str = "VAT-2026-09400") -> AuditCase:
    """One taxpayer and one case, the smallest thing a round can hang off."""
    taxpayer = Taxpayer(
        name=name,
        tin="3001234567",
        vat_number="300123456700003",
        contact_phone="+966500000000",
        contact_address="Riyadh",
        email="finance@example.test",
    )
    session.add(taxpayer)
    await session.flush()
    case = AuditCase(
        case_number=number,
        taxpayer_id=taxpayer.id,
        creation_reason="Observation list test",
        tax_period_from=date(2025, 4, 1),
        tax_period_to=date(2025, 6, 30),
        audit_manager="B. Manager",
        audit_supervisor="C. Supervisor",
        audit_officer="A. Officer",
    )
    session.add(case)
    await session.flush()
    return case


def bridge(
    status: ReconciliationStatus,
    *,
    kind: ReconciliationKind = ReconciliationKind.SALES,
    declared: Decimal | None = Decimal("366708.15"),
    reconstructed: Decimal | None = Decimal("366708.44"),
    unexplained: Decimal | None = Decimal("-0.29"),
    explained: Decimal = Decimal("0.00"),
) -> Reconciliation:
    return Reconciliation(
        kind=kind,
        status=status,
        label="Sales value reconciles to the sales register",
        declared=declared,
        reconstructed=reconstructed,
        explained=explained,
        unexplained=unexplained,
        declared_source="VAT return, total sales",
        reconstructed_source="Sum of the sales register",
    )


def verdict(record: Reconciliation) -> str:
    """The sentence with its label taken off.

    The label of the bridge that found this is "Sales value *reconciles* to the
    sales register", so an assertion that greps the whole sentence for the word
    passes on the title and never reads the verdict at all.
    """
    return _reconciliation_sentence(record).removeprefix(record.label).strip()


# ------------------------------------------------ the comparison that agreed
class TestABridgeThatReconciledRaisesNothing:
    """The sentence half, tested on the record itself.

    Every one of these was true of the case: a residual of -0.29 on a bridge
    the runner had concluded MATCHED.
    """

    def test_a_matched_bridge_says_it_reconciles(self):
        said = verdict(bridge(ReconciliationStatus.MATCHED))
        assert said.startswith("reconciles:")
        assert "unexplained" not in said, "the sentence the tile contradicted"

    def test_an_explained_bridge_says_what_closed_it(self):
        """Kept apart from MATCHED. A bridge that needed an import VAT line to
        close is a different statement from one that closed on its own."""
        said = _reconciliation_sentence(bridge(ReconciliationStatus.EXPLAINED, explained=Decimal("12000.00")))
        assert "reconciles once 12000.00 of known reconciling items is allowed" in said

    def test_an_unexplained_bridge_still_names_its_residual(self):
        said = verdict(bridge(ReconciliationStatus.UNEXPLAINED, unexplained=Decimal("28933.82")))
        assert said.endswith("leaving 28933.82 unexplained.")

    def test_two_populations_that_do_not_compare_say_that_instead(self):
        """Reporting a residual between a bank's whole credit side and declared
        sales does not find anything; it invents something."""
        said = verdict(bridge(ReconciliationStatus.NOT_COMPARABLE))
        assert said.endswith("but the two sides do not measure the same supplies.")

    def test_a_side_that_is_missing_is_not_reported_as_a_difference(self):
        said = verdict(bridge(ReconciliationStatus.NOT_RUN, reconstructed=None, unexplained=None))
        assert said == "could not be reconciled: one side was not available."

    def test_a_round_that_recorded_no_conclusion_is_not_read_as_agreement(self):
        """Rows written before the statuses existed are left at NOT_RUN by
        migration 0047, deliberately: "a status inferred now is not the status
        the round reached". Those rows carry two figures and a residual, and
        reading the residual off them is exactly the inference that was
        refused - but so is calling them reconciled. They say neither."""
        said = verdict(bridge(ReconciliationStatus.NOT_RUN))
        assert said.startswith("could not be reconciled:"), "nor is it read as agreement"
        assert "unexplained" not in said, "the residual is not read off a row that concluded nothing"


@pytest.mark.asyncio
class TestWhatTheObservationLayerMayRaise:
    """The anomalous half, which is what actually reached the auditor."""

    async def _round(self, session) -> InvestigationRound:
        case = await a_case(session, name="Register Holder")
        round_ = InvestigationRound(
            case_id=case.id,
            round_number=1,
            trigger=RoundTrigger.INITIAL,
            status=RoundStatus.COMPLETED,
        )
        session.add(round_)
        await session.flush()
        return round_

    async def _observations(self, session, *bridges: Reconciliation) -> list[Observation]:
        round_ = await self._round(session)
        for record in bridges:
            record.round_id = round_.id
            session.add(record)
        await session.flush()
        return await _reconciliation_observations(session, round_)

    async def test_the_two_bridges_that_reconciled_raise_nothing(self, session):
        """The finding, as it shipped: a sales bridge 29 halalas apart and a
        purchase bridge 12, both MATCHED, both on the panel."""
        found = await self._observations(
            session,
            bridge(ReconciliationStatus.MATCHED),
            bridge(
                ReconciliationStatus.MATCHED,
                kind=ReconciliationKind.PURCHASE,
                unexplained=Decimal("-0.12"),
            ),
        )
        assert [item.anomalous for item in found] == [False, False]

    async def test_a_bridge_that_needed_explaining_to_close_raises_nothing_either(self, session):
        (found,) = await self._observations(session, bridge(ReconciliationStatus.EXPLAINED))
        assert not found.anomalous

    async def test_a_residual_that_survived_every_explanation_still_raises(self, session):
        """Narrowing this must not blunt it. This is the one the panel is for."""
        (found,) = await self._observations(
            session,
            bridge(ReconciliationStatus.UNEXPLAINED, unexplained=Decimal("28933.82")),
        )
        assert found.anomalous

    async def test_populations_that_cannot_be_compared_raise_nothing(self, session):
        (found,) = await self._observations(session, bridge(ReconciliationStatus.NOT_COMPARABLE))
        assert not found.anomalous

    async def test_the_residual_reaches_the_signal_as_an_amount(self, session):
        """``_amount_from`` has always looked for "unexplained" and nothing had
        ever put it there, so every reconciliation signal arrived carrying no
        figure - nothing could rank it and materiality could not assess it."""
        found = await self._observations(
            session,
            bridge(ReconciliationStatus.UNEXPLAINED, unexplained=Decimal("28933.82")),
        )
        (signal,) = collect(observations=found)
        assert signal.amount == Decimal("28933.82")


# ------------------------------------------------------------- the empty pocket
def rule_observation(key: str, detail: dict, *, severity=Severity.MEDIUM) -> Observation:
    return Observation(
        ref=EvidenceRef(RefKind.RULE, key, 1),
        label="A negative line is offset by a supply to the same customer",
        statement="4 customer(s) were credited more than they were billed.",
        value=Decimal(4),
        unit=Unit.COUNT,
        anomalous=True,
        severity=severity,
        detail=detail,
    )


class TestAStatedZeroIsNotAnAnswer:
    """The four credit notes, read by two rules, reported as two exposures."""

    def test_a_nil_vat_impact_does_not_hide_the_value_beneath_it(self):
        (signal,) = collect(
            observations=[
                rule_observation(
                    "SR-NEG-002",
                    {"vat_impact": "0.00", "amount_affected": "-24305.75"},
                )
            ]
        )
        assert signal.amount == Decimal("-24305.75"), "it used to read SAR 0.00"

    def test_the_two_rules_about_the_same_rows_now_agree(self):
        """SR-NEG-001 reports value; SR-NEG-002 reports value and a nil tax.
        They describe the same four lines, and the screen said 24,305.75 for
        one of them and 0.00 for the other."""
        value_only, with_nil_tax = collect(
            observations=[
                rule_observation("SR-NEG-001", {"amount_affected": "-24305.75"}),
                rule_observation("SR-NEG-002", {"vat_impact": "0.00", "amount_affected": "-24305.75"}),
            ]
        )
        assert value_only.amount == with_nil_tax.amount

    def test_vat_still_wins_over_value_when_there_is_any(self):
        """The preference order is right and is untouched. Only the zero went."""
        (signal,) = collect(
            observations=[
                rule_observation("SR-TRT-001", {"vat_impact": "45000.00", "amount_affected": "300000.00"})
            ]
        )
        assert signal.amount == Decimal("45000.00")

    def test_a_measurement_that_genuinely_came_to_nothing_is_still_nothing(self):
        """Not "skip every zero". Where every figure stated is zero, zero is
        what was measured, and inventing an absence would be the same class of
        mistake in the other direction."""
        (signal,) = collect(
            observations=[rule_observation("ZZ-NIL", {"vat_impact": "0.00", "amount_affected": "0.00"})]
        )
        assert signal.amount == Decimal("0.00")

    def test_a_rule_that_measured_no_money_still_has_no_amount(self):
        """Two absent invoice numbers have no figure because nothing about them
        is measured in riyals, which is not the same as a figure of zero."""
        (signal,) = collect(observations=[rule_observation("SR-SEQ-001", {"gaps": "2"})])
        assert signal.amount is None


# ------------------------------------------------------------- the threshold
def signal(key: str, amount: Decimal | None, origin=SignalOrigin.DETERMINISTIC_EXCEPTION) -> Signal:
    return Signal(
        origin=origin,
        key=key,
        statement="Something was measured.",
        severity=Severity.MEDIUM,
        amount=amount,
        cause=f"rule:{key}",
    )


class TestMaterialityHoldsBackAndCounts:
    POLICY = MaterialityPolicy()

    def test_below_the_threshold_leaves_the_list_and_is_counted(self):
        found = collect(
            raised=[signal("BIG", Decimal("345517.01")), signal("SMALL", Decimal("24305.75"))],
            materiality=self.POLICY,
        )
        assert [item.key for item in found] == ["BIG"]
        assert [item.key for item in found.immaterial] == ["SMALL"]

    def test_the_threshold_it_was_measured_against_is_stated(self):
        """So the auditor who set it is the one who decides it was set wrong."""
        found = collect(raised=[signal("SMALL", Decimal("1.00"))], materiality=self.POLICY)
        assert found.threshold == Decimal("50000.00")

    def test_a_signal_with_no_amount_is_never_called_immaterial(self):
        """It was not measured below the threshold. It was not measured in
        money at all, and reading that as small is the false pass rule 2 exists
        to prevent, one layer up."""
        found = collect(raised=[signal("SEQ", None)], materiality=self.POLICY)
        assert [item.key for item in found] == ["SEQ"]
        assert found.immaterial == []

    def test_the_sign_of_the_amount_does_not_decide_it(self):
        """A credit of 80,000 is 80,000 at stake."""
        found = collect(raised=[signal("REFUND", Decimal("-75307.53"))], materiality=self.POLICY)
        assert [item.key for item in found] == ["REFUND"]

    def test_what_the_auditor_raised_themselves_is_never_held_back(self):
        """They decided it was worth looking at. A threshold does not overrule
        that, and a question of theirs vanishing into a count would be the
        platform quietly disagreeing with the person using it."""
        theirs = raised_by_auditor(statement="The suppliers share a bank account.")
        found = collect(raised=[theirs], materiality=self.POLICY)
        assert len(found) == 1

    def test_no_policy_means_no_suppression(self):
        """Materiality is an auditor's decision. A caller that states none gets
        every signal, which is what every existing caller of this got."""
        found = collect(raised=[signal("TINY", Decimal("1.00"))])
        assert len(found) == 1
        assert found.immaterial == []
        assert found.threshold is None

    def test_a_source_that_arrives_afterwards_faces_the_same_test(self):
        """The reading of the descriptions and the enquiry into the totals are
        both added after the case has been collected. A list that took those
        without asking would make the threshold depend on which layer raised
        the signal."""
        found = collect(raised=[signal("BIG", Decimal("345517.01"))], materiality=self.POLICY)
        found.extend([signal("LATE", Decimal("12.00"))])
        assert [item.key for item in found] == ["BIG"]
        assert [item.key for item in found.immaterial] == ["LATE"]

    def test_a_cause_already_carried_as_an_issue_inflates_neither_number(self):
        found = collect(
            raised=[signal("BIG", Decimal("345517.01")), signal("SMALL", Decimal("100.00"))],
            materiality=self.POLICY,
        )
        kept = found.excluding({"rule:BIG", "rule:SMALL"})
        assert kept == []
        assert kept.immaterial == []
        assert kept.threshold == found.threshold

    def test_it_is_still_a_list(self):
        """Six tests and every caller in the platform treat what collect()
        returns as one, and the count rides along rather than replacing it."""
        assert collect() == []
        assert isinstance(collect(), list)


# --------------------------------------------------------- the reading's ceiling
class TestTheReadingSaysWhatItCut:
    """The ceiling stays. Taking it in silence does not."""

    def test_a_sweep_that_showed_everything_it_found_says_nothing(self):
        assert Sweep(ran=True).limitations() == ""

    def test_a_cut_list_says_how_many_and_why(self):
        said = Sweep(ran=True, crowded_out=3).limitations()
        assert "3 further observation(s) were found and not shown" in said
        assert f"keeps {discovery.MAX_OBSERVATIONS}" in said

    def test_the_drops_the_verification_made_are_said_too(self):
        """Counted since the sweep was written and never once reported. How
        often a model has to be held to the evidence is worth knowing before
        trusting what got through."""
        said = Sweep(ran=True, misplaced=2, unquoted=1).limitations()
        assert "2 were discarded for naming no line that was read" in said
        assert "1 were discarded for quoting words that are not in the file" in said


@pytest.mark.asyncio
class TestTheCeilingEndToEnd:
    """Nine groups in, six out, and the three said rather than dropped."""

    GROUPS = 9

    async def _case_with_a_register(self, session) -> AuditCase:
        case = await a_case(session, name="Crowded Register", number="VAT-2026-09401")
        document = CaseDocument(
            case_id=case.id,
            document_kind=DocumentKind.PURCHASE_REGISTER,
            filename="purchases.xlsx",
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
            kind=DatasetKind.PURCHASE_REGISTER,
            version=1,
            checksum=uuid.uuid4().hex,
            parse_status=ParseStatus.PARSED,
        )
        session.add(dataset)
        await session.flush()
        session.add_all(
            [
                RegisterRow(
                    dataset_id=dataset.id,
                    row_number=index + 1,
                    description=f"Line {index + 1}",
                    amount_excl_vat=Decimal("1000.00"),
                    vat_charged=Decimal("150.00"),
                )
                for index in range(self.GROUPS)
            ]
        )
        await session.flush()
        return case

    def _llm(self):
        """A model that returns one distinct group per line it was shown."""
        import json

        from app.llm import InMemoryTraceSink, LLMService, LLMSettings
        from app.llm.adapters.base import LLMAdapter
        from app.llm.types import CompletionResult, TokenUsage

        groups = self.GROUPS

        class GroupsEverything(LLMAdapter):
            name = "groups-everything"

            async def complete(self, request) -> CompletionResult:
                payload = {
                    "observations": [
                        {
                            "observation": f"Reason {index + 1}",
                            "why": "This business installs air conditioning.",
                            "locators": [f"purchase-register#row-{index + 1}"],
                            "quotes": [f"Line {index + 1}"],
                        }
                        for index in range(groups)
                    ]
                }
                return CompletionResult(
                    text=json.dumps(payload),
                    model=request.model,
                    usage=TokenUsage(),
                    finish_reason="stop",
                )

            async def embed(self, request):  # pragma: no cover - unused
                raise NotImplementedError

        return LLMService(
            LLMSettings(
                llm_target="echo",
                llm_default_model="test-model",
                llm_capabilities="json_output,temperature",
            ),
            adapter=GroupsEverything(),
            trace_sink=InMemoryTraceSink(),
        )

    async def test_it_keeps_six_and_says_it_found_more(self, session):
        case = await self._case_with_a_register(session)
        found = await discovery.sweep(
            session,
            case_id=case.id,
            case_number=case.case_number,
            profile=BusinessProfile(activity="Air conditioning installation."),
            llm=self._llm(),
        )
        assert found.ran
        assert len(found.observations) == discovery.MAX_OBSERVATIONS
        assert found.crowded_out == self.GROUPS - discovery.MAX_OBSERVATIONS
        assert "were found and not shown" in found.limitations()

    async def test_a_reading_inside_the_ceiling_reports_no_cut(self, session):
        """Six shown out of six found and six shown out of nine are the same
        screen, and only this number separates them."""
        self.GROUPS = discovery.MAX_OBSERVATIONS
        try:
            case = await self._case_with_a_register(session)
            found = await discovery.sweep(
                session,
                case_id=case.id,
                case_number=case.case_number,
                profile=BusinessProfile(activity="Air conditioning installation."),
                llm=self._llm(),
            )
            assert len(found.observations) == discovery.MAX_OBSERVATIONS
            assert found.crowded_out == 0
            assert found.limitations() == ""
        finally:
            del self.GROUPS


# ------------------------------------------- the same empty pocket, other layers
class TestTheEmptyPocketIsNotOnlyInTheSignalReader:
    """Rule 1: the class of gap, not the instance that was shown.

    The same order - tax first, value beneath it - is applied in three places,
    and two of them were taking a nil VAT figure as the answer.
    """

    def test_a_reading_with_no_tax_on_it_carries_the_value_it_found(self):
        """A reading of three hundred thousand riyals of zero-rated lines has a
        nil VAT figure. It does not have a nil exposure, and under materiality
        the difference is the whole question of whether it is shown at all."""
        found = Sweep(
            ran=True,
            observations=[
                discovery.Observation(
                    observation="Fees billed with no tax",
                    why="The registration covers taxable supplies.",
                    locators=["sales-register#row-1"],
                    rows=1,
                    amount=Decimal("297062.75"),
                    vat=Decimal("0.00"),
                )
            ],
        )
        (raised,) = discovery.to_signals(found)
        assert raised.amount == Decimal("297062.75")

    def test_tax_still_leads_where_there_is_tax(self):
        found = Sweep(
            ran=True,
            observations=[
                discovery.Observation(
                    observation="Staff entertainment",
                    why="This business installs air conditioning.",
                    locators=["purchase-register#row-1"],
                    rows=1,
                    amount=Decimal("14000.00"),
                    vat=Decimal("2100.00"),
                )
            ],
        )
        (raised,) = discovery.to_signals(found)
        assert raised.amount == Decimal("2100.00")

    def test_a_reading_the_platform_cannot_price_still_carries_no_figure(self):
        found = Sweep(
            ran=True,
            observations=[
                discovery.Observation(
                    observation="An account named entertainment",
                    why="Read off the ledger, which carries no amounts here.",
                    locators=["general-ledger#row-9"],
                    rows=1,
                )
            ],
        )
        (raised,) = discovery.to_signals(found)
        assert raised.amount is None


# ------------------------------------- suppression that makes its own noise back
@pytest.mark.asyncio
class TestWhatTheEnquiryIsToldWasAlreadyAsked:
    """The failure mode a threshold introduces if nobody looks for it.

    The enquiry into the totals runs last and is handed what has already been
    raised, so it does not ask a second time in vaguer words. Hand it only the
    surviving half and the vaguer version comes back - carrying no figure of
    its own, so the threshold that removed the precise statement lets the
    imprecise one straight through. The list gets longer and less useful, which
    is the opposite of what the threshold was added for.
    """

    async def test_a_held_back_signal_still_counts_as_asked(self, session, monkeypatch):
        from app.investigation import enquiry as enquiry_module
        from app.investigation import hypothesis_service

        seen: list[tuple[str, ...]] = []

        def remember(ctx, *, already_asked=()):
            seen.append(tuple(already_asked))
            return []

        async def ask(*args, **kwargs):
            return []

        monkeypatch.setattr(hypothesis_service, "build_rule_context", _any_context)
        monkeypatch.setattr(enquiry_module, "picture", remember)
        monkeypatch.setattr(enquiry_module, "ask", ask)
        monkeypatch.setattr(enquiry_module, "to_signals", lambda found: [])

        raised = collect(
            raised=[signal("BIG", Decimal("345517.01")), signal("SMALL", Decimal("100.00"))],
            materiality=MaterialityPolicy(),
        )
        assert len(raised) == 1 and len(raised.immaterial) == 1, "the fixture, not the guarantee"

        await hypothesis_service._enquire(session, uuid.uuid4(), 1, "VAT-2026-09400", raised, None)
        assert seen == [("Something was measured.", "Something was measured.")]


async def _any_context(session, case_id, *, round_number=0):
    """Stands in for a context this test has no documents to build.

    It carries the case's period because a real context always does and the
    enquiry reads it - a bare ``object()`` stood in until the questions started
    being asked about a stated period rather than "the period under audit".
    Nothing in this test turns on the dates; what is being tested is which
    statements the enquiry is told were already raised.
    """
    return SimpleNamespace(period_from=date(2025, 1, 1), period_to=date(2025, 3, 31))
