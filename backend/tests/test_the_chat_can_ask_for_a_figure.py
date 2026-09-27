"""Why the chat could not do what a general assistant does with the same tools.

An auditor asked it to reconcile three figures and got back an account of three
standing reconciliations, one of which needed a VAT return the case did not
hold and which the question never mentioned. Their objection was the right one:
a general assistant handed these documents would have added up the three
columns and answered.

The reason was not the prompt and not the model. The case chat was one model
call over a snapshot built before the question was read. Nine tools sat in its
allow-list with schemas, and the only thing that ever invoked one was a
pre-pass that ran `check_arithmetic` when the question contained a literal
expression. `measure` - the whole calculator - was unreachable. So the model
could only report what a round had already computed, and reporting the wrong
comparison was the best answer available to it.

What that makes this: the model names the question and the engine answers it,
which is the split the article examiner has always worked to. Nothing here
executes anything a model wrote. A spec is parsed, refused if it is malformed
or names a column its document does not carry, and run by the engine every rule
uses - and the figure that comes back is the engine's, which is what lets the
guards downstream tell a measured number from an invented one.

Bounded on purpose. One measuring round per question, four measurements in it.
A loop that kept asking would be a screen that never answers, and an auditor
cannot act on a conversation that is still thinking.
"""

from app.ai import chat
from app.ai.prompts import CASE_CHAT

# No database. Every test here reads a prompt, a constant or a function's own
# source, and a fixture that truncates tables would make them the slowest pure
# tests in the suite for nothing.


class TestTheModelMayAskForAFigure:
    def test_the_contract_offers_measurements(self):
        """Without this in the response contract the model has no way to ask,
        whatever tools exist behind it."""
        assert "measurements" in CASE_CHAT.system_prompt

    def test_it_is_told_the_spec_language_and_the_documents(self):
        """The failure one layer down. A model that does not know a trial
        balance is readable will not ask about one, and nothing reports the
        question that was never put."""
        from app.probes.spec import spec_language

        rendered = CASE_CHAT.render(
            case_id="VAT-1",
            context="{}",
            tool_results="[]",
            probe_spec=spec_language(),
            lookups="none",
            history="none",
            question="q",
            correction="",
        )
        body = rendered[-1].content
        for dataset in ("TRIAL_BALANCE", "TAXPAYER_EXPORTS", "CUSTOMS_EXPORT"):
            assert dataset in body
        assert "COMPARE" in body

    def test_it_is_told_to_measure_rather_than_decline(self):
        """The exact behaviour the auditor objected to: answering about the
        platform's catalogue where they asked about the taxpayer."""
        assert "measure rather than decline" in CASE_CHAT.system_prompt

    def test_the_prompt_version_moved(self):
        """Findings stay attributable to the wording that produced them."""
        assert CASE_CHAT.version != "1.3.0"


class TestTheRoundIsBounded:
    def test_a_question_is_measured_for_at_most_once(self):
        """`measured` closes the door. Without it a model that keeps asking to
        measure is a screen that never answers."""
        import inspect

        source = inspect.getsource(chat.ask)
        assert "if wanted and not measured:" in source
        assert "measured = True" in source

    def test_four_measurements_is_the_ceiling(self):
        """A bridge between three figures needs three. Beyond four is a model
        working through a document a column at a time."""
        assert chat.MEASUREMENTS_PER_TURN == 4

    async def test_more_than_the_ceiling_are_not_all_run(self, monkeypatch):
        ran: list[dict] = []

        async def _fake(tools, capability, name, arguments):
            ran.append(arguments)
            return None

        monkeypatch.setattr(chat, "invoke", _fake)
        await chat._measure_what_was_asked(
            object(), [{"spec": {"dataset": "SALES_REGISTER"}, "why": str(n)} for n in range(9)]
        )
        assert len(ran) == chat.MEASUREMENTS_PER_TURN


class TestNothingAModelWroteIsExecuted:
    async def test_every_spec_goes_through_the_measure_tool(self, monkeypatch):
        """Which parses it. A spec never reaches the engine unparsed, so a
        malformed one is refused rather than approximated."""
        seen: list[str] = []

        async def _fake(tools, capability, name, arguments):
            seen.append(name)
            return None

        monkeypatch.setattr(chat, "invoke", _fake)
        await chat._measure_what_was_asked(object(), [{"spec": {"dataset": "SALES_REGISTER"}}])
        assert seen == ["measure"]

    async def test_a_malformed_entry_is_skipped_rather_than_guessed_at(self, monkeypatch):
        ran: list[dict] = []

        async def _fake(tools, capability, name, arguments):
            ran.append(arguments)
            return None

        monkeypatch.setattr(chat, "invoke", _fake)
        await chat._measure_what_was_asked(object(), ["not an object", 7, None])
        assert ran == []

    async def test_nothing_runs_when_nothing_was_asked_for(self, monkeypatch):
        ran: list[dict] = []

        async def _fake(tools, capability, name, arguments):
            ran.append(arguments)
            return None

        monkeypatch.setattr(chat, "invoke", _fake)
        await chat._measure_what_was_asked(object(), None)
        await chat._measure_what_was_asked(object(), [])
        assert ran == []

    def test_the_chat_may_still_change_nothing(self):
        """The property that makes the conversation safe to leave open. Adding a
        calculator must not add a writer."""
        from app.ai.tools import Capability, tools_for

        assert not [tool.name for tool in tools_for(Capability.CHAT) if tool.mutates]
