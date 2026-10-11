"""Import declarations whose file states no VAT figure.

Rules 24 and 26 split imports by what the border did with the VAT, read from a
figure the file states. An extract carrying the value and the description and
no tax column states none, so every one of its declarations fell under neither
rule - and both cards then said "No import declarations are attached to this
case", over a case holding ten of them. An auditor went looking for a file that
was already there, when what was missing was a column on it.

Two things follow, and this file holds both.

**A card says why it is empty.** "Not attached" only where nothing is attached.
Where the declarations are there and none is under the card's regime, the card
counts what they do state, and names where the ones stating nothing went.

**The questions are still asked.** All three are read from the description -
whether Article 50 reaches the goods, whether they fit what the taxpayer sells,
and what kind of goods they are - and none of them turns on the VAT figure. The Article 50
finding and the fixed-asset comparison read every declaration anyway, so they
waited on readings no card asked for. A card of its own now asks them - not a
rule, because the schedule has twenty-seven and this is not a twenty-eighth,
and citing what rules 24 and 26 both cite, because both cite the same articles.
What it reports for such a declaration is its value and no tax: the file states
none, and a nil would be a figure nobody gave.
"""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

import pytest

from app.ai.criteria import Label
from app.db import SessionLocal
from app.domain import rule_schedule
from app.domain.documents import DocumentKind
from app.investigation import citing, populations, reading_service, readings
from app.investigation.enums import DatasetKind, ParseStatus, RuleStatus
from app.investigation.models import CustomsDeclarationLine, Dataset
from app.investigation.questions import DEDUCTIBILITY_QUESTION_KEY
from app.investigation.receipts import Reading, fingerprint
from app.models import AuditCase, CaseDocument, Taxpayer
from app.rules.registry import get_rule

from .spec_fixtures import case as rule_case
from .spec_fixtures import declaration, import_register

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

ATTACHED = "No import declarations are attached to this case."


def _line(vat, due=None) -> CustomsDeclarationLine:
    return CustomsDeclarationLine(
        row_number=1,
        description="a consignment",
        import_vat=vat,
        expected_vat=due,
        customs_value=Decimal("100.00"),
    )


# ------------------------------------------------------- the third population
class TestTheDeclarationsNeitherRegimeTakes:
    def test_a_declaration_stating_no_figure_is_this_population(self):
        assert populations.IMPORTS_VAT_UNSTATED.belongs(_line(None)) is True

    def test_a_declaration_stating_any_figure_is_not(self):
        """A nil is a figure. So is a negative one, and a stated nothing-due."""
        for line in (
            _line(Decimal("15.00")),
            _line(Decimal("0.00")),
            _line(Decimal("0.00"), Decimal("0.00")),
            _line(Decimal("-15.00")),
        ):
            assert populations.IMPORTS_VAT_UNSTATED.belongs(line) is False

    def test_no_declaration_is_on_two_cards(self):
        """Kept apart from both regimes rather than folded into either: a blank
        read as a nil would put it under a rule the file never said applies."""
        three = (
            populations.IMPORTS_VAT_PAID,
            populations.IMPORTS_VAT_DEFERRED,
            populations.IMPORTS_VAT_UNSTATED,
        )
        for line in (_line(Decimal("15.00")), _line(Decimal("0.00")), _line(None)):
            assert sum(1 for population in three if population.belongs(line)) == 1

    def test_it_says_its_rows_carry_no_tax(self):
        """So a screen leads with the value rather than printing a nil."""
        assert populations.IMPORTS_VAT_UNSTATED.states_tax is False
        assert populations.IMPORTS_VAT_PAID.states_tax is True
        assert populations.IMPORTS_VAT_DEFERRED.states_tax is True


# ------------------------------------------------------- why a card is empty
class TestAnEmptyCardSaysWhy:
    def test_declarations_stating_nothing_are_counted_not_called_missing(self):
        lines = [_line(None) for _ in range(10)]

        said = populations.IMPORTS_VAT_PAID.none_belong(lines)

        assert said != ATTACHED
        assert "hold 10 line(s)" in said
        assert "10 state no VAT figure at all" in said
        assert "card for imports whose VAT the file does not state" in said

    def test_each_regime_says_what_the_others_hold(self):
        lines = [_line(Decimal("15.00")) for _ in range(3)] + [_line(None), _line(None)]

        said = populations.IMPORTS_VAT_DEFERRED.none_belong(lines)

        assert "none was cleared with the tax deferred" in said
        assert "3 had VAT collected at the border and 2 state no VAT figure at all" in said

    def test_one_line_is_counted_in_the_singular(self):
        said = populations.IMPORTS_VAT_PAID.none_belong([_line(None)])
        assert "1 states no VAT figure at all" in said

    def test_where_every_line_states_a_figure_nothing_is_sent_elsewhere(self):
        """The pointer to the third card is for lines that went there."""
        said = populations.IMPORTS_VAT_DEFERRED.none_belong([_line(Decimal("15.00"))])
        assert "1 had VAT collected at the border" in said
        assert "does not state" not in said

    def test_the_third_card_says_every_line_states_a_figure(self):
        lines = [_line(Decimal("15.00")), _line(Decimal("15.00")), _line(Decimal("0.00"))]

        said = populations.IMPORTS_VAT_UNSTATED.none_belong(lines)

        assert "every one states a VAT figure" in said
        assert "2 had VAT collected at the border and 1 was cleared with the tax deferred" in said


