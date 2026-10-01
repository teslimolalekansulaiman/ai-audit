"""Rule 22's exclusions, and the one of them that has to be corroborated.

"احتساب كافة الايداعات البنكية مع استبعاد التحويلات البينية و اايداعات الملاك
و التمويل ومقارنتها مع قيمة المبيعات متضمنة الضريبة بالاقرار" - calculate all
bank deposits, excluding inter-account transfers, owners' deposits and
financing, and compare them with the sales the return declares including VAT.

The model reads the credit side, files each wording under one of those three,
an auditor agrees the groupings, and the comparison applies them. That chain
worked. What did not was the first exclusion's evidence.

التحويلات البينية is the only one of the three that is a claim about whose
account the money came from, and the only one a taxpayer can assert about their
own money. :mod:`app.investigation.ownership` settles it on two facts - the
account the line names against the accounts the taxpayer holds, the party it
names against the names they trade under - and calls naming neither the honest
third state, in which the deposit stays in the comparison while the auditor
asks. The Readings tab has run that test since it was written.

The comparison ran its own. It read ``account_reference`` and never
``counterparty_name``, and a blank reference failed its test for *having* a
reference rather than for having no evidence - so:

* a claim naming account 9988, which nobody established, stayed in. Correct.
* the same claim naming "ABC Trading Co.", which nobody established, came out.
* the same claim naming nothing whatsoever came out, in full, and the
  comparison reported a nil residual over it.

Three hundred and sixty-eight million riyals against declared sales of two and
a half million, excluded on the word "transfer", with the screen beside it
saying the line stayed in. The guard was defeated by naming less, which is the
wrong direction for a guard to fail in: the less a claim carried, the more
readily it was taken.

So the comparison stops deciding and asks, and there is one ownership test on
the platform rather than two that disagree. Everything below is the same two
facts read twice - once through the stores the screen holds, once through the
references a rule holds - and the pair that must never diverge again.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.ai.criteria import Label
from app.domain.identity import normalise as normalise_name
from app.investigation import ownership
from app.investigation.bank_accounts import normalise as normalise_account
from app.investigation.enums import OwnershipVerdict, ReconciliationKind, ReconciliationStatus
from app.investigation.questions import (
    EXCLUSION_LABELS,
    FINANCING,
    INTERNAL_TRANSFER,
    OTHER_NON_SUPPLY,
    OWNER_FUNDING,
    RECEIPT_QUESTION_KEY,
)
from app.investigation.receipts import Reading, fingerprint

from .spec_fixtures import bank, bank_line, case, vat_return

D = Decimal

#: The figures the defect was found on, rounded to the shape of the real file.
CUSTOMER = "Payment INV-2210 Al Faisaliah Trading"
CLAIMED = "تحويل بيني"
SALES, OUTPUT_VAT = D("2200000.00"), D("330000.00")
TRANSFER = D("368543500.00")

#: An account and a name this taxpayer is established to hold and to trade
#: under. Established means somebody said so and it was recorded - never that a
#: description resembled one.
OWN_ACCOUNT = "9988"
OWN_NAME = "XYZ Trading Company"


def reading(label, *, under="", account="", party=""):
    return Reading(
        wording=CLAIMED,
        key=fingerprint(CLAIMED),
        label=label,
        reason="read by the classifier",
        account_reference=account,
        disqualifier=under,
        counterparty_name=party,
        confirmed=True,
    )


#: A customer receipt nobody disputes, so every case below has a comparable
#: population and the comparison is never declining for want of one.
RECEIVED = Reading(
    wording=CUSTOMER,
    key=fingerprint(CUSTOMER),
    label=Label.ENGAGES,
    reason="names an invoice",
    confirmed=True,
)


def statement(*amounts):
    """Two credits: the customer receipt, then the line under test."""
    return bank(
        [
            bank_line(
                row_number=2,
                transaction_date=date(2025, 1, 5),
                description=CUSTOMER,
                deposit_amount=SALES + OUTPUT_VAT,
                running_balance=None,
            ),
            *[
                bank_line(
                    row_number=3 + n,
                    transaction_date=date(2025, 1, 6 + n),
                    description=CLAIMED,
                    deposit_amount=amount,
                    running_balance=None,
                )
                for n, amount in enumerate(amounts)
            ],
        ]
    )


def rule_22(read, *, accounts=(), names=(), amounts=(TRANSFER,)):
    ctx = case(
        returned=vat_return(
            amounts={"standard_rated_sales": SALES}, vats={"standard_rated_sales": OUTPUT_VAT}
        ),
        statement=statement(*amounts),
        accounts=accounts,
        names=names,
        readings={RECEIPT_QUESTION_KEY: {fingerprint(CUSTOMER): RECEIVED, fingerprint(CLAIMED): read}},
    )
    from app.rules.recon_runner import run

    return next(r for r in run(ctx) if r.kind is ReconciliationKind.BANK_RECEIPTS_VS_RETURN)


def came_out(found) -> dict[str, Decimal]:
    """What the comparison took out, by the heading it took it out under."""
    return {item.label.split(" (")[0]: -item.amount for item in (found.bridge.items if found.bridge else ())}


# ------------------------------------------- the three the rule names, applied
class TestTheGroupingsReachTheComparison:
    """What an auditor confirms on Readings is what comes out of the figure."""

    def test_each_exclusion_comes_out_under_the_rules_own_word_for_it(self):
        """Not under the reason a reader wrote. An auditor checking the bridge
        against rule 22 has to be able to find the rule's three in it."""
        found = rule_22(
            reading(Label.EXCLUDED, under=INTERNAL_TRANSFER, account=OWN_ACCOUNT),
            accounts=(OWN_ACCOUNT,),
        )
        assert came_out(found) == {EXCLUSION_LABELS[INTERNAL_TRANSFER]: TRANSFER}

    @pytest.mark.parametrize("under", [OWNER_FUNDING, FINANCING])
    def test_the_other_two_come_out_on_the_reading_alone(self, under):
        """Neither is about the taxpayer's own accounts. An owner's deposit and
        a financing drawdown arrive from somebody who is not the taxpayer, so
        an account that is not theirs is what the exclusion predicts - and
        demanding ownership evidence of these would hold every one of them."""
        found = rule_22(reading(Label.EXCLUDED, under=under))
        assert came_out(found) == {EXCLUSION_LABELS[under]: TRANSFER}

    def test_what_is_left_is_compared_with_the_sales_the_return_declares(self):
        """The rule's second half. Once the three are out, the comparable
        population goes against the box plus the tax on it."""
        found = rule_22(
            reading(Label.EXCLUDED, under=INTERNAL_TRANSFER, account=OWN_ACCOUNT),
            accounts=(OWN_ACCOUNT,),
        )
        assert found.bridge.declared == SALES + OUTPUT_VAT
        assert found.bridge.reconstructed == SALES + OUTPUT_VAT + TRANSFER
        assert found.status is ReconciliationStatus.EXPLAINED
        assert found.bridge.unexplained == D("0.00")

    def test_a_fourth_heading_says_the_rule_does_not_name_it(self):
        """Insurance proceeds are not consideration for a supply and are none
        of the three. Taking them out is right and is a judgement, and it
        arrives as one rather than folded in beside the rule's own."""
        found = rule_22(reading(Label.EXCLUDED, under=OTHER_NON_SUPPLY))
        assert came_out(found) == {EXCLUSION_LABELS[OTHER_NON_SUPPLY]: TRANSFER}


