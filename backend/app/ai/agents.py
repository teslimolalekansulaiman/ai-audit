"""VAT audit agents.

Each agent names a logical role and declares the capabilities it needs. It has
no idea which model, platform or provider answers - that is decided by
configuration and resolved inside :class:`~app.llm.service.LLMService`.

Deliberately absent from this module: provider SDKs, LiteLLM, model names, base
URLs, credentials, and any branch on which platform is deployed. The
architecture tests enforce that.
"""

import ast
from dataclasses import dataclass

from ..llm import CallContext, Capability, CapabilityRequirement, LLMService, ModelRole, requires
from . import prompts
from .parsing import parse_object


@dataclass(frozen=True, slots=True)
class AgentSpec:
    """What an agent needs from whatever model is configured for its role."""

    name: str
    role: ModelRole
    prompt: prompts.PromptTemplate
    requires: CapabilityRequirement
    #: A ceiling for this agent's answers, where the deployment's own is more
    #: room than the work needs.
    #:
    #: Declared here rather than passed at the call because it is a property of
    #: the task: a paragraph explaining one finding and a drafted taxpayer are
    #: small answers whatever model is configured, and an agent that says so
    #: keeps saying it when the deployment's ceiling moves. Left unset, the
    #: configured budget applies, which is the right default for the agents
    #: whose output length genuinely depends on the case.
    #:
    #: It is a ceiling and not a target. On a reasoning model the thinking is
    #: spent from the same budget, so this bounds how long the model may think
    #: as well as how long it may answer - which is the point of setting it,
    #: and the reason a too-small one is a truncated call rather than a short
    #: answer. LLMService retries a truncation with twice the room, so a
    #: ceiling set a little tight costs a second call rather than an answer.
    max_output_tokens: int | None = None


class Agent:
    """Shared plumbing: render the prompt, call the service, tag the trace."""

    spec: AgentSpec

    def __init__(self, llm: LLMService) -> None:
        self._llm = llm

    async def _complete(self, *, case_id: str | None, json_output: bool = True, **fields: object) -> str:
        result = await self._llm.complete(
            role=self.spec.role,
            # case_id is both a prompt field and trace provenance.
            messages=self.spec.prompt.render(case_id=case_id, **fields),
            requires=self.spec.requires,
            json_output=json_output,
            max_output_tokens=self.spec.max_output_tokens,
            context=CallContext(
                agent=self.spec.name,
                case_id=case_id,
                prompt_version=self.spec.prompt.version,
            ),
        )
        return result.text


class DocumentAnalysisAgent(Agent):
    """Extracts VAT-relevant facts from a taxpayer submission."""

    spec = AgentSpec(
        name="document_analysis",
        role=ModelRole.DOCUMENT_ANALYSIS,
        prompt=prompts.DOCUMENT_ANALYSIS,
        requires=requires(Capability.JSON_OUTPUT, Capability.DOCUMENT_UNDERSTANDING),
    )

    async def run(self, *, case_id: str, document_text: str) -> str:
        return await self._complete(case_id=case_id, document_text=document_text)


class VatInvestigationAgent(Agent):
    """Assesses compliance risk from the findings gathered so far."""

    spec = AgentSpec(
        name="vat_investigation",
        role=ModelRole.AUDIT_REASONING,
        prompt=prompts.VAT_INVESTIGATION,
        requires=requires(Capability.JSON_OUTPUT),
    )

    async def run(
        self,
        *,
        case_id: str,
        creation_reason: str,
        tax_period: str,
        activities: str,
        findings: str,
    ) -> str:
        return await self._complete(
            case_id=case_id,
            creation_reason=creation_reason,
            tax_period=tax_period,
            activities=activities,
            findings=findings,
        )


