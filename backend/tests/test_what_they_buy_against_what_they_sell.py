"""Rules 16, 24 and 26: three more readings, and what each is allowed to claim.

Rule 15 asked one question of the purchase register and the platform stopped
there. The schedule does not: rule 16 asks whether what a taxpayer buys is what
a business selling those things would buy, and rules 24 and 26 ask both of
those about imported goods.

Three things this file is about.

**Rule 16 is a different question from rule 15, asked of the same words.** A
fire-alarm system is not restricted expenditure and is entirely coherent for a
school. A subcontract for building work is not restricted either, and on a
school's register it is the line worth asking about. One reading answering both
would settle each with the other's verdict, so they are filed under different
keys.

**It cannot be answered without the sales.** "Consistent with the nature of its
supplies" asks a reader to compare a purchase against supplies they have not
been shown. A reader asked to apply a test against a fact nobody gave them can
only answer by ignoring it - which is how seventy deposits whose own words said
"internal transfer" came back as consideration for a supply.

**And rules 24 and 26 are split by what the file states, not by what the goods
were.** A declaration on which the border collected tax is under rule 24; one
cleared with the tax deferred is under rule 26; one stating no VAT figure at
all is under neither, because the file has not said. That is the same test the
reconciliation bridge already applies, so the two cannot disagree about which
rule covers which declaration.
"""

import uuid
from datetime import date
from decimal import Decimal

import pytest

from app.domain.documents import DocumentKind
from app.investigation import coherence, deductibility, populations, readings
from app.investigation.enums import DatasetKind, ParseStatus
from app.investigation.models import CustomsDeclarationLine, Dataset, RegisterRow
from app.investigation.questions import COHERENCE_QUESTION_KEY, DEDUCTIBILITY_QUESTION_KEY
from app.models import AuditCase, CaseDocument, Taxpayer

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


# ------------------------------------------------------------ the catalogue
class TestTheScheduleIsCoveredWhereItCanBe:
    def test_the_five_rules_settled_by_reading(self):
        assert [rule.number for rule in readings.rules()] == ["15", "16", "22", "24", "26"]

    def test_each_takes_its_words_from_the_schedule(self):
        """Not a copy that can drift from it."""
        from app.domain import rule_schedule

        for rule in readings.rules():
            source = rule_schedule.row(rule.number)
            assert rule.rule_text == source.rule
            assert rule.action == source.action
            assert rule.reference == source.reference

    def test_rule_sixteen_cites_article_49(self):
        rule = next(r for r in readings.rules() if r.number == "16")
        assert rule.article == "Article 49"

    def test_the_import_rules_cite_both_articles(self):
        """The schedule names two, and both consequences follow from them: 50
        blocks the input tax, 49 raises an observation."""
        for number in ("24", "26"):
            rule = next(r for r in readings.rules() if r.number == number)
            assert rule.article == "Articles 50 and 49"

    def test_the_import_rules_ask_every_question_separately(self):
        """One button for several would have an auditor settle them at once,
        and they have different answers and different outcomes.

        Three now. The two the rule states - Article 50 blocks the input tax on
        what it reaches, Article 49 raises an observation where the purchases do
        not reflect the sales - and a third that is about tax at all: what the
        goods *were*, which is what the comparisons against the books need and
        the declaration does not state.
        """
        from app.investigation.questions import GOODS_QUESTION_KEY

        for number in ("24", "26"):
            rule = next(r for r in readings.rules() if r.number == number)
            assert [q.key for q in rule.questions] == [
                DEDUCTIBILITY_QUESTION_KEY,
                COHERENCE_QUESTION_KEY,
                GOODS_QUESTION_KEY,
            ]

    def test_the_two_import_rules_read_different_rows(self):
        """Same questions, different declarations. A shared population would
        put every import under both rules and double what either reports."""
        paid = next(r for r in readings.rules() if r.number == "24")
        deferred = next(r for r in readings.rules() if r.number == "26")
        assert {q.population.key for q in paid.questions} == {"IMPORTS_VAT_PAID"}
        assert {q.population.key for q in deferred.questions} == {"IMPORTS_VAT_DEFERRED"}

    def test_a_rule_that_reads_only_part_of_itself_says_so(self):
        """Rule 16 states three tests in one sentence and only one is a
        reading. A card that looked settled while two of three were never
        tested is the false pass one level up."""
        rule = next(r for r in readings.rules() if r.number == "16")
        assert rule.caveat
        assert "ratio" in rule.caveat.lower()

    def test_the_import_rules_say_what_decides_the_split(self):
        for number in ("24", "26"):
            rule = next(r for r in readings.rules() if r.number == number)
            assert "collected tax" in rule.caveat
            assert "neither" in rule.caveat

    def test_every_question_offers_a_way_to_say_it_could_not_be_told(self):
        """Rule 1's other half. A vocabulary that cannot declare itself
        incomplete reports a false pass."""
        for rule in readings.rules():
            for question in rule.questions:
                assert "UNCLEAR" in {a.value for a in question.answers}

    def test_rule_sixteen_promises_an_observation_and_not_a_disallowance(self):
        """Article 49 raises an observation. An answer whose effect said
        anything about disallowing input tax would promise a consequence the
        article does not carry."""
        rule = next(r for r in readings.rules() if r.number == "16")
        effects = " ".join(a.effect for a in rule.questions[0].answers).lower()
        assert "observation" in effects
        assert "nothing is disallowed" in effects

    def test_one_question_can_belong_to_several_rules(self):
        """Filed by question, not by rule: a wording agreed under rule 15 is
        agreed for rule 24 too, which is the point of one reading per wording."""
        assert {r.number for r in readings.rules_for(DEDUCTIBILITY_QUESTION_KEY)} == {
            "15",
            "24",
            "26",
        }
        assert {r.number for r in readings.rules_for(COHERENCE_QUESTION_KEY)} == {
            "16",
            "24",
            "26",
        }


