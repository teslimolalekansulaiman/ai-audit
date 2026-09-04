"""The shared AI substrate: references, tools and guards.

These are unit tests over the parts that hold whether or not a model is
connected. That matters more than usual here, because the configured target is
the offline stand-in: the guards are the only thing standing between a
hypothetical model's output and an audit file, and they have to be demonstrably
correct before there is anything to check.
"""

from decimal import Decimal

import pytest

from app.ai import guards
from app.ai.agents import _hypothesis_prose
from app.ai.context import (
    CaseContext,
    CaseFacts,
    DocumentFacts,
    EvidenceRef,
    FindingFacts,
    Observation,
    RefKind,
    Unit,
    cluster,
)
from app.ai.guards import GuardKind
from app.ai.parsing import parse_object
from app.ai.regulation import NullRegulationSource, RegulationHit, is_configured
from app.ai.tools import Capability, ToolError, _evaluate, described, tools_for
from app.investigation.enums import DatasetKind


def _context(*observations: Observation, findings: tuple[FindingFacts, ...] = ()) -> CaseContext:
    return CaseContext(
        case=CaseFacts(
            case_id=None,
            case_number="VAT-2026-00001",
            taxpayer_name="Example Trading Co",
            tax_identification_number="3001234567",
            period_from=None,
            period_to=None,
            status="UNDER_AUDIT",
            creation_reason="Risk selection",
        ),
        observations=observations,
        documents=DocumentFacts(),
        findings=findings,
    )


def _observation(key: str, value: str, **kwargs) -> Observation:
    return Observation(
        ref=EvidenceRef(RefKind.PROBE, key, 3),
        label=kwargs.pop("label", key),
        statement=kwargs.pop("statement", "A measured value."),
        value=Decimal(value),
        unit=kwargs.pop("unit", Unit.MONEY),
        **kwargs,
    )


class TestEvidenceRef:
    def test_a_reference_round_trips(self):
        ref = EvidenceRef(RefKind.RULE, "SR-BEN-001", 3)
        assert str(ref) == "rule:SR-BEN-001@r3"
        assert EvidenceRef.parse(str(ref)) == ref

    def test_the_round_is_part_of_the_identity(self):
        # The same rule in two rounds is two different measurements, and a
        # finding that cited round 3 must keep citing round 3.
        assert EvidenceRef(RefKind.RULE, "SR-BEN-001", 3) != EvidenceRef(RefKind.RULE, "SR-BEN-001", 4)

    def test_a_reference_without_a_round_is_valid(self):
        ref = EvidenceRef.parse("finding:abc-123")
        assert ref == EvidenceRef(RefKind.FINDING, "abc-123", None)

    @pytest.mark.parametrize(
        "text", ["", "not a ref", "invented:thing@r1", "rule:@r2", "rule:X@rlater", "rule"]
    )
    def test_nonsense_does_not_parse(self, text):
        assert EvidenceRef.parse(text) is None


class TestCaseContext:
    def test_anomalies_are_a_subset_not_a_verdict(self):
        context = _context(
            _observation("clean", "10.00"),
            _observation("odd", "20.00", anomalous=True),
        )
        assert [str(o.ref) for o in context.anomalies()] == ["probe:odd@r3"]
        # Nothing about being anomalous makes it a finding: the case holds none.
        assert context.findings == ()

    def test_the_index_resolves_by_string_or_reference(self):
        observation = _observation("share", "0.31")
        context = _context(observation)
        assert context.resolve("probe:share@r3") is observation
        assert context.resolve(observation.ref) is observation
        assert context.resolve("probe:absent@r3") is None

    def test_clustering_groups_by_the_dataset_that_produced_it(self):
        context = _context(
            _observation("a", "1.00", dataset=DatasetKind.SALES_REGISTER, anomalous=True),
            _observation("b", "2.00", dataset=DatasetKind.SALES_REGISTER, anomalous=True),
            _observation("c", "3.00", dataset=DatasetKind.PURCHASE_REGISTER, anomalous=True),
        )
        grouped = dict(cluster(context.anomalies()))
        assert len(grouped["SALES_REGISTER"]) == 2
        assert len(grouped["PURCHASE_REGISTER"]) == 1

    def test_rule_codes_cluster_by_their_register_prefix(self):
        anomaly = Observation(
            ref=EvidenceRef(RefKind.RULE, "PR-BEN-001", 2),
            label="Benford",
            statement="Digit distribution.",
            anomalous=True,
        )
        assert dict(cluster([anomaly])).keys() == {"PURCHASE_REGISTER"}


