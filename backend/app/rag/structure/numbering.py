"""Reading the number off a legal heading.

Arabic legislation numbers its articles in words, not digits: the fifty-third
article of the Implementing Regulations is *المادة الثالثة والخمسون*, and no
``53`` appears anywhere on the line. An auditor asking "what does Article 53
say" is asking about that heading, so the two have to meet somewhere, and this
is where.

The vocabulary here is the Arabic ordinal system, not anything about VAT or
about the documents that happen to be loaded. Both grammatical genders are
accepted because the noun decides which is used - *المادة* is feminine and
*الفصل* is masculine - and both the nominative and genitive forms of the tens
are accepted because either may appear depending on the sentence the heading
was written into.

Digits are read too, in either script, so a document that numbers its articles
``المادة 53`` or ``Article 53`` needs no separate path.
"""

from __future__ import annotations

import re

from ..text import fold, normalise_digits


def _fold(word: str) -> str:
    """The form the tables below are keyed by.

    Folding through the search normalisation means one entry covers every
    spelling of a word that differs only in diacritics, alef form or final ya -
    which, across a corpus written by different drafters over eight years, is
    most of the variation there is.
    """
    return fold(word)


#: 1-10, both genders. The ordinal for 1 has two stems (أول / حادي), and only
#: the second one is used in compounds - "الحادية والعشرون", never "الأولى
#: والعشرون" - so both are listed.
_UNITS: dict[str, int] = {}
for _forms, _value in (
    (("الأولى", "الأول", "الحادية", "الحادي", "أولى", "أول"), 1),
    (("الثانية", "الثاني", "ثانية", "ثان"), 2),
    (("الثالثة", "الثالث", "ثالثة", "ثالث"), 3),
    (("الرابعة", "الرابع", "رابعة", "رابع"), 4),
    (("الخامسة", "الخامس", "خامسة", "خامس"), 5),
    (("السادسة", "السادس", "سادسة", "سادس"), 6),
    (("السابعة", "السابع", "سابعة", "سابع"), 7),
    (("الثامنة", "الثامن", "ثامنة", "ثامن"), 8),
    (("التاسعة", "التاسع", "تاسعة", "تاسع"), 9),
    (("العاشرة", "العاشر", "عاشرة", "عاشر"), 10),
):
    for _form in _forms:
        _UNITS[_fold(_form)] = _value

#: The teen marker. "الخامسة عشرة" is 15: unit plus ten, written as two words.
_TEEN_MARKERS = {_fold(form) for form in ("عشرة", "عشر", "عشرةَ")}

#: Tens, in both the nominative and the genitive/accusative form. Legal drafting
#: uses either depending on the surrounding sentence, and a heading may be
#: quoted in a table of contents in the other one.
_TENS: dict[str, int] = {}
for _forms, _value in (
    (("العشرون", "العشرين", "عشرون", "عشرين"), 20),
    (("الثلاثون", "الثلاثين", "ثلاثون", "ثلاثين"), 30),
    (("الأربعون", "الأربعين", "أربعون", "أربعين"), 40),
    (("الخمسون", "الخمسين", "خمسون", "خمسين"), 50),
    (("الستون", "الستين", "ستون", "ستين"), 60),
    (("السبعون", "السبعين", "سبعون", "سبعين"), 70),
    (("الثمانون", "الثمانين", "ثمانون", "ثمانين"), 80),
    (("التسعون", "التسعين", "تسعون", "تسعين"), 90),
):
    for _form in _forms:
        _TENS[_fold(_form)] = _value

#: Hundreds, for the documents long enough to need them.
_HUNDREDS: dict[str, int] = {}
for _forms, _value in (
    (("المائة", "المئة", "مائة", "مئة"), 100),
    (("المائتان", "المائتين", "مائتان", "مائتين", "المئتان", "المئتين"), 200),
    (("الثلاثمائة", "ثلاثمائة", "الثلاثمئة"), 300),
    (("الأربعمائة", "أربعمائة", "الأربعمئة"), 400),
    (("الخمسمائة", "خمسمائة", "الخمسمئة"), 500),
):
    for _form in _forms:
        _HUNDREDS[_fold(_form)] = _value

#: Conjunction and the "after" that introduces a hundreds part.
_AND = _fold("و")
_AFTER = {_fold("بعد"), _fold("مكرر")}

#: English ordinals, for a translated or originally English source.
_ENGLISH_UNITS = {
    "first": 1,
    "second": 2,
    "third": 3,
    "fourth": 4,
    "fifth": 5,
    "sixth": 6,
    "seventh": 7,
    "eighth": 8,
    "ninth": 9,
    "tenth": 10,
    "eleventh": 11,
    "twelfth": 12,
    "thirteenth": 13,
    "fourteenth": 14,
    "fifteenth": 15,
    "sixteenth": 16,
    "seventeenth": 17,
    "eighteenth": 18,
    "nineteenth": 19,
}
_ENGLISH_TENS = {
    "twentieth": 20,
    "twenty": 20,
    "thirtieth": 30,
    "thirty": 30,
    "fortieth": 40,
    "forty": 40,
    "fiftieth": 50,
    "fifty": 50,
    "sixtieth": 60,
    "sixty": 60,
    "seventieth": 70,
    "seventy": 70,
    "eightieth": 80,
    "eighty": 80,
    "ninetieth": 90,
    "ninety": 90,
    "hundredth": 100,
    "hundred": 100,
}

_DIGITS = re.compile(r"\d+")


