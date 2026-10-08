"""The deterministic layer: money, rules, and what the demo pack is meant to trip.

Nothing here touches a model or a database. These are the calculations an audit
finding would ultimately rest on, so they are tested as pure functions.
"""

import io
from collections import Counter
from datetime import date
from decimal import Decimal

import pytest
from openpyxl import Workbook

from app.demo.pack import PLANTED, SEQUENCE_GAP, generate_pack
from app.domain.documents import DocumentKind
from app.domain.money import (
    MaterialityPolicy,
    TolerancePolicy,
    expected_vat,
    implied_rate,
    money,
    standard_rate_on,
    to_decimal,
)
from app.domain.vat_return import CORRECTION_LIMIT, TOTAL_COMPONENTS
from app.ingest.registers import parse_register
from app.ingest.returns import parse_vat_return
from app.investigation.correspondence import internal_leaks
from app.investigation.enums import DatasetKind, RuleCategory
from app.investigation.flags import DEFINITIONS_BY_CODE
from app.rules.registry import (
    RegisterView,
    RowView,
    RuleContext,
    RuleStatus,
    all_rules,
    execute,
    get_rule,
)


def _return_book(rows: list[list]) -> bytes:
    """A one-sheet VAT return workbook, written as the rows are given."""
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "VAT Return"
    for row in rows:
        sheet.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _evidence_row(kind: DatasetKind, values: dict[str, str]) -> dict[str, str]:
    """One evidence row as ingestion would store it."""
    from app.investigation.ingestion import evidence_value

    return {field: evidence_value(kind, field, value) for field, value in values.items()}


class TestMoney:
    def test_float_from_a_spreadsheet_keeps_the_displayed_value(self):
        """Decimal(float) carries binary noise; the sheet showed 100.10."""
        assert money(100.1) == Decimal("100.10")
        assert Decimal(100.1) != Decimal("100.10")

    def test_strings_blanks_and_junk(self):
        assert money("1,234.50") == Decimal("1234.50")
        assert money("SAR 1,234.50") == Decimal("1234.50")
        assert money("(500.00)") == Decimal("-500.00")
        assert money("") is None
        assert money(None) is None
        assert money("not a number") is None

    def test_quantisation_is_to_halalas(self):
        assert money("1.005") == Decimal("1.01")
        assert money("1.004") == Decimal("1.00")

    def test_to_decimal_leaves_precision_alone(self):
        """Rounding belongs at the boundary, not inside a running total."""
        assert to_decimal("1.005") == Decimal("1.005")

    def test_standard_rate_follows_the_period_not_today(self):
        assert standard_rate_on(date(2019, 6, 30)) == Decimal("0.05")
        assert standard_rate_on(date(2020, 6, 30)) == Decimal("0.05")
        assert standard_rate_on(date(2020, 7, 1)) == Decimal("0.15")
        assert standard_rate_on(date(2025, 3, 31)) == Decimal("0.15")

    def test_expected_vat_and_implied_rate_round_trip(self):
        assert expected_vat(Decimal("1000.00"), Decimal("0.15")) == Decimal("150.00")
        assert implied_rate(Decimal("1000.00"), Decimal("150.00")) == Decimal("0.15")
        assert implied_rate(Decimal("0.00"), Decimal("150.00")) is None


class TestTolerance:
    def test_the_rate_band_absorbs_rounding_not_a_wrong_rate(self):
        policy = TolerancePolicy()
        # 15% of 33.33 rounds to 5.00, an implied 15.0015%.
        assert policy.rate_matches(Decimal("0.150015"), Decimal("0.15"))
        assert not policy.rate_matches(Decimal("0.05"), Decimal("0.15"))

    def test_line_and_aggregate_tolerances_differ(self):
        policy = TolerancePolicy()
        assert policy.within_line(Decimal("0.02"))
        assert not policy.within_line(Decimal("0.03"))
        assert policy.within_aggregate(Decimal("1.00"))
        assert not policy.within_aggregate(Decimal("1.01"))


class TestMateriality:
    def test_percentage_applies_only_when_turnover_is_known(self):
        policy = MaterialityPolicy()
        assert policy.threshold() == Decimal("50000.00")
        # 0.5% of 2m is 10,000, which is the lower of the two.
        assert policy.threshold(Decimal("2000000.00")) == Decimal("10000.00")
        # 0.5% of 100m exceeds the absolute cap, so the cap governs.
        assert policy.threshold(Decimal("100000000.00")) == Decimal("50000.00")

    def test_materiality_is_about_magnitude_not_sign(self):
        policy = MaterialityPolicy()
        assert policy.is_material(Decimal("-60000.00"))
        assert not policy.is_material(Decimal("100.00"))
        assert not policy.is_material(None)


