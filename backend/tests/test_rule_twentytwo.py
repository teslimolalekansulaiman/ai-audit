"""Rule 22: bank deposits against the sales the return declares, with the tax.

    Calculate all bank deposits, excluding inter-account transfers, owners'
    deposits and financing, and compare them with VAT-return sales including
    VAT. If bank deposits exceed VAT-return sales including VAT, ask the
    taxpayer for clarification.

The comparison the platform had put the bank against the *sales register*, and
carried Article 14 while doing it - written with this rule in mind and pointed
at the wrong side. Both now run, from one reading of the credit side, because
money that reached neither the books nor the declaration is a different finding
from money that reached the books and not the declaration.

What earns its keep here is not the subtraction. It is what happens to the
lines nobody could place. Counted as receipts they inflate the deposits and
manufacture an excess; taken out they shrink the deposits and manufacture a
clean pass; and a residual of nil beside half a million unplaced reads as a
match and is not one. So the residual is a band, and the comparison concludes
only where both ends say the same thing.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.ai.criteria import Label
from app.investigation.enums import (
    DatasetKind,
    ReconciliationKind,
    ReconciliationSide,
    ReconciliationStatus,
)
from app.investigation.questions import (
    EXCLUSION_LABELS,
    FINANCING,
    OTHER_NON_SUPPLY,
    OWNER_FUNDING,
)
from app.investigation.receipts import RECEIPT_QUESTION_KEY as QUESTION
from app.investigation.receipts import Reading, fingerprint
from app.investigation.shapes import Stored, shapes_for
from app.rules.recon_catalogue import CATALOGUE
from app.rules.recon_runner import run
from app.rules.triangle import SourceKey
from tests.spec_fixtures import bank, bank_line, case, vat_return

SPECS = tuple(
    spec
    for spec in CATALOGUE
    if spec.kind in (ReconciliationKind.BANK_RECEIPTS_VS_RETURN, ReconciliationKind.BANK_RECEIPTS_VS_SALES)
)


def deposit(description: str, amount: str):
    return bank_line(description=description, deposit_amount=Decimal(amount), withdrawal_amount=None)


def withdrawal(description: str, amount: str):
    return bank_line(description=description, deposit_amount=None, withdrawal_amount=Decimal(amount))


def read_as(
    wording: str,
    label: Label,
    *,
    reason: str = "because",
    account: str = "",
    under: str = "",
):
    return Reading(
        wording=wording,
        key=fingerprint(wording),
        label=label,
        reason=reason,
        account_reference=account,
        disqualifier=under,
        confirmed=True,
    )


def results(*, lines, sales: str | None = "100000.00", readings=(), accounts=()):
    """The two receipts comparisons on a case holding a statement and a return."""
    amounts = {} if sales is None else {"total_sales": Decimal(sales)}
    found = run(
        case(
            returned=vat_return(amounts=amounts, vats={"standard_rated_sales": Decimal("0.00")}),
            statement=bank(lines),
            readings={QUESTION: {read.key: read for read in readings}},
            accounts=accounts,
        ),
        specs=SPECS,
    )
    return {item.kind: item for item in found}


RETURN = ReconciliationKind.BANK_RECEIPTS_VS_RETURN


class TestItIsWaitingOnTheReadingRatherThanOnAFeature:
    def test_nothing_read_means_it_cannot_be_compared(self):
        found = results(lines=[deposit("customer payment", "50000.00")])
        assert found[RETURN].status is ReconciliationStatus.NOT_COMPARABLE
        assert found[RETURN].blocked is not None

    def test_what_is_in_the_way_is_something_the_auditor_settles(self):
        """Not a document to request. Asking the taxpayer for a file because
        nobody has read their statement wastes the round."""
        found = results(lines=[deposit("customer payment", "50000.00")])
        assert not found[RETURN].blocked.can_be_requested
        assert "read" in found[RETURN].blocked.says.lower()

    def test_one_agreed_reading_is_enough_to_start(self):
        """Partial coverage is not a reason to report nothing: what has not
        been read lands on the unplaced side and widens the band, which is more
        useful than silence and more honest than a figure that assumed."""
        found = results(
            lines=[deposit("customer payment", "50000.00")],
            readings=[read_as("customer payment", Label.ENGAGES)],
        )
        assert found[RETURN].bridge is not None


class TestTheExclusionsAreNamedAndCounted:
    def test_each_group_carries_its_amount_and_how_many_lines(self):
        found = results(
            lines=[
                deposit("customer payment", "60000.00"),
                deposit("shareholder funding", "30000.00"),
                deposit("shareholder funding", "10000.00"),
            ],
            readings=[
                read_as("customer payment", Label.ENGAGES),
                read_as("shareholder funding", Label.NOT_ENGAGED, under=OWNER_FUNDING),
            ],
        )
        items = found[RETURN].bridge.items
        assert [item.amount for item in items] == [Decimal("-40000.00")]
        assert "2 line(s)" in items[0].label
        assert EXCLUSION_LABELS[OWNER_FUNDING] in items[0].label

    def test_the_groups_are_the_exclusions_the_rule_names(self):
        """Not the wording a reading happened to use.

        This used to group on the reason, so two readings describing one thing
        two ways produced two exclusions - and nothing said which of them rule
        22 actually authorises. The rule names three; a deposit that is simply
        not a supply is none of them, and the comparison keeps the two apart.
        """
        found = results(
            lines=[
                deposit("insurance settlement", "20000.00"),
                deposit("supplier refund", "5000.00"),
                deposit("facility drawdown", "70000.00"),
            ],
            readings=[
                read_as(
                    "insurance settlement",
                    Label.NOT_ENGAGED,
                    reason="insurance proceeds",
                    under=OTHER_NON_SUPPLY,
                ),
                read_as(
                    "supplier refund",
                    Label.NOT_ENGAGED,
                    reason="a refund from a supplier",
                    under=OTHER_NON_SUPPLY,
                ),
                read_as("facility drawdown", Label.NOT_ENGAGED, under=FINANCING),
            ],
        )
        items = found[RETURN].bridge.items
        by_label = {item.label.split(" (")[0]: item for item in items}

        # Two readings of one kind, one heading, and the amounts added.
        assert by_label[EXCLUSION_LABELS[OTHER_NON_SUPPLY]].amount == Decimal("-25000.00")
        assert "2 line(s)" in by_label[EXCLUSION_LABELS[OTHER_NON_SUPPLY]].label
        assert by_label[EXCLUSION_LABELS[FINANCING]].amount == Decimal("-70000.00")

    def test_what_the_rule_does_not_authorise_says_so(self):
        """The three the rule states are arithmetic. Anything else came out
        because a reader decided it should, and the source says which."""
        found = results(
            lines=[
                deposit("facility drawdown", "70000.00"),
                deposit("insurance settlement", "20000.00"),
            ],
            readings=[
                read_as("facility drawdown", Label.NOT_ENGAGED, under=FINANCING),
                read_as("insurance settlement", Label.NOT_ENGAGED, under=OTHER_NON_SUPPLY),
            ],
        )
        sources = {item.label.split(" (")[0]: item.source for item in found[RETURN].bridge.items}
        assert "beyond the exclusions" not in sources[EXCLUSION_LABELS[FINANCING]]
        assert "beyond the exclusions" in sources[EXCLUSION_LABELS[OTHER_NON_SUPPLY]]

    def test_a_reading_filed_under_nothing_still_comes_out_and_shows_it(self):
        """A wording read before the question named its exclusions, or one no
        heading fits. Still not a supply, so still out - and visibly unfiled
        rather than folded into the nearest heading."""
        found = results(
            lines=[deposit("miscellaneous credit", "9000.00")],
            readings=[read_as("miscellaneous credit", Label.NOT_ENGAGED)],
        )
        items = found[RETURN].bridge.items
        assert [item.amount for item in items] == [Decimal("-9000.00")]
        assert items[0].label.split(" (")[0] not in EXCLUSION_LABELS.values()
        assert "beyond the exclusions" in items[0].source

    def test_the_exclusions_are_shown_even_where_the_result_is_clean(self):
        """A comparison that closed because most of the credit side came out is
        a statement about the reading, not about the taxpayer."""
        found = results(
            sales="100000.00",
            lines=[
                deposit("customer payment", "100000.00"),
                deposit("loan drawdown", "400000.00"),
            ],
            readings=[
                read_as("customer payment", Label.ENGAGES),
                read_as("loan drawdown", Label.NOT_ENGAGED, reason="financing"),
            ],
        )
        assert found[RETURN].status is ReconciliationStatus.EXPLAINED
        assert found[RETURN].bridge.unexplained == Decimal("0.00")
        assert found[RETURN].bridge.items

    def test_withdrawals_are_not_deposits(self):
        found = results(
            lines=[deposit("customer payment", "50000.00"), withdrawal("supplier", "90000.00")],
            readings=[read_as("customer payment", Label.ENGAGES)],
        )
        assert found[RETURN].bridge.reconstructed == Decimal("50000.00")


class TestAnAccountNobodyEstablishedIsNotAnExclusion:
    """The whole payoff of knowing which accounts are the taxpayer's.

    A credit described as a transfer from account 800008 leaves the comparison
    only if 800008 is theirs. Taking it out on the strength of the description
    alone would let anyone drop a deposit from the test by naming an account.
    """

    LINES = [deposit("transfer from 800008", "40000.00")]
    READ = [read_as("transfer from 800008", Label.NOT_ENGAGED, reason="internal", account="800008")]

    def test_an_account_the_taxpayer_holds_excludes_the_line(self):
        found = results(lines=self.LINES, readings=self.READ, accounts=("800008",))
        assert found[RETURN].bridge.uncertain is None
        assert "accounts the taxpayer holds" in found[RETURN].bridge.items[0].label

    def test_an_account_nobody_holds_leaves_it_unplaced(self):
        found = results(lines=self.LINES, readings=self.READ, accounts=())
        assert found[RETURN].bridge.items == []
        assert found[RETURN].bridge.uncertain == Decimal("40000.00")

    def test_the_spelling_of_the_account_does_not_decide_it(self):
        found = results(lines=self.LINES, readings=self.READ, accounts=("800 008",))
        assert found[RETURN].bridge.uncertain is None

    def test_an_exclusion_naming_no_account_is_taken_on_the_reading(self):
        """Owner funding and financing name nothing to check, and the reading is
        all there is. Refusing them would refuse the rule."""
        found = results(
            lines=[deposit("shareholder injection", "40000.00")],
            readings=[read_as("shareholder injection", Label.NOT_ENGAGED, reason="owner funding")],
        )
        assert found[RETURN].bridge.uncertain is None
        assert found[RETURN].bridge.items


class TestTheResidualIsABand:
    def test_an_unread_wording_is_unplaced(self):
        found = results(
            lines=[deposit("customer payment", "50000.00"), deposit("TRF", "30000.00")],
            readings=[read_as("customer payment", Label.ENGAGES)],
        )
        assert found[RETURN].bridge.uncertain == Decimal("30000.00")

    def test_an_unclear_reading_is_unplaced(self):
        found = results(
            lines=[deposit("customer payment", "50000.00"), deposit("TRF", "30000.00")],
            readings=[
                read_as("customer payment", Label.ENGAGES),
                read_as("TRF", Label.UNCLEAR, reason="says only 'TRF'"),
            ],
        )
        assert found[RETURN].bridge.uncertain == Decimal("30000.00")

    def test_the_band_has_two_ends(self):
        found = results(
            sales="100000.00",
            lines=[deposit("customer payment", "90000.00"), deposit("TRF", "30000.00")],
            readings=[read_as("customer payment", Label.ENGAGES)],
        )
        # Declared 100,000 against 120,000 banked, of which 30,000 is unplaced.
        assert found[RETURN].bridge.band == (Decimal("-20000.00"), Decimal("10000.00"))

    def test_a_band_straddling_zero_does_not_conclude(self):
        found = results(
            sales="100000.00",
            lines=[deposit("customer payment", "90000.00"), deposit("TRF", "30000.00")],
            readings=[read_as("customer payment", Label.ENGAGES)],
        )
        assert found[RETURN].status is ReconciliationStatus.NOT_COMPARABLE
        assert found[RETURN].bridge is not None, "the exclusion chain is still shown"

    def test_a_band_wholly_on_one_side_concludes(self):
        found = results(
            sales="100000.00",
            lines=[deposit("customer payment", "400000.00"), deposit("TRF", "30000.00")],
            readings=[read_as("customer payment", Label.ENGAGES)],
        )
        assert found[RETURN].status is ReconciliationStatus.UNEXPLAINED

    def test_nothing_unplaced_gives_a_figure_rather_than_a_band(self):
        found = results(
            sales="100000.00",
            lines=[deposit("customer payment", "400000.00")],
            readings=[read_as("customer payment", Label.ENGAGES)],
        )
        assert found[RETURN].bridge.band is None
        assert found[RETURN].bridge.unexplained == Decimal("-300000.00")

    def test_a_nil_residual_beside_a_large_unplaced_sum_is_not_a_match(self):
        """The case this exists for. Without the band it reads as agreement."""
        found = results(
            sales="100000.00",
            lines=[deposit("customer payment", "100000.00"), deposit("TRF", "500000.00")],
            readings=[read_as("customer payment", Label.ENGAGES)],
        )
        assert found[RETURN].status is not ReconciliationStatus.MATCHED
        assert found[RETURN].status is ReconciliationStatus.NOT_COMPARABLE


class TestTheTwoComparisonsAreNotOne:
    def test_both_run_from_the_same_reading(self):
        found = results(
            lines=[deposit("customer payment", "50000.00")],
            readings=[read_as("customer payment", Label.ENGAGES)],
        )
        assert set(found) == {
            ReconciliationKind.BANK_RECEIPTS_VS_RETURN,
            ReconciliationKind.BANK_RECEIPTS_VS_SALES,
        }

    def test_the_return_side_is_sales_with_the_tax_on_them(self):
        found = run(
            case(
                returned=vat_return(
                    amounts={"total_sales": Decimal("100000.00")},
                    vats={"standard_rated_sales": Decimal("15000.00")},
                ),
                statement=bank([deposit("customer payment", "50000.00")]),
                readings={
                    QUESTION: {fingerprint("customer payment"): read_as("customer payment", Label.ENGAGES)}
                },
            ),
            specs=SPECS,
        )
        bridge = next(item for item in found if item.kind is RETURN).bridge
        assert bridge.declared == Decimal("115000.00")


@pytest.fixture(scope="module")
def spec():
    return next(s for s in CATALOGUE if s.kind is RETURN)


class TestWhatItSaysAboutItself:
    def test_only_one_direction_concludes(self, spec):
        assert "Only one direction concludes" in spec.means
        assert "Receipts below declared sales is ordinary" in spec.means

    def test_it_says_what_a_straddling_band_means(self, spec):
        assert "settle them before writing to anybody" in spec.means

    def test_it_carries_the_article_as_a_tag(self, spec):
        assert spec.legal == ("Art. 14",)

    def test_nothing_in_it_assumes_a_taxpayer_or_a_sector(self, spec):
        prose = " ".join((spec.why, spec.means, spec.next_step, *spec.explains)).lower()
        for word in ("school", "hospital", "retail", "restaurant", "acme"):
            assert word not in prose


class TestCashBecomesThreeCornered:
    """The shapes module said cash drew no triangle, and was right at the time.

    The bank spoke to the register and nothing closed the third edge, so
    drawing one would have been inventing a comparison the engine does not
    make. The receipts against the return is that edge.

    It is the strongest loop on the platform for a reason that has nothing to
    do with arithmetic: the other two sources are both the taxpayer's, and the
    bank is the one document on the case they did not write.
    """

    HELD = {
        DatasetKind.VAT_RETURN,
        DatasetKind.SALES_REGISTER,
        DatasetKind.BANK_STATEMENT,
    }

    @staticmethod
    def agreed(kind, unexplained="0.00"):
        return Stored(kind, ReconciliationStatus.MATCHED, Decimal(unexplained))

    @property
    def all_agreed(self):
        return {
            kind: self.agreed(kind)
            for kind in (
                ReconciliationKind.SALES,
                ReconciliationKind.BANK_RECEIPTS_VS_SALES,
                ReconciliationKind.BANK_RECEIPTS_VS_RETURN,
            )
        }

    def shape(self, stored):
        found = shapes_for(ReconciliationSide.CASH, self.HELD, stored)
        assert len(found) == 1
        return found[0]

    def test_it_draws_at_all(self):
        assert [leg.drawn for leg in self.shape(self.all_agreed).legs] == [True, True, True]

    def test_every_edge_names_a_comparison_the_catalogue_declares(self):
        declared = {spec.kind for spec in CATALOGUE}
        assert all(leg.kind in declared for leg in self.shape(self.all_agreed).legs)

    def test_the_bank_is_a_point_on_it(self):
        sources = {source.key for source in self.shape(self.all_agreed).sources}
        assert SourceKey.BANK in sources

    def test_two_agreeing_and_one_not_names_the_odd_source_out(self):
        """The register agrees with the return and the bank agrees with
        neither: the books and the declaration tell one story and the money
        tells another, which is the case worth the whole triangle."""
        shape = self.shape(
            {
                ReconciliationKind.SALES: self.agreed(ReconciliationKind.SALES),
                ReconciliationKind.BANK_RECEIPTS_VS_SALES: Stored(
                    ReconciliationKind.BANK_RECEIPTS_VS_SALES,
                    ReconciliationStatus.UNEXPLAINED,
                    Decimal("-90000.00"),
                ),
                ReconciliationKind.BANK_RECEIPTS_VS_RETURN: Stored(
                    ReconciliationKind.BANK_RECEIPTS_VS_RETURN,
                    ReconciliationStatus.UNEXPLAINED,
                    Decimal("-90000.00"),
                ),
            }
        )
        disagreeing = [leg for leg in shape.legs if leg.agrees is False]
        assert len(disagreeing) == 2
        assert all(SourceKey.BANK in (leg.left, leg.right) for leg in disagreeing)

    def test_a_case_with_no_statement_draws_no_cash_picture(self):
        """Three dashed edges say only that a document is missing, which the
        list of what one more upload would open already says in counts."""
        assert shapes_for(ReconciliationSide.CASH, {DatasetKind.VAT_RETURN}, {}) == []
