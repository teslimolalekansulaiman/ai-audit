"""A Word report must not quietly carry less than the draft it was approved from.

Two faults, one consequence.

The first is how a section heading is recognised. A template may bold its
headings by selecting the words and pressing B, or by applying a style that is
bold. Both are ordinary Word and the document looks identical, and only the
first was read - so a template built the second way parsed into one
undifferentiated section instead of six, and its headings were then treated as
fields an answer could be written into.

The second is what happens when a template cannot be read at all. The report is
drafted against a built-in fallback structure, which is the right thing to do -
a drafting screen that collapses helps nobody. But the fallback's field names
are not the template's, so writing that draft back into the template placed the
two labels they happen to share and silently dropped the other thirty-one. The
download succeeded. What arrived was a complete-looking document with the
answers missing, and the only way to notice was to read it against the screen.

So the fill refuses a value it cannot place, exactly rather than by proportion.
A draft built against this template places all of its values by construction;
one that cannot be placed means the draft and the document disagree about what
the fields are, and how large the disagreement is was never the point - "they
share nothing" would have let the thirty-two-blank document through.

Nothing here asserts anything about the supplied template's own content. The
structures these tests need are built by transforming whatever template is on
file, so they hold for the next one too.
"""

from __future__ import annotations

import io
import xml.etree.ElementTree as ET
import zipfile

import pytest

from app.investigation import docx_template
from app.investigation.docx_template import NS, TemplateError, W, bold_styles, parse
from app.investigation.report import FALLBACK_SECTIONS, TEMPLATE_FILE

pytestmark = pytest.mark.anyio


def _supplied() -> bytes:
    return TEMPLATE_FILE.read_bytes()


