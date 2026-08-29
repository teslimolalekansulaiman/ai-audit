"""What the extraction layer does to a document before anything reasons about it.

These are the failures that produce a corpus which answers confidently and
wrongly: a number read backwards, an article merged into its neighbour, a
running header indexed as a provision. None of them raises anything, and none
of them is visible in a generated answer.
"""

import re

import pytest

from app.rag.parsing import noise, pdf
from app.rag.structure import crossref, hierarchy, numbering, toc
from app.rag.structure.hierarchy import Level
from app.rag.text import detect_language, fold, light_stem, repair_encoding, search_text


class TestArabicNormalisation:
    def test_presentation_forms_are_recovered_as_letters(self):
        """A PDF may encode Arabic as the glyph that was drawn, not the letter.

        A presentation form matches nothing a reader types and nothing a query
        contains, so leaving one in the stored text is a passage that cannot be
        found and cannot be read.
        """
        drawn = "ﺵﻻﺎﻣ"  # contextual and ligature forms
        recovered = repair_encoding(drawn)
        assert recovered != drawn
        assert not re.search(r"[\ufb50-\ufdff\ufe70-\ufeff]", recovered)
        # The lam-alef ligature is two letters, and comes back as two.
        assert "لا" in recovered

    def test_tatweel_is_removed(self):
        assert repair_encoding("المــــادة") == "المادة"

    def test_diacritics_and_alef_variants_fold_together_for_search(self):
        assert search_text("الأولى") == search_text("الاولي")
        assert search_text("ملزمًا") == search_text("ملزما")

    def test_arabic_indic_digits_reach_the_same_number(self):
        assert search_text("المادة ٥٣") == search_text("المادة 53")

    def test_the_stored_text_keeps_what_search_folds_away(self):
        """The lossy form is for the index; a citation resolves to the other one."""
        original = "الْمَادَّةُ الْأُولَى"
        assert repair_encoding(original) == original
        assert search_text(original) != original

    def test_light_stemming_keeps_short_words_whole(self):
        """'الف' is a thousand, not 'the ف'."""
        assert light_stem("الف") == "الف"
        assert light_stem("الفاتوره") == "فاتوره"

    def test_folding_does_not_stem(self):
        """Structural parsing compares whole words; a stemmed ordinal is prose."""
        assert fold("العشرون") == "العشرون"
        assert search_text("العشرون") == "عشرون"

    def test_language_is_read_from_the_text_not_declared(self):
        assert detect_language("المادة الخامسة") == "ar"
        assert detect_language("Article Five") == "en"
        assert detect_language("") == "und"


class TestRightToLeftReconstruction:
    """A PDF stores where glyphs were drawn, not what the sentence was."""

    @staticmethod
    def _chars(text: str, *, size: float = 10.0, rtl: bool = True):
        """Synthetic characters laid out the way a producer would draw them."""
        del rtl  # The characters are laid out as drawn; direction is read off them.
        return [
            {
                "text": character,
                "x0": float(index),
                "x1": float(index) + 1.0,
                "top": 0.0,
                "bottom": 10.0,
                "size": size,
            }
            for index, character in enumerate(text)
        ]

    def test_a_number_inside_arabic_is_not_reversed(self):
        """(30) extracted as )03( is a different number of days."""
        assert pdf._reverse_ltr_runs(")03(") == "(30)"

    def test_a_percentage_keeps_its_sign_with_the_figure(self):
        assert "15" in pdf._reverse_ltr_runs(")51%(")

    def test_a_decimal_is_not_split(self):
        assert pdf._reverse_ltr_runs("5.1") == "1.5"

    def test_a_full_stop_after_a_number_stays_where_it_is(self):
        """Only the number is reversed; the sentence punctuation is not part of it."""
        assert pdf._reverse_ltr_runs("5.") == "5."

    def test_brackets_in_arabic_are_mirrored_back(self):
        line, _ = pdf._line_from(self._chars("(ررکم)"), 1, "rtl")
        assert line is not None
        assert line.text.startswith("(") and line.text.endswith(")")

    def test_a_line_ordered_right_to_left_reads_in_logical_order(self):
        line, _ = pdf._line_from(self._chars("ةداملا"), 1, "rtl")
        assert line is not None and line.text == "المادة"

    def test_a_combining_mark_attaches_to_one_letter_only(self):
        """Attaching it to every letter within reach doubles it."""
        chars = self._chars("امزلم")
        chars.append({"text": "ً", "x0": 1.0, "x1": 1.2, "top": -2.0, "bottom": 0.0, "size": 10.0})
        line, _ = pdf._line_from(chars, 1, "rtl")
        assert line is not None
        assert line.text.count("ً") == 1

    def test_a_superscript_footnote_marker_is_not_read_as_part_of_the_number(self):
        chars = self._chars("ةنماثلا") + [
            {"text": d, "x0": 7.0 + i, "x1": 7.5 + i, "top": -3.0, "bottom": 4.0, "size": 6.0}
            for i, d in enumerate("142")
        ]
        line, removed = pdf._line_from(chars, 1, "rtl")
        assert removed == 3
        assert line is not None and "142" not in line.text

    def test_a_marker_alone_on_a_line_follows_the_page(self):
        """A bare marker has no script of its own, and the wrong order gives "-1"."""
        line, _ = pdf._line_from(self._chars("-1"), 1, "rtl")
        assert line is not None and line.text == "1-"