# ------------------------------------- the one exclusion that needs supporting
class TestTheTransferClaimIsCorroboratedOrItIsNotApplied:
    def test_an_established_account_establishes_it(self):
        found = rule_22(
            reading(Label.EXCLUDED, under=INTERNAL_TRANSFER, account=OWN_ACCOUNT),
            accounts=(OWN_ACCOUNT,),
        )
        assert came_out(found) == {EXCLUSION_LABELS[INTERNAL_TRANSFER]: TRANSFER}
        assert found.bridge.uncertain is None

    def test_an_established_trading_name_establishes_it_too(self):
        """The half the comparison could not see at all. A real narrative names
        a party far more often than an account number, and the column recording
        it was read by the screen and by nothing else."""
        found = rule_22(reading(Label.EXCLUDED, under=INTERNAL_TRANSFER, party=OWN_NAME), names=(OWN_NAME,))
        assert came_out(found) == {EXCLUSION_LABELS[INTERNAL_TRANSFER]: TRANSFER}
        assert found.bridge.uncertain is None

    def test_an_account_nobody_established_does_not(self):
        found = rule_22(reading(Label.EXCLUDED, under=INTERNAL_TRANSFER, account=OWN_ACCOUNT))
        assert came_out(found) == {}
        assert found.bridge.uncertain == TRANSFER

    def test_a_party_nobody_established_does_not(self):
        found = rule_22(reading(Label.EXCLUDED, under=INTERNAL_TRANSFER, party="ABC Trading Co."))
        assert came_out(found) == {}
        assert found.bridge.uncertain == TRANSFER

    def test_and_naming_nothing_at_all_does_not(self):
        """The defect. "تحويل بيني" and no more is the taxpayer's own word about
        the taxpayer's own money, and it used to be enough."""
        found = rule_22(reading(Label.EXCLUDED, under=INTERNAL_TRANSFER))
        assert came_out(found) == {}
        assert found.bridge.uncertain == TRANSFER

    def test_naming_less_never_buys_more(self):
        """The shape of the defect rather than its instance. A guard that fails
        open on an empty field rewards a claim for carrying no evidence, and
        every field a reading can leave blank is one of these."""
        for read in (
            reading(Label.EXCLUDED, under=INTERNAL_TRANSFER),
            reading(Label.EXCLUDED, under=INTERNAL_TRANSFER, account="7777"),
            reading(Label.EXCLUDED, under=INTERNAL_TRANSFER, party="ABC Trading Co."),
            reading(Label.EXCLUDED, under=INTERNAL_TRANSFER, account="7777", party="ABC Trading Co."),
        ):
            found = rule_22(read, accounts=(OWN_ACCOUNT,), names=(OWN_NAME,))
            assert came_out(found) == {}, read
            assert found.bridge.uncertain == TRANSFER, read

    def test_a_claim_nothing_supports_is_never_a_finding_against_the_taxpayer(self):
        """Working rule 2b. That the file does not establish whose account the
        money came from is a fact about the file. It widens the band, it sends
        the auditor to the question, and it is not reported as turnover the
        taxpayer failed to declare."""
        found = rule_22(reading(Label.EXCLUDED, under=INTERNAL_TRANSFER))
        assert found.status is ReconciliationStatus.NOT_COMPARABLE
        assert found.status is not ReconciliationStatus.UNEXPLAINED
        assert found.bridge is not None, "the figures are shown anyway"

    def test_what_is_held_is_the_claim_and_not_the_whole_credit_side(self):
        """One unsupported claim among three supported ones holds its own
        amount. Suppressing rows rather than rules is the whole of 2b."""
        found = rule_22(
            reading(Label.EXCLUDED, under=INTERNAL_TRANSFER),
            amounts=(TRANSFER, D("1000.00"), D("2000.00")),
        )
        assert found.bridge.uncertain == TRANSFER + D("1000.00") + D("2000.00")
        assert found.bridge.reconstructed == SALES + OUTPUT_VAT + TRANSFER + D("3000.00")


