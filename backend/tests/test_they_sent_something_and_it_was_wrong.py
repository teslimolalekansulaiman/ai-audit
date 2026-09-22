"""What the chase says when the taxpayer did answer, and answered wrongly.

The completeness comparison had two sentences: you have not sent this, and you
sent this and it came back short. Both are about a schedule we posted out, and
between them they left two ordinary things unsaid.

The first is a taxpayer who sent *something*. A VAT return filed against the
ask for the sales register leaves the ask unanswered - correctly, because the
sheets read as a return - and the ask then read as MISSING, so the letter asked
again as though nothing had arrived. To somebody who attached a file and sent
it, that reads as an accusation, and it costs a round trip because the letter
never says which file to replace.

The second is that shape could only ever be checked against a blank workbook we
issued, which is a minority of documents on a minority of cases. Every parsed
file has a canonical schema behind it, and the mapper already records which
required fields it could not bind - that record simply never reached the
comparison or the letter.
"""

import uuid

from app.domain.documents import DocumentKind
from app.investigation import completeness, correspondence, matching


def _asked(kind: DocumentKind, what: str = "") -> completeness.Asked:
    return completeness.Asked(
        source=completeness.AskSource.REQUEST_ITEM,
        document_kind=kind,
        what=what or f"The {kind.value.lower()}",
        origin="REQ-001",
    )


def _arrival(filename: str, *, stated: DocumentKind, read: DocumentKind | None) -> matching.Arrival:
    return matching.Arrival(
        document_id=uuid.uuid4(),
        filename=filename,
        stated_kind=stated,
        read_kinds=frozenset({read}) if read is not None else frozenset(),
        parsed=True,
    )


class TestSomethingArrivedAndItWasNotThis:
    """`Arrival` keeps what the upload claimed and what the sheets were settled
    as, and says the disagreement is the finding. This is where it becomes one."""

    async def test_a_file_filed_against_the_ask_is_found(self):
        misfiled = completeness._misfiled(
            DocumentKind.SALES_REGISTER,
            [_arrival("q1-return.xlsx", stated=DocumentKind.SALES_REGISTER, read=DocumentKind.VAT_RETURN)],
        )

        assert [a.filename for a in misfiled] == ["q1-return.xlsx"]

    async def test_the_right_document_is_not_one(self):
        assert not completeness._misfiled(
            DocumentKind.SALES_REGISTER,
            [_arrival("sales.xlsx", stated=DocumentKind.SALES_REGISTER, read=DocumentKind.SALES_REGISTER)],
        )

    async def test_a_file_filed_elsewhere_is_not_this_ask_s_problem(self):
        """It answers some other ask, or none. Either way it is not evidence
        that this one was answered wrongly."""
        assert not completeness._misfiled(
            DocumentKind.SALES_REGISTER,
            [_arrival("bank.xlsx", stated=DocumentKind.BANK_STATEMENT, read=DocumentKind.BANK_STATEMENT)],
        )

    async def test_a_file_nobody_read_is_not_called_wrong_on_no_evidence(self):
        """The same restraint `Arrival.is_kind` shows. An attachment waiting on
        a person has not been shown to be anything, least of all wrong."""
        assert not completeness._misfiled(
            DocumentKind.SALES_REGISTER,
            [_arrival("something.xlsx", stated=DocumentKind.SALES_REGISTER, read=None)],
        )

    async def test_what_it_turned_out_to_be_is_said_in_words(self):
        arrival = _arrival("q1.xlsx", stated=DocumentKind.SALES_REGISTER, read=DocumentKind.VAT_RETURN)

        assert completeness._read_as(arrival) == "VAT Return"