def _repack(parts: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in parts.items():
            archive.writestr(name, content)
    return out.getvalue()


def _parts(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def _style(declaration: str, parts: dict[str, bytes]) -> None:
    styles = parts["word/styles.xml"].decode("utf8")
    parts["word/styles.xml"] = styles.replace("</w:styles>", declaration + "</w:styles>").encode("utf8")


def bolded_by_style(data: bytes, style_id: str = "SectionHeading") -> bytes:
    """The supplied template, with every heading bolded by a style instead.

    Built by transforming the real document rather than written out here, so it
    is a template Word would actually produce and the test does not depend on
    what the supplied one happens to say.
    """
    parts = _parts(data)
    document = parts["word/document.xml"]
    docx_template._register_prefixes(document)
    root = ET.fromstring(document)
    table = root.find("w:body", NS).find("w:tbl", NS)

    for row in table.findall("w:tr", NS):
        for cell in row.findall("w:tc", NS):
            if not docx_template._is_bold(cell):
                continue
            for paragraph in cell.findall("w:p", NS):
                properties = paragraph.find("w:pPr", NS)
                if properties is None:
                    properties = ET.Element(f"{{{W}}}pPr")
                    paragraph.insert(0, properties)
                named = ET.SubElement(properties, f"{{{W}}}pStyle")
                named.set(f"{{{W}}}val", style_id)
                for run_properties in paragraph.iter(f"{{{W}}}rPr"):
                    for bold in run_properties.findall("w:b", NS):
                        run_properties.remove(bold)

    parts["word/document.xml"] = docx_template._serialise(root, document)
    _style(
        f'<w:style w:type="paragraph" w:styleId="{style_id}"><w:name w:val="Section Heading"/>'
        '<w:basedOn w:val="Normal"/><w:rPr><w:b/></w:rPr></w:style>',
        parts,
    )
    return _repack(parts)


class TestAHeadingIsAHeadingHoweverItWasBolded:
    def test_a_template_bolded_by_style_parses_into_the_same_sections(self):
        direct_title, direct = parse(_supplied())
        styled_title, styled = parse(bolded_by_style(_supplied()))

        assert styled_title == direct_title
        assert [s["title"] for s in styled] == [s["title"] for s in direct]
        assert [f["key"] for s in styled for f in s["fields"]] == [
            f["key"] for s in direct for f in s["fields"]
        ]

    def test_without_resolving_styles_it_collapsed(self):
        """The failure this replaced, asserted so the fix cannot quietly go.

        Everything fell into one catch-all section, and the headings became
        fields an answer could be written into.
        """
        styled = bolded_by_style(_supplied())
        _, correct = parse(styled)

        def only_direct_bold(cell, styles=frozenset()):
            return cell.find(".//w:b", NS) is not None

        original = docx_template._is_bold
        docx_template._is_bold = only_direct_bold
        try:
            _, collapsed = parse(styled)
        finally:
            docx_template._is_bold = original

        assert len(correct) > 1
        assert len(collapsed) == 1

    def test_bold_turned_off_is_not_bold(self):
        """`<w:b w:val="0"/>` is Word's way of saying not bold. Read as bold, a
        field becomes a heading and swallows the fields beneath it."""
        cell = ET.fromstring(
            f'<w:tc xmlns:w="{W}"><w:p><w:r><w:rPr><w:b w:val="0"/></w:rPr>'
            "<w:t>Taxpayer name</w:t></w:r></w:p></w:tc>"
        )

        assert docx_template._is_bold(cell) is False

    def test_a_bold_mark_in_an_empty_cell_is_not_a_heading(self):
        """It describes a paragraph mark, not words somebody emphasised."""
        cell = ET.fromstring(f'<w:tc xmlns:w="{W}"><w:p><w:pPr><w:rPr><w:b/></w:rPr></w:pPr></w:p></w:tc>')

        assert docx_template._is_bold(cell) is False

    def test_a_character_style_counts_too(self):
        cell = ET.fromstring(
            f'<w:tc xmlns:w="{W}"><w:p><w:r><w:rPr><w:rStyle w:val="Strong"/></w:rPr>'
            "<w:t>Audit Outcome</w:t></w:r></w:p></w:tc>"
        )

        assert docx_template._is_bold(cell, frozenset({"Strong"})) is True
        assert docx_template._is_bold(cell, frozenset()) is False


class TestResolvingWhichStylesAreBold:
    def _styles(self, body: str) -> bytes:
        return f'<w:styles xmlns:w="{W}">{body}</w:styles>'.encode()

    def test_a_style_inherits_bold_from_what_it_is_based_on(self):
        found = bold_styles(
            self._styles(
                '<w:style w:styleId="Base"><w:rPr><w:b/></w:rPr></w:style>'
                '<w:style w:styleId="Child"><w:basedOn w:val="Base"/></w:style>'
            )
        )

        assert found == frozenset({"Base", "Child"})

    def test_a_style_may_turn_it_back_off(self):
        found = bold_styles(
            self._styles(
                '<w:style w:styleId="Base"><w:rPr><w:b/></w:rPr></w:style>'
                '<w:style w:styleId="Quiet"><w:basedOn w:val="Base"/>'
                '<w:rPr><w:b w:val="0"/></w:rPr></w:style>'
            )
        )

        assert found == frozenset({"Base"})

    def test_a_cycle_does_not_hang(self):
        found = bold_styles(
            self._styles(
                '<w:style w:styleId="A"><w:basedOn w:val="B"/></w:style>'
                '<w:style w:styleId="B"><w:basedOn w:val="A"/></w:style>'
            )
        )

        assert found == frozenset()

    def test_a_template_with_no_styles_part_still_reads(self):
        """Direct bold is how every template read before this, and must keep working."""
        assert bold_styles(None) == frozenset()
        assert bold_styles(b"not xml at all") == frozenset()

        parts = _parts(_supplied())
        parts.pop("word/styles.xml", None)
        _, sections = parse(_repack(parts))
        assert sections


class TestAValueThatNamesNoFieldIsRefused:
    def test_a_draft_from_the_fallback_structure_is_refused(self):
        """The failure as it actually happened, end to end in one call."""
        keys = [
            block["key"]
            for section in FALLBACK_SECTIONS
            for block in section.get("fields", section.get("blocks", []))
        ]
        draft = {key: "Something the auditor wrote" for key in keys}

        with pytest.raises(TemplateError) as refused:
            docx_template.fill(_supplied(), draft)

        assert "name no field of the template on file" in str(refused.value)
        assert "Re-draft" in str(refused.value)

    def test_sharing_a_couple_of_labels_is_not_enough(self):
        """Why the test is exact. The fallback and the supplied template share
        two labels, so "they have nothing in common" would have let a document
        through carrying two answers out of thirty-four."""
        keys = {
            block["key"]
            for section in FALLBACK_SECTIONS
            for block in section.get("fields", section.get("blocks", []))
        }
        _, sections = parse(_supplied())
        offered = {field["key"] for section in sections for field in section["fields"]}

        assert keys & offered, "the two structures share nothing, so this proves nothing"
        assert keys - offered, "the two structures agree, so this proves nothing"
        with pytest.raises(TemplateError):
            docx_template.fill(_supplied(), {key: "x" for key in keys})

    def test_the_refusal_names_what_could_not_be_placed(self):
        with pytest.raises(TemplateError) as refused:
            docx_template.fill(_supplied(), {"a_field_that_went_away": "x"})

        assert "a_field_that_went_away" in str(refused.value)

    def test_a_draft_of_this_template_still_fills(self):
        _, sections = parse(_supplied())
        draft = {field["key"]: "An answer" for section in sections for field in section["fields"]}

        out = docx_template.fill(_supplied(), draft)

        assert b"An answer" in _parts(out)["word/document.xml"]

    def test_an_empty_draft_is_not_a_mismatch(self):
        """It asks for nothing, which is different from asking for the impossible."""
        assert docx_template.fill(_supplied(), {})

    def test_an_obsolete_key_carrying_nothing_costs_nothing(self):
        """A blank value is written nowhere either way, so refusing over one
        would stop a download for no gain."""
        assert docx_template.fill(_supplied(), {"a_field_that_went_away": ""})


class TestTheAuditorIsToldRatherThanHandedIt:
    async def test_the_download_refuses_and_says_why(self, client, investigated, tmp_path, monkeypatch):
        """A template replaced after the report was drafted.

        The realistic way the two drift apart, and the one the auditor can act
        on: the message has to say what to press, not what went wrong inside.
        """
        from app.investigation import report as report_service
        from tests.test_correspondence_outcome_report import _confirm_a_finding, _finalize

        await _confirm_a_finding(client, investigated)
        await _finalize(client, investigated)
        drafted = await client.post(f"/api/cases/{investigated}/investigation/report", json={})
        assert drafted.status_code == 201, drafted.text

        # Every label renamed: the same document, a different structure.
        parts = _parts(_supplied())
        document = parts["word/document.xml"].decode("utf8")
        for section in parse(_supplied())[1]:
            for field in section["fields"]:
                document = document.replace(f"<w:t>{field['label']}", f"<w:t>Renamed {field['label']}")
        parts["word/document.xml"] = document.encode("utf8")
        replaced = tmp_path / "replaced.docx"
        replaced.write_bytes(_repack(parts))
        monkeypatch.setattr(report_service, "TEMPLATE_FILE", replaced)

        response = await client.get(f"/api/cases/{investigated}/investigation/report/export")

        assert response.status_code == 503, response.text
        detail = response.json()["detail"]
        assert "Re-draft" in detail
        assert "name no field of the template on file" in detail

    async def test_an_unchanged_template_still_downloads(self, client, investigated):
        from tests.test_correspondence_outcome_report import _confirm_a_finding, _finalize

        await _confirm_a_finding(client, investigated)
        await _finalize(client, investigated)
        await client.post(f"/api/cases/{investigated}/investigation/report", json={})

        response = await client.get(f"/api/cases/{investigated}/investigation/report/export")

        assert response.status_code == 200
        assert response.content[:2] == b"PK"
