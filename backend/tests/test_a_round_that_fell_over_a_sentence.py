"""A composed sentence longer than the column it is stored in.

``declared_source`` and ``reconstructed_source`` say where each side of a
comparison came from, and they are composed rather than chosen: a books
comparison names how many accounts it read, on what basis it read them, and how
much of the chart nobody has classified yet; the net VAT one adds what the
adjustment accounts moved by and why it did not subtract them.

They were stored in 160 characters. One VAT payable account on a chart of ten
unclassified ones composes 196, and Postgres does not shorten a value that does
not fit - it refuses the write. So the round that drew the comparison failed
outright, and what reached the auditor was a 500 from the whole investigation
rather than a sentence with its tail missing.

The cap protected nothing. Nothing reads these by length, the screen wraps
them, and a bound on prose that fails closed costs more than the prose ever
could. What the test holds is the property rather than the number: whatever a
bridge composes, storing it must not be what breaks the round.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.investigation.models import Reconciliation
from app.rules.recon_bridges import _basis
from app.rules.registry import LedgerAccountView, LedgerView

pytestmark = pytest.mark.anyio


def _account(code: str, name: str) -> LedgerAccountView:
    return LedgerAccountView(
        row_id=None,
        row_number=1,
        gl_account_code=code,
        account_name=name,
        account_type=None,
        opening_debit=None,
        opening_credit=None,
        period_debit=Decimal("1"),
        period_credit=Decimal("0"),
        closing_debit=None,
        closing_credit=None,
    )


class TestTheSentenceFits:
    def test_the_columns_are_not_bounded_at_all(self):
        """Asserted on the type rather than on a longer number, because the
        next sentence somebody composes will be longer than whatever number
        was picked - that is what composing means."""
        for column in ("declared_source", "reconstructed_source"):
            held = Reconciliation.__table__.columns[column].type

            assert held.python_type is str
            assert getattr(held, "length", None) is None, column

    def test_a_books_source_really_does_run_past_the_old_bound(self):
        """The sentence that broke it, composed from the parts that compose it.
        Not a constructed string: this is what a chart nobody has classified
        produces on an ordinary case."""
        accounts = [_account(str(n), f"Account {n}") for n in range(10)]
        ledger = LedgerView(dataset_id=None, accounts=accounts)

        source = f"Trial balance, 1 VAT payable or receivable account(s), {_basis(ledger, accounts[:1])}"

        assert len(source) > 160, len(source)

    async def test_a_round_over_such_a_chart_finishes(self, client, investigated, session):
        """The whole point. The failure was not a truncated sentence - it was
        the investigation refusing to complete, on a case whose only unusual
        property was that most of its accounts were still unclassified."""
        import uuid as _uuid

        from app.domain.accounts import AccountRole
        from app.investigation.models import CaseAccountRole

        case_id = investigated
        session.add(
            CaseAccountRole(
                case_id=_uuid.UUID(case_id),
                account_code="2150",
                account_name="VAT payable",
                confirmed_role=AccountRole.VAT_PAYABLE,
            )
        )
        await session.commit()

        ran = await client.post(f"/api/cases/{case_id}/investigation/rounds", json={"trigger": "ENHANCED"})

        assert ran.status_code == 201, ran.text

    async def test_and_what_it_stored_is_the_whole_sentence(self, client, investigated, session):
        """Stored entire rather than cut at the column's edge. A source cut
        mid-clause reads as a sentence somebody wrote badly, not as a limit,
        and the part it loses is the part saying how much of the chart was
        unclassified - which is what the figure's reliability turns on."""
        from sqlalchemy import select

        await client.post(f"/api/cases/{investigated}/investigation/rounds", json={"trigger": "ENHANCED"})
        sources = (await session.execute(select(Reconciliation.reconstructed_source))).scalars().all()

        assert sources, "no comparison was drawn"
        for source in sources:
            assert not source.endswith("…")
            assert len(source) <= 4000
