"""A finding arrives carrying what the file's own limitations say about it.

Suppression was built and works: where a limitation makes a finding
meaningless - every supplier identifier replaced before the file was sent - the
finding is withheld and the rule says how much it could not assess.

Most limitations suppress nothing, and deliberately. An all-negative purchase
register is either a sign convention or a quarter of reversals; deciding which
would be inventing an accounting convention, so the figures pass through and
the auditor decides. But nothing carried the explanation to them. On a real
case the observation said every amount on this register has an unexamined sign,
and elsewhere on the screen sat:

    VAT-MATH-021  CRITICAL  input VAT over-declared by SAR   171,508.68
    REC-INP-001   CRITICAL  the same subtraction               171,508.68
    RC-PUR-002    HIGH      and a third time                   171,508.68
    RC-PUR-001    HIGH      purchase value unexplained       1,143,391.32

all four of them 85,754.34 minus negative 85,754.34, against a taxpayer whose
register ties to the return exactly. Two things had gone wrong and the second
is why naming rules could never have fixed it:

    the list named seven rules, and none of these four
    two of the four live in the registry that had no limitation machinery

So the sign observation names nothing. What it says is that every amount on
this document carries its sign unexamined, so what it explains is every finding
that reports one - decided when the finding is made, which is a thing that
cannot drift out of step with a rule catalogue.

Emptying that list had a cost that was not noticed until the screens were read:
the finding cards built their caveats from it too. The rule verdicts gained the
explanation and the cards silently lost it, which is the wrong way round - the
cards are what an auditor reads first, and on the case above they showed five
findings, four of them made entirely of the sign, and not one caveat between
them. So the cards ask through the same function, per issue, matched on the
documents the issue's rule actually read.
"""

from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.domain.documents import DocumentKind
from app.investigation.consolidation import ConsolidatedIssue
from app.investigation.enums import DatasetKind, Severity
from app.investigation.service import _explains
from app.rules.profile import (
    DocumentObservation,
    ObservationKind,
    Reach,
    qualifying,
)
from app.rules.rulebook import rulebook

PURCHASES = frozenset({DatasetKind.PURCHASE_REGISTER})
SALES = frozenset({DatasetKind.SALES_REGISTER})


def sign(dataset: DatasetKind = DatasetKind.PURCHASE_REGISTER) -> DocumentObservation:
    return DocumentObservation(
        kind=ObservationKind.ALL_NEGATIVE,
        document=DocumentKind.PURCHASE_REGISTER,
        statement="Every one of the 78 lines in this purchase register is negative.",
        consequence="Confirm the convention before reading any figure here as a claim.",
        reach=Reach.EVERY_FIGURE,
        dataset=dataset,
    )


def references(document: DocumentKind, dataset: DatasetKind) -> DocumentObservation:
    return DocumentObservation(
        kind=ObservationKind.AMBIGUOUS_REFERENCE,
        document=document,
        statement=f"The {dataset.value} carries fewer distinct references than lines.",
        consequence="A duplicate check has an ambiguous question to answer.",
        qualifies=("DUP-001", "SEQ-001"),
        dataset=dataset,
    )


class TestTheSignReachesEveryFigure:
    def test_it_explains_a_finding_that_reports_money(self):
        said = qualifying([sign()], rule_id="VAT-MATH-021", datasets=PURCHASES, reports_a_figure=True)
        assert said == (sign().statement,)

    def test_it_reaches_a_rule_no_list_ever_named(self):
        """The four that fired were not on the seven-name list, and two of them
        could not have been: they are in the other registry."""
        for code in ("VAT-MATH-021", "REC-INP-001", "RC-PUR-001", "RC-PUR-002"):
            assert qualifying([sign()], rule_id=code, datasets=PURCHASES, reports_a_figure=True)

    def test_it_leaves_alone_a_finding_that_reports_no_figure(self):
        """A sign convention says nothing about whether every line carries an
        invoice number, and caveating that would be noise."""
        assert qualifying([sign()], rule_id="PR-CMP-001", datasets=PURCHASES, reports_a_figure=False) == ()

    def test_a_rule_written_next_year_is_covered_without_being_enrolled(self):
        """The property the list could not have. Nothing in the mechanism knows
        this rule id exists."""
        said = qualifying([sign()], rule_id="PR-SOMETHING-NEW-042", datasets=PURCHASES, reports_a_figure=True)
        assert said


