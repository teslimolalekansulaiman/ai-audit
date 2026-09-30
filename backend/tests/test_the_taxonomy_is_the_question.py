"""The classification of a chart of accounts, asked the way every other reading is.

Every comparison against the books reads accounts by the role an auditor
confirmed them as, so this question is what the five trial balance rules all
stand behind. Asking it as a reading rather than building a screen for it buys
three things that were otherwise going to be written twice: the batching and the
re-ask for accounts nobody answered, the store keyed by wording so a chart of a
hundred and nineteen accounts is read once and stays read next period, and the
confirm gate.

It also buys the guarantee, rather than restating it. A reading names one of the
criteria's declared limbs or none, and a name that is not declared was invented
and is dropped before it is stored. Making the taxonomy the limbs is therefore
the same check the account-role path wrote for itself - except it is now the check
every question asked of every document already goes through.
"""

from app.ai.criteria import Label, LineVerdict
from app.domain.accounts import ROLES, AccountRole, parse_role
from app.investigation import populations, readings
from app.investigation.classification import ACCOUNT_ROLE_QUESTION, limbs, role_of
from app.investigation.questions import ACCOUNT_ROLE_QUESTION_KEY


def _read(label: Label, engaged_under: str = "") -> LineVerdict:
    return LineVerdict(row_id=None, ref="k", label=label, reason="", engaged_under=engaged_under)


class TestTheTaxonomyIsTheLimbs:
    def test_every_role_an_auditor_can_confirm_is_a_limb_a_model_can_name(self):
        """Two lists of the same thing is the drift that makes a picker and a
        prompt disagree, and an auditor cannot confirm a role the model was
        never offered - nor correct one it proposes that the screen does not
        list."""
        offered = set(ACCOUNT_ROLE_QUESTION.limb_keys)
        assert offered == {spec.value for spec in ROLES if spec.role is not AccountRole.UNCLASSIFIED}

    def test_every_limb_is_named(self):
        """An unnamed limb is one a verdict cannot be filed under, so the answer
        would come back as free text and the grouping would have as many
        headings as the model has wordings."""
        assert all(limb.key for limb in limbs())
        assert len(ACCOUNT_ROLE_QUESTION.limb_keys) == len(limbs())

    def test_a_limb_carries_what_the_role_covers_and_not_only_its_name(self):
        """The label alone is a heading. What an auditor argues with, and what a
        model needs to choose between forty-one of them, is the sentence saying
        what the role covers - and it is the same sentence the picker shows, from
        the same place."""
        trading = next(limb for limb in limbs() if limb.key == AccountRole.REVENUE_TRADING.value)
        spec = next(s for s in ROLES if s.role is AccountRole.REVENUE_TRADING)
        assert spec.label in trading.fact
        assert spec.describes in trading.fact

    def test_could_not_place_it_is_not_offered_as_a_limb(self):
        """UNCLASSIFIED is what the taxonomy calls an account nobody could place,
        and the reading vocabulary already has a way to say that. Offering both
        would give a model two ways to say one thing and split the answers
        between them."""
        assert AccountRole.UNCLASSIFIED.value not in ACCOUNT_ROLE_QUESTION.limb_keys

    def test_the_question_is_keyed_apart_from_every_other_reading(self):
        """What an account is for and whether its input tax is restricted are
        different questions of the same words, and a reading stored under one
        key would answer the other with the wrong verdict."""
        assert ACCOUNT_ROLE_QUESTION.label == ACCOUNT_ROLE_QUESTION_KEY
        assert ACCOUNT_ROLE_QUESTION_KEY not in {"PR-BLK", "RULE-16", "RULE-22", "IMP-GOODS"}


