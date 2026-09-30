"""Rule 15's populations are the article's paragraphs, and its exceptions are named.

Three defects, and they compound. The seven limbs were transcribed, asked about
and stored - and then discarded at the last step, because the grouper was handed
the question that asks whether a line engages Article 50 at all, which declares
no limbs, rather than the one that places it under a paragraph. Every line the
second reading placed under (a) to (g) collapsed into one heading reading "Worth
looking at".

The article's own exceptions were not declared anywhere on the question either -
not the chapeau's re-supply relief, not the statutory obligation in (b) and (c),
not the definition of a restricted vehicle in (d) to (f). What was declared were
two facts that say Article 50 never reached the line: it is raw materials, or it
is not consideration for a supply at all.

So every excluded line landed under "Reached by the criteria, but an exception
applies" - a heading that says an exception rescued it, on a group the screen
treats as decidable. On a real register that offered to confirm a finding over
SAR 1,468,141.86 of raw materials and utilities. Not a missed finding; a
manufactured one.
"""

from decimal import Decimal
from uuid import uuid4

import pytest

from app.ai.criteria import Label
from app.domain import article_50
from app.investigation import reading_groups as rg
from app.investigation.deductibility import (
    DEDUCTIBILITY_QUESTION,
    LIMB_QUESTION,
    NOT_REACHED_BUSINESS_INPUT,
    NOT_REACHED_LABELS,
    NOT_REACHED_NOT_A_SUPPLY,
)
from app.investigation.receipts import Reading

D = Decimal


def _read(*, limb: str = "", excluded: str = "", label: Label = Label.ENGAGES) -> Reading:
    return Reading(
        wording="w",
        key=f"k{limb}{excluded}{label}",
        label=label,
        reason="",
        engaged_under=limb,
        disqualifier=excluded,
    )


def _member(amount: str = "1000.00", tax: str = "150.00") -> rg.Member:
    return rg.Member(
        row_id=uuid4(),
        source_kind="REGISTER_ROW",
        reference="INV-1",
        occurred_on=None,
        counterparty="",
        description="a line",
        amount=D(amount),
        tax=D(tax),
    )


def _assemble(pairs) -> list[rg.Group]:
    """The groups as the screen assembles them for rule 15."""
    return rg.assemble(
        DEDUCTIBILITY_QUESTION,
        pairs,
        limbs=LIMB_QUESTION.limb_keys,
        order=article_50.order_of,
        exclusions=NOT_REACHED_LABELS,
    )


def _one(reading) -> rg.Group:
    return _assemble([(_member(), reading)])[0]


class TestTheSevenLimbsAreTheGroups:
    """The defect that made the screen useless, stated as the grouping it broke."""

    @pytest.mark.parametrize("limb", article_50.LIMBS, ids=lambda limb: limb.paragraph)
    def test_a_line_placed_under_a_paragraph_is_grouped_under_it(self, limb):
        found = _one(_read(limb=limb.key))
        assert found.key == limb.key
        assert found.label == limb.label
        assert found.kind is rg.Kind.ENGAGED

    def test_and_the_grouping_carries_the_paragraph_it_cites(self, limb=None):
        """The citation is the limb's, down to the letter. A catering line citing
        50(1)(d) is a provision that does not reach it."""
        found = _one(_read(limb="A50_HOSPITALITY"))
        assert found.citation == "Implementing Regulations, Article 50(1)(b)"

    def test_and_the_exception_that_would_empty_it(self):
        """A heading with a count beside it reads as a finding unless something
        on it says otherwise. (b) is emptied by a statutory obligation to feed
        staff at the workplace, and the card says so before the auditor acts."""
        found = _one(_read(limb="A50_HOSPITALITY"))
        assert "obliges the taxable person" in found.exception

    def test_a_line_that_engages_and_was_placed_nowhere_is_not_a_limb(self):
        """It exists to be chosen. A line flagged with no paragraph established is
        a gap somebody can close by looking, and filing it under the nearest limb
        would cite a provision nobody established."""
        found = _one(_read())
        assert found.key == article_50.UNPLACED
        assert found.kind is rg.Kind.ENGAGED
        assert found.citation == ""

    def test_without_the_limbs_every_paragraph_collapses_into_one_heading(self):
        """The defect itself, pinned. Grouping against the question that asks
        whether a line engages - which declares no limbs, deliberately, because
        bundling the two questions is what stopped any reply arriving - throws
        away every placement the second reading made."""
        pairs = [(_member(), _read(limb=limb.key)) for limb in article_50.LIMBS]
        collapsed = rg.assemble(DEDUCTIBILITY_QUESTION, pairs)
        assert [g.key for g in collapsed] == [rg.ENGAGED]
        assert collapsed[0].total == len(article_50.LIMBS)

        placed = _assemble(pairs)
        assert [g.key for g in placed] == [limb.key for limb in article_50.LIMBS]


