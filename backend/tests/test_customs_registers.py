"""Customs declarations, both directions: reading them, and what may be claimed.

Two halves. The first is the parse, and what matters there is that the file is
read by its headers in whatever language they were written and that both kinds
of structural difference are reported - a column the schema expected and this
export does not carry, and a column this export carries that no check reads.
The second is the rules, where what matters is that a register with no VAT
column reports that it could not test the VAT rather than that none was paid.

The two directions come off the same customs system and are read by one
implementation, so the tests that would only restate that are not repeated. What
is tested twice is what actually differs: which return box each is put beside,
and the fact that only an import is charged duty and VAT.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.domain.documents import DocumentKind
from app.ingest.canonical import EXPORT_FIELDS, IMPORT_FIELDS, schema_for
from app.ingest.classify import classify_sheet
from app.ingest.customs import parse_export_register, parse_import_register
from app.ingest.workbook import read_sheet
from app.investigation.enums import RuleCategory, RuleStatus
from app.rules.coverage import FieldState, coverage
from app.rules.registry import execute, get_rule

from .spec_fixtures import case, context, declaration, export_register, import_register


def _csv(text: str) -> bytes:
    return text.strip().encode()


#: Headers as a declaration system publishes them in Arabic, in the order it
#: publishes them. Written out once here rather than reached for by any rule:
#: this is a file the parser must cope with, not a layout it may assume.
_ARABIC_HEADERS = (
    "اسم المستورد/المصدر",
    "الرقم المبدئي",
    "رقم البيان",
    "دولة المقصد",
    "وصف الصنف في الفاتورة",
    "الوزن القائم",
    "الوزن الصافي",
    "القيمة بالريال",
)
ARABIC = (
    ",".join(_ARABIC_HEADERS)
    + """
AAA,300,500,السعودية,ضاغط هواء,1300,1280,4
AAA,301,501,السعودية,الة صنع أكياس القطع علي البارد,1300,1300,38367
AAA,302,502,السعودية,الة لحام سفلي بأربعة خطوط مع مثقب,1600,1600,195671
"""
)

ENGLISH = """
Declaration No,Import Date,Importer,Customs Value,Duty,Import VAT
BAY-1,2025-02-03,Widgets Co,100000,5000,15750
BAY-2,2025-02-11,Widgets Co,50000,0,7500
"""


def _outcome(ctx, code: str):
    rule = get_rule(code)
    assert rule is not None, f"{code} is not registered"
    return execute(ctx, [rule])[0].outcome


class TestReadingTheFile:
    def test_an_arabic_declaration_register_is_read_by_its_headers(self):
        parsed = parse_import_register(_csv(ARABIC))
        assert parsed.error is None
        assert parsed.declaration_count == 3
        assert parsed.total_value == Decimal("234042.00")
        assert [line.declaration_number for line in parsed.declarations] == ["500", "501", "502"]
        assert parsed.declarations[0].trader_name == "AAA"
        assert parsed.declarations[0].gross_weight == Decimal("1300")

    def test_the_same_register_in_english_reads_the_same_way(self):
        """Nothing is bound by position, so a different language and a different
        column order produce the same records."""
        parsed = parse_import_register(_csv(ENGLISH))
        assert parsed.error is None
        assert [line.declaration_number for line in parsed.declarations] == ["BAY-1", "BAY-2"]
        assert parsed.total_value == Decimal("150000.00")
        assert parsed.total_vat == Decimal("23250.00")
        assert parsed.total_duty == Decimal("5000.00")
        assert parsed.period == (
            parsed.declarations[0].declaration_date,
            parsed.declarations[-1].declaration_date,
        )

    def test_a_weight_keeps_the_precision_the_file_stated(self):
        """A weight is a quantity, not money. Quantising it to two places would
        state something about the consignment that the file did not."""
        parsed = parse_import_register(
            _csv("""
Declaration No,Customs Value,Gross Weight,Net Weight
BAY-1,100,1300.5005,1280.25
""")
        )
        assert parsed.declarations[0].gross_weight == Decimal("1300.5005")

    def test_a_summary_line_is_not_read_as_a_declaration(self):
        parsed = parse_import_register(
            _csv("""
