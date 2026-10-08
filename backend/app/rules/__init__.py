"""The VAT business-rule catalogue.

Importing this package registers every rule. Rules are declarative specs plus
pure functions - none of this logic lives in the UI, where it could not be
tested or cited in an audit file.
"""

from . import (  # noqa: F401
    analytical,
    bank,
    currency,
    customs,
    descriptions,
    evidence,
    patterns,
    reconciliation,
    registers,
    trial_balance,
    two_suppliers,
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

# Registered here rather than at import of the module, because it installs the
# same check against several documents and the loop reads better than three
# decorated stubs that differ only in their spec.
descriptions.install()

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