class TestTheLetterStopsSayingNothingArrived:
    def _draft(self, lines: list[correspondence.ChaseLine]) -> str:
        header = correspondence.CaseHeader(
            case_number="VAT-2026-00001",
            taxpayer_name="Example Trading Co",
            tax_period_from=None,
            tax_period_to=None,
        )
        draft = correspondence.compose_completeness_follow_up(header, lines)
        return draft.body

    async def test_a_misfiled_document_gets_its_own_section(self):
        body = self._draft(
            [
                correspondence.ChaseLine(
                    what="The sales register for the period",
                    reason=correspondence.ChaseReason.WRONG_DOCUMENT,
                    arrived="q1-return.xlsx",
                    reads_as="VAT Return",
                )
            ]
        )

        assert "Received, but not the document requested" in body
        assert "q1-return.xlsx" in body
        assert "VAT Return" in body

    async def test_and_is_not_filed_under_not_yet_received(self):
        """The whole point. A taxpayer who attached a file and sent it should
        not be told it never arrived."""
        body = self._draft(
            [
                correspondence.ChaseLine(
                    what="The sales register for the period",
                    reason=correspondence.ChaseReason.WRONG_DOCUMENT,
                    arrived="q1-return.xlsx",
                    reads_as="VAT Return",
                )
            ]
        )

        assert "Not yet received" not in body

    async def test_the_three_reasons_keep_their_own_sections(self):
        body = self._draft(
            [
                correspondence.ChaseLine(
                    what="The bank statements", reason=correspondence.ChaseReason.NOT_RECEIVED
                ),
                correspondence.ChaseLine(
                    what="The import schedule",
                    reason=correspondence.ChaseReason.RETURNED_SHORT,
                    columns=["Customs Value"],
                ),
                correspondence.ChaseLine(
                    what="The sales register",
                    reason=correspondence.ChaseReason.WRONG_DOCUMENT,
                    arrived="q1-return.xlsx",
                    reads_as="VAT Return",
                ),
            ]
        )

        assert "Not yet received" in body
        assert "Received, but not in the form requested" in body
        assert "Received, but not the document requested" in body

    async def test_a_file_that_arrived_is_named_so_it_can_be_replaced(self):
        body = self._draft(
            [
                correspondence.ChaseLine(
                    what="The sales register",
                    reason=correspondence.ChaseReason.WRONG_DOCUMENT,
                    arrived="q1-return.xlsx",
                    reads_as="VAT Return",
                )
            ]
        )

        assert "We received: q1-return.xlsx, which reads as VAT Return" in body

    async def test_nothing_in_it_asserts_a_figure_or_a_regulation(self):
        """A completeness letter has no business asserting either."""
        body = self._draft(
            [
                correspondence.ChaseLine(
                    what="The sales register",
                    reason=correspondence.ChaseReason.WRONG_DOCUMENT,
                    arrived="q1-return.xlsx",
                    reads_as="VAT Return",
                )
            ]
        )

        assert "Article" not in body
        assert "SAR" not in body


class TestColumnsMeasuredAgainstTheSchema:
    """The second half: shape checked on every parsed file, not only on the
    ones a blank workbook went out for."""

    async def test_a_missing_required_field_makes_the_ask_incomplete(self):
        assert completeness.GapCode.FIELDS_NOT_FOUND in completeness._INCOMPLETE_CODES

    async def test_it_is_not_reported_as_a_finding_about_the_taxpayer(self):
        """It is a property of the file. The declaration says so, because the
        catalogue is read rather than a sentence typed into a screen."""
        declared = next(check for check in completeness.DECLARES if check.code == "COMP-SCHEMA-001")

        assert "property of the file" in declared.means
        assert "canonical" in declared.what_is_checked

    async def test_the_field_names_are_readable_rather_than_column_keys(self):
        assert completeness._field_label("counterparty_tax_id") == "counterparty tax id"


class TestTheDeclarationsStayInStepWithTheCode:
    async def test_both_new_comparisons_declare_themselves(self):
        """The catalogue reports these without a sentence being typed into it,
        so a comparison the code draws and the catalogue does not name is a
        check nobody can see ran."""
        codes = {check.code for check in completeness.DECLARES}

        assert {"COMP-KIND-001", "COMP-SCHEMA-001"} <= codes

    async def test_a_wrong_document_is_described_as_still_outstanding(self):
        declared = next(check for check in completeness.DECLARES if check.code == "COMP-KIND-001")

        assert "still outstanding" in declared.means
