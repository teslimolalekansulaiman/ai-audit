"""A figure a tool returned is not an invention, however deeply it sits.

This guard exists to catch a model quoting a number nobody measured. It was
doing the opposite. Every tool that returns more than one of anything returns a
list of rows - `boxes`, `exceptions`, `rows`, `readings` - and the caller built
its allowlist from the top-level values of the result, so each of those lists
arrived as one opaque string. A membership test against it can never match a
figure inside.

The effect was the worst way round. An answer that looked nothing up and needed
no figure passed. An answer that read the VAT return and quoted what the
taxpayer had declared was refused, and the auditor was told the case does not
hold a figure the taxpayer themselves had filed. The reply even said "Looked up
3 things" while rejecting everything the looking returned.

So the walk belongs beside the check rather than at each call site, and these
tests use the shapes the real tools return.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

from app.ai.context import (
    CaseContext,
    CaseFacts,
    DocumentFacts,
    EvidenceRef,
    Observation,
    RefKind,
    Unit,
)
from app.ai.guards import check_numbers, scalars


def _context() -> CaseContext:
    """A case holding one money figure, and none of the ones the tools return."""
    return CaseContext(
        case=CaseFacts(
            case_id=uuid.uuid4(),
            case_number="VAT-2026-00042",
            taxpayer_name="Example Trading Co",
            tax_identification_number="3001234567",
            period_from=None,
            period_to=None,
            status="UNDER_AUDIT",
            creation_reason="Risk selection",
        ),
        observations=(
            Observation(
                ref=EvidenceRef(RefKind.RECON, "SALES", 2),
                label="Sales reconciliation",
                statement="Declared 1500000.00 against 1543210.00 reconstructed.",
                value=Decimal("43210.00"),
                unit=Unit.MONEY,
                anomalous=True,
            ),
        ),
        documents=DocumentFacts(),
    )


#: As `_vat_return_boxes` builds it (`app/ai/tools.py`).
RETURN_BOXES = {
    "source": "as declared by the taxpayer",
    "boxes": [
        {
            "code": "1a",
            "key": "standard_sales",
            "label": "Standard rated sales",
            "amount": "351350.58",
            "vat": "52702.59",
        },
        {"code": "7", "key": "input_tax", "label": "Input tax", "amount": "56594.40", "vat": "8489.16"},
    ],
}

#: As `_rule_exceptions` builds it.
RULE_EXCEPTIONS = {
    "rule_code": "R14",
    "records_affected": 3,
    "exceptions": [{"reference": "INV-4471", "amount": "12900.00"}],
}


def test_a_declared_return_figure_is_not_an_invention() -> None:
    report = check_numbers(
        "Standard rated sales were declared at 351,350.58.",
        _context(),
        extra=[RETURN_BOXES],
    )
    assert report.clean, (
        "A figure the taxpayer declared on their own return, read back by the "
        f"platform's own tool, was rejected: {report.summary()}"
    )


def test_a_figure_from_an_exception_row_is_not_an_invention() -> None:
    report = check_numbers("One exception carries 12,900.00.", _context(), extra=[RULE_EXCEPTIONS])
    assert report.clean, report.summary()


def test_several_results_are_admitted_together() -> None:
    report = check_numbers(
        "Sales of 351,350.58 against an exception of 12,900.00.",
        _context(),
        extra=[RETURN_BOXES, RULE_EXCEPTIONS],
    )
    assert report.clean, report.summary()


def test_a_figure_no_tool_returned_is_still_refused() -> None:
    """The guard has to keep working, or this is a weakening and not a fix."""
    report = check_numbers("Standard rated sales were 999,111.22.", _context(), extra=[RETURN_BOXES])
    assert not report.clean, (
        "A figure that is in neither the case nor any tool result was admitted. "
        "Walking the results has widened the allowlist past what was returned."
    )


def test_the_walk_reaches_every_leaf() -> None:
    found = set(str(value) for value in scalars([RETURN_BOXES]))
    assert {"351350.58", "52702.59", "8489.16", "56594.40"} <= found