class TestALimitationOnlyExplainsItsOwnDocument:
    def test_a_purchase_limitation_does_not_explain_a_sales_finding(self):
        """Both registers raise the same kinds of observation and name the same
        rules, so without this a duplicate *sales* invoice was explained by the
        purchase register's repeated references - true of that register,
        unrelated to the finding, and the kind of confident irrelevance that
        teaches people to stop reading."""
        said = qualifying(
            [references(DocumentKind.PURCHASE_REGISTER, DatasetKind.PURCHASE_REGISTER)],
            rule_id="DUP-001",
            datasets=SALES,
        )
        assert said == ()

    def test_a_rule_reading_both_registers_hears_from_both(self):
        both = [
            references(DocumentKind.SALES_REGISTER, DatasetKind.SALES_REGISTER),
            references(DocumentKind.PURCHASE_REGISTER, DatasetKind.PURCHASE_REGISTER),
        ]
        said = qualifying(both, rule_id="DUP-001", datasets=SALES | PURCHASES)
        assert len(said) == 2

    def test_the_spec_registry_asks_by_document_and_gets_the_same_answer(self):
        """The two registries name their inputs differently, and a map between
        them living in the profile would be one more thing to keep in step."""
        said = qualifying(
            [sign()],
            rule_id="VAT-MATH-021",
            documents=frozenset({DocumentKind.PURCHASE_REGISTER}),
            reports_a_figure=True,
        )
        assert said


class TestANamedLimitationStillNamesItsRules:
    def test_a_rule_it_does_not_name_is_left_alone(self):
        said = qualifying(
            [references(DocumentKind.SALES_REGISTER, DatasetKind.SALES_REGISTER)],
            rule_id="SR-RND-001",
            datasets=SALES,
            reports_a_figure=True,
        )
        assert said == ()

    def test_it_does_not_need_the_finding_to_report_a_figure(self):
        """SEQ-001 reports missing invoice numbers and no money at all, and the
        ambiguous reference is exactly what explains it."""
        said = qualifying(
            [references(DocumentKind.SALES_REGISTER, DatasetKind.SALES_REGISTER)],
            rule_id="SEQ-001",
            datasets=SALES,
            reports_a_figure=False,
        )
        assert said


class TestTheSameSentenceIsNotSaidTwice:
    def test_two_limitations_saying_the_same_thing_appear_once(self):
        said = qualifying([sign(), sign()], rule_id="RC-PUR-001", datasets=PURCHASES, reports_a_figure=True)
        assert len(said) == 1


@pytest.fixture
def negative_register():
    """A purchase register written entirely on the credit side."""
    from app.rules.registry import RegisterView, RowView

    rows = [
        RowView(
            row_id=n,
            row_number=n,
            invoice_number=f"MISC/{n:04d}",
            invoice_date=None,
            counterparty_tax_id="300000000000003",
            counterparty_name="Supplier",
            description="something",
            amount_excl_vat=Decimal("-100.00"),
            vat_charged=Decimal("-15.00"),
            total_incl_vat=Decimal("-115.00"),
            implied_vat_rate=None,
            original_invoice_number=None,
            supply_category=None,
            vat_rate=None,
            payment_status=None,
            recoverable_flag=None,
            non_recoverable_amount=None,
            gl_account=None,
            quantity=None,
            unit_of_measure=None,
            line_type=None,
        )
        for n in range(1, 13)
    ]
    return RegisterView(dataset_id=1, kind=DatasetKind.PURCHASE_REGISTER, rows=rows)


