"""Reading the registers with no question already in hand.

The only path that reaches an issue on a file where every deterministic check
passes - and therefore the one with the most ways to go wrong. What is tested
here is every guard that keeps it from becoming a screen of vague unease:

    it refuses without a premise        an observation nobody can argue with is
                                        worse than no observation
    it groups rather than enumerates    eleven lines, one reason, one question
    the model names, Python sums        a model that never saw a figure cannot
                                        assert one
    a locator must be one we sent       a real quote on an invented row sends an
                                        auditor somewhere that looks fine
"""

import uuid
from datetime import date
from decimal import Decimal

import pytest

from app.domain.documents import DocumentKind
from app.investigation import discovery
from app.investigation.discovery import Observation, Sweep, to_signals
from app.investigation.enums import DatasetKind, ParseStatus, SignalOrigin
from app.investigation.models import BusinessProfile, Dataset, RegisterRow
from app.investigation.narrative import Passage
from app.models import AuditCase, CaseDocument, Taxpayer

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _passages(*texts: str, prefix: str = "purchase-register") -> list[Passage]:
    return [Passage(locator=f"{prefix}#row-{index + 1}", text=text) for index, text in enumerate(texts)]


# --------------------------------------------------------- what survives
class TestVerification:
    def test_an_observation_naming_no_line_we_sent_is_dropped(self):
        """A real quote on an invented row is the expensive failure.

        The auditor goes and looks, finds genuine text on that row, and has no
        reason to doubt anything else the sweep said.
        """
        kept, misplaced, _ = discovery._accept(
            [
                {
                    "observation": "Catering",
                    "why": "Does not fit",
                    "locators": ["purchase-register#row-999"],
                    "quotes": ["Catering, staff eid party"],
                }
            ],
            _passages("Catering, staff eid party"),
        )
        assert kept == []
        assert misplaced == 1

    def test_an_observation_quoting_nothing_that_is_there_is_dropped(self):
        kept, _, unquoted = discovery._accept(
            [
                {
                    "observation": "Gifts",
                    "why": "Does not fit",
                    "locators": ["purchase-register#row-1"],
                    "quotes": ["luxury watches for the board"],
                }
            ],
            _passages("Catering, staff eid party"),
        )
        assert kept == []
        assert unquoted == 1

    def test_an_observation_with_no_quotes_at_all_is_dropped(self):
        kept, _, unquoted = discovery._accept(
            [{"observation": "Something", "locators": ["purchase-register#row-1"]}],
            _passages("Catering, staff eid party"),
        )
        assert kept == []
        assert unquoted == 1

    def test_a_verified_observation_keeps_its_lines_and_its_words(self):
        kept, _, _ = discovery._accept(
            [
                {
                    "observation": "Staff entertainment",
                    "why": "This business installs air conditioning.",
                    "locators": ["purchase-register#row-1", "purchase-register#row-2"],
                    "quotes": ["Catering, staff eid party"],
                }
            ],
            _passages("Catering, staff eid party", "ضيافة وهدايا للعملاء"),
        )
        assert len(kept) == 1
        assert kept[0].locators == ["purchase-register#row-1", "purchase-register#row-2"]
        assert kept[0].why.startswith("This business installs")

    def test_arabic_quotes_verify(self):
        kept, _, _ = discovery._accept(
            [
                {
                    "observation": "Hospitality and gifts",
                    "why": "Outside what the business sells.",
                    "locators": ["purchase-register#row-1"],
                    "quotes": ["ضيافة وهدايا للعملاء"],
                }
            ],
            _passages("ضيافة وهدايا للعملاء"),
        )
        assert len(kept) == 1

    def test_nothing_returned_is_a_complete_answer(self):
        kept, misplaced, unquoted = discovery._accept([], _passages("Cement, 40 bags"))
        assert (kept, misplaced, unquoted) == ([], 0, 0)

    def test_a_non_list_is_not_an_answer(self):
        assert discovery._accept("no observations", _passages("x")) == ([], 0, 0)


# ------------------------------------------------------------- the grouping
class TestGrouping:
    def test_the_key_comes_from_the_words_not_the_rows(self):
        """A corrected register moves the rows; the question is the same.

        Keying on rows would open a fresh question every time a line number
        shifted, and lose everything established about the last one.
        """
        first = Observation(observation="Staff entertainment", why="", locators=["a#row-1"])
        second = Observation(observation="Staff  entertainment.", why="", locators=["a#row-9"])
        assert first.key == second.key

    def test_different_reasons_are_different_questions(self):
        assert (
            Observation(observation="Staff entertainment", why="").key
            != Observation(observation="Motor vehicles", why="").key
        )


