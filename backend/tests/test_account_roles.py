"""What a taxpayer's accounts are for, proposed by a model and settled by a person.

Three things this has to get right, and they pull against each other.

It has to be *useful*: an auditor handed a chart of four hundred accounts and
asked to classify each one by hand will not do it, and a capability nobody uses
is worth nothing. So a model proposes, the file's own stated types pre-fill, and
a taxpayer's chart is remembered so the second case costs almost nothing.

It has to be *safe*: an account called `Sales` is sometimes a clearing account,
and a mapping guessed wrong puts a taxpayer's liabilities into their revenue and
produces a figure that is arithmetically perfect and about nothing. So nothing
proposed is relied on, the rules decline until an auditor has settled it, and a
role outside the taxonomy is dropped rather than stored.

And it has to *notice change*: a chart remembered forever is a chart that stops
being reviewed. So a code whose account has been renamed comes back, because a
rename usually means the account now holds something else.
"""

import uuid
from datetime import UTC, datetime
from io import BytesIO

import pytest
from openpyxl import Workbook
from sqlalchemy import select

from app.ai.account_roles import AccountToClassify, ProposedRole, RoleProposal, read_account_roles
from app.db import SessionLocal
from app.domain.accounts import ROLES, AccountRole, catalogue, parse_role
from app.investigation import account_roles
from app.investigation.enums import RoleSource
from app.investigation.models import CaseAccountRole, TaxpayerAccountRole

pytestmark = pytest.mark.anyio


# --------------------------------------------------------------- the taxonomy
class TestTheTaxonomy:
    """The vocabulary an auditor picks from and a model is offered. One list."""

    def test_every_role_is_specified(self):
        """A role with no spec is one the screen cannot label and no rule can
        reason about - it would reach an auditor as a bare identifier."""
        assert {spec.role for spec in ROLES} == set(AccountRole)

    def test_it_reaches_past_the_checks_that_need_it_today(self):
        """Built as an accounting classification, not as nine rules' worth. The
        cost of a role nobody uses yet is nothing; the cost of re-mapping every
        taxpayer's chart because the vocabulary was cut short is a quarter."""
        for role in (
            AccountRole.INVENTORY,
            AccountRole.FIXED_ASSETS,
            AccountRole.RELATED_PARTY,
            AccountRole.LOANS_AND_BORROWINGS,
            AccountRole.ADVANCES_RECEIVED,
            AccountRole.CLEARING_SUSPENSE,
        ):
            assert role in set(AccountRole)

    def test_not_knowing_is_one_of_the_answers(self):
        """A role guessed to avoid leaving an account open is worse than an
        account left open, because nobody can see that it was a guess."""
        assert AccountRole.UNCLASSIFIED in set(AccountRole)

    def test_a_role_outside_the_taxonomy_is_not_parsed_into_one(self):
        assert parse_role("REVENUE_TRADING") is AccountRole.REVENUE_TRADING
        assert parse_role("revenue trading") is AccountRole.REVENUE_TRADING
        assert parse_role("Sales") is None
        assert parse_role("") is None
        assert parse_role(None) is None

    def test_the_catalogue_explains_each_role_rather_than_naming_it(self):
        """A picker an auditor can disagree with needs to say what it means."""
        text = catalogue()
        assert "CLEARING_SUSPENSE" in text
        assert "should net to nothing" in text


# ------------------------------------------------------- what the model returns
class _Agent:
    """An agent that answers with whatever a test hands it."""

    def __init__(self, payload: str):
        self._payload = payload
        self.asked: list[str] = []
        self.declared: list[str] = []

    async def run(self, *, case_id: str, roles: str, accounts: str, declared: str) -> str:
        self.asked.append(accounts)
        self.declared.append(declared)
        return self._payload


class _Broken:
    async def run(self, **_kwargs) -> str:
        raise RuntimeError("no model is configured")


