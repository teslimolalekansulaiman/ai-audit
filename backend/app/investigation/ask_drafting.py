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

from ..domain.documents import DocumentKind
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
    document_kind: DocumentKind | None = None
    #: True where what the finding rested on is a reading nobody has settled -
    #: what the file's own words were taken to mean, rather than a figure.
    #:
    #: It changes what is being asked for, which is why it is here rather than
    #: left to the auditor to type. A finding on a settled basis asks the
    #: taxpayer to explain a position; this one asks them what the transactions
    #: were for, because that is the thing nothing on the file established.
    unsettled: bool = False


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
    subject = _trim(material.subject)
    if not subject:
        return Draft(question="", basis=SUBJECT_ONLY, opener_only=True)

    rows = _rows(material.count)
    wanted = _asked_for(material.remediation)

    if material.ask_kind is AskKind.DOCUMENT:
        # The letter prints the document's own name as the heading above this,
        # so the line says what is wanted about it rather than naming it twice.
        scope = f"For the {rows} identified. " if rows else ""
        if material.unsettled:
            # The document and the account of it, because on this finding the
            # document alone does not settle the question: an invoice for the
            # same line describes it again in the same words that did not
            # establish what it was for the first time.
            tail = f" Specifically, {wanted}." if wanted else ""
            return Draft(
                question=f"{scope}{subject}.{tail} {_NATURE_NOT_ESTABLISHED}.",
                basis=RULE_TEXT if wanted else SUBJECT_ONLY,
            )
        if wanted:
            return Draft(question=f"{scope}{subject}. Specifically, {wanted}.", basis=RULE_TEXT)
        return Draft(question=f"{scope}{subject}.", basis=SUBJECT_ONLY, opener_only=not rows)

    # A question. The count is stated because it is the first thing a taxpayer
    # needs: a request about four rows and one about four thousand are answered
    # differently, and a letter that hides the difference gets answered as
    # though it were the smaller.
    affected = f" This affects {rows}." if rows else ""
    if material.unsettled:
        # Never an opener, whatever else the surface knew. What is being asked
        # for is established - the nature of the transactions - so a draft
        # presenting itself as a starting sentence would understate how finished
        # it is, and an auditor told to rewrite it would rewrite it into the
        # same request.
        return Draft(
            question=(
                f"{subject}.{affected} {_NATURE_NOT_ESTABLISHED}, and provide any supporting "
                "documentation."
            ),
            basis=RULE_TEXT if wanted else SUBJECT_ONLY,
        )
    if wanted:
        return Draft(
            question=f"{subject}.{affected} Please provide {wanted}, or explain the position.",
            basis=RULE_TEXT,
        )
    return Draft(
        question=(
            f"{subject}.{affected} Please explain the position and provide any supporting documentation."
        ),
        basis=SUBJECT_ONLY,
        opener_only=True,
    )
