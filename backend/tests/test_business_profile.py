"""What the taxpayer appears to do, read off their own register.

The premise every description-derived observation stands on, so the properties
that matter are about how far it is allowed to claim:

    it is read from sales, never purchases   or the population it will be used
                                             to test absorbs its own outliers
    it is blind to the registration          or the cross-check is the
                                             registration checked against itself
    it is quoted, or it is not kept          a claim about the file citing none
                                             of it is a claim about nothing
    the auditor outranks it                  and a rebuild does not undo them
"""

from datetime import date

import pytest

from app.ai.business import Divergence, Profile, Support, derive
from app.investigation import business_service
from app.investigation.enums import SignalOrigin
from app.investigation.models import BusinessProfile
from app.investigation.narrative import Gathering, Passage
from app.models import AuditCase, Taxpayer, TaxpayerActivity


def _sales(*texts: str) -> Gathering:
    return Gathering(
        passages=tuple(
            Passage(locator=f"sales-register#row-{index + 1}", text=text) for index, text in enumerate(texts)
        ),
        coverage={"SALES_REGISTER": (len(texts), len(texts))},
    )


class _Agent:
    """Stands in for the model, returning whatever the test wants back."""

    def __init__(self, payload: str) -> None:
        self._payload = payload
        self.seen: dict = {}

    async def run(self, **fields) -> str:
        self.seen = fields
        return self._payload


# ------------------------------------------------------------ what it reads
@pytest.mark.asyncio
class TestReadingTheRegister:
    async def test_it_reads_only_the_sales_register(self):
        """The circularity guard, and the reason it exists.

        The profile is what purchases get tested against. Derive it from
        purchases too and a block of entertainment invoices becomes "this
        business does hospitality" - after which nothing in the register looks
        out of place, and the sweep quietly finds nothing for the rest of time.
        """
        gathering = Gathering(
            passages=(
                Passage(locator="sales-register#row-1", text="AC installation, Riyadh tower"),
                Passage(locator="purchase-register#row-1", text="Catering, staff eid party"),
            ),
            coverage={"SALES_REGISTER": (1, 1), "PURCHASE_REGISTER": (1, 1)},
        )
        agent = _Agent(
            '{"activity": "Installs air conditioning.", "sells": ["AC installation"],'
            ' "evidence": [{"quote": "AC installation", "locator": "sales-register#row-1"}]}'
        )
        await derive(agent, gathering, case_number="VAT-1")

        assert "sales-register#row-1" in agent.seen["lines"]
        assert "purchase-register" not in agent.seen["lines"]

    async def test_a_case_with_no_sales_descriptions_says_so(self):
        profile = await derive(_Agent("{}"), Gathering(), case_number="VAT-1")
        assert not profile.read
        assert "No sales register with descriptions" in profile.reason
        assert not profile.usable

    async def test_a_reading_with_nothing_quoted_behind_it_is_not_kept(self):
        """A claim about the file that cites none of it is a claim about nothing."""
        agent = _Agent('{"activity": "Runs a hospitality business.", "evidence": []}')
        profile = await derive(agent, _sales("AC installation, Riyadh tower"), case_number="VAT-1")

        assert profile.read
        assert profile.activity == ""
        assert not profile.usable
        assert "could not be traced back" in profile.reason

    async def test_a_quote_that_is_not_in_the_lines_is_discarded(self):
        agent = _Agent(
            '{"activity": "Installs air conditioning.", "evidence": ['
            '{"quote": "AC installation", "locator": "sales-register#row-1"},'
            '{"quote": "catering for four hundred", "locator": "sales-register#row-1"}]}'
        )
        profile = await derive(agent, _sales("AC installation, Riyadh tower"), case_number="VAT-1")

        assert len(profile.support) == 1
        assert profile.unquoted == 1

    async def test_a_locator_naming_a_line_we_never_sent_is_discarded(self):
        agent = _Agent(
            '{"activity": "Installs air conditioning.", "evidence": ['
            '{"quote": "AC installation", "locator": "sales-register#row-999"}]}'
        )
        profile = await derive(agent, _sales("AC installation, Riyadh tower"), case_number="VAT-1")
        assert profile.support == ()

    async def test_an_empty_activity_is_a_real_answer_not_a_weak_one(self):
        """The reader saying the register did not tell it what this business does.

        Using that as a premise would put a non-answer behind every observation
        drawn against it.
        """
        agent = _Agent('{"activity": "", "sells": [], "evidence": []}')
        profile = await derive(agent, _sales("INV-1", "INV-2"), case_number="VAT-1")

        assert profile.read
        assert not profile.usable

    async def test_the_reading_is_told_how_much_it_did_not_see(self):
        gathering = Gathering(
            passages=(Passage(locator="sales-register#row-1", text="AC installation"),),
            coverage={"SALES_REGISTER": (1, 4200)},
        )
        agent = _Agent(
            '{"activity": "Installs AC.", "evidence": ['
            '{"quote": "AC installation", "locator": "sales-register#row-1"}]}'
        )
        await derive(agent, gathering, case_number="VAT-1")

        assert "1 of 4200" in agent.seen["limitation"]

    async def test_no_model_configured_is_reported_rather_than_guessed(self):
        profile = await derive(_Agent('{"stand_in": true}'), _sales("AC"), case_number="VAT-1")
        assert not profile.read
        assert "No model is configured" in profile.reason


