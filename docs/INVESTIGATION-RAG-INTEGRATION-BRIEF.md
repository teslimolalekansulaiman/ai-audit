# Brief - Integrating the Regulatory RAG into the AI Investigation workflow

> This document records the requirement as it was given, verbatim, so the
> implementation can be read against it. It is the specification, not the
> design; the design that answers it lives beside it in
> `INVESTIGATION-RAG-INTEGRATION.md`.

---

The Regulatory RAG is now implemented. The next step is to integrate it properly into
the AI Investigation workflow.

This is critical: the RAG should not behave like a standalone legal Q&A chatbot, and the
investigation agent should not simply send every anomaly to the RAG and ask, "Is this a
violation?"

I want you to implement the investigation reasoning layer that uses:

1. deterministic validation findings,
2. deterministic reconciliation findings,
3. the underlying taxpayer documents/data,
4. regulatory RAG,
5. and additional AI-driven investigation,

to produce evidence-based investigation findings for the auditor.

Before modifying anything, inspect the existing Investigation implementation and the
Regulatory RAG you have just built. Reuse the existing architecture and do not create a
disconnected second investigation flow.

## 1. Understand the three distinct layers

The audit analysis must have three separate layers.

### Layer 1 - Validation

Validation is deterministic and rule-based. It checks the individual documents/data for
issues such as:

- missing mandatory fields,
- invalid formats,
- incorrect mathematical totals,
- invalid VAT percentages,
- malformed dates,
- duplicate records where objectively detectable,
- inconsistent invoice calculations,
- missing values,
- negative values where relevant,
- internal inconsistencies within a document,
- other deterministic document-level checks.

Validation produces structured findings.

Example:

```text
Finding:
Invoice INV-001 contains VAT of SAR 17,000 on a taxable base of SAR 100,000.

Expected VAT:
SAR 15,000.

Difference:
SAR 2,000.
```

This is a deterministic finding. The LLM should NOT be doing this arithmetic if Python can
determine it.

## 2. Layer 2 - Reconciliation

Reconciliation is also primarily deterministic and rule-based. It compares data across
sources.

For Sales, the three-way reconciliation is:

```text
Sales Register ↔ VAT Return
VAT Return ↔ Sales Invoices
Sales Invoices ↔ Sales Register
```

For Purchases:

```text
Purchase Register ↔ VAT Return
VAT Return ↔ Purchase Invoices
Purchase Invoices ↔ Purchase Register
```

Additional sources may later include:

- bank statements,
- trial balance,
- imports/exports,
- POS,
- e-invoicing data,
- customs data,
- other taxpayer documents.

Reconciliation produces structured findings such as:

```text
Sales Register total:
SAR X

VAT Return reported sales:
SAR Y

Difference:
SAR Z
```

or:

```text
Invoice INV-123 exists in the invoice dataset but does not appear in the Sales Register.
```

or:

```text
Purchase Register contains an invoice number that cannot be matched to the supplied purchase invoices.
```

Again, these findings should come from deterministic logic wherever possible.

## 3. Layer 3 - AI Investigation

This is the layer we are implementing now.

The Investigation Agent starts AFTER validation and reconciliation have produced their
results. Its job is NOT merely to repeat those results. Its job is to investigate them.

It must also be capable of finding additional issues that deterministic validation and
reconciliation did not identify.

Conceptually:

```text
Validation findings
            ↓
Reconciliation findings
            ↓
Underlying documents/data
            ↓
AI Investigation
            ↙       ↓        ↘
       hypotheses  RAG    evidence analysis
            ↓
       Investigation findings
```

The Investigation Agent should therefore have access to:

- validation findings,
- reconciliation findings,
- source documents,
- relevant transaction rows,
- invoice descriptions,
- counterparties,
- amounts,
- dates,
- taxpayer information,
- taxpayer activity/business profile if available,
- audit period,
- documents received,
- regulatory RAG,
- and previous investigation state for the case.

## 4. Do NOT constrain the investigation to existing findings

This is extremely important.

Validation and reconciliation findings are INPUTS to the investigation. They are not the
entire investigation universe.

The Investigation Agent must also inspect the underlying evidence and identify issues that
cannot be detected through simple deterministic rules.

For example, a purchase register may contain descriptions such as:

