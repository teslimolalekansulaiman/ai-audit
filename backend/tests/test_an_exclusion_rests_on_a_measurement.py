"""The one answer the challenger gives that closes a question, and what it rested on.

`hypothesis.py` refuses SUPPORTED and REFUTED unless it is handed a test that
actually executed, because a model asked to conclude will conclude. One layer
up, the challenge had no such gate on the answer that matters most.

A challenge reports an alternative and whether the evidence excludes it. Saying
it does has two effects and both favour the finding: the grade stops being
CONTESTED, and `_unexcluded` drops the alternative so the auditor is never shown
it. Both were decided by a sentence from the side that raised the alternative,
and the auditor could not tell an objection genuinely tested from one written in
order to be dismissed - which is the exact concern `AssessmentOut` already
records about merging the two into one paragraph.

The challenge may now ask for one measurement of its own, over a document
already on the case, and the exclusion is honoured only where that measurement
ran. The guard is the one `app.ai.quoting` applies to a quotation, read across
to a claim about evidence, and it catches the same half:

    caught       an exclusion with nothing behind it. No measurement ran, so
                 the claim is dropped and the alternative stands.
    not caught   a measurement read the wrong way. It ran, the figure is real,
                 and what the challenger made of it is still its reading.

Dropping it leaves the alternative standing, which is the conservative
direction: the finding stays contested and the auditor sees what was raised
against it.
"""

import pathlib
import uuid

from app.ai.context import CaseContext, CaseFacts, DocumentFacts
from app.ai.investigator import Challenge, Hypothesis, grade
from app.ai.tools import ToolCall, ToolContext
from app.investigation.coordinator import _unexcluded
from app.investigation.enums import EvidenceGrade


def challenge(*, excluded: bool, tested: bool = False) -> Challenge:
    return Challenge(
        alternative_explanation="The supplier bills quarterly, so three months land in one.",
        excluded_by_evidence=excluded,
        tested=tested,
    )


class TestAnExclusionNeedsAMeasurement:
    def test_claimed_and_never_measured_does_not_count(self):
        assert not challenge(excluded=True, tested=False).excluded

    def test_claimed_and_measured_does(self):
        assert challenge(excluded=True, tested=True).excluded

    def test_a_measurement_that_ran_and_did_not_exclude_is_not_an_exclusion(self):
        """The challenger asked, the engine answered, and the answer was no."""
        assert not challenge(excluded=False, tested=True).excluded


class TestWhatTheAuditorIsShown:
    """`_unexcluded` reads the settled challenge, where the claim has already
    been withheld if nothing ran."""

    def test_an_unexcluded_alternative_reaches_the_summary(self):
        assert _unexcluded({"excluded_by_evidence": False, "alternative_explanation": "Quarterly billing."})

    def test_one_a_measurement_excluded_does_not(self):
        assert (
            _unexcluded({"excluded_by_evidence": True, "alternative_explanation": "Quarterly billing."}) == ""
        )

    def test_a_challenge_raising_nothing_says_nothing(self):
        assert _unexcluded({"excluded_by_evidence": False, "alternative_explanation": ""}) == ""


class TestTheGradeReadsTheSameThing:
    """An unexcluded alternative outranks a passed test, because a result
    consistent with two explanations has not distinguished between them."""

    def hypothesis(self) -> Hypothesis:
        return Hypothesis(
            explanation="Three months of purchases fell in one.",
            anomaly_refs=("PR-001",),
            prediction="The register shows a quarterly pattern",
            probe={"dataset": "PURCHASE_REGISTER"},
            result=ToolCall(tool="run_probe", arguments={}, ok=True, result={"measured": "3"}),
        )

    def context(self) -> CaseContext:
        """A case holding only the taxpayer's own registers, so the grade turns
        on the challenge rather than on corroboration from elsewhere."""
        return CaseContext(
            case=CaseFacts(
                case_id=uuid.uuid4(),
                case_number="VAT-2026-00001",
                taxpayer_name="Example Trading Co",
                tax_identification_number="3001234567",
                period_from=None,
                period_to=None,
                status="UNDER_AUDIT",
                creation_reason="Risk selection",
            ),
            documents=DocumentFacts(held=()),
        )

    def test_an_exclusion_nothing_measured_leaves_the_finding_contested(self):
        got, why = grade(self.hypothesis(), challenge(excluded=True, tested=False), self.context())

        assert got is EvidenceGrade.CONTESTED
        assert "quarterly" in why.lower()

    def test_and_a_measured_one_does_not(self):
        got, _ = grade(self.hypothesis(), challenge(excluded=True, tested=True), self.context())

        assert got is not EvidenceGrade.CONTESTED


class TestWhoAskedForTheMeasurement:
    """A probe run to break a hypothesis and one run to test it are the same
    machinery answering opposite questions, and the file has to tell them
    apart - otherwise nothing shows the alternative was ever put to a test."""

    def test_the_context_says_investigator_unless_told_otherwise(self):
        assert ToolContext(session=None, case_id=None).asking == "investigator"

    def test_and_carries_whoever_is_asking(self):
        from dataclasses import replace

        ctx = replace(ToolContext(session=None, case_id=None), asking="challenger")

        assert ctx.asking == "challenger"


class TestTheAuditorCanSeeWhatWasRuledOut:
    """The other half: the challenge was stored, served, and never rendered.

    `AssessmentOut` keeps each specialist's answer apart from the others,
    precisely so a reader can tell an alternative genuinely considered from one
    written in order to be dismissed. The panel then showed which specialists
    ran and what the coordinator did with each - so an auditor read the word
    "Challenger" and a model name, and never the objection itself.
    """

    PANEL = pathlib.Path("../frontend/src/components/investigation/QuestionsPanel.tsx")

    def test_the_alternative_is_rendered_rather_than_only_fetched(self):
        assert "alternative_explanation" in self.PANEL.read_text()

    def test_an_exclusion_a_measurement_made_reads_differently_from_one_it_did_not(self):
        """Three states and three sentences. Collapsing them puts "nothing was
        raised" and "something was raised and nothing rules it out" on the same
        line, which is the one distinction this panel exists to make."""
        text = self.PANEL.read_text()

        assert "raised no alternative explanation" in text
        assert "Ruled out by a measurement it asked for" in text
        assert "reported as contested" in text

    def test_the_withheld_exclusion_reaches_the_screen_in_its_own_words(self):
        """What the coordinator wrote when it dropped an unmeasured exclusion,
        rather than a sentence composed again here and free to drift from it."""
        assert "exclusion_withheld" in self.PANEL.read_text()

    def test_it_reads_whether_the_measurement_actually_ran(self):
        """`ok` on the recorded call, not the model's claim beside it."""
        text = self.PANEL.read_text()

        assert "test_to_exclude" in text
        assert "test.ok === true" in text
