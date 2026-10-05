# AI E-Audit Platform

Case management for **ZATCA VAT desk audits** in the Kingdom of Saudi Arabia.

The platform tracks audit cases from intake through to report creation: who the
taxpayer is, why the case was raised, which period is under audit, who is
assigned to it, and how long it has sat at its current stage.

## Stack

| Layer     | Technology                                          |
| --------- | --------------------------------------------------- |
| Frontend  | React 19, TypeScript, Vite, Tailwind CSS v4         |
| Backend   | Python 3.11, FastAPI, SQLAlchemy 2 (async), Pydantic v2 |
| Database  | PostgreSQL 16, Alembic migrations                   |
| AI / LLM  | HUMAIN-first, provider-agnostic; LiteLLM as the model abstraction |

## Quick start

### With Docker

```bash
cp .env.example .env      # adjust POSTGRES_PASSWORD
docker compose up --build
```

- App: <http://localhost:5173>
- API docs: <http://localhost:8000/docs>

The backend applies migrations and loads ten demo cases on first boot; the seed
is a no-op once the database already holds cases.

No credentials are needed. `.env.example` leaves `LLM_TARGET=echo`, and every
rule, the exception log, reconciliation and the reports are deterministic
Python that runs in full without a model. Only the AI investigator and the case
chat want one, and without it they say so rather than failing. Point them at a
model when you have one - see [docs/RUNNING-WITH-A-MODEL.md](docs/RUNNING-WITH-A-MODEL.md).

### Auditing your own register

The engine reads whatever column names a real export happens to use, so a
register from any accounting system can be attached as-is:

1. Open a case, or create one - the tax period you give it is the period every
   cut-off rule measures against.
2. **Data & Documents** → drop the workbook in. Every sheet of every workbook is
   read and identified on its own, so a whole pack can arrive as one file.
3. **Confirm what each sheet holds.** The detection proposes a document type
   with its confidence and reasoning; nothing is analysed until you accept it or
   correct it. This is deliberate: a sheet analysed as the wrong document type
   produces findings that look real.
4. **Validation & Calculations** - the rules run against what is attached. Read
   the two panels above the findings first: what the documents *are*, and what
   they *gave the rules to check*. A file supplying eight of fourteen declared
   fields will pass a great many checks, and each of those passes covers a
   narrower file than it appears to.

A worked example, from a real 78-line purchase register with no treatment
column and anonymised suppliers: 9 of 27 phase-1 rules reach a verdict, three
document observations explain why a whole screen of identifier findings is
about the file rather than the taxpayer, and 166 exceptions consolidate to 4
causes.

Uploads are capped at 10 MB per file, in the application and in the nginx
proxy alike.

### Without Docker

**Database**

```bash
createdb audit
export DATABASE_URL="postgresql+psycopg://audit@localhost:5432/audit"
```

**Backend**

```bash
cd backend
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"

alembic upgrade head        # create the schema
python -m app.seed          # load the demo cases this database is missing
#                             --only "test case" for just the SLA scenarios,
#                             --reset to wipe and reload
uvicorn app.main:app --reload
```

**The investigation demo**

With the API running, load a complete two-round investigation into one case:

```bash
python -m app.demo.seed_investigation
```

It uploads a generated VAT return and sales/purchase registers (1,877 and 918
rows, with fourteen documented defects planted in them), runs the initial
round, approves two evidence recommendations, raises and sends a taxpayer
request, receives a deliberately partial response, and runs an enhanced round
over the enlarged evidence base. The other nine cases stay empty, so both the
populated and the empty state are visible.

**Frontend**

```bash
cd frontend
npm install
npm run dev                 # proxies /api to http://127.0.0.1:8000
```

## Features

**Case workspace** - opening a case from the list adds it to the sidebar, where
it stays available alongside any other open cases. Each open case carries the
investigation workspace and the case's own context:

*Regulations* - a workspace of its own, beside the case list. Load a ZATCA
instrument and see what the extraction made of its legal hierarchy *before* it
is indexed; read the articles back one at a time; and run the retrieval console,
which shows the normalised question, which version of the law was searched and
why, every candidate each retrieval arm produced with its rank and score, the
fusion arithmetic, and the exact text that would have gone to the model -
without calling one. See [docs/REGULATORY-RAG.md](docs/REGULATORY-RAG.md).

*Investigation*

- **Data & Documents** - the landing tab. Attach the taxpayer's Excel workbooks
  by drag and drop or the Insert files button, several at once, into typed
  slots (VAT return, sales register, purchase register, and evidence kinds).
  Each upload is validated as a real workbook rather than by extension, headers
  are detected and mapped with a confidence score, worksheet names and row
  counts are extracted, and an identical file cannot be attached twice. A
  rejected file never discards the rest of the batch. The tab states plainly
  which analyses will run on what is present and which will be skipped, before
  a round is started.
- **Validation & Calculations** - every rule that ran, grouped by dataset, with
  its status, the records it evaluated and the exceptions it raised down to the
  invoice line and the arithmetic behind each one.
- **Reconciliation** - declared against reconstructed, for sales, purchases,
  output VAT and input VAT, with each reconciling item categorised and the
  remainder left explicitly unexplained.
- **Audit Flags** - consolidated findings-in-waiting, each carrying the rules
  that raised it, its lifecycle since the previous round, the amount affected
  and the VAT impact where one can be calculated.
- **Evidence Requests** - what to ask the taxpayer for, with a stated sampling
  method and sample. The auditor approves, rejects, edits the wording, changes
  the scope, replaces the sample, adds items the system did not propose, or
  removes their own. Each request carries its **taxpayer correspondence**: a
  drafted letter, editable, with the full version history beside it.
- **Tax & Regulatory Analysis** - for each flag, the facts established, the
  conditions still to establish, and passages retrieved from the regulatory
  corpus, restricted to the text that was in force during the case's own audit
  period. Nothing is cited that retrieval did not return.
- **Investigation Outcome** - the control point between investigation and
  reporting. Status, summary cards, what was reviewed, the final reconciliation
  position, and a table of every material issue with its current status. Each
  confirmed finding is fully editable - title, observation, amount, VAT impact,
  regulatory reference, comments. The **Finalize investigation** gate sits at the
  bottom.
- **Audit Report** - inactive until the investigation is finalized. Populates a
  supplied template from the finalized outcome, marks anything the case cannot
  supply as needing auditor input, and stays editable throughout. The taxpayer
  findings communication is drafted from the same place, separately.
- **Investigation History** - every round, upload, request, letter, decision and
  finalization, in order, with any earlier round readable exactly as it stood.

*Case*

- **Case details** - taxpayer registration, audit scope and assigned team.
- **Status history** - the full transition trail, and the control to advance the
  case through the workflow.

**Audit Cases page** - sortable table of every case showing the company name,
TIN, VAT registration number, case number, creation date, last status update and
days since that update. Cases idle for more than 14 days are highlighted amber,
more than 30 days rose. Search covers company name, case number, TIN and VAT
number; results can also be filtered by status.

**Create case** - a three-section form:

1. **Taxpayer information** - name, contact phone, address, email, taxpayer size
   (Small / Medium / Large), one or more GASTAT economic activities, TIN and VAT
   registration number.
2. **Audit case information** - audit case ID, whether the taxpayer has been
   audited before and what was found, case creation reason, tax period, tax type
   (fixed to VAT) and place of audit (fixed to Desk Audit).
3. **Assigned audit team** - audit manager, supervisor and officer.

Three things can be generated rather than typed: the **audit case ID** (fetched
from the server, which allocates the next free number for the year), the **VAT
registration number** (derived from the TIN), and the **audit team**
(auto-assigned from the staff roster).

### Case workflow

Cases move through six stages, in order:

`Case Opened` → `Initial Assessment` → `Auditor Requested Documents` →
`Documents Received - Analysis` → `Technical Assessment` → `Audit Report Creation`

Every transition is appended to `case_status_events`, so a case carries a full
audit trail and `days since last status update` is derived from real events.

## VAT investigation

The workspace runs an audit in rounds. Each round reads whatever data is on the
case, records what it could and could not check, and adds to the case without
replacing anything an earlier round produced.

### Three layers, kept apart

**Deterministic** - Python and SQL compute every figure. All money is `Decimal`,
converted through `str()` so a float read out of a spreadsheet keeps the value
the sheet displayed rather than acquiring binary noise. Tolerances are explicit
and snapshotted into the round: ±0.02 on an invoice line, ±1.00 on an aggregate,
±0.0015 on an implied VAT rate - wide enough that 15% of SAR 33.33 rounding to
SAR 5.00 is not an exception, narrow enough that 5% charged instead of 15% is.
**No arithmetic is ever asked of a model.**

**AI investigation** - proposes explanations for a flag the deterministic layer
already raised. It receives aggregates, never a register, and its output is
stored in its own table, labelled in the UI as a hypothesis, and never mixed
with a measured value.

**Regulatory** - retrieves passages from an ingested corpus and cites what it
retrieved, with the corpus named. When no corpus is loaded the tab says so.
**A regulation is never recalled from a model's memory**, because a fabricated
article number is worse than none.

### Rule, flag, finding

Three distinct things, in the data model and in the UI:

| | What it is | Who creates it |
| --- | --- | --- |
| **Rule** | One deterministic check with a code, its required inputs and its tolerance | The engine, every round |
| **Audit flag** | A concern consolidated from several rules, with a lifecycle across rounds | The engine, from rule outcomes |
| **Finding** | An assessed position on the case | **Only an auditor's decision** |

Rules live in `app/rules/` as a declarative `RuleSpec` plus a pure evaluation
function, registered by decorator - never in a React component. A rule whose
required dataset is absent is recorded as `NOT_RUN` with the missing dataset
named. **A result is never fabricated for a check that could not run.**

### Reconciling items, not false positives

Import VAT and reverse charge appear on the return but not in the purchase
register, so a naive comparison would raise a difference against every importer.
They are computed as explicit reconciling items on the input VAT bridge, leaving
only the genuinely unexplained remainder - the demo pack's 38 zero-VAT imports
reconcile to nil while its planted sales variance does not.

### Taxpayer correspondence

Correspondence runs throughout the audit, not only at the end. Two kinds, kept
separate: an **information / document request** mid-audit, and a **findings
communication** once the outcome is finalized. Both are drafted, never sent.

A draft is composed from what the auditor approved - the request items, or the
confirmed findings - rather than written by a model. A model that paraphrases a
finding can quietly change what the audit asserts, and this text goes to a
taxpayer. Composition is in `app/investigation/correspondence.py` as pure
functions, so what a letter will and will not say is testable.

The internal/external boundary is enforced rather than intended. Severity, flag
codes, rule codes, AI hypotheses, sampling rationale and risk language never
cross into a letter; `internal_leaks()` checks each composed draft and records
the result in its provenance. Everything the auditor then types is theirs.

Every letter keeps its chain:

```
case → investigation round → audit flag(s) → evidence recommendation
     → approved request item → correspondence → documents received
```

Redrafting supersedes rather than overwrites, and the generated text is kept
beside the edited text so what the platform proposed stays visible.

### Finalizing, and the audit report

The report is not generated from the analysis. It is generated from an
**Investigation Outcome** the auditor has finalized:

```
all analysis → audit flags → evidence & investigation → auditor decisions
             → finalized investigation outcome → audit report / findings letter
```

That distinction is what stops a flag raised in round 1 and resolved in round 2
from reappearing as a finding because it once existed.

