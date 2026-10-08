"""A cell is as long as the file wrote it.

The first reverse-charge listing to reach the platform carried its treatment as
"Imports subject to VAT accounted for through reverse charge mechanism (15%)" -
seventy-seven characters, into a column that held sixty-four. The insert
failed, the transaction rolled back, and the auditor confirming the workbook's
sheets got an error in place of every sheet on it.

The column was not the only one. Every column a parsed file writes into had a
length chosen for the values somebody imagined: an invoice number of 120, a tax
number of 32, a header of 255, a description fingerprint of 512 - and the names
of every sheet a population was read from, joined, into 255, which twelve
monthly tabs exceed. Each was the same crash waiting for the file that ran past
it, and cutting a cell to fit would store a value the taxpayer never wrote. So
none of them has a length now.

Five indexes go with them. Nothing queries them, and a btree index refuses an
entry past roughly 2.7 kilobytes on its own account, so they were the one place
a long cell could still be refused once the columns were wide. The unique keys
that include a description fingerprint stay: they are what keeps one reading
per wording, and only a description of several thousand characters reaches
their limit.

Revision ID: 9b8d46db9496
Revises: b6c13f9a4e82
"""

import sqlalchemy as sa

from alembic import op

revision = "9b8d46db9496"
down_revision = "b6c13f9a4e82"
branch_labels = None
depends_on = None

#: Every column a parsed file writes text into, with the length it used to have.
_WIDENED: tuple[tuple[str, str, int], ...] = (
    ("register_rows", "invoice_number", 120),
    ("register_rows", "original_invoice_number", 120),
    ("register_rows", "counterparty_tax_id", 32),
    ("register_rows", "counterparty_name", 255),
    ("register_rows", "supply_category", 64),
    ("register_rows", "payment_status", 64),
    ("register_rows", "gl_account", 64),
    ("register_rows", "unit_of_measure", 32),
    ("register_rows", "line_type", 64),
    ("datasets", "sheet_name", 255),
    ("column_mappings", "source_header", 255),
    ("vat_return_boxes", "raw_label", 255),
    ("mapping_profiles", "label", 200),
    ("case_account_roles", "account_code", 64),
    ("case_account_roles", "account_name", 255),
    ("taxpayer_account_roles", "account_code", 64),
    ("taxpayer_account_roles", "account_name", 255),
    ("bank_lines", "counterparty_ref", 255),
    ("ledger_accounts", "gl_account_code", 64),
    ("ledger_accounts", "account_name", 255),
    ("ledger_accounts", "account_type", 64),
    ("customs_declarations", "declaration_number", 120),
    ("customs_declarations", "provisional_number", 120),
    ("customs_declarations", "hijri_date", 32),
    ("customs_declarations", "trader_name", 255),
    ("customs_declarations", "trader_vatin", 32),
    ("customs_declarations", "origin_country", 120),
    ("customs_declarations", "destination_country", 120),
    ("customs_declarations", "hs_code", 64),
    ("customs_declarations", "invoice_currency", 64),
    ("receipt_readings", "fingerprint", 512),
    ("receipt_readings", "counterparty_name", 255),
    ("receipt_readings", "account_reference", 64),
    ("activity_profile_entries", "fingerprint", 512),
)

#: Indexes nothing queries, on columns that are now unbounded. Named as the
#: migrations created them; the ledger's was created under a shorter name than
#: the model would give it, so both are dropped if present.
_UNREAD_INDEXES: tuple[tuple[str, str, str], ...] = (
    ("ix_register_rows_invoice_number", "register_rows", "invoice_number"),
    ("ix_register_rows_original_invoice_number", "register_rows", "original_invoice_number"),
    ("ix_ledger_accounts_code", "ledger_accounts", "gl_account_code"),
    ("ix_customs_declarations_declaration_number", "customs_declarations", "declaration_number"),
    ("ix_customs_declarations_provisional_number", "customs_declarations", "provisional_number"),
)


def upgrade() -> None:
    for name, _table, _column in _UNREAD_INDEXES:
        op.execute(f'DROP INDEX IF EXISTS "{name}"')
    op.execute('DROP INDEX IF EXISTS "ix_ledger_accounts_gl_account_code"')
    for table, column, length in _WIDENED:
        op.alter_column(table, column, type_=sa.Text(), existing_type=sa.String(length))


def downgrade() -> None:
    # Back to the old lengths, cutting anything longer rather than failing: a
    # downgrade that refuses because the data is now valid would strand it.
    for table, column, length in _WIDENED:
        op.alter_column(
            table,
            column,
            type_=sa.String(length),
            existing_type=sa.Text(),
            postgresql_using=f"left({column}, {length})",
        )
    for name, table, column in _UNREAD_INDEXES:
        op.create_index(name, table, [column])
