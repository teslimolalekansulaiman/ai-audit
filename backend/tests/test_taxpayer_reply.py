"""What the taxpayer wrote back, and what it is allowed to settle.

Half of the completeness question was never being asked. A taxpayer answers a
request in prose as often as in files - explaining a movement, saying a record
is not held, promising a schedule next week - and none of it reached a
comparison of documents against documents. So an ask like "explain the fall in
output tax" sat permanently unanswerable: no file arriving proved it and no file
missing disproved it.

What is locked in here is almost entirely what a reply must *not* do.

    it never fills a missing file      "the statements are attached" is a
                                       statement the taxpayer made. Whether the
                                       file is on the case is a question about
                                       the file, and the arrivals answer it
    it settles only what no file would an explanation asked for in words can be
                                       answered in words. A document cannot
    only ANSWERED settles anything     a promise, a refusal and a mention all
                                       leave the ask open, and all belong on
                                       the row
    nothing counts unconfirmed         a model can quote the taxpayer perfectly
                                       and attach the words to the wrong ask
    it names an ask that exists        an answer pointing at nothing would be
                                       invisible on every screen that matters
"""

import uuid

import pytest

from app.ai.reply import MAX_NOTES, Stance, read_reply
from app.domain.documents import DocumentKind
from app.investigation import completeness
from app.investigation.completeness import AskSource, AskState, ReplyAnswer, ask_key

_uuid = uuid.UUID

REPLY = """Dear Sir,

Thank you for your letter.

The purchase register for the period is attached to this email.

Regarding the bank statements, our bank no longer holds records for that
period and we are unable to provide them.

The fall in output tax in the third quarter is explained by the cancellation
of the Aramco framework contract in July, which was credited in full.

We will send the customs declarations next week.

Regards,
Finance Department
"""

ASKS = {
    "A1": "The purchase register for the period",
    "A2": "Bank statements for the whole period [Missing]",
    "A3": "An explanation of the movement in output tax [Needs auditor review]",
    "A4": "Customs import declarations [Missing]",
}


class _Agent:
    """Stands in for the model. The guard under test is what follows it."""

    def __init__(self, payload: str) -> None:
        self._payload = payload

    async def run(self, **_fields) -> str:
        return self._payload


async def _read(payload: str, asks: dict[str, str] | None = None):
    return await read_reply(
        _Agent(payload),
        case_number="C-1",
        subject="Re: VAT audit - documents required",
        body=REPLY,
        asks=ASKS if asks is None else asks,
    )


class TestReadingTheReply:
    async def test_an_answer_quoted_from_the_reply_is_kept(self):
        reading = await _read(
            '{"items": [{"ask": "A3", "stance": "ANSWERED", "quote": '
            '"The fall in output tax in the third quarter is explained by the cancellation"}]}'
        )
        assert reading.read
        assert len(reading.items) == 1
        assert reading.items[0].stance is Stance.ANSWERED
        assert reading.discarded == 0

    async def test_an_answer_quoting_words_that_are_not_there_is_discarded(self):
        """The same guard the outbound reading stands behind, and for the same
        reason: an auditor cannot argue with words nobody can find."""
        reading = await _read(
            '{"items": [{"ask": "A2", "stance": "WITHHELD", "quote": '
            '"We refuse to provide anything further to this audit."}]}'
        )
        assert reading.read
        assert reading.items == ()
        assert reading.discarded == 1

    async def test_an_answer_naming_an_ask_nobody_made_is_discarded(self):
        """A confirmed answer pointing at nothing would sit on no row and be
        invisible on every screen that matters."""
        reading = await _read(
            '{"items": [{"ask": "A9", "stance": "ANSWERED", "quote": '
            '"The purchase register for the period is attached to this email."}]}'
        )
        assert reading.items == ()
        assert reading.unmatched == 1
        assert reading.discarded == 0

    async def test_an_unrecognised_stance_falls_to_the_reading_that_claims_least(self):
        """Not discarded: the item carries a verified quote and a real ask, so
        the reply does speak to it whatever word the model reached for. ADDRESSED
        is the one stance that cannot settle anything on its own."""
        reading = await _read(
            '{"items": [{"ask": "A1", "stance": "PARTIALLY_SATISFIED", "quote": '
            '"The purchase register for the period is attached to this email."}]}'
        )
        assert len(reading.items) == 1
        assert reading.items[0].stance is Stance.ADDRESSED

    async def test_the_same_answer_twice_is_one_answer(self):
        quote = "We will send the customs declarations next week."
        reading = await _read(
            '{"items": ['
            f'{{"ask": "A4", "stance": "SENDING", "quote": "{quote}"}}, '
            f'{{"ask": "A4", "stance": "SENDING", "quote": "{quote}"}}]}}'
        )
        assert len(reading.items) == 1

    async def test_a_model_that_answers_in_the_wrong_shape_is_not_read(self):
        reading = await _read('{"summary": "they replied"}')
        assert not reading.read
        assert reading.reason

    async def test_a_reply_read_against_no_asks_is_not_read(self):
        """A reply read against nothing can only be summarised, and a summary
        is not something the completeness screen can act on."""
        reading = await _read('{"items": []}', asks={})
        assert not reading.read
        assert "nothing to read the reply against" in reading.reason

    async def test_an_empty_reply_is_not_read(self):
        reading = await read_reply(
            _Agent('{"items": []}'), case_number="C-1", subject="Re:", body="   ", asks=ASKS
        )
        assert not reading.read


