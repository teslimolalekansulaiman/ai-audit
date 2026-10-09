"""Binding a real file's columns to the canonical schema, at runtime.

No column name is ever assumed. The same taxpayer will send a different layout
next quarter, two clients on the same accounting system will export different
headers, and a register that arrives clean once will arrive with a title row and
a merged cell the time after. So the header row is found, each header is matched
to a canonical field by its vocabulary, and the result is one of three things -
never a guess.

**Resolved.** One field, one column, confidently.

**Ambiguous.** Two fields want the same column, or one field's best two
candidates are too close to separate. "VAT" on a purchase register could be the
input VAT or the rate; "Amount" could be net or gross. The auditor is asked, and
their answer is remembered.

**Unresolved.** A required field matched nothing. That is a Critical
field-mapping failure and it stops before a single rule runs, because every
validation result computed on a mis-bound column is confidently wrong and looks
exactly like a correct one.

A confirmed mapping is stored as a profile keyed by a hash of the header row.
The same export format then resolves automatically next quarter, and a changed
one misses the hash and comes back for confirmation - which is the behaviour
worth having, because a format that changed silently is precisely when a column
moves under you.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher
from enum import StrEnum
from functools import lru_cache

from ..domain.documents import DocumentKind
from .canonical import CanonicalField, FieldType, mappable_fields, required_fields, schema_for

#: At or above this a match is acted on without asking.
CONFIDENT = 0.85

#: The header is the alias, written out. Nothing is asked about these.
EXACT = 0.999

#: Below this a header is not considered a candidate at all.
PLAUSIBLE = 0.60

#: Character similarity between a heading and an alias that share no word
#: counts only from here: a misspelling of the same word ("invocie"), not two
#: different words that happen to share letters ("country" and "account").
TYPO = 0.80

#: Two candidates closer than this cannot be separated on score, so the auditor
#: decides. Deliberately generous: a wrong column bound silently is far more
#: expensive than one confirmation.
INDISTINGUISHABLE = 0.08

#: Rows scanned when looking for the header. Registers carry a title, a period
#: line, a blank row and sometimes a logo before the real one.
HEADER_SCAN = 15

#: A heading that is only part of one word of a longer alias, and leaves another
#: of the alias's words unsaid. Offered, and never bound without asking.
PARTIAL = 0.80


class Resolution(StrEnum):
    """How a canonical field was bound, if it was."""

    #: Matched confidently on the header vocabulary.
    MATCHED = "MATCHED"
    #: Taken from a stored profile for this exact header row.
    PROFILE = "PROFILE"
    #: The auditor said which column it is.
    CONFIRMED = "CONFIRMED"
    #: The headings could not say, and the file's own arithmetic did: a trial
    #: balance's unlabelled debit/credit pairs, placed by opening plus movement
    #: equalling closing on every account. See :mod:`app.ingest.tiers`.
    PROVED = "PROVED"
    #: The headings could not say, and a model read it from what the cells
    #: hold - checked against the file before it was used, and never taken for
    #: an auditor's answer. See :mod:`app.ai.sheet_reader`.
    READ_BY_MODEL = "READ_BY_MODEL"
    #: Candidates exist but cannot be separated. Needs a person.
    AMBIGUOUS = "AMBIGUOUS"
    #: Nothing plausible in this file.
    UNRESOLVED = "UNRESOLVED"
    #: The fields that make this one redundant are all bound, so nothing reads
    #: it. Distinct from UNRESOLVED, which says the file has no such column:
    #: this says the file may well have one and it would change nothing.
    NOT_NEEDED = "NOT_NEEDED"


@dataclass(frozen=True, slots=True)
class Candidate:
    """One column that might be a given field."""

    column_index: int
    header: str
    confidence: float


@dataclass(frozen=True, slots=True)
class FieldBinding:
    """What became of one canonical field."""

    field: str
    resolution: Resolution
    column_index: int | None = None
    header: str = ""
    confidence: float = 0.0
    #: Populated when ambiguous, so the auditor chooses rather than types.
    candidates: tuple[Candidate, ...] = ()
    #: Why it could not be settled, in words an auditor can act on.
    note: str = ""
    #: The auditor said this layout does not carry the field. An answer, kept
    #: with the layout like a column is, so the same headings are not asked
    #: about again - and apart from a field nothing was ever offered for, which
    #: nobody answered and a better vocabulary may yet find.
    absent: bool = False

    @property
    def bound(self) -> bool:
        return self.column_index is not None

    def as_dict(self) -> dict:
        return {
            "field": self.field,
            "resolution": self.resolution.value,
            "column_index": self.column_index,
            "header": self.header,
            "confidence": round(self.confidence, 3),
            "candidates": [
                {"column_index": c.column_index, "header": c.header, "confidence": round(c.confidence, 3)}
                for c in self.candidates
            ],
            "note": self.note,
            "absent": self.absent,
        }


@dataclass(frozen=True, slots=True)
class Mapping:
    """The whole binding for one sheet."""

    document_kind: DocumentKind
    header_row: int | None
    headers: tuple[str, ...]
    fingerprint: str
    bindings: tuple[FieldBinding, ...] = ()

    def by_field(self) -> dict[str, FieldBinding]:
        return {binding.field: binding for binding in self.bindings}

    def column_of(self, field_name: str) -> int | None:
        binding = self.by_field().get(field_name)
        return binding.column_index if binding else None

    @property
    def ambiguous(self) -> tuple[FieldBinding, ...]:
        return tuple(b for b in self.bindings if b.resolution is Resolution.AMBIGUOUS)

    @property
    def unresolved_required(self) -> tuple[FieldBinding, ...]:
        """Required fields with no column, less those the parser derives.

        A field derived from others that are bound is not missing in the sense
        that stops a file: the reading has something to build it from. Still
        absent, and reported so; just not a reason to read nothing. Only where
        nothing was offered for it: a column that might be the field is still a
        question, and "not in this file" is the answer that lets it be derived.
        """
        required = set(required_fields(self.document_kind))
        bound = {b.field for b in self.bindings if b.bound}
        derivable = {
            f.name
            for f in mappable_fields(self.document_kind)
            if f.excused_by and all(name in bound for name in f.excused_by)
        }
        return tuple(
            b
            for b in self.bindings
            if b.field in required
            and not b.bound
            and not (b.field in derivable and b.resolution is Resolution.UNRESOLVED)
        )

    @property
    def figures_unbound(self) -> bool:
        """Whether a sheet that has money columns bound none of them.

        A document this engine reads is one it can add up, and a sheet whose
        codes and names bound while every figure column did not is a file that
        parses, produces rows, and answers nothing.

        Nothing used to send that anywhere. An optional field the vocabulary
        failed on is UNRESOLVED rather than AMBIGUOUS, and the confirmation
        screen asks about required fields and ambiguous ones - so a trial
        balance headed "Op. Bal Dr" and "Cl. Bal Cr" went through, bound its
        account codes, and arrived on the validation screen as a file with
        eleven declared fields absent and no way for anybody to fix it.

        Reported here rather than as a failure, because the file is not
        malformed and refusing it would be refusing a real trial balance over a
        heading. It is a question for a person, which is what this screen is.
        """
        money = [f for f in mappable_fields(self.document_kind) if f.type is FieldType.MONEY]
        if not money:
            return False
        bound = {b.field for b in self.bindings if b.bound}
        return not any(f.name in bound for f in money)

    @property
    def complete(self) -> bool:
        """Every required field bound, nothing ambiguous, and figures to read."""
        return not self.unresolved_required and not self.ambiguous and not self.figures_unbound

    @property
    def unmapped_headers(self) -> tuple[str, ...]:
        """Columns of this sheet that no canonical field was bound to.

        The other half of the mapping report, and the half nothing used to say.
        An absent field is a column the schema expected and the file did not
        supply; an unmapped header is a column the file supplied and the schema
        has no field for - a duty the engine does not read, a reference number
        the taxpayer's system adds, or a column the vocabulary simply failed to
        recognise. All three are the same fact to an auditor asking whether this
        file is the shape the engine thinks it is, and the last of them is a gap
        in the engine rather than in the file. Reporting the headers verbatim is
        what makes that arguable: nothing here decides which of the three it is.
        """
        bound = {b.column_index for b in self.bindings if b.column_index is not None}
        return tuple(
            header for index, header in enumerate(self.headers) if index not in bound and str(header).strip()
        )

    def failure(self) -> str | None:
        """The Critical field-mapping failure, if there is one.

        Required fields only. An optional field nobody could find is a reason
        some rules will not run, reported where those rules are - not a reason
        to refuse the file.
        """
        if self.header_row is None:
            return (
                f"No header row was found in the first {HEADER_SCAN} rows. The sheet may be a "
                "different document type, or its headers may sit further down."
            )
        missing = self.unresolved_required
        if not missing:
            return None
        names = ", ".join(_readable(b.field) for b in missing)
        return (
            f"Required column(s) could not be identified: {names}. "
            "Confirm which column holds each, or attach a file that includes them - "
            "nothing is analysed on a guessed column."
        )

    def as_dict(self) -> dict:
        return {
            "document_kind": self.document_kind.value,
            "header_row": self.header_row,
            "headers": list(self.headers),
            "fingerprint": self.fingerprint,
            "bindings": [binding.as_dict() for binding in self.bindings],
            "complete": self.complete,
            "unmapped_headers": list(self.unmapped_headers),
        }

    @classmethod
    def from_dict(cls, stored: dict) -> Mapping | None:
        """A mapping read back from what :meth:`as_dict` wrote.

        Used to put an auditor's confirmation against the mapping the file
        actually produced, rather than against one re-derived from a sheet that
        may since have been replaced.
        """
        kind = stored.get("document_kind")
        if not kind:
            return None
        try:
            document_kind = DocumentKind(kind)
        except ValueError:
            return None
        return cls(
            document_kind=document_kind,
            header_row=stored.get("header_row"),
            headers=tuple(stored.get("headers") or ()),
            fingerprint=stored.get("fingerprint", ""),
            bindings=tuple(
                FieldBinding(
                    field=item["field"],
                    resolution=Resolution(item["resolution"]),
                    column_index=item.get("column_index"),
                    header=item.get("header", ""),
                    confidence=float(item.get("confidence") or 0.0),
                    candidates=tuple(
                        Candidate(
                            column_index=c["column_index"],
                            header=c.get("header", ""),
                            confidence=float(c.get("confidence") or 0.0),
                        )
                        for c in item.get("candidates") or ()
                    ),
                    note=item.get("note", ""),
                    absent=bool(item.get("absent")),
                )
                for item in stored.get("bindings") or ()
            ),
        )


# ------------------------------------------------------------------- normalising
#: Marks that carry no distinction in a column heading: short vowels, the
#: sukun and shadda, the superscript alif, and the tatweel used to stretch a
#: word for typesetting.
_ARABIC_MARKS = re.compile(r"[\u0610-\u061a\u064b-\u065f\u0670\u06d6-\u06ed\u0640]")

#: Letters Arabic writes more than one way, folded to one. Every pair here is
#: the same word in the same column of the same kind of file: a bank writes
#: فتره and the schema says فترة, one export writes الإجمالي with the hamza and
#: the next writes الاجمالي without it. Latin text has been getting this since
#: the first line of this function - "strip accents" is exactly this operation
#: for é and e - and Arabic was getting none of it, so two spellings of one
#: heading compared as two different headings and the second went unmapped.
_ARABIC_FOLD = str.maketrans(
    {
        "أ": "ا",
        "إ": "ا",
        "آ": "ا",
        "ٱ": "ا",
        "ة": "ه",
        "ى": "ي",
        "ئ": "ي",
        "ؤ": "و",
        # Persian letter forms, which some regional exports emit for Arabic.
        "ک": "ك",
        "ی": "ي",
    }
)


def fold(text: str) -> str:
    """Arabic orthography reduced to what a heading actually distinguishes."""
    return _ARABIC_MARKS.sub("", text).translate(_ARABIC_FOLD)


def normalise_header(value: object) -> str:
    """Lowercase, strip accents and punctuation, collapse whitespace.

    Also drops the decoration accounting exports add - a trailing unit, a
    currency in brackets, a leading index - so ``3. Net Amount (SAR)`` and
    ``net amount`` are the same header.
    """
    if value is None:
        return ""
    text = unicodedata.normalize("NFKC", str(value)).strip().lower()
    text = re.sub(r"^\s*\d+\s*[.)\-]\s*", "", text)
    # The riyal in every spelling, and the two foreign codes a register has
    # been seen to carry beside it. Short on purpose rather than by neglect:
    # the point of dropping a currency is that the heading then matches a
    # vocabulary nobody writes one into, and an unlisted marker leaves the
    # heading carrying an extra token - which loses to a riyal column stating
    # the same figure and binds on its own where there is none. The riyal's
    # spellings are the half that has to be complete, because a riyal column
    # that keeps its marker loses to a foreign one that lost its.
    text = re.sub(r"\((?:sar|usd|eur|ر\.س|ر[يی]ال)\)", " ", text)
    text = re.sub(r"[._/\\|\-()\[\]:*#,]+", " ", text)
    text = re.sub(r"\s+", " ", text)
    return fold(text.strip())


#: The riyal, as a header writes it.
#:
#: The one currency this module recognises, and the only one it needs to: the
#: return is denominated in riyals, so of two columns holding the same figure
#: it is the riyal one that every box on the return is comparable with. No list
#: of foreign currencies is kept - a header either says riyals or it does not,
#: and what the other column is denominated in changes nothing about which of
#: the two this engine can read.
#:
#: Written out rather than reduced to the two letters, because those two
#: letters sit inside ordinary words a heading really uses - "رسوم", fees,
#: carries them - and a heading that happens to contain them has not named a
#: currency. What counts is the abbreviation as an abbreviation, the word
#: itself, or the sign.
_RIYAL = re.compile(r"(?<![a-z])sar(?![a-z])|ر\s*\.\s*س|ر\s+س|ريال|\ufdfc", re.IGNORECASE)


def fingerprint(headers: list[object]) -> str:
    """A stable identity for one header row.

    Order-sensitive on purpose: two files with the same column names in a
    different order are different layouts, and binding by position is exactly
    what a profile does.
    """
    joined = "\x1f".join(normalise_header(header) for header in headers)
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()[:32]


# ---------------------------------------------------------------------- scoring
#: Words that reverse what the rest of the header says. Both of the strong
#: signals below - the alias appearing whole inside the header, and either
#: string containing the other - are signals about *overlap*, and overlap is
#: exactly what a negated header has with its opposite: "total excluding VAT"
#: contains "total", and "non recoverable VAT" contains "recoverable".
#:
#: This is not a vocabulary of meanings, which no list could close. It is the
#: handful of tokens that invert one, and a header carrying one that its alias
#: does not is not that alias however much text they share.
_NEGATORS: frozenset[str] = frozenset(
    {
        "excluding",
        "excludes",
        "exclusive",
        "excl",
        "without",
        "before",
        "less",
        "minus",
        "not",
        "non",
        "غير",
        "بدون",
        "قبل",
        "دون",
        "ناقص",
    }
)


def negates(text: str) -> bool:
    """Whether a normalised header or alias carries a reversing word."""
    return any(token in _NEGATORS for token in text.split())


#: Words that say a figure is not the riyal one: the amount before conversion,
#: the rate it was converted at, the currency it was invoiced in. The same trap
#: as the negators from the other side. "Amount Due" is two letters short of
#: "amount ccy" by similarity and "Tax Rate" one short of "fx rate", and in both
#: the heading without the word names a different figure - a riyal amount, a
#: tax rate. So an alias carrying one of these reads only a heading that does.
#:
#: One direction only. A heading that says it is foreign may still be the only
#: column holding a figure, and which field takes it is the tie-breaking's
#: business (see :func:`_prefer_the_riyal`); this keeps the fields that exist
#: for the foreign side from being offered every riyal column on the sheet.
#:
#: Not a list of currencies. A code in brackets is dropped before matching, and
#: which currency a column is in says nothing about whether it was converted;
#: these are the words a heading uses to say that it was.
_FOREIGN_WORDS: frozenset[str] = frozenset(
    fold(word)
    for word in (
        "ccy",
        "fcy",
        "fx",
        "foreign",
        "currency",
        "exchange",
        "conversion",
        "عملة",
        "العملة",
        "بالعملة",
        "أجنبية",
        "الأجنبية",
        "صرف",
        "الصرف",
        "التحويل",
    )
)


def says_foreign(text: str) -> bool:
    """Whether a normalised header or alias names the foreign side of a line."""
    return any(token in _FOREIGN_WORDS for token in text.split())


#: How short the shorter of two strings may be before one containing the other
#: stops being evidence. A serial column headed "م" is inside "مدين", inside
#: "العملية", and inside most of the Arabic vocabulary - it scored 0.88 for the
#: transaction date and 0.88 for the debit column, tied with the real debit
#: column, and left both unbound. One or two characters shared with a longer
#: word is a coincidence in any language; the real containments this branch
#: exists for - "مدين" inside "المدين", "total" inside "total amount" - are all
#: well clear of it.
SHORTEST_CONTAINMENT = 3


def score(header: str, alias: str) -> float:
    """How strongly a header reads as a given alias.

    The alias is folded here rather than at the point it is written down: the
    schemas are literals an author types in ordinary orthography, and the
    header has already been through :func:`normalise_header`. Folding one side
    and not the other is what made the two spellings of a heading miss.
    """
    alias = fold(alias)
    if not header or not alias:
        return 0.0
    if header == alias:
        return 1.0
    if negates(header) != negates(alias):
        # One says "not" and the other does not. A register headed
        # "الإجمالي غير شامل للضريبة" - the total *excluding* tax - used to be
        # claimed by the gross column at 0.9, because the word الإجمالي sits
        # inside it; the real gross column was then left unmapped and the net
        # column reported missing. The two name opposite figures, so whatever
        # text they share is not evidence.
        return 0.0
    if says_foreign(alias) and not says_foreign(header):
        # An alias for the foreign side reading a heading that does not say it
        # is foreign. "Amount Due" was offered as the amount before conversion
        # on every register carrying one, which put a question to the auditor
        # about a column the file never had.
        return 0.0

    header_tokens, alias_tokens = header.split(), alias.split()
    if alias_tokens and set(alias_tokens) <= set(header_tokens):
        # The alias appears whole inside the header. Longer aliases matching
        # this way are stronger evidence: "customer vat number" inside
        # "customer vat number (trn)" says more than "vat" inside anything.
        return min(0.98, 0.86 + 0.04 * len(alias_tokens))
    if (alias in header or header in alias) and min(len(alias), len(header)) >= SHORTEST_CONTAINMENT:
        if header in alias and _says_less(header_tokens, alias_tokens):
            return PARTIAL
        return 0.88
    ratio = SequenceMatcher(None, header, alias).ratio()
    if ratio < TYPO and not set(header_tokens) & set(alias_tokens):
        # Letters in common between words that are not the same word. "Country"
        # read as "account" at 0.71, so every purchase listing carrying the
        # supplier's country was asked whether that column was the ledger
        # account; "import type" read as the importer's VAT number, and a
        # customs extract's "TIN Cont" as the country of origin. None of those
        # was a question anybody needed to answer, and each one left a card that
        # had read its file correctly showing it was waiting on the auditor. A
        # misspelling of the same word still reads, at the similarity a typo
        # leaves, and a heading sharing a word with the alias is unaffected.
        return 0.0
    return ratio


def _says_less(header_tokens: list[str], alias_tokens: list[str]) -> bool:
    """Whether a heading found inside an alias leaves one of its words unsaid.

    Containment exists for a heading that is the alias with something around
    it - "المدين" for "مدين", "account" for "account type". It also matched a
    heading that is only a piece of one word of the alias while the alias goes
    on to say something the heading does not: "خصم", discount, sits inside
    "للخصم" in "قابل للخصم", deductible, and the discount column of a purchase
    register was bound as the recoverable flag at full confidence. A heading
    whose words are all words of the alias still counts; one that matched
    inside a word, beside an alias word it never touched, is offered and asked
    about rather than bound.
    """
    if set(header_tokens) <= set(alias_tokens):
        return False
    joined = " ".join(header_tokens)
    return any(joined not in token and token not in joined for token in alias_tokens)


@dataclass(frozen=True, slots=True)
class ColumnShape:
    """What a column's own cells look like, counted - never what they mean.

    Read from the sheet's body by the caller that has it. The headings are
    usually the stronger evidence and decide the binding; what a heading cannot
    rule out is a column whose cells could never be the field. A column of
    amounts headed "Transaction Value" was offered as the debit/credit marker,
    and a column of words can be headed like an amount - so a candidate the
    cells contradict is not offered at all. Shape only: which cells read as
    numbers, as yes/no, and how many different values there are.
    """

    filled: int = 0
    numbers: int = 0
    #: Of the numbers, those that are small whole numbers - the shape a code
    #: written as a number takes (1 for debit, 2 for credit), and the shape an
    #: amount almost never does.
    small_whole: int = 0
    flags: int = 0
    #: Cells that read as a date.
    dates: int = 0
    distinct: int = 0


#: How much of a column has to read as the field's type for the cells to say
#: nothing against it. Half: only a column that is mostly something else
#: contradicts a field. An amount column carries the odd note, a short sheet
#: gives one stray word a large share, and a candidate refused on a near thing
#: is a required column reported missing.
_HALF = 0.5
#: How much of a column has to be numbers before it is read as numbers at all,
#: for the one test that turns on it - a category written as figures.
_MOSTLY = 0.8
#: Different values above which a numeric column is figures rather than codes.
#: A category may be written as a number, but not as a dozen different ones.
_CODES = 10
#: Rows from which a column carrying one value throughout is a fact about the
#: sheet rather than about each line.
_ONE_VALUE_FROM = 5


def fits(canonical: CanonicalField, shape: ColumnShape | None) -> bool:
    """Whether a column's cells could be this field, on their shape alone.

    An empty column contradicts nothing. Only contradictions count: a column
    that could be the field is left to the headings to decide.
    """
    if shape is None or shape.filled == 0:
        return True
    if canonical.type in (FieldType.MONEY, FieldType.QUANTITY, FieldType.RATE):
        return shape.numbers >= shape.filled * _HALF
    if canonical.type is FieldType.FLAG:
        return shape.flags >= shape.filled * _HALF
    if canonical.type is FieldType.DATE:
        # A date field reads dates. A column of Hijri dates written as text is
        # the declaration's own calendar and is read into a field of its own;
        # offered for the Gregorian date it tied with the column that is one.
        return shape.dates >= shape.filled * _HALF
    if canonical.type is FieldType.CATEGORY and shape.numbers >= shape.filled * _MOSTLY:
        return shape.distinct <= _CODES and shape.small_whole >= shape.numbers * _MOSTLY
    if canonical.varies and shape.filled >= _ONE_VALUE_FROM:
        return shape.distinct > 1
    return True


def _prefer_filled(found: list[Candidate], filled: frozenset[int]) -> list[Candidate]:
    """A column the file never fills loses a tie to one it does.

    A tie, and nothing more. The mapper sees headings and never values, which
    is usually right - a register may carry a supply-category column that is
    legitimately blank all the way down, and some unrelated column that reads
    faintly as one, and the heading is the better evidence there.

    What the heading cannot settle is two columns that read equally well when
    the file has only ever put anything in one of them. A statement headed
    "وصف العملية" - description of the transaction - and "معلومات العملية" -
    information about it - fills the second on every row and the first on none,
    and binding the first is a population of 188 blank narratives that every
    semantic check then reads and finds nothing in.
    """
    best_filled = max((c.confidence for c in found if c.column_index in filled), default=None)
    if best_filled is None:
        return found
    return [c for c in found if c.column_index in filled or c.confidence > best_filled]


def _prefer_the_riyal(found: list[Candidate], raw: list[str]) -> list[Candidate]:
    """Of two columns the heading cannot tell apart, the one that says riyals.

    A register exported from a system holding a foreign currency beside the
    reporting one carries every money column twice - "Invoice Amount (SAR)"
    next to "Invoice Amount (USD)" - and the currency is the only thing
    separating them. :func:`normalise_header` drops it, which is right for
    matching a heading against a vocabulary nobody writes a currency into, and
    leaves the pair indistinguishable: both read as the field exactly, neither
    wins the tie below, and the file is refused over a column it supplied twice.
    A purchase register was turned away reporting three columns it carried -
    "Required column(s) could not be identified: net consideration, input vat,
    gross amount" - every one of them present, in two currencies.

    The currency is the answer rather than the obstacle. The return is a riyal
    document and every box on it is a riyal figure, so of two columns holding
    the same amount the riyal one is the one anything here can compare. That is
    a property of the jurisdiction this engine audits, not an assumption about
    a taxpayer or a file, and the foreign column is still reported - unclaimed,
    it lands in the unmapped headers, where the record shows the file carried a
    second currency and which one was read.

    Only where the headings are otherwise identical, and only where exactly one
    of them says riyals. Two foreign columns, or two riyal ones, are a question
    the heading does not answer, and an unanswered question goes to the auditor
    rather than to a rule for picking one.
    """
    grouped: dict[str, list[Candidate]] = {}
    for candidate in found:
        grouped.setdefault(candidate.header, []).append(candidate)

    beaten: set[int] = set()
    for tied in grouped.values():
        if len(tied) < 2:
            continue
        riyal = [c for c in tied if _RIYAL.search(raw[c.column_index])]
        if len(riyal) != 1:
            continue
        beaten.update(c.column_index for c in tied if c.column_index != riyal[0].column_index)
    return [c for c in found if c.column_index not in beaten]


def _candidates(
    headers: list[str],
    raw: list[str],
    canonical: CanonicalField,
    filled: frozenset[int] | None = None,
    shapes: dict[int, ColumnShape] | None = None,
) -> list[Candidate]:
    found = []
    for index, header in enumerate(headers):
        if not header:
            continue
        best = max(score(header, alias) for alias in canonical.aliases) if canonical.aliases else 0.0
        if best >= PLAUSIBLE and fits(canonical, (shapes or {}).get(index)):
            found.append(Candidate(index, header, best))
    if filled is not None:
        found = _prefer_filled(found, filled)
    # After the filled check, not before: a riyal column the file never fills,
    # beside a foreign one it does, holds no figures to prefer. What survives
    # that is the columns carrying amounts, and among those the riyal one wins.
    found = _prefer_the_riyal(found, raw)
    found = _prefer_the_heading_only_it_answers_to(found, canonical)
    found.sort(key=lambda c: -c.confidence)
    return found


@lru_cache(maxsize=1)
def _answered_by() -> dict[str, frozenset[str]]:
    """Every heading the schemas know, and the fields - across every document - that answer to it."""
    index: dict[str, set[str]] = {}
    for kind in DocumentKind:
        for field in schema_for(kind):
            for alias in field.aliases:
                index.setdefault(normalise_header(alias), set()).add(field.name)
    return {heading: frozenset(names) for heading, names in index.items()}


def _prefer_the_heading_only_it_answers_to(
    found: list[Candidate], canonical: CanonicalField
) -> list[Candidate]:
    """Of columns that read as a field exactly, the one headed with a word only this field answers to.

    A trial balance headed "Description" and "Account Name" read as the account
    name twice over, both exactly, and stopped on a question its own headings
    answer. "Description" is what registers and statements head their narrative
    with, and the item a customs line describes; "Account Name" is nothing but
    the account's name. A heading every kind of document uses for something is
    a weaker claim than one only this field answers to - "البيان" against "اسم
    الحساب" the same way, because both languages are in the same vocabulary.

    Not where one heading is the other with a word added. "Value Date" beside
    "Date" is a different date, and "CIF Value" beside "Value" may be a
    different value: the added word can name another thing, and only the
    auditor can say whether it does. Nor where both, or neither, answer only to
    this field.
    """
    exact = [candidate for candidate in found if candidate.confidence >= EXACT]
    if len(exact) < 2:
        return found
    words = [set(candidate.header.split()) for candidate in exact]
    if any(one & other for index, one in enumerate(words) for other in words[index + 1 :]):
        return found
    answered_by = _answered_by()
    only = [
        candidate for candidate in exact if answered_by.get(candidate.header, frozenset()) <= {canonical.name}
    ]
    if len(only) != 1:
        return found
    return [candidate for candidate in found if candidate.confidence < EXACT or candidate is only[0]]


# ---------------------------------------------------------------------- mapping
def map_headers(
    headers: list[object],
    kind: DocumentKind,
    *,
    header_row: int | None = 0,
    profile: dict[str, int | None] | None = None,
    filled: frozenset[int] | None = None,
    shapes: dict[int, ColumnShape] | None = None,
) -> Mapping:
    """Binds one header row to the canonical schema for a document type.

    ``profile`` is a previously confirmed field-to-column mapping for this exact
    header row. It is applied first and taken at its word: a person already
    settled it, and re-deriving it would mean a scoring change could silently
    move a column they had pinned down. A field mapped to ``None`` is one they
    said the layout does not carry.

    ``filled`` is which column indices the body of the sheet actually puts
    anything in, where the caller has the body to hand. It only ever breaks a
    tie between candidates that read equally well - see :func:`_prefer_filled`.
    Left out, the mapping is decided on the headings alone, as it always was.

    ``shapes`` is what each column's cells look like, where the caller has the
    body: a candidate its cells contradict is not offered - see :func:`fits`.
    """
    normalised = [normalise_header(header) for header in headers]
    raw = [str(header).strip() if header is not None else "" for header in headers]
    schema = mappable_fields(kind)

    bindings: dict[str, FieldBinding] = {}
    claimed: set[int] = set()

    for name, column in (profile or {}).items():
        canonical = next((f for f in schema if f.name == name), None)
        if canonical is None:
            continue
        # "Not in this file", answered for these headings. Taken at its word for
        # the reason a column is: re-deriving it put the same question back on
        # the screen every time the file was read, the answer already given.
        if column is None:
            bindings[name] = FieldBinding(
                field=name,
                resolution=Resolution.UNRESOLVED,
                note="Confirmed previously as not carried by this layout.",
                absent=True,
            )
            continue
        if not 0 <= column < len(raw):
            continue
        bindings[name] = FieldBinding(
            field=name,
            resolution=Resolution.PROFILE,
            column_index=column,
            header=raw[column],
            confidence=1.0,
            note="Confirmed previously for this exact layout.",
        )
        claimed.add(column)

    # Everything the profile did not settle, scored and allocated best-first so
    # a strong match takes its column before a weaker claim on the same one.
    pending = [f for f in schema if f.name not in bindings]
    scored = {f.name: _candidates(normalised, raw, f, filled, shapes) for f in pending}
    ranked = sorted(
        ((c.confidence, f.name, c) for f in pending for c in scored[f.name]),
        key=lambda item: -item[0],
    )

    for confidence, name, candidate in ranked:
        if name in bindings or candidate.column_index in claimed:
            continue
        alternatives = [
            Candidate(c.column_index, raw[c.column_index], c.confidence)
            for c in scored[name]
            if c.column_index not in claimed
        ]
        runner_up = alternatives[1].confidence if len(alternatives) > 1 else 0.0

        # An exact header match is not a judgement call. "Invoice No." reads
        # partly as an original-invoice reference too, but one of the two is the
        # alias written out exactly and the other is not, and asking about that
        # would mean a confirmation on almost every well-formed register.
        decisive = confidence >= EXACT and runner_up < EXACT

        # The same question on the other axis, and the one that decides which
        # period a figure lands in. The check below asks whether two columns
        # read as this field; this asks whether two fields read as this column.
        #
        # A trial balance whose only figure column is headed "Balance" is the
        # case. It reads exactly as well as an opening balance and as a closing
        # one - "balance" sits inside both aliases - so the allocator handed it
        # to whichever of them the schema happens to declare first, and a
        # closing position was filed as an opening one. Silently, and at full
        # confidence. That is the defect the grouped header work was written
        # about arriving by another route: a real figure against the wrong
        # period, which nothing downstream can detect because every number is
        # plausible.
        # Every other field still without a column of its own, including ones
        # already marked ambiguous. Testing membership of ``bindings`` instead
        # would make the answer depend on which field the loop reached first:
        # the last contender standing would find its rivals "resolved", take
        # the column, and the coin toss would be back one position along.
        def unplaced(field_name: str) -> bool:
            held = bindings.get(field_name)
            return held is None or not held.bound

        rival, rival_name = max(
            (
                (found.confidence, other)
                for other, candidates in scored.items()
                if other != name and unplaced(other)
                for found in candidates
                if found.column_index == candidate.column_index
            ),
            default=(0.0, ""),
        )
        # A rival that reads the column *better* is not a tie, it is a loss, and
        # the loser does not get asked about: it is processed after the winner
        # and finds the column taken. A trial balance headed "Account" and
        # "Account Name" is the case - the second word makes the name column an
        # exact match and leaves "Account" to the type, which is what it holds.
        # Asked about instead, the auditor answers the real question, the
        # layout stays unsettled behind a second one nothing turns on, and the
        # file never becomes readable.
        contested = rival <= confidence and confidence - rival < INDISTINGUISHABLE
        if not decisive and contested:
            bindings[name] = FieldBinding(
                field=name,
                resolution=Resolution.AMBIGUOUS,
                candidates=tuple(alternatives[:4]),
                note=(
                    f"'{raw[candidate.column_index]}' reads as {_readable(name)} and as "
                    f"{_readable(rival_name)} equally well. Say which it is, or leave it "
                    "unbound if this file does not carry this one."
                ),
            )
            continue

        # Otherwise: two columns this field reads as equally well. Which one it
        # is decides what every downstream figure means, so it is not settled on
        # a coin toss.
        if not decisive and runner_up and confidence - runner_up < INDISTINGUISHABLE:
            bindings[name] = FieldBinding(
                field=name,
                resolution=Resolution.AMBIGUOUS,
                candidates=tuple(alternatives[:4]),
                note=(
                    f"'{alternatives[0].header}' and '{alternatives[1].header}' both read as "
                    f"{_readable(name)}. Choose which one it is."
                ),
            )
            continue

        if confidence < CONFIDENT:
            bindings[name] = FieldBinding(
                field=name,
                resolution=Resolution.AMBIGUOUS,
                candidates=tuple(alternatives[:4]),
                note=(
                    f"'{raw[candidate.column_index]}' may be {_readable(name)}, "
                    "but not clearly enough to assume it."
                ),
            )
            continue

        bindings[name] = FieldBinding(
            field=name,
            resolution=Resolution.MATCHED,
            column_index=candidate.column_index,
            header=raw[candidate.column_index],
            confidence=confidence,
        )
        claimed.add(candidate.column_index)

    # A required date no heading named, beside a column whose cells are dates.
    # Offered rather than left unresolved: a field a sheet may be read without
    # is otherwise read without, and a date column under a heading the
    # vocabulary does not know would be dropped with nobody asked.
    for canonical in schema:
        if canonical.name in bindings or canonical.type is not FieldType.DATE or not canonical.required:
            continue
        dated = [
            Candidate(index, raw[index], 0.0)
            for index, shape in sorted((shapes or {}).items())
            if index not in claimed and shape.filled and shape.dates >= shape.filled * _HALF
        ]
        if dated:
            bindings[canonical.name] = FieldBinding(
                field=canonical.name,
                resolution=Resolution.AMBIGUOUS,
                candidates=tuple(dated[:4]),
                note=(
                    f"No heading reads as {_readable(canonical.name)}, and "
                    f"'{dated[0].header}' holds dates. Say whether it is {_readable(canonical.name)}, "
                    "or that this file does not carry one."
                ),
            )

    for canonical in schema:
        bindings.setdefault(
            canonical.name,
            FieldBinding(
                field=canonical.name,
                resolution=Resolution.UNRESOLVED,
                note=f"No column in this sheet reads as {_readable(canonical.name)}.",
            ),
        )

    # Last, because it reads the other bindings: a field whose stand-ins are all
    # present is settled rather than asked about. Nothing downstream reads it,
    # so an answer cannot move a figure - and the screen was holding the whole
    # case on one. Only ever applied to a field that could still be asked
    # about; a binding that found its column keeps it.
    for canonical in schema:
        if not canonical.moot_when or canonical.required:
            continue
        binding = bindings.get(canonical.name)
        if binding is None or binding.bound:
            continue
        covered = [bindings.get(name) for name in canonical.moot_when]
        if not all(b is not None and b.bound for b in covered):
            continue
        bindings[canonical.name] = FieldBinding(
            field=canonical.name,
            resolution=Resolution.NOT_NEEDED,
            note=(
                f"Not needed on this file: {_readable(canonical.moot_when[0])} and "
                f"{_readable(canonical.moot_when[-1])} are both mapped, and nothing reads "
                f"{_readable(canonical.name)} when they are."
            ),
        )

    order = {f.name: i for i, f in enumerate(schema_for(kind))}
    return Mapping(
        document_kind=kind,
        header_row=header_row,
        headers=tuple(raw),
        fingerprint=fingerprint(headers),
        bindings=tuple(sorted(bindings.values(), key=lambda b: order.get(b.field, 99))),
    )


def compose(group: list[object], header: list[object]) -> list[object]:
    """One header row from a group row and the sub-header beneath it.

    Accounting exports group their figure columns and label the group once:
    "Opening balance" over "Debit | Credit", "Movement" over another pair,
    "Closing balance" over a third. Read a row at a time, all six of those
    columns are headed either "Debit" or "Credit" - three columns with each
    label, and nothing to say which is which. The mapper then binds the period
    movement to the opening balance and every figure downstream is a different
    number than the auditor believes they are reading.

    So the group label is carried down onto the columns it spans. A merged cell
    reaches us as a value in its first column and nothing in the rest, which is
    what the forward fill reconstructs. It is only carried onto a column that
    has a sub-header of its own: an unlabelled column between groups - the
    currency column an accounting system slips in - belongs to no group, and
    lending it the label to its left would invent a heading the file never had.
    """
    composed: list[object] = []
    carried = ""
    for index in range(max(len(group), len(header))):
        above = str(group[index]).strip() if index < len(group) and group[index] is not None else ""
        below = str(header[index]).strip() if index < len(header) and header[index] is not None else ""
        if above:
            carried = above
        if not below:
            # Vertically merged - the label spans both rows and means itself.
            composed.append(above)
            continue
        composed.append(f"{carried} {below}".strip() if carried else below)
    return composed


def _is_label_row(row: list[object]) -> bool:
    """Whether a row could be a heading at all: text, and no figures."""
    cells = [str(cell).strip() for cell in row if cell is not None and str(cell).strip()]
    return bool(cells) and not any(_looks_numeric(cell) for cell in cells)


def _bound_count(headers: list[object], kind: DocumentKind) -> int:
    """How many canonical fields this header row actually binds."""
    mapping = map_headers(headers, kind)
    return sum(
        1 for binding in mapping.bindings if binding.resolution in (Resolution.MATCHED, Resolution.PROFILE)
    )


def header_at(rows: list[list[object]], index: int, kind: DocumentKind) -> list[object]:
    """The header at one row, with the group row above it folded in where that helps.

    Composed only when composing binds strictly more of the schema. A sheet with
    an ordinary single-row header composes to something worse - every column
    prefixed with whatever sat above it - and is left alone.
    """
    row = list(rows[index]) if index < len(rows) else []
    if index == 0 or not _is_label_row(rows[index - 1]):
        return row
    composed = compose(list(rows[index - 1]), row)
    return composed if _bound_count(composed, kind) > _bound_count(row, kind) else row


#: Resolutions that count as evidence a row is the header.
#:
#: Ambiguity is deliberately worth as much as a clean match *for this question*.
#: Finding the header row and binding its columns are different problems: the
#: first asks "does this row name the schema's fields", and two columns that
#: both look like the transaction date answer it more strongly than one, not
#: less. Which of the two is the date is the mapping screen's question, and it
#: cannot be asked at all until the row is found.
#:
#: An unresolved field is the absence of evidence and counts nothing.
_HEADERISH: frozenset[Resolution] = frozenset({Resolution.MATCHED, Resolution.PROFILE, Resolution.AMBIGUOUS})


#: The score a row must reach before it is read as a header row at all.
#:
#: Two bound required fields. Named rather than written into the comparison
#: because two callers now rest on it: the search for where a table starts, and
#: the reading that has to notice where one ends.
HEADER_FLOOR = 2.0


def header_score(rows: list[list[object]], index: int, kind: DocumentKind) -> float:
    """How well one row reads as this kind's header row. Zero where it does not.

    Lifted out of the search below so that finding where a table begins and
    noticing where the next one begins are the same judgement. They were not,
    and a sheet carrying a second table under its own header row was read
    straight through: the header row became a transaction, and the rows beneath
    it were bound to the first table's columns, which they do not share.
    """
    required = set(required_fields(kind))
    if not required or not 0 <= index < len(rows):
        return 0.0

    row = rows[index]
    if not any(cell is not None and str(cell).strip() for cell in row):
        return 0.0
    # A row that is mostly numbers is data, however many headers it seems to
    # match - which is how a first data row wins on a sheet with no header.
    cells = [str(cell).strip() for cell in row if cell is not None and str(cell).strip()]
    numeric = sum(1 for cell in cells if _looks_numeric(cell))
    if cells and numeric / len(cells) > 0.5:
        return 0.0

    headers = header_at(rows, index, kind)
    mapping = map_headers(headers, kind, header_row=index)
    bound = mapping.by_field()
    # Ambiguous counts. It cost whole documents: a statement carrying a
    # transaction date beside a due date, or a description beside a memo
    # field, scored zero on both of its required fields and was refused with
    # "No header row could be identified" - when the header row was sitting
    # there and the only open question was which of two columns to bind.
    # The auditor has a screen for that question and never reached it.
    # And a required field the sheet may lack counts where what excuses it is
    # there: a deposits listing has no date and is still a header row.
    excused = {
        f.name
        for f in mappable_fields(kind)
        if f.excused_by and all((b := bound.get(name)) and b.bound for name in f.excused_by)
    }
    hits = sum(
        1
        for name in required
        if ((b := bound.get(name)) and b.resolution in _HEADERISH) or (name in excused and b and not b.bound)
    )
    others = sum(
        1
        for b in mapping.bindings
        if b.field not in required and b.resolution in (Resolution.MATCHED, Resolution.PROFILE)
    )
    return hits + 0.01 * others


def find_header_row(rows: list[list[object]], kind: DocumentKind, *, scan: int = HEADER_SCAN) -> int | None:
    """The row that binds the most of the schema, required fields first.

    Scored rather than taken as the first non-empty row: a register's title
    line, its period line and a merged banner all look like headers to a naive
    reader, and picking one of those makes every row after it an off-by-N.

    Required fields dominate, and everything else bound breaks the tie. Both
    matter: a grouped header's top row binds the two identifying columns and
    none of the figures, while the sub-row beneath it binds all of them - so
    counting only the required fields would stop one row short and read every
    figure column as unbound.
    """
    best_index, best_score = None, 0.0
    for index in range(min(scan, len(rows))):
        value = header_score(rows, index, kind)
        if value > best_score:
            best_index, best_score = index, value

    return best_index if best_score >= HEADER_FLOOR else None


def apply_confirmation(mapping: Mapping, choices: dict[str, int | None]) -> Mapping:
    """The mapping with the auditor's answers applied.

    A choice of ``None`` means "this file does not have that column", which is a
    legitimate answer and is recorded as such rather than left open.

    A column holds one figure, and two cases used to leave it holding two. The
    set of columns already spoken for was built here and never consulted, so:

    - A column the auditor took from a field the mapper had bound was bound to
      both. The screen says choosing it takes the column away - that is how an
      auditor overrules the mapper - and the column was not taken away from
      anything. The auditor's answer stands, and the field that lost its column
      is put back as a question, because whether the file carries it somewhere
      else is something only they can say.
    - One column given to two fields in the same answer was bound to both. That
      is not an answer to either, so neither is settled and both are asked
      again, with the clash named.

    Either way the mapping is left open, and an open mapping is never
    remembered: a layout that reads one figure as an opening and a closing
    balance would otherwise be applied, silently and at full confidence, to
    every later file with the same headings - every client on that system.
    """
    width = len(mapping.headers)
    held = {b.column_index: b.field for b in mapping.bindings if b.bound and b.field not in choices}
    # Only answers about fields this sheet has. A choice naming anything else
    # binds nothing, so it must not take a column from a field that does.
    known = {b.field for b in mapping.bindings}
    givers: dict[int, list[str]] = {}
    for name, column in choices.items():
        if name in known and column is not None and 0 <= column < width:
            givers.setdefault(column, []).append(name)
    # A column changes hands only on an answer that settles it. Two fields
    # given the same column settle neither, so the field holding it keeps it.
    taken = {column: names[0] for column, names in givers.items() if len(names) == 1}

    bindings = []
    for binding in mapping.bindings:
        if binding.field not in choices:
            if binding.column_index in taken:
                bindings.append(
                    FieldBinding(
                        field=binding.field,
                        resolution=Resolution.AMBIGUOUS,
                        candidates=binding.candidates,
                        note=(
                            f"'{mapping.headers[binding.column_index]}' was read as "
                            f"{_readable(binding.field)} until it was given to "
                            f"{_readable(taken[binding.column_index])}. Say which column is "
                            f"{_readable(binding.field)}, or that this file does not carry it."
                        ),
                    )
                )
                continue
            bindings.append(binding)
            continue
        column = choices[binding.field]
        if column is None or not 0 <= column < width:
            bindings.append(
                FieldBinding(
                    field=binding.field,
                    resolution=Resolution.UNRESOLVED,
                    note="The auditor confirmed this file does not carry that column.",
                    absent=True,
                )
            )
            continue
        rivals = [name for name in givers[column] if name != binding.field]
        if rivals:
            bindings.append(
                FieldBinding(
                    field=binding.field,
                    resolution=Resolution.AMBIGUOUS,
                    candidates=binding.candidates,
                    note=(
                        f"'{mapping.headers[column]}' was chosen for {_readable(binding.field)} and "
                        f"for {_listed(rivals)}. A column holds one figure: say which it is, and "
                        "choose another column, or none, for the rest."
                    ),
                )
            )
            continue
        bindings.append(
            FieldBinding(
                field=binding.field,
                resolution=Resolution.CONFIRMED,
                column_index=column,
                header=mapping.headers[column],
                confidence=1.0,
                note=(
                    f"Set by the auditor, who took it from {_readable(held[column])}."
                    if column in held
                    else "Set by the auditor."
                ),
            )
        )

    return Mapping(
        document_kind=mapping.document_kind,
        header_row=mapping.header_row,
        headers=mapping.headers,
        fingerprint=mapping.fingerprint,
        bindings=tuple(bindings),
    )


#: How a binding the model placed opens its note, so a screen listing what the
#: model read can find the fields it said a file does not carry - an absence
#: has no resolution of its own to tell it from the auditor's.
READ_NOTE = "Read by the model"


def read_by_model(mapping: Mapping, reasons: dict[str, str]) -> Mapping:
    """The mapping, with the fields a model placed marked as read rather than remembered.

    They reach the parse through the profile path, the way an auditor's answer
    does, so every other field is decided against their columns being spoken
    for. Then they are labelled for what they are: nobody confirmed them, and
    "confirmed previously for this exact layout" would say somebody had.

    Only a binding the profile path produced is relabelled. A trial balance's
    tiers that the file's own arithmetic proved instead stay proved.
    """
    bindings = []
    for binding in mapping.bindings:
        reason = reasons.get(binding.field)
        if reason is None:
            bindings.append(binding)
            continue
        said = f": {reason}" if reason else "."
        if binding.bound and binding.resolution is Resolution.PROFILE:
            bindings.append(
                FieldBinding(
                    field=binding.field,
                    resolution=Resolution.READ_BY_MODEL,
                    column_index=binding.column_index,
                    header=binding.header,
                    confidence=binding.confidence,
                    note=f"{READ_NOTE} from what the column holds, and checked against the file{said}",
                )
            )
        elif binding.absent and binding.resolution is Resolution.UNRESOLVED:
            bindings.append(
                FieldBinding(
                    field=binding.field,
                    resolution=Resolution.UNRESOLVED,
                    note=f"{READ_NOTE} as not carried by this file{said}",
                    absent=True,
                )
            )
        else:
            bindings.append(binding)
    return Mapping(
        document_kind=mapping.document_kind,
        header_row=mapping.header_row,
        headers=mapping.headers,
        fingerprint=mapping.fingerprint,
        bindings=tuple(bindings),
    )


def as_profile(mapping: Mapping) -> dict[str, int | None]:
    """The answers worth remembering for this layout: each field's column, or
    ``None`` where the auditor said the layout does not carry it."""
    remembered: dict[str, int | None] = {b.field: None for b in mapping.bindings if b.absent}
    remembered.update(
        {b.field: b.column_index for b in mapping.bindings if b.bound and b.column_index is not None}
    )
    return remembered


# --------------------------------------------------------------------- helpers
def _readable(field_name: str) -> str:
    return field_name.replace("_", " ")


def _listed(field_names: list[str]) -> str:
    readable = [_readable(name) for name in field_names]
    return readable[0] if len(readable) == 1 else f"{', '.join(readable[:-1])} and {readable[-1]}"


def _looks_numeric(text: str) -> bool:
    stripped = text.replace(",", "").replace(" ", "").lstrip("-+")
    if not stripped:
        return False
    try:
        float(stripped)
    except ValueError:
        return False
    return True
