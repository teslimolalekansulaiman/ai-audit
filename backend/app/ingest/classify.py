"""Working out what an uploaded worksheet is.

An auditor attaches whatever the taxpayer sent: one workbook with three tabs, a
dozen monthly registers, a general ledger export nobody labelled. So every sheet
of every file is read and scored against the shapes the engine knows.

The score is arithmetic over the sheet's own title and headers, never a model.
What a sheet is taken to be decides which rules run against it and whether its
VAT is output or input, and that decision has to be reproducible and explainable
to the taxpayer. Where the evidence does not separate two readings - a register
that names neither customer nor supplier - nothing is guessed: the sheet comes
back unassigned, with both candidates, for the auditor to settle.
"""

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from enum import StrEnum

from ..domain.documents import DocumentKind
from ..domain.vat_return import BOX_ALIASES
from .canonical import TABULAR_KINDS
from .mapping import find_header_row, match_columns, normalise_header
from .tabular import parse_rows
from .workbook import read_sheet, sheet_names

#: Above this a detection is acted on; below it the auditor is asked.
CONFIDENT = 0.65

#: Two readings closer than this are ones the sheet does not separate. Named
#: because a second reader asks the same question of a sheet - which kinds is
#: it, equally - and two thresholds for one question would drift apart.
TIE = 0.06

#: How far down a sheet to look for its column headings. The same depth the
#: register path uses, so the two cannot disagree about where a table starts -
#: which they did, by three rows, for every file with a title block.
HEADER_SCAN = 15

#: Words in a sheet name or its opening rows, and what they argue for.
_TITLE_WORDS: dict[DocumentKind, tuple[str, ...]] = {
    DocumentKind.VAT_RETURN: ("vat return", "tax return", "return summary", "vat declaration"),
    DocumentKind.SALES_REGISTER: ("sales register", "sales ledger", "sales", "revenue", "output tax"),
    DocumentKind.PURCHASE_REGISTER: (
        "purchase register",
        "purchase ledger",
        "purchases",
        "purchase",
        "expenses",
        "input tax",
    ),
    DocumentKind.TRIAL_BALANCE: ("trial balance", "tb", "ميزان المراجعة", "ميزان مراجعة"),
    DocumentKind.GENERAL_LEDGER: ("general ledger", "gl detail", "journal", "nominal ledger"),
    DocumentKind.BANK_STATEMENT: (
        "bank statement",
        "bank",
        "account statement",
        "كشف حساب",
        "كشف الحساب",
        "اسم البنك",
        "أسم البنك",
        "رقم الحساب",
        "فتره الكشف",
        "فترة الكشف",
    ),
    DocumentKind.POS_REPORT: ("pos", "point of sale", "till", "z report"),
    # The two customs directions share every column - the trader column is
    # literally headed "importer/exporter" - so the title is the only thing that
    # separates them. Where it says nothing, the sheet comes back for the
    # auditor with both readings rather than being guessed at.
    DocumentKind.CUSTOMS_IMPORT: (
        "import declaration",
        "imports",
        "import",
        "bayan",
        "sadad",
        "استيراد",
        "الواردات",
        "وارد",
    ),
    DocumentKind.CUSTOMS_EXPORT: (
        "export declaration",
        "exports",
        "export",
        "تصدير",
        "الصادرات",
        "صادر",
    ),
    # Every phrase here is two words, and that is not a stylistic choice. The
    # title text folds in the opening rows' own cells, not just the sheet name,
    # so a bare "exempt" would be matched by the treatment column of an
    # ordinary purchase register that happens to carry exempt lines - and an
    # input-tax population would be read as the listing that excludes it.
    DocumentKind.EXEMPT_PURCHASES: (
        "exempt purchases",
        "exempted purchases",
        "exempt purchase",
        "المشتريات المعفاة",
        "مشتريات معفاة",
    ),
    # Two words each, for the reason the block above gives. The box-9 wording
    # an accounting system writes into a tax-rate code opens with "Imports",
    # and the import listing claims that word - but a treatment column is no
    # longer read as a title at all, so what fires here is a tab somebody
    # named, which is the only thing a title ever was.
    #
    # The one exception is the abbreviation, which is what a tab is called
    # when somebody names it for the mechanism. It is three letters, so it is
    # matched as a word of its own (see :func:`_titled`) and weighs what any
    # short title weighs.
    DocumentKind.REVERSE_CHARGE_PURCHASES: (
        "reverse charge",
        "reverse-charge",
        "الاحتساب العكسي",
        "rcm",
    ),
    DocumentKind.SALES_INVOICE: ("sales invoice", "invoice sample", "invoice listing"),
    DocumentKind.PURCHASE_INVOICE: ("purchase invoice", "supplier invoice"),
    # The same direction words as the customs registers above, because they are
    # the same direction. What separates the two is the columns, not the word:
    # a declaration register carries declaration numbers and customs values, a
    # taxpayer's listing carries invoices and VAT.
    DocumentKind.TAXPAYER_IMPORTS: (
        "import listing",
        "imports",
        "import",
        "استيراد",
        "الواردات",
        "وارد",
    ),
    DocumentKind.TAXPAYER_EXPORTS: (
        "export listing",
        "exports",
        "export",
        "تصدير",
        "الصادرات",
        "صادر",
    ),
}

