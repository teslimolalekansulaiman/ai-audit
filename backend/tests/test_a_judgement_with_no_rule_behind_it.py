"""Sixty-seven judgements an auditor was asked to make, with no rule attached.

The platform puts questions to an auditor that no arithmetic can settle: is this
purchase hospitality, is this deposit a movement between the taxpayer's own
accounts. Both screens worked. Both sat at the bottom of Received documents -
the screen an auditor opens to put a spreadsheet on the case - and both offered
three unlabelled buttons.

So the questions went unanswered, and `PR-BLK-001` reported that it could
classify nothing, which reads on screen as a thin register rather than as work
nobody was given. Three things were missing, and this file is about all three.

**Which rule is asking.** An auditor works to rule 15 and Article 50. The
platform called the question `PR-BLK` and named the article nowhere, so the one
thing that would have made the queue obviously worth working was the one thing
absent from it.

**Where the words come from.** They come from
:mod:`app.domain.rule_schedule`, a transcription of the schedule the audit
function issued, which names the document and column it was copied from. Not
retrieval - that is how a zero-rating evidence question came to be founded on
the rule about time of supply, because both mention exports - and not what
anybody remembers the article to say.

**What each answer does.** Three buttons that state no consequence are three
buttons pressed at random. Every answer now says what it produces in the check
that consumes it, and the check that consumes it is named.
"""

import uuid
from datetime import date
from decimal import Decimal

import pytest

from app.domain import rule_schedule
from app.domain.documents import DocumentKind
from app.investigation import readings, receipts
from app.investigation.enums import DatasetKind, ParseStatus
from app.investigation.models import BankLine, Dataset, ReceiptReading, RegisterRow
from app.investigation.questions import (
    COHERENCE_QUESTION_KEY,
    DEDUCTIBILITY_QUESTION_KEY,
    RECEIPT_QUESTION_KEY,
)
from app.models import AuditCase, CaseDocument, Taxpayer

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

#: Wordings in the language the register that found this was written in. A
#: catalogue proved on English rows would prove the opposite of what broke.
ARABIC_PURCHASES = [
    "اقفال عهدة موظف لشراء لوازم فعالية الحج و حفلة رياض الأطفال",
    "قيمة عربة الايسكريم و بانكيك في احتفال العيد",
    "سداد الدفعة الثالثة 25% من عقد للتأمين الطبي",
]
ARABIC_DEPOSITS = ["تحويل داخلي", "إيداع نقدي"]


# ------------------------------------------------------------- the schedule
class TestTheScheduleIsTranscribedAndSaysSo:
    """What makes a citation defensible is that it can be checked against the
    document it was copied from. These tests are about the copy, not the law."""

    def test_it_names_the_document_and_the_column(self):
        assert "Initial Rules" in rule_schedule.SOURCE
        assert "Relevant Regulatory Articles" in rule_schedule.SOURCE

    def test_every_row_the_schedule_has(self):
        assert [row.number for row in rule_schedule.schedule()] == [str(n) for n in range(1, 28)]

    def test_every_row_carries_the_rule_and_what_follows_from_it(self):
        for row in rule_schedule.schedule():
            assert row.rule.strip(), f"rule {row.number} has no text"
            assert row.action.strip(), f"rule {row.number} says nothing about what follows"
            assert row.document.strip()

    def test_the_articles_are_the_ones_the_schedule_names(self):
        """Spot-checked against the source on the rules this platform cites.
        Transcription is only worth anything if it is the same transcription."""
        assert rule_schedule.row("15").articles == ("Article 50",)
        assert rule_schedule.row("22").articles == ("Article 14",)
        assert rule_schedule.row("16").articles == ("Article 49",)
        assert rule_schedule.row("24").articles == ("Article 50", "Article 49")
        assert rule_schedule.row("27").articles == ("Article 32", "Article 33")

    def test_a_rule_the_schedule_left_without_an_article_has_none_here(self):
        """Rule 3. The schedule records no article against the duplicate-input-VAT
        test, and an empty citation is its answer - not a gap to be filled with
        the article that sounds closest."""
        assert rule_schedule.row("12").articles == ()
        assert rule_schedule.row("12").reference == ""

    def test_the_citation_reads_as_a_citation(self):
        assert rule_schedule.row("15").reference == "Implementing Regulations, Article 50"
        assert rule_schedule.row("24").reference == "Implementing Regulations, Articles 50 and 49"

    def test_a_number_the_schedule_does_not_have_raises(self):
        """Rather than returning nothing. A caller asking for a rule that is not
        there has mis-transcribed something, and a silent None would put a check
        on screen with no rule behind it."""
        with pytest.raises(KeyError):
            rule_schedule.row("99")

    def test_no_row_names_a_taxpayer_a_sector_or_a_language(self):
        """Rule 1. The schedule is general and the transcription stays general."""
        forbidden = ("school", "kindergarten", "arabic", "english", "restaurant chain")
        for row in rule_schedule.schedule():
            text = f"{row.document} {row.rule} {row.action}".lower()
            for word in forbidden:
                assert word not in text, f"rule {row.number} names {word!r}"


