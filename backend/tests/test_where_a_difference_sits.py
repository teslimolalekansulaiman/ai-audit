"""Putting a residual on rows, where there are rows on both sides to put it on.

`app.investigation.breakdown` says of a residual that nothing is behind it and
that naming transactions there would be inventing the cause the number exists
to say nobody has. That is right about the comparisons it was written for: one
side of those is a box on a return, and a box has no rows at all, so anything
named would have been chosen for summing to the residual.

Six comparisons put two populations against each other, and there the question
has an answer that is not a choice. Every row on both sides falls into exactly
one group by a key its own file states; the groups add back to the difference;
nothing is selected and nothing is dropped. What that buys is the difference
between "exports differ from the declarations customs cleared by 9,375.05,
reconcile this" and "one shipment of 25.486 tonnes, cleared at 62,817.23 and
invoiced at 53,442.23" - which is a question a taxpayer can answer.

The distinction the tests below hold to is that a group only one side wrote
under is not a difference. It is an alignment nobody made, and reporting the
two as one thing would be the invention wearing a different hat.
"""

from decimal import Decimal

from app.investigation.breakdown import NOTHING_BEHIND_IT, _residual_basis
from app.investigation.reconciliation import _located
from app.rules.alignment import partition, quantity_key

D = Decimal


def split(left, right, *, key_label="quantity"):
    return partition(
        [(k, D(v)) for k, v in left],
        [(k, D(v)) for k, v in right],
        key_label=key_label,
    )


#: The case this was written from. Thirteen customs declarations against eight
#: invoices: one shipment priced differently on the two documents, one quantity
#: the two files write differently, and ten declarations the listing covers in
#: three invoices.
CUSTOMS = [
    ("25.486", "62817.23"),
    ("20", "80000"),
    *[("26.125", "111684.38")] * 10,
    ("103.44", "284460"),
]
LISTING = [
    ("25", "80000"),
    ("103.44", "284460"),
    ("103.44", "284460"),
    ("25.486", "53442.23"),
    ("78.375", "335053.13"),
    ("78.375", "335053.13"),
    ("104.5", "446737.50"),
    ("103.44", "-284460"),
]


class TestTheBucketsAddBackToTheDifference:
    """The invariant the whole thing rests on. A partition that did not would
    be a selection wearing the word partition."""

    def test_the_two_parts_come_to_the_raw_difference(self):
        got = split(LISTING, CUSTOMS)
        raw = sum(D(v) for _, v in LISTING) - sum(D(v) for _, v in CUSTOMS)

        assert got.total == raw

    def test_every_row_is_placed_somewhere(self):
        got = split(LISTING, CUSTOMS)

        assert got.placed == len(LISTING) + len(CUSTOMS)
        assert got.unplaced == 0

    def test_it_holds_when_nothing_aligns_at_all(self):
        got = split([("a", "100")], [("b", "40")])

        assert got.disagreeing == ()
        assert got.total == D("60")


class TestWhereTheDifferenceActuallySits:
    def test_a_quantity_both_files_wrote_under_is_where_it_is_located(self):
        got = split(LISTING, CUSTOMS)

        assert [g.key for g in got.disagreeing] == ["25.486"]
        assert got.located == D("-9375.00")

    def test_the_group_carries_both_sides_so_the_question_can_be_asked(self):
        got = split(LISTING, CUSTOMS)
        worst = got.disagreeing[0]

        assert worst.left == D("53442.23")
        assert worst.right == D("62817.23")
        assert worst.left_rows == 1 and worst.right_rows == 1

    def test_a_quantity_that_agrees_is_not_a_difference(self):
        """103.44 is three invoices and a credit note on one side and one
        declaration on the other, and they come to the same figure."""
        got = split(LISTING, CUSTOMS)

        assert "103.44" not in [g.key for g in got.disagreeing]

    def test_the_worst_group_is_first(self):
        got = split(
            [("a", "100"), ("b", "100")],
            [("a", "90"), ("b", "1")],
        )

        assert [g.key for g in got.disagreeing] == ["b", "a"]