ACCOUNTS = [
    AccountToClassify(code="4000", name="إيرادات المبيعات"),
    AccountToClassify(code="2100", name="VAT on sales", stated_type="LIABILITY"),
]


class TestNothingInventedSurvives:
    async def test_a_role_outside_the_taxonomy_becomes_unclassified_and_is_counted(self):
        agent = _Agent(
            '{"accounts": [{"code": "4000", "role": "SALES_INCOME", "reason": "looks like sales"}]}'
        )
        reading = await read_account_roles(agent, case_id="c", accounts=ACCOUNTS)
        assert reading.read
        assert reading.proposals[0].role is AccountRole.UNCLASSIFIED
        assert reading.invented == 1

    async def test_a_proposal_about_an_account_that_is_not_here_is_discarded(self):
        agent = _Agent('{"accounts": [{"code": "9999", "role": "REVENUE_TRADING", "reason": "x"}]}')
        reading = await read_account_roles(agent, case_id="c", accounts=ACCOUNTS)
        assert reading.proposals == ()
        assert reading.unknown_accounts == 1

    async def test_a_real_role_comes_through_with_its_reason(self):
        agent = _Agent(
            '{"accounts": [{"code": "4000", "role": "REVENUE_TRADING", '
            '"reason": "Named as sales revenue and numbered in the 4000 series."}]}'
        )
        reading = await read_account_roles(agent, case_id="c", accounts=ACCOUNTS)
        assert reading.proposals[0].role is AccountRole.REVENUE_TRADING
        assert "4000 series" in reading.proposals[0].reason

    async def test_the_account_name_reaches_the_model_verbatim(self):
        """The resemblance between a name and a role is the whole of what is
        being read. Normalising it on the way in throws away the evidence."""
        agent = _Agent('{"accounts": []}')
        await read_account_roles(agent, case_id="c", accounts=ACCOUNTS)
        assert "إيرادات المبيعات" in agent.asked[0]

    async def test_a_model_that_cannot_be_reached_is_reported_not_raised(self):
        reading = await read_account_roles(_Broken(), case_id="c", accounts=ACCOUNTS)
        assert not reading.read
        assert reading.reason

    async def test_an_unreadable_answer_is_reported_not_guessed_at(self):
        reading = await read_account_roles(_Agent("not json"), case_id="c", accounts=ACCOUNTS)
        assert not reading.read

    async def test_no_confidence_number_is_read_even_if_one_is_volunteered(self):
        """Evidence grade is derived in Python from what ran. A model's 0.93 is
        fake precision an auditor cannot argue with."""
        agent = _Agent(
            '{"accounts": [{"code": "4000", "role": "REVENUE_TRADING", '
            '"reason": "clear", "confidence": 0.93}]}'
        )
        reading = await read_account_roles(agent, case_id="c", accounts=ACCOUNTS)
        proposal = reading.proposals[0]
        assert isinstance(proposal, ProposedRole)
        assert not hasattr(proposal, "confidence")

    async def test_an_empty_chart_is_not_put_to_a_model_at_all(self):
        reading = await read_account_roles(_Agent("{}"), case_id="c", accounts=[])
        assert reading == RoleProposal.unread(reading.reason)


# ------------------------------------------------------------- the whole flow
TRIAL_BALANCE = [
    ("1100", "Trade receivables", "ASSET"),
    ("4000", "Sales revenue", "REVENUE"),
    ("4900", "Miscellaneous", None),
    ("2100", "Output VAT control", None),
]

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _workbook(rows) -> bytes:
    """A trial balance as a file, so these tests go through the real ingestion.

    The account type column is present and sometimes empty, which is the shape
    that matters: a file that types some of its accounts and not others is the
    ordinary case, and the two halves are proposed from different sources.
    """
    book = Workbook()
    book.remove(book.active)
    sheet = book.create_sheet("TB")
    sheet.append(["Account Code", "Account Name", "Account Type", "Debit", "Credit"])
    for code, name, kind in rows:
        sheet.append([code, name, kind, 0, 0])
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()


