"""The corpus worked against the file, inside the round.

This capability was built, wired into the hypothesis flow, and never once ran -
nothing started a sweep but a manual endpoint no screen called. What is tested
here is the set of changes that make it affordable to run on every round, and
each of them is a property somebody could quietly lose:

    relevance is judged on the whole article, not two thirds of one
    the screener knows what the business does
    a verdict is re-asked only when what it rested on changed
    a rule that turns on a quantity reaches the engine instead of the floor
    a provision about bank narratives has bank narratives to be applied to

The one that matters most is the third. Without it this costs a full sweep on
every round, and a thing that expensive goes back behind a button.
"""

from datetime import date
from decimal import Decimal

from app.ai import sweep
from app.ai.sweep import Coverage, Examination, Holdings, Method, Verdict, reusable
from app.investigation.enums import DatasetKind as K

D = Decimal


def holdings(**kwargs) -> Holdings:
    base = dict(
        datasets=("PURCHASE_REGISTER",),
        fields_with_data={"PURCHASE_REGISTER": ("description", "amount_excl_vat")},
        row_counts={"PURCHASE_REGISTER": 412},
        period_start=date(2025, 1, 1),
        period_end=date(2025, 3, 31),
        activities=("41200",),
        trades_in="Building construction",
        checksums=("abc123",),
    )
    return Holdings(**{**base, **kwargs})


def verdict(kind: Verdict, fingerprint: str = "") -> Coverage:
    found = Coverage(
        citation_id="IR-Art-50", article_number=50, article_title="Input tax", document_code="IR"
    )
    found.verdict = kind
    found.fingerprint = fingerprint
    return found


class TestRelevanceIsJudgedOnTheWholeArticle:
    """Applicability was being decided from about two thirds of a provision.
    An article whose conditions sit in the part that was dropped got screened
    on its opening recitals, and the verdict was recorded as though the article
    had been read."""

    def test_an_article_longer_than_the_old_cut_arrives_whole(self):
        class Chunk:
            citation_id = "IR-Art-50"
            article_label = "50"
            article_number = 50
            article_title = "Deduction"
            document_code = "IR"
            # A marker that appears nowhere in the heading, so the count is the
            # body and not the body plus a letter of the title.
            text = "\u00a7" * 9_000

        text, truncated = sweep._article_text(Chunk())
        assert not truncated
        assert text.count("\u00a7") == 9_000

    def test_a_ceiling_remains_for_a_pathological_entry(self):
        """A guard against a corpus entry that turned out to be a chapter, not
        a budget for reading the law."""

        class Chunk:
            citation_id = "IR-Art-1"
            article_label = "1"
            article_number = 1
            article_title = "t"
            document_code = "IR"
            text = "\u00a7" * (sweep.ARTICLE_CEILING + 500)

        _, truncated = sweep._article_text(Chunk())
        assert truncated

    def test_the_ceiling_is_far_above_any_real_article(self):
        assert sweep.ARTICLE_CEILING > 30_000


class TestTheScreenerKnowsTheBusiness:
    """Screening was told which columns carried data and nothing about what the
    taxpayer does - so a provision on financial services was weighed against a
    construction company on the strength of its columns."""

    def test_it_is_told_the_registered_activity(self):
        assert "41200" in holdings().describe()

    def test_it_is_told_what_the_registers_appear_to_show(self):
        assert "Building construction" in holdings().describe()

    def test_what_the_business_does_comes_before_what_it_holds(self):
        described = holdings().describe()
        assert described.index("Building construction") < described.index("Documents held")

    def test_a_case_with_no_premise_says_so_rather_than_staying_silent(self):
        described = holdings(activities=(), trades_in="").describe()
        assert "not established" in described


class TestAVerdictIsReAskedOnlyWhenWhatItRestedOnChanged:
    def test_the_fingerprint_is_the_input_the_screener_saw(self):
        """Hashing what it was shown, rather than listing what a verdict
        depends on, means there is no list to forget to update."""
        assert holdings().fingerprint() == holdings().fingerprint()

    def test_a_replaced_file_changes_it_even_at_the_same_row_count(self):
        assert holdings().fingerprint() != holdings(checksums=("different",)).fingerprint()

    def test_a_new_document_changes_it(self):
        more = holdings(datasets=("PURCHASE_REGISTER", "TRIAL_BALANCE"), checksums=("abc123", "tb1"))
        assert holdings().fingerprint() != more.fingerprint()

    def test_a_changed_business_reading_changes_it(self):
        assert holdings().fingerprint() != holdings(trades_in="Something else").fingerprint()

    def test_an_article_that_imposes_nothing_is_never_asked_again(self):
        """It was judged on the article alone. No document anybody uploads
        later makes a definition testable."""
        assert reusable(verdict(Verdict.NO_OBLIGATION, "old"), "new")

    def test_an_untestable_verdict_is_re_asked_when_a_document_arrives(self):
        """The one that new evidence flips, and the whole reason reuse cannot
        simply cache everything."""
        assert not reusable(verdict(Verdict.NOT_TESTABLE, "old"), "new")

    def test_an_untestable_verdict_stands_while_the_file_is_the_same(self):
        assert reusable(verdict(Verdict.NOT_TESTABLE, "same"), "same")

    def test_a_testable_verdict_stands_while_the_file_is_the_same(self):
        assert reusable(verdict(Verdict.TESTABLE, "same"), "same")

    def test_a_verdict_with_nothing_recorded_is_re_asked(self):
        """A verdict cannot be carried forward when what it rested on is
        unknown, which is every row written before this was stored."""
        assert not reusable(verdict(Verdict.TESTABLE, ""), "same")

    def test_an_article_never_screened_is_screened(self):
        assert not reusable(None, "same")
        assert not reusable(verdict(Verdict.NOT_SCREENED, "same"), "same")


