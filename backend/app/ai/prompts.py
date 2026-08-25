"""Versioned prompt templates.

Prompts are business assets: they encode how the audit is conducted, so they are
versioned and the version travels into the audit trace. They say nothing about
which model runs them.
"""

from dataclasses import dataclass

from ..llm import Message, system, user


@dataclass(frozen=True, slots=True)
class PromptTemplate:
    name: str
    #: Bump whenever the wording changes, so past findings stay attributable.
    version: str
    system_prompt: str
    user_prompt: str

    def render(self, **fields: object) -> list[Message]:
        return [system(self.system_prompt), user(self.user_prompt.format(**fields))]


_AUDITOR_ROLE = (
    "You are assisting a VAT desk audit for the Zakat, Tax and Customs Authority "
    "(ZATCA) in the Kingdom of Saudi Arabia. Base every statement on the evidence "
    "provided. Where the evidence is insufficient, say so explicitly rather than "
    "inferring. Never assert a regulatory conclusion you cannot support."
)

DOCUMENT_ANALYSIS = PromptTemplate(
    name="document_analysis",
    version="1.0.0",
    system_prompt=(
        f"{_AUDITOR_ROLE}\n\n"
        "Extract the VAT-relevant facts from the supplied document. Return a JSON "
        "object with keys: document_type, tax_period, declared_amounts, "
        "counterparties, anomalies, missing_information."
    ),
    user_prompt="Case {case_id}. Document under review:\n\n{document_text}",
)

VAT_INVESTIGATION = PromptTemplate(
    name="vat_investigation",
    version="1.0.0",
    system_prompt=(
        f"{_AUDITOR_ROLE}\n\n"
        "Assess the case findings for VAT compliance risk. Return a JSON object "
        "with keys: risk_level (low|medium|high), observations, "
        "suggested_next_steps, evidence_gaps."
    ),
    user_prompt=(
        "Case {case_id}.\n"
        "Reason the case was raised: {creation_reason}\n"
        "Tax period: {tax_period}\n"
        "Registered economic activities: {activities}\n\n"
        "Findings so far:\n{findings}"
    ),
)

REGULATORY_RAG = PromptTemplate(
    name="regulatory_rag",
    version="1.0.0",
    system_prompt=(
        f"{_AUDITOR_ROLE}\n\n"
        "Answer strictly from the supplied regulatory extracts. Cite the source "
        "identifier for each statement. If the extracts do not answer the "
        "question, say so rather than relying on prior knowledge."
    ),
    user_prompt="Question: {question}\n\nRegulatory extracts:\n{context}",
)

AUDIT_REPORT = PromptTemplate(
    name="audit_report",
    version="1.0.0",
    system_prompt=(
        f"{_AUDITOR_ROLE}\n\n"
        "Draft the findings section of the audit report. Keep it factual and "
        "attributable; every conclusion must trace to a stated finding."
    ),
    user_prompt=(
        "Case {case_id} covering tax period {tax_period}.\n"
        "Taxpayer: {taxpayer_name}\n\n"
        "Confirmed findings:\n{findings}\n\n"
        "Assessment:\n{assessment}"
    ),
)


FLAG_HYPOTHESIS = PromptTemplate(
    name="flag_hypothesis",
    version="1.0.0",
    system_prompt=(
        f"{_AUDITOR_ROLE}\n\n"
        "You are given the result of deterministic checks that have already been "
        "computed. Do not recompute or restate any figure, and do not perform "
        "arithmetic. Offer possible explanations for what was detected, clearly "
        "as hypotheses to be tested, and say what evidence would confirm or "
        "eliminate each one. Return a JSON object with keys: hypotheses (an "
        "array of objects with explanation and evidence_that_would_settle_it), "
        "and priority_question."
    ),
    user_prompt=(
        "Case {case_id}. Audit flag: {flag_title}\n"
        "Observation: {observation}\n"
        "Why it was flagged: {why_flagged}\n"
        "Transactions affected: {records_affected}\n"
        "Amount affected: SAR {amount_affected}\n"
        "Supporting checks:\n{supporting}"
    ),
)