class TestArabicOrdinals:
    """Arabic legislation numbers its articles in words. No digit appears."""

    @pytest.mark.parametrize(
        ("phrase", "value"),
        [
            ("الأولى", 1),
            ("العاشرة", 10),
            ("الحادية عشرة", 11),
            ("التاسعة عشرة", 19),
            ("العشرون", 20),
            ("العشرين", 20),
            ("الخامسة والعشرون", 25),
            ("الثالثة والخمسون", 53),
            ("التاسعة والسبعون", 79),
            ("الأولى بعد المائة", 101),
            ("٥٣", 53),
            ("53", 53),
            ("Fifty-Third", 53),
        ],
    )
    def test_reads_the_number(self, phrase, value):
        assert numbering.parse_number(phrase) == value

    @pytest.mark.parametrize("value", [1, 5, 11, 20, 25, 44, 53, 79, 99])
    def test_round_trips_through_the_written_form(self, value):
        assert numbering.parse_number(numbering.format_arabic_ordinal(value)) == value

    def test_a_phrase_that_is_not_a_number_reads_as_none(self):
        assert numbering.parse_number("من هذه اللائحة") is None

    def test_only_the_leading_ordinal_is_taken(self):
        """This is what separates a heading from a cross-reference."""
        value, label, remainder = numbering.read_leading_number("الخامسة عشرة من هذه اللائحة")
        assert value == 15
        assert remainder == "من هذه اللائحة"

    def test_a_footnote_marker_does_not_become_the_number(self):
        """Article Eight with a superscript 142 is Article 8, not Article 142."""
        value, _, _ = numbering.read_leading_number("الثامنة 142")
        assert value == 8


class TestHeadingDetection:
    def test_a_heading_with_a_title_is_read(self):
        heading = hierarchy.match_heading("المادة الثالثة والخمسون: الفواتير الضريبية")
        assert heading is not None
        assert heading.level is Level.ARTICLE
        assert heading.number == 53
        assert heading.title == "الفواتير الضريبية"
        assert heading.certain

    def test_a_cross_reference_is_read_as_uncertain(self):
        """It is shaped exactly like a heading. Only the sequence can settle it,
        so the reading is marked uncertain and :func:`build` decides."""
        heading = hierarchy.match_heading("المادة الخامسة عشرة من هذه اللائحة")
        assert heading is not None and not heading.certain

    def test_a_cross_reference_inside_a_document_does_not_become_an_article(self):
        tree = hierarchy.build(
            [
                ("المادة الأولى: التعريفات", 1),
                ("يسري هذا الحكم وفقاً لما ورد في", 1),
                ("المادة الخامسة عشرة من هذه اللائحة", 1),
                ("المادة الثانية: النطاق", 1),
            ]
        )
        assert [article.number for article in tree.articles()] == [1, 2]

    def test_an_article_inserted_by_amendment_keeps_its_own_identity(self):
        heading = hierarchy.match_heading("المادة الثانية والثلاثون (مكرر): تعليق الضريبة")
        assert heading is not None and heading.number == 32 and heading.supplement

    def test_english_headings_are_read_too(self):
        heading = hierarchy.match_heading("Article 50: Deduction of input tax")
        assert heading is not None and heading.number == 50


