"""A reply read on Tuesday, against a case that moved on Wednesday.

A taxpayer asked for five documents sent two of them and wrote "we will share
the remaining in 5 days". The reading put that sentence against all five,
including the two whose files were already on the case, and every line arrived
with its box already ticked - so the screen said the taxpayer would be sending
five documents they had already sent two of, and the auditor's job was to
notice and untick rather than to read.

Two halves, and they are deliberately different kinds of thing.

Which asks a sentence covers is meaning, and meaning is the reader's: the model
is told where each ask stands and asked to scope the sentence against that. No
list of words like "remaining" or "the rest" appears anywhere in this codebase,
because such a list is a list in one language.

Whether a file is on the case is a fact the case holds, and that is Python's. A
promise to send something already received is marked here, from the ask's own
state, and the line opens unticked saying so. The reading is not called wrong -
the words were written before the file arrived - and it is not deleted either,
because the auditor is the one who knows whether a further document was meant.
"""

import pytest

from app.ai.reply import Stance
from app.investigation.completeness import AskState
from app.investigation.reply_review import _item_out, _overtaken

ASKS = {"sales": "Sales register", "tb": "Trial balance", "exports": "Exports"}


def item(ask, stance, quote="we will share the remaining stuff in 5 days"):
    return {"ask": ask, "stance": stance.value, "quote": quote}


class TestAPromiseToSendWhatIsAlreadyHere:
    def test_sending_against_a_received_ask_is_overtaken(self):
        assert _overtaken(Stance.SENDING, AskState.RECEIVED)

    def test_sending_against_a_missing_ask_is_not(self):
        assert _overtaken(Stance.SENDING, AskState.MISSING) == ""

    def test_a_file_that_came_back_short_is_still_outstanding(self):
        """The distinction that earns its place.

        A schedule that arrived a column short is exactly what "we will send
        the rest" can be about. Marking it settled would discard the sentence
        that explains the shortfall, which is the one worth keeping.
        """
        assert _overtaken(Stance.SENDING, AskState.INCOMPLETE) == ""

    @pytest.mark.parametrize("stance", [Stance.ANSWERED, Stance.WITHHELD, Stance.ADDRESSED])
    def test_no_other_stance_is_touched(self, stance):
        """Only a promise can be overtaken by an arrival.

        A taxpayer confirming something about a register they already sent is
        not stale - it is the case for reading a reply against every ask rather
        than only the outstanding ones.
        """
        assert _overtaken(stance, AskState.RECEIVED) == ""

    def test_an_ask_this_case_does_not_have_is_not_judged(self):
        assert _overtaken(Stance.SENDING, None) == ""


class TestTheRowSaysSoAndSaysWhy:
    def test_an_overtaken_row_carries_its_reason(self):
        out = _item_out(item("tb", Stance.SENDING), ASKS, {"tb": AskState.RECEIVED})

        assert out.overtaken is True
        assert "has since arrived" in out.overtaken_reason

    def test_a_live_row_carries_none(self):
        out = _item_out(item("sales", Stance.SENDING), ASKS, {"sales": AskState.MISSING})

        assert out.overtaken is False
        assert out.overtaken_reason == ""

    def test_the_words_are_never_altered(self):
        """What the taxpayer wrote is not edited by what happened afterwards."""
        out = _item_out(item("tb", Stance.SENDING), ASKS, {"tb": AskState.RECEIVED})

        assert out.quote == "we will share the remaining stuff in 5 days"
        assert out.stance == Stance.SENDING.value

    def test_without_states_nothing_is_marked(self):
        """A caller that cannot say where the asks stand marks nothing, rather
        than guessing that everything is outstanding."""
        out = _item_out(item("tb", Stance.SENDING), ASKS)

        assert out.overtaken is False


class TestTheCaseThatWasReported:
    def test_five_asks_two_received_leaves_three_standing(self):
        states = {
            "sales": AskState.MISSING,
            "bank": AskState.MISSING,
            "imports": AskState.MISSING,
            "tb": AskState.RECEIVED,
            "exports": AskState.RECEIVED,
        }
        labels = dict.fromkeys(states, "a document")
        read = [_item_out(item(ask, Stance.SENDING), labels, states) for ask in states]

        standing = [out.ask for out in read if not out.overtaken]
        assert sorted(standing) == ["bank", "imports", "sales"]
        assert sorted(out.ask for out in read if out.overtaken) == ["exports", "tb"]


class TestTheReaderIsToldWhereEachAskStands:
    def test_every_ask_carries_its_state_including_the_arrived_ones(self):
        """It used to be written as the absence of a marker.

        A reader scoping "the rest" then has to notice which entries are
        missing something, which is not reading, it is inference about
        formatting.
        """
        import inspect

        from app.investigation import reply_review

        source = inspect.getsource(reply_review.catalogue)
        assert 'f"{item.what} [{ASK_STATE_LABELS[item.state]}]"' in source

    def test_the_prompt_says_what_the_marker_is_for(self):
        from app.ai import prompts

        system = prompts.TAXPAYER_REPLY.system_prompt
        assert "square brackets" in system
        assert "still outstanding" in system

    def test_no_vocabulary_of_collective_phrases_is_kept(self):
        """Rule 1. Which asks a sentence reaches is meaning, not a word list.

        Read from the strings the module actually computes with, not from its
        prose: this file and that one both have to *describe* the sentence that
        caused the defect, and a test that grepped the text would forbid
        explaining it.
        """
        import ast
        import inspect

        from app.investigation import reply_review

        tree = ast.parse(inspect.getsource(reply_review))
        # Every bare string statement is a docstring or a comment-by-another-name.
        # What is left is a string the module computes with.
        prose = {
            id(node.value)
            for node in ast.walk(tree)
            if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)
        }
        live = [
            node.value.lower()
            for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in prose
        ]
        for phrase in ("remaining", "the rest", "next week", "attached", "will send"):
            offenders = [text for text in live if phrase in text]
            assert not offenders, (
                f"{phrase!r} is matched in Python: {offenders}. Which asks a sentence "
                "reaches is meaning, and a word list for it is a list in one language."
            )


class TestAReadingIsMadeAgainWhenTheCaseMovesUnderIt:
    """The other half, and the reason the flag alone is not enough.

    The flag catches a line the model named that the case has since settled. It
    cannot catch a line the model *did not* name - if the reading was made when
    every ask was outstanding and the sentence was scoped to all of them, no
    amount of marking recovers the three it should have named instead.

    So an unconfirmed reading is proposed again once a document has arrived
    after it was made. Bounded by that event rather than by a timer: a reading
    is at most re-read once per upload, not once per time somebody opens the
    screen, and a confirmed reading is never re-read at all - confirming is
    what stops the model's answer being live.
    """

    def test_it_turns_on_an_arrival_after_the_reading(self):
        import inspect

        from app.investigation import reply_review

        source = inspect.getsource(reply_review.pending)
        assert "reading.updated_at < arrived" in source
        assert "not reading.confirmed" in source, "a confirmed reading must never be re-proposed"

    def test_the_arrival_time_is_the_last_document_on_the_case(self):
        import inspect

        from app.investigation import reply_review

        source = inspect.getsource(reply_review._last_arrival)
        assert "CaseDocument.uploaded_at" in source