#: What any customs declaration carries, whichever way the goods went. Shared
#: rather than written twice: the two directions come off the same system, and
#: two lists would drift until one direction quietly stopped being recognised.
_CUSTOMS_CONCEPTS: tuple[tuple[str, ...], ...] = (
    (
        "declaration number",
        "bayan number",
        "customs declaration",
        "sad number",
        "bill of entry",
        "رقم البيان",
        # The authority's own customs VAT extract, which heads its declaration
        # column "DEC TN Number". A format of the KSA authority's rather than of
        # any taxpayer's system, and the one an auditor is handed most often.
        "dec tn",
        "dec number",
        "dec no",
    ),
    ("importer", "consignee", "exporter", "اسم المستورد", "المستورد", "المصدر"),
    (
        "customs value",
        "cif value",
        "fob value",
        "dutiable value",
        "القيمة بالريال",
        "القيمة الجمركية",
    ),
    ("import date", "export date", "clearance date", "declaration date", "تاريخ البيان"),
    ("gross weight", "net weight", "الوزن الصافي", "الوزن القائم"),
)

#: Header concepts per kind. A sheet scores by how many distinct concepts it
#: carries, so one lucky word never carries a classification on its own.
_HEADER_CONCEPTS: dict[DocumentKind, tuple[tuple[str, ...], ...]] = {
    # Bilingual, and grouped: an accounting export heads its figure columns
    # "debit / credit" three times over and says which pair is which in a row of
    # its own. Both spellings of each concept are here so the sheet is
    # recognised whichever row the classifier lands on.
    DocumentKind.TRIAL_BALANCE: (
        ("account code", "account no", "gl code", "رقم الحساب", "رمز الحساب", "الرقم"),
        ("account name", "account description", "اسم الحساب", "الاسم"),
        ("debit", "debit balance", "مدين"),
        ("credit", "credit balance", "دائن"),
        ("opening balance", "closing balance", "الرصيد الافتتاحي", "الرصيد النهائي", "الحركة"),
    ),
    DocumentKind.GENERAL_LEDGER: (
        ("journal", "journal no", "voucher", "entry no"),
        ("account code", "gl account", "nominal account"),
        ("debit", "debit amount"),
        ("credit", "credit amount"),
        ("posting date", "transaction date"),
    ),
    # Bilingual, like the trial balance above it, and for the same reason. It
    # was not, and an Arabic statement therefore scored zero against every
    # shape the engine knows - so the classifier had no opinion at all about a
    # file its own parser then bound at full confidence. The words are the ones
    # the trial balance already carries plus the two a statement adds.
    DocumentKind.BANK_STATEMENT: (
        ("value date", "transaction date", "date", "تاريخ", "التاريخ", "تاريخها"),
        # Not the bare "بيان". On a statement it means the particulars; on a
        # customs declaration it means the declaration itself, and the words
        # match as substrings - so "رقم البيان" and "تاريخ البيان" gave a
        # customs register two bank concepts and put "bank statement" on an
        # export register's list of plausible readings. What a statement
        # actually heads the column is the qualified form.
        (
            "narrative",
            "description",
            "particulars",
            "details",
            "وصف العملية",
            "معلومات العملية",
            "بيان العملية",
            "تفاصيل العملية",
        ),
        ("balance", "running balance", "closing balance", "الرصيد", "رصيد"),
        ("debit", "credit", "withdrawal", "deposit", "مدين", "دائن", "المدين", "الدائن"),
    ),
    DocumentKind.POS_REPORT: (
        ("terminal", "till", "register no", "store"),
        ("gross sales", "net sales", "sales amount", "takings"),
        ("vat", "tax amount"),
    ),
    # Bilingual, because a customs register is produced by a declaration system
    # rather than by an accounting package, and the ones filed in Arabic carry
    # Arabic headers throughout. An English-only concept list read those sheets
    # as unrecognisable and handed every one of them back to the auditor.
    DocumentKind.CUSTOMS_IMPORT: (
        *_CUSTOMS_CONCEPTS,
        # The one concept only an import carries. Nothing is charged on the way
        # out, so a sheet with a duty or VAT column is an import register and
        # this is what breaks the tie when the title says nothing.
        # The VAT the authority expected on the declaration is a border figure
        # too: nothing is due on the way out.
        ("vat paid", "import vat", "customs duty", "الرسوم الجمركية", "expected vat"),
    ),
    DocumentKind.CUSTOMS_EXPORT: _CUSTOMS_CONCEPTS,
    DocumentKind.SALES_INVOICE: (
        ("invoice number", "invoice no"),
        ("tax treatment", "treatment", "vat treatment"),
        ("evidence reference", "evidence", "proof", "customs declaration"),
    ),
    DocumentKind.PURCHASE_INVOICE: (
        ("invoice number", "invoice no"),
        ("supplier", "vendor", "supplier name"),
        ("evidence reference", "evidence", "proof"),
    ),
}

#: Which way a register runs. Direction decides output VAT from input VAT, so it
#: is read from the sheet rather than assumed. Each word is kept with what it
#: names, which is what the reason says.
#:
#: In both languages a register is written in. The words were English alone, so
#: an Arabic register naming its customer read no more as sales than as
#: purchases: a sales register dropped on the purchase card led by a column's
#: worth rather than by the word, and was filed on the wrong side of the return
#: where the same file in English was held. The Arabic is the English list's own
#: words - customer and client (one word), sales, output tax; supplier and vendor
#: (one word), purchase and purchases, input tax, expense - and not one more.
#: The buyer is the one left out: المشتري is the first letters of المشتريات,
#: purchases, so as a fragment it would read every purchase register as naming
#: its buyer.
_DIRECTION_WORDS: dict[DocumentKind, tuple[tuple[str, str], ...]] = {
    kind: tuple((normalise_header(word), names) for word, names in words)
    for kind, words in {
        DocumentKind.SALES_REGISTER: (
            ("customer", "customer"),
            ("client", "client"),
            ("buyer", "buyer"),
            ("output vat", "output vat"),
            ("output tax", "output tax"),
            ("sales", "sales"),
            ("عميل", "customer"),
            ("عملاء", "customer"),
            ("زبون", "customer"),
            ("زبائن", "customer"),
            ("مبيعات", "sales"),
            ("ضريبة المخرجات", "output tax"),
        ),
        DocumentKind.PURCHASE_REGISTER: (
            ("supplier", "supplier"),
            ("vendor", "vendor"),
            ("input vat", "input vat"),
            ("input tax", "input tax"),
            ("purchase", "purchase"),
            ("expense", "expense"),
            ("مورد", "supplier"),
            ("شراء", "purchase"),
            ("مشتريات", "purchase"),
            ("ضريبة المدخلات", "input tax"),
            ("مصروف", "expense"),
            ("مصاريف", "expense"),
        ),
    }.items()
}

