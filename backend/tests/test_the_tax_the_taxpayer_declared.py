"""A figure the return files as VAT may be called tax.

`check_basis` exists to stop the one error an auditor cannot catch by reading:
a consideration quoted as tax, which overstates the taxpayer's exposure several
fold. It matched a figure by value against whatever the snapshot said that value
measured - and a rule carrying `amount_affected` under no basis at all is common,
because nothing downstream of a rule knows which pocket the figure came from.

So an answer that read the VAT return and described the VAT column as tax was
refused, on the grounds that the case does not record that figure as tax. The
taxpayer had filed it as exactly that.

The fix is that a producer may state what its figures measure, and a basis
stated by one producer joins the snapshot's rather than replacing it - the same
way the snapshot already treats a figure stated twice. The guard's asymmetry
then decides: the risk is a consideration described as tax, never a tax figure
described too cautiously, so one producer calling it tax is enough.

What must not change is the refusal. These tests hold both directions, because a
guard that stopped saying no would be worse than the bug.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

from app.ai.context import (
    Basis,
    CaseContext,
    CaseFacts,
    DocumentFacts,
    EvidenceRef,
    Observation,
    RefKind,
    Unit,
)
from app.ai.guards import check_basis, declared_bases
from app.domain.vat_return import BOXES_BY_KEY, BoxSection

#: Box 7 as `_vat_return_boxes` builds it: a consideration and the VAT on it.
PURCHASES_BOX = {
    "source": "as declared by the taxpayer",
    "boxes": [
        {
            "code": "7",
            "key": "standard_rated_purchases",
            "label": "Standard rated domestic purchases",
            "amount": "56594.40",
            "vat": "8489.16",
            "measures": {"amount": "BASE", "vat": "TAX"},
        }
    ],
}


def _context() -> CaseContext:
    """A case holding 8,489.16 under no basis - which is what refused it."""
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
                ref=EvidenceRef(RefKind.RECON, "INPUT", 1),
                label="Input tax",
                statement="Input tax of 8489.16 against the register.",
                value=Decimal("8489.16"),
                unit=Unit.MONEY,
                basis=Basis.UNSTATED,
                anomalous=True,
            ),
        ),
        documents=DocumentFacts(),
    )


def test_the_vat_column_may_be_called_tax() -> None:
    body = "Input tax of 8,489.16 was declared as tax on standard rated purchases."
    report = check_basis(body, _context(), extra=[PURCHASES_BOX])
    assert report.clean, (
        "A figure the taxpayer filed in the return's VAT column was refused for "
        f"being described as tax: {report.summary()}"
    )


def test_without_the_return_the_snapshot_still_decides() -> None:
    """The guard is unchanged where nothing states a basis."""
    body = "Input tax of 8,489.16 was declared as tax on standard rated purchases."
    assert not check_basis(body, _context()).clean


def test_a_consideration_is_still_refused_when_called_tax() -> None:
    """The failure this guard exists for. If this passes, the guard is gone."""
    report = check_basis("The VAT at risk is 56,594.40.", _context(), extra=[PURCHASES_BOX])
    assert not report.clean, (
        "The return's own value column was accepted as tax. This is the several-fold "
        "overstatement of a taxpayer's exposure the guard was built to prevent."
    )


def test_a_result_stating_nothing_contributes_nothing() -> None:
    """Silence is not a basis. An unlabelled result must not admit anything."""
    unlabelled = {"boxes": [{"key": "standard_rated_purchases", "vat": "8489.16"}]}
    assert not check_basis("Input tax of 8,489.16 is tax.", _context(), extra=[unlabelled]).clean


def test_an_unrecognised_basis_is_ignored_rather_than_trusted() -> None:
    made_up = {"vat": "8489.16", "measures": {"vat": "PROBABLY_TAX"}}
    assert not check_basis("Input tax of 8,489.16 is tax.", _context(), extra=[made_up]).clean


def test_every_section_of_the_return_states_what_its_amount_is() -> None:
    """A section added to the form without a basis would default silently.

    The safe default (UNSTATED) and the convenient one (BASE) are not the same,
    so the mapping is exhaustive and this fails when the form grows.
    """
    from app.ai.tools import _AMOUNT_BASIS

    assert set(_AMOUNT_BASIS) == set(BoxSection)


def test_a_computation_box_amount_is_itself_tax() -> None:
    """Boxes 13 to 16 have no VAT column because the amount *is* the VAT."""
    from app.ai.tools import _AMOUNT_BASIS

    assert _AMOUNT_BASIS[BoxSection.COMPUTATION] is Basis.TAX
    assert BOXES_BY_KEY["net_vat_due"].section is BoxSection.COMPUTATION


def test_the_basis_is_read_from_the_schema_and_not_from_a_column_name() -> None:
    """`Basis` forbids inferring from the field's name, so a box the platform
    does not know contributes UNSTATED rather than the likelier guess."""
    unknown = {
        "boxes": [{"key": "a_box_nobody_defined", "amount": "1234.56", "measures": {"amount": "UNSTATED"}}]
    }
    found = dict(declared_bases([unknown]))
    assert found["1,234.56"] is Basis.UNSTATED