# --------------------------------------------------------------- the catalogue
class TestEveryReadingRuleCarriesItsRule:
    def test_each_rule_takes_its_words_from_the_schedule(self):
        """Not a copy that can drift from it. If this passes only because the
        two strings happen to match today, editing the schedule breaks it."""
        for rule in readings.rules():
            source = rule_schedule.row(rule.number)
            assert rule.rule_text == source.rule
            assert rule.action == source.action
            assert rule.reference == source.reference

    def test_the_rules_this_platform_can_settle_by_reading(self):
        assert [rule.number for rule in readings.rules()] == ["15", "16", "22", "24", "26"]

    def test_article_50_is_on_the_purchases_rule(self):
        """The question the whole tab exists to answer: which finding is the
        Article 50 one. It was PR-BLK, and the article appeared nowhere."""
        rule = readings.rule_for(DEDUCTIBILITY_QUESTION_KEY)
        assert rule is not None
        assert rule.number == "15"
        assert rule.article == "Article 50"
        assert rule.reference == "Implementing Regulations, Article 50"

    def test_article_14_is_on_the_deposits_rule(self):
        rule = readings.rule_for(RECEIPT_QUESTION_KEY)
        assert rule is not None
        assert rule.number == "22"
        assert rule.article == "Article 14"

    def test_a_key_no_rule_claims_gets_nothing(self):
        assert readings.rule_for("NOT-A-QUESTION") is None
        assert readings.rule_for("") is None

    def test_the_source_of_every_citation_is_the_schedule(self):
        assert readings.SCHEDULE == rule_schedule.SOURCE

    def test_every_question_says_what_it_reads_and_what_it_feeds(self):
        """A question that named neither would be a queue with no visible
        purpose, which is what the old panels were."""
        for rule in readings.rules():
            assert rule.questions, f"rule {rule.number} asks nothing"
            for question in rule.questions:
                assert question.asking.strip()
                assert question.feeds.strip()
                # None where the question has a service of its own; a label
                # otherwise, because a queue has to say what it is a queue of.
                assert question.population is None or question.population.label.strip()

    def test_every_answer_states_its_effect(self):
        """The half that was missing. An auditor who agrees sixty-seven readings
        without being told a round has to run concludes the platform ignored
        them."""
        for rule in readings.rules():
            for question in rule.questions:
                assert question.answers, f"rule {rule.number} offers nothing to say"
                for answer in question.answers:
                    assert answer.label.strip()
                    assert answer.effect.strip()
                    assert answer.effect != answer.label

    def test_every_question_offers_a_way_to_say_it_could_not_be_told(self):
        """Rule 1's other half. A vocabulary that cannot declare itself
        incomplete reports a false pass, and that holds for an auditor's
        vocabulary as much as for a word list's."""
        for rule in readings.rules():
            for question in rule.questions:
                assert "UNCLEAR" in {answer.value for answer in question.answers}

    def test_no_rule_names_a_taxpayer_a_sector_or_a_language(self):
        forbidden = ("school", "kindergarten", "arabic", "gift", "party")
        for rule in readings.rules():
            text = rule.title.lower()
            for question in rule.questions:
                text += f" {question.asking} {question.feeds}".lower()
                text += " ".join(f"{a.label} {a.effect}" for a in question.answers).lower()
            for word in forbidden:
                assert word not in text, f"rule {rule.number} names {word!r}"


