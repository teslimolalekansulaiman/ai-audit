"""Each customs declaration, looked for among the purchases that should record it.

The comparison this replaces put the whole purchase register against the
declarations' total. A register holds what was bought at home as well, so it
stood above the declarations on every case: a register of home purchases in
the hundreds of millions against one declaration read as a difference "in the
direction that is not a question", and a declaration nobody had recorded at all
sat inside that figure where nobody could see it.

Now a declaration is looked for among the purchases from suppliers the auditor
agreed sell goods from abroad - tied by a number both files state or by the
same value, and nothing else. What is not tied is said as one of three things:
import purchases are left that could be its record, suppliers nobody placed
could hold it, or there is no purchase record at all - and only the last is a
residual. The register's total stands in only until a supplier is agreed, and
says so.

Every case here is synthetic: a kind of gap, built from the fixtures.
"""

from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

import app.rules.recon_bridges  # noqa: F401 - registers the builders
from app.ai.criteria import Label
from app.investigation.enums import ReconciliationKind, ReconciliationStatus
from app.investigation.questions import IMPORT_SUPPLIER_QUESTION_KEY as KEY
from app.investigation.receipts import fingerprint
from app.rules.import_matching import Found, match, numbers_in, reference
from app.rules.recon_catalogue import CATALOGUE
from app.rules.recon_runner import run

from .spec_fixtures import case, declaration, row, vat_return

D = Decimal
SPEC = next(spec for spec in CATALOGUE if spec.kind is ReconciliationKind.IMPORTS_VS_PURCHASES)

ABROAD = "Lindqvist Maskin AB"
AT_HOME = "Eastern Province Contracting"


def _read(label: Label, *, confirmed: bool = True) -> SimpleNamespace:
    return SimpleNamespace(label=label, confirmed=confirmed)


def _agreed(**labels: Label) -> dict:
    """Readings an auditor agreed, by supplier name."""
    return {KEY: {fingerprint(name.replace("_", " ")): _read(label) for name, label in labels.items()}}


def _home(number: str = "LOC-1", amount: str = "80000.00", **kwargs):
    """A purchase from a supplier at home, charging VAT."""
    defaults = dict(
        counterparty_name=AT_HOME,
        amount_excl_vat=D(amount),
        vat_charged=(D(amount) * D("0.15")).quantize(D("0.01")),
        description="Site works",
    )
    defaults.update(kwargs)
    return row(number, **defaults)


def _abroad(number: str, amount: str, day: date, **kwargs):
    """A purchase from a supplier abroad, charging no VAT on the invoice."""
    defaults = dict(
        counterparty_name=ABROAD,
        counterparty_tax_id=None,
        counterparty_country="Sweden",
        invoice_currency="EUR",
        amount_excl_vat=D(amount),
        vat_charged=D("0.00"),
        total_incl_vat=D(amount),
        invoice_date=day,
        description="Machine parts",
    )
    defaults.update(kwargs)
    return row(number, **defaults)


def _deferred(number: str, value: str, day: date, **kwargs):
    """A declaration on which the border collected nothing, with the VAT it says was due."""
    defaults = dict(
        customs_value=D(value),
        import_vat=D("0.00"),
        expected_vat=(D(value) * D("0.15")).quantize(D("0.01")),
        declaration_date=day,
        description="Goods",
    )
    defaults.update(kwargs)
    return declaration(number, **defaults)


def _imports_card(ctx):
    [result] = run(ctx, (SPEC,))
    return result


def _readings(**extra: Label) -> dict:
    labels = {AT_HOME: Label.NOT_ENGAGED, **{name.replace("_", " "): label for name, label in extra.items()}}
    return {KEY: {fingerprint(name): _read(label) for name, label in labels.items()}}