Declaration No,Customs Value,Import VAT
BAY-1,100,15
Total,100,15
""")
        )
        assert parsed.declaration_count == 1
        assert parsed.skipped and "summary" in parsed.skipped[0].reason.lower()

    def test_a_sheet_of_declarations_is_recognised_as_one(self):
        _, rows = read_sheet(_csv(ARABIC))
        found = classify_sheet("IMPORT ZATCA", rows)
        assert found.kind is DocumentKind.CUSTOMS_IMPORT
        assert found.confident


class TestStructuralDifferencesAreReported:
    """Both directions, because either one means this file is not the shape the
    engine assumes and only the two together say how it differs."""

    def test_a_column_the_schema_expected_and_the_file_omits_is_named(self):
        parsed = parse_import_register(_csv(ARABIC))
        assert "import_vat" in parsed.missing_fields
        assert "customs_duty" in parsed.missing_fields
        assert "declaration_date" in parsed.missing_fields

    def test_a_column_the_file_carries_and_nothing_reads_is_named(self):
        parsed = parse_import_register(
            _csv("""
Declaration No,Customs Value,Import VAT,Broker Reference,Container
BAY-1,100000,15000,BRK-9,CONT-1
""")
        )
        assert parsed.unmapped_columns == ["Broker Reference", "Container"]

    def test_a_file_matching_the_schema_reports_no_difference_either_way(self):
        header = (
            "Declaration No,Provisional No,Import Date,Hijri Date,Importer,Importer VAT Number,"
            "Country of Origin,Country of Destination,Goods Description,HS Code,"
            "Invoice Quantity,Invoice Currency,Gross Weight,Net Weight,Customs Value,Duty,Import VAT"
        )
        line = (
            "BAY-1,300,2025-02-03,1446/08/04,Widgets Co,300000000000003,DE,SA,"
            "Machine,8477.10,25,SAR,1300,1280,100000,0,15000"
        )
        parsed = parse_import_register(_csv(f"{header}\n{line}"))
        assert parsed.error is None
        assert parsed.missing_fields == []
        assert parsed.unmapped_columns == []

    def test_the_structure_check_reports_both_and_blames_neither_on_the_taxpayer(self):
        ctx = case(
            declarations=import_register(
                [declaration()], missing=["import_vat"], unmapped=["Broker Reference"]
            )
        )
        outcome = _outcome(ctx, "IMP-STR-001")
        assert outcome.status is RuleStatus.WARNING
        assert "import vat" in outcome.summary
        assert "Broker Reference" in outcome.summary
        assert {record.reference for record in outcome.exceptions} == {
            "Missing column: import vat",
            "Column not read: Broker Reference",
        }

    def test_a_file_that_matches_the_schema_passes_the_structure_check(self):
        outcome = _outcome(case(declarations=[declaration()]), "IMP-STR-001")
        assert outcome.status is RuleStatus.PASSED

    def test_the_coverage_report_names_the_columns_no_check_reads(self):
        ctx = case(
            declarations=import_register(
                [declaration(import_vat=None)], missing=["import_vat"], unmapped=["Broker Reference"]
            )
        )
        found = coverage(ctx, [DocumentKind.CUSTOMS_IMPORT])
        assert len(found) == 1
        report = found[0]
        assert report.extra_columns == ("Broker Reference",)
        assert "Broker Reference" in report.headline()
        states = {field.name: field.state for field in report.fields}
        assert states["import_vat"] is FieldState.ABSENT
        assert states["customs_value"] is FieldState.COMPLETE


class TestWhatTheRulesMayClaim:
    def test_a_register_with_no_vat_column_does_not_report_that_none_was_paid(self):
        """The whole point of the schema declaring a field the file omits."""
        ctx = case(declarations=[declaration(import_vat=None)])
        outcome = _outcome(ctx, "IMP-VAT-001")
        assert outcome.status is RuleStatus.NOT_RUN
        assert outcome.skipped_reason

    def test_vat_below_the_rate_on_the_value_alone_is_an_exception(self):
        ctx = case(
            declarations=[declaration(customs_value=Decimal("10000.00"), import_vat=Decimal("900.00"))]
        )
        outcome = _outcome(ctx, "IMP-VAT-001")
        assert outcome.status is RuleStatus.EXCEPTION
        assert outcome.exceptions[0].vat_impact == Decimal("600.00")

    def test_vat_above_the_rate_on_the_value_is_not(self):
        """Duty and charges raise the base and the register may not carry them,
        so more tax than the value alone implies is not evidence of anything."""
        ctx = case(declarations=[declaration(import_vat=Decimal("1800.00"))])
        assert _outcome(ctx, "IMP-VAT-001").status is RuleStatus.PASSED

    def test_a_declaration_repeated_with_the_same_value_is_reported(self):
        ctx = case(declarations=[declaration(), declaration(row_number=3)])
        outcome = _outcome(ctx, "IMP-DUP-001")
        assert outcome.status is RuleStatus.EXCEPTION
        assert outcome.exceptions[0].amount == Decimal("10000.00")

    def test_an_itemised_declaration_is_not_a_duplicate(self):
        """A declaration listing its goods repeats its number down several
        lines, and those lines differ. Flagging that would fire on every
        itemised customs export ever produced."""
        ctx = case(
            declarations=[
                declaration(customs_value=Decimal("10000.00")),
                declaration(row_number=3, customs_value=Decimal("2500.00")),
            ]
        )
        assert _outcome(ctx, "IMP-DUP-001").status is RuleStatus.PASSED

    def test_a_net_weight_above_its_gross_weight_is_reported_as_impossible(self):
        ctx = case(declarations=[declaration(gross_weight=Decimal("100"), net_weight=Decimal("120"))])
        outcome = _outcome(ctx, "IMP-WGT-001")
        assert outcome.status is RuleStatus.WARNING

    def test_weights_that_are_not_stated_are_not_judged(self):
        ctx = case(declarations=[declaration(gross_weight=None, net_weight=None)])
        assert _outcome(ctx, "IMP-WGT-001").status is RuleStatus.NOT_RUN

    @pytest.mark.parametrize("code", ["IMP-STR-001", "IMP-DUP-001", "IMP-VAT-001", "IMP-WGT-001"])
    def test_no_import_check_reports_a_verdict_without_a_register(self, code):
        outcome = _outcome(context(), code)
        assert outcome.status is RuleStatus.NOT_RUN
        assert outcome.skipped_reason


class TestAgainstTheReturn:
    def _returned(self, *, value, vat):
        from app.rules.registry import ReturnView

        return ReturnView(
            dataset_id=None,
            amounts={"imports_vat_at_customs": value},
            vats={"imports_vat_at_customs": vat},
        )

    def test_a_register_supporting_the_return_passes(self):
        ctx = case(
            declarations=[declaration()],
            returned=self._returned(value=Decimal("10000.00"), vat=Decimal("1500.00")),
        )
        assert _outcome(ctx, "IMP-REC-001").status is RuleStatus.PASSED

    def test_a_return_declaring_more_than_the_register_supports_is_an_exception(self):
        ctx = case(
            declarations=[declaration()],
            returned=self._returned(value=Decimal("40000.00"), vat=Decimal("6000.00")),
        )
        outcome = _outcome(ctx, "IMP-REC-001")
        assert outcome.status is RuleStatus.EXCEPTION
        assert len(outcome.exceptions) == 2

    def test_a_register_with_no_vat_column_is_not_read_as_a_shortfall(self):
        """Nothing stated and nothing paid are the same number and different
        facts. Reading the first as the second would report the taxpayer's whole
        import VAT as unsupported over a column the export omitted."""
        ctx = case(
            declarations=import_register([declaration(import_vat=None)], missing=["import_vat"]),
            returned=self._returned(value=Decimal("10000.00"), vat=Decimal("1500.00")),
        )
        assert _outcome(ctx, "IMP-REC-001").status is RuleStatus.PASSED

    def test_a_return_with_no_import_box_leaves_the_comparison_unmade(self):
        ctx = case(declarations=[declaration()], returned=self._returned(value=None, vat=None))
        outcome = _outcome(ctx, "IMP-REC-001")
        assert outcome.status is RuleStatus.NOT_RUN


class TestTheSchemaIsNotOneFilesShape:
    """The schema declares the declaration, not the export we were shown."""

    def test_it_declares_the_fields_that_export_does_not_carry(self):
        parsed = parse_import_register(_csv(ARABIC))
        declared = {field.name for field in schema_for(DocumentKind.CUSTOMS_IMPORT)}
        assert declared >= {"import_vat", "customs_duty", "declaration_date", "trader_vatin"}
        assert set(parsed.missing_fields) < declared

    def test_an_export_declares_neither_duty_nor_vat(self):
        """Nothing is charged on the way out. Declaring the two fields anyway
        would report them absent from every export register ever produced, and
        an absence that is always there is one nobody reads."""
        declared = {field.name for field in EXPORT_FIELDS}
        assert "import_vat" not in declared
        assert "customs_duty" not in declared
        assert declared < {field.name for field in IMPORT_FIELDS}

    def test_every_declared_field_carries_a_vocabulary_in_both_languages(self):
        for field in IMPORT_FIELDS:
            assert field.aliases, f"{field.name} has nothing to match a header against"
            assert any(any("؀" <= character <= "ۿ" for character in alias) for alias in field.aliases), (
                f"{field.name} can only be recognised in English"
            )


#: The export register as the customs system publishes it: the same declaration,
#: both of its dates, the invoice quantity and currency, and no tax at all.
_EXPORT_HEADERS = (
    "اسم المستورد/المصدر",
    "الرقم المبدئي",
    "رقم البيان",
    "تاريخ البيان - هجري",
    "تاريخ البيان",
    "وصف الصنف في الفاتورة",
    "كمية الفاتورة",
    "عملة الفاتورة",
    "الوزن القائم",
    "الوزن الصافي",
    "القيمة بالريال",
)
EXPORTED = (
    ",".join(_EXPORT_HEADERS)
    + """