# -------------------------------------------------------- the two questions
class TestRuleSixteenAsksSomethingRuleFifteenDoesNot:
    def test_they_are_filed_under_different_keys(self):
        assert COHERENCE_QUESTION_KEY != DEDUCTIBILITY_QUESTION_KEY

    def test_and_ask_different_things(self):
        assert coherence.COHERENCE_QUESTION.criteria != deductibility.DEDUCTIBILITY_QUESTION.criteria

    def test_the_coherence_question_is_asked_positively(self):
        """Not "is this one of these categories". A list of categories would be
        a list of the answers we happened to think of, and the line that does
        not fit one comes back clean."""
        criteria = coherence.COHERENCE_QUESTION.criteria.lower()
        assert "would have to ask about" in criteria

    def test_an_ordinary_overhead_is_disqualified(self):
        """Rent, insurance and cleaning say nothing about what a business
        sells. Without this every register reports its own overheads as
        incoherent, which is a page of findings about nothing."""
        facts = " ".join(f.fact for f in coherence.COHERENCE_QUESTION.exceptions).lower()
        assert "utilities" in facts
        assert "insurance" in facts

    def test_it_names_no_taxpayer_sector_or_language(self):
        text = (
            coherence.COHERENCE_QUESTION.obligation
            + coherence.COHERENCE_QUESTION.criteria
            + " ".join(f.fact for f in coherence.COHERENCE_QUESTION.exceptions)
        ).lower()
        for word in ("school", "arabic", "kindergarten", "tuition"):
            assert word not in text


class TestTheQuestionCarriesWhatTheTaxpayerActuallySells:
    def test_nothing_established_where_nothing_is_known(self):
        """An absent list is not an empty one. The classifier is told a line
        turning on an unestablished fact is UNCLEAR, so a case with no sales
        register reports what it could not place rather than a page of
        confident findings drawn from a comparison nobody could make."""
        assert coherence.question_for().established == ()

    def test_the_registered_activity_is_carried(self):
        asked = coherence.question_for(["85210 - General secondary education"])
        assert any("85210" in fact for fact in asked.established)

    def test_and_what_the_register_shows_them_selling(self):
        """The registration code can be years stale and is often a number
        nobody reads. The sales register is what the rule actually names."""
        asked = coherence.question_for([], ["Tuition fees term 2", "Bus subscription"])
        assert any("Tuition fees term 2" in fact for fact in asked.established)

    def test_a_sample_declares_itself_a_sample(self):
        """Rule 1 with the vocabulary on the other side of the question. A
        closed list presented as the whole of what a taxpayer sells would have
        the reader call every unlisted purchase incoherent."""
        asked = coherence.question_for([], ["Tuition fees"], shown=1, total=57)
        said = " ".join(asked.established)
        assert "sample" in said
        assert "57" in said

    def test_a_complete_list_does_not_call_itself_a_sample(self):
        asked = coherence.question_for([], ["Tuition fees"], shown=1, total=1)
        assert "sample" not in " ".join(asked.established)

    def test_the_label_never_moves_with_the_facts(self):
        """It is the storage key. A reading keyed on a list that grows every
        time a sales register is attached would lose every answer already
        given."""
        assert coherence.question_for().label == COHERENCE_QUESTION_KEY
        assert coherence.question_for(["a"], ["b"], 1, 9).label == COHERENCE_QUESTION_KEY


