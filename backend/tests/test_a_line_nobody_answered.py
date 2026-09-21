"""Thirty of sixty-seven descriptions came back as "the file does not say".

The file said plenty. A purchase register of sixty-seven distinct Arabic
descriptions went to the classifier in two batches of forty, and thirty of them
returned no entry at all - the answer overran the response and the tail of each
batch was lost. Every one of those was written out as UNCLEAR with "No
classification was returned for this line", which reads on screen as a register
too vague to assess.

Two different facts had been collapsed into one. "The description does not say
enough to decide" is about the file: the auditor resolves it by asking the
taxpayer. "Nothing ever answered for this line" is about the run: it resolves by
asking again. Reported as the first, the second is a dead end - there is nothing
for an auditor to do about a file they cannot change.

So a line that comes back with nothing is asked again at a quarter of the batch
size, which addresses the cause rather than repeating it, and what survives two
further passes is reported as unanswered rather than as undecidable.
"""

import pytest

from app.ai import sweep
from app.ai.criteria import Criteria, Label, Line

ASKING = Criteria(label="RULE-X", obligation="o", criteria="c")

#: In the language of the register that found this. A retry proved on English
#: rows would prove the opposite of what broke.
ARABIC = [
    "اقفال عهدة موظف لشراء لوازم فعالية الحج و حفلة رياض الأطفال",
    "قيمة عربة الايسكريم و بانكيك في احتفال العيد",
    "سداد فاتورة جوال المدرسة الخاص بموظف لشهر مارس 2025",
    "قيمة تامين سيارة من 14-5-2025 حتى 13-5-2026",
    "سداد الدفعة الثالثة 25% من عقد للتأمين الطبي",
]


def lines(count: int) -> list[Line]:
    return [
        Line(row_id=None, ref=f"L{index}", counterparty="", description=ARABIC[index % len(ARABIC)])
        for index in range(count)
    ]


class Answering:
    """A model that answers only the first `head` lines of any batch.

    Which is the shape of the defect: a response that fits returns everything,
    and one that does not returns a prefix. The cutoff is per call, so a
    smaller batch gets a larger share of itself answered.
    """

    def __init__(self, head: int):
        self.head = head
        self.calls: list[int] = []

    async def __call__(self, llm, template, **kwargs):
        sent = kwargs["fields"]["lines"].splitlines()
        self.calls.append(len(sent))
        return {
            "lines": [
                {"ref": row.split(" | ")[0], "label": "ENGAGES", "reason": "r"} for row in sent[: self.head]
            ]
        }


async def classify(monkeypatch, model, count: int, asking: Criteria = ASKING):
    monkeypatch.setattr(sweep, "_complete", model)
    return await sweep.apply_criteria(llm=object(), case_ref="case", asking=asking, lines=lines(count))


@pytest.mark.asyncio
class TestALineThatCameBackWithNothingIsAskedAgain:
    async def test_the_misses_are_re_asked(self, monkeypatch):
        """Two batches of forty, a response that fits only ten of each. The
        first pass leaves sixty unanswered, and they are asked again."""
        model = Answering(head=10)
        await classify(monkeypatch, model, 67)
        assert len(model.calls) > 2, "only the first pass ran"

    async def test_the_retry_is_smaller_than_what_failed(self, monkeypatch):
        """A retry at the same size reproduces the same overrun and costs
        another round trip. The cause is a response that did not fit."""
        model = Answering(head=10)
        await classify(monkeypatch, model, 67)
        assert max(model.calls[2:]) < sweep.LINE_BATCH

    async def test_a_line_answered_on_the_retry_carries_its_answer(self, monkeypatch):
        """The whole point. Sixty-seven readings instead of thirty-seven."""
        model = Answering(head=10)
        got = await classify(monkeypatch, model, 67)
        assert len(got) == 67
        assert all(verdict.label is Label.ENGAGES for verdict in got)
        assert all(verdict.answered for verdict in got)

    async def test_nothing_is_re_asked_when_the_first_pass_answered(self, monkeypatch):
        """Two batches for sixty-seven lines, and no more. A retry that ran
        anyway would double the cost of every clean run."""
        model = Answering(head=sweep.LINE_BATCH)
        got = await classify(monkeypatch, model, 67)
        assert len(model.calls) == 2
        assert len(got) == 67

    async def test_a_line_already_answered_is_never_asked_twice(self, monkeypatch):
        """A second answer for a line already settled would be a chance to
        answer it differently, which is the thing one-reading-per-wording
        exists to prevent."""
        model = Answering(head=10)
        await classify(monkeypatch, model, 67)
        # Pass two carries what pass one missed, not the whole population.
        assert sum(model.calls[2:]) <= 67 - 20