Finalizing is an explicit act. Before it, the platform checks for open
high-priority flags, outstanding evidence requests, issues still marked as
needing evidence, material issues with no decision, and unresolved
reconciliations - and warns. It does not block: an auditor may professionally
conclude an audit with evidence still missing, so the warnings are shown, the
auditor confirms, and what was outstanding is recorded against the version.

Outcomes are versioned. Reopening marks the finalized version superseded and
starts the next one; it never edits what a report was already built from.

The report itself populates the **supplied ZATCA template**, read from the Word
document at `backend/app/investigation/templates/audit_report_template.docx`
rather than transcribed into code: a bold cell opens a section, the first
paragraph of a row is the field label, and the rest is the template's own
guidance. Send a different template and the report follows it.

A field's source is looked up by its label, so a template that names a field
the same way populates without a change. Anything unrecognised is left for the
auditor rather than guessed at - which is what makes an unfamiliar template safe
to accept. On the demo case 20 of 35 fields populate; the other 15 (priority
rating, audit case type, rulings, penalties) are not held on the case, so they
come back empty, carrying the template's own hint. Every block is editable and
an edited one is marked as the auditor's.

**Download as Word** writes the draft back into the same `.docx`, so what comes
out is the client's template with its value cells filled - not a document of our
own that resembles it. The label rows, formatting and namespace declarations are
untouched, and a field with no value keeps whatever the template had there.

### Rounds and evidence

A round recommends what evidence to request, with the population, a sampling
method and a named sample. The auditor approves what they want, a request is
raised and sent, and the taxpayer's response is attached against the request
item that asked for it. The next round runs over the enlarged evidence base and
records, per flag, whether the new evidence resolved it, partially resolved it,
left it unchanged, or was insufficient - with the amount the evidence explained
carried alongside the amount still outstanding.

## KSA tax identifier rules

Enforced in three places - the browser (immediate feedback), the API (Pydantic
validators), and PostgreSQL (`CHECK` constraints) - so a malformed identifier
cannot enter the database by any route.

**TIN** - 10 digits, leading digit `3`. The 10th digit is a check digit in
ZATCA's scheme.

**VAT registration number** - 15 digits:

```
3 0 8 7 6 5 4 3 2 1   0 0 1   0 3
└───── TIN (10) ────┘ └ br ┘ └ VAT ┘
```

| Segment  | Position | Meaning                                    |
| -------- | -------- | ------------------------------------------ |
| TIN      | 1–10     | The taxpayer's TIN                         |
| Branch   | 11–13    | Establishment / branch serial, e.g. `001`  |
| Tax type | 14–15    | `03` - the VAT tax-type segment            |

Which is why every KSA VAT number both starts and ends with `3`, and why the
first ten digits must equal the taxpayer's TIN.

> ZATCA does not publish its check-digit algorithm, so digit 10 is treated as an
> opaque digit. Structure and TIN/VAT consistency are validated; a number is
> never rejected on a checksum that would have to be guessed.

**Economic activities** follow GASTAT's classification, which is ISIC Rev. 4 at
section and division level - 21 sections, 87 divisions. Division 92 (gambling
and betting) is deliberately excluded, as the activity is prohibited in the
Kingdom and never appears on a Saudi registration.

**Phone numbers** accept `+9665XXXXXXXX` or the local `05XXXXXXXX` form and are
normalised to E.164.

## API

