"""The sweep's third stage, and the twenty minutes it used to cost.

The sweep works in three stages - screen every article, work out how each
testable one would be tested, then read the register lines against each
provision. The first two have run twelve at a time since the concurrency work;
the third awaited one provision, waited out its call, and started the next.

On a 132-article corpus that is thirty-odd provisions in series. At nineteen
seconds a call it is twenty minutes, against a round that has to finish inside
a ten-minute request timeout - and the note on ``CONCURRENCY`` had been
reasoning about those calls as one pool the whole time, which is what made it
invisible: the arithmetic in the comment was right about the work and wrong
about the loop.

Two properties, and both have to hold:

**The reading runs at once.** Provisions of different articles do not depend on
one another - no article's criteria read another's verdicts - so their calls
belong in one pool.

**Nothing else moved.** The passes that touch the session still run one at a
time in the articles' own order, and a sweep still reports its candidates in
that order. Parallelising the work must not reorder the record of it.
"""

from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass, field
from datetime import date
from types import SimpleNamespace

import pytest

from app.ai import sweep
from app.ai.sweep import Holdings, Line, Method, Verdict

CASE = uuid.UUID(int=7)


def chunk(number: int):
    """One article, in the shape the sweep receives from the corpus."""
    return SimpleNamespace(
        citation_id=f"IR-{number}",
        article_number=number,
        article_label=str(number),
        article_title=f"Article {number}",
        document_code="VAT_IR",
        text=f"The text of article {number}.",
        in_annex=False,
    )


@dataclass
class Watch:
    """When each classification call ran, so overlap can be counted."""

    running: int = 0
    most: int = 0
    citations: list[str] = field(default_factory=list)
    #: Which citations were in flight together. The count alone would pass on a
    #: single provision whose own line batches overlap, which was never the bug.
    together: set[frozenset[str]] = field(default_factory=set)
    live: set[str] = field(default_factory=set)


def install(monkeypatch, *, articles, provisions_each=1, lines=3, pause=0.05) -> Watch:
    """Drives the real :func:`sweep.run` with its inputs supplied.

    Everything replaced here is an input or a database read. The stage under
    test - the loop that gathers the provisions, reads them and records what
    came back - is the real one.
    """
    watch = Watch()

    async def _complete(llm, template, *, case_ref, agent, fields, role=None):
        if agent == "sweep-screening":
            return {
                "articles": [
                    {
                        "citation_id": line.split("]")[0].lstrip("["),
                        "verdict": Verdict.TESTABLE.value,
                        "obligation": "an obligation",
                        "reason": "a reason",
                    }
                    for line in fields["articles"].splitlines()
                    if line.startswith("[")
                ]
            }
        if agent == "sweep-examination":
            return {
                "provisions": [
                    {
                        "rule": f"rule {index}",
                        "method": Method.READ_LINES.value,
                        "criteria": f"criteria {index}",
                        "dataset": "PURCHASE_REGISTER",
                        "what_would_settle_it": "an invoice",
                        "disqualifying_facts": [],
                    }
                    for index in range(provisions_each)
                ]
            }

        citation = fields["citation"]
        watch.running += 1
        watch.live.add(citation)
        watch.most = max(watch.most, watch.running)
        if len(watch.live) > 1:
            watch.together.add(frozenset(watch.live))
        watch.citations.append(citation)
        try:
            await asyncio.sleep(pause)
        finally:
            watch.running -= 1
            watch.live.discard(citation)
        return {
            "lines": [{"ref": f"L{n}", "label": "NOT_ENGAGED", "reason": "r"} for n in range(1, lines + 1)]
        }

    async def _holdings(session, case_id):
        # The real shape, not a stand-in for it: the screener is handed
        # `describe()` and the carry-forward turns on `fingerprint()`, so a
        # namespace that happened to satisfy the attributes this test reads
        # would pass while the sweep took a different path.
        return Holdings(
            datasets=("PURCHASE_REGISTER",),
            fields_with_data={"PURCHASE_REGISTER": ("description",)},
            row_counts={"PURCHASE_REGISTER": lines},
            period_start=date(2025, 1, 1),
            period_end=date(2025, 12, 31),
            activities=(),
        )

    async def _resolve(session, *, period_start, period_end, document_codes):
        return SimpleNamespace(version_ids=[uuid.uuid4()], uncertainties=[], as_dict=lambda: {})

    async def _whole(session, version_ids):
        return [chunk(number) for number in articles]

    async def _register(session, case_id, kind):
        rows = [Line(row_id=None, ref=str(n), counterparty="", description=f"d{n}") for n in range(lines)]
        return rows, lines

    async def _quantify(session, candidate, verdicts):
        return candidate

    monkeypatch.setattr(sweep, "_complete", _complete)
    monkeypatch.setattr(sweep, "holdings", _holdings)
    monkeypatch.setattr(sweep.versioning, "resolve", _resolve)
    monkeypatch.setattr(sweep.indexing, "whole_articles", _whole)
    monkeypatch.setattr(sweep, "lines_of", _register)
    monkeypatch.setattr(sweep, "quantify", _quantify)
    return watch


