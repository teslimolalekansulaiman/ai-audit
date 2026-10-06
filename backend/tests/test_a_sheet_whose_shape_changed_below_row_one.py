"""The structure check reads one row, and reports on the whole sheet.

A sales register went back to the taxpayer on a template of eight columns. It
came back with those eight columns on row 1, the schedule beneath them, two
blank rows, and from line 129 a second table under its own header in another
language. The completeness screen said: *Did the taxpayer change the structure
of the documents? No - the schedule came back as sent.* Both halves of that are
literally true about row 1 and tell an auditor nothing about the file.

`compare_shape` is not wrong to read a header band; that is what a shape is.
The thing that reads to the bottom of a sheet is the parse, and the parse
already knows where it stopped. So the second table is raised as a difference
of its own, off the dataset, and the ask it belongs to goes incomplete - which
is rule 2 of this codebase applied to the screen rather than to a rule: a check
that looked at one row never reports that the sheet is unchanged.

Looking for the class of it rather than the file turned up two more silences,
and they are here too. A worksheet *added* to a schedule was reported nowhere:
the set recording which returned sheets answered a template was a local
variable of the pairing loop, discarded at the end of it, so SHEET_NOT_RETURNED
had no mirror. And a document no blank schedule went out for - which is most
documents on most cases - said nothing at all about the columns it carried that
the analysis does not read, although the parse records them.

The three together are what "the taxpayer changed the structure of this file"
can mean, and each is reported as the claim it actually is: rows nothing read
leave the ask incomplete, more in the file than was asked for does not.
"""

import pathlib
import uuid
from dataclasses import replace
from datetime import date

import pytest

from app.domain.documents import DocumentKind
from app.investigation import completeness, ingestion
from app.investigation.enums import DatasetKind, ParseStatus
from app.investigation.models import Dataset
from app.models import AuditCase, CaseDocument, Taxpayer


def _asked(kind: DocumentKind) -> completeness.Asked:
    return completeness.Asked(
        source=completeness.AskSource.REQUEST_ITEM,
        document_kind=kind,
        what=f"The {kind.value.lower()}",
        origin="REQ-001",
    )


async def _case_with(
    session,
    *,
    sources: list[dict],
    missing: list[str] | None = None,
    spare: list[str] | None = None,
) -> uuid.UUID:
    """A case carrying one current sales-register dataset built from ``sources``."""
    tin = f"30{uuid.uuid4().int % 10**8:08d}"
    taxpayer = Taxpayer(
        name="XYZ Trading Co.",
        tin=tin,
        vat_number=f"{tin}00103",
        contact_phone="+966500000000",
        contact_address="Riyadh",
        email="t@example.invalid",
    )
    session.add(taxpayer)
    await session.flush()
    case = AuditCase(
        case_number=f"VAT-2026-{uuid.uuid4().int % 100000:05d}",
        taxpayer_id=taxpayer.id,
        creation_reason="Second table test",
        tax_period_from=date(2025, 1, 1),
        tax_period_to=date(2025, 12, 31),
        audit_manager="B. Manager",
        audit_supervisor="C. Supervisor",
        audit_officer="A. Officer",
    )
    session.add(case)
    await session.flush()
    document = CaseDocument(
        case_id=case.id,
        document_kind=DocumentKind.SALES_REGISTER,
        filename="sales.xlsx",
        content_type="application/vnd.ms-excel",
        size_bytes=1,
        sha256=uuid.uuid4().hex,
        data=b"x",
    )
    session.add(document)
    await session.flush()
    session.add(
        Dataset(
            case_id=case.id,
            document_id=document.id,
            kind=DatasetKind.SALES_REGISTER,
            version=1,
            checksum=uuid.uuid4().hex,
            parse_status=ParseStatus.PARSED,
            is_current=True,
            missing_fields=missing or [],
            unmapped_columns=spare or [],
            sources=sources,
        )
    )
    await session.flush()
    return case.id


def _source(sheet: str, *, line: int | None = None, rows: int = 100) -> dict:
    source = {
        "document_id": str(uuid.uuid4()),
        "filename": "sales.xlsx",
        "sheet_name": sheet,
        "rows": rows,
    }
    if line is not None:
        source["second_table_row"] = line
    return source


