"""Generates a realistic initial investigation pack for the demo.

Deterministic: the same seed always produces the same workbooks, so a demo can
be re-run and a screenshot still matches. The anomalies are planted on purpose
and are listed in :data:`PLANTED` so the expected flags can be asserted in tests
rather than eyeballed.

The registers are deliberately messy in the ways real ones are - a title above
the header, a trailing subtotal row, blank customer tax IDs on retail sales -
so the parser is exercised against something like reality.
"""

import math
import random
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from io import BytesIO

from openpyxl import Workbook

from ..domain.money import money, quantise, total

SEED = 20260125
PERIOD_FROM = date(2025, 1, 1)
PERIOD_TO = date(2025, 3, 31)
STANDARD_RATE = Decimal("0.15")


def natural_amount(rng: random.Random, low: int, high: int) -> Decimal:
    """An invoice value drawn the way real trading values fall.

    Log-uniform across whole decades, so the leading digits follow Benford's law
    exactly rather than approximately - a truncated range leaves the digits at
    the boundaries over- and under-represented.
    A uniform draw would make every register in the demo fail the first-digit
    test for a reason that has nothing to do with the taxpayer - the loudest
    signal in the tool would be an artifact of this function.

    Floating point is fine here and only here: this is a fixture generator, and
    the value becomes an exact Decimal before anything measures it.
    """
    span = math.log10(high) - math.log10(low)
    return money(Decimal(f"{10 ** (math.log10(low) + rng.random() * span):.2f}"))


@dataclass(frozen=True, slots=True)
class PackSpec:
    """Whose data this is and for what period.

    Defaults reproduce the original pack exactly, so a case seeded before this
    existed still gets byte-for-byte the same figures. Give it a different
    taxpayer, period or seed and it produces a coherent pack for that case
    instead - the planted defects are planted relative to the period, so the
    same fourteen appear whichever case the data belongs to.
    """

    taxpayer: str = "Al Faisaliah Retail Group"
    period_from: date = PERIOD_FROM
    period_to: date = PERIOD_TO
    seed: int = SEED

    @property
    def period_label(self) -> str:
        return f"{self.period_from.isoformat()} to {self.period_to.isoformat()}"

    @property
    def prefix_year(self) -> int:
        """Invoice numbers carry the year the period falls in."""
        return self.period_from.year


#: The customer most of the zero-rated value goes to. Zero-rating is established
#: per supply but mis-applied per relationship, so this is the shape a wrong
#: treatment takes - and what the zero-rated concentration probe is looking for.
DOMINANT_ZERO_RATED_CUSTOMER: tuple[str, str] = ("399100200300103", "Gulf Export Partners FZE")
ZERO_RATED_TO_ONE_CUSTOMER = 11

#: Sales invoice numbers left out of the register, in two runs so the gaps read
#: as a batch rather than as scattered cancellations.
SEQUENCE_GAP: frozenset[int] = frozenset({412, 413, 414, 415, 1180, 1181, 1182})

PLANTED: dict[str, str] = {
    "sales_arithmetic": "13 sales invoices where base + VAT does not equal the total",
    "sales_rate": "6 sales invoices carrying roughly 5% VAT instead of 15%",
    "sales_zero_vat": "32 sales invoices with zero VAT and no treatment field",
    "sales_duplicates": "4 duplicated sales invoices",
    "sales_missing_tax_id": "9 retail sales with no customer tax ID",
    "sales_credit_notes": "3 negative sales lines that are probably credit notes",
    "sales_period": "5 sales invoices dated after the period end",
    "sales_sequence_gap": "7 sales invoice numbers absent from an otherwise unbroken series",
    "sales_zero_vat_concentration": "over half the zero-rated value invoiced to one customer",
    "purchase_duplicates": "7 duplicated purchase invoices",
    "purchase_arithmetic": "5 purchase invoices with an arithmetic error",
    "purchase_blocked": "11 purchases described as entertainment or catering",
    "purchase_imports": "38 imports carrying no VAT on the line",
    "return_sales_variance": "VAT return declares more standard-rated sales than the register supports",
    "return_correction": "A previous-period correction above the SAR 5,000 limit",
    "return_cross_box": "Total sales does not equal the sum of its components",
}

