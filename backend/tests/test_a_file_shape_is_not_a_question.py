"""The shape of a file is not a question for the investigator.

A project company's workbook opened three questions about its own export: the
trial balance was not the shape the engine reads, the bank statement was not
either, and the trial balance's rows carried no account codes. All three were
true and none of them was about the taxpayer - nothing the taxpayer could say
would explain a column their accounting system does not export - so the
investigator spent its first three questions on the file and the auditor read
them above the questions that were about tax.

Rule 2b: a limitation of the file is not a finding about the taxpayer. The rule
says so about itself - it is declared on the rule, not kept as a list of codes
that the next structure check is written without being added to - and the
signal layer reads the declaration. The observation still reaches the model as
context about what the checks could see; it just does not become a question.
"""

from __future__ import annotations

from decimal import Decimal

from app.ai.context import EvidenceRef, Observation, RefKind, Unit
from app.investigation.enums import Severity
from app.investigation.signals import collect, from_observations
from app.rules import all_rules
from app.rules.registry import Subject


def _rule(code: str) -> Observation:
    return Observation(
        ref=EvidenceRef(RefKind.RULE, code, 1),
        label=code,
        statement=f"{code} fired.",
        value=Decimal("3"),
        unit=Unit.COUNT,
        anomalous=True,
        severity=Severity.HIGH,
    )


def _about_the_file() -> list[str]:
    return [r.spec.code for r in all_rules() if r.spec.about is Subject.FILE]


class TestTheDeclaration:
    def test_the_checks_on_a_files_shape_say_they_are_about_the_file(self):
        """Every structure check, of every document, and the account identity check."""
        declared = set(_about_the_file())
        structure = {r.spec.code for r in all_rules() if r.spec.code.split("-")[1:2] == ["STR"]}

        assert structure, "the premise: every document has a structure check"
        assert structure <= declared, f"not declared about the file: {sorted(structure - declared)}"
        assert "TB-ACC-001" in declared

    def test_a_check_on_what_the_taxpayer_did_is_not(self):
        """The default, and nearly every rule: a finding about the taxpayer."""
        declared = set(_about_the_file())
        for code in ("PR-BLK-001", "BNK-BAL-001", "TB-BAL-001", "REC-INP-001"):
            assert code not in declared


class TestNoQuestionIsOpened:
    def test_a_structure_finding_opens_no_signal(self):
        for code in _about_the_file():
            assert from_observations([_rule(code)]) == [], code

    def test_a_finding_about_the_taxpayer_still_does(self):
        found = from_observations([_rule("TB-BAL-001")])
        assert [signal.flag_code for signal in found] == ["TB-BAL-001"]

    def test_beside_each_other_only_the_taxpayer_finding_is_asked(self):
        observations = [_rule("TB-STR-001"), _rule("BNK-STR-001"), _rule("TB-ACC-001"), _rule("TB-BAL-001")]
        assert [signal.flag_code for signal in collect(observations=observations)] == ["TB-BAL-001"]
