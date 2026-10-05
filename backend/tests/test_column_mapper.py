"""Binding real columns to canonical fields.

Every validation result is computed on whatever the mapper decided a column was.
A mis-bound column does not produce an error - it produces a complete, coherent,
confidently wrong analysis that looks exactly like a correct one. So the
properties worth pinning down are not "does it map a tidy file" but "what does
it do when it cannot tell", and the answer has to be: ask, never assume.
"""

import pytest

from app.domain.documents import DocumentKind
from app.ingest.canonical import (
    Availability,
    missing_against_spec,
    required_fields,
    schema_for,
    spec_canonical_fields,
)
from app.ingest.mapper import (
    CONFIDENT,
    Resolution,
    apply_confirmation,
    as_profile,
    find_header_row,
    fingerprint,
    map_headers,
    normalise_header,
)

SALES = DocumentKind.SALES_REGISTER
PURCHASES = DocumentKind.PURCHASE_REGISTER


def _bound(mapping) -> dict[str, str]:
    """Field to the header it was bound to, for the fields that got one."""
    return {b.field: b.header for b in mapping.bindings if b.bound}


class TestTheSchemaMatchesTheSpec:
    def test_every_canonical_field_in_the_spec_is_declared(self):
        """The spec is the contract; drift fails the build rather than an audit."""
        assert missing_against_spec() == {}

    def test_the_spec_declares_all_five_document_types(self):
        assert len(spec_canonical_fields()) == 5

    def test_fields_that_cannot_come_from_a_register_are_marked_as_such(self):
        """A QR code lives in the e-invoice, not in a spreadsheet export of one.

        The same declaration carries the columns the register template simply
        does not have. Either way it is what lets the rules needing them say
        why they did not run, instead of passing on evidence that was never in
        the file.
        """
        absent = {f.name for f in schema_for(SALES) if f.availability is Availability.NOT_IN_REGISTER}
        assert absent == {"qr_code", "cryptographic_stamp"}

    def test_columns_the_template_omits_are_still_read_when_a_file_has_them(self):
        """Unexpected is not the same as impossible, and the difference matters.

        The register template in use carries none of these, so their absence is
        not reported. A file that does carry one is still read from it: an
        original invoice number is the only thing that identifies a credit note,
        and ignoring a column that is there would turn one into a supply.
        """
        unexpected = {f.name for f in schema_for(PURCHASES) if not f.expected}
        assert {"recoverable_flag", "non_recoverable_amount", "gl_account"} <= unexpected
        assert all(f.mappable for f in schema_for(PURCHASES) if f.name in unexpected), (
            "a column the template omits must still bind when a file supplies it"
        )


class TestOrdinaryLayouts:
    def test_a_tidy_export(self):
        mapping = map_headers(
            [
                "Invoice No",
                "Invoice Date",
                "Customer Name",
                "Customer VAT Number",
                "Net Amount",
                "VAT Amount",
                "Total",
            ],
            SALES,
        )
        assert mapping.complete
        assert _bound(mapping)["net_consideration"] == "Net Amount"
        assert _bound(mapping)["output_vat"] == "VAT Amount"

    def test_the_same_data_from_a_different_system(self):
        """The case the whole module exists for: nothing named the same way."""
        mapping = map_headers(
            [
                "3. Doc No",
                "Tax Point",
                "Sold To",
                "Buyer TRN",
                "Taxable Value (SAR)",
                "Output Tax",
                "Invoice Total",
            ],
            SALES,
        )
        assert mapping.complete, mapping.failure()
        bound = _bound(mapping)
        assert bound["invoice_number"] == "3. Doc No"
        assert bound["customer_vatin"] == "Buyer TRN"
        assert bound["net_consideration"] == "Taxable Value (SAR)"
        assert bound["gross_amount"] == "Invoice Total"

    def test_arabic_headers(self):
        mapping = map_headers(
            [
                "رقم الفاتورة",
                "التاريخ",
                "اسم العميل",
                "الرقم الضريبي للعميل",
                "المبلغ قبل الضريبة",
                "الضريبة",
                "الإجمالي",
            ],
            SALES,
        )
        assert mapping.complete, mapping.failure()

    def test_a_purchase_register_binds_its_own_vocabulary(self):
        mapping = map_headers(
            [
                "Bill Number",
                "Posting Date",
                "Payee",
                "Supplier TIN",
                "Net",
                "Input Tax",
                "Gross",
            ],
            PURCHASES,
        )
        assert mapping.complete, mapping.failure()
        bound = _bound(mapping)
        assert bound["vendor_invoice_number"] == "Bill Number"
        assert bound["vendor_vatin"] == "Supplier TIN"
        assert bound["input_vat"] == "Input Tax"

    def test_a_bank_statement_and_a_trial_balance(self):
        bank = map_headers(
            ["Value Date", "Narrative", "Money In", "Money Out", "Balance"], DocumentKind.BANK_STATEMENT
        )
        assert bank.complete, bank.failure()
        assert _bound(bank)["deposit_amount"] == "Money In"

        tb = map_headers(["Account Code", "Account Name", "Debit", "Credit"], DocumentKind.TRIAL_BALANCE)
        assert tb.complete, tb.failure()
        assert _bound(tb)["period_debit"] == "Debit"