class TestNumberGuard:
    def test_a_figure_from_the_case_passes(self):
        context = _context(_observation("total", "4812330.00"))
        assert guards.check_numbers("The register totals 4812330.00.", context).clean

    def test_the_same_figure_written_with_separators_passes(self):
        context = _context(_observation("total", "4812330.00"))
        assert guards.check_numbers("The register totals 4,812,330.00.", context).clean

    def test_a_figure_nobody_measured_is_rejected(self):
        # This is the failure the guard exists for: two of our numbers added
        # together reads exactly like a measured one.
        context = _context(_observation("total", "4812330.00"))
        report = guards.check_numbers("The understatement is 721849.50.", context)
        assert not report.clean
        assert report.breaches[0].kind is GuardKind.UNSOURCED_NUMBER

    def test_small_counts_and_dates_are_not_treated_as_figures(self):
        context = _context()
        text = "3 of the 12 issues remain open as at 2026-03-31."
        assert guards.check_numbers(text, context).clean

    def test_the_audit_period_is_a_date_not_a_figure(self):
        # A year on its own survived the date pattern, so an answer naming the
        # period it audits was rejected for citing a figure nobody measured.
        # On a VAT audit that is most answers.
        context = _context()
        assert guards.check_numbers("The 2026 period is understated.", context).clean
        assert guards.check_numbers("Compared with 2025, output tax fell.", context).clean

    def test_a_year_shaped_amount_is_still_checked_when_written_as_money(self):
        # The exemption is for a bare integer that reads as a year. Written the
        # way money is written, it is a figure again.
        context = _context()
        assert not guards.check_numbers("The adjustment is 2,026.", context).clean
        assert not guards.check_numbers("The adjustment is 2026.00.", context).clean

    def test_a_caller_may_admit_figures_from_outside_the_snapshot(self):
        context = _context()
        text = "Please respond by providing 30000.00 in supporting invoices."
        assert not guards.check_numbers(text, context).clean
        assert guards.check_numbers(text, context, extra=["30000.00"]).clean

    def test_figures_inside_a_detail_map_count_as_sourced(self):
        context = _context(
            _observation("recon", "0.00", detail={"declared": "1500000.00", "reconstructed": "1543210.00"})
        )
        assert guards.check_numbers("Declared 1500000.00 against 1543210.00.", context).clean


class TestReferenceGuard:
    def test_a_resolvable_reference_passes(self):
        context = _context(_observation("share", "0.31"))
        assert guards.check_references("See probe:share@r3.", context).clean

    def test_an_invented_reference_is_rejected(self):
        context = _context(_observation("share", "0.31"))
        report = guards.check_references("See probe:fabricated@r3.", context)
        assert not report.clean
        assert report.breaches[0].kind is GuardKind.UNKNOWN_REFERENCE

    def test_a_known_key_without_a_round_is_accepted(self):
        context = _context(_observation("share", "0.31"))
        assert guards.check_references("See probe:share.", context).clean


class TestCitationGuard:
    def test_with_no_source_configured_every_citation_is_refused(self):
        # Not a policy choice at generation time - there is nowhere a real
        # citation could have come from, so any citation is invented.
        source = NullRegulationSource()
        assert not is_configured(source)
        report = guards.check_citation("Article 33 of the VAT Implementing Regulations", source)
        assert report.breaches[0].kind is GuardKind.FABRICATED_CITATION

    def test_no_citation_is_always_acceptable(self):
        assert guards.check_citation(None, NullRegulationSource()).clean
        assert guards.check_citation("  ", NullRegulationSource()).clean

    def test_a_configured_source_admits_only_what_it_returned(self):
        class Stub:
            def search(self, query, *, top_k=3):
                return [RegulationHit("Art. 40", "Zero rating", "...", "corpus")]

            def describe(self):
                return "Stub corpus"

        source = Stub()
        assert guards.check_citation("Art. 40", source, allowed=["Art. 40"]).clean
        assert not guards.check_citation("Art. 41", source, allowed=["Art. 40"]).clean


class TestAssertionGuard:
    def test_a_reproduced_block_passes(self):
        frozen = ["The VAT declared for the period was 150000.00."]
        text = f"Dear Sir or Madam,\n\n{frozen[0]}\n\nPlease provide the following."
        assert guards.check_assertions(text, frozen).clean

    def test_a_reworded_block_is_rejected(self):
        frozen = ["The VAT declared for the period was 150000.00."]
        text = "The VAT declared for the period was around 150,000."
        report = guards.check_assertions(text, frozen)
        assert report.breaches[0].kind is GuardKind.ALTERED_ASSERTION

    def test_a_dropped_block_is_rejected(self):
        assert not guards.check_assertions("Nothing of the sort.", ["Required sentence."]).clean


