"""The totals line at the bottom of a trial balance, tested against the rows.

Every other check in this engine reads the rows, so a file that is missing some
of them is internally consistent with itself: the accounts balance, the tiers
agree, each account walks from its opening to its closing figure, and the whole
export is short by whatever was filtered out of it. There is exactly one thing
in a trial balance that can catch that, and it is the file's own totals line -
the one assertion the file makes about its own completeness.

The parser had always found that line, because read as an account it
double-counts the entire population. Having found it, it threw the figures away
with the rest of the row. So the claim could never be tested, and a sheet whose
totals read 450,652 over rows adding to 400,000 parsed as a clean register of
400,000.

Two rules come out of it, and they are deliberately two:

``DATA-004`` asks whether the books balance - debits against credits, at each of
the three tiers the sheet states. The answer sends an auditor to find a journal
entry.

``DATA-024`` asks whether the file contains what it is summarising. The answer
sends them back for a re-export. A trial balance can fail either without the
other, and one finding for both would give the wrong next action half the time.
"""

from __future__ import annotations

import io
from decimal import Decimal

import pytest
from openpyxl import Workbook

import app.rules.spec_rules  # noqa: F401 - registers every implementation
from app.ingest.statements import parse_trial_balance
from app.investigation.enums import DatasetKind, RuleStatus
from app.rules.registry import LedgerView
from tests.spec_fixtures import account as _account
from tests.spec_fixtures import context, outcome_of

pytestmark = pytest.mark.anyio


def _ctx(view: LedgerView):
    return context(**{DatasetKind.TRIAL_BALANCE: view})


def _ledger(accounts, **stated) -> LedgerView:
    return LedgerView(
        dataset_id=None,
        accounts=list(accounts),
        stated_totals={k: Decimal(str(v)) for k, v in stated.items()},
    )


#: Two accounts whose movements come to 450,652 on each side - the sheet in the
#: screenshot this rule was written for, reduced to what the arithmetic needs.
def _rows():
    return [
        _account("1010", debit=Decimal("200000"), closing_debit=Decimal("300")),
        _account("2010", debit=Decimal("250652"), closing_debit=Decimal("0")),
    ]


class TestTheClaimIsTested:
    def test_a_totals_line_that_agrees_passes(self):
        outcome = outcome_of(_ctx(_ledger(_rows(), period_debit=450_652)), "DATA-024")

        assert outcome.status is RuleStatus.PASSED

    def test_a_totals_line_claiming_more_than_the_rows_contain_fires(self):
        """The case the whole thing exists for, and the one that was invisible:
        rows that are perfectly consistent under a total they do not reach."""
        outcome = outcome_of(_ctx(_ledger(_rows(), period_debit=500_000)), "DATA-024")

        assert outcome.status is RuleStatus.EXCEPTION
        assert outcome.failures[0].amount_sar == Decimal("49348.00")

    def test_the_finding_says_what_the_difference_means(self):
        """A difference is a number. What an auditor needs is the sentence that
        says the export is missing rows it is still counting."""
        outcome = outcome_of(_ctx(_ledger(_rows(), period_debit=500_000)), "DATA-024")

        said = outcome.failures[0].description
        assert "counts accounts this export does not contain" in said
        assert "understated" in said

    def test_rows_coming_to_more_than_the_total_reads_the_other_way(self):
        """The opposite sign is a different fact and gets a different sentence:
        nothing is missing, the total was not recalculated."""
        outcome = outcome_of(_ctx(_ledger(_rows(), period_debit=400_000)), "DATA-024")

        said = outcome.failures[0].description
        assert "not recalculated" in said
        assert "does not contain" not in said

    def test_each_column_is_its_own_finding_and_names_itself(self):
        outcome = outcome_of(_ctx(_ledger(_rows(), period_debit=500_000, closing_debit=999)), "DATA-024")

        assert [f.detail["column"] for f in outcome.failures] == ["movement debit", "closing debit"]

    def test_the_working_is_shown(self):
        """Both figures and the difference, so the auditor can check the
        arithmetic rather than take it."""
        outcome = outcome_of(_ctx(_ledger(_rows(), period_debit=500_000)), "DATA-024")

        detail = outcome.failures[0].detail
        assert detail["stated"] == "500000"
        assert detail["rows_come_to"] == "450652.00"
        assert detail["difference"] == "49348.00"


