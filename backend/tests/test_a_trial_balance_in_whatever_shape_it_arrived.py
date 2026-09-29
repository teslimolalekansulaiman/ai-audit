"""The shapes a real trial balance is exported in, all read as the same six figures.

There is no standard trial balance. The schema knew one layout - a debit and a
credit column for each of the opening, the movement and the closing - and every
check above it reads those six. Plenty of systems export one signed column per
tier instead, and plenty export one movement column with a Dr/Cr marker beside
it. Against those, an engine that knows only the six-column form does not simply
read less: it holds the auditor at a confirmation screen over columns it has no
name for, and reports a perfectly ordinary export as one missing four columns.

So the conversion happens once, in the parser, and nothing downstream learns a
second layout. What is tested here is that each shape lands in the same place -
and, for the one shape where something is genuinely lost, that it does *not*.

The lossless three and the lossy one are the whole design:

* A **signed balance** splits exactly. A balance is a position and a position
  stands on one side, so -5,000 is a credit of 5,000 and there is no second
  reading.
* A **movement with a marker** splits exactly. The marker is the file's own
  statement of the side.
* A **movement column headed for a side** is that side, with a negative figure
  in it meaning the other - the same convention a bank uses when it writes a
  withdrawal negative in its deposits column.
* A **single unmarked signed movement** does not split at all. It is the two
  sides already cancelled against each other: an account billed a million and
  settled a million moved by nothing. It is kept as a net figure so that the
  comparisons needing one side alone find nothing there and say so, rather than
  reporting a net figure as a gross one.
"""

from decimal import Decimal

from app.ingest.statements import parse_trial_balance


def _csv(rows: list[str]) -> bytes:
    return "\n".join(rows).encode()


#: One signed column per tier, and no marker anywhere. The commonest export
#: outside the six-column form, and the one that loses something.
SIGNED = [
    "Account code,Account name,Opening balance,Movement,Closing balance",
    "4100,Sales,-120000.00,-45000.00,-165000.00",
    "1200,Receivables,80000.00,12500.00,92500.00",
    "2110,VAT payable,0.00,-6750.00,-6750.00",
]

#: One movement column with the side written beside it, in Arabic, which is how
#: the registers this engine is given are usually headed.
MARKED = [
    "رمز الحساب,اسم الحساب,الرصيد الافتتاحي,الحركة,نوع الحركة,الرصيد النهائي",
    "4100,المبيعات,-120000.00,45000.00,دائن,-165000.00",
    "1200,الذمم المدينة,80000.00,12500.00,مدين,92500.00",
]

#: Balances in pairs, and the movement in one column headed for a side.
HEADED = [
    "Account code,Account name,Opening debit,Opening credit,Debit,Closing debit,Closing credit",
    "4100,Sales,0.00,120000.00,-45000.00,0.00,165000.00",
    "1200,Receivables,80000.00,0.00,12500.00,92500.00,0.00",
]

#: The six-column form, which nothing here may change. A reversal posted to an
#: account with nothing on the other side leaves the credit cell blank, and the
#: negative in the debit column is what the taxpayer's own system wrote there.
SIX = [
    "Account code,Account name,Opening debit,Opening credit,Period debit,Period credit,"
    "Closing debit,Closing credit",
    "4100,Sales,0.00,120000.00,-500.00,,0.00,165000.00",
    "1200,Receivables,80000.00,0.00,12500.00,3000.00,92500.00,0.00",
]


class TestASignedBalanceSplitsBySign:
    def test_a_negative_balance_is_a_credit_balance(self):
        book = parse_trial_balance(_csv(SIGNED))
        assert book.error is None
        sales = book.accounts[0]
        assert sales.opening_debit is None
        assert sales.opening_credit == Decimal("120000.00")
        assert sales.closing_debit is None
        assert sales.closing_credit == Decimal("165000.00")

    def test_a_positive_balance_is_a_debit_balance(self):
        receivables = parse_trial_balance(_csv(SIGNED)).accounts[1]
        assert receivables.opening_debit == Decimal("80000.00")
        assert receivables.opening_credit is None
        assert receivables.closing_debit == Decimal("92500.00")
        assert receivables.closing_credit is None

    def test_a_stated_zero_is_a_stated_balance_and_not_a_silence(self):
        """The distinction every check on this file rests on. An account that
        opened at nothing and an account whose opening the file never gave are
        different answers, and the second is what ``NOT_RUN`` is for."""
        vat = parse_trial_balance(_csv(SIGNED)).accounts[2]
        assert vat.opening_debit == Decimal("0.00")
        assert vat.opening_credit is None

    def test_the_two_sides_of_the_file_can_therefore_be_totalled(self):
        """DATA-004 asks whether the thing balances, and on this shape it used
        to have nothing to add up."""
        book = parse_trial_balance(_csv(SIGNED))
        assert book.total_debits == Decimal("92500.00")
        assert book.total_credits == Decimal("171750.00")