class TestArithmetic:
    def test_it_is_exact_not_floating_point(self):
        # 0.1 + 0.2 is the canonical float failure. An audit figure cannot
        # inherit it, so every literal becomes a Decimal.
        assert _evaluate("0.1 + 0.2") == Decimal("0.3")

    def test_ordinary_expressions(self):
        assert _evaluate("(1000 + 500) * 0.15") == Decimal("225.00")
        assert _evaluate("-250 + 1000") == Decimal("750")

    @pytest.mark.parametrize(
        "expression",
        [
            "__import__('os').system('ls')",
            "open('/etc/passwd')",
            "total * 2",
            "1 ** 200000",
            "[1,2,3]",
        ],
    )
    def test_anything_that_is_not_arithmetic_is_refused(self, expression):
        with pytest.raises(ToolError):
            _evaluate(expression)

    def test_division_by_zero_is_a_refusal_not_a_crash(self):
        with pytest.raises(ToolError):
            _evaluate("100 / 0")


class TestToolAccess:
    def test_drafting_gets_no_tools(self):
        # A drafter that can look up a figure can put a different figure in a
        # letter than the one the finding was decided on.
        assert tools_for(Capability.DRAFTING) == ()

    def test_only_the_investigator_may_propose_probes(self):
        assert "run_probe" in {tool.name for tool in tools_for(Capability.INVESTIGATOR)}
        assert "run_probe" not in {tool.name for tool in tools_for(Capability.CHAT)}

    def test_chat_is_read_only(self):
        assert all(not tool.mutates for tool in tools_for(Capability.CHAT))

    def test_only_one_tool_writes_at_all(self):
        assert [entry["name"] for entry in described() if entry["mutates"]] == ["run_probe"]

    def test_every_tool_declares_a_schema_a_model_could_use(self):
        for tool in tools_for(Capability.INVESTIGATOR):
            schema = tool.schema()
            assert schema["name"] and schema["description"]
            assert schema["parameters"]["type"] == "object"


class TestProposedProbesStayAttributable:
    """A stored spec is the record of what produced a number.

    Two clusters proposing the same key with different questions is ordinary -
    a model has no view of what it named elsewhere in the same run. What is not
    acceptable is the second result being filed against the first's spec, which
    would attribute a measurement to a question nobody asked.
    """

    async def test_a_colliding_key_with_a_different_spec_gets_its_own(self, clean_tables):
        from sqlalchemy import select

        from app.ai.tools import Capability as ToolCapability
        from app.ai.tools import ToolContext, invoke
        from app.db import SessionLocal
        from app.investigation.models import CaseProbe

        async with SessionLocal() as session:
            case = await _seed_case(session)
            ctx = ToolContext(session=session, case_id=case.id, round_number=1)

            base = {
                "dataset": "SALES_REGISTER",
                "shape": "COUNT",
                "where": [{"field": "vat_charged", "op": "eq", "value": "0"}],
            }
            await invoke(ctx, ToolCapability.INVESTIGATOR, "run_probe", {"key": "shared", "spec": base})
            await invoke(
                ctx,
                ToolCapability.INVESTIGATOR,
                "run_probe",
                {"key": "shared", "spec": {**base, "shape": "SHARE", "measure": "amount_excl_vat"}},
            )

            keys = sorted(
                (await session.execute(select(CaseProbe.key).where(CaseProbe.case_id == case.id)))
                .scalars()
                .all()
            )
            assert keys == ["shared", "shared-2"]

    async def test_the_same_question_twice_is_stored_once(self, clean_tables):
        from sqlalchemy import func, select

        from app.ai.tools import Capability as ToolCapability
        from app.ai.tools import ToolContext, invoke
        from app.db import SessionLocal
        from app.investigation.models import CaseProbe

        async with SessionLocal() as session:
            case = await _seed_case(session)
            ctx = ToolContext(session=session, case_id=case.id, round_number=1)
            spec = {"key": "repeated", "spec": {"dataset": "SALES_REGISTER", "shape": "COUNT"}}
            await invoke(ctx, ToolCapability.INVESTIGATOR, "run_probe", spec)
            await invoke(ctx, ToolCapability.INVESTIGATOR, "run_probe", spec)

            count = await session.scalar(select(func.count(CaseProbe.id)).where(CaseProbe.case_id == case.id))
            assert count == 1


async def _seed_case(session):
    """The smallest case a probe can be proposed against."""
    from datetime import date

    from app.models import AuditCase, Taxpayer

    taxpayer = Taxpayer(
        name="Example Trading Co",
        tin="3001234567",
        vat_number="300123456700003",
        contact_phone="+966500000000",
        contact_address="Riyadh",
        email="finance@example.test",
    )
    session.add(taxpayer)
    await session.flush()
    case = AuditCase(
        case_number="VAT-2026-09001",
        taxpayer_id=taxpayer.id,
        creation_reason="Probe attribution test",
        tax_period_from=date(2025, 1, 1),
        tax_period_to=date(2025, 3, 31),
        audit_manager="B. Manager",
        audit_supervisor="C. Supervisor",
        audit_officer="A. Officer",
    )
    session.add(case)
    await session.flush()
    return case