CUSTOMERS = [
    ("310147258900103", "Najd Construction Co."),
    ("300298471600103", "Riyadh Retail Group"),
    ("311047382900103", "Gulf Trading Est."),
    ("302847163900103", "Eastern Logistics Ltd."),
    ("309183746500103", "Al Waha Hospitality"),
    ("304827361900103", "Tabuk Agri Supplies"),
    ("307362819400103", "Madinah Foods Co."),
    ("312938471600103", "Jeddah Marine Services"),
]
SUPPLIERS = [
    ("305817263900103", "Sabic Distribution"),
    ("308172635400103", "Yanbu Industrial Supply"),
    ("301726354800103", "Al Rajhi Equipment"),
    ("310928374600103", "Dammam Freight Co."),
    ("306172839400103", "Riyadh Office Supplies"),
    ("303817264500103", "Gulf Fuel Services"),
]
SALES_ITEMS = [
    "Construction materials",
    "Retail goods",
    "Consulting services",
    "Equipment hire",
    "Maintenance contract",
    "Software licence",
    "Transport services",
    "Catering services",
]
PURCHASE_ITEMS = [
    "Raw materials",
    "Office supplies",
    "Fuel",
    "Subcontractor services",
    "IT equipment",
    "Professional fees",
    "Vehicle lease",
    "Utilities",
]
BLOCKED_ITEMS = [
    "Staff entertainment",
    "Client entertainment dinner",
    "Restaurant catering",
    "Employee event catering",
]


def _sheet(workbook: Workbook, title: str, headers: list[str], preamble: list[list[object]]) -> None:
    sheet = workbook.create_sheet(title)
    for row in preamble:
        sheet.append(row)
    sheet.append(headers)


def _save(workbook: Workbook) -> bytes:
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


@dataclass(slots=True)
class GeneratedPack:
    vat_return: bytes
    sales_register: bytes
    purchase_register: bytes
    sales_totals: dict[str, Decimal]
    purchase_totals: dict[str, Decimal]


