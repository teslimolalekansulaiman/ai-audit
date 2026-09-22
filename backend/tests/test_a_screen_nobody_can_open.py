"""A component that calls the API and that nothing renders.

The Audit Copilot was finished. The agent, its tools, the guards, the
persistence, the endpoints and the panel were all written and all tested - 32
tests passing against `app/ai/chat.py` and `app/investigation/chat_service.py`.
`CaseChat` and `CaseChatButton` were exported from their file, and no file in
the application imported either of them. The feature existed and no auditor
could reach it, for as long as nobody happened to grep for it.

Nothing catches that. TypeScript is satisfied: the component compiles, its
props type-check, its imports resolve. `oxlint` is satisfied: the symbols are
exported, so they are used. The build is satisfied: tree-shaking drops the
file and the bundle gets smaller, which if anything looks like a good sign.
The tests are satisfied, because the half that was wired is the half with the
tests.

So the property is checked here, in the same way this repository checks its
other source-level rules - by reading the files rather than by running them,
because there is no frontend test runner and inventing one to hold a
thirty-line rule would cost more than the rule is worth.

**The rule is narrow on purpose.** Not every exported component has to be
reachable: an icon nobody draws yet is dead code, and dead code is a tidiness
question. A component that *fetches* is different. It has an endpoint behind
it, that endpoint has a service behind it, and that service has tests. If
nothing renders the component then the whole column is dark, and the tests
underneath it go on passing and go on proving nothing about what anybody can
use.
"""

import pathlib
import re

SRC = pathlib.Path(__file__).resolve().parents[2] / "frontend" / "src"

#: Reachable from no other file, and known to be so.
#:
#: One entry, and it earns it by being superseded rather than unfinished.
#: `IssuePanel` was the decision panel before `IssueDetailPanel` replaced it;
#: what it offers is offered better elsewhere, and the file is a leftover rather
#: than a feature waiting to be connected. Deleting it is a judgement for
#: whoever owns that screen, so it is named here instead of quietly passing.
SUPERSEDED: frozenset[str] = frozenset({"IssuePanel"})

_EXPORTED = re.compile(r"^export function ([A-Z]\w*)", re.M)
_NAMED_IMPORT = re.compile(r"import\s+(?:type\s+)?\{([^}]*)\}\s+from", re.S)
_DEFAULT_IMPORT = re.compile(r"import\s+([A-Z]\w*)\s+from")


def _fetches(text: str) -> bool:
    """Whether this file talks to the backend at all."""
    return "investigationApi" in text or re.search(r"\bapi\.\w", text) is not None


def _survey() -> tuple[dict[str, str], set[str]]:
    exported: dict[str, str] = {}
    imported: set[str] = set()
    for path in sorted(SRC.rglob("*.tsx")):
        text = path.read_text()
        if _fetches(text):
            for name in _EXPORTED.findall(text):
                exported[name] = path.relative_to(SRC).as_posix()
        for block in _NAMED_IMPORT.findall(text):
            for piece in block.split(","):
                imported.add(piece.split(" as ")[0].strip())
        imported.update(_DEFAULT_IMPORT.findall(text))
    return exported, imported


def test_every_component_that_fetches_is_rendered_by_something() -> None:
    exported, imported = _survey()
    unreachable = {
        name: where for name, where in exported.items() if name not in imported and name not in SUPERSEDED
    }

    assert unreachable == {}, (
        "these call the API and nothing renders them, so the endpoints behind "
        "them cannot be reached: "
        + ", ".join(f"{name} ({where})" for name, where in sorted(unreachable.items()))
    )


def test_the_survey_actually_finds_components() -> None:
    """A guard on the guard.

    Both halves are regexes over other people's files. Rename a hook, move the
    source directory, change how the client is imported, and this quietly
    matches nothing - at which point it passes for ever and is worse than not
    existing, because it looks like coverage.
    """
    exported, imported = _survey()

    assert len(exported) > 20, f"only {len(exported)} fetching components found; the scan is broken"
    assert len(imported) > 100, f"only {len(imported)} imports found; the scan is broken"


def test_the_copilot_panel_is_mounted() -> None:
    """The case this was written for, pinned by name.

    The general rule above would catch it again, but a failure reading "some
    component is unreachable" is a slower thing to act on than one naming the
    Copilot - and this is the component whose disconnection cost the most.
    """
    _, imported = _survey()

    assert "CaseChat" in imported
    assert "CaseChatButton" in imported
