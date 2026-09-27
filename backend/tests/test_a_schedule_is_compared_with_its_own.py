"""The comparison between a blank schedule and the one that came back.

Three faults met on one case and produced one screen, and the screen was wrong
in both directions at once: a trial balance short of a single column was
reported as eleven columns removed, and an export listing that came back
exactly as it went out was reported as not checked at all.

None of the three is about those two files. Each is a way the comparison can be
put against the wrong thing, or read the right thing wrongly, and every one of
them reaches any case with more than one schedule out at a time.

The header rows below are the shape of a real pair of files and none of their
contents: an Arabic trial balance writes its headings over two rows, and that
layout - a group spanning its leaves - is what this has to read. The figures
under them belong to a taxpayer and are not needed to test a header.
"""

import pytest

from app.investigation.completeness import (
    SheetShape,
    _header_band,
    _pair,
    compare_shape,
)

#: A trial balance as one is actually written: a merged period banner, then the
#: headings, then the leaves beneath them.
TB_TEMPLATE = [
    ["01.10.2025 31.12.2025", "", "", "", "", "", "", "", "", ""],
    ["الرقم", "الاسم", "", "", "الرصيد الافتتاحي", "", "الحركة", "", "الرصيد النهائي", ""],
    ["", "", "", "", "مدين", "دائن", "مدين", "دائن", "مدين", "دائن"],
]

#: The same schedule back, one column short: the closing credit is gone.
TB_RETURNED = [
    ["01.10.2025 31.12.2025", "", "", "", "", "", "", "", ""],
    ["الرقم", "الاسم", "", "", "الرصيد الافتتاحي", "", "الحركة", "", "الرصيد النهائي"],
    ["", "", "", "", "مدين", "دائن", "مدين", "دائن", "مدين"],
    ["1111010001", "ص ل و", "", "SAR", "0", "0", "450652", "450652", "0"],
]

#: An export listing: one header row, under a blank banner.
EXPORTS = [
    ["", "", "", "", ""],
    ["تاريخ الفاتورة", "رقم الفاتورة", "اسم العميل", "الكمية", "الوحدة"],
    ["2025-11-02", "250300030", "Customer 25", "25", "طن"],
]


def shape(rows, name="Sheet1"):
    return SheetShape(sheet_name=name, headers=tuple(_header_band(rows)))


class TestAHeaderIsFoundByWhatItWritesIn:
    def test_a_banner_above_the_header_does_not_become_the_header(self):
        """The counting bug, stated as what it did.

        The widest label row was compared against the *width of the sheet* of
        the best row so far, not against how much that row wrote. So the first
        acceptable row set a bar nothing could clear, and a schedule opening
        with a merged period banner had its columns read as the period.
        """
        got = _header_band(TB_TEMPLATE)

        assert "01.10.2025 31.12.2025" not in got, "the banner was read as a column"
        assert len(got) > 1

    def test_the_widest_row_wins_wherever_it_sits(self):
        rows = [["a title"], ["", ""], ["one", "two", "three"]]

        assert _header_band(rows) == ["one", "two", "three"]

    def test_a_single_header_row_is_left_alone(self):
        assert _header_band(EXPORTS) == [
            "تاريخ الفاتورة",
            "رقم الفاتورة",
            "اسم العميل",
            "الكمية",
            "الوحدة",
        ]

    def test_rows_of_figures_are_never_the_header(self):
        rows = [["name", "debit"], ["1111", "450652"]]

        assert _header_band(rows) == ["name", "debit"]


class TestAHeaderWrittenOverTwoRowsIsOne:
    def test_a_group_reaches_the_leaves_beneath_it(self):
        got = _header_band(TB_TEMPLATE)

        assert "الرصيد الافتتاحي / مدين" in got
        assert "الرصيد النهائي / دائن" in got

    def test_a_column_spanning_both_tiers_is_itself(self):
        """An account number is not "the heading to its left, slash, nothing"."""
        got = _header_band(TB_TEMPLATE)

        assert "الرقم" in got
        assert "الاسم" in got

    def test_a_banner_and_a_header_are_not_two_tiers(self):
        """A title writes where the header already does, so it adds nothing.

        This is the test that keeps the banding rule from swallowing the very
        row the counting fix exists to skip.
        """
        got = _header_band(TB_TEMPLATE)

        assert not any("01.10.2025" in label for label in got)

    def test_the_leaves_alone_would_not_have_been_enough(self):
        """Read as one row, this schedule is debit, credit, debit, credit..."""
        got = _header_band(TB_TEMPLATE)

        assert len(set(got)) == len(got), f"a column name repeats: {got}"


class TestTheOneMissingColumnIsFound:
    def test_one_column_short_is_reported_as_one(self):
        gaps = compare_shape(shape(TB_TEMPLATE), "trial balance.xlsx", shape(TB_RETURNED))
        removed = [gap for gap in gaps if gap.code.value == "COLUMNS_REMOVED"]

        assert len(removed) == 1
        assert removed[0].evidence == ("الرصيد النهائي / دائن",)

    def test_an_unchanged_schedule_reports_nothing(self):
        assert compare_shape(shape(EXPORTS), "exports.xlsx", shape(EXPORTS)) == []

    def test_a_repeated_column_name_cannot_hide_a_removal(self):
        """Counted, not set-tested. Two of three credits is a difference."""
        sent = SheetShape("S", ("debit", "credit", "debit", "credit"))
        back = SheetShape("S", ("debit", "credit", "debit"))

        removed = [g for g in compare_shape(sent, "f.xlsx", back) if g.code.value == "COLUMNS_REMOVED"]

        assert len(removed) == 1
        assert removed[0].evidence == ("credit",)


