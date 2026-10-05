"""Composing around assertions a model cannot touch.

The deterministic composer was the right call for what a letter *asserts* and
the wrong one for how it is *framed*. A letter to a taxpayer that states a wrong
figure, a wrong deadline, or an allegation more strongly than the evidence
supports is a legal exposure in a statutory process - determinism means it
cannot happen, and generation means it can, rarely, silently, in the one letter
nobody re-read. But determinism paid for that in the framing: the letters read
like a form because they are one, and ordering, why-we-are-asking, and tone
against an audit's actual history are judgement a template cannot exercise.

So the model writes between the assertions, never through them. Three checks run
before anything is stored:

* every frozen block appears byte-identical
* :func:`internal_leaks` comes back clean - and here it *blocks*, where in the
  deterministic path it only records, because there it was a bug report about
  our own template and here it is a live failure
* no figure appears outside a frozen block

Any failure falls back to the deterministic draft, which still exists and still
works. The generator can improve a letter and cannot corrupt one, and if no
model is reachable the feature degrades to exactly what was there before.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from ..investigation.correspondence import Block, BlockKind, Draft
from ..llm import CallContext, Capability, LLMService, ModelRole, requires
from . import prompts
from .guards import GuardReport, check_assertions, check_taxpayer_facing
from .parsing import parse_object

#: Figures written into the framing. The frozen blocks are stripped out before
#: this runs, so anything left is something the model introduced.
_NUMBER_LIMIT = 100


@dataclass(frozen=True, slots=True)
class Composition:
    """A letter, and an honest account of how it was produced."""

    body: str
    #: True when a model wrote the framing and every check passed.
    generated: bool
    #: Why the deterministic wording was used, when it was.
    fallback_reason: str | None = None
    guard: GuardReport = GuardReport()
    model: str = ""
    prompt_version: str = ""

    def as_provenance(self) -> dict:
        return {
            "framing": "generated" if self.generated else "deterministic",
            "fallback_reason": self.fallback_reason,
            "guard": self.guard.as_dict(),
            "model": self.model,
            "prompt_version": self.prompt_version,
        }


async def compose(
    draft: Draft,
    *,
    case_number: str,
    letter_type: str,
    situation: str,
    llm: LLMService,
) -> Composition:
    """Rewrites a draft's framing, or returns it unchanged and says why."""
    frozen = draft.frozen_text()
    # Nothing frozen means nothing to hold a generator to; nothing unfrozen
    # means nothing for it to write. The second case arrived with the public
    # notice, whose every block is an assertion about a named taxpayer - there
    # is no courtesy in a published allegation for a model to word. Without
    # this, such a letter still made the call and still discarded the answer,
    # and the wording of a published document would have depended on whether a
    # model happened to reply.
    if not draft.blocks or not frozen or all(block.frozen for block in draft.blocks):
        return Composition(
            body=draft.body,
            generated=False,
            fallback_reason="This letter has no separable framing to write.",
        )

    payload = await _frame(draft, case_number, letter_type, situation, llm)
    if payload is None:
        return Composition(
            body=draft.body,
            generated=False,
            fallback_reason="No model answered, so the standard wording was used.",
        )

    opening = str(payload.get("opening", "")).strip()
    closing = str(payload.get("closing", "")).strip()
    if not opening:
        return Composition(
            body=draft.body,
            generated=False,
            fallback_reason="The model returned no opening, so the standard wording was used.",
        )

    rebuilt = _rebuild(draft, opening=opening, closing=closing)

    # Everything the model was told is fixed has to still be there, exactly.
    report = check_assertions(rebuilt, frozen)
    # Internal vocabulary blocks here rather than being recorded. In the
    # deterministic path a leak is a bug in our own template, found once and
    # fixed; in generated text it is a live failure on this letter.
    report = report.merge(check_taxpayer_facing(f"{opening}\n{closing}"))
    report = report.merge(_check_no_new_figures(opening, closing))

    if not report.clean:
        return Composition(
            body=draft.body,
            generated=False,
            fallback_reason=f"The generated wording was rejected: {report.summary()}",
            guard=report,
            model=llm.model_for(ModelRole.REPORT_GENERATION).model,
            prompt_version=prompts.LETTER_FRAMING.version,
        )

    return Composition(
        body=rebuilt,
        generated=True,
        guard=report,
        model=llm.model_for(ModelRole.REPORT_GENERATION).model,
        prompt_version=prompts.LETTER_FRAMING.version,
    )


