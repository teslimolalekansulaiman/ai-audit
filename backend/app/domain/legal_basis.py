"""Which article of the law founds which finding.

**This table is not filled in.** It is meant to be, by a person who knows the
regulations, and the platform is built to behave correctly while it is empty.

The mapping used to be made by retrieval: a flag's topic tags were embedded, the
corpus was searched, and the highest-scoring passages became the finding's legal
basis and travelled on into the taxpayer's letter. Nobody chose them. Two runs
over identical evidence could cite differently, and a passage that merely shares
vocabulary with the flag ranks as well as the article that actually governs it -
a zero-rating evidence question was cited against the rule on time of supply,
because both mention exports.

That is the one property a tax authority cannot defend. Which article founds a
finding is a legal judgement, so it is written down and reviewed, and where it
has not been written down yet the answer is **nothing at all**. An empty basis
the auditor must complete is honest; a plausible article nobody selected is not.

Retrieval keeps its own job - showing an auditor what a passage says - and simply
no longer decides.

To fill this in, one row per code in ``app.investigation.flags.FLAG_DEFINITIONS``:
the instrument, the article, and what follows from it. ``unmapped()`` lists what
is still outstanding.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class LegalBasis:
    """One reviewed mapping from a finding to the provision that founds it."""

    #: The instrument as it is cited, e.g. "VAT Implementing Regulations".
    instrument: str
    #: The article within it, as written, e.g. "Article 33".
    article: str
    #: What follows where the finding is confirmed - an assessment, a
    #: disallowance, a record-keeping requirement. Free text, for the auditor.
    consequence: str = ""
    #: Who reviewed this mapping and when, so the table can be audited too.
    reviewed_by: str = ""
    reviewed_on: str = ""

    def reference(self) -> str:
        """The citation as it appears on a finding and in a letter."""
        return f"{self.instrument}, {self.article}"


#: The reviewed mapping, keyed by flag code. Deliberately empty: it is filled by
#: a specialist, and every code absent from it resolves to no basis at all.
BASIS: dict[str, LegalBasis] = {}


def basis_for(flag_code: str, *, table: dict[str, LegalBasis] | None = None) -> LegalBasis | None:
    """The provision founding this finding, or None where none is recorded.

    None is a real answer and not a failure. It means no one has yet decided
    what founds this finding, and the platform says so rather than supplying
    something that reads like an answer.
    """
    return (BASIS if table is None else table).get(flag_code)


def reference_for(flag_code: str) -> str:
    """The citation to record on a finding. Empty where nothing is reviewed."""
    basis = basis_for(flag_code)
    return basis.reference() if basis else ""


def unmapped(codes: Iterable[str]) -> list[str]:
    """Findings the platform can raise but cannot yet cite an article for.

    What a specialist needs in front of them, and what the platform needs in
    order to say how much of its own vocabulary is founded.
    """
    return sorted(code for code in codes if code not in BASIS)


__all__ = ["BASIS", "LegalBasis", "basis_for", "reference_for", "unmapped"]
