"""Which fields a line has to carry is the canonical schema's statement.

DATA-001 named five fields of its own - invoice number, invoice date, net
amount, VAT amount, gross amount - as a tuple inside the rule. The schema
names the same five under its own names and marks them required, and the two
lists were a copy of each other with nothing holding them together: a field
the schema added or dropped would not have reached the check, and the finding
named fields by words the mapping screen never used. Read from the schema, the
fields the mapping screen demands and the fields this check tests are one
list, and the finding names a field the way the auditor mapped it.
"""

import dataclasses

import pytest

import app.rules.spec_rules  # noqa: F401 - registers every implementation
from app.domain.documents import DocumentKind
from app.ingest.canonical import schema_for
from app.investigation.enums import REGISTER_DATASETS, DatasetKind
from app.rules.recon_runner import _DOCUMENT_FOR
from app.rules.registry import RowView
from app.rules.spec_rules.support import field_name

from .spec_fixtures import clean, context, fires, register, row

SALES = DocumentKind.SALES_REGISTER
PURCHASE = DocumentKind.PURCHASE_REGISTER


def _both(sales, purchases):
    return context(
        **{
            DatasetKind.SALES_REGISTER: register(sales),
            DatasetKind.PURCHASE_REGISTER: register(purchases, DatasetKind.PURCHASE_REGISTER),
        }
    )


def _required(document: DocumentKind):
    return [field for field in schema_for(document) if field.required]


class TestTheSchemaNamesTheFields:
    @pytest.mark.parametrize("dataset", REGISTER_DATASETS)
    def test_every_required_column_is_one_the_row_view_carries(self, dataset):
        """The rule reads the column off the row with no default, so a required
        field the view cannot carry is a build defect and not an empty cell."""
        columns = {field.name for field in dataclasses.fields(RowView)}
        for field in _required(_DOCUMENT_FOR[dataset]):
            assert field.column in columns, field.name

    @pytest.mark.parametrize("document", [SALES, PURCHASE], ids=["sales", "purchases"])
    def test_each_required_field_left_empty_is_named_as_the_schema_names_it(self, document):
        for field in _required(document):
            line = row("X-1", **{field.column: None})
            ctx = _both([line], [row("PI-1")]) if document is SALES else _both([row()], [line])
            outcome = fires(ctx, "DATA-001", 1)
            assert field_name(field) in outcome.failures[0].description, field.name

    def test_a_purchase_line_names_the_suppliers_number(self):
        """The same column, and a different field: the purchase schema calls it
        the vendor invoice number, and so does the finding."""
        outcome = fires(_both([row()], [row("PI-1", invoice_number=None)]), "DATA-001", 1)
        assert "vendor invoice number" in outcome.failures[0].description

    def test_the_tax_is_named_as_the_schema_names_it(self):
        sales = fires(_both([row(vat_charged=None)], [row("PI-1")]), "DATA-001", 1)
        purchases = fires(_both([row()], [row("PI-1", vat_charged=None)]), "DATA-001", 1)
        assert "output VAT" in sales.failures[0].description
        assert "input VAT" in purchases.failures[0].description

    def test_an_optional_field_left_empty_is_not_a_failure(self):
        line = row(
            counterparty_tax_id=None,
            counterparty_name=None,
            description=None,
            supply_category=None,
            vat_rate=None,
        )
        clean(_both([line], [row("PI-1")]), "DATA-001")


class TestTheName:
    def test_words_with_the_tax_spelt_as_the_schema_spells_it(self):
        named = {field.name: field_name(field) for field in schema_for(PURCHASE)}
        assert named["vendor_invoice_number"] == "vendor invoice number"
        assert named["input_vat"] == "input VAT"