# ------------------------------------------------------- the import regimes
def _line(vat) -> CustomsDeclarationLine:
    return CustomsDeclarationLine(
        row_number=1, description="steel coil", import_vat=vat, customs_value=Decimal("100.00")
    )


class TestWhichRuleCoversWhichDeclaration:
    def test_the_border_collected_tax_so_it_is_rule_24(self):
        assert populations.IMPORTS_VAT_PAID.belongs(_line(Decimal("15.00"))) is True
        assert populations.IMPORTS_VAT_DEFERRED.belongs(_line(Decimal("15.00"))) is False

    def test_the_border_collected_nothing_so_it_is_rule_26(self):
        assert populations.IMPORTS_VAT_DEFERRED.belongs(_line(Decimal("0.00"))) is True
        assert populations.IMPORTS_VAT_PAID.belongs(_line(Decimal("0.00"))) is False

    def test_a_declaration_stating_no_figure_is_under_neither(self):
        """The file has not said. A blank silently read as a nil would move
        value into the deferred regime and put it under a rule the taxpayer
        never engaged."""
        assert populations.IMPORTS_VAT_PAID.belongs(_line(None)) is False
        assert populations.IMPORTS_VAT_DEFERRED.belongs(_line(None)) is False

    def test_the_split_is_the_one_the_bridge_already_uses(self):
        """Two rules for which declarations are under which regime would be two
        answers an auditor cannot reconcile.

        Asked of the bridge itself rather than of a restatement of it. The old
        version of this test checked only that the bridge's function existed,
        and the two drifted apart the day the bridge learned that nothing
        collected is a deferral only where something was due: a declaration
        due nothing was rule 26's to the readings and nobody's to box 9."""
        from app.rules.recon_bridges import _regimes
        from tests.spec_fixtures import declaration, import_register

        cases = (
            (Decimal("15.00"), None),
            (Decimal("0.00"), None),
            (Decimal("0.00"), Decimal("81127.13")),
            (Decimal("0.00"), Decimal("0.00")),
            (None, None),
        )
        for vat, due in cases:
            row = CustomsDeclarationLine(
                row_number=1,
                description="steel coil",
                import_vat=vat,
                expected_vat=due,
                customs_value=Decimal("100.00"),
            )
            view = declaration("D-1", import_vat=vat, expected_vat=due, customs_value=Decimal("100.00"))
            paid, deferred = _regimes(import_register([view]))
            assert populations.IMPORTS_VAT_PAID.belongs(row) == (paid.lines == 1), (vat, due)
            assert populations.IMPORTS_VAT_DEFERRED.belongs(row) == (deferred.lines == 1), (vat, due)

    def test_a_declaration_due_nothing_is_under_neither(self):
        row = CustomsDeclarationLine(
            row_number=1, description="steel coil", import_vat=Decimal("0.00"), expected_vat=Decimal("0.00")
        )
        assert not populations.IMPORTS_VAT_PAID.belongs(row)
        assert not populations.IMPORTS_VAT_DEFERRED.belongs(row)

    def test_a_customs_line_states_its_value_and_the_tax_collected(self):
        money = populations.IMPORTS_VAT_PAID.money([_line(Decimal("15.00"))])
        assert money.amount == Decimal("100.00")
        assert money.tax == Decimal("15.00")

    def test_duty_is_not_summed_into_either(self):
        """The border assesses it on top of the value, and whether the taxpayer
        put the bare value or the assessed base in the box is a property of how
        they complete the form."""
        line = _line(Decimal("15.00"))
        line.customs_duty = Decimal("40.00")
        money = populations.IMPORTS_VAT_PAID.money([line])
        assert money.amount == Decimal("100.00")
        assert money.tax == Decimal("15.00")


