"""The join between a model's answer and the row it is about.

A classification is only worth the row it lands on. The lines go out with a
reference and the verdicts come back carrying one, and if the two do not meet
the answer is discarded - which the platform then reports as a description
nobody could read. That is a statement about the register, and it was in fact a
statement about the exchange.

The reference used to be the caller's own, and for a register read once per
distinct wording the caller's reference *is the wording*. So a line arrived as::

    شراء هدايا للعملاء |  | شراء هدايا للعملاء

the same sentence twice with an empty column between, and the model was asked to
copy one of them back exactly. Sixty-five descriptions went out that way and
sixty-five came back unusable, reported as a register that said too little to
test. It said plenty.

These tests are about the class of failure, not about that file: every one of
them is a way a model can name a line other than the way we would prefer, and
none of them should cost the reading.
"""

import asyncio

import pytest

from app.ai import sweep
from app.ai.criteria import Criteria, Label, Line

ASKING = Criteria(label="ART-50", obligation="obligation", criteria="criteria")


def lines(descriptions: list[str]) -> list[Line]:
    """Lines keyed the way a reading is keyed - by the wording itself."""
    return [
        Line(row_id=None, ref=text.casefold(), counterparty="", description=text) for text in descriptions
    ]


def answered(verdicts) -> int:
    return sum(1 for verdict in verdicts if verdict.answered)


def run(given: list[Line], model) -> list:
    """`apply_criteria` with a stand-in in the model's place."""
    sent: list[str] = []

    async def _complete(llm, template, *, case_ref, agent, fields, role):
        sent.append(fields["lines"])
        return model(fields["lines"])

    original = sweep._complete
    sweep._complete = _complete
    try:
        return asyncio.run(sweep.apply_criteria(None, "CASE-1", ASKING, given, ()))
    finally:
        sweep._complete = original


def tags(block: str) -> list[str]:
    return [row.split(" | ")[0] for row in block.splitlines()]


def descriptions(block: str) -> list[str]:
    return [row.split(" | ")[2] for row in block.splitlines()]


ARABIC = [f"شراء هدايا  للعملاء رقم {n}" for n in range(1, 66)]
MIXED = ["Office Stationery - Q1", "حفل عشاء  للموظفين", "ENTERTAINING clients"]


class TestTheReferenceIsATag:
    def test_a_line_is_not_sent_under_its_own_narrative(self):
        """The reference on the wire is short, and is not the description.

        The whole failure this file exists for: a reference that is the wording
        makes the model retype a sentence for its answer to count, and makes the
        first and third columns of a line the same string.
        """
        block: list[str] = []

        def model(sent):
            block.append(sent)
            return {"lines": []}

        run(lines(MIXED), model)
        for tag, description in zip(tags(block[0]), descriptions(block[0]), strict=True):
            assert tag != description, "the reference must not be the description"
            assert len(tag) <= 6, f"a reference a model has to copy should be short, got {tag!r}"

    def test_the_tag_is_what_the_prompt_asks_for(self):
        """The instruction names the column, because two of them held the key."""
        from app.ai import prompts

        assert "first column" in prompts.LINE_CLASSIFICATION.system_prompt


class TestAnAnswerThatNamesItsLineIsKept:
    def test_the_tag_copied_back(self):
        verdicts = run(
            lines(ARABIC),
            lambda sent: {"lines": [{"ref": t, "label": "ENGAGES", "reason": "gifts"} for t in tags(sent)]},
        )
        assert answered(verdicts) == 65

    def test_the_description_copied_back_instead_of_the_tag(self):
        """A model that ignored the tag still said which line it meant.

        This is the sixty-five-of-sixty-five case. Every verdict was right and
        every one was thrown away, because the string it named was the third
        column and the key was the first.
        """
        verdicts = run(
            lines(ARABIC),
            lambda sent: {
                "lines": [{"ref": d, "label": "ENGAGES", "reason": "gifts"} for d in descriptions(sent)]
            },
        )
        assert answered(verdicts) == 65

    @pytest.mark.parametrize("dress", ["[{0}]", "{0}.", " {0} ", "{0})"])
    def test_a_tag_wearing_punctuation(self, dress):
        verdicts = run(
            lines(MIXED),
            lambda sent: {
                "lines": [{"ref": dress.format(t), "label": "ENGAGES", "reason": "r"} for t in tags(sent)]
            },
        )
        assert answered(verdicts) == len(MIXED)

    def test_a_tag_in_the_wrong_case(self):
        verdicts = run(
            lines(MIXED),
            lambda sent: {
                "lines": [{"ref": t.lower(), "label": "engages", "reason": "r"} for t in tags(sent)]
            },
        )
        assert answered(verdicts) == len(MIXED)

    def test_a_bare_array_instead_of_the_envelope(self):
        """The envelope came back wrong; the answers in it are still answers."""
        verdicts = run(
            lines(MIXED),
            lambda sent: [{"ref": t, "label": "ENGAGES", "reason": "r"} for t in tags(sent)],
        )
        assert answered(verdicts) == len(MIXED)

    def test_one_object_for_one_line(self):
        verdicts = run(
            lines(["only one line"]),
            lambda sent: {"ref": tags(sent)[0], "label": "NOT_ENGAGED", "reason": "r"},
        )
        assert answered(verdicts) == 1