# ------------------------------------------------------------- the premise
@pytest.mark.asyncio
class TestThePremise:
    async def test_it_carries_its_basis_so_it_can_be_argued_with(self):
        """ "Inconsistent with the business" is unarguable. Naming what the
        business was taken to be, and off how many lines, is not."""
        record = BusinessProfile(
            activity="Installs air conditioning.",
            sells=["AC installation"],
            customers=[],
            lines_read=120,
            basis="Not every row was read: sales register (120 of 4200 rows carrying text).",
            registered_activities=["41 - Construction of buildings"],
            auditor_activity="",
            reason="",
        )
        premise = business_service.premise(record)

        assert "41 - Construction of buildings" in premise
        assert "Installs air conditioning" in premise
        assert "120 sales line(s)" in premise
        assert "120 of 4200" in premise

    async def test_an_unconfirmed_reading_says_it_is_unconfirmed(self):
        record = BusinessProfile(activity="Installs AC.", sells=[], customers=[], lines_read=5)
        assert "not yet been confirmed" in business_service.premise(record)

    async def test_the_auditors_wording_supersedes_the_reading(self):
        record = BusinessProfile(
            activity="Installs air conditioning.",
            auditor_activity="Plant hire and site services.",
            sells=["AC installation"],
            customers=[],
            lines_read=120,
        )
        premise = business_service.premise(record)

        assert "Plant hire and site services" in premise
        assert "supersedes" in premise
        assert "Installs air conditioning" not in premise

    async def test_stated_puts_the_precedence_in_one_place(self):
        """One accessor, because a second caller will get it backwards."""
        assert BusinessProfile(activity="A", auditor_activity="B").stated == "B"
        assert BusinessProfile(activity="A", auditor_activity="").stated == "A"
        assert BusinessProfile(activity="", auditor_activity="").stated == ""

    async def test_nothing_known_is_said_plainly(self):
        assert "Nothing is known" in business_service.premise(None)

    async def test_a_sweep_without_a_premise_is_refused(self):
        """An unanchored sweep has no criteria, so it cannot say what it did not
        find, and every observation it produces is unarguable."""
        assert not business_service.usable(None)
        assert not business_service.usable(BusinessProfile(activity="", auditor_activity=""))
        assert business_service.usable(BusinessProfile(activity="Installs AC."))


# --------------------------------------------------------- the cross-check
class TestTheDivergence:
    def test_a_mismatch_becomes_a_question_that_needs_a_model(self):
        record = BusinessProfile(
            consistent=False,
            divergence="The register shows equipment hire; the registration is construction.",
            unregistered_activity="equipment hire",
            registered_activities=["41 - Construction of buildings"],
            activity="Hires out plant and equipment.",
            lines_read=120,
            auditor_activity="",
        )
        signal = business_service.divergence_signal(record)

        assert signal is not None
        assert signal.origin is SignalOrigin.DOCUMENT_READING
        assert "equipment hire" in signal.statement
        # Read, not measured. The quotation proves the words exist; that the two
        # describe different businesses is a judgement.
        assert signal.measured is False

    def test_agreement_raises_nothing(self):
        assert business_service.divergence_signal(BusinessProfile(consistent=True)) is None

    def test_a_comparison_that_could_not_be_made_raises_nothing(self):
        """Null is not disagreement. No registration on file, or nothing
        readable to compare it with, is silence rather than a mismatch."""
        assert business_service.divergence_signal(BusinessProfile(consistent=None)) is None

    def test_it_stops_re_raising_once_the_auditor_has_answered(self):
        """They have seen both and stated the business themselves. Raising it
        again is the assistant arguing with a decision it was shown."""
        record = BusinessProfile(
            consistent=False,
            divergence="They differ.",
            auditor_activity="Both, and the registration is out of date.",
        )
        assert business_service.divergence_signal(record) is None


