"""A column is what its cells say, as well as what its heading says.

The mapper read headings and never values, which is right more often than not:
the heading is the stronger evidence. Two kinds of wrong binding came through
it on real workbooks all the same.

**Bound without asking.** A purchase register's discount column, headed خصم,
was bound as the recoverable flag at full confidence: the word sits inside
للخصم in the alias قابل للخصم, "deductible", and containment scored it 0.88.
The heading named a piece of one word of the alias and left the other word -
the one that carries the meaning - unsaid.

**Offered as the best guess.** A column of amounts headed "Transaction Value"
was proposed as a bank statement's debit/credit marker, and a trial balance's
debit and credit columns as its movement direction. No cell in any of them
could be a marker. A candidate the cells contradict is no longer offered; the
screen still lists every column, so nothing is taken out of the auditor's hands.
"""

from __future__ import annotations

from decimal import Decimal

from app.domain.documents import DocumentKind
from app.ingest.canonical import schema_for
from app.ingest.mapper import CONFIDENT, ColumnShape, Resolution, fits, normalise_header, score
from app.ingest.tabular import column_shapes, parse_rows


def _field(kind: DocumentKind, name: str):
    return next(f for f in schema_for(kind) if f.name == name)


class TestAPieceOfAWordIsNotTheWord:
    def test_a_heading_inside_one_word_of_a_longer_alias_is_offered_not_bound(self):
        assert score(normalise_header("خصم"), "قابل للخصم") < CONFIDENT

    def test_the_containment_it_exists_for_is_untouched(self):
        assert score(normalise_header("المدين"), "مدين") >= CONFIDENT
        assert score(normalise_header("مدين"), "المدين") >= CONFIDENT
        assert score(normalise_header("Account"), "account type") >= CONFIDENT
        assert score(normalise_header("Date"), "invoice date") >= CONFIDENT

    def test_the_discount_column_is_asked_about_rather_than_read_as_the_flag(self):
        rows = [
            ["رقم الفاتورة", "التاريخ", "المورد", "الصافي", "الضريبة", "خصم", "الإجمالي"],
            ["1", "2025-01-10", "مورد", 1000, 150, 0, 1150],
            ["2", "2025-01-11", "مورد", 2000, 300, 0, 2300],
        ]
        table = parse_rows(rows, DocumentKind.PURCHASE_REGISTER)
        flag = table.mapping.by_field()["recoverable_flag"]
        assert flag.resolution is not Resolution.MATCHED
        assert flag.column_index is None


class TestTheCellsRuleOutWhatTheyCannotBe:
    def test_amounts_are_not_a_debit_credit_marker(self):
        direction = _field(DocumentKind.BANK_STATEMENT, "direction")
        amounts = ColumnShape(filled=40, numbers=40, small_whole=2, distinct=38)
        assert not fits(direction, amounts)

    def test_a_marker_written_as_small_codes_still_could_be(self):
        direction = _field(DocumentKind.BANK_STATEMENT, "direction")
        codes = ColumnShape(filled=40, numbers=40, small_whole=40, distinct=2)
        assert fits(direction, codes)

    def test_words_are_not_an_amount(self):
        gross = _field(DocumentKind.SALES_REGISTER, "gross_amount")
        assert not fits(gross, ColumnShape(filled=20, numbers=0, distinct=3))

    def test_an_amount_column_with_the_odd_note_is_still_an_amount(self):
        gross = _field(DocumentKind.SALES_REGISTER, "gross_amount")
        assert fits(gross, ColumnShape(filled=4, numbers=3, distinct=4))

    def test_one_value_on_every_line_is_not_each_line_s_counterparty(self):
        counterparty = _field(DocumentKind.BANK_STATEMENT, "counterparty_ref")
        assert counterparty.varies
        assert not fits(counterparty, ColumnShape(filled=12, distinct=1))
        assert fits(counterparty, ColumnShape(filled=12, distinct=5))
        assert fits(counterparty, ColumnShape(filled=3, distinct=1)), "too few lines to say"

    def test_an_empty_column_contradicts_nothing(self):
        assert fits(_field(DocumentKind.SALES_REGISTER, "gross_amount"), ColumnShape())


