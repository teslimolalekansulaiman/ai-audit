# Working rules for this repository

Standing constraints, not style preferences. Each exists because breaking it
already produced a defect in this codebase, and each is enforced by a test
where a test can enforce it.

## 1. No bias toward any one taxpayer, file or language

The engine is written for every register it will ever be given, not for the
ones we have seen. Concretely:

- **Never tune a rule to a file you were shown.** If a real register exposes a
  gap, fix the *class* of gap. A purchase register full of Arabic descriptions
  of gifts and parties revealed that blocked-expense matching was a closed list
  of eight English words. The fix was not ten Arabic words for gifts; it was
  moving semantic classification out of deterministic code entirely.
- **Structure is deterministic; meaning is not.** A percentage, a duration, a
  date, a document reference are patterns and belong in Python
  (`app/rules/narrative.py`). Whether a purchase is hospitality, whether two
  lines describe the same work, whether a narrative explains an anomaly away —
  those are the investigator's, and no keyword list settles them.
- **A closed vocabulary must declare itself incomplete.** Where one is kept as
  a fast path, the rule using it reports how much of the population it could
  not classify. An incompleteness that is visible is a limitation; one that is
  silent is a false pass.
- **No taxpayer, sector or jurisdiction-below-KSA assumptions.** Not schools,
  not any industry, not any accounting system's export format.

Enforced by `tests/test_engine_neutrality.py`.

## 2. A check that did not look never reports a pass

`PASSED` is a statement about rows that were examined. A rule whose population
filter matched nothing has tested nothing, and must say so with the reason.
This is the guarantee the whole engine rests on: a green screen because the
data is clean and a green screen because the column was missing look identical,
and only one of them means the taxpayer is compliant.

Enforced in `app/rules/engine.py` — `passed()` and `failures()` return
`NOT_RUN` on an empty population — and by `tests/test_spec_rules_phase1.py`.

**And the other half: declining is a last resort, not a safe default.** A rule
that could have tested something and chose not to is as misleading as one that
passed without looking — it just fails in the direction that looks careful. So a
check degrades to the strongest test the available columns support, and says
which basis it used. `_rate_check` used to skip every line on a register with no
treatment column; a supply is standard rated, zero rated, exempt or out of
scope, and only the first carries VAT, so the arithmetic alone confines an
unlabelled line to two lawful answers. Testing that is weaker than checking a
stated treatment and far stronger than silence.

Three things follow, and all three are enforced:

- **The population is reported before the verdicts.** `app/rules/coverage.py`
  places every field the canonical schema declares into a state by counting, so
  a pass is read against the columns that were actually there. A rule that
  declines names the field that stopped it (`not_run(reason, "field")`), and the
  absence is shown with the checks it cost.
- **What a finding claims is no wider than what was tested.** A rate matching no
  lawful rate is reported as unaccounted for, not as tax: one row aggregating
  two supplies produces the same arithmetic as an error.
- **Facts about the file come from the case, not from a document that may be
  absent.** The audit period is the case's; reading it off the VAT return meant
  every cut-off rule silently declined whenever no return had been uploaded.

## 3. Nothing is invented

- **No fabricated regulations, article numbers or citations.** An issue is
  allowed to have no regulatory basis. It is not allowed to have one we made
  up. `app/ai/regulation.py` returns nothing until a real corpus is connected,
  and that is the correct answer.
- **No arithmetic by model.** Calculations, equality, percentages, aggregation,
  duplicate scoring, dates and VAT computation are Python. The model chooses
  the question; the engine answers it.
- **No confidence numbers from a model.** Evidence grade is derived in Python
  from the tool-call record — which tests ran, and what came back.

## 4. One issue per cause, not one per row

The consolidation layer (`app/investigation/consolidation.py`) groups by cause.
A screen of 156 identical findings hides the four that are not identical.
Optimise for few defensible findings with a next action, never for count.

## 5. The spec is the registry

`app/spec/audit_rules_spec.json` owns rule identity, phase, required documents,
tolerance and severity. Python owns the check. `coverage()` compares both
directions and the build fails if they disagree — a rule in the spec with no
implementation would otherwise look like a rule that passes.

## 6. No provider knowledge outside the adapter layer

No SDK, model name, base URL or provider-name literal in the application, the
agents, the prompts, the RAG pipeline or the business logic. Enforced by
`tests/test_llm_architecture.py`.

## 7. Secrets never enter the repository

`.env.example` carries configuration names and no values. Never log API keys,
tokens, or complete prompts and documents.

---

## Running things

```
cd backend
.venv/bin/python -m pytest -q -p no:randomly      # the suite; ~7 minutes
.venv/bin/ruff check app/ tests/ && .venv/bin/ruff format app/ tests/
.venv/bin/alembic upgrade head
```

Postgres runs on **55432**:

```
su postgres -c "/usr/lib/postgresql/16/bin/pg_ctl -D /home/postgres/pgdata \
  -o '-p 55432 -k /tmp' -l /home/postgres/pg.log start"
```

Use `backend/.venv/bin/python`, never the system interpreter — the
dependencies are only in the venv.

Frontend: `cd frontend && npm run build` (tsc + vite), `npx oxlint src/`.
