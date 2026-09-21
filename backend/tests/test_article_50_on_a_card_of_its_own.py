"""One card titled "may not be deductible, *and* lines whose VAT does not follow".

That "and" was two causes under one heading. A purchase whose description
engages Article 50 and a purchase whose net plus tax does not come to its gross
are different things: different evidence settles them, different wording puts
them to the taxpayer, and a line can fail the arithmetic with nothing to do
with the article. The card summed their exposure into one figure and read as
neither, which is rule 4 turned the wrong way round - one issue per cause means
three causes under one heading hides all three.

So Article 50 has a card, the arithmetic has a card, and the imports have a
card of their own. The last one needed a rule built before it could exist.

**Rules 24 and 26 fed nothing.** Their Article 50 question told an auditor that
settling it produced "an Article 50 finding on the imports", and no rule in the
catalogue produced one. An auditor could work the readings on a customs
register and their answers reached no check, no card and no finding - which is
the same defect as a round nobody is told to run, one layer down, and worse:
the platform asked for the work and then dropped it.

``IMP-BLK-001`` is that rule, and two things about it are deliberate.

**Readings only, no word list.** ``PR-BLK-001`` keeps one as a fast path,
inherited from before classification moved out of deterministic code. A second
one here would be a *new* closed English vocabulary in a new rule, which is the
thing rule 1 was written about. So this reads what the auditor settled, and
reports what is still unread rather than passing a register nothing looked at.

**Both regimes at once.** Paid at the border and deferred are two populations
for asking - which is why rules 24 and 26 are separate questions - and one
population for answering, because a reading is stored against the wording. Two
rules here would report one decision twice.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.ai.criteria import Label
from app.investigation.enums import RuleStatus, Severity
from app.investigation.flags import FLAG_DEFINITIONS
from app.investigation.questions import DEDUCTIBILITY_QUESTION_KEY
from app.investigation.receipts import Reading, fingerprint
from app.rules.registry import get_rule

from .spec_fixtures import case, declaration, import_register

#: The wording the register that found this was written in, and one no list
#: matches - the point is a line only a person can settle.
RESTRICTED = "قيمة 6 أنواع العاب هدايا لبوث المدرسة"
ORDINARY = "مواد خام للإنتاج"

BY_CODE = {d.code: d for d in FLAG_DEFINITIONS}


def _read(*verdicts: tuple[str, Label]) -> dict:
    """Readings as the store holds them: per question, per wording."""
    return {
        DEDUCTIBILITY_QUESTION_KEY: {
            fingerprint(text): Reading(
                wording=text,
                key=fingerprint(text),
                label=label,
                reason="read against the criteria",
                confirmed=True,
            )
            for text, label in verdicts
        }
    }


def _outcome(ctx, code: str):
    rule = get_rule(code)
    assert rule is not None, f"{code} is not registered"
    return rule.evaluate(ctx)


def _imports(lines, *verdicts: tuple[str, Label]):
    return case(declarations=import_register(lines), readings=_read(*verdicts) if verdicts else None)


def _declaration(number: str, description: str, *, value: str, vat: str | None):
    return declaration(
        number,
        description=description,
        customs_value=Decimal(value),
        import_vat=None if vat is None else Decimal(vat),
    )


class TestTheCardsAreNoLongerOneCard:
    def test_article_50_has_a_card_of_its_own(self):
        found = BY_CODE["INPUT-VAT-DEDUCTIBILITY"]
        assert found.contributing_rules == ("PR-BLK-001",)
        assert "Article 50" in found.title

    def test_the_arithmetic_has_its_own(self):
        found = BY_CODE["INPUT-VAT-ARITHMETIC"]
        assert found.contributing_rules == ("PR-ARI-001", "PR-RAT-001")

    def test_no_card_joins_two_causes_with_an_and(self):
        """What the title used to do. A heading that needs "and" to describe
        what it holds is holding two things, and an auditor pressing it gets a
        mixture with one figure over it."""
        for definition in FLAG_DEFINITIONS:
            assert ", and " not in definition.title, definition.code

    def test_each_rule_raises_one_card_and_not_two(self):
        """Rule 4. The same rule feeding two definitions would report one cause
        twice, under two headings, with the exposure counted in both."""
        seen: dict[str, str] = {}
        for definition in FLAG_DEFINITIONS:
            for code in definition.contributing_rules:
                assert code not in seen, f"{code} feeds both {seen.get(code)} and {definition.code}"
                seen[code] = definition.code

    def test_the_evidence_follows_the_cause_it_is_for(self):
        """The population a request samples from is the card's own rules, so a
        letter asking about Article 50 does not sample an arithmetic error."""
        for code in ("INPUT-VAT-DEDUCTIBILITY", "INPUT-VAT-ARITHMETIC", "IMPORT-VAT-DEDUCTIBILITY"):
            definition = BY_CODE[code]
            for strategy in definition.strategies:
                assert set(strategy.population_rules) <= set(definition.contributing_rules), code


class TestTheImportsCard:
    def test_it_exists_and_names_its_rule(self):
        found = BY_CODE["IMPORT-VAT-DEDUCTIBILITY"]
        assert found.contributing_rules == ("IMP-BLK-001",)
        assert "Article 50" in found.title
        assert found.base_severity is Severity.MEDIUM

    def test_it_asks_for_the_document_that_settles_an_import(self):
        """A supplier invoice settles a purchase; what crossed a border is on
        the declaration. A card that asked for the wrong one would send a
        letter nobody can answer."""
        kinds = {s.document_kind.value for s in BY_CODE["IMPORT-VAT-DEDUCTIBILITY"].strategies}
        assert "CUSTOMS_IMPORT" in kinds

    def test_the_readings_tab_names_the_rule_it_now_feeds(self):
        """It said "an Article 50 finding on the imports" while no rule made
        one. A promise a screen makes has to name something that exists."""
        from app.investigation import readings

        question = next(
            q
            for rule in readings.rules()
            if rule.number == "24"
            for q in rule.questions
            if q.key == DEDUCTIBILITY_QUESTION_KEY
        )
        assert "IMP-BLK-001" in question.feeds


class TestTheRuleBehindIt:
    def test_a_settled_restricted_description_is_reported(self):
        lines = [
            _declaration("IMP-001", RESTRICTED, value="3729.87", vat="559.48"),
            _declaration("IMP-002", ORDINARY, value="50000.00", vat="7500.00"),
        ]
        got = _outcome(
            _imports(lines, (RESTRICTED, Label.ENGAGES), (ORDINARY, Label.NOT_ENGAGED)),
            "IMP-BLK-001",
        )

        assert got.status is RuleStatus.WARNING
        assert [e.reference for e in got.exceptions] == ["IMP-001"]
        assert got.amount_affected == Decimal("3729.87")
        assert got.vat_impact == Decimal("559.48")

    def test_it_carries_the_description_the_auditor_settled(self):
        """The whole reason the card is worth pressing: the declarations and
        what they say, not a count."""
        lines = [_declaration("IMP-001", RESTRICTED, value="3729.87", vat="559.48")]
        got = _outcome(_imports(lines, (RESTRICTED, Label.ENGAGES)), "IMP-BLK-001")

        assert got.exceptions[0].computed["description"] == RESTRICTED
        assert got.exceptions[0].computed["status"] == "READ AND AGREED"

    def test_it_says_which_regime_each_declaration_cleared_under(self):
        """Rules 24 and 26 are separate questions of separate populations, so a
        finding that pooled them without saying which is which would lose the
        distinction the schedule draws."""
        lines = [
            _declaration("IMP-001", RESTRICTED, value="3729.87", vat="559.48"),
            _declaration("IMP-002", RESTRICTED, value="1000.00", vat="0.00"),
        ]
        got = _outcome(_imports(lines, (RESTRICTED, Label.ENGAGES)), "IMP-BLK-001")

        regimes = {e.reference: e.computed["regime"] for e in got.exceptions}
        assert regimes["IMP-001"] == "VAT paid at the border"
        assert regimes["IMP-002"] == "VAT deferred"

    def test_both_regimes_are_one_rule(self):
        """A reading is stored against the wording, so a description settled
        under rule 24 is settled under rule 26. Two rules would report one
        decision twice."""
        assert get_rule("IMP-BLK-002") is None
        assert get_rule("IMP-BLK-001") is not None

    def test_a_register_nothing_has_read_declines_and_says_why(self):
        """Rule 2. Whether goods engage Article 50 is a judgement, so a
        register nobody has settled has not been tested - and a pass would read
        as "no restricted imports here", which nothing established."""
        lines = [_declaration("IMP-001", RESTRICTED, value="3729.87", vat="559.48")]
        got = _outcome(_imports(lines), "IMP-BLK-001")

        assert got.status is RuleStatus.NOT_RUN
        assert "has been read yet" in got.skipped_reason

    def test_a_register_read_and_clean_passes(self):
        lines = [_declaration("IMP-001", ORDINARY, value="50000.00", vat="7500.00")]
        got = _outcome(_imports(lines, (ORDINARY, Label.NOT_ENGAGED)), "IMP-BLK-001")

        assert got.status is RuleStatus.PASSED
        assert got.metrics["engaging_article_50"] == "0"

    def test_what_is_still_unsettled_is_reported_rather_than_passed_over(self):
        """Rule 1's other half. A verdict drawn from four of nine readings that
        did not say so would be a pass over five descriptions nobody read."""
        lines = [
            _declaration("IMP-001", RESTRICTED, value="3729.87", vat="559.48"),
            _declaration("IMP-002", ORDINARY, value="50000.00", vat="7500.00"),
            _declaration("IMP-003", "وصف لم يُقرأ بعد", value="900.00", vat="135.00"),
        ]
        got = _outcome(
            _imports(lines, (RESTRICTED, Label.ENGAGES), (ORDINARY, Label.NOT_ENGAGED)),
            "IMP-BLK-001",
        )

        assert got.metrics["not_classified"] == "1"
        assert "has not been settled" in got.summary

    def test_an_unclear_reading_is_not_a_clean_one(self):
        """ "Could not tell" is an answer about the wording, not about the
        goods. Counting it as classified would turn an admission into a pass."""
        lines = [_declaration("IMP-001", RESTRICTED, value="3729.87", vat="559.48")]
        got = _outcome(_imports(lines, (RESTRICTED, Label.UNCLEAR)), "IMP-BLK-001")

        assert got.status is RuleStatus.NOT_RUN
        assert got.metrics is not None

    def test_a_register_nobody_attached_declines(self):
        got = _outcome(case(), "IMP-BLK-001")
        assert got.status is RuleStatus.NOT_RUN
        assert got.skipped_reason


class TestItInventsNoVocabulary:
    def test_a_restricted_wording_nobody_settled_is_not_guessed_at(self):
        """Rule 1. PR-BLK-001 keeps a word list as a fast path from before
        classification moved out of the engine; a second one here would be a
        new closed English vocabulary in a new rule, which is the thing that
        rule was written about. An unread description is unread."""
        lines = [
            _declaration("IMP-001", "Catering and entertainment for staff", value="900.00", vat="135.00")
        ]
        got = _outcome(_imports(lines), "IMP-BLK-001")

        assert got.status is RuleStatus.NOT_RUN

    def test_the_rule_names_no_taxpayer_a_sector_or_a_language(self):
        spec = get_rule("IMP-BLK-001").spec
        text = f"{spec.name} {spec.what_is_checked}".lower()
        for word in ("school", "arabic", "english", "restaurant", "kindergarten"):
            assert word not in text, word


class TestNothingElseMoved:
    @pytest.mark.parametrize(
        "code", ["INPUT-VAT-DEDUCTIBILITY", "INPUT-VAT-ARITHMETIC", "IMPORT-VAT-DEDUCTIBILITY"]
    )
    def test_each_card_says_what_it_saw_and_what_to_do(self, code):
        definition = BY_CODE[code]
        assert definition.observation.strip()
        assert definition.why_flagged.strip()
        assert definition.recommended_step.strip()
        assert definition.evidence_missing

    def test_every_contributing_rule_is_a_rule_that_exists(self):
        """A card fed by a rule nobody implemented is a card that never
        appears, which looks exactly like a clean file."""
        for definition in FLAG_DEFINITIONS:
            for code in definition.contributing_rules:
                assert get_rule(code) is not None, f"{definition.code} names {code}, which is absent"

    def test_the_flag_codes_are_unique(self):
        codes = [d.code for d in FLAG_DEFINITIONS]
        assert len(codes) == len(set(codes))
