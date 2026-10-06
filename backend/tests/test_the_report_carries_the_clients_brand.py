"""The audit report leaves the building looking like the client's document.

The platform does not compose a Word file of its own that resembles the
client's. It fills theirs: :func:`app.investigation.docx_template.fill` rewrites
``word/document.xml`` and copies every other part of the zip through untouched,
so the logo, the header, the theme and the styling are the template's own and
survive by construction rather than by being reproduced.

That is the right architecture and it was already here. What it did not cover
was the text the fill itself writes. Every written run went in with no
properties of its own, so a filled value fell back to the document default
while the label beside it kept the template's typeface. On a plain template
nobody could see it. The moment the template carried a typeface - ZATCA's is
Somar Light - every answer in the report came out in a different font from the
form around it.

And the half that matters more than looks: a template greys the guidance it
offers, and that grey sits on the paragraph mark as well as on the runs.
Carried through, an answer would have rendered in exactly the colour the
template uses to mean "nobody has filled this in" - a filled field
indistinguishable from an empty one, in a document that goes to a taxpayer
under a statutory process. The engine refuses that confusion everywhere else;
it must refuse it here.

Nothing in this module names a colour, a font or a field of the supplied
template as something the code should produce. Rule 1: the brand is read from
whatever document is supplied, and these tests assert that what went in comes
out, not that it was any particular thing.
"""

from __future__ import annotations

import io
import xml.etree.ElementTree as ET
import zipfile

import pytest

from app.investigation import docx_template
from app.investigation.report import FIELD_SOURCES, TEMPLATE_FILE

pytestmark = pytest.mark.anyio

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NS = {"w": W}


def _template() -> bytes:
    return TEMPLATE_FILE.read_bytes()


