"""A comparison that was never drawn is not one that reconciles.

The report's reconciliation section was built from a row that carried the two
figures, the residual and one boolean. For a comparison nobody could draw -
no bank statement on the case, a box the return left blank - the residual was
None, None was read as nothing, nothing was within tolerance, and the report
printed "reconciles" over it. Working rule 2, one layer up: a check that did
not look never reports a pass, and the report is where the pass is read last.

So the row carries the engine's own status and the reason it did not conclude,
``reconciles`` is true only on a conclusion, and the text prints the reason
where there is no verdict. Outcomes finalized before the status was stored
carry none, and the text prints their stored verdict as it was.
"""

from decimal import Decimal
from types import SimpleNamespace

from app.investigation import outcome
from app.investigation import schemas as S
from app.investigation.enums import ReconciliationKind, ReconciliationStatus
from app.investigation.report import _reconciliation_text


def _row(**kw) -> dict:
    base = {
        "kind": "BANK_RECEIPTS_VS_SALES",
        "label": "Bank receipts against the sales register",
        "declared": None,
        "reconstructed": None,
        "unexplained": None,
        "reconciles": False,
    }
    return {**base, **kw}


class TestTheReportText:
    def test_a_comparison_never_drawn_is_not_printed_as_reconciling(self):
        text = _reconciliation_text(
            [_row(status="NOT_RUN", blocked_by="No bank statement has been attached to the case.")]
        )
        assert "reconciles" not in text
        assert "not compared - No bank statement has been attached to the case." in text

    def test_one_that_could_not_be_compared_says_why(self):
        text = _reconciliation_text(
            [_row(status="NOT_COMPARABLE", blocked_by="The goods and the services are not separated.")]
        )
        assert "not compared - The goods and the services" in text

    def test_a_match_reconciles(self):
        text = _reconciliation_text(
            [
                _row(
                    status="MATCHED",
                    declared="100.00",
                    reconstructed="100.00",
                    unexplained="0.00",
                    reconciles=True,
                )
            ]
        )
        assert "declared SAR 100.00, per records SAR 100.00 - reconciles" in text

    def test_an_open_difference_prints_the_figure(self):
        text = _reconciliation_text(
            [_row(status="UNEXPLAINED", declared="100.00", reconstructed="60.00", unexplained="40.00")]
        )
        assert "unexplained SAR 40.00" in text

    def test_an_older_snapshot_without_a_status_prints_its_stored_verdict(self):
        """What was finalized is what is reported. The old rows carry no
        status, and the text does not invent one."""
        text = _reconciliation_text(
            [_row(declared="100.00", reconstructed="100.00", unexplained="0.00", reconciles=True)]
        )
        assert "reconciles" in text


class TestTheRow:
    def test_it_defaults_so_older_snapshots_still_load(self):
        row = S.ReconciliationSummaryRow(
            kind=ReconciliationKind.SALES,
            label="x",
            declared=None,
            reconstructed=None,
            unexplained=None,
            reconciles=True,
        )
        assert row.status is ReconciliationStatus.NOT_RUN
        assert row.blocked_by == ""

    async def test_reconciles_is_the_engines_verdict_and_nothing_else(self, monkeypatch):
        """A residual of None is not a residual of nothing."""

        def entry(kind, status, unexplained, blocked_by=""):
            return S.ReconciliationOut(
                kind=kind,
                label=kind.value,
                declared=None,
                reconstructed=None,
                unexplained=unexplained,
                declared_source="",
                reconstructed_source="",
                items=[],
                status=status,
                blocked_by=blocked_by,
            )

        entries = [
            entry(
                ReconciliationKind.BANK_RECEIPTS_VS_SALES,
                ReconciliationStatus.NOT_RUN,
                None,
                "No bank statement.",
            ),
            entry(ReconciliationKind.SALES, ReconciliationStatus.MATCHED, Decimal("0.00")),
            entry(ReconciliationKind.OUTPUT_VAT, ReconciliationStatus.EXPLAINED, Decimal("0.00")),
            entry(ReconciliationKind.PURCHASE, ReconciliationStatus.UNEXPLAINED, Decimal("40.00")),
        ]

        async def view(session, case_id, round_number):
            # Only the rows are read; the rest of the view is the screen's.
            return SimpleNamespace(reconciliations=entries)

        monkeypatch.setattr(outcome.service, "reconciliation_view", view)
        rows = {row.kind: row for row in await outcome._reconciliation_summary(None, None, 1)}

        assert rows[ReconciliationKind.BANK_RECEIPTS_VS_SALES].reconciles is False
        assert rows[ReconciliationKind.BANK_RECEIPTS_VS_SALES].blocked_by == "No bank statement."
        assert rows[ReconciliationKind.SALES].reconciles is True
        assert rows[ReconciliationKind.OUTPUT_VAT].reconciles is True
        assert rows[ReconciliationKind.PURCHASE].reconciles is False
        assert rows[ReconciliationKind.PURCHASE].status is ReconciliationStatus.UNEXPLAINED
