"""Which file each finding is about, so one fault is one signal per document.

A finding recorded the rule, the row's reference and the sentence, and not the
document the row came from. The rule's own document list was all there was, and
it is the same on every finding the rule raises - so the same fault found on
the sales register and on the purchase register consolidated into a single
issue spanning both files. One row on the screen, two populations under it, and
a request to the taxpayer naming rows from two documents at once.

Empty where a comparison raised it, and that is an answer rather than a gap: a
reconciliation between the return and a register is about neither of them on
its own, and filing it under one would be filing it under a document it half
concerns. Those group together on the screen under their own heading.

Backfilled for findings already stored, rather than left for a re-run. Where
the rule reads exactly one document, every finding it raised is about that one
and the rule says which - no row needs looking at. Findings from rules that
read several keep an empty document until the case is next run, which is the
same answer they get now; nothing is guessed from a rule that read two files.

Revision ID: d4b19e7c6a23
Revises: b2e6c4f08d71
"""

import json
from pathlib import Path

import sqlalchemy as sa
from alembic import op

revision = "d4b19e7c6a23"
down_revision = "b2e6c4f08d71"
branch_labels = None
depends_on = None

#: The spec's document names are not the enum's. One mapping, read from the
#: spec itself so it cannot drift from the rules it is about.
_DOCUMENTS = {
    "VAT_RETURN": "VAT_RETURN",
    "SALES_REG": "SALES_REGISTER",
    "PURCHASE_REG": "PURCHASE_REGISTER",
    "BANK_STMT": "BANK_STATEMENT",
    "TRIAL_BAL": "TRIAL_BALANCE",
    "CUSTOMS_IMPORT": "CUSTOMS_IMPORT",
    "CUSTOMS_EXPORT": "CUSTOMS_EXPORT",
}


def _single_document_rules() -> dict[str, str]:
    """Rules reading exactly one document, and which one. From the spec."""
    spec = Path(__file__).resolve().parents[2] / "app" / "spec" / "audit_rules_spec.json"
    rules = json.loads(spec.read_text(encoding="utf-8"))["rules"]
    found = {}
    for rule in rules:
        documents = rule.get("required_documents") or []
        if len(documents) != 1:
            continue
        mapped = _DOCUMENTS.get(documents[0])
        if mapped:
            found[rule["id"]] = mapped
    return found


def upgrade() -> None:
    op.add_column(
        "spec_exceptions",
        sa.Column("document_kind", sa.String(length=40), nullable=False, server_default=""),
    )
    connection = op.get_bind()
    for rule_id, document in _single_document_rules().items():
        connection.execute(
            sa.text(
                "UPDATE spec_exceptions SET document_kind = :document "
                "WHERE rule_id = :rule_id AND document_kind = ''"
            ),
            {"document": document, "rule_id": rule_id},
        )


def downgrade() -> None:
    op.drop_column("spec_exceptions", "document_kind")