_REGISTERS = (DocumentKind.SALES_REGISTER, DocumentKind.PURCHASE_REGISTER)

#: The taxpayer's own trade listings, and the register each one is a filtered
#: copy of. They carry the register's columns and nothing that distinguishes
#: them from it, so scoring them like a register would tie with it on every
#: plain sales or purchase file - and two kinds at an identical score is an
#: ambiguity handed back to an auditor who had nothing to decide. They are
#: scored only where the sheet itself says which direction it runs.
_TRADE_LISTINGS: dict[DocumentKind, DocumentKind] = {
    DocumentKind.TAXPAYER_IMPORTS: DocumentKind.PURCHASE_REGISTER,
    DocumentKind.TAXPAYER_EXPORTS: DocumentKind.SALES_REGISTER,
    # Not a direction but a treatment, and the same relationship: the purchase
    # register with one treatment kept and the rest left out. It is here for
    # what this map feeds rather than for the scoring - without the pair, a
    # sheet filed as exempt purchases that reads confidently as a purchase
    # register is held as a contradiction, and a file an auditor placed
    # correctly never reaches a dataset.
    DocumentKind.EXEMPT_PURCHASES: DocumentKind.PURCHASE_REGISTER,
    DocumentKind.REVERSE_CHARGE_PURCHASES: DocumentKind.PURCHASE_REGISTER,
}

#: Pairs where one kind is the other filtered to one direction, so a reading of
#: either is a reading of both.
_SAME_SHAPE: frozenset[frozenset[DocumentKind]] = frozenset(
    frozenset({listing, base}) for listing, base in _TRADE_LISTINGS.items()
)

#: What a treatment column says on a listing of one treatment, where it says it
#: on every line.
#:
#: Content rather than a title, and only ever the whole column. A register that
#: carries a few exempt lines among its standard ones is the input-tax
#: population those lines also belong to, and one marked line never moves it;
#: a sheet whose every line is reverse-charged is a population of reverse
#: charges, whatever its tab was called. It is still not proof of a listing - a
#: purchase register for a quarter in which every purchase came from abroad
#: looks exactly like this - so the column puts the listing beside the register
#: rather than above it, and the auditor is asked which it is.
#:
#: A fast path, and incomplete like any list of words. A treatment it does not
#: know leaves the sheet read as the register it is shaped like, which is what
#: happened before it existed; and where such a sheet is then read into one
#: population with another, the treatments the two do not share are reported
#: on the sheet (see :func:`app.investigation.ingestion.treatments_apart`),
#: which needs no vocabulary at all.
_TREATMENT_WORDS: dict[DocumentKind, tuple[str, ...]] = {
    DocumentKind.EXEMPT_PURCHASES: ("exempt", "معفى", "معفاة"),
    DocumentKind.REVERSE_CHARGE_PURCHASES: (
        "reverse charge",
        "rcm",
        "الاحتساب العكسي",
        "التكليف العكسي",
    ),
}

#: How much of a sheet's lines must state a treatment for the column to speak
#: for the sheet. A column filled on two lines of fifty is a note somebody
#: made, not a statement about the population.
_STATED = 0.5


def compatible(stated: DocumentKind, detected: DocumentKind | None) -> bool:
    """Whether a confident reading actually argues against what was stated.

    Usually it does: a sheet naming the supplier throughout is evidence against
    somebody having filed it as sales, and holding it for a person is the whole
    point of checking.

    The taxpayer's own trade listings are the exception, because they are the
    registers filtered to one direction - same columns, same counterparty
    words, nothing in the sheet that could ever say which. A detection reading
    one as the register it copies is not a second opinion, it is the only
    opinion the columns support, and holding the file so somebody can choose
    between the slot they dropped it on and the shape it was always going to
    have is a question with no evidence behind it.
    """
    if detected is None or detected is stated:
        return True
    return frozenset({stated, detected}) in _SAME_SHAPE


@dataclass(frozen=True, slots=True)
class SheetClassification:
    """What one worksheet was taken to be, and on what evidence."""

    sheet_name: str
    position: int
    kind: DocumentKind | None
    confidence: float
    reason: str
    header_row: int | None
    data_rows: int
    #: Runners-up, so the auditor can see what else it might have been.
    alternatives: tuple[tuple[DocumentKind, float], ...] = ()
    #: Every kind this sheet's own contents support, at the same bar
    #: :func:`check_consistency` measures a stated kind against.
    #:
    #: Carried here so the upload path can ask whether the card a file was
    #: dropped on is supported without reading the workbook a second time, and
    #: - more importantly - without a second scorer. Two scorers would
    #: eventually disagree, and the disagreement would surface as the platform
    #: objecting to a kind it had just proposed itself.
    supports: frozenset[DocumentKind] = frozenset()
    #: Every kind the sheet scored as, with the reason - the evidence a stated
    #: kind is judged against on upload, by :func:`judge`, so the upload and
    #: the later consistency check reach one verdict from one set of scores.
    scores: tuple[tuple[DocumentKind, float, str], ...] = ()

    @property
    def confident(self) -> bool:
        return self.kind is not None and self.confidence >= CONFIDENT

    @property
    def scored(self) -> dict[DocumentKind, tuple[float, str]]:
        return {kind: (score, reason) for kind, score, reason in self.scores}