class TestNoQuestionReachesAnAuditorWithoutARule:
    """The guarantee the tab is for. A semantic question is a judgement the
    platform cannot make, so the person making it is owed the rule that asks -
    and a new question added without one would silently be three unlabelled
    buttons again."""

    def test_every_question_key_the_platform_asks_has_a_rule(self):
        from app.investigation import deductibility, receipts

        for key in (receipts.RECEIPT_QUESTION_KEY, deductibility.DEDUCTIBILITY_QUESTION_KEY):
            assert readings.rule_for(key) is not None, f"{key} asks with no rule behind it"

    def test_no_rule_asks_the_same_question_of_the_same_rows_twice(self):
        """A shared question is the point, and the rows are what separate two
        askings of it.

        Across rules: 15, 24 and 26 all ask whether input tax is restricted, of
        the purchase register and of the two import regimes, and a wording
        appearing in more than one of them is answered once - which is what
        filing readings by question rather than by rule buys.

        Within a rule, for the same reason: rule 15 asks it of the purchase
        register and of the chart of accounts, because the books name places
        the money landed that no register lists. What must not happen is the
        same question over the same rows, which is two piles of identical
        buttons and two counts of one thing.
        """
        for rule in readings.rules():
            asked = [
                (question.key, question.population.key if question.population else "")
                for question in rule.questions
            ]
            assert len(asked) == len(set(asked)), (
                f"rule {rule.number} asks one question of one population twice"
            )


# ------------------------------------------------------------------ the view
async def _taxpayer(session) -> Taxpayer:
    taxpayer = Taxpayer(
        name="Any Taxpayer",
        tin="3009876543",
        vat_number="300987654300003",
        contact_phone="+966500000001",
        contact_address="Riyadh",
        email="finance@example.test",
    )
    session.add(taxpayer)
    await session.flush()
    return taxpayer


async def _case(session, number: str) -> AuditCase:
    taxpayer = await _taxpayer(session)
    case = AuditCase(
        case_number=number,
        taxpayer_id=taxpayer.id,
        creation_reason="Readings catalogue test",
        tax_period_from=date(2025, 4, 1),
        tax_period_to=date(2025, 6, 30),
        audit_manager="B. Manager",
        audit_supervisor="C. Supervisor",
        audit_officer="A. Officer",
    )
    session.add(case)
    await session.flush()
    return case


async def _dataset(session, case, kind: DatasetKind, document_kind: DocumentKind) -> Dataset:
    document = CaseDocument(
        case_id=case.id,
        document_kind=document_kind,
        filename="file.xlsx",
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
        kind=kind,
        version=1,
        checksum=uuid.uuid4().hex,
        parse_status=ParseStatus.PARSED,
        is_current=True,
    )
    session.add(dataset)
    await session.flush()
    return dataset


async def _with_purchases(session, case, descriptions: list[str]) -> None:
    dataset = await _dataset(session, case, DatasetKind.PURCHASE_REGISTER, DocumentKind.PURCHASE_REGISTER)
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