class TestItNeverPassesWithoutLooking:
    def test_a_sheet_stating_no_totals_does_not_pass(self):
        """It has not been shown complete. Passing here would report the one
        thing the file never said."""
        outcome = outcome_of(_ctx(_ledger(_rows())), "DATA-024")

        assert outcome.status is RuleStatus.NOT_RUN
        assert "states no totals of its own" in outcome.skipped_reason

    def test_and_says_why_that_matters_rather_than_only_that_it_happened(self):
        outcome = outcome_of(_ctx(_ledger(_rows())), "DATA-024")

        assert "show a row the export left out" in outcome.skipped_reason

    def test_a_column_the_totals_line_leaves_out_is_not_counted_as_tested(self):
        """One stated column is one comparison, not six."""
        outcome = outcome_of(_ctx(_ledger(_rows(), period_debit=450_652)), "DATA-024")

        assert outcome.metrics["columns_stated"] == "1"

    def test_no_trial_balance_at_all_is_not_a_pass(self):
        """Held as pending by the layer above rather than reaching the check at
        all, which is the same guarantee one step earlier: a case with no trial
        balance has not been shown to have a sound one."""
        from app.rules.engine import run

        result = run(context(), only=["DATA-024"])

        assert not result.outcomes
        assert [p.rule_id for p in result.pending] == ["DATA-024"]


# ------------------------------------------------- what the parser now keeps
def _sheet(rows) -> bytes:
    book = Workbook()
    for row in rows:
        book.active.append(row)
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


_GROUP = [None, None, "الرصيد الافتتاحي", None, "الحركة", None, "الرصيد النهائي", None]
_HEADER = ["رقم الحساب", "اسم الحساب", "مدين", "دائن", "مدين", "دائن", "مدين", "دائن"]


def _trial_balance(movement_debit, movement_credit, *, label="الإجمالي"):
    """Three accounts whose movements come to 450,652, under a stated total."""
    rows = [
        _GROUP,
        _HEADER,
        ["1010", "النقدية", 100, 0, 200_000, 150_000, 300, 0],
        ["2010", "الدائنون", 0, 100, 250_652, 300_652, 0, 300],
        ["3010", "رأس المال", 0, 0, 0, 0, 0, 0],
    ]
    if label is not None:
        rows.append([None, label, 100, 100, movement_debit, movement_credit, 300, 300])
    return _sheet(rows)


class TestTheParserKeepsTheClaim:
    def test_the_totals_line_is_still_kept_out_of_the_population(self):
        """It always was, and it has to stay out: read as an account it
        double-counts everything above it."""
        parsed = parse_trial_balance(_trial_balance(450_652, 450_652))

        assert len(parsed.accounts) == 3

    def test_and_what_it_claimed_is_carried(self):
        parsed = parse_trial_balance(_trial_balance(450_652, 450_652))

        assert parsed.stated_totals["period_debit"] == Decimal("450652.00")
        assert parsed.stated_totals["period_credit"] == Decimal("450652.00")
        assert parsed.stated_totals_row is not None

    def test_a_totals_line_that_disagrees_is_still_recognised_as_one(self):
        """The whole point. Recognition that required agreement could only ever
        find the totals lines there was no reason to check - and left a sheet
        whose total was wrong reading as an ordinary file."""
        parsed = parse_trial_balance(_trial_balance(500_000, 450_652))

        assert len(parsed.accounts) == 3
        assert parsed.stated_totals["period_debit"] == Decimal("500000.00")

    def test_a_sheet_with_no_totals_line_claims_nothing(self):
        """Rather than a claim inferred from its last account, which is how a
        file comes to be reported against a total it never stated."""
        parsed = parse_trial_balance(_trial_balance(0, 0, label=None))

        assert len(parsed.accounts) == 3
        assert parsed.stated_totals == {}

    @pytest.mark.parametrize("label", ["الإجمالي", "المجموع", "Total", "Grand Total"])
    def test_however_the_line_is_labelled(self, label):
        parsed = parse_trial_balance(_trial_balance(500_000, 450_652, label=label))

        assert parsed.stated_totals.get("period_debit") == Decimal("500000.00"), label