def _build_sales(
    rng: random.Random, spec: PackSpec | None = None
) -> tuple[bytes, list[tuple], dict[str, Decimal]]:
    spec = spec or PackSpec()
    rows: list[tuple] = []
    day_span = (spec.period_to - spec.period_from).days

    for index in range(1, 1806):
        # Numbers issued but never recorded: the classic shape of an unreported
        # supply, and the one thing on this register a sequence test can find.
        if index in SEQUENCE_GAP:
            continue
        tax_id, name = rng.choice(CUSTOMERS)
        invoice_date = spec.period_from + timedelta(days=rng.randint(0, day_span))
        base = natural_amount(rng, 1_000, 100_000)
        vat = quantise(base * STANDARD_RATE)
        rows.append(
            (
                f"SI-{spec.prefix_year}-{index:05d}",
                invoice_date,
                tax_id,
                name,
                rng.choice(SALES_ITEMS),
                base,
                vat,
                quantise(base + vat),
            )
        )

    def add(prefix: str, count: int, mutate) -> None:
        for offset in range(count):
            tax_id, name = rng.choice(CUSTOMERS)
            invoice_date = spec.period_from + timedelta(days=rng.randint(0, day_span))
            base = natural_amount(rng, 1_000, 100_000)
            vat = quantise(base * STANDARD_RATE)
            row = [
                f"{prefix}-{offset + 1:04d}",
                invoice_date,
                tax_id,
                name,
                rng.choice(SALES_ITEMS),
                base,
                vat,
                quantise(base + vat),
            ]
            mutate(row, rng)
            rows.append(tuple(row))

    # base + VAT does not equal the stated total
    add("SI-ARI", 13, lambda r, g: r.__setitem__(7, quantise(r[7] + Decimal(g.randint(50, 12000)) / 100)))

    # roughly 5% VAT where 15% is expected
    def wrong_rate(r, g):
        r[6] = quantise(r[5] * Decimal("0.05"))
        r[7] = quantise(r[5] + r[6])

    add("SI-RAT", 6, wrong_rate)

    # zero VAT, with no field to say why - and a third of it going to one
    # customer, which is what a mis-applied treatment actually looks like.
    zero_rated_seen = [0]

    def zero_vat(r, g):
        r[5] = money(Decimal(g.randint(40_000, 95_000)))
        r[6] = Decimal("0.00")
        r[7] = r[5]
        r[4] = g.choice(["Export sale", "Supply to non-resident", "Zero rated supply"])
        zero_rated_seen[0] += 1
        if zero_rated_seen[0] <= ZERO_RATED_TO_ONE_CUSTOMER:
            r[2], r[3] = DOMINANT_ZERO_RATED_CUSTOMER
            r[5] = money(r[5] * Decimal("2"))
            r[7] = r[5]

    add("SI-ZRO", 32, zero_vat)
    # retail sales with no customer tax ID
    add("SI-B2C", 9, lambda r, g: (r.__setitem__(2, None), r.__setitem__(3, "Cash customer")))

    # negative lines, most likely credit notes
    def credit(r, g):
        r[5] = -r[5]
        r[6] = -r[6]
        r[7] = -r[7]
        r[4] = "Return of goods"

    add("SI-CRN", 3, credit)
    # dated after the period end
    add("SI-PER", 5, lambda r, g: r.__setitem__(1, spec.period_to + timedelta(days=g.randint(1, 9))))

    # exact duplicates of existing invoices
    for source in rng.sample(rows[:1800], 4):
        rows.append(source)

    rng.shuffle(rows)

    workbook = Workbook()
    workbook.remove(workbook.active)
    _sheet(
        workbook,
        "Sales Register",
        [
            "Invoice No.",
            "Invoice Date",
            "Customer Tax ID",
            "Customer Name",
            "Description",
            "Amount Excl. VAT",
            "VAT Amount",
            "Total Incl. VAT",
        ],
        [[spec.taxpayer], [f"Sales register - period {spec.period_label}"], []],
    )
    sheet = workbook["Sales Register"]
    for row in rows:
        sheet.append(
            [
                row[0],
                row[1],
                row[2],
                row[3],
                row[4],
                float(row[5]) if row[5] is not None else None,
                float(row[6]) if row[6] is not None else None,
                float(row[7]) if row[7] is not None else None,
            ]
        )
    # a trailing summary line the parser must not read as an invoice
    sheet.append(
        [
            "Total",
            None,
            None,
            None,
            None,
            float(total(r[5] for r in rows)),
            float(total(r[6] for r in rows)),
            float(total(r[7] for r in rows)),
        ]
    )

    totals = {
        "count": Decimal(len(rows)),
        "amount": total(r[5] for r in rows),
        "vat": total(r[6] for r in rows),
        "gross": total(r[7] for r in rows),
    }
    return _save(workbook), rows, totals