class TestADeclarationWithNoPurchaseRecord:
    """Records holding no import at all: every declaration on the case is unrecorded."""

    def test_it_is_the_residual_and_the_question(self):
        ctx = case(
            purchases=[_home("LOC-1"), _home("LOC-2", "40000.00")],
            declarations=[_deferred("BD-500100", "64000.00", date(2025, 2, 11))],
            readings=_readings(),
        )
        found = _imports_card(ctx)

        assert found.status is ReconciliationStatus.UNEXPLAINED
        assert found.bridge.declared == D("64000.00")
        assert found.bridge.reconstructed == D("0.00")
        assert found.bridge.unexplained == D("64000.00")
        assert found.bridge.references == ("BD-500100",)

    def test_it_says_which_declaration_with_its_value_and_its_tax(self):
        ctx = case(
            purchases=[_home("LOC-1"), _home("LOC-2", "40000.00")],
            declarations=[_deferred("BD-500100", "64000.00", date(2025, 2, 11))],
            readings=_readings(),
        )
        reading = _imports_card(ctx).bridge.position["reading"]

        assert "0 of the 2 line(s) on the purchase records" in reading
        assert "0 of 2 on the purchase register" in reading
        assert "Every line is placed" in reading
        assert (
            "Declaration BD-500100, cleared 2025-02-11, at 64,000.00 with 9,600.00 of VAT due and "
            "deferred to the return, has no purchase record."
        ) in reading

    def test_the_rows_say_how_each_was_found(self):
        ctx = case(
            purchases=[_home()],
            declarations=[
                _deferred("BD-500100", "64000.00", date(2025, 2, 11)),
                _deferred("BD-500101", "6000.00", date(2025, 2, 20)),
            ],
            readings=_readings(),
        )
        position = _imports_card(ctx).bridge.position

        assert position["counts"] == "declarations"
        assert position["rows"] == [
            {"label": "No purchase record", "lines": 2, "base": "70000.00", "tax": "10500.00"}
        ]
        listed = position["matching"]["declarations"]
        assert [entry["found"] for entry in listed] == ["NO_RECORD", "NO_RECORD"]
        assert listed[0]["deferred"] is True and listed[0]["vat_due"] == "9600.00"

    def test_every_purchase_file_is_looked_in_not_the_register_alone(self):
        """An import recorded on a listing beside the register is recorded."""
        listed = _abroad("RC-7001", "64000.00", date(2025, 2, 1), description="BD-500100 machine")
        ctx = case(
            purchases=[_home()],
            reverse_charge=[listed],
            declarations=[_deferred("BD-500100", "64000.00", date(2025, 2, 11))],
            readings=_readings(**{ABROAD: Label.ENGAGES}),
        )
        found = _imports_card(ctx)

        assert found.status is ReconciliationStatus.MATCHED
        [traced] = found.bridge.position["matching"]["declarations"]
        assert traced["found"] == "BY_REFERENCE"
        assert traced["purchases"][0]["file"] == "the reverse-charge purchases listing"


class TestTiedByWhatBothFilesState:
    def test_the_declaration_s_number_on_the_purchase(self):
        ctx = case(
            purchases=[_abroad("CI-31", "41000.00", date(2025, 1, 5), description="Press, bayan 7700412")],
            declarations=[_deferred("7700412", "45500.00", date(2025, 1, 19))],
            readings=_readings(**{ABROAD: Label.ENGAGES}),
        )
        found = _imports_card(ctx)

        assert found.status is ReconciliationStatus.MATCHED
        assert match(ctx, ctx.imports()).declarations[0].found is Found.BY_REFERENCE

    def test_the_purchase_s_invoice_number_on_the_declaration_whatever_its_punctuation(self):
        ctx = case(
            purchases=[_abroad("SE/2025/0417", "41000.00", date(2025, 1, 5))],
            declarations=[
                _deferred("7700412", "45500.00", date(2025, 1, 19), description="Invoice SE-2025-0417")
            ],
            readings=_readings(**{ABROAD: Label.ENGAGES}),
        )
        assert match(ctx, ctx.imports()).declarations[0].found is Found.BY_REFERENCE

    def test_a_short_number_ties_nothing(self):
        """Four characters appear by coincidence in dates and quantities."""
        assert reference("4417") is None
        assert reference("AB-12") is None, "a number needs five characters once its punctuation is gone"
        assert reference("SE/2025/0417") == "se20250417"
        assert "7700412" in numbers_in(["bayan 7700412, 3 crates"])

    def test_the_same_value_nearest_in_date(self):
        ctx = case(
            purchases=[
                _abroad("CI-40", "30000.00", date(2025, 1, 2)),
                _abroad("CI-41", "30000.00", date(2025, 3, 2)),
            ],
            declarations=[_deferred("7700500", "30000.40", date(2025, 3, 9))],
            readings=_readings(**{ABROAD: Label.ENGAGES}),
        )
        [traced] = match(ctx, ctx.imports()).declarations

        assert traced.found is Found.BY_VALUE
        assert traced.purchases[0].reference == "CI-41"


