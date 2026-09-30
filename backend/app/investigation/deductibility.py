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

**And then, separately, which limb of Article 50 it engages.** That is not the
category list this question refuses: the limbs are the article's own seven,
transcribed, and they are asked *after* the positive question rather than in
place of it - a line that engages nothing is never asked which limb it engaged,
and a line that engages and fits no limb is filed as exactly that rather than
forced under the nearest one. What they buy is a population an auditor can
work. "Fourteen purchases may be restricted" is fourteen arguments about
different provisions with different exceptions, presented as one; "two are
employee medical cover, and the exception is a statutory obligation to provide
it" is a question that can be put to the taxpayer in a sentence.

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

from ..ai.criteria import Criteria, Disqualifier, Engager
from ..domain import article_50
from .questions import DEDUCTIBILITY_QUESTION_KEY, LIMB_QUESTION_KEY, NON_BUSINESS_QUESTION_KEY

#: The two facts that take a line out because Article 50 never reached it.
#:
#: Not the article's, and deliberately not kept with the article's: a line that
#: is raw materials was not rescued by an exception, it was never the kind of
#: expenditure the provision is about. Filing the two together would put a
#: population with nothing to argue about under a heading that says there is an
#: argument, which is how a screen comes to offer a finding over a warehouse full
#: of stock.
#:
#: They sort after every key the article states - see `article_50.order_of` -
#: because they are not provisions and must not read as though they were.
NOT_REACHED_BUSINESS_INPUT = "A50N_BUSINESS_INPUT"
NOT_REACHED_NOT_A_SUPPLY = "A50N_NOT_A_SUPPLY"

#: What each reads on a heading. Held beside the keys, like the article's own.
NOT_REACHED_LABELS: dict[str, str] = {
    NOT_REACHED_BUSINESS_INPUT: "An ordinary input to what this business sells",
    NOT_REACHED_NOT_A_SUPPLY: "Not consideration for a supply to this business",
}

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
        # The article's own three, transcribed in app.domain.article_50 and read
        # from there. Each is a document the auditor asks the taxpayer for, which
        # is why they are named rather than left as one heading: "an exception
        # applies" over forty lines is one letter that has to ask for three
        # different things.
        *(Disqualifier(fact=given.text, key=given.key, stated=True) for given in article_50.RELIEFS),
        # And the question's own two, which are not the article's and must not be
        # filed among them. Neither says an exception rescued the expenditure;
        # both say it is not the kind of expenditure Article 50 reaches at all.
        #
        # They were unnamed for as long as this question existed, and being
        # unnamed is what put them under "reached by the criteria, but an
        # exception applies" - a decidable heading offering to confirm a finding
        # over a million and a half riyals of raw materials and utilities.
        Disqualifier(
            fact=(
                "The line describes something plainly consumed in making the supplies this "
                "business sells - goods bought to resell, raw materials, the premises it "
                "trades from, plant, equipment, utilities, or services bought in to deliver "
                "what it sells."
            ),
            key=NOT_REACHED_BUSINESS_INPUT,
            stated=True,
        ),
        Disqualifier(
            fact=(
                "The line describes a payment that is not consideration for a supply to this "
                "business at all - a tax, a duty, a penalty, a bank charge, a payroll item, a "
                "transfer. Say in the reason what it appears to be."
            ),
            key=NOT_REACHED_NOT_A_SUPPLY,
            stated=True,
        ),
    ),
    #: No limbs. This question asks one thing and the limb is asked after it.
    #:
    #: They were one question for four days, and it cost the check entirely. A
    #: reply had to carry a label, a reason, two copied names, a named exclusion
    #: and one of Article 50's seven limbs, and the model on dev could not
    #: produce it: sixty-seven of sixty-seven descriptions came back unusable, at
    #: forty lines a call and at ten and at two, so nothing was classified and
    #: the rule reported NOT_RUN over a register of gifts, an Eid ice-cream cart
    #: and an employee's phone bill. A batch of two failing is not a reply that
    #: overran; it is a contract the model cannot meet.
    #:
    #: So the harder question is asked separately, of the smaller population that
    #: has earned it. Which is also the right shape on its own terms: whether a
    #: line needs looking at is the finding, and which limb it engages is how the
    #: findings are grouped. Grouping must not be able to decide whether
    #: something is found.
)


