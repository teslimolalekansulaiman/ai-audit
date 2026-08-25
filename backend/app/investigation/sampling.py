"""Targeted sampling.

A request for thousands of invoices is not an audit request. Where a population
is large, a sample is ranked by audit risk rather than drawn at random, and the
ranking is recorded with the recommendation so the same sample can be
reproduced and defended months later.
"""

from dataclasses import dataclass
from decimal import Decimal

from ..models import CaseDocument  # noqa: F401  - keeps import graph explicit
from .models import RuleException

#: Human wording for why a transaction was picked.
_REASONS: dict[str, str] = {
    "VAT_IMPACT": "highest VAT impact",
    "VALUE": "highest transaction value",
    "UNUSUAL_RATE": "VAT rate outside the expected band",
    "ZERO_VAT": "carries no VAT",
    "PERIOD_BOUNDARY": "dated outside the period",
    "NEGATIVE": "negative amount",
    "DUPLICATE_RISK": "duplicated reference",
    "UNUSUAL_COUNTERPARTY": "counterparty appears rarely",
    "TOP_DIFFERENCE_CONTRIBUTOR": "largest contributor to the difference",
}


@dataclass(slots=True)
class SampledItem:
    exception: RuleException
    reason: str
    rank: int


def _criterion_score(exception: RuleException, criterion: str) -> Decimal:
    computed = exception.computed or {}
    if criterion == "VAT_IMPACT":
        return abs(exception.vat_impact or Decimal(0))
    if criterion in ("VALUE", "TOP_DIFFERENCE_CONTRIBUTOR"):
        return abs(exception.amount or Decimal(0))
    if criterion == "UNUSUAL_RATE":
        return Decimal(1) if "implied_rate" in computed else Decimal(0)
    if criterion == "ZERO_VAT":
        return Decimal(1) if computed.get("treatment") else Decimal(0)
    if criterion == "PERIOD_BOUNDARY":
        return Decimal(1) if "period_from" in computed else Decimal(0)
    if criterion == "NEGATIVE":
        amount = exception.amount or Decimal(0)
        return Decimal(1) if amount < 0 else Decimal(0)
    if criterion == "DUPLICATE_RISK":
        return Decimal(1) if computed.get("occurrences") else Decimal(0)
    return Decimal(0)


def select_sample(
    exceptions: list[RuleException], criteria: tuple[str, ...], limit: int
) -> list[SampledItem]:
    """Ranks by the given criteria and takes the top ``limit``.

    A population at or below the limit is requested in full - sampling a set the
    taxpayer could simply hand over adds risk for no benefit.
    """
    if not exceptions:
        return []
    if len(exceptions) <= limit:
        return [
            SampledItem(item, "full population requested", rank + 1)
            for rank, item in enumerate(_ordered(exceptions, criteria))
        ]

    scored: list[tuple[Decimal, str, RuleException]] = []
    for exception in exceptions:
        best_criterion, best_score = "VALUE", Decimal(0)
        composite = Decimal(0)
        for criterion in criteria:
            score = _criterion_score(exception, criterion)
            composite += score
            # Monetary criteria dominate; flag-style criteria break ties.
            if score > best_score:
                best_criterion, best_score = criterion, score
        scored.append((composite, best_criterion, exception))

    scored.sort(key=lambda item: item[0], reverse=True)
    return [
        SampledItem(exception, _REASONS.get(criterion, criterion.lower().replace("_", " ")), rank)
        for rank, (_, criterion, exception) in enumerate(scored[:limit], start=1)
    ]


def _ordered(exceptions: list[RuleException], criteria: tuple[str, ...]) -> list[RuleException]:
    return sorted(
        exceptions,
        key=lambda e: sum(_criterion_score(e, c) for c in criteria),
        reverse=True,
    )