async def _attach_trial_balance(client, case_id: str, rows=TRIAL_BALANCE) -> None:
    response = await client.post(
        f"/api/cases/{case_id}/investigation/documents",
        data={"document_kind": "TRIAL_BALANCE"},
        files=[("files", ("tb.xlsx", _workbook(rows), XLSX))],
    )
    assert response.status_code == 201, response.text
    assert not response.json()["rejected"], response.json()["rejected"]


@pytest.fixture
async def case_id(client, case_payload) -> str:
    response = await client.post("/api/cases", json=case_payload)
    assert response.status_code == 201, response.text
    return response.json()["id"]


class TestWhatIsProposed:
    async def test_the_files_own_word_for_a_type_is_not_taken_for_a_role(self, client, case_id):
        """A file typing an account `REVENUE` has used the taxpayer's word, not
        ours. Mapping the two would need a synonym table, and a synonym table
        works for the charts it was written against and mis-maps every other
        one - which is the defect this classification exists to replace. The
        stated type goes to the model as evidence instead."""
        await _attach_trial_balance(client, case_id)
        async with SessionLocal() as session:
            rows = await account_roles.pending(session, uuid.UUID(case_id))
            await session.commit()
        revenue = next(r for r in rows if r.account_code == "4000")
        assert revenue.proposed_role is None
        assert revenue.confirmed_role is None, "stating a type is not confirming one"

    async def test_a_file_that_happens_to_write_one_of_our_role_names_is_honoured(self, client, case_id):
        """Rare, and free to get right when it happens."""
        await _attach_trial_balance(client, case_id, [("4000", "Sales", "REVENUE_TRADING")])
        async with SessionLocal() as session:
            rows = await account_roles.pending(session, uuid.UUID(case_id))
            await session.commit()
        assert rows[0].proposed_role is AccountRole.REVENUE_TRADING
        assert rows[0].proposed_from is RoleSource.FILE
        assert rows[0].confirmed_role is None, "stating a type is not confirming one"

    async def test_the_stated_type_reaches_the_model_as_evidence(self, client, case_id):
        """Not discarded for failing to be a role - weighed alongside the code
        and the name by the thing that can weigh it."""
        await _attach_trial_balance(client, case_id)
        agent = _Agent('{"accounts": []}')
        async with SessionLocal() as session:
            await account_roles.propose(session, uuid.UUID(case_id), agent=agent)
            await session.commit()
        assert agent.asked, "the unclassified accounts were never put to it"
        assert "stated type: REVENUE" in agent.asked[0]

    async def test_an_account_the_file_does_not_type_is_left_for_the_model(self, client, case_id):
        await _attach_trial_balance(client, case_id)
        async with SessionLocal() as session:
            rows = await account_roles.pending(session, uuid.UUID(case_id))
            await session.commit()
        misc = next(r for r in rows if r.account_code == "4900")
        assert misc.proposed_from is RoleSource.NONE, "no agent was supplied, so nothing read it"

    async def test_a_file_type_outside_the_taxonomy_is_not_stored_as_a_role(self, client, case_id):
        """A file writing `P&L` in its type column has not named a role."""
        await _attach_trial_balance(client, case_id, [("5000", "Cost of sales", "P&L")])
        async with SessionLocal() as session:
            rows = await account_roles.pending(session, uuid.UUID(case_id))
            await session.commit()
        assert rows[0].proposed_role is None