class TestReturnSchema:
    def test_a_total_is_never_a_component_of_itself(self):
        for total, components in TOTAL_COMPONENTS.items():
            assert total not in components, f"{total} sums itself"
            assert len(components) >= 2

    def test_correction_limit_is_the_published_one(self):
        assert money(CORRECTION_LIMIT) == Decimal("5000.00")


class TestReturnParsing:
    """How a return's figures are found on the sheet.

    A register is read by mapping its header to canonical names, so a column
    nobody asked for is simply never read. A return had no such step: it took
    the first two numbers on the row as the value and the VAT, whatever they
    were. A rate column between them therefore became the VAT figure, and the
    output VAT of a compliant taxpayer read as fifteen halalas - after which the
    reconciliation reports their entire output VAT as undeclared.

    These cover both layouts a return arrives in. The bare one, which the demo
    pack produces, has to keep working exactly as it did.
    """

    def test_the_bare_layout_still_reads_by_position(self):
        """Label, amount, VAT and nothing else. No header to map, so position is
        all there is - and it is correct here."""
        parsed = parse_vat_return(
            _return_book(
                [
                    ["VAT Return"],
                    ["Period from", date(2025, 1, 1), "to", date(2025, 3, 31)],
                    [],
                    ["Standard rated sales", 42810938.07, 6421640.71],
                    ["Exempt sales", 120000.00, 0],
                ]
            )
        )
        assert parsed.amount("standard_rated_sales") == Decimal("42810938.07")
        assert parsed.vat("standard_rated_sales") == Decimal("6421640.71")
        assert parsed.period_from == date(2025, 1, 1)
        assert parsed.period_to == date(2025, 3, 31)

    def test_a_header_decides_which_column_is_the_vat(self):
        """With a header the columns are read by name, so an extra column
        between the value and the VAT is not read at all."""
        parsed = parse_vat_return(
            _return_book(
                [
                    ["VAT Return"],
                    ["Period from", date(2025, 1, 1), "to", date(2025, 3, 31)],
                    [],
                    ["Description", "Amount (SAR)", "Rate", "VAT (SAR)"],
                    ["Standard rated sales", 42810938.07, 0.15, 6421640.71],
                    ["Exempt sales", 120000.00, 0.0, 0],
                ]
            )
        )
        assert parsed.amount("standard_rated_sales") == Decimal("42810938.07")
        assert parsed.vat("standard_rated_sales") == Decimal("6421640.71")

    def test_a_rate_column_is_not_mistaken_for_vat_without_a_header(self):
        """No header, but a rate column all the same.

        Position cannot settle this, so the figures are checked against the rate
        in force: 0.15 against a value in the millions is not the VAT on it, and
        a column reading 0.15, 0.05, 0.15 down the sheet is a rate for the whole
        return rather than a coincidence on one line.
        """
        parsed = parse_vat_return(
            _return_book(
                [
                    ["VAT Return"],
                    ["Period from", date(2025, 1, 1), "to", date(2025, 3, 31)],
                    [],
                    ["Standard rated sales", 42810938.07, 0.15, 6421640.71],
                    ["Exempt sales", 120000.00, 0.0, 0],
                ]
            )
        )
        assert parsed.vat("standard_rated_sales") == Decimal("6421640.71")
        assert parsed.amount("standard_rated_sales") == Decimal("42810938.07")

    def test_a_nil_box_does_not_clear_a_rate_column(self):
        """A real return carries boxes declared at nil, and a rate sits beside
        them like any other line.

        There is nothing on such a row to compare the rate against, so the row
        can say nothing about what that column is. It must abstain: counting it
        as evidence *against* lets one nil line clear a whole column of
        suspicion, and the rate is read as the VAT again on every other row.
        """
        parsed = parse_vat_return(
            _return_book(
                [
                    ["VAT Return"],
                    ["Standard rated sales", 42810938.07, 0.15, 6421640.71],
                    ["Private healthcare / education to citizens", 0.00, 0.15, 0.00],
                    ["Imports subject to VAT paid at customs", 688666.63, 0.15, 103299.99],
                ]
            )
        )
        assert parsed.vat("standard_rated_sales") == Decimal("6421640.71")
        assert parsed.vat("imports_vat_at_customs") == Decimal("103299.99")

    def test_a_percentage_written_as_a_whole_number_is_also_a_rate(self):
        """Rates are written both ways. 15 beside a value in the millions is a
        rate; it is not the VAT on it either."""
        parsed = parse_vat_return(
            _return_book(
                [
                    ["VAT Return"],
                    ["Standard rated sales", 42810938.07, 15, 6421640.71],
                ]
            )
        )
        assert parsed.vat("standard_rated_sales") == Decimal("6421640.71")

    def test_a_box_with_only_a_value_keeps_a_null_vat(self):
        """Absent is not zero. A box carrying no VAT figure must not acquire
        one, or a gap in the return reads as a declaration of nil."""
        parsed = parse_vat_return(_return_book([["VAT Return"], ["Exempt sales", 120000.00]]))
        assert parsed.amount("exempt_sales") == Decimal("120000.00")
        assert parsed.vat("exempt_sales") is None