# -------------------------------------------------------- what Python computes
@pytest.mark.asyncio
class TestQuantifying:
    @pytest.fixture
    async def case(self, session):
        taxpayer = Taxpayer(
            name="Example Trading Co",
            tin="3001234567",
            vat_number="300123456700003",
            contact_phone="+966500000000",
            contact_address="Riyadh",
            email="finance@example.test",
        )
        session.add(taxpayer)
        await session.flush()
        record = AuditCase(
            case_number="VAT-2026-09400",
            taxpayer_id=taxpayer.id,
            creation_reason="Discovery sweep test",
            tax_period_from=date(2025, 1, 1),
            tax_period_to=date(2025, 3, 31),
            audit_manager="B. Manager",
            audit_supervisor="C. Supervisor",
            audit_officer="A. Officer",
        )
        session.add(record)
        await session.flush()
        return record

    async def _register(self, session, case) -> Dataset:
        document = CaseDocument(
            case_id=case.id,
            document_kind=DocumentKind.PURCHASE_REGISTER,
            filename="purchases.xlsx",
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
            kind=DatasetKind.PURCHASE_REGISTER,
            version=1,
            checksum=uuid.uuid4().hex,
            parse_status=ParseStatus.PARSED,
        )
        session.add(dataset)
        await session.flush()
        return dataset

    async def test_the_figures_are_summed_from_the_rows_the_model_named(self, session, case):
        """The classifier was shown descriptions and no amounts.

        Every figure an auditor eventually reads was computed here, from rows
        it pointed at rather than numbers it produced.
        """
        dataset = await self._register(session, case)
        session.add_all(
            [
                RegisterRow(
                    dataset_id=dataset.id,
                    row_number=1,
                    description="Catering, staff eid party",
                    amount_excl_vat=Decimal("10000.00"),
                    vat_charged=Decimal("1500.00"),
                ),
                RegisterRow(
                    dataset_id=dataset.id,
                    row_number=2,
                    description="Gifts for customers",
                    amount_excl_vat=Decimal("4000.00"),
                    vat_charged=Decimal("600.00"),
                ),
                RegisterRow(
                    dataset_id=dataset.id,
                    row_number=3,
                    description="Cement, 40 bags",
                    amount_excl_vat=Decimal("90000.00"),
                    vat_charged=Decimal("13500.00"),
                ),
            ]
        )
        await session.flush()

        item = Observation(
            observation="Staff entertainment and gifts",
            why="This business installs air conditioning.",
            locators=["purchase-register#row-1", "purchase-register#row-2"],
        )
        await discovery._quantify(session, case.id, item)

        assert item.rows == 2
        assert item.amount == Decimal("14000.00")
        assert item.vat == Decimal("2100.00")

    async def test_a_row_the_platform_holds_no_figures_for_counts_but_adds_nothing(self, session, case):
        """An absent figure is a smaller lie than an estimated one."""
        item = Observation(
            observation="Account name suggests entertainment",
            why="",
            locators=["general-ledger#row-9"],
        )
        await discovery._quantify(session, case.id, item)

        assert item.rows == 1
        assert item.amount is None
        assert item.vat is None


# ------------------------------------------------------------- the refusals
@pytest.mark.asyncio
class TestRefusing:
    async def test_it_refuses_without_a_premise(self, session):
        """An unanchored sweep has no criteria, so it cannot say what it did
        not find, and every observation it produces is unarguable."""
        found = await discovery.sweep(
            session,
            case_id=uuid.uuid4(),
            case_number="VAT-1",
            profile=None,
            llm=None,
        )
        assert not found.ran
        assert "could not be established" in found.reason
        assert found.observations == []

    async def test_a_profile_the_reader_could_not_fill_is_not_a_premise(self, session):
        found = await discovery.sweep(
            session,
            case_id=uuid.uuid4(),
            case_number="VAT-1",
            profile=BusinessProfile(activity="", auditor_activity=""),
            llm=None,
        )
        assert not found.ran

    async def test_the_auditors_own_wording_is_a_premise(self, session):
        """It gets past the premise guard and stops at the next one - no
        register - rather than being refused for having no premise."""
        found = await discovery.sweep(
            session,
            case_id=uuid.uuid4(),
            case_number="VAT-1",
            profile=BusinessProfile(activity="", auditor_activity="Plant hire."),
            llm=None,
        )
        assert not found.ran
        assert "nothing to read" in found.reason


