"""The one exchange rate the engine can state without a source of rates.

The riyal is held at a fixed rate to the US dollar by the central bank, so for
the dollar there is one official rate and it does not move. Every other
currency's rate changes daily and needs a published series to be stated at all;
until one is connected, a check comparing a stated rate with an official one
declines for those currencies by name rather than assuming a figure.

Confirm against the central bank before production use, as with the rate history
in :mod:`app.domain.money`.
"""

from __future__ import annotations

from decimal import Decimal

#: Riyals to one unit of the currency, where the riyal is fixed to it.
PEGGED: dict[str, Decimal] = {"USD": Decimal("3.75")}

#: The reporting currency, which is converted from nothing.
LOCAL = "SAR"


def currency_code(stated: str | None) -> str | None:
    """A stated currency as a code, or None where the file did not state one."""
    if stated is None:
        return None
    code = str(stated).strip().upper()
    return code or None


def official_rate(currency: str | None) -> Decimal | None:
    """The official rate for a currency, where the engine holds one."""
    code = currency_code(currency)
    return PEGGED.get(code) if code else None