class TestWhatIsNotTiedIsNotConcluded:
    def test_an_import_purchase_left_holds_the_declaration_open(self):
        """Nothing pairs a seventy-thousand riyal shipment with a twelve hundred riyal
        invoice because they are close in date. Both are listed; neither is called
        unrecorded."""
        ctx = case(
            purchases=[_abroad("CI-50", "1200.00", date(2025, 3, 20))],
            declarations=[_deferred("7700600", "70000.00", date(2025, 3, 25))],
            readings=_readings(**{ABROAD: Label.ENGAGES}),
        )
        found = _imports_card(ctx)

        assert found.status is ReconciliationStatus.NOT_COMPARABLE
        assert "not tied to these declarations" in found.blocked.says
        [traced] = found.bridge.position["matching"]["declarations"]
        assert traced["found"] == "NOT_TIED"
        assert [p["reference"] for p in traced["purchases"]] == ["CI-50"], "listed beside it, not paired"
        assert found.bridge.uncertain == D("70000.00")

    def test_a_supplier_nobody_placed_holds_it_open_until_placed(self):
        ctx = case(
            purchases=[_home(), _home("LOC-2", counterparty_name="Unplaced Supplier")],
            declarations=[_deferred("7700700", "64000.00", date(2025, 2, 11))],
            readings=_readings(),
        )
        found = _imports_card(ctx)

        assert found.status is ReconciliationStatus.NOT_COMPARABLE
        assert "Place the suppliers" in found.blocked.says
        assert match(ctx, ctx.imports()).declarations[0].found is Found.NOT_YET

    def test_a_line_naming_no_supplier_could_be_the_record_too(self):
        ctx = case(
            purchases=[_home(), _home("LOC-2", counterparty_name=None, counterparty_tax_id=None)],
            declarations=[_deferred("7700800", "64000.00", date(2025, 2, 11))],
            readings=_readings(),
        )
        assert match(ctx, ctx.imports()).declarations[0].found is Found.NOT_YET


class TestTheOtherWay:
    def test_an_import_purchase_no_declaration_was_found_for_is_reported_and_not_netted(self):
        ctx = case(
            purchases=[
                _abroad("CI-60", "30000.00", date(2025, 1, 2), description="bayan 7700900"),
                _abroad("CI-61", "12500.00", date(2025, 3, 2)),
            ],
            declarations=[_deferred("7700900", "33000.00", date(2025, 1, 15))],
            readings=_readings(**{ABROAD: Label.ENGAGES}),
        )
        found = _imports_card(ctx)

        assert found.status is ReconciliationStatus.MATCHED, "the other way is reported, not netted"
        matching = found.bridge.position["matching"]
        assert matching["unrecorded"] is True
        assert [p["reference"] for p in matching["untied"]] == ["CI-61"]
        assert (
            "The other way: 1 import purchase(s) at 12,500.00 have no declaration on the case."
            in (found.bridge.position["reading"])
        )

    def test_while_a_declaration_is_open_the_purchases_left_are_not_called_unrecorded(self):
        ctx = case(
            purchases=[_abroad("CI-70", "1200.00", date(2025, 3, 20))],
            declarations=[_deferred("7701000", "70000.00", date(2025, 3, 25))],
            readings=_readings(**{ABROAD: Label.ENGAGES}),
        )
        assert _imports_card(ctx).bridge.position["matching"]["unrecorded"] is False


class TestUntilASupplierIsAgreed:
    """The register's total stands in, says why, and shows what the proposals would."""

    def _case(self, **kwargs):
        return case(
            purchases=[_home("LOC-1", "900000.00"), _home("LOC-2", "400000.00")],
            declarations=[_deferred("7701100", "64000.00", date(2025, 2, 11))],
            **kwargs,
        )

    def test_the_total_stands_in_and_is_not_a_question_this_way(self):
        found = _imports_card(self._case())

        assert found.status is ReconciliationStatus.EXPLAINED
        assert found.bridge.declared == D("1300000.00")
        assert "bought at home" in found.notes[0]
        assert "matching" not in found.bridge.position
        assert "none of the 1 supplier(s)" in found.bridge.position["matching_held"]["says"]

    def test_the_proposals_are_shown_and_conclude_nothing(self):
        ctx = self._case()
        ctx.proposed_readings = {KEY: {fingerprint(AT_HOME): _read(Label.NOT_ENGAGED, confirmed=False)}}
        found = _imports_card(ctx)

        assert found.status is ReconciliationStatus.EXPLAINED, "a proposal decided nothing"
        proposals = found.bridge.position["matching_held"]["on_proposals"]
        assert proposals["no_record"] == 1 and proposals["no_record_value"] == "64000.00"
        assert "not yet agreed" in proposals["basis"]
        assert found.rested_on == (), "drawing on the proposals left a mark on the result"

    def test_an_answer_about_a_supplier_this_case_does_not_carry_changes_nothing(self):
        """Readings are kept for the taxpayer and read on every case; one about a
        supplier on an earlier case is not an answer about this one's."""
        found = _imports_card(self._case(readings=_agreed(Some_Other_Supplier=Label.NOT_ENGAGED)))
        assert "matching_held" in found.bridge.position

    def test_on_the_auditor_s_decision_to_proceed_on_proposals_it_matches_and_says_so(self):
        ctx = self._case(readings={KEY: {fingerprint(AT_HOME): _read(Label.NOT_ENGAGED, confirmed=False)}})
        ctx.on_proposals = True
        found = _imports_card(ctx)

        assert found.status is ReconciliationStatus.UNEXPLAINED
        assert "not yet agreed" in found.bridge.position["matching"]["basis"]
        assert found.rested_on, "the figure rests on a reading nobody agreed, and says so"