class TestTheScreenStopsSayingUnchanged:
    async def test_a_sheet_with_a_second_table_is_a_difference(self, session):
        case_id = await _case_with(session, sources=[_source("Sheet1", line=129)])

        gaps, _ = await completeness._dataset_gaps(session, case_id, [_asked(DocumentKind.SALES_REGISTER)])

        assert [gap.code for gap in gaps] == [completeness.GapCode.SECOND_TABLE]

    async def test_the_ordinary_sheet_raises_nothing(self, session):
        """Which is nearly every file. A difference raised on all of them is a
        column of noise and the screen stops being read."""
        case_id = await _case_with(session, sources=[_source("Sheet1")])

        gaps, checked = await completeness._dataset_gaps(
            session, case_id, [_asked(DocumentKind.SALES_REGISTER)]
        )

        assert gaps == []
        # And it was looked at, which is the other half of rule 2: a file with
        # nothing wrong and a file nobody read must not produce the same blank.
        assert checked

    async def test_the_line_it_starts_on_is_named(self, session):
        case_id = await _case_with(session, sources=[_source("Register", line=129)])

        gaps, _ = await completeness._dataset_gaps(session, case_id, [_asked(DocumentKind.SALES_REGISTER)])

        assert gaps[0].evidence == ("sales.xlsx · Register, from line 129",)

    async def test_it_says_the_rows_below_were_not_read(self, session):
        """The consequence, not the observation. "This sheet has two tables" is
        a curiosity; "every total here is a total of the first one" is why an
        auditor stops and looks."""
        case_id = await _case_with(session, sources=[_source("Sheet1", line=129)])

        gaps, _ = await completeness._dataset_gaps(session, case_id, [_asked(DocumentKind.SALES_REGISTER)])

        assert "not read" in gaps[0].headline
        assert "total of the first table" in gaps[0].detail

    async def test_it_says_why_the_shape_comparison_missed_it(self, session):
        case_id = await _case_with(session, sources=[_source("Sheet1", line=129)])

        gaps, _ = await completeness._dataset_gaps(session, case_id, [_asked(DocumentKind.SALES_REGISTER)])

        assert "header row" in gaps[0].detail


class TestASheduleWeSentIsNoExemption:
    """The case on the screen that prompted this. The sales register was matched
    against the blank schedule it went out on, so its shape was measured the
    strong way - and the strong way reads a header band, which is exactly what
    a second table sits below. An ask on the template basis must not read as
    unchanged for having passed the comparison that cannot see this."""

    async def test_the_difference_is_raised_against_a_template_ask_too(self, session):
        asked = replace(_asked(DocumentKind.SALES_REGISTER), shape_basis=completeness.ShapeBasis.TEMPLATE)
        case_id = await _case_with(session, sources=[_source("Sheet1", line=129)])

        gaps, _ = await completeness._dataset_gaps(session, case_id, [asked])

        assert [gap.code for gap in gaps] == [completeness.GapCode.SECOND_TABLE]
        assert gaps[0].ask_key == asked.key

    async def test_and_it_still_leaves_the_ask_incomplete(self, session):
        """A column the file carries and the analysis does not read is withheld
        on this basis, because the template comparison already says it better.
        Rows nobody read are not that: no comparison says them at all."""
        assert completeness.GapCode.SECOND_TABLE in completeness._INCOMPLETE_CODES
        assert completeness.GapCode.COLUMNS_ADDED not in completeness._INCOMPLETE_CODES


class TestOneIssuePerCause:
    """Rule 4. Three sheets assembled the same way are one thing that happened."""

    async def test_three_sheets_are_one_difference(self, session):
        case_id = await _case_with(
            session,
            sources=[
                _source("Q1", line=129),
                _source("Q2", line=88),
                _source("Q3", line=204),
            ],
        )

        gaps, _ = await completeness._dataset_gaps(session, case_id, [_asked(DocumentKind.SALES_REGISTER)])

        assert len(gaps) == 1

    async def test_and_every_one_of_them_is_named_on_it(self, session):
        case_id = await _case_with(session, sources=[_source("Q1", line=129), _source("Q2", line=88)])

        gaps, _ = await completeness._dataset_gaps(session, case_id, [_asked(DocumentKind.SALES_REGISTER)])

        assert gaps[0].evidence == (
            "sales.xlsx · Q1, from line 129",
            "sales.xlsx · Q2, from line 88",
        )

    async def test_a_clean_sheet_beside_a_cut_one_is_not_named(self, session):
        case_id = await _case_with(session, sources=[_source("Q1"), _source("Q2", line=88)])

        gaps, _ = await completeness._dataset_gaps(session, case_id, [_asked(DocumentKind.SALES_REGISTER)])

        assert gaps[0].evidence == ("sales.xlsx · Q2, from line 88",)


