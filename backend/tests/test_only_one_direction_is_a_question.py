"""Two comparisons that can only fail one way, and a gate nobody declares.

The audit rules for the receivables and the inventory are not equalities. Each
states one direction and only one: the debit movement on customer accounts
*above* the VAT-inclusive supplies declared, and the credit movement on
inventory *above* the supplies declared. The other direction on each has an
ordinary explanation that is not evidence of anything.

A supply settled in cash, by card or by offset raises no receivable at all, so
any taxpayer with counter trade bills less through the ledger than they
declare. And inventory is credited at what goods cost while a supply is
declared at what they sold for, so a business trading at any margin declares
more than the stock it released. Reported as unexplained differences, both put
a property of ordinary trading in front of an auditor as a question for the
taxpayer - with a next step attached, on a screen whose whole purpose is to
separate what is worth asking from what is not.

So the direction is declared on the comparison, the residual is left exactly as
computed, and a difference falling the ordinary way says which way it fell and
what that means. A difference reported with no reason reads as a comparison
nobody looked at.

The second half is the inventory comparison's gate. The rule states it for
goods and trading taxpayers, and there is no sector on this platform to key on:
inventing one would be the jurisdiction-below-KSA assumption the engine
refuses, and asking an auditor to declare one would make them answer a question
the books already answer. An account they confirmed as inventory, credited
during the period, is stock that left the warehouse. No such credit and there
is nothing to count - and the decline says that, rather than the generic
"one side of this comparison is not stated".
"""

from decimal import Decimal

from app.domain.accounts import AccountRole
from app.investigation.enums import ReconciliationKind, ReconciliationStatus
from app.rules.recon_runner import run

from .spec_fixtures import account, case, ledger, vat_return

D = Decimal


def _result(results, kind: ReconciliationKind):
    return next(r for r in results if r.kind is kind)


def _books(accounts, *, sales="1000.00"):
    return run(case(returned=vat_return(amounts={"standard_rated_sales": D(sales)}), books=accounts))


def _receivables(debit: str):
    """One receivables account, billed by this much in the period."""
    return ledger(
        [
            account(
                "1200",
                "Trade receivables",
                debit=D(debit),
                credit=D("0.00"),
                role=AccountRole.RECEIVABLES,
            )
        ]
    )


def _inventory(credit: str):
    return ledger(
        [
            account(
                "1400",
                "Inventory",
                debit=D("0.00"),
                credit=D(credit),
                role=AccountRole.INVENTORY,
            )
        ]
    )


class TestCustomersBilledAboveTheDeclaration:
    """The direction the rule asks about: more invoiced than declared."""

    def test_it_is_an_unexplained_difference(self):
        # 1,000 declared plus 150 of output tax is 1,150 receivable; 2,000 billed.
        found = _result(_books(_receivables("2000.00")), ReconciliationKind.BOOKS_RECEIVABLES)
        assert found.status is ReconciliationStatus.UNEXPLAINED
        assert found.bridge.unexplained == D("850.00")

    def test_and_carries_no_note_explaining_it_away(self):
        found = _result(_books(_receivables("2000.00")), ReconciliationKind.BOOKS_RECEIVABLES)
        assert found.notes == []


class TestCustomersBilledBelowIt:
    """The direction that is a property of how a business sells."""

    def test_it_does_not_report_as_unexplained(self):
        found = _result(_books(_receivables("400.00")), ReconciliationKind.BOOKS_RECEIVABLES)
        assert found.status is not ReconciliationStatus.UNEXPLAINED

    def test_the_figures_are_left_exactly_as_computed(self):
        """Nothing is adjusted to reach the conclusion. What changes is what is
        concluded from the residual, not the residual."""
        found = _result(_books(_receivables("400.00")), ReconciliationKind.BOOKS_RECEIVABLES)
        assert found.bridge.declared == D("400.00")
        assert found.bridge.reconstructed == D("1150.00")
        assert found.bridge.unexplained == D("-750.00")

    def test_and_it_says_why_rather_than_going_quiet(self):
        found = _result(_books(_receivables("400.00")), ReconciliationKind.BOOKS_RECEIVABLES)
        assert found.notes
        assert "raises no receivable" in found.notes[0]


class TestStockReleasedAgainstSuppliesDeclared:
    def test_more_stock_out_than_supplies_declared_is_the_question(self):
        found = _result(_books(_inventory("4000.00")), ReconciliationKind.BOOKS_INVENTORY_VS_SALES)
        assert found.status is ReconciliationStatus.UNEXPLAINED

    def test_less_is_the_margin_and_not_a_question(self):
        """A business trading at any margin at all declares more than the stock
        it released. Reporting that as a difference would report the margin."""
        found = _result(_books(_inventory("600.00")), ReconciliationKind.BOOKS_INVENTORY_VS_SALES)
        assert found.status is not ReconciliationStatus.UNEXPLAINED