class TestEvidenceFigures:
    """Figures on a supporting document, read the way a register's are.

    A register's cells go through ``money``, which strips separators, currency
    symbols and accounting brackets. Evidence sheets - the trial balance, the
    invoice sample - were stored as raw text and handed to rules that called
    ``Decimal`` on them directly, so a trial balance exported the way accounting
    systems export one made the rule raise. The round survived, because the
    executor catches it, and the auditor was shown a Python exception as the
    reason a check had not run.
    """

    FORMATS = ("61000000", "61,000,000.00", "SAR 61,000,000.00", " 61000000.00 ")

    def test_a_money_column_is_parsed_however_it_is_written(self):
        for written in self.FORMATS:
            row = _evidence_row(DatasetKind.TRIAL_BALANCE, {"credit": written, "debit": "0"})
            assert row["credit"] == "61000000.00", f"{written!r} did not read as a figure"

    def test_a_label_column_is_left_alone(self):
        """Only the columns that carry money are parsed. An account code is an
        identifier, and 4000 becoming 4000.00 would stop it matching."""
        row = _evidence_row(
            DatasetKind.TRIAL_BALANCE,
            {"account_code": "4000", "account_name": "Revenue - goods", "category": "REVENUE"},
        )
        assert row["account_code"] == "4000"
        assert row["account_name"] == "Revenue - goods"


def _register_book(rows: list[list], headers: list[str] | None = None) -> bytes:
    """A sales register workbook, header on row 3 as they usually arrive."""
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Sales Register"
    sheet.append(["Sales Register"])
    sheet.append([])
    sheet.append(
        headers
        or [
            "Invoice No.",
            "Invoice Date",
            "Customer Tax ID",
            "Customer Name",
            "Description",
            "Amount Excl. VAT",
            "VAT Amount",
            "Total Incl. VAT",
        ]
    )
    for row in rows:
        sheet.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


WITH_REFERENCE = [
    "Invoice No.",
    "Original Invoice No.",
    "Invoice Date",
    "Customer Tax ID",
    "Customer Name",
    "Description",
    "Amount Excl. VAT",
    "VAT Amount",
    "Total Incl. VAT",
]


