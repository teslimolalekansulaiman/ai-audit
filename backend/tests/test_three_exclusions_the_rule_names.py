"""Rule 22 names three exclusions, and the comparison could report none of them.

"Calculate all bank deposits, excluding inter-account transfers, owners'
deposits, and financing, and compare them with VAT-return sales including VAT."

A deposit read as something other than payment for a supply came out of that
comparison under whatever wording the reading happened to carry, so a statement
full of insurance receipts produced "Insurance payout", "Insurance proceeds" and
"Refund from insurer" as three exclusions of one thing - and nothing anywhere
said which of them rule 22 actually authorises.

That second half is the one that matters. A bridge closing because SAR 368m came
out as inter-account transfers is a document an auditor can check against the
rule. One closing because the same money came out under four headings a reader
invented is not, and on screen the two were the same page.

So the question names its exclusions, the reading records which one applied, and
the comparison keeps the rule's three apart from the fourth - which is not the
rule's, exists to be chosen, and says so.

The naming is general, not banking. A question states its disqualifying facts
and may name them; a verdict says which one applied; anything outside the
declared list is discarded. A provision's exceptions arrive from the provision
itself and stay unnamed, because inventing names for them would be a taxonomy of
exceptions nobody wrote.
"""

import uuid
from datetime import date
from decimal import Decimal

import pytest

from app.ai.criteria import Criteria, Disqualifier, Label
from app.domain.documents import DocumentKind
from app.investigation import receipts
from app.investigation.enums import DatasetKind, ParseStatus
from app.investigation.models import BankLine, Dataset, ReceiptReading
from app.investigation.questions import (
    EXCLUSION_LABELS,
    FINANCING,
    INTERNAL_TRANSFER,
    OTHER_NON_SUPPLY,
    OWNER_FUNDING,
    RECEIPT_QUESTION_KEY,
    STATED_EXCLUSIONS,
)
from app.models import AuditCase, CaseDocument, Taxpayer

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


# ------------------------------------------------ a question names its own
class TestAQuestionMayNameItsDisqualifiers:
    def test_an_unnamed_fact_still_works(self):
        """A provision's exceptions are discovered per article. Naming them
        here would be a taxonomy of exceptions nobody wrote."""
        asking = Criteria(label="X", obligation="o", criteria="c", disqualifying=("a fact",))
        assert [e.fact for e in asking.exceptions] == ["a fact"]
        assert [e.key for e in asking.exceptions] == [""]
        assert asking.keys == ()

    def test_a_named_fact_carries_its_name(self):
        asking = Criteria(
            label="X",
            obligation="o",
            criteria="c",
            disqualifying=(Disqualifier("a fact", "NAMED"),),
        )
        assert asking.keys == ("NAMED",)

    def test_named_and_unnamed_mix(self):
        asking = Criteria(
            label="X",
            obligation="o",
            criteria="c",
            disqualifying=("loose", Disqualifier("tight", "TIGHT")),
        )
        assert [e.fact for e in asking.exceptions] == ["loose", "tight"]
        assert asking.keys == ("TIGHT",)

    def test_a_fact_says_whether_the_rule_states_it(self):
        """The distinction the whole class exists for. Stated by default,
        because most exceptions come from the thing that is asking."""
        assert Disqualifier("a fact").stated is True
        assert Disqualifier("a fact", "K", stated=False).stated is False


