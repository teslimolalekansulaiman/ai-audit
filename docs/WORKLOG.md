# Worklog — investigation workspace review and rework

Branch: `claude/workspace-ux-redesign`

What this is: a running record of what was reviewed, what was found, and what was
changed. One entry per step. Findings carry the evidence that produced them, so a
fix can be argued with rather than taken on trust.

---

## The flow this is being built for

Confirmed with the auditor, and it is **not** the flow `SOLUTION-DESIGN.md`
assumes:

1. The taxpayer submits **one** document — any one, often just the VAT return.
2. The full analysis runs on whatever arrived. Checks whose inputs are absent are
   recorded as not-run, naming what they wanted.
3. The findings drive a **request** for further documents.
4. Correspondence starts **here**, not before. A document arriving against that
   request opens round 2, and the loop repeats.

Consequence: correspondence is an **output of findings**, not an intake step. The
system authors the request, so it already knows what it asked for — a delivered
file can be checked against it without ever parsing an email.

Verified on the running app: a case holding only a VAT return produced 3 flags,
SAR 25,578.58 of potential VAT impact, 4 targeted evidence recommendations, and
the sentence *"This round examined the VAT return. 45 check(s) could not run, for
want of the purchase register, sales invoices, sales register and trial balance."*

---

## Round 1, step by step

| # | Step | Status |
|---|------|--------|
| 1 | Upload & classify | reviewed · 1.1 fixed · 1.2-1.4 open |
| 2 | Parse | in review |
| 3 | Run the checks | not started |
| 4 | Raise flags | not started |
| 5 | Recommend evidence | not started |
| 6 | Hand off to round 2 | not started |

---

## Step 1 · Upload & classify

**What it does.** `POST /cases/{id}/investigation/documents` accepts any number of
workbooks. Guards: a size cap, the file must open as a workbook, and a SHA-256
check rejects content already attached to the case. Every worksheet of every file
is then scored independently (`app/ingest/classify.py:156`) — VAT-return box
density down column A, register header shape, concept-header sets for the other
kinds. The sheet title contributes only a bonus, so column shape beats filename.
At or above `CONFIDENT = 0.65` the sheet is assigned; below it, or when the top
two scores are within 0.06, it is left for the auditor with both candidates named.
Sheets assigned to a kind are then parsed into one dataset spanning every
contributing file and tab (`app/investigation/ingestion.py:176`).

### 1.1 · A stated kind silently overrides detection — and borrows its confidence

**FIXED** — see the resolution at the end of this section.

**Severity: high.** This is the step's one real defect, and the flow above walks
straight into it: from round 2 onward every upload answers a request item, which
supplies a stated `document_kind`.

At `app/investigation/ingestion.py:139-141` a stated kind is assigned to every
sheet carrying data, whatever detection concluded. Detection is recorded beside
it, but nothing compares the two and nothing warns.

Reproduced on the running app — the **sales** register uploaded while stating
`PURCHASE_REGISTER`:

```json
{
  "document_kind": "PURCHASE_REGISTER",
  "kind_label": "Purchase Register",
  "confidence": 1.0,
  "reason": "8 invoice column(s) matched, and the sheet names the customer; titled \"sales register\""
}
```

Two separate problems in one block:

- **The override is silent.** 1,870 sales invoices became the purchase
  population. Every downstream figure about input VAT would be wrong. This is the
  design doc's trap *"filename beats column shape"* reached by another route.
- **The confidence is misattributed.** `confidence: 1.0` and the reason belong to
  the *detection* (which said sales register); the kind came from a form field.
  Read together they assert the engine confidently concluded "purchase register"
  for reasons that describe a sales register.

`assigned_by` is also recorded as `AUDITOR_CONFIRMED` when nobody confirmed
anything — the value arrived in a form field.

**What it should do.** A stated kind that contradicts a confident detection is not
a fact, it is a disagreement. Hold the sheet as unassigned, name both readings,
and let a person settle it — the same treatment a near-tie already gets. Report
the detection's confidence against the detection's kind, never against the stated
one. Reserve `AUDITOR_CONFIRMED` for a kind a person actually chose.

### 1.2 · The column mapping is computed, sent, and never rendered

**Severity: high.** `mapping_confidence` is built at
`app/investigation/ingestion.py:353`, serialised at
`app/investigation/schemas.py:93`, typed in the frontend at
`frontend/src/investigation/types.ts:43` — and rendered by no component.

