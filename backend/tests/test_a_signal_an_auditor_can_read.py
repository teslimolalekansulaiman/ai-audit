"""What the validation tab calls a finding, and how many it makes of one fault.

Three faults in one screen, and they were all the same shape of mistake: the
screen described the engine's own workings rather than the auditor's.

**The title was a row's sentence with the row taken out of it.** The headline
was built by generalising one finding - blanking the reference, the quoted
value and the figures - and taking the first clause, which produced "Line …
gives the supplier's VAT number as '…'". Legible only to somebody who already
knew the rule. Worse, the blanking only happened when there was more than one
row to generalise across, so a single-row issue kept its full sentence and two
findings of the same kind read nothing alike depending on how many rows they
happened to touch.

**One fault across two files was one signal.** The grouping key was the rule
and the fault, and nothing said which document the row came from, so a VAT
number wrong on the sales register and one wrong on the purchase register
consolidated together. One row on the screen, two populations under it, and a
request to the taxpayer naming rows from two documents at once.

**And every cause was on the screen twice.** Once in a group called "Needs your
decision" at the top, once as the check that raised it under its own document.
"""

from __future__ import annotations

import pathlib
import uuid
from decimal import Decimal

import pytest

import app.rules.spec_rules  # noqa: F401 - registers every implementation
from app.investigation.consolidation import consolidate
from app.investigation.enums import ExceptionStatus, Severity
from app.rules.engine import Failure, document_of
from app.rules.rulebook import fault_of, rulebook

pytestmark = pytest.mark.anyio

RAIL = pathlib.Path("../frontend/src/components/investigation/validationRail.ts")

#: One rule's real sentence, twice, about two different bad numbers.
VATIN = (
    "Line {ref} gives the supplier's VAT number as '{value}'. A Saudi VAT registration number "
    "is 15 digits beginning and ending with 3, so this is not one."
)


class _Exception:
    """A stored finding, with only what consolidation reads."""

    def __init__(self, rule_id: str, document: str, ref: str, description: str) -> None:
        self.id = uuid.uuid4()
        self.rule_id = rule_id
        self.document_kind = document
        self.evidence_ref = ref
        self.description = description
        self.domain = "Format/range"
        self.severity = Severity.HIGH
        self.phase = 1
        self.remediation = ""
        self.required_documents = ["SALES_REG", "PURCHASE_REG"]
        self.status = ExceptionStatus.OPEN
        self.amount_sar = Decimal("100.00")
        self.owner = ""
        self.unconfirmed_reason = ""
        self.ordinal = 0
        self.still_present = True


def _vatin(document: str, *refs: str) -> list[_Exception]:
    return [
        _Exception("DATA-010", document, ref, VATIN.format(ref=ref, value=f"bad-{n}"))
        for n, ref in enumerate(refs)
    ]


class TestTheTitleSaysWhatIsWrong:
    def test_it_names_the_fault_rather_than_quoting_a_row(self):
        issue = consolidate(_vatin("PURCHASE_REGISTER", "PI-1041", "PI-1042"))[0]

        assert issue.headline().startswith("VAT number in the wrong format")
        assert "…" not in issue.headline()
        assert "Line" not in issue.headline()

    def test_one_row_and_many_rows_read_the_same(self):
        """They did not. One row kept the rule's full sentence about that row;
        several got the generalised one. Same fault, two different screens."""
        one = consolidate(_vatin("PURCHASE_REGISTER", "PI-1041"))[0]
        many = consolidate(_vatin("PURCHASE_REGISTER", "PI-1041", "PI-1042"))[0]

        assert one.headline() == "VAT number in the wrong format (1 transaction, SAR 100.00)"
        assert many.headline() == "VAT number in the wrong format (2 transactions, SAR 200.00)"

    def test_the_scale_still_follows_it(self):
        issue = consolidate(_vatin("SALES_REGISTER", "SI-1", "SI-2", "SI-3"))[0]

        assert "(3 transactions, SAR 300.00)" in issue.headline()

    def test_the_row_s_own_sentence_is_still_carried(self):
        """As the example, which is a different job from the title: one names
        the fault and the other is a row an auditor can go and open."""
        issue = consolidate(_vatin("PURCHASE_REGISTER", "PI-1041", "PI-1042"))[0]

        assert "PI-1041" in issue.example

    def test_every_rule_in_the_book_names_its_fault(self):
        silent = [rule.id for rule in rulebook().rules if not fault_of(rule.id)]

        assert silent == [], silent

    def test_and_names_it_as_a_fault_rather_than_a_sentence(self):
        """A title is a noun phrase an auditor reads at a glance. A sentence
        with a row in it is what this replaced, and a full stop at the end is
        the first sign one has crept back."""
        for rule in rulebook().rules:
            named = fault_of(rule.id)
            assert named[0].isupper(), rule.id
            assert not named.endswith("."), rule.id
            assert "…" not in named, rule.id
            assert not named.startswith("Line"), rule.id
            assert len(named) <= 80, (rule.id, len(named))


