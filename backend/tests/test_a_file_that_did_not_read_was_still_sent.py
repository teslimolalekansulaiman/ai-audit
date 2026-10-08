"""A file that did not read was still sent.

A document nobody attached and one attached that could not be read reach every
check the same way: as a dataset the context does not hold. Both used to be
reported in the same words - "has not been provided", "Not on this case" - and
about the second that is false. A workbook's deposits sheet failed to parse and
every bank check, and rule 22, told the auditor the bank statement had not been
provided, an hour after they had uploaded it. The remedy for the two is
different, an upload or a look at why the file did not read, and only the
second sentence was ever written.

So the context carries what was attached and did not read, with the reason the
reading gave, and every place that declines for want of a document says which
of the two it was.
"""

from __future__ import annotations

import uuid
from io import BytesIO

import pytest
from openpyxl import Workbook

from app.domain.documents import DocumentKind
from app.investigation.enums import DatasetKind, ParseStatus, RuleStatus
from app.investigation.models import Dataset
from app.investigation.orchestrator import _unreadable
from app.rules import recon_runner
from app.rules.engine import run as run_spec
from app.rules.recon_catalogue import CATALOGUE
from app.rules.registry import all_rules, execute

from .spec_fixtures import case, row, vat_return

REASON = "Required column(s) could not be identified: transaction date"
BANK = DatasetKind.BANK_STATEMENT


def _ctx(*, unread: bool):
    ctx = case(sales=[row()], purchases=[row()], returned=vat_return())
    if unread:
        ctx.unreadable = {BANK: REASON}
    return ctx


def _bank_rules():
    found = [rule for rule in all_rules() if BANK in rule.spec.requires]
    assert found, "the premise: some check reads the bank statement"
    return found


class TestTheChecks:
    def test_an_unreadable_statement_is_said_to_be_attached(self):
        for executed in execute(_ctx(unread=True), rules=_bank_rules()):
            reason = executed.outcome.skipped_reason
            assert executed.outcome.status is RuleStatus.NOT_RUN
            assert "Bank Statement, which is attached but could not be read" in reason, reason
            assert REASON in reason
            assert "Bank Statement, which has not been provided" not in reason

    def test_a_statement_nobody_attached_is_still_not_provided(self):
        for executed in execute(_ctx(unread=False), rules=_bank_rules()):
            assert "which has not been provided" in executed.outcome.skipped_reason
            assert "could not be read" not in executed.outcome.skipped_reason


class TestTheRulebook:
    def test_a_rule_waiting_on_it_says_the_file_is_there(self):
        waiting = [
            p for p in run_spec(_ctx(unread=True)).pending if DocumentKind.BANK_STATEMENT in p.waiting_for
        ]
        assert waiting, "the premise: some spec rule waits on the bank statement"
        for pending in waiting:
            assert dict(pending.unreadable) == {DocumentKind.BANK_STATEMENT: REASON}
            assert pending.as_dict()["unreadable"] == {"BANK_STATEMENT": REASON}

    def test_one_nobody_attached_carries_no_reason(self):
        waiting = [
            p for p in run_spec(_ctx(unread=False)).pending if DocumentKind.BANK_STATEMENT in p.waiting_for
        ]
        assert all(pending.unreadable == () for pending in waiting)


class TestTheComparisons:
    def _bank_results(self, ctx):
        kinds = {spec.kind for spec in CATALOGUE if BANK in spec.requires}
        assert kinds, "the premise: some comparison reads the bank statement"
        return [r for r in recon_runner.run(ctx) if r.spec.kind in kinds and r.blocked is not None]

    def test_a_comparison_names_the_reason_rather_than_the_upload(self):
        results = self._bank_results(_ctx(unread=True))
        assert results
        for result in results:
            says = result.blocked.says
            assert "Bank statement is attached but could not be read" in says, says
            assert REASON in says
            assert "Not on this case: Bank" not in says

    def test_one_nobody_attached_is_not_on_the_case(self):
        for result in self._bank_results(_ctx(unread=False)):
            assert result.blocked.says.startswith("Not on this case")


class TestWhatTheCaseHolds:
    def _dataset(self, kind: DatasetKind, status: ParseStatus, error: str | None = None) -> Dataset:
        return Dataset(
            case_id=uuid.uuid4(),
            kind=kind,
            version=1,
            checksum="x",
            parse_status=status,
            parse_error=error,
            is_current=True,
        )

    def test_a_failed_file_is_unreadable_with_its_reason(self):
        found = _unreadable([self._dataset(BANK, ParseStatus.FAILED, REASON)])
        assert found == {BANK: REASON}

    def test_a_kind_read_from_another_file_is_not(self):
        found = _unreadable(
            [
                self._dataset(BANK, ParseStatus.FAILED, REASON),
                self._dataset(BANK, ParseStatus.PARSED),
            ]
        )
        assert found == {}

    def test_a_failure_with_no_message_still_says_something(self):
        assert _unreadable([self._dataset(BANK, ParseStatus.FAILED)])[BANK]


# ------------------------------------------------------------------- end to end
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _deposits_listing() -> bytes:
    """A list of what the deposits were, with no amounts at all.

    Not a bank statement the engine can read - it can read one with no dates
    now, but not one with no money in it - and that is the point: it is
    attached, and it did not read.
    """
    book = Workbook()
    book.remove(book.active)
    sheet = book.create_sheet("Bank Deposits")
    sheet.append(["Description", "Notes"])
    sheet.append(["Tax refund", "April"])
    sheet.append(["Owner transfer", "June"])
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()


@pytest.mark.anyio
async def test_the_exception_log_says_the_statement_is_there(client, case_id):
    response = await client.post(
        f"/api/cases/{case_id}/investigation/documents",
        data={"document_kind": "BANK_STATEMENT"},
        files=[("files", ("deposits.xlsx", _deposits_listing(), XLSX))],
    )
    assert response.status_code == 201, response.text
    swept = (
        await client.post(f"/api/cases/{case_id}/investigation/documents/sheets/confirm", json={})
    ).json()
    # The classifier will not sweep a statement with no date up as one, so the
    # auditor names it, as an auditor did with the workbook this came from.
    for sheet in swept["needs_attention"]:
        named = await client.patch(
            f"/api/cases/{case_id}/investigation/documents/sheets/{sheet['id']}",
            json={"document_kind": "BANK_STATEMENT", "override_reason": "The bank's deposits, as sent."},
        )
        assert named.status_code == 200, named.text

    log = (await client.get(f"/api/cases/{case_id}/investigation/exceptions")).json()
    waiting = [p for p in log["pending"] if "BANK_STATEMENT" in p["waiting_for"]]

    assert waiting, "the premise: a rule waits on the statement"
    assert all("BANK_STATEMENT" in p["unreadable"] for p in waiting)
    assert all(p["unreadable"]["BANK_STATEMENT"] for p in waiting)
