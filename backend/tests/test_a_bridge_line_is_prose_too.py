"""Two failures of the same shape: a sentence in a field sized for a word.

A round stopped part-way through with StringDataRightTruncation, and a panel
stopped loading with an AttributeError, and neither is about the taxpayer.

**A bridge line is prose.** `ReconciliationItem.label` and `.source` are
composed sentences with the file's own values in them - an account count, a
quantity, a total carried to two decimals - so neither has a length anyone can
bound in advance. The two source columns on the reconciliation itself were
widened for exactly this, with a note saying that at 160 characters a sentence
overflows as a failed round rather than a truncated sentence and takes the
whole investigation down. The item columns beside them were left bounded, and
the next composed line found the same edge at 168 characters.

Truncating instead would cut mid-word and lose the figure at the end, which is
the half an auditor reads.

**And a question is not a document.** A request item carries no document kind
on an information ask. Three places read it unconditionally; two were fixed
when the audit report fell over, and this is the third - the set of kinds still
outstanding, sorted on `.value`, with a None in it.
"""

import pathlib
import uuid
from decimal import Decimal

from app.domain.documents import DocumentKind
from app.investigation.enums import AskKind, RequestItemStatus, RequestStatus
from app.investigation.models import RequestItem, TaxpayerRequest

D = Decimal


class TestALineOfTheBridgeIsNotAWord:
    def test_the_item_the_round_fell_over_on_is_longer_than_the_old_column(self):
        """The real sentence, with this case's figures in it."""
        source = (
            "VAT return, exports box, less the register's lines charging no tax, which come to "
            "nothing - supported by the taxpayer's export listing of 8 line(s) totalling 1534745.99"
        )

        assert len(source) > 160

    def test_both_columns_hold_prose_rather_than_a_bounded_string(self):
        from app.investigation.models import ReconciliationItem

        for column in ("label", "source"):
            kind = ReconciliationItem.__table__.c[column].type
            assert kind.__class__.__name__ == "Text", f"{column} is {kind}"

    def test_the_sources_beside_them_already_were(self):
        """The precedent this follows, held so the pair cannot drift apart."""
        from app.investigation.models import Reconciliation

        for column in ("declared_source", "reconstructed_source"):
            kind = Reconciliation.__table__.c[column].type
            assert kind.__class__.__name__ == "Text", f"{column} is {kind}"

    def test_the_migration_widens_both(self):
        here = pathlib.Path("alembic/versions/0093_a_bridge_line_is_prose_too.py").read_text()

        assert here.count("reconciliation_items") == 4
        assert '"label"' in here and '"source"' in here


class TestAQuestionIsNotADocument:
    def _request(self, *items) -> TaxpayerRequest:
        record = TaxpayerRequest(
            id=uuid.uuid4(),
            case_id=uuid.uuid4(),
            request_number="REQ-001",
            status=RequestStatus.SENT,
        )
        record.items = list(items)
        return record

    def _item(self, kind, ask=AskKind.DOCUMENT) -> RequestItem:
        return RequestItem(
            id=uuid.uuid4(),
            request_id=uuid.uuid4(),
            ask_kind=ask,
            document_kind=kind,
            description="Explain the SAR 284,460 credit note.",
            status=RequestItemStatus.OUTSTANDING,
        )

    def test_the_kinds_outstanding_leave_out_the_one_with_no_document(self):
        outstanding = [
            self._item(DocumentKind.SALES_REGISTER),
            self._item(None, AskKind.INFORMATION),
            self._item(DocumentKind.PURCHASE_REGISTER),
        ]

        kinds = tuple(
            sorted(
                {item.document_kind for item in outstanding if item.document_kind is not None},
                key=lambda k: k.value,
            )
        )

        assert kinds == (DocumentKind.PURCHASE_REGISTER, DocumentKind.SALES_REGISTER)

    def test_the_guard_is_in_the_code_rather_than_only_in_this_test(self):
        source = pathlib.Path("app/ai/context.py").read_text()

        assert "if item.document_kind is not None" in source

    def test_every_place_that_reads_a_request_item_kind_guards_it(self):
        """Three sites fell over on this, one at a time, over two rounds of
        fixing. A fourth added without a guard is the same outage again.

        The guard is read within a few lines rather than on the line itself,
        because an early return is how two of them do it - which this test
        learned by calling both of them unguarded.
        """
        for path in ("app/ai/context.py", "app/ai/tools.py", "app/investigation/service.py"):
            lines = pathlib.Path(path).read_text().splitlines()
            for at, line in enumerate(lines):
                if "item.document_kind.value" not in line:
                    continue
                near = "\n".join(lines[max(0, at - 4) : at + 1])
                assert "item.document_kind is" in near or "if item.document_kind" in near, (
                    f"{path}:{at + 1} reads the kind with no guard near it: {line.strip()}"
                )
