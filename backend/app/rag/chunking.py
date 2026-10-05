"""Turning the legal tree into retrieval units.

The unit is the Article. Not five hundred tokens, not a sliding window: an
article is the smallest thing a regulation says that is complete enough to be
applied, and a window cutting across two of them produces a passage that reads
like a rule and is not one.

Long articles are split, and where they are split the pieces keep the article
around them:

* every piece names its article, its title and its chapter, so a paragraph
  retrieved on its own still says which rule it belongs to;
* every piece links to the whole article, which is what the reasoning model is
  given - the piece is only how the article was *found*;
* every piece links to the piece before and after it, so an auditor reading a
  condition can see what qualifies it.

Splits fall on paragraph boundaries. A paragraph is a legal unit and cutting
one in half changes what it says; only a single paragraph longer than the whole
budget is broken, and then on sentence ends.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import citations
from .structure.hierarchy import Level, Provision, Tree
from .text import collapse_whitespace, search_text

#: How much text one retrieval unit may carry, in characters. Chosen for the
#: retrieval end: a unit far longer than a query's subject dilutes the parts
#: that matter, and every embedding model has an input limit well below the
#: length of a long article.
MAX_CHUNK_CHARS = 1400

#: A trailing piece shorter than this is folded into the one before it rather
#: than left as a fragment nobody can read on its own.
MIN_CHUNK_CHARS = 200


@dataclass(slots=True)
class Chunk:
    """One indexed passage, with everything needed to cite it."""

    #: Stable within a document version.
    key: str
    citation_id: str
    canonical_provision_id: str

    #: ``ARTICLE`` when the whole article fits, ``ARTICLE_PART`` when it is one
    #: piece of a longer one, ``PREAMBLE`` for text before the first article.
    chunk_type: str
    position: int

    chapter_number: int | None
    chapter_title: str
    section_number: int | None
    section_title: str
    article_number: int | None
    article_label: str
    article_title: str
    paragraph_number: str
    subparagraph_number: str

    page_start: int
    page_end: int
    #: Verbatim. What a citation resolves to and what an auditor reads.
    text: str
    #: Normalised body. What the lexical index is built from, never displayed.
    search: str
    #: Normalised heading - document, chapter, article title. Indexed at a
    #: higher weight than the body, because an article's own title is the
    #: drafter's summary of what it is about, and a question about tax invoices
    #: should reach the article headed "Tax Invoices" ahead of the one that
    #: mentions an invoice four times while being about refunds to tourists.
    search_heading: str
    #: The article's own title alone, normalised. What the fuzzy title arm
    #: matches a question against - the path above it would dilute the
    #: comparison with the document's name and its chapter's.
    search_title: str
    #: The text as embedded: the passage with its heading, so a fragment
    #: carries the legal context that makes it findable.
    embed: str
    in_annex: bool

    #: Set on the pieces of a split article; ``None`` on a whole one.
    parent_key: str | None = None
    previous_key: str | None = None
    next_key: str | None = None
    #: Cross-references named in this passage, as ``(level, number)``.
    references: list[tuple[str, int]] = field(default_factory=list)


def _descendants(tree: Tree, index: int) -> list[int]:
    """Indices under ``index``, in document order.

    The tree is built as the document is read, so a node's descendants are
    contiguous and the walk stops at the first provision that is not one.
    Scanning past that point and keeping whatever matched pulls the following
    articles into this one - which is how a 1,400-character budget produced a
    16,000-character chunk before this was a loop with a ``break`` in it.
    """
    out: list[int] = []
    for candidate in range(index + 1, len(tree.provisions)):
        cursor = tree.provisions[candidate].parent
        while cursor is not None and cursor > index:
            cursor = tree.provisions[cursor].parent
        if cursor != index:
            break
        out.append(candidate)
    return out


def _marker(provision: Provision) -> str:
    if provision.level is Level.PARAGRAPH:
        return f"{provision.number_label}."
    if provision.level is Level.SUBPARAGRAPH:
        return f"{provision.number_label})"
    return ""


@dataclass(slots=True)
class _Piece:
    """One paragraph's worth of text, before pieces are grouped into chunks."""

    text: str
    paragraph: str
    subparagraph: str
    page_start: int
    page_end: int