class TestTheGoodsGateIsInferred:
    """Never declared. There is no sector on this platform and inventing one
    would be exactly the assumption working rule 1 forbids."""

    def test_inventory_credited_in_the_period_opens_the_comparison(self):
        found = _result(_books(_inventory("4000.00")), ReconciliationKind.BOOKS_INVENTORY_VS_SALES)
        assert found.blocked is None
        assert found.ran

    def test_a_taxpayer_whose_books_hold_no_inventory_account_is_not_asked(self):
        """Not comparable rather than not run: the engine looked, and what it
        found was a business with no stock in its books."""
        found = _result(_books(_receivables("2000.00")), ReconciliationKind.BOOKS_INVENTORY_VS_SALES)
        assert found.status is ReconciliationStatus.NOT_COMPARABLE
        assert found.ran is False
        assert found.blocked is not None

    def test_and_the_decline_names_its_cause(self):
        """Rather than the generic "one side of this comparison is not stated",
        which sends an auditor looking for a column that was never going to be
        there."""
        found = _result(_books(_receivables("2000.00")), ReconciliationKind.BOOKS_INVENTORY_VS_SALES)
        assert "No account confirmed as inventory was credited" in found.blocked.says
        assert "business that holds no stock" in found.blocked.says

    def test_an_inventory_account_that_did_not_move_is_the_same_answer(self):
        """Stock on the shelf all period is stock that did not leave it."""
        found = _result(_books(_inventory("0.00")), ReconciliationKind.BOOKS_INVENTORY_VS_SALES)
        assert found.status is ReconciliationStatus.NOT_COMPARABLE
        assert found.blocked is not None

    def test_it_asks_for_no_document(self):
        """A service business is not missing a trial balance. A gate that
        produced a request would write to a taxpayer about a comparison their
        business does not engage."""
        found = _result(_books(_receivables("2000.00")), ReconciliationKind.BOOKS_INVENTORY_VS_SALES)
        assert found.blocked.documents == ()


class TestEveryOtherComparisonIsUnchanged:
    def test_a_difference_either_way_still_concludes(self):
        """The roster, pinned, so a comparison cannot quietly stop concluding
        one way or start concluding both.

        Six now, and they arrived three ways. Two were a defect rather than a
        decision: each already stated its direction in its own prose - "Only one
        direction concludes. Receipts below declared sales is ordinary... and
        says nothing", and "the direction worth asking about" - while the field
        said either way and the engine followed the field. So a taxpayer whose
        customers pay on terms had the ordinary gap between banking and
        declaring reported as an unexplained difference.

        The export comparison was a decision and not a defect. Its schedule asks
        only where the return is higher; its catalogue prose argued both
        directions carry meaning, because customs above the box is goods that
        left the country and appear in no export the taxpayer declared. Nothing
        in the code could settle that, so it was put to the auditor who owns the
        question and settled their way, for the schedule. The lead the other
        direction carried is not dropped: goods reaching no declaration at all
        are a missing sale, and a missing sale shows in the sales register -
        which the export register is already put against, both ways.

        The net VAT comparison was the third kind: a defect whose direction
        needed a judgement before it could be corrected. Its schedule asks only
        where the difference is in the authority's favour, which is not a plain
        inequality like "if debit movements are higher" - and a net VAT position
        can be a refund position, so which inequality it comes to is a reading
        rather than a transcription. It was put to the auditor and settled, and
        what settles it is that the sign carries one meaning on both sides of
        that comparison: positive is owed and negative is reclaimable, on the
        return and in the books alike. One inequality therefore holds across
        both regimes, which is why the refund cases are tested beside the
        payable ones.

        The deferred import regime used to ask both ways, on the argument that
        the box is where a deferred import is both declared and deducted, so
        both directions cost the authority. The schedule's action for it is the
        paid regime's word for word - ask only where the return is higher - and
        the argument missed what else the box holds: services received from
        non-residents are declared there under the reverse charge and never
        reach a customs extract. Asked both ways, a return standing higher
        because of services got the only next step the comparison had, which
        was written for the other direction. It follows the schedule now, with
        the services named among the explanations for the direction it asks.

        The reverse-charge listing and the tax on the reverse-charge box are the
        same argument from the other side. The box holds goods deferred at the
        border as well as services, and goods are on no listing of services, so
        a box above the listing, or stating more tax than the services owe, is
        ordinarily the goods. Each widens to both directions on a case whose
        declarations settle it - the listing where they defer nothing, the tax
        where the deferred goods' tax is counted in - and the comparison of the
        box against both sources together asks both ways from the start.

        Three put a population against a part of itself: the purchase register
        against the declarations of what was imported, the sales charging no
        VAT against the declarations of what was exported, and the additions to
        fixed assets against the capital imports. The larger side holds what
        never crossed a border as well, so it standing higher is what it is, and
        only the part standing above the whole is a question - read both ways,
        the project company's domestic purchases arrived as 184.8 million
        unexplained.

        The rest ask both ways and should. The sales comparison asks whether the
        register supports the return, and both directions of that are worth an
        auditor's time.
        """
        from app.rules.recon_catalogue import CATALOGUE, Asks

        one_way = {spec.kind for spec in CATALOGUE if spec.asks is not Asks.EITHER_WAY}
        assert one_way == {
            ReconciliationKind.IMPORTS_VS_PURCHASES,
            ReconciliationKind.EXPORTS_VS_SALES,
            ReconciliationKind.BOOKS_FIXED_ASSETS,
            ReconciliationKind.BOOKS_RECEIVABLES,
            ReconciliationKind.BOOKS_INVENTORY_VS_SALES,
            ReconciliationKind.BANK_RECEIPTS_VS_RETURN,
            ReconciliationKind.IMPORTS_PAID_VS_RETURN,
            ReconciliationKind.IMPORTS_DEFERRED_VS_RETURN,
            ReconciliationKind.EXPORTS_VS_RETURN,
            ReconciliationKind.BOOKS_NET_VAT,
            ReconciliationKind.REVERSE_CHARGE_LISTING_VS_RETURN,
            ReconciliationKind.REVERSE_CHARGE_TAX_VS_RETURN,
        }

    def test_a_one_way_comparison_says_what_the_other_way_means(self):
        """A direction declared and not explained would be a comparison that
        quietly stops concluding, which is worse than one that concludes
        wrongly: nobody can see it happen."""
        from app.rules.recon_catalogue import CATALOGUE, Asks

        for spec in CATALOGUE:
            if spec.asks is not Asks.EITHER_WAY:
                assert spec.other_way, spec.kind