class TestTheConfirmation:
    async def test_confirming_records_the_role_and_who_settled_it(self, client, case_id):
        await _attach_trial_balance(client, case_id)
        response = await client.post(
            f"/api/cases/{case_id}/investigation/documents/account-roles",
            json={"choices": {"4000": "REVENUE_TRADING", "2100": "VAT_OUTPUT"}},
        )
        assert response.status_code == 200, response.text
        body = response.json()
        settled = {a["account_code"]: a for a in body["accounts"]}
        assert settled["4000"]["confirmed_role"] == "REVENUE_TRADING"
        assert settled["4000"]["confirmed_by"]
        assert body["confirmed"] == 2
        assert body["outstanding"] == 2

    async def test_a_role_that_is_not_one_of_ours_is_refused(self, client, case_id):
        """Unlike a free-text correction there is no reading of it that is right."""
        await _attach_trial_balance(client, case_id)
        response = await client.post(
            f"/api/cases/{case_id}/investigation/documents/account-roles",
            json={"choices": {"4000": "SALES_INCOME"}},
        )
        assert response.status_code == 422
        assert "account roles this engine understands" in response.json()["detail"]

    async def test_the_screen_offers_the_same_vocabulary_the_model_is_offered(self, client, case_id):
        await _attach_trial_balance(client, case_id)
        body = (await client.get(f"/api/cases/{case_id}/investigation/documents/account-roles")).json()
        assert {option["value"] for option in body["options"]} == {r.value for r in AccountRole}
        assert all(option["describes"] for option in body["options"])

    async def test_confirming_is_recorded_in_the_case_history(self, client, case_id):
        await _attach_trial_balance(client, case_id)
        await client.post(
            f"/api/cases/{case_id}/investigation/documents/account-roles",
            json={"choices": {"4000": "REVENUE_TRADING"}},
        )
        timeline = (await client.get(f"/api/cases/{case_id}/investigation/timeline")).json()["entries"]
        confirmed = [e for e in timeline if e["event_type"] == "MAPPING_CONFIRMED"]
        assert confirmed, "settling what the books mean left no line in the history"
        assert confirmed[0]["detail"]["accounts"] == 1