class TestWhatAReplyMaySettle:
    """The rule the whole feature turns on, tested on the record itself."""

    def _ask(self, *, kind, replies=()):
        return completeness.Asked(
            source=AskSource.EMAIL,
            document_kind=kind,
            what="Bank statements for the whole period",
            replies=replies,
        )

    def test_a_reply_never_fills_a_missing_document(self):
        """ "The statements are attached" is a statement the taxpayer made. It is
        worth having on the row and it does not put a file on the case."""
        said = ReplyAnswer(stance=Stance.SENDING, quote="attached to this email", letter="Re:")
        ask = self._ask(kind=DocumentKind.BANK_STATEMENT, replies=(said,))
        assert ask.state is AskState.MISSING

    def test_not_even_when_they_say_they_answered_it(self):
        said = ReplyAnswer(stance=Stance.ANSWERED, quote="attached to this email", letter="Re:")
        ask = self._ask(kind=DocumentKind.BANK_STATEMENT, replies=(said,))
        assert ask.state is AskState.MISSING

    def test_an_ask_no_file_would_answer_is_settled_by_an_answer(self):
        said = ReplyAnswer(stance=Stance.ANSWERED, quote="explained by the cancellation", letter="Re:")
        ask = self._ask(kind=None, replies=(said,))
        assert ask.state is AskState.ANSWERED_IN_REPLY

    @pytest.mark.parametrize("stance", [Stance.SENDING, Stance.WITHHELD, Stance.ADDRESSED])
    def test_and_by_nothing_weaker(self, stance):
        """A promise, a refusal and a passing mention all tell an auditor what
        to expect. None of them is an answer, and the row stays open."""
        said = ReplyAnswer(stance=stance, quote="we are unable to provide them", letter="Re:")
        ask = self._ask(kind=None, replies=(said,))
        assert ask.state is AskState.NEEDS_REVIEW

    def test_an_ask_with_no_reply_at_all_is_unchanged(self):
        assert self._ask(kind=None).state is AskState.NEEDS_REVIEW