@pytest.mark.asyncio
class TestWhatNoPassEverAnsweredSaysSo:
    async def test_it_is_still_unassessed(self, monkeypatch):
        """UNCLEAR is right. An unassessed line is unassessed, and there is no
        fifth label - the vocabulary is about engagement with criteria, not a
        taxonomy of how a reading failed."""
        got = await classify(monkeypatch, Answering(head=0), 5)
        assert [verdict.label for verdict in got] == [Label.UNCLEAR] * 5

    async def test_but_it_is_marked_as_unanswered(self, monkeypatch):
        """The fact that was missing. One of these an auditor resolves by
        asking the taxpayer; the other by asking again."""
        got = await classify(monkeypatch, Answering(head=0), 5)
        assert all(verdict.answered is False for verdict in got)

    async def test_a_line_the_model_could_not_decide_is_not_marked_unanswered(self, monkeypatch):
        """The distinction only works in both directions. An honest UNCLEAR is
        an answer, and re-asking it would be asking a settled question again."""

        async def undecided(llm, template, **kwargs):
            sent = kwargs["fields"]["lines"].splitlines()
            return {
                "lines": [
                    {"ref": row.split(" | ")[0], "label": "UNCLEAR", "reason": "shorthand"} for row in sent
                ]
            }

        got = await classify(monkeypatch, undecided, 5)
        assert all(verdict.label is Label.UNCLEAR for verdict in got)
        assert all(verdict.answered for verdict in got)

    async def test_a_model_that_answers_nothing_is_not_asked_forever(self, monkeypatch):
        """Bounded, because a model answering nothing three times is a
        different fault and not one more calls fix."""
        model = Answering(head=0)
        await classify(monkeypatch, model, 200)
        assert len(model.calls) < 400

    async def test_the_reason_says_it_was_asked_again(self, monkeypatch):
        """So the sentence an auditor reads is not the one that made a full
        register look thin."""
        got = await classify(monkeypatch, Answering(head=0), 3)
        assert "asking again" in got[0].reason


@pytest.mark.asyncio
class TestTheRestOfTheContractHolds:
    async def test_verdicts_come_back_in_the_order_the_lines_went_out(self, monkeypatch):
        """Not the order the answers arrived in. Batches run at the same time,
        so answer order is whatever the network did."""
        got = await classify(monkeypatch, Answering(head=10), 67)
        assert [verdict.ref for verdict in got] == [f"L{index}" for index in range(67)]

    async def test_a_reference_nobody_sent_is_dropped(self, monkeypatch):
        """A model that invents a reference loses that line rather than having
        its answer applied to a neighbour."""

        async def invents(llm, template, **kwargs):
            return {"lines": [{"ref": "NOT-A-LINE", "label": "ENGAGES", "reason": "r"}]}

        got = await classify(monkeypatch, invents, 3)
        assert {verdict.ref for verdict in got} == {"L0", "L1", "L2"}
        assert all(verdict.answered is False for verdict in got)

    async def test_an_unreadable_label_leaves_the_line_unanswered(self, monkeypatch):
        """Rather than guessed at. A label outside the four is not a label."""

        async def nonsense(llm, template, **kwargs):
            sent = kwargs["fields"]["lines"].splitlines()
            return {
                "lines": [{"ref": row.split(" | ")[0], "label": "PROBABLY", "reason": "r"} for row in sent]
            }

        got = await classify(monkeypatch, nonsense, 3)
        assert all(verdict.label is Label.UNCLEAR for verdict in got)
        assert all(verdict.answered is False for verdict in got)

    async def test_no_lines_costs_no_calls(self, monkeypatch):
        model = Answering(head=10)
        monkeypatch.setattr(sweep, "_complete", model)
        got = await sweep.apply_criteria(llm=object(), case_ref="case", asking=ASKING, lines=[])
        assert got == []
        assert model.calls == []