# ------------------------------------------------------------- on a case
async def _case(session, number: str) -> AuditCase:
    taxpayer = Taxpayer(
        name="Any Taxpayer",
        tin="3002223334",
        vat_number="300222333400003",
        contact_phone="+966500000005",
        contact_address="Riyadh",
        email="finance@example.test",
    )
    session.add(taxpayer)
    await session.flush()
    case = AuditCase(
        case_number=number,
        taxpayer_id=taxpayer.id,
        creation_reason="Rules 16, 24 and 26",
        tax_period_from=date(2025, 4, 1),
        tax_period_to=date(2025, 6, 30),
        audit_manager="B. Manager",
        audit_supervisor="C. Supervisor",
        audit_officer="A. Officer",
    )
    session.add(case)
    await session.flush()
    return case


async def _dataset(session, case, kind: DatasetKind, document: DocumentKind) -> Dataset:
    doc = CaseDocument(
        case_id=case.id,
        document_kind=document,
        filename="file.xlsx",
        content_type=XLSX,
        size_bytes=1024,
        sha256=uuid.uuid4().hex,
        data=b"not a real workbook",
    )
    session.add(doc)
    await session.flush()
    dataset = Dataset(
        case_id=case.id,
        document_id=doc.id,
        kind=kind,
        version=1,
        checksum=uuid.uuid4().hex,
        parse_status=ParseStatus.PARSED,
        is_current=True,
    )
    session.add(dataset)
    await session.flush()
    return dataset


async def _imports(session, case, vats: list) -> None:
    dataset = await _dataset(session, case, DatasetKind.CUSTOMS_IMPORT, DocumentKind.CUSTOMS_IMPORT)
    session.add_all(
        [
            CustomsDeclarationLine(
                dataset_id=dataset.id,
                row_number=index + 1,
                description=f"consignment {index + 1}",
                customs_value=Decimal("1000.00"),
                import_vat=vat,
            )
            for index, vat in enumerate(vats)
        ]
    )
    await session.flush()


@pytest.mark.asyncio
class TestTheRowsEachRuleActuallyReads:
    async def test_the_regimes_take_their_own_declarations(self, session):
        case = await _case(session, "VAT-2026-09970")
        await _imports(session, case, [Decimal("15.00"), Decimal("0.00"), None])

        paid = await populations.rows_of(session, case.id, populations.IMPORTS_VAT_PAID)
        deferred = await populations.rows_of(session, case.id, populations.IMPORTS_VAT_DEFERRED)
        assert len(paid) == 1
        assert len(deferred) == 1

    async def test_the_unstated_declaration_reaches_neither(self, session):
        """Counted apart rather than folded into the larger group."""
        case = await _case(session, "VAT-2026-09971")
        await _imports(session, case, [Decimal("15.00"), Decimal("0.00"), None])

        paid = await populations.rows_of(session, case.id, populations.IMPORTS_VAT_PAID)
        deferred = await populations.rows_of(session, case.id, populations.IMPORTS_VAT_DEFERRED)
        assert "consignment 3" not in {row.description for row in paid + deferred}

    async def test_a_case_with_no_imports_reads_nothing(self, session):
        case = await _case(session, "VAT-2026-09972")
        assert await populations.rows_of(session, case.id, populations.IMPORTS_VAT_PAID) == []

    async def test_the_coherence_question_is_built_from_this_case_s_sales(self, session):
        case = await _case(session, "VAT-2026-09973")
        dataset = await _dataset(session, case, DatasetKind.SALES_REGISTER, DocumentKind.SALES_REGISTER)
        session.add_all(
            [
                RegisterRow(
                    dataset_id=dataset.id,
                    row_number=1,
                    description="رسوم دراسية الفصل الثاني",
                    amount_excl_vat=Decimal("500000.00"),
                    vat_charged=Decimal("0.00"),
                ),
                RegisterRow(
                    dataset_id=dataset.id,
                    row_number=2,
                    description="اشتراك النقل المدرسي",
                    amount_excl_vat=Decimal("20000.00"),
                    vat_charged=Decimal("3000.00"),
                ),
            ]
        )
        await session.flush()

        asked = await coherence.asked_of(session, case.id)
        said = " ".join(asked.established)
        assert "رسوم دراسية الفصل الثاني" in said
        # Largest first, because what a business mostly sells is what makes a
        # purchase coherent or not.
        assert said.index("رسوم دراسية") < said.index("اشتراك النقل")

    async def test_no_sales_register_establishes_nothing(self, session):
        case = await _case(session, "VAT-2026-09974")
        asked = await coherence.asked_of(session, case.id)
        assert asked.established == ()


