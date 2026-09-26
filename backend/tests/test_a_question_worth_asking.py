"""The confirmation screen asks only what an answer could change.

Nothing is analysed on a guessed column, and that is worth the interruption it
costs. What it is not worth is an interruption over a column nothing reads.

A real bank statement arrived with money in and money out in their own columns
- ``الدائن`` and ``المدين``, both bound at full confidence - and one empty
column headed "Transaction code". The mapper read that as a possible Dr/Cr
direction marker, could not commit, and put the whole case behind a form. The
parser's own first line says a statement with both amount columns never reads
the marker at all: whichever answer the auditor gave, every figure downstream
was identical. The screen was holding the case on an answer that could not
move a figure.

The same file exposed the other half. Five of its columns were already bound -
the date, the description, both amounts, the balance - and all five were
offered as candidates for the open field, with nothing to say they were spoken
for. Choosing one would have taken a column away from a field that was
correctly mapped.
"""

from __future__ import annotations

import pytest

from app.domain.documents import DocumentKind
from app.ingest.canonical import schema_for
from app.ingest.mapper import Resolution, map_headers

#: The header row of a real statement, with its title block above it and an
#: empty trailing column its bank writes but does not fill.
ARABIC_STATEMENT = [
    "م",
    "وصف العملية",
    "مرجعها",
    "تاريخها",
    "تاريخ الاستحقاق",
    "العملة",
    "المدين",
    "الدائن",
    "الرصيد",
    "معلومات العملية",
    "Transaction code",
]

#: Which columns of that sheet actually carry data. The description column the
#: bank declares is empty in all 188 rows; the one beside it holds every
#: narrative in the file.
FILLED = frozenset({0, 3, 4, 5, 6, 7, 8, 9})


@pytest.fixture
def statement():
    return map_headers(ARABIC_STATEMENT, DocumentKind.BANK_STATEMENT, header_row=0, filled=FILLED)


class TestAFieldNothingReadsIsNotAskedAbout:
    def test_direction_is_settled_where_both_amount_columns_are_bound(self, statement):
        binding = statement.by_field()["direction"]
        assert binding.resolution is Resolution.NOT_NEEDED
        assert "nothing reads direction" in binding.note

    def test_the_sheet_is_therefore_complete_with_nothing_to_confirm(self, statement):
        """The whole point. This file used to arrive at a form with one question
        on it and Confirm greyed out until it was answered."""
        assert statement.ambiguous == ()
        assert statement.complete

    def test_a_statement_with_one_amount_column_is_still_asked(self):
        """The field is moot, not useless. Plenty of banks export a single
        Amount column with Dr/Cr beside it, and reading that column wrongly puts
        every movement on one side of the reconciliation."""
        headers = ["Date", "Narrative", "Amount", "Type", "Balance"]
        mapping = map_headers(headers, DocumentKind.BANK_STATEMENT, header_row=0)
        binding = mapping.by_field()["direction"]
        assert binding.resolution is not Resolution.NOT_NEEDED

    def test_nothing_required_is_ever_settled_this_way(self):
        """A required field is a Critical mapping failure when it is unbound,
        and no declaration on another field may quietly downgrade that."""
        for kind in DocumentKind:
            for field in schema_for(kind):
                if field.moot_when:
                    assert not field.required, f"{kind.value}.{field.name} is required and moot"