def _build_purchases(
    rng: random.Random, spec: PackSpec | None = None
) -> tuple[bytes, list[tuple], dict[str, Decimal]]:
    spec = spec or PackSpec()
    rows: list[tuple] = []
    day_span = (spec.period_to - spec.period_from).days

    for index in range(1, 858):
        tax_id, name = rng.choice(SUPPLIERS)
        invoice_date = spec.period_from + timedelta(days=rng.randint(0, day_span))
        base = natural_amount(rng, 1_000, 100_000)
        vat = quantise(base * STANDARD_RATE)
        rows.append(
            (
                f"PI-{spec.prefix_year}-{index:05d}",
                invoice_date,
                tax_id,
                name,
                rng.choice(PURCHASE_ITEMS),
                base,
                vat,
                quantise(base + vat),
            )
        )

    def add(prefix: str, count: int, mutate) -> None:
        for offset in range(count):
            tax_id, name = rng.choice(SUPPLIERS)
            invoice_date = spec.period_from + timedelta(days=rng.randint(0, day_span))
            base = natural_amount(rng, 1_000, 100_000)
            vat = quantise(base * STANDARD_RATE)
            row = [
                f"{prefix}-{offset + 1:04d}",
                invoice_date,
                tax_id,
                name,
                rng.choice(PURCHASE_ITEMS),
                base,
                vat,
                quantise(base + vat),
            ]
            mutate(row, rng)
            rows.append(tuple(row))

    add("PI-ARI", 5, lambda r, g: r.__setitem__(7, quantise(r[7] - Decimal(g.randint(100, 9000)) / 100)))
    add("PI-ENT", 11, lambda r, g: r.__setitem__(4, g.choice(BLOCKED_ITEMS)))

    # imports: VAT is accounted for under reverse charge, so the line carries none
    def imported(r, g):
        r[6] = Decimal("0.00")
        r[7] = r[5]
        r[4] = "Imported goods - customs cleared"

    add("PI-IMP", 38, imported)

    for source in rng.sample(rows[:850], 7):
        rows.append(source)

    rng.shuffle(rows)

    workbook = Workbook()
    workbook.remove(workbook.active)
    _sheet(
        workbook,
        "Purchase Register",
        [
            "Invoice No.",
            "Invoice Date",
            "Supplier Tax ID",
            "Supplier Name",
            "Description",
            "Amount Excl. VAT",
            "VAT Amount",
            "Total Incl. VAT",
        ],
        [[spec.taxpayer], [f"Purchase register - period {spec.period_label}"], []],
    )
    sheet = workbook["Purchase Register"]
    for row in rows:
        sheet.append([row[0], row[1], row[2], row[3], row[4], float(row[5]), float(row[6]), float(row[7])])
    sheet.append(
        [
            "Subtotal",
            None,
            None,
            None,
            None,
            float(total(r[5] for r in rows)),
            float(total(r[6] for r in rows)),
            float(total(r[7] for r in rows)),
        ]
    )

    totals = {
        "count": Decimal(len(rows)),
        "amount": total(r[5] for r in rows),
        "vat": total(r[6] for r in rows),
        "gross": total(r[7] for r in rows),
    }
    return _save(workbook), rows, totals


def _build_return(
    sales: dict[str, Decimal],
    purchases: dict[str, Decimal],
    sales_rows: list[tuple],
    purchase_rows: list[tuple],
    spec: PackSpec | None = None,
) -> bytes:
    """Builds a return that deliberately does not reconcile to the registers."""
    spec = spec or PackSpec()
    zero_rated = total(r[5] for r in sales_rows if r[6] == 0)
    standard_sales_actual = quantise(sales["amount"] - zero_rated)
    output_vat_actual = sales["vat"]

    # The taxpayer declares more standard-rated sales than the register supports.
    declared_standard_sales = quantise(standard_sales_actual + Decimal("293670.00"))
    declared_output_vat = quantise(output_vat_actual + Decimal("44050.50"))

    imports = total(r[5] for r in purchase_rows if r[6] == 0)
    standard_purchases = quantise(purchases["amount"] - imports)
    input_vat_standard = purchases["vat"]
    import_vat = quantise(imports * STANDARD_RATE)

    exempt_sales = Decimal("0.00")
    # Cross-box error: the declared total is 1,500 below the sum of components.
    total_sales_declared = quantise(declared_standard_sales + zero_rated + exempt_sales - Decimal("1500.00"))
    total_purchases_declared = quantise(standard_purchases + imports)

    total_vat_due = quantise(declared_output_vat - (input_vat_standard + import_vat - import_vat))
    correction = Decimal("12500.00")  # above the SAR 5,000 limit
    net_vat = quantise(total_vat_due + correction)

    workbook = Workbook()
    workbook.remove(workbook.active)
    sheet = workbook.create_sheet("VAT Return")
    sheet.append([spec.taxpayer])
    sheet.append(["VAT Return", "Period from", spec.period_from, "to", spec.period_to])
    sheet.append([])
    sheet.append(["Box", "Amount (SAR)", "VAT (SAR)"])
    rows = [
        ("Standard rated sales", declared_standard_sales, declared_output_vat),
        ("Private healthcare / education to citizens", Decimal("0.00"), Decimal("0.00")),
        ("Zero rated domestic sales", zero_rated, None),
        ("Exports", Decimal("0.00"), None),
        ("Exempt sales", exempt_sales, None),
        ("Total sales", total_sales_declared, declared_output_vat),
        ("Standard rated domestic purchases", standard_purchases, input_vat_standard),
        ("Imports subject to VAT paid at customs", Decimal("0.00"), Decimal("0.00")),
        ("Imports subject to VAT accounted for through reverse charge", imports, import_vat),
        ("Zero rated purchases", Decimal("0.00"), None),
        ("Exempt purchases", Decimal("0.00"), None),
        ("Total purchases", total_purchases_declared, quantise(input_vat_standard + import_vat)),
        ("Total VAT due for current period", total_vat_due, None),
        ("Corrections from previous period", correction, None),
        ("VAT credit carried forward", Decimal("0.00"), None),
        ("Net VAT due (or reclaimed)", net_vat, None),
    ]
    for label, amount, vat in rows:
        sheet.append(
            [label, float(amount) if amount is not None else None, float(vat) if vat is not None else None]
        )
    return _save(workbook)


