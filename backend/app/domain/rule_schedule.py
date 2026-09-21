"""The rule schedule an auditor works to, transcribed.

Every citation this platform puts on a screen or in a letter comes from here,
and every row is a copy of one row of the schedule the audit function issued -
its rule number, the rule in its own words, the action that follows, and the
articles it names.

**Why a transcription and not a lookup.** Citations used to be made by
retrieval: a finding's topic words were embedded, the corpus was searched, and
the best-scoring passages became its legal basis. Nobody chose them. Two runs
over identical evidence cited differently, and a zero-rating evidence question
was founded on the rule about time of supply because both mention exports.
Which article founds a check is a legal judgement, and it was made once, by the
people who wrote this schedule. Reading it off a copy of their document is
faithful; searching a corpus for something that sounds similar is not, and
neither is typing out what anybody remembers the article to say.

So :data:`SOURCE` names the document and the column, the text below is verbatim,
and the transcription can be checked against its original rather than taken on
trust. A rule the schedule leaves without an article - and several are left
without one - carries no article here either. That is the schedule's answer and
not a gap to be filled in.

This module states what the schedule says. It does not state which of these
rules this platform implements; :mod:`app.investigation.readings` and the rule
spec do that, and they name the row they are claiming.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache

#: The document every row below is copied from, and the column the articles come
#: from, recorded so the transcription is checkable.
SOURCE = "VAT audit rule schedule (Initial Rules), column 'Relevant Regulatory Articles'"

#: How the schedule names the instrument its articles belong to. Its own words:
#: it writes "Article 50 of the Implementing Regulations", so that is what is
#: cited, rather than a longer name that would read as more precise than the
#: source.
INSTRUMENT = "Implementing Regulations"


@dataclass(frozen=True, slots=True)
class ScheduleRow:
    """One numbered rule of the schedule, as the schedule states it."""

    number: str
    #: The document the rule is applied to, in the schedule's own words.
    document: str
    #: The rule, verbatim.
    rule: str
    #: What the auditor does where it applies, verbatim.
    action: str
    #: The articles named, in the order the schedule names them. Empty where the
    #: schedule names none - which is a recorded answer, not a missing one.
    articles: tuple[str, ...] = ()

    @property
    def reference(self) -> str:
        """The citation, or nothing where the schedule records no article."""
        if not self.articles:
            return ""
        if len(self.articles) == 1:
            return f"{INSTRUMENT}, {self.articles[0]}"
        numbers = [article.removeprefix("Article ") for article in self.articles]
        return f"{INSTRUMENT}, Articles {' and '.join(numbers)}"


_ROWS: tuple[ScheduleRow, ...] = (
    ScheduleRow(
        "1",
        "Standard-rated sales analysis",
        "Compare the total standard-rated sales in the analysis with the standard-rated sales "
        "value reported in the VAT return for the same relevant box/item.",
        "If there is a difference, ask the taxpayer for clarification.",
        ("Article 14",),
    ),
    ScheduleRow(
        "2",
        "Standard-rated sales analysis",
        "Compare all fields requested in the information request notice with all fields received "
        "in the report.",
        "If any fields are missing, ask the taxpayer to provide them.",
    ),
    ScheduleRow(
        "3",
        "Standard-rated sales analysis",
        "Check the completeness of data across all fields.",
        "If any data is missing, ask the taxpayer to provide it.",
    ),
    ScheduleRow(
        "4",
        "Standard-rated sales analysis",
        "Calculate and verify the tax rate applied in the analysis.",
        "If the tax rate is calculated incorrectly, raise an observation.",
        ("Article 14",),
    ),
    ScheduleRow(
        "5",
        "Standard-rated sales analysis",
        "Test for gaps in the sales invoice sequence.",
        "If missing invoices are identified, ask the taxpayer for clarification.",
        ("Article 14",),
    ),
    ScheduleRow(
        "6",
        "Standard-rated sales analysis",
        "Test the continuity of sales days.",
        "If there is an interruption in sales and the taxpayer operates a B2C business, ask the "
        "taxpayer for clarification.",
        ("Article 14",),
    ),
    ScheduleRow(
        "7",
        "Standard-rated sales analysis",
        "Identify negative values and check whether corresponding positive values exist in the "
        "analysis for the same customer (credit notes).",
        "If there are no corresponding positive values that offset the negative transaction "
        "value, ask the taxpayer for clarification.",
        ("Article 40", "Article 54"),
    ),
    ScheduleRow(
        "8",
        "Standard-rated purchases analysis (where there are no exempt sales)",
        "Compare the total standard-rated purchases in the analysis with the standard-rated "
        "purchases value reported in the VAT return for the same relevant box/item.",
        "If there is a difference, ask the taxpayer for clarification.",
        ("Article 49",),
    ),
    ScheduleRow(
        "9",
        "Standard-rated purchases analysis (where there are no exempt sales)",
        "Compare all fields requested in the information request notice with all fields received "
        "in the report.",
        "If any fields are missing, ask the taxpayer to provide them.",
    ),
    ScheduleRow(
        "10",
        "Standard-rated purchases analysis (where there are no exempt sales)",
        "Check the completeness of data across all fields.",
        "If any data is missing, ask the taxpayer to provide it.",
    ),
    ScheduleRow(
        "11",
        "Standard-rated purchases analysis (where there are no exempt sales)",
        "Calculate and verify the tax rate applied in the analysis.",
        "If the tax rate is calculated incorrectly, raise an observation.",
        ("Article 49",),
    ),
    ScheduleRow(
        "12",
        "Standard-rated purchases analysis (where there are no exempt sales)",
        "Test for duplicate input VAT deduction using invoice number/sequence, value, and supplier.",
        "If a duplicate is identified, raise an observation.",
    ),
    ScheduleRow(
        "13",
        "Standard-rated purchases analysis (where there are no exempt sales)",
        "Check the invoice date; if it falls after the VAT return period, raise an observation.",
        "If the invoice date is after the return period, raise an observation.",
        ("Article 49",),
    ),
    ScheduleRow(
        "14",
        "Standard-rated purchases analysis (where there are no exempt sales)",
        "Check the invoice date; if it falls before the VAT return period, raise an observation.",
        "An earlier invoice date creates a risk of duplicate deduction.",
        ("Article 49",),
    ),
    ScheduleRow(
        "15",
        "Standard-rated purchases analysis (where there are no exempt sales)",
        "Check whether purchases fall under restricted/non-deductible purchases (e.g., catering "
        "services, restricted motor vehicles, and other expenses specified in Article 50 of the "
        "Implementing Regulations).",
        "If Article 50 applies to the purchases, the input VAT may not be deducted.",
        ("Article 50",),
    ),
    ScheduleRow(
        "16",
        "Standard-rated purchases analysis (where there are no exempt sales)",
        "Assess whether the nature of the taxpayer's purchases is consistent with the nature of "
        "its supplies. For example, compare purchases with the business activity and related "
        "sales, identify subcontracting purchases with no corresponding sales through trend "
        "analysis, and assess material deviations in the current purchase ratio versus "
        "prior/comparable periods and sales.",
        "If the nature of purchases is not reflected in sales or is not proportionate to the "
        "level of sales, raise an observation.",
        ("Article 49",),
    ),
    ScheduleRow(
        "17",
        "Trial balance",
        "Compare total revenue accounts, advance payment accounts, and other income accounts with "
        "sales disclosed in the VAT return.",
        "If there is a difference, ask the taxpayer for clarification.",
        ("Article 14",),
    ),
    ScheduleRow(
        "18",
        "Trial balance",
        "Compare debit movements in accounts receivable with VAT-return sales including VAT.",
        "If debit movements are higher, ask the taxpayer for clarification.",
        ("Article 14",),
    ),
    ScheduleRow(
        "19",
        "Trial balance",
        "Compare the net VAT account (output VAT - input VAT - adjustments) with the VAT amount "
        "reported in the return for the period.",
        "If the difference is in ZATCA's favor, ask the taxpayer for clarification.",
        ("Article 14", "Article 49"),
    ),
    ScheduleRow(
        "20",
        "Trial balance",
        "Check whether gifts and samples are recorded.",
        "Ask the taxpayer to clarify their nature.",
        ("Article 15",),
    ),
    ScheduleRow(
        "21",
        "Trial balance",
        "For trading/goods sectors, compare credit movements from inventory with the sales value "
        "reported in the VAT return.",
        "If credit movements are higher, ask the taxpayer to explain the difference, excluding "
        "sales returns from the calculation.",
        ("Article 14", "Article 49"),
    ),
    ScheduleRow(
        "22",
        "Bank accounts",
        "Calculate all bank deposits, excluding inter-account transfers, owners' deposits, and "
        "financing, and compare them with VAT-return sales including VAT.",
        "If bank deposits exceed VAT-return sales including VAT, ask the taxpayer for clarification.",
        ("Article 14",),
    ),
    ScheduleRow(
        "23",
        "Standard-rated imports with VAT paid at Customs (do not request from taxpayer)",
        "Compare the total import value on which VAT was calculated at Customs with the import "
        "value deducted in the VAT return.",
        "If the amount in the VAT return is higher, ask the taxpayer for clarification.",
        ("Article 49",),
    ),
    ScheduleRow(
        "24",
        "Standard-rated imports with VAT paid at Customs (do not request from taxpayer)",
        "Analyze whether the nature of imported purchases deducted in the VAT return is related "
        "to the taxpayer's business activity.",
        "If Article 50 applies, the input VAT may not be deducted. If the nature of the purchases "
        "is not reflected in sales or is not proportionate to the level of sales, raise an "
        "observation.",
        ("Article 50", "Article 49"),
    ),
    ScheduleRow(
        "25",
        "Standard-rated imports with VAT deferred at Customs (do not request from taxpayer)",
        "Compare the total import value on which VAT was calculated at Customs with the import "
        "value deducted in the VAT return.",
        "If the amount in the VAT return is higher, ask the taxpayer for clarification.",
        ("Article 49",),
    ),
    ScheduleRow(
        "26",
        "Standard-rated imports with VAT deferred at Customs (do not request from taxpayer)",
        "Analyze whether the nature of imported purchases deducted in the VAT return is related "
        "to the taxpayer's business activity.",
        "If Article 50 applies, the input VAT may not be deducted. If the nature of the purchases "
        "is not reflected in sales or is not proportionate to the level of sales, raise an "
        "observation.",
        ("Article 50", "Article 49"),
    ),
    ScheduleRow(
        "27",
        "Goods exports (do not request from taxpayer)",
        "Compare the total export value with the amount disclosed as export sales in the VAT return.",
        "If the amount reported in the VAT return is higher, ask about the difference.",
        ("Article 32", "Article 33"),
    ),
)


@cache
def schedule() -> tuple[ScheduleRow, ...]:
    """Every row, in the schedule's own order."""
    return _ROWS


@cache
def _by_number() -> dict[str, ScheduleRow]:
    return {row.number: row for row in _ROWS}


def row(number: str) -> ScheduleRow:
    """The row an auditor knows by that number.

    Raises rather than returning nothing: a caller asking for a rule the
    schedule does not contain has mis-transcribed something, and a silent None
    would put a check on screen with no rule behind it.
    """
    found = _by_number().get(str(number))
    if found is None:
        raise KeyError(f"The rule schedule has no rule {number!r}")
    return found


__all__ = ["INSTRUMENT", "SOURCE", "ScheduleRow", "row", "schedule"]
