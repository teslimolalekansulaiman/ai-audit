"""Whether what a taxpayer bought from each supplier is goods from abroad, read by a model.

Customs declarations are looked for among the purchases that should stand
behind them, and which purchases those are is a question of meaning: a supplier
abroad may sell services, which cross no border a declaration records, and a
supplier in the Kingdom may invoice in dollars and charge the Kingdom's VAT on
every line. Where the supplier is, the currency, the VAT charged and what the
lines describe are each evidence and none of them is an answer, so the model
reads them together - supplier by supplier, because that is how the evidence
comes - and an auditor agrees or corrects what it proposes.

Everything that comes back is checked before any of it is stored:

    the supplier must be one we sent   an answer for a tag nobody sent is
                                       dropped and counted
    the answer must be one of three    a label outside them is not an answer;
                                       the supplier stays unread, and is asked
                                       about again rather than stored as read
    no number comes back               a label and a reason, never a confidence
    a reason cites what it was given   a sentence carrying any other figure is
                                       taken out, and the taking out is said

Nothing here decides anything. A declaration is looked for only among the
lines of suppliers an auditor agreed.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from ..domain.documents import DOCUMENT_KIND_LABELS
from ..investigation.enums import DatasetKind
from ..rules.suppliers import Supplier
from .account_roles import given_figures, only_given_figures
from .agents import ImportSupplierAgent
from .criteria import Label
from .parsing import parse_object

#: How many suppliers go in one request. A register of six hundred suppliers
#: is six hundred answers, and one reply carrying all of them is the overrun
#: that lost thirty of sixty-seven descriptions on the line classifier.
BATCH = 30

#: The three answers, as the prompt names them, and what each is stored as.
LABELS: dict[str, Label] = {
    "IMPORTED_GOODS": Label.ENGAGES,
    "NOT_IMPORTED_GOODS": Label.NOT_ENGAGED,
    "UNCLEAR": Label.UNCLEAR,
}


@dataclass(frozen=True, slots=True)
class SupplierVerdict:
    """What one supplier's purchases were read as, and why."""

    key: str
    label: Label
    reason: str


@dataclass(frozen=True, slots=True)
class SupplierReading:
    """What the suppliers were read as, and whether they were read at all."""

    read: bool
    verdicts: tuple[SupplierVerdict, ...] = ()
    #: Why nothing was read. Empty when something was.
    reason: str = ""
    #: Answers for a supplier nobody sent.
    unknown: int = 0
    #: Answers carrying a label outside the three, which leave the supplier unread.
    invented: int = 0
    #: Suppliers sent and never answered.
    unanswered: int = 0
    #: Reasons from which a sentence citing a figure the reading was not given
    #: was taken out.
    unsourced: int = 0

    @staticmethod
    def unread(reason: str) -> SupplierReading:
        return SupplierReading(read=False, reason=reason)


def _document(kind: DatasetKind) -> str:
    return DOCUMENT_KIND_LABELS.get(kind, kind.value.replace("_", " ").lower()).lower()


def _counts(pairs: Sequence[tuple[str, int]], unstated: int, of: int) -> str:
    said = "; ".join(f"{value} on {count}" for value, count in pairs)
    if not said:
        return f"not stated on any of its {of} line(s)"
    return f"{said}" + (f"; not stated on {unstated}" if unstated else "")


def _dated(first: date | None, last: date | None) -> str:
    if first is None:
        return "no line is dated"
    if first == last:
        return f"dated {first.isoformat()}"
    return f"dated {first.isoformat()} to {last.isoformat() if last else ''}"