class TestOnASheet:
    def test_a_column_of_amounts_is_not_offered_as_the_direction(self):
        rows = [
            ["Date", "Description", "Transaction Value", "Amount (SAR)"],
            *[
                [f"2025-04-0{day}", f"Transfer {day}", 1000 * day + 0.5, 1000 * day + 0.5]
                for day in range(1, 9)
            ],
        ]
        table = parse_rows(rows, DocumentKind.BANK_STATEMENT)
        direction = table.mapping.by_field()["direction"]
        assert all(c.header != "Transaction Value" for c in direction.candidates)
        assert direction.column_index != 2

    def test_shapes_count_with_the_parsers_the_rows_are_read_with(self):
        shapes = column_shapes([["1,250.00", "-", "Yes", "KSA"], ["(300)", "-", "no", "UK"]])
        assert shapes[0].numbers == 2
        assert shapes[1].numbers == 2, "a dash is how an export writes nil"
        assert shapes[2].flags == 2
        assert (shapes[3].numbers, shapes[3].distinct) == (0, 2)

    def test_a_dash_is_not_mistaken_for_a_code(self):
        shapes = column_shapes([[Decimal("15000.75")], ["-"], [Decimal("2.00")]])
        assert shapes[0].small_whole == 2


class TestTheAnswerToAQuestionItRaisesIsKept:
    """Asked and never bound means the auditor has to be able to answer it.

    The discount column is now a question, and "this file does not carry a
    recoverable flag" is the answer. It was recorded and then lost: a stored
    layout held only columns, the file was read again through it, the mapper
    offered the discount column again, and the same question came back on the
    screen after every confirmation - a layout that could never be settled.
    """

    ROWS = [
        ["رقم الفاتورة", "التاريخ", "المورد", "الصافي", "الضريبة", "خصم", "الإجمالي"],
        ["1", "2025-01-10", "مورد", 1000, 150, 0, 1150],
        ["2", "2025-01-11", "مورد", 2000, 300, 0, 2300],
    ]

    def _answered(self):
        from app.ingest.mapper import apply_confirmation, as_profile

        table = parse_rows(self.ROWS, DocumentKind.PURCHASE_REGISTER)
        open_fields = {b.field: None for b in table.mapping.bindings if b.resolution is Resolution.AMBIGUOUS}
        assert "recoverable_flag" in open_fields, "the premise: the discount column is asked about"
        return as_profile(apply_confirmation(table.mapping, open_fields))

    def test_not_in_this_file_is_remembered_with_the_layout(self):
        assert self._answered()["recoverable_flag"] is None

    def test_reading_the_file_again_through_it_asks_nothing(self):
        table = parse_rows(self.ROWS, DocumentKind.PURCHASE_REGISTER, profile=self._answered())
        flag = table.mapping.by_field()["recoverable_flag"]
        assert flag.resolution is Resolution.UNRESOLVED and flag.absent
        assert table.mapping.complete

    def test_the_stored_answer_survives_the_store(self):
        from app.ingest.profiles import _valid_bindings
        from app.investigation.models import MappingProfile

        kept = _valid_bindings(MappingProfile(bindings=self._answered()), width=len(self.ROWS[0]))
        assert kept["recoverable_flag"] is None

    def test_a_field_nobody_was_asked_about_is_not_remembered_as_absent(self):
        """Nothing was offered for it, so nobody said anything about it, and a
        better vocabulary later should still be free to find it."""
        answered = self._answered()
        never_asked = [
            b.field
            for b in parse_rows(self.ROWS, DocumentKind.PURCHASE_REGISTER).mapping.bindings
            if b.resolution is Resolution.UNRESOLVED
        ]
        assert never_asked, "the premise: some field had no candidate at all"
        assert not set(never_asked) & set(answered)