def _rebuild(draft: Draft, *, opening: str, closing: str) -> str:
    """The letter with the framing replaced and the assertions slotted in.

    Assembled from the block list rather than by editing the rendered body:
    substituting text in a finished letter is how a replacement lands inside a
    block it was never meant to touch.
    """
    parts = []
    for block in draft.blocks:
        if block.kind is BlockKind.FRAME:
            replacement = opening if block.key == "opening" else closing if block.key == "closing" else ""
            if replacement:
                parts.append(replacement.strip())
            continue
        if block.text.strip():
            parts.append(block.text.strip())
    return "\n\n".join(parts)


def _check_no_new_figures(opening: str, closing: str) -> GuardReport:
    """Rejects framing that introduced a figure of its own.

    The framing has no business carrying one: every figure in the letter belongs
    to a block that was settled before the model saw it. Small numbers written
    out in prose are left alone, the same allowance the general number guard
    makes, because rejecting "the three items below" would make this useless.
    """
    from .guards import Breach, GuardKind, _figures

    breaches = []
    for token in _figures(f"{opening}\n{closing}"):
        try:
            if abs(float(token.replace(",", ""))) < _NUMBER_LIMIT and "." not in token:
                continue
        except ValueError:
            continue
        breaches.append(
            Breach(
                GuardKind.UNSOURCED_NUMBER,
                f"The framing introduced '{token}', which belongs in a settled block or nowhere.",
            )
        )
    return GuardReport(tuple(breaches))


async def _frame(
    draft: Draft,
    case_number: str,
    letter_type: str,
    situation: str,
    llm: LLMService,
) -> dict[str, Any] | None:
    """One model call for the framing. None when no model answered."""
    current = {block.key: block.text for block in draft.blocks if block.kind is BlockKind.FRAME}
    try:
        result = await llm.complete(
            role=ModelRole.REPORT_GENERATION,
            messages=prompts.LETTER_FRAMING.render(
                case_id=case_number,
                letter_type=letter_type,
                situation=situation,
                blocks=_describe(draft.blocks),
                current_opening=current.get("opening", ""),
                current_closing=current.get("closing", ""),
            ),
            requires=requires(Capability.JSON_OUTPUT),
            json_output=True,
            context=CallContext(
                agent="letter_framing",
                case_id=case_number,
                prompt_version=prompts.LETTER_FRAMING.version,
            ),
        )
    except Exception:
        return None

    payload = parse_object(result.text)
    if payload is None or payload.get("stand_in"):
        return None
    return payload


def _describe(blocks: tuple[Block, ...]) -> str:
    return "\n\n".join(
        f"[{block.key} - {'FIXED, reproduce exactly' if block.frozen else 'yours to write'}]\n{block.text}"
        for block in blocks
    )


# ------------------------------------------------------ the audit report
@dataclass(frozen=True, slots=True)
class Narrative:
    """One drafted section, and whether it was drafted at all."""

    text: str
    drafted: bool
    reason: str | None = None
    model: str = ""
    prompt_version: str = ""


async def draft_narrative(
    *,
    case_number: str,
    tax_period: str,
    section_label: str,
    guidance: str,
    findings: list[dict],
    scope: str,
    llm: LLMService,
) -> Narrative:
    """Drafts one narrative section from auditor-approved findings only.

    The constraint that this must not turn every anomaly into a confirmed
    finding is enforced by what reaches this function rather than by asking for
    it: ``findings`` comes from the finalized outcome, which holds only what an
    auditor confirmed. There is no path from here to a flag, a probe result or
    an agent finding, so no prompt can be talked into citing one.
    """
    if not findings:
        return Narrative(
            text="",
            drafted=False,
            reason="No findings were confirmed, so there is nothing to write from.",
        )

    try:
        result = await llm.complete(
            role=ModelRole.REPORT_GENERATION,
            messages=prompts.REPORT_NARRATIVE.render(
                case_id=case_number,
                tax_period=tax_period,
                section_label=section_label,
                guidance=guidance or "No specific guidance given.",
                findings=json.dumps(findings, default=str, ensure_ascii=False),
                scope=scope,
            ),
            requires=requires(Capability.JSON_OUTPUT),
            json_output=True,
            context=CallContext(
                agent="report_narrative",
                case_id=case_number,
                prompt_version=prompts.REPORT_NARRATIVE.version,
            ),
        )
    except Exception:
        return Narrative(text="", drafted=False, reason="No model answered.")

    payload = parse_object(result.text)
    if payload is None:
        return Narrative(text="", drafted=False, reason="The model did not return a JSON object.")
    if payload.get("stand_in"):
        return Narrative(text="", drafted=False, reason="No model was called.")

    text = str(payload.get("text", "")).strip()
    if not text:
        return Narrative(text="", drafted=False, reason="The model returned nothing.")

    # A report section reaches a taxpayer and a file. Internal vocabulary in it
    # is the same failure it would be in a letter.
    report = check_taxpayer_facing(text)
    if not report.clean:
        return Narrative(text="", drafted=False, reason=report.summary())

    return Narrative(
        text=text,
        drafted=True,
        model=llm.model_for(ModelRole.REPORT_GENERATION).model,
        prompt_version=prompts.REPORT_NARRATIVE.version,
    )


