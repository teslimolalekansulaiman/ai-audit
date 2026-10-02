"""Reading a check an auditor wrote, and saying which of three things it is.

A second entrance to machinery that already runs. The regulatory sweep takes an
article, decides what it demands of a file, and turns that into one of two
things: a measurement the probe engine executes, or criteria the classifier
applies to descriptions. Here an auditor takes the article's place. They write a
check in their own words - the form that collects it asks for no column name, no
dataset key and no threshold operator - and this says how the platform would run
it.

**Three answers, and the third is not a failure.**

    deterministic       a probe spec: a document, a filter, a shape and a
                        threshold. Parsed before it is believed, and refused if
                        it names a column the document does not carry
    semantic            criteria, the exceptions the check itself states, and
                        what would settle a candidate. Applied to what the
                        descriptions say, never to figures
    not expressible     the check cannot be run as written, and the answer
                        names exactly what is missing

The third is the one worth building carefully, because it is the one a weaker
implementation would avoid. A builder that always produced *something* would
turn "this needs a fact nothing on the platform holds" into a check that reads
every description and answers nothing - and the auditor would find that out a
round later, from a screen of blank verdicts, instead of now. So it is a first
class answer with four shapes, three of them the same three the sweep already
tells apart on the measurable half:

    NO_TEST                 a method was chosen and the test was not given.
                            There is nothing to approve
    SPEC_REFUSED            the measurement names a column the document does
                            not carry, or will not parse. The parser's own
                            words say which
    DOCUMENT_NOT_READABLE   the document named is not one this kind of check
                            can read at all: no columns to measure, or no
                            lines carrying descriptions to read
    FACT_NOT_HELD           the check turns on something neither a column nor a
                            description would tell you. Nothing is wrong with
                            the check; the fact it needs is not in the file,
                            and asking the taxpayer for it is a thing an
                            auditor can do

**And a fourth state that is not one of the three.** ``NOT_READ`` means nothing
read the check - no model was configured, the model could not be reached, or
what came back was not an answer. That is a fact about the platform and it must
never be shown as the third answer, which is a fact about the check. A rule the
platform failed to read is not a rule the platform cannot express, and
collapsing the two would tell an auditor their check was impossible when the
truth was that nobody looked.

**No Python is generated, stored or executed.** The model chooses between two
machines and fills in what they take. A probe spec is data in a vocabulary
:mod:`app.probes.spec` defines and the engine executes; criteria are prose the
classifier applies. There is no branch here that evaluates a string, and the
three things a model may not do - compute, cite, rate its own confidence - it
is not asked for and has nowhere to put.

**What this does not do yet.** It does not run the plan: the preview that
executes a proposal against the auditor's own case, so they approve a result
rather than a sentence, is the next step. Nothing here is stored either, so a
plan lives as long as the request that produced it. And :attr:`Criteria.established`
is left empty, because an authored check has no way yet to say which of the
case's own facts its exceptions need - a check whose exception is "a movement
between accounts the taxpayer holds" will read as unanswerable until it can.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from ..domain.documents import DOCUMENT_KIND_LABELS, DocumentKind
from ..investigation.enums import DatasetKind
from ..probes.spec import Probe, ProbeOrigin, SpecError, fields_for
from .agents import RuleBuilderAgent
from .criteria import Criteria, Method
from .parsing import parse_object
from .sweep import READS_AS_LINES

__all__ = [
    "Answer",
    "Draft",
    "Missing",
    "Plan",
    "documents_of",
    "read_draft",
]

#: What the model may return in place of a method, to say the check is neither.
#:
#: Not a member of :class:`~app.ai.criteria.Method`, deliberately. Method names
#: the machines that exist; "no machine" is not a third machine, and putting it
#: in that enum would make every exhaustive branch over it have to handle a
#: value no execution path can ever reach.
_NEITHER = "NEITHER"

#: The key the proposed probe parses under. It is never filed: a spec needs a
#: key to parse at all, and a fixed one makes it plain in any record that
#: nothing here reached a case. The approval step gives an approved check its
#: own key.
_UNAPPROVED_KEY = "awaiting-approval"


class Answer(StrEnum):
    """What reading one draft concluded. Three about the check, one about us."""

    #: A quantity over columns the parser already produces.
    DETERMINISTIC = "DETERMINISTIC"
    #: A question put to what the descriptions say.
    SEMANTIC = "SEMANTIC"
    #: Not runnable as written, with :class:`Missing` saying what is absent.
    NOT_EXPRESSIBLE = "NOT_EXPRESSIBLE"
    #: Nothing read the check. A fact about the platform, never about the check.
    NOT_READ = "NOT_READ"


class Missing(StrEnum):
    """Why a check is not expressible as written. See the module docstring."""

    NO_TEST = "NO_TEST"
    SPEC_REFUSED = "SPEC_REFUSED"
    DOCUMENT_NOT_READABLE = "DOCUMENT_NOT_READABLE"
    FACT_NOT_HELD = "FACT_NOT_HELD"


@dataclass(frozen=True, slots=True)
class Draft:
    """A check as the auditor wrote it, in the fields the form collected.

    ``family`` and ``outcome`` are the auditor's filing choices - which tab the
    check appears under, and what the investigation does with what it finds -
    and neither reaches the reading. They are carried because the approval step
    stores them, and kept out of the prompt because a check filed under
    "Reconciliation" is not thereby a comparison: an auditor who files a
    semantic question in the wrong tab should get the reading their words
    deserve and not the one their tab implies.
    """

    name: str
    what_should_be_checked: str
    #: The documents the check reads, as the catalogue offered them. The form
    #: cannot offer one the platform does not parse, so these are readable as
    #: documents - which is not the same as readable by either machine, and
    #: the difference is what :class:`Missing` reports.
    documents: tuple[DatasetKind, ...]
    #: Whatever the auditor cited, in their words. Never proposed, never
    #: completed, and carried through unchanged.
    regulation: str = ""
    expected_logic: str = ""
    family: str = ""
    outcome: str = ""


@dataclass(frozen=True, slots=True)
class Plan:
    """How the platform would run one authored check, read back for approval.

    There is no confidence on it, and no field one could be written into. What
    an auditor is given instead is :attr:`understood` - the check restated as
    the platform took it - and, for a measurement, the spec read back as a
    sentence. Both are things they can disagree with. A percentage is not.
    """

    answer: Answer
    #: The check restated as the reading took it, in the reading's own words.
    understood: str = ""
    #: Which of the auditor's documents the check would read.
    dataset: DatasetKind | None = None
    #: For DETERMINISTIC: the spec, parsed. Not executed, and not stored.
    probe: Probe | None = None
    #: For SEMANTIC: what the classifier would be asked of each description.
    criteria: Criteria | None = None
    #: What would turn a candidate into a decided matter.
    what_would_settle_it: str = ""
    #: For NOT_EXPRESSIBLE: which of the four, and never set otherwise.
    missing: Missing | None = None
    #: Why, in one or two sentences an auditor can act on. Set on
    #: NOT_EXPRESSIBLE and on NOT_READ, and empty where the check compiled.
    reason: str = ""
    #: The regulation the auditor cited, copied from the draft. It is read from
    #: the draft and never from the payload, so a model that offers an article
    #: number cannot get one onto the screen.
    regulation: str = ""

    @property
    def runnable(self) -> bool:
        """Whether this plan names something the platform could execute."""
        return self.answer in (Answer.DETERMINISTIC, Answer.SEMANTIC)

    @property
    def reads(self) -> tuple[DatasetKind, ...]:
        """Every document the check would read, in the order it reads them.

        Two for a comparison, which is the whole reason this is not simply
        :attr:`dataset`: a case holding the sales register and not the trial
        balance can run half of a comparison, which is to say none of it, and a
        trial offered against that case would be offering a figure the engine
        is about to decline to produce.
        """
        if self.probe is not None:
            if self.probe.against is None:
                return (self.probe.dataset,)
            return (self.probe.dataset, self.probe.against.dataset)
        return (self.dataset,) if self.dataset is not None else ()


def _label(dataset: DatasetKind) -> str:
    """The document's name as the screens write it, never a raw enum value."""
    try:
        return DOCUMENT_KIND_LABELS[DocumentKind(dataset.value)]
    except (KeyError, ValueError):
        return dataset.value.replace("_", " ").lower()