class TestTheFieldSaysWhatItIsFor:
    """Every column that can be asked about, not only the ones with odd names.

    This used to assert the opposite - that exactly four bank fields carried a
    sentence, being "the four an auditor could not be expected to know". The axis
    was wrong, and an auditor found the wrong end of it: they were asked to bind
    `Customer vatin` between two Arabic headings, a name nobody would call
    obscure, and could not tell why they were being asked or what saying "this
    file does not carry it" would cost.

    Obscurity was never the question. The copy only ever renders on a field the
    mapper could not settle, and there what an auditor needs is not what the
    column is called but what turns on getting it wrong - which is as unobvious
    for a transaction date as for a Dr/Cr marker. So the requirement moved to
    every mappable column of a kind that has a mapping screen, and is enforced in
    tests/test_a_count_says_what_it_is_counting.py where the rest of that screen's
    behaviour is pinned.

    What is kept here is the other half, which that rule cannot state: the four
    that are genuinely obscure have to explain the specific thing that makes them
    so, rather than passing the length check with a generality.
    """

    def test_the_obscure_bank_fields_still_explain_what_makes_them_obscure(self):
        purposes = {f.name: f.purpose for f in schema_for(DocumentKind.BANK_STATEMENT) if f.purpose}
        for name in ("direction", "counterparty_ref", "opening_balance", "closing_balance"):
            assert name in purposes, f"{name} lost the sentence that made it answerable"
        assert "one column with a Dr/Cr marker" in purposes["direction"]
        assert "traced to the payment that answers it" in purposes["counterparty_ref"]
        assert "walked from one end of the period to the other" in purposes["opening_balance"]
        assert "the walk has to arrive at" in purposes["closing_balance"]

    def test_the_direction_sentence_says_why_a_statement_might_not_have_one(self):
        purpose = next(f.purpose for f in schema_for(DocumentKind.BANK_STATEMENT) if f.name == "direction")
        assert "separate columns does not need one" in purpose


class TestWhatTheMapperStillGetsRight:
    def test_the_empty_column_the_bank_declares_loses_to_the_one_it_fills(self, statement):
        """Both read as the description on their headers alone. Only one of them
        carries anything, and binding the other would leave every narrative in
        the file unreadable - which is how the classification this unblocks
        would have declined without ever saying why."""
        binding = statement.by_field()["description"]
        assert binding.resolution is Resolution.MATCHED
        assert binding.header == "معلومات العملية"

    def test_both_amount_columns_are_bound_the_right_way_round(self, statement):
        bound = statement.by_field()
        assert bound["deposit_amount"].header == "الدائن"
        assert bound["withdrawal_amount"].header == "المدين"


class TestTheClassifierHasAnOpinionAboutAnArabicStatement:
    """Not for the click - a file dropped on the Bank statement card is already
    stated - but so that a file dropped on the *wrong* card can be contradicted.

    The concept list for a bank statement was English-only while the trial
    balance directly above it was bilingual and wanted the same three words. An
    Arabic statement therefore scored zero against every shape the engine knows,
    the classifier came back with no opinion at all, and a statement filed as a
    sales register would have been accepted in silence: the one check that
    exists to catch that mistake had nothing to say.
    """

    def _sheet(self):
        from app.ingest.classify import classify_sheet

        rows = [
            [],
            ["", "أسم البنك", "BANK YOOY"],
            ["", "رقم الحساب", "-"],
            ["", "فتره الكشف", "من", "2024/01/01", "إلى", "2024/03/31"],
            [],
            ARABIC_STATEMENT,
            ["", "1", "", "", "01/01/2024", "", "SAR", "", "5000000", "5000383.25", "تحويل داخلي"],
        ]
        return classify_sheet("Sheet1", rows)

    def test_it_is_read_as_a_bank_statement(self):
        found = self._sheet()
        assert found.kind is DocumentKind.BANK_STATEMENT
        assert found.confident, found.reason

    def test_it_says_what_it_recognised(self):
        """The reason is what an auditor argues with, so it names the evidence
        rather than asserting a verdict."""
        assert "expected column(s) present" in self._sheet().reason

    def test_the_words_are_the_ones_the_trial_balance_already_had(self):
        """Stated as a test because the fix is a vocabulary, and a vocabulary
        that drifts apart from its neighbour is how this happened."""
        from app.ingest.classify import _HEADER_CONCEPTS

        bank = {word for group in _HEADER_CONCEPTS[DocumentKind.BANK_STATEMENT] for word in group}
        trial = {word for group in _HEADER_CONCEPTS[DocumentKind.TRIAL_BALANCE] for word in group}
        assert {"مدين", "دائن"} <= bank & trial


class TestTheTwoScansAgree:
    def test_the_classifier_looks_at_least_as_deep_as_the_parser(self):
        """The invariant worth holding: whatever the parser can find a header
        row in, the classifier must be able to have an opinion about. They
        differed by three rows, so a statement with its bank name, account
        number and period above the table had its headings on row thirteen,
        parsed perfectly, and was scored against the twelve rows above them."""
        import inspect

        from app.ingest import classify, mapper

        parser = inspect.signature(mapper.find_header_row).parameters["scan"].default
        assert classify.HEADER_SCAN >= parser