class TestRuleTwentyTwoNamesFour:
    def test_the_three_the_rule_states(self):
        assert STATED_EXCLUSIONS == (INTERNAL_TRANSFER, OWNER_FUNDING, FINANCING)

    def test_and_a_fourth_the_rule_does_not(self):
        assert OTHER_NON_SUPPLY not in STATED_EXCLUSIONS
        assert OTHER_NON_SUPPLY in receipts.RECEIPT_QUESTION.keys

    def test_every_key_has_something_to_read_on_a_screen(self):
        for key in receipts.RECEIPT_QUESTION.keys:
            assert EXCLUSION_LABELS.get(key, "").strip(), f"{key} reads as nothing"

    def test_the_question_declares_exactly_these_four(self):
        assert set(receipts.RECEIPT_QUESTION.keys) == {
            INTERNAL_TRANSFER,
            OWNER_FUNDING,
            FINANCING,
            OTHER_NON_SUPPLY,
        }

    def test_the_fourth_one_is_marked_as_not_the_rules(self):
        by_key = {e.key: e for e in receipts.RECEIPT_QUESTION.exceptions}
        assert by_key[OTHER_NON_SUPPLY].stated is False
        for key in STATED_EXCLUSIONS:
            assert by_key[key].stated is True

    def test_the_fourth_one_asks_what_the_line_appears_to_be(self):
        """Rule 1: a vocabulary that cannot declare itself incomplete reports a
        false pass. This is the heading that declares it, so it has to ask for
        the thing the heading does not say."""
        by_key = {e.key: e for e in receipts.RECEIPT_QUESTION.exceptions}
        assert "reason" in by_key[OTHER_NON_SUPPLY].fact.lower()

    def test_no_name_is_a_taxpayer_a_sector_or_a_language(self):
        for key, shown in EXCLUSION_LABELS.items():
            text = f"{key} {shown}".lower()
            for word in ("school", "arabic", "riyad", "bank of"):
                assert word not in text


# ------------------------------------------------------- nothing invented
class TestNothingAModelInventsSurvives:
    async def _classify(self, monkeypatch, asking, answer):
        from app.ai import sweep
        from app.ai.criteria import Line

        async def reply(*args, **kwargs):
            return {"lines": [dict(answer, ref="L1")]}

        monkeypatch.setattr(sweep, "_complete", reply)
        return await sweep.apply_criteria(
            llm=object(),
            case_ref="case",
            asking=asking,
            lines=[Line(row_id=None, ref="L1", counterparty="", description="d")],
            activities=(),
        )

    @pytest.mark.asyncio
    async def test_a_declared_name_is_kept(self, monkeypatch):
        got = await self._classify(
            monkeypatch,
            receipts.RECEIPT_QUESTION,
            {"label": "EXCLUDED", "reason": "r", "excluded_under": FINANCING},
        )
        assert got[0].disqualifier == FINANCING

    @pytest.mark.asyncio
    async def test_a_name_nobody_declared_is_dropped(self, monkeypatch):
        """Rule 3. An exclusion category nobody declared is a category no
        auditor can argue with, and the line keeps its label without one."""
        got = await self._classify(
            monkeypatch,
            receipts.RECEIPT_QUESTION,
            {"label": "EXCLUDED", "reason": "r", "excluded_under": "CRYPTO_PROCEEDS"},
        )
        assert got[0].label is Label.EXCLUDED
        assert got[0].disqualifier == ""

    @pytest.mark.asyncio
    async def test_a_question_that_named_none_stores_none(self, monkeypatch):
        asking = Criteria(label="X", obligation="o", criteria="c", disqualifying=("loose",))
        got = await self._classify(
            monkeypatch,
            asking,
            {"label": "EXCLUDED", "reason": "r", "excluded_under": "ANYTHING"},
        )
        assert got[0].disqualifier == ""

    @pytest.mark.asyncio
    async def test_the_names_reach_the_prompt(self, monkeypatch):
        """A reader asked to choose from a list it was never shown can only
        guess, which is the defect that put seventy transfers into sales."""
        from app.ai import sweep
        from app.ai.criteria import Line

        seen = {}

        async def reply(llm, template, **kwargs):
            seen.update(kwargs.get("fields", {}))
            return {"lines": []}

        monkeypatch.setattr(sweep, "_complete", reply)
        await sweep.apply_criteria(
            llm=object(),
            case_ref="case",
            asking=receipts.RECEIPT_QUESTION,
            lines=[Line(row_id=None, ref="L1", counterparty="", description="d")],
            activities=(),
        )
        for key in receipts.RECEIPT_QUESTION.keys:
            assert f"[{key}]" in seen["disqualifying"]


