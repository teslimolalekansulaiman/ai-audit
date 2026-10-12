"""What a model's sentence points at is shown by name, not by its filing key.

Case 8's observations read "flagged by rule:PR-DSC-001@r1 are the extraneous
residual behind recon:PURCHASE@r1", and a request drafted for the taxpayer asked
for an invoice "at amount_excl_vat 1,347,826.09". The references are how the
guards hold a claim to what was measured, and they stay in what is stored; on
the screen, and in what the auditor sends, each is the name of what it points
at.
"""

import app.rules  # noqa: F401 - registers the checks the names come from
from app.investigation.enums import ReconciliationKind
from app.investigation.hypothesis_service import _out, report_out
from app.investigation.recon_labels import BRIDGE_LABELS
from app.investigation.ref_names import readable, said

PROBES = {"input-vat-concentration": "Input VAT concentration by supplier"}


class TestReferences:
    def test_a_check_is_named(self):
        got = readable("flagged by rule:PR-DSC-001@r1 are the residual")
        assert got == "flagged by “Every purchase line describes what was bought or sold” are the residual"

    def test_a_comparison_is_named_as_the_reconciliation_screen_names_it(self):
        got = readable("(recon:BOOKS_INPUT_VAT@r1)")
        assert got == f"(“{BRIDGE_LABELS[ReconciliationKind.BOOKS_INPUT_VAT]}”)"

    def test_a_side_of_the_screen_is_named_too(self):
        assert "recon:" not in readable("recon:PURCHASES@r2")

    def test_a_measurement_is_named_from_the_case(self):
        got = readable("largest_group_value in probe:input-vat-concentration@r1", PROBES)
        assert got == "largest group value in “Input VAT concentration by supplier”"

    def test_a_reference_nothing_answers_is_left_as_written(self):
        """Never rewritten into a guess."""
        assert readable("rule:XX-NOPE-999@r1 and probe:unknown@r1", PROBES) == (
            "rule:XX-NOPE-999@r1 and probe:unknown@r1"
        )

    def test_a_reference_in_capitals_is_read_like_any_other(self):
        assert "RULE:" not in readable("RULE:PR-DSC-001@r1")


class TestBareCodes:
    def test_a_checks_code_written_bare_is_named(self):
        got = readable("RC-PUR-001 and RC-PUR-002 report SAR 1,026,086.22")
        assert "RC-PUR-001" not in got and "RC-PUR-002" not in got
        assert got.endswith("report SAR 1,026,086.22")

    def test_with_its_round_too(self):
        assert "PR-ONE-001" not in readable("the PR-ONE-001@r1 exception")

    def test_a_token_of_the_same_shape_that_is_not_a_check_is_untouched(self):
        """An invoice number looks like a code. Only the registry says which is which."""
        assert readable("Invoice INV-2025-001 and VAT-IR") == "Invoice INV-2025-001 and VAT-IR"


class TestIdentifiers:
    def test_a_field_is_said_in_words(self):
        assert said("amount_excl_vat") == "amount excluding VAT"
        assert said("vat_charged") == "VAT charged"
        assert said("counterparty_tax_id") == "counterparty tax ID"

    def test_case_8s_request_reads_as_a_request(self):
        got = readable(
            "bought on 2026-06-29 at amount_excl_vat 1,347,826.09, which vat_charged of 202,173.91"
        )
        assert (
            got
            == "bought on 2026-06-29 at amount excluding VAT 1,347,826.09, which VAT charged of 202,173.91"
        )

    def test_an_account_loses_the_briefs_brackets(self):
        assert readable("the general ledger for [10201020001]") == "the general ledger for 10201020001"

    def test_what_the_taxpayer_wrote_is_not_respelled(self):
        """A quoted heading and a file's name are the taxpayer's spelling."""
        assert readable('the column "amount_excl_vat" is empty') == 'the column "amount_excl_vat" is empty'
        assert readable("sent as purchase_register.xlsx") == "sent as purchase_register.xlsx"

    def test_ordinary_prose_is_untouched(self):
        text = "Two of the three purchase lines carry no description at all."
        assert readable(text) == text


class TestOnTheScreen:
    """The panel and the investigator's report are served through it."""

    def test_the_question_statement_is_served_named_and_stored_as_written(self):
        import uuid
        from datetime import UTC, datetime

        from app.investigation.enums import HypothesisState, SignalOrigin
        from app.investigation.models import Hypothesis

        record = Hypothesis(
            id=uuid.uuid4(),
            case_id=uuid.uuid4(),
            origin=SignalOrigin.DETERMINISTIC_EXCEPTION,
            signal_key="rule:PR-DSC-001",
            statement="The lines flagged by rule:PR-DSC-001@r1 are what recon:PURCHASE@r1 leaves.",
            prediction="",
            state=HypothesisState.TESTING,
            state_reason="",
            history=[],
            signal_statement="",
            opened_round=1,
            signal_refs=[],
            signal_detail={},
            would_settle_it=[],
            grade_reason="",
            priority_reason="",
            created_by="System",
            settled_by="",
            created_at=datetime.now(UTC),
        )
        served = _out(record, [])
        assert "rule:" not in served.statement and "recon:" not in served.statement
        assert record.statement.startswith("The lines flagged by rule:PR-DSC-001@r1")

    def test_the_investigators_requests_are_served_in_words(self):
        """What the auditor adds from here is what the taxpayer reads."""
        import uuid

        from app.ai.case_investigator import AGENT
        from app.investigation.enums import AgentRunStatus
        from app.investigation.models import AgentRun

        run = AgentRun(
            case_id=uuid.uuid4(),
            round_id=uuid.uuid4(),
            round_number=1,
            status=AgentRunStatus.COMPLETED,
            report={
                "kind": AGENT,
                "summary": "Rests on rule:PR-DSC-001@r1.",
                "requests": [
                    {
                        "ask": "Provide the invoice at amount_excl_vat 1,347,826.09.",
                        "why": "Settles whether the vat_charged is blocked.",
                    }
                ],
            },
        )

        report = report_out(run)
        assert report.requests[0].ask == "Provide the invoice at amount excluding VAT 1,347,826.09."
        assert report.requests[0].why == "Settles whether the VAT charged is blocked."
        assert "rule:" not in report.summary
        assert run.report["requests"][0]["ask"].endswith("amount_excl_vat 1,347,826.09.")