class TestTheVerdictIsFiledUnderTheCallersReference:
    def test_the_tag_never_leaves_the_exchange(self):
        """A caller looks its verdicts up by the reference it sent, not by L3."""
        given = lines(MIXED)
        verdicts = run(
            given,
            lambda sent: {"lines": [{"ref": t, "label": "ENGAGES", "reason": "r"} for t in tags(sent)]},
        )
        assert {v.ref for v in verdicts} == {line.ref for line in given}

    def test_two_rows_with_the_same_wording_are_not_told_apart_by_it(self):
        """The description is a way back to a line only where it is unique.

        Two rows describing the same purchase cannot be distinguished by their
        description, and guessing would attach a verdict to a row nobody read.
        """
        given = [
            Line(row_id=None, ref="row-1", counterparty="", description="same thing"),
            Line(row_id=None, ref="row-2", counterparty="", description="same thing"),
        ]
        verdicts = run(
            given,
            lambda sent: {"lines": [{"ref": "same thing", "label": "ENGAGES", "reason": "r"}]},
        )
        assert answered(verdicts) == 0, "an ambiguous wording must not be resolved by guessing"


class TestAnAnswerThatNamesNothingIsNotAPass:
    def test_an_invented_reference_loses_its_line_and_says_so(self):
        verdicts = run(
            lines(MIXED),
            lambda sent: {"lines": [{"ref": "Z9", "label": "ENGAGES", "reason": "r"}]},
        )
        assert answered(verdicts) == 0
        assert all(v.label is Label.UNCLEAR for v in verdicts)
        reason = verdicts[0].reason
        assert "none of them named a line that was sent" in reason
        assert "not a property of the register" in reason

    def test_no_verdicts_at_all_reads_differently(self):
        verdicts = run(lines(MIXED), lambda sent: {"lines": []})
        assert answered(verdicts) == 0
        assert "no per-line verdicts at all" in verdicts[0].reason

    def test_the_two_are_never_the_same_sentence(self):
        """Rule 2: the reason has to send whoever reads it to the right place."""
        nothing = run(lines(MIXED), lambda sent: {"lines": []})[0].reason
        unmatched = run(
            lines(MIXED), lambda sent: {"lines": [{"ref": "Z9", "label": "ENGAGES", "reason": "r"}]}
        )[0].reason
        assert nothing != unmatched


class TestOneBadBatchCostsThatBatch:
    """A batch that came back unreadable used to cost the pass and both retries.

    The calls run under one `gather`, so the first unreadable answer discarded
    its siblings' results and raised straight past the retry loop. With
    sixty-five descriptions in two batches, one bad batch left all sixty-five
    unread - and because the retries never ran, shrinking the batch could not
    help. That is why the failure looked insensitive to batch size.
    """

    def test_the_other_batches_survive(self):
        from app.ai.investigator import StandInError

        calls = {"n": 0}

        def model(sent):
            calls["n"] += 1
            if calls["n"] == 1:
                raise StandInError("not an object", stand_in=False)
            return {"lines": [{"ref": t, "label": "ENGAGES", "reason": "r"} for t in tags(sent)]}

        given = lines([f"line number {n}" for n in range(1, 81)])
        verdicts = run(given, model)
        assert answered(verdicts) > 0, "one unreadable batch must not discard the others"

    def test_the_retries_still_run_after_a_bad_batch(self):
        """The lines a bad batch lost are asked again, which is the point."""
        from app.ai.investigator import StandInError

        calls = {"n": 0}

        def model(sent):
            calls["n"] += 1
            if calls["n"] == 1:
                raise StandInError("not an object", stand_in=False)
            return {"lines": [{"ref": t, "label": "ENGAGES", "reason": "r"} for t in tags(sent)]}

        given = lines([f"line number {n}" for n in range(1, 41)])
        verdicts = run(given, model)
        assert calls["n"] > 1, "a failed first pass must still be retried"
        assert answered(verdicts) == 40

    def test_no_model_at_all_is_still_raised(self):
        """A stand-in is not a batch that failed, and must not be absorbed.

        Reporting "nothing was connected" as "the register could not be read"
        is the false pass rule 2 exists to prevent, one layer down.
        """
        from app.ai.investigator import StandInError

        def model(sent):
            raise StandInError("the offline stand-in answered", stand_in=True)

        with pytest.raises(StandInError) as caught:
            run(lines(MIXED), model)
        assert caught.value.stand_in is True

    def test_every_batch_unreadable_is_raised_not_summarised(self):
        """A model that cannot answer this question at all is the caller's to report."""
        from app.ai.investigator import StandInError

        def model(sent):
            raise StandInError("not an object", stand_in=False)

        with pytest.raises(StandInError):
            run(lines(MIXED), model)