class TestTheGate:
    """A model reading a reply is a proposal until an auditor says otherwise."""

    async def test_a_reply_read_but_not_confirmed_reaches_no_ask(self, client, case_id):
        result = await self._case_with_a_reply(client, case_id, confirmed=False)
        assert all(not item["replies"] for item in result["asked"])
        assert result["basis"]["replies_recorded"] == 1
        assert result["basis"]["replies_confirmed"] == 0
        assert result["basis"]["replies_awaiting_review"] == 1

    async def _case_with_a_reply(self, client, case_id, *, confirmed: bool) -> dict:
        """A case with one request letter, one confirmed ask and one reply."""
        response = await client.post(
            f"/api/cases/{case_id}/investigation/correspondence/sent",
            data={
                "subject": "VAT audit - documents required",
                "body": "Please explain the movement in output tax between Q2 and Q3.",
                "recipient": "finance@taxpayer.example",
            },
            files=[],
        )
        assert response.status_code == 201, response.text
        letter_id = response.json()["correspondence"]["id"]

        await client.get(f"/api/cases/{case_id}/investigation/completeness/asked-for")
        confirm = await client.post(
            f"/api/cases/{case_id}/investigation/completeness/asked-for/{letter_id}/confirm",
            json={
                "items": [
                    {
                        "what": "An explanation of the movement in output tax",
                        "quote": "Please explain the movement in output tax between Q2 and Q3.",
                        "document_kind": None,
                    }
                ],
                "confirmed_by": "Auditor",
            },
        )
        assert confirm.status_code == 200, confirm.text

        recorded = await client.post(
            f"/api/cases/{case_id}/investigation/completeness/replies",
            json={"subject": "Re: VAT audit", "body": REPLY, "sender": "finance@taxpayer.example"},
        )
        assert recorded.status_code == 201, recorded.text

        if confirmed:
            reply_id = recorded.json()["correspondence_id"]
            asked = (await client.get(f"/api/cases/{case_id}/investigation/completeness")).json()["asked"]
            await client.post(
                f"/api/cases/{case_id}/investigation/completeness/replies/{reply_id}/confirm",
                json={
                    "items": [
                        {
                            "ask": asked[0]["key"],
                            "stance": "ANSWERED",
                            "quote": "the cancellation of the Aramco framework contract",
                        }
                    ],
                    "confirmed_by": "Auditor",
                },
            )

        response = await client.get(f"/api/cases/{case_id}/investigation/completeness")
        assert response.status_code == 200, response.text
        return response.json()

    async def test_a_confirmed_answer_reaches_the_ask_it_names(self, client, case_id):
        result = await self._case_with_a_reply(client, case_id, confirmed=True)
        answered = [item for item in result["asked"] if item["replies"]]
        assert len(answered) == 1
        assert answered[0]["state"] == "ANSWERED_IN_REPLY"
        assert answered[0]["replies"][0]["stance"] == "ANSWERED"
        assert result["basis"]["replies_confirmed"] == 1

    async def test_an_answer_naming_an_ask_that_is_not_on_the_case_is_refused(self, client, case_id, session):
        """Not stored as though it were. It would sit on no row."""
        await self._case_with_a_reply(client, case_id, confirmed=False)
        replies = (await client.get(f"/api/cases/{case_id}/investigation/completeness/replies")).json()
        reply_id = replies[0]["correspondence_id"]

        response = await client.post(
            f"/api/cases/{case_id}/investigation/completeness/replies/{reply_id}/confirm",
            json={
                "items": [{"ask": "EMAIL:something nobody asked", "stance": "ANSWERED", "quote": "x"}],
                "confirmed_by": "Auditor",
            },
        )
        assert response.status_code == 200, response.text
        assert response.json()["confirmed_items"] == []


class TestTheAskKey:
    def test_two_asks_worded_alike_from_one_source_are_one_ask(self):
        assert ask_key(AskSource.EMAIL, "The sales register") == ask_key(
            AskSource.EMAIL, "the  Sales   Register"
        )

    def test_the_same_words_from_a_different_source_are_not(self):
        assert ask_key(AskSource.EMAIL, "The sales register") != ask_key(
            AskSource.REQUEST_ITEM, "The sales register"
        )


class TestWhatElseTheySaid:
    """A taxpayer answering a document request says things nobody asked about.

    The accounting system changed mid-period. A branch was sold. The 2024
    records went in an office move. The person who filed the returns has left.
    None of it maps to an ask, so a reader confined to the ask list drops all of
    it on the floor - and it is routinely worth more to an auditor than the
    document that did arrive.

    A note settles nothing. It is a reason to look.
    """

    async def test_something_raised_that_answers_no_ask_is_reported(self):
        reading = await _read(
            '{"items": [], "notes": [{"note": "The bank no longer holds records for the period", '
            '"quote": "our bank no longer holds records for that period"}]}'
        )
        assert reading.read
        assert len(reading.notes) == 1
        assert reading.notes[0].note.startswith("The bank no longer holds")

    async def test_a_note_quoting_words_that_are_not_there_is_discarded(self):
        """The same guard the items stand behind. An auditor cannot act on words
        nobody can find in the email they were supposedly read from."""
        reading = await _read(
            '{"items": [], "notes": [{"note": "They changed accounting system", '
            '"quote": "we migrated from SAP to Oracle in August"}]}'
        )
        assert reading.notes == ()
        assert reading.discarded == 1

    async def test_a_note_with_no_words_of_its_own_is_discarded(self):
        reading = await _read(
            '{"items": [], "notes": [{"note": "", '
            '"quote": "our bank no longer holds records for that period"}]}'
        )
        assert reading.notes == ()
        assert reading.discarded == 1

    async def test_the_same_remark_twice_is_one_note(self):
        quote = "our bank no longer holds records for that period"
        reading = await _read(
            '{"items": [], "notes": ['
            f'{{"note": "Records not held", "quote": "{quote}"}}, '
            f'{{"note": "Bank records missing", "quote": "{quote}"}}]}}'
        )
        assert len(reading.notes) == 1

    async def test_a_model_reporting_pleasantries_is_capped(self):
        """A list an auditor stops reading is worse than no list."""
        quotes = [
            "our bank no longer holds records for that period",
            "The fall in output tax in the third quarter is explained",
            "the cancellation of the Aramco framework contract in July",
            "The purchase register for the period is attached",
            "We will send the customs declarations next week",
            "Thank you for your letter",
        ]
        payload = ", ".join(f'{{"note": "Note {i}", "quote": "{q}"}}' for i, q in enumerate(quotes))
        reading = await _read('{"items": [], "notes": [' + payload + "]}")
        assert len(reading.notes) == MAX_NOTES

    async def test_a_reply_raising_nothing_reports_no_notes(self):
        """The normal answer."""
        reading = await _read('{"items": [], "notes": []}')
        assert reading.read
        assert reading.notes == ()

    async def test_a_reading_with_no_notes_key_at_all_is_still_read(self):
        """An older model, or one that answered only the first half."""
        reading = await _read(
            '{"items": [{"ask": "A1", "stance": "SENDING", "quote": '
            '"The purchase register for the period is attached to this email."}]}'
        )
        assert reading.read
        assert reading.notes == ()
        assert len(reading.items) == 1


