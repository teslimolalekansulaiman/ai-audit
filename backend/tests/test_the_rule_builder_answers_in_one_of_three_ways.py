"""An auditor's own check, read into something the platform can run - or not.

The form that collects a check asks for no column name, no dataset key and no
threshold operator. It collects the *question*, in the language of the work, and
this is the step that reads it: a second entrance to the machinery the
regulatory sweep already drives, with the auditor where the article used to be.

The whole of what is being tested here is that the reading is honest about what
came of it. Three things can be true of a check an auditor wrote:

    it is arithmetic        a quantity over columns the parser produces, and
                            the platform can settle it without semantics
    it is a judgement       what the transactions are, which only their
                            descriptions can say
    it cannot be run        as written, and the answer says exactly what is
                            missing

The third is the one a weaker implementation would avoid, because always
producing *something* looks more capable. It is not: a check approximated into
the nearest thing the engine could run would come back a round later as a
screen of blank verdicts, and the auditor would have been told it worked. So it
is a first class answer with four shapes, and most of this file is about
reaching each of them deliberately.

And one state that is deliberately **not** the third answer. A model that was
never configured, could not be reached, or did not answer is a fact about the
platform. "We could not read your check" and "your check cannot be run" are
different sentences with different next actions, and an implementation that
collapsed them would tell an auditor their rule was impossible when the truth
was that nobody looked.
"""

import json

import pytest

from app.ai import prompts
from app.ai.criteria import Method
from app.ai.rule_builder import Answer, Draft, Missing, documents_of, read_draft
from app.ai.sweep import READS_AS_LINES
from app.domain.documents import DOCUMENT_KIND_LABELS, DocumentKind
from app.investigation.enums import DatasetKind
from app.probes.spec import DATASET_FIELDS, ProbeOrigin, ProbeShape
from app.rules.catalogue import READ_AS_DATA

pytestmark = pytest.mark.anyio


# ------------------------------------------------------------------ the stubs
class _Agent:
    """An agent that answers with whatever a test hands it, and records the ask."""

    def __init__(self, payload: object):
        self._payload = payload if isinstance(payload, str) else json.dumps(payload)
        self.asked: list[dict[str, str]] = []

    async def run(self, **fields: str) -> str:
        self.asked.append(dict(fields))
        return self._payload


class _Unreachable:
    def __init__(self) -> None:
        self.asked: list[dict[str, str]] = []

    async def run(self, **_fields: str) -> str:
        raise RuntimeError("the gateway refused the request")


def _draft(**overrides: object) -> Draft:
    base: dict[str, object] = {
        "name": "Zero rated sales without an export document",
        "what_should_be_checked": (
            "Any sale recorded at zero per cent where the customer is not outside the Kingdom."
        ),
        "documents": (DatasetKind.SALES_REGISTER,),
    }
    base.update(overrides)
    return Draft(**base)  # type: ignore[arg-type]


MEASURABLE = {
    "understood": "Sum the sales recorded at a zero rate, and flag any amount at all.",
    "method": Method.MEASURE.value,
    "dataset": DatasetKind.SALES_REGISTER.value,
    "measure": {
        "shape": ProbeShape.SUM.value,
        "measure": "amount_excl_vat",
        "where": [{"field": "vat_rate", "op": "eq", "value": "0"}],
        "threshold": {"op": "gt", "value": "0"},
    },
    "what_would_settle_it": "The export documentation for each sale.",
}

SEMANTIC = {
    "understood": "Read each purchase description and decide whether it is staff entertainment.",
    "method": Method.READ_LINES.value,
    "dataset": DatasetKind.PURCHASE_REGISTER.value,
    "criteria": "The purchase is hospitality or entertainment provided to staff or to guests.",
    "disqualifying_facts": ["The description states a statutory obligation to provide it."],
    "what_would_settle_it": "The invoice and whatever authorises the expenditure.",
}


