"""Which import regime a declaration is under, said once.

A declaration's regime is read from the figures the file states, never from a
judgement about what the goods were: whether the border collected tax on it,
and - where the file says - whether any was due. Three places asked this, each
in its own words: the comparison of regimes against the return, the readings
that put rule 24 and rule 26 to the investigator, and the border checks. They
agreed until the authority's customs extract taught one of them that nothing
collected is a deferral only where something was due, and the other two kept
reading every nil as deferred. A declaration due nothing was then a deferral
to the readings and nothing to the comparison, and an auditor working rule 26
was asked about goods the box-9 comparison never counted.

So the test lives here and the three call it.
"""

from __future__ import annotations

from enum import StrEnum

from ..domain.money import ZERO


class ImportRegime(StrEnum):
    #: The border collected tax.
    PAID = "PAID"
    #: Nothing collected, and either something was due or the file does not say
    #: what was. The second is the older reading, kept: a register that never
    #: states the tax due cannot tell a deferral from relief, and the regime
    #: comparison has always read its nils as deferrals.
    DEFERRED = "DEFERRED"
    #: Nothing collected and nothing due, as the file states it.
    NOTHING_DUE = "NOTHING_DUE"
    #: The file states no VAT figure for the declaration. In no regime - a blank
    #: read as a nil would move value into the deferred one and put it under a
    #: rule the taxpayer never engaged.
    UNSTATED = "UNSTATED"
    #: A negative figure: a reversal or a correction, which neither regime claims.
    OTHER = "OTHER"


def import_regime(line: object) -> ImportRegime:
    """The regime of one declaration line, view or stored row alike."""
    collected = getattr(line, "import_vat", None)
    if collected is None:
        return ImportRegime.UNSTATED
    if collected > ZERO:
        return ImportRegime.PAID
    if collected < ZERO:
        return ImportRegime.OTHER
    due = getattr(line, "expected_vat", None)
    if due is not None and due <= ZERO:
        return ImportRegime.NOTHING_DUE
    return ImportRegime.DEFERRED


def known_deferral(line: object) -> bool:
    """Deferred on the file's own word: nothing collected on tax it says was due."""
    due = getattr(line, "expected_vat", None)
    return import_regime(line) is ImportRegime.DEFERRED and due is not None