class TestAMeasurableRuleReachesTheEngine:
    """One line used to drop these. The comment above it said they were handed
    to the deterministic layer; they were handed nowhere."""

    def _plan(self, **kwargs) -> Examination:
        base = dict(
            method=Method.MEASURE,
            rule="Input tax above the threshold",
            dataset="PURCHASE_REGISTER",
            criteria="Purchases above 30,000",
            what_would_settle_it="The underlying invoices.",
        )
        return Examination(**{**base, **kwargs})

    def test_a_rule_called_measurable_with_no_measurement_says_so(self):
        plan = self._plan()
        assert not plan.measure

    def test_the_plan_carries_the_spec_the_engine_will_run(self):
        plan = self._plan(measure={"dataset": "PURCHASE_REGISTER", "shape": "SUM", "measure": "vat_charged"})
        assert plan.measure["shape"] == "SUM"

    def test_a_vat_column_is_what_is_at_stake_and_anything_else_is_not(self):
        """Summing VAT tells you the tax at risk. Summing consideration does
        not, and guessing the tax effect from it would be arithmetic nobody
        asked for."""
        from app.probes.spec import ProbeField as F

        assert F.VAT_CHARGED in sweep._TAX_COLUMNS
        assert F.IMPORT_VAT in sweep._TAX_COLUMNS
        assert F.AMOUNT_EXCL_VAT not in sweep._TAX_COLUMNS


class TestRegulatoryReviewLooksPastTheTwoRegisters:
    def test_every_document_that_carries_text_can_be_read(self):
        assert set(sweep._DATASETS) >= {
            K.SALES_REGISTER.value,
            K.PURCHASE_REGISTER.value,
            K.BANK_STATEMENT.value,
            K.CUSTOMS_IMPORT.value,
            K.CUSTOMS_EXPORT.value,
            K.TRIAL_BALANCE.value,
        }

    def test_a_bank_narrative_reads_as_a_line(self):
        """The line a statement carries is what tells a customer receipt from a
        transfer between the taxpayer's own accounts."""

        class Row:
            id = "r1"
            row_number = 4
            description = "  Transfer to own account  "
            counterparty_ref = "ACC-9"

        line = sweep._from_bank(Row())
        assert line.description == "Transfer to own account"
        assert line.ref == "row 4"

    def test_a_customs_description_reads_as_a_line(self):
        class Row:
            id = "r1"
            row_number = 2
            description = "Industrial machinery"
            trader_name = "Acme"
            declaration_number = "BAY-1"
            provisional_number = None

        line = sweep._from_customs(Row())
        assert line.ref == "BAY-1"
        assert line.counterparty == "Acme"

    def test_an_account_name_reads_as_a_line_under_its_code(self):
        class Row:
            id = "r1"
            row_number = 3
            account_name = "Entertainment expenses"
            gl_account_code = "6400"

        line = sweep._from_ledger(Row())
        assert line.ref == "6400"
        assert line.description == "Entertainment expenses"

    def test_every_readable_document_knows_how_to_read_a_row(self):
        for kind, (model, read) in sweep._READABLE.items():
            assert model is not None, kind
            assert callable(read), kind


class TestIndependentWorkRunsTogether:
    async def test_it_waits_on_everything_once_rather_than_one_at_a_time(self):
        import asyncio

        order: list[str] = []

        async def job(name: str, delay: float):
            await asyncio.sleep(delay)
            order.append(name)
            return name

        # Slowest first. Sequential execution would finish in that order.
        got = await sweep._in_parallel([job("slow", 0.03), job("fast", 0.001)])
        assert got == ["slow", "fast"], "results keep their positions"
        assert order == ["fast", "slow"], "but they ran at the same time"

    async def test_nothing_to_do_is_not_an_error(self):
        assert await sweep._in_parallel([]) == []

    def test_the_number_in_flight_is_bounded(self):
        """The work is embarrassingly parallel and a platform is not."""
        assert 1 < sweep.CONCURRENCY <= 12
