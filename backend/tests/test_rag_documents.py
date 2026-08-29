"""Extraction against the instruments the platform is actually for.

Everything else about the corpus is tested on a synthetic document, because
that is faster and the logic is the same. This module is different: it exists
because the two real files defeated a naive extractor in four separate ways,
and each of those is a silent corruption rather than an error.

Skipped when the corpus files are absent, so a checkout without them still runs
the suite - but they are in the repository, and a change that breaks any of
these has changed what the platform believes the law says.
"""

from pathlib import Path

import pytest

from app.rag.parsing import noise, pdf
from app.rag.structure import hierarchy, toc

CORPUS = Path(__file__).resolve().parents[2] / "docs" / "regulations"
LAW = CORPUS / "vat-law-ar.pdf"
REGULATIONS = CORPUS / "vat-implementing-regulations-ar.pdf"

pytestmark = pytest.mark.skipif(
    not (LAW.exists() and REGULATIONS.exists()),
    reason="the regulatory corpus is not present in this checkout",
)


def read(path: Path):
    """Parse to the point just before chunking: pages, contents, tree."""
    extracted = pdf.extract(path.read_bytes())
    contents = toc.detect(extracted.pages)
    detected = noise.furniture(extracted.pages, hierarchy.is_heading)
    pages, detected = noise.strip(extracted.pages, detected, hierarchy.is_heading)
    body = [
        (line.text, page.number) for page in pages if page.number not in contents.pages for line in page.lines
    ]
    return extracted, contents, hierarchy.build(body)


@pytest.fixture(scope="module")
def law():
    return read(LAW)


@pytest.fixture(scope="module")
def regulations():
    return read(REGULATIONS)


class TestTheVatLaw:
    def test_all_fifty_three_articles_are_found(self, law):
        _, _, tree = law
        numbers = [article.number for article in tree.articles() if not article.in_annex]
        assert numbers == list(range(1, 54))

    def test_the_articles_are_grouped_into_chapters(self, law):
        _, _, tree = law
        assert len(tree.by_level(hierarchy.Level.CHAPTER)) >= 15

    def test_a_figure_inside_arabic_text_keeps_its_value(self, law):
        """The rate is fifteen per cent. Read backwards it is fifty-one."""
        _, _, tree = law
        article_two = next(a for a in tree.articles() if a.number == 2)
        body = "\n".join(
            provision.text
            for provision in tree.provisions
            if provision.parent == tree.provisions.index(article_two)
        )
        assert "15" in body and "51" not in body

    def test_the_text_is_arabic_letters_not_display_glyphs(self, law):
        _, _, tree = law
        text = tree.articles()[0].text + "".join(p.text for p in tree.provisions[:40])
        assert "ﻻ" not in text and "�" not in text


class TestTheImplementingRegulations:
    def test_the_contents_page_is_recognised_and_not_read_as_articles(self, regulations):
        _, contents, _ = regulations
        assert contents.found
        assert len(contents.article_numbers()) == 79

    def test_every_article_the_contents_page_lists_is_in_the_body(self, regulations):
        _, contents, tree = regulations
        found = {a.number for a in tree.articles() if not a.in_annex}
        assert contents.article_numbers() - found == set()

    def test_articles_inserted_by_amendment_are_kept_separately(self, regulations):
        """*مكرر* shares a number with the article it follows and is not it."""
        _, _, tree = regulations
        supplements = [
            article for article in tree.articles() if not article.in_annex and "مكرر" in article.number_label
        ]
        assert supplements

    def test_the_amendment_history_is_read_as_an_annex(self, regulations):
        """Its "text before amendment" column is wording that is no longer law."""
        _, _, tree = regulations
        assert tree.annex_page is not None
        assert [a for a in tree.articles() if a.in_annex]

    def test_article_fifty_three_is_the_one_about_tax_invoices(self, regulations):
        _, _, tree = regulations
        article = next(a for a in tree.articles() if a.number == 53 and not a.in_annex)
        assert article.title == "الفواتير الضريبية"
        assert article.page_start < article.page_end

    def test_a_two_column_comparison_table_is_read_as_two_columns(self, regulations):
        """Merged, each row becomes one sentence that is in neither column."""
        extracted, _, _ = regulations
        assert any("two columns" in warning for warning in extracted.warnings)

    def test_superscript_amendment_markers_are_removed_from_the_body(self, regulations):
        extracted, _, _ = regulations
        assert any("superscript reference marker" in warning for warning in extracted.warnings)

    def test_page_numbers_do_not_survive_into_the_text(self, regulations):
        _, _, tree = regulations
        for article in tree.articles()[:20]:
            assert not article.text.strip().isdigit()
