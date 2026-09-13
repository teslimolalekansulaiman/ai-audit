"""The VAT business-rule catalogue.

Importing this package registers every rule. Rules are declarative specs plus
pure functions - none of this logic lives in the UI, where it could not be
tested or cited in an audit file.
"""

from . import (  # noqa: F401
    analytical,
    bank,
    customs,
    evidence,
    patterns,
    reconciliation,
    registers,
    trial_balance,
    vat_return,
)
from .registry import (
    CustomsView,
    ExceptionRecord,
    ExecutedRule,
    RegisterView,
    ReturnView,
    RowView,
    Rule,
    RuleContext,
    RuleOutcome,
    RuleSpec,
    all_rules,
    execute,
    get_rule,
)

__all__ = [
    "CustomsView",
    "ExceptionRecord",
    "ExecutedRule",
    "RegisterView",
    "ReturnView",
    "RowView",
    "Rule",
    "RuleContext",
    "RuleOutcome",
    "RuleSpec",
    "all_rules",
    "execute",
    "get_rule",
]