def classify_workbook(data: bytes) -> list[SheetClassification]:
    """Classifies every sheet in a workbook, in the order they appear.

    A workbook is not one document: an accountant's file routinely holds the
    return, the sales register and the purchase register on three tabs. Reading
    only the first sheet would drop the other two without saying so.
    """
    results: list[SheetClassification] = []
    for position, name in enumerate(sheet_names(data)):
        try:
            _, rows = read_sheet(data, name)
        except Exception as error:  # a corrupt sheet is reported, not raised
            results.append(
                SheetClassification(
                    sheet_name=name,
                    position=position,
                    kind=None,
                    confidence=0.0,
                    reason=f"The sheet could not be read: {error}",
                    header_row=None,
                    data_rows=0,
                )
            )
            continue
        results.append(classify_sheet(name, rows, position=position))
    return results


def classify_sheet(name: str, rows: list[list[object]], *, position: int = 0) -> SheetClassification:
    """Scores one sheet against every shape the engine can parse."""
    populated = [row for row in rows if any(cell is not None and str(cell).strip() for cell in row)]
    if not populated:
        return SheetClassification(
            sheet_name=name,
            position=position,
            kind=None,
            confidence=0.0,
            reason="The sheet is empty.",
            header_row=None,
            data_rows=0,
        )

    scores = _score_sheet(name, rows)

    if not scores:
        return SheetClassification(
            sheet_name=name,
            position=position,
            kind=None,
            confidence=0.0,
            reason="No headers matched a shape the engine can analyse.",
            header_row=None,
            data_rows=max(len(populated) - 1, 0),
        )

    # A listing ahead of the register it filters where the two score the same,
    # so the reason a tie is put to the auditor with is the one that says why
    # the narrower reading is on the table at all.
    ranked = sorted(
        scores.items(), key=lambda entry: (entry[1][0], entry[0] in _TRADE_LISTINGS), reverse=True
    )
    best, (confidence, reason) = ranked[0]
    supports = frozenset(kind for kind, (score, _) in scores.items() if score >= SUPPORTED)
    # A listing is a register with a filter applied, so its header row is found
    # the way a register's is. Falling to the concept search instead returned
    # nothing - there are no header concepts for a listing - and a sheet with
    # no header row has every row counted as data, so an export listing of
    # eight invoices reported nine lines on the card, the header among them.
    if best in _REGISTERS or best in _TRADE_LISTINGS:
        header_row = find_header_row(rows, _TRADE_LISTINGS.get(best, best))
    else:
        header_row = _concept_header_row(rows, best)
    # The rows below the header that carry anything. Counted from the header's
    # own place in the sheet: subtracting its index from a count that skips
    # blank rows read a register exported with five empty rows above its
    # heading as having no lines at all - and a file with no lines is one an
    # upload will not file, whatever the auditor dropped it on.
    data_rows = (
        len(populated)
        if header_row is None
        else sum(1 for row in rows[header_row + 1 :] if any(_filled(cell) for cell in row))
    )
    alternatives = tuple((kind, round(score, 2)) for kind, (score, _) in ranked[1:4] if score > 0.2)
    every = tuple((kind, round(score, 2), why) for kind, (score, why) in scores.items())

    # Two readings the sheet itself does not separate. Naming one would decide
    # output VAT against input VAT on a coin toss, so the auditor is asked.
    runner_up = ranked[1] if len(ranked) > 1 else None
    if runner_up is not None and abs(runner_up[1][0] - confidence) < TIE:
        return SheetClassification(
            sheet_name=name,
            position=position,
            kind=None,
            confidence=round(confidence, 2),
            reason=(
                f"Reads equally as {_name(best)} and {_name(runner_up[0])} - {reason}. Choose which it is."
            ),
            header_row=header_row,
            data_rows=data_rows,
            # Both sides of the question, the leader included. Nothing is
            # assigned, so the runners-up alone offered the auditor half of
            # what the reason asked them to choose between.
            alternatives=((best, round(confidence, 2)), *alternatives),
            supports=supports,
            scores=every,
        )

    return SheetClassification(
        sheet_name=name,
        position=position,
        kind=best,
        confidence=round(confidence, 2),
        reason=reason,
        header_row=header_row,
        data_rows=data_rows,
        alternatives=alternatives,
        supports=supports,
        scores=every,
    )


def _score_sheet(name: str, rows: list[list[object]]) -> dict[DocumentKind, tuple[float, str]]:
    """How strongly this sheet reads as each shape the engine can parse.

    Shared by the classifier and the consistency check, so that what a detection
    proposes and what a confirmation is measured against are the same
    judgement - two scorers would eventually disagree, and the disagreement
    would surface as the platform contradicting its own suggestion.
    """
    title = _title_text(name, rows)
    scores: dict[DocumentKind, tuple[float, str]] = {}

    boxes, box_row = _vat_return_score(rows)
    if boxes:
        scores[DocumentKind.VAT_RETURN] = (
            boxes,
            f"{box_row} VAT return box label(s) matched down the first column",
        )

    for kind in _REGISTERS:
        score, reason, _ = _register_score(rows, kind, title)
        if score:
            scores[kind] = (score, reason)

    treated: dict[DocumentKind, str | None] = {}
    for kind, base in _TRADE_LISTINGS.items():
        # ``.get``, because a listing is allowed to have no title words at all.
        # Subscripting raised on every sheet of every upload the moment one did.
        named = any(_titled(title, word) for word in _TITLE_WORDS.get(kind, ()))
        stated = None
        if kind in _TREATMENT_WORDS:
            if base not in treated:
                treated[base] = _one_treatment(rows, base)
            stated = treated[base]
            if stated is not None and not _names_treatment(stated, kind):
                stated = None
        if not named and stated is None:
            continue
        # Scored against the register it copies: the schema is that register's,
        # and reading it under its own kind would only lose the aliases.
        score, reason, _ = _register_score(rows, base, title)
        if not score:
            continue
        if named:
            reason += ", on a sheet the taxpayer named for it"
        if stated is not None:
            reason += f', and every line\'s treatment reads "{stated}"'
        scores[kind] = (score, reason)

    for kind, concepts in _HEADER_CONCEPTS.items():
        score, reason = _concept_score(rows, concepts)
        if score:
            scores[kind] = (score, reason)

    for kind, words in _TITLE_WORDS.items():
        hit = next((w for w in words if _own_title(title, w, kind)), None)
        if hit is None:
            continue
        bonus = 0.25 if len(hit) > 3 else 0.1
        current, reason = scores.get(kind, (0.0, ""))
        merged = f'{reason}; titled "{hit}"' if reason else f'the sheet is titled "{hit}"'
        scores[kind] = (min(current + bonus, 1.0), merged)

    return scores


