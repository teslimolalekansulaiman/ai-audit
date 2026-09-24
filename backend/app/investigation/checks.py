"""Every check this platform runs, and what each one asks of the regulations.

Four surfaces raise things an auditor acts on - validation rules, the
reconciliations, the flags an investigation opens, and the rules settled by
reading - and until now there was nowhere to stand and see all of them at once.
That is why the question "which article founds this?" had four different answers
and one of them was a similarity score.

So they are collected here, derived from the registries that already define them
rather than copied, and each carries two things:

``asks``
    What the check tests, as a clause completing "whether ...". This is what is
    put to the corpus. Not the check's topic words: "input tax, non-deductible,
    blocked expenses" retrieves everything about input tax, while "the input tax
    on a purchase may be deducted" is a question about a requirement, which is
    what the retrieval pipeline's first stage is built to read.

``declared``
    The articles somebody has already written down for it, where anybody has.
    The reading rules have them from :mod:`app.domain.rule_schedule`, transcribed
    verbatim from the approved schedule; the reconciliations have them from their
    own catalogue. The validation rules and the flags have none.

**The declared ones are the measurement.** Forty-six checks whose correct answer
is already recorded is a benchmark, and running retrieval over them says plainly
whether it finds the article a person would have chosen. Nothing else in this
codebase could answer that question, which is why the wrong articles went
unnoticed for as long as they did.

**A declared article is never overwritten by a retrieved one.** Where the
schedule says Article 50, the answer is Article 50, and retrieval's job there is
to be checked against it rather than to have an opinion.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import cache

from .basis import Subject
from .basis_store import INVESTIGATION, READINGS, RECONCILIATION, VALIDATION

#: How a declared article is written, wherever it was written. The schedule
#: writes "Article 50"; the reconciliation catalogue writes "Art. 14". Both mean
#: the same provision, and a comparison that treated them as different strings
#: would report every reconciliation as disagreeing with itself.
_ARTICLE = re.compile(r"(?:art(?:icle)?\.?)\s*(\d+)", re.IGNORECASE)


def article_numbers(declared: object) -> tuple[int, ...]:
    """The article numbers in whatever form somebody wrote them down."""
    if isinstance(declared, str):
        declared = (declared,)
    found: list[int] = []
    for item in declared or ():
        found.extend(int(match) for match in _ARTICLE.findall(str(item)))
    return tuple(dict.fromkeys(found))


@dataclass(frozen=True, slots=True)
class Check:
    """One thing the platform checks, and what founds it."""

    code: str
    surface: str
    title: str
    #: What it tests, completing "whether ...".
    asks: str
    #: What it is put to, where it is put to a population.
    population: str = ""
    #: Articles already written down for this check, as they were written.
    #: Empty where nobody has recorded one - which is an answer, not a gap to
    #: be filled by whatever retrieval happens to return.
    declared: tuple[str, ...] = ()
    #: Which instrument the declared articles belong to.
    instrument: str = ""
    #: Where the declared articles came from, so a reader can go and check.
    declared_source: str = ""
    notes: tuple[str, ...] = field(default_factory=tuple)

    @property
    def subject(self) -> Subject:
        return Subject(code=self.code, title=self.title, asks=self.asks, population=self.population)

    @property
    def declared_numbers(self) -> tuple[int, ...]:
        return article_numbers(self.declared)

    @property
    def has_declared_basis(self) -> bool:
        return bool(self.declared_numbers)


def _readings() -> list[Check]:
    """The schedule's own rules, with the articles it records against them.

    Five of the twenty-seven carry no article. That is the schedule's answer
    and it is kept: a rule left without one is not a rule whose article nobody
    has got around to finding.

    They are here rather than in the platform's catalogue because they are not
    the platform's checks - they are the document the platform is written to,
    and their articles are the measurement everything else is scored against.
    """
    from ..domain import rule_schedule

    return [
        Check(
            code=f"SCHEDULE-{row.number}",
            surface=READINGS,
            title=f"Rule {row.number} - {row.document}",
            asks=_clause(row.rule),
            population=row.document,
            declared=tuple(row.articles),
            instrument=rule_schedule.INSTRUMENT,
            declared_source=rule_schedule.SOURCE,
            notes=(() if row.articles else ("The schedule records no article against this rule.",)),
        )
        for row in rule_schedule.schedule()
    ]


@cache
def _reconciliation_articles() -> dict[str, tuple[str, ...]]:
    """The articles each reconciliation declares, read from its own catalogue.

    Deliberately not from ``CatalogueCheck.regulatory_tags``, although a
    reconciliation's articles do arrive there. That field means two different
    things: articles for a reconciliation and topic words for a flag, and a
    caller that read it as articles either way would report ZERO-VAT-TREATMENT
    as founded on "zero rated, exempt, export, evidence".
    """
    from ..rules.recon_catalogue import CATALOGUE

    items = CATALOGUE if isinstance(CATALOGUE, dict) else dict(enumerate(CATALOGUE))
    found: dict[str, tuple[str, ...]] = {}
    for spec in items.values():
        kind = getattr(spec.kind, "value", str(spec.kind))
        found[kind] = tuple(spec.legal or ())
        found[spec.title] = tuple(spec.legal or ())
    return found


#: Which family of the platform's catalogue lands on which surface here.
#:
#: Completeness is folded into validation: a check on whether the file is whole
#: is still a check an auditor reads on the validation screen, and giving it a
#: surface of its own would put one row on a page by itself.
_SURFACES: dict[str, str] = {
    "VALIDATION": VALIDATION,
    "COMPLETENESS": VALIDATION,
    "RECONCILIATION": RECONCILIATION,
    "INVESTIGATION": INVESTIGATION,
}


def _platform() -> list[Check]:
    """Every check the platform declares, from its own catalogue.

    Read from :func:`app.rules.catalogue.every_check` rather than re-derived
    from the registries behind it. A second enumeration would drift from the
    All Rules screen, and a check missing from one of them is a check whose
    basis nobody can ask about - which is how this went unnoticed in the first
    place.
    """
    from ..rules.catalogue import every_check

    articles = _reconciliation_articles()
    found = []
    for check in every_check():
        family = getattr(check.family, "value", str(check.family))
        surface = _SURFACES.get(family, VALIDATION)
        declared = articles.get(check.code, ()) if check.source == "reconciliation" else ()
        found.append(
            Check(
                code=check.code,
                surface=surface,
                title=check.name or check.what_is_checked or check.code,
                asks=_clause(check.expected_condition or check.what_is_checked or check.code),
                population=", ".join(check.also_requires or ()),
                declared=declared,
                instrument="Implementing Regulations" if declared else "",
                declared_source=(
                    "app.rules.recon_catalogue, the 'legal' field on each specification" if declared else ""
                ),
                notes=(
                    ()
                    if declared
                    else (f"No article is recorded against this check in the {check.source} registry.",)
                ),
            )
        )
    return found


def _clause(text: str) -> str:
    """One sentence of a registry's prose, as a clause a question can take.

    The registries write full sentences and questions; a query reads better as
    the thing being asked about. Trimmed rather than rewritten, because the
    words are the registry's and paraphrasing them here would put a second
    description of every check in a second place.
    """
    said = (text or "").strip().split("\n")[0].strip()
    for mark in (". ", "? "):
        if mark in said:
            said = said.split(mark)[0]
    said = said.rstrip(" .?").strip()
    for opener in ("does the ", "does ", "whether the ", "whether "):
        if said.lower().startswith(opener):
            said = said[len(opener) :]
            break
    return said or "the check's requirement is met"


@cache
def catalogue() -> tuple[Check, ...]:
    """Every check on every surface, in the order the surfaces are worked."""
    return tuple(_platform() + _readings())


def by_surface(surface: str) -> tuple[Check, ...]:
    return tuple(check for check in catalogue() if check.surface == surface)


def by_code(code: str) -> Check | None:
    return next((check for check in catalogue() if check.code == code), None)


def with_declared_basis() -> tuple[Check, ...]:
    """The checks whose correct article somebody has already written down.

    The measurement set. Retrieval is right or wrong about these in a way that
    can be counted, and everything that can be counted about it is counted
    against them.
    """
    return tuple(check for check in catalogue() if check.has_declared_basis)


__all__ = [
    "Check",
    "article_numbers",
    "by_code",
    "by_surface",
    "catalogue",
    "with_declared_basis",
]