| Method  | Path                       | Purpose                                    |
| ------- | -------------------------- | ------------------------------------------ |
| `GET`   | `/health`                  | Liveness probe                             |
| `GET`   | `/api/cases`               | List cases; `?status=` and `?search=`      |
| `POST`  | `/api/cases`               | Create a case (registers the taxpayer too) |
| `GET`   | `/api/cases/next-number`   | Next free audit case ID for the year       |
| `GET`   | `/api/cases/{id}`          | Fetch one case                             |
| `PATCH` | `/api/cases/{id}/status`   | Move a case to a new status                |
| `GET`   | `/api/activities`          | GASTAT sections and divisions              |
| `GET`   | `/api/statuses`            | Workflow statuses, in order                |
| `GET`   | `/api/taxpayer-sizes`      | Small / Medium / Large                     |
| `GET`   | `/api/team/roster`         | Audit staff available for assignment       |
| `GET`   | `/api/team/auto-assign`    | A suggested audit team                     |
| `GET`   | `/api/llm/config`          | Active LLM configuration, credentials redacted |
| `POST`  | `/api/regulations/ingest`  | Load a regulation; returns the full ingestion report |
| `POST`  | `/api/regulations/preview` | What ingestion would make of a file, storing nothing |
| `GET`   | `/api/regulations`         | Loaded instruments, versions, and their reports |
| `GET`   | `/api/regulations/{version}/articles` | The articles extracted, one at a time |
| `POST`  | `/api/rag/search`          | Retrieval with its working shown; calls no model |
| `POST`  | `/api/rag/query`           | A grounded answer, citing only what was retrieved |
| `POST`  | `/api/rag/assess`          | An observation assessed against the provisions for it |
| `GET`   | `/api/rag/chunks/{citation_id}` | Resolves a citation back to its passage |
| `POST`  | `/api/rag/evaluate`        | The retrieval benchmark |
| `GET`   | `/api/cases/{id}/documents` | Attached Excel workbooks                  |
| `POST`  | `/api/cases/{id}/documents` | Attach workbooks (multipart, several at once) |
| `GET`   | `/api/cases/{id}/documents/{doc}/download` | Download the original file |
| `DELETE`| `/api/cases/{id}/documents/{doc}` | Remove an attachment                 |
| `GET`   | `/api/cases/{id}/assessments` | AI assessments on the case              |
| `POST`  | `/api/cases/{id}/assessments` | Run an assessment                       |
| `GET`   | `/api/cases/{id}/status-history` | Every transition, oldest first       |
| `GET`   | `/api/cases/{id}/traces`   | AI executions recorded against the case   |

Everything below sits under `/api/cases/{id}/investigation`:

| Method  | Path                            | Purpose                              |
| ------- | ------------------------------- | ------------------------------------ |
| `GET`   | `/summary`                      | Pack slots, rounds, and what will run |
| `POST`  | `/documents`                    | Attach a typed document; supersedes an earlier one |
| `POST`  | `/rounds`                       | Run an investigation round           |
| `GET`   | `/validation`                   | Rule results; `?round=` pins a round |
| `GET`   | `/validation/{rule}/exceptions` | The lines a rule excepted            |
| `GET`   | `/reconciliation`               | Declared vs reconstructed, with items |
| `GET`   | `/flags`                        | Consolidated flags and their lifecycle |
| `GET`   | `/flags/{flag}`                 | One flag: rules, transactions, hypothesis |
| `POST`  | `/flags/{flag}/decision`        | The auditor's decision on a flag     |
| `GET`   | `/evidence`                     | Recommendations and taxpayer requests |
| `PATCH` | `/recommendations/{id}`         | Approve, reprioritise or resize a sample |
| `POST`  | `/requests`                     | Raise a request from approved recommendations |
| `PATCH` | `/requests/{id}`                | Move a request through its lifecycle |
| `GET`   | `/regulatory`                   | Retrieved passages, per flag         |
| `GET`   | `/assessment`                   | Material issues, findings, confirmed impact |
| `GET`   | `/timeline`                     | Every event on the case, in order    |
| `POST`  | `/recommendations`              | Add an item the system did not propose |
| `DELETE`| `/recommendations/{id}`         | Remove an auditor item; reject a system one |
| `GET`   | `/correspondence`               | The full correspondence history      |
| `POST`  | `/correspondence/request`       | Draft the letter for a taxpayer request |
| `POST`  | `/correspondence/findings`      | Draft the findings letter (after finalization) |
| `PATCH` | `/correspondence/{id}`          | Save edits, or approve the letter    |
| `GET`   | `/outcome`                      | The consolidated position and its warnings |
| `POST`  | `/outcome/finalize`             | Warn, then finalize on confirmation  |
| `POST`  | `/outcome/reopen`               | Reopen, retaining the finalized version |
| `PATCH` | `/findings/{id}`                | The auditor's wording and figures    |
| `GET`   | `/report/templates`             | Report structures available          |
| `GET`   | `/report`                       | The current draft report             |
| `POST`  | `/report`                       | Populate the template from the outcome |
| `PATCH` | `/report`                       | Edit one field, or approve the report |
| `GET`   | `/report/export`                | The draft as a Word document, in the supplied template |