class TestTheArticlesOwnOrder:
    def test_the_limbs_read_down_the_screen_as_the_article_states_them(self):
        """Not largest-first. These headings are a provision's paragraphs, and an
        auditor checking the screen against the law reads (a) to (g)."""
        pairs = [
            (_member(amount="1.00", tax="0.15"), _read(limb="A50_NON_BUSINESS")),
            (_member(amount="900000.00", tax="135000.00"), _read(limb="A50_HOSPITALITY")),
            (_member(amount="50.00", tax="7.50"), _read(limb="A50_ENTERTAINMENT")),
        ]
        assert [g.key for g in _assemble(pairs)] == [
            "A50_ENTERTAINMENT",
            "A50_HOSPITALITY",
            "A50_NON_BUSINESS",
        ]

    def test_and_worst_first_still_orders_a_question_with_no_order_of_its_own(self):
        """The default is unchanged. Headings that are populations rather than
        provisions have no sequence to read them in, so the biggest goes first."""
        pairs = [
            (_member(amount="1.00", tax="0.15"), _read(limb="A50_ENTERTAINMENT")),
            (_member(amount="900000.00", tax="135000.00"), _read(limb="A50_NON_BUSINESS")),
        ]
        unordered = rg.assemble(DEDUCTIBILITY_QUESTION, pairs, limbs=LIMB_QUESTION.limb_keys)
        assert [g.key for g in unordered] == ["A50_NON_BUSINESS", "A50_ENTERTAINMENT"]

    def test_what_the_article_does_not_state_sorts_after_what_it_does(self):
        """The (g) kinds, the residuals and whatever a later question introduces
        are not provisions and must not be interleaved with provisions."""
        stated = [article_50.order_of(key) for key in article_50.keys()]
        assert max(stated) < article_50.order_of("A50G_GIFTS")
        assert max(stated) < article_50.order_of(NOT_REACHED_BUSINESS_INPUT)


class TestTheExceptionsAreTheArticlesOwn:
    """Grouped by exception, because the exception is what the auditor asks for.

    One heading of "an exception applies" is one letter that has to ask for three
    different documents. Named, it is three letters, each asking for the one
    thing that would settle it.
    """

    @pytest.mark.parametrize("given", article_50.RELIEFS, ids=lambda g: g.key)
    def test_each_relief_is_its_own_population(self, given):
        found = _one(_read(excluded=given.key, label=Label.EXCLUDED))
        assert found.key == given.key
        assert found.kind is rg.Kind.RESCUED
        assert rg.decidable(found.kind), "the auditor asks the taxpayer about it"

    def test_a_relief_that_answers_only_some_limbs_says_which(self):
        """A statutory obligation is no defence against a vehicle purchase, and a
        heading that did not say so would offer the taxpayer an argument the
        article does not give them."""
        found = _one(_read(excluded="A50X_STATUTORY", label=Label.EXCLUDED))
        assert "(b), (c) only" in found.label

        vehicles = _one(_read(excluded="A50X_NOT_RESTRICTED", label=Label.EXCLUDED))
        assert "(d), (e), (f) only" in vehicles.label

    def test_and_the_chapeau_s_relief_says_nothing_of_the_sort(self):
        """Re-supply qualifies every limb, so naming which would be wrong."""
        found = _one(_read(excluded="A50X_RESUPPLY", label=Label.EXCLUDED))
        assert "only" not in found.label

    def test_a_relief_cites_the_article_and_never_a_paragraph_of_its_own(self):
        """Article 50 states its reliefs inside the paragraphs they qualify. A
        relief with a paragraph letter beside it would be citing a provision it
        does not have."""
        found = _one(_read(excluded="A50X_RESUPPLY", label=Label.EXCLUDED))
        assert found.citation == "Implementing Regulations, Article 50"

    def test_a_relief_offers_no_exception_of_its_own(self):
        """It is the exception. A heading answering "what would take this back
        out" with itself would read as a population rescued twice."""
        found = _one(_read(excluded="A50X_RESUPPLY", label=Label.EXCLUDED))
        assert found.exception == ""