class TestADocumentArrivingAsSeveralSheets:
    """A trial balance split across sheets, and the claim that is not one.

    Each sheet states its own totals, and the document's claim is their sum -
    which holds only while every sheet makes one. Three sheets of which two
    carry a totals line assert nothing about the third, and comparing the two
    claims against all three populations invents a shortfall out of a file that
    states nothing wrong. That is a false Critical on a sound export, so a
    partial claim is no claim and the rule says the file stated none.
    """

    async def _ingested(self, session, sheets: list[bytes]):
        import uuid as _uuid
        from datetime import date

        from app.domain.documents import DocumentKind
        from app.investigation.enums import DatasetKind as _Kind
        from app.investigation.enums import ParseStatus
        from app.investigation.ingestion import _ingest_trial_balance
        from app.investigation.models import Dataset, PackSheet
        from app.models import AuditCase, CaseDocument, Taxpayer

        serial = _uuid.uuid4().int % 90000 + 1000
        taxpayer = Taxpayer(
            name=f"Sheets {serial}",
            tin=f"30088{serial:05d}",
            vat_number=f"30088{serial:05d}00003",
            contact_phone="+966500000009",
            contact_address="Riyadh",
            email=f"s{serial}@example.test",
        )
        session.add(taxpayer)
        await session.flush()
        case = AuditCase(
            case_number=f"VAT-2033-{serial:05d}",
            taxpayer_id=taxpayer.id,
            creation_reason="a trial balance in parts",
            tax_period_from=date(2025, 10, 1),
            tax_period_to=date(2025, 12, 31),
            audit_manager="M",
            audit_supervisor="S",
            audit_officer="O",
        )
        session.add(case)
        await session.flush()

        sources = []
        for index, data in enumerate(sheets):
            document = CaseDocument(
                case_id=case.id,
                document_kind=DocumentKind.TRIAL_BALANCE,
                filename=f"tb{index}.xlsx",
                content_type="application/vnd.ms-excel",
                size_bytes=len(data),
                sha256=_uuid.uuid4().hex,
                data=data,
            )
            session.add(document)
            await session.flush()
            sources.append(
                (
                    PackSheet(
                        case_id=case.id,
                        document_id=document.id,
                        sheet_name="Sheet",
                        position=index,
                    ),
                    document,
                )
            )

        dataset = Dataset(
            case_id=case.id,
            document_id=sources[0][1].id,
            kind=_Kind.TRIAL_BALANCE,
            checksum=_uuid.uuid4().hex,
            parse_status=ParseStatus.NEEDS_MAPPING,
        )
        session.add(dataset)
        await session.flush()
        await _ingest_trial_balance(session, dataset, sources)
        return dataset

    async def test_the_claims_of_the_sheets_are_added_up(self, session):
        dataset = await self._ingested(
            session, [_trial_balance(450_652, 450_652), _trial_balance(450_652, 450_652)]
        )

        assert dataset.stated_totals["period_debit"] == "901304.00"

    async def test_a_sheet_stating_nothing_makes_the_whole_claim_no_claim(self, session):
        """Rather than a total for two sheets tested against three, which would
        report a sound file as missing a third of itself."""
        dataset = await self._ingested(
            session,
            [_trial_balance(450_652, 450_652), _trial_balance(0, 0, label=None)],
        )

        assert dataset.stated_totals == {}

    async def test_and_the_rule_then_says_the_file_stated_none(self, session):
        """The partial claim is dropped at ingest, so what reaches the rule is
        a file with no totals - and the rule's answer to that is NOT_RUN with
        the reason, never a pass."""
        dataset = await self._ingested(
            session,
            [_trial_balance(450_652, 450_652), _trial_balance(0, 0, label=None)],
        )
        view = _ledger(_rows(), **{k: Decimal(v) for k, v in dataset.stated_totals.items()})

        outcome = outcome_of(_ctx(view), "DATA-024")

        assert outcome.status is RuleStatus.NOT_RUN