# ------------------------------------------------------------ the first answer
class TestAnArithmeticCheckBecomesASpec:
    """A quantity over columns the parser already produces."""

    async def test_it_compiles_to_a_probe_and_says_what_it_would_run(self):
        plan = await read_draft(_Agent(MEASURABLE), case_ref="C-1", draft=_draft())

        assert plan.answer is Answer.DETERMINISTIC
        assert plan.missing is None
        assert plan.probe is not None
        assert plan.probe.shape is ProbeShape.SUM
        assert plan.dataset is DatasetKind.SALES_REGISTER
        assert "vat rate is 0" in plan.probe.describe()

    async def test_the_spec_is_parsed_and_not_taken_on_trust(self):
        """`Probe.from_json` is the whole of what is believed: a shape, a
        column, a filter and a threshold, each refused if it is not one of
        ours. Nothing arrives as a string that something later evaluates."""
        plan = await read_draft(_Agent(MEASURABLE), case_ref="C-1", draft=_draft())

        assert plan.probe is not None
        assert plan.probe.measure is not None
        assert plan.probe.threshold is not None
        assert [c.field.value for c in plan.probe.where] == ["vat_rate"]

    async def test_it_carries_no_criteria(self):
        """The two halves are exclusive. A plan that arrived as both would have
        the classifier reading descriptions to answer a question arithmetic had
        already settled, and the two answers would not have to agree."""
        plan = await read_draft(_Agent(MEASURABLE), case_ref="C-1", draft=_draft())
        assert plan.criteria is None

    async def test_the_question_asked_is_the_auditors_own_words(self):
        plan = await read_draft(_Agent(MEASURABLE), case_ref="C-1", draft=_draft())
        assert plan.probe is not None
        assert plan.probe.question == _draft().what_should_be_checked
        assert plan.probe.title == _draft().name

    async def test_the_origin_records_who_asked_and_not_who_drafted_the_json(self):
        """A model wrote the spec; the auditor asked the question, and approves
        what it reads back before it reaches the engine. The origin is the one
        thing on a stored probe that says whose question it is."""
        plan = await read_draft(_Agent(MEASURABLE), case_ref="C-1", draft=_draft())
        assert plan.probe is not None
        assert plan.probe.origin is ProbeOrigin.AUDITOR

    async def test_nothing_is_filed_so_the_key_says_so(self):
        plan = await read_draft(_Agent(MEASURABLE), case_ref="C-1", draft=_draft())
        assert plan.probe is not None
        assert plan.probe.key == "awaiting-approval"

    async def test_the_reading_is_carried_on_the_spec_so_an_approved_check_keeps_it(self):
        """The probe's rationale is where a model's prose belongs, and it is
        the record of what the auditor was shown when they approved it."""
        plan = await read_draft(_Agent(MEASURABLE), case_ref="C-1", draft=_draft())

        assert plan.probe is not None
        assert plan.probe.rationale == plan.understood
        assert plan.runnable

    async def test_the_document_is_the_auditors_even_where_the_spec_named_another(self):
        """A spec that measured a different file than the plan names would read
        back correctly to the auditor and then run on something else."""
        payload = {**MEASURABLE, "measure": {**MEASURABLE["measure"]}}
        payload["measure"]["dataset"] = DatasetKind.BANK_STATEMENT.value

        plan = await read_draft(_Agent(payload), case_ref="C-1", draft=_draft())

        assert plan.answer is Answer.DETERMINISTIC
        assert plan.probe is not None
        assert plan.probe.dataset is DatasetKind.SALES_REGISTER