class _Session:
    """Just enough of a session to watch what a round stores."""

    def __init__(self):
        self.added = []

    def add(self, record):
        self.added.append(record)

    async def flush(self):
        import uuid

        for record in self.added:
            if getattr(record, "id", None) is None:
                record.id = uuid.uuid4()


class TestTheReasonIsKeptWithTheRound:
    """The note was computed and thrown away. Stored, a difference falling the
    ordinary way reached the screen as "explained" with a residual beside it and
    nothing to say what had explained it - which is a comparison nobody looked
    at, the very thing the note exists to stop it reading as."""

    async def _stored(self, results):
        import uuid

        from app.investigation.models import InvestigationRound, Reconciliation
        from app.investigation.reconciliation import persist_bridges

        session = _Session()
        await persist_bridges(session, InvestigationRound(id=uuid.uuid4()), results)
        return {record.kind: record for record in session.added if isinstance(record, Reconciliation)}

    async def test_the_note_is_stored(self):
        stored = await self._stored(_books(_receivables("400.00")))
        note = stored[ReconciliationKind.BOOKS_RECEIVABLES].note
        assert note and "raises no receivable" in note

    async def test_a_question_carries_none(self):
        stored = await self._stored(_books(_receivables("2000.00")))
        assert stored[ReconciliationKind.BOOKS_RECEIVABLES].note is None

    async def test_the_obstacle_is_stored_beside_what_it_said(self):
        stored = await self._stored(run(case(returned=vat_return())))
        held = [record for record in stored.values() if record.blocked_by]
        assert held, "the premise: an empty case holds comparisons back"
        assert all(record.blocker in {"EVIDENCE", "MAPPING", "CAPABILITY"} for record in held)


class TestAHeldComparisonIsTheAuditorsWhereTheRoundSaidSo:
    def test_a_stored_mapping_obstacle_is_clearable_with_no_unmet_condition(self):
        """Held because its answer turned on value nobody had placed: every
        precondition is met, so working the obstacle out again found nothing
        and called it a capability the platform lacks."""
        from app.investigation import schemas as S
        from app.investigation.questions import RECEIPT_QUESTION_KEY
        from app.investigation.service import _causes
        from app.rules.recon_catalogue import spec_for
        from app.rules.recon_runner import unmet

        ctx = case(returned=vat_return(), readings={RECEIPT_QUESTION_KEY: {"customer transfer": object()}})
        spec = spec_for(ReconciliationKind.BANK_RECEIPTS_VS_RETURN)
        assert unmet(ctx, spec) is None, "the premise: nothing is left unmet to recompute from"
        entry = S.ReconciliationOut(
            kind=ReconciliationKind.BANK_RECEIPTS_VS_RETURN,
            label="Customer receipts against declared sales",
            declared=None,
            reconstructed=None,
            unexplained=None,
            declared_source="",
            reconstructed_source="",
            items=[],
            status=ReconciliationStatus.NOT_COMPARABLE,
            blocked_by="The answer turns on value nobody has placed on either side of this comparison.",
            blocker="MAPPING",
        )
        [cause] = _causes(ctx, [entry])
        assert cause.clearable
        assert cause.blocker == "MAPPING"
