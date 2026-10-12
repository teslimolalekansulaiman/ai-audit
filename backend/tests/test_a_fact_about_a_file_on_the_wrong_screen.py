"""Five facts about the registers, banner-ed over the comparisons they do not touch.

A register whose supplier identifiers were replaced before it was sent, one
whose document references repeat, one written entirely negative: each is a fact
about the *file*, established before any check judged its contents. They were
rendered as an amber block at the top of the Reconciliation tab - above the
comparisons of the return against the documents, which none of them changes.

Anonymised identifiers do not move a total. Repeating document references do
not move a total. What they do is qualify the checks that read those fields,
and every one of those checks is on the validation screen.

It was never a decision. ``LooseObservations`` was written as the fallback for
an observation with no card to sit on, and the exception log handed its
observations upward and rendered none itself. So every observation fell through
to the fallback, and the fallback was mounted on the wrong tab.

The rail now pins each one to the top of its own document's section, matched on
``document`` against the section's ``document_kind`` - and on every tab, because
an observation qualifies a pass as much as a failure. A register nobody could
test on a field reads green on that field, and that is the reading this exists
to prevent.

This file pins what the move rests on, on the API and the engine rather than in
the component: a section declares the document it is about, every register an
observation can be about has such a section, and the observation still says
what it cost. If a section stops declaring its kind, every observation about
that register silently becomes homeless - not a crash and not a blank screen,
but a fact about a register filed under "About the files", away from the checks
that read it.
"""

from __future__ import annotations

import pytest

from app.domain.documents import DocumentKind
from app.investigation import schemas as S
from app.investigation.service import _SECTIONS
from app.rules.profile import ObservationKind, profile

from .spec_fixtures import case, row

#: The two the demo pack attaches. Not every document kind: a section is owed
#: to the files a case holds, and the class-wide version of this is the test
#: below that asks the profile engine itself what it can observe.
REGISTERS = {DocumentKind.SALES_REGISTER.value, DocumentKind.PURCHASE_REGISTER.value}

#: Enough lines for the profile to read the file as a file rather than as a
#: handful of odd rows. Below its own threshold it says nothing at all.
LINES = 78


def scrubbed(n: int = LINES, *, real: int = 0):
    """A register of n lines, `real` of which kept genuine supplier identifiers."""
    return [
        row(
            f"PI-{i:04d}",
            row_id=f"r{i}",
            counterparty_tax_id=f"30012345600{i:03d}" if i <= real else str(i),
            counterparty_name=(f"Riyadh Trading Company {i}" if i <= real else chr(64 + i % 26 + 1)),
        )
        for i in range(1, n + 1)
    ]


def negative(n: int = LINES):
    """A register written entirely the other way round."""
    from decimal import Decimal

    return [
        row(
            f"SI-{i:04d}",
            row_id=f"s{i}",
            amount_excl_vat=Decimal("-1000.00"),
            vat_charged=Decimal("-150.00"),
            total_incl_vat=Decimal("-1150.00"),
        )
        for i in range(1, n + 1)
    ]


async def _sections(client, case_id: str) -> dict:
    got = await client.get(f"/api/cases/{case_id}/investigation/validation")
    assert got.status_code == 200, got.text
    return {section["key"]: section for section in got.json()["sections"]}


class TestASectionSaysWhichFileItIsAbout:
    """What the routing matches on. A section that declares nothing sends every
    observation about its register to the fallback group."""

    @pytest.mark.asyncio
    async def test_the_registers_declare_their_document(self, client, investigated):
        sections = await _sections(client, investigated)
        declared = {section["document_kind"] for section in sections.values() if section["document_kind"]}
        assert REGISTERS <= declared

    def test_every_register_an_observation_can_be_about_has_one(self):
        """The class of gap rather than the two the demo pack happens to fill.
        A register slot added next year is covered without anybody remembering
        to enrol it here - and if it is added without a section, this says so
        rather than leaving its observations to be discovered in a fallback."""
        from app.rules import profile as engine

        housed = {dataset for _, _, _, dataset in _SECTIONS if dataset is not None}
        homeless = set(engine._REGISTERS) - housed
        assert not homeless, (
            f"{sorted(k.value for k in homeless)} can carry an observation and has no validation "
            "section, so that observation would be filed under 'About the files'."
        )

    @pytest.mark.asyncio
    async def test_the_vat_return_draws_its_own_section_for_its_observations(self, client, investigated):
        """The return regained a category, and its observations moved onto it.

        Its checks had been taken off this screen - it is the authority's record
        of what was filed, not something audited here - so no section was drawn
        and its observations landed under "About the files". The checks the
        return alone supports are back as checks of the uploaded copy: its
        totals against their boxes, each line's tax against its rate. So the
        return has a section again, declaring its document, and an observation
        about the export - a box the workbook did not carry, a sales box that
        came through negative, a copy that does not add up - sits on the
        return's own card beside the checks it qualifies.
        """
        sections = await _sections(client, investigated)
        drawn = {section["document_kind"] for section in sections.values()}
        assert DocumentKind.VAT_RETURN.value in drawn