# ------------------------------------------------------------- the reading
class TestAReadingCarriesTheHeadingItWasFiledUnder:
    def test_an_exclusion_reports_its_heading(self):
        read = receipts.Reading("w", "k", Label.EXCLUDED, "r", disqualifier=FINANCING)
        assert read.excluded_under == FINANCING

    def test_not_engaged_is_an_exclusion_too(self):
        """The question is asked positively, so a line the criteria do not
        reach and one an exception takes back out are the same answer to it."""
        read = receipts.Reading("w", "k", Label.NOT_ENGAGED, "r", disqualifier=OWNER_FUNDING)
        assert read.excluded_under == OWNER_FUNDING

    def test_a_wording_that_engages_reports_no_heading(self):
        """So a stale heading cannot be read off a line that is in the
        comparison, which would both count it and explain it away."""
        read = receipts.Reading("w", "k", Label.ENGAGES, "r", disqualifier=FINANCING)
        assert read.excluded_under == ""

    def test_nor_does_one_nobody_could_decide(self):
        read = receipts.Reading("w", "k", Label.UNCLEAR, "r", disqualifier=FINANCING)
        assert read.excluded_under == ""


# --------------------------------------------------------------- the bridge
def _reading(label: Label, under: str = "", account: str = "") -> receipts.Reading:
    return receipts.Reading("w", "k", label, "read", account_reference=account, disqualifier=under)


class _Ctx:
    """The narrowest thing the bridge asks of a context."""

    def __init__(self, readings: dict[str, receipts.Reading], accounts=(), names=()):
        self._readings = readings
        self.taxpayer_accounts = set(accounts)
        #: Both halves of the ownership test, because the transfer claim is
        #: settled on either and the bridge asks for both.
        self.taxpayer_names = set(names)

    def reading(self, question, description):
        return self._readings.get(description)


class _Line:
    def __init__(self, description: str, amount: str):
        self.description = description
        self.deposit_amount = Decimal(amount)
        self.is_deposit = True


class _Statement:
    def __init__(self, lines):
        self.lines = lines


class TestTheComparisonReportsEachExclusionByName:
    def _found(self, readings, lines, accounts=(), names=()):
        from app.rules.recon_bridges import _receipts

        return _receipts(_Ctx(readings, accounts, names), _Statement(lines), RECEIPT_QUESTION_KEY)

    def test_two_wordings_under_one_exclusion_are_one_heading(self):
        """The defect in one assertion. Grouped on the reason these were two
        headings, because two readings described the same thing differently."""
        found = self._found(
            {
                "a": _reading(Label.EXCLUDED, FINANCING),
                "b": _reading(Label.EXCLUDED, FINANCING),
            },
            [_Line("a", "100.00"), _Line("b", "200.00")],
        )
        assert set(found.excluded) == {EXCLUSION_LABELS[FINANCING]}
        amount, count, stated = found.excluded[EXCLUSION_LABELS[FINANCING]]
        assert amount == Decimal("300.00")
        assert count == 2
        assert stated is True

    def test_each_of_the_rules_three_is_its_own_heading(self):
        """The transfer carries an account the taxpayer is established to hold,
        and the other two carry nothing. That asymmetry is the rule's, not this
        test's: التحويلات البينية is the one exclusion of the three that is a
        claim about whose account the money came from, so it is the one that is
        corroborated before it is applied. An owner's deposit and a financing
        drawdown come from somebody who is not the taxpayer."""
        found = self._found(
            {
                "t": _reading(Label.EXCLUDED, INTERNAL_TRANSFER, account="9988"),
                "o": _reading(Label.EXCLUDED, OWNER_FUNDING),
                "f": _reading(Label.EXCLUDED, FINANCING),
            },
            [_Line("t", "10.00"), _Line("o", "20.00"), _Line("f", "30.00")],
            accounts=("9988",),
        )
        assert set(found.excluded) == {
            EXCLUSION_LABELS[INTERNAL_TRANSFER],
            EXCLUSION_LABELS[OWNER_FUNDING],
            EXCLUSION_LABELS[FINANCING],
        }
        assert found.excluded_beyond_the_rule == Decimal("0.00")

    def test_what_came_out_beyond_the_rule_is_its_own_figure(self):
        """The judgement an auditor has to agree with rather than read past."""
        found = self._found(
            {
                "f": _reading(Label.EXCLUDED, FINANCING),
                "x": _reading(Label.EXCLUDED, OTHER_NON_SUPPLY),
            },
            [_Line("f", "100.00"), _Line("x", "25.00")],
        )
        assert found.excluded_total == Decimal("125.00")
        assert found.excluded_beyond_the_rule == Decimal("25.00")

    def test_a_reading_with_no_heading_is_filed_under_saying_so(self):
        """Read before the question named its exclusions, or under none of
        them. Still out of the comparison, and visibly unfiled."""
        found = self._found(
            {"x": _reading(Label.NOT_ENGAGED)},
            [_Line("x", "40.00")],
        )
        heading = next(iter(found.excluded))
        assert heading not in EXCLUSION_LABELS.values()
        assert found.excluded_beyond_the_rule == Decimal("40.00")

    def test_an_established_account_names_its_own_group(self):
        """The one group the file proves rather than a reading claiming it, so
        it reads the same on every case and counts as the rule's."""
        found = self._found(
            {"t": _reading(Label.EXCLUDED, OTHER_NON_SUPPLY, account="SA99")},
            [_Line("t", "70.00")],
            accounts={"SA99"},
        )
        assert found.excluded_beyond_the_rule == Decimal("0.00")
        assert found.excluded_total == Decimal("70.00")

    def test_a_deposit_that_engages_is_in_no_heading(self):
        found = self._found(
            {"s": _reading(Label.ENGAGES)},
            [_Line("s", "500.00")],
        )
        assert found.excluded == {}
        assert found.comparable == Decimal("500.00")

    def test_the_rules_own_exclusions_come_first(self):
        """Order on screen is the order of how much the reader had to decide."""
        from app.investigation.enums import ReconciliationKind
        from app.rules.recon_bridges import _receipts_bridge

        found = self._found(
            {
                "x": _reading(Label.EXCLUDED, OTHER_NON_SUPPLY),
                "f": _reading(Label.EXCLUDED, FINANCING),
            },
            [_Line("x", "900.00"), _Line("f", "10.00")],
        )
        bridge = _receipts_bridge(
            ReconciliationKind.BANK_RECEIPTS_VS_RETURN, "L", Decimal("1.00"), found, "src"
        )
        assert bridge.items[0].label.startswith(EXCLUSION_LABELS[FINANCING])
        assert "beyond the exclusions the rule states" in bridge.items[1].source