# ---------------------------------------------------------------- the card
class TestTheCardThatAsksAboutThem:
    def test_it_asks_rule_24_s_questions_of_these_declarations(self):
        """Taken from rule 24's card, so the two cannot drift."""
        regime = next(rule for rule in readings.rules() if rule.number == "24")
        card = readings.unstated_imports()

        assert [q.key for q in card.questions] == [q.key for q in regime.questions]
        assert [q.feeds for q in card.questions] == [q.feeds for q in regime.questions]
        assert {q.population.key for q in card.questions} == {"IMPORTS_VAT_UNSTATED"}

    def test_it_is_not_a_rule_of_the_schedule(self):
        """Twenty-seven rules, and this is not a twenty-eighth."""
        card = readings.unstated_imports()

        with pytest.raises(KeyError):
            rule_schedule.row(card.number)
        assert card.number not in {rule.number for rule in readings.rules()}
        assert card in readings.cards()

    def test_it_cites_what_both_rules_cite(self):
        card = readings.unstated_imports()
        paid = next(rule for rule in readings.rules() if rule.number == "24")
        deferred = next(rule for rule in readings.rules() if rule.number == "26")

        assert card.article == paid.article == deferred.article
        assert card.instrument == paid.instrument
        assert card.action == rule_schedule.row("24").action == rule_schedule.row("26").action

    def test_it_would_cite_nothing_if_the_rows_disagreed(self):
        """Choosing one rule's articles for a declaration that could be under
        either would be a citation nobody made."""
        card = readings.ReadingCard(
            code="X",
            title="x",
            document="x",
            purpose="x",
            action="x",
            questions=(),
            stands_for=(rule_schedule.row("16"), rule_schedule.row("24")),
        )
        assert card.article == ""
        assert card.instrument == ""

    def test_a_request_raised_over_its_rows_cites_the_articles(self):
        """The letter looks the article up by the card's handle, which is not a
        rule number, and used to find nothing."""
        assert citing.schedule_article(readings.UNSTATED_IMPORTS_CODE) == citing.schedule_article("24")
        assert citing.schedule_article(readings.CLASSIFICATION_CODE) == ""

    def test_the_regime_cards_say_where_these_declarations_go(self):
        for rule in readings.rules():
            if rule.number in ("24", "26"):
                assert "card of its own" in rule.caveat

    def test_its_answers_promise_no_tax_the_finding_will_not_carry(self):
        """Rule 24's "joins the finding, with its value and the tax on it" is
        true there and false here, where the file states no tax."""
        restricted = next(
            q for q in readings.unstated_imports().questions if q.key == DEDUCTIBILITY_QUESTION_KEY
        )
        engages = next(answer for answer in restricted.answers if answer.value == "ENGAGES")

        assert "and the tax on it" not in engages.effect
        assert "claims none" in engages.effect

    def test_its_name_keeps_its_capitals_inside_a_sentence(self):
        """The notices lowered the whole label, and "VAT" came out as "vat"."""
        from app.investigation.reading_service import _named

        assert _named(populations.IMPORTS_VAT_UNSTATED) == "import declarations that state no VAT figure"


# ------------------------------------------------- the Article 50 finding
RESTRICTED = "هدايا وألعاب للعرض في المعرض"


def _read(text: str, label: Label) -> dict:
    return {
        DEDUCTIBILITY_QUESTION_KEY: {
            fingerprint(text): Reading(
                wording=text, key=fingerprint(text), label=label, reason="read", confirmed=True
            )
        }
    }


def _restricted(*lines):
    ctx = rule_case(declarations=import_register(list(lines)), readings=_read(RESTRICTED, Label.ENGAGES))
    return get_rule("IMP-BLK-001").evaluate(ctx)