# ----------------------------------------------------------- the second answer
class TestAJudgementBecomesCriteria:
    """What the transactions are, put to the descriptions and nothing else."""

    async def test_it_compiles_to_criteria_the_classifier_can_apply(self):
        plan = await read_draft(
            _Agent(SEMANTIC),
            case_ref="C-1",
            draft=_draft(documents=(DatasetKind.PURCHASE_REGISTER,)),
        )

        assert plan.answer is Answer.SEMANTIC
        assert plan.missing is None
        assert plan.criteria is not None
        assert "hospitality" in plan.criteria.criteria
        assert plan.dataset is DatasetKind.PURCHASE_REGISTER

    async def test_the_exceptions_the_check_states_come_with_it(self):
        """A check with exceptions applied without them produces findings that
        are wrong - every staff meal the law requires, raised as a breach."""
        plan = await read_draft(
            _Agent(SEMANTIC),
            case_ref="C-1",
            draft=_draft(documents=(DatasetKind.PURCHASE_REGISTER,)),
        )

        assert plan.criteria is not None
        assert len(plan.criteria.exceptions) == 1
        assert "statutory obligation" in plan.criteria.exceptions[0].fact

    async def test_no_exclusion_category_nobody_declared(self):
        """The exceptions arrive as plain facts, so there are no named keys for
        a verdict to be filed under. An authored check does not get a taxonomy
        of exclusions it never wrote."""
        plan = await read_draft(
            _Agent(SEMANTIC),
            case_ref="C-1",
            draft=_draft(documents=(DatasetKind.PURCHASE_REGISTER,)),
        )

        assert plan.criteria is not None
        assert plan.criteria.keys == ()
        assert plan.criteria.limb_keys == ()

    async def test_a_check_stating_no_exceptions_is_given_none(self):
        payload = {**SEMANTIC, "disqualifying_facts": []}
        plan = await read_draft(
            _Agent(payload),
            case_ref="C-1",
            draft=_draft(documents=(DatasetKind.PURCHASE_REGISTER,)),
        )

        assert plan.criteria is not None
        assert plan.criteria.exceptions == ()

    async def test_the_question_is_put_to_descriptions_and_never_to_figures(self):
        """Structural rather than promised. What the classifier receives has no
        money on it, and what a check asks of it has nowhere to put a figure -
        so a semantic check cannot turn on an amount however it is worded. A
        check that needs one is the other machine."""
        from app.ai.criteria import Criteria, Line

        for shape in (Criteria, Line):
            named = " ".join(shape.__dataclass_fields__)
            for word in ("amount", "total", "vat", "value", "money", "figure"):
                assert word not in named, f"{shape.__name__}.{word}"

    async def test_it_carries_no_probe(self):
        plan = await read_draft(
            _Agent(SEMANTIC),
            case_ref="C-1",
            draft=_draft(documents=(DatasetKind.PURCHASE_REGISTER,)),
        )
        assert plan.probe is None


