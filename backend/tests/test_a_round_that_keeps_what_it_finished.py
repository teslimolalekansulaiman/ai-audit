"""The round used to be one transaction, and a request timeout emptied it.

An investigation round is a request that runs for minutes. It screens the
regulatory corpus against the file, reads the bank deposits and the purchase
descriptions, sweeps the registers, and then reasons about every signal it
raised - each of those is model calls, and on a real case the regulatory pass
alone took eight minutes.

The whole of it committed once, at the very end. So when the platform killed
the request at its ten-minute ceiling, the session rolled back and the case was
left exactly as it had been: no round, no narratives, no readings, and - this
is the part that made it unrecoverable - no sweep coverage either. The sweep's
own record is what lets a second attempt carry its verdicts forward instead of
re-screening the corpus, so discarding it meant the retry cost the same eight
minutes and died at the same wall. Not a slow round. A round that could not
finish however many times it was run.

Two properties fix it, and this file holds both to their reasons.

**Work that is finished is kept.** Every phase commits as it completes, so a
failure after it costs the phases that had not run yet and none of the ones
that had.

**Passes that do not depend on one another do not wait for one another.** The
corpus sweep, the deposits and the purchase descriptions read different things
and write different tables. They ran in series for no reason beyond the order
they were written in, which on a real case was ten minutes of mostly waiting on
a model to answer. Each now runs on a session of its own - one AsyncSession
serves one operation at a time, so sharing the round's would be wrong rather
than merely slow.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field

import pytest
from sqlalchemy import func, select

from app.investigation import hypothesis_service
from app.investigation.models import BusinessProfile, InvestigationRound

pytestmark = pytest.mark.asyncio

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

#: What each stubbed pass waits. Long enough that three in series would be
#: plainly slower than three at once, short enough not to pad the suite.
PAUSE = 0.3


async def _upload(client, case_id: str, kind: str, name: str, data) -> None:
    response = await client.post(
        f"/api/cases/{case_id}/investigation/documents",
        data={"document_kind": kind},
        files=[("files", (name, data, XLSX))],
    )
    assert response.status_code == 201, response.text


@pytest.fixture
async def with_pack(client, case_id, pack) -> str:
    """The pack attached, and no round yet - the round is what is under test."""
    await _upload(client, case_id, "VAT_RETURN", "return.xlsx", pack.vat_return)
    await _upload(client, case_id, "SALES_REGISTER", "sales.xlsx", pack.sales_register)
    await _upload(client, case_id, "PURCHASE_REGISTER", "purchases.xlsx", pack.purchase_register)
    return case_id


@dataclass
class Watch:
    """What the three passes did, and when."""

    #: How many were in flight at the high-water mark. Three means all three
    #: overlapped; one means they ran in series.
    most: int = 0
    running: int = 0
    #: One entry per pass, so a pass that was dropped is visible as an absence
    #: rather than as a smaller number.
    ran: list[str] = field(default_factory=list)
    #: `id()` of the session each pass was handed. Three distinct values is the
    #: property; two passes sharing one would interleave on one connection.
    sessions: list[int] = field(default_factory=list)
    #: Whether each pass could see the business profile. The regulatory pass
    #: reads it back out of the database rather than re-deriving it, so a
    #: profile still sitting uncommitted in the round's transaction is one the
    #: pass is not shown.
    saw_the_profile: list[bool] = field(default_factory=list)
    #: When the first pass began and the last one ended, monotonic. The phase's
    #: own span, not the round's: the round does several seconds of other work
    #: either side of this, and a bound on the whole would be measuring that.
    first: float = 0.0
    last: float = 0.0

    @property
    def span(self) -> float:
        """How long the three of them took together."""
        return self.last - self.first


def _watching(monkeypatch) -> Watch:
    """Replaces the three passes with stubs that record how they were run.

    Only the passes are replaced. The phase under test - the gather, the
    session each is given, and the commit each ends with - is the real one.
    """
    watch = Watch()

    def stub(name: str):
        async def pass_(session, case_id, llm) -> None:
            watch.running += 1
            watch.most = max(watch.most, watch.running)
            watch.first = watch.first or time.monotonic()
            watch.ran.append(name)
            watch.sessions.append(id(session))
            watch.saw_the_profile.append(
                await session.scalar(
                    select(func.count())
                    .select_from(BusinessProfile)
                    .where(BusinessProfile.case_id == case_id)
                )
                > 0
            )
            await asyncio.sleep(PAUSE)
            watch.running -= 1
            watch.last = time.monotonic()

        return pass_

    monkeypatch.setattr(
        hypothesis_service,
        "_APART",
        tuple((stub(label), label) for _, label in hypothesis_service._APART),
    )
    return watch


async def _round(client, case_id: str):
    return await client.post(f"/api/cases/{case_id}/investigation/rounds", json={"trigger": "INITIAL"})


class TestThePassesThatDoNotDependOnEachOther:
    async def test_they_run_at_the_same_time(self, client, with_pack, monkeypatch):
        watch = _watching(monkeypatch)

        response = await _round(client, with_pack)

        assert response.status_code == 201, response.text
        assert watch.most == 3, f"only {watch.most} of the three passes were ever in flight together"
        # Two ways of saying it, and both are worth keeping: the high-water
        # mark above proves they overlapped, and the span proves the overlap
        # was the whole of each rather than a moment at the edges. In series
        # this is 3 x PAUSE; at once it is one, and the bound sits between.
        assert watch.span < 2 * PAUSE, f"the three passes spanned {watch.span:.2f}s"

    async def test_every_pass_still_runs(self, client, with_pack, monkeypatch):
        """Overlapping them must not drop one.

        The count alone would pass on three calls to the same pass, which is
        why the names are recorded rather than a tally.
        """
        watch = _watching(monkeypatch)

        await _round(client, with_pack)

        assert sorted(watch.ran) == sorted(label for _, label in hypothesis_service._APART)

    async def test_each_gets_a_session_of_its_own(self, client, with_pack, monkeypatch):
        """An AsyncSession serves one operation at a time.

        Two passes sharing one would interleave their statements on a single
        connection - which fails under load and never in a test that runs them
        one after another, so it is asserted here instead.
        """
        watch = _watching(monkeypatch)

        await _round(client, with_pack)

        assert len(set(watch.sessions)) == 3

    async def test_they_are_shown_the_profile_the_round_just_built(self, client, with_pack, monkeypatch):
        """The hazard the commit before them exists to close.

        `app.ai.sweep._trades_in` reads the business profile out of the
        database rather than taking it as an argument. Running on a session of
        its own, the sweep cannot see a profile still inside the round's open
        transaction - and would screen every article against a taxpayer it had
        been told nothing about, silently and with no error anywhere.
        """
        watch = _watching(monkeypatch)

        await _round(client, with_pack)

        assert watch.saw_the_profile == [True, True, True]


class TestWhatSurvivesAFailureAfterwards:
    async def test_the_round_is_still_there(self, client, with_pack, session, monkeypatch):
        """A failure in the reading half does not take the measured half.

        This is the timeout, reproduced as the thing it amounted to: the round
        got as far as the questions and then the request ended. What the rules
        and the reconciliations established costs seconds, needs no model, and
        is the half an auditor can act on - it had no business depending on the
        half that takes minutes.
        """

        async def boom(*args, **kwargs):
            raise RuntimeError("the request was killed here")

        monkeypatch.setattr(hypothesis_service.coordinator, "run", boom)

        with pytest.raises(RuntimeError):
            await _round(client, with_pack)

        rounds = await session.scalar(select(func.count()).select_from(InvestigationRound))
        assert rounds == 1, "the deterministic round was rolled back with the reading"

    async def test_the_profile_is_still_there(self, client, with_pack, session, monkeypatch):
        """And so is every model call made before the failure.

        The profile is one model call; the passes above it are the eight
        minutes. Asserting the cheap one asserts the boundary they all share.
        """

        async def boom(*args, **kwargs):
            raise RuntimeError("the request was killed here")

        monkeypatch.setattr(hypothesis_service.coordinator, "run", boom)

        with pytest.raises(RuntimeError):
            await _round(client, with_pack)

        profiles = await session.scalar(select(func.count()).select_from(BusinessProfile))
        assert profiles == 1

    async def test_it_records_where_the_time_went(self, client, with_pack, session, monkeypatch):
        """The one thing a failed round is asked for, and the one it dropped.

        The round times every phase and stored the result on itself - in the
        `finally`, on an object whose transaction the failing request then
        rolled back. So the rounds that completed could say where their minutes
        went and the ones that died could not, which is backwards: "it stopped
        after ten minutes" and "it spent eight of them screening the corpus"
        are different facts, and only the second says what to do about it.
        """

        async def boom(*args, **kwargs):
            raise RuntimeError("the request was killed here")

        monkeypatch.setattr(hypothesis_service.coordinator, "run", boom)

        with pytest.raises(RuntimeError):
            await _round(client, with_pack)

        round_ = await session.scalar(select(InvestigationRound))
        assert round_ is not None
        assert round_.phase_seconds, "a failed round recorded nothing about its own cost"
        # And the phases it actually reached, named. A dict of one key would
        # pass the line above while saying nothing about where the time went.
        assert "rules" in round_.phase_seconds