class TestCreditNotes:
    """A credit note cancels or reduces an invoice, so it must reduce the tax.

    It was recognisable only by a negative amount. A note written positively -
    ordinary in an export from an accounting system that keeps the sign in a
    document-type column instead - was read as another sale and *added* to
    output tax. The taxpayer then appears to owe twice the value of the note
    more than they do, which is the direction that accuses them.

    What actually identifies a credit note is that it references an earlier
    invoice. Nothing else on a register does.
    """

    def test_a_reference_column_is_read(self):
        parsed = parse_register(
            _register_book(
                [["CN-001", "INV-0001", "2025-02-01", "300000000000003", "Acme", "Return", 1000, 150, 1150]],
                WITH_REFERENCE,
            ),
            DocumentKind.SALES_REGISTER,
        )
        assert parsed.rows[0].original_invoice_number == "INV-0001"
        assert parsed.rows[0].is_credit_note is True

    def test_a_note_written_positively_still_reduces_the_totals(self):
        """The line reads 1,000 because that is what the taxpayer wrote. What it
        contributes to the period is -1,000, because it cancels a supply."""
        parsed = parse_register(
            _register_book(
                [
                    ["INV-0001", None, "2025-01-05", "300000000000003", "Acme", "Goods", 5000, 750, 5750],
                    # fmt: off
                    [
                        "CN-001",
                        "INV-0001",
                        "2025-02-01",
                        "300000000000003",
                        "Acme",
                        "Return",
                        1000,
                        150,
                        1150,
                    ],
                    # fmt: on
                ],
                WITH_REFERENCE,
            ),
            DocumentKind.SALES_REGISTER,
        )
        # The row keeps what arrived: it is evidence of what the taxpayer sent.
        assert parsed.rows[1].amount_excl_vat == Decimal("1000.00")
        # The population does not.
        assert parsed.total_amount == Decimal("4000.00")
        assert parsed.total_vat == Decimal("600.00")

    def test_a_note_already_written_negatively_is_not_reversed_twice(self):
        """Both conventions exist. Reading a negative note as a reduction and
        then negating it again would turn a credit into a charge."""
        parsed = parse_register(
            _register_book(
                [
                    ["INV-0001", None, "2025-01-05", "300000000000003", "Acme", "Goods", 5000, 750, 5750],
                    # fmt: off
                    [
                        "CN-001",
                        "INV-0001",
                        "2025-02-01",
                        "300000000000003",
                        "Acme",
                        "Return",
                        -1000,
                        -150,
                        -1150,
                    ],
                    # fmt: on
                ],
                WITH_REFERENCE,
            ),
            DocumentKind.SALES_REGISTER,
        )
        assert parsed.total_amount == Decimal("4000.00")
        assert parsed.total_vat == Decimal("600.00")

    def test_a_register_with_no_reference_column_behaves_as_before(self):
        """Most registers carry no such column, and must be unaffected."""
        parsed = parse_register(
            _register_book(
                [
                    ["INV-0001", "2025-01-05", "300000000000003", "Acme", "Goods", 5000, 750, 5750],
                    ["CN-001", "2025-02-01", "300000000000003", "Acme", "Return", -1000, -150, -1150],
                ]
            ),
            DocumentKind.SALES_REGISTER,
        )
        assert all(row.original_invoice_number is None for row in parsed.rows)
        assert all(row.is_credit_note is False for row in parsed.rows)
        assert parsed.total_amount == Decimal("4000.00")

    def test_a_note_against_an_invoice_that_is_not_here_is_reported(self):
        """A credit note is only evidence of a reduction if the supply it
        reduces is in the population. One pointing at nothing may be reducing a
        supply from another period, or from no period at all."""
        from app.rules.registry import execute, get_rule

        parsed = parse_register(
            _register_book(
                [
                    ["INV-0001", None, "2025-01-05", "300000000000003", "Acme", "Goods", 5000, 750, 5750],
                    # fmt: off
                    [
                        "CN-001",
                        "INV-9999",
                        "2025-02-01",
                        "300000000000003",
                        "Acme",
                        "Return",
                        1000,
                        150,
                        1150,
                    ],
                    # fmt: on
                ],
                WITH_REFERENCE,
            ),
            DocumentKind.SALES_REGISTER,
        )
        view = RegisterView(
            dataset_id="d",
            kind=DatasetKind.SALES_REGISTER,
            rows=[
                RowView(
                    r.row_number,
                    r.row_number,
                    r.invoice_number,
                    r.invoice_date,
                    r.counterparty_tax_id,
                    r.counterparty_name,
                    r.description,
                    r.amount_excl_vat,
                    r.vat_charged,
                    r.total_incl_vat,
                    r.implied_vat_rate,
                    r.original_invoice_number,
                )
                for r in parsed.rows
            ],
            total_amount=parsed.total_amount,
            total_vat=parsed.total_vat,
        )
        context = RuleContext(
            datasets={DatasetKind.SALES_REGISTER: view},
            tolerance=TolerancePolicy(),
            materiality=MaterialityPolicy(),
            round_number=1,
            period_from=date(2025, 1, 1),
            period_to=date(2025, 3, 31),
        )
        outcome = execute(context, [get_rule("SR-CRN-001")])[0].outcome
        assert outcome.status is RuleStatus.WARNING
        assert "INV-9999" in str(outcome.exceptions[0].computed) or "1" in outcome.summary