AAA,1,100,1447/07/07,27/12/25,حبيبات بولي ايثلين مرتفع الكثافة,25,ريال سعودي,25886,25486,62817
AAA,2,101,1447/04/22,14/10/25,حبيبات بولي ايثلين,20,ريال سعودي,25500,25000,80000
AAA,3,102,1447/07/07,27/12/25,حبيبات بولي بروبلين,26,ريال سعودي,26125,26125,111684
"""
)


class TestReadingAnExportRegister:
    def test_the_declarations_are_read_with_both_of_their_dates(self):
        """A customs declaration is filed under the Hijri calendar and exported
        beside its Gregorian date. Both are the file's; neither is converted."""
        parsed = parse_export_register(_csv(EXPORTED))
        assert parsed.error is None
        assert parsed.declaration_count == 3
        assert parsed.total_value == Decimal("254501.00")
        first = parsed.declarations[0]
        assert first.declaration_number == "100"
        assert first.provisional_number == "1"
        assert first.hijri_date == "1447/07/07"
        assert first.declaration_date == date(2025, 12, 27)
        assert first.invoice_quantity == Decimal("25")
        assert first.invoice_currency == "ريال سعودي"

    def test_a_hijri_date_is_never_read_as_a_gregorian_one(self):
        """1447 as a Gregorian year is six centuries before the period under
        audit, and every cut-off check would compare against it in silence."""
        parsed = parse_export_register(_csv(EXPORTED))
        assert all(line.declaration_date.year == 2025 for line in parsed.declarations)
        assert parsed.period == (date(2025, 10, 14), date(2025, 12, 27))

    def test_the_currency_the_invoices_were_written_in_is_recorded(self):
        assert parse_export_register(_csv(EXPORTED)).currencies == ["ريال سعودي"]

    def test_it_reports_what_this_export_does_not_carry(self):
        parsed = parse_export_register(_csv(EXPORTED))
        assert set(parsed.missing_fields) == {
            "trader_vatin",
            "origin_country",
            "destination_country",
            "hs_code",
        }
        assert parsed.unmapped_columns == []

    def test_a_sheet_titled_as_exports_is_recognised_as_exports(self):
        _, rows = read_sheet(_csv(EXPORTED))
        found = classify_sheet("EXPORT ZATCA", rows)
        assert found.kind is DocumentKind.CUSTOMS_EXPORT
        assert found.confident

    def test_the_same_columns_titled_as_imports_are_recognised_as_imports(self):
        _, rows = read_sheet(_csv(EXPORTED))
        assert classify_sheet("IMPORT ZATCA", rows).kind is DocumentKind.CUSTOMS_IMPORT

    def test_with_no_title_to_go_on_the_direction_is_put_to_the_auditor(self):
        """The columns are the same either way - the trader column is headed
        "importer/exporter" - so nothing here may pick a direction."""
        _, rows = read_sheet(_csv(EXPORTED))
        found = classify_sheet("Sheet1", rows)
        assert found.kind is None
        assert {kind for kind, _ in found.alternatives} <= {
            DocumentKind.CUSTOMS_IMPORT,
            DocumentKind.CUSTOMS_EXPORT,
        }