class AuditReportAgent(Agent):
    """Drafts the findings section of the audit report."""

    spec = AgentSpec(
        name="audit_report",
        role=ModelRole.REPORT_GENERATION,
        prompt=prompts.AUDIT_REPORT,
        requires=CapabilityRequirement(),
    )

    async def run(
        self,
        *,
        case_id: str,
        taxpayer_name: str,
        tax_period: str,
        findings: str,
        assessment: str,
    ) -> str:
        return await self._complete(
            case_id=case_id,
            json_output=False,
            taxpayer_name=taxpayer_name,
            tax_period=tax_period,
            findings=findings,
            assessment=assessment,
        )


class FlagHypothesisAgent(Agent):
    """Proposes explanations for a flag the deterministic layer raised.

    Receives only the computed summary - never a register - and its output is
    stored apart from every measured value, so a hypothesis can never be
    mistaken for a measurement.

    The prompt asks for a JSON object and this reads one back. Returning the
    completion verbatim put whatever the model actually emitted into the audit
    file: a compliant model's raw ``{"hypotheses": [...]}`` for the auditor to
    decipher, and a chatty one's markdown fence and "Here is the JSON you asked
    for" alongside it. A model that answered in some other shape returns nothing
    here, and the round stands without a hypothesis - which is the honest
    outcome, and the one the caller already handles.
    """

    spec = AgentSpec(
        name="flag_hypothesis",
        role=ModelRole.HYPOTHESIS,
        prompt=prompts.FLAG_HYPOTHESIS,
        requires=requires(Capability.JSON_OUTPUT),
    )

    async def run(
        self,
        *,
        case_id: str,
        flag_title: str,
        observation: str,
        why_flagged: str,
        records_affected: int,
        amount_affected: str,
        supporting: str,
    ) -> str:
        return _hypothesis_prose(
            parse_object(
                await self._complete(
                    case_id=case_id,
                    flag_title=flag_title,
                    observation=observation,
                    why_flagged=why_flagged,
                    records_affected=records_affected,
                    amount_affected=amount_affected,
                    supporting=supporting,
                )
            )
        )


_EXPLANATION = "Possible explanation:"
_SETTLES = "What would settle it:"
_FIRST = "Worth asking first:"


def _settling(value: object) -> list[str]:
    """What would settle an explanation, one document or fact to an entry.

    A model asked for it answers with a sentence or with a list of them, and
    the list was written out with ``str()`` - so the screen showed Python's
    brackets and quotes around every document an auditor was meant to ask for.
    """
    if value is None:
        return []
    if isinstance(value, dict):
        value = " - ".join(str(item).strip() for item in value.values() if str(item).strip())
    if isinstance(value, (list, tuple)):
        return [entry for item in value for entry in _settling(item)]
    text = str(value).strip()
    return [text] if text else []


def _hypothesis_prose(parsed: dict[str, object] | None) -> str:
    """The model's own sentences, laid out for a person to read.

    Formatting only. Nothing here summarises, rewrites, joins or infers - every
    sentence returned is one the model wrote, and an object carrying no usable
    hypothesis produces an empty string rather than a heading with nothing
    under it. What would settle an explanation is one line where the model
    gave one thing, and a line each where it gave several.
    """
    if not parsed:
        return ""

    lines: list[str] = []
    raw = parsed.get("hypotheses")
    for entry in raw if isinstance(raw, list) else []:
        if not isinstance(entry, dict):
            continue
        explanation = str(entry.get("explanation") or "").strip()
        if not explanation:
            continue
        lines.append(f"{_EXPLANATION} {explanation}")
        settles = _settling(entry.get("evidence_that_would_settle_it"))
        if len(settles) == 1:
            lines.append(f"{_SETTLES} {settles[0]}")
        elif settles:
            lines.append(_SETTLES)
            lines.extend(f"- {item}" for item in settles)

    if not lines:
        return ""

    question = str(parsed.get("priority_question") or "").strip()
    if question:
        lines.append(f"{_FIRST} {question}")
    return "\n".join(lines)


