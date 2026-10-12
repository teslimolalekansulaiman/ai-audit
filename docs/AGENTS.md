# The agents, and the models behind them

Every model call this platform makes is attributable: it carries an **agent**
name, a **role**, and a **prompt version**, and it is written to `llm_traces`
before the answer is used. This document lists all of them.

Generated from the code rather than from memory - the agent names below are the
strings that reach `CallContext(agent=...)`, which are the same strings
`/api/llm/usage?by=agent` groups on.

---

## 1. What "agent" means here

Two shapes, one contract.

**Declared agents** subclass `Agent` (`app/ai/agents.py`) and carry an
`AgentSpec`: a name, a role, a versioned prompt, and a capability requirement.
There are **13**.

```python
@dataclass(frozen=True)
class AgentSpec:
    name: str
    role: ModelRole
    prompt: prompts.PromptTemplate
    requires: CapabilityRequirement
```

**Function-style agents** call `LLMService.complete()` directly with their own
`CallContext`, usually through a module-local `_complete` helper that pins the
role for that module. There are **14**.

The distinction is historical, not architectural - both produce the same trace
record, and both are bound by the same rules in §6. **27 distinct agent names**
in total, plus **2 embedding purposes** (§5).

---

## 2. The roles

A role is a *workload*, not a model. Nothing in the application names a model;
the adapter layer resolves one (working rule 6).

| Role | Serves |
|---|---|
| `AUDIT_REASONING_MODEL` | Judgement about an audit - hypotheses, challenges, findings |
| `DOCUMENT_ANALYSIS_MODEL` | Comprehension of a document - reading registers, emails, replies |
| `RAG_GENERATION_MODEL` | Answering from retrieved regulation, and nothing else |
| `REPORT_GENERATION_MODEL` | Drafting prose an auditor will sign |
| `CLASSIFICATION_MODEL` | Applying stated criteria to many short pieces of text |
| `SAMPLE_DRAFTING_MODEL` | Inventing sample material for an auditor to edit |
| `CASE_CHAT_MODEL` | Answering an auditor's question about the case in front of them |
| `TRANSLATION_MODEL` | Putting the email an auditor is writing into Arabic, under the original |
| `EMBEDDING_MODEL` | Vectors for the regulatory corpus |

`DOCUMENT_ANALYSIS` is separate from `AUDIT_REASONING` on purpose: a deployment
can put a cheaper long-context model on reading and keep its strongest one for
the reasoning that follows.

`SAMPLE_DRAFTING` is separate from both because it is the one workload that is
not audit work at all. No taxpayer data reaches it, nothing it returns is
relied on, and every field it produces is editable in a form before a case
exists - so it is worth the cheapest model that returns a JSON object, and a
role is how a deployment gets to say so.

`TRANSLATION` is separate because the answer is the auditor's own letter in
another language, while they watch the box: worth the quickest model that
writes good Arabic. Every figure in the email is checked against the
translation in Python, and a translation that loses or changes one is refused
with the figures named rather than put in the box (`app/ai/translation.py`).

### How a role gets a model

`LLMSettings.resolve_model()` (`app/llm/config.py:412`) falls through, first
match wins:

1. `LLM_ROLE_OVERRIDES['<ROLE>'].model`
2. the role's own env var - `LLM_AUDIT_REASONING_MODEL`, `LLM_EMBEDDING_MODEL`, …
3. the platform model (e.g. `HUMAIN_MODEL`)
4. `LLM_DEFAULT_MODEL`

No match raises `LLMConfigurationError` naming all four. **A role can never
silently have no model** - but note that steps 3 and 4 mean a role with no
override of its own is *not* unconfigured, it is served by the default. That is
why every role below resolves to the same model today.

---

## 3. Model configuration

From `deploy/environments.sh`, resolved through `resolve_model()`:

| | **dev** |
|---|---|
| Branch / service | `dev` → `eaudit-dev` |
| Gateway | `https://pulse.deloitte.com` |
| `AUDIT_REASONING_MODEL` | `gpt-5` |
| `DOCUMENT_ANALYSIS_MODEL` | `claude-sonnet-4-6` |
| `RAG_GENERATION_MODEL` | `gpt-5` |
| `REPORT_GENERATION_MODEL` | `gpt-5` |
| `CLASSIFICATION_MODEL` | `claude-sonnet-4-6` |
| `SAMPLE_DRAFTING_MODEL` | `claude-sonnet-4-6` |
| `CASE_CHAT_MODEL` | `claude-sonnet-4-6` |
| `EMBEDDING_MODEL` | `gemini-embedding-2` @ 3072 |
| Max output tokens | `8000` |
| Fallback model | none |

