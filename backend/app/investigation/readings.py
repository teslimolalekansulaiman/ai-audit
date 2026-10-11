"""The rules that reach their answer by reading, and the provisions behind them.

Several checks on this platform cannot conclude from arithmetic. Whether a
purchase is hospitality, whether a deposit is a movement between the taxpayer's
own accounts - none of that is in a column, and the keyword list that pretended
otherwise read a register of seventy-eight Arabic descriptions and matched none
of them. So the reading is done, the auditor settles it, and only then does the
check speak.

**Nothing here is written from memory.** The rule number, its text, what
follows where it applies and the articles behind it all come from
:mod:`app.domain.rule_schedule`, which is a transcription of the schedule an
auditor works to and names the document it was copied from. This module adds
only what the schedule cannot know: which population the platform puts the rule
to, which check consumes the answers, and what each answer does to that check.

That division is the whole of why :mod:`app.domain.legal_basis` is empty.
Citations used to be made by searching the corpus for a flag's topic words, and
two runs over identical evidence cited differently: a zero-rating evidence
question was founded on the rule about time of supply, because both mention
exports. A citation is a legal judgement, made once, by the people who wrote the
schedule. What is absent from the schedule stays absent here.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
from functools import cache
from typing import TYPE_CHECKING

from ..domain import rule_schedule
from ..domain.documents import DOCUMENT_KIND_LABELS, DocumentKind
from ..rules import unsettled
from . import populations
from .counterparty import COUNTERPARTY_QUESTION_KEY
from .enums import GroupDecision
from .populations import Population
from .questions import (
    ACCOUNT_ROLE_QUESTION_KEY,
    COHERENCE_QUESTION_KEY,
    DEDUCTIBILITY_QUESTION_KEY,
    GOODS_QUESTION_KEY,
    RECEIPT_QUESTION_KEY,
)

# Imported for annotations only. The schemas module imports this one, so a
# runtime import here would close the circle; every function that builds one
# takes it in locally, as the view below has always done.
if TYPE_CHECKING:
    from . import schemas as S

#: What the classification card's readings, groups and decisions are filed under.
#:
#: A code rather than a number, and it has to stay one: the routes that serve a
#: rule's readings take the rule number, and a card whose code could be mistaken
#: for one would be served as a rule that the schedule does not contain.
CLASSIFICATION_CODE = "TB"

#: Where every citation below comes from, recorded so the transcription can be
#: checked against its source rather than taken on trust.
SCHEDULE = rule_schedule.SOURCE

#: Where an auditor finds a card: the part of the file it is about, in the words
#: they would use for it rather than the schedule's numbering. In the order the
#: Readings tab lists them, which is the order the work is usually done in - the
#: books first, because the comparisons against them wait on the accounts.
BOOKS = "The books"
PURCHASES = "Purchases"
BANK = "The bank"
IMPORTS = "Imports"
AREAS: tuple[str, ...] = (BOOKS, PURCHASES, BANK, IMPORTS)


@dataclass(frozen=True, slots=True)
class Answer:
    """One thing the auditor can say, and what it does to the check.

    The effect is the half that was missing. Three buttons that state no
    consequence are three buttons pressed at random, and an auditor who agrees
    sixty-seven readings without being told that a round has to run afterwards
    concludes the platform ignored them.
    """

    value: str
    label: str
    effect: str


@dataclass(frozen=True, slots=True)
class Question:
    """One thing a rule asks of its population, and where the answers go.

    A rule can ask more than one. Rules 24 and 26 state two consequences in a
    single sentence - "If Article 50 applies, the input VAT may not be
    deducted. If the nature of the purchases is not reflected in sales... raise
    an observation" - and those are two different questions of the same
    declarations, with different answers and different outcomes. Collapsing
    them into one would make an auditor settle both with a single button.
    """

    #: The handle its readings are stored under.
    key: str
    #: What this question asks, in a clause. Shown above its own set of rows.
    asking: str
    #: Which rows it is put to, or None where the question has a service of its
    #: own - rule 22's deposits carry accounts and a regime the generic runner
    #: knows nothing about.
    population: Population | None
    #: The check that consumes the answers.
    feeds: str
    answers: tuple[Answer, ...]
    #: What an auditor may decide about a whole group of this question's rows.
    #:
    #: Declared here rather than on the screen that draws the buttons, and
    #: enforced where the decision is written, because which of them a rule
    #: offers is a property of the rule. Article 49 raises an observation and
    #: never disallows, so rule 16 offers no CONFIRM_FINDING - and a screen that
    #: knew this while the API did not would be a rule enforced by a button.
    decisions: tuple[GroupDecision, ...] = (
        GroupDecision.CONFIRM_FINDING,
        GroupDecision.REQUEST_INFORMATION,
        GroupDecision.DISREGARD,
    )
    #: What the taxpayer would have to send for this question to be answerable
    #: from a document rather than from a reading of a name.
    #:
    #: Declared here, by whoever wrote the question, for the same reason
    #: :attr:`app.rules.registry.RuleSpec.evidence_hints` is declared on the
    #: rules: it is a property of the question and not of any file. An auditor
    #: who cannot tell what account 311101 is for needs the ledger behind it,
    #: and that is true of every trial balance this platform will ever be
    #: given - so the ask control states it instead of opening a list of every
    #: document kind and leaving the auditor to work out which one.
    #:
    #: Never the document the question is already put to. Asking for the trial
    #: balance in order to read the trial balance is a request a taxpayer
    #: cannot act on, and this is what the auditor sends rather than what the
    #: platform read.
    #:
    #: Empty is allowed and means nothing is claimed. The picker then behaves
    #: as it always did, which is the correct answer for a question nobody has
    #: said what would settle: a suggestion made up here would be the invented
    #: basis rule 3 forbids, wearing a document's name.
    settled_by: tuple[DocumentKind, ...] = ()


@dataclass(frozen=True, slots=True)
class ReadingRule:
    """One rule an auditor knows by number, and the questions behind it.

    The rule half is the schedule's row, held rather than copied, so a screen
    cannot drift from the document it claims to be quoting. The rest is what
    this platform does with it.
    """

    #: The schedule's own row: the number, the text, the action, the articles.
    row: rule_schedule.ScheduleRow
    #: What the platform calls the check. Ours, not the schedule's.
    title: str
    questions: tuple[Question, ...]
    #: What this rule covers beyond what the readings settle, said plainly.
    #: Empty where the reading is the whole rule.
    caveat: str = ""
    #: Which part of the file it is about - one of :data:`AREAS`.
    area: str = ""
    #: What it asks, in a plain clause, for a screen that lists the work rather
    #: than the schedule. Not a replacement for the title: the title is what a
    #: request and a letter call the check, and it stays what it was.
    heading: str = ""
    #: What the auditor is asked to do here and what it is for, in a sentence or
    #: two and without the schedule's vocabulary. The schedule's own words are
    #: still on the card, one click away; this is what is read first.
    summary: str = ""

    @property
    def number(self) -> str:
        return self.row.number

    @property
    def document(self) -> str:
        """What the schedule applies this rule to, in the schedule's own words.

        The column that tells two rules apart when their text does not. Rules
        24 and 26 state the same test and the same action character for
        character - "analyze whether the nature of imported purchases deducted
        in the VAT return is related to the taxpayer's business activity" - and
        differ only here: one is imports the border collected tax on, the other
        imports cleared with the tax deferred to the return. Two different
        populations and two different answers.

        It was transcribed from the start and read by nothing, so the screen
        showed the two rules as identical and an auditor reasonably concluded
        one of them was a duplicate to be deleted.
        """
        return self.row.document

    @property
    def instrument(self) -> str:
        return rule_schedule.INSTRUMENT if self.row.articles else ""

    @property
    def article(self) -> str:
        """The articles as one phrase, or nothing where the schedule names none."""
        if not self.row.articles:
            return ""
        if len(self.row.articles) == 1:
            return self.row.articles[0]
        numbers = [a.removeprefix("Article ") for a in self.row.articles]
        return f"Articles {' and '.join(numbers)}"

    @property
    def rule_text(self) -> str:
        return self.row.rule

    @property
    def action(self) -> str:
        return self.row.action

    @property
    def reference(self) -> str:
        """The citation as it appears on screen and in a letter."""
        return self.row.reference


_SETTLE = (
    Answer(
        "ENGAGES",
        "Worth looking at",
        "Joins the finding, with its value and the tax on it.",
    ),
    Answer(
        "NOT_ENGAGED",
        "Ordinary business input",
        "Counted as examined and clean, which is what makes the check's pass real.",
    ),
    Answer(
        "UNCLEAR",
        "Could not tell",
        "Counted neither way. The check reports it as something it could not classify.",
    ),
)

#: Rule 24's answers to the Article 50 question, said of a declaration whose
#: file states no VAT. The finding takes its value and no tax, because the file
#: gives none to take - and an answer promising "the tax on it" would be the
#: screen claiming a figure the finding will not carry.
_SETTLE_UNTAXED = (
    replace(
        _SETTLE[0],
        effect="Joins the finding, with its value. The file states no tax on it, so the finding claims none.",
    ),
    *_SETTLE[1:],
)

#: What an auditor can say about an imported line, and what each answer buys.
#:
#: No finding among them, and that is not an oversight: saying what goods were
#: settles no question about tax. It decides which comparison the line belongs
#: to, and the comparison is where a question is raised.
_GOODS = (
    Answer(
        "ENGAGES",
        "Goods of a kind the books should show",
        "Placed under its kind, and counted into the comparison that reads that kind.",
    ),
    Answer(
        "NOT_ENGAGED",
        "Not goods - freight, duty or a service",
        "Left out of the goods comparisons, which is what stops it moving a figure it is not part of.",
    ),
    Answer(
        "UNCLEAR",
        "Could not tell",
        "Counted into no kind, and reported as value the comparison could not place.",
    ),
)


_COHERENT = (
    Answer(
        "ENGAGES",
        "Ask the taxpayer about it",
        "Joins the observation, with its value. Nothing is disallowed by this.",
    ),
    Answer(
        "NOT_ENGAGED",
        "Fits what they sell",
        "Counted as examined and coherent, which is what makes the check's pass real.",
    ),
    Answer(
        "UNCLEAR",
        "Could not tell",
        "Counted neither way. The check reports it as something it could not place.",
    ),
)

#: What an auditor says about one payer, and what it does.
#:
#: Worded without the compound noun for the other side of a transaction: the
#: neutrality guard matches substrings, and that word ends in one of the terms
#: it bans - a term on the list because a register full of gifts and parties is
#: what proved a keyword list had been tuned to one file. Loosening a guard to
#: admit one word costs more than choosing another word.
#:
#: The three labels every reading question uses, and not the match states. Those
#: are what the tracing found - the machine's axis, like the exclusion a deposit
#: was filed under - and putting them here would have made the auditor's answer
#: and the machine's answer one thing. It would also have lost the third: every
#: question on this platform has to offer a way to say it could not be told,
#: because a vocabulary that cannot express doubt reports a false pass.
_TRACED = (
    Answer(
        "ENGAGES",
        "Ask the taxpayer about it",
        "Joins the observation, with the receipts from this name under it. Nothing is assessed "
        "by this: a receipt nobody can trace is as likely to be financing or a refund as a sale.",
    ),
    Answer(
        "NOT_ENGAGED",
        "Traced to a customer",
        "Counted as examined and traced. The two figures are shown side by side and never "
        "netted: one receipt settles several invoices, and one invoice is paid in instalments.",
    ),
    Answer(
        "UNCLEAR",
        "Could not tell",
        "Counted neither way. A customer resembling the name is not the same customer, and the "
        "statement naming nobody is not a receipt that failed to trace.",
    ),
)

_DEPOSITS = (
    Answer(
        "ENGAGES",
        "Payment for a supply",
        "Stays in the comparison against declared sales.",
    ),
    Answer(
        "NOT_ENGAGED",
        "Not a supply",
        "Comes out of the comparison, under what it was read as.",
    ),
    Answer(
        "UNCLEAR",
        "Could not tell",
        "Neither compared nor excluded. It becomes the width of the band the bridge reports.",
    ),
)

#: What rule 16 asks and what it cannot. Said on the card rather than left for
#: an auditor to discover: the schedule states three tests in one sentence and
#: only one of them is a reading.
_RATIO_CAVEAT = (
    "The reading covers the first of the rule's three tests - whether a purchase is the kind "
    "of thing this business would buy. The ratio against prior or comparable periods needs a "
    "second period on the case, and the proportion against the level of sales is arithmetic "
    "the engine does without asking anybody. Neither is settled here."
)

#: Why rules 24 and 26 are two cards and what decides which declaration is on
#: which. The file states a VAT figure or it does not; nothing here judges what
#: the goods were.
_REGIME_CAVEAT = (
    "Which declarations are under this regime is read from whether the border collected tax on "
    "them, which is a figure the file states. A declaration stating no VAT figure at all is "
    "under neither regime - the file has not said - and appears on neither card rather than "
    "being folded into the larger one. It is asked the same questions on a card of its own."
)


#: What an auditor says about a proposed role, and what each answer buys.
#:
#: Three, like every other reading question, and they mean here what they mean
#: everywhere: this is right, this is not, and I could not tell. What is absent is
#: a fourth meaning "right but I am unsure", because a confidence is not something
#: an auditor can act on - either the accounts are summed from this one or they
#: are not.
#:
#: Correcting a role is not one of these. It is not an answer to the question the
#: model was asked; it is a different answer to the question the chart asks, and it
#: arrives as the auditor naming the role themselves. Rejecting is what an auditor
#: does when they do not yet know which role is right, and it leaves the account
#: where an unclassified account belongs - visible, counted, and read by nothing.
_CLASSIFIED = (
    Answer(
        "ENGAGES",
        "Yes - the account is for this",
        "The role is confirmed, and every comparison reading that role sums this account.",
    ),
    Answer(
        "NOT_ENGAGED",
        "No - it is for something else",
        "The proposal is rejected and the account goes back to unclassified, where it is counted "
        "as an account nothing was summed from rather than quietly left out.",
    ),
    Answer(
        "UNCLEAR",
        "Could not tell",
        "Counted as an account nobody could place. Every figure taken from the books reports how "
        "much of them sat here, which is what stops a partial classification reading as a whole one.",
    ),
)


@dataclass(frozen=True, slots=True)
class ReadingCard:
    """Something the Readings tab asks that is not one of the schedule's rules.

    Two cards. What each account in a trial balance is for, and the imports
    whose declarations state no VAT figure. Neither is a rule and neither may
    be dressed as one - the schedule has twenty-seven rules, a twenty-eighth
    would be a rule the approved document does not contain, and
    :class:`ReadingRule` holds its schedule row precisely so a screen cannot
    quote a rule that was written here instead of there.

    The first is the question five rules stand behind. They read the books by
    the role an auditor confirmed each account as, so until it is answered all
    five decline - correctly, and to nobody's benefit. So it sits beside them,
    in the same grammar, and says in its own words what it is for rather than
    borrowing a citation it does not have.

    The second asks two rules' questions of rows neither rule can take. Rules
    24 and 26 split imports by what the border did with the VAT, and a
    declaration stating no VAT figure fits neither; the questions themselves do
    not turn on that figure. It cites what both rules cite, because both cite
    the same articles - see :attr:`stands_for`.
    """

    #: What its readings and its groups are filed under. Not a rule number, and
    #: deliberately not shaped like one.
    code: str
    title: str
    #: The document it is put to, in the words the schedule's own column uses.
    document: str
    #: What this card is for, in our words. Never presented as a rule's text:
    #: the field it lands in is the same one, and the absence of an article
    #: beside it is what says who wrote it.
    purpose: str
    #: What an auditor does with it.
    action: str
    questions: tuple[Question, ...]
    caveat: str = ""
    #: The schedule's rows whose questions this card asks, where it asks a
    #: rule's questions of rows the rule itself cannot take. Empty on a card
    #: that asks something no rule does.
    #:
    #: What the card cites comes from here and only where every row agrees.
    #: Rules 24 and 26 name the same two articles, so a declaration that could
    #: be under either is under those articles whichever it is - and if the
    #: schedule ever gave them different ones, the card would cite neither
    #: rather than choose.
    stands_for: tuple[rule_schedule.ScheduleRow, ...] = ()
    #: As on :class:`ReadingRule`.
    area: str = ""
    heading: str = ""
    summary: str = ""

    @property
    def number(self) -> str:
        """The handle a route and a stored group use. A code, not a number."""
        return self.code

    @property
    def articles(self) -> tuple[str, ...]:
        """The articles every row this card stands for names, or none."""
        named = {row.articles for row in self.stands_for}
        return next(iter(named)) if len(named) == 1 else ()

    @property
    def instrument(self) -> str:
        """The schedule's instrument where the rows it stands for cite one, and
        otherwise none. What an account is for is not a question any article
        settles, and an issue is allowed to have no regulatory basis - it is not
        allowed to have one nobody wrote."""
        return rule_schedule.INSTRUMENT if self.articles else ""

    @property
    def article(self) -> str:
        articles = self.articles
        if not articles:
            return ""
        if len(articles) == 1:
            return articles[0]
        numbers = [a.removeprefix("Article ") for a in articles]
        return f"Articles {' and '.join(numbers)}"

    @property
    def rule_text(self) -> str:
        return self.purpose


@cache
def classification() -> ReadingCard:
    """The trial balance card: what each account is for, before any rule reads it.

    Its answers come back as one of the taxonomy's roles because the taxonomy is
    what the question declares as its limbs - see
    :mod:`app.investigation.classification`. Which means the guarantee is the
    pipeline's rather than this card's: a role nobody declared was invented and is
    dropped before it is stored.
    """
    return ReadingCard(
        code=CLASSIFICATION_CODE,
        title="Trial balance readings and classification",
        document="Trial balance",
        purpose=(
            "A trial balance is a list of names and figures, and which of those names holds the "
            "revenue, which holds the tax and which holds what customers owe is not stated "
            "anywhere in it. There is no standard chart of accounts, the names are in whichever "
            "language the taxpayer keeps them in, and the resemblance between a name and its "
            "purpose is the thing that misleads - an account called Sales is sometimes a "
            "clearing account. So each account is read, and an auditor confirms what it is for "
            "before any figure is summed from it."
        ),
        action=(
            "Confirm or reject the proposed purpose for each group of accounts. Every comparison "
            "against the books reads the accounts an auditor confirmed, so a group left "
            "unconfirmed is a comparison that declines and says which accounts stopped it."
        ),
        questions=(
            Question(
                key=ACCOUNT_ROLE_QUESTION_KEY,
                asking="What the account is for",
                population=populations.LEDGER_ACCOUNTS,
                feeds=(
                    "Every comparison against the books: revenue and advances against the "
                    "return, the VAT control accounts, what customers were billed, the stock "
                    "released, and which accounts hold expenditure whose input tax may be "
                    "restricted or what the business gave away"
                ),
                # The entries, not the trial balance. A trial balance states a
                # name and two figures, and an account whose name does not say
                # what it holds is answered by what was posted to it - which is
                # the one document that settles it for any chart, in any
                # language, rather than for the charts we happen to have seen.
                settled_by=(DocumentKind.GENERAL_LEDGER,),
                answers=_CLASSIFIED,
                # Nothing to confirm as a finding and nothing to disregard. A
                # classification is not an allegation about the taxpayer - it is
                # what the platform has to know before it can make one - so the
                # two decisions a group offers are the two that mean something
                # here, and they are the card's own rather than the schedule's.
                decisions=(),
            ),
        ),
        area=BOOKS,
        heading="What each account is for",
        summary=(
            "The comparisons against the books read each account by what it is for, so they wait "
            "on this. Confirm a group of accounts in one go, or move an account to the group it "
            "belongs in."
        ),
    )


@cache
def rules() -> tuple[ReadingRule, ...]:
    """The rules that are settled by reading, in the schedule's own order.

    Every rule the platform can put to an auditor is here whether or not this
    case holds its population; :func:`view` is what says which of them this case
    can work. A rule dropped from the list because its document is missing would
    be a check nobody can see was not run, which is the false pass the whole
    engine is built to refuse.
    """
    restricted = Question(
        key=DEDUCTIBILITY_QUESTION_KEY,
        asking="Whether its input tax is restricted",
        population=populations.PURCHASES,
        feeds="PR-BLK-001, which raises the issue 'Purchases that may not be deductible'",
        answers=_SETTLE,
        # The invoice says what was bought. A register line's description is
        # what failed to settle it in the first place.
        settled_by=(DocumentKind.PURCHASE_INVOICE,),
    )
    coherent = Question(
        key=COHERENCE_QUESTION_KEY,
        asking="Whether it is what a business making these supplies would buy",
        population=populations.PURCHASES,
        feeds="An observation against Article 49, with the lines to put to the taxpayer",
        answers=_COHERENT,
        # Two, because the question is what the purchase was for and not only
        # what it was: an invoice names the goods, and the engagement they were
        # bought under is what connects them to a business that sells something
        # else.
        settled_by=(DocumentKind.PURCHASE_INVOICE, DocumentKind.CONTRACT),
        # No finding. The rule's own action is to raise an observation, and a
        # purchase that does not obviously relate to what a taxpayer sells has
        # an explanation more often than not - a new site, a line of business
        # not yet selling, a cost recharged to a related company. What the
        # auditor can do is ask, and the answer comes back through the ordinary
        # evidence route.
        decisions=(GroupDecision.REQUEST_INFORMATION, GroupDecision.DISREGARD),
    )

    goods = Question(
        key=GOODS_QUESTION_KEY,
        asking="What the goods were, so the books can be asked where they landed",
        population=None,
        feeds="The fixed-asset comparison on the Reconciliation tab, and the stock ones beside it",
        answers=_GOODS,
        settled_by=(DocumentKind.PURCHASE_INVOICE,),
        # No finding, because this answers nothing about tax. Machinery, raw
        # materials and goods for resale arrive through the same column and
        # belong against three different parts of the ledger; which one a line
        # belongs to is what the comparisons need, and a difference *there* is
        # where a question gets raised.
        decisions=(GroupDecision.REQUEST_INFORMATION, GroupDecision.DISREGARD),
    )

    def imported(population: populations.Population) -> tuple[Question, ...]:
        """The three questions put to a regime's declarations.

        Two because the rule states two: Article 50 blocks the input tax on
        what it reaches, and Article 49 raises an observation where the nature
        of the purchase is not reflected in the sales. One reading settling
        both would make an auditor answer two questions with one button.

        The third is not about tax at all. It asks what the goods *were*, which
        is the fact the comparisons against the books need and the file does
        not state: machinery, raw materials and stock arrive through the same
        column and belong against three different parts of the ledger. It has
        been an unsatisfiable precondition on `BOOKS_FIXED_ASSETS` since the
        catalogue was written, so that comparison has never run.
        """
        return (
            replace(
                restricted,
                population=population,
                feeds="IMP-BLK-001, the Article 50 finding on the imports",
            ),
            replace(coherent, population=population),
            replace(goods, population=population),
        )

    # Not put to the chart of accounts as well. It used to be, as a second
    # question on this card, and it was the same question asked twice of the
    # same names: the trial balance card already reads every account for what
    # it is for, and an account that holds restricted expenditure or what the
    # business gave away is placed there, under a group of its own, where the
    # auditor confirms it and asks the taxpayer about it. Two readings of one
    # account on two cards are two answers that can disagree, and an auditor
    # had no way to tell which one the case went on.

    return (
        ReadingRule(
            row=rule_schedule.row("15"),
            title="Expenditure whose input tax may be restricted",
            questions=(restricted,),
            area=PURCHASES,
            heading="Purchases whose VAT may not be deductible",
            summary=(
                "Some purchases carry VAT the taxpayer may not deduct. The reader sorted the "
                "purchase descriptions into piles by what was bought: agree with a pile, correct "
                "it, or ask the taxpayer."
            ),
        ),
        ReadingRule(
            row=rule_schedule.row("16"),
            title="Purchases against what the taxpayer actually sells",
            questions=(coherent,),
            caveat=_RATIO_CAVEAT,
            area=PURCHASES,
            heading="Purchases that fit what the business sells",
            summary=(
                "Whether what the taxpayer buys makes sense for what it sells. Nothing here is "
                "disallowed: a pile that does not fit is put to the taxpayer as a question."
            ),
        ),
        ReadingRule(
            row=rule_schedule.row("22"),
            title="Bank deposits compared with declared sales",
            questions=(
                Question(
                    key=RECEIPT_QUESTION_KEY,
                    asking="Whether it is payment for a supply the taxpayer made",
                    population=None,
                    feeds="The deposits-against-sales bridge on the Reconciliation tab",
                    answers=_DEPOSITS,
                    # What the money was for. The statement is what is being
                    # read and names only a payer and an amount.
                    settled_by=(DocumentKind.SALES_INVOICE,),
                ),
                # The second question, and it is a question under rule 22 rather
                # than a rule of its own because the schedule has twenty-seven
                # rules and all twenty-seven numbers are taken. A twenty-eighth
                # would be a rule the approved document does not contain.
                #
                # Being a question also buys the sequencing for nothing: it is
                # put only to what the first question left in, so an owner's
                # funding never reaches it and a transfer resting on the word
                # "internal" does.
                Question(
                    key=COUNTERPARTY_QUESTION_KEY,
                    asking="Whether a receipt left in the comparison can be traced to a customer",
                    population=None,
                    feeds=(
                        "An observation naming the payers the sales register does not know, with "
                        "the receipts from each under it"
                    ),
                    answers=_TRACED,
                    settled_by=(DocumentKind.SALES_INVOICE, DocumentKind.CONTRACT),
                    # No finding. A receipt from a customer the register does not
                    # know needs an explanation, and the explanation is as often
                    # financing, a refund or a reimbursement as it is a sale
                    # nobody declared.
                    decisions=(GroupDecision.REQUEST_INFORMATION, GroupDecision.DISREGARD),
                ),
            ),
            area=BANK,
            heading="Deposits that are payment for a sale",
            summary=(
                "Which deposits are payment for something the taxpayer sold. Those stay in the "
                "comparison with declared sales; transfers, loans and refunds come out of it, and "
                "a payer nobody can trace is put to the taxpayer."
            ),
        ),
        ReadingRule(
            row=rule_schedule.row("24"),
            title="Imports the border taxed, against the business activity",
            questions=imported(populations.IMPORTS_VAT_PAID),
            caveat=_REGIME_CAVEAT,
            area=IMPORTS,
            heading="Imports the border taxed",
            summary=(
                "Declarations on which customs collected VAT, asked what the purchases are asked: "
                "whether the input tax is restricted, whether the goods fit what the business "
                "sells, and what kind of goods they were."
            ),
        ),
        ReadingRule(
            row=rule_schedule.row("26"),
            title="Imports cleared with the tax deferred, against the business activity",
            questions=imported(populations.IMPORTS_VAT_DEFERRED),
            caveat=_REGIME_CAVEAT,
            area=IMPORTS,
            heading="Imports cleared with the tax deferred",
            summary=(
                "Declarations whose VAT was deferred to the return, asked the same three questions "
                "as the imports the border taxed."
            ),
        ),
    )


#: What the card for imports stating no VAT figure is filed under. A code, for
#: the reason :data:`CLASSIFICATION_CODE` is one.
UNSTATED_IMPORTS_CODE = "IMP-UNSTATED"


@cache
def unstated_imports() -> ReadingCard:
    """Rules 24 and 26's questions, put to the declarations neither can take.

    Which of the two rules a declaration is under is read from the VAT figure
    its file states, and an extract carrying the value and the description and
    no tax column states none - so every one of its declarations fell under
    neither, both cards said they had nothing to read, and the Article 50
    finding and the fixed-asset comparison, which read every declaration, went
    on waiting for readings that no card asked for.

    The questions are taken from rule 24's card rather than written again, so
    the two cannot drift: what the goods are, whether Article 50 reaches them
    and whether they fit what the taxpayer sells, each read from the
    description and none of them turning on what the border did with the tax.
    """
    paid, deferred = rule_schedule.row("24"), rule_schedule.row("26")
    regime = next(rule for rule in rules() if rule.number == paid.number)
    return ReadingCard(
        code=UNSTATED_IMPORTS_CODE,
        title="Imports whose VAT the file does not state, against the business activity",
        document="Import declarations that state no VAT figure, which neither rule 24 nor rule 26 can take",
        purpose=(
            "Rules 24 and 26 put the same questions to imports, one card for each way the border "
            "dealt with the VAT, and which card a declaration belongs on is read from the VAT "
            "figure its file states. These declarations state none, so neither rule can take "
            "them. None of the questions turns on that figure. All three are read from the "
            "description: whether Article 50 reaches the goods, whether they fit what the "
            "taxpayer sells, and what kind of goods they are. So they are asked here rather than "
            "not at all."
        ),
        # The schedule's own words where both rules state the same action, as
        # they do; ours only if the schedule ever gives them different ones.
        action=(
            paid.action
            if paid.action == deferred.action
            else "Settle each group as rules 24 and 26 would, and raise what either would raise."
        ),
        questions=tuple(
            replace(
                question,
                population=populations.IMPORTS_VAT_UNSTATED,
                answers=_SETTLE_UNTAXED if question.answers == _SETTLE else question.answers,
            )
            for question in regime.questions
        ),
        caveat=(
            "The file states no VAT on these declarations, so a restricted reading joins the "
            "Article 50 finding with the customs value and no tax figure: whether VAT was paid at "
            "the border, deferred to the return or claimed is not something this file says. An "
            "extract with the VAT column places each declaration under rule 24 or rule 26."
        ),
        stands_for=(paid, deferred),
        area=IMPORTS,
        heading="Imports whose VAT the file does not state",
        summary=(
            "These declarations state no VAT figure, so neither import rule can take them. Their "
            "three questions are asked here instead."
        ),
    )


def cards() -> tuple[ReadingRule | ReadingCard, ...]:
    """Everything the Readings tab asks: the schedule's rules, then the two cards.

    One list for every place that looks a card up by its handle or counts what
    it waits on. It was written out in five of them, and a card added to the
    tab and to none of those would draw its questions and refuse to read them.
    """
    return (*rules(), classification(), unstated_imports())


def rules_for(key: str) -> tuple[ReadingRule, ...]:
    """Every rule that asks this question.

    More than one can. Rules 15 and 24 both ask whether input tax is
    restricted, of different populations, and a reading of a wording that
    appears in both answers it once - which is the point of filing readings by
    question rather than by rule.
    """
    return tuple(rule for rule in rules() if any(q.key == key for q in rule.questions))


def rule_for(key: str) -> ReadingRule | None:
    """The first rule that asks this question, or nothing where none does."""
    found = rules_for(key)
    return found[0] if found else None


def question_for(key: str) -> Question | None:
    """One question by its key, whichever rule asks it first."""
    for rule in rules():
        for question in rule.questions:
            if question.key == key:
                return question
    return None


def what_was_trusted(rested_on: Iterable[object]) -> tuple[str, ...]:
    """What a check rested on that nobody settled, in sentences.

    The one bridge between what the engine recorded and what an auditor reads.
    The engine is under :mod:`app.rules` and carries a question's *key*, because
    the words a question is asked with live here - in the schedule's own
    vocabulary, revised whenever a question is sharpened - and a second copy in
    that layer would drift from this one the first time it was.

    Takes either shape, because both reach it: the engines hand over
    :class:`~app.rules.unsettled.Trusted` objects on a live run, and a stored
    round hands over the JSON they were written as. A row this version cannot
    read is passed over rather than failing the page that asked what the round
    found, and a question it does not know is described without being named -
    thinner, and still true.
    """
    said: list[str] = []
    for raw in rested_on:
        took = raw if isinstance(raw, unsettled.Trusted) else unsettled.Trusted.from_json(raw)
        if took is None:
            continue
        question = question_for(took.question) if took.question else None
        said.append(unsettled.says(took, question.asking if question is not None else ""))
    return tuple(said)


__all__ = [
    "Answer",
    "Question",
    "ReadingCard",
    "ReadingRule",
    "AREAS",
    "BANK",
    "BOOKS",
    "IMPORTS",
    "PURCHASES",
    "SCHEDULE",
    "UNSTATED_IMPORTS_CODE",
    "cards",
    "question_for",
    "rule_for",
    "rules",
    "rules_for",
    "unstated_imports",
    "what_was_trusted",
]


async def view(session, case_id) -> list:
    """The five rules with this case's counts, and why one cannot be worked.

    The classification card is not among them - see :func:`classification_view`.
    It is not a rule and must not be drawn as one: the schedule has twenty-seven
    rules, and a card presented among them acquires a rule number in every place
    that cites one.

    Model-free by construction: it reads what is stored and asks nothing.

    **The counts are the services' own.** How many decisions are outstanding is
    ``pending()``, the same function the tab badge and the section chip call,
    rather than a third tally computed here from the rows. Recomputing it
    looked harmless and is not: rule 22 has a rule this screen could not have
    guessed - a deposit reading that names an account nobody has established is
    outstanding even though the reading itself is agreed, which is how a screen
    once said "All settled" over five such accounts and three hundred and
    sixty-eight million riyals. Numbers that disagree across screens are worse
    than a number nobody shows.

    A rule whose population is not on the case is shown, not hidden, and says
    which document would buy it. "No import declarations are attached" is
    something an auditor can act on; a rule quietly absent is a coverage claim
    nobody can check.
    """
    return await _cards(session, case_id, rules())


async def unstated_imports_view(session, case_id):
    """The card for imports stating no VAT figure, where this case holds any. None otherwise.

    Drawn only where it has something to ask, unlike the rules. A rule hidden
    for want of its document is a check nobody can see was not run; this card
    is not a check, and rules 24 and 26 already say on their own faces where a
    declaration stating no VAT figure has gone. On a case with none it would be
    a third empty card about imports.
    """
    # Asked of the rows first, which is one query on a case with no customs
    # file at all - and that is most cases. Drawing the card to find it empty
    # would build its three questions, one of them from the whole sales register.
    if not await populations.rows_of(session, case_id, populations.IMPORTS_VAT_UNSTATED):
        return None
    found = (await _cards(session, case_id, (unstated_imports(),)))[0]
    return found if any(question.available for question in found.questions) else None


async def classification_view(session, case_id):
    """The trial balance card, with this case's counts. One card, not a list.

    Drawn by the same code as the rules and returned apart from them, which is
    the arrangement the whole card rests on: it is worked exactly as they are, and
    it is not one of them.
    """
    return (await _cards(session, case_id, (classification(),)))[0]


async def outstanding(session, case_id) -> int:
    """Every decision this case's readings are waiting on, as one number.

    What the Readings section is for, counted across all of it. It used to be
    two of its queues added together - the purchase descriptions and the bank
    deposits - which was right when those were the only two panels and wrong
    the moment rule 16, the two import regimes and the chart of accounts joined
    them. A badge reading 4 over 4 purchase descriptions and 118 unclassified
    accounts is not a small error: it is the false pass this engine exists to
    refuse, arriving as a reassurance.

    Counted through :func:`outstanding_for`, which is the same routing the cards
    go through, so the number beside the section and the numbers inside it
    cannot disagree.

    Deduplicated by question and population together. Neither is an identity on
    its own - rules 15, 24 and 26 ask one question of the purchase register and
    of two different import regimes, and rules 15 and 16 ask two questions of
    the same register - so a queue counted by either alone would be counted
    once where it is three, or twice where it is one.
    """
    from . import import_suppliers

    seen: set[tuple[str, str]] = set()
    total = 0
    for rule in cards():
        for question in rule.questions:
            key = (question.key, question.population.key if question.population else "")
            if key in seen:
                continue
            seen.add(key)
            total += await outstanding_for(session, case_id, question)
    # The suppliers the import matching waits on, settled on the same tab. Not
    # a card of the schedule's, and counted by their own service - the same
    # count the pre-round list takes, so the two cannot disagree.
    return total + await import_suppliers.pending(session, case_id)


async def outstanding_for(session, case_id, question) -> int:
    """How many decisions one question is waiting on, whichever way it counts.

    Public because the pre-flight that tells an auditor what is still pending
    before a round has to count the same queues the tabs count, and the warning
    below is exactly why it may not count them its own way.

    The single place the three counting regimes are chosen between. Rule 22's
    deposits and its counterparties each keep a count of their own - a deposit
    reading that names an account nobody has established is outstanding even
    though the reading itself is agreed, which no generic tally would know -
    and everything else goes through the reading service. A second copy of this
    branch is how two screens come to report different numbers for one queue.
    """
    from . import counterparty, reading_service, receipts_service

    if question.key == COUNTERPARTY_QUESTION_KEY:
        return await counterparty.pending(session, case_id)
    if question.population is None:
        return await receipts_service.pending(session, case_id)
    # A count reads the stored answers by the question's label and nothing
    # else, so rule 16's question is taken bare here. Built for the case it
    # loads the whole sales register, and a count is taken of every population
    # it is put to, on every screen that shows a badge.
    if question.key == COHERENCE_QUESTION_KEY:
        from . import coherence

        criteria = coherence.COHERENCE_QUESTION
    else:
        criteria = await criteria_for(session, case_id, question.key)
    return await reading_service.pending(session, case_id, criteria, question.population)


async def _cards(session, case_id, cards) -> list:
    """Whatever was asked for, with the counts each of its questions carries."""
    from . import counterparty, reading_service, receipts_service
    from . import schemas as S

    found = []
    for rule in cards:
        asked = []
        for question in rule.questions:
            if question.key == COUNTERPARTY_QUESTION_KEY:
                # Its population is derived from what the first question left
                # in, not read from a document, so it has no wordings and its
                # own count. Routed by key rather than by "has no population",
                # which both of rule 22's questions answer the same way.
                traced = await counterparty.view(session, case_id)
                held = {"wordings": [{"key": row.key} for row in traced.traced]}
                waiting = await outstanding_for(session, case_id, question)
                absent = traced.reason or "No bank statement is attached to this case."
            elif question.population is None:
                # A question with a service of its own. Rule 22's deposits
                # carry accounts and a regime the generic runner knows nothing
                # about, so it keeps its own view and its own count.
                held = await receipts_service.view(session, case_id)
                waiting = await outstanding_for(session, case_id, question)
                absent = "No bank statement is attached to this case."
            else:
                criteria = await criteria_for(session, case_id, question.key)
                held = await reading_service.view(session, case_id, criteria, question.population)
                waiting = await outstanding_for(session, case_id, question)
                # Asked of the rows only where there are none to read. The
                # document can be attached and still hold nothing this question
                # is put to, and that is a different thing to tell an auditor.
                absent = (
                    ""
                    if held.get("wordings")
                    else await populations.why_empty(session, case_id, question.population)
                )
            wordings = held.get("wordings") or []
            asked.append(
                S.ReadingQuestionOut(
                    key=question.key,
                    asking=question.asking,
                    feeds=question.feeds,
                    population=(
                        question.population.label
                        if question.population is not None
                        else _bank_population(question.key)
                    ),
                    population_key=question.population.key if question.population is not None else "",
                    # The same test the routes use. A question with no
                    # population is one the generic reading service cannot run,
                    # because what it would run over is not a population of rows
                    # it knows how to fetch.
                    read_elsewhere=question.population is None,
                    available=bool(wordings),
                    unavailable_reason="" if wordings else absent,
                    awaiting=waiting,
                    settled=sum(1 for row in wordings if row.get("confirmed")),
                    answers=[
                        S.ReadingAnswer(value=a.value, label=a.label, effect=a.effect)
                        for a in question.answers
                    ],
                    settled_by=_settles(question.settled_by),
                )
            )
        found.append(
            S.ReadingRuleOut(
                number=rule.number,
                numbered=isinstance(rule, ReadingRule),
                title=rule.title,
                document=rule.document,
                instrument=rule.instrument,
                article=rule.article,
                rule_text=rule.rule_text,
                action=rule.action,
                caveat=rule.caveat,
                area=rule.area,
                heading=rule.heading or rule.title,
                summary=rule.summary,
                settled_by=_settles(
                    tuple(kind for question in rule.questions for kind in question.settled_by)
                ),
                questions=asked,
            )
        )
    return found


def _settles(kinds: Iterable[DocumentKind]) -> list[S.DocumentKindOption]:
    """The declared documents, in the labels the rest of the platform uses.

    Ordered as declared and de-duplicated, because a rule asking three
    questions of one population names the same invoice three times and a
    request listing it three times reads as though nobody checked.
    """
    from . import schemas as S  # noqa: PLC0415

    return [
        S.DocumentKindOption(value=kind, label=DOCUMENT_KIND_LABELS[kind]) for kind in dict.fromkeys(kinds)
    ]


def _bank_population(key: str) -> str:
    """What a bank-side question is put to, in words.

    Two questions of one statement, and they are not put to the same thing: the
    first reads every credit's narrative, the second is put only to the credits
    the first one left unexplained.
    """
    if key == COUNTERPARTY_QUESTION_KEY:
        return "Bank credits the deposit readings left in the comparison"
    return "Bank statement credit descriptions"


async def criteria_for(session, case_id, key: str):
    """The criteria a question key stands for, as this case asks it.

    Rule 16's needs the case's own sales to compare purchases against, so it is
    built per case rather than held as a constant. The rest are constants.

    One lookup for every surface that reads a question: the tabs' counts, the
    question and group routes, and the assistant's tool. There were four, each
    a chain of conditions ending in rule 15's criteria for any key it did not
    name - and the imported-goods question was named in one of them, so its
    card counted, grouped and answered rule 15's readings everywhere else. A
    key nothing declares is now an error rather than somebody else's question.
    """
    if key == COHERENCE_QUESTION_KEY:
        from . import coherence

        return await coherence.asked_of(session, case_id)
    return fixed_criteria(key)


def fixed_criteria(key: str):
    """The criteria for a question that is the same on every case."""
    from . import classification, deductibility, goods

    fixed = {
        DEDUCTIBILITY_QUESTION_KEY: deductibility.DEDUCTIBILITY_QUESTION,
        GOODS_QUESTION_KEY: goods.GOODS_QUESTION,
        ACCOUNT_ROLE_QUESTION_KEY: classification.ACCOUNT_ROLE_QUESTION,
    }
    found = fixed.get(key)
    if found is None:
        raise LookupError(f"No reading question is declared under {key!r}.")
    return found