def _label_at(tree: Tree, index: int, depth: int) -> str:
    """The marker of the provision at ``depth`` on the path down to ``index``.

    A citation names the paragraph of the article, not whichever marker happens
    to be innermost: the "3." inside subparagraph (a) of paragraph 1 is
    Article 53(1)(a)(3), and reading its marker as the paragraph would cite
    Article 53(3) - a different rule that also exists.
    """
    provision = tree.provisions[index]
    while provision.depth > depth and provision.parent is not None:
        provision = tree.provisions[provision.parent]
    return provision.number_label if provision.depth == depth else ""


def _pieces(tree: Tree, index: int) -> list[_Piece]:
    article = tree.provisions[index]
    paragraph_depth = article.depth + 1
    pieces: list[_Piece] = []
    if article.text:
        pieces.append(_Piece(article.text, "", "", article.page_start, article.page_end))

    for child in _descendants(tree, index):
        provision = tree.provisions[child]
        body = collapse_whitespace(f"{_marker(provision)} {provision.text}")
        if not body:
            continue
        pieces.append(
            _Piece(
                body,
                _label_at(tree, child, paragraph_depth),
                _label_at(tree, child, paragraph_depth + 1),
                provision.page_start,
                provision.page_end,
            )
        )
    return pieces


def _split_long(text: str, limit: int) -> list[str]:
    """Breaks one over-long paragraph on sentence ends, never mid-sentence."""
    if len(text) <= limit:
        return [text]
    parts: list[str] = []
    current = ""
    for sentence in _sentences(text):
        if current and len(current) + len(sentence) + 1 > limit:
            parts.append(current.strip())
            current = sentence
        else:
            current = f"{current} {sentence}".strip()
    if current:
        parts.append(current.strip())
    return parts or [text]


def _sentences(text: str) -> list[str]:
    out: list[str] = []
    current = ""
    for character in text:
        current += character
        if character in ".؟!۔" and len(current) > 40:
            out.append(current)
            current = ""
    if current.strip():
        out.append(current)
    return out


def build(
    tree: Tree,
    *,
    code: str,
    language: str,
    version: str,
    document_title: str,
    max_chars: int = MAX_CHUNK_CHARS,
) -> list[Chunk]:
    """Chunks a parsed document into its retrieval units."""
    from .structure import crossref

    chunks: list[Chunk] = []
    position = 0
    #: Two articles can land on the same token - an amendment inserted both a
    #: *مكرر* and a *مكرر (2)* under one number - and an identifier that names
    #: two provisions names neither.
    tokens_used: dict[str, int] = {}

    for index, provision in enumerate(tree.provisions):
        if provision.level is not Level.ARTICLE:
            continue

        ancestors = tree.ancestors(index)
        chapter = next((a for a in reversed(ancestors) if a.level is Level.CHAPTER), None)
        section = next((a for a in reversed(ancestors) if a.level is Level.SECTION), None)
        pieces = _pieces(tree, index)
        if not pieces:
            continue

        # An article inserted by amendment shares its number with the article it
        # follows, and the annex reproduces articles that already exist under
        # their own numbers. Both must land on identifiers of their own, or one
        # provision overwrites another in the index.
        scope = f"{code}_ANNEX" if provision.in_annex else code
        token = citations.article_token(provision.number, provision.number_label)
        seen = tokens_used.get(f"{scope}/{token}", 0) + 1
        tokens_used[f"{scope}/{token}"] = seen
        if seen > 1:
            token = f"{token}_{seen}"
        canonical = citations.canonical_id(scope, article=token)
        heading = _heading_for(provision, chapter, document_title)
        whole = "\n".join(piece.text for piece in pieces).strip()

        groups = _group(pieces, max_chars)
        split = len(groups) > 1

        parent_key = f"{canonical}::{language}::{index}" if split else None
        if split:
            # The whole article is stored even though it is not indexed: it is
            # what the reasoning model is handed once a piece of it is found.
            chunks.append(
                _chunk(
                    key=parent_key,
                    canonical=canonical,
                    code=code,
                    language=language,
                    version=version,
                    chunk_type="ARTICLE",
                    position=position,
                    provision=provision,
                    chapter=chapter,
                    section=section,
                    paragraph="",
                    subparagraph="",
                    page_start=provision.page_start,
                    page_end=provision.page_end,
                    text=whole,
                    heading=heading,
                    indexed=False,
                )
            )
            position += 1

        # Where two pieces of one article would carry the same paragraph
        # reference, the paragraph alone does not identify them and the order
        # is added. A citation that resolves to two different passages is not a
        # citation, and this is the last place that can be prevented.
        openings = [
            (group[0].paragraph, group[0].subparagraph if len(group) == 1 else "") for group in groups
        ]
        ambiguous = {opening for opening in openings if openings.count(opening) > 1 or opening == ("", "")}

        made: list[Chunk] = []
        for order, group in enumerate(groups):
            body = "\n".join(piece.text for piece in group).strip()
            paragraph, subparagraph = openings[order]
            suffix = f"::{order}" if split else ""
            made.append(
                _chunk(
                    key=f"{canonical}::{language}::{index}{suffix}",
                    canonical=citations.canonical_id(
                        scope,
                        article=token,
                        paragraph=paragraph if split else "",
                        subparagraph=subparagraph if split else "",
                        part=order if split and openings[order] in ambiguous else None,
                    ),
                    code=code,
                    language=language,
                    version=version,
                    chunk_type="ARTICLE_PART" if split else "ARTICLE",
                    position=position,
                    provision=provision,
                    chapter=chapter,
                    section=section,
                    paragraph=paragraph,
                    subparagraph=subparagraph,
                    page_start=min(p.page_start for p in group),
                    page_end=max(p.page_end for p in group),
                    text=body,
                    heading=heading,
                    indexed=True,
                    parent_key=parent_key,
                )
            )
            position += 1

        for order, chunk in enumerate(made):
            chunk.previous_key = made[order - 1].key if order else None
            chunk.next_key = made[order + 1].key if order + 1 < len(made) else None
            chunk.references = [
                (reference.target_level, reference.target_number)
                for reference in crossref.extract(chunk.text, exclude_self=provision.number)
            ]
        chunks.extend(made)

    return chunks