```text
Corporate football field reservation
Birthday cake for staff event
Entertainment tickets
Luxury hospitality
Personal-use items
```

A normal mathematical validation rule may find absolutely nothing wrong with these
transactions. The amounts may reconcile perfectly. The invoice may be valid. The VAT
calculations may be correct. Yet the nature of the expense may create a VAT deductibility
question under the applicable regulations.

The Investigation Agent should be able to:

1. understand the transaction description,
2. form a hypothesis,
3. query the Regulatory RAG,
4. retrieve the relevant provisions,
5. understand the regulatory conditions,
6. compare those conditions against the taxpayer evidence,
7. decide whether this is worth raising as a potential finding.

This is exactly the kind of investigation that the AI layer is intended to perform.

Do NOT hardcode specific words such as:

```text
football
cake
entertainment
hotel
```

into business rules. The AI must reason from transaction context and retrieve the
applicable regulations. These examples are only illustrative.

## 5. The Investigation Agent should work through hypotheses

Do not make the investigation agent jump immediately from anomaly → finding. Introduce an
internal hypothesis lifecycle.

Conceptually:

```text
Observation
    ↓
Hypothesis
    ↓
Regulatory retrieval
    ↓
Evidence testing
    ↓
Supported?
 ↙      ↓       ↘
Yes   Unclear    No
 ↓      ↓        ↓
Finding Request  Reject
        evidence hypothesis
```

Example:

Observation

```text
Purchase description:
"Annual staff entertainment event"
```

Hypothesis

```text
Input VAT related to this expense may be restricted or non-deductible.
```

RAG query - the Investigation Agent searches the Regulatory RAG for provisions governing
deductibility or restricted input VAT relating to this type of expense.

Retrieved regulatory condition - the RAG returns relevant provisions.

Evidence testing - the agent then checks:

- What exactly was purchased?
- For what purpose?
- What is the taxpayer's business activity?
- Was the transaction genuinely business-related?
- Is there supporting documentation?
- Does the regulation contain exceptions?
- Is there enough evidence to apply the provision?

Only after doing this should the system decide whether the hypothesis should become an
investigation finding.

## 6. Use the RAG to discover regulatory relevance - do not pre-map anomalies to Articles

Never create logic such as:

```python
if expense_type == "entertainment":
    article = 50
```

or:

```python
if invoice_missing:
    article = 53
```

That is exactly what I do not want.

The Investigation Agent should formulate a legal/regulatory retrieval query based on the
observed issue. The RAG should retrieve the applicable regulatory provision.

Known Articles that we have discussed previously may be used as test cases, but they must
not become hardcoded mappings.

## 7. The Investigation Agent needs two ways to use the RAG

Implement two distinct RAG interaction patterns.

### A. Regulation lookup for an existing anomaly

Example:

```text
Reconciliation finding:
Input VAT amount cannot be reconciled between the Purchase Register and VAT Return.
```

The agent may ask:

```text
What VAT provisions may be relevant when input VAT claimed in the VAT Return cannot be
substantiated by the underlying purchase records?
```

The RAG retrieves potentially relevant provisions. The agent then investigates whether the
actual conditions apply.

### B. Regulation-driven discovery

This is more important and must not be missed.

The agent should also be capable of using regulatory knowledge to discover issues that
deterministic checks did not flag.

Conceptually:

```text
Regulatory requirements / restrictions
              +
Taxpayer transactions/documents
              ↓
Potential regulatory issue
```

For example, the RAG may expose a regulation describing categories of restricted input
VAT. The Investigation Agent can then examine purchase descriptions and supporting
documents to determine whether any transactions appear to fall under those categories.

However: Do NOT load all regulations and tell the LLM to scan the entire dataset blindly.
Use an efficient investigation strategy. The agent should retrieve regulatory concepts
relevant to the available evidence and test them selectively.

## 8. Investigation of transaction descriptions

Transaction descriptions are an important AI investigation input. The deterministic engine
should not attempt to encode every possible semantic pattern.

The Investigation Agent may analyze:

```text
description
supplier name
customer name
amount
VAT amount
invoice date
account/category if available
related transactions
supporting documents
```

It should identify potentially unusual relationships such as:

- the transaction nature appears inconsistent with the claimed VAT treatment,
- the purchase appears unrelated to the taxpayer's business activity,
- transaction descriptions suggest restricted/non-deductible expenditure,
- descriptions suggest multiple invoices may represent staged payments,
- related transactions may represent partial payments,
- unusual combinations of supplier + description + amount,
- repeated or fragmented transactions,
- descriptions suggesting advance payment/prepayment,
- descriptions suggesting credit notes/adjustments,
- potential private/non-business use,
- other legally relevant transaction characteristics.

Do not limit the investigation to these examples. The AI should use contextual reasoning
rather than keyword rules.

## 9. Related-transaction reasoning

The Investigation Agent must be capable of identifying relationships across rows.

For example:

```text
Invoice A description:
60% of total project payment

Invoice B description:
40% of total project payment
```

The agent should recognize that these transactions may relate to the same underlying work.
It may then test:

```text
Are they from the same supplier?
Are they for the same project?
Do the amounts approximately represent 60% and 40%?
Do they total the expected contract amount?
Are they in the appropriate periods?
Is VAT treatment consistent?
Is there another invoice that causes the project to exceed 100%?
```

Use deterministic calculation after the AI identifies the potential relationship.

In other words:

```text
LLM:
recognizes semantic relationship.

Python:
tests the arithmetic.
```

Do not ask the LLM to estimate mathematical relationships that can be verified
programmatically.

## 10. Investigation must consider taxpayer/business context

Where available, the Investigation Agent should use taxpayer context such as:

```text
primary business activity
sector
taxpayer type
audit period
VAT registration information
other relevant taxpayer attributes
```

This can materially change whether a transaction appears suspicious.

Example: Purchasing sports equipment may be completely normal for a sports business but
unusual for a company whose activity has no apparent relationship to sports.

Therefore the AI should not simply classify a category as suspicious. It should reason:

```text
transaction nature
+
taxpayer business activity
+
regulatory condition
+
supporting evidence
```

Only then should it raise a potential issue.

If taxpayer activity information is unavailable, the finding must explicitly state that
the assessment cannot yet be completed and may require additional evidence.

## 11. Investigation finding lifecycle

Every hypothesis should have a state. Recommended conceptual states:

```text
candidate
investigating
supported
requires_evidence
rejected
```

These internal states do not necessarily all need to be shown in the UI. The important
principle is that a hypothesis is not automatically a finding. A final investigation
finding should only be created when there is sufficient evidence to justify showing it to
the auditor.

## 12. Evidence requirements

Every investigation finding must be grounded in evidence. A finding should include:

```text
Finding title
Issue / hypothesis
Why it was investigated
Observed evidence
Source documents / rows / invoices
Relevant regulatory provision
Regulatory requirement
Analysis
Supporting evidence
Contradicting evidence
Missing evidence
Financial exposure if determinable
Conclusion
Confidence
Regulatory citations
```

The system should preserve exact evidence references where possible.

For spreadsheet evidence, include things such as:

```text
document
sheet
row
invoice number
transaction ID
```

For PDFs:

```text
document
page
relevant excerpt/reference
```

## 13. Do not hide contradictory evidence

The Investigation Agent must actively look for evidence that could disprove its
hypothesis. This is extremely important.

For every serious hypothesis, ask:

```text
What evidence supports this?
What evidence contradicts this?
What evidence is missing?
What alternative explanation exists?
```

For example: A purchase appears unrelated to business activity. But another document may
show that it was purchased on behalf of a client under a taxable contract. That
contradictory evidence must affect the conclusion.

Do not design an agent that only searches for confirmation.

## 14. Confidence must reflect evidence quality

Do not assign arbitrary confidence percentages from the LLM. Confidence should be based on
factors such as:

```text
strength of regulatory retrieval
quality of supporting evidence
completeness of evidence
presence of contradictory evidence
clarity of regulatory condition
quality of transaction linkage
```

Use qualitative confidence initially if appropriate:

```text
High
Medium
Low
```

Do not present artificial precision such as 87% unless there is a calibrated methodology
behind it.

## 15. Possible investigation outcomes

An investigation hypothesis should result in one of the following:

```text
Confirmed / Supported finding
Potential finding - additional evidence required
Not confirmed / hypothesis rejected
Insufficient evidence
Insufficient regulatory support
```

