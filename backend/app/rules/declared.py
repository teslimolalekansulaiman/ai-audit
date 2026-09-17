"""How a module that is not a rule registry declares the checks it performs.

Two of the platform's four families of check are not rules and have no registry
to read. Whether a file came back in the shape it went out in, and how much of
each column the taxpayer actually filled, are both performed by a module rather
than by an entry in ``audit_rules_spec.json`` or a call to
:func:`app.rules.registry.rule` - and a catalogue that showed only what has a
registry would report those as not happening.

The obvious fix - writing a sentence for them in the catalogue - is the one
thing the catalogue must not do. A page assembled from the registries cannot
drift from what the engine runs; a page with two rows typed into it by hand can
drift the moment somebody changes the code beneath them and not the sentence.

So the module that performs the check declares it, here, beside the code that
performs it, and the catalogue reads the declaration. The sentence has the same
provenance as every other cell on the page: it came from the thing that runs.

This module imports nothing but the standard library, which is what lets both
``app.investigation.completeness`` and ``app.rules.coverage`` declare into it
without either of them depending on the catalogue that reads them.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class DeclaredCheck:
    """One check a module performs, in that module's own words."""

    #: The handle an auditor cites, in the same shape as a rule code.
    code: str
    name: str
    what_is_checked: str
    #: What a difference here means, and - the half worth stating - what it does
    #: not. Both of these families report facts about the *file*, and a screen
    #: that lets one read as a fact about the taxpayer has made the mistake the
    #: second working rule exists to stop.
    means: str = ""
    #: Documents whose arrival would settle it, where anything would. Empty
    #: where nothing the taxpayer could send changes the answer.
    settled_by: tuple[str, ...] = ()
