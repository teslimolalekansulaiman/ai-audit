"""Header detection and column mapping.

Real registers do not arrive as clean tables: headers sit below row 1, carry
Arabic or bilingual labels, and subtotal rows hide among the invoices. A parser
that assumes a tidy sheet either fails or - far worse - silently reads a
subtotal as an invoice. So headers are matched to canonical fields with a
confidence score, and anything uncertain is put to the auditor before the data
is trusted.
"""

import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher

from ..domain.documents import DocumentKind
from .mapper import SHORTEST_CONTAINMENT, fold, negates, says_foreign

#: Canonical register fields. Sales and purchase registers share a shape; the
#: counterparty is a customer in one and a supplier in the other.
REGISTER_FIELDS: tuple[str, ...] = (
    "invoice_number",
    "original_invoice_number",
    "invoice_date",
    "counterparty_tax_id",
    "counterparty_name",
    "description",
    "amount_excl_vat",
    "vat_charged",
    "total_incl_vat",
)

#: Fields a register cannot be analysed without.
REQUIRED_FIELDS: tuple[str, ...] = (
    "invoice_number",
    "invoice_date",
    "amount_excl_vat",
    "vat_charged",
    "total_incl_vat",
)

_COMMON_ALIASES: dict[str, tuple[str, ...]] = {
    "invoice_number": (
        "invoice number",
        "invoice no",
        "invoice #",
        "inv no",
        "inv number",
        "document number",
        "doc no",
        "رقم الفاتورة",
    ),
    # The one column that identifies a credit note. Nothing else on a register
    # references an earlier document, which is why the sign cannot do this job:
    # a note recorded positively is indistinguishable from a supply without it.
    "original_invoice_number": (
        "original invoice number",
        "original invoice no",
        "original invoice",
        "against invoice",
        "reference invoice",
        "credit note against",
        "related invoice",
        "adjusted invoice",
        "رقم الفاتورة الأصلية",
    ),
    "invoice_date": ("invoice date", "date", "issue date", "document date", "تاريخ الفاتورة", "التاريخ"),
    "description": ("description", "details", "item", "narrative", "particulars", "البيان", "الوصف"),
    "amount_excl_vat": (
        "amount excl vat",
        "amount excluding vat",
        "net amount",
        "taxable amount",
        "amount before vat",
        "base amount",
        "excl vat",
        "المبلغ قبل الضريبة",
    ),
    "vat_charged": (
        "vat charged",
        "vat amount",
        "vat",
        "tax amount",
        "output vat",
        "input vat",
        "vat value",
        "الضريبة",
        "ضريبة القيمة المضافة",
    ),
    "total_incl_vat": (
        "total incl vat",
        "total including vat",
        "gross amount",
        "total amount",
        "amount incl vat",
        "total",
        "الإجمالي",
        "المبلغ الإجمالي",
    ),
}

_KIND_ALIASES: dict[DocumentKind, dict[str, tuple[str, ...]]] = {
    DocumentKind.SALES_REGISTER: {
        "counterparty_tax_id": (
            "customer tax id",
            "customer vat number",
            "customer trn",
            "customer tin",
            "buyer tax id",
            "customer tax number",
            "الرقم الضريبي للعميل",
        ),
        "counterparty_name": ("customer name", "customer", "client", "buyer", "اسم العميل"),
    },
    DocumentKind.PURCHASE_REGISTER: {
        "counterparty_tax_id": (
            "supplier tax id",
            "supplier vat number",
            "supplier trn",
            "supplier tin",
            "vendor tax id",
            "supplier tax number",
            "الرقم الضريبي للمورد",
        ),
        "counterparty_name": ("supplier name", "supplier", "vendor", "اسم المورد"),
    },
}


def normalise_header(value: object) -> str:
    """Lowercase, strip accents and punctuation, collapse whitespace."""
    if value is None:
        return ""
    text = unicodedata.normalize("NFKC", str(value)).strip().lower()
    text = re.sub(r"[._/\\|\-()\[\]:*#]+", " ", text)
    text = re.sub(r"\s+", " ", text)
    return fold(text.strip())


def aliases_for(kind: DocumentKind) -> dict[str, tuple[str, ...]]:
    merged = dict(_COMMON_ALIASES)
    merged.update(_KIND_ALIASES.get(kind, {}))
    return merged


@dataclass(frozen=True, slots=True)
class ColumnMatch:
    field: str
    column_index: int
    source_header: str
    confidence: float

    @property
    def needs_confirmation(self) -> bool:
        """Below this the auditor is asked rather than told."""
        return self.confidence < 0.85


def _score(header: str, alias: str) -> float:
    alias = fold(alias)
    if not header:
        return 0.0
    if header == alias:
        return 1.0
    # Classification reads the same headers the mapper does, and inherits the
    # same trap: a header that negates its alias overlaps it almost entirely.
    if negates(header) != negates(alias):
        return 0.0
    # And the same one from the other side: an alias for the foreign side of a
    # line reads only a header that says it is foreign.
    if says_foreign(alias) and not says_foreign(header):
        return 0.0
    # A header containing the alias as a whole phrase is a strong signal - as
    # long as there is enough of it for the overlap to mean anything.
    if (alias in header or header in alias) and min(len(alias), len(header)) >= SHORTEST_CONTAINMENT:
        return 0.9
    header_tokens, alias_tokens = set(header.split()), set(alias.split())
    if alias_tokens and alias_tokens <= header_tokens:
        return 0.85
    return SequenceMatcher(None, header, alias).ratio()


def match_columns(headers: list[object], kind: DocumentKind) -> tuple[list[ColumnMatch], list[str]]:
    """Maps header cells to canonical fields.

    Each field takes its best-scoring unclaimed column. Returns the matches and
    the required fields that could not be mapped at all.
    """
    alias_map = aliases_for(kind)
    normalised = [normalise_header(h) for h in headers]

    candidates: list[tuple[float, str, int]] = []
    for field, aliases in alias_map.items():
        for index, header in enumerate(normalised):
            if not header:
                continue
            best = max(_score(header, alias) for alias in aliases)
            if best >= 0.6:
                candidates.append((best, field, index))

    candidates.sort(key=lambda item: -item[0])
    taken_fields: set[str] = set()
    taken_columns: set[int] = set()
    matches: list[ColumnMatch] = []
    for confidence, field, index in candidates:
        if field in taken_fields or index in taken_columns:
            continue
        taken_fields.add(field)
        taken_columns.add(index)
        matches.append(ColumnMatch(field, index, str(headers[index]).strip(), round(confidence, 3)))

    matches.sort(key=lambda m: REGISTER_FIELDS.index(m.field) if m.field in REGISTER_FIELDS else 99)
    missing = [field for field in REQUIRED_FIELDS if field not in taken_fields]
    return matches, missing


def find_header_row(rows: list[list[object]], kind: DocumentKind, *, scan: int = 12) -> int | None:
    """The first row that maps at least three canonical fields.

    Registers routinely carry a title, a period line and a blank row before the
    real header, so the first row is not assumed to be it.
    """
    best_index, best_count = None, 0
    for index, row in enumerate(rows[:scan]):
        matches, _ = match_columns(row, kind)
        strong = [m for m in matches if m.confidence >= 0.8]
        if len(strong) > best_count:
            best_index, best_count = index, len(strong)
    return best_index if best_count >= 3 else None
