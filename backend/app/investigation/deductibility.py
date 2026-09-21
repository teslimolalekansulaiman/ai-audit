"""What a purchase line is, asked once per description and settled by an auditor.

The check that exists to put restricted expenditure in front of an auditor was
a regular expression of seven English words. Run over a school's purchase
register written in Arabic it matched nothing and reported:

    No descriptions suggesting non-deductible input VAT.  - evaluated over 78 rows

Thirty-nine of those seventy-eight lines carried SAR 19,542.25 of input tax -
25.9% of the refund claimed - on gifts, an Eid ice-cream cart, an end-of-year
cake, kindergarten trip tickets, water coupons, coffee-machine refills and
motor insurance. The rule reported a pass over rows it had not read.

The fix is not Arabic words. A list written for Arabic fails the same way on
the next language, and it fails inside Arabic too: the list written by hand
while investigating that case missed a SAR 63,218.25 medical-insurance line
because Arabic prefixes attach to the definite article - the line reads
للتأمين where the search term was التأمين. A word list fails in the language it
was written for, not only in the ones it was not.

So the judgement moves out of deterministic code, and three things follow the
shape the bank wordings already established:

**The question is asked positively.** Not "is this one of these categories" but
*is this expenditure an auditor would have to satisfy themselves about*. A list
of categories in the criteria would be a list of the answers we happened to
think of, and the line that does not fit one comes back clean.

**It is asked once per description.** A register repeats itself, and two
identical descriptions cannot end up on opposite sides of the answer.

**Nothing counts until an auditor confirms it.** An unconfirmed reading is held
and shown and contributes nothing.

And what it deliberately does not do: conclude. Whether a line is deductible is
the auditor's, on the invoice and the contract - employee medical insurance in
particular is very likely recoverable. This reading says which lines have to be
looked at, which is what the rule always claimed to do and did not.
"""

from __future__ import annotations

from ..ai.criteria import Criteria
from .questions import DEDUCTIBILITY_QUESTION_KEY

#: The key a reading is filed under is re-exported above rather than defined
#: here, so every module that already reads it from this one still can. It
#: lives in :mod:`app.investigation.questions`, which imports nothing: the
#: criteria below need the AI layer, and the rule catalogue needs the key while
#: the AI layer needs the catalogue. The two were separate in the first place
#: because a module that only needs to find a stored reading - the rule itself -
#: should not have to import the question's whole text, and so the two cannot
#: drift.
DEDUCTIBILITY_QUESTION = Criteria(
    label=DEDUCTIBILITY_QUESTION_KEY,
    obligation=(
        "A purchase register is being read to find the lines whose input tax an auditor has to "
        "satisfy themselves about before allowing it. They allow it only where they are "
        "satisfied the expenditure was incurred for the taxable business, and some kinds of "
        "expenditure are restricted whatever the business says about them. This reading settles "
        "neither question. It says which lines have to be looked at."
    ),
    criteria=(
        "The line describes expenditure whose deductibility an auditor would want to establish "
        "before allowing the input tax on it: something consumed as hospitality, entertainment, "
        "refreshment or celebration; something given away; something that benefits an identified "
        "person rather than the taxable activity itself; or something of a kind as readily put "
        "to private use as to the business's."
    ),
    disqualifying=(
        "The line describes something plainly consumed in making the supplies this business "
        "sells - goods bought to resell, raw materials, the premises it trades from, plant, "
        "equipment, utilities, or services bought in to deliver what it sells.",
        "The line describes a payment that is not consideration for a supply to this business at "
        "all - a tax, a duty, a penalty, a bank charge, a payroll item, a transfer. Say in the "
        "reason what it appears to be.",
    ),
)