def _group(pieces: list[_Piece], limit: int) -> list[list[_Piece]]:
    """Groups paragraphs into chunks without ever splitting one."""
    total = sum(len(piece.text) for piece in pieces)
    if total <= limit:
        return [pieces]

    groups: list[list[_Piece]] = []
    current: list[_Piece] = []
    size = 0
    for piece in pieces:
        parts = _split_long(piece.text, limit)
        for part in parts:
            item = _Piece(part, piece.paragraph, piece.subparagraph, piece.page_start, piece.page_end)
            if current and size + len(part) > limit:
                groups.append(current)
                current, size = [], 0
            current.append(item)
            size += len(part)
    if current:
        groups.append(current)

    # A trailing fragment is folded back rather than left to be retrieved alone.
    if len(groups) > 1 and sum(len(p.text) for p in groups[-1]) < MIN_CHUNK_CHARS:
        groups[-2].extend(groups.pop())
    return groups


def _heading_for(provision: Provision, chapter: Provision | None, document_title: str) -> str:
    parts = [document_title]
    if chapter is not None:
        label = f"Chapter {chapter.number_label}".strip()
        parts.append(f"{label}: {chapter.title}" if chapter.title else label)
    article = f"Article {provision.number_label}".strip()
    parts.append(f"{article}: {provision.title}" if provision.title else article)
    return " - ".join(part for part in parts if part)


def _chunk(
    *,
    key: str,
    canonical: str,
    code: str,
    language: str,
    version: str,
    chunk_type: str,
    position: int,
    provision: Provision,
    chapter: Provision | None,
    section: Provision | None,
    paragraph: str,
    subparagraph: str,
    page_start: int,
    page_end: int,
    text: str,
    heading: str,
    indexed: bool,
    parent_key: str | None = None,
) -> Chunk:
    del code  # Present for symmetry with the identifier helpers.
    return Chunk(
        key=key,
        citation_id=citations.citation_id(canonical, language=language, version=version),
        canonical_provision_id=canonical,
        chunk_type=chunk_type if indexed else "ARTICLE",
        position=position,
        chapter_number=chapter.number if chapter else None,
        chapter_title=chapter.title if chapter else "",
        section_number=section.number if section else None,
        section_title=section.title if section else "",
        article_number=provision.number,
        article_label=provision.number_label,
        article_title=provision.title,
        paragraph_number=paragraph,
        subparagraph_number=subparagraph,
        page_start=page_start,
        page_end=page_end,
        text=text,
        search=search_text(text),
        search_heading=search_text(heading),
        search_title=search_text(provision.title or (chapter.title if chapter else "")),
        embed=f"{heading}\n{text}" if indexed else "",
        in_annex=provision.in_annex,
        parent_key=parent_key,
    )
