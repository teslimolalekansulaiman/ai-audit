"""Which comparisons this case can draw, and the listing nothing compared.

Two halves of the same question an auditor asked - reconcile the books against
domestic sales against the taxpayer's own export listing - and the two reasons
the answer was about something else.

**The names were all anything had to go on.** EXPORTS_VS_RETURN compares customs
declarations to the VAT return; EXPORTS_VS_SALES compares them to the sales
register. Both are about exports, only one of them can run on a case holding no
return, and nothing carried that distinction anywhere a reader could see it. So
the return-dependent one was proposed on a case with no return, and the answer
was about the missing document rather than about the taxpayer.

The catalogue already knew: every spec declares `requires`. What was missing was
anything reading it. Derived from the spec rather than recomputed beside it,
because a second answer is a second thing to keep in step - and the registry is
the one that owns this.

**And the listing nothing compared.** TAXPAYER_EXPORTS and TAXPAYER_IMPORTS were
added to the pack, parsed into datasets, reached by the rules layer, and read by
no comparison at all. A case holding the taxpayer's own account of what it
exported had one answer available about exports, and it was about customs
declarations: a different document, filed by a different party.

Four comparisons rather than two, because each listing puts two questions.
Against customs: does their account of the movement match the border's. Against
their own register: is what they say they exported in what they say they sold.
A listing agreeing with customs and disagreeing with the register is a
bookkeeping gap; the reverse is a declaration gap; one comparison cannot tell
them apart.
"""

from app.investigation.enums import RECONCILIATION_SIDES
from app.investigation.enums import DatasetKind as K
from app.investigation.enums import ReconciliationKind as R
from app.rules.recon_catalogue import CATALOGUE, out_of_reach, spec_for, within_reach
from app.rules.recon_runner import builder_for

TAXPAYER_OWN = (
    R.TAXPAYER_EXPORTS_VS_CUSTOMS,
    R.TAXPAYER_EXPORTS_VS_SALES,
    R.TAXPAYER_IMPORTS_VS_CUSTOMS,
    R.TAXPAYER_IMPORTS_VS_PURCHASES,
)


class TestWhatEachComparisonNeeds:
    def test_every_comparison_declares_its_documents(self):
        """A spec with no requirement is one nothing can say is out of reach,
        so it would be proposed on every case and decline on most. Declared
        either as documents every one of which it needs, or as a family any two
        of which it needs."""
        for spec in CATALOGUE:
            assert spec.requires or spec.requires_two_of, f"{spec.kind.value} declares no documents"

    def test_a_comparison_between_any_two_is_out_of_reach_on_one(self):
        """The family is a requirement like any other: one file of it is not
        enough, and the reach lists say so rather than proposing it."""
        assert R.PURCHASE_POPULATION_OVERLAP in out_of_reach({K.PURCHASE_REGISTER})
        assert R.PURCHASE_POPULATION_OVERLAP in within_reach({K.PURCHASE_REGISTER, K.EXEMPT_PURCHASES})

    def test_the_two_export_comparisons_are_told_apart(self):
        """The exact substitution the auditor saw. Both are about exports; only
        the names said so, and the names are the same word."""
        assert K.VAT_RETURN in spec_for(R.EXPORTS_VS_RETURN).requires
        assert K.VAT_RETURN not in spec_for(R.EXPORTS_VS_SALES).requires

    def test_a_case_with_no_return_cannot_draw_the_return_one(self):
        held = {K.SALES_REGISTER, K.CUSTOMS_EXPORT, K.TRIAL_BALANCE}
        assert R.EXPORTS_VS_RETURN in out_of_reach(held)
        assert out_of_reach(held)[R.EXPORTS_VS_RETURN] == (K.VAT_RETURN,)

    def test_and_can_draw_the_one_it_holds_both_sides_of(self):
        """The comparison that should have been offered."""
        held = {K.SALES_REGISTER, K.CUSTOMS_EXPORT, K.TRIAL_BALANCE}
        assert R.EXPORTS_VS_SALES in within_reach(held)
        assert R.BOOKS_REVENUE in within_reach(held)

    def test_the_two_halves_never_overlap(self):
        held = {K.SALES_REGISTER, K.TRIAL_BALANCE}
        assert not set(within_reach(held)) & set(out_of_reach(held))

    def test_a_case_holding_everything_is_out_of_reach_of_nothing(self):
        assert out_of_reach(set(K)) == {}


class TestTheTaxpayersOwnListing:
    def test_each_new_comparison_exists_in_the_catalogue(self):
        for kind in TAXPAYER_OWN:
            assert spec_for(kind) is not None, f"{kind.value} has no spec"

    def test_each_one_is_actually_built(self):
        """A kind in the registry with no builder would look like a comparison
        that runs and passes."""
        for kind in TAXPAYER_OWN:
            assert builder_for(kind) is not None, f"{kind.value} is declared and not built"

    def test_each_one_has_a_side_to_show_on(self):
        for kind in TAXPAYER_OWN:
            assert kind in RECONCILIATION_SIDES

    def test_the_listing_is_compared_to_the_border_and_to_the_register(self):
        """Two questions, not one. Agreeing with customs and disagreeing with
        their own register is a different problem from the reverse."""
        assert spec_for(R.TAXPAYER_EXPORTS_VS_CUSTOMS).requires == frozenset(
            {K.TAXPAYER_EXPORTS, K.CUSTOMS_EXPORT}
        )
        assert spec_for(R.TAXPAYER_EXPORTS_VS_SALES).requires == frozenset(
            {K.TAXPAYER_EXPORTS, K.SALES_REGISTER}
        )

    def test_the_import_listing_got_the_same_treatment(self):
        """The two slots were added together. Comparing one and not the other
        is the same gap, one document over."""
        assert spec_for(R.TAXPAYER_IMPORTS_VS_CUSTOMS).requires == frozenset(
            {K.TAXPAYER_IMPORTS, K.CUSTOMS_IMPORT}
        )
        assert spec_for(R.TAXPAYER_IMPORTS_VS_PURCHASES).requires == frozenset(
            {K.TAXPAYER_IMPORTS, K.PURCHASE_REGISTER}
        )

    def test_a_case_with_the_listing_and_customs_can_draw_it(self):
        held = {K.TAXPAYER_EXPORTS, K.CUSTOMS_EXPORT}
        assert R.TAXPAYER_EXPORTS_VS_CUSTOMS in within_reach(held)

    def test_the_listing_alone_draws_neither(self):
        """It is one party's account. A comparison needs a second one."""
        held = {K.TAXPAYER_EXPORTS}
        drawn = set(within_reach(held))
        assert R.TAXPAYER_EXPORTS_VS_CUSTOMS not in drawn
        assert R.TAXPAYER_EXPORTS_VS_SALES not in drawn
