"""The question, drafted before the auditor writes it.

Pressing "Ask the taxpayer" used to open an empty box. On a case with forty
issues that is forty requests composed from nothing, each one a fresh chance to
write a sentence a taxpayer cannot act on - while the panel directly above it
was already showing the headline, a worked example, what would resolve the
matter and which document would answer it. The material was on screen and the
box was blank.

So the box opens filled, and the auditor edits rather than composes.

**Structure here, prose in the model, and the model may not add facts.** The
shape of an evidence request is deterministic: what was looked at, how many rows
it reached, what is being asked for, which document carries it. That is composed
below, from the rulebook's own remediation text where the check has one. Whether
it reads like a letter is not deterministic, and a model rewrites it where one is
reachable - but only rewrites it. A figure in the polished version that was not
in the draft is rejected and the draft stands, because this text goes to a
taxpayer and a fabricated number in a request for evidence is the worst thing
this platform could produce.

**A surface with no rulebook text still fills the box.** A reconciliation that
would not close and a reading awaiting agreement have no remediation written for
them, and leaving those empty would mean the feature worked on the screen that
prompted it and nowhere else. They get an opener naming what is on screen, which
is a starting sentence rather than a finished request - and it says so by being
plainly thinner, rather than by pretending the platform knows more than it does.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from ..domain.documents import DOCUMENT_KIND_LABELS, DocumentKind
from .correspondence import without_rule_references
from .schemas import AskKind

#: Where the words came from, carried back to the caller and onto the record.
#:
#: An auditor reading a drafted sentence deserves to know whether the platform
#: built it from the rule that raised the issue or from the title of whatever
#: was on screen. The two are worth different amounts of trust, and a draft that
#: does not say which is one an auditor either over-trusts or stops reading.
RULE_TEXT = "the check's own remediation"
SUBJECT_ONLY = "the subject on screen"


@dataclass(frozen=True, slots=True)
class Material:
    """What the screen knows about the thing being asked about.

    Every field optional but ``subject``, because the six surfaces that carry an
    ask control know different amounts: a validation issue has all of it, a
    reconciliation has a label and a gap, a reading has a wording. A draft is
    composed from whatever arrived rather than refused for what did not.
    """

    subject: str
    ask_kind: AskKind = AskKind.INFORMATION
    #: The rulebook's own words on what would settle it. Auditor-facing, and
    #: quoted rather than rewritten - see `_asked_for`.
    remediation: str = ""
    #: Rows the finding reached. Named in the request so the taxpayer knows the
    #: size of what is being asked about rather than inferring it from a tone.
    count: int = 0
    #: The records this is about, as the file itself names them: an invoice
    #: number from a register, an account code and name from a chart.
    #:
    #: The thing a taxpayer needs most and the thing the draft did not say. A
    #: request reading "Revenue in the books. This affects 4 transactions.
    #: Please explain the position" asks somebody to go and find out what it is
    #: about before they can start, and on a letter carrying eleven of these
    #: that is eleven searches through their own records to answer questions
    #: they could have answered from the sentence.
    #:
    #: Carried verbatim and never composed here. These are the file's own
    #: identifiers, which is what makes them worth sending: an account the
    #: platform renamed is one the taxpayer cannot look up.
    references: tuple[str, ...] = ()
    document_kind: DocumentKind | None = None
    #: What the check itself says would answer this, where it says anything.
    #:
    #: Declared by whoever wrote the check - `RuleSpec.evidence_hints` on the
    #: rules, `Question.settled_by` on the readings - and carried here rather
    #: than worked out, because which document answers a question is a property
    #: of the question. The auditor used to supply it from a list of every
    #: document kind the platform knows, on a request the platform could
    #: already name the document for.
    #:
    #: Empty means nothing was declared, and nothing is then claimed. A
    #: document guessed here from the subject's words would be the invented
    #: basis rule 3 forbids, in a letter sent under a statutory process.
    settled_by: tuple[DocumentKind, ...] = ()
    #: True where what the finding rested on is a reading nobody has settled -
    #: what the file's own words were taken to mean, rather than a figure.
    #:
    #: It changes what is being asked for, which is why it is here rather than
    #: left to the auditor to type. A finding on a settled basis asks the
    #: taxpayer to explain a position; this one asks them what the transactions
    #: were for, because that is the thing nothing on the file established.
    unsettled: bool = False
    #: The provision this is asked under, as the platform records it -
    #: "Implementing Regulations, Article 50(1)(b)". Empty where none is.
    #:
    #: What the request cites, and the only thing it cites. The screen used to
    #: send the rule's own heading as the subject, so a request reached the
    #: taxpayer as "Under Rule 15 - Expenditure whose input tax may be
    #: restricted": a line of the audit's working schedule, which they cannot
    #: look up, in place of the article of the law, which they can.
    article: str = ""


@dataclass(frozen=True, slots=True)
class Draft:
    """One drafted request line, and where its words came from."""

    question: str
    basis: str
    #: True where nothing but the subject was available, so the caller can say
    #: it is an opener rather than presenting it as the platform's own account.
    opener_only: bool = False


#: What to ask for where the records did not establish what the lines were for.
#:
#: In a taxpayer's language and in nobody else's. The platform's own account of
#: this is that a reading was taken and not settled, and that sentence is for
#: the auditor's screen: a taxpayer asked about "a reading nobody confirmed"
#: cannot act on it, and a letter under a statutory process that talks about the
#: engine's internals is a letter about the wrong thing. What they can answer is
#: what the transactions were for, which is exactly what was not established.
_NATURE_NOT_ESTABLISHED = (
    "The descriptions held for these do not establish what they were for, so please describe the "
    "nature and business purpose of each"
)


#: The leading clause of a remediation, which is the part naming what to get.
#:
#: Remediation is written for an auditor and often carries the consequence too -
#: "Obtain the supplier's tax invoice showing a valid VAT registration number.
#: If none exists, the input VAT has to be disallowed". The second sentence is a
#: decision the auditor makes and not something to put to a taxpayer, so the
#: draft takes the first and leaves the rest. Split on the sentence and not on a
#: word list: the vocabulary of a remediation belongs to whoever wrote the rule,
#: and a list of verbs here would be a closed vocabulary about content, which is
#: the thing this engine is not allowed to have.
_FIRST_SENTENCE = re.compile(r"^(.*?[.!?])(?:\s|$)")

#: An imperative addressed to the auditor, made into one addressed to nobody.
#:
#: "Obtain the supplier's tax invoice" is the auditor's action; the taxpayer's
#: half of it is providing the same thing. Only the leading verb is touched and
#: only where it is the recognised one, so a remediation phrased any other way
#: is carried through unchanged rather than mangled into something that reads as
#: though the platform understood it.
_AUDITOR_IMPERATIVE = re.compile(r"^(obtain|request|secure)\s+", re.IGNORECASE)


def _first_sentence(text: str) -> str:
    cleaned = " ".join(text.split())
    match = _FIRST_SENTENCE.match(cleaned)
    return (match.group(1) if match else cleaned).strip()


def _asked_for(remediation: str) -> str:
    """What the rule says would settle it, as a thing to ask for.

    Deliberately shallow. The remediation's own words carry through; all this
    does is take the sentence that names the artefact and drop an imperative
    that was addressed to the auditor. Anything cleverer would be this module
    deciding what a rule meant, which is the rule author's to say.
    """
    lead = _first_sentence(remediation)
    if not lead:
        return ""
    lead = _AUDITOR_IMPERATIVE.sub("", lead).strip()
    # Lower-cased on the first letter only where that letter starts an ordinary
    # word. "SAR", "VAT" and a supplier's name are not sentence case, and a
    # blanket .lower() over the whole clause turned "SAR 399.53 of input VAT"
    # into "sar 399.53 of input vat" - which reads as though the platform does
    # not know what a currency is, in a letter to a taxpayer.
    if lead[:2].isalpha() and not lead[:2].isupper():
        lead = lead[:1].lower() + lead[1:]
    return _trim(lead)


def _rows(count: int) -> str:
    if count <= 0:
        return ""
    return f"{count:,} transaction" + ("s" if count != 1 else "")


#: How many records a request names before it stops listing and says how many
#: more there are.
#:
#: Six, because this is a sentence in a letter rather than a schedule. Twenty
#: invoice numbers in a line of prose is a line nobody reads to the end, and the
#: one after it is the question. What stops the cut being a lie is that the
#: total is stated beside the names: a taxpayer told "including six of these,
#: and 72 others" knows exactly what they have not been shown, and the full set
#: is on the screen the auditor is looking at.
_NAMED = 6


def _listed(names: list[str]) -> str:
    """A, B and C. The last join is a word because a letter is read aloud."""
    if len(names) == 1:
        return names[0]
    return ", ".join(names[:-1]) + f" and {names[-1]}"


def _concerning(references: tuple[str, ...], count: int) -> str:
    """Which records this is about, named from the file's own identifiers.

    Deliberately says nothing about what kind of record they are. An invoice
    number, a general ledger account, a customs declaration and a bank line all
    arrive here as whatever the file called them, and a clause that announced
    "the accounts" would be wrong on four surfaces out of five - or would need
    this module to know which surface it was serving, which is the bias the
    engine is not allowed to have. "The records concerned" is true of all of
    them, and the identifiers themselves say what they are to the only reader
    who matters: the person who has the file open.
    """
    named = list(dict.fromkeys(cleaned for name in references if (cleaned := _trim(name))))
    if not named:
        return ""

    shown = named[:_NAMED]
    # The population is whatever is larger: what the finding said it reached, or
    # what it handed over. They disagree where the caller sent a sample without
    # a count, and taking the larger keeps "and N others" from understating.
    total = max(count, len(named))
    rest = total - len(shown)
    if rest > 0:
        others = f"{rest:,} other" + ("s" if rest != 1 else "")
        return f"The records concerned include {_listed(shown)}, and {others}"
    if len(shown) == 1:
        return f"The record concerned is {shown[0]}"
    return f"The records concerned are {_listed(shown)}"


def _documents(settled_by: tuple[DocumentKind, ...]) -> str:
    """The documents the check named, in the words the rest of the platform uses.

    The platform's own labels rather than a phrasing invented here. A taxpayer
    asked for the "General ledger" and an auditor reading "General ledger" on
    the Documents tab are looking at the same thing, and a letter that renamed
    it would be the one place on the platform where it is called something else.

    Listed after a colon rather than behind an article. "Provide the Trial
    Balance and the General ledger" needs this module to know which of the
    twenty-two labels take one and which read as a plural, which is a closed
    vocabulary about wording for no gain - the colon is correct for all of them.
    """
    named = list(dict.fromkeys(DOCUMENT_KIND_LABELS.get(kind, kind.value) for kind in settled_by))
    return _listed(named) if named else ""


def _trim(text: str) -> str:
    """One line, with no full stop left to double against the next clause."""
    cleaned = " ".join(str(text or "").split()).strip()
    while cleaned.endswith((".", " ")):
        cleaned = cleaned[:-1].rstrip()
    return cleaned


def compose(material: Material) -> Draft:
    """The request line, built from whatever the screen knew.

    Never empty and never a template with a hole in it: a draft that says less
    is a shorter sentence, not a sentence with a blank where a figure should be.

    The subject is carried verbatim rather than folded into a clause. It is
    already a sentence - the finding's own headline - and rewriting it to fit
    around "where..." meant lower-casing it, which is how "SAR 399.53 of input
    VAT" became "sar 399.53 of input vat" the first time this was written.
    """
    # Never a rule. Whatever the screen called the thing - its card heading, a
    # check's code - the taxpayer is told what it is about and which article it
    # falls under, and the platform's own numbering stays on the platform.
    subject = _trim(without_rule_references(material.subject))
    if not subject:
        return Draft(question="", basis=SUBJECT_ONLY, opener_only=True)
    article = _trim(material.article)
    if article:
        subject = f"{subject} ({article})"

    rows = _rows(material.count)
    wanted = _asked_for(without_rule_references(material.remediation))
    # Which records, as a sentence of its own rather than folded into another.
    # It is the part a taxpayer acts on first - they go and find these - and a
    # clause buried mid-sentence behind a count is one they read past.
    concerning = _concerning(material.references, material.count)
    names = f" {concerning}." if concerning else ""
    # What the check says would answer it. The auditor used to supply this from
    # a list of every document kind on a request the check had already named the
    # document for - so a letter went out saying "provide any supporting
    # documentation" while the rule behind it said "the general ledger".
    documents = _documents(material.settled_by)

    if material.ask_kind is AskKind.DOCUMENT:
        # The letter prints the document's own name as the heading above this,
        # so the line says what is wanted about it rather than naming it twice.
        scope = f"For the {rows} identified. " if rows else ""
        # Only where the check named more than one. With one, the letter's own
        # heading is that document and the line would say it twice; with two
        # there is no single heading that covers them, and the auditor reading
        # this box has no picker to tell them what is about to be requested.
        both = f" The documents needed are {documents}." if len(material.settled_by) > 1 else ""
        if material.unsettled:
            # The document and the account of it, because on this finding the
            # document alone does not settle the question: an invoice for the
            # same line describes it again in the same words that did not
            # establish what it was for the first time.
            tail = f" Specifically, {wanted}." if wanted else ""
            return Draft(
                question=f"{scope}{subject}.{names}{tail}{both} {_NATURE_NOT_ESTABLISHED}.",
                basis=RULE_TEXT if wanted else SUBJECT_ONLY,
            )
        if wanted:
            return Draft(question=f"{scope}{subject}.{names} Specifically, {wanted}.{both}", basis=RULE_TEXT)
        return Draft(
            question=f"{scope}{subject}.{names}{both}",
            basis=SUBJECT_ONLY,
            # Naming the records is the substance of a request, so one that
            # does is not an opener however little else the surface knew. So is
            # naming the documents: an auditor told which files to ask for has
            # been given the half of this they would otherwise have supplied.
            opener_only=not rows and not concerning and not documents,
        )

    # A question. The count is stated because it is the first thing a taxpayer
    # needs: a request about four rows and one about four thousand are answered
    # differently, and a letter that hides the difference gets answered as
    # though it were the smaller.
    affected = f" This affects {rows}." if rows else ""
    # Named where the check named them, and "any supporting documentation"
    # only where it did not. The vague half of that pair is what an auditor
    # was sending while the check behind it knew the answer.
    provide = f"the following: {documents}" if documents else "any supporting documentation"
    if material.unsettled:
        # Never an opener, whatever else the surface knew. What is being asked
        # for is established - the nature of the transactions - so a draft
        # presenting itself as a starting sentence would understate how finished
        # it is, and an auditor told to rewrite it would rewrite it into the
        # same request.
        return Draft(
            question=(f"{subject}.{affected}{names} {_NATURE_NOT_ESTABLISHED}, and provide {provide}."),
            basis=RULE_TEXT if wanted else SUBJECT_ONLY,
        )
    if wanted:
        # The rule's own words say what is wanted; the documents say what it is
        # wanted from. Kept as two clauses rather than folded together, because
        # a remediation already naming a document would otherwise read as
        # though the platform had asked for it twice in one breath.
        also = f" The documents needed are {documents}." if documents else ""
        return Draft(
            question=(f"{subject}.{affected}{names} Please provide {wanted}, or explain the position.{also}"),
            basis=RULE_TEXT,
        )
    return Draft(
        question=f"{subject}.{affected}{names} Please explain the position and provide {provide}.",
        basis=SUBJECT_ONLY,
        # The thinness this flag warns about is having nothing but a title. A
        # request naming the records has told the taxpayer where to look, and
        # one naming the documents has told them what to send - either is the
        # half of it an auditor would otherwise have typed themselves.
        opener_only=not concerning and not documents,
    )