def supplier_as_text(ref: str, supplier: Supplier) -> str:
    """One supplier as the prompt states it: its tag and name, then what its lines say.

    Verbatim where the file wrote it. The name and the descriptions are not
    translated or tidied on the way in: what they say, in the language they say
    it, is part of what is being read.
    """
    lines = [f"{ref} | {supplier.name}"]
    lines.append(
        "    on: " + "; ".join(f"{_document(kind)}, {count} line(s)" for kind, count in supplier.documents)
    )
    if supplier.tax_numbers:
        lines.append(f"    tax number: {', '.join(supplier.tax_numbers)}")
    of = supplier.lines
    lines.append(f"    country stated: {_counts(supplier.countries, supplier.country_unstated, of)}")
    lines.append(f"    currency: {_counts(supplier.currencies, supplier.currency_unstated, of)}")
    charged = f"charged on {supplier.charging} of {supplier.lines} line(s)"
    if supplier.rates:
        rates = "; ".join(f"{rate} of the net on {count}" for rate, count in supplier.rates)
        charged += f", coming to {rates}"
    if supplier.not_charging:
        charged += f"; nil on {supplier.not_charging}"
    if supplier.vat_unstated:
        charged += f"; not stated on {supplier.vat_unstated}"
    lines.append(f"    VAT: {charged}")
    if supplier.descriptions:
        described = "; ".join(f'"{text}" ({count})' for text, count in supplier.descriptions)
        more = supplier.more_descriptions
        more = f"; and {more} other description(s)" if more else ""
        lines.append(f"    described as: {described}{more}")
    else:
        lines.append("    described as: no line carries a description")
    lines.append(
        f"    {_dated(supplier.first, supplier.last)}; net {supplier.net:,.2f}, VAT {supplier.vat:,.2f}"
    )
    return "\n".join(lines)


async def read_import_suppliers(
    agent: ImportSupplierAgent,
    *,
    case_id: str,
    suppliers: Sequence[Supplier],
    activities: Sequence[str] = (),
) -> SupplierReading:
    """The suppliers read in batches, with everything unusable stripped out.

    A batch that fails or comes back unreadable leaves its suppliers unread
    rather than taking the others with it. Where nothing at all was read, that
    is what comes back, with the reason.
    """
    if not suppliers:
        return SupplierReading.unread("The purchase records name no supplier to read.")

    trades = ", ".join(activities) if activities else "not recorded on this case"
    verdicts: list[SupplierVerdict] = []
    unknown = invented = unanswered = unsourced = 0
    failures: list[str] = []
    answered_any = False

    for start in range(0, len(suppliers), BATCH):
        batch = suppliers[start : start + BATCH]
        tagged = {f"S{start + index + 1}": supplier for index, supplier in enumerate(batch)}
        stated = "\n".join(supplier_as_text(ref, supplier) for ref, supplier in tagged.items())
        try:
            raw = await agent.run(case_id=case_id, activities=trades, suppliers=stated)
        except Exception as error:  # noqa: BLE001 - a model being unavailable is not a crash
            failures.append(f"The reading could not be run: {type(error).__name__}.")
            unanswered += len(batch)
            continue
        payload = parse_object(raw)
        if payload is None or not isinstance(payload.get("suppliers"), list):
            failures.append("The reading did not come back in a form that could be read.")
            unanswered += len(batch)
            continue
        answered_any = True
        given = given_figures(stated)
        seen: set[str] = set()
        refused: set[str] = set()
        for entry in payload["suppliers"]:
            if not isinstance(entry, dict):
                continue
            ref = str(entry.get("ref") or "").strip()
            supplier = tagged.get(ref)
            if supplier is None:
                unknown += 1
                continue
            if ref in seen:
                continue
            label = LABELS.get(str(entry.get("label") or "").strip().upper())
            if label is None:
                invented += 1
                refused.add(ref)
                continue
            seen.add(ref)
            reason, removed = only_given_figures(str(entry.get("reason") or "").strip(), given)
            unsourced += bool(removed)
            verdicts.append(SupplierVerdict(key=supplier.key, label=label, reason=reason[:600]))
        unanswered += sum(1 for ref in tagged if ref not in seen and ref not in refused)

    if not answered_any:
        return SupplierReading.unread(failures[0] if failures else "Nothing came back.")
    return SupplierReading(
        read=True,
        verdicts=tuple(verdicts),
        unknown=unknown,
        invented=invented,
        unanswered=unanswered,
        unsourced=unsourced,
    )


__all__ = [
    "BATCH",
    "LABELS",
    "SupplierReading",
    "SupplierVerdict",
    "read_import_suppliers",
    "supplier_as_text",
]