class TestRememberingTheTaxpayersChart:
    """The point of confirming: the second case costs almost nothing."""

    async def test_a_confirmation_is_stored_against_the_taxpayer(self, client, case_id):
        await _attach_trial_balance(client, case_id)
        await client.post(
            f"/api/cases/{case_id}/investigation/documents/account-roles",
            json={"choices": {"4000": "REVENUE_TRADING"}},
        )
        async with SessionLocal() as session:
            stored = (await session.execute(select(TaxpayerAccountRole))).scalars().all()
        assert [row.account_code for row in stored] == ["4000"]
        assert stored[0].role is AccountRole.REVENUE_TRADING

    async def test_the_next_case_inherits_it_without_being_asked_again(self, client, case_id, case_payload):
        await _attach_trial_balance(client, case_id)
        await client.post(
            f"/api/cases/{case_id}/investigation/documents/account-roles",
            json={"choices": {"4000": "REVENUE_TRADING"}},
        )

        # The same taxpayer, a second case. The taxpayer is matched on their
        # registration, so the payload is the same one.
        second = (await client.post("/api/cases", json=case_payload)).json()["id"]
        await _attach_trial_balance(client, second)
        async with SessionLocal() as session:
            rows = await account_roles.pending(session, uuid.UUID(second))
            await session.commit()
        revenue = next(r for r in rows if r.account_code == "4000")
        assert revenue.proposed_role is AccountRole.REVENUE_TRADING
        assert revenue.proposed_from is RoleSource.REMEMBERED
        assert "earlier case" in revenue.proposed_reason

    async def test_a_renamed_account_comes_back_to_be_looked_at(self, client, case_id, case_payload):
        """The case worth being strict about. An account renamed from
        `Suspense` to `Other revenue` has almost certainly changed what it
        holds, and inheriting the old decision would carry a confirmation
        forward onto something nobody confirmed."""
        await _attach_trial_balance(client, case_id, [("4900", "Suspense", None)])
        await client.post(
            f"/api/cases/{case_id}/investigation/documents/account-roles",
            json={"choices": {"4900": "CLEARING_SUSPENSE"}},
        )

        second = (await client.post("/api/cases", json=case_payload)).json()["id"]
        await _attach_trial_balance(client, second, [("4900", "Other revenue", None)])
        async with SessionLocal() as session:
            rows = await account_roles.pending(session, uuid.UUID(second))
            await session.commit()
        assert rows[0].proposed_from is not RoleSource.REMEMBERED
        assert rows[0].confirmed_role is None

    async def test_spacing_and_case_are_not_a_rename(self, client, case_id, case_payload):
        """A file writing `Sales Revenue` one quarter and `SALES REVENUE  ` the
        next has not renamed anything, and treating it as one would put the
        whole chart back in front of the auditor every period."""
        await _attach_trial_balance(client, case_id, [("4000", "Sales Revenue", None)])
        await client.post(
            f"/api/cases/{case_id}/investigation/documents/account-roles",
            json={"choices": {"4000": "REVENUE_TRADING"}},
        )

        second = (await client.post("/api/cases", json=case_payload)).json()["id"]
        await _attach_trial_balance(client, second, [("4000", "  SALES   REVENUE ", None)])
        async with SessionLocal() as session:
            rows = await account_roles.pending(session, uuid.UUID(second))
            await session.commit()
        assert rows[0].proposed_from is RoleSource.REMEMBERED

    async def test_a_remembered_role_is_shown_rather_than_applied_in_silence(
        self, client, case_id, case_payload
    ):
        """An auditor taking over a case needs to see what their predecessor
        decided and be able to disagree with it."""
        await _attach_trial_balance(client, case_id, [("4000", "Sales", None)])
        await client.post(
            f"/api/cases/{case_id}/investigation/documents/account-roles",
            json={"choices": {"4000": "REVENUE_TRADING"}},
        )
        second = (await client.post("/api/cases", json=case_payload)).json()["id"]
        await _attach_trial_balance(client, second, [("4000", "Sales", None)])

        body = (await client.get(f"/api/cases/{second}/investigation/documents/account-roles")).json()
        row = body["accounts"][0]
        assert row["proposed_role"] == "REVENUE_TRADING"
        assert row["proposed_from"] == "REMEMBERED"
        assert row["confirmed_role"] is None, "inherited is proposed, not confirmed"
        assert body["outstanding"] == 1


class TestTheGate:
    async def test_nothing_reaches_a_rule_until_it_is_confirmed(self, client, case_id):
        await _attach_trial_balance(client, case_id)
        async with SessionLocal() as session:
            await account_roles.pending(session, uuid.UUID(case_id))
            await session.commit()
            assert await account_roles.confirmed_roles(session, uuid.UUID(case_id)) == {}

    async def test_a_confirmed_role_does(self, client, case_id):
        await _attach_trial_balance(client, case_id)
        await client.post(
            f"/api/cases/{case_id}/investigation/documents/account-roles",
            json={"choices": {"4000": "REVENUE_TRADING"}},
        )
        async with SessionLocal() as session:
            roles = await account_roles.confirmed_roles(session, uuid.UUID(case_id))
        assert roles == {"4000": AccountRole.REVENUE_TRADING}

    async def test_confirming_unclassified_is_an_answer_and_is_counted_as_one(self, client, case_id):
        await _attach_trial_balance(client, case_id)
        response = await client.post(
            f"/api/cases/{case_id}/investigation/documents/account-roles",
            json={"choices": {"4900": "UNCLASSIFIED"}},
        )
        body = response.json()
        assert body["confirmed"] == 1
        assert body["unclassified"] == 1, "an account nobody could place has to stay visible as a limitation"

    async def test_the_rules_see_the_confirmed_role_on_the_case(self, client, case_id):
        """End to end: confirm, run a round, and the trial balance checks that
        needed a role have one."""
        await _attach_trial_balance(client, case_id)
        await client.post(
            f"/api/cases/{case_id}/investigation/documents/account-roles",
            json={"choices": {"4000": "REVENUE_TRADING", "2100": "VAT_OUTPUT"}},
        )
        from app.investigation.orchestrator import build_rule_context

        async with SessionLocal() as session:
            ctx = await build_rule_context(session, uuid.UUID(case_id))
        ledger = ctx.ledger()
        assert ledger is not None
        assert [a.gl_account_code for a in ledger.by_role(AccountRole.REVENUE_TRADING)] == ["4000"]
        assert len(ledger.awaiting_a_role) == 2
        assert not ledger.roles_confirmed