Do not force every investigated issue into a finding. Rejected hypotheses are valuable
because they demonstrate that the AI considered and tested alternative possibilities.

## 16. Additional document requests

The Investigation Agent must be able to identify situations where it cannot resolve a
hypothesis because evidence is missing. In those cases it should recommend additional
documents/information.

Examples:

```text
contract
specific invoice
bank statement
purchase order
proof of payment
trial balance
import declaration
credit note
supporting schedule
explanation of transaction purpose
```

Again, do not hardcode these as the only document types.

The system should explain:

```text
What is missing?
Why is it needed?
Which hypothesis/finding does it help resolve?
What specifically should the auditor request?
```

Example:

```text
Request:
Contract relating to invoices INV-101 and INV-102.

Reason:
The descriptions indicate payments of 60% and 40% of a project value. The contract is
required to verify the total consideration, payment milestones and VAT treatment.
```

## 17. Investigation must support multiple audit rounds

The audit does not necessarily finish after the initial documents. The flow may be:

```text
Initial ZATCA/auditor documents
        ↓
Validation
        ↓
Reconciliation
        ↓
Investigation
        ↓
Additional documents requested
        ↓
Taxpayer response
        ↓
New documents received
        ↓
Validation again
        ↓
Reconciliation again
        ↓
Investigation again
```

The Investigation Agent must preserve investigation state between rounds.

When new documents arrive: Do not start the case from zero. Re-evaluate existing
hypotheses.

For each existing hypothesis determine:

```text
Did the new evidence support it?
Did the new evidence contradict it?
Did the new evidence resolve it?
Is more evidence still required?
Did the new documents create new hypotheses?
```

## 18. Integration with document completeness

When additional documents were requested from the taxpayer, the platform should already
know what was requested. Once documents are received, the system should compare:

```text
requested documents
vs
received documents
```

before investigation proceeds.

If a critical requested document is missing, the related investigation hypothesis should
remain unresolved. Do not pretend the case has complete evidence when requested
information was not received.

## 19. Investigation should not duplicate validation/reconciliation UI

Do not simply copy every validation and reconciliation finding into Investigation as
separate findings. Those modules already exist.

Instead, an investigation finding can reference the validation/reconciliation evidence
that triggered it.

Example:

```text
Triggered by:

REC-PUR-004
Purchase Register vs VAT Return difference: SAR 85,000
```

Then investigation adds the reasoning layer. This avoids duplicating the same finding
three times.

## 20. Findings should preserve lineage

Every investigation finding should have traceability back through the analysis.

Conceptually:

```text
Investigation Finding
      ↓
Hypothesis
      ↓
Evidence
      ↓
Validation / Reconciliation finding where applicable
      ↓
Underlying transaction/document
      ↓
Regulatory provision
```

I need this lineage because auditors must be able to understand how the platform reached
the finding.

## 21. Do not expose internal chain-of-thought

The system should store and display concise audit reasoning/evidence, not private LLM
chain-of-thought.

Expose:

```text
Evidence
Regulatory requirement
Assessment
Conclusion
```

Do not expose unrestricted hidden reasoning such as "step-by-step internal thoughts." The
reasoning shown to the auditor must be concise, professional and evidence-based.

## 22. Investigation Agent tools

Do not create one massive investigation prompt that contains every spreadsheet and every
regulation. Design the Investigation Agent so that it can use appropriate tools/functions.

Conceptually it may need capabilities such as:

```text
get_validation_findings()
get_reconciliation_findings()
get_transaction_rows()
search_transactions()
get_related_transactions()
run_calculation()
get_taxpayer_context()
search_regulations()
get_regulatory_provision()
get_document_evidence()
get_prior_hypotheses()
request_additional_evidence()
```

These are conceptual. Adapt them to the existing application architecture. Use normal
Python functions/services when sufficient. Do not create unnecessary autonomous
sub-agents.

## 23. Investigation orchestration

The investigation process should conceptually work like this:

**Step 1 - Load investigation context.** Load: case information, available documents,
validation findings, reconciliation findings, taxpayer context, existing
hypotheses/findings.

**Step 2 - Prioritize deterministic findings.** Assess validation/reconciliation findings
and determine which warrant investigation. Not every small discrepancy requires expensive
AI reasoning. Create prioritization based on materiality, regulatory relevance, anomaly
type and available evidence.