#: How long a title word may be and still need a word to itself. Three letters
#: inside a longer word are a coincidence: "pos" is in "deposits" and "purpose",
#: and every bank deposits tab was reading a little as a point-of-sale report.
_SHORT = 3


def _said(word: str) -> str:
    """A vocabulary word as the text it is compared with has been normalised.

    Both sides through the same function, or the two spellings of one word
    miss each other. The sheet's text is folded - ة read as ه, the hamza
    carriers as their bare letter - and the vocabulary was written in ordinary
    orthography, so every Arabic word carrying one of those letters never
    matched anything: a sheet called ميزان المراجعة was not titled a trial
    balance, and a credit column headed دائن was not a credit column.
    """
    return normalise_header(word)


def _spans(text: str, word: str) -> list[tuple[int, int]]:
    """Where a vocabulary word occurs in normalised text."""
    said = _said(word)
    if not said:
        return []
    if len(said) > _SHORT:
        pattern = re.escape(said)
    else:
        # Not inside another word: no letter on either side. A digit may sit
        # against it, because "TB2025" is a sheet name and a trial balance.
        pattern = rf"(?<![^\W\d_]){re.escape(said)}(?![^\W\d_])"
    return [(match.start(), match.end()) for match in re.finditer(pattern, text)]


def _titled(title: str, word: str) -> bool:
    return bool(_spans(title, word))


def _own_title(title: str, word: str, kind: DocumentKind) -> bool:
    """Whether a title word is evidence for this kind, or only part of a narrower name.

    "Exempt purchase" contains "purchase", and read word by word it argued as
    hard for the purchase register as for the exempt listing - both reached the
    ceiling, and a tab the taxpayer had named for exactly what it holds came
    back as a tie. A register's word that only ever appears qualified by one of
    its own listings' words - inside it, or written against it - is the
    listing's name, not a second one. Where the register's word also stands on
    its own somewhere in the title, the sheet named both and both are read.
    """
    spans = _spans(title, word)
    if not spans:
        return False
    narrower = [
        span
        for listing, base in _TRADE_LISTINGS.items()
        if base is kind
        for other in _TITLE_WORDS.get(listing, ())
        if _said(other) != _said(word)
        for span in _spans(title, other)
    ]
    return any(not any(_qualifies(span, own, title) for span in narrower) for own in spans)


def _qualifies(narrower: tuple[int, int], own: tuple[int, int], title: str) -> bool:
    """Whether a listing's word sits on or against a register's word."""
    start, end = narrower
    own_start, own_end = own
    if start <= own_start and own_end <= end:
        return True
    if end <= own_start:
        return not title[end:own_start].strip()
    if own_end <= start:
        return not title[own_end:start].strip()
    return False


def _one_treatment(rows: list[list[object]], kind: DocumentKind) -> str | None:
    """The one treatment every line of the sheet states, as written, if it states one.

    Read through the canonical mapper rather than a word list of headings, so the
    column found is the column the parse will bind. ``None`` wherever the sheet
    does not speak with one voice: no treatment column, a column most lines
    leave empty, or two treatments anywhere in it.
    """
    from .mapper import map_headers

    header_row = find_header_row(rows, kind)
    if header_row is None:
        return None
    binding = map_headers(rows[header_row], kind, header_row=header_row).by_field().get("supply_category")
    if binding is None or not binding.bound:
        return None
    column = binding.column_index
    lines = [row for row in rows[header_row + 1 :] if any(_filled(cell) for cell in row)]
    stated = [str(row[column]).strip() for row in lines if column < len(row) and _filled(row[column])]
    if not stated or len(stated) < len(lines) * _STATED:
        return None
    if len({normalise_header(value) for value in stated}) != 1:
        return None
    return stated[0]


def _filled(cell: object) -> bool:
    return cell is not None and bool(str(cell).strip())


def _names_treatment(value: str, kind: DocumentKind) -> bool:
    """Whether a treatment, as written, is the one this listing is a listing of.

    A reversing word anywhere - "non-exempt", "غير معفى" - and it is not.
    """
    from .mapper import negates

    said = normalise_header(value)
    if negates(said):
        return False
    return any(_spans(said, word) for word in _TREATMENT_WORDS.get(kind, ()))


def _name(kind: DocumentKind) -> str:
    return kind.value.replace("_", " ").lower()


#: How far down to look for a title, and deliberately shallower than the header
#: scan. A title block sits in the first few rows; past that a sheet's "opening
#: rows" are its data, and a sales register with the word "purchase" in a
#: description then argues for being a purchase register. Six rows is what a
#: title gets, and a sheet whose title sits below them is recognised on its
#: columns instead - which is the stronger evidence anyway.
TITLE_SCAN = 6

#: The widest a row can be and still read as a line of a form rather than a
#: line of a table. A box is a label and the one or two figures stated against
#: it; a register line is every column the invoice had.
FORM_WIDTH = 4