# -------------------------------------------------------- against a database
@pytest.fixture
async def case(session):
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
    session.add(TaxpayerActivity(taxpayer_id=taxpayer.id, activity_code="41", position=0))
    record = AuditCase(
        case_number="VAT-2026-09300",
        taxpayer_id=taxpayer.id,
        creation_reason="Business profile test",
        tax_period_from=date(2025, 1, 1),
        tax_period_to=date(2025, 3, 31),
        audit_manager="B. Manager",
        audit_supervisor="C. Supervisor",
        audit_officer="A. Officer",
    )
    session.add(record)
    await session.flush()
    return record


@pytest.mark.asyncio
class TestOnTheCase:
    async def test_the_registered_activity_reaches_the_ai_layer_with_its_label(self, session, case):
        """A bare "41" means nothing to a model, and asking one to recall what
        division 41 covers invites a fact from memory the catalogue holds."""
        from app.ai import context as case_context

        snapshot = await case_context.build(session, case.id)
        assert snapshot is not None
        assert snapshot.case.registered_activities == ("41 - Construction of buildings",)
        assert "41 - Construction of buildings" in snapshot.case.as_dict()["registered_activities"]

    async def test_the_auditor_can_replace_the_reading(self, session, case):
        session.add(BusinessProfile(case_id=case.id, read=True, activity="Installs air conditioning."))
        await session.flush()

        record = await business_service.confirm(session, case.id, activity="Plant hire.", actor="A. Auditor")
        assert record is not None
        assert record.stated == "Plant hire."
        assert record.confirmed_by == "A. Auditor"
        assert record.confirmed_at is not None

    async def test_confirming_without_a_correction_accepts_the_reading(self, session, case):
        session.add(BusinessProfile(case_id=case.id, read=True, activity="Installs air conditioning."))
        await session.flush()

        record = await business_service.confirm(session, case.id, activity="", actor="A. Auditor")
        assert record is not None
        assert record.stated == "Installs air conditioning."
        assert record.confirmed_at is not None

    async def test_a_rebuild_does_not_overwrite_what_the_auditor_said(self, session, case):
        """They were correcting the business, not correcting one reading of it."""
        from app.ai import context as case_context
        from app.llm import InMemoryTraceSink, LLMService, LLMSettings
        from app.llm.adapters.echo import EchoAdapter

        session.add(BusinessProfile(case_id=case.id, read=True, activity="Installs AC."))
        await session.flush()
        await business_service.confirm(session, case.id, activity="Plant hire.", actor="A. Auditor")

        snapshot = await case_context.build(session, case.id)
        llm = LLMService(
            LLMSettings(llm_target="echo", llm_default_model="base-model"),
            adapter=EchoAdapter(),
            trace_sink=InMemoryTraceSink(),
        )
        record = await business_service.build(session, case_id=case.id, context=snapshot, llm=llm)

        assert record.auditor_activity == "Plant hire."
        assert record.stated == "Plant hire."

    async def test_with_no_model_the_profile_records_that_rather_than_guessing(self, session, case):
        from app.ai import context as case_context
        from app.llm import InMemoryTraceSink, LLMService, LLMSettings
        from app.llm.adapters.echo import EchoAdapter

        snapshot = await case_context.build(session, case.id)
        llm = LLMService(
            LLMSettings(llm_target="echo", llm_default_model="base-model"),
            adapter=EchoAdapter(),
            trace_sink=InMemoryTraceSink(),
        )
        record = await business_service.build(session, case_id=case.id, context=snapshot, llm=llm)

        assert record.activity == ""
        assert record.reason
        assert not business_service.usable(record)
        # And the registration is still on the row, because it is the one thing
        # that does not depend on a model being reachable.
        assert record.registered_activities == ["41 - Construction of buildings"]


def test_a_divergence_dataclass_reports_whether_it_ran():
    assert not Divergence(compared=False).diverges
    assert not Divergence(compared=True, consistent=True).diverges
    assert Divergence(compared=True, consistent=False).diverges


def test_a_profile_carries_the_lines_it_was_read_from():
    profile = Profile(
        read=True,
        activity="Installs AC.",
        support=(Support(quote="AC installation", locator="sales-register#row-1"),),
    )
    assert profile.usable
    assert profile.support[0].locator == "sales-register#row-1"