async def _with_deposits(session, case, wordings: list[str]) -> None:
    dataset = await _dataset(session, case, DatasetKind.BANK_STATEMENT, DocumentKind.BANK_STATEMENT)
    session.add_all(
        [
            BankLine(
                dataset_id=dataset.id,
                row_number=index + 1,
                transaction_date=date(2025, 5, 1),
                description=text,
                deposit_amount=Decimal("5000.00"),
            )
            for index, text in enumerate(wordings)
        ]
    )
    await session.flush()


def asked(view, number: str, key: str):
    """One rule's one question, from the view.

    Rules ask more than one thing now - 24 and 26 state both an Article 50
    consequence and an Article 49 one - so a rule's counts live on its
    questions rather than on the rule.
    """
    rule = next(entry for entry in view if entry.number == number)
    return next(question for question in rule.questions if question.key == key)


@pytest.mark.asyncio
class TestWhatThisCaseCanActuallyWork:
    async def test_a_rule_whose_document_is_missing_is_shown_with_the_reason(self, session):
        """Not dropped. A check that vanished because its document is absent is
        a check nobody can see was not run, which is the false pass the whole
        engine refuses."""
        case = await _case(session, "VAT-2026-09701")
        view = await readings.view(session, case.id)

        assert [rule.number for rule in view] == ["15", "16", "22", "24", "26"]
        for rule in view:
            for question in rule.questions:
                assert question.available is False
                assert question.unavailable_reason
                assert question.awaiting == 0

    async def test_the_reason_names_the_document_that_would_buy_the_rule(self, session):
        case = await _case(session, "VAT-2026-09702")
        view = await readings.view(session, case.id)

        def reason(number: str, key: str) -> str:
            return asked(view, number, key).unavailable_reason.lower()

        assert "purchase register" in reason("15", DEDUCTIBILITY_QUESTION_KEY)
        assert "bank statement" in reason("22", RECEIPT_QUESTION_KEY)
        assert "import declarations" in reason("24", DEDUCTIBILITY_QUESTION_KEY)

    async def test_a_case_with_a_register_is_waiting_on_its_wordings(self, session):
        case = await _case(session, "VAT-2026-09703")
        await _with_purchases(session, case, ARABIC_PURCHASES)
        view = await readings.view(session, case.id)

        restricted = asked(view, "15", DEDUCTIBILITY_QUESTION_KEY)
        assert restricted.available is True
        assert restricted.unavailable_reason == ""
        assert restricted.awaiting == len(ARABIC_PURCHASES)
        assert restricted.settled == 0
        # The same register, a second question, its own queue: rule 16 asks
        # whether these are what this business buys, which rule 15 does not.
        assert asked(view, "16", COHERENCE_QUESTION_KEY).awaiting == len(ARABIC_PURCHASES)
        # And the other rules are still honest about their missing documents.
        assert asked(view, "22", RECEIPT_QUESTION_KEY).available is False

    async def test_it_counts_wordings_and_not_rows(self, session):
        """Rule 4 at this layer: one decision per distinct wording, however many
        lines carry it."""
        case = await _case(session, "VAT-2026-09704")
        await _with_purchases(session, case, [ARABIC_PURCHASES[0]] * 5 + [ARABIC_PURCHASES[1]])
        view = await readings.view(session, case.id)

        assert asked(view, "15", DEDUCTIBILITY_QUESTION_KEY).awaiting == 2

    async def test_the_count_is_the_one_the_service_owns(self, session):
        """Three screens computing "how many are outstanding" three ways is
        three chances to show an auditor a different number in each. This screen
        asks the same function the badge asks."""
        from app.investigation import deductibility_service, receipts_service

        case = await _case(session, "VAT-2026-09705")
        await _with_purchases(session, case, ARABIC_PURCHASES)
        await _with_deposits(session, case, ARABIC_DEPOSITS)
        view = await readings.view(session, case.id)

        assert asked(view, "15", DEDUCTIBILITY_QUESTION_KEY).awaiting == await deductibility_service.pending(
            session, case.id
        )
        assert asked(view, "22", RECEIPT_QUESTION_KEY).awaiting == await receipts_service.pending(
            session, case.id
        )

    async def test_an_agreed_reading_naming_an_account_nobody_holds_is_still_outstanding(self, session):
        """The rule this screen could not have guessed, and the reason it asks
        the service instead of counting rows. Every wording here is read and
        agreed, so a tally of unsettled readings says nothing is outstanding -
        which is how a screen once reported "All settled" over five accounts
        nobody had established and three hundred and sixty-eight million riyals
        that sat in neither half of the comparison."""
        case = await _case(session, "VAT-2026-09708")
        await _with_deposits(session, case, ARABIC_DEPOSITS)
        for wording in ARABIC_DEPOSITS:
            session.add(
                ReceiptReading(
                    taxpayer_id=case.taxpayer_id,
                    question=RECEIPT_QUESTION_KEY,
                    fingerprint=receipts.fingerprint(wording),
                    wording=wording,
                    label="NOT_ENGAGED",
                    reason="Stated to be a movement between the taxpayer's own accounts",
                    account_reference="SA00 0000 0000 0000 0000 0000",
                    confirmed=True,
                    confirmed_by="A. Officer",
                )
            )
        await session.flush()

        view = await readings.view(session, case.id)
        deposits = asked(view, "22", RECEIPT_QUESTION_KEY)
        assert deposits.settled == len(ARABIC_DEPOSITS)
        assert deposits.awaiting == 1, "the account nobody established is the decision"

    async def test_the_view_carries_the_rule_and_the_article(self, session):
        """The whole point of the screen, through the schema an auditor sees."""
        case = await _case(session, "VAT-2026-09706")
        await _with_purchases(session, case, ARABIC_PURCHASES)
        view = await readings.view(session, case.id)
        rule = next(entry for entry in view if entry.number == "15")

        assert rule.article == "Article 50"
        assert rule.instrument == "Implementing Regulations"
        assert rule.rule_text == rule_schedule.row("15").rule
        assert rule.action == rule_schedule.row("15").action
        assert {answer.value for answer in asked(view, "15", DEDUCTIBILITY_QUESTION_KEY).answers} == {
            "ENGAGES",
            "NOT_ENGAGED",
            "UNCLEAR",
        }

    async def test_it_calls_no_model(self, session, monkeypatch):
        """It is drawn on every open of the tab. A catalogue that cost a model
        call would be a catalogue nobody could afford to show."""
        import app.llm.service as llm_service

        async def refuse(*args, **kwargs):  # pragma: no cover - must not run
            raise AssertionError("the readings catalogue reached a model")

        monkeypatch.setattr(llm_service.LLMService, "complete", refuse)
        case = await _case(session, "VAT-2026-09707")
        await _with_purchases(session, case, ARABIC_PURCHASES)
        assert await readings.view(session, case.id)


