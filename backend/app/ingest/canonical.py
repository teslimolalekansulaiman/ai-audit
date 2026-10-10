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
from dataclasses import dataclass, replace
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
    #: Fields this one stands in for: where this column is bound, the parser
    #: derives theirs from it, so their absence from the file is not a gap.
    #: The other direction of :attr:`moot_when`, and a different question -
    #: that one asks whether anything would read this field, this one asks
    #: whether the file answered those fields by another route. Declared rather
    #: than inferred from the reverse, because only some stand-ins carry the
    #: figure: a Dr/Cr marker makes the debit and credit columns redundant
    #: alongside a movement column and recovers nothing on its own.
    #:
    #: A stand-in may be weaker than what it replaces, and saying so is the
    #: business of the rule that needs the difference rather than of the
    #: structure report. A signed movement column answers "what moved" and not
    #: "what was debited", and the checks that need one side alone decline and
    #: name this as the reason.
    substitutes: tuple[str, ...] = ()
    #: What the field is for, in an auditor's words. Shown on the confirmation
    #: screen, where a bare field name and a row of headings is a puzzle rather
    #: than a question. Empty where the name says it - nobody needs "invoice
    #: date" explained - and written where it does not.
    purpose: str = ""
    #: Whether the field says something about each line on its own - a
    #: counterparty, which differs from one movement to the next. A column
    #: carrying one value on every row of a long sheet is a fact about the
    #: sheet (the account it is for, its currency), so it is not offered for a
    #: field like this however well its heading reads. Asked about, never
    #: excluded: the auditor can still choose it.
    varies: bool = False
    #: Fields from which the parser builds this one where the file has no
    #: column for it. A required field with these bound does not fail the
    #: mapping when it is absent - the parser derives it - and unlike
    #: :attr:`substitutes` the absence is still reported, because what is
    #: derived is weaker than what the file would have stated.
    derived_from: tuple[str, ...] = ()
    #: Fields with which a sheet may be read without this required one. Not
    #: derived - nothing stands in for it - so every check that needs it
    #: declines and says why; but the rest of the sheet is read rather than
    #: refused, which is the strongest test the columns support.
    optional_when: tuple[str, ...] = ()
    #: Header text a real file might use. Matched case- and punctuation-blind.
    aliases: tuple[str, ...] = ()

    @property
    def column(self) -> str:
        return self.stored_as or self.name

    @property
    def required(self) -> bool:
        return self.need is Need.REQUIRED

    @property
    def excused_by(self) -> tuple[str, ...]:
        """The fields whose binding lets the file be read without this one."""
        return self.derived_from or self.optional_when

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
    substitutes: tuple[str, ...] = (),
    purpose: str = "",
    varies: bool = False,
    derived_from: tuple[str, ...] = (),
    optional_when: tuple[str, ...] = (),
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
        substitutes=substitutes,
        purpose=purpose,
        varies=varies,
        derived_from=derived_from,
        optional_when=optional_when,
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


#: Where the other party is, as a register states it. Generated like the
#: identifiers above, and for the same reason: "supplier country", "vendor
#: country" and "seller country" are one heading written three ways.
_COUNTRY_WORDS: tuple[str, ...] = ("country", "country code")


def _country_field(side: str, name: str, arabic: tuple[str, ...], purpose: str) -> CanonicalField:
    """The party's country, on either register. One definition, both sides."""
    return _f(
        name,
        FieldType.TEXT,
        "country",
        "country code",
        *_party_aliases(side, _COUNTRY_WORDS),
        f"country of {side}",
        f"{side}'s country",
        "الدولة",
        "البلد",
        *arabic,
        stored_as="counterparty_country",
        expected=False,
        purpose=purpose,
    )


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


#: The tax on a line, in the wordings an Arabic register heads it with beside
#: the bare word: its amount, and its value. The English lists carry "tax
#: amount", "vat amount" and "vat value"; these are the same three.
_VAT_AMOUNT_AR: tuple[str, ...] = (
    "مبلغ الضريبة",
    "قيمة الضريبة",
    "مبلغ ضريبة القيمة المضافة",
    "قيمة ضريبة القيمة المضافة",
)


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
    # What a ledger export calls the extended value of one invoice line, which
    # is the net of it. Bound by character overlap with "net amount" before it
    # was written down - 0.857 against a 0.85 floor, which a neighbouring
    # column or a slightly different spelling was enough to lose.
    "line amount",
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
    # The Arabic for "net", "net amount" and "net value", which the English
    # half of this list has had from the start. A purchase register headed its
    # net column الصافى and the column went unmapped: the fold already reads ى
    # as ي, so the spelling was never the gap - the word was not on the list.
    "الصافي",
    "صافي",
    "صافي المبلغ",
    "المبلغ الصافي",
    "صافي القيمة",
    "القيمة الصافية",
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
    # The same figure the line above names, written the way a system that
    # already has a "line amount" column writes it. Absent, a register
    # carrying both was refused for a gross column it supplied.
    "invoice amount",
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