class TestAMovementWithAMarkerSplitsExactly:
    def test_the_marker_puts_the_figure_on_its_side(self):
        book = parse_trial_balance(_csv(MARKED))
        assert book.error is None
        sales, receivables = book.accounts
        assert (sales.period_debit, sales.period_credit) == (None, Decimal("45000.00"))
        assert (receivables.period_debit, receivables.period_credit) == (Decimal("12500.00"), None)

    def test_and_nothing_is_left_net(self):
        """The point of the marker. A file carrying one is a file where every
        comparison runs, including the ones that need a single side."""
        assert all(a.period_net is None for a in parse_trial_balance(_csv(MARKED)).accounts)

    def test_a_marker_that_disagrees_with_the_sign_is_still_the_marker(self):
        """The marker is what the file *said*; the sign is an inference from a
        convention it never declared. Where they contradict each other, the
        statement wins and the magnitude comes with it."""
        book = parse_trial_balance(
            _csv(
                [
                    "Account code,Account name,Movement,Dr/Cr",
                    "4100,Sales,-45000.00,Dr",
                ]
            )
        )
        account = book.accounts[0]
        assert (account.period_debit, account.period_credit) == (Decimal("45000.00"), None)
        assert account.period_net is None

    def test_a_marker_nothing_can_read_leaves_the_movement_net(self):
        """A closed vocabulary that meets a word it does not know degrades to
        the weaker reading rather than guessing a side. Which side a posting
        fell on is not something to be got nearly right."""
        book = parse_trial_balance(
            _csv(
                [
                    "Account code,Account name,Movement,Dr/Cr",
                    "4100,Sales,-45000.00,Soll",
                ]
            )
        )
        account = book.accounts[0]
        assert (account.period_debit, account.period_credit) == (None, None)
        assert account.period_net == Decimal("-45000.00")


class TestAColumnHeadedForOneSide:
    def test_a_positive_figure_stays_on_the_side_the_heading_named(self):
        receivables = parse_trial_balance(_csv(HEADED)).accounts[1]
        assert (receivables.period_debit, receivables.period_credit) == (Decimal("12500.00"), None)
        assert receivables.period_net is None

    def test_a_negative_figure_under_it_is_the_other_side(self):
        sales = parse_trial_balance(_csv(HEADED)).accounts[0]
        assert (sales.period_debit, sales.period_credit) == (None, Decimal("45000.00"))
        assert sales.period_net is None


class TestAnUnmarkedSignedMovementStaysNet:
    def test_it_does_not_reach_the_two_movement_columns(self):
        """The defect the whole separation exists to prevent. A net movement
        written into ``period_debit`` is a figure this engine inferred sitting
        in a column whose entire meaning is that the file stated it, and every
        comparison needing one side would read it as a gross figure."""
        for account in parse_trial_balance(_csv(SIGNED)).accounts:
            assert account.period_debit is None
            assert account.period_credit is None

    def test_it_is_kept_rather_than_discarded(self):
        """It answers a real question - what the account moved by - and a file
        stating it is not a file stating nothing."""
        sales, receivables, vat = parse_trial_balance(_csv(SIGNED)).accounts
        assert sales.period_net == Decimal("-45000.00")
        assert receivables.period_net == Decimal("12500.00")
        assert vat.period_net == Decimal("-6750.00")

    def test_and_netting_still_answers_from_it(self):
        """``period_movement`` asks debit less credit, which is exactly what a
        net column already is. The checks that only need the net are unaffected
        by which shape arrived."""
        sales = parse_trial_balance(_csv(SIGNED)).accounts[0]
        assert sales.period_movement == Decimal("-45000.00")
        assert sales.states_movement

    def test_an_account_stating_nothing_says_so(self):
        book = parse_trial_balance(
            _csv(
                [
                    "Account code,Account name,Closing balance",
                    "4100,Sales,-165000.00",
                ]
            )
        )
        assert book.accounts[0].states_movement is False
        assert book.accounts[0].period_movement == Decimal("0.00")


class TestTheSixColumnFormIsUntouched:
    """Every conversion above applies to a file that wrote one column where the
    schema expected two. A file that wrote both is read exactly as it always
    was, because the shape is a fact about the file and is read from the
    mapping rather than guessed from a blank cell."""

    def test_a_negative_debit_beside_a_blank_credit_stays_a_negative_debit(self):
        sales = parse_trial_balance(_csv(SIX)).accounts[0]
        assert sales.period_debit == Decimal("-500.00")
        assert sales.period_credit is None
        assert sales.period_net is None

    def test_both_sides_are_carried_where_both_are_stated(self):
        receivables = parse_trial_balance(_csv(SIX)).accounts[1]
        assert (receivables.period_debit, receivables.period_credit) == (
            Decimal("12500.00"),
            Decimal("3000.00"),
        )
        assert receivables.period_net is None