@pytest.mark.asyncio
class TestTheScreenAndTheRoutes:
    async def test_every_rule_reaches_the_screen(self, client, case_id):
        got = await client.get(f"/api/cases/{case_id}/investigation/readings")
        assert got.status_code == 200
        assert [rule["number"] for rule in got.json()["rules"]] == ["15", "16", "22", "24", "26"]

    async def test_a_rule_that_asks_more_than_once_carries_each_question(self, client, case_id):
        got = await client.get(f"/api/cases/{case_id}/investigation/readings")
        rules = {rule["number"]: rule for rule in got.json()["rules"]}
        assert len(rules["24"]["questions"]) == 3
        # Two on rule 15: one question, put to the purchase register and to the
        # chart of accounts. The books name places the money landed that no
        # register lists, and an account called "gifts to customers" answers
        # the Article 50 question as directly as any purchase line does.
        assert len(rules["15"]["questions"]) == 2
        assert {asking["population_key"] for asking in rules["15"]["questions"]} == {
            "PURCHASES",
            "LEDGER_ACCOUNTS",
        }

    async def test_each_question_names_the_rows_it_reads(self, client, case_id):
        got = await client.get(f"/api/cases/{case_id}/investigation/readings")
        rules = {rule["number"]: rule for rule in got.json()["rules"]}
        assert "border collected tax" in rules["24"]["questions"][0]["population"]
        assert "deferred" in rules["26"]["questions"][0]["population"]

    async def test_a_case_with_no_imports_says_which_document_would_buy_them(self, client, case_id):
        got = await client.get(f"/api/cases/{case_id}/investigation/readings")
        rules = {rule["number"]: rule for rule in got.json()["rules"]}
        for question in rules["24"]["questions"]:
            assert question["available"] is False
            assert "import declarations" in question["unavailable_reason"].lower()

    async def test_the_wordings_route_answers_for_each_rule(self, client, case_id):
        for number, key in (("15", "PR-BLK"), ("16", "RULE-16"), ("24", "PR-BLK")):
            got = await client.get(f"/api/cases/{case_id}/investigation/readings/{number}/{key}")
            assert got.status_code == 200, f"{number}/{key}: {got.text}"
            assert got.json()["wordings"] == []

    async def test_a_rule_that_does_not_ask_that_question_is_a_404(self, client, case_id):
        got = await client.get(f"/api/cases/{case_id}/investigation/readings/15/RULE-22")
        assert got.status_code == 404

    async def test_a_question_with_its_own_service_is_not_on_this_route(self, client, case_id):
        """Rule 22's deposits carry accounts and a band the generic runner
        knows nothing about, so it keeps its own screen."""
        got = await client.get(f"/api/cases/{case_id}/investigation/readings/22/RULE-22")
        assert got.status_code == 404

    async def test_an_unknown_rule_is_a_404(self, client, case_id):
        got = await client.get(f"/api/cases/{case_id}/investigation/readings/99/PR-BLK")
        assert got.status_code == 404

    async def test_the_readings_view_calls_no_model(self, client, case_id, monkeypatch):
        import app.llm.service as llm_service

        async def refuse(*args, **kwargs):  # pragma: no cover - must not run
            raise AssertionError("the readings catalogue reached a model")

        monkeypatch.setattr(llm_service.LLMService, "complete", refuse)
        assert (await client.get(f"/api/cases/{case_id}/investigation/readings")).status_code == 200