class TestAccountsTheScreenMustNotLose:
    async def test_an_account_with_no_code_is_skipped_rather_than_keyed_on_nothing(self, client, case_id):
        await _attach_trial_balance(client, case_id, [(None, "Nameless row", None), ("4000", "Sales", None)])
        async with SessionLocal() as session:
            rows = await account_roles.pending(session, uuid.UUID(case_id))
            await session.commit()
        assert [row.account_code for row in rows] == ["4000"]

    async def test_a_second_pass_does_not_duplicate_or_overwrite_a_confirmation(self, client, case_id):
        await _attach_trial_balance(client, case_id)
        await client.post(
            f"/api/cases/{case_id}/investigation/documents/account-roles",
            json={"choices": {"4000": "REVENUE_TRADING"}},
        )
        async with SessionLocal() as session:
            await account_roles.pending(session, uuid.UUID(case_id))
            await session.commit()
            rows = (
                (
                    await session.execute(
                        select(CaseAccountRole).where(CaseAccountRole.case_id == uuid.UUID(case_id))
                    )
                )
                .scalars()
                .all()
            )
        assert len(rows) == len(TRIAL_BALANCE)
        revenue = next(r for r in rows if r.account_code == "4000")
        assert revenue.confirmed_role is AccountRole.REVENUE_TRADING
        assert revenue.confirmed_at is not None
        assert revenue.confirmed_at < datetime.now(UTC)