class TestASheetNameThatNamesEverythingNamesNothing:
    def test_a_name_two_returns_share_is_not_evidence(self):
        """Every workbook a spreadsheet makes is called Sheet1.

        With two schedules out and two back, the name matched both and the
        first won - which is how an export template came to be compared with a
        trial balance and reported as eleven columns removed.
        """
        returned = [("tb.xlsx", shape(TB_RETURNED)), ("exports.xlsx", shape(EXPORTS))]

        got = _pair(shape(EXPORTS), returned, filename="exports-template.xlsx")

        assert got is not None
        assert got[0] == "exports.xlsx", "paired to the wrong file on a shared sheet name"

    def test_a_distinctive_name_still_settles_it(self):
        returned = [("a.xlsx", shape(EXPORTS, "Exports")), ("b.xlsx", shape(TB_RETURNED, "TB"))]

        got = _pair(shape(EXPORTS, "Exports"), returned)

        assert got is not None and got[0] == "a.xlsx"

    def test_a_template_nothing_resembles_is_not_paired(self):
        """Better to report a schedule as never returned than to diff it
        against an unrelated file and call the result a shortfall."""
        returned = [("tb.xlsx", shape(TB_RETURNED))]

        assert _pair(shape(EXPORTS), returned, filename="exports-template.xlsx") is None

    def test_one_arrival_answers_one_schedule(self):
        returned = [("tb.xlsx", shape(TB_RETURNED))]
        claimed = {("tb.xlsx", "Sheet1")}

        assert _pair(shape(TB_TEMPLATE), returned, taken=claimed) is None


class TestTheCaseThatWasReported:
    """Both schedules of that case, paired and compared the way the screen does."""

    def test_each_template_meets_its_own_file(self):
        templates = [
            ("TP-TB-Structure.xlsx", shape(TB_TEMPLATE)),
            ("TP_EXPORT_Structure.xlsx", shape(EXPORTS)),
        ]
        returned = [
            ("TP-TB wrong structure.xlsx", shape(TB_RETURNED)),
            ("TP EXPORT.xlsx", shape(EXPORTS)),
        ]

        claimed: set[tuple[str, str]] = set()
        verdicts = {}
        for name, template in templates:
            got = _pair(template, returned, filename=name, taken=claimed)
            assert got is not None, f"{name} was compared against nothing"
            claimed.add((got[0], got[1].sheet_name))
            verdicts[name] = (got[0], compare_shape(template, got[0], got[1]))

        tb_file, tb_gaps = verdicts["TP-TB-Structure.xlsx"]
        assert tb_file == "TP-TB wrong structure.xlsx"
        assert [gap.evidence for gap in tb_gaps] == [("الرصيد النهائي / دائن",)]

        export_file, export_gaps = verdicts["TP_EXPORT_Structure.xlsx"]
        assert export_file == "TP EXPORT.xlsx"
        assert export_gaps == [], "a schedule that came back as it went out is unchanged"


@pytest.mark.parametrize("rows", [[], [[]], [[None, None]], [["", "  "]]])
def test_a_sheet_with_no_header_says_so_rather_than_guessing(rows):
    assert _header_band(rows) == []


class TestEveryArrivalIsMeasuredAgainstSomething:
    """ "Always compare the structure requested against what was received."

    Two things stand behind that, and neither is a model.

    Where a blank schedule went out, the comparison is against that schedule.
    Where none did - which is most asks, including four of the five on the case
    that prompted this - it is against the canonical fields the analysis reads
    for that kind of document. That comparison always ran; it simply had
    nowhere to report, so a file whose every column had been read still showed
    "not checked".

    What is left genuinely uncheckable is a file the engine could not read as
    any kind it has a schema for. That one still says so, and must: it is what
    stops the other two answers being claimed for a file nobody read.
    """

    def test_the_basis_is_part_of_the_verdict(self):
        from app.investigation.completeness import ShapeBasis

        assert {basis.value for basis in ShapeBasis} == {"TEMPLATE", "SCHEMA", "NONE"}

    def test_the_two_comparisons_are_not_the_same_claim(self):
        """A file measured against the canonical fields has not been shown to
        have come back as it was asked for, and the screen must not say it has."""
        import pathlib

        panel = pathlib.Path("../frontend/src/components/investigation/CompletenessTab.tsx").read_text(
            encoding="utf-8"
        )
        assert "shapeBasis === 'TEMPLATE'" in panel
        assert "Has the columns needed" in panel

    def test_no_model_compares_the_columns(self):
        """Rule 1: structure is deterministic, and a column list is structure.

        The semantic half - reading an Arabic heading as the field it means -
        is the mapper's and is already done there, with the aliases and the
        scored search. A model asked to diff two column lists would be a model
        doing arithmetic, which rule 3 forbids, and would make a comparison
        that is exact today into one that varies by deployment.
        """
        import inspect

        from app.investigation import completeness

        source = inspect.getsource(completeness)
        for forbidden in ("LLMService", "ModelRole", "complete(", "llm."):
            assert forbidden not in source, (
                f"{forbidden!r} appears in the completeness comparison. Comparing two column "
                "lists is structure, and structure is Python's."
            )