class TestAnAlignmentNobodyMadeIsNotADifference:
    """The line this must not cross. Ten declarations the listing writes as
    three invoices are the same goods counted differently, and reporting them
    as 1.1 million of unaccounted exports would be worse than saying nothing.
    """

    def test_a_key_only_one_side_wrote_under_is_kept_apart(self):
        got = split(LISTING, CUSTOMS)

        assert {g.key for g in got.only_right} == {"20", "26.125"}
        assert {g.key for g in got.only_left} == {"25", "78.375", "104.5"}

    def test_and_is_never_counted_as_located(self):
        got = split(LISTING, CUSTOMS)

        assert got.located == D("-9375.00")
        assert got.unaligned == D("-0.04")

    def test_the_two_unaligned_sides_nearly_cancel_which_is_the_point(self):
        """Both sides carry about the same value under keys the other did not
        write. That is what the same goods counted differently looks like, and
        it is visible precisely because the two are not added together."""
        got = split(LISTING, CUSTOMS)

        assert abs(got.unaligned) < D("1.00")


class TestTheKeyIsNeverTheValue:
    def test_a_quantity_is_normalised_so_trailing_zeros_match(self):
        assert quantity_key(D("26.1250")) == quantity_key(D("26.125"))

    def test_a_round_number_is_written_out_rather_than_as_an_exponent(self):
        """`normalize` turns twenty into 2E+1, and this key is read by a person
        as well as grouped on."""
        assert quantity_key(D("20")) == "20"

    def test_a_file_that_states_no_quantity_states_no_key(self):
        assert quantity_key(None) is None

    def test_a_stated_zero_is_a_key(self):
        assert quantity_key(D("0")) == "0"


class TestRowsWithNoKeyAreReportedRatherThanDropped:
    def test_they_are_counted_on_the_side_they_came_from(self):
        got = split([(None, "500"), ("a", "100")], [("a", "100")])

        assert got.left_unkeyed == D("500")
        assert got.left_unkeyed_rows == 1

    def test_they_still_reach_the_total(self):
        got = split([(None, "500"), ("a", "100")], [("a", "100")])

        assert got.total == D("500")

    def test_an_alignment_that_placed_too_little_does_not_speak(self):
        """A partition that keyed two rows out of ten and found a difference on
        one of them has found something about those rows and nothing about the
        comparison."""
        got = split([(None, "100")] * 9 + [("a", "10")], [("a", "4")])

        assert not got.speaks

    def test_one_that_placed_most_of_it_does(self):
        got = split([("a", "10")] * 9 + [(None, "100")], [("a", "4")])

        assert got.speaks

    def test_an_empty_comparison_speaks_about_nothing(self):
        assert not split([], []).speaks


class TestWhatIsStored:
    def bridge(self, left, right):
        class Bridge:
            partition = split(left, right)

        return Bridge()

    def test_a_partition_that_speaks_is_written(self):
        stored = _located(self.bridge(LISTING, CUSTOMS))

        assert stored["located"] == "-9375.00"
        assert stored["groups"][0]["key"] == "25.486"
        assert stored["groups"][0]["difference"] == "-9375.00"

    def test_the_unaligned_keys_are_stored_apart_from_the_groups(self):
        stored = _located(self.bridge(LISTING, CUSTOMS))

        assert {g["key"] for g in stored["only_reconstructed"]} == {"20", "26.125"}
        assert all(g["key"] != "26.125" for g in stored["groups"])

    def test_one_that_does_not_speak_is_not_written(self):
        stored = _located(self.bridge([(None, "100")] * 9 + [("a", "10")], [("a", "4")]))

        assert stored == {}

    def test_a_bridge_with_no_alignment_stores_nothing(self):
        class Bare:
            pass

        assert _located(Bare()) == {}
        assert _located(None) == {}


class TestTheBreakdownKeepsItsRefusalWhereItApplies:
    class Record:
        kind = "SALES"
        label = "Value of taxable supplies"
        located: dict = {}

    def test_a_comparison_against_a_box_still_says_nothing_is_behind_it(self):
        assert _residual_basis(self.Record()) == NOTHING_BEHIND_IT

    def test_an_empty_partition_is_the_same_as_none(self):
        record = self.Record()
        record.located = {"key": "quantity", "groups": []}

        assert _residual_basis(record) == NOTHING_BEHIND_IT

    def test_where_there_is_one_it_says_where_the_difference_sits(self):
        record = self.Record()
        record.located = _located(type("B", (), {"partition": split(LISTING, CUSTOMS)})())
        said = _residual_basis(record)

        assert "25.486" in said
        assert "62817.23" in said and "53442.23" in said

    def test_and_still_refuses_to_call_it_a_cause(self):
        record = self.Record()
        record.located = _located(type("B", (), {"partition": split(LISTING, CUSTOMS)})())
        said = _residual_basis(record)

        assert "Nothing here is a cause" in said
        assert "alignment nobody has made rather than a difference" in said