class TestTheArticle50FindingClaimsNoTaxItWasNotGiven:
    def test_a_line_stating_no_vat_is_not_called_deferred(self):
        got = _restricted(
            declaration("IMP-1", description=RESTRICTED, customs_value=Decimal("900.00"), import_vat=None)
        )

        assert got.status is RuleStatus.WARNING
        assert got.exceptions[0].computed["regime"] == "VAT not stated in the file"
        assert got.exceptions[0].computed["import_vat"] == "not stated"

    def test_no_tax_figure_where_the_file_states_none(self):
        got = _restricted(
            declaration("IMP-1", description=RESTRICTED, customs_value=Decimal("900.00"), import_vat=None)
        )

        assert got.amount_affected == Decimal("900.00")
        assert got.vat_impact is None
        assert got.exceptions[0].vat_impact is None
        assert "SAR 0.00 of tax" not in got.summary
        assert "states no VAT on any of them" in got.summary

    def test_a_mixed_register_says_how_much_of_the_tax_it_knows(self):
        got = _restricted(
            declaration(
                "IMP-1",
                description=RESTRICTED,
                customs_value=Decimal("1000.00"),
                import_vat=Decimal("150.00"),
            ),
            declaration("IMP-2", description=RESTRICTED, customs_value=Decimal("900.00"), import_vat=None),
        )

        assert got.vat_impact == Decimal("150.00")
        assert "SAR 150.00 of tax at the border is stated on 1 of them" in got.summary
        assert "states no VAT on the other 1" in got.summary
        assert got.metrics["engaged_vat_unstated"] == "1"


# ---------------------------------------------------------------- on a case
async def _case(session, number: str) -> AuditCase:
    taxpayer = Taxpayer(
        name="Any Importer",
        tin="3009998887",
        vat_number="300999888700003",
        contact_phone="+966500000009",
        contact_address="Dammam",
        email="tax@example.test",
    )
    session.add(taxpayer)
    await session.flush()
    case = AuditCase(
        case_number=number,
        taxpayer_id=taxpayer.id,
        creation_reason="Imports whose VAT the file does not state",
        tax_period_from=date(2025, 10, 1),
        tax_period_to=date(2025, 12, 31),
        audit_manager="B. Manager",
        audit_supervisor="C. Supervisor",
        audit_officer="A. Officer",
    )
    session.add(case)
    await session.flush()
    return case


async def _imports(session, case_id, lines: list[tuple[str, str, Decimal | None]]) -> None:
    """Declarations as (description, value, VAT) - the VAT None where the file states none."""
    document = CaseDocument(
        case_id=case_id,
        document_kind=DocumentKind.CUSTOMS_IMPORT,
        filename="imports.xlsx",
        content_type=XLSX,
        size_bytes=1024,
        sha256=uuid.uuid4().hex,
        data=b"not a real workbook",
    )
    session.add(document)
    await session.flush()
    dataset = Dataset(
        case_id=case_id,
        document_id=document.id,
        kind=DatasetKind.CUSTOMS_IMPORT,
        version=1,
        checksum=uuid.uuid4().hex,
        parse_status=ParseStatus.PARSED,
        is_current=True,
    )
    session.add(dataset)
    await session.flush()
    session.add_all(
        [
            CustomsDeclarationLine(
                dataset_id=dataset.id,
                row_number=index + 1,
                declaration_number=str(500 + index),
                description=description,
                customs_value=Decimal(value),
                import_vat=vat,
            )
            for index, (description, value, vat) in enumerate(lines)
        ]
    )
    await session.flush()


#: Three declarations from an extract with no VAT column: the shape that hid them.
UNSTATED = [
    ("machine for making bags", "38366.84", None),
    ("flexographic printing machine", "49876.89", None),
    ("hydraulic press", "3909.58", None),
]


def _asked(cards, number: str, key: str = DEDUCTIBILITY_QUESTION_KEY):
    rule = next(card for card in cards if card.number == number)
    return next(question for question in rule.questions if question.key == key)