class TestTheObservationCarriesWhatBothRegistriesNeed:
    def test_the_sign_observation_names_its_dataset_and_reaches_every_figure(self, negative_register):
        from app.rules.profile import _sign

        found = _sign(negative_register, DocumentKind.PURCHASE_REGISTER)
        assert found is not None
        assert found.reach is Reach.EVERY_FIGURE
        assert found.dataset is DatasetKind.PURCHASE_REGISTER
        assert found.qualifies == (), "the sign names no rules - that is the point"

    def test_it_still_suppresses_nothing(self, negative_register):
        """Deciding an all-negative register means a sign convention rather than
        a period of reversals would be inventing an accounting convention. The
        figures are carried through and the auditor decides - what changed is
        that they are now told, beside the figure."""
        from app.rules.profile import _sign

        found = _sign(negative_register, DocumentKind.PURCHASE_REGISTER)
        assert not found.suppresses
        assert found.covers == frozenset()


class TestTheFindingCardsAskTheSameQuestion:
    """The half of the screen the rule outcomes do not reach.

    A finding card is a consolidated issue - one cause and every transaction
    under it - and it is the first thing an auditor opens. It carries its own
    caveat line, which used to be filled from the observation's list of rule
    ids. Emptying that list to fix the rules emptied the cards, so the case that
    started all of this showed:

        High    The purchase register adds up to a different figure   171,508.68
        Medium  Invoices dated outside the period               96,201.15
        Medium  The return shows a credit for the period        75,307.53
        Medium  Adjustments to earlier supplies              -596,001.47

    against a register that ties to the return to twelve halalas, with nothing
    on any of the four saying so.
    """

    def issue(self, rule_id: str, *, amount: str | None = None) -> ConsolidatedIssue:
        return ConsolidatedIssue(
            key=f"{rule_id}|one-shape",
            rule_id=rule_id,
            domain="purchases",
            severity=Severity.HIGH,
            phase=1,
            description="Declared purchases do not agree with the purchase register.",
            remediation="Ask for the general ledger.",
            required_documents=(),
            members=[SimpleNamespace(amount_sar=Decimal(amount))] if amount else [],
        )

    def explains(self, issues, limitations=None):
        return _explains(issues, limitations if limitations is not None else [sign()], rulebook())

    def test_a_card_claiming_money_carries_the_explanation(self):
        issue = self.issue("VAT-MATH-021", amount="171508.68")
        assert self.explains([issue])[issue.key] == [sign().consequence]

    def test_the_registry_the_reconciliation_rules_live_in_is_reached(self):
        """RC-PUR-001 is not in the spec rulebook at all, and its inputs are
        named as datasets rather than documents. Asking only one of the two
        registries is how two of the four findings stayed uncovered."""
        issue = self.issue("RC-PUR-001", amount="1143391.32")
        assert self.explains([issue])[issue.key] == [sign().consequence]

    def test_a_card_claiming_no_money_is_left_alone(self):
        issue = self.issue("PR-CMP-001")
        assert self.explains([issue]) == {}

    def test_a_card_about_a_document_the_limitation_is_not_about(self):
        issue = self.issue("DUP-001", amount="5000.00")
        assert self.explains([issue]) == {}

    def test_two_shapes_of_one_rule_are_answered_separately(self):
        """The map is keyed by the issue, not by its rule: consolidation can
        raise the same rule twice, and one of the two may claim no figure."""
        with_money = self.issue("VAT-MATH-021", amount="171508.68")
        without = ConsolidatedIssue(
            key="VAT-MATH-021|another-shape",
            rule_id="VAT-MATH-021",
            domain="purchases",
            severity=Severity.HIGH,
            phase=1,
            description="The same rule, a different shape.",
            remediation="Ask for the general ledger.",
            required_documents=(),
            members=[],
        )
        explains = self.explains([with_money, without])
        assert with_money.key in explains
        assert without.key not in explains

    def test_a_rule_the_catalogue_has_never_heard_of_is_not_an_error(self):
        issue = self.issue("PR-SOMETHING-NEW-042", amount="100.00")
        assert self.explains([issue]) == {}