@pytest.mark.asyncio
class TestTheScreenAnAuditorOpens:
    """Through HTTP, because a catalogue that is right in Python and absent from
    the response is a catalogue nobody reads."""

    async def test_the_route_answers_with_every_rule(self, client, case_id):
        got = await client.get(f"/api/cases/{case_id}/investigation/readings")
        assert got.status_code == 200
        assert [rule["number"] for rule in got.json()["rules"]] == ["15", "16", "22", "24", "26"]

    async def test_it_carries_the_rule_the_article_and_the_answers(self, client, case_id):
        got = await client.get(f"/api/cases/{case_id}/investigation/readings")
        rules = {rule["number"]: rule for rule in got.json()["rules"]}
        question = next(
            asking for asking in rules["15"]["questions"] if asking["key"] == DEDUCTIBILITY_QUESTION_KEY
        )

        assert rules["15"]["article"] == "Article 50"
        assert rules["15"]["instrument"] == "Implementing Regulations"
        assert rules["15"]["rule_text"] == rule_schedule.row("15").rule
        assert rules["15"]["action"] == rule_schedule.row("15").action
        assert question["feeds"]
        assert [answer["effect"] for answer in question["answers"]] == [
            answer.effect for answer in readings.question_for(DEDUCTIBILITY_QUESTION_KEY).answers
        ]

    async def test_a_case_with_nothing_attached_says_what_is_missing(self, client, case_id):
        """Rather than an empty screen. Nothing is attached, so every question
        is unavailable - and each names the document that would open it."""
        got = await client.get(f"/api/cases/{case_id}/investigation/readings")
        assert got.json()["rules"]
        for rule in got.json()["rules"]:
            assert rule["questions"], f"rule {rule['number']} asks nothing"
            for question in rule["questions"]:
                assert question["available"] is False
                assert question["unavailable_reason"]
                assert question["awaiting"] == 0

    async def test_it_calls_no_model(self, client, case_id, monkeypatch):
        import app.llm.service as llm_service

        async def refuse(*args, **kwargs):  # pragma: no cover - must not run
            raise AssertionError("the readings route reached a model")

        monkeypatch.setattr(llm_service.LLMService, "complete", refuse)
        assert (await client.get(f"/api/cases/{case_id}/investigation/readings")).status_code == 200

    async def test_an_unknown_case_is_a_404(self, client):
        got = await client.get(f"/api/cases/{uuid.uuid4()}/investigation/readings")
        assert got.status_code == 404