@pytest.mark.asyncio
class TestOnACase:
    async def test_the_regime_cards_count_what_is_attached(self, session):
        case = await _case(session, "VAT-2026-10401")
        await _imports(session, case.id, UNSTATED)

        view = await readings.view(session, case.id)

        for number in ("24", "26"):
            for question in next(rule for rule in view if rule.number == number).questions:
                assert question.available is False
                assert question.unavailable_reason != ATTACHED
                assert "hold 3 line(s)" in question.unavailable_reason
                assert "3 state no VAT figure at all" in question.unavailable_reason

    async def test_the_card_asks_its_three_questions_of_them(self, session):
        case = await _case(session, "VAT-2026-10402")
        await _imports(session, case.id, UNSTATED)

        card = await readings.unstated_imports_view(session, case.id)

        assert card is not None
        assert card.numbered is False
        assert card.article == "Articles 50 and 49"
        assert len(card.questions) == 3
        for question in card.questions:
            assert question.available is True
            assert question.awaiting == len(UNSTATED)

    async def test_the_decisions_it_waits_on_are_counted(self, session):
        """The tab badge, the section chip and the pre-flight count from here.
        A card whose decisions nobody counted is a queue nobody is told about."""
        case = await _case(session, "VAT-2026-10403")
        await _imports(session, case.id, UNSTATED)

        assert await readings.outstanding(session, case.id) == 3 * len(UNSTATED)

    async def test_a_case_with_no_imports_has_no_such_card_and_says_why(self, session):
        case = await _case(session, "VAT-2026-10404")

        assert await readings.unstated_imports_view(session, case.id) is None
        view = await readings.view(session, case.id)
        assert _asked(view, "24").unavailable_reason == ATTACHED

    async def test_a_case_whose_declarations_all_state_vat_has_no_such_card(self, session):
        case = await _case(session, "VAT-2026-10405")
        await _imports(
            session,
            case.id,
            [("steel coil", "1000.00", Decimal("150.00")), ("copper wire", "2000.00", Decimal("300.00"))],
        )

        assert await readings.unstated_imports_view(session, case.id) is None
        view = await readings.view(session, case.id)
        deferred = _asked(view, "26").unavailable_reason
        assert "none was cleared with the tax deferred: 2 had VAT collected at the border." in deferred
        assert _asked(view, "24").available is True

    async def test_the_readings_list_shows_their_value_and_no_tax(self, session):
        case = await _case(session, "VAT-2026-10406")
        await _imports(session, case.id, UNSTATED)
        criteria = await readings.criteria_for(session, case.id, DEDUCTIBILITY_QUESTION_KEY)

        got = await reading_service.view(session, case.id, criteria, populations.IMPORTS_VAT_UNSTATED)

        assert [row["vat"] for row in got["wordings"]] == ["", "", ""]
        # Ranked by the money the rows do state.
        assert [row["wording"] for row in got["wordings"]] == [
            "flexographic printing machine",
            "machine for making bags",
            "hydraulic press",
        ]

    async def test_a_read_with_nothing_to_read_gives_the_real_reason(self, session):
        case = await _case(session, "VAT-2026-10407")
        await _imports(session, case.id, [("steel coil", "1000.00", Decimal("150.00"))])
        criteria = await readings.criteria_for(session, case.id, DEDUCTIBILITY_QUESTION_KEY)

        got = await reading_service.run(session, None, case.id, criteria, populations.IMPORTS_VAT_UNSTATED)

        assert got["ran"] is False
        assert "every one states a VAT figure" in got["reason"]

    async def test_a_count_does_not_build_the_question_from_the_sales(self, session, monkeypatch):
        """A count reads stored answers by label. Building rule 16's question
        for the case loads its whole sales register, once per population it
        is put to, on every screen with a badge - and the new card is one more."""
        from app.investigation import coherence

        async def built(*_args, **_kwargs):
            raise AssertionError("a count built rule 16's question from the sales")

        monkeypatch.setattr(coherence, "asked_of", built)
        case = await _case(session, "VAT-2026-10408")
        await _imports(session, case.id, UNSTATED)

        assert await readings.outstanding(session, case.id) == 3 * len(UNSTATED)

    async def test_a_case_without_such_declarations_is_not_drawn_to_find_out(self, session, monkeypatch):
        async def drawn(*_args, **_kwargs):
            raise AssertionError("the card was drawn on a case with nothing to ask")

        monkeypatch.setattr(readings, "_cards", drawn)
        case = await _case(session, "VAT-2026-10409")

        assert await readings.unstated_imports_view(session, case.id) is None


@pytest.mark.asyncio
class TestThroughTheRoutes:
    async def _with_unstated(self, case_id: str) -> None:
        async with SessionLocal() as handle:
            await _imports(handle, uuid.UUID(case_id), UNSTATED)
            await handle.commit()

    async def test_the_tab_carries_the_card(self, client, case_id):
        await self._with_unstated(case_id)

        got = await client.get(f"/api/cases/{case_id}/investigation/readings")

        assert got.status_code == 200, got.text
        body = got.json()
        card = body["unstated_imports"]
        assert card["number"] == readings.UNSTATED_IMPORTS_CODE
        assert card["numbered"] is False
        assert all(rule["numbered"] is True for rule in body["rules"])

    async def test_its_questions_are_served_by_its_code(self, client, case_id):
        await self._with_unstated(case_id)
        code = readings.UNSTATED_IMPORTS_CODE

        wordings = await client.get(f"/api/cases/{case_id}/investigation/readings/{code}/PR-BLK")
        groups = await client.get(f"/api/cases/{case_id}/investigation/readings/{code}/IMP-GOODS/groups")

        assert wordings.status_code == 200, wordings.text
        assert len(wordings.json()["wordings"]) == len(UNSTATED)
        assert groups.status_code == 200, groups.text

    async def test_a_case_without_them_has_no_card(self, client, case_id):
        got = await client.get(f"/api/cases/{case_id}/investigation/readings")
        assert got.json()["unstated_imports"] is None