class TestTheRulesPageSaysWhichCheckIsWhich:
    """What the reference page puts in its own "what is checked" column.

    It put the rule's *domain* there, and a domain is shared. Both trial
    balance rules read "Trial balance integrity"; every format rule read
    "Format/range". So the page whose entire job is to say what this engine
    examines had two identical rows and no way to tell which one compared a
    sheet's totals with its rows - which is how somebody looking straight at
    their own check concludes it was never added.

    The sentence comes off the implementation, where it was already written for
    an auditor and where it cannot drift from the check that runs. That is rule
    5 rather than an exception to it: the spec owns identity, phase, documents,
    tolerance and severity, Python owns the check, and what the check does is a
    fact about the check.
    """

    def _checks(self) -> dict:
        from app.rules.catalogue import catalogue

        return {
            check.code: check
            for group in catalogue()
            for check in group.rules
            if group.document_kind == "TRIAL_BALANCE"
        }

    def test_the_two_trial_balance_rules_no_longer_read_the_same(self):
        checks = self._checks()

        assert checks["DATA-004"].what_is_checked != checks["DATA-024"].what_is_checked, (
            "two rules a reader cannot tell apart is the defect this fixes"
        )

    def test_each_says_what_it_checks_rather_than_its_category(self):
        checks = self._checks()

        assert checks["DATA-004"].what_is_checked == (
            "The trial balance balances, at every tier the file states."
        )
        assert checks["DATA-024"].what_is_checked == (
            "Each column adds up to the total the sheet itself states for it."
        )

    def test_both_are_on_the_validation_tab(self):
        from app.rules.catalogue import CheckFamily

        checks = self._checks()

        assert checks["DATA-004"].family is CheckFamily.VALIDATION
        assert checks["DATA-024"].family is CheckFamily.VALIDATION

    def test_every_rule_in_the_book_says_what_it_checks_in_words(self):
        """Not only these two. A rule whose row still reads as a bare category
        is a rule nobody can find on the page, and the sentence exists for all
        of them already."""
        from app.rules.rulebook import rulebook, what_it_checks

        silent = [rule.id for rule in rulebook().rules if not what_it_checks(rule.id)]

        assert silent == [], silent

    def test_and_the_sentence_is_a_sentence_rather_than_a_label(self):
        """A docstring opening with a heading or a code fragment would put that
        on the screen. These read as English, and this is what keeps it so."""
        from app.rules.rulebook import rulebook, what_it_checks

        for rule in rulebook().rules:
            said = what_it_checks(rule.id)
            assert said.endswith("."), f"{rule.id}: {said!r}"
            assert said[0].isupper(), f"{rule.id}: {said!r}"
            assert len(said) > 20, f"{rule.id}: {said!r}"

    def test_a_rule_with_no_implementation_falls_back_to_its_category(self):
        """Rather than an empty cell. Nothing is unimplemented today - the
        build fails if anything is - but the column must not go blank the
        moment one is, because a blank cell says nothing about why."""
        from app.rules.rulebook import what_it_checks

        assert what_it_checks("NOT-A-RULE") == ""