# ------------------------------------------------------------ the third answer
class TestACheckThatCannotBeRunSaysWhatIsMissing:
    """Four shapes, three of them the three the sweep already tells apart."""

    async def test_a_measurable_check_with_no_measurement_has_nothing_to_approve(self):
        payload = {k: v for k, v in MEASURABLE.items() if k != "measure"}
        plan = await read_draft(_Agent(payload), case_ref="C-1", draft=_draft())

        assert plan.answer is Answer.NOT_EXPRESSIBLE
        assert plan.missing is Missing.NO_TEST
        assert plan.probe is None

    async def test_a_semantic_check_with_no_criteria_has_nothing_to_apply(self):
        payload = {k: v for k, v in SEMANTIC.items() if k != "criteria"}
        plan = await read_draft(
            _Agent(payload),
            case_ref="C-1",
            draft=_draft(documents=(DatasetKind.PURCHASE_REGISTER,)),
        )

        assert plan.answer is Answer.NOT_EXPRESSIBLE
        assert plan.missing is Missing.NO_TEST
        assert plan.criteria is None

    async def test_a_column_the_document_does_not_carry_is_refused_in_the_parsers_words(self):
        """The one place a wrong spec is caught, and it is caught when the spec
        is read rather than when it is run: a sales register asked for a
        deposit amount would otherwise match nothing and report a clean zero,
        which reads exactly like a question that was asked and found none."""
        payload = {**MEASURABLE, "measure": {**MEASURABLE["measure"], "measure": "deposit_amount"}}
        plan = await read_draft(_Agent(payload), case_ref="C-1", draft=_draft())

        assert plan.answer is Answer.NOT_EXPRESSIBLE
        assert plan.missing is Missing.SPEC_REFUSED
        assert "deposit_amount" in plan.reason
        assert plan.probe is None

    async def test_a_malformed_measurement_is_the_same_refusal(self):
        payload = {**MEASURABLE, "measure": {"shape": "AVERAGE"}}
        plan = await read_draft(_Agent(payload), case_ref="C-1", draft=_draft())

        assert plan.answer is Answer.NOT_EXPRESSIBLE
        assert plan.missing is Missing.SPEC_REFUSED

    async def test_a_document_with_no_columns_to_measure_says_that(self):
        """The VAT return is parsed into declared boxes, not into rows with
        columns. A measurement over it is not a measurement."""
        payload = {**MEASURABLE, "dataset": DatasetKind.VAT_RETURN.value}
        plan = await read_draft(
            _Agent(payload),
            case_ref="C-1",
            draft=_draft(documents=(DatasetKind.SALES_REGISTER, DatasetKind.VAT_RETURN)),
        )

        assert plan.answer is Answer.NOT_EXPRESSIBLE
        assert plan.missing is Missing.DOCUMENT_NOT_READABLE
        assert "VAT Return" in plan.reason

    async def test_a_document_with_no_described_lines_says_that(self):
        payload = {**SEMANTIC, "dataset": DatasetKind.VAT_RETURN.value}
        plan = await read_draft(
            _Agent(payload),
            case_ref="C-1",
            draft=_draft(documents=(DatasetKind.PURCHASE_REGISTER, DatasetKind.VAT_RETURN)),
        )

        assert plan.answer is Answer.NOT_EXPRESSIBLE
        assert plan.missing is Missing.DOCUMENT_NOT_READABLE
        assert "descriptions" in plan.reason

    async def test_a_check_over_documents_neither_machine_reads_is_answered_for_nothing(self):
        """Answered before a model is paid to think about it. The answer does
        not depend on what the check says, so asking would be spending a call
        to be told something the two tables already know."""
        agent = _Agent(MEASURABLE)
        plan = await read_draft(agent, case_ref="C-1", draft=_draft(documents=(DatasetKind.VAT_RETURN,)))

        assert plan.answer is Answer.NOT_EXPRESSIBLE
        assert plan.missing is Missing.DOCUMENT_NOT_READABLE
        assert agent.asked == []
        assert "held as evidence and read by a person" in plan.reason

    async def test_a_fact_nothing_holds_is_named_rather_than_approximated(self):
        """The answer a builder that always produced something would never
        give, and the one an auditor can act on: they can go and ask for it."""
        payload = {
            "understood": "Flag purchases from parties related to the taxpayer.",
            "method": "NEITHER",
            "missing": "whether a supplier is related to the taxpayer",
        }
        plan = await read_draft(_Agent(payload), case_ref="C-1", draft=_draft())

        assert plan.answer is Answer.NOT_EXPRESSIBLE
        assert plan.missing is Missing.FACT_NOT_HELD
        assert "related to the taxpayer" in plan.reason
        assert "asking the taxpayer for it" in plan.reason

    async def test_a_decline_that_names_nothing_still_declines_and_says_it_named_nothing(self):
        """Declining is a last resort, not a safe default. Overriding the
        reading here would be inventing a test; saying the decline named
        nothing is what lets an auditor argue with it."""
        payload = {"understood": "Something about related parties.", "method": "NEITHER"}
        plan = await read_draft(_Agent(payload), case_ref="C-1", draft=_draft())

        assert plan.answer is Answer.NOT_EXPRESSIBLE
        assert plan.missing is Missing.FACT_NOT_HELD
        assert "did not name what" in plan.reason

    async def test_the_reading_survives_a_check_that_could_not_be_run(self):
        """What the check was taken to ask is the thing an auditor rewrites
        from, so it is kept rather than dropped with the plan."""
        payload = {k: v for k, v in MEASURABLE.items() if k != "measure"}
        plan = await read_draft(_Agent(payload), case_ref="C-1", draft=_draft())

        assert plan.understood.startswith("Sum the sales")
        assert plan.what_would_settle_it == "The export documentation for each sale."