**Step 3 - Generate investigation hypotheses.** Generate plausible, testable hypotheses. A
hypothesis must be specific enough that evidence can support or reject it.

Bad:

```text
Something may be wrong with purchases.
```

Good:

```text
Input VAT claimed on certain employee-entertainment purchases may not satisfy the
regulatory conditions for deduction.
```

**Step 4 - Investigate source evidence.** Retrieve relevant transactions/documents.

**Step 5 - Use Regulatory RAG.** Retrieve the applicable provisions.

**Step 6 - Translate regulation into testable conditions.** Example concept:

```text
Regulation requires A, B and C.

Evidence confirms A.
Evidence contradicts B.
No evidence available for C.
```

**Step 7 - Test the hypothesis.** Include supporting and contradictory evidence.

**Step 8 - Perform deterministic verification.** Where the hypothesis includes
calculations, transaction grouping, percentages, thresholds or reconciliation, use Python.

**Step 9 - Determine outcome:**

```text
supported
requires_evidence
rejected
insufficient_evidence
insufficient_regulatory_support
```

**Step 10 - Produce structured investigation finding.** Only expose appropriate findings
to the auditor.

## 24. Investigation should use RAG as evidence, not authority to invent rules

The RAG retrieves regulatory evidence. The LLM reasons over it. The LLM must not extend
the retrieved regulation beyond what it reasonably supports.

The agent should distinguish between:

```text
Explicit regulatory requirement
Reasonable interpretation
Investigation hypothesis
```

These are not the same thing.

## 25. Materiality and prioritization

The AI should not flood the auditor with dozens of immaterial findings. Where possible
use:

```text
financial exposure
frequency
number of affected transactions
regulatory severity
evidence strength
systematic vs isolated issue
```

to help prioritize findings. Do not invent financial exposure when it cannot be
calculated. Use deterministic calculations to calculate exposure where possible.

## 26. Group similar findings

If 150 invoices have the same issue, do not necessarily create 150 top-level findings.
Create a consolidated finding such as:

```text
Potential incorrect VAT treatment affecting 150 purchase invoices
```

Then allow the auditor to inspect the affected transactions.

The finding should contain:

```text
number of affected transactions
total value
potential VAT exposure
sample transactions
full affected transaction list
regulatory basis
```

This will make the investigation usable.

## 27. UI integration

The current Investigation UI should remain clean. Do not dump the entire AI reasoning
under every card.

Keep the existing approach where:

```text
Investigation card
→ View details
→ right-side detail panel
```

The details should open on the right rather than expanding underneath the card.

The detail view should contain:

```text
Finding summary
Observed evidence
Regulatory basis
Assessment
Financial exposure
Affected transactions
Supporting evidence
Contradicting evidence
Missing evidence
Recommended next action
```

The auditor must be able to record a decision. At minimum:

```text
Confirm
Not Confirm
```

If the existing UI uses another equivalent naming convention, preserve consistency.

The auditor's decision must not overwrite the AI conclusion. Store:

```text
AI assessment
Auditor decision
Auditor comments if provided
```

separately.

## 28. Auditor challenge / Ask about this finding

The auditor should be able to challenge or question a finding. The case chat/Ask About
This Case capability should be able to receive the finding context.

For example:

```text
Why did you flag this?
What evidence supports this?
Which regulation did you use?
Show me the affected invoices.
Could this transaction be legitimate?
What happens if I exclude these invoices?
What additional document should I request?
```

The answer must use the same evidence and Regulatory RAG architecture. Do not create a
second inconsistent reasoning system just for chat.

## 29. Investigation summary

At the top of the Investigation section, provide a concise summary such as:

```text
12 hypotheses investigated
4 supported findings
3 potential findings requiring additional evidence
5 rejected/not supported
Potential VAT exposure: SAR X
```

Only calculate financial exposure where deterministically possible. Allow the auditor to
drill into the findings.

## 30. Investigation output should feed the Audit Report

Supported/confirmed investigation findings should become structured inputs into the Audit
Report module. The report-generation layer should not independently rediscover the issues.

Conceptually:

```text
Validated Investigation Finding
          ↓
Audit Report drafting
```

The report should receive:

```text
finding
facts/evidence
financial exposure
regulatory citations
auditor decision
```

This preserves consistency between investigation and final report.

## 31. Important distinction between AI finding and auditor confirmation

The AI provides decision support. Therefore distinguish:

```text
AI assessment:
Supported finding

Auditor decision:
Confirmed
```

or:

```text
AI assessment:
Supported finding

Auditor decision:
Not confirmed

Auditor rationale:
...
```

This feedback should be stored. Do not automatically change the RAG or regulatory rules
because an auditor disagrees with one finding.

## 32. Avoid one-shot analysis

Do not build this as:

```text
send all Excel files + regulations to LLM
→ ask "find issues"
→ parse answer
```

That architecture is unacceptable. The investigation must be:

```text
structured
tool-based
evidence-grounded
iterative
auditable
reproducible where deterministic logic applies
```

Use the LLM where semantic reasoning is genuinely needed. Use Python/SQL for calculations
and deterministic comparisons. Use RAG for regulatory retrieval.

## 33. Avoid excessive autonomous agents

Do not introduce ten agents for:

```text
invoice agent
purchase agent
sales agent
regulation agent
math agent
etc.
```

unless there is a demonstrated architectural need.

For this PoC, prefer one Investigation Agent/orchestrator with well-defined tools and
services. The Regulatory RAG is a capability used by the investigation process, not
necessarily a separate autonomous agent.

## 34. Performance and token discipline

The registers may contain many thousands of rows. Do not dump 5,000 or 50,000
transactions into one LLM prompt.

Use:

```text
deterministic filtering
aggregation
candidate selection
batching
semantic search where appropriate
targeted LLM analysis
```

The system should first narrow the investigation space. For example:

```text
50,000 purchase rows
       ↓
Python/rules identify relevant subsets
       +
AI semantic candidate discovery
       ↓
500 candidates
       ↓
grouping/classification
       ↓
targeted investigation
```

The numbers above are illustrative, not fixed thresholds. Design the system to scale
sensibly.

## 35. AI semantic scanning must also be controlled

I do want the Investigation Agent to discover issues beyond deterministic findings. But do
not respond by sending every row individually to an LLM.

Design an efficient approach for semantic investigation of transaction descriptions.
Assess strategies such as:

```text
batch classification
semantic clustering
embedding-based candidate retrieval
LLM analysis of grouped descriptions
targeted regulatory searches
```

Choose the simplest approach that provides reliable investigation quality. Explain the
selected approach.

## 36. Example end-to-end flow

Example only - do not hardcode this scenario.

The Purchase Register contains:

```text
Invoice: P-880
Supplier: ABC Events
Description: Annual management team entertainment event
Base amount: 40,000
VAT: 6,000
```

Validation:

```text
No issue.
Calculation is correct.
```

Reconciliation:

```text
No issue.
Invoice matches Purchase Register and VAT Return.
```

If the platform stopped here, the transaction would appear clean.

AI Investigation:

```text
Observation:
Expense description appears to relate to entertainment.

Hypothesis:
Input VAT may be restricted depending on the applicable regulation and transaction purpose.

RAG query:
Retrieve provisions governing deductibility/restriction of input VAT associated with
entertainment or employee-related expenditure.

Regulatory evidence:
[RAG result]

Taxpayer context:
[Business activity]

Evidence reviewed:
Invoice
Description
Supplier
Available supporting records

Assessment:
[Evidence-based assessment]

Outcome:
Potential finding / supported / rejected / requires additional evidence.
```

This demonstrates why AI Investigation is separate from validation and reconciliation.

## 37. Example using an existing reconciliation finding

Reconciliation identifies:

```text
Purchase Register VAT:
SAR 2,100,000

VAT Return input VAT:
SAR 2,350,000

Difference:
SAR 250,000
```

The Investigation Agent should not simply repeat:

```text
There is a SAR 250,000 difference.
```

It should investigate:

```text
What transactions explain the difference?
Are invoices missing?
Are there period/timing differences?
Could this relate to imports?
Could this relate to reverse-charge transactions?
Could credit notes explain it?
Are there prior-period corrections?
Does the regulatory framework allow any of these explanations?
What evidence would distinguish among them?
```

Then generate hypotheses and test them.

## 38. Hypothesis ranking