class TestTreeConstruction:
    @staticmethod
    def lines(*text):
        return [(line, 1) for line in text]

    def test_articles_nest_under_their_chapter(self):
        tree = hierarchy.build(
            self.lines(
                "الفصل الأول: أحكام تمهيدية",
                "المادة الأولى: التعريفات",
                "نص المادة الأولى.",
                "المادة الثانية: النطاق",
                "نص المادة الثانية.",
            )
        )
        articles = tree.articles()
        assert [article.number for article in articles] == [1, 2]
        chapters = tree.ancestors(tree.provisions.index(articles[0]))
        assert any(node.level is Level.CHAPTER for node in chapters)

    def test_a_numbered_list_inside_a_lettered_item_does_not_renumber_the_article(self):
        """Reading them as paragraphs renumbers every citation after them."""
        tree = hierarchy.build(
            self.lines(
                "المادة الأولى: التعريفات",
                "1-",
                "أ) في أي من الحالات الآتية:",
                "1. الحالة الأولى.",
                "2. الحالة الثانية.",
                "2. الفقرة الثانية من المادة.",
            )
        )
        article = tree.articles()[0]
        top_level = [
            provision
            for provision in tree.provisions
            if provision.level is Level.PARAGRAPH and provision.depth == article.depth + 1
        ]
        assert [provision.number for provision in top_level] == [1, 2]

    def test_a_backwards_heading_is_reported_rather_than_accepted(self):
        tree = hierarchy.build(
            self.lines(
                "المادة الأولى: التعريفات",
                "نص.",
                "المادة الثانية: النطاق",
                "نص.",
                "المادة الأولى: مكرر",
            )
        )
        assert len(tree.articles()) == 2
        assert tree.passed_over

    def test_a_document_with_no_articles_says_so(self):
        tree = hierarchy.build(self.lines("Some prose.", "More prose."))
        assert tree.articles() == []
        assert any("No articles were identified" in warning for warning in tree.warnings)

    def test_a_numbering_restart_is_read_as_an_annex(self):
        """An amendment history reproduces wording that is no longer the law."""
        body = [(f"المادة {numbering.format_arabic_ordinal(n)}: عنوان", 1) for n in range(1, 21)]
        body += [(f"نص المادة {n}.", 1) for n in range(1)]
        annex = []
        for number in (4, 6, 9, 12, 15):
            annex.append((f"المادة {numbering.format_arabic_ordinal(number)}: عنوان", 2))
            annex.append(("النص قبل التعديل", 2))
        tree = hierarchy.build(body + annex)
        assert tree.annex_page == 2
        assert [a.number for a in tree.articles() if not a.in_annex] == list(range(1, 21))
        assert {a.number for a in tree.articles() if a.in_annex} == {4, 6, 9, 12, 15}


class TestContentsPage:
    @staticmethod
    def page(number, lines):
        return pdf.Page(
            number=number,
            lines=tuple(
                pdf.Line(text, number, float(i), float(i) + 10, 0.0, 100.0, 10.0, "rtl")
                for i, text in enumerate(lines)
            ),
            width=600.0,
            height=800.0,
        )

    def test_contents_entries_are_recognised_and_not_read_as_articles(self):
        contents = toc.detect(
            [
                self.page(
                    1,
                    [
                        "المادة الأولى: التعريفات ................................. 1",
                        "المادة الثانية: النطاق ................................... 2",
                        "المادة الثالثة: التسجيل ................................. 3",
                    ],
                )
            ]
        )
        assert contents.found
        assert contents.pages == frozenset({1})
        assert contents.article_numbers() == {1, 2, 3}

    def test_a_body_page_is_not_a_contents_page(self):
        contents = toc.detect([self.page(1, ["المادة الأولى: التعريفات", "نص المادة."])])
        assert not contents.found


class TestPageFurniture:
    @staticmethod
    def pages(count, header, body):
        return [
            pdf.Page(
                number=number,
                lines=(
                    pdf.Line(header, number, 1.0, 11.0, 0.0, 100.0, 8.0, "rtl"),
                    pdf.Line(body, number, 300.0, 312.0, 0.0, 100.0, 10.0, "rtl"),
                    pdf.Line(str(number), number, 780.0, 790.0, 0.0, 20.0, 8.0, "ltr"),
                ),
                width=600.0,
                height=800.0,
            )
            for number in range(1, count + 1)
        ]

    def test_a_repeated_header_and_the_page_numbers_are_removed(self):
        pages = self.pages(8, "هيئة الزكاة والضريبة والجمارك", "نص الفقرة.")
        detected = noise.furniture(pages, hierarchy.is_heading)
        cleaned, detected = noise.strip(pages, detected, hierarchy.is_heading)
        remaining = {line.text for page in cleaned for line in page.lines}
        assert remaining == {"نص الفقرة."}
        assert detected.page_numbers_removed == 8

    def test_a_repeated_heading_is_never_removed(self):
        """Chapter headings repeat across a long chapter; dropping one loses the tree."""
        pages = self.pages(8, "الفصل الأول: أحكام تمهيدية", "نص الفقرة.")
        detected = noise.furniture(pages, hierarchy.is_heading)
        cleaned, _ = noise.strip(pages, detected, hierarchy.is_heading)
        remaining = {line.text for page in cleaned for line in page.lines}
        assert "الفصل الأول: أحكام تمهيدية" in remaining


class TestCrossReferences:
    def test_a_reference_to_another_article_is_captured(self):
        found = crossref.extract("وفقاً لأحكام المادة الخمسين من هذه اللائحة.")
        assert [(item.target_level, item.target_number) for item in found] == [("ARTICLE", 50)]

    def test_a_reference_to_the_article_itself_is_not_an_edge(self):
        found = crossref.extract("الفقرة الخامسة من هذه المادة", exclude_self=53)
        assert all(item.target_number != 53 for item in found if item.target_level == "ARTICLE")

    def test_nothing_is_invented_where_no_number_is_named(self):
        assert crossref.extract("وفقاً لأحكام المادة ذات الصلة") == []