Interactive documentation is served at `/docs`.

The wire format is `snake_case`; the frontend maps it to `camelCase` in
`frontend/src/lib/api.ts` so React components stay idiomatic.

## Data model

```
taxpayers ──< taxpayer_activities          (GASTAT divisions, ordered)
    │
    └──< audit_cases ──< case_status_events     (append-only transition trail)
              │
              ├──< case_documents ──< datasets ──< register_rows / vat_return_boxes
              │                          └──< column_mappings   (header match + confidence)
              ├──< case_assessments             (AI output + its provenance)
              ├──< investigation_rounds ──< round_inputs        (datasets pinned by checksum)
              │         ├──< rule_results ──< rule_exceptions   (per line, with the arithmetic)
              │         ├──< reconciliations ──< reconciliation_items
              │         └──< flag_states ──< flag_narratives    (AI hypothesis, kept apart)
              │                    └──< regulatory_citations    (retrieved, never recalled)
              ├──< audit_flags ──< flag_rule_links
              │         ├──< flag_decisions ──< findings        (the only route to a finding)
              │         └──< evidence_recommendations ──< recommendation_samples
              └──< taxpayer_requests ──< request_items ──< evidence_submissions

regulatory_documents ──< regulatory_document_versions   (per language, per version)
              ├──< regulatory_provisions           (the legal tree: chapter → article → paragraph)
              ├──< regulatory_chunks               (retrieval units, one article at a time)
              │         ├──< regulatory_embeddings (one row per chunk per embedding model)
              │         └──< regulatory_cross_references
              └── (rag_evaluation_runs             retrieval benchmark history)

correspondence                               (drafted letters, versioned)
investigation_outcomes                       (finalized positions, versioned)
report_templates ──< audit_reports           (populated, editable drafts)
investigation_events                         (the case timeline)
llm_traces                                   (AI execution audit trail)
```

An investigation round is append-only. A round pins the datasets it read by
checksum, so its result can always be re-read against the exact inputs and
policies it was produced under; re-uploading a register supersedes it for future
rounds without touching what an earlier round analysed.

`llm_traces` is written in its own transaction and references a case by its case
number rather than a foreign key, so a trace survives a rollback of the request
that produced it - an audit trail that disappears with the failure it should
explain is no audit trail.

A taxpayer is identified by their TIN and can be audited repeatedly, so
registering a case for an existing TIN reuses that taxpayer and refreshes their
details rather than creating a duplicate.

## Testing

```bash
cd backend
pytest                    # 486 tests: domain, rules, investigation, correspondence, API, LLM architecture
ruff check . && ruff format --check .
```

Integration tests run against a real PostgreSQL database, since the schema
depends on Postgres-specific features (native enums, regex `CHECK` constraints).
Point `TEST_DATABASE_URL` at a throwaway database; it is created automatically
if missing.

```bash
cd frontend
npm run build             # type-check and bundle
npm run lint
```

## Project structure