When multiple explanations exist, keep more than one hypothesis alive initially.

Example:

```text
Difference in input VAT may result from:

H1 - Missing purchase invoices
H2 - Timing difference
H3 - Imported services / reverse charge
H4 - Prior-period correction
H5 - Incorrect VAT claim
```

Investigate evidence before choosing one. Do not anchor immediately on the first plausible
explanation.

## 39. Investigation memory/state model

Design a structured representation for investigation state.

Conceptually:

```text
investigation_run
hypothesis
evidence_reference
regulatory_reference
finding
document_request
auditor_decision
```

Exact database design should follow the existing architecture. The important requirement
is that investigation history is preserved across rounds and can be audited.

## 40. Observability

Log enough information to debug why an investigation finding was generated. For each
investigation run capture where appropriate:

```text
case
input finding IDs
hypotheses generated
tools called
documents queried
transactions examined
regulatory queries
retrieved provisions/citation IDs
deterministic calculations invoked
hypothesis outcomes
final finding IDs
token usage
latency
model used
```

Do not expose internal LLM chain-of-thought. Use structured trace information instead.

## 41. Evaluation framework

Before declaring this investigation layer complete, create test cases. Use
synthetic/unbiased test scenarios. Do not only test the examples we have previously
discussed.

Include cases where:

```text
Validation finds issue → investigation confirms.
Reconciliation finds issue → investigation explains.
Reconciliation difference has legitimate explanation → hypothesis rejected.
No deterministic issue → AI discovers contextual regulatory issue.
AI suspects issue → regulation does not support it → reject.
Regulation potentially applies → evidence incomplete → request evidence.
Strong anomaly → contradictory document clears the taxpayer.
Related transactions require semantic linking.
Multiple plausible hypotheses exist.
No finding exists at all.
```

The system must demonstrate that it can both raise and reject hypotheses.

A good investigation system is not one that generates the most findings. It is one that
generates the most defensible findings.

## 42. Acceptance criteria

I will consider this first Investigation + RAG integration acceptable when I can take a
case containing:

```text
VAT Return
Sales Register
Purchase Register
Invoices
```

and the platform performs:

```text
1. deterministic validation,
2. deterministic reconciliation,
3. passes those findings to the Investigation Agent,
4. investigates relevant findings rather than merely repeating them,
5. independently analyzes transaction context/descriptions for potential issues not
   captured by rules,
6. forms hypotheses,
7. retrieves regulations through the Regulatory RAG,
8. compares regulatory conditions with the actual evidence,
9. uses deterministic tools for calculations,
10. considers contradictory evidence,
11. rejects unsupported hypotheses,
12. requests additional evidence where appropriate,
13. produces structured findings with exact evidence and regulatory citations,
14. allows the auditor to Confirm or Not Confirm each finding,
15. preserves investigation state for subsequent document rounds,
16. feeds confirmed findings into the Audit Report.
```

## 43. What I want you to do now

First inspect:

```text
the existing Validation implementation,
the existing Reconciliation implementation,
the Investigation implementation,
the Regulatory RAG implementation,
the current case/document model,
and the current Investigation UI.
```

Then define how they should connect.

Do NOT rewrite functioning Validation or Reconciliation logic simply to fit the AI layer.
Use their structured results as investigation inputs.

Then implement the Investigation Agent integration incrementally.

Before you consider the work complete, show me:

1. the final investigation architecture,
2. the exact flow from Validation/Reconciliation → Investigation → RAG → Finding,
3. tools/functions available to the Investigation Agent,
4. hypothesis data structure,
5. finding data structure,
6. how transaction semantic investigation works,
7. how the RAG is called,
8. how calculations are delegated to Python,
9. how contradictory evidence is handled,
10. how additional-document requests work,
11. how investigation state works across rounds,
12. how auditor Confirm / Not Confirm works,
13. how findings feed the Audit Report,
14. tests performed,
15. known limitations.

---

**Most importantly:**

Validation identifies deterministic issues. Reconciliation identifies cross-source
discrepancies. Investigation explains, challenges, extends and tests those findings - and
can discover additional contextual/regulatory issues that rules alone cannot identify.
Regulatory RAG provides the legal evidence used during that investigation.

**Do not collapse these three layers into one.**