# -------------------------------------------------------------- the auditor
async def _case(session) -> AuditCase:
    taxpayer = Taxpayer(
        name="Any Taxpayer",
        tin="3001112223",
        vat_number="300111222300003",
        contact_phone="+966500000002",
        contact_address="Riyadh",
        email="finance@example.test",
    )
    session.add(taxpayer)
    await session.flush()
    case = AuditCase(
        case_number="VAT-2026-09800",
        taxpayer_id=taxpayer.id,
        creation_reason="Exclusion naming test",
        tax_period_from=date(2025, 4, 1),
        tax_period_to=date(2025, 6, 30),
        audit_manager="B. Manager",
        audit_supervisor="C. Supervisor",
        audit_officer="A. Officer",
    )
    session.add(case)
    await session.flush()
    document = CaseDocument(
        case_id=case.id,
        document_kind=DocumentKind.BANK_STATEMENT,
        filename="bank.xlsx",
        content_type=XLSX,
        size_bytes=1024,
        sha256=uuid.uuid4().hex,
        data=b"not a real workbook",
    )
    session.add(document)
    await session.flush()
    dataset = Dataset(
        case_id=case.id,
        document_id=document.id,
        kind=DatasetKind.BANK_STATEMENT,
        version=1,
        checksum=uuid.uuid4().hex,
        parse_status=ParseStatus.PARSED,
        is_current=True,
    )
    session.add(dataset)
    await session.flush()
    session.add(
        BankLine(
            dataset_id=dataset.id,
            row_number=1,
            transaction_date=date(2025, 5, 1),
            description="تحويل داخلي",
            deposit_amount=Decimal("368543500.00"),
        )
    )
    await session.flush()
    return case


async def _read(session, case, label: str, under: str) -> None:
    session.add(
        ReceiptReading(
            taxpayer_id=case.taxpayer_id,
            question=RECEIPT_QUESTION_KEY,
            fingerprint=receipts.fingerprint("تحويل داخلي"),
            wording="تحويل داخلي",
            label=label,
            reason="read",
            disqualifier=under,
        )
    )
    await session.flush()