class TestAKeyThatCanBeImportedFromAnywhere:
    """The cycle a catalogue of rules creates, and the reason it has its own
    module.

    A rule's key has to be reachable from both ends: the rules layer stores and
    finds readings by it, and the screen that explains those rules looks a key
    up to say which rule asks. The key used to live beside the question's text,
    which needs the AI layer - and the AI layer needs the rulebook, which needs
    the key. Importing the deductibility module *first* then found it
    half-built.

    That never surfaced, because the application's entry point happens to load
    the rules layer first, and by then the name exists. It is resolved by which
    module a process touches first, which is not a property anybody can rely on
    and not one a test collecting modules in a different order preserves. Each
    of these is a separate interpreter, because inside one the answer is
    whatever the first import already decided.
    """

    ENTRY_POINTS = (
        "app.investigation.deductibility",
        "app.investigation.receipts",
        "app.investigation.readings",
        "app.investigation.questions",
        "app.rules",
        "app.rules.registers",
        "app.main",
    )

    @pytest.mark.parametrize("module", ENTRY_POINTS)
    def test_importing_it_first_works(self, module):
        import subprocess
        import sys

        done = subprocess.run(
            [
                sys.executable,
                "-c",
                f"import {module}; from app.investigation.questions import "
                "DEDUCTIBILITY_QUESTION_KEY, RECEIPT_QUESTION_KEY; "
                "print(DEDUCTIBILITY_QUESTION_KEY, RECEIPT_QUESTION_KEY)",
            ],
            capture_output=True,
            text=True,
            timeout=120,
        )
        assert done.returncode == 0, done.stderr
        assert done.stdout.strip() == "PR-BLK RULE-22"

    def test_the_modules_that_held_them_still_answer(self):
        """Re-exported, so nothing that already imports them has to change."""
        from app.investigation import deductibility, questions, receipts

        assert deductibility.DEDUCTIBILITY_QUESTION_KEY == questions.DEDUCTIBILITY_QUESTION_KEY
        assert receipts.RECEIPT_QUESTION_KEY == questions.RECEIPT_QUESTION_KEY

    def test_the_criteria_are_filed_under_the_same_key(self):
        """A reading stored under one and looked up under the other would be a
        reading nothing can find."""
        from app.investigation import deductibility, receipts

        assert deductibility.DEDUCTIBILITY_QUESTION.label == DEDUCTIBILITY_QUESTION_KEY
        assert receipts.RECEIPT_QUESTION.label == RECEIPT_QUESTION_KEY
