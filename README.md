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
| Planned   | AI + RAG over case evidence (pgvector, same database) |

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

Interactive documentation is served at `/docs`.

The wire format is `snake_case`; the frontend maps it to `camelCase` in
`frontend/src/lib/api.ts` so React components stay idiomatic.

## Data model

```
taxpayers ──< taxpayer_activities        (GASTAT divisions, ordered)
    │
    └──< audit_cases ──< case_status_events   (append-only transition trail)
```

A taxpayer is identified by their TIN and can be audited repeatedly, so
registering a case for an existing TIN reuses that taxpayer and refreshes their
details rather than creating a duplicate.

## Testing

```bash
cd backend
pytest                    # 78 tests: domain rules + API integration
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
    domain/         KSA identifier rules, GASTAT catalogue, statuses, roster
    routers/        FastAPI endpoints
    ai/             placeholder for the AI/RAG layer
    models.py       SQLAlchemy ORM + CHECK constraints
    schemas.py      Pydantic request/response models
    services.py     business logic
    seed.py         demo dataset loader
  alembic/          migrations
  tests/            domain unit tests + API integration tests

frontend/
  src/
    components/     sidebar, case table, create-case form
    context/        reference data loaded once from the API
    hooks/          case list loading and mutation
    lib/            API client, KSA validation, date and case-ID helpers
```

## Roadmap: AI and RAG

`backend/app/ai/` is a placeholder. The intended shape:

- **ingest** — chunk and embed taxpayer submissions and audit evidence
- **retrieval** — similarity search over those chunks, using pgvector in the
  same database as the case data
- **agents** — assessment helpers that cite the evidence they retrieved

The `pgvector/pgvector:pg16` image in `docker-compose.yml` is already in place
so embeddings can live alongside the cases rather than in a separate store.