# ------------------------------------------------------- one line of a request
#: Figures a polished request line may carry that the draft did not.
#:
#: None. Unlike the letter framing, which sits around frozen blocks and may
#: reasonably say "the three items below", this *is* the item: every figure in
#: it belongs to the check that raised it, and one the model added is one the
#: taxpayer is asked to account for on no evidence at all.
_POLISH_ALLOWS_NEW_FIGURES = False


async def polish_ask(
    llm: LLMService,
    *,
    case_number: str,
    ask_kind: str,
    subject: str,
    draft: str,
    names: Sequence[str] = (),
) -> str:
    """The same request, in better English. Never a different request.

    The deterministic draft is already correct and already complete - it names
    what was found, how many rows it reached and what is wanted. What it is not
    is well written, because it was assembled from a rule's remediation text and
    a headline by string surgery, and a taxpayer reads the result.

    So the model rewrites it and may not add to it, and may not take the
    substance out either. Four things are checked before the rewrite is
    preferred: it carries no figure the draft did not, it still names every
    record the draft named, it leaks none of this platform's internal
    vocabulary, and it is not empty. Any failure returns the draft, which was
    always going to be sent and still can be. The model can improve a request
    and cannot corrupt one - and with no model reachable the auditor gets
    exactly what they would have got anyway.
    """
    if not draft.strip():
        return draft
    try:
        result = await llm.complete(
            role=ModelRole.REPORT_GENERATION,
            messages=prompts.ASK_POLISH.render(
                case_id=case_number,
                ask_kind=ask_kind,
                subject=subject or "Not stated.",
                draft=draft,
            ),
            requires=requires(Capability.JSON_OUTPUT),
            json_output=True,
            context=CallContext(
                agent="ask_polish",
                case_id=case_number,
                prompt_version=prompts.ASK_POLISH.version,
            ),
        )
    except Exception:
        return draft

    payload = parse_object(result.text)
    if payload is None or payload.get("stand_in"):
        return draft
    polished = str(payload.get("question", "")).strip()
    if not polished:
        return draft
    return polished if _keeps_the_facts(draft, polished, names).clean else draft


def _keeps_the_facts(draft: str, polished: str, names: Sequence[str] = ()) -> GuardReport:
    """Rejects a rewrite that changed what the request is about.

    Two directions, and they fail differently. Adding is the one this started
    with: a figure in the polished version that the draft did not carry is
    invented, and it is going to a taxpayer under a statutory process.

    Dropping is the other, and it is why ``names`` is here. The draft names the
    records the request is about - the invoices, the accounts - and those are
    the part a taxpayer acts on first. A rewrite that tidies them away leaves a
    fluent sentence asking somebody to explain something, somewhere, which is
    exactly the request this feature exists to stop being sent. So a reference
    the draft named and the rewrite lost is a breach, and the draft stands.
    """
    from .guards import Breach, GuardKind, _figures

    held = {token.replace(",", "") for token in _figures(draft)}
    breaches = [
        Breach(
            GuardKind.UNSOURCED_NUMBER,
            f"The rewrite introduced '{token}', which the drafted request does not carry.",
            subject=token,
        )
        for token in _figures(polished)
        if token.replace(",", "") not in held
    ]
    breaches += [
        Breach(
            GuardKind.UNSOURCED_NUMBER,
            f"The rewrite dropped '{name}', which the drafted request names as a record concerned.",
            subject=name,
        )
        for name in dict.fromkeys(str(n).strip() for n in names if str(n).strip())
        # Only what the draft itself carried. A caller may hand over twenty
        # references where the draft names six, and demanding the other
        # fourteen would reject every rewrite of a request that was never
        # going to list them.
        if name in draft and name not in polished
    ]
    return GuardReport(tuple(breaches)).merge(check_taxpayer_facing(polished))