#: Which limb of Article 50 a line engages, asked of the lines already read as
#: engaging it.
#:
#: Article 50's own seven, transcribed in :mod:`app.domain.article_50` and read
#: from there rather than written out again: two copies of a provision drift,
#: and the one in the letter is the one that matters.
#:
#: They group; they do not decide. Every limb is qualified - by the chapeau's
#: re-supply exception, by a statutory obligation to provide the service to
#: employees, or by the definition of a restricted vehicle - and none of those is
#: answerable from a description. That is the whole point of the split: the limb
#: says which argument the auditor is having, and the invoice settles it.
#:
#: A line this reading never reaches, or reaches without placing, keeps its
#: finding and sits unplaced. The limb is how a population is divided, and a
#: division nobody could make leaves the population whole rather than empty.
LIMB_QUESTION = Criteria(
    label=LIMB_QUESTION_KEY,
    obligation=(
        "These purchase lines have already been read as expenditure whose deductibility an "
        "auditor has to satisfy themselves about. They are being placed under the limb of "
        "Article 50 each engages, so a population of forty can be worked as the handful of "
        "separate arguments it actually is. This settles nothing about deductibility."
    ),
    criteria=(
        "The line describes expenditure of a kind Article 50 names. Place it under the limb its "
        "description supports; where it describes restricted expenditure of a kind none of the "
        "limbs below names, leave the limb empty rather than forcing it under the nearest one."
    ),
    engaging=tuple(Engager(limb.text, limb.key) for limb in article_50.LIMBS),
)


#: The same descriptions again, over the lines the first reading put under (g).
#:
#: Limb (g) is the one that collects. The other six name what they are about -
#: entertainment, catering, employee cover, three kinds of vehicle expenditure -
#: and (g) is "anything designated for personal use, or for purposes other than
#: the purposes of the economic activity", which on a real register means gifts,
#: an employee's phone bill, a staff party and a dozen things that fit none of
#: those. Twenty transactions under one heading is twenty arguments, and the
#: auditor cannot start on them until they know which kind each one is.
#:
#: Three things this deliberately does not do.
#:
#: **It does not look for the word "gift".** The whole reading layer exists
#: because the check before it was a regular expression of seven English words,
#: which matched nothing on an Arabic register and reported a pass over the
#: seventy-eight rows it had not read - thirty-nine of them carrying SAR
#: 19,542.25 of input tax on gifts, an Eid ice-cream cart, a kindergarten trip
#: and an end-of-year cake. A list of gift words would reproduce that failure on
#: the same word, in the same place.
#:
#: **It does not conclude.** A gift is not non-deductible for being a gift: the
#: chapeau's re-supply exception reaches it like anything else, and a giveaway a
#: business re-supplies as a taxable supply is an ordinary cost of making that
#: supply. This says which argument the auditor is having.
#:
#: **It does not add a provision.** Gifts are not a limb of Article 50 and are
#: never cited as one. The citation on every row here is (g), which is the limb
#: the first reading established; these are the shape of the population under it.
NON_BUSINESS_QUESTION = Criteria(
    label=NON_BUSINESS_QUESTION_KEY,
    obligation=(
        "These purchase lines have already been read as expenditure Article 50(1)(g) reaches - "
        "goods or services designated for personal use, or for purposes other than the purposes "
        "of the economic activity. They are being sorted into the kinds an auditor argues about "
        "separately, so a population of twenty can be worked rather than read one row at a time. "
        "This settles nothing about deductibility."
    ),
    criteria=(
        "The line describes expenditure of a kind named below. Where it describes expenditure "
        "(g) reaches but of none of those kinds, say that it engages and name no kind rather "
        "than choosing the nearest one."
    ),
    disqualifying=(
        "The line does not, after all, describe expenditure designated for somebody's personal "
        "use or for a purpose other than the business's. Say in the reason what it appears to be "
        "instead.",
    ),
    engaging=tuple(Engager(item.text, item.key) for item in article_50.NON_BUSINESS_KINDS),
)
