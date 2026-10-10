"""Where else on a case the words of an account's name are used.

An account's name is often the least informative thing about it. `EBL` says
nothing a reader can classify; the case may say a great deal - an interest line
on the exempt purchases listing, a commitment fee on the purchase register, a
deposit on the bank statement, each carrying the same three letters. Whether
those lines and the account are about the same thing is a judgement, and it is
the model's to propose and the auditor's to confirm. Finding them is not: it is
counting, and it lives here.

**Rare is counted from the case.** No list of words worth looking up and no list
of words to ignore - either would be tuned to the files somebody had seen. A
word is looked up when few of the case's own lines use it: at least one, and no
more than a fifth of them. A word a fifth of the lines use is a word the case
uses about itself - the tax, a supplier prefix, a month - and the lines it would
pull in describe the case rather than the account. The lower bound of three
lines keeps a small case from having no rare words at all.

**Words, not fragments.** A word is a run of letters, or of letters and digits
together, in any script. A code such as `AA16` stays one word: splitting it
would make every line naming `AA16`, `AA17` and `AA18` a line about an account
called `AA Company`. Runs of digits alone are figures and dates, not words, and
single characters say nothing.

**What is said is bounded and says so.** Each account carries at most a few
lines, drawn from as many different documents as hold one, and the whole
request carries at most a budget of them. An account the budget ran out before
is counted, so the prompt can say it was not looked up rather than letting an
absence read as "nothing else on the case mentions this".
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

#: A word: letters, or letters and digits together, in any script.
_WORD = re.compile(r"[^\W_]+")

#: A word used by more than one line in this many describes the case rather
#: than one account. See the module docstring.
ONE_IN = 5

#: The fewest lines a word may be used by and still count as rare, so a case of
#: ten lines has rare words at all.
FLOOR = 3

#: Lines quoted for any one account.
PER_ACCOUNT = 3

#: Lines quoted across a whole request. A chart of four hundred accounts is
#: already a long request; this keeps what the lines add to it below what the
#: accounts themselves take.
BUDGET = 200

#: A line is quoted to this many characters. Its words are the evidence, and a
#: description running to a paragraph is still identified by its start.
WIDTH = 200


@dataclass(frozen=True, slots=True)
class CaseLine:
    """One line of a document on the case, as words and the figures beside them."""

    #: Which document it is on, in the words the screen uses for it.
    source: str
    #: The words on the line, verbatim: a counterparty and a description, a
    #: bank narrative, a trader and the goods.
    text: str
    #: The figures the line states, already labelled - "net 1,250.00",
    #: "deposit 375,000,000.00". Given as the file states them.
    figures: tuple[str, ...] = ()
    on: date | None = None

    def rendered(self) -> str:
        """The line as a prompt states it: where it is, when, what it says."""
        text = " ".join(self.text.split())
        if len(text) > WIDTH:
            text = text[: WIDTH - 1].rstrip() + "…"
        where = ", ".join([self.source, *([self.on.isoformat()] if self.on else []), *self.figures])
        return f"{where}: {text}"


@dataclass(frozen=True, slots=True)
class Quoted:
    """One rare word of an account's name, and the lines on the case using it."""

    word: str
    #: How many of the case's lines use it.
    used_by: int
    #: How many lines the case has with words on them.
    of: int
    lines: tuple[CaseLine, ...]


def words(text: str | None) -> list[str]:
    """The words of a piece of text, in order and folded for comparison."""
    found = []
    for word in _WORD.findall(text or ""):
        if word.isdigit() or len(word) < 2:
            continue
        found.append(word.casefold())
    return found