class TestLegalBasis:
    """Which article founds which finding.

    A legal basis is a judgement somebody made and wrote down. It was being
    taken instead from a similarity search over the corpus: the flag's topic
    tags were embedded, the highest-scoring passages won, and whatever came back
    was written into the finding and from there into the taxpayer's letter. Two
    runs over identical evidence could cite differently, which is the one
    property a tax authority cannot defend.

    The table is the replacement. It is expected to be incomplete - it is filled
    by a specialist, not by this code - and an entry that is missing must resolve
    to nothing at all rather than to whatever ranked first.
    """

    def test_every_row_names_a_finding_that_can_actually_be_raised(self):
        """The mapping is keyed on flag codes, so a typo in one is a citation
        that will never be found. Caught here rather than in a case file."""
        from app.domain.legal_basis import BASIS

        known = set(DEFINITIONS_BY_CODE)
        for code in BASIS:
            assert code in known, f"{code} is not a flag this platform raises"

    def test_an_unmapped_finding_resolves_to_nothing(self):
        from app.domain.legal_basis import basis_for

        assert basis_for("A-CODE-NOBODY-REVIEWED") is None

    def test_a_mapped_finding_resolves_to_exactly_what_was_reviewed(self):
        from app.domain.legal_basis import LegalBasis, basis_for

        entry = LegalBasis(instrument="VAT Implementing Regulations", article="Article 00")
        assert basis_for("SALES-RECON", table={"SALES-RECON": entry}) is entry
        assert entry.reference() == "VAT Implementing Regulations, Article 00"

    def test_what_is_still_unmapped_can_be_listed(self):
        """The specialist filling this in needs to know what is left, and the
        platform needs to be able to say how much of its vocabulary is founded."""
        from app.domain.legal_basis import unmapped

        outstanding = unmapped(DEFINITIONS_BY_CODE)
        assert set(outstanding) <= set(DEFINITIONS_BY_CODE)
        assert outstanding == sorted(outstanding)


class TestRuleRegistry:
    def test_every_rule_declares_what_it_needs_and_why(self):
        for rule in all_rules():
            assert rule.spec.code, "a rule without a code cannot be cited"
            assert rule.spec.requires, f"{rule.spec.code} declares no inputs"
            assert rule.spec.what_is_checked, f"{rule.spec.code} does not say what it checks"

    def test_rule_codes_are_unique(self):
        codes = [rule.spec.code for rule in all_rules()]
        assert len(codes) == len(set(codes))

    def test_a_rule_whose_input_is_absent_is_not_run_never_passed(self):
        """A missing register must never read as a clean result."""
        ctx = RuleContext(
            datasets={},
            tolerance=TolerancePolicy(),
            materiality=MaterialityPolicy(),
            round_number=1,
        )
        executed = execute(ctx)
        assert executed, "no rules ran at all"
        assert {item.outcome.status for item in executed} == {RuleStatus.NOT_RUN}
        for item in executed:
            assert item.outcome.skipped_reason, f"{item.rule.spec.code} skipped without saying why"

    def test_the_skip_reason_names_the_missing_dataset(self):
        ctx = RuleContext(
            datasets={},
            tolerance=TolerancePolicy(),
            materiality=MaterialityPolicy(),
            round_number=1,
        )
        by_code = {item.rule.spec.code: item for item in execute(ctx)}
        sales_rule = next(r for r in all_rules() if DatasetKind.SALES_REGISTER in r.spec.requires)
        reason = by_code[sales_rule.spec.code].outcome.skipped_reason
        assert "sales" in reason.lower()

    def test_rules_run_when_their_inputs_are_present(self):
        ctx = _context_with_sales(
            [
                _row(1, "SI-0001", Decimal("1000.00"), Decimal("150.00"), Decimal("1150.00")),
                _row(2, "SI-0002", Decimal("2000.00"), Decimal("300.00"), Decimal("2300.00")),
            ]
        )
        executed = {item.rule.spec.code: item.outcome for item in execute(ctx)}
        arithmetic = executed["SR-ARI-001"]
        assert arithmetic.status is RuleStatus.PASSED
        assert arithmetic.records_evaluated == 2

    def test_an_arithmetic_error_is_reported_per_line_with_the_numbers(self):
        ctx = _context_with_sales(
            [_row(1, "SI-0001", Decimal("1000.00"), Decimal("150.00"), Decimal("1200.00"))]
        )
        outcome = next(i.outcome for i in execute(ctx) if i.rule.spec.code == "SR-ARI-001")
        assert outcome.status is RuleStatus.EXCEPTION
        assert len(outcome.exceptions) == 1
        exception = outcome.exceptions[0]
        assert exception.reference == "SI-0001"
        # The computation is carried with the exception, so it can be re-checked.
        assert exception.computed