# ------------------------------------------------- and the state that is not one
class TestNotReadIsNotTheThirdAnswer:
    """A fact about the platform, never shown as a fact about the check."""

    async def test_no_model_configured_is_not_a_check_that_cannot_be_run(self):
        plan = await read_draft(_Agent({"stand_in": True}), case_ref="C-1", draft=_draft())

        assert plan.answer is Answer.NOT_READ
        assert plan.missing is None
        assert "No model is configured" in plan.reason
        assert "Nothing follows from that about the check itself" in plan.reason

    async def test_a_model_that_could_not_be_reached_is_the_same(self):
        plan = await read_draft(_Unreachable(), case_ref="C-1", draft=_draft())

        assert plan.answer is Answer.NOT_READ
        assert plan.missing is None
        assert "could not be reached" in plan.reason

    async def test_an_answer_that_is_not_an_answer_is_the_same(self):
        plan = await read_draft(_Agent("not json at all"), case_ref="C-1", draft=_draft())

        assert plan.answer is Answer.NOT_READ
        assert plan.missing is None

    async def test_a_method_that_is_neither_machine_nor_a_decline_is_not_read(self):
        """A reading that did not say which machine did not answer. It is not
        the check declining to be expressible, and calling it that would put a
        verdict on the auditor's rule that nothing established."""
        payload = {**MEASURABLE, "method": "SOMEHOW"}
        plan = await read_draft(_Agent(payload), case_ref="C-1", draft=_draft())

        assert plan.answer is Answer.NOT_READ
        assert plan.missing is None

    async def test_an_empty_draft_is_not_read_and_costs_no_call(self):
        agent = _Agent(MEASURABLE)
        plan = await read_draft(agent, case_ref="C-1", draft=_draft(what_should_be_checked="  "))

        assert plan.answer is Answer.NOT_READ
        assert agent.asked == []

    async def test_a_draft_naming_no_document_is_not_read_and_costs_no_call(self):
        agent = _Agent(MEASURABLE)
        plan = await read_draft(agent, case_ref="C-1", draft=_draft(documents=()))

        assert plan.answer is Answer.NOT_READ
        assert agent.asked == []

    async def test_nothing_is_runnable_unless_it_compiled(self):
        for payload in ({"stand_in": True}, {**MEASURABLE, "method": "SOMEHOW"}):
            plan = await read_draft(_Agent(payload), case_ref="C-1", draft=_draft())
            assert not plan.runnable


# ---------------------------------------------------------- nothing is invented
class TestTheDocumentsAreTheAuditors:
    """A reading may choose among them. It may not add to them."""

    async def test_a_document_the_check_does_not_name_is_refused(self):
        payload = {**MEASURABLE, "dataset": DatasetKind.BANK_STATEMENT.value}
        plan = await read_draft(_Agent(payload), case_ref="C-1", draft=_draft())

        assert plan.answer is Answer.NOT_READ
        assert "BANK_STATEMENT" in plan.reason

    async def test_a_comparison_against_a_document_the_check_does_not_name_is_refused(self):
        """The other side of a comparison is a second population, and it reads
        a second file. A check that named one document does not get to read two."""
        payload = {
            **MEASURABLE,
            "measure": {
                "shape": ProbeShape.COMPARE.value,
                "measure": "amount_excl_vat",
                "against": {
                    "dataset": DatasetKind.TRIAL_BALANCE.value,
                    "measure": "period_credit",
                },
            },
        }
        plan = await read_draft(_Agent(payload), case_ref="C-1", draft=_draft())

        assert plan.answer is Answer.NOT_READ
        assert "Trial Balance" in plan.reason

    async def test_a_comparison_the_check_does_name_both_sides_of_compiles(self):
        payload = {
            **MEASURABLE,
            "measure": {
                "shape": ProbeShape.COMPARE.value,
                "measure": "amount_excl_vat",
                "against": {
                    "dataset": DatasetKind.TRIAL_BALANCE.value,
                    "measure": "period_credit",
                },
            },
        }
        plan = await read_draft(
            _Agent(payload),
            case_ref="C-1",
            draft=_draft(documents=(DatasetKind.SALES_REGISTER, DatasetKind.TRIAL_BALANCE)),
        )

        assert plan.answer is Answer.DETERMINISTIC
        assert plan.probe is not None
        assert plan.probe.against is not None

    async def test_one_document_named_is_the_one_used_when_the_reading_names_none(self):
        """Using what the auditor wrote is not inventing anything."""
        payload = {k: v for k, v in MEASURABLE.items() if k != "dataset"}
        plan = await read_draft(_Agent(payload), case_ref="C-1", draft=_draft())

        assert plan.answer is Answer.DETERMINISTIC
        assert plan.dataset is DatasetKind.SALES_REGISTER

    async def test_two_documents_named_and_no_choice_made_is_not_read(self):
        """Taking the first would run the check over a file the auditor may not
        have meant, and the plan would read back as though they had chosen."""
        payload = {k: v for k, v in MEASURABLE.items() if k != "dataset"}
        plan = await read_draft(
            _Agent(payload),
            case_ref="C-1",
            draft=_draft(documents=(DatasetKind.SALES_REGISTER, DatasetKind.PURCHASE_REGISTER)),
        )

        assert plan.answer is Answer.NOT_READ
        assert plan.dataset is None
        assert "did not say which of them it would read" in plan.reason