class TestTheReadingRunsAtOnce:
    @pytest.mark.asyncio
    async def test_two_articles_are_read_together_not_in_turn(self, monkeypatch):
        """The defect, stated as the thing that was not true.

        One provision each, so every classification call is one batch - any
        overlap observed is therefore between articles and not within one.
        """
        watch = install(monkeypatch, articles=[10, 20])
        await sweep.run(None, None, case_id=CASE, case_ref="C-1")

        assert sorted(watch.citations) == ["IR-10", "IR-20"]
        assert watch.most == 2, "the two articles were read one after the other"
        assert frozenset({"IR-10", "IR-20"}) in watch.together

    @pytest.mark.asyncio
    async def test_it_holds_across_the_provisions_of_one_article(self, monkeypatch):
        """An article stating four rules is four calls, and they are four
        questions of the same lines rather than a chain."""
        watch = install(monkeypatch, articles=[10], provisions_each=4)
        await sweep.run(None, None, case_id=CASE, case_ref="C-1")

        assert len(watch.citations) == 4
        assert watch.most == 4

    @pytest.mark.asyncio
    async def test_the_whole_stage_is_one_wave_not_one_per_provision(self, monkeypatch):
        """Measured rather than inferred.

        Eight provisions at fifty milliseconds is half a second in series and
        fifty milliseconds in a pool. The bound is generous because a timing
        assertion that fails on a loaded machine teaches nothing - it is well
        inside the gap between the two shapes, which is a factor of eight.
        """
        watch = install(monkeypatch, articles=[10, 20, 30, 40], provisions_each=2, pause=0.05)
        started = asyncio.get_running_loop().time()
        await sweep.run(None, None, case_id=CASE, case_ref="C-1")
        took = asyncio.get_running_loop().time() - started

        assert len(watch.citations) == 8
        assert took < 0.25, f"eight provisions took {took:.2f}s, which is one call at a time"


class TestNothingElseMoved:
    @pytest.mark.asyncio
    async def test_the_candidates_come_back_in_the_articles_own_order(self, monkeypatch):
        """Running the work out of order must not report it out of order.

        Every candidate here is worth nothing, so the final sort by value
        decides none of them and what is left is the order the stage produced.
        A pass that appended as each call returned would order them by whichever
        model answered first, which is not a fact about the file.
        """
        install(monkeypatch, articles=[10, 20, 30], provisions_each=2)
        result = await sweep.run(None, None, case_id=CASE, case_ref="C-1")

        assert [c.citation_id for c in result.candidates] == [
            "IR-10",
            "IR-10",
            "IR-20",
            "IR-20",
            "IR-30",
            "IR-30",
        ]
        assert [c.rule for c in result.candidates[:2]] == ["rule 0", "rule 1"]

    @pytest.mark.asyncio
    async def test_every_article_still_leaves_a_record(self, monkeypatch):
        install(monkeypatch, articles=[10, 20, 30])
        result = await sweep.run(None, None, case_id=CASE, case_ref="C-1")

        assert [c.citation_id for c in result.coverage] == ["IR-10", "IR-20", "IR-30"]
        assert all(c.provisions == 1 for c in result.coverage)
        # What the third pass writes back onto the record it was given, rather
        # than onto a copy the parallel stage made. Not `lines_examined`, which
        # this test's `quantify` does not compute - that would assert the stub.
        assert all(c.method is Method.READ_LINES for c in result.coverage)
        assert all(c.verdict is Verdict.TESTABLE for c in result.coverage)