def _table_starts(rows: list[list[object]]) -> int | None:
    """Where this sheet's table begins, if it has one.

    Asked of the two base registers and of the shapes read by their headings,
    never of the listings. Asking a listing would make the answer circular: a
    listing is scored from the title, so a title drawn from the listing's own
    header row would depend on itself.
    """
    found = [row for row in (find_header_row(rows, kind) for kind in _REGISTERS) if row is not None]
    found += [
        row
        for row in (_concept_table(rows, concepts) for concepts in _HEADER_CONCEPTS.values())
        if row is not None
    ]
    return min(found) if found else None


def _concept_table(rows: list[list[object]], concepts: tuple[tuple[str, ...], ...]) -> int | None:
    """The header row of a table read by its headings, where one is unmistakable.

    A trial balance or a statement has no invoice columns, so the register
    search above never finds where it starts, and every row in the first six
    was read as its title - account names included. A trial balance whose first
    account was "Bank Balances" was titled "bank" by its own data, and tied as
    a bank statement with the trial balance its heading named it.

    Two concepts, each in a cell of its own: that is a row of column headings.
    A title written in one cell can mention two of them and is still a title.
    """
    index = _best_concept_row(rows, concepts)
    if index is None:
        return None
    named = _concept_cells(rows[index], concepts)
    concepts_named = {concept for concept, _ in named}
    cells_named = {cell for _, cell in named}
    return index if len(concepts_named) >= 2 and len(cells_named) >= 2 else None


def _title_text(name: str, rows: list[list[object]]) -> str:
    """The sheet name plus whatever sits above its table, where titles live.

    Above its table, not in its first few rows, and that is the whole of this
    function. A title is written once, in a cell of its own; what sits under a
    header row is a column, and a column says the same thing on every line.

    Capping the scan at six rows was the earlier answer to this and cannot
    work, because the second row of a table is inside the cap. An accounting
    system that writes the return's own wording into its tax-rate code - a
    purchase listing whose every line reads "Imports subject to VAT accounted
    for through reverse charge mechanism (15%)" - put the word "imports" in row
    2, and one word in one data cell is worth a quarter of the score, which is
    exactly the margin that declares two readings to be in conflict. The file
    read as the taxpayer's import listing at 0.97 and was held as disagreeing
    with the slot an auditor had filed it on. The same cell cost an ordinary
    purchase register its classification wherever its codes quoted the exempt
    box, and no vocabulary fixes either: the words in the cell are the right
    words, they are simply not a title.

    Where no table can be found there is nothing to sit above, and the six rows
    are what there is to read - a form has no header row, and its title is in
    the block at the top like anything else.
    """
    table = _table_starts(rows)
    parts = [normalise_header(name)]
    for row in rows[: TITLE_SCAN if table is None else min(table, TITLE_SCAN)]:
        for cell in row:
            if isinstance(cell, str) and cell.strip():
                parts.append(normalise_header(cell))
    return " ".join(parts)


def _vat_return_score(rows: list[list[object]]) -> tuple[float, int]:
    """A return is box labels running down a column, not a table of invoices.

    Density is what separates the two. A register carries the words "total
    sales" and "vat" in its header too, but across thousands of invoice rows
    they are a rounding error; on a return nearly every row is a box.
    """
    labels = {
        normalise_header(alias)
        for aliases in BOX_ALIASES.values()
        for alias in aliases
        # "vat" and "box 1" appear in any register header; only a full box
        # label is evidence of a return.
        if alias and len(normalise_header(alias)) >= 8
    }
    populated = [row for row in rows if any(cell is not None and str(cell).strip() for cell in row)]
    matched = 0
    for row in populated[:80]:
        # The shape, before the words. A box on a form is a label and a figure
        # or two beside it; an invoice line is seventeen columns, and counting
        # it because one of its cells quotes a box label is what let a purchase
        # register read as a return at 0.95 - every row of it, on any file
        # whose tax-rate code is written in the return's own wording. The
        # density test below cannot separate them once every row counts,
        # because the share it measures is then one. Vocabulary cannot fix it
        # either: the cell really does contain the box's name.
        if sum(1 for cell in row if cell is not None and str(cell).strip()) > FORM_WIDTH:
            continue
        cells = [normalise_header(cell) for cell in row[:2]]
        if any(cell and any(cell == label or label in cell for label in labels) for cell in cells):
            matched += 1
    if matched < 3 or matched / max(len(populated), 1) < 0.2:
        return 0.0, matched
    return min(0.45 + 0.06 * matched, 0.95), matched


def _register_score(
    rows: list[list[object]], kind: DocumentKind, title: str
) -> tuple[float, str, int | None]:
    """An invoice register, and which way round it runs."""
    header_row = find_header_row(rows, kind)
    if header_row is None:
        return 0.0, "", None

    matches, missing = match_columns(rows[header_row], kind)
    strong = [m for m in matches if m.confidence >= 0.8]
    if len(strong) < 3:
        return 0.0, "", None

    score = min(0.4 + 0.06 * len(strong), 0.85)
    if missing:
        score -= 0.1

    headers = " ".join(normalise_header(cell) for cell in rows[header_row])
    haystack = f"{headers} {title}"
    own = [(word, names) for word, names in _DIRECTION_WORDS[kind] if word in haystack]
    sales = kind is DocumentKind.SALES_REGISTER
    other = DocumentKind.PURCHASE_REGISTER if sales else DocumentKind.SALES_REGISTER
    against = [word for word, _ in _DIRECTION_WORDS[other] if word in haystack]
    score += 0.12 * len(own) - 0.12 * len(against)

    reason = f"{len(strong)} invoice column(s) matched"
    if own:
        word, names = own[0]
        reason += f", and the sheet names the {names}"
        # Quoted where the word is not the one the reason uses, so an Arabic
        # heading is shown as written rather than as a fragment of it.
        heading = next(
            (
                str(cell).strip()
                for cell in rows[header_row]
                if cell is not None and word in normalise_header(cell)
            ),
            None,
        )
        if heading and word != names:
            reason += f" ({heading})"
    return max(min(score, 0.98), 0.0), reason, header_row