class TestWhatTheExportChecksMayClaim:
    def _returned(self, exports=None, imports=None):
        from app.rules.registry import ReturnView

        return ReturnView(
            dataset_id=None,
            amounts={"exports": exports, "imports_vat_at_customs": imports},
            vats={"exports": None, "imports_vat_at_customs": None},
        )

    def _export_lines(self, **kwargs):
        return [declaration(customs_duty=None, import_vat=None, **kwargs)]

    def test_the_structure_check_speaks_of_exports_not_imports(self):
        ctx = case(exports=export_register(self._export_lines(), unmapped=["مرجع المخلص"]))
        outcome = _outcome(ctx, "EXP-STR-001")
        assert outcome.status is RuleStatus.WARNING
        assert "export register schema" in outcome.summary

    def test_a_declaration_repeated_with_the_same_value_is_reported(self):
        ctx = case(
            exports=[
                declaration(customs_duty=None, import_vat=None),
                declaration(row_number=3, customs_duty=None, import_vat=None),
            ]
        )
        assert _outcome(ctx, "EXP-DUP-001").status is RuleStatus.EXCEPTION

    def test_the_register_is_compared_with_the_return_s_export_box(self):
        ctx = case(exports=self._export_lines(), returned=self._returned(exports=Decimal("10000.00")))
        assert _outcome(ctx, "EXP-REC-001").status is RuleStatus.PASSED

    def test_a_return_declaring_more_exports_than_customs_shows_is_an_exception(self):
        ctx = case(exports=self._export_lines(), returned=self._returned(exports=Decimal("90000.00")))
        outcome = _outcome(ctx, "EXP-REC-001")
        assert outcome.status is RuleStatus.EXCEPTION
        assert outcome.exceptions[0].amount == Decimal("80000.00")

    def test_a_return_with_no_export_box_leaves_the_comparison_unmade(self):
        ctx = case(exports=self._export_lines(), returned=self._returned(exports=None))
        assert _outcome(ctx, "EXP-REC-001").status is RuleStatus.NOT_RUN

    def test_nothing_asks_an_export_register_about_tax_it_never_carries(self):
        """No export check reads duty or import VAT: nothing is charged on the
        way out, so a check for it would decline on every file forever.

        Stated as a property rather than as a list of codes. The list needed
        editing every time an export check was added, which made it a test of
        how many rules exist rather than of the one thing it was written for.
        """
        from app.rules.registry import all_rules

        exports = [r for r in all_rules() if r.spec.category is RuleCategory.EXPORTS]
        assert exports, "the export category has rules in it"
        assert "EXP-VAT-001" not in {r.spec.code for r in exports}

        ctx = case(exports=self._export_lines(), returned=self._returned())
        for executed in execute(ctx, exports):
            reason = (executed.outcome.skipped_reason or "").lower()
            assert "vat" not in reason and "duty" not in reason, (
                f"{executed.rule.spec.code} declined on an export register for want of a tax "
                "column. Nothing is charged on the way out, so it would decline forever."
            )

    def test_the_two_directions_are_separate_populations(self):
        """An import register on the case says nothing about exports, and the
        export checks must not read it."""
        ctx = case(declarations=[declaration()])
        assert _outcome(ctx, "EXP-STR-001").status is RuleStatus.NOT_RUN
        assert _outcome(ctx, "IMP-STR-001").status is RuleStatus.PASSED