def generate_pack(spec: PackSpec | None = None) -> GeneratedPack:
    """The three initial-pack workbooks, deterministically."""
    spec = spec or PackSpec()
    rng = random.Random(spec.seed)
    sales_bytes, sales_rows, sales_totals = _build_sales(rng, spec)
    purchase_bytes, purchase_rows, purchase_totals = _build_purchases(rng, spec)
    return_bytes = _build_return(sales_totals, purchase_totals, sales_rows, purchase_rows, spec)
    return GeneratedPack(
        vat_return=return_bytes,
        sales_register=sales_bytes,
        purchase_register=purchase_bytes,
        sales_totals=sales_totals,
        purchase_totals=purchase_totals,
    )


def generate_evidence(sales_rows: list[tuple], sample_size: int = 12) -> dict[str, bytes]:
    """Additional evidence the taxpayer supplies in response to a request.

    Deliberately partial: it evidences some of the zero-VAT sales and explains
    part of the sales difference, so round 2 produces a *partial* resolution
    rather than a tidy one. A demo where every flag closes cleanly would not
    show the workflow that matters.
    """
    zero_rated = [r for r in sales_rows if r[6] == 0][:sample_size]

    invoices = Workbook()
    invoices.remove(invoices.active)
    sheet = invoices.create_sheet("Sales Invoices")
    sheet.append(["Invoice Number", "Amount Excl. VAT", "Tax Treatment", "Evidence Reference"])
    for row in zero_rated:
        sheet.append([row[0], float(row[5]), "EXPORT", f"CUSTOMS-{row[0][-4:]}"])

    trial = Workbook()
    trial.remove(trial.active)
    sheet = trial.create_sheet("Trial Balance")
    sheet.append(["Account Code", "Account Name", "Category", "Debit", "Credit"])
    sheet.append(["4000", "Revenue - goods", "REVENUE", 0, 61_000_000.00])
    sheet.append(["4010", "Revenue - services", "REVENUE", 0, 4_100_000.00])
    sheet.append(["2100", "Output VAT control", "OUTPUT_VAT", 0, 9_400_000.00])
    sheet.append(["1300", "Input VAT control", "INPUT_VAT", 2_864_846.76, 0])
    sheet.append(["5000", "Cost of sales", "EXPENSE", 19_098_975.99, 0])

    return {"sales_invoices": _save(invoices), "trial_balance": _save(trial)}
