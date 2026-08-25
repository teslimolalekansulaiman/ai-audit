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
python -m app.seed          # load 10 demo cases (--reset to wipe and reload)
uvicorn app.main:app --reload
```

**Frontend**

```bash
cd frontend
npm install
npm run dev                 # proxies /api to http://127.0.0.1:8000
```

## Features

**Case workspace** — opening a case from the list adds it to the sidebar, where
it stays available alongside any other open cases. Each open case carries its own
sub-tabs:

- **Documents** — the landing tab. Attach the taxpayer's Excel workbooks by drag
  and drop or the Insert files button, several at once. Each upload is validated
  as a real workbook (not just by extension), its worksheet names and row counts
  are extracted, and an identical file cannot be attached to the same case twice.
  A rejected file never discards the rest of the batch — the auditor keeps what
  was valid and sees exactly what failed and why.
- **Case details** — taxpayer registration, audit scope and assigned team.
- **Status history** — the full transition trail, and the control to advance the
  case through the workflow.
- **AI assessments** — run an assessment and read the result, with the model that
  produced it shown alongside it.

**Audit Cases page** — sortable table of every case showing the company name,
TIN, VAT registration number, case number, creation date, last status update and
days since that update. Cases idle for more than 14 days are highlighted amber,
more than 30 days rose. Search covers company name, case number, TIN and VAT
number; results can also be filtered by status.

**Create case** — a three-section form:

1. **Taxpayer information** — name, contact phone, address, email, taxpayer size
   (Small / Medium / Large), one or more GASTAT economic activities, TIN and VAT
   registration number.
2. **Audit case information** — audit case ID, whether the taxpayer has been
   audited before and what was found, case creation reason, tax period, tax type
   (fixed to VAT) and place of audit (fixed to Desk Audit).
3. **Assigned audit team** — audit manager, supervisor and officer.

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

## KSA tax identifier rules

Enforced in three places — the browser (immediate feedback), the API (Pydantic
validators), and PostgreSQL (`CHECK` constraints) — so a malformed identifier
cannot enter the database by any route.

**TIN** — 10 digits, leading digit `3`. The 10th digit is a check digit in
ZATCA's scheme.

**VAT registration number** — 15 digits:

```
3 0 8 7 6 5 4 3 2 1   0 0 1   0 3
└───── TIN (10) ────┘ └ br ┘ └ VAT ┘
```

| Segment  | Position | Meaning                                    |
| -------- | -------- | ------------------------------------------ |
| TIN      | 1–10     | The taxpayer's TIN                         |
| Branch   | 11–13    | Establishment / branch serial, e.g. `001`  |
| Tax type | 14–15    | `03` — the VAT tax-type segment            |

Which is why every KSA VAT number both starts and ends with `3`, and why the
first ten digits must equal the taxpayer's TIN.

> ZATCA does not publish its check-digit algorithm, so digit 10 is treated as an
> opaque digit. Structure and TIN/VAT consistency are validated; a number is
> never rejected on a checksum that would have to be guessed.

**Economic activities** follow GASTAT's classification, which is ISIC Rev. 4 at
section and division level — 21 sections, 87 divisions. Division 92 (gambling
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
| `GET`   | `/api/cases/{id}/documents` | Attached Excel workbooks                  |
| `POST`  | `/api/cases/{id}/documents` | Attach workbooks (multipart, several at once) |
| `GET`   | `/api/cases/{id}/documents/{doc}/download` | Download the original file |
| `DELETE`| `/api/cases/{id}/documents/{doc}` | Remove an attachment                 |
| `GET`   | `/api/cases/{id}/assessments` | AI assessments on the case              |
| `POST`  | `/api/cases/{id}/assessments` | Run an assessment                       |
| `GET`   | `/api/cases/{id}/status-history` | Every transition, oldest first       |
| `GET`   | `/api/cases/{id}/traces`   | AI executions recorded against the case   |

Interactive documentation is served at `/docs`.

The wire format is `snake_case`; the frontend maps it to `camelCase` in
`frontend/src/lib/api.ts` so React components stay idiomatic.

## Data model

```
taxpayers ──< taxpayer_activities          (GASTAT divisions, ordered)
    │
    └──< audit_cases ──< case_status_events     (append-only transition trail)
              │
              ├──< case_documents              (attached Excel workbooks)
              └──< case_assessments            (AI output + its provenance)

llm_traces                                   (AI execution audit trail)
```

`llm_traces` is written in its own transaction and references a case by its case
number rather than a foreign key, so a trace survives a rollback of the request
that produced it — an audit trail that disappears with the failure it should
explain is no audit trail.

A taxpayer is identified by their TIN and can be audited repeatedly, so
registering a case for an existing TIN reuses that taxpayer and refreshes their
details rather than creating a duplicate.

## Testing

```bash
cd backend
pytest                    # 247 tests: domain, API, workspace, LLM architecture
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
    domain/         KSA identifier rules, GASTAT catalogue, statuses, Excel validation
    routers/        FastAPI endpoints
    ai/             VAT audit agents, versioned prompts, RAG - model-agnostic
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

frontend/
  src/
    components/     sidebar, case table, create-case form
      case/         the open-case workspace and its sub-tabs
    context/        reference data loaded once from the API
    hooks/          case list loading and mutation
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

`GET /api/llm/config` returns the active configuration with credentials
redacted, so an operator can confirm what a deployment is pointed at.

### RAG portability

Ingestion, chunking, embedding, storage, retrieval and generation are
separated. `EMBEDDING_MODEL` and `RAG_GENERATION_MODEL` are configured
independently: the generation model can be repointed freely, while a change of
embedding model invalidates the corpus and raises
`EmbeddingConfigurationChanged` rather than silently comparing incompatible
vectors. The in-memory store is the PoC implementation; the production target
is pgvector in the same database.

### Architecture tests

`backend/tests/test_llm_architecture.py` parses the application source and
fails if provider knowledge leaks into it - no provider SDK imports, no direct
LiteLLM use, no adapter imports, no hardcoded model names, endpoints or
credentials, no provider branching, and no HUMAIN reference in code outside
`app/llm/`. LiteLLM is asserted to be imported by exactly one file.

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