class TestOneFaultPerDocumentIsOneSignal:
    def test_two_bad_numbers_in_one_file_are_one_signal(self):
        issues = consolidate(_vatin("PURCHASE_REGISTER", "PI-1041", "PI-1042"))

        assert len(issues) == 1
        assert issues[0].count == 2

    def test_the_same_fault_in_two_files_is_two(self):
        """Answered from different files, so they are two pieces of work - and
        one issue spanning both produces a request naming rows from two
        documents at once."""
        issues = consolidate(
            _vatin("PURCHASE_REGISTER", "PI-1041", "PI-1042") + _vatin("SALES_REGISTER", "SI-2001")
        )

        assert len(issues) == 2
        assert {issue.document_kind for issue in issues} == {"PURCHASE_REGISTER", "SALES_REGISTER"}
        assert {issue.count for issue in issues} == {2, 1}

    def test_each_names_only_its_own_file_s_rows(self):
        issues = {
            issue.document_kind: issue
            for issue in consolidate(
                _vatin("PURCHASE_REGISTER", "PI-1041") + _vatin("SALES_REGISTER", "SI-2001")
            )
        }

        assert list(issues["PURCHASE_REGISTER"].references) == ["PI-1041"]
        assert list(issues["SALES_REGISTER"].references) == ["SI-2001"]

    def test_a_comparison_carries_no_document_and_they_group_together(self):
        """A reconciliation between the return and a register is about neither
        on its own. Filing it under one would file it under a document it half
        concerns."""
        rows = [
            _Exception("REC-OUT-001", "", "box 1", "Declared output VAT differs."),
            _Exception("REC-OUT-001", "", "box 2", "Declared output VAT differs."),
        ]

        issues = consolidate(rows)

        assert len(issues) == 1
        assert issues[0].document_kind == ""

    def test_different_rules_about_one_topic_stay_apart(self):
        """Three rules read VAT numbers: the format is wrong, the buyer's is
        missing, input tax was claimed on an invalid one. Each has a different
        cause and a different fix, so merging them would give one signal and
        the wrong next action for two of the three."""
        rows = [
            *_vatin("SALES_REGISTER", "SI-1"),
            _Exception("DATA-021", "SALES_REGISTER", "SI-2", "Line SI-2 names no customer number."),
        ]

        assert len({issue.key for issue in consolidate(rows)}) == 2


class TestWhichDocumentAFindingIsAbout:
    def _rule(self, rule_id: str):
        return rulebook().by_id()[rule_id]

    def test_a_rule_reading_one_document_needs_to_say_nothing(self):
        """It already named the document, so every finding it raises is about
        that one and the engine fills it in."""
        found = document_of(self._rule("DATA-004"), Failure(description="x", evidence_ref="y"))

        assert found == "TRIAL_BALANCE"

    def test_a_rule_reading_several_says_which_it_was_reading(self):
        failure = Failure(description="x", evidence_ref="y", document="PURCHASE_REGISTER")

        assert document_of(self._rule("DATA-010"), failure) == "PURCHASE_REGISTER"

    def test_and_a_comparison_names_none(self):
        """Empty is the answer rather than a gap. Picking one of the two
        documents a reconciliation reads would be a claim nobody made."""
        found = document_of(self._rule("REC-OUT-001"), Failure(description="x", evidence_ref="y"))

        assert found == ""