class TestWhatTheFileIsNotMissing:
    """A structure check reports the columns an export failed to supply, and an
    export that supplied them in another shape did not fail to supply them.

    Both directions of this were wrong, and both were visible to the auditor as
    a screen saying the file was short of columns it never needed to carry.
    """

    def test_a_signed_export_is_not_missing_the_columns_it_wrote_as_one(self):
        book = parse_trial_balance(_csv(SIGNED))
        assert "opening_debit" not in book.missing_fields
        assert "opening_credit" not in book.missing_fields
        assert "closing_debit" not in book.missing_fields
        assert "closing_credit" not in book.missing_fields
        assert "period_debit" not in book.missing_fields
        assert "period_credit" not in book.missing_fields

    def test_but_the_absent_marker_is_still_reported(self):
        """It is a real absence with a real consequence: without it the
        movement is net, and two comparisons cannot run. An incompleteness that
        is visible is a limitation; one that is silent is a false pass."""
        assert "movement_direction" in parse_trial_balance(_csv(SIGNED)).missing_fields

    def test_a_six_column_export_is_not_missing_the_single_column_variants(self):
        book = parse_trial_balance(_csv(SIX))
        for name in ("opening_balance", "period_movement", "movement_direction", "closing_balance"):
            assert name not in book.missing_fields


class TestAColumnTwoFieldsBothClaim:
    """The other way a structure gets read wrong, and the quieter one.

    Everything above is about a file writing one column where the schema
    expected two. This is a file writing a heading that several of the schema's
    columns answer to equally well - and the failure it used to produce was the
    worst kind, because every figure in it was plausible.

    A trial balance whose only figure column says "Balance" scores identically
    against the opening debit, the opening credit, the closing pair and the two
    single-column variants: the word sits inside all of their vocabularies. The
    allocator handed it to whichever the schema declared first, at full
    confidence, and a closing position was filed as an opening one. Nothing
    downstream can detect that. The figures are real, the shape is right, and
    the period is wrong.
    """

    def test_a_bare_balance_column_is_the_closing_position(self):
        """What a balance is on a document with a period on its header. Written
        into the vocabulary rather than settled on score, because a tie between
        six fields is not something to resolve by declaration order."""
        book = parse_trial_balance(
            _csv(["Code,Name,Balance", "4000,Sales,-1020000", "1200,Receivables,150000"])
        )
        sales, receivables = book.accounts
        assert sales.closing_credit == Decimal("1020000.00")
        assert receivables.closing_debit == Decimal("150000.00")

    def test_and_it_is_not_read_as_an_opening_one(self):
        """Stated separately because this is the defect, not the feature."""
        for account in parse_trial_balance(_csv(["Code,Name,Balance", "4000,Sales,-1020000"])).accounts:
            assert account.opening_debit is None
            assert account.opening_credit is None

    def test_a_heading_two_fields_read_equally_well_is_asked_about(self):
        """The general case, for headings no vocabulary settles. Two fields
        that read one column identically are a coin toss, and a coin toss over
        which period a figure belongs to is not something to make silently."""
        from app.domain.documents import DocumentKind
        from app.ingest.mapper import Resolution, map_headers

        mapping = map_headers(
            ["Account code", "Account name", "Debit balance"],
            DocumentKind.TRIAL_BALANCE,
            header_row=0,
        )
        claimed = [b for b in mapping.bindings if b.bound and b.header == "Debit balance"]
        asked = [b for b in mapping.bindings if b.resolution is Resolution.AMBIGUOUS]
        assert not claimed or asked, "a column two fields read equally well was bound without asking"

    def test_a_file_whose_figures_nothing_could_read_becomes_a_question(self):
        """Not a refusal and not a silent pass. An optional column the
        vocabulary failed on is unresolved rather than ambiguous, and the
        confirmation screen used to ask only about ambiguous and required
        ones - so a trial balance whose every figure column was headed in a
        spelling nobody knew bound its account codes, produced rows, answered
        nothing, and offered no way to fix it."""
        book = parse_trial_balance(
            _csv(
                [
                    "Acc No,Desc,Op. Bal Dr,Op. Bal Cr,Cl. Bal Dr,Cl. Bal Cr",
                    "4000,Sales,0,120000,0,1020000",
                ]
            )
        )
        assert book.error is None, "a real trial balance is not refused over a heading"
        assert book.mapping.figures_unbound is True
        assert book.mapping.complete is False, "it has to reach the auditor's screen"

    def test_a_file_whose_figures_bound_is_not_asked_about(self):
        book = parse_trial_balance(_csv(SIX))
        assert book.mapping.figures_unbound is False
        assert book.mapping.complete is True