**Four of the seven generation roles now name their own model.** Reading,
classification, sample drafting and the case chat are on `claude-sonnet-4-6`;
audit reasoning, retrieved-law answering and report drafting stay on the
platform model. That was not a decision until recently: the per-role variables
were read by the settings and never reached the service, so naming a model for
a role computed a value and discarded it. They are wired now, and splitting a
role is one line in `environments.sh` - no agent knows.

The split follows what is checked rather than what is cheap. Classification
returns labels and every figure after it is summed in Python from the rows it
named; the chat's answer is guarded four ways before an auditor sees it;
sample drafting touches no taxpayer. Reading is the one taken on latency
alone, and its instruments are `business_divergence`, which still reasons and
cross-checks the profile, and the sweep's own unclassified proportion.

Two things worth knowing about the numbers above:

- **`MAX_OUTPUT_TOKENS` bounds thinking as well as answering**, and the
  thinking is spent first. Lowering it does not shorten answers, it removes
  them: the call returns HTTP 200, `finish_reason: "length"` and an empty
  string, which the platform reads as a model that would not answer. The floor
  has been met twice - at 400, and at 3000 where 41 calls returned nothing at
  all, 26% of them hypotheses. It is 8000 for that reason, and the right lever
  for latency is to direct the thinking (`REASONING_EFFORT`) rather than to pay
  for less room to do it in.
- **Embeddings are bound to the model that produced them.** A corpus embedded
  under one model is not readable by another - the vectors do not convert, they
  stop matching. Changing the embedding model means re-ingesting the corpus.

---

## 4. The agent catalogue

`requires` is what the agent *declares*. Capabilities are also **implied from
the call** (`app/llm/service.py:140`) - passing `tools` implies
`TOOL_CALLING`, `json_output=True` implies `JSON_OUTPUT` - so a blank
`requires` is not a gap where the call implies what it needs.

### 4.1 `AUDIT_REASONING_MODEL` - 13 agents

| Agent | Where | Prompt (ver) | What it does |
|---|---|---|---|
| `account_roles` | `ai/agents.py` | `account_roles` 1.0.0 | Proposes what each trial-balance account is for. A proposal only: every role is checked against the real taxonomy, an auditor confirms, and no figure is computed until they have. |
| `analytical_enquiry` | `ai/agents.py` | `analytical_enquiry` 1.0.0 | Asks what the figures themselves raise, with no rule in hand. The only agent shown the case's totals - so every number it writes is stripped from the reply. |
| `business_divergence` | `ai/agents.py` | `business_divergence` 1.0.0 | Compares what was registered against what the register shows. Asked only whether they *could* be the same business, never whether anything is wrong. |
| `flag_hypothesis` | `ai/agents.py` | `flag_hypothesis` 1.0.0 | Explains a flag the deterministic layer raised. Receives the computed summary only - never a register - and is stored apart from every measured value. |
| `vat_investigation` | `ai/agents.py` | `vat_investigation` 1.0.0 | Assesses compliance risk from the findings gathered so far. |
| `investigator` | `ai/investigator.py:273` | `investigator` 1.0.0 | Proposes hypotheses for a cluster of anomalies. |
| `challenger` | `ai/investigator.py:339` | `challenger` 1.0.0 | Argues the hypothesis is wrong, from its own context. |
| `adjudicator` | `ai/investigator.py:385` | `adjudicator` 1.0.0 | Writes the finding, checks it, grades it from the run's own record. |
| `hypothesis` | `investigation/coordinator.py:527` | `hypothesis` 1.0.0 | The coordinator's own explanation step. |
| `challenger` | `investigation/coordinator.py:613` | `challenger` 1.0.0 | Same name, second call site - argues the explanation is wrong. |
| `sweep-screening` | `ai/sweep.py:648` | `article_screening` 1.0.0 | Every article in the corpus, judged against what the file contains. |
| `sweep-examination` | `ai/sweep.py:698` | `article_examination` 3.0.0 | Every rule an article states, and how each would be tested. |
| `authored_rule` | `ai/rule_builder.py` | `authored_rule` 1.0.0 | Reads a check an auditor wrote in their own words and says which of three things it is: a measurement the engine can run, criteria the classifier can apply, or neither - naming what is missing. Returns a choice and the fields it takes, never a program, and nothing it proposes runs before the auditor approves the read-back. |

> Counting note: 13 rows, 12 distinct names - `challenger` is used at two call
> sites and aggregates as one agent in `/api/llm/usage`.

### 4.2 `DOCUMENT_ANALYSIS_MODEL` - 6 agents

