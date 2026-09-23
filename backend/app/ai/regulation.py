"""Where regulation comes from, once there is somewhere for it to come from.

Nothing in this platform holds the KSA VAT law, and nothing here invents it. The
port exists so that the capabilities built against it - the investigator citing a
basis for an issue, chat answering *which rule says that* - are written once and
keep working when a real corpus is connected. Swapping the implementation is a
configuration change; no agent, prompt or finding shape moves.

Until then :class:`NullRegulationSource` is bound, and it answers every query
with nothing. That is the honest answer and it has a designed consequence: a
finding's regulatory basis stays empty, the letter omits the reference, and the
report prints the template's own prompt for the auditor to fill. An issue is
allowed to have no citation. It is not allowed to have one we made up.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable


@dataclass(frozen=True, slots=True)
class RegulationHit:
    """One retrieved passage.

    ``reference`` is whatever the source calls it - an article number, a
    circular, a clause. It is never composed here from parts, because a
    plausible-looking citation is worse than none.

    ``citation_id`` is the identifier a finding must carry: unique, stable
    across re-ingestion, and resolvable back to a page of a specific version.
    A source that cannot mint one leaves it empty, and the guard then falls
    back to matching on ``reference``. Everything after it is provenance -
    which text, which version, which pages - and is empty for a source that
    does not track it.
    """

    reference: str
    title: str
    excerpt: str
    source: str
    score: float = 0.0

    citation_id: str = ""
    document_code: str = ""
    document_type: str = ""
    article: str = ""
    paragraph: str = ""
    language: str = ""
    version: str = ""
    effective_from: str = ""
    effective_to: str = ""
    page_start: int = 0
    page_end: int = 0


@runtime_checkable
class RegulationSource(Protocol):
    """A place regulation can be looked up."""

    async def search(self, query: str, *, top_k: int = 3) -> list[RegulationHit]:
        """Passages matching the query, best first. May be empty.

        Asynchronous because a real corpus is a database and a model call away.
        The null implementation ignores that and returns immediately.
        """
        ...

    def describe(self) -> str:
        """What this source is, as a clause: "No regulation source is configured"."""
        ...

    def subject(self) -> str:
        """The same thing as a noun phrase, for a sentence that gives it a verb.

        Both forms exist because neither works in both positions. "but no
        regulation source is configured" needs the clause; "... returned
        nothing for this query" needs the phrase, and using the clause there
        produces a sentence with two verbs and no punctuation between them.
        """
        ...


class NullRegulationSource:
    """The bound implementation while no corpus is configured."""

    async def search(self, query: str, *, top_k: int = 3) -> list[RegulationHit]:
        return []

    def describe(self) -> str:
        return "No regulation source is configured"

    def subject(self) -> str:
        return "No regulation source"

    @property
    def configured(self) -> bool:
        return False


def null_source() -> NullRegulationSource:
    return NullRegulationSource()


def is_configured(source: RegulationSource) -> bool:
    """Whether citations are possible at all under the current binding."""
    return getattr(source, "configured", True) is True
