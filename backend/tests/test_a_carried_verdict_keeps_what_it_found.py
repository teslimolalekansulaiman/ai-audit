"""Uploading a document used to cost the whole corpus, twice over.

The sweep carries a verdict forward rather than asking again, and what it
carried turned on one digest of the entire file. Any upload changed it, so any
upload invalidated every verdict but the ones imposing no obligation - and
uploading a document and running a round is the normal workflow. On a real case
that was 132 articles screened again, every testable one examined again and its
register read again, to reach the same answer about the 131 the new document had
nothing to do with. Eight minutes, inside a request that had ten.

Two things are wrong with that and this file holds both.

**The cache invalidated more than the evidence could change.** What a new
document does to a verdict runs one way only: an article testable against this
file cannot be made untestable by another document arriving, and an article
nothing held could test is exactly what one flips. `reusable` now reads the
direction, which `test_regulatory_pass` covers on its own. What is covered here
is the consequence - that the sweep really does stop paying for the articles the
document could not have changed.

**And carrying a verdict lost what it found.** A carried TESTABLE verdict skips
the examination and the reading, and those are where its candidates came from,
so the sweep produced nothing from the article while its coverage row said the
article had been examined. Only the latest sweep's candidates are ever read, so
the question left the case with nothing recording that it had. That was already
true for a re-run over an unchanged file; the fix above would have made it the
common path, which is why both had to move together.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field, replace
from datetime import date
from types import SimpleNamespace

import pytest

from app.ai import sweep
from app.ai.sweep import Holdings, Line, Method, Verdict

CASE = uuid.UUID(int=11)

#: Which articles the stubbed screener calls testable. The rest come back
#: untestable, so one run produces both kinds and the two directions can be
#: told apart in the same sweep.
TESTABLE = {10, 20}


def chunk(number: int):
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
class Calls:
    """What the model was actually asked, which is what the cost is."""

    screened: list[str] = field(default_factory=list)
    examined: list[str] = field(default_factory=list)
    classified: list[str] = field(default_factory=list)


def install(monkeypatch, *, articles, held: Holdings, lines: int = 3) -> Calls:
    """Drives the real :func:`sweep.run` with its inputs supplied.

    Only the model and the database reads are replaced. The carry-forward - what
    is re-asked, what is skipped, and what a skipped article contributes - is the
    real thing.
    """
    calls = Calls()

    async def _complete(llm, template, *, case_ref, agent, fields, role=None):
        if agent == "sweep-screening":
            answers = []
            for line in fields["articles"].splitlines():
                if not line.startswith("["):
                    continue
                citation = line.split("]")[0].lstrip("[")
                calls.screened.append(citation)
                number = int(citation.split("-")[1])
                answers.append(
                    {
                        "citation_id": citation,
                        "verdict": (
                            Verdict.TESTABLE.value if number in TESTABLE else Verdict.NOT_TESTABLE.value
                        ),
                        "obligation": "an obligation",
                        "reason": "a reason",
                    }
                )
            return {"articles": answers}
        if agent == "sweep-examination":
            calls.examined.append(fields.get("citation", ""))
            return {
                "provisions": [
                    {
                        "rule": "rule 0",
                        "method": Method.READ_LINES.value,
                        "criteria": "criteria",
                        "dataset": "PURCHASE_REGISTER",
                        "what_would_settle_it": "an invoice",
                        "disqualifying_facts": [],
                    }
                ]
            }
        calls.classified.append(fields["citation"])
        return {"lines": [{"ref": f"L{n}", "label": "ENGAGED", "reason": "r"} for n in range(1, lines + 1)]}

    async def _holdings(session, case_id):
        return held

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
    return calls


def one_document() -> Holdings:
    return Holdings(
        datasets=("PURCHASE_REGISTER",),
        fields_with_data={"PURCHASE_REGISTER": ("description",)},
        row_counts={"PURCHASE_REGISTER": 3},
        period_start=date(2025, 1, 1),
        period_end=date(2025, 12, 31),
        activities=("41200",),
        trades_in="Building construction",
        checksums=("purchases-1",),
    )


def two_documents() -> Holdings:
    """The same file with a bank statement added, and nothing else changed."""
    return Holdings(
        datasets=("PURCHASE_REGISTER", "BANK_STATEMENT"),
        fields_with_data={
            "PURCHASE_REGISTER": ("description",),
            "BANK_STATEMENT": ("description",),
        },
        row_counts={"PURCHASE_REGISTER": 3, "BANK_STATEMENT": 8},
        period_start=date(2025, 1, 1),
        period_end=date(2025, 12, 31),
        activities=("41200",),
        trades_in="Building construction",
        checksums=("purchases-1", "bank-1"),
    )


async def _sweep(monkeypatch, *, articles, held, before=None):
    """One sweep, given what the sweep before it concluded and found."""
    calls = install(monkeypatch, articles=articles, held=held)
    previous, found_before = before or (None, None)
    result = await sweep.run(
        None,
        None,
        case_id=CASE,
        case_ref="C-1",
        previous=previous,
        found_before=found_before,
    )
    return calls, result, _carry(result)


def _carry(result):
    """What a real caller stores and hands to the next sweep."""
    verdicts = {record.citation_id: record for record in result.coverage}
    found: dict[str, list] = {}
    for candidate in result.candidates:
        found.setdefault(candidate.citation_id, []).append(candidate)
    return verdicts, found


ARTICLES = [10, 20, 30, 40]


@pytest.mark.asyncio
class TestADocumentArrives:
    async def test_only_what_the_document_could_change_is_screened_again(self, monkeypatch):
        """The whole point, stated as the calls that are no longer made.

        Two of the four articles were testable against the file already; a bank
        statement cannot make them untestable, so they are not re-asked. The two
        that nothing could test are exactly what a bank statement might settle,
        so they are.
        """
        _, first, carried = await _sweep(monkeypatch, articles=ARTICLES, held=one_document())
        assert len(first.coverage) == 4

        again, _, _ = await _sweep(monkeypatch, articles=ARTICLES, held=two_documents(), before=carried)

        assert sorted(again.screened) == ["IR-30", "IR-40"]

    async def test_the_reading_is_not_paid_for_again(self, monkeypatch):
        """Screening is a handful of calls; examining and reading the register
        against each testable article is the eight minutes. A carried verdict
        skips both, which is where the saving actually is."""
        _, _, carried = await _sweep(monkeypatch, articles=ARTICLES, held=one_document())

        again, _, _ = await _sweep(monkeypatch, articles=ARTICLES, held=two_documents(), before=carried)

        assert again.examined == [], "a carried verdict was examined again"
        assert again.classified == [], "a carried verdict had its register read again"

    async def test_the_carried_verdicts_say_they_were_carried(self, monkeypatch):
        """ "We decided this again today" and "we decided this in round one and
        nothing since could have changed it" are different claims."""
        _, _, carried = await _sweep(monkeypatch, articles=ARTICLES, held=one_document())

        _, second, _ = await _sweep(monkeypatch, articles=ARTICLES, held=two_documents(), before=carried)

        assert {r.citation_id for r in second.coverage if r.carried_forward} == {"IR-10", "IR-20"}