| Agent | Where | Prompt (ver) | What it does |
|---|---|---|---|
| `document_analysis` | `ai/agents.py` | `document_analysis` 1.0.0 | Extracts VAT-relevant facts from a submission. The only agent declaring `document_understanding`. |
| `evidence_reviewer` | `ai/agents.py` | `evidence_reviewer` 1.0.0 | Reads the narrative text in all of a case's documents. Every reading quotes the words it came from and names the passage, and both are verified against what was sent. |
| `description_sweep` | `ai/agents.py` | `description_sweep` 1.0.0 | Reads a register against what the business appears to do - "what here would make somebody ask a question?". Returns groups, and names lines rather than counting them. |
| `business_profile` | `ai/agents.py` | `business_profile` 1.0.0 | Derives what a taxpayer sells from their sales register. **Deliberately never shown the registered activity** - blind derivation is what makes the later cross-check mean anything. |
| `asked_for` | `ai/agents.py` | `asked_for` 1.1.0 | Reads an auditor's email and lists what it asks the taxpayer for - once, where the email is written out in both languages. |
| `taxpayer_reply` | `ai/agents.py` | `taxpayer_reply` 2.0.0 | Reads a taxpayer's reply against the asks. Reports what was said, never what to make of it. |

### 4.3 `RAG_GENERATION_MODEL` - 4 agents

| Agent | Where | Prompt (ver) | What it does |
|---|---|---|---|
| `regulatory_rag` | `rag/answering.py:331` | `regulatory_rag` 2.0.0 | Answers from what was retrieved and nothing else. With no grounded answer it says so and returns the passages. |
| `regulatory_assessment` | `rag/answering.py:414` | `regulatory_assessment` 1.0.0 | Assesses one measured observation against the provisions retrieved for it. |
| `vat_lawyer` | `investigation/coordinator.py:677` | `regulatory_assessment` 1.0.0 | What the retrieved regulation requires, or nothing. Reuses the assessment prompt. |
| `rag_rerank` | `rag/reranking.py:65` | *(none - inline)* | Scores `(citation_id, text)` pairs against the question. Empty on any failure. |

> `rag_rerank` is the one agent with **no versioned prompt template**: it builds
> its messages from a module-level `_INSTRUCTION` and passes no
> `prompt_version`, so its traces cannot be grouped by prompt version. Worth
> fixing if prompt provenance matters for reranking.

### 4.4 `CLASSIFICATION_MODEL` - 1 agent

| Agent | Where | Prompt (ver) | What it does |
|---|---|---|---|
| `sweep-classification` | `ai/sweep.py` | `line_classification` 1.1.0 | Criteria applied to register lines, forty at a time, with the amounts stripped before they are sent. The largest phase of a round by call count. Returns labels only - every figure that follows is summed in Python from the rows it named, so a wrong label is a wrong population with the shortfall reported, not a wrong number. |

### 4.5 `SAMPLE_DRAFTING_MODEL` - 1 agent

| Agent | Where | Prompt (ver) | What it does |
|---|---|---|---|
| `case_draft` | `ai/agents.py` | `case_draft` 1.0.0 | Drafts a fictitious taxpayer and case for an auditor to review and edit. Declares `max_output_tokens=1500` - the only agent that bounds its own answer, because a dozen short fields stay a dozen short fields whatever a deployment configures. |

### 4.5b `TRANSLATION_MODEL` - 1 agent

| Agent | Where | Prompt (ver) | What it does |
|---|---|---|---|
| `email_translation` | `ai/agents.py` | `email_translation` 1.0.0 | Puts the email an auditor is writing to the taxpayer into Arabic, for the form to show under the original. Every figure in the email must come back as written: checked in Python (`ai/translation.py`), asked once more with the figures named, then refused rather than put in the box. Nothing is stored. |

### 4.6 `CASE_CHAT_MODEL` - 1 agent

| Agent | Where | Prompt (ver) | What it does |
|---|---|---|---|
| `case_chat` | `ai/chat.py` | `case_chat` 1.1.0 | Answers an auditor's question about the case in front of them. Tool-calling and read-only, with one bounded retry on a rejected answer. |

The only role whose output is checked before anybody sees it, and that is why
it is a role. Arithmetic is recomputed in exact decimal *before* the model is
asked anything - a model asked to check a figure will often simply agree - and
four guards then run over the answer in Python: a figure that is not in the
case, a figure described as something it is not, a citation resolving to
nothing, an article number nobody retrieved. Each is caught and the answer is
asked for again, once.

