"""Confirming the accounts a comparison reads is what opens that comparison.

Rule 17 is the case this was found on. It says to put the revenue accounts, the
advances received and the other income against the sales declared on the return,
and the arithmetic for it was built and correct. An auditor could settle all five
accounts it reads, run the investigation, and get nothing - because the gate
asked whether the *whole chart* was classified, and the salaries account was not.

That is working rule 2's other half. A check that could have tested something and
declined is as misleading as one that passed without looking; it just fails in
the direction that looks careful. The comparison could be drawn. What it could
not do was claim the drawn figure was the whole of its side.

So the gate drops to a population - anything confirmed as something this
comparison reads - and the accounts nobody has placed travel as value nobody has
placed, which is the treatment a bank narrative nobody could read already gets.
Three outcomes follow, and each is the honest one for its case:

* nothing confirmed that this comparison reads, so nothing to compare: declines,
  and names what to settle.
* confirmed accounts, and an unplaced remainder too small to change the answer:
  concludes, with the coverage stated.
* confirmed accounts, and an unplaced remainder large enough that the answer
  depends on it: the figures are shown and the conclusion is withheld, which
  sends the auditor to the unclassified accounts rather than the taxpayer to a
  difference that may not exist.

What is never reported is a difference against the taxpayer built on a chart
nobody finished classifying. That would be rule 2b's fault - a limitation of the
file arriving as a finding about the taxpayer.
"""

from decimal import Decimal

from app.domain.accounts import AccountRole
from app.investigation import classification
from app.investigation.enums import ReconciliationKind, ReconciliationStatus
from app.rules.recon_catalogue import CATALOGUE, ROLES_CONFIRMED
from app.rules.recon_runner import run

from .spec_fixtures import account, case, ledger, vat_return

D = Decimal

#: Rule 17's own three populations, confirmed. 900 earned, 50 of other income,
#: 100 taken before the supply - and a return declaring all of it.
RULE_17 = [
    account("4000", "Sales revenue", credit=D("900.00"), role=AccountRole.REVENUE_TRADING),
    account("4200", "Other income", credit=D("50.00"), role=AccountRole.REVENUE_OTHER),
    account("2300", "Customer advances", credit=D("100.00"), role=AccountRole.ADVANCES_RECEIVED),
]


def _rule_17(rows):
    results = run(
        case(returned=vat_return(amounts={"standard_rated_sales": D("1050.00")}), books=ledger(rows))
    )
    return next(r for r in results if r.kind is ReconciliationKind.BOOKS_REVENUE_VS_RETURN)


class TestSettlingWhatItReadsIsEnough:
    def test_the_comparison_runs_on_the_accounts_it_was_given(self):
        """The whole point. Rule 17's five accounts settled and a hundred others
        not is the ordinary state of a real chart part way through, and it used
        to buy nothing at all."""
        found = _rule_17([*RULE_17, account("5000", "Petty cash", debit=D("1.00"), role=None)])
        assert found.bridge is not None, "the figures are computed"
        assert found.bridge.declared == D("1050.00")
        assert found.bridge.reconstructed == D("1050.00")
        assert found.status is ReconciliationStatus.MATCHED

    def test_and_says_how_much_of_the_chart_it_could_not_see(self):
        """Stated, because a figure drawn from part of a chart and one drawn from
        all of it are different statements. An incompleteness on the screen is a
        limitation; the same one left off is the false pass."""
        found = _rule_17([*RULE_17, account("5000", "Petty cash", debit=D("1.00"), role=None)])
        assert "1 of 4 account(s) on this chart are not classified" in found.bridge.declared_source

    def test_a_chart_with_nothing_left_says_nothing_about_coverage(self):
        """The ordinary finished case reads exactly as it did before: no caveat,
        because there is nothing to caveat. A screen that announces full coverage
        on every comparison teaches the reader to skip the sentence that will one
        day say otherwise."""
        found = _rule_17(RULE_17)
        assert found.status is ReconciliationStatus.MATCHED
        assert "not classified" not in found.bridge.declared_source


class TestWhatIsUnplacedWidensRatherThanBlocks:
    def test_an_unplaced_account_big_enough_to_change_the_answer_withholds_it(self):
        """Not a difference, and not silence. An account nobody has placed could
        be on either side of this comparison, so putting it on either is wrong in
        a different direction - and a residual of nil beside three hundred
        thousand nobody has looked at reads as a clean match and is not one."""
        found = _rule_17([*RULE_17, account("5000", "Salaries", debit=D("300000.00"), role=None)])
        assert found.status is ReconciliationStatus.NOT_COMPARABLE
        assert found.bridge is not None, "the figures are shown anyway"
        assert found.bridge.declared == D("1050.00")
        assert "nobody has placed" in found.blocked.says

    def test_it_is_never_reported_as_a_difference_against_the_taxpayer(self):
        """Rule 2b. The unclassified salaries account is a fact about the file,
        and a Critical drawn from it would be a finding about the taxpayer."""
        found = _rule_17([*RULE_17, account("5000", "Salaries", debit=D("300000.00"), role=None)])
        assert found.status is not ReconciliationStatus.UNEXPLAINED

    def test_the_width_is_the_value_nobody_placed(self):
        """As a magnitude, not netted. Two unplaced accounts cancelling to nil
        would otherwise report a chart as fully placed when neither had been
        looked at."""
        found = _rule_17(
            [
                *RULE_17,
                account("5000", "Salaries", debit=D("300000.00"), role=None),
                account("4800", "Something", credit=D("300000.00"), role=None),
            ]
        )
        assert found.bridge.uncertain == D("600000.00")


class TestTheFloorIsStillAPopulation:
    def test_a_chart_confirming_none_of_what_it_reads_declines(self):
        """Below the floor there is no comparison to weaken. A revenue
        comparison on a chart with no revenue account confirmed is not a wide
        answer, it is an empty one."""
        found = _rule_17([account("5000", "Salaries", debit=D("300000.00"), role=None)])
        assert found.status is ReconciliationStatus.NOT_COMPARABLE
        assert "nothing to put against the other side" in found.blocked.says

    def test_and_the_decline_names_what_to_settle_rather_than_the_whole_chart(self):
        """It used to say "settle what each account is for" over a chart whose
        revenue accounts were already settled, which sent an auditor back to work
        they had finished."""
        found = _rule_17([account("5000", "Salaries", debit=D("300000.00"), role=None)])
        assert "this comparison reads" in found.blocked.says

    def test_every_gated_comparison_has_a_population_to_wait_on(self):
        """A comparison whose gate names no role would decline on every case,
        including a fully classified chart - and the sentence it declined with
        would be about accounts the auditor had settled."""
        for spec in CATALOGUE:
            if ROLES_CONFIRMED in spec.needs:
                assert classification.roles_for(spec.kind), spec.kind.value