class TestTheAskDoesNotReadAsAnswered:
    async def test_the_difference_carries_the_ask_it_belongs_to(self, session):
        asked = _asked(DocumentKind.SALES_REGISTER)
        case_id = await _case_with(session, sources=[_source("Sheet1", line=129)])

        gaps, _ = await completeness._dataset_gaps(session, case_id, [asked])

        assert gaps[0].ask_key == asked.key

    async def test_a_file_read_in_part_leaves_the_ask_incomplete(self):
        """What the screen and the chase letter both read off. A register the
        engine read 111 rows of out of 136 arrived, and is not whole."""
        assert completeness.GapCode.SECOND_TABLE in completeness._INCOMPLETE_CODES

    async def test_it_is_reported_against_the_file_and_not_the_taxpayer(self, session):
        """Rule 2b. How a workbook was assembled is a fact about the export."""
        case_id = await _case_with(session, sources=[_source("Sheet1", line=129)])

        gaps, _ = await completeness._dataset_gaps(session, case_id, [_asked(DocumentKind.SALES_REGISTER)])

        assert gaps[0].document_kind is DocumentKind.SALES_REGISTER
        assert "SAR" not in gaps[0].headline + gaps[0].detail


class TestItDeclaresItself:
    async def test_the_catalogue_names_the_comparison(self):
        """A comparison the code draws and the catalogue does not name is a
        check nobody can see ran."""
        assert any(check.code == "COMP-TABLES-001" for check in completeness.DECLARES)

    async def test_it_says_what_settles_it(self):
        declared = next(c for c in completeness.DECLARES if c.code == "COMP-TABLES-001")

        assert declared.settled_by
        assert "one table" in declared.settled_by[0]

    async def test_it_says_what_the_figures_are_worth(self):
        declared = next(c for c in completeness.DECLARES if c.code == "COMP-TABLES-001")

        assert "first table only" in declared.means


class TestTheRecordKeepsTheLine:
    """`_note_rows` is where a parse reaches the dataset, and a number is the
    only form of this that something can test."""

    def test_the_line_is_written_beside_the_row_count(self):
        dataset = Dataset(sources=[{"filename": "s.xlsx", "sheet_name": "A", "rows": 0}])

        ingestion._note_rows(dataset, 0, 111, second_table=129)

        assert dataset.sources[0] == {
            "filename": "s.xlsx",
            "sheet_name": "A",
            "rows": 111,
            "second_table_row": 129,
        }

    def test_a_sheet_with_one_table_carries_no_key_at_all(self):
        """Absent rather than null: the screen asks whether this happened, and
        a key that is always there answers a different question."""
        dataset = Dataset(sources=[{"filename": "s.xlsx", "sheet_name": "A", "rows": 0}])

        ingestion._note_rows(dataset, 0, 111)

        assert "second_table_row" not in dataset.sources[0]

    def test_a_source_index_nothing_was_read_for_is_left_alone(self):
        dataset = Dataset(sources=[{"filename": "s.xlsx", "sheet_name": "A", "rows": 0}])

        ingestion._note_rows(dataset, 4, 111, second_table=129)

        assert dataset.sources[0]["rows"] == 0