class TestNoRegulationAndNoConfidence:
    """The two things a model is never allowed to put on a screen."""

    async def test_the_regulation_is_the_auditors_or_there_is_none(self):
        payload = {**MEASURABLE, "regulation": "Article 41(2) of the Implementing Regulations"}
        plan = await read_draft(_Agent(payload), case_ref="C-1", draft=_draft())

        assert plan.regulation == ""
        assert "Article 41" not in json.dumps(_fields(plan))

    async def test_a_regulation_the_auditor_cited_is_carried_in_their_words(self):
        plan = await read_draft(
            _Agent(MEASURABLE), case_ref="C-1", draft=_draft(regulation="Art 33, as we read it")
        )
        assert plan.regulation == "Art 33, as we read it"

    async def test_a_regulation_reaches_a_declined_check_too(self):
        payload = {"method": "NEITHER", "missing": "whether a supplier is related"}
        plan = await read_draft(
            _Agent(payload), case_ref="C-1", draft=_draft(regulation="Art 33, as we read it")
        )
        assert plan.regulation == "Art 33, as we read it"

    def test_the_plan_has_nowhere_to_put_a_confidence(self):
        """Not withheld by convention - there is no field. Evidence grade on
        this platform is derived from what ran, and a model's 'HIGH' is fake
        precision an auditor cannot argue with."""
        from app.ai.rule_builder import Plan

        named = " ".join(Plan.__dataclass_fields__)
        for word in ("confidence", "certainty", "score", "probability", "likelihood"):
            assert word not in named

    async def test_a_confidence_offered_anyway_reaches_nothing(self):
        payload = {**MEASURABLE, "confidence": "HIGH", "certainty": 0.92}
        plan = await read_draft(_Agent(payload), case_ref="C-1", draft=_draft())

        assert plan.answer is Answer.DETERMINISTIC
        assert "HIGH" not in json.dumps(_fields(plan))
        assert "0.92" not in json.dumps(_fields(plan))


def _fields(plan) -> dict[str, str]:
    """Every string the plan carries, for asserting what is *not* on it."""
    out = {name: str(getattr(plan, name)) for name in plan.__dataclass_fields__}
    if plan.probe is not None:
        out["spec"] = json.dumps(plan.probe.to_json())
    if plan.criteria is not None:
        out["criteria_obj"] = repr(plan.criteria)
    return out


class TestNoPythonIsGeneratedStoredOrExecuted:
    """The guarantee the whole feature rests on."""

    def test_the_builder_evaluates_nothing(self):
        from pathlib import Path

        source = Path("app/ai/rule_builder.py").read_text()
        for escape in ("eval(", "exec(", "compile(", "__import__", "subprocess"):
            assert escape not in source, escape

    def test_the_builder_does_not_run_what_it_compiled(self):
        """Parsing is validation; executing is the next step, and it happens
        against the auditor's own case after they have seen the read-back."""
        from pathlib import Path

        source = Path("app/ai/rule_builder.py").read_text()
        assert "probes import engine" not in source
        assert "probe_engine" not in source

    async def test_what_it_returns_is_data_and_not_something_callable(self):
        plan = await read_draft(_Agent(MEASURABLE), case_ref="C-1", draft=_draft())

        assert not callable(plan.probe)
        assert plan.probe is not None
        assert plan.probe.to_json()["shape"] == ProbeShape.SUM.value