So a deployment can trade capability for speed here and have the trade cost a
retry rather than a wrong answer an auditor acts on. It cannot make that trade
on `AUDIT_REASONING`, where nothing checks the result - which is exactly why
the chat no longer shares that role. Watch the guard-failure rate rather than
the latency: a model that trips a guard costs two calls and gains nothing.

### 4.7 `REPORT_GENERATION_MODEL` - 3 agents

| Agent | Where | Prompt (ver) | What it does |
|---|---|---|---|
| `audit_report` | `ai/agents.py` | `audit_report` 1.0.0 | Drafts the findings section. **The only agent calling `json_output=False`** - it returns prose, so declaring `JSON_OUTPUT` would be the bug, and its empty `requires` is correct. |
| `letter_framing` | `ai/drafting.py:197` | `letter_framing` 1.0.0 | Frames a letter to the taxpayer. |
| `report_narrative` | `ai/drafting.py:269` | `report_narrative` 1.0.0 | Drafts one narrative section **from auditor-approved findings only**. |

---

## 5. Embeddings

Not agents - they go through `LLMService.embed()` and carry a *purpose* in
place of an agent name:

| Purpose | Where | What it embeds |
|---|---|---|
| `rag_ingest` | `rag/embeddings.py` | Corpus chunks, at ingestion |
| `rag_retrieve` | `rag/embeddings.py` | The query, at retrieval |

Dev sends **one text per request** (`EMBEDDING_BATCH_SIZE=1`) at a concurrency
of 16, because the gateway returns exactly one vector for any batch size - sent
64 it embeds the first and discards the rest, with HTTP 200 and a well-formed
body. Nothing in the response says so, and the corpus would have ended up a
sixty-fourth of its size looking perfectly ingested.

---

## 6. What constrains every agent

From `CLAUDE.md`, each enforced by a test:

- **No arithmetic by model.** Calculations, equality, percentages, aggregation,
  duplicate scoring, dates and VAT are Python. The model chooses the question;
  the engine answers it. `analytical_enquiry` has every number stripped from its
  reply for exactly this reason.
- **No confidence numbers from a model.** Evidence grade is derived in Python
  from the tool-call record. An AI-proposed evidence request carries a priority
  and a stated reason, never a rating.
- **No invented citations.** `app/ai/regulation.py` returns nothing until a real
  corpus is connected, and that is the correct answer.
- **No provider knowledge outside the adapter layer.** No SDK, model name, base
  URL or provider literal in agents, prompts, RAG or business logic
  (`tests/test_llm_architecture.py`).
- **Structure is deterministic; meaning is not.** Percentages, durations, dates
  and document references are patterns and belong in Python. Whether a purchase
  is hospitality is the investigator's.

---

## 7. Concurrency and failure

Enrichment runs hypotheses and citation retrieval **at the same time** - neither
reads the other (`app/investigation/service.py`):

| Bound | Value | Why |
|---|---|---|
| `HYPOTHESIS_CONCURRENCY` | 12 | Gateway-bound. Lower it if the gateway starts refusing; refusals show as errors against `AUDIT_REASONING_MODEL`, not as silence. |
| `CITATION_CONCURRENCY` | 4 | **Pool-bound, not gateway-bound.** A retrieval holds a session from its embedding through its vector search and the trace sink opens a second beside it, so *n* retrievals want `1 + 2n` connections against a pool of 15. Raising this means raising the pool. |

Each hypothesis task reads back **its own** trace id from a context variable
(`app/observability.py`), not the sink's most recent one - which stops meaning
"mine" the moment two calls overlap. Wrong provenance is worse than missing
provenance, because it reads as a fact about which model said what.

**Recording a call cannot destroy the call.** `LLMService._record` awaits its
sink inside a guard: a sink that cannot write logs the loss under the role and
agent that lost it, and the caller is never told. Without that, a pool timeout
raised out of the completion into the caller's "the model did not answer"
handler and discarded content that was already paid for.

A model failing on one flag costs that flag its hypothesis and nothing else.
The round stands; citations are retrieved regardless.

---

## 8. Seeing what actually ran

```
GET /api/llm/usage?days=30&by=agent
```

`by` accepts a comma-separated closed set: `role`, `model`, `agent`, `case`,
`prompt_version`, `day`. It reports calls, tokens, latency and error rate per
group, from `llm_traces` - i.e. from what the calls actually did.

Two deliberate omissions: there is **no cost figure** (a price per token is not
something the platform is told, and multiplying by a rate nobody supplied would
manufacture the most quotable number on the page), and `error_rate` is `null`
rather than `0.0` when there were no calls. Unreported token counts stay `null`
rather than becoming zero.

Error messages are truncated to 300 characters, because a gateway's error text
can quote the request back and a report prompt carries taxpayer figures.