# ------------------------------------------- one test, read two ways, agreeing
class TestTheScreenAndTheComparisonAgree:
    """The screen said the line stayed in and the comparison took it out.

    They cannot disagree again, because neither decides any more: both ask
    :mod:`app.investigation.ownership`. These assert the asking, by putting the
    same five shapes through the test twice - once through the stores a screen
    holds, once through the references a rule holds.
    """

    SHAPES = [
        ("", "", OwnershipVerdict.UNKNOWN),
        (OWN_ACCOUNT, "", OwnershipVerdict.ESTABLISHED),
        ("7777", "", OwnershipVerdict.NOT_ESTABLISHED),
        ("", OWN_NAME, OwnershipVerdict.ESTABLISHED),
        ("", "ABC Trading Co.", OwnershipVerdict.NOT_ESTABLISHED),
    ]

    @pytest.mark.parametrize(("account", "party", "expected"), SHAPES)
    def test_the_reference_based_test_reaches_the_same_verdict(self, account, party, expected):
        found = ownership.against(
            account_reference=account,
            counterparty_name=party,
            accounts=frozenset({normalise_account(OWN_ACCOUNT)}),
            names=frozenset({normalise_name(OWN_NAME)}),
        )
        assert found.verdict is expected

    @pytest.mark.parametrize(("account", "party", "expected"), SHAPES)
    def test_and_the_comparison_applies_the_exclusion_on_exactly_that(self, account, party, expected):
        """Established and the money comes out; either way of not knowing and
        it stays in. No third behaviour, and nothing keyed on which field was
        filled in."""
        found = rule_22(
            reading(Label.EXCLUDED, under=INTERNAL_TRANSFER, account=account, party=party),
            accounts=(OWN_ACCOUNT,),
            names=(OWN_NAME,),
        )
        supported = expected is OwnershipVerdict.ESTABLISHED
        assert (came_out(found) != {}) is supported
        assert (found.bridge.uncertain is None) is supported

    @pytest.mark.parametrize(("account", "party", "expected"), SHAPES)
    def test_a_stored_reading_reads_the_same_either_way(self, account, party, expected):
        """``read`` and ``read_against`` are the same two facts. The first
        carries the rows so a screen can offer the resemblance; the second
        carries references because a rule has no business with an ORM row."""
        read = reading(Label.EXCLUDED, under=INTERNAL_TRANSFER, account=account, party=party)
        assert (
            ownership.read_against(
                read,
                frozenset({normalise_account(OWN_ACCOUNT)}),
                frozenset({normalise_name(OWN_NAME)}),
            ).verdict
            is expected
        )

    def test_a_close_name_establishes_nothing_on_either_side(self):
        """The keyword defect with an extra decimal place. "Mohammad Trading
        Establishment" beside a taxpayer called "Mohammed Trading Est." is a
        question for an auditor, and a comparison that answered it with a
        similarity score would take money out of a test on a resemblance."""
        found = rule_22(
            reading(Label.EXCLUDED, under=INTERNAL_TRANSFER, party="Mohammad Trading Establishment"),
            names=("Mohammed Trading Est.",),
        )
        assert came_out(found) == {}
        assert found.bridge.uncertain == TRANSFER

    def test_while_a_legal_form_is_not_part_of_who_the_party_is(self):
        """The other side of the same guard, and the reason it cannot simply be
        string equality. A registry, a bank and an invoice write one company
        three ways, and the comparison must not hold a transfer because the
        statement wrote "Co." where the registration wrote "Company"."""
        found = rule_22(
            reading(Label.EXCLUDED, under=INTERNAL_TRANSFER, party="XYZ Trading Co. LLC"),
            names=("XYZ Trading Company",),
        )
        assert came_out(found) == {EXCLUSION_LABELS[INTERNAL_TRANSFER]: TRANSFER}