@pytest.mark.asyncio
class TestTheScreenSaysWhichExclusion:
    async def test_the_view_carries_the_heading_and_whether_the_rule_states_it(self, session):
        from app.investigation import receipts_service

        case = await _case(session)
        await _read(session, case, "EXCLUDED", INTERNAL_TRANSFER)
        view = await receipts_service.view(session, case.id)

        row = view["wordings"][0]
        assert row["excluded_under"] == INTERNAL_TRANSFER
        assert row["excluded_under_label"] == EXCLUSION_LABELS[INTERNAL_TRANSFER]
        assert row["exclusion_stated"] is True

    async def test_the_fourth_heading_says_the_rule_does_not_state_it(self, session):
        from app.investigation import receipts_service

        case = await _case(session)
        await _read(session, case, "EXCLUDED", OTHER_NON_SUPPLY)
        view = await receipts_service.view(session, case.id)
        assert view["wordings"][0]["exclusion_stated"] is False

    async def test_relabelling_to_a_supply_clears_the_heading(self, session):
        """Otherwise the comparison would both count it and explain it away."""
        case = await _case(session)
        await _read(session, case, "EXCLUDED", FINANCING)
        row = await receipts.relabel(
            session,
            case.taxpayer_id,
            RECEIPT_QUESTION_KEY,
            receipts.fingerprint("تحويل داخلي"),
            Label.ENGAGES,
            by="A. Officer",
        )
        assert row.disqualifier == ""

    async def test_an_auditor_can_move_it_to_another_exclusion(self, session):
        case = await _case(session)
        await _read(session, case, "EXCLUDED", OTHER_NON_SUPPLY)
        row = await receipts.relabel(
            session,
            case.taxpayer_id,
            RECEIPT_QUESTION_KEY,
            receipts.fingerprint("تحويل داخلي"),
            Label.EXCLUDED,
            by="A. Officer",
            disqualifier=INTERNAL_TRANSFER,
        )
        assert row.disqualifier == INTERNAL_TRANSFER
        assert row.confirmed is True

    async def test_saying_nothing_keeps_the_heading_already_there(self, session):
        case = await _case(session)
        await _read(session, case, "EXCLUDED", FINANCING)
        row = await receipts.relabel(
            session,
            case.taxpayer_id,
            RECEIPT_QUESTION_KEY,
            receipts.fingerprint("تحويل داخلي"),
            Label.EXCLUDED,
            by="A. Officer",
        )
        assert row.disqualifier == FINANCING

    async def test_an_auditor_can_say_out_under_none_of_these(self, session):
        """A real answer, and the one that keeps the list honest."""
        case = await _case(session)
        await _read(session, case, "EXCLUDED", FINANCING)
        row = await receipts.relabel(
            session,
            case.taxpayer_id,
            RECEIPT_QUESTION_KEY,
            receipts.fingerprint("تحويل داخلي"),
            Label.EXCLUDED,
            by="A. Officer",
            disqualifier="",
        )
        assert row.disqualifier == ""


@pytest.mark.asyncio
class TestTheRouteRefusesAHeadingNobodyDeclared:
    async def test_a_name_outside_the_list_is_refused(self, client, case_id, session):
        """Dropped when a model supplies it, refused when a person does: an
        auditor typing a wrong name has made a mistake worth telling them
        about, and storing nothing would leave their deduction unfiled."""
        got = await client.post(
            f"/api/cases/{case_id}/investigation/receipts/not-a-wording/label",
            json={"label": "EXCLUDED", "excluded_under": "CRYPTO_PROCEEDS"},
        )
        assert got.status_code == 422
        assert "CRYPTO_PROCEEDS" in got.json()["detail"]

    async def test_the_message_names_what_is_allowed(self, client, case_id):
        got = await client.post(
            f"/api/cases/{case_id}/investigation/receipts/not-a-wording/label",
            json={"label": "EXCLUDED", "excluded_under": "NOPE"},
        )
        for key in receipts.RECEIPT_QUESTION.keys:
            assert key in got.json()["detail"]

    async def test_a_declared_name_gets_past_validation(self, client, case_id):
        """404 because no such wording is on this case - which means the name
        itself was accepted."""
        got = await client.post(
            f"/api/cases/{case_id}/investigation/receipts/not-a-wording/label",
            json={"label": "EXCLUDED", "excluded_under": FINANCING},
        )
        assert got.status_code == 404