def _measurable(dataset: DatasetKind) -> bool:
    return bool(fields_for(dataset))


def _readable(dataset: DatasetKind) -> bool:
    return dataset in READS_AS_LINES


def documents_of(draft: Draft) -> str:
    """The draft's documents, each with what this platform can do with it.

    Read off the two tables rather than written beside them, and scoped to the
    documents this check actually names. A static list of what the platform can
    measure would be a third copy of :data:`~app.probes.spec.DATASET_FIELDS`;
    this is the same fact, asked about the documents at hand.
    """
    lines = []
    for dataset in draft.documents:
        can = []
        if _measurable(dataset):
            can.append("a measurement can read its columns")
        if _readable(dataset):
            can.append("a reading can be applied to the descriptions on its lines")
        lines.append(f"  {dataset.value} - {'; '.join(can) if can else 'neither of the two'}")
    return "\n".join(lines)


def _not_read(reason: str, draft: Draft) -> Plan:
    return Plan(answer=Answer.NOT_READ, reason=reason, regulation=draft.regulation)


def _not_expressible(
    missing: Missing,
    reason: str,
    draft: Draft,
    *,
    dataset: DatasetKind | None = None,
    understood: str = "",
    what_would_settle_it: str = "",
) -> Plan:
    """The third answer, carrying whatever of the reading survived it.

    The reading is kept rather than dropped. A check that could not be
    expressed still produced a statement of what it was taken to ask, and that
    is the thing an auditor rewrites from.
    """
    return Plan(
        answer=Answer.NOT_EXPRESSIBLE,
        missing=missing,
        reason=reason,
        regulation=draft.regulation,
        dataset=dataset,
        understood=understood,
        what_would_settle_it=what_would_settle_it,
    )