class TestANoteSettlesNothing:
    async def test_it_reaches_the_screen_only_once_confirmed(self, client, case_id):
        """The same gate as everything else a model reads."""
        response = await client.post(
            f"/api/cases/{case_id}/investigation/correspondence/sent",
            data={
                "subject": "VAT audit",
                "body": "Please provide the purchase register.",
                "recipient": "f@t.example",
            },
            files=[],
        )
        assert response.status_code == 201, response.text

        recorded = await client.post(
            f"/api/cases/{case_id}/investigation/completeness/replies",
            json={"subject": "Re: VAT audit", "body": REPLY},
        )
        assert recorded.status_code == 201, recorded.text
        reply_id = recorded.json()["correspondence_id"]

        before = (await client.get(f"/api/cases/{case_id}/investigation/completeness")).json()
        assert before["notes"] == []

        confirmed = await client.post(
            f"/api/cases/{case_id}/investigation/completeness/replies/{reply_id}/confirm",
            json={
                "items": [],
                "notes": [
                    {
                        "note": "The bank no longer holds records for the period",
                        "quote": "our bank no longer holds records for that period",
                    }
                ],
                "confirmed_by": "Auditor",
            },
        )
        assert confirmed.status_code == 200, confirmed.text

        after = (await client.get(f"/api/cases/{case_id}/investigation/completeness")).json()
        assert len(after["notes"]) == 1
        assert after["notes"][0]["note"].startswith("The bank no longer holds")

    async def test_it_moves_no_ask_into_any_state(self, client, case_id):
        """A note is not an answer. Confirming one must not settle anything."""
        response = await client.post(
            f"/api/cases/{case_id}/investigation/correspondence/sent",
            data={
                "subject": "VAT audit",
                "body": "Please explain the movement in output tax between Q2 and Q3.",
                "recipient": "f@t.example",
            },
            files=[],
        )
        letter_id = response.json()["correspondence"]["id"]
        await client.get(f"/api/cases/{case_id}/investigation/completeness/asked-for")
        await client.post(
            f"/api/cases/{case_id}/investigation/completeness/asked-for/{letter_id}/confirm",
            json={
                "items": [
                    {
                        "what": "An explanation of the movement in output tax",
                        "quote": "Please explain the movement in output tax between Q2 and Q3.",
                        "document_kind": None,
                    }
                ],
                "confirmed_by": "Auditor",
            },
        )

        recorded = await client.post(
            f"/api/cases/{case_id}/investigation/completeness/replies",
            json={"subject": "Re:", "body": REPLY},
        )
        reply_id = recorded.json()["correspondence_id"]
        await client.post(
            f"/api/cases/{case_id}/investigation/completeness/replies/{reply_id}/confirm",
            json={
                "items": [],
                "notes": [
                    {
                        "note": "The Q3 movement is a cancelled contract",
                        "quote": "The fall in output tax in the third quarter is explained",
                    }
                ],
                "confirmed_by": "Auditor",
            },
        )

        view = (await client.get(f"/api/cases/{case_id}/investigation/completeness")).json()
        assert len(view["notes"]) == 1
        ask = next(item for item in view["asked"] if item["document_kind"] is None)
        assert ask["state"] == "NEEDS_REVIEW", (
            "a note explains something; only a confirmed ANSWERED item settles an ask"
        )