class TestTheObservationSitsOnItsOwnFilesCard:
    """Which section it lands on, and the one thing that decides it.

    The rail matches ``observation.document`` against ``section.document_kind``
    and nothing else. Not the rules it qualifies: those are spec-engine ids -
    DATA-010, VAT-MATH-012 - and the sections on this screen hold the register
    rules, so matching on them would send every observation to the fallback
    while looking like it had routed them. What it lands beside is every check
    that read the same file, which is the reading an auditor needs: a register
    nobody could test on a field reads green on that field.
    """

    @pytest.mark.asyncio
    async def test_a_register_section_carries_the_checks_that_read_that_register(self, client, investigated):
        sections = await _sections(client, investigated)
        for section in sections.values():
            if section["document_kind"] not in REGISTERS:
                continue
            assert section["results"], (
                f"the {section['document_kind']} section holds no checks, so an observation "
                "pinned to the top of it would qualify nothing"
            )

    def test_and_the_rules_an_observation_names_are_not_what_decides_it(self):
        """Stated as a test because it is the mistake that reads as correct.
        An observation names spec rules; the sections hold register rules; and
        a rail that matched the two would file everything under the fallback
        while appearing to have routed it."""
        from app.rules.rulebook import rulebook

        declared = set(rulebook().by_id())
        for observation in profile(case(purchases=scrubbed())):
            if not observation.qualifies:
                continue
            assert set(observation.qualifies) <= declared, (
                f"{observation.kind} names a rule the spec does not declare"
            )


class TestBothKindsReachTheScreen:
    """A limitation and a remark are different things, and the rail draws both.

    Which of the two a file is read as is settled in ``app/rules/profile.py``
    and pinned where that lives. What is at stake here is narrower: the banner
    drew one block in one colour, and a rail that filtered to the ones
    withholding findings - the obvious way to colour it - would quietly drop
    the remarks that explain how to read the figures. Rule 2b's third line: an
    observation that withholds nothing is still shown.
    """

    def test_an_observation_that_withholds_findings_carries_its_reach(self):
        found = [o for o in profile(case(purchases=scrubbed())) if o.suppresses]
        assert found, "a wholly scrubbed register withheld nothing"
        for observation in found:
            assert observation.covers, (
                f"{observation.kind} withholds findings without naming the rows it reached"
            )

    def test_and_one_that_withholds_nothing_still_reaches_the_screen(self):
        """Rule 2b's third line. Deciding an all-negative register means a sign
        convention rather than a period of reversals would be inventing an
        accounting convention, so it withholds nothing - and is shown."""
        found = [o for o in profile(case(sales=negative())) if o.kind is ObservationKind.ALL_NEGATIVE]
        assert found, "an all-negative register raised no observation"
        for observation in found:
            assert not observation.suppresses
            assert not observation.covers

    def test_the_wire_carries_the_flag_the_colour_is_drawn_from(self):
        """Without it the rail has to guess from the wording, and a remark
        rendered as a limitation is a screen of amber over a file with nothing
        wrong with it."""
        for observation in (*profile(case(purchases=scrubbed())), *profile(case(sales=negative()))):
            out = S.DocumentObservationOut(**observation.as_dict())
            assert isinstance(out.suppresses, bool)
            assert out.suppresses is observation.suppresses


class TestTheObservationsStillCarryWhatTheyCost:
    def test_a_withheld_check_reports_how_much_it_could_not_assess(self):
        """Rule 2b. A withheld check that does not say how much of the
        population it could not reach is indistinguishable from one that looked
        and found nothing - which is the false pass the whole engine refuses."""
        for observation in profile(case(purchases=scrubbed())):
            if not observation.suppresses:
                continue
            out = S.DocumentObservationOut(**observation.as_dict())
            assert out.covers > 0, f"{out.kind} withholds findings without saying over how many rows"
            assert out.qualifies, f"{out.kind} withholds findings without naming any check"

    def test_every_observation_carries_a_sentence_and_a_consequence(self):
        """The rail shows the statement and the panel shows the consequence, so
        an observation missing either is a row an auditor cannot read. In the
        banner they were one paragraph and nothing depended on the split."""
        found = (*profile(case(purchases=scrubbed())), *profile(case(sales=negative())))
        assert found
        for observation in found:
            assert observation.statement.strip(), f"{observation.kind} states nothing"
            assert observation.consequence.strip(), f"{observation.kind} says nothing about what follows"

    def test_no_observation_reports_a_figure_against_the_taxpayer(self):
        """Rule 2b's first line: a limitation of the file is not a finding
        about the taxpayer, so it carries no amount. It now sits in a rail
        whose other rows all carry one, which is exactly where a figure would
        get added to make the column line up."""
        fields = set(S.DocumentObservationOut.model_fields)
        assert not fields & {"amount_affected", "vat_impact", "severity"}, (
            "an observation gained a column that belongs to a finding"
        )
        for observation in profile(case(purchases=scrubbed())):
            assert set(observation.as_dict()) <= fields | {"reach"}