class TestEveryTabularReadingCarriesIt:
    """Not the register alone. One parser reads registers, bank statements,
    trial balances and customs extracts, and a second table is the same fact
    about any of them."""

    @pytest.mark.parametrize(
        "module, name",
        [
            ("app.ingest.registers", "ParsedRegister"),
            ("app.ingest.statements", "ParsedStatement"),
            ("app.ingest.statements", "ParsedTrialBalance"),
            ("app.ingest.customs", "ParsedCustomsRegister"),
        ],
    )
    def test_the_parsed_type_declares_the_field(self, module, name):
        import importlib

        parsed = getattr(importlib.import_module(module), name)

        assert "second_table_row" in parsed.__dataclass_fields__

    @pytest.mark.parametrize(
        "path",
        ["app/ingest/registers.py", "app/ingest/statements.py", "app/ingest/customs.py"],
    )
    def test_every_construction_site_carries_it(self, path):
        """A field declared and left at its default on one of four branches is
        a sheet that silently reports one table."""
        source = pathlib.Path(path).read_text()

        assert source.count("second_table_row=table.second_table_row") == source.count(
            "skipped=list(table.skipped)"
        ) + source.count("skipped=[SkippedRow(s.row_number, s.reason) for s in table.skipped]")


class TestTheScreenReadsTheSameCode:
    """The badge is where an auditor meets this, and a code the screen does not
    know renders as 'Changed' - true, and the one word that loses the point."""

    SCREEN = pathlib.Path("../frontend/src/components/investigation/CompletenessTab.tsx")

    def test_the_shape_column_claims_it(self):
        assert "'SECOND_TABLE'" in self.SCREEN.read_text()

    def test_it_is_ranked_before_the_column_differences(self):
        """Because it is the only difference that changes every figure without
        changing anything an auditor can see."""
        text = self.SCREEN.read_text()

        assert text.index("gap.code === 'SECOND_TABLE'") < text.index("gap.code === 'COLUMNS_REMOVED'")

    def test_it_reads_as_a_shortfall_rather_than_a_decoration(self):
        text = self.SCREEN.read_text()
        at = text.index("gap.code === 'SECOND_TABLE'")

        assert "tone: 'short'" in text[at : at + 400]


class TestAWorksheetNobodySent:
    """The mirror of SHEET_NOT_RETURNED, which for a long time did not exist.

    `claimed` was a local variable of the pairing loop and was thrown away at
    the end of it, so a returned sheet that paired with no template was never
    looked at again. A taxpayer who filled the schedule in and added a summary
    tab beside it changed the structure of the file, and the screen said so
    nowhere.
    """

    def _shape(self, sheet: str, *headers: str) -> completeness.SheetShape:
        return completeness.SheetShape(sheet_name=sheet, headers=headers or ("a", "b"))

    def test_a_sheet_that_answered_nothing_we_sent_is_reported(self):
        gaps = completeness._sheets_added(
            [("sales.xlsx", self._shape("Register")), ("sales.xlsx", self._shape("Workings"))],
            {("sales.xlsx", "Register")},
            {"sales.xlsx": "TEMPLATE:the schedule"},
        )

        assert [gap.code for gap in gaps] == [completeness.GapCode.SHEET_ADDED]
        assert gaps[0].evidence == ("Workings",)

    def test_the_sheet_that_did_answer_is_not_one(self):
        gaps = completeness._sheets_added(
            [("sales.xlsx", self._shape("Register"))],
            {("sales.xlsx", "Register")},
            {"sales.xlsx": "TEMPLATE:the schedule"},
        )

        assert gaps == []

    def test_a_file_that_answered_no_schedule_is_left_alone(self):
        """Every other received sheet belongs to a document nobody sent a
        template for. Calling it an addition would report a bank statement as an
        unexpected worksheet on a sales register."""
        gaps = completeness._sheets_added(
            [("bank.xlsx", self._shape("Statement"))],
            set(),
            {"sales.xlsx": "TEMPLATE:the schedule"},
        )

        assert gaps == []

    def test_a_sheet_claimed_by_another_schedule_is_not_added(self):
        """Two schedules answered by one workbook. From where the first one
        stands the second's sheet is unclaimed, which is why this runs after the
        whole loop rather than inside it."""
        gaps = completeness._sheets_added(
            [("both.xlsx", self._shape("Sales")), ("both.xlsx", self._shape("Purchases"))],
            {("both.xlsx", "Sales"), ("both.xlsx", "Purchases")},
            {"both.xlsx": "TEMPLATE:the schedule"},
        )

        assert gaps == []

    def test_three_added_sheets_are_one_difference(self):
        """Rule 4. What happened is that this workbook came back with more in
        it, once."""
        gaps = completeness._sheets_added(
            [
                ("sales.xlsx", self._shape("Register")),
                ("sales.xlsx", self._shape("Workings")),
                ("sales.xlsx", self._shape("Summary")),
                ("sales.xlsx", self._shape("Notes")),
            ],
            {("sales.xlsx", "Register")},
            {"sales.xlsx": "TEMPLATE:the schedule"},
        )

        assert len(gaps) == 1
        assert gaps[0].evidence == ("Workings", "Summary", "Notes")

    def test_it_carries_the_ask_the_schedule_answered(self):
        gaps = completeness._sheets_added(
            [("sales.xlsx", self._shape("Register")), ("sales.xlsx", self._shape("Workings"))],
            {("sales.xlsx", "Register")},
            {"sales.xlsx": "TEMPLATE:the schedule"},
        )

        assert gaps[0].ask_key == "TEMPLATE:the schedule"

    def test_it_is_not_a_shortfall(self):
        """A taxpayer who sends more than was asked for has not come back
        short, and chasing them for it is how a screen stops being read."""
        assert completeness.GapCode.SHEET_ADDED not in completeness._INCOMPLETE_CODES

    def test_the_comparison_declares_that_it_looks_both_ways(self):
        declared = next(c for c in completeness.DECLARES if c.code == "COMP-SHAPE-001")

        assert "both directions" in declared.what_is_checked
        assert "added worksheet" in declared.means


