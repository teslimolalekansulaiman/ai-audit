"""Everything that belongs in box 9, and the tax it owes.

A project company declared 286,875 in box 9 and no tax on it. Its reverse-charge
listing held exactly that - one report bought from abroad - and the comparison
of the listing with the box matched to the riyal. Its import declarations held a
second thing that belongs in the same box: goods cleared with 81,127.13 of tax
due and nothing collected, deferred to the return, worth 540,847.53. They were
in no box at all, and nothing could say so, because each source was compared
with the box alone and the box holds both.

And nothing put any tax against the box. The listing states none - the supplier
charges nothing on a reverse-charged supply - so the tax the buyer owed on the
report, 43,031.25 at the rate in force, and on the goods, was on no document the
engine compared with anything.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from app.investigation.enums import ReconciliationKind, ReconciliationStatus
from app.rules.recon_runner import run

from .spec_fixtures import case, declaration, row, vat_return

D = Decimal
REVERSE = "Imports subject to VAT accounted for through reverse charge mechanism (15%)"


def _service(amount="286875.00", when=date(2025, 3, 26), **kwargs):
    return row(
        "HR078691",
        invoice_date=when,
        amount_excl_vat=D(amount),
        vat_charged=D("0.00"),
        total_incl_vat=D(amount),
        implied_vat_rate=None,
        vat_rate=D("0"),
        supply_category=REVERSE,
        **kwargs,
    )


def _deferred(value="540847.53", due="81127.13"):
    return declaration(
        "221133",
        import_vat=D("0"),
        expected_vat=D(due),
        customs_value=D(value),
        customs_duty=None,
        value_derived=True,
        declaration_date=date(2025, 6, 16),
    )


def _box(amount="286875.00", tax="0.00"):
    return vat_return(amounts={"imports_reverse_charge": D(amount)}, vats={"imports_reverse_charge": D(tax)})


def _result(ctx, kind):
    return next(r for r in run(ctx) if r.kind is kind)


class TestTheBoxAgainstEverythingThatBelongsInIt:
    """The case that exposed it: the services are in the box, the goods are not."""

    def _ctx(self, **box):
        return case(returned=_box(**box), reverse_charge=[_service()], declarations=[_deferred()])

    def test_the_goods_are_missing_from_the_box(self):
        found = _result(self._ctx(), ReconciliationKind.REVERSE_CHARGE_BOX_VS_SOURCES)
        assert found.bridge.declared == D("286875.00")
        assert found.bridge.reconstructed == D("827722.53")
        assert found.bridge.unexplained == D("-540847.53")
        assert found.status is ReconciliationStatus.UNEXPLAINED

    def test_a_box_holding_both_agrees(self):
        found = _result(self._ctx(amount="827722.53"), ReconciliationKind.REVERSE_CHARGE_BOX_VS_SOURCES)
        assert found.status is ReconciliationStatus.MATCHED

    def test_a_box_holding_more_than_both_is_a_question_too(self):
        """Both of the box's contents are on the case; nothing else belongs in it."""
        found = _result(self._ctx(amount="900000.00"), ReconciliationKind.REVERSE_CHARGE_BOX_VS_SOURCES)
        assert found.status is ReconciliationStatus.UNEXPLAINED

    def test_it_says_what_each_source_put_in(self):
        found = _result(self._ctx(), ReconciliationKind.REVERSE_CHARGE_BOX_VS_SOURCES)
        rows = found.bridge.position["rows"]
        assert [r["base"] for r in rows] == ["286875.00", "540847.53"]
        assert "derived from the VAT due" in found.bridge.reconstructed_source

    def test_it_needs_both_sources(self):
        ctx = case(returned=_box(), reverse_charge=[_service()])
        found = _result(ctx, ReconciliationKind.REVERSE_CHARGE_BOX_VS_SOURCES)
        assert found.status is ReconciliationStatus.NOT_RUN


class TestTheListingAloneCannotSayTheBoxIsShort:
    def test_the_box_matching_the_listing_still_matches(self):
        ctx = case(returned=_box(), reverse_charge=[_service()], declarations=[_deferred()])
        found = _result(ctx, ReconciliationKind.REVERSE_CHARGE_LISTING_VS_RETURN)
        assert found.status is ReconciliationStatus.MATCHED

    def test_a_box_above_the_listing_is_ordinarily_the_goods(self):
        ctx = case(returned=_box(amount="827722.53"), reverse_charge=[_service()])
        found = _result(ctx, ReconciliationKind.REVERSE_CHARGE_LISTING_VS_RETURN)
        assert found.status is ReconciliationStatus.EXPLAINED
        assert found.notes and "deferred to the return" in found.notes[0]

    def test_unless_the_declarations_on_the_case_defer_nothing(self):
        paid = declaration("221134", import_vat=D("1500"), expected_vat=D("1500"), customs_value=D("10000"))
        ctx = case(returned=_box(amount="400000.00"), reverse_charge=[_service()], declarations=[paid])
        found = _result(ctx, ReconciliationKind.REVERSE_CHARGE_LISTING_VS_RETURN)
        assert found.status is ReconciliationStatus.UNEXPLAINED

    def test_a_box_below_the_listing_is_always_a_question(self):
        ctx = case(returned=_box(amount="100000.00"), reverse_charge=[_service()])
        found = _result(ctx, ReconciliationKind.REVERSE_CHARGE_LISTING_VS_RETURN)
        assert found.status is ReconciliationStatus.UNEXPLAINED


