"""The tax the border expected.

A project company's pack carried the authority's customs VAT extract: per
declaration, the VAT that was due and the VAT that was collected, a Gregorian
and a Hijri date - and no value. It could not be read. The value was required
and nothing supplied it, the declaration column was headed "DEC TN Number",
and the classifier filed the sheet as the taxpayer's own list of imports.

The one declaration on it had VAT of 81,127.13 due and nothing collected: an
import deferred to the return, whose tax belongs in box 9 and was not there.

Now the extract is read. The value is derived - the VAT due at the standard
rate in force on the declaration's date - and marked as derived wherever it
is used; a declaration with nothing due gets no derived value, because a nil
tax says nothing about a value; and nothing collected is read as a deferral
only where something was due.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from io import BytesIO

from openpyxl import Workbook

from app.domain.documents import DocumentKind
from app.ingest.classify import classify_workbook
from app.ingest.customs import parse_import_register
from app.investigation.enums import DatasetKind, ReconciliationKind, RuleStatus
from app.rules import recon_bridges  # noqa: F401 - registers the builders
from app.rules.recon_bridges import _regimes, imports_deferred_vs_return

from .spec_fixtures import case, declaration, import_register, vat_return

D = Decimal

HEADERS = [
    "DEC TN Number",
    "DEC Type code",
    "Import Name",
    "Currency",
    "Hijri Paydate",
    "Gregorian Date",
    "VAT Amount",
    "Total Expected VAT amount",
]
EXTRACT = [
    HEADERS,
    ["221133", " 1", "AA Company", "SAR", "1446-12-21", datetime(2025, 6, 16), 0, 81127.13],
    ["221134", " 1", "AA Company", "SAR", "1446-12-25", datetime(2025, 6, 20), 1500, 1500],
    ["221135", " 1", "AA Company", "SAR", "1446-12-28", datetime(2025, 6, 23), 0, 0],
]


def _book(rows, title="Imports") -> bytes:
    book = Workbook()
    book.remove(book.active)
    sheet = book.create_sheet(title)
    for row in rows:
        sheet.append(row)
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()


class TestTheExtractIsRead:
    def setup_method(self):
        self.parsed = parse_import_register(_book(EXTRACT), "Imports")

    def test_it_parses(self):
        assert self.parsed.error is None
        assert [d.declaration_number for d in self.parsed.declarations] == ["221133", "221134", "221135"]

    def test_the_value_is_the_tax_due_at_the_standard_rate_and_says_so(self):
        first = self.parsed.declarations[0]
        assert first.expected_vat == D("81127.13")
        assert first.customs_value == D("540847.53")
        assert first.value_derived

    def test_nothing_due_derives_no_value(self):
        nothing = self.parsed.declarations[2]
        assert nothing.customs_value is None
        assert not nothing.value_derived

    def test_the_value_column_is_still_reported_absent(self):
        assert "customs_value" in self.parsed.missing_fields

    def test_the_hijri_column_is_not_offered_as_the_gregorian_date(self):
        binding = self.parsed.mapping.by_field()["declaration_date"]
        assert binding.header == "Gregorian Date"
        assert all(c.header != "Hijri Paydate" for c in binding.candidates)

    def test_a_stated_value_is_never_overwritten(self):
        stated = [[*HEADERS, "Customs Value"], [*EXTRACT[1], 600000]]
        parsed = parse_import_register(_book(stated), "Imports")
        assert parsed.declarations[0].customs_value == D("600000.00")
        assert not parsed.declarations[0].value_derived


class TestItIsFiledAsTheBorder_sRecord:
    def test_the_classifier_reads_it_as_customs(self):
        [sheet] = classify_workbook(_book(EXTRACT))
        assert sheet.kind is DocumentKind.CUSTOMS_IMPORT


class TestTheRegimes:
    def _register(self):
        return import_register(
            [
                declaration(
                    "D-1",
                    import_vat=D("0"),
                    expected_vat=D("81127.13"),
                    customs_value=D("540847.53"),
                    value_derived=True,
                    declaration_date=date(2025, 6, 16),
                ),
                declaration(
                    "D-2",
                    import_vat=D("1500"),
                    expected_vat=D("1500"),
                    customs_value=D("10000"),
                    declaration_date=date(2025, 6, 20),
                ),
                declaration(
                    "D-3",
                    import_vat=D("0"),
                    expected_vat=D("0"),
                    customs_value=D("7000"),
                    declaration_date=date(2025, 6, 23),
                ),
            ]
        )

    def test_collected_nothing_is_deferred_only_where_something_was_due(self):
        paid, deferred = _regimes(self._register())
        assert (paid.lines, deferred.lines) == (1, 1)
        assert deferred.value == D("540847.53")

    def test_without_the_figure_due_nothing_collected_is_still_deferred(self):
        """The old reading, for a register that does not say what was due."""
        register = import_register([declaration("D-9", import_vat=D("0"), customs_value=D("5000"))])
        assert _regimes(register)[1].lines == 1

    def test_the_comparison_says_its_value_was_derived(self):
        ctx = case(
            declarations=self._register(), returned=vat_return(amounts={"imports_reverse_charge": D("0")})
        )
        bridge = imports_deferred_vs_return(ctx)
        assert bridge.reconstructed == D("540847.53")
        assert "derived from the VAT due at the standard rate" in bridge.reconstructed_source
        assert ReconciliationKind.IMPORTS_DEFERRED_VS_RETURN is bridge.kind
        assert ctx.imports() is not None and ctx.imports().kind is DatasetKind.CUSTOMS_IMPORT


def _outcome(ctx, code):
    from app.rules.registry import all_rules, execute

    [found] = [e.outcome for e in execute(ctx, rules=[r for r in all_rules() if r.spec.code == code])]
    return found


class TestTheBorderChecksReadTheExtractToo:
    """The regimes were read from what was due; the border checks were not.

    The VAT floor compared the VAT collected with the standard rate on the
    value, and on the extract the value is the VAT due divided by that rate - so
    it reported the deferral itself, 81,127.13, as tax short at the border. And
    the population of declarations carrying no VAT counted the deferred import
    among those supporting no input tax, which is the one thing it is not.
    """

    def test_a_value_derived_from_the_tax_does_not_test_the_tax(self):
        line = declaration(
            "D-1",
            import_vat=D("0"),
            expected_vat=D("81127.13"),
            customs_value=D("540847.53"),
            value_derived=True,
        )
        outcome = _outcome(case(declarations=import_register([line])), "IMP-VAT-001")
        assert outcome.status is RuleStatus.NOT_RUN
        assert "derived from the VAT due" in outcome.skipped_reason

    def test_a_deferred_import_is_tested_on_what_was_due(self):
        line = declaration("D-2", import_vat=D("0"), expected_vat=D("1500"), customs_value=D("10000"))
        outcome = _outcome(case(declarations=import_register([line])), "IMP-VAT-001")
        assert outcome.status is RuleStatus.PASSED, outcome.summary

    def test_tax_due_below_the_rate_is_still_short(self):
        line = declaration("D-3", import_vat=D("0"), expected_vat=D("1000"), customs_value=D("10000"))
        outcome = _outcome(case(declarations=import_register([line])), "IMP-VAT-001")
        assert outcome.status is RuleStatus.EXCEPTION
        assert outcome.vat_impact == D("500.00")
        assert outcome.exceptions[0].computed["vat_due_stated"] == "1000"

    def test_without_the_figure_due_nothing_collected_is_short_as_before(self):
        line = declaration("D-4", import_vat=D("0"), customs_value=D("10000"))
        outcome = _outcome(case(declarations=import_register([line])), "IMP-VAT-001")
        assert outcome.status is RuleStatus.EXCEPTION

    def test_a_deferred_import_is_not_a_declaration_carrying_no_tax(self):
        deferred = declaration("D-5", import_vat=D("0"), expected_vat=D("1500"), customs_value=D("10000"))
        outcome = _outcome(case(declarations=import_register([deferred])), "IMP-ZRO-001")
        assert outcome.status is RuleStatus.PASSED
        assert "deferred to the return" in outcome.summary

    def test_one_with_nothing_due_still_is(self):
        lines = [
            declaration("D-6", import_vat=D("0"), expected_vat=D("1500"), customs_value=D("10000")),
            declaration("D-7", import_vat=D("0"), expected_vat=D("0"), customs_value=D("7000")),
        ]
        outcome = _outcome(case(declarations=import_register(lines)), "IMP-ZRO-001")
        assert outcome.status is RuleStatus.WARNING
        assert [e.reference for e in outcome.exceptions] == [lines[1].reference]
        assert outcome.metrics["deferred_to_the_return"] == "1"

    def test_a_deferred_import_is_not_set_against_the_customs_box(self):
        """Box 8 is tax paid at customs; a deferral belongs to box 9."""
        lines = [
            declaration("D-8", import_vat=D("0"), expected_vat=D("1500"), customs_value=D("10000")),
            declaration("D-9", import_vat=D("300"), expected_vat=D("300"), customs_value=D("2000")),
        ]
        returned = vat_return(
            amounts={"imports_vat_at_customs": D("2000")}, vats={"imports_vat_at_customs": D("300")}
        )
        outcome = _outcome(case(declarations=import_register(lines), returned=returned), "IMP-REC-001")
        assert outcome.status is RuleStatus.PASSED, outcome.summary
        assert outcome.metrics["set_apart_deferred"] == "1"
        assert "1 deferred to the return, compared with the reverse-charge box instead" in outcome.summary
