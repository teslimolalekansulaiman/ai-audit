"""Whether two names are the same party, and how much of an answer that is.

One exclusion on this platform turns entirely on it. A credit described as
"TRANSFER TO ABC TRADING CO" leaves the comparison against declared sales only if
ABC Trading Co. is the taxpayer - and the description is the taxpayer's own word
about the taxpayer's own money. The accounts list already settles this where a
narrative names an account number. Where it names a company, nothing did.

**The comparison is exact after normalisation, and nothing else establishes
anything.** That is the whole discipline of this module. Two names that fold to
the same string are the same name written differently, which is a fact. Two
names that merely resemble each other are a question, and it is put to the
auditor rather than answered here - a threshold that quietly accepted "ABC
Trading" as "ABC Trading Est." would be the keyword defect one layer up, and the
thing it would silently do is take money out of a test.

What normalisation removes is what a registry, a bank and an invoice disagree
about while meaning the same company:

    diacritics, alef and ya variants, tatweel   from app.rag.text.fold
    the Arabic definite article                 الشركة and شركة
    legal form                                  ذ.م.م, LLC, Co, Est, W.L.L.
    the word "company" itself                   شركة / Company
    punctuation, case, runs of whitespace

What it deliberately does **not** do is transliterate. An entity writing itself
in Arabic on one statement and in English on the next is two names, both
recorded, rather than one romanisation this platform invented - any scheme
chosen here would be imposed on every name that followed, and the ones it got
wrong would fail silently as non-matches.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from difflib import SequenceMatcher

from ..rag.text import fold

#: Words that say what kind of company a company is, in both scripts.
#:
#: Removed from both sides before comparing, because a registry writes the legal
#: form, a bank narrative usually does not, and an invoice does whichever its
#: template does. They are not part of who the party is.
#:
#: Latin forms are matched with the dots already gone - punctuation is stripped
#: first - so "W.L.L.", "WLL" and "w l l" all arrive here as one token.
_LEGAL_FORMS: frozenset[str] = frozenset(
    {
        # Latin
        "co",
        "company",
        "corp",
        "corporation",
        "inc",
        "incorporated",
        "llc",
        "ltd",
        "limited",
        "plc",
        "wll",
        "llp",
        "lp",
        "est",
        "establishment",
        "ent",
        "enterprises",
        "trading",
        "group",
        "holding",
        "holdings",
        "factory",
        "factories",
        "branch",
        "sons",
        "bros",
        "brothers",
        "and",
        "for",
        "the",
        "of",
        # Arabic, after folding: ة becomes ه and the definite article is taken
        # off separately, so these are the forms that actually arrive.
        "شركه",
        "مؤسسه",
        "موسسه",
        "مصنع",
        "مجموعه",
        "قابضه",
        "محدوده",
        "مسؤوليه",
        "ذمم",
        "ذ",
        "م",
        "فرع",
        "اولاد",
        "واولاد",
        "تجاره",
        "للتجاره",
        "و",
        "في",
    }
)

#: The Arabic definite article, taken off the front of a word.
#:
#: Not :func:`app.rag.text.light_stem`, which requires three letters after the
#: article and is tuned for prose. A trade name is short - "التجارة" is ordinary
#: and "الأمل" is five letters - so the floor is lower here and the function is
#: its own rather than a parameter added to one written for a different job.
_ARTICLE = re.compile(r"^ال(?=..)")


def _tokens(name: str) -> tuple[str, ...]:
    """A name as the words that identify it, in the order it wrote them."""
    folded = fold(name or "")
    if not folded:
        return ()
    kept: list[str] = []
    for word in folded.split():
        word = _ARTICLE.sub("", word)
        if not word or word in _LEGAL_FORMS:
            continue
        kept.append(word)
    return tuple(kept)


def normalise(name: str | None) -> str:
    """One name in the form two of them are compared in.

    Empty where nothing identifying is left. That is a real answer and not a
    failure: a counterparty written as "شركة" or "LLC" and nothing else names
    no party, and comparing it with anything would match every company at once.
    Callers treat an empty normal form as "no name was given", which is what it
    is.
    """
    return " ".join(_tokens(name))


def same(left: str | None, right: str | None) -> bool:
    """Whether two names are the same party.

    Exact after normalisation, and nothing weaker. Two empty forms are not the
    same party - they are two names that say nothing - so this is false rather
    than trivially true, which is the answer that keeps an unnamed counterparty
    from matching an unnamed taxpayer.
    """
    a, b = normalise(left), normalise(right)
    return bool(a) and a == b


@dataclass(frozen=True, slots=True)
class Resemblance:
    """How close two names are, for a question - never for a conclusion.

    Carried as the two things an auditor can argue with: how many identifying
    words the names share, and how close the strings are. Deliberately not a
    confidence: a model's "0.87" is a number nobody can check, and these are
    both facts about the text that anybody can.
    """

    shared: int
    of: int
    ratio: float

    @property
    def close(self) -> bool:
        """Worth putting to the auditor as a candidate. Never worth acting on.

        The thresholds are not a decision boundary - nothing decides on this -
        they only bound how many candidates a screen offers. Set so that a name
        sharing every identifying word it has, or reading almost identically,
        is offered, and a name sharing one word of four is not.
        """
        if not self.of:
            return False
        return self.shared == self.of or self.ratio >= 0.85


def resembles(left: str | None, right: str | None) -> Resemblance:
    """How close two names are, without deciding anything.

    A near match is a question - "is ABC Trading Est. the same entity as ABC
    Trading Co.?" - and the auditor answers it. Accepting it here would let a
    threshold take money out of a test, which is the one thing the accounts list
    exists to stop somebody doing with a word.
    """
    a, b = _tokens(left), _tokens(right)
    if not a or not b:
        return Resemblance(0, 0, 0.0)
    shared = len(set(a) & set(b))
    return Resemblance(
        shared=shared,
        of=min(len(a), len(b)),
        ratio=SequenceMatcher(None, " ".join(a), " ".join(b)).ratio(),
    )


def matches_any(name: str | None, known: object) -> str:
    """The known name this one is, or empty.

    ``known`` is anything that holds normalised names - a set, a dict keyed on
    them. The membership is Python's and the reading was the model's, which is
    the split the account references already use.
    """
    key = normalise(name)
    if not key:
        return ""
    return key if key in known else ""


__all__ = ["Resemblance", "matches_any", "normalise", "resembles", "same"]
