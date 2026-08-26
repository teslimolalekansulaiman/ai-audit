"""The VAT business-rule catalogue.

Importing this package registers every rule. Rules are declarative specs plus
pure functions - none of this logic lives in the UI, where it could not be
tested or cited in an audit file.
"""

from . import analytical, evidence, patterns, reconciliation, registers, vat_return  # noqa: F401
from .registry import (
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