#: The currency a line was invoiced in, the rate it was converted at, and its
#: figures before conversion. Matched only by headings that say they are the
#: foreign side - "CCY", "foreign", "in currency" - never by the bare figure
#: names: a register carrying "Line Amount (USD)" beside "Line Amount (SAR)"
#: has its riyal column bound by the vocabulary already, and nothing here may
#: compete for it.
_CURRENCY = ("invoice currency", "invoice ccy", "currency code", "currency", "عملة الفاتورة", "العملة")
_EXCHANGE_RATE = (
    "exchange rate",
    "fx rate",
    "conversion rate",
    "rate of exchange",
    "سعر الصرف",
    "سعر التحويل",
)
_FOREIGN_NET = (
    "line amount ccy",
    "net amount ccy",
    "amount ccy",
    "amount in currency",
    "foreign amount",
    "foreign currency amount",
    "المبلغ بالعملة الأجنبية",
)
_FOREIGN_VAT = ("vat ccy", "tax ccy", "vat in currency", "foreign vat", "الضريبة بالعملة الأجنبية")


def _currency_fields() -> tuple[CanonicalField, ...]:
    """The four above, as fields. One definition, both registers."""
    return (
        _f(
            "invoice_currency",
            FieldType.TEXT,
            *_CURRENCY,
            expected=False,
            purpose=(
                "The currency the line was invoiced in. Without it a figure cannot be told from "
                "the same figure in another currency."
            ),
        ),
        # A quantity, not a rate: a rate column above one is read as a
        # percentage and divided by a hundred, and 3.75 riyals to the dollar
        # is not 3.75 per cent.
        _f(
            "exchange_rate",
            FieldType.QUANTITY,
            *_EXCHANGE_RATE,
            expected=False,
            purpose=(
                "The rate the line was converted to riyals at. With the amounts before "
                "conversion it is what lets the conversion itself be checked."
            ),
        ),
        _f(
            "foreign_net_amount",
            FieldType.MONEY,
            *_FOREIGN_NET,
            expected=False,
            purpose="The line's amount excluding VAT in the currency it was invoiced in.",
        ),
        _f(
            "foreign_vat",
            FieldType.MONEY,
            *_FOREIGN_VAT,
            expected=False,
            purpose="The line's VAT in the currency it was invoiced in.",
        ),
    )