def _facts(value: object) -> tuple[str, ...]:
    """The exceptions the check states, as strings, with nothing invented."""
    if not isinstance(value, list):
        return ()
    return tuple(text for fact in value if (text := str(fact).strip()))


def _dataset(value: object, draft: Draft) -> DatasetKind | None:
    """Which of the auditor's documents the check reads. Never another one.

    The documents are the auditor's. A reading may choose among them and may
    not add to them: a plan that reads a file the check does not name is not
    that check, however well it would have worked. Where the check names one
    document there is nothing to choose, so a reading that names none is taken
    to mean that one rather than refused - using what the auditor wrote is not
    inventing anything.
    """
    text = str(value or "").strip().upper()
    if not text:
        return draft.documents[0] if len(draft.documents) == 1 else None
    try:
        named = DatasetKind(text)
    except ValueError:
        return None
    return named if named in draft.documents else None


async def read_draft(agent: RuleBuilderAgent, *, case_ref: str, draft: Draft) -> Plan:
    """Reads one draft and returns the plan, or says why there is none."""
    if not draft.what_should_be_checked.strip():
        return _not_read(
            "The draft does not say what should be checked, so there was nothing to read.", draft
        )
    if not draft.documents:
        return _not_read(
            "The draft names no document, so there was nothing to read the check against.", draft
        )

    # Free, and answered before a model is paid to think about it. A check over
    # documents the platform parses into neither columns nor described lines
    # cannot be run whatever it says, and the auditor is better told that now.
    if not any(_measurable(d) or _readable(d) for d in draft.documents):
        named = ", ".join(_label(d) for d in draft.documents)
        return _not_expressible(
            Missing.DOCUMENT_NOT_READABLE,
            f"A check needs either columns to measure or lines carrying descriptions to read, and "
            f"the platform parses {named} into neither, so there is nothing for one to run over. "
            f"A document like that is held as evidence and read by a person, which is a different "
            f"thing from being unchecked.",
            draft,
        )

    # Built before the call rather than inside it: everything in the `try` is
    # attributed to a model that could not be reached, and this part is ours.
    told = documents_of(draft)
    try:
        text = await agent.run(
            case_id=case_ref,
            name=draft.name or "not named",
            what=draft.what_should_be_checked,
            documents=told,
            logic=draft.expected_logic or "none given",
            regulation=draft.regulation or "none cited",
        )
    except Exception:  # noqa: BLE001 - a model being unreachable is an outcome, not a crash
        return _not_read(
            "The model could not be reached, so the draft was not read. Nothing follows from "
            "that about the check itself.",
            draft,
        )

    payload = parse_object(text)
    if payload is None:
        return _not_read(
            "The model did not answer in the shape the prompt asked for, so the draft was not read.",
            draft,
        )
    if payload.get("stand_in"):
        return _not_read(
            "No model is configured, so the draft was not read. Nothing follows from that about "
            "the check itself.",
            draft,
        )

    understood = str(payload.get("understood") or "").strip()
    settles = str(payload.get("what_would_settle_it") or "").strip()
    chosen = str(payload.get("method") or "").strip().upper()

    if chosen == _NEITHER:
        return _not_expressible(
            Missing.FACT_NOT_HELD,
            _absent(str(payload.get("missing") or "").strip()),
            draft,
            understood=understood,
            what_would_settle_it=settles,
        )

    try:
        method = Method(chosen)
    except ValueError:
        # A reading that did not say which machine is a reading that did not
        # answer. It is not the check declining to be expressible.
        return _not_read(
            "The model did not say how the check would be run, so the draft was not read.",
            draft,
        )

    dataset = _dataset(payload.get("dataset"), draft)
    if dataset is None:
        reached = str(payload.get("dataset") or "").strip()
        if reached:
            why = (
                f"The reading proposed a check over {reached}, which this check does not name, so "
                f"nothing was read. Name that document on the check, or say what should be "
                f"checked in the documents it does name."
            )
        else:
            why = (
                "The check names more than one document and the reading did not say which of "
                "them it would read, so nothing was read. Picking one would be running the check "
                "over a file you may not have meant."
            )
        return _not_read(why, draft)

    if method is Method.MEASURE:
        return _measurement(payload, draft, dataset, understood, settles)
    return _reading(payload, draft, dataset, understood, settles)