# ---------------------------------------------------------------- the signals
class TestSignals:
    def test_each_observation_becomes_one_question(self):
        found = Sweep(
            ran=True,
            lines_read=200,
            basis="Not every row was read: purchase register (200 of 4200 rows carrying text).",
            observations=[
                Observation(
                    observation="Staff entertainment and gifts",
                    why="This business installs air conditioning.",
                    locators=["purchase-register#row-1", "purchase-register#row-2"],
                    quotes=["Catering, staff eid party"],
                    rows=2,
                    amount=Decimal("14000.00"),
                    vat=Decimal("2100.00"),
                )
            ],
        )
        (signal,) = to_signals(found)

        assert signal.origin is SignalOrigin.DOCUMENT_READING
        assert signal.amount == Decimal("2100.00")
        assert "installs air conditioning" in signal.statement
        assert signal.detail["quoted"] == "Catering, staff eid party"
        assert "200 of 4200" in signal.detail["basis"]

    def test_it_is_read_not_measured(self):
        """The quotation proves the words exist. That they do not fit this
        business is a judgement, and the panel must not show it as arithmetic."""
        found = Sweep(ran=True, observations=[Observation(observation="X", why="Y")])
        (signal,) = to_signals(found)
        assert signal.measured is False

    def test_a_sweep_that_found_nothing_raises_nothing(self):
        assert to_signals(Sweep(ran=True)) == []

    def test_a_sweep_that_did_not_run_raises_nothing(self):
        assert to_signals(Sweep.refused("no model")) == []

    def test_the_lines_travel_with_the_question(self):
        """An auditor cannot open a statistic."""
        found = Sweep(
            ran=True,
            observations=[
                Observation(
                    observation="X",
                    why="Y",
                    locators=["purchase-register#row-4", "purchase-register#row-7"],
                    rows=2,
                )
            ],
        )
        (signal,) = to_signals(found)
        assert "purchase-register#row-4" in signal.detail["lines"]
        assert signal.detail["rows"] == "2"


class TestWhatTheModelIsAllowedToRead:
    """Every population that carries text, not the two that carry prices.

    The sweep used to filter its passages down to the sales and purchase
    registers before the model saw any of them, using a test for "can Python
    price this row" to decide "may the model read these words". So the bank
    statement, the general ledger, the trial balance and both customs registers
    were collected and thrown away unread - and the trial balance, whose
    account names are the most telling text on many cases, was never collected
    at all. An account called "entertainment" is exactly what this sweep exists
    to notice.
    """

    def test_the_trial_balance_is_read_the_way_the_ledger_is(self):
        """Both are lists of accounts and both land in the same rows, so a
        reading that took one and not the other was reading the ingestion
        table rather than the document."""
        import inspect

        from app.investigation import narrative

        source = inspect.getsource(narrative._from_dataset)
        assert "DatasetKind.TRIAL_BALANCE" in source

    def test_no_population_is_filtered_out_before_the_model_sees_it(self):
        """The guard against a claim like this drifting back in: it was one
        list comprehension, and it read like a sensible narrowing."""
        import inspect

        from app.investigation import discovery

        source = inspect.getsource(discovery.sweep)
        assert "_QUANTIFIABLE" not in source, (
            "the sweep is narrowing what the model may read by what Python can price"
        )

    def test_a_locator_python_cannot_price_still_carries_its_rows(self):
        """_quantify was always built for this - 'the money is left absent
        rather than estimated' - which is why letting the other populations
        through needed nothing else."""
        item = discovery.Observation(
            observation="Accounts named for hospitality",
            why="Two ledger accounts read as entertainment.",
            locators=["general-ledger#row-4", "trial-balance#row-9"],
        )
        assert discovery._QUANTIFIABLE.get("general-ledger") is None
        assert discovery._QUANTIFIABLE.get("trial-balance") is None
        assert item.amount is None and item.vat is None

    def test_the_signal_names_the_populations_it_was_read_from(self):
        """ "60 register line(s)" said neither which register nor, once more
        than two were read, whether a register was involved. A question off the
        trial balance and one off the purchase register are answered by
        different documents."""
        found = discovery.Sweep(
            ran=True,
            observations=[
                discovery.Observation(
                    observation="Accounts named for hospitality",
                    why="Reads as entertainment.",
                    locators=["trial-balance#row-9"],
                )
            ],
            lines_read=3,
            populations=("trial balance (2 line(s))", "bank statement (1 line(s))"),
        )
        (signal,) = discovery.to_signals(found)
        assert "trial balance" in signal.detail["read_from"]
        assert "bank statement" in signal.detail["read_from"]

    def test_the_populations_are_counted_from_the_lines_actually_sent(self):
        passages = [
            *_passages("a", "b", prefix="trial-balance"),
            *_passages("c", prefix="bank-statement"),
        ]
        assert discovery._populations(passages) == (
            "trial balance (2 line(s))",
            "bank statement (1 line(s))",
        )