def _concept_score(rows: list[list[object]], concepts: tuple[tuple[str, ...], ...]) -> tuple[float, str]:
    index = _best_concept_row(rows, concepts)
    if index is None:
        return 0.0, ""
    hit = _concepts_in(rows[index], concepts)
    if hit < 2:
        return 0.0, ""
    return min(0.3 + 0.16 * hit, 0.9), f"{hit} of {len(concepts)} expected column(s) present"


def _concept_header_row(rows: list[list[object]], kind: DocumentKind) -> int | None:
    concepts = _HEADER_CONCEPTS.get(kind)
    return None if concepts is None else _best_concept_row(rows, concepts)


def _best_concept_row(rows: list[list[object]], concepts: tuple[tuple[str, ...], ...]) -> int | None:
    """Which row of the sheet reads most like this shape's column headings.

    Scanned to the same depth the register path scans for its header row, and
    that is the whole point of the constant: the two used to differ by three
    rows, so a bank statement with its bank name, account number and period
    stated above the table had its headings on row thirteen and was scored
    against the twelve rows above them. It read as nothing at all.
    """
    best_index, best_hit = None, 0
    for index, row in enumerate(rows[:HEADER_SCAN]):
        hit = _concepts_in(row, concepts)
        if hit > best_hit:
            best_index, best_hit = index, hit
    return best_index


def _concepts_in(row: list[object], concepts: tuple[tuple[str, ...], ...]) -> int:
    return len({index for index, _ in _concept_cells(row, concepts)})


def _concept_cells(row: list[object], concepts: tuple[tuple[str, ...], ...]) -> list[tuple[int, int]]:
    """Which concepts this row names, and in which of its cells: (concept, cell)."""
    cells = [normalise_header(cell) for cell in row]
    found = []
    for index, options in enumerate(concepts):
        said = [_said(option) for option in options]
        for position, cell in enumerate(cells):
            if not cell or _is_number(cell):
                continue
            if any(option and (cell == option or option in cell) for option in said):
                found.append((index, position))
    return found


def _is_number(text: str) -> bool:
    try:
        Decimal(text.replace(",", ""))
    except (InvalidOperation, ArithmeticError, ValueError):
        return False
    return True


# --------------------------------------------------------------- consistency
#: A stated kind scoring at least this much is taken as consistent. Well below
#: CONFIDENT on purpose: this is not classifying the sheet, it is checking that
#: the auditor's answer is not contradicted by what the sheet contains.
SUPPORTED = 0.30

#: How far another kind must outscore the stated one before the difference is
#: treated as an objection rather than as overlap. Two registers share every
#: invoice column, so a small lead means nothing; a decisive one means the sheet
#: names the other side's counterparty throughout.
DECISIVE = 0.25

#: Kinds with a structural signature to check against. Anything else - a
#: contract, a payment confirmation, a schedule someone assembled by hand - has
#: no expected shape, and inventing one would block legitimate uploads.
VERIFIABLE: frozenset[DocumentKind] = frozenset({DocumentKind.VAT_RETURN, *_REGISTERS, *_HEADER_CONCEPTS})


class Consistency(StrEnum):
    """Whether a sheet looks like what the auditor said it is."""

    CONSISTENT = "CONSISTENT"
    #: Nothing to check against: no structural signature for this kind, or the
    #: sheet is too thin to say. Not a problem, and never blocks.
    UNVERIFIED = "UNVERIFIED"
    #: There was something to check against, and the sheet does not support the
    #: claim - without arguing for anything else either.
    #:
    #: Kept apart from UNVERIFIED because the two are the distinction this whole
    #: engine is built on: one is "nothing was checked", the other is "it was
    #: checked and found nothing". Reported as one, a VAT return dropped on the
    #: sales register card is indistinguishable from a contract nobody can
    #: check, and the first has to be answered while the second must not be.
    UNSUPPORTED = "UNSUPPORTED"
    #: The structure positively argues for something else.
    CONTRADICTED = "CONTRADICTED"


@dataclass(frozen=True, slots=True)
class ConsistencyReport:
    """What the structure says about a stated document kind."""

    verdict: Consistency
    stated: DocumentKind
    reason: str
    #: What the structure reads as instead, when it contradicts.
    suggests: DocumentKind | None = None

    @property
    def blocks(self) -> bool:
        """Whether this has to be answered rather than clicked past.

        Both of the verdicts that looked. A contradiction names what the sheet
        reads as instead; an unsupported claim names nothing, and is the weaker
        objection - but it is still an objection, because the alternative is
        filing a document on somebody's say-so about a file they have not
        opened. Neither is a veto: an auditor overrules either by saying why.
        """
        return self.verdict in (Consistency.CONTRADICTED, Consistency.UNSUPPORTED)

    def as_dict(self) -> dict:
        return {
            "verdict": self.verdict.value,
            "stated": self.stated.value,
            "reason": self.reason,
            "suggests": self.suggests.value if self.suggests else None,
        }