def _absent(stated: str) -> str:
    """The fact a declined check needs, as the reading named it.

    A decline that names nothing is still reported as a decline - the method was
    the reading's answer and overriding it here would be inventing a test - but
    it says that nothing was named, because an auditor cannot argue with a
    blank. CLAUDE.md rule 2's other half: declining is a last resort, and one
    that will not say what is missing is the weakest form of it.
    """
    if not stated:
        return (
            "The check was read as turning on something neither a column nor a transaction "
            "description would tell you, and the reading did not name what. That is the weakest "
            "form of this answer: worth re-reading, and worth saying more plainly what the check "
            "turns on."
        )
    return (
        f"As written, this check turns on {stated}, and nothing the platform parses would tell "
        f"you that - not a column it can measure, and not what a transaction description says. "
        f"Nothing is wrong with the check; the fact it needs is not in the file, and asking the "
        f"taxpayer for it is something you can do."
    )


def _measurement(payload: dict, draft: Draft, dataset: DatasetKind, understood: str, settles: str) -> Plan:
    """A check that turns on a quantity, compiled into a spec and no further."""
    if not _measurable(dataset):
        return _not_expressible(
            Missing.DOCUMENT_NOT_READABLE,
            f"A measurement reads named columns, and the platform parses none for "
            f"{_label(dataset)}. The check would have to be asked of a document that does carry "
            f"columns, or asked about what its lines say rather than what they come to.",
            draft,
            dataset=dataset,
            understood=understood,
            what_would_settle_it=settles,
        )

    spec = payload.get("measure")
    if not isinstance(spec, dict) or not spec:
        return _not_expressible(
            Missing.NO_TEST,
            "The check was read as turning on a quantity, and no measurement came back with it, "
            "so there is nothing to approve. Saying which figure, over which column, and what "
            "makes one worth looking at would give it something to compile.",
            draft,
            dataset=dataset,
            understood=understood,
            what_would_settle_it=settles,
        )

    try:
        probe = Probe.from_json(
            {
                **spec,
                # The document is the auditor's, and is written over whatever
                # the spec said: a spec that measured a different file than the
                # plan names would read back correctly and run on something
                # else.
                "dataset": dataset.value,
                "key": _UNAPPROVED_KEY,
                "title": draft.name,
                "question": draft.what_should_be_checked,
                "rationale": understood,
                # Who asked, which is the auditor. A model drafted the spec and
                # the auditor approves what it reads back before it reaches the
                # engine, so recording the model here would name the typist
                # rather than the author - and this is the one origin that was
                # reserved for exactly this.
                "origin": ProbeOrigin.AUDITOR.value,
            }
        )
    except SpecError as error:
        return _not_expressible(
            Missing.SPEC_REFUSED,
            f"The measurement proposed was refused before anything ran: {error}.",
            draft,
            dataset=dataset,
            understood=understood,
            what_would_settle_it=settles,
        )

    if probe.against is not None and probe.against.dataset not in draft.documents:
        return _not_read(
            f"The reading proposed a comparison against {_label(probe.against.dataset)}, which "
            f"this check does not name, so nothing was read. Name that document on the check if "
            f"the comparison is the one you want.",
            draft,
        )

    return Plan(
        answer=Answer.DETERMINISTIC,
        understood=understood,
        dataset=dataset,
        probe=probe,
        what_would_settle_it=settles,
        regulation=draft.regulation,
    )