# ------------------------------------------------------- what the reading is told
class TestWhatTheReadingIsAskedAndWhatItIsNot:
    async def test_it_is_told_what_each_named_document_can_actually_do(self):
        """Read off the two capability tables, and scoped to this check's own
        documents. A model told a document is unreadable does not propose a
        check over it, and nothing reports a question that was never put."""
        agent = _Agent(MEASURABLE)
        await read_draft(
            agent,
            case_ref="C-1",
            draft=_draft(documents=(DatasetKind.SALES_REGISTER, DatasetKind.VAT_RETURN)),
        )

        told = agent.asked[0]["documents"]
        assert "SALES_REGISTER - a measurement can read its columns" in told
        assert "VAT_RETURN - neither of the two" in told

    async def test_the_tab_the_auditor_filed_it_under_does_not_reach_the_reading(self):
        """A check filed under "Reconciliation" is not thereby a comparison.
        The family decides which tab it appears on and how its result reads;
        an auditor who files a judgement in the wrong tab should get the
        reading their words deserve, not the one their tab implies."""
        agent = _Agent(MEASURABLE)
        await read_draft(
            agent,
            case_ref="C-1",
            draft=_draft(family="RECONCILIATION", outcome="ASK_DOCUMENT"),
        )

        asked = json.dumps(agent.asked[0])
        assert "RECONCILIATION" not in asked
        assert "ASK_DOCUMENT" not in asked
        assert "{family}" not in prompts.AUTHORED_RULE.user_prompt
        assert "{outcome}" not in prompts.AUTHORED_RULE.user_prompt

    async def test_a_field_the_auditor_left_blank_is_said_to_be_blank(self):
        """Rather than arriving as an empty line, which reads as a field the
        prompt forgot to fill."""
        agent = _Agent(MEASURABLE)
        await read_draft(agent, case_ref="C-1", draft=_draft())

        assert agent.asked[0]["logic"] == "none given"
        assert agent.asked[0]["regulation"] == "none cited"

    def test_the_prompt_forbids_the_three_things_a_model_may_not_do(self):
        system = prompts.AUTHORED_RULE.system_prompt
        assert "You do not write code" in system
        assert "You do not compute" in system
        assert "You do not assign confidence" in system
        assert "You do not supply a regulation" in system

    def test_the_prompt_lists_the_columns_each_document_carries(self):
        """Generated from the parser, so a column the model is offered is a
        column that exists. The two drift otherwise, silently."""
        system = prompts.AUTHORED_RULE.system_prompt
        for dataset, fields in DATASET_FIELDS.items():
            assert dataset.value in system
            assert sorted(fields)[0].value in system

    def test_the_prompt_says_declining_is_a_last_resort(self):
        system = prompts.AUTHORED_RULE.system_prompt
        assert "NEITHER is a real answer" in system
        assert "is worse than one run" in system


# -------------------------------------------------- one vocabulary, two entrances
class TestTheMachineryIsSharedRatherThanCopied:
    def test_the_sweep_and_the_builder_choose_from_one_enum(self):
        """Two layers disagreeing about which half of the engine a rule is for
        is what a second copy of this would eventually produce."""
        from app.ai import sweep

        assert sweep.Method is Method

    def test_the_two_machines_read_the_same_documents_today(self):
        """They need not, and the builder answers each branch separately
        because nothing guarantees it stays true. Pinned so that the day they
        diverge is a failing test rather than a check that declines for a
        reason the screen words wrongly."""
        assert set(DATASET_FIELDS) == READS_AS_LINES

    def test_the_form_can_offer_documents_neither_machine_reads(self):
        """Which is why the third answer is reachable at all from the screen,
        and why it has to be worded for an auditor rather than for a log."""
        neither = [kind for kind in READ_AS_DATA if kind not in DATASET_FIELDS and kind not in READS_AS_LINES]
        assert DatasetKind.VAT_RETURN in neither
        assert len(neither) >= 3

    def test_every_document_the_form_offers_has_a_name_an_auditor_reads(self):
        """A reason that names `GENERAL_LEDGER` is a reason written for a log."""
        for kind in READ_AS_DATA:
            assert DocumentKind(kind.value) in DOCUMENT_KIND_LABELS

    def test_what_the_platform_can_do_with_a_document_is_said_in_words(self):
        draft = _draft(documents=tuple(READ_AS_DATA))
        told = documents_of(draft)

        assert told.count("\n") == len(READ_AS_DATA) - 1
        assert "neither of the two" in told
        assert "a reading can be applied to the descriptions on its lines" in told