```
backend/
  app/
    domain/         KSA identifier rules, GASTAT catalogue, statuses, money, VAT return schema
    ingest/         header detection and mapping, register and return parsing
    rules/          45 declarative VAT rules; pure functions over a snapshotted context
    investigation/  rounds, reconciliation, flags, evidence, the tab views
      correspondence.py  composes taxpayer letters - pure, and never invents a fact
      outcome.py         the finalize gate and the versioned investigation outcome
      report.py          template registry and population from a finalized outcome
    demo/           the generated audit pack
    rag/            the regulatory knowledge layer - see docs/REGULATORY-RAG.md
      parsing/      PDF and DOCX to ordered lines; right-to-left reconstruction
      structure/    Arabic ordinals, the legal tree, contents pages, cross-references
      chunking.py   article-aware chunking with parent and neighbour links
      retrieval.py  four arms, fused by rank, with every stage recorded
      versioning.py which text of the law governed the audit period
      answering.py  grounded generation, and the two confidences kept apart
      evaluation/   the retrieval benchmark and the dataset it runs
    routers/        FastAPI endpoints
    ai/             VAT audit agents, versioned prompts - model-agnostic
    llm/            LLM infrastructure; the only place a model is named
      config.py     centralized configuration and role resolution
      service.py    LLMService - the interface application code depends on
      adapters/     litellm_adapter.py, humain.py, echo.py
      tracing.py    AI execution audit trail
    models.py       SQLAlchemy ORM + CHECK constraints
    schemas.py      Pydantic request/response models
    services.py     case business logic
    documents.py    Excel evidence attached to a case
    assessments.py  AI assessments, composed from the agents
    observability.py  wires the LLM audit trail to storage
    seed.py         demo dataset loader
  alembic/          migrations
  tests/            domain, API, and LLM architecture tests

docs/
  HUMAIN-INTEGRATION.md   what is still needed from HUMAIN
  REGULATORY-RAG.md       the regulatory layer: design, results, known weaknesses
  regulations/            the ZATCA instruments the corpus is built from

frontend/
  src/
    components/     sidebar, case table, create-case form
      case/         the open case: section switcher, details, status history
      investigation/  the nine investigation tabs and their shared primitives
      regulations/    load an instrument, inspect what was extracted, debug retrieval
    context/        reference data loaded once from the API
    hooks/          case list loading and mutation
    investigation/  investigation API client, view types, display formatting
    regulations/    regulatory corpus API client and view types
    lib/            API client, KSA validation, date and case-ID helpers
```

## AI architecture

HUMAIN is the mandatory deployment target. The architecture is built so that
HUMAIN-specific detail stays isolated from the audit application, and so the
system depends on *capabilities and interfaces* rather than on a model vendor.

```
VAT audit agents / RAG / report generation
        |
        v
LLMService                    project-owned interface: roles, capabilities, tracing
        |
        v
LLMAdapter                    the only layer that knows a provider exists
        |
   +----+--------------------+
   v                         v
LiteLLM                  HUMAIN native adapter
   |                         |
   v                         v
HUMAIN (OpenAI-compatible)   HUMAIN (own contract)
or a development provider
```

### Logical model roles

Application code never names a model. It names a role, and configuration
decides what serves it:

```
AUDIT_REASONING_MODEL     VAT investigation and risk assessment
DOCUMENT_ANALYSIS_MODEL   taxpayer submissions and evidence
RAG_GENERATION_MODEL      regulatory question answering
REPORT_GENERATION_MODEL   audit report drafting
EMBEDDING_MODEL           corpus and query embeddings
```

Every role may point at one HUMAIN model to begin with, and at separate
deployments later, with no change to agent code.

### Two HUMAIN integration paths

**Path A** - HUMAIN exposes an OpenAI-compatible API. Base URL, model id,
credentials, API version, headers, inference parameters, timeout and retry
policy are all configuration. No application change. This path is implemented
and tested against a stub server.

**Path B** - HUMAIN exposes its own contract. Everything HUMAIN-specific lives
in `app/llm/adapters/humain.py`; four mapping functions are implemented and
nothing else in the repository changes.