def _trade_fields() -> tuple[CanonicalField, ...]:
    """The three above, as fields. One definition, both registers."""
    return (
        _f(
            "quantity",
            FieldType.QUANTITY,
            *_SHARED_QUANTITY,
            expected=False,
            purpose=(
                "How much the line is for, where the register says. With the unit and the net "
                "it makes a unit price, which is what lets the same thing at two different "
                "prices be noticed at all."
            ),
        ),
        _f(
            "unit_of_measure",
            FieldType.TEXT,
            *_SHARED_UNIT,
            expected=False,
            purpose=(
                "What the quantity is counted in. A quantity with no unit cannot be "
                "compared between two lines, so this column is what makes the quantity "
                "worth reading."
            ),
        ),
        _f(
            "line_type",
            FieldType.TEXT,
            *_SHARED_LINE_TYPE,
            expected=False,
            purpose=(
                "Whether the row is an invoice, a credit note or a debit note, where the "
                "register labels it. A negative amount and a credit note are not the same "
                "fact, and a file that labels its rows does not have to be read by sign."
            ),
        ),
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
        purpose=(
            "What identifies the invoice. Two entries for one invoice and two invoices "
            "cannot be told apart without it, and a finding that names no invoice is one "
            "the taxpayer cannot check."
        ),
    ),
    _f(
        "invoice_date",
        FieldType.DATE,
        *_SHARED_DATE,
        need=Need.REQUIRED,
        purpose=(
            "When the supply was invoiced. Everything that turns on timing reads this - "
            "whether a line falls inside the period under audit, and how the register's "
            "activity is spread across the months of it."
        ),
    ),
    _f(
        "customer_name",
        FieldType.TEXT,
        *_party_aliases("customer", _NAME_WORDS),
        "اسم العميل",
        stored_as="counterparty_name",
        purpose=(
            "Who was supplied. What lets sales be grouped by customer, and what a finding "
            "has to name before the taxpayer can look the transaction up."
        ),
    ),
    _f(
        "customer_vatin",
        FieldType.TAX_ID,
        *_party_aliases("customer", _ID_WORDS),
        "vat registration number",
        "الرقم الضريبي للعميل",
        stored_as="counterparty_tax_id",
        purpose=(
            "The customer's VAT registration, where the register carries one. It is what a "
            "registration check runs against, and what separates a sale to a registered "
            "business from one to a consumer. A register without it is not a failing "
            "register - the checks that need it decline and say which column stopped them."
        ),
    ),
    _country_field(
        "customer",
        "customer_country",
        ("بلد العميل", "دولة العميل"),
        (
            "Where the customer is, where the register says. With the currency and the VAT "
            "charged it is what says whether a supply left the Kingdom, which a register's "
            "figures alone cannot."
        ),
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
        purpose=(
            "The treatment the taxpayer put on the line: standard rated, zero rated, exempt "
            "or out of scope. Where it is stated, the treatment can be tested against the "
            "VAT actually charged. Where it is absent the arithmetic alone still narrows a "
            "line to the lawful answers, which is weaker and is reported as the weaker "
            "basis."
        ),
    ),
    _f(
        "vat_rate",
        FieldType.RATE,
        *_SHARED_RATE,
        expected=False,
        purpose=(
            "The rate the taxpayer applied, where they state it as a rate rather than "
            "leaving it to be derived from the figures."
        ),
    ),
    _f(
        "net_consideration",
        FieldType.MONEY,
        *_SHARED_NET,
        need=Need.REQUIRED,
        stored_as="amount_excl_vat",
        purpose=(
            "The consideration before VAT. The base every rate and every total on the line "
            "is checked against."
        ),
    ),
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
        # The English list's other wordings, in Arabic: tax amount, VAT value,
        # output tax, sales tax. Only the bare word and the full name were here.
        *_VAT_AMOUNT_AR,
        "ضريبة المخرجات",
        "ضريبة المبيعات",
        need=Need.REQUIRED,
        stored_as="vat_charged",
        purpose=(
            "The VAT charged on the line. Without it there is no output tax on the register "
            "to test, whatever else the file carries."
        ),
    ),
    _f(
        "gross_amount",
        FieldType.MONEY,
        *_SHARED_GROSS,
        need=Need.REQUIRED,
        stored_as="total_incl_vat",
        purpose=(
            "The total the customer was invoiced. It closes the line's arithmetic: net plus "
            "VAT against what was actually billed."
        ),
    ),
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
        purpose=(
            "Whether the invoice was settled, where the register says so. What separates an "
            "invoice merely unpaid from one written off, and neither can be examined on a "
            "file that does not say."
        ),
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
        purpose=(
            "The invoice a credit note reverses. Without it a reversal cannot be traced to "
            "the sale it reverses - and a credit note pointing at no invoice is itself "
            "worth asking about."
        ),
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
        purpose=(
            "What was supplied, in the taxpayer's own words. The only column that says what "
            "a transaction was rather than what it amounted to, so every question about the "
            "nature of a supply is put to this one."
        ),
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
    *_currency_fields(),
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
        purpose=(
            "The supplier's own invoice number - what the deduction on this line is claimed "
            "against, and what the taxpayer would be asked to produce."
        ),
    ),
    _f(
        "invoice_date",
        FieldType.DATE,
        *_SHARED_DATE,
        need=Need.REQUIRED,
        purpose=(
            "When the purchase was invoiced. What decides whether the input tax falls in "
            "the period it was claimed in, and how long after the supply the deduction was "
            "taken."
        ),
    ),
    _f(
        "vendor_name",
        FieldType.TEXT,
        *_party_aliases("vendor", _NAME_WORDS),
        "اسم المورد",
        stored_as="counterparty_name",
        purpose=(
            "Who supplied. What lets purchases be grouped by supplier, and what a finding "
            "has to name before the taxpayer can find the invoice."
        ),
    ),
    _f(
        "vendor_vatin",
        FieldType.TAX_ID,
        *_party_aliases("vendor", _ID_WORDS),
        "الرقم الضريبي للمورد",
        stored_as="counterparty_tax_id",
        purpose=(
            "The supplier's VAT registration, where the register carries one. Input tax is "
            "deductible on a supply from a registered supplier, so this is the column a "
            "deduction's supporting registration is tested against. Without it those checks "
            "decline and name the absence."
        ),
    ),
    # Read as evidence and never as an answer. A supplier abroad may invoice
    # services, and a supplier at home may invoice in dollars: whether a line is
    # goods that crossed the border is read from this beside the currency, the
    # VAT charged and what the lines describe, and an auditor confirms it.
    _country_field(
        "vendor",
        "vendor_country",
        ("بلد المورد", "دولة المورد"),
        (
            "Where the supplier is, where the register says. With the currency and the VAT "
            "charged it is the evidence for whether a purchase crossed the border - which is "
            "what decides whether a customs declaration should stand behind it."
        ),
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
        purpose=(
            "The treatment the taxpayer put on the purchase. Where it is stated it can be "
            "tested against the VAT claimed; where it is absent the figures alone are a "
            "weaker basis, and the weaker basis is reported as one."
        ),
    ),
    _f(
        "net_consideration",
        FieldType.MONEY,
        *_SHARED_NET,
        need=Need.REQUIRED,
        stored_as="amount_excl_vat",
        purpose=("The consideration before VAT - the base the input tax on the line is checked against."),
    ),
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
        # As on the sales side: tax amount, VAT value, input tax, purchase tax.
        *_VAT_AMOUNT_AR,
        "ضريبة المدخلات",
        "ضريبة المشتريات",
        need=Need.REQUIRED,
        stored_as="vat_charged",
        purpose=(
            "The VAT the taxpayer is claiming back on this line. The figure every deduction "
            "test is about, so a register without it supports none of them."
        ),
    ),
    _f(
        "gross_amount",
        FieldType.MONEY,
        *_SHARED_GROSS,
        need=Need.REQUIRED,
        stored_as="total_incl_vat",
        purpose=(
            "The total the supplier invoiced. It closes the line's arithmetic: net plus VAT "
            "against what was actually paid."
        ),
    ),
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
        purpose=(
            "Whether the taxpayer themselves treated the input tax as recoverable, where "
            "the register says. It is their own position on the line, which is what a "
            "question about restricted expenditure is put against."
        ),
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
        purpose=(
            "How much of the VAT the taxpayer did not claim, where the register separates "
            "it from what they did."
        ),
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
        purpose=(
            "Which account the purchase was posted to. What ties a line in the register to "
            "the books, and what lets purchases be grouped by what they were bought for "
            "rather than by who sold them."
        ),
    ),
    # Not a column of the register template in use: the sheets the platform is
    # given carry the invoice, the parties and the figures, and nothing else.
    # Declared so a rule needing it reports that it did not run, rather than
    # passing on evidence the file never held.
    _f(
        "vat_rate",
        FieldType.RATE,
        *_SHARED_RATE,
        expected=False,
        purpose=(
            "The rate the taxpayer applied, where they state it as a rate rather than "
            "leaving it to be derived from the figures."
        ),
    ),
    _f(
        "original_invoice_number",
        FieldType.TEXT,
        "original invoice number",
        "original invoice",
        "against invoice",
        "credit note against",
        "رقم الفاتورة الأصلية",
        expected=False,
        purpose=(
            "The invoice a credit note reverses. Without it a reversal cannot be traced to "
            "the purchase it reverses."
        ),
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
        purpose=(
            "What was bought, in the taxpayer's own words. Whether expenditure is "
            "deductible is a question about what it was for, so it is put to this column "
            "and to no other - which is why a register without it leaves those questions "
            "untestable rather than passed."
        ),
    ),
    *_trade_fields(),
    *_currency_fields(),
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
        # A list of deposits with an amount and a description and no dates is
        # still the credit side of the account, and rule 22 is asked of exactly
        # that. Read without the date; every check that needs one declines and
        # names it.
        optional_when=("deposit_amount",),
        purpose=(
            "When the money moved. What places a deposit inside or outside the period under "
            "audit, and what lets a receipt be lined up against the invoice it might be "
            "paying."
        ),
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
        purpose=(
            "What the bank wrote against the movement. The only thing on a statement that "
            "says what a deposit was for, so whether a credit is payment for a supply is a "
            "question put to this column."
        ),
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
        varies=True,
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
        # The same three words in Arabic. A deposits sheet headed المبلغ - the
        # amount - had its only figure column left unmapped while the English
        # word was on the list.
        "المبلغ",
        "مبلغ",
        "مبلغ العملية",
        "القيمة",
        "دائن",
        "الدائن",
        "مبلغ الإيداع",
        purpose=(
            "Money in. The population every question about undeclared receipts is asked of, "
            "so a statement whose credits cannot be identified supports none of them."
        ),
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
        purpose=(
            "Money out. Needed to walk the account from its opening balance to its closing "
            "one, which is what shows no movement has been left out of the file."
        ),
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
        purpose=(
            "The balance after each movement, where the statement carries one. It makes the "
            "walk checkable line by line rather than only end to end, so a gap can be "
            "located instead of merely detected."
        ),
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
        # The abbreviations an export writes when the column is narrow. Not a
        # long tail worth chasing - these three spellings cover what ledger
        # software actually prints - and the cost of missing one is a required
        # field unbound, which stops the file rather than misreading it.
        "acc no",
        "acct no",
        "a/c no",
        "acc code",
        "رمز الحساب",
        "رقم الحساب",
        "الرقم",
        need=Need.REQUIRED,
        # Required, and not a reason to refuse a file that has none. A trial
        # balance exported without codes is still a trial balance, and refusing
        # it stopped a case at the mapping screen with no answer an auditor
        # could give: "not in this file" was true and was not accepted. Where
        # there are no codes the account's own words are its identity - see
        # statements.parse_trial_balance - and the absence is still reported,
        # because an identity built from names is weaker.
        derived_from=("account_name",),
        purpose=(
            "The account's code. It is the identity a classification is remembered against, "
            "so a chart settled on one case does not have to be settled again on the next. "
            "Where the file carries none, the account's own name - with whatever else on "
            "the row tells two accounts of one name apart - stands in, and is weaker."
        ),
    ),
    _f(
        "account_name",
        FieldType.TEXT,
        "account name",
        "account description",
        "description",
        "desc",
        "account",
        "name",
        "اسم الحساب",
        "الاسم",
        "البيان",
        # The bare words the English list already carries - "account",
        # "description" - in Arabic. A chart headed رقم الحساب and الحساب, the
        # account number and the account, had its names column offered to
        # nothing, and the trial balance stopped at a required field while the
        # same layout in English bound on its own.
        "الحساب",
        "حساب",
        "الوصف",
        "وصف",
        need=Need.REQUIRED,
        purpose=(
            "What the taxpayer calls the account. Read with the code to establish what the "
            "account holds - and a name that has changed under a code that has not is what "
            "sends an earlier classification back to be looked at, because a rename usually "
            "means the account now holds something else."
        ),
    ),
    _f(
        "account_type",
        FieldType.CATEGORY,
        "account type",
        "type",
        "classification",
        "category",
        "نوع الحساب",
        purpose=(
            "The class the taxpayer's own system puts the account in. Their assertion about "
            "their own books: worth reading as evidence, and not a substitute for the "
            "classification an auditor confirms."
        ),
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
        purpose=(
            "The account's balance at the start of the period, on the debit side. With the "
            "movement and the closing balance it lets the account be walked from one end of "
            "the period to the other instead of its closing figure being taken on trust."
        ),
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
        purpose=(
            "The account's balance at the start of the period, on the credit side. The "
            "other half of the opening position, for a trial balance that presents the two "
            "in separate columns."
        ),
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
        purpose=(
            "What moved through the account during the period, on the debit side. The "
            "figure a register's own total is compared against when the books and the "
            "transaction listing are put side by side."
        ),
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
        purpose=("What moved through the account during the period, on the credit side."),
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
        purpose=(
            "The balance the account ends the period at, on the debit side. What the "
            "opening balance and the movement have to arrive at, and the figure a return is "
            "reconciled back to."
        ),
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
        purpose=("The balance the account ends the period at, on the credit side."),
    ),
    # ----------------------------------------- the same figures, written once
    #
    # Beyond the six columns above, and load-bearing for the same reason the
    # bank statement's direction marker is. There is no standard trial balance.
    # Plenty of systems export one signed column per stage - a balance of
    # -5,000 meaning a credit of 5,000 - and plenty export one movement column
    # with a Dr/Cr marker beside it. A vocabulary that knows only the
    # two-column form does not merely miss those files: it holds the auditor at
    # a confirmation screen over columns it has no name for, and reports a
    # perfectly ordinary trial balance as one it cannot read.
    #
    # Each is moot where its pair is present, so a file of the six-column shape
    # is never asked about a column nothing would consult.
    #
    # A signed *balance* and a signed *movement* are not equally informative,
    # and the parser and the comparisons downstream both say so. A balance of
    # -5,000 is a credit of 5,000 and nothing is lost. A movement of 200 is a
    # net figure that could be 200 debited, or a million debited against
    # 999,800 credited - and the two comparisons that need one side on its own
    # decline and say why rather than reading the net as either.
    _f(
        "opening_balance",
        FieldType.MONEY,
        "opening balance",
        "opening",
        "balance b/f",
        "brought forward",
        "b/f",
        "beginning balance",
        "الرصيد الافتتاحي",
        "الرصيد الإفتتاحي",
        "رصيد افتتاحي",
        "رصيد أول المدة",
        moot_when=("opening_debit", "opening_credit"),
        substitutes=("opening_debit", "opening_credit"),
        purpose=(
            "The balance at the start of the period written as one signed figure, where the "
            "file does not split it into debit and credit columns. Negative is read as a "
            "credit balance, which loses nothing: a balance stands on one side or the other."
        ),
    ),
    _f(
        "period_movement",
        FieldType.MONEY,
        "movement",
        "period movement",
        "net movement",
        "movement for the period",
        "activity",
        "period activity",
        "transactions",
        "الحركة",
        "حركة الفترة",
        "صافي الحركة",
        moot_when=("period_debit", "period_credit"),
        substitutes=("period_debit", "period_credit"),
        purpose=(
            "The period's movement written as one signed figure. Enough to walk the account "
            "and to compare totals, and not enough for the two comparisons that need the "
            "debits or the credits alone - what customers were billed, what stock went out - "
            "because a net figure has already cancelled them against each other."
        ),
    ),
    _f(
        "movement_direction",
        FieldType.CATEGORY,
        "movement direction",
        "dr cr",
        "debit credit",
        "dr/cr",
        "cr dr",
        "movement type",
        "نوع الحركة",
        "مدين دائن",
        moot_when=("period_debit", "period_credit"),
        purpose=(
            "The marker beside a single movement column saying which side it fell on. Where "
            "a file carries it the debits and the credits are recoverable from one column, "
            "and every comparison runs; where it does not, the movement is net only."
        ),
    ),
    _f(
        "closing_balance",
        FieldType.MONEY,
        "closing balance",
        "closing",
        # A trial balance whose only figure column says "balance" and nothing
        # else is stating the position at the date it was drawn, which is the
        # closing one: that is what a balance is on a document with a period on
        # its header. Written out as this field's own alias rather than left to
        # be settled on score, because the word sits inside the aliases of five
        # other columns and scores identically against all of them - so without
        # it the auditor is asked six questions about one column, or worse, the
        # allocator picks one.
        "balance",
        "balance c/f",
        "carried forward",
        "c/f",
        "ending balance",
        "الرصيد",
        "الرصيد النهائي",
        "الرصيد الختامي",
        "رصيد نهائي",
        "رصيد آخر المدة",
        moot_when=("closing_debit", "closing_credit"),
        substitutes=("closing_debit", "closing_credit"),
        purpose=(
            "The balance at the end of the period written as one signed figure. Negative is "
            "read as a credit balance."
        ),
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
        # "DEC", the abbreviation an extract writes when the column is narrow,
        # in the way "acc no" stands for an account number.
        "dec number",
        "dec no",
        "رقم البيان",
        "رقم البيان الجمركي",
        need=Need.REQUIRED,
        purpose=(
            "What identifies the customs declaration. The reference a movement is traced "
            "by, and what the taxpayer would be asked to produce for it."
        ),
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
        purpose=(
            "The number some systems give a declaration when it is lodged, before the one "
            "it clears under. Both name the same movement, so either will match it."
        ),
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
        purpose=(
            "When the declaration was lodged or cleared. What decides the period an import "
            "or export falls in, and therefore the return it belongs to."
        ),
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
        purpose=(
            "The same date in the calendar the declaration was filed under, kept as the "
            "file wrote it. Never converted: turning a Hijri date into a Gregorian one "
            "would be either a conversion nobody asked for or a year six centuries out."
        ),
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
        purpose=(
            "The importer or exporter named on the declaration - one column on a real "
            "declaration, whichever direction it is. What ties the movement to a party."
        ),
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
        purpose=(
            "The trader's VAT registration on the declaration. What matches a customs "
            "movement to the taxpayer whose return is under audit, rather than to a "
            "similarly named party."
        ),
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
        purpose=(
            "Where the goods came from. What distinguishes an import from a movement inside "
            "the customs union, and the two are not taxed the same way."
        ),
    ),
    _f(
        "destination_country",
        FieldType.TEXT,
        "country of destination",
        "destination country",
        "destination",
        "دولة المقصد",
        "بلد المقصد",
        purpose=(
            "Where the goods went. On an export it is what an entitlement to zero rating "
            "turns on, so a declaration without it leaves that untested."
        ),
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
        purpose=(
            "What was declared, in the declaration's own words. The only column that says "
            "what moved rather than what it was worth."
        ),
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
        purpose=(
            "The tariff classification of the goods. What the rate applied to them follows "
            "from, and what lets the same goods be recognised across declarations."
        ),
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
        purpose=(
            "How much was declared. With the value it gives a unit value, which is what "
            "lets the same goods declared twice at different values be noticed."
        ),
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
        purpose=(
            "The currency the supplier invoiced in. Without it a figure cannot be told from "
            "the same figure in another currency, and a comparison against the register "
            "would be arithmetic on two different units."
        ),
    ),
    _f(
        "gross_weight",
        FieldType.QUANTITY,
        "gross weight",
        "total weight",
        "الوزن القائم",
        "الوزن الإجمالي",
        purpose=(
            "The declared weight including packaging. Read with the net weight and the "
            "quantity, it is what makes one declaration comparable with another for the "
            "same goods."
        ),
    ),
    _f(
        "net_weight",
        FieldType.QUANTITY,
        "net weight",
        "الوزن الصافي",
        purpose=(
            "The declared weight of the goods themselves. The figure a shipment's size is "
            "compared on when the quantity is stated in units that differ between files."
        ),
    ),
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
        # An extract of the tax side of a declaration states what VAT was due
        # and what was paid, and no value. The base is then the expected VAT at
        # the standard rate - arithmetic, done here and marked as derived - and
        # its absence is still reported.
        derived_from=("expected_vat",),
        purpose=(
            "The value customs assessed the goods at. The base the duty and the import VAT "
            "on the declaration are worked out from."
        ),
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
        purpose=(
            "The duty assessed on the declaration. Part of what the import VAT is charged "
            "on, so it has to be separable from the VAT itself rather than summed with it."
        ),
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
        purpose=(
            "The VAT charged at import. The figure a deduction claimed on the purchase "
            "register is compared against, and the whole point of reading the declaration."
        ),
    ),
    # What the authority expected the declaration to bear, beside what the
    # border collected. The two together say which regime an import is under:
    # due and collected is paid at the border, due and not collected is
    # deferred to the return, and nothing due is neither.
    #
    # Only the words that say "expected". A bare "vat due" read a column headed
    # "Value" at 0.67 and "expected vat amount" read the collected VAT column,
    # "VAT Amount", at 0.88 - and a candidate the auditor then gives to another
    # field is a question left open on a layout they had settled.
    _f(
        "expected_vat",
        FieldType.MONEY,
        "expected vat",
        "vat expected",
        "الضريبة المتوقعة",
        expected=False,
        purpose=(
            "The VAT due on the declaration, whether or not it was collected at the border. "
            "Set beside the VAT paid it separates a deferred import from one that bore no tax, "
            "and where the extract states no value it is what the value is derived from."
        ),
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


#: Which of the purchase register's required columns a listing of purchases
#: carrying no tax on the invoice is not refused for omitting, and why each one.
#:
#: ``input_vat`` is required of a purchase register because it is the figure
#: every deduction test is about. These listings need not state one, so
#: demanding the column would refuse the document for being what it says it is.
#: ``gross_amount`` is required there because it closes the line's arithmetic -
#: net plus tax against what was paid - and with no tax on the line the net and
#: the gross are one figure, so a listing stating the amount once has stated
#: both.
#:
#: Relaxed and not dropped. Both stay expected columns, so an absent one is
#: reported as the gap it is and the checks it cost are named: a listing with no
#: tax column is how an auditor would see that input tax was claimed on an
#: exempt purchase, and saying nothing about the column would leave that check
#: declining with nothing on the screen to explain why. Where the column is
#: there it is bound and read, and a figure in it is the whole reason to look.
_UNTAXED_RELAXED: frozenset[str] = frozenset({"input_vat", "gross_amount"})

#: A listing of purchases the supplier charged no tax on. The purchase
#: register's vocabulary, for the reason the trade listings share theirs:
#: whatever header a purchase register learns, this learns, because it is the
#: same document restricted to one treatment.
#:
#: Two kinds share the tuple itself, because the property is one fact about
#: both. An exempt purchase has no tax to charge; a reverse-charged one has tax
#: the recipient accounts for, which never reaches the supplier's invoice line.
#: What the tax column *means* differs sharply - a figure in it is the finding
#: on one and the expected entry on the other - and that difference belongs to
#: the rules and the screen rather than to the schema. Should either kind ever
#: need a column the other does not, the tuple is split at that moment rather
#: than edited in place, or one kind changes silently with the other.
#: Fields such a listing has no use for. The supplier's registration supports
#: deducting the tax it charged, and nothing on the listing is deducted - on the
#: reverse-charge one the supplier is not registered here at all - so a listing
#: without the column is not missing anything, and reporting it as missing
#: would put a permanent entry on every listing's structure check.
_UNTAXED_UNEXPECTED: frozenset[str] = frozenset({"vendor_vatin"})

UNTAXED_PURCHASE_FIELDS: tuple[CanonicalField, ...] = tuple(
    replace(field, need=Need.OPTIONAL)
    if field.name in _UNTAXED_RELAXED
    else replace(field, expected=False)
    if field.name in _UNTAXED_UNEXPECTED
    else field
    for field in PURCHASE_FIELDS
)

EXEMPT_PURCHASE_FIELDS: tuple[CanonicalField, ...] = UNTAXED_PURCHASE_FIELDS
REVERSE_CHARGE_PURCHASE_FIELDS: tuple[CanonicalField, ...] = UNTAXED_PURCHASE_FIELDS


SCHEMAS: dict[DocumentKind, tuple[CanonicalField, ...]] = {
    DocumentKind.SALES_REGISTER: SALES_FIELDS,
    DocumentKind.PURCHASE_REGISTER: PURCHASE_FIELDS,
    DocumentKind.BANK_STATEMENT: BANK_FIELDS,
    DocumentKind.TRIAL_BALANCE: TRIAL_BALANCE_FIELDS,
    DocumentKind.CUSTOMS_IMPORT: IMPORT_FIELDS,
    DocumentKind.CUSTOMS_EXPORT: EXPORT_FIELDS,
    DocumentKind.TAXPAYER_IMPORTS: TAXPAYER_IMPORT_FIELDS,
    DocumentKind.TAXPAYER_EXPORTS: TAXPAYER_EXPORT_FIELDS,
    DocumentKind.EXEMPT_PURCHASES: EXEMPT_PURCHASE_FIELDS,
    DocumentKind.REVERSE_CHARGE_PURCHASES: REVERSE_CHARGE_PURCHASE_FIELDS,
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
    DocumentKind.EXEMPT_PURCHASES,
    DocumentKind.REVERSE_CHARGE_PURCHASES,
)


def schema_for(kind: DocumentKind) -> tuple[CanonicalField, ...]:
    """The canonical fields for a document type, or nothing if it has none."""
    return SCHEMAS.get(kind, ())


def field_for(kind: DocumentKind, name: str) -> CanonicalField | None:
    return next((f for f in schema_for(kind) if f.name == name), None)


def cells_by_column(kind: DocumentKind | None, raw: dict | None) -> dict[str, str]:
    """A line's cells as the file wrote them, keyed by the column each was read into.

    The reader keeps them keyed by the canonical field's name and a line keeps
    its values by the column they are stored in, which are not always the same
    word - a purchase's supplier is a field of its own, stored as the
    counterparty - so the schema says which is which. What the reader added
    about where the line came from is not a cell, and is left out.
    """
    if not raw:
        return {}
    columns = {f.name: f.column for f in schema_for(kind)} if kind is not None else {}
    return {
        columns.get(name, name): str(cell).strip()
        for name, cell in raw.items()
        if not str(name).startswith("_") and cell is not None and str(cell).strip()
    }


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
