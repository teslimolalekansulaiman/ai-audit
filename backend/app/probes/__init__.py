"""Probes: a question asked of one case's data, as a spec the engine executes.

The split this package exists for is the same one the platform rests on
everywhere else. A probe says *what to look at*; the engine says *what the
answer is*. That is what will let a model widen the audit's coverage later
without ever asserting a figure - and what keeps every number reproducible in
the meantime, because the spec is persisted and re-executed rather than
regenerated.
"""

from .catalogue import CATALOGUE, catalogue
from .engine import DETAIL_LIMIT, ProbeResult, ProbeRow, execute
from .spec import (
    CompareOp,
    Condition,
    Probe,
    ProbeField,
    ProbeOrigin,
    ProbeShape,
    ProbeStatus,
    SpecError,
    Threshold,
    ThresholdOp,
)

__all__ = [
    "CATALOGUE",
    "DETAIL_LIMIT",
    "CompareOp",
    "Condition",
    "Probe",
    "ProbeField",
    "ProbeOrigin",
    "ProbeResult",
    "ProbeRow",
    "ProbeShape",
    "ProbeStatus",
    "SpecError",
    "Threshold",
    "ThresholdOp",
    "catalogue",
    "execute",
]
