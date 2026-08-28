"""Structure read out of a narrative, in whatever language it was written.

The distinction this module rests on: "60%" is sixty per cent everywhere, and
extracting it is parsing. Whether a purchase is hospitality is not, and no
amount of vocabulary makes it so - which is why the closed list of eight
English words that used to attempt it matched nothing on an Arabic register
and reported a pass.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.rules.narrative import Signals, extract


class TestPercentages:
    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("First instalment 60% of the contract", [Decimal("60")]),
            ("الدفعة الأولى 60% من أعمال المستودع", [Decimal("60")]),
            ("40 % of the total", [Decimal("40")]),
            ("split 60% / 40%", [Decimal("60"), Decimal("40")]),
            ("12.5% retention", [Decimal("12.5")]),
        ],
    )
    def test_it_reads_a_percentage_in_any_language(self, text, expected):
        assert list(extract(text).percentages) == expected

    def test_a_percentage_out_of_range_is_not_one(self):
        """A VAT rate of 15% is a percentage; an invoice numbered 150% is not."""
        assert extract("reference 150%").percentages == ()
        assert extract("0% rated").percentages == ()

    def test_arabic_numerals_are_read(self):
        assert list(extract("الدفعة ٦٠%").percentages) == [Decimal("60")]


class TestDurations:
    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("hosting for 12 months", (12, "month")),
            ("لمدة 12 شهر", (12, "month")),
            ("cover for 1 year", (1, "year")),
            ("لمدة ١٢ شهر", (12, "month")),
            ("30 days credit", (30, "day")),
        ],
    )
    def test_it_reads_a_term(self, text, expected):
        assert expected in extract(text).durations

    def test_a_term_matters_because_the_vat_was_taken_at_once(self):
        """A 12-month service invoiced once is a timing question, not a rule."""
        assert extract("قيمة تجديد عقد استضافة الموقع لمدة 12 شهر").durations == ((12, "month"),)


class TestDates:
    def test_iso_dates(self):
        assert extract("valid 2025-05-14 to 2026-05-13").dates == (
            date(2025, 5, 14),
            date(2026, 5, 13),
        )

    def test_day_first_dates_as_a_ksa_register_writes_them(self):
        assert extract("من 14-5-2025 حتى 13-5-2026").dates == (
            date(2025, 5, 14),
            date(2026, 5, 13),
        )

    def test_an_unambiguous_day_settles_the_order(self):
        assert extract("on 3/11/2025").dates == (date(2025, 11, 3),)
        assert extract("on 25/11/2025").dates == (date(2025, 11, 25),)

    def test_an_impossible_date_is_dropped_rather_than_guessed(self):
        assert extract("2025-02-30").dates == ()


class TestMonthReferences:
    def test_a_period_named_in_words(self):
        assert extract("bill for March 2025").months == ((2025, 3),)

    def test_the_same_period_in_arabic(self):
        assert extract("سداد فاتورة جوال المدرسة لشهر مارس 2025").months == ((2025, 3),)

    def test_a_month_with_no_year_is_not_given_one(self):
        """Guessing the year is how a cut-off finding becomes wrong."""
        assert extract("bill for March").months == ((None, 3),)

    def test_a_range_gives_both_ends(self):
        assert extract("من 13 مايو 2025 حتى أغسطس 2025").months == ((2025, 5), (2025, 8))


class TestReferences:
    def test_a_reference_the_narrative_gives(self):
        assert extract("فاتورة #2025061731").references == ("2025061731",)

    def test_several_references(self):
        assert extract("بشيك#55 سند#302").references == ("55", "302")

    def test_a_reference_announced_and_not_given(self):
        """The voucher number is in its own column and always present, so this
        is the only place a missing supplier invoice number is visible."""
        assert extract("سداد فاتورة علم مقابل شراء #").reference_announced_absent
        assert extract("سداد فاتورة  #- لعدد 2 حراس أمن").reference_announced_absent

    def test_a_reference_that_is_given_is_not_absent(self):
        assert not extract("فاتورة #1376").reference_announced_absent


class TestWhatItRefusesToDo:
    def test_it_has_no_opinion_about_meaning(self):
        """Whether this is a blocked expense is the investigator's question."""
        signals = extract("اقفال عهدة موظف لشراء هدايا نهاية العام")
        assert signals.empty
        assert not hasattr(signals, "category")

    @pytest.mark.parametrize("text", [None, "", "   ", "Goods"])
    def test_a_narrative_carrying_no_structure_is_not_a_defect(self, text):
        assert extract(text).empty

    def test_the_signals_serialise_for_the_investigator(self):
        payload = extract("الدفعة الأولى 60% لمدة 12 شهر من 14-5-2025 فاتورة #99").as_dict()
        assert payload["percentages"] == ["60"]
        assert payload["durations"] == ["12 month"]
        assert payload["dates"] == ["2025-05-14"]
        assert payload["references"] == ["99"]

    def test_an_empty_signals_object_is_falsy_about_everything(self):
        assert Signals().empty