OpenAI compatibility is treated as a *protocol*, not as an assumption that
OpenAI hosts the model.

### Capability enforcement

Agents declare what they need; the infrastructure checks it against what the
configured model declares:

```python
class DocumentAnalysisAgent(Agent):
    spec = AgentSpec(
        name="document_analysis",
        role=ModelRole.DOCUMENT_ANALYSIS,
        prompt=prompts.DOCUMENT_ANALYSIS,
        requires=requires(Capability.JSON_OUTPUT, Capability.DOCUMENT_UNDERSTANDING),
    )
```

A shortfall raises `UnsupportedCapabilityError` naming the missing capability
and the variable to fix. Audit behaviour is never silently degraded.

### Traceability

Every model call records the logical role, target platform, adapter, model and
returned version, timestamp, latency, token usage, agent, case ID, prompt
version, retrieval sources, fallback use and any error. Never recorded: API
keys, authentication headers, prompt bodies or taxpayer content.

Running without credentials, `LLM_TARGET=echo` answers every call from an
offline stand-in that names itself in its reply, so a placeholder is never
mistaken for analysis. It declares the capabilities it genuinely emulates
(`json_output`, `embeddings`, `temperature`) and nothing more, so an agent
requiring tool calling or vision still fails explicitly. A real platform
declares nothing until an operator sets `LLM_CAPABILITIES`.

`GET /api/llm/config` returns the active configuration with credentials
redacted, so an operator can confirm what a deployment is pointed at.

### RAG portability

Ingestion, structure extraction, chunking, embedding, indexing, retrieval and
generation are separate modules under `app/rag/`. Embedding and generation are
separate deployment decisions and can be served by different platforms:
`LLM_EMBEDDING_MODEL` with an optional `EMBEDDING_TARGET`, against
`LLM_ROLE_RAG_GENERATION_MODEL`.

The asymmetry between them is deliberate and enforced. The reasoning model can
be repointed at any time and the corpus is unaffected. The corpus is bound to
whichever model produced its vectors, so changing that model does not corrupt
anything silently: vectors are stored keyed by model, retrieval only ever
compares against the model configured *now*, and a corpus with no vectors under
it is reported as needing `POST /api/rag/embed` rather than searched with
whatever is there. Two models can therefore be indexed side by side and
benchmarked against each other, and a rollback costs nothing.

Nothing is loaded at startup. With an empty corpus the Tax & Regulatory
Analysis tab reports that no corpus is loaded and every finding is stated
without a regulatory basis - which is the correct answer, not a degraded one.
See [docs/REGULATORY-RAG.md](docs/REGULATORY-RAG.md) for the design, the
retrieval benchmark and the known weaknesses.

### Architecture tests

`backend/tests/test_llm_architecture.py` parses the application source and
fails if provider knowledge leaks into it - no provider SDK imports, no direct
LiteLLM use, no adapter imports, no hardcoded model names, endpoints or
credentials, no provider branching, and no HUMAIN reference in code outside
`app/llm/`. LiteLLM is asserted to be imported by exactly one file. The scan
covers the agents, the VAT domain, the rule engine, the ingest layer, the
investigation workspace, the regulatory knowledge layer and the routers - the
whole application above the adapter boundary.

### HUMAIN deployment

See [docs/HUMAIN-INTEGRATION.md](docs/HUMAIN-INTEGRATION.md) for the checklist
of information still required from HUMAIN. Items not yet supplied are marked
`PENDING`; no values have been invented.

```bash
LLM_TARGET=humain
HUMAIN_PROTOCOL=openai        # or: native
HUMAIN_BASE_URL=...
HUMAIN_API_KEY=...            # or HUMAIN_API_KEY_ENV to name the holding variable
HUMAIN_MODEL=...
```

LiteLLM is installed as an extra (`pip install -e ".[llm]"`), imported lazily,
and referenced by one file - so a HUMAIN-native deployment can run without it.