class TestFlagDefinitions:
    def test_every_flag_names_the_rules_that_raise_it(self):
        """Or, where no rule measures what it is about, the comparison that does."""
        for definition in DEFINITIONS_BY_CODE.values():
            assert definition.contributing_rules or definition.covers_reconciliations, (
                f"{definition.code} is raised by nothing"
            )
            assert definition.observation, f"{definition.code} states no observation"

    def test_contributing_rules_all_exist(self):
        for definition in DEFINITIONS_BY_CODE.values():
            for code in (
                *definition.contributing_rules,
                *definition.context_rules,
                *definition.superseding_rules,
            ):
                assert get_rule(code) is not None, f"{definition.code} cites unknown rule {code}"

    def test_context_rules_are_a_subset_of_contributing_rules(self):
        """Context attaches to the flag as evidence but is excluded from amounts.

        Two checks that restate the same difference from different sources would
        otherwise double the VAT impact, so a context rule must be a
        contributing rule the aggregation then leaves out.
        """
        for definition in DEFINITIONS_BY_CODE.values():
            extra = set(definition.context_rules) - set(definition.contributing_rules)
            assert not extra, f"{definition.code} marks {extra} as context but never attaches it"

    def test_a_flag_that_cannot_be_priced_says_so(self):
        """Zero-VAT sales may be correctly zero-rated; the impact is unknown."""
        zero_vat = DEFINITIONS_BY_CODE["ZERO-VAT-TREATMENT"]
        assert zero_vat.vat_impact_calculable is False
        assert zero_vat.superseding_rules, "nothing can ever resolve this flag"

    def test_the_prose_is_safe_to_put_in_front_of_a_taxpayer(self):
        """These four fields reach the taxpayer, not only the auditor.

        A confirmed flag becomes a Finding whose title and statement are the
        flag's own, and compose_findings_communication writes both straight
        into the letter. So the leak guard that polices a composed draft has to
        hold here too, at the point the wording is written rather than at the
        point it is sent.
        """
        for definition in DEFINITIONS_BY_CODE.values():
            wording = " ".join(
                (
                    definition.title,
                    definition.observation,
                    definition.why_flagged,
                    definition.recommended_step,
                )
            )
            leaks = internal_leaks(wording)
            assert not leaks, f"{definition.code} would carry {leaks} into a letter"

    def test_a_title_fits_the_places_it_is_stored(self):
        """A title is stored concatenated with a suffix, in a 255-char column.

        Three call sites build an event title out of one - "{title} - evidence
        insufficient" and the like - so the real ceiling is well below the
        column's. Kept far below both, because the same string is the heading
        on a card and the first line of a finding in the report.
        """
        for definition in DEFINITIONS_BY_CODE.values():
            assert len(definition.title) <= 200, f"{definition.code} has a title too long to store"


class TestDemoPack:
    @pytest.fixture(scope="class")
    @classmethod
    def pack(cls):
        return generate_pack()

    def test_generation_is_deterministic(self, pack):
        """The rows, not the bytes: openpyxl stamps the workbook with a time."""
        first = parse_register(pack.sales_register, DocumentKind.SALES_REGISTER).rows
        second = parse_register(generate_pack().sales_register, DocumentKind.SALES_REGISTER).rows
        assert [r.invoice_number for r in first] == [r.invoice_number for r in second]
        assert [r.vat_charged for r in first] == [r.vat_charged for r in second]

    def test_registers_parse_without_mapping_confirmation(self, pack):
        sales = parse_register(pack.sales_register, DocumentKind.SALES_REGISTER)
        assert sales.rows, "no sales rows parsed"
        # 1,805 numbered invoices less the 7 the sequence gap withholds, plus
        # the deliberately malformed lines added on top.
        assert len(sales.rows) == 1870
        purchases = parse_register(pack.purchase_register, DocumentKind.PURCHASE_REGISTER)
        assert len(purchases.rows) == 918

    def test_amounts_are_distributed_the_way_real_trading_values_are(self, pack):
        """A uniform draw would fail every first-digit test for a reason that
        has nothing to do with the taxpayer."""
        from app.rules.patterns import BENFORD, BENFORD_ACCEPTABLE, _leading_digit

        sales = parse_register(pack.sales_register, DocumentKind.SALES_REGISTER)
        counts = Counter(_leading_digit(r.amount_excl_vat) for r in sales.rows if r.amount_excl_vat)
        population = sum(counts.values())
        mad = sum(
            abs(Decimal(counts.get(digit, 0)) / population - expected) for digit, expected in BENFORD.items()
        ) / len(BENFORD)
        assert mad <= BENFORD_ACCEPTABLE, f"the generated pack is not Benford-natural (MAD {mad})"

    def test_the_header_is_found_below_a_title_block(self, pack):
        """Real exports carry a preamble; the header is not row one."""
        sales = parse_register(pack.sales_register, DocumentKind.SALES_REGISTER)
        assert sales.header_row > 0

    def test_every_planted_anomaly_is_described(self):
        """The pack documents what it plants, so a missed detection is visible."""
        assert len(PLANTED) == 16
        for key, description in PLANTED.items():
            assert description, f"{key} is planted but not described"