class TestTheDatabaseAndTheCodeAgree:
    @staticmethod
    def _migration_0046():
        import importlib.util
        from pathlib import Path

        path = Path(__file__).resolve().parents[1] / "alembic" / "versions" / "0046_what_an_account_is_for.py"
        spec = importlib.util.spec_from_file_location("migration_0046", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    @staticmethod
    def _added_later() -> set[str]:
        """Roles a later migration appended to the enum.

        Postgres can add a value to an enum type and cannot remove one, so the
        taxonomy grows across migrations rather than being restated: the type
        is created once with the roles that existed then, and each role added
        since is one ``ADD VALUE``. Read from the files rather than listed here,
        because a list here is the same thing that drifted.

        Two shapes, because both exist and neither is going to be rewritten as
        the other: a migration adding one role writes it into the statement, and
        one adding several declares the pairs and loops. The first is found in
        the text and the second by importing the module, and a migration using
        neither shape is a migration this does not see - which is why the test
        below pins the shape rather than trusting it.
        """
        import importlib.util
        import re
        from pathlib import Path

        versions = Path(__file__).resolve().parents[1] / "alembic" / "versions"
        pattern = re.compile(r"ALTER TYPE account_role ADD VALUE[^']*'([A-Z_]+)'")
        found: set[str] = set()
        for path in sorted(versions.glob("*.py")):
            source = path.read_text(encoding="utf-8")
            if "account_role" not in source:
                continue
            found |= set(pattern.findall(source))
            spec = importlib.util.spec_from_file_location(f"migration_{path.stem}", path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            found |= {
                value for enum_name, value in getattr(module, "_VALUES", ()) if enum_name == "account_role"
            }
        return found

    def test_the_migrations_declare_exactly_the_roles_the_engine_has(self):
        """Two lists of the same thing, and the enum cannot be edited in place.

        A role added to the taxonomy and not to a migration reaches a fresh
        deployment as an invalid enum value: every confirmation using it fails
        at the database, which is the worst place to find out.

        Both directions, because a role in the enum and not in the code is the
        mirror of the same drift - an auditor can be handed a value the
        taxonomy has no label or description for.
        """
        declared = set(self._migration_0046()._ROLES) | self._added_later()
        assert declared == {role.value for role in AccountRole}, (
            "the account_role enum in the migrations and the taxonomy in the code have drifted"
        )

    def test_a_role_added_after_the_type_existed_is_added_and_not_restated(self):
        """The shape of the growth, pinned so the next one follows it. Rewriting
        the type would take a lock on every column using it and would have to
        be done on a live database; appending a value does not."""
        later = self._added_later()
        assert "VAT_ADJUSTMENTS" in later
        assert "VAT_ADJUSTMENTS" not in set(self._migration_0046()._ROLES)

        # And the other shape: several roles declared as pairs and looped over.
        assert "EMPLOYEE_RECEIVABLES" in later
        assert "EMPLOYEE_RECEIVABLES" not in set(self._migration_0046()._ROLES)

    def test_the_sources_agree_too(self):
        assert set(self._migration_0046()._SOURCES) == {source.value for source in RoleSource}


class TestTheProposalIsStable:
    """Opening the screen twice must not move the ground under a reviewer."""

    async def test_a_model_is_not_asked_twice_about_the_same_account(self, client, case_id):
        await _attach_trial_balance(client, case_id)
        agent = _Agent(
            '{"accounts": [{"code": "4900", "role": "REVENUE_OTHER", "reason": "first answer"},'
            ' {"code": "2100", "role": "VAT_OUTPUT", "reason": "named as output VAT"},'
            ' {"code": "1100", "role": "RECEIVABLES", "reason": "trade debtors"},'
            ' {"code": "4000", "role": "REVENUE_TRADING", "reason": "sales"}]}'
        )
        async with SessionLocal() as session:
            await account_roles.propose(session, uuid.UUID(case_id), agent=agent)
            await account_roles.propose(session, uuid.UUID(case_id), agent=agent)
            await session.commit()
        assert len(agent.asked) == 1, "the second pass asked the model all over again"

    async def test_a_reading_that_failed_is_retried_rather_than_left(self, client, case_id):
        """The case for asking again: no model was configured the first time."""
        await _attach_trial_balance(client, case_id)
        async with SessionLocal() as session:
            await account_roles.propose(session, uuid.UUID(case_id), agent=_Broken())
            await session.commit()
        working = _Agent('{"accounts": [{"code": "4000", "role": "REVENUE_TRADING", "reason": "sales"}]}')
        async with SessionLocal() as session:
            rows = await account_roles.propose(session, uuid.UUID(case_id), agent=working)
            await session.commit()
        assert working.asked, "a failed reading was treated as a finished one"
        assert next(r for r in rows if r.account_code == "4000").proposed_role is (
            AccountRole.REVENUE_TRADING
        )

    async def test_the_reuse_count_says_how_much_work_was_saved_not_how_often_it_was_read(
        self, client, case_id, case_payload
    ):
        await _attach_trial_balance(client, case_id, [("4000", "Sales", None)])
        await client.post(
            f"/api/cases/{case_id}/investigation/documents/account-roles",
            json={"choices": {"4000": "REVENUE_TRADING"}},
        )
        second = (await client.post("/api/cases", json=case_payload)).json()["id"]
        await _attach_trial_balance(client, second, [("4000", "Sales", None)])
        for _ in range(3):
            await client.get(f"/api/cases/{second}/investigation/documents/account-roles")

        async with SessionLocal() as session:
            stored = (await session.execute(select(TaxpayerAccountRole))).scalars().all()
        assert stored[0].times_used == 2, (
            "the counter moved with every page load rather than with every case that inherited it"
        )