def check_consistency(name: str, rows: list[list[object]], stated: DocumentKind) -> ConsistencyReport:
    """Checks a confirmed document kind against the sheet's own structure.

    This is the half that makes confirmation mean something. Asking the auditor
    to name each sheet removes the guessing; it does not stop a mis-click, and a
    purchase register confirmed as a sales register would put input VAT on the
    output side of the return - which no later rule would catch, because every
    rule would then be reading a coherent register that happens to be the wrong
    one.

    Deliberately one-sided. It only speaks when the structure argues positively
    for something else; an unrecognised shape is silence, not an objection.
    """
    populated = [row for row in rows if any(cell is not None and str(cell).strip() for cell in row)]
    if not populated:
        return ConsistencyReport(Consistency.UNVERIFIED, stated, "The sheet is empty.")

    if stated not in VERIFIABLE:
        return ConsistencyReport(
            Consistency.UNVERIFIED,
            stated,
            f"There is no expected column layout for {_name(stated)}, so nothing was checked.",
        )

    scores = _score_sheet(name, rows)
    report = judge(scores, stated)
    if report.verdict is Consistency.UNSUPPORTED:
        return read_by_its_columns(name, rows, scores, stated) or report
    return report


def read_by_its_columns(
    name: str,
    rows: list[list[object]],
    scores: dict[DocumentKind, tuple[float, str]],
    stated: DocumentKind,
) -> ConsistencyReport | None:
    """A stated kind the headings could not place, read by its own parser instead.

    The vocabulary's job is telling unknown files apart, so it scores only the
    words a kind carries and others do not. A deposits listing headed "the
    amount" and "the description" names nothing that is only ever on a
    statement, and the vocabulary is rightly silent about it - while the
    statement's parser, which reads exactly those two headings, reads it. Where
    somebody has said what the sheet is, nothing else reads it as anything, and
    the stated kind's parser binds its required columns and finds lines, that
    is evidence for the claim, and the report says it was read by its columns
    rather than recognised by its headings.

    None where any of the three fails: the sheet stays unsupported. A sheet that
    reads as some other kind, however weakly, is still the auditor's to answer,
    and a return is a form rather than a table, recognised by its boxes or not
    at all.
    """
    if stated not in TABULAR_KINDS:
        return None
    if any(score >= SUPPORTED and not compatible(stated, kind) for kind, (score, _) in scores.items()):
        return None
    table = parse_rows(rows, stated, sheet_name=name)
    if not table.ok or not table.rows:
        return None
    return ConsistencyReport(
        Consistency.CONSISTENT,
        stated,
        (
            f"Its headings name nothing only a {_name(stated)} carries, and its columns read as "
            f"one: {len(table.rows)} line(s) under the columns a {_name(stated)} needs."
        ),
    )


def judge(scores: dict[DocumentKind, tuple[float, str]], stated: DocumentKind) -> ConsistencyReport:
    """Whether a sheet's scores support the kind somebody said it is.

    The judgement itself, apart from reading the sheet, so the two places a
    stated kind is tested reach it from the same scores: here, when an auditor
    confirms a kind, and on upload, when a file is dropped on a card. They used
    to apply different rules. The upload held a sheet wherever the detection
    was confident about anything else, with no margin - so a purchase register
    whose supplier column the taxpayer's system heads "customer name" scored
    0.66 as sales against 0.60 as purchases, and was refused on the card it was
    dropped on, while this check, which knows that two registers share every
    invoice column and a small lead means nothing, would have passed it.

    A listing and the register it filters are one shape: a reading of either
    is a reading of both, and never an objection to the other.
    """
    if stated not in VERIFIABLE:
        return ConsistencyReport(
            Consistency.UNVERIFIED,
            stated,
            f"There is no expected column layout for {_name(stated)}, so nothing was checked.",
        )
    partners = {kind for pair in _SAME_SHAPE if stated in pair for kind in pair}
    own_score, own_reason = max(
        (scores.get(kind, (0.0, "")) for kind in (stated, *partners)), key=lambda entry: entry[0]
    )

    others = sorted(
        (
            (kind, score, reason)
            for kind, (score, reason) in scores.items()
            if kind is not stated and kind not in partners
        ),
        key=lambda entry: entry[1],
        reverse=True,
    )

    # Checked before the stated kind's own score, and this ordering is the whole
    # point. A purchase register scores respectably as a sales register too -
    # they share every invoice column - so a floor alone would pass the one
    # mis-assignment that matters most, which puts input VAT on the output side
    # of the return where no later rule would question it. What separates them
    # is that one reads *better*, so the margin is what is tested.
    if others and others[0][1] >= CONFIDENT and others[0][1] - own_score >= DECISIVE:
        best, _, reason = others[0]
        return ConsistencyReport(
            Consistency.CONTRADICTED,
            stated,
            (
                f"This reads as {_name(best)} rather than {_name(stated)}: {reason}. "
                f"Change the type, or record why it should be read as {_name(stated)} anyway."
            ),
            suggests=best,
        )

    if own_score >= SUPPORTED:
        return ConsistencyReport(
            Consistency.CONSISTENT, stated, own_reason or f"The sheet reads as {_name(stated)}."
        )

    if not scores:
        return ConsistencyReport(
            Consistency.UNSUPPORTED,
            stated,
            (
                f"This sheet could not be read as any document type the engine knows, so "
                f"nothing in it says it is a {_name(stated)}. Record why it should be read "
                f"as a {_name(stated)} anyway, or set the sheet aside."
            ),
        )

    # What it does read as, weakly, rather than an assertion that it reads as
    # nothing. A sheet scoring 0.25 as a VAT return is not silent about itself;
    # it is just too quiet to act on, and telling the auditor "it does not read
    # as anything else" when it does would be the platform misreporting its own
    # evidence at the one moment somebody is relying on it.
    if others:
        closest = f"The strongest reading is {_name(others[0][0])}, too weak to act on: {others[0][2]}."
    else:
        closest = f"Its own strongest signal is too weak to act on: {own_reason}."

    return ConsistencyReport(
        Consistency.UNSUPPORTED,
        stated,
        (
            f"Nothing in this sheet's columns says it is a {_name(stated)}. {closest} "
            f"Record why it should be read as a {_name(stated)} anyway, or choose another type."
        ),
    )