def _reading(payload: dict, draft: Draft, dataset: DatasetKind, understood: str, settles: str) -> Plan:
    """A check that turns on what the transactions are, put as criteria."""
    if not _readable(dataset):
        return _not_expressible(
            Missing.DOCUMENT_NOT_READABLE,
            f"A reading is applied to lines carrying descriptions, and the platform parses none "
            f"for {_label(dataset)}. The check would have to be asked of a document that does "
            f"carry them.",
            draft,
            dataset=dataset,
            understood=understood,
            what_would_settle_it=settles,
        )

    stated = str(payload.get("criteria") or "").strip()
    if not stated:
        return _not_expressible(
            Missing.NO_TEST,
            "The check was read as turning on what the transactions are, and no criteria came "
            "back with it, so there is nothing to put to a description. Saying what would mark "
            "one transaction as engaging the check would give it something to apply.",
            draft,
            dataset=dataset,
            understood=understood,
            what_would_settle_it=settles,
        )

    return Plan(
        answer=Answer.SEMANTIC,
        understood=understood,
        dataset=dataset,
        criteria=Criteria(
            # The check has no code until it is approved and stored, so what a
            # working paper would cite at this point is what the auditor called
            # it. Empty where they named nothing, which the form does not allow
            # but a request could.
            label=draft.name,
            obligation=understood,
            criteria=stated,
            disqualifying=_facts(payload.get("disqualifying_facts")),
        ),
        what_would_settle_it=settles,
        regulation=draft.regulation,
    )
