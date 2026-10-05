"""Checking an ingestion before anyone relies on it.

A regulation that was parsed badly does not fail. It produces a corpus that
answers questions confidently and wrongly - an article silently merged into its
neighbour, a page of running headers indexed as a provision, half a document
missing because its second half had no text layer. All of that looks exactly
like a successful ingestion from the outside.

So every ingestion is checked and the result is stored on the version. The
checks are the ones whose failure would not otherwise be visible, and each says
what it found rather than only whether it passed: "79 articles expected, 79
found" and "79 expected, 71 found" are both the same check, and only one of
them is a corpus worth searching.

The verdicts are deliberately three-valued. ``FAILED`` means the document
should not be relied on. ``WARNING`` means something to look at. ``NOT_RUN``
means the check had nothing to work with - a document with no contents page
cannot be checked against one - which is not the same as passing, and follows
the same rule the audit rule engine is held to.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from enum import StrEnum

from .chunking import Chunk
from .parsing.pdf import Extraction
from .structure.hierarchy import Level, Tree
from .structure.toc import Contents
from .text import ARABIC_RANGE


class Verdict(StrEnum):
    PASSED = "PASSED"
    WARNING = "WARNING"
    FAILED = "FAILED"
    #: The check could not look. Never reported as a pass.
    NOT_RUN = "NOT_RUN"


@dataclass(frozen=True, slots=True)
class Check:
    name: str
    verdict: Verdict
    detail: str

    def as_dict(self) -> dict:
        return {"name": self.name, "verdict": self.verdict.value, "detail": self.detail}


@dataclass(slots=True)
class Report:
    document: str
    pages: int
    articles: int
    chunks: int
    retrievable_chunks: int
    checks: list[Check] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    articles_missing: list[int] = field(default_factory=list)
    duplicate_article_numbers: list[int] = field(default_factory=list)

    @property
    def failed(self) -> bool:
        return any(check.verdict is Verdict.FAILED for check in self.checks)

    def as_dict(self) -> dict:
        return {
            "document": self.document,
            "pages": self.pages,
            "articles_detected": self.articles,
            "chunks_created": self.chunks,
            "retrievable_chunks": self.retrievable_chunks,
            "articles_missing": self.articles_missing,
            "duplicate_article_numbers": self.duplicate_article_numbers,
            "extraction_warnings": self.warnings,
            "checks": [check.as_dict() for check in self.checks],
            "verdict": "FAILED" if self.failed else "OK",
        }

    def summary(self) -> str:
        counts = Counter(check.verdict for check in self.checks)
        return (
            f"{self.document}: {self.pages} page(s), {self.articles} article(s), "
            f"{self.chunks} chunk(s) - {counts[Verdict.PASSED]} check(s) passed, "
            f"{counts[Verdict.WARNING]} warning(s), {counts[Verdict.FAILED]} failure(s), "
            f"{counts[Verdict.NOT_RUN]} not run."
        )


#: The replacement character, and the Arabic presentation-form blocks. Either
#: surviving into the stored text means the extraction lost or mangled
#: characters: a presentation form is a glyph, not a letter, and it matches
#: nothing a reader or a query will ever contain.
_BROKEN = re.compile(r"[\ufffd\ufb50-\ufdff\ufe70-\ufeff]")

#: Markers for an article inserted by a later amendment under an existing
#: number. Two such articles sharing a number is expected; two ordinary ones
#: sharing a number means an article was read twice.
_SUPPLEMENT_MARKERS = ("مكرر", "bis", "ter", "quater")


def _is_supplement(label: str) -> bool:
    lowered = label.lower()
    return any(marker in lowered for marker in _SUPPLEMENT_MARKERS)


def validate(
    *,
    document: str,
    extraction: Extraction,
    contents: Contents,
    tree: Tree,
    chunks: list[Chunk],
    furniture_notes: list[str],
) -> Report:
    """Runs every check over one ingested document."""
    articles = [p for p in tree.articles() if not p.in_annex]
    numbers = [a.number for a in articles if a.number is not None]
    indexed = [chunk for chunk in chunks if chunk.embed]

    report = Report(
        document=document,
        pages=extraction.page_count,
        articles=len(articles),
        chunks=len(chunks),
        retrievable_chunks=len(indexed),
        warnings=list(extraction.warnings) + list(tree.warnings),
    )
    add = report.checks.append

    # --- did we read the pages at all? -------------------------------------
    if extraction.scanned_pages:
        share = len(extraction.scanned_pages) / max(extraction.page_count, 1)
        add(
            Check(
                "Text layer",
                Verdict.FAILED if share > 0.2 else Verdict.WARNING,
                f"{len(extraction.scanned_pages)} of {extraction.page_count} page(s) carry no "
                "extractable text and were not read. They need an OCR pass; their articles are "
                "not in the index and no search will say so.",
            )
        )
    else:
        add(Check("Text layer", Verdict.PASSED, f"All {extraction.page_count} page(s) yielded text."))

    # --- did we find the structure? ----------------------------------------
    if not articles:
        add(
            Check(
                "Legal structure",
                Verdict.FAILED,
                "No articles were identified. The document cannot be cited to an article, and "
                "retrieval would return passages nobody can check.",
            )
        )
    else:
        chapters = len([c for c in tree.by_level(Level.CHAPTER) if not c.in_annex])
        add(
            Check(
                "Legal structure",
                Verdict.PASSED,
                f"{len(articles)} article(s) across {chapters} chapter(s); "
                f"{len([p for p in tree.by_level(Level.PARAGRAPH) if not p.in_annex])} paragraph(s) "
                f"and {len([p for p in tree.by_level(Level.SUBPARAGRAPH) if not p.in_annex])} "
                "subparagraph(s) beneath them.",
            )
        )

    # --- against the drafter's own list ------------------------------------
    if contents.found and contents.article_numbers():
        expected = contents.article_numbers()
        missing = sorted(expected - set(numbers))
        extra = sorted(set(numbers) - expected)
        report.articles_missing = missing
        if missing:
            add(
                Check(
                    "Articles against the contents page",
                    Verdict.FAILED,
                    f"The contents page lists {len(expected)} article(s); "
                    f"{len(missing)} of them were not found in the body: {missing[:20]}.",
                )
            )
        else:
            note = (
                f" {len(extra)} further article(s) were found that the contents page does not "
                f"list ({extra[:10]}); an article inserted by a later amendment is usually one "
                "of these."
                if extra
                else ""
            )
            add(
                Check(
                    "Articles against the contents page",
                    Verdict.PASSED if not extra else Verdict.WARNING,
                    f"All {len(expected)} article(s) listed on the contents page were found.{note}",
                )
            )
    else:
        add(
            Check(
                "Articles against the contents page",
                Verdict.NOT_RUN,
                "The document has no contents page to check the extraction against, so the "
                "article list could not be verified against the drafter's own.",
            )
        )

    # --- numbering ----------------------------------------------------------
    duplicates = sorted({n for n in numbers if numbers.count(n) > 1})
    report.duplicate_article_numbers = duplicates
    if duplicates:
        supplements = {
            article.number
            for article in articles
            if article.number in duplicates and _is_supplement(article.number_label)
        }
        unexplained = sorted(set(duplicates) - supplements)
        add(
            Check(
                "Article numbering",
                Verdict.WARNING if not unexplained else Verdict.FAILED,
                f"Article number(s) {duplicates} appear more than once. "
                + (
                    f"{sorted(supplements)} are articles inserted by amendment under an existing "
                    "number, which is expected. "
                    if supplements
                    else ""
                )
                + (
                    f"{unexplained} are not, which usually means one article was read twice or a "
                    "cross-reference was read as a heading."
                    if unexplained
                    else ""
                ),
            )
        )
    elif numbers:
        gaps = sorted(set(range(1, max(numbers) + 1)) - set(numbers))
        add(
            Check(
                "Article numbering",
                Verdict.PASSED if not gaps else Verdict.WARNING,
                f"Articles run 1-{max(numbers)} with no repeats."
                if not gaps
                else f"No repeats, but {len(gaps)} number(s) in the range 1-{max(numbers)} have no "
                f"article: {gaps[:20]}. Either the instrument skips them or they were missed.",
            )
        )

    # --- did the parser merge articles? ------------------------------------
    if tree.passed_over:
        add(
            Check(
                "Headings read as text",
                Verdict.WARNING,
                f"{len(tree.passed_over)} line(s) open with a structural keyword and were read as "
                "running text, which is what a cross-reference inside a sentence looks like. If an "
                f"article is missing it is in this list. First few: {tree.passed_over[:3]}",
            )
        )
    else:
        add(Check("Headings read as text", Verdict.PASSED, "No ambiguous heading lines."))

    # --- page mapping -------------------------------------------------------
    unmapped = [chunk for chunk in chunks if chunk.page_start <= 0]
    add(
        Check(
            "Page references",
            Verdict.PASSED if not unmapped else Verdict.FAILED,
            f"Every chunk carries the page it came from (1-{extraction.page_count})."
            if not unmapped
            else f"{len(unmapped)} chunk(s) have no page reference, so a citation to them cannot "
            "be resolved back to the document.",
        )
    )

    # --- furniture ----------------------------------------------------------
    add(
        Check(
            "Headers and footers",
            Verdict.PASSED,
            " ".join(furniture_notes) or "No repeated page furniture was identified.",
        )
    )

    # --- character integrity ------------------------------------------------
    broken = [chunk.citation_id for chunk in chunks if _BROKEN.search(chunk.text)]
    arabic_chunks = sum(1 for chunk in chunks if ARABIC_RANGE.search(chunk.text))
    if broken:
        add(
            Check(
                "Character integrity",
                Verdict.FAILED,
                f"{len(broken)} chunk(s) still contain replacement or presentation-form characters, "
                f"so their text is not what the document says: {broken[:5]}.",
            )
        )
    else:
        add(
            Check(
                "Character integrity",
                Verdict.PASSED,
                f"No replacement or presentation-form characters survive; {arabic_chunks} chunk(s) "
                "carry Arabic script.",
            )
        )

    # --- duplicates ---------------------------------------------------------
    texts = Counter(chunk.text for chunk in indexed if len(chunk.text) > 120)
    repeated = [count for _, count in texts.items() if count > 1]
    add(
        Check(
            "Duplicate passages",
            Verdict.PASSED if not repeated else Verdict.WARNING,
            "No two retrievable chunks carry the same text."
            if not repeated
            else f"{len(repeated)} passage(s) appear more than once in the index, which will "
            "return the same provision twice in one result set.",
        )
    )

    # --- citations ----------------------------------------------------------
    ids = Counter(chunk.citation_id for chunk in chunks)
    colliding = [key for key, count in ids.items() if count > 1]
    add(
        Check(
            "Citation identifiers",
            Verdict.PASSED if not colliding else Verdict.FAILED,
            f"All {len(ids)} citation identifier(s) are distinct."
            if not colliding
            else f"{len(colliding)} identifier(s) resolve to more than one passage: {colliding[:5]}. "
            "A citation that names two provisions names neither.",
        )
    )

    # --- parent and neighbour links ----------------------------------------
    keys = {chunk.key for chunk in chunks}
    dangling = [
        chunk.key
        for chunk in chunks
        for link in (chunk.parent_key, chunk.previous_key, chunk.next_key)
        if link is not None and link not in keys
    ]
    parts = [chunk for chunk in chunks if chunk.chunk_type == "ARTICLE_PART"]
    orphans = [chunk.key for chunk in parts if chunk.parent_key is None]
    add(
        Check(
            "Parent and neighbour links",
            Verdict.PASSED if not (dangling or orphans) else Verdict.FAILED,
            f"{len(parts)} chunk(s) are parts of a longer article and each links to the whole "
            "article and to its neighbours."
            if not (dangling or orphans)
            else f"{len(dangling)} broken link(s) and {len(orphans)} part(s) with no parent article. "
            "Parent expansion would hand the model a fragment.",
        )
    )

    # --- annex --------------------------------------------------------------
    annex = [c for c in tree.articles() if c.in_annex]
    if annex:
        add(
            Check(
                "Annex separation",
                Verdict.PASSED,
                f"{len(annex)} article heading(s) after page {tree.annex_page} were read as an "
                "annex and are excluded from retrieval by default. An amendment history "
                "reproduces superseded wording, and that wording is not the law.",
            )
        )
    else:
        add(Check("Annex separation", Verdict.NOT_RUN, "No annex was identified in this document."))

    return report