class CaseWords:
    """Which of a case's lines use which words, counted once."""

    def __init__(self, lines: Sequence[CaseLine]):
        self.lines = [line for line in lines if words(line.text)]
        self._using: dict[str, list[int]] = defaultdict(list)
        for index, line in enumerate(self.lines):
            for word in dict.fromkeys(words(line.text)):
                self._using[word].append(index)
        self.ceiling = max(FLOOR, len(self.lines) // ONE_IN)
        self._spent = 0

    def used_by(self, word: str) -> int:
        return len(self._using.get(word.casefold(), ()))

    def rare(self, word: str) -> bool:
        return 0 < self.used_by(word) <= self.ceiling

    def quoting(self, *names: str | None) -> tuple[Quoted, ...] | None:
        """The rare words of an account's code and name, with lines using them.

        Rarest first, because the rarest word is the most specific; and the
        lines spread across documents before any one of them is used twice,
        because a word used on the bank statement, the purchase register and a
        listing says more than the same word three times on one.

        None, rather than nothing, where the account has rare words and the
        budget for lines is spent: "not looked up" and "nothing else on the
        case uses these words" are different answers.
        """
        candidates = sorted(
            {word for name in names for word in words(name) if self.rare(word)},
            key=lambda word: (self.used_by(word), word),
        )
        if not candidates:
            return ()
        if self._spent >= BUDGET:
            return None

        quoted: list[Quoted] = []
        room = min(PER_ACCOUNT, BUDGET - self._spent)
        shown: set[int] = set()
        for word in candidates:
            if room <= 0:
                break
            picked = _spread([i for i in self._using[word] if i not in shown], self.lines, room)
            if not picked:
                continue
            shown.update(picked)
            room -= len(picked)
            quoted.append(
                Quoted(
                    word=word,
                    used_by=self.used_by(word),
                    of=len(self.lines),
                    lines=tuple(self.lines[i] for i in picked),
                )
            )
        self._spent += sum(len(entry.lines) for entry in quoted)
        return tuple(quoted)


def _spread(indices: list[int], lines: Sequence[CaseLine], room: int) -> list[int]:
    """Up to ``room`` of these lines, one per document before a second from any."""
    by_source: dict[str, list[int]] = defaultdict(list)
    for index in indices:
        by_source[lines[index].source].append(index)
    picked: list[int] = []
    depth = 0
    while len(picked) < room and any(len(found) > depth for found in by_source.values()):
        for found in by_source.values():
            if len(found) > depth and len(picked) < room:
                picked.append(found[depth])
        depth += 1
    return sorted(picked)


def figure(label: str, value: Decimal | None) -> tuple[str, ...]:
    """One labelled figure for a line, or nothing where the file left it empty."""
    return () if value is None else (f"{label} {value:,.2f}",)


def joined(*parts: str | None) -> str:
    """The words of a line from its separate fields, skipping the empty ones."""
    return " | ".join(part.strip() for part in parts if part and part.strip())


def lines_of(views: Iterable[tuple[str, object]]) -> list[CaseLine]:
    """Every line with words on it, from the documents a case holds.

    Takes the rule engine's own views, labelled, so this reads exactly what the
    checks read and nothing a second loader might read differently.
    """
    from ..rules.registry import BankView, CustomsView, RegisterView

    found: list[CaseLine] = []
    for source, view in views:
        if isinstance(view, RegisterView):
            for row in view.rows:
                found.append(
                    CaseLine(
                        source=source,
                        text=joined(row.counterparty_name, row.description),
                        figures=figure("net", row.amount_excl_vat) + figure("VAT", row.vat_charged),
                        on=row.invoice_date,
                    )
                )
        elif isinstance(view, BankView):
            for line in view.lines:
                found.append(
                    CaseLine(
                        source=source,
                        text=joined(line.description, line.counterparty_ref),
                        figures=figure("deposit", line.deposit_amount)
                        + figure("withdrawal", line.withdrawal_amount),
                        on=line.transaction_date,
                    )
                )
        elif isinstance(view, CustomsView):
            for line in view.lines:
                found.append(
                    CaseLine(
                        source=source,
                        text=joined(line.trader_name, line.description),
                        figures=figure("value", line.customs_value) + figure("VAT", line.import_vat),
                        on=line.declaration_date,
                    )
                )
    return found