def _settled_by(rest: str) -> list[str]:
    """What follows the label on its own line, in either way it has been written.

    Readings recorded before the list was written properly carry Python's own
    rendering of it, and they are read back rather than shown as they are.
    ``literal_eval`` only, which evaluates a literal and nothing else.
    """
    text = rest.strip()
    if not text:
        return []
    if text.startswith("[") and text.endswith("]"):
        try:
            return _settling(ast.literal_eval(text))
        except (ValueError, SyntaxError):
            return [text]
    return [text]


def hypothesis_reading(content: str) -> dict | None:
    """A recorded hypothesis read back into its parts, or None where it is not one.

    The inverse of :func:`_hypothesis_prose` and nothing more: each explanation
    with what would settle it, and the question worth asking first, every word
    as recorded. Text that does not open with an explanation is not one of
    these, and None tells the screen to show it as written.
    """
    explanations: list[dict] = []
    ask_first = ""
    current: dict | None = None
    settling = False
    for raw_line in (content or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith(_EXPLANATION):
            current = {"explanation": line[len(_EXPLANATION) :].strip(), "settled_by": []}
            explanations.append(current)
            settling = False
        elif line.startswith(_FIRST):
            ask_first = line[len(_FIRST) :].strip()
            settling = False
        elif current is None:
            return None
        elif line.startswith(_SETTLES):
            current["settled_by"].extend(_settled_by(line[len(_SETTLES) :]))
            settling = True
        elif settling and line.startswith("- "):
            current["settled_by"].append(line[2:].strip())
        elif settling and current["settled_by"]:
            current["settled_by"][-1] += f" {line}"
        else:
            current["explanation"] += f" {line}"
    if not explanations:
        return None
    return {"explanations": explanations, "ask_first": ask_first}


class AskedForAgent(Agent):
    """Reads an email the auditor sent and lists what it asks the taxpayer for.

    The one semantic question in the completeness check. What was asked for sits
    in prose, in whichever language the auditor wrote, and a keyword list over
    it would work for the emails we happened to see and silently under-report
    every other one. What the model returns is quoted back from the email and
    checked against it before anything is counted.
    """

    spec = AgentSpec(
        name="asked_for",
        role=ModelRole.DOCUMENT_ANALYSIS,
        prompt=prompts.ASKED_FOR,
        requires=requires(Capability.JSON_OUTPUT),
    )

    async def run(self, *, case_id: str, kinds: str, subject: str, body: str) -> str:
        return await self._complete(case_id=case_id, kinds=kinds, subject=subject, body=body)


class RuleBuilderAgent(Agent):
    """Reads a check an auditor wrote and says how the platform would run it.

    The second entrance to the machinery the regulatory sweep drives. There the
    text being read is an article and the question is what the law demands of
    this file; here it is a sentence an auditor typed and the question is which
    of the platform's two machines can answer it. The answer is a plan, and the
    plan is read back to its author before anything runs.

    It returns a choice and the fields that choice takes - never a program. The
    probe spec it proposes is parsed by the probe vocabulary and refused if it
    names a column the document does not carry, and the criteria it proposes
    are applied to descriptions by the same classifier an article's criteria
    reach. Nothing it writes is compiled or executed.
    """

    spec = AgentSpec(
        name="authored_rule",
        role=ModelRole.AUDIT_REASONING,
        prompt=prompts.AUTHORED_RULE,
        requires=requires(Capability.JSON_OUTPUT),
    )

    async def run(
        self,
        *,
        case_id: str,
        name: str,
        what: str,
        documents: str,
        logic: str,
        regulation: str,
    ) -> str:
        return await self._complete(
            case_id=case_id,
            name=name,
            what=what,
            documents=documents,
            logic=logic,
            regulation=regulation,
        )


class TaxpayerReplyAgent(Agent):
    """Reads a taxpayer's reply against the things they were asked for.

    The other half of the completeness question. A taxpayer answers a request in
    prose as often as in files - explaining a movement, saying a record is not
    held, promising a schedule next week - and none of that reaches a comparison
    of documents against documents. What the model returns is quoted back from
    the reply, checked against it, and confined to asks that were actually made.

    It reports what was said and never what to make of it: whether an
    explanation holds is tested against the taxpayer's records, and whether a
    file arrived is a question about the file.
    """

    spec = AgentSpec(
        name="taxpayer_reply",
        role=ModelRole.DOCUMENT_ANALYSIS,
        prompt=prompts.TAXPAYER_REPLY,
        requires=requires(Capability.JSON_OUTPUT),
    )

    async def run(self, *, case_id: str, asks: str, subject: str, body: str) -> str:
        return await self._complete(case_id=case_id, asks=asks, subject=subject, body=body)


class AccountRoleAgent(Agent):
    """Proposes what each account in a trial balance is for.

    The semantic question the books cannot answer about themselves. There is no
    standard chart of accounts, the names are in whichever language the taxpayer
    keeps their books in, and an account called "Sales" is sometimes a clearing
    account - so a keyword list over the names would work for the charts we
    happened to see and silently mis-map every other one, which is the failure
    the working rules put classification behind a model to avoid.

    What it returns is a proposal and nothing more. Every role is checked
    against the real taxonomy before it is stored, an auditor reviews all of it,
    and no figure is computed from any of it until they have confirmed.
    """

    spec = AgentSpec(
        name="account_roles",
        role=ModelRole.AUDIT_REASONING,
        prompt=prompts.ACCOUNT_ROLES,
        requires=requires(Capability.JSON_OUTPUT),
    )

    async def run(self, *, case_id: str, roles: str, accounts: str, declared: str) -> str:
        return await self._complete(case_id=case_id, roles=roles, accounts=accounts, declared=declared)


class ImportSupplierAgent(Agent):
    """Reads, supplier by supplier, whether the taxpayer's purchases are imported goods.

    The question customs declarations are matched behind. Where the supplier is,
    the currency, the VAT charged and what the lines describe are each
    ambiguous on their own - a supplier abroad may sell services, a supplier at
    home may invoice in dollars - so they are read together, and no list of
    words stands in for the reading.

    A proposal and nothing more. Every answer reaches an auditor, and a
    declaration is looked for only among the lines of suppliers they agreed.
    """

    spec = AgentSpec(
        name="import_suppliers",
        role=ModelRole.AUDIT_REASONING,
        prompt=prompts.IMPORT_SUPPLIERS,
        requires=requires(Capability.JSON_OUTPUT),
    )

    async def run(self, *, case_id: str, activities: str, suppliers: str) -> str:
        return await self._complete(case_id=case_id, activities=activities, suppliers=suppliers)


class CaseDraftAgent(Agent):
    """Drafts a fictitious taxpayer and case for an auditor to review and edit.

    The only agent on SAMPLE_DRAFTING, and the role exists for it. It touches no
    taxpayer, reads no document and produces nothing anybody relies on: every
    field it returns arrives in a form, editable, before a case exists. That is
    a different kind of work from the other four roles and worth the cheapest
    model that returns JSON.

    It was AUDIT_REASONING, which is why a form-fill took twenty-nine seconds -
    a reasoning model thinking, at the deployment's full budget, about a company
    that does not exist. DOCUMENT_ANALYSIS was nearer and still untrue: drafting
    is not comprehension, and a deployment that put a long-context reader on that
    role would have been paying for context this never uses.

    Measured on the reasoning model at the deployment's own ceiling, one draft
    averaged twenty-nine seconds - spent, on a reasoning model, mostly on
    thinking about a fictitious company. The ceiling below is what the answer
    actually needs: a dozen short fields.
    """

    spec = AgentSpec(
        name="case_draft",
        role=ModelRole.SAMPLE_DRAFTING,
        prompt=prompts.CASE_DRAFT,
        requires=requires(Capability.JSON_OUTPUT),
        max_output_tokens=1500,
    )

    async def run(self, *, activities: str, sizes: str, seed: str) -> str:
        # No case_id: this runs before a case exists.
        return await self._complete(case_id=None, activities=activities, sizes=sizes, seed=seed)


class EmailTranslationAgent(Agent):
    """Puts an email the auditor wrote to the taxpayer into Arabic.

    The only agent on TRANSLATION, and the role exists so a deployment can give
    it the quickest model that writes good Arabic: the auditor is watching the
    box while it works, and nothing it returns is a judgement about the audit.

    No ceiling of its own, because the answer is as long as the email. What it
    returns is checked before the auditor sees it - every figure in the email
    must come back as written - in :mod:`app.ai.translation`.
    """

    spec = AgentSpec(
        name="email_translation",
        role=ModelRole.TRANSLATION,
        prompt=prompts.EMAIL_TRANSLATION,
        requires=requires(Capability.JSON_OUTPUT),
    )

    async def run(self, *, case_id: str, text: str, correction: str = "") -> str:
        return await self._complete(case_id=case_id, text=text, correction=correction)


class EvidenceReviewerAgent(Agent):
    """Reads the narrative text in a case's documents - all of them.

    Bound to DOCUMENT_ANALYSIS rather than AUDIT_REASONING because the task is
    comprehension of a document rather than judgement about an audit, and the
    two are configured to different models on purpose: a deployment can put a
    cheaper long-context model on reading and keep its strongest one for the
    reasoning that follows.

    What it returns is checked before any of it counts. Every reading quotes
    the words it was read from and names the passage it came from, and both are
    verified against what was actually sent - see :mod:`app.ai.evidence`.
    """

    spec = AgentSpec(
        name="evidence_reviewer",
        role=ModelRole.DOCUMENT_ANALYSIS,
        prompt=prompts.EVIDENCE_REVIEWER,
        requires=requires(Capability.JSON_OUTPUT),
    )

    async def run(self, *, case_id: str, question: str, limitation: str, passages: str) -> str:
        return await self._complete(
            case_id=case_id, question=question, limitation=limitation, passages=passages
        )


class BusinessProfileAgent(Agent):
    """Reads what a taxpayer sells out of their own sales register.

    Deliberately never shown the registered activity. A model given "division
    41 - construction of buildings" and asked what the business does will
    describe a construction company, whatever the lines say, and the comparison
    against the registration would then be the registration compared with
    itself. Blind derivation is what makes the cross-check mean anything.
    """

    spec = AgentSpec(
        name="business_profile",
        role=ModelRole.DOCUMENT_ANALYSIS,
        prompt=prompts.BUSINESS_PROFILE,
        requires=requires(Capability.JSON_OUTPUT),
    )

    async def run(self, *, case_id: str, limitation: str, lines: str) -> str:
        return await self._complete(case_id=case_id, limitation=limitation, lines=lines)


class BusinessDivergenceAgent(Agent):
    """Compares what was registered against what the register appears to show.

    A separate call from the derivation, for the reason above: the two facts
    have to reach a model at different times or the second one contaminates the
    first. This one is shown both, and asked only whether they could be the
    same business - never whether anything is wrong.
    """

    spec = AgentSpec(
        name="business_divergence",
        role=ModelRole.AUDIT_REASONING,
        prompt=prompts.BUSINESS_DIVERGENCE,
        requires=requires(Capability.JSON_OUTPUT),
    )

    async def run(self, *, case_id: str, registered: str, derived: str, sells: str) -> str:
        return await self._complete(case_id=case_id, registered=registered, derived=derived, sells=sells)


class DescriptionSweepAgent(Agent):
    """Reads a register against what the business appears to do.

    The Evidence Reviewer with no question in hand. Everywhere else it answers
    "what do the records say about this?"; here it asks "what in these records
    would make somebody ask a question?" - which is the only mode that can
    reach an issue on a file where every deterministic check passes.

    It returns groups rather than rows, because a screen of forty faintly
    unusual lines is worse than nothing: the auditor then does the reading the
    sweep was supposed to do. And it names lines rather than counting them, so
    every figure an auditor eventually sees was summed in Python from rows whose
    amounts the model was never shown.
    """

    spec = AgentSpec(
        name="description_sweep",
        role=ModelRole.DOCUMENT_ANALYSIS,
        prompt=prompts.DESCRIPTION_SWEEP,
        requires=requires(Capability.JSON_OUTPUT),
    )

    async def run(self, *, case_id: str, premise: str, limitation: str, lines: str) -> str:
        return await self._complete(case_id=case_id, premise=premise, limitation=limitation, lines=lines)


class AnalyticalEnquiryAgent(Agent):
    """Asks what the figures themselves raise, with no rule in hand.

    The counterpart to the evidence reviewer. That one reads what documents say;
    this one looks at what they add up to, and asks about the relationships
    between the totals - which is the other half of what an auditor does before
    any check has run.

    It is the only agent shown the case's figures and asked to reason about
    them, so it is also the one most likely to want to do arithmetic in prose.
    It cannot: every number it writes is stripped from the reply, and what it
    opens carries no amount until a probe measures one.
    """

    spec = AgentSpec(
        name="analytical_enquiry",
        role=ModelRole.AUDIT_REASONING,
        prompt=prompts.ANALYTICAL_ENQUIRY,
        requires=requires(Capability.JSON_OUTPUT),
    )

    async def run(self, *, case_id: str, figures: str, period: str, limit: str) -> str:
        return await self._complete(case_id=case_id, figures=figures, period=period, limit=limit)


class SheetKindAgent(Agent):
    """Reads what kind of document a worksheet is, from its cells.

    Called only where the headings could not settle it: a sheet held against
    the card it was dropped on, or one the vocabulary could not place at all.
    The vocabulary reads headings, and headings are whatever the exporting
    system wrote - a purchase register exported with its supplier column headed
    "customer" reads as sales, while every line of it says "cash purchases".
    Reading what the rows say is comprehension, which is what this role is for.

    Deliberately never told which card the sheet was dropped on, for the reason
    the business profile is never shown the registration: a reader handed the
    expected answer finds it, and agreement with the card would then be the
    card agreeing with itself. A blind reading that lands on the card is
    evidence for it; one that lands elsewhere is a second opinion the auditor
    sees beside their own.

    What it returns is checked before it counts - see
    :mod:`app.ai.sheet_reader`. Every reading quotes cells, and a quote that is
    not in the cell it names is discarded with the reading it supported.
    """

    spec = AgentSpec(
        name="sheet_kind",
        role=ModelRole.DOCUMENT_ANALYSIS,
        prompt=prompts.SHEET_KIND,
        requires=requires(Capability.JSON_OUTPUT),
    )

    async def run(self, *, case_id: str, kinds: str, sheet: str, cells: str) -> str:
        return await self._complete(case_id=case_id, kinds=kinds, sheet=sheet, cells=cells)


class SheetColumnsAgent(Agent):
    """Says which column holds a field the headings could not place.

    The second half of reading a file whose structure has changed. The mapper
    binds a column by its heading, and stops where two headings read as one
    field or none reads as a field it needs - "VAT on items" beside "VAT after
    discount", a supplier column headed "customer". Which of those holds the
    tax charged, or the supplier, is a question about what the cells hold.

    It answers in column letters and reasons and nothing else. Every answer is
    tested against the file in Python before it binds anything: the cells'
    shape, the column not already spoken for, and for amounts the rows' own
    arithmetic - so a model that names the wrong VAT column is refused by the
    sums, not believed.
    """

    spec = AgentSpec(
        name="sheet_columns",
        role=ModelRole.DOCUMENT_ANALYSIS,
        prompt=prompts.SHEET_COLUMNS,
        requires=requires(Capability.JSON_OUTPUT),
    )

    async def run(self, *, case_id: str, kind: str, columns: str, rows: str, fields: str) -> str:
        return await self._complete(case_id=case_id, kind=kind, columns=columns, rows=rows, fields=fields)