class TestWhenItCannotTell:
    """The half that matters. Assuming here is how a quarter gets corrupted."""

    def test_a_missing_required_column_is_a_critical_failure_not_a_guess(self):
        mapping = map_headers(["Invoice No", "Invoice Date", "Customer Name"], SALES)
        assert not mapping.complete
        failure = mapping.failure()
        assert failure is not None
        assert "net consideration" in failure
        assert "nothing is analysed on a guessed column" in failure

    def test_two_columns_that_read_the_same_are_put_to_the_auditor(self):
        """'Amount' twice is not a puzzle to solve on confidence points."""
        mapping = map_headers(["Invoice No", "Invoice Date", "Amount", "Amount", "VAT", "Total"], SALES)
        assert mapping.ambiguous, "identical headers must not be split by score"

    def test_an_ambiguous_field_offers_the_candidates_rather_than_a_free_text_box(self):
        mapping = map_headers(["Invoice No", "Invoice Date", "Value", "Sum", "VAT", "Total"], SALES)
        for binding in mapping.ambiguous:
            assert binding.note, "an auditor has to be told what the question is"

    def test_no_header_row_at_all_is_reported_as_that(self):
        mapping = map_headers(["a", "b", "c"], SALES, header_row=None)
        assert "No header row was found" in mapping.failure()

    def test_an_optional_field_nobody_can_find_does_not_block_the_file(self):
        """It is a reason some rules will not run, not a reason to refuse it."""
        mapping = map_headers(["Invoice No", "Invoice Date", "Net Amount", "VAT Amount", "Total"], SALES)
        assert mapping.complete
        assert mapping.failure() is None
        assert mapping.by_field()["description"].resolution is Resolution.UNRESOLVED

    def test_a_weak_match_is_asked_about_rather_than_taken(self):
        assert CONFIDENT >= 0.8, "the bar for acting without asking has to stay high"


class TestFindingTheHeaderRow:
    def test_a_title_and_a_period_line_above_the_header(self):
        rows = [
            ["Al Rajhi Trading Establishment"],
            ["Sales Register - Q1 2025"],
            [],
            ["Invoice No", "Invoice Date", "Customer Name", "Net Amount", "VAT Amount", "Total"],
            ["INV-0001", "2025-01-05", "Acme", 1000, 150, 1150],
        ]
        assert find_header_row(rows, SALES) == 3

    def test_a_row_of_numbers_is_data_however_much_it_matches(self):
        """The failure that makes every subsequent row an off-by-N."""
        rows = [
            ["Invoice No", "Invoice Date", "Net Amount", "VAT Amount", "Total"],
            ["INV-0001", "2025-01-05", 1000, 150, 1150],
        ]
        assert find_header_row(rows, SALES) == 0

    def test_a_sheet_with_no_header_returns_nothing_rather_than_row_zero(self):
        rows = [["some prose"], ["more prose"]]
        assert find_header_row(rows, SALES) is None

    def test_two_plausible_columns_for_one_field_still_identifies_the_header(self):
        """Ambiguity is evidence the row is the header, not evidence against.

        Only a header row has several columns that all look like the invoice
        date. Scoring it at zero threw away whole documents: the sheet came
        back "No header row could be identified - the sheet may hold a
        different document type", when the header was sitting there and the
        only open question was which of two columns to bind. That question has
        a screen, and the file never reached it.
        """
        rows = [
            ["Invoice No", "Invoice Date", "Due Date", "Customer", "Net Amount", "VAT Amount"],
            ["INV-0001", "2025-01-05", "2025-02-04", "Acme", 1000, 150],
        ]
        assert find_header_row(rows, SALES) == 0

    def test_a_clean_header_still_beats_a_banner_that_merely_looks_ambiguous(self):
        """The reason the old scoring was cautious. Counting ambiguity must not
        let a title block outscore the row that actually names the columns."""
        rows = [
            ["Invoice Date summary and Invoice Date detail", None, None],
            [],
            ["Invoice No", "Invoice Date", "Customer", "Net Amount", "VAT Amount"],
            ["INV-0001", "2025-01-05", "Acme", 1000, 150],
        ]
        assert find_header_row(rows, SALES) == 2