# --------------------------------------------- and it is not stored as read
@pytest.mark.asyncio
class TestAnUnansweredReadingIsNotStored:
    """The half that outlives the run.

    A stored reading is what ``unread`` skips and what ``record`` refuses to
    overwrite. So an UNCLEAR written because nothing came back would claim the
    wording had been read, and no later round - with a working model, a raised
    budget, a different configuration - would ever ask again. Thirty
    descriptions would sit as "could not be classified" forever, on a register
    that says plenty.

    Left unstored it is still outstanding, which is what it is.
    """

    async def _run(self, session, monkeypatch, head: int):
        from app.investigation import deductibility_service

        monkeypatch.setattr(sweep, "_complete", Answering(head=head))
        case = await _purchases(session, ARABIC)
        return case, await deductibility_service.run(session, object(), case.id)

    async def test_what_nothing_answered_is_not_written(self, session, monkeypatch):

        _, outcome = await self._run(session, monkeypatch, head=0)
        assert outcome["read"] == 0
        assert outcome["unanswered"] == len(ARABIC)

    async def test_and_is_still_outstanding_afterwards(self, session, monkeypatch):
        """The assertion that matters. A later round asks again."""
        from app.investigation import deductibility_service

        case, _ = await self._run(session, monkeypatch, head=0)
        assert await deductibility_service.pending(session, case.id) == len(ARABIC)

    async def test_a_later_run_does_ask_again(self, session, monkeypatch):
        from app.investigation import deductibility_service, receipts
        from app.investigation.questions import DEDUCTIBILITY_QUESTION_KEY

        case, first = await self._run(session, monkeypatch, head=0)
        assert first["read"] == 0

        monkeypatch.setattr(sweep, "_complete", Answering(head=sweep.LINE_BATCH))
        again = await deductibility_service.run(session, object(), case.id)
        assert again["read"] == len(ARABIC), "the second run found nothing left to ask"

        # Stored now, and waiting on the auditor rather than on a model. Still
        # pending, because pending counts what nobody has agreed - which these
        # have not been - and that is a different queue from this one.
        held = await receipts.held_for(session, case.taxpayer_id, DEDUCTIBILITY_QUESTION_KEY)
        assert len(held.readings) == len(ARABIC)
        assert len(held.awaiting) == len(ARABIC)

    async def test_the_shortfall_is_said_out_loud(self, session, monkeypatch):
        """Not left as the difference between two numbers on a screen."""
        _, outcome = await self._run(session, monkeypatch, head=0)
        assert "no answer" in outcome["reason"]
        assert "still outstanding" in outcome["reason"]

    async def test_a_clean_run_says_nothing_about_it(self, session, monkeypatch):
        _, outcome = await self._run(session, monkeypatch, head=sweep.LINE_BATCH)
        assert outcome["unanswered"] == 0
        assert "no answer" not in outcome["reason"]

    async def test_an_honest_unclear_is_stored(self, session, monkeypatch):
        """The distinction has to hold in both directions. A model that read
        the line and could not decide has answered, and that answer is the
        auditor's to see and to change."""
        from app.investigation import deductibility_service

        async def undecided(llm, template, **kwargs):
            sent = kwargs["fields"]["lines"].splitlines()
            return {
                "lines": [
                    {"ref": row.split(" | ")[0], "label": "UNCLEAR", "reason": "shorthand"} for row in sent
                ]
            }

        monkeypatch.setattr(sweep, "_complete", undecided)
        case = await _purchases(session, ARABIC)
        outcome = await deductibility_service.run(session, object(), case.id)
        assert outcome["read"] == len(ARABIC)
        assert outcome["unanswered"] == 0


async def _purchases(session, descriptions):
    """A case with a purchase register carrying these descriptions."""
    import uuid
    from datetime import date
    from decimal import Decimal

    from app.domain.documents import DocumentKind
    from app.investigation.enums import DatasetKind, ParseStatus
    from app.investigation.models import Dataset, RegisterRow
    from app.models import AuditCase, CaseDocument, Taxpayer

    taxpayer = Taxpayer(
        name="Any Taxpayer",
        tin="3004445556",
        vat_number="300444555600003",
        contact_phone="+966500000003",
        contact_address="Riyadh",
        email="finance@example.test",
    )
    session.add(taxpayer)
    await session.flush()
    case = AuditCase(
        case_number="VAT-2026-09900",
        taxpayer_id=taxpayer.id,
        creation_reason="Unanswered line test",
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
        document_kind=DocumentKind.PURCHASE_REGISTER,
        filename="purchases.xlsx",
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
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
        is_current=True,
    )
    session.add(dataset)
    await session.flush()
    session.add_all(
        [
            RegisterRow(
                dataset_id=dataset.id,
                row_number=index + 1,
                description=text,
                amount_excl_vat=Decimal("1000.00"),
                vat_charged=Decimal("150.00"),
            )
            for index, text in enumerate(descriptions)
        ]
    )
    await session.flush()
    return case