@pytest.mark.asyncio
class TestACarriedVerdictKeepsWhatItFound:
    async def test_the_candidates_survive_the_carry(self, monkeypatch):
        """The bug the fix above would otherwise have made routine.

        Skipping the reading is the saving; producing nothing from the article
        as a result is a question leaving the case. Only the latest sweep's
        candidates are read, so a sweep that carries the verdict and drops the
        candidate is a finding that silently stops being on the file.
        """
        _, first, carried = await _sweep(monkeypatch, articles=ARTICLES, held=one_document())
        assert [c.citation_id for c in first.candidates] == ["IR-10", "IR-20"]

        _, second, _ = await _sweep(monkeypatch, articles=ARTICLES, held=two_documents(), before=carried)

        assert sorted(c.citation_id for c in second.candidates) == ["IR-10", "IR-20"]

    async def test_they_survive_a_round_that_changed_nothing_at_all(self, monkeypatch):
        """The case that was already broken before any of this.

        A second round over an untouched file carried every verdict and produced
        no candidate from any of them, so a case re-analysed with no new evidence
        lost every regulatory question it had.
        """
        _, first, carried = await _sweep(monkeypatch, articles=ARTICLES, held=one_document())

        _, second, _ = await _sweep(monkeypatch, articles=ARTICLES, held=one_document(), before=carried)

        assert len(second.candidates) == len(first.candidates) == 2

    async def test_what_they_carry_is_what_was_found(self, monkeypatch):
        """Not a placeholder standing where a candidate was.

        The figures on a carried candidate were computed by the sweep that
        found it, and an auditor reading it a round later is reading the same
        claim - so the rows behind it travel too.
        """
        _, first, carried = await _sweep(monkeypatch, articles=ARTICLES, held=one_document())
        before = {c.citation_id: c for c in first.candidates}

        _, second, _ = await _sweep(monkeypatch, articles=ARTICLES, held=two_documents(), before=carried)

        for candidate in second.candidates:
            was = before[candidate.citation_id]
            assert candidate.rule == was.rule
            assert candidate.criteria == was.criteria
            assert candidate.lines_examined == was.lines_examined
            assert len(candidate.engaged) == len(was.engaged)
            assert candidate.vat_at_risk == was.vat_at_risk


@pytest.mark.asyncio
class TestWhatStillCostsTheWholeCorpus:
    async def test_a_different_business_re_asks_everything(self, monkeypatch):
        """Who the taxpayer is moves a verdict either way, so it is not carried.

        An article weighed against a construction company is a different
        question from the same article weighed against a bank, and neither
        answer is evidence about the other.
        """
        _, _, carried = await _sweep(monkeypatch, articles=ARTICLES, held=one_document())

        moved = replace(one_document(), trades_in="Deposit taking and lending")
        again, _, _ = await _sweep(monkeypatch, articles=ARTICLES, held=moved, before=carried)

        assert sorted(again.screened) == ["IR-10", "IR-20", "IR-30", "IR-40"]

    async def test_a_replaced_register_re_asks_everything(self, monkeypatch):
        """A file swapped for a different one of the same shape is not growth.

        It is both directions at once, which is why nothing survives it. What a
        testable article was tested against may be exactly what was taken away;
        and what the replacement brought is new evidence an untestable article
        has never been weighed against. Same row count, same columns, different
        file - the case the checksum is carried separately to catch.
        """
        _, _, carried = await _sweep(monkeypatch, articles=ARTICLES, held=one_document())

        swapped = replace(one_document(), checksums=("purchases-2",))
        again, _, _ = await _sweep(monkeypatch, articles=ARTICLES, held=swapped, before=carried)

        assert sorted(again.screened) == ["IR-10", "IR-20", "IR-30", "IR-40"]

    async def test_a_document_going_re_asks_only_what_it_could_have_tested(self, monkeypatch):
        """And the asymmetry, which is what makes this a subset test.

        Removing a document cannot make an untestable article testable, so those
        verdicts stand. The testable ones may have been testable against exactly
        what is gone, so they are asked again.
        """
        _, _, carried = await _sweep(monkeypatch, articles=ARTICLES, held=two_documents())

        again, _, _ = await _sweep(monkeypatch, articles=ARTICLES, held=one_document(), before=carried)

        assert sorted(again.screened) == ["IR-10", "IR-20"]