class TestConfirmationAndMemory:
    def test_the_auditor_choice_wins_over_the_score(self):
        mapping = map_headers(["Invoice No", "Invoice Date", "Value", "Sum", "VAT", "Total"], SALES)
        settled = apply_confirmation(mapping, {"net_consideration": 2, "gross_amount": 5})
        bound = settled.by_field()
        assert bound["net_consideration"].resolution is Resolution.CONFIRMED
        assert bound["net_consideration"].column_index == 2

    def test_confirming_that_a_column_is_absent_is_a_real_answer(self):
        """Otherwise the question is asked again on every upload of that layout."""
        mapping = map_headers(
            ["Invoice No", "Invoice Date", "Net Amount", "VAT Amount", "Total", "Ref"], SALES
        )
        settled = apply_confirmation(mapping, {"description": None})
        binding = settled.by_field()["description"]
        assert binding.resolution is Resolution.UNRESOLVED
        assert "does not carry" in binding.note

    def test_a_profile_is_applied_without_being_re_derived(self):
        """A person settled it; a scoring change must not move it afterwards."""
        headers = ["Col A", "Col B", "Col C", "Col D", "Col E"]
        profile = {
            "invoice_number": 0,
            "invoice_date": 1,
            "net_consideration": 2,
            "output_vat": 3,
            "gross_amount": 4,
        }
        mapping = map_headers(headers, SALES, profile=profile)
        assert mapping.complete
        assert all(b.resolution is Resolution.PROFILE for b in mapping.bindings if b.field in profile), (
            "opaque headers can only have come from the profile"
        )

    def test_the_fingerprint_identifies_a_layout_not_a_file(self):
        a = fingerprint(["Invoice No", "Invoice Date", "Net Amount"])
        b = fingerprint(["  invoice   no ", "INVOICE DATE", "Net_Amount"])
        assert a == b, "the same layout written differently is the same layout"

    def test_reordering_columns_is_a_different_layout(self):
        """Because a profile binds by position, and position moved."""
        a = fingerprint(["Invoice No", "Invoice Date", "Net Amount"])
        b = fingerprint(["Invoice Date", "Invoice No", "Net Amount"])
        assert a != b

    def test_an_added_column_is_a_different_layout(self):
        a = fingerprint(["Invoice No", "Net Amount"])
        b = fingerprint(["Invoice No", "Branch", "Net Amount"])
        assert a != b, "an inserted column shifts every index after it"

    def test_only_a_settled_mapping_is_worth_remembering(self):
        mapping = map_headers(["Invoice No", "Invoice Date", "Customer Name"], SALES)
        assert not mapping.complete
        # as_profile still describes what was bound; remember() is what refuses.
        assert "net_consideration" not in as_profile(mapping)


class TestNormalising:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("  Invoice   No.  ", "invoice no"),
            ("3. Net Amount (SAR)", "net amount"),
            ("VAT_CHARGED", "vat charged"),
            ("Total / Incl VAT", "total incl vat"),
            ("Customer-Name", "customer name"),
            (None, ""),
        ],
    )
    def test_decoration_is_stripped(self, raw, expected):
        assert normalise_header(raw) == expected


class TestRequiredFields:
    def test_a_register_cannot_be_analysed_without_its_money_columns(self):
        for kind in (SALES, PURCHASES):
            required = set(required_fields(kind))
            assert {"net_consideration", "gross_amount"} <= required
            assert "invoice_date" in required

    def test_a_counterparty_is_not_required_to_parse_the_file(self):
        """Retail sales genuinely have none; that is a rule's finding, not a
        reason the file cannot be read."""
        assert "customer_vatin" not in required_fields(SALES)