class TestReadingWhatAModelActuallyReturned:
    """Tolerant of formatting, never of content.

    Every stage asks for JSON and none of them reliably gets it: models wrap the
    answer in a fence, announce it first, or explain themselves afterwards.
    None of that is a failure of the answer, and refusing it would mean the
    platform only works against models with a strict JSON mode - which rules out
    running it locally, which is how most people will first try it.

    What must not become tolerant is the content. A malformed object is a
    refusal, because the alternative is a repaired value nobody produced
    entering an audit file.
    """

    def test_plain_json(self):
        assert parse_object('{"answer": "yes"}') == {"answer": "yes"}

    def test_a_markdown_fence(self):
        assert parse_object('```json\n{"answer": "yes"}\n```') == {"answer": "yes"}
        assert parse_object('```\n{"answer": "yes"}\n```') == {"answer": "yes"}

    def test_an_announcement_before_it(self):
        assert parse_object('Here is the JSON:\n{"answer": "yes"}') == {"answer": "yes"}

    def test_an_explanation_after_it(self):
        text = '{"answer": "yes"}\n\nI based this on the sales register.'
        assert parse_object(text) == {"answer": "yes"}

    def test_a_brace_inside_a_string_does_not_close_the_object(self):
        """The case a first-brace-to-last-brace slice gets silently wrong.

        Silently is the problem: the truncated text still parses, so the caller
        gets a smaller object rather than an error.
        """
        text = 'Note:\n{"answer": "the pattern is {like this}", "citations": []}\nDone.'
        assert parse_object(text) == {"answer": "the pattern is {like this}", "citations": []}

    def test_nested_objects_survive(self):
        text = '```json\n{"hypotheses": [{"probe": {"shape": "COUNT"}}]}\n```'
        assert parse_object(text) == {"hypotheses": [{"probe": {"shape": "COUNT"}}]}

    @pytest.mark.parametrize(
        "text",
        [
            "",
            "   ",
            None,
            "I could not answer that.",
            '{"answer": "unterminated',
            '{"answer": }',
            "[1, 2, 3]",
            '"just a string"',
        ],
    )
    def test_anything_that_is_not_an_object_is_a_refusal(self, text):
        assert parse_object(text) is None

    def test_it_does_not_repair_what_it_cannot_read(self):
        """No coercion, no filling in, no guessing at what was meant."""
        assert parse_object('{"amount": 1,234.50}') is None


class TestTheHypothesisReachingTheAuditFile:
    """What the auditor is shown as the model's assessment.

    The flag hypothesis agent asks for a JSON object and used to store the
    completion verbatim, so whatever the model emitted became the assessment on
    the issue: a compliant model's raw ``{"hypotheses": [...]}`` for a person to
    decipher, and a chatty one's markdown fence and closing pleasantry with it.

    The line is the same one :func:`parse_object` draws. Formatting is read
    leniently; content is not written at all unless the model produced it.
    """

    def test_a_compliant_answer_becomes_sentences(self):
        prose = _hypothesis_prose(
            parse_object(
                '{"hypotheses": [{"explanation": "Credit notes posted outside the register.",'
                ' "evidence_that_would_settle_it": "The credit note listing for the period."}],'
                ' "priority_question": "Were any credit notes raised after the return was filed?"}'
            )
        )
        assert prose == (
            "Possible explanation: Credit notes posted outside the register.\n"
            "What would settle it: The credit note listing for the period.\n"
            "Worth asking first: Were any credit notes raised after the return was filed?"
        )

    def test_a_chatty_answer_loses_the_chatter_and_the_fence(self):
        prose = _hypothesis_prose(
            parse_object(
                "Here is the JSON you asked for:\n\n"
                '```json\n{"hypotheses": [{"explanation": "A timing difference."}]}\n```\n\n'
                "Let me know if you need anything else."
            )
        )
        assert prose == "Possible explanation: A timing difference."

    @pytest.mark.parametrize(
        "text",
        [
            "I could not assess that.",
            '{"hypotheses": []}',
            '{"hypotheses": [{"explanation": "   "}]}',
            '{"hypotheses": "not a list"}',
            '{"priority_question": "What about the credit notes?"}',
            "",
        ],
    )
    def test_no_usable_hypothesis_writes_nothing(self, text):
        """Not a heading with silence under it, which reads as "nothing to say"."""
        assert _hypothesis_prose(parse_object(text)) == ""

    def test_nothing_is_summarised_rewritten_or_invented(self):
        """Every sentence returned is one the model wrote."""
        explanation = "Output VAT was declared on a gross rather than a net basis."
        prose = _hypothesis_prose(parse_object(f'{{"hypotheses": [{{"explanation": "{explanation}"}}]}}'))
        assert explanation in prose
        assert prose.replace("Possible explanation: ", "") == explanation