class TestOneCauseOneIssue:
    """A deferred import missing from box 9 and from the purchase records is one
    import nobody accounted for. One issue, named for the box - and the same one
    the round before the suppliers were agreed raised, not a new one."""

    def test_the_box_leads_and_the_purchase_records_are_its_evidence(self):
        from app.domain.money import MaterialityPolicy
        from app.investigation.flags import consolidate_residuals

        services = row(
            "SV-1",
            counterparty_name="Overseas Advisory Ltd",
            counterparty_country="United Kingdom",
            amount_excl_vat=D("10000.00"),
            vat_charged=D("0.00"),
            total_incl_vat=D("10000.00"),
            description="Advisory services",
        )
        ctx = case(
            purchases=[_home()],
            reverse_charge=[services],
            declarations=[_deferred("7701200", "60000.00", date(2025, 2, 11))],
            returned=vat_return(amounts={"imports_reverse_charge": D("10000.00")}),
            readings=_readings(Overseas_Advisory_Ltd=Label.NOT_ENGAGED),
        )
        results = run(ctx)
        imports = next(r for r in results if r.kind is ReconciliationKind.IMPORTS_VS_PURCHASES)
        assert imports.status is ReconciliationStatus.UNEXPLAINED
        assert imports.bridge.unexplained == D("60000.00")

        [issue] = [
            flag
            for flag in consolidate_residuals(results, raised=[], materiality=MaterialityPolicy())
            if flag.amount_affected == D("60000.00")
        ]
        assert issue.definition.code == "RECON-REVERSE_CHARGE_BOX_VS_SOURCES"
        assert any("purchases that record them" in said for said in issue.evidence)


class TestWhatTheInvestigatorIsTold:
    def test_the_matching_s_own_sentence(self):
        from app.ai.context import _reconciliation_sentence

        record = SimpleNamespace(
            label="Import declarations against the purchase records",
            status=ReconciliationStatus.UNEXPLAINED,
            declared=D("64000.00"),
            reconstructed=D("0.00"),
            unexplained=D("64000.00"),
            explained=D("0.00"),
            note="",
            position={
                "matching": {"declarations": []},
                "reading": "Declaration BD-1 has no purchase record.",
            },
        )
        said = _reconciliation_sentence(record)
        assert said.endswith("Declaration BD-1 has no purchase record.")

    @pytest.mark.parametrize("proposed", [True, False])
    def test_the_stand_in_says_why_and_what_the_proposals_would_show(self, proposed):
        from app.ai.context import _reconciliation_sentence

        held = {"says": "None of the suppliers has been agreed yet."}
        if proposed:
            held["on_proposals"] = {"reading": "Declaration BD-1 would have no purchase record."}
        record = SimpleNamespace(
            label="Import declarations against the purchase records",
            status=ReconciliationStatus.EXPLAINED,
            declared=D("1300000.00"),
            reconstructed=D("64000.00"),
            unexplained=D("1236000.00"),
            explained=D("0.00"),
            note="A purchase register above the declarations holds what was bought at home as well.",
            position={"matching_held": held},
        )
        said = _reconciliation_sentence(record)
        assert "in the direction that is not a question" in said
        assert "None of the suppliers has been agreed yet." in said
        assert ("would have no purchase record" in said) is proposed
        if proposed:
            assert "concludes nothing" in said