class TestTheTaxTheBoxOwes:
    def test_the_services_and_the_goods_together(self):
        ctx = case(returned=_box(), reverse_charge=[_service()], declarations=[_deferred()])
        found = _result(ctx, ReconciliationKind.REVERSE_CHARGE_TAX_VS_RETURN)
        assert found.bridge.declared == D("0.00")
        assert found.bridge.reconstructed == D("124158.38")  # 43,031.25 + 81,127.13
        assert found.status is ReconciliationStatus.UNEXPLAINED

    def test_a_nil_the_box_states_is_shown_as_a_figure(self):
        """Not as an empty box: the return stated it."""
        ctx = case(returned=_box(), reverse_charge=[_service()])
        found = _result(ctx, ReconciliationKind.REVERSE_CHARGE_TAX_VS_RETURN)
        assert found.bridge.position["declared"]["tax"] == "0.00"

    def test_the_services_alone_where_no_declarations_are_on_the_case(self):
        ctx = case(returned=_box(), reverse_charge=[_service()])
        found = _result(ctx, ReconciliationKind.REVERSE_CHARGE_TAX_VS_RETURN)
        assert found.bridge.reconstructed == D("43031.25")
        assert found.status is ReconciliationStatus.UNEXPLAINED

    def test_with_no_declarations_more_tax_than_the_services_owe_is_ordinarily_the_goods(self):
        ctx = case(returned=_box(tax="124158.38"), reverse_charge=[_service()])
        found = _result(ctx, ReconciliationKind.REVERSE_CHARGE_TAX_VS_RETURN)
        assert found.status is ReconciliationStatus.EXPLAINED
        assert found.notes

    def test_a_box_stating_what_both_owe_agrees(self):
        ctx = case(returned=_box(tax="124158.38"), reverse_charge=[_service()], declarations=[_deferred()])
        found = _result(ctx, ReconciliationKind.REVERSE_CHARGE_TAX_VS_RETURN)
        assert found.status is ReconciliationStatus.MATCHED

    def test_each_line_is_taxed_at_the_rate_in_force_on_its_date(self):
        """The rate moved, and the period's rate applied to all of a listing
        spanning the change would tax earlier supplies at a rate not yet in
        force."""
        lines = [
            _service("1000.00", when=date(2020, 1, 15), row_number=2),
            _service("1000.00", when=date(2021, 1, 15), row_number=3),
        ]
        ctx = case(returned=_box(amount="2000.00", tax="200.00"), reverse_charge=lines)
        found = _result(ctx, ReconciliationKind.REVERSE_CHARGE_TAX_VS_RETURN)
        assert found.bridge.reconstructed == D("200.00")  # 50.00 at 5% + 150.00 at 15%
        assert [r["rate"] for r in found.bridge.position["rows"]] == ["5.00%", "15.00%"]

    def test_an_undated_line_takes_the_period_s_rate_and_says_so(self):
        ctx = case(
            returned=_box(amount="1000.00", tax="150.00"), reverse_charge=[_service("1000.00", when=None)]
        )
        found = _result(ctx, ReconciliationKind.REVERSE_CHARGE_TAX_VS_RETURN)
        assert found.bridge.reconstructed == D("150.00")
        assert "1 undated" in found.bridge.reconstructed_source

    def test_the_supplier_s_rate_on_the_line_is_never_the_rate(self):
        """A reverse-charged line states the supplier's rate, which is nil."""
        ctx = case(returned=_box(), reverse_charge=[_service()])
        found = _result(ctx, ReconciliationKind.REVERSE_CHARGE_TAX_VS_RETURN)
        assert found.bridge.position["rows"][0]["rate"] == "15.00%"

    def test_it_claims_nothing_about_what_may_be_deducted(self):
        from app.rules.recon_catalogue import spec_for

        spec = spec_for(ReconciliationKind.REVERSE_CHARGE_TAX_VS_RETURN)
        assert "nothing here assumes it" in spec.means


class TestThePositionIsKept:
    async def test_it_is_stored_with_the_round(self):
        import uuid

        from app.investigation.models import InvestigationRound, Reconciliation
        from app.investigation.reconciliation import persist_bridges

        class Session:
            def __init__(self):
                self.added = []

            def add(self, record):
                self.added.append(record)

            async def flush(self):
                for record in self.added:
                    if getattr(record, "id", None) is None:
                        record.id = uuid.uuid4()

        session = Session()
        ctx = case(returned=_box(), reverse_charge=[_service()], declarations=[_deferred()])
        await persist_bridges(session, InvestigationRound(id=uuid.uuid4()), run(ctx))
        stored = {r.kind: r for r in session.added if isinstance(r, Reconciliation)}
        position = stored[ReconciliationKind.REVERSE_CHARGE_TAX_VS_RETURN].position
        assert [r["tax"] for r in position["rows"]] == ["43031.25", "81127.13"]