class TestPlantedAnomaliesAreDetected:
    """Each planted defect must surface as a rule exception, not be absorbed."""

    @pytest.fixture(scope="class")
    @classmethod
    def outcomes(cls):
        pack = generate_pack()
        sales = parse_register(pack.sales_register, DocumentKind.SALES_REGISTER)
        purchases = parse_register(pack.purchase_register, DocumentKind.PURCHASE_REGISTER)
        ctx = RuleContext(
            datasets={
                DatasetKind.SALES_REGISTER: _view(DatasetKind.SALES_REGISTER, sales.rows),
                DatasetKind.PURCHASE_REGISTER: _view(DatasetKind.PURCHASE_REGISTER, purchases.rows),
            },
            tolerance=TolerancePolicy(),
            materiality=MaterialityPolicy(),
            round_number=1,
            period_from=date(2025, 1, 1),
            period_to=date(2025, 3, 31),
        )
        return {item.rule.spec.code: item.outcome for item in execute(ctx)}

    @pytest.mark.parametrize(
        ("code", "expected"),
        [
            ("SR-ARI-001", 13),  # sales_arithmetic
            ("SR-RAT-001", 6),  # sales_rate
            ("SR-ZRO-001", 32),  # sales_zero_vat
            ("SR-DUP-001", 4),  # sales_duplicates
            ("SR-CMP-003", 9),  # sales_missing_tax_id
            ("SR-NEG-001", 3),  # sales_credit_notes
            ("SR-PER-001", 5),  # sales_period
            ("PR-DUP-001", 7),  # purchase_duplicates
            ("PR-ARI-001", 5),  # purchase_arithmetic
            ("PR-BLK-001", 11),  # purchase_blocked
        ],
    )
    def test_count_matches_what_was_planted(self, outcomes, code, expected):
        outcome = outcomes[code]
        assert outcome.status is not RuleStatus.NOT_RUN, f"{code} did not run"
        assert len(outcome.exceptions) == expected

    def test_the_sequence_gap_is_found_and_reported_in_the_taxpayers_own_format(self, outcomes):
        """A gap in the numbering is where an unrecorded supply hides."""
        outcome = outcomes["SR-SEQ-001"]
        assert outcome.status is RuleStatus.WARNING
        assert outcome.metrics["numbers_missing"] == str(len(SEQUENCE_GAP))
        # Two runs, not seven scattered singles.
        assert len(outcome.exceptions) == 2
        assert outcome.exceptions[0].reference == "SI-2025-00412 to SI-2025-00415"
        assert outcome.exceptions[1].reference == "SI-2025-01180 to SI-2025-01182"


