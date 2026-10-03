"""A return that stated its figures, read as a taxpayer who had not.

A real ZATCA return went through the platform and came back with a Critical:
"The VAT return leaves the 'net VAT due' box empty. A mandatory box left blank
is not the same as a nil return - nothing on the form says the figure is zero,
so the return as filed does not state it at all."

The return states it. SAR 67,500.00, on its own line, under the heading the form
prints. Two separate things stopped it being read, and between them they took
out one leg of rule 19 and raised a Critical against the one party who could do
nothing about either.

**The wordings were longer than the form's.** The box list is matched by
requiring every word of a stored wording to appear in the label, so a stored
wording carrying a word the form does not use can never match. Three did:
standard-rated purchases was stored with المحلية, which the form omits; total
VAT due with للفترة where the form writes عن الفترة الضريبية; net VAT due with
المستعادة where the form writes المستردة. The figures are in the file and
nothing read them.

**And the computation boxes were read from the wrong column.** A box with no
taxable base carries one figure, and which column the form writes it in is the
form's choice. The reader took the first column that had anything, so a form
writing 0 under "Applied Amount" and 67,500.00 under "VAT amount" reported
0.00 - a figure, confidently wrong, which is worse than the absence.

**The third thing is the one that matters.** A box the taxpayer left blank and a
box this platform could not find arrive at a check as the same absence, and they
are opposite statements about the taxpayer. DATA-002 could not tell them apart
and asserted the first. So the parse's own record of what it could not match now
reaches the rule, and where a return carries rows nothing matched, an absent box
is reported as a check that could not be made - naming the rows, because they are
what somebody has to look at. Working rule 2b, on this platform's own reading:
a limitation of the file is not a finding about the taxpayer, and a limitation of
the reader is not one either.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.ingest.returns import parse_vat_return
from app.rules.registry import ReturnView

pytestmark = pytest.mark.anyio

#: The return as the form lays it out: the label in one column, then Applied
#: Amount, Adjustment and VAT amount. The computation rows put 0 under the
#: first and the figure under the last, which is what the reader got wrong.
RETURN: list[list[object]] = [
    [None, None, None, None, None, None],
    [None, None, None, "Applied Amount", "Adjustment", "VAT amount"],
    [None, "المبيعات الخاضعة للنسبة الأساسية (%15)", None, 850000, 0, 127500],
    [None, "المبيعات المتعلقة بمنصة اعتماد (جهات حكومية)  (%15)", None, 0, 0, 0],
    [None, "المبيعات للمواطنين (الخدمات الصحية الخاصة/التعليم الأهلي الخاص)", None, 0, 0, 0],
    [None, "المبيعات المحلية الخاضعة للنسبة الصفرية", None, 0, 0, 0],
    [None, "الصادرات", None, 250000, 0, 0],
    [None, "المبيعات المعفاة", None, 50000, 0, 0],
    [None, "إجمالي المبيعات", None, 1150000, 0, 127500],
    [None, "المشتريات الخاضعة للنسبة الأساسية (%15)", None, 400000, 0, 60000],
    [None, "المشتريات الخاضعة للنسبة الصفرية", None, 0, 0, 0],
    [None, "المشتريات المعفاة", None, 0, 0, 0],
    [None, "إجمالي المشتريات", None, 400000, 0, 60000],
    [None, "إجمالي ضريبة القيمة المضافة المستحقة عن الفترة الضريبية الحالية", None, 0, 0, 67500],
    [None, "تصحيحات من الفترات السابقة (بين 5000.00 ± ريال)", None, 0, 0, 0],
    [None, "ضريبة القيمة المضافة التي تم ترحيلها من الفترة / الفترات السابقة", None, 0, 0, 0],
    [None, "صافي الضريبة المستحقة (أو المستردة)", None, 0, 0, 67500],
]


def _workbook(rows: list[list[object]]) -> bytes:
    import io

    from openpyxl import Workbook

    book = Workbook()
    sheet = book.active
    for row in rows:
        sheet.append(row)
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def _parsed():
    return parse_vat_return(_workbook(RETURN))


class TestEveryRowTheFormStatesIsRead:
    def test_nothing_on_this_return_goes_unmatched(self):
        """The whole form, not most of it. A row nothing matched is a figure
        the engine does not hold, and every comparison that needed it declines
        without ever saying why."""
        assert _parsed().unmatched_rows == []

    def test_standard_rated_purchases_is_the_figure_the_form_states(self):
        """Stored with المحلية, which this form does not use. Every word of a
        stored wording has to appear in the label, so the longer form could
        never match the shorter one - and SAR 400,000 of purchases, with SAR
        60,000 of input tax, read as a box left blank."""
        box = _parsed().boxes["standard_rated_purchases"]

        assert box.amount == Decimal("400000.00")
        assert box.vat == Decimal("60000.00")

    @pytest.mark.parametrize("key", ["total_vat_due", "net_vat_due"])
    def test_the_computation_boxes_carry_their_tax(self, key):
        """Written under "VAT amount" with a 0 under "Applied Amount". Taking
        the first column that held anything reported 0.00, which is a figure
        and confidently wrong - worse than the absence it replaced."""
        assert _parsed().boxes[key].vat == Decimal("67500.00")

    def test_a_computation_box_written_the_other_way_round_still_reads(self):
        """The column is the form's choice and both are used. Preferring the
        tax column must not stop reading a form that writes the figure under
        the amount column and leaves the tax one empty."""
        rows = [row[:] for row in RETURN]
        rows[-1] = [None, "صافي الضريبة المستحقة (أو المستردة)", None, 67500, 0, None]

        assert parse_vat_return(_workbook(rows)).boxes["net_vat_due"].vat == Decimal("67500.00")

    def test_and_the_sales_box_is_not_disturbed_by_the_rows_added_beside_it(self):
        """The government-platform and citizen rows fold into standard-rated
        sales, which is what the English wordings already did. Nil here, so the
        figure is unchanged - and a test that did not check would not notice a
        wording that quietly doubled the box."""
        box = _parsed().boxes["standard_rated_sales"]

        assert box.amount == Decimal("850000.00")
        assert box.vat == Decimal("127500.00")


class TestABoxNobodyCouldFindIsNotABoxLeftBlank:
    """The structural half, and the one that is not about this form.

    A longer wording list makes this form read. It does nothing for the next
    one, and the next one is the point: whatever the list does not carry, the
    check must not report as the taxpayer's doing.
    """

    def _outcome(self, view):
        from app.rules.spec_rules.data import data_002

        class _Ctx:
            def vat_return(self):
                return view

        return data_002(_Ctx(), None)

    def test_an_absent_box_on_a_return_fully_read_is_the_taxpayer_s(self):
        """Unchanged, and it has to be: a return this read every row of, with a
        mandatory box carrying nothing, really has left it blank."""
        view = ReturnView(None, {"total_sales": Decimal("10.00")}, {}, unread=())

        got = self._outcome(view)

        # EXCEPTION is the engine's word for a finding, not for an error.
        assert got.status.value == "EXCEPTION"
        assert any("box empty" in f.description for f in got.failures)

    def test_but_on_a_return_carrying_rows_nothing_matched_it_is_ours(self):
        """Same absence, opposite statement. The check declines and says which
        rows stopped it, because those are what somebody has to look at."""
        view = ReturnView(
            None,
            {"total_sales": Decimal("10.00")},
            {},
            unread=("صافي الضريبة المستحقة (أو المستردة)",),
        )

        got = self._outcome(view)

        assert got.status.value == "NOT_RUN"
        assert "صافي الضريبة المستحقة" in got.skipped_reason
        assert "only one of them is the taxpayer's doing" in got.skipped_reason

    def test_and_a_return_with_every_box_present_still_passes(self):
        view = ReturnView(
            None,
            dict.fromkeys(
                (
                    "standard_rated_sales",
                    "total_sales",
                    "standard_rated_purchases",
                    "total_purchases",
                    "total_vat_due",
                    "net_vat_due",
                ),
                Decimal("1.00"),
            ),
            {},
            unread=("a row nothing matched",),
        )

        got = self._outcome(view)

        assert got.status.value == "PASSED"