class TestWhatTheArticleNeverReached:
    """The 1.47M, and where it belongs.

    Raw materials are not expenditure an exception rescued. They are not the kind
    of expenditure Article 50 is about, and there is nothing for the auditor to
    put to the taxpayer.
    """

    @pytest.mark.parametrize("key", [NOT_REACHED_BUSINESS_INPUT, NOT_REACHED_NOT_A_SUPPLY])
    def test_it_is_counted_and_never_decidable(self, key):
        found = _one(_read(excluded=key, label=Label.EXCLUDED))
        assert found.key == key
        assert found.kind is rg.Kind.ORDINARY
        assert not rg.decidable(found.kind), "there is no finding to confirm over raw materials"

    @pytest.mark.parametrize("key", [NOT_REACHED_BUSINESS_INPUT, NOT_REACHED_NOT_A_SUPPLY])
    def test_and_it_is_named_rather_than_shown_as_its_key(self, key):
        assert _one(_read(excluded=key, label=Label.EXCLUDED)).label == NOT_REACHED_LABELS[key]

    def test_neither_is_filed_among_the_article_s_own(self):
        """A line that is raw materials was not rescued by a provision. Filing the
        two together puts a population with nothing to argue about under a heading
        that says there is an argument."""
        assert NOT_REACHED_BUSINESS_INPUT not in article_50.relief_keys()
        assert NOT_REACHED_NOT_A_SUPPLY not in article_50.relief_keys()


class TestAnExclusionNobodyNamed:
    """The readings already stored, which came back excluded under no name.

    They cannot be re-read without asking a model about every wording again, so
    what matters is where they land now - and it must not be a heading that says
    an exception applies, because none was established.
    """

    def test_it_is_its_own_population_rather_than_an_exception_applying(self):
        found = _one(_read(label=Label.EXCLUDED))
        assert found.key == rg.EXCLUDED_UNNAMED
        assert found.label == "Taken out, and no stated exception was named"

    def test_and_nothing_can_be_confirmed_over_it(self):
        """The whole defect this exists for: a finding offered over a population
        whose defence nobody identified."""
        found = _one(_read(label=Label.EXCLUDED))
        assert found.kind is rg.Kind.ORDINARY
        assert not rg.decidable(found.kind)

    def test_a_question_naming_no_exceptions_still_says_an_exception_applies(self):
        """Where none are declared, an exclusion has nothing to be placed under
        and "an exception applies" is the whole answer. The distinction only
        exists once the question offers names and the reading used none."""
        from app.investigation.coherence import COHERENCE_QUESTION

        assert COHERENCE_QUESTION.keys == ()
        found = rg.assemble(COHERENCE_QUESTION, [(_member(), _read(label=Label.EXCLUDED))])[0]
        assert found.key == rg.RESCUED
        assert found.kind is rg.Kind.RESCUED


class TestTheWholeScreen:
    def test_a_register_reads_in_the_order_the_work_is_done(self):
        """Limbs in the article's order, then what nobody settled, then the
        arguments, then what the article never reached. Act on this, chase this,
        argue this, this is clean."""
        pairs = [
            (_member(), _read(limb="A50_HOSPITALITY")),
            (_member(), _read(limb="A50_VEHICLE_FUEL")),
            (_member(), _read()),
            (_member(), _read(label=Label.UNCLEAR)),
            (_member(), _read(excluded="A50X_RESUPPLY", label=Label.EXCLUDED)),
            (_member(), _read(excluded=NOT_REACHED_BUSINESS_INPUT, label=Label.EXCLUDED)),
            (_member(), None),
        ]
        assert [g.key for g in _assemble(pairs)] == [
            "A50_HOSPITALITY",
            "A50_VEHICLE_FUEL",
            article_50.UNPLACED,
            rg.UNCLEAR,
            rg.UNREAD,
            "A50X_RESUPPLY",
            NOT_REACHED_BUSINESS_INPUT,
        ]

    def test_only_the_limbs_and_the_reliefs_can_be_decided_about(self):
        """Everything else is counted and left alone: nothing to confirm about a
        line the article never reached, and nothing to do about one nobody read
        except read it."""
        pairs = [
            (_member(), _read(limb="A50_HOSPITALITY")),
            (_member(), _read(excluded="A50X_RESUPPLY", label=Label.EXCLUDED)),
            (_member(), _read(excluded=NOT_REACHED_BUSINESS_INPUT, label=Label.EXCLUDED)),
            (_member(), _read(label=Label.EXCLUDED)),
            (_member(), _read(label=Label.UNCLEAR)),
            (_member(), None),
        ]
        decidable = {g.key for g in _assemble(pairs) if rg.decidable(g.kind)}
        assert decidable == {"A50_HOSPITALITY", "A50X_RESUPPLY"}