def parse_number(phrase: str) -> int | None:
    """The integer a numbering phrase denotes, or ``None``.

    ``None`` is a real answer and the caller must handle it: a heading whose
    number cannot be read is recorded with the heading text and no number,
    rather than being given a guessed one. A wrong article number is worse than
    an absent one - it sends an auditor to the wrong provision and looks right.
    """
    if not phrase:
        return None

    digits = _DIGITS.search(normalise_digits(phrase))
    if digits:
        value = int(digits.group())
        return value if value > 0 else None

    tokens = [token for token in _fold(phrase).split() if token]
    if not tokens:
        return None

    lowered = [token.lower() for token in tokens]
    if any(token in _ENGLISH_UNITS or token in _ENGLISH_TENS for token in lowered):
        return _parse_english(lowered)
    return _parse_arabic(tokens)


def _parse_arabic(tokens: list[str]) -> int | None:
    unit: int | None = None
    tens: int | None = None
    hundreds: int | None = None
    teen = False
    seen = False

    for token in tokens:
        # The conjunction is written joined to the following word.
        stripped = token[1:] if token.startswith(_AND) and token[1:] in _TENS else token

        if stripped in _UNITS and unit is None:
            unit, seen = _UNITS[stripped], True
        elif stripped in _TEEN_MARKERS:
            teen, seen = True, True
        elif stripped in _TENS and tens is None:
            tens, seen = _TENS[stripped], True
        elif stripped in _HUNDREDS and hundreds is None:
            hundreds, seen = _HUNDREDS[stripped], True
        elif stripped in _AFTER:
            continue

    if not seen:
        return None

    total = 0
    if hundreds:
        total += hundreds
    if tens:
        total += tens
    if teen:
        total += 10
    if unit:
        total += unit
    # "المائة" alone is 100; "الأولى بعد المائة" is 101. Both fall out of the
    # sum above, but a phrase that resolved to nothing is not a number.
    return total or None


def _parse_english(tokens: list[str]) -> int | None:
    total = 0
    seen = False
    for token in tokens:
        for part in token.replace("-", " ").split():
            if part in _ENGLISH_UNITS:
                total += _ENGLISH_UNITS[part]
                seen = True
            elif part in _ENGLISH_TENS:
                value = _ENGLISH_TENS[part]
                total = total * value if value == 100 and total else total + value
                seen = True
    return total if seen and total else None


def read_leading_number(text: str) -> tuple[int | None, str, str]:
    """Splits ``text`` into the number it opens with and everything after it.

    Returns ``(value, label, remainder)``. Only tokens the ordinal grammar
    recognises are taken, which is what separates a heading from a
    cross-reference: *المادة الخامسة: التسجيل* opens with an ordinal and
    nothing else, while *المادة الخامسة عشرة من هذه اللائحة* runs straight on
    into a sentence. Both parse to a number if you let them; only the first one
    is a heading.
    """
    tokens = [token for token in collapse(text).split() if token]
    if not tokens:
        return None, "", ""

    taken = 0
    #: A number is written one way or the other. Once the phrase has started in
    #: words, a figure that follows is not part of it - it is the superscript
    #: marker of the footnote that records which decree amended the article,
    #: and reading it as the number turns Article 8 into Article 142.
    started_in_words = False
    for token in tokens:
        folded = _fold(token)
        is_digit = _DIGITS.fullmatch(normalise_digits(token).strip("().-–—")) is not None
        if is_digit and started_in_words:
            break
        stripped = folded[1:] if folded.startswith(_AND) and folded[1:] in _TENS else folded
        recognised = (
            is_digit
            or stripped in _UNITS
            or stripped in _TEEN_MARKERS
            or stripped in _TENS
            or stripped in _HUNDREDS
            or stripped in _AFTER
            or folded.lower() in _ENGLISH_UNITS
            or folded.lower() in _ENGLISH_TENS
        )
        if not recognised:
            break
        started_in_words = started_in_words or not is_digit
        taken += 1

    if taken == 0:
        return None, "", collapse(text)

    label = " ".join(tokens[:taken])
    # A trailing "بعد" with nothing after it belongs to the title, not the number.
    while taken > 1 and _fold(tokens[taken - 1]) in _AFTER:
        taken -= 1
        label = " ".join(tokens[:taken])
    return parse_number(label), label, " ".join(tokens[taken:])


def collapse(text: str) -> str:
    return " ".join(text.split())


def format_arabic_ordinal(value: int) -> str | None:
    """The feminine Arabic ordinal for a number, for matching a heading.

    Used to turn "Article 53" typed by an auditor into the phrase the document
    actually carries. Returns ``None`` past what the tables cover rather than
    assembling something that may not be how the drafter wrote it.
    """
    if value < 1:
        return None
    feminine = {
        1: "الأولى",
        2: "الثانية",
        3: "الثالثة",
        4: "الرابعة",
        5: "الخامسة",
        6: "السادسة",
        7: "السابعة",
        8: "الثامنة",
        9: "التاسعة",
        10: "العاشرة",
    }
    tens_word = {
        20: "العشرون",
        30: "الثلاثون",
        40: "الأربعون",
        50: "الخمسون",
        60: "الستون",
        70: "السبعون",
        80: "الثمانون",
        90: "التسعون",
    }
    compound_unit = {
        1: "الحادية",
        2: "الثانية",
        3: "الثالثة",
        4: "الرابعة",
        5: "الخامسة",
        6: "السادسة",
        7: "السابعة",
        8: "الثامنة",
        9: "التاسعة",
    }

    if value <= 10:
        return feminine[value]
    if value < 20:
        return f"{compound_unit[value - 10]} عشرة"
    if value <= 99:
        tens, unit = divmod(value, 10)
        base = tens_word[tens * 10]
        return base if unit == 0 else f"{compound_unit[unit]} و{base}"
    return None
