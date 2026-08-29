"""Word documents.

A DOCX already carries its own paragraph structure, so there is no geometry to
reconstruct and no bidi to undo - the text comes out in logical order. The only
work is to present it as the same line sequence a PDF produces, so the
hierarchy detector downstream does not need to know which format it came from.

Page numbers are not available: a Word file has no pages until something
renders it. Every line is reported as page 1 and the ingestion report says so,
which is better than inventing page references a citation would send a reader
to look for.
"""

from __future__ import annotations

from io import BytesIO

from ..text import collapse_whitespace
from .pdf import Extraction, Line, Page


def extract(data: bytes) -> Extraction:
    import docx  # Imported here: DOCX support is optional at install time.

    document = docx.Document(BytesIO(data))
    lines: list[Line] = []
    order = 0

    def emit(text: str) -> None:
        nonlocal order
        cleaned = collapse_whitespace(text)
        if not cleaned:
            return
        order += 1
        lines.append(
            Line(
                text=cleaned,
                page_number=1,
                top=float(order),
                bottom=float(order),
                x0=0.0,
                x1=0.0,
                size=0.0,
                direction="ltr",
            )
        )

    for paragraph in document.paragraphs:
        emit(paragraph.text)

    for table in document.tables:
        # Rows are kept as rows. A table flattened into prose stops being a
        # table, and in a regulation the columns often are the rule.
        for row in table.rows:
            cells = [collapse_whitespace(cell.text) for cell in row.cells]
            if any(cells):
                emit(" | ".join(cells))

    extraction = Extraction()
    extraction.pages.append(Page(number=1, lines=tuple(lines), width=0.0, height=0.0))
    extraction.warnings.append(
        "Word documents have no pages until they are rendered, so every passage from this file "
        "is recorded as page 1. Citations will name the article and paragraph but cannot name a page."
    )
    return extraction
