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

import copy
import io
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


def walk(table: ET.Element):
    """Yields (row, kind, label) for every row, so parsing and filling agree.

    ``kind`` is "title", "section", "field" or "spacer". Both reading a template
    and writing values back into it go through here, so a row can never be
    identified one way when read and another when written.
    """
    seen_title = False
    for row in table.findall("w:tr", NS):
        cells = row.findall("w:tc", NS)
        if not cells:
            continue
        left = _paragraphs(cells[0])
        if not left:
            yield row, "spacer", ""
            continue
        label = left[0].rstrip(":").strip()
        if _is_bold(cells[0]):
            if not seen_title:
                seen_title = True
                yield row, "title", label
            else:
                yield row, "section", label
            continue
        yield row, "field", label


def _register_prefixes(xml: bytes) -> None:
    """Teaches ElementTree the document's own prefixes.

    Without this it invents ns0, ns1 and so on when writing, and Word will not
    open the result. Registration is global and idempotent, and the prefixes
    come from the document rather than from a list kept here.
    """
    opening = re.search(rb"<\w+:document\b[^>]*>", xml)
    if opening is None:
        return
    for prefix, uri in re.findall(rb'xmlns:([A-Za-z0-9_-]+)="([^"]+)"', opening.group(0)):
        ET.register_namespace(prefix.decode(), uri.decode())


def _table_of(xml: bytes) -> tuple[ET.Element, ET.Element]:
    _register_prefixes(xml)
    root = ET.fromstring(xml)
    body = root.find("w:body", NS)
    if body is None:
        raise TemplateError("The document has no body.")
    table = body.find("w:tbl", NS)
    if table is None:
        raise TemplateError("The template needs a table of sections and fields.")
    return root, table


def fill(template: bytes, values: dict[str, str]) -> bytes:
    """Writes values into a copy of the template, keeping its own formatting.

    The document that comes out is the client's template with the value cells
    filled, not a document of our own that happens to look similar. A field with
    no value keeps whatever the template had there - usually its list of options
    - so an unfilled row still reads as the template intended.
    """
    with zipfile.ZipFile(io.BytesIO(template)) as archive:
        names = archive.namelist()
        contents = {name: archive.read(name) for name in names}

    original = contents["word/document.xml"]
    root, table = _table_of(original)
    for row, kind, label in walk(table):
        if kind != "field":
            continue
        value = values.get(slug(label))
        if not value:
            continue
        cells = row.findall("w:tc", NS)
        if len(cells) < 2:
            continue
        _write_cell(cells[1], value)

    contents["word/document.xml"] = _serialise(root, original)

    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in names:
            # A deleted-item leftover in the source is unreferenced, and Word
            # reports a document carrying one as corrupt.
            if name.startswith("[trash]/"):
                continue
            archive.writestr(name, contents[name])
    return out.getvalue()


def _serialise(root: ET.Element, original: bytes) -> bytes:
    """Re-emits the document keeping the original root tag verbatim.

    ElementTree writes only the namespace declarations it sees used, which
    drops the w14/w15/w16* prefixes that mc:Ignorable names - and Word calls
    the result corrupt. Splicing the original opening tag back in keeps every
    declaration exactly as the template had it.
    """
    opening = re.search(rb"<w:document\b[^>]*>", original)
    body = ET.tostring(root, encoding="UTF-8", xml_declaration=True)
    if opening is None:
        return body
    replacement = re.sub(rb"<(?:\w+:)?document\b[^>]*>", opening.group(0), body, count=1)
    # The closing tag must match the prefix the opening one uses.
    return re.sub(rb"</(?:\w+:)?document>\s*$", b"</w:document>", replacement)


def _replaced_colours(cell: ET.Element) -> set[str]:
    """The colours of the text this fill is about to remove.

    A template greys its own guidance, and the supplied one greys the option
    lists it offers under "Case Creation Reason" and "Audit Case Type". That
    grey is on the paragraph mark as well as on the runs, so carrying the mark
    through verbatim would render a filled answer in exactly the colour the
    template uses to mean "not filled in". A reader could not tell a field
    somebody answered from one nobody did - which is the same failure as a
    check reporting a pass it never made, in the document that leaves the
    building.

    Matched rather than assumed. A colour is dropped only where it is the
    colour of the text being replaced; a template that sets a brand colour on
    an empty value cell is stating how an answer should look, and that is kept.
    """
    found: set[str] = set()
    for paragraph in cell.findall("w:p", NS):
        for run in paragraph.findall("w:r", NS):
            if not "".join(node.text or "" for node in run.iter(f"{{{W}}}t")).strip():
                continue
            properties = run.find("w:rPr", NS)
            colour = properties.find("w:color", NS) if properties is not None else None
            if colour is not None:
                found.add(colour.get(f"{{{W}}}val", ""))
    return found


def _typed_as(cell: ET.Element, paragraph: ET.Element) -> bytes | None:
    """How text typed into this cell should look, as the template records it.

    Taken from the paragraph mark rather than from the runs already in the
    cell. The mark is Word's own answer to this question - it is what you get
    by clicking into the cell and typing - while the runs are whatever
    placeholder the template happens to carry, and most value cells carry none
    at all.

    Without this the written runs had no properties of their own, so every
    filled value fell back to the document default while the label beside it
    kept the template's typeface. On a plain template nobody could see it. On
    one with a typeface of its own, every answer in the report came out in a
    different font from the form around it.
    """
    mark = paragraph.find("w:pPr", NS)
    mark = mark.find("w:rPr", NS) if mark is not None else None
    if mark is None:
        return None
    mark = copy.deepcopy(mark)
    colour = mark.find("w:color", NS)
    if colour is not None and colour.get(f"{{{W}}}val", "") in _replaced_colours(cell):
        mark.remove(colour)
    return ET.tostring(mark)


def _write_cell(cell: ET.Element, value: str) -> None:
    """Replaces a cell's paragraphs with the value, in the cell's own formatting."""
    template_paragraph = cell.find("w:p", NS)
    properties = None
    run_properties = None
    if template_paragraph is not None:
        found = template_paragraph.find("w:pPr", NS)
        if found is not None:
            properties = ET.tostring(found)
        # Read before the paragraphs go, because it is partly derived from them.
        run_properties = _typed_as(cell, template_paragraph)

    for paragraph in cell.findall("w:p", NS):
        cell.remove(paragraph)

    # A table cell must end with at least one paragraph, so a blank value still
    # leaves one behind rather than producing a document Word will not open.
    for line in value.split("\n") or [""]:
        paragraph = ET.SubElement(cell, f"{{{W}}}p")
        if properties is not None:
            paragraph.append(ET.fromstring(properties))
        run = ET.SubElement(paragraph, f"{{{W}}}r")
        # Before the text, which is where the schema requires it.
        if run_properties is not None:
            run.append(ET.fromstring(run_properties))
        text = ET.SubElement(run, f"{{{W}}}t")
        text.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
        text.text = line


def parse(data: bytes, *, sources: dict[str, str] | None = None) -> tuple[str, list[dict]]:
    """Returns the document title and its sections.

    A field whose label is not in ``sources`` is left for the auditor rather
    than guessed at, which is what makes an unfamiliar template safe to accept.
    """
    lookup = sources or {}
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            xml = archive.read("word/document.xml")
    except (zipfile.BadZipFile, KeyError) as error:
        raise TemplateError("That file is not a readable Word document.") from error

    _, table = _table_of(xml)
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