This is the one output that can silently reach a figure: swap `vat_charged` and
`amount_excl_vat` and every number downstream is wrong. It has neither of the two
guards that should hold it — it is not shown for correction, and there is no
sanity check that VAT is roughly the applicable rate times the taxable amount.

**What it should do.** Show the mapping where the sheet is filed, eight rows read
once. Add the rate check and surface a failure as a mapping warning.

### 1.3 · Credit notes cannot be represented

**Severity: high.** `REGISTER_FIELDS` (`app/ingest/mapping.py:20-29`) has eight
fields; `original_invoice_number` is not among them. Nothing in the parser can
distinguish a credit note from an invoice, so the only downstream signal is a
negative amount (`app/rules/registers.py:384`).

A credit note recorded positively in a plain sequence — ordinary in accounting
exports — is read as an invoice and *adds* to output VAT instead of reducing it.
An error of double its own value, in the direction that accuses the taxpayer.

**What it should do.** Add the canonical field and its aliases here, then detect a
credit note by its reference to an earlier invoice and cross-check that reference
against the population.

### 1.4 · Nothing publishes what the document cannot support

**Severity: medium.** The registers carry no tax treatment, no clearance status
and no delivery date, so whole rule families never fire. Step 1 knows this — it
knows which canonical fields mapped — but nothing says so.

A round showing only structural findings then reads as *the rules found nothing
wrong* when it means *the rules had nothing to work with*.

**What it should do.** Publish what the attached documents enable and what they
do not, from the mapped fields, beside the pack.

### Decision — the classification approach stands for the POC

Reviewed and accepted as it is. Deterministic scoring against a stored table of
canonical column names, highest score wins, with a refusal to choose when two
readings land within 0.06 of each other.

Tested against typos, and this is its strong case: `Invoic No.`, `VAT Amont`,
`Custmer Tax ID` all map correctly at 0.94-0.97, because the fallback comparison
is character similarity rather than a dictionary lookup. Abbreviations survive
too, and come back below the 0.85 mark, which is the matcher reporting that it
is unsure.

Its weakness is ambiguity, not misspelling: a bare `Amount` column claims the
net field at 0.9 confidence when it could as easily be the gross figure. Noted,
not fixed — see 1.2 for the check that would settle it.

Improvement worth making later, when the POC is past: let an auditor's
correction teach the table. Today a reassigned sheet or a corrected column is
recorded against that sheet and forgotten, so the next file with the same odd
headers asks again. Storing the resolved pairs would compound with use and stay
reviewable, which a model would not.

**Accepting the approach does not dispose of 1.1.** That defect bypasses
classification rather than being part of it — the engine scored the file
correctly and a form field overruled it.

### 1.1 · Resolved

A stated kind is now treated as an expectation and compared against the reading.
Agreement, or an engine that could not commit, files it as before. A confident
contradiction holds the sheet and says why:

> Filed as purchase register, but reads as a sales register: 8 invoice column(s)
> matched, and the sheet names the customer; titled "sales register". Choose
> which it is.

No new screen: this routes into the holding area that near-ties already use, and
the contradicted label joins the candidate list so the auditor is offered both
sides of the actual argument rather than the engine's runners-up.

`AUDITOR_CONFIRMED` is no longer written on upload at all. Only `assign_sheet`
sets it, because only there has a person chosen. The API response now carries
`detected_kind`, so a confidence is quoted against the kind the engine picked
rather than beside one it rejected.

Changed: `app/investigation/ingestion.py`, `app/routers/investigation.py`.
Tests: two added, 559 pass.

One existing test was rewritten rather than weakened.
`test_the_auditor_can_move_a_sheet_to_another_kind` set itself up by mislabelling
a file and relying on the override to place it — the behaviour just removed. Its
subject is the auditor moving a sheet, so it now lands the sheet on the engine's
own reading and moves it from there.

**Running the integration tests.** `conftest.py` defaults `TEST_DATABASE_URL` to
port 55432, which nothing in the compose file serves, so all 152 integration
tests error out as connection failures on a plain `pytest`. Against a local
Postgres:

    TEST_DATABASE_URL="postgresql+psycopg://audit@localhost:5432/audit_test" \
      uv run --extra dev pytest

Worth settling that default rather than leaving the suite looking broken.
