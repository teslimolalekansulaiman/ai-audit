"""The canonical field schema every uploaded file is mapped onto.

The rule spec names the fields each document type must yield; nothing downstream
ever sees a real column name. This module is where those names are declared,
what type each carries, whether a rule can run without it, and the vocabulary a
real-world header might use for it.

Two decisions worth stating, because both differ from a literal reading of the
spec and both are deliberate.

**A register's counterparty is stored once, not twice.** The spec calls the same
column ``customer_vatin`` on a sales register and ``vendor_vatin`` on a purchase
register. They are the same fact - who the other party was - and the direction
is already carried by which register the row is in. Storing them under one name
means a rule about unidentified counterparties is written once instead of twice,
and it is impossible to write one that silently checks only half the population.
The spec's names remain the mapping vocabulary; :attr:`CanonicalField.stored_as`
records where each lands.

**Some fields the spec asks for cannot come from a register at all.** A QR code
and a cryptographic stamp live in an e-invoice, not in a spreadsheet export of
one. They are declared here as :attr:`Availability.NOT_IN_REGISTER` so the rules
that need them report why they did not run, rather than passing on absent
evidence.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from enum import StrEnum
from functools import lru_cache
from pathlib import Path

from ..domain.documents import DocumentKind

#: The spec, vendored so the build does not depend on a path outside the repo.
SPEC_FILE = Path(__file__).resolve().parent.parent / "spec" / "audit_rules_spec.json"

#: How the spec names each document type, and what we call it.
SPEC_DOCUMENTS: dict[str, DocumentKind] = {
    "VAT_RETURN": DocumentKind.VAT_RETURN,
    "SALES_REG": DocumentKind.SALES_REGISTER,
    "PURCHASE_REG": DocumentKind.PURCHASE_REGISTER,
    "BANK_STMT": DocumentKind.BANK_STATEMENT,
    "TRIAL_BAL": DocumentKind.TRIAL_BALANCE,
}


class FieldType(StrEnum):
    """What a mapped column holds, and therefore how it is parsed and compared."""

    MONEY = "MONEY"
    DATE = "DATE"
    TEXT = "TEXT"
    #: A VAT identification number, checked against the KSA format.
    TAX_ID = "TAX_ID"
    #: A rate expressed either as 0.15 or as 15%.
    RATE = "RATE"
    #: Yes/no, in whatever spelling a system exports it.
    FLAG = "FLAG"
    #: A closed vocabulary, e.g. standard / zero-rated / exempt.
    CATEGORY = "CATEGORY"
    #: A number that is not money and not a rate - a weight, a count, a volume.
    #: Separate from MONEY because money is quantised to the currency's minor
    #: unit, and a weight rounded to two places is a weight the file did not
    #: state.
    QUANTITY = "QUANTITY"


class Need(StrEnum):
    """Whether a rule can run without this field."""

    #: Mapping fails as a Critical exception if this cannot be resolved.
    REQUIRED = "REQUIRED"
    #: Rules that use it report NOT RUN; everything else proceeds.
    OPTIONAL = "OPTIONAL"


class Availability(StrEnum):
    """Whether this document could carry the field at all."""

    IN_DOCUMENT = "IN_DOCUMENT"
    #: The fact exists, but not in a register export - it lives in the e-invoice
    #: itself. Declared so a rule needing it says so rather than passing.
    NOT_IN_REGISTER = "NOT_IN_REGISTER"


@dataclass(frozen=True, slots=True)
class CanonicalField:
    """One field a document type must yield, and how to recognise it."""

    name: str
    type: FieldType
    need: Need = Need.OPTIONAL
    #: The column it lands in, when that differs from the spec's name for it.
    stored_as: str = ""
    availability: Availability = Availability.IN_DOCUMENT
    #: Whether the register template in use is expected to carry this. False
    #: means its absence is ordinary and not reported as a gap - the column is
    #: still bound, and still read, when a file happens to supply it. Distinct
    #: from availability, which is about whether the document could carry the
    #: fact at all.
    expected: bool = True
    #: Other fields whose binding makes this one redundant. Where every one of
    #: them is bound, nothing downstream reads this field, so asking an auditor
    #: which column it is blocks the case on an answer that cannot move a
    #: figure. Declared on the field rather than branched on in the mapper,
    #: because the fact belongs to the schema: the parser's own first line says
    #: a statement with separate money-in and money-out columns never consults
    #: its direction marker.
    moot_when: tuple[str, ...] = ()
    #: What the field is for, in an auditor's words. Shown on the confirmation
    #: screen, where a bare field name and a row of headings is a puzzle rather
    #: than a question. Empty where the name says it - nobody needs "invoice
    #: date" explained - and written where it does not.
    purpose: str = ""
    #: Header text a real file might use. Matched case- and punctuation-blind.
    aliases: tuple[str, ...] = ()

    @property
    def column(self) -> str:
        return self.stored_as or self.name

    @property
    def required(self) -> bool:
        return self.need is Need.REQUIRED

    @property
    def mappable(self) -> bool:
        return self.availability is Availability.IN_DOCUMENT


def _f(
    name: str,
    type_: FieldType,
    *aliases: str,
    need: Need = Need.OPTIONAL,
    expected: bool = True,
    stored_as: str = "",
    availability: Availability = Availability.IN_DOCUMENT,
    moot_when: tuple[str, ...] = (),
    purpose: str = "",
) -> CanonicalField:
    # By keyword: the dataclass has grown a field between two others before,
    # and a positional call silently put the alias tuple in the wrong slot.
    return CanonicalField(
        name=name,
        type=type_,
        need=need,
        stored_as=stored_as,
        availability=availability,
        expected=expected,
        moot_when=moot_when,
        purpose=purpose,
        aliases=aliases,
    )


# The vocabulary for a counterparty is a small cross-product, not a list. Every
# accounting system writes the party word and the identifier word its own way,
# and hand-enumerating the combinations means the one nobody thought of - "buyer
# TRN" - falls through to a confirmation an auditor should never have been asked
# for. Generating them keeps the recall high without a list that rots.
_PARTY_WORDS: dict[str, tuple[str, ...]] = {
    "customer": ("customer", "client", "buyer", "sold to", "debtor", "receivable"),
    "vendor": ("vendor", "supplier", "seller", "payee", "creditor", "payable"),
}
_ID_WORDS: tuple[str, ...] = (
    "vatin",
    "vat number",
    "vat no",
    "vat reg",
    "vat registration",
    "vat registration number",
    "tax id",
    "tax number",
    "tax no",
    "tax registration number",
    "trn",
    "tin",
    "vat id",
)
_NAME_WORDS: tuple[str, ...] = ("name", "")


def _party_aliases(side: str, words: tuple[str, ...]) -> tuple[str, ...]:
    """Every way a system might write "<party> <identifier>"."""
    return tuple(f"{party} {word}".strip() for party in _PARTY_WORDS[side] for word in words)


#: What an Arabic column heading is *of*. A statement heads its date column
#: تاريخها - "its date", the row being the thing it belongs to - and its
#: description column وصف العملية, "description of the transaction". Neither is
#: an unusual way to write it; the schema simply knew one spelling of each and
#: a file using another had no date and no description at all.
#:
#: Generated for the reason the counterparty vocabulary is generated: it is a
#: head noun against the handful of words for the thing a row represents, and
#: hand-listing that product means the combination nobody thought of is the one
#: that fails. The suffix forms are the same construction with the possessive
#: instead of a following noun.
_AR_SUBJECTS = ("العملية", "الحركة", "القيد", "المعاملة", "السند")
_AR_SUFFIXES = ("ها", "ه")


def _ar_of(*heads: str) -> tuple[str, ...]:
    """ "<head>", "<head> <subject>" and "<head>ها", for each head given."""
    found: list[str] = []
    for head in heads:
        found.append(head)
        found.append(f"ال{head}")
        found.extend(f"{head} {subject}" for subject in _AR_SUBJECTS)
        found.extend(f"{head}{suffix}" for suffix in _AR_SUFFIXES)
    return tuple(found)


# --------------------------------------------------------------- sales register
#: Aliases that mean the same thing on either register, kept together so a
#: vocabulary learned from one file helps with the other.
_SHARED_DATE = (
    "invoice date",
    "date",
    "issue date",
    "document date",
    "tax point",
    "posting date",
    "تاريخ الفاتورة",
    *_ar_of("تاريخ"),
)
#: Arabic writes "total excluding tax" and "total including tax" as a phrase,
#: and the phrase is spelled several ways: the hamza on الإجمالي is often
#: dropped, and الضريبة takes a lam after a preposition. The English vocabulary
#: has carried the excluding/including distinction from the start and the
#: Arabic one did not - so a register headed الإجمالي غير شامل للضريبة had no
#: net column the mapper could find, and its gross column was claimed by the
#: word الإجمالي sitting inside the net one.
#:
#: Generated rather than listed for the reason the counterparty vocabulary is:
#: it is a small cross-product, and hand-enumerating it means the combination
#: nobody thought of falls through to a confirmation nobody should have been
#: asked for.
_AR_TOTAL = ("الإجمالي", "المبلغ")
_AR_TAX = ("الضريبة", "للضريبة")


def _ar_amounts(*qualifiers: str) -> tuple[str, ...]:
    """Every way a file might write "<total> <qualifier> <tax>"."""
    return tuple(
        f"{total} {qualifier} {tax}" for total in _AR_TOTAL for qualifier in qualifiers for tax in _AR_TAX
    ) + tuple(f"{qualifier} {tax}" for qualifier in qualifiers for tax in _AR_TAX)


_SHARED_NET = (
    "net consideration",
    "net",
    "net amount",
    "amount excl vat",
    "amount excluding vat",
    "total excluding vat",
    "total excl vat",
    "total before vat",
    "value excluding vat",
    "taxable amount",
    "taxable value",
    "amount before vat",
    "base amount",
    "excl vat",
    "subtotal",
    "المبلغ قبل الضريبة",
    "الوعاء الضريبي",
    *_ar_amounts("غير شامل", "بدون", "قبل"),
)
_SHARED_GROSS = (
    "gross amount",
    "gross",
    "total incl vat",
    "total including vat",
    "total amount",
    "amount incl vat",
    "total",
    "invoice total",
    "الإجمالي",
    "المبلغ الإجمالي",
    *_ar_amounts("شامل", "شاملة"),
)
_SHARED_RATE = ("vat rate", "tax rate", "rate", "vat %", "vat percent", "نسبة الضريبة")
_SHARED_CATEGORY = (
    "supply category",
    "tax code",
    "vat code",
    "supply type",
    "tax treatment",
    "treatment",
    "vat treatment",
    "category",
    "نوع التوريد",
)
#: How much was supplied, in what unit, and what the file calls the line.
#:
#: Three columns a register has always been able to carry and none of the
#: schemas declared, so every file that had them threw them away: a register
#: exported with a quantity column parsed into rows whose quantity did not
#: exist, and a rule that wanted a unit price had nothing to divide by. They
#: are not expected - most register templates carry only the invoice, the
#: parties and the figures - and they are read whenever a file supplies them.
#: Deliberately short of the obvious words. The fuzzy arm of the scorer rates
#: two short strings by how many characters they share, so "count" reads as
#: "account" at 0.88 and "amount" at 0.73, "volume" reads as "value", and a
#: bare "unit" reads as "amount" - each one enough to put a spurious candidate
#: on a field, and an optional field with a spurious candidate is a
#: confirmation screen raised on a register that mapped perfectly. A header
#: these do not cover comes back to the auditor once; a header these mis-cover
#: interrupts every file.
_SHARED_QUANTITY = (
    "quantity",
    "qty",
    "number of units",
    "no of units",
    "الكمية",
    "العدد",
)
_SHARED_UNIT = (
    "unit of measure",
    "unit of measurement",
    "uom",
    "unit type",
    "measure",
    "الوحدة",
    "وحدة القياس",
)
#: Deliberately not bound to :data:`_SHARED_CATEGORY`. A column headed "type"
#: may be the VAT treatment, or it may be what kind of thing was supplied -
#: goods against services, or a product class - and the two drive different
#: rules. Reading it as the treatment when it is the second would put a
#: product class into every rate check on the file. So it is stored under its
#: own name, shown on the mapping screen like any other column, and an auditor
#: who knows it is the treatment remaps it there.
_SHARED_LINE_TYPE = (
    "line type",
    "item type",
    "type",
    "kind",
    "النوع",
    "نوع الصنف",
)


def _trade_fields() -> tuple[CanonicalField, ...]:
    """The three above, as fields. One definition, both registers."""
    return (
        _f("quantity", FieldType.QUANTITY, *_SHARED_QUANTITY, expected=False),
        _f("unit_of_measure", FieldType.TEXT, *_SHARED_UNIT, expected=False),
        _f("line_type", FieldType.TEXT, *_SHARED_LINE_TYPE, expected=False),
    )


SALES_FIELDS: tuple[CanonicalField, ...] = (
    _f(
        "invoice_number",
        FieldType.TEXT,
        "invoice number",
        "invoice no",
        "invoice #",
        "inv no",
        "inv number",
        "document number",
        "doc no",
        "tax invoice number",
        "رقم الفاتورة",
        need=Need.REQUIRED,
    ),
    _f("invoice_date", FieldType.DATE, *_SHARED_DATE, need=Need.REQUIRED),
    _f(
        "customer_name",
        FieldType.TEXT,
        *_party_aliases("customer", _NAME_WORDS),
        "اسم العميل",
        stored_as="counterparty_name",
    ),
    _f(
        "customer_vatin",
        FieldType.TAX_ID,
        *_party_aliases("customer", _ID_WORDS),
        "vat registration number",
        "الرقم الضريبي للعميل",
        stored_as="counterparty_tax_id",
    ),
    # Not a column of the register template in use: the sheets the platform is
    # given carry the invoice, the parties and the figures, and nothing else.
    # Declared so a rule needing it reports that it did not run, rather than
    # passing on evidence the file never held.
    _f(
        "supply_category",
        FieldType.CATEGORY,
        *_SHARED_CATEGORY,
        expected=False,
    ),
    _f("vat_rate", FieldType.RATE, *_SHARED_RATE, expected=False),
    _f("net_consideration", FieldType.MONEY, *_SHARED_NET, need=Need.REQUIRED, stored_as="amount_excl_vat"),
    _f(
        "output_vat",
        FieldType.MONEY,
        "output vat",
        "output tax",
        "vat charged",
        "vat amount",
        "vat",
        "tax amount",
        "vat value",
        "sales tax",
        "الضريبة",
        "ضريبة القيمة المضافة",
        need=Need.REQUIRED,
        stored_as="vat_charged",
    ),
    _f("gross_amount", FieldType.MONEY, *_SHARED_GROSS, need=Need.REQUIRED, stored_as="total_incl_vat"),
    _f(
        "payment_status",
        FieldType.CATEGORY,
        "payment status",
        "status",
        "paid",
        "settlement status",
        "paid status",
        "حالة السداد",
        expected=False,
    ),
    # Beyond the spec's list, and load-bearing: it is the only thing that
    # identifies a credit note. The sign cannot do it, because both conventions
    # for writing one are in use.
    _f(
        "original_invoice_number",
        FieldType.TEXT,
        "original invoice number",
        "original invoice no",
        "original invoice",
        "against invoice",
        "reference invoice",
        "credit note against",
        "related invoice",
        "adjusted invoice",
        "رقم الفاتورة الأصلية",
        expected=False,
    ),
    _f(
        "description",
        FieldType.TEXT,
        "description",
        "details",
        "item",
        "narrative",
        "particulars",
        *_ar_of("بيان", "وصف", "تفاصيل", "شرح", "معلومات"),
    ),
    # In the e-invoice, never in an export of one.
    _f("qr_code", FieldType.TEXT, "qr code", "qr", availability=Availability.NOT_IN_REGISTER),
    _f(
        "cryptographic_stamp",
        FieldType.TEXT,
        "cryptographic stamp",
        "stamp",
        "invoice hash",
        "previous invoice hash",
        "pih",
        availability=Availability.NOT_IN_REGISTER,
    ),
    *_trade_fields(),
)

# ------------------------------------------------------------ purchase register
PURCHASE_FIELDS: tuple[CanonicalField, ...] = (
    _f(
        "vendor_invoice_number",
        FieldType.TEXT,
        "vendor invoice number",
        "supplier invoice number",
        "invoice number",
        "invoice no",
        "invoice #",
        "inv no",
        "document number",
        "doc no",
        "bill number",
        "رقم الفاتورة",
        need=Need.REQUIRED,
        stored_as="invoice_number",
    ),
    _f("invoice_date", FieldType.DATE, *_SHARED_DATE, need=Need.REQUIRED),
    _f(
        "vendor_name",
        FieldType.TEXT,
        *_party_aliases("vendor", _NAME_WORDS),
        "اسم المورد",
        stored_as="counterparty_name",
    ),
    _f(
        "vendor_vatin",
        FieldType.TAX_ID,
        *_party_aliases("vendor", _ID_WORDS),
        "الرقم الضريبي للمورد",
        stored_as="counterparty_tax_id",
    ),
    # Not a column of the register template in use: the sheets the platform is
    # given carry the invoice, the parties and the figures, and nothing else.
    # Declared so a rule needing it reports that it did not run, rather than
    # passing on evidence the file never held.
    _f(
        "supply_category",
        FieldType.CATEGORY,
        *_SHARED_CATEGORY,
        expected=False,
    ),
    _f("net_consideration", FieldType.MONEY, *_SHARED_NET, need=Need.REQUIRED, stored_as="amount_excl_vat"),
    _f(
        "input_vat",
        FieldType.MONEY,
        "input vat",
        "input tax",
        "vat charged",
        "vat amount",
        "vat",
        "tax amount",
        "vat value",
        "purchase tax",
        "الضريبة",
        "ضريبة القيمة المضافة",
        need=Need.REQUIRED,
        stored_as="vat_charged",
    ),
    _f("gross_amount", FieldType.MONEY, *_SHARED_GROSS, need=Need.REQUIRED, stored_as="total_incl_vat"),
    # Not a column of the register template in use. Declared so a rule needing
    # it reports that it did not run, rather than treating an absent value as
    # a clean one: an unclaimed blocked-VAT column reads as nothing blocked.
    _f(
        "recoverable_flag",
        FieldType.FLAG,
        "recoverable flag",
        "recoverable",
        "is recoverable",
        "deductible",
        "claimable",
        "vat recoverable",
        "قابل للخصم",
        expected=False,
    ),
    _f(
        "non_recoverable_amount",
        FieldType.MONEY,
        "non recoverable amount",
        "non recoverable vat",
        "blocked vat",
        "irrecoverable vat",
        "non deductible vat",
        "الضريبة غير القابلة للخصم",
        expected=False,
    ),
    _f(
        "gl_account",
        FieldType.TEXT,
        "gl account",
        "gl code",
        "account code",
        "nominal account",
        "account",
        "cost centre",
        "الحساب",
        expected=False,
    ),
    # Not a column of the register template in use: the sheets the platform is
    # given carry the invoice, the parties and the figures, and nothing else.
    # Declared so a rule needing it reports that it did not run, rather than
    # passing on evidence the file never held.
    _f("vat_rate", FieldType.RATE, *_SHARED_RATE, expected=False),
    _f(
        "original_invoice_number",
        FieldType.TEXT,
        "original invoice number",
        "original invoice",
        "against invoice",
        "credit note against",
        "رقم الفاتورة الأصلية",
        expected=False,
    ),
    _f(
        "description",
        FieldType.TEXT,
        "description",
        "details",
        "item",
        "narrative",
        "particulars",
        *_ar_of("بيان", "وصف", "تفاصيل", "شرح", "معلومات"),
    ),
    *_trade_fields(),
)

# --------------------------------------------------------------- bank statement
BANK_FIELDS: tuple[CanonicalField, ...] = (
    _f(
        "transaction_date",
        FieldType.DATE,
        "transaction date",
        "value date",
        "date",
        "posting date",
        "booking date",
        *_ar_of("تاريخ"),
        need=Need.REQUIRED,
    ),
    _f(
        "description",
        FieldType.TEXT,
        "description",
        "narrative",
        "particulars",
        "details",
        "transaction details",
        "reference",
        *_ar_of("بيان", "وصف", "تفاصيل", "شرح", "معلومات"),
        need=Need.REQUIRED,
    ),
    _f(
        "counterparty_ref",
        FieldType.TEXT,
        "counterparty ref",
        "counterparty",
        "beneficiary",
        "payer",
        "remitter",
        "originator",
        "against account",
        purpose=(
            "Who the money came from or went to, where the statement gives it a column "
            "of its own. Without it a receipt cannot be traced to the payment that "
            "answers it, and money arriving from one party and leaving to the same one "
            "cannot be measured."
        ),
    ),
    _f(
        "deposit_amount",
        FieldType.MONEY,
        "deposit amount",
        "deposit",
        "credit",
        "credit amount",
        "money in",
        "paid in",
        "receipts",
        # A statement with one amount column lands here and is redirected by
        # the direction field, which is why these are on the deposit side.
        "amount",
        "transaction amount",
        "value",
        "دائن",
        "الدائن",
        "مبلغ الإيداع",
    ),
    _f(
        "withdrawal_amount",
        FieldType.MONEY,
        "withdrawal amount",
        "withdrawal",
        "debit",
        "debit amount",
        "money out",
        "paid out",
        "payments",
        "مدين",
        "المدين",
        "مبلغ السحب",
    ),
    # Beyond the spec's list, and load-bearing. Plenty of banks export one
    # amount column with the direction beside it; without reading that column,
    # every movement lands as a deposit and the whole bank reconciliation is
    # wrong in one direction while looking perfectly well-formed.
    #
    # And moot the rest of the time. Where the file gives money in and money
    # out their own columns the parser never consults this - its first line
    # returns both amounts untouched - so a statement of that shape was being
    # held at a confirmation screen over a column nothing would read.
    _f(
        "direction",
        FieldType.CATEGORY,
        "direction",
        "type",
        "transaction type",
        "dr cr",
        "debit credit",
        "dr/cr",
        "cr dr",
        "movement type",
        "نوع الحركة",
        moot_when=("deposit_amount", "withdrawal_amount"),
        purpose=(
            "Some banks put money in and money out in one column with a Dr/Cr marker "
            "beside it. This is that marker, and a statement with separate columns does "
            "not need one."
        ),
    ),
    _f(
        "running_balance",
        FieldType.MONEY,
        "running balance",
        "balance",
        "closing balance",
        "ledger balance",
        "الرصيد",
    ),
    _f(
        "opening_balance",
        FieldType.MONEY,
        "opening balance",
        "brought forward",
        "b/f",
        "الرصيد الافتتاحي",
        purpose=(
            "The balance the statement starts from. With it and the closing balance the "
            "movements can be walked from one end of the period to the other, which is "
            "what proves no transaction has been left out of the file."
        ),
    ),
    _f(
        "closing_balance",
        FieldType.MONEY,
        "closing balance",
        "carried forward",
        "c/f",
        "الرصيد الختامي",
        purpose="The balance the statement ends at, which the walk has to arrive at.",
    ),
)

# ----------------------------------------------------------------- trial balance
#: What a trial balance is asked to yield.
#:
#: The figure columns come in three pairs - what the account opened at, what
#: moved in the period, what it closed at - and an export that groups them
#: labels the group once and heads all six columns "debit" or "credit". The
#: aliases therefore carry both the grouped wording and the bare one; the
#: composition that puts a group label onto the columns it spans lives in the
#: mapper, because a grouped header is a property of spreadsheets rather than of
#: trial balances.
TRIAL_BALANCE_FIELDS: tuple[CanonicalField, ...] = (
    _f(
        "gl_account_code",
        FieldType.TEXT,
        "gl account code",
        "gl account",
        "account code",
        "account no",
        "account number",
        "gl code",
        "nominal code",
        "code",
        "رمز الحساب",
        "رقم الحساب",
        "الرقم",
        need=Need.REQUIRED,
    ),
    _f(
        "account_name",
        FieldType.TEXT,
        "account name",
        "account description",
        "description",
        "account",
        "name",
        "اسم الحساب",
        "الاسم",
        "البيان",
        need=Need.REQUIRED,
    ),
    _f(
        "account_type", FieldType.CATEGORY, "account type", "type", "classification", "category", "نوع الحساب"
    ),
    _f(
        "opening_debit",
        FieldType.MONEY,
        "opening debit",
        "opening balance debit",
        "opening dr",
        "b/f debit",
        "الرصيد الافتتاحي مدين",
        "رصيد افتتاحي مدين",
        "الرصيد الإفتتاحي مدين",
    ),
    _f(
        "opening_credit",
        FieldType.MONEY,
        "opening credit",
        "opening balance credit",
        "opening cr",
        "b/f credit",
        "الرصيد الافتتاحي دائن",
        "رصيد افتتاحي دائن",
        "الرصيد الإفتتاحي دائن",
    ),
    _f(
        "period_debit",
        FieldType.MONEY,
        "period debit",
        "debit",
        "dr",
        "debit movement",
        "movement debit",
        "الحركة مدين",
        "حركة مدين",
        "مدين",
    ),
    _f(
        "period_credit",
        FieldType.MONEY,
        "period credit",
        "credit",
        "cr",
        "credit movement",
        "movement credit",
        "الحركة دائن",
        "حركة دائن",
        "دائن",
    ),
    _f(
        "closing_debit",
        FieldType.MONEY,
        "closing debit",
        "closing balance debit",
        "closing dr",
        "c/f debit",
        "balance debit",
        "الرصيد النهائي مدين",
        "الرصيد الختامي مدين",
        "رصيد نهائي مدين",
    ),
    _f(
        "closing_credit",
        FieldType.MONEY,
        "closing credit",
        "closing balance credit",
        "closing cr",
        "c/f credit",
        "balance credit",
        "الرصيد النهائي دائن",
        "الرصيد الختامي دائن",
        "رصيد نهائي دائن",
    ),
)

# ----------------------------------------------------------- customs registers
#: A customs declaration, as either direction of it is exported.
#:
#: Imports and exports come off the same declaration system and share almost
#: every column: the same numbering, the same trader, the same weights, the same
#: value in riyals. The direction is carried by which register the row is in, so
#: the shared fields are declared once - a rule about a declaration recorded
#: twice is then written once instead of twice, and it is impossible to write
#: one that silently checks only half the population.
#:
#: Declared as the whole declaration rather than as the columns one export
#: happened to carry. Different systems publish different subsets: one lists the
#: valuation and the weights, the next adds the duty and the VAT paid at the
#: border, a third carries the trader's tax identifier. Every one of those is a
#: field of the declaration, so every one is declared and reported absent where a
#: file omits it. A schema cut down to the first file seen would report nothing
#: missing about the second - and on the import side the field most often
#: missing is the VAT the taxpayer recovers on their return.
_CUSTOMS_FIELDS: tuple[CanonicalField, ...] = (
    _f(
        "declaration_number",
        FieldType.TEXT,
        "declaration number",
        "declaration no",
        "customs declaration number",
        "customs declaration",
        "bayan number",
        "bayan no",
        "bill of entry",
        "sad number",
        "entry number",
        "رقم البيان",
        "رقم البيان الجمركي",
        need=Need.REQUIRED,
    ),
    # A declaration is numbered twice by some systems: provisionally when it is
    # lodged and finally when it clears. Both identify the same movement, and a
    # register that carries only the provisional number is still a register.
    _f(
        "provisional_number",
        FieldType.TEXT,
        "provisional number",
        "provisional no",
        "initial number",
        "initial no",
        "preliminary number",
        "lodgement number",
        "الرقم المبدئي",
    ),
    _f(
        "declaration_date",
        FieldType.DATE,
        "declaration date",
        "import date",
        "export date",
        "clearance date",
        "customs date",
        "release date",
        "date",
        "تاريخ البيان",
        "تاريخ الاستيراد",
        "تاريخ التصدير",
    ),
    # The same date in the calendar the declaration was filed under. Kept as
    # text and never converted: a Hijri date is not a Gregorian one, and turning
    # 1447/07/07 into a date would either be a conversion nobody asked for or a
    # year six centuries out. The auditor gets what the file said.
    _f(
        "hijri_date",
        FieldType.TEXT,
        "hijri date",
        "declaration date hijri",
        "date hijri",
        "تاريخ البيان هجري",
        "التاريخ الهجري",
        "تاريخ هجري",
        "هجري",
    ),
    # "Importer/exporter" is one column on a real declaration, and the file
    # heads it exactly that way. Stored under a name that does not pick a side.
    _f(
        "trader_name",
        FieldType.TEXT,
        "importer name",
        "importer",
        "exporter name",
        "exporter",
        "importer exporter",
        "importer exporter name",
        "consignee",
        "consignee name",
        "consignor",
        "trader name",
        "اسم المستورد",
        "اسم المستورد المصدر",
        "اسم المصدر",
    ),
    _f(
        "trader_vatin",
        FieldType.TAX_ID,
        "importer vatin",
        "importer vat number",
        "importer tax number",
        "importer trn",
        "exporter vat number",
        "exporter tax number",
        "consignee vat number",
        "الرقم الضريبي للمستورد",
        "الرقم الضريبي للمصدر",
    ),
    _f(
        "origin_country",
        FieldType.TEXT,
        "country of origin",
        "origin country",
        "origin",
        "source country",
        "بلد المنشأ",
        "دولة المنشأ",
    ),
    _f(
        "destination_country",
        FieldType.TEXT,
        "country of destination",
        "destination country",
        "destination",
        "دولة المقصد",
        "بلد المقصد",
    ),
    _f(
        "item_description",
        FieldType.TEXT,
        "item description",
        "goods description",
        "description of goods",
        "description",
        "commodity",
        "item",
        "وصف الصنف",
        "وصف الصنف في الفاتورة",
        "البيان",
        "الوصف",
        stored_as="description",
    ),
    _f(
        "hs_code",
        FieldType.TEXT,
        "hs code",
        "harmonised code",
        "harmonized code",
        "tariff code",
        "tariff heading",
        "commodity code",
        "رمز النظام المنسق",
        "البند الجمركي",
    ),
    _f(
        "invoice_quantity",
        FieldType.QUANTITY,
        "invoice quantity",
        "quantity",
        "qty",
        "units",
        "packages",
        "كمية الفاتورة",
        "الكمية",
        "عدد الطرود",
    ),
    # What the invoice behind the declaration was written in. Recorded, not
    # acted on: the value column beside it is already stated in riyals, and
    # deciding that a currency name means something else would be inventing a
    # conversion the file does not carry.
    _f(
        "invoice_currency",
        FieldType.TEXT,
        "invoice currency",
        "currency",
        "عملة الفاتورة",
        "العملة",
    ),
    _f(
        "gross_weight",
        FieldType.QUANTITY,
        "gross weight",
        "total weight",
        "الوزن القائم",
        "الوزن الإجمالي",
    ),
    _f("net_weight", FieldType.QUANTITY, "net weight", "الوزن الصافي"),
    _f(
        "customs_value",
        FieldType.MONEY,
        "customs value",
        "value",
        "value in sar",
        "invoice value",
        "cif value",
        "cif",
        "fob value",
        "fob",
        "dutiable value",
        "declared value",
        "assessed value",
        "statistical value",
        "القيمة",
        "القيمة بالريال",
        "القيمة الجمركية",
        need=Need.REQUIRED,
    ),
)

# ------------------------------------------------------------- import register
#: The shared declaration, plus the two figures only an import carries. Duty and
#: VAT are charged at the border on the way in; nothing is charged on the way
#: out, and declaring these on an export register would report two fields absent
#: from every export file ever produced.
IMPORT_FIELDS: tuple[CanonicalField, ...] = (
    *_CUSTOMS_FIELDS,
    _f(
        "customs_duty",
        FieldType.MONEY,
        "customs duty",
        "duty",
        "duty amount",
        "tariff amount",
        "الرسوم الجمركية",
        "الرسوم",
    ),
    # The field a return's recoverable input VAT on imports is checked against.
    # Absent from plenty of customs exports, which is exactly why it is declared:
    # a register with no VAT column has not shown that no VAT was paid.
    _f(
        "import_vat",
        FieldType.MONEY,
        "import vat",
        "vat paid",
        "vat at import",
        "vat amount",
        "vat",
        "tax amount",
        "الضريبة",
        "ضريبة القيمة المضافة",
        "الضريبة عند الاستيراد",
    ),
)

# ------------------------------------------------------------- export register
#: The shared declaration and nothing more.
#:
#: An export carries no duty and no VAT - that is what zero rating means - so
#: the schema does not declare fields whose absence would be reported on every
#: file. What an export register is *for* is the other half of a zero-rated
#: sale: the return declares exports in one box, and this is the customs
#: evidence that goods actually left.
EXPORT_FIELDS: tuple[CanonicalField, ...] = _CUSTOMS_FIELDS

# -------------------------------------------------------------------- VAT return
#: A return is read as labelled boxes down a column rather than as a table, so
#: its "mapping" is box-label matching. Declared here for completeness of the
#: schema and so the spec check below has something to compare against.
VAT_RETURN_FIELDS: tuple[CanonicalField, ...] = (
    _f(
        "tax_period",
        FieldType.TEXT,
        "tax period",
        "period",
        "return period",
        "الفترة الضريبية",
        need=Need.REQUIRED,
    ),
    _f("filing_frequency", FieldType.CATEGORY, "filing frequency", "frequency", "monthly", "quarterly"),
    _f("standard_sales_net", FieldType.MONEY, "standard rated sales", "standard sales", "box 1"),
    _f("standard_output_vat", FieldType.MONEY, "standard output vat", "output vat", "vat on sales"),
    _f("zero_rated_sales", FieldType.MONEY, "zero rated sales", "zero rated domestic sales", "box 3"),
    _f("exempt_sales", FieldType.MONEY, "exempt sales", "box 5"),
    _f("rcm_output_vat", FieldType.MONEY, "reverse charge", "rcm output vat", "reverse charge vat"),
    _f("recoverable_input_vat", FieldType.MONEY, "recoverable input vat", "input vat", "vat on purchases"),
    _f("net_vat_payable", FieldType.MONEY, "net vat due", "net vat payable", "vat payable", "box 16"),
    _f(
        "prior_period_adjustments",
        FieldType.MONEY,
        "corrections from previous period",
        "prior period adjustments",
        "box 14",
    ),
)


#: The taxpayer's own trade listings, which are registers restricted to one
#: direction. The same schema on purpose, and not a copy of it: whatever
#: vocabulary the sales register learns, an export listing gets, because they
#: are the same document with a filter applied. The direction only decides
#: which party the counterparty is - a customer on the way out, a supplier on
#: the way in - and that is what picks the schema rather than a third one.
TAXPAYER_EXPORT_FIELDS: tuple[CanonicalField, ...] = SALES_FIELDS
TAXPAYER_IMPORT_FIELDS: tuple[CanonicalField, ...] = PURCHASE_FIELDS


SCHEMAS: dict[DocumentKind, tuple[CanonicalField, ...]] = {
    DocumentKind.SALES_REGISTER: SALES_FIELDS,
    DocumentKind.PURCHASE_REGISTER: PURCHASE_FIELDS,
    DocumentKind.BANK_STATEMENT: BANK_FIELDS,
    DocumentKind.TRIAL_BALANCE: TRIAL_BALANCE_FIELDS,
    DocumentKind.CUSTOMS_IMPORT: IMPORT_FIELDS,
    DocumentKind.CUSTOMS_EXPORT: EXPORT_FIELDS,
    DocumentKind.TAXPAYER_IMPORTS: TAXPAYER_IMPORT_FIELDS,
    DocumentKind.TAXPAYER_EXPORTS: TAXPAYER_EXPORT_FIELDS,
    DocumentKind.VAT_RETURN: VAT_RETURN_FIELDS,
}

#: The types that are read as a row-per-record table, and so go through the
#: column mapper. A return does not: it is labelled boxes down a column.
TABULAR_KINDS: tuple[DocumentKind, ...] = (
    DocumentKind.SALES_REGISTER,
    DocumentKind.PURCHASE_REGISTER,
    DocumentKind.BANK_STATEMENT,
    DocumentKind.TRIAL_BALANCE,
    DocumentKind.CUSTOMS_IMPORT,
    DocumentKind.CUSTOMS_EXPORT,
    DocumentKind.TAXPAYER_IMPORTS,
    DocumentKind.TAXPAYER_EXPORTS,
)


def schema_for(kind: DocumentKind) -> tuple[CanonicalField, ...]:
    """The canonical fields for a document type, or nothing if it has none."""
    return SCHEMAS.get(kind, ())


def field_for(kind: DocumentKind, name: str) -> CanonicalField | None:
    return next((f for f in schema_for(kind) if f.name == name), None)


def required_fields(kind: DocumentKind) -> tuple[str, ...]:
    return tuple(f.name for f in schema_for(kind) if f.required)


def mappable_fields(kind: DocumentKind) -> tuple[CanonicalField, ...]:
    """Fields a header could plausibly carry - excludes e-invoice-only ones."""
    return tuple(f for f in schema_for(kind) if f.mappable)


@lru_cache(maxsize=1)
def spec_document() -> dict:
    """The vendored rule spec, read once."""
    return json.loads(SPEC_FILE.read_text(encoding="utf-8"))


def spec_canonical_fields() -> dict[DocumentKind, tuple[str, ...]]:
    """What the spec says each document type must yield."""
    declared = spec_document()["field_mapping"]["canonical_fields"]
    return {
        SPEC_DOCUMENTS[name]: tuple(fields) for name, fields in declared.items() if name in SPEC_DOCUMENTS
    }


def missing_against_spec() -> dict[DocumentKind, tuple[str, ...]]:
    """Spec fields this schema does not declare. Empty is the only acceptable value.

    Checked by a test rather than at import: a schema that has drifted from the
    spec should fail the build loudly, not degrade a running audit quietly.
    """
    gaps: dict[DocumentKind, tuple[str, ...]] = {}
    for kind, wanted in spec_canonical_fields().items():
        have = {f.name for f in schema_for(kind)}
        absent = tuple(name for name in wanted if name not in have)
        if absent:
            gaps[kind] = absent
    return gaps
