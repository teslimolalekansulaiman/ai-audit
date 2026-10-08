"""The restricted-purchases comparison waited on a feature the platform has.

``RESTRICTED_IDENTIFIED`` was declared as a capability this platform does not
perform - "that reading is the investigation's to make" - and the runner never
tested it, so the comparison it gates was held on every case for ever. The
reading exists: rule 15 asks every purchase description whether Article 50
reaches it, and an auditor agrees or corrects each answer. What the comparison
waits on is therefore a mapping on the case, met on the same terms as the
receipts and the goods: once at least one reading has been agreed.
"""

from app.investigation.enums import ReconciliationKind
from app.investigation.questions import DEDUCTIBILITY_QUESTION_KEY
from app.rules.recon_catalogue import RESTRICTED_IDENTIFIED, Blocker, spec_for
from app.rules.recon_runner import _met, unmet

from .spec_fixtures import case, row, vat_return

SPEC = spec_for(ReconciliationKind.RESTRICTED_INPUT_VS_RETURN)


class TestRestrictedPurchasesWaitOnAReadingNotAFeature:
    def test_it_is_a_mapping_on_the_case(self):
        """A capability is never a next step; a mapping is one, and the sentence
        says which screen it is on."""
        assert RESTRICTED_IDENTIFIED.blocker is Blocker.MAPPING
        assert "read" in RESTRICTED_IDENTIFIED.says.lower()
        assert "purchase" in RESTRICTED_IDENTIFIED.says.lower()

    def test_unmet_until_a_purchase_description_has_been_read(self):
        ctx = case(purchases=[row("PI-1")], returned=vat_return())
        assert _met(ctx, SPEC, RESTRICTED_IDENTIFIED) is False
        assert unmet(ctx, SPEC) is RESTRICTED_IDENTIFIED

    def test_met_once_one_has(self):
        ctx = case(
            purchases=[row("PI-1")],
            returned=vat_return(),
            readings={DEDUCTIBILITY_QUESTION_KEY: {"a-wording": object()}},
        )
        assert _met(ctx, SPEC, RESTRICTED_IDENTIFIED) is True
        assert unmet(ctx, SPEC) is None

    def test_once_met_it_reports_what_actually_remains(self):
        """The comparison has no builder yet. Once the readings exist it says
        that, rather than the readings standing in as the reason."""
        from app.investigation.enums import ReconciliationStatus
        from app.rules.recon_runner import run

        ctx = case(
            purchases=[row("PI-1")],
            returned=vat_return(),
            readings={DEDUCTIBILITY_QUESTION_KEY: {"a-wording": object()}},
        )
        (result,) = run(ctx, (SPEC,))
        assert result.status is ReconciliationStatus.NOT_RUN
        assert result.blocked.blocker is Blocker.CAPABILITY
        assert "no implementation yet" in result.blocked.says

    def test_a_reading_of_a_different_question_does_not_count(self):
        """A bank deposit read as a customer receipt says nothing about what a
        purchase was for."""
        from app.investigation.questions import RECEIPT_QUESTION_KEY

        ctx = case(
            purchases=[row("PI-1")],
            returned=vat_return(),
            readings={RECEIPT_QUESTION_KEY: {"a-wording": object()}},
        )
        assert _met(ctx, SPEC, RESTRICTED_IDENTIFIED) is False
