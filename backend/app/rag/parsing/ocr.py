"""The fallback for pages with no text layer.

Most regulatory PDFs are produced from a word processor and have perfectly good
text. A few are scans. The difference matters because a scanned page yields
nothing and looks, downstream, exactly like a page that was blank - so the
pipeline treats "no text layer" as a condition to be reported and, where a
recogniser is available, resolved.

No OCR ships with the application, and none is run speculatively. Recognising
every page of a searchable document would be slow, would cost money in a hosted
deployment, and would replace correct text with an approximation of it. So this
runs only over the pages that yielded nothing, and only when a recogniser is
actually installed. When one is not, the ingestion report says which pages were
not read - which is the honest outcome, and the one an operator can act on.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Recognised:
    page_number: int
    text: str


def available() -> bool:
    """Whether a recogniser is installed in this deployment."""
    try:
        import pytesseract  # noqa: F401
        from pdf2image import convert_from_bytes  # noqa: F401
    except Exception:
        return False
    return True


def describe() -> str:
    return (
        "an OCR pass (pytesseract with pdf2image)"
        if available()
        else "no OCR recogniser is installed in this deployment"
    )


def recognise(data: bytes, pages: list[int], *, language: str = "ara+eng") -> list[Recognised]:
    """Reads the named pages with the installed recogniser.

    Returns nothing when none is installed. The caller reports that; it does
    not fall back to leaving the pages silently empty.
    """
    if not pages or not available():
        return []

    import pytesseract
    from pdf2image import convert_from_bytes

    out: list[Recognised] = []
    for number in pages:
        images = convert_from_bytes(data, first_page=number, last_page=number)
        for image in images:
            text = pytesseract.image_to_string(image, lang=language)
            if text.strip():
                out.append(Recognised(number, text))
    return out
