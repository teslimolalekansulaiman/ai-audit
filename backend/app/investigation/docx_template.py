"""Reads a supplied Word audit-report template into sections and fields.

The report format is the client's, not ours. This parses their .docx so the
structure comes from the document rather than from code: send a different
template and the report follows it without a change here.

The template is a table. A bold first cell opens a section; the very first one
names the document. Any other row is a field: the first paragraph of the left
cell is the label, the rest is the template's own guidance, and the right cell
holds whatever options or hint it offers.
"""

from __future__ import annotations

import re
import unicodedata
import xml.etree.ElementTree as ET
import zipfile

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NS = {"w": W}


class TemplateError(ValueError):
    """The supplied file is not a template this can read."""


def _paragraphs(cell: ET.Element) -> list[str]:
    out = []
    for paragraph in cell.findall("w:p", NS):
        text = "".join(node.text or "" for node in paragraph.iter(f"{{{W}}}t"))
        out.append(text.strip())
    return [line for line in out if line]


def _is_bold(cell: ET.Element) -> bool:
    return cell.find(".//w:b", NS) is not None


def slug(label: str) -> str:
    """A stable key for a label, so edits survive a template being re-read."""
    text = unicodedata.normalize("NFKD", label).encode("ascii", "ignore").decode()
    text = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")
    return text[:60] or "field"


def normalise(label: str) -> str:
    """The form the source map is keyed by: lowercase words, nothing else."""
    text = unicodedata.normalize("NFKD", label).encode("ascii", "ignore").decode()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text.lower()).split())


def parse(data: bytes, *, sources: dict[str, str] | None = None) -> tuple[str, list[dict]]:
    """Returns the document title and its sections.

    A field whose label is not in ``sources`` is left for the auditor rather
    than guessed at, which is what makes an unfamiliar template safe to accept.
    """
    lookup = sources or {}
    try:
        with zipfile.ZipFile(data if hasattr(data, "read") else _buffer(data)) as archive:
            xml = archive.read("word/document.xml")
    except (zipfile.BadZipFile, KeyError) as error:
        raise TemplateError("That file is not a readable Word document.") from error

    body = ET.fromstring(xml).find("w:body", NS)
    if body is None:
        raise TemplateError("The document has no body.")
    table = body.find("w:tbl", NS)
    if table is None:
        raise TemplateError("The template needs a table of sections and fields.")

    title = ""
    sections: list[dict] = []
    current: dict | None = None

    for row in table.findall("w:tr", NS):
        cells = row.findall("w:tc", NS)
        if not cells:
            continue
        left = _paragraphs(cells[0])
        right = _paragraphs(cells[1]) if len(cells) > 1 else []

        if not left:
            continue  # A spacer row between sections.

        label = left[0].rstrip(":").strip()
        guidance = " ".join(left[1:]).strip()

        if _is_bold(cells[0]):
            if not title:
                title = label
                continue
            current = {"key": slug(label), "title": label, "guidance": guidance, "fields": []}
            sections.append(current)
            continue

        if current is None:
            # A field before any section header still belongs somewhere.
            current = {"key": "general", "title": title or "Report", "guidance": "", "fields": []}
            sections.append(current)

        # The right cell is the template's own list of options or its hint.
        hint = " ".join(right).strip()
        notes = " ".join(part for part in (guidance, hint) if part)
        current["fields"].append(
            {
                "key": slug(label),
                "label": label,
                "guidance": notes,
                "source": lookup.get(normalise(label), "auditor"),
            }
        )

    if not sections:
        raise TemplateError("No sections were found in the template table.")
    return title or "Audit report", sections


def _buffer(data: bytes):
    import io

    return io.BytesIO(data)