def _parts(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def _rows(data: bytes) -> list[ET.Element]:
    root = ET.fromstring(_parts(data)["word/document.xml"])
    table = root.find("w:body", NS).find("w:tbl", NS)
    return table.findall("w:tr", NS)


def _filled_everywhere(data: bytes) -> bytes:
    _, sections = docx_template.parse(data)
    values = {
        field["key"]: f"Answer for {field['label']}" for section in sections for field in section["fields"]
    }
    return docx_template.fill(data, values)


def _first_run(row: ET.Element):
    """The first run of a row's value cell, and its properties."""
    cells = row.findall("w:tc", NS)
    if len(cells) < 2:
        return None, None
    paragraph = cells[1].find("w:p", NS)
    run = paragraph.find("w:r", NS) if paragraph is not None else None
    return run, (run.find("w:rPr", NS) if run is not None else None)


def _attr(properties, tag: str, name: str = "w:val"):
    if properties is None:
        return None
    found = properties.find(tag, NS)
    return found.get(f"{{{W}}}{name.removeprefix('w:')}") if found is not None else None


def _text(element) -> str:
    return "".join(node.text or "" for node in element.iter(f"{{{W}}}t")) if element is not None else ""


class TestEveryPartButTheTextIsTheClients:
    """The fill rewrites one part of the zip. Everything else is theirs."""

    def test_nothing_outside_the_document_body_is_touched(self):
        before = _parts(_template())
        after = _parts(_filled_everywhere(_template()))

        assert set(after) == set(before) - {name for name in before if name.startswith("[trash]/")}
        for name, content in before.items():
            if name == "word/document.xml" or name.startswith("[trash]/"):
                continue
            assert after[name] == content, f"{name} was altered by the fill"

    def test_an_image_the_template_carries_comes_out_byte_identical(self):
        """A logo re-encoded is a logo somebody has to check."""
        before = _parts(_template())
        images = [name for name in before if name.startswith("word/media/")]
        if not images:
            pytest.skip("the supplied template carries no image")

        after = _parts(_filled_everywhere(_template()))
        for name in images:
            assert after[name] == before[name]

    def test_the_headers_and_footers_survive(self):
        before = _parts(_template())
        parts = [n for n in before if "header" in n or "footer" in n]
        if not parts:
            pytest.skip("the supplied template has no header or footer")

        after = _parts(_filled_everywhere(_template()))
        for name in parts:
            assert name in after

        body = after["word/document.xml"].decode("utf8")
        assert "headerReference" in body, "the body stopped pointing at its header"

    def test_the_banding_the_template_declares_is_unchanged(self):
        """A title band and section banding are the client's colours, not ours.

        Cell shading specifically. Paragraph shading is deliberately not
        asserted by count: a value cell offering five lines of guidance becomes
        one line when it is answered, and four paragraphs legitimately go with
        it. What must not move is the shading on the cells, which is what makes
        the document theirs on sight.
        """

        def banding(data: bytes) -> list[str]:
            root = ET.fromstring(_parts(data)["word/document.xml"])
            return sorted(
                shading.get(f"{{{W}}}fill") or ""
                for cell in root.iter(f"{{{W}}}tcPr")
                for shading in cell.findall("w:shd", NS)
            )

        before = banding(_template())
        assert before, "the supplied template declares no cell shading"
        assert banding(_filled_everywhere(_template())) == before

    def test_a_written_paragraph_keeps_the_cells_paragraph_properties(self):
        """The other half of the same question, asserted where it is true per
        paragraph rather than in total."""
        before = _rows(_template())
        after = _rows(_filled_everywhere(_template()))

        checked = 0
        for row_before, row_after in zip(before, after, strict=True):
            cells_before = row_before.findall("w:tc", NS)
            cells_after = row_after.findall("w:tc", NS)
            if len(cells_before) < 2 or len(cells_after) < 2:
                continue
            paragraph = cells_before[1].find("w:p", NS)
            declared = paragraph.find("w:pPr", NS) if paragraph is not None else None
            if declared is None:
                continue
            if not _text(cells_after[1]).startswith("Answer for"):
                continue
            for written in cells_after[1].findall("w:p", NS):
                assert written.find("w:pPr", NS) is not None
            checked += 1

        assert checked, "no value cell declared paragraph properties"


class TestAFilledValueLooksLikeTheDocumentAroundIt:
    """The half the fill writes itself, and the half it used to get wrong."""

    def test_a_value_is_written_in_the_cells_own_typeface(self):
        """It used to be written with no properties at all, so it fell back to
        the document default while its own label kept the template's face."""
        before = _rows(_template())
        after = _rows(_filled_everywhere(_template()))

        checked = 0
        for row_before, row_after in zip(before, after, strict=True):
            mark = row_before.findall("w:tc", NS)
            if len(mark) < 2:
                continue
            paragraph = mark[1].find("w:p", NS)
            pPr = paragraph.find("w:pPr", NS) if paragraph is not None else None
            declared = _attr(pPr.find("w:rPr", NS) if pPr is not None else None, "w:rFonts", "ascii")
            if not declared:
                continue
            _, properties = _first_run(row_after)
            if not _text(row_after.findall("w:tc", NS)[1]).startswith("Answer for"):
                continue
            assert _attr(properties, "w:rFonts", "ascii") == declared
            checked += 1

        assert checked, "no value cell declared a typeface, so nothing was proved"

    def test_a_value_does_not_inherit_the_colour_of_the_guidance_it_replaced(self):
        """The one that makes an answer unreadable as an answer.

        A template greys its own option lists. That grey is on the paragraph
        mark too, so carrying the mark through verbatim renders a filled
        answer in the colour that means "not filled in"."""
        before = _rows(_template())
        after = _rows(_filled_everywhere(_template()))

        checked = 0
        for row_before, row_after in zip(before, after, strict=True):
            cells = row_before.findall("w:tc", NS)
            if len(cells) < 2:
                continue
            greyed = {
                _attr(run.find("w:rPr", NS), "w:color")
                for paragraph in cells[1].findall("w:p", NS)
                for run in paragraph.findall("w:r", NS)
                if _text(run).strip()
            } - {None}
            if not greyed:
                continue
            _, properties = _first_run(row_after)
            assert _attr(properties, "w:color") not in greyed
            checked += 1

        assert checked, "the template offers no coloured guidance, so nothing was proved"

    def test_a_colour_the_template_declares_for_an_empty_cell_is_kept(self):
        """The other branch, and the reason the rule is matched rather than
        assumed: a template colouring an empty value cell is saying how an
        answer should look, and that is not guidance to be discarded."""
        root = ET.fromstring(_parts(_template())["word/document.xml"])
        table = root.find("w:body", NS).find("w:tbl", NS)

        painted = None
        for row in table.findall("w:tr", NS):
            cells = row.findall("w:tc", NS)
            if len(cells) < 2:
                continue
            if any(_text(p).strip() for p in cells[1].findall("w:p", NS)):
                continue  # not empty: that is the other test
            paragraph = cells[1].find("w:p", NS)
            pPr = paragraph.find("w:pPr", NS)
            if pPr is None:
                continue
            mark = pPr.find("w:rPr", NS)
            if mark is None:
                continue
            colour = ET.SubElement(mark, f"{{{W}}}color")
            colour.set(f"{{{W}}}val", "0E2447")
            painted = row
            break

        assert painted is not None, "no empty value cell to paint"
        cell = painted.findall("w:tc", NS)[1]
        docx_template._write_cell(cell, "An answer")

        run = cell.find("w:p", NS).find("w:r", NS)
        assert _attr(run.find("w:rPr", NS), "w:color") == "0E2447"


class TestSwappingTheTemplateChangedNothingElse:
    """A new template is a new file, not a migration - if it still binds."""

    def test_it_still_parses_into_sections_and_fields(self):
        title, sections = docx_template.parse(_template(), sources=FIELD_SOURCES)

        assert title
        assert sections
        assert sum(len(section["fields"]) for section in sections) > 0

    def test_the_fields_still_bind_to_the_case_rather_than_the_auditor(self):
        """Binding is by label. A reworded template silently stops populating -
        no crash and nothing invented, which is right, but also nothing filled.
        """
        _, sections = docx_template.parse(_template(), sources=FIELD_SOURCES)
        bound = [field for section in sections for field in section["fields"] if field["source"] != "auditor"]

        assert len(bound) >= 20, f"only {len(bound)} field(s) still populate from the case"

    def test_every_stored_key_is_still_a_key_of_this_template(self):
        """Report drafts are stored under `slug(label)`. A template whose
        labels moved would leave an auditor's edits resolving against nothing.
        """
        _, sections = docx_template.parse(_template(), sources=FIELD_SOURCES)
        keys = {field["key"] for section in sections for field in section["fields"]}

        assert len(keys) == sum(len(section["fields"]) for section in sections), "two fields share a key"


class TestItSurvivesTheRoute:
    async def test_the_downloaded_report_carries_the_brand(self, client, investigated):
        """End to end, because the parts that carry the brand are the parts no
        unit test of the filler ever looks at."""
        from tests.test_correspondence_outcome_report import _confirm_a_finding, _finalize

        # The same sequence the export tests use: an investigation cannot be
        # signed off while Criticals stand undecided, which is the engine
        # working rather than a fixture detail.
        await _confirm_a_finding(client, investigated)
        await _finalize(client, investigated)
        await client.post(f"/api/cases/{investigated}/investigation/report", json={})
        response = await client.get(f"/api/cases/{investigated}/investigation/report/export")

        assert response.status_code == 200
        before, after = _parts(_template()), _parts(response.content)
        for name, content in before.items():
            if name == "word/document.xml" or name.startswith("[trash]/"):
                continue
            assert after.get(name) == content, f"{name} did not survive the download"