class TestEverySignalSitsUnderItsDocument:
    """The rail, read off the source. There is no frontend test runner here."""

    def _rail(self) -> str:
        return RAIL.read_text(encoding="utf-8")

    def test_the_needs_your_decision_group_is_gone(self):
        """Every cause needs a decision - that is what a cause is - so a group
        saying so separated them from nothing, and put each one on the screen a
        second time beside the check that raised it."""
        source = self._rail()

        assert "Needs your decision" not in source
        assert "key: 'decisions'" not in source

    def test_a_cause_files_under_its_own_document(self):
        source = self._rail()

        assert "under.get(section.documentKind)" in source

    def test_a_section_with_no_document_takes_none_of_them(self):
        """Some sections test the file as a whole and carry no document kind.
        Matching on the empty string would pour every cross-document
        comparison into whichever of those came first."""
        source = self._rail()

        assert "section.documentKind ? (under.get(section.documentKind) ?? []) : []" in source

    def test_the_comparisons_get_their_own_heading(self):
        source = self._rail()

        assert "Cross document signals" in source
        assert "key: 'cross-document'" in source

    def test_nothing_is_dropped(self):
        """An issue that found no section to sit under lands with the
        comparisons rather than vanishing. A cause quietly off the screen is a
        decision nobody takes."""
        source = self._rail()

        assert "const loose = issues.filter((issue) => !seated.has(" in source

    def test_the_request_is_about_the_fault_and_not_the_headline(self):
        """The headline ends in "(4 transactions, SAR 1,234.00)" and the draft
        states the count in its own sentence a clause later."""
        panel = pathlib.Path("../frontend/src/components/investigation/ValidationFindings.tsx").read_text(
            encoding="utf-8"
        )

        assert "subject={issue.fault || issue.headline}" in panel


class TestTheDropAnythingZoneIsOff:
    """The panel at the top of Received documents, and why it is hidden.

    It read any workbook, identified every sheet on its own and refused to
    guess - a sound way in for a pack that arrives as one file of twelve tabs.
    Nobody was using it. Each document slot below takes its own files, which is
    how the pack is actually assembled, so a second way in that nobody took was
    a panel the eye had to skip before reaching the one they wanted.

    Hidden rather than deleted, and tested rather than trusted: a switch that
    nothing holds is a switch that comes back on with the next edit to the file
    it lives in.
    """

    def _tab(self) -> str:
        return pathlib.Path("../frontend/src/components/investigation/DataDocumentsTab.tsx").read_text(
            encoding="utf-8"
        )

    def test_it_is_off(self):
        assert "const SHOW_THE_DROP_ZONE = false" in self._tab()

    def test_and_the_page_asks_before_drawing_it(self):
        """Off at the declaration and still rendered unconditionally is the
        way a flag like this quietly does nothing."""
        source = self._tab()

        assert "{SHOW_THE_DROP_ZONE ? (" in source

    def test_the_component_is_still_there_to_turn_back_on(self):
        """The reason it is off is about how this office works rather than
        about the code, so the code stays."""
        source = self._tab()

        assert "function DropZone(" in source
        assert "Drop Excel workbooks here" in source

    def test_every_slot_still_takes_its_own_files(self):
        """The thing that makes hiding it safe. Were this the only way in,
        turning it off would leave an auditor with no way to attach a document
        at all."""
        source = self._tab()

        assert "onUpload={(files) => upload(slot.documentKind, files, slot.documentKind)}" in source