class TestColumnsNothingReadsOnAFileWithNoSchedule:
    """The other half of the same question. A register with four columns the
    analysis does not read reported "has the columns needed" - true, and a
    statement about the columns needed rather than about the file.
    """

    async def test_they_are_reported(self, session):
        case_id = await _case_with(session, sources=[_source("Sheet1")], spare=["cost centre", "ref"])

        gaps, _ = await completeness._dataset_gaps(session, case_id, [_asked(DocumentKind.SALES_REGISTER)])

        assert [gap.code for gap in gaps] == [completeness.GapCode.COLUMNS_ADDED]
        assert gaps[0].evidence == ("cost centre", "ref")

    async def test_a_file_the_analysis_reads_whole_raises_nothing(self, session):
        case_id = await _case_with(session, sources=[_source("Sheet1")])

        gaps, _ = await completeness._dataset_gaps(session, case_id, [_asked(DocumentKind.SALES_REGISTER)])

        assert gaps == []

    async def test_it_says_the_columns_were_not_assessed(self, session):
        case_id = await _case_with(session, sources=[_source("Sheet1")], spare=["cost centre"])

        gaps, _ = await completeness._dataset_gaps(session, case_id, [_asked(DocumentKind.SALES_REGISTER)])

        assert "not been assessed" in gaps[0].detail
        assert "not a shortfall" in gaps[0].detail.lower()

    async def test_it_stays_quiet_where_a_schedule_went_out(self, session):
        """The template comparison already says this, and says it better -
        against what the taxpayer was actually given. Saying it twice would put
        one fact on the screen as two differences."""
        asked = replace(_asked(DocumentKind.SALES_REGISTER), shape_basis=completeness.ShapeBasis.TEMPLATE)
        case_id = await _case_with(session, sources=[_source("Sheet1")], spare=["cost centre"])

        gaps, _ = await completeness._dataset_gaps(session, case_id, [asked])

        assert gaps == []

    async def test_a_file_with_more_in_it_is_not_chased_as_short(self, session):
        """What the whole distinction is for. An ask marked incomplete goes into
        the letter as a shortfall, and this file was never short."""
        assert completeness.GapCode.COLUMNS_ADDED not in completeness._INCOMPLETE_CODES


class TestTheScreenSaysWhichQuestionItAnswered:
    SCREEN = pathlib.Path("../frontend/src/components/investigation/CompletenessTab.tsx")

    def test_an_added_worksheet_reaches_the_shape_column(self):
        assert "'SHEET_ADDED'" in self.SCREEN.read_text()

    def test_columns_nothing_reads_are_not_called_added(self):
        """Against the schema there is no schedule for anything to have been
        added to, so the word would be wrong."""
        text = self.SCREEN.read_text()
        at = text.index("gap.code === 'COLUMNS_ADDED'")

        assert "shapeBasis !== 'TEMPLATE'" in text[at : at + 200]
        assert "not read" in text[at : at + 600]