class TestPatternReview:
    """The population as a whole, rather than each line in it."""

    @pytest.fixture(scope="class")
    @classmethod
    def outcomes(cls):
        pack = generate_pack()
        sales = parse_register(pack.sales_register, DocumentKind.SALES_REGISTER)
        purchases = parse_register(pack.purchase_register, DocumentKind.PURCHASE_REGISTER)
        ctx = RuleContext(
            datasets={
                DatasetKind.SALES_REGISTER: _view(DatasetKind.SALES_REGISTER, sales.rows),
                DatasetKind.PURCHASE_REGISTER: _view(DatasetKind.PURCHASE_REGISTER, purchases.rows),
            },
            tolerance=TolerancePolicy(),
            materiality=MaterialityPolicy(),
            round_number=1,
            period_from=date(2025, 1, 1),
            period_to=date(2025, 3, 31),
        )
        return {item.rule.spec.code: item.outcome for item in execute(ctx)}

    def test_every_pattern_rule_runs_on_a_full_register(self, outcomes):
        pattern = [rule for rule in all_rules() if rule.spec.category is RuleCategory.PATTERN]
        assert len(pattern) == 14, "expected seven checks on each register"
        for rule in pattern:
            assert outcomes[rule.spec.code].status is not RuleStatus.NOT_RUN, rule.spec.code

    def test_no_pattern_rule_asserts_a_vat_impact(self, outcomes):
        """A pattern is an indicator. Pricing one would assert a finding the
        evidence has not established."""
        for rule in all_rules():
            if rule.spec.category is not RuleCategory.PATTERN:
                continue
            assert outcomes[rule.spec.code].vat_impact is None, rule.spec.code

    def test_every_pattern_result_states_what_it_measured(self, outcomes):
        """An indicator an auditor cannot explain is not usable."""
        for rule in all_rules():
            if rule.spec.category is not RuleCategory.PATTERN:
                continue
            outcome = outcomes[rule.spec.code]
            assert outcome.summary, rule.spec.code
            assert outcome.metrics, f"{rule.spec.code} reports no measure"

    def test_benford_declines_on_a_population_too_small_to_mean_anything(self):
        from app.rules.patterns import BENFORD_MINIMUM_ROWS

        rows = [
            _row(index, f"SI-{index:05d}", Decimal("1000.00"), Decimal("150.00"), Decimal("1150.00"))
            for index in range(1, 30)
        ]
        ctx = RuleContext(
            datasets={DatasetKind.SALES_REGISTER: _view(DatasetKind.SALES_REGISTER, rows)},
            tolerance=TolerancePolicy(),
            materiality=MaterialityPolicy(),
            round_number=1,
        )
        outcome = get_rule("SR-BEN-001").evaluate(ctx)
        assert outcome.status is RuleStatus.NOT_RUN
        assert str(BENFORD_MINIMUM_ROWS) in outcome.skipped_reason

    def test_round_amounts_are_caught(self):
        """A ledger written rather than recorded."""
        rows = [
            _row(index, f"SI-{index:05d}", Decimal("5000.00"), Decimal("750.00"), Decimal("5750.00"))
            for index in range(1, 21)
        ]
        ctx = RuleContext(
            datasets={DatasetKind.SALES_REGISTER: _view(DatasetKind.SALES_REGISTER, rows)},
            tolerance=TolerancePolicy(),
            materiality=MaterialityPolicy(),
            round_number=1,
        )
        outcome = get_rule("SR-RND-001").evaluate(ctx)
        assert outcome.status is RuleStatus.WARNING
        assert outcome.metrics["share"] == "1.0000"
        assert len(outcome.exceptions) == 20


def _row(number: int, invoice: str, base: Decimal, vat: Decimal, total: Decimal) -> RowView:
    return RowView(
        row_id=number,
        row_number=number,
        invoice_number=invoice,
        invoice_date=date(2025, 2, 1),
        counterparty_tax_id="310147258900103",
        counterparty_name="Najd Construction Co.",
        description="Construction materials",
        amount_excl_vat=base,
        vat_charged=vat,
        total_incl_vat=total,
        implied_vat_rate=implied_rate(base, vat),
    )


def _view(kind: DatasetKind, rows: list) -> RegisterView:
    """The same projection the orchestrator builds, from parsed rows."""
    rows = [
        row
        if isinstance(row, RowView)
        else RowView(
            row.row_number,
            row.row_number,
            row.invoice_number,
            row.invoice_date,
            row.counterparty_tax_id,
            row.counterparty_name,
            row.description,
            row.amount_excl_vat,
            row.vat_charged,
            row.total_incl_vat,
            row.implied_vat_rate,
        )
        for row in rows
    ]
    view = RegisterView(dataset_id=1, kind=kind, rows=list(rows))
    view.total_amount = sum((r.amount_excl_vat or Decimal(0) for r in rows), Decimal("0.00"))
    view.total_vat = sum((r.vat_charged or Decimal(0) for r in rows), Decimal("0.00"))
    view.total_gross = sum((r.total_incl_vat or Decimal(0) for r in rows), Decimal("0.00"))
    return view


def _context_with_sales(rows: list[RowView]) -> RuleContext:
    return RuleContext(
        datasets={DatasetKind.SALES_REGISTER: _view(DatasetKind.SALES_REGISTER, rows)},
        tolerance=TolerancePolicy(),
        materiality=MaterialityPolicy(),
        round_number=1,
        period_from=date(2025, 1, 1),
        period_to=date(2025, 3, 31),
    )
