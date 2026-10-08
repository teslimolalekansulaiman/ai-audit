"""Every purchase population is declared once, with what it asserts.

The purchase register, the exempt listing, the reverse-charge listing and the
taxpayer's import listing are four shapes of evidence for one side of the return,
and the rules were written for the first. What each of the others asserts about
every line on it - no tax at all, tax the buyer accounts for, tax paid at the
border - is what decides which checks can be asked of it, so it is declared here
and asked, rather than inferred from a dataset's name in each rule that needs it.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.investigation.enums import REGISTER_DATASETS, DatasetKind
from app.rules.populations import (
    PURCHASE_POPULATIONS,
    SALES_SIDE,
    Treatment,
    held,
    population_of,
    split,
    treatment_of,
)

from .spec_fixtures import case, row

D = Decimal


class TestEveryRegisterIsOnOneSide:
    @pytest.mark.parametrize("dataset", REGISTER_DATASETS, ids=lambda d: d.value)
    def test_it_is_a_sales_dataset_or_a_declared_purchase_population(self, dataset):
        """The fifth listing cannot be half-wired: it lands here first."""
        assert (dataset in SALES_SIDE) != (population_of(dataset) is not None)

    def test_each_population_is_declared_once(self):
        datasets = [population.dataset for population in PURCHASE_POPULATIONS]
        assert len(datasets) == len(set(datasets))


class TestWhatEachAsserts:
    def test_only_the_register_carries_tax_its_suppliers_charged(self):
        charging = {p.dataset for p in PURCHASE_POPULATIONS if p.supplier_charges_tax}
        assert charging == {DatasetKind.PURCHASE_REGISTER}

    def test_only_the_reverse_charge_listing_is_tax_the_buyer_accounts_for(self):
        own = {p.dataset for p in PURCHASE_POPULATIONS if p.tax_is_self_accounted}
        assert own == {DatasetKind.REVERSE_CHARGE_PURCHASES}

    def test_each_listing_names_the_box_it_is_declared_in(self):
        assert population_of(DatasetKind.EXEMPT_PURCHASES).return_box == "exempt_purchases"
        assert population_of(DatasetKind.REVERSE_CHARGE_PURCHASES).return_box == "imports_reverse_charge"

    def test_the_boxes_are_boxes_the_return_has(self):
        from app.domain.vat_return import BOXES_BY_KEY

        for population in PURCHASE_POPULATIONS:
            assert population.return_box is None or population.return_box in BOXES_BY_KEY


REVERSE = "Imports subject to VAT accounted for through reverse charge mechanism (15%)"


class TestTheRegisterIsSplitByWhatEachLineStates:
    @pytest.mark.parametrize(
        ("stated", "expected"),
        [
            ("15% VAT inputs", Treatment.STANDARD),
            ("Standard rated domestic purchases (15%)", Treatment.STANDARD),
            ("Zero rated", Treatment.ZERO_RATED),
            ("Exempt", Treatment.EXEMPT),
            ("Out of scope", Treatment.OUT_OF_SCOPE),
            (REVERSE, Treatment.REVERSE_CHARGE),
            ("RCM", Treatment.REVERSE_CHARGE),
        ],
    )
    def test_a_stated_treatment_is_read(self, stated, expected):
        assert treatment_of(row(supply_category=stated)) is expected

    def test_the_box_nine_wording_is_reverse_charge_though_it_names_the_rate(self):
        """An accounting system writes the return's own words into its tax code,
        and box 9's words carry "15%" as well as "reverse charge"."""
        assert treatment_of(row(supply_category=REVERSE)) is Treatment.REVERSE_CHARGE

    def test_a_line_stating_nothing_is_in_no_treatment(self):
        assert treatment_of(row(supply_category=None)) is None
        assert treatment_of(row(supply_category="Code 7")) is None

    def test_the_figures_never_decide_it(self):
        """A nil VAT figure is a zero-rated, an exempt and a reverse-charged line
        alike; reading treatment off it would be choosing among them."""
        assert treatment_of(row(vat_charged=D("0.00"), supply_category=None)) is None

    def test_what_nothing_placed_is_counted_not_assumed(self):
        rows = [
            row(row_number=2, supply_category="Standard"),
            row(row_number=3, supply_category=REVERSE),
            row(row_number=4, supply_category=None),
        ]
        found = split(rows)
        assert [r.row_number for r in found.of(Treatment.STANDARD)] == [2]
        assert [r.row_number for r in found.of(Treatment.REVERSE_CHARGE)] == [3]
        assert [r.row_number for r in found.unplaced] == [4]


class TestTheCaseSaysWhichItHolds:
    def test_only_what_is_attached(self):
        ctx = case(purchases=[row()], reverse_charge=[row(supply_category=REVERSE)])
        assert [population.dataset for population, _ in held(ctx)] == [
            DatasetKind.PURCHASE_REGISTER,
            DatasetKind.REVERSE_CHARGE_PURCHASES,
        ]