class TestNothingInventedBecomesARole:
    def test_a_declared_limb_becomes_the_role_it_names(self):
        assert role_of(_read(Label.ENGAGES, "RECEIVABLES_EXPORT")) is AccountRole.RECEIVABLES_EXPORT

    def test_a_limb_the_taxonomy_does_not_have_is_unclassified(self):
        """The pipeline drops an undeclared name before it is stored, so what
        arrives here is usually empty. This is the second half of the same
        guarantee, in case it ever arrives some other way: a role nobody declared
        is not a role, and the nearest one is not a substitute for it."""
        assert role_of(_read(Label.ENGAGES, "TRADE_DEBTORS")) is AccountRole.UNCLASSIFIED
        assert role_of(_read(Label.ENGAGES, "")) is AccountRole.UNCLASSIFIED

    def test_could_not_tell_is_unclassified_and_not_a_missing_answer(self):
        """The difference the whole engine rests on. An account nobody could place
        is placed nowhere and counted, so every figure computed from the books
        reports how much of them sat here."""
        assert role_of(_read(Label.UNCLEAR)) is AccountRole.UNCLASSIFIED

    def test_and_so_is_a_model_that_says_the_account_is_not_for_anything(self):
        """NOT_ENGAGED cannot be true of an account - every account is for
        something - so it is read as the model declining rather than as an answer
        about the account. Both land on UNCLASSIFIED and the reason tells them
        apart, which is what an auditor reads."""
        assert role_of(_read(Label.NOT_ENGAGED)) is AccountRole.UNCLASSIFIED
        assert role_of(_read(Label.EXCLUDED)) is AccountRole.UNCLASSIFIED

    def test_every_limb_parses_back_to_a_role(self):
        """The round trip, over the whole taxonomy rather than one example: a limb
        offered to a model that does not parse back is a limb whose answers are
        all silently discarded."""
        for key in ACCOUNT_ROLE_QUESTION.limb_keys:
            assert parse_role(key) is not None, key
            assert role_of(_read(Label.ENGAGES, key)) is parse_role(key)


class TestTheQuestionSaysWhatItIsAndIsNot:
    def test_it_names_no_regulation(self):
        """An issue is allowed to have no regulatory basis; it is not allowed to
        have one nobody wrote. What an account is for is a question about a chart
        of accounts, and no article settles it."""
        text = f"{ACCOUNT_ROLE_QUESTION.obligation} {ACCOUNT_ROLE_QUESTION.criteria}"
        assert "Article" not in text

    def test_it_takes_nothing_out_of_the_population(self):
        """An exclusion is a fact that rescues a line the criteria reached, and
        there is no out here: every account is for something. An account this
        cannot place is UNCLEAR, which is a different answer, and the single
        disqualifier says exactly that rather than naming a category."""
        assert ACCOUNT_ROLE_QUESTION.keys == ()

    def test_it_says_the_name_is_evidence_rather_than_the_answer(self):
        """The failure this exists to avoid, stated in the question itself. There
        is no standard chart of accounts, so a reader who maps a name to the
        nearest role is a keyword list with more steps."""
        assert "evidence and is not the answer" in ACCOUNT_ROLE_QUESTION.criteria


class TestTheCardIsNotATwentyEighthRule:
    """The schedule has twenty-seven rules and this is none of them.

    It is what five of them stand behind: each reads the books by the role an
    auditor confirmed, so until the chart is classified all five decline. So it
    sits beside them in the same grammar - and says in its own words what it is
    for, rather than borrowing a citation nobody wrote.
    """

    def test_it_carries_no_article_and_no_instrument(self):
        card = readings.classification()
        assert card.article == ""
        assert card.instrument == ""

    def test_its_text_is_its_own_and_not_a_rules(self):
        """The field the purpose lands in is the one a rule's text lands in, so
        the absence of an article beside it is what says who wrote it. What must
        never happen is the card quoting a rule: the schedule is a transcription
        of an approved document and this is not in it."""
        card = readings.classification()
        assert card.rule_text == card.purpose
        assert card.purpose not in {rule.rule_text for rule in readings.rules()}

    def test_it_is_keyed_by_a_code_and_not_a_number(self):
        """The routes that serve a rule's readings take the rule number. A card
        whose code could be read as one would be served as a rule the schedule
        does not contain."""
        assert readings.CLASSIFICATION_CODE == "TB"
        assert not readings.CLASSIFICATION_CODE.isdigit()
        assert readings.CLASSIFICATION_CODE not in {rule.number for rule in readings.rules()}

    def test_the_schedule_still_holds_exactly_its_own_rules(self):
        """The guard on the whole arrangement. Adding a card must not add a rule,
        because a rule this platform invented would be cited in a letter."""
        assert {rule.number for rule in readings.rules()} == {"15", "16", "22", "24", "26"}

    def test_the_card_asks_the_books_and_nothing_else(self):
        card = readings.classification()
        assert [question.key for question in card.questions] == [ACCOUNT_ROLE_QUESTION_KEY]
        assert card.questions[0].population is populations.LEDGER_ACCOUNTS

    def test_it_offers_no_finding_and_no_disregard(self):
        """A classification is not an allegation about the taxpayer - it is what
        the platform has to know before it can make one. Confirming a finding
        over a group of revenue accounts would be a finding about the chart."""
        assert readings.classification().questions[0].decisions == ()

    def test_an_auditor_can_say_it_could_not_be_told(self):
        """Every question on this platform has to offer that, because a
        vocabulary that cannot express doubt reports a false pass."""
        values = {answer.value for answer in readings.classification().questions[0].answers}
        assert "UNCLEAR" in values
