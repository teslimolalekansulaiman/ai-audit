# Worklog - investigation workspace review and rework

Branch: `claude/workspace-ux-redesign`

What this is: a running record of what was reviewed, what was found, and what was
changed. One entry per step. Findings carry the evidence that produced them, so a
fix can be argued with rather than taken on trust.

---

## The flow this is being built for

Confirmed with the auditor, and it is **not** the flow `SOLUTION-DESIGN.md`
assumes:

1. The taxpayer submits **one** document - any one, often just the VAT return.
2. The full analysis runs on whatever arrived. Checks whose inputs are absent are
   recorded as not-run, naming what they wanted.
3. The findings drive a **request** for further documents.
4. Correspondence starts **here**, not before. A document arriving against that
   request opens round 2, and the loop repeats.

Consequence: correspondence is an **output of findings**, not an intake step. The
system authors the request, so it already knows what it asked for - a delivered
file can be checked against it without ever parsing an email.

Verified on the running app: a case holding only a VAT return produced 3 flags,
SAR 25,578.58 of potential VAT impact, 4 targeted evidence recommendations, and
the sentence *"This round examined the VAT return. 45 check(s) could not run, for
want of the purchase register, sales invoices, sales register and trial balance."*

---

## Round 1, step by step

| # | Step | Status |
|---|------|--------|
| 1 | Upload & classify | reviewed · 1.1, 1.3 fixed · 1.2, 1.4 open |
| 2 | Parse | reviewed · 2.1, 2.5 fixed · 2.2-2.3 open · 2.4 deferred |
| 3 | Run the checks | in review |
| 4 | Raise flags | not started |
| 5 | Recommend evidence | not started |
| 6 | Hand off to round 2 | not started · 6.1 found in walkthrough |

---

## Step 1 · Upload & classify

**What it does.** `POST /cases/{id}/investigation/documents` accepts any number of
workbooks. Guards: a size cap, the file must open as a workbook, and a SHA-256
check rejects content already attached to the case. Every worksheet of every file
is then scored independently (`app/ingest/classify.py:156`) - VAT-return box
density down column A, register header shape, concept-header sets for the other
kinds. The sheet title contributes only a bonus, so column shape beats filename.
At or above `CONFIDENT = 0.65` the sheet is assigned; below it, or when the top
two scores are within 0.06, it is left for the auditor with both candidates named.
Sheets assigned to a kind are then parsed into one dataset spanning every
contributing file and tab (`app/investigation/ingestion.py:176`).

### 1.1 · A stated kind silently overrides detection - and borrows its confidence

**FIXED** - see the resolution at the end of this section.

**Severity: high.** This is the step's one real defect, and the flow above walks
straight into it: from round 2 onward every upload answers a request item, which
supplies a stated `document_kind`.

At `app/investigation/ingestion.py:139-141` a stated kind is assigned to every
sheet carrying data, whatever detection concluded. Detection is recorded beside
it, but nothing compares the two and nothing warns.

Reproduced on the running app - the **sales** register uploaded while stating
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
anything - the value arrived in a form field.

**What it should do.** A stated kind that contradicts a confident detection is not
a fact, it is a disagreement. Hold the sheet as unassigned, name both readings,
and let a person settle it - the same treatment a near-tie already gets. Report
the detection's confidence against the detection's kind, never against the stated
one. Reserve `AUDITOR_CONFIRMED` for a kind a person actually chose.

### 1.2 · The column mapping is computed, sent, and never rendered

**Severity: high.** `mapping_confidence` is built at
`app/investigation/ingestion.py:353`, serialised at
`app/investigation/schemas.py:93`, typed in the frontend at
`frontend/src/investigation/types.ts:43` - and rendered by no component.

This is the one output that can silently reach a figure: swap `vat_charged` and
`amount_excl_vat` and every number downstream is wrong. It has neither of the two
guards that should hold it - it is not shown for correction, and there is no
sanity check that VAT is roughly the applicable rate times the taxable amount.

**What it should do.** Show the mapping where the sheet is filed, eight rows read
once. Add the rate check and surface a failure as a mapping warning.

### 1.3 · Credit notes cannot be represented

**Severity: high.** `REGISTER_FIELDS` (`app/ingest/mapping.py:20-29`) has eight
fields; `original_invoice_number` is not among them. Nothing in the parser can
distinguish a credit note from an invoice, so the only downstream signal is a
negative amount (`app/rules/registers.py:384`).

A credit note recorded positively in a plain sequence - ordinary in accounting
exports - is read as an invoice and *adds* to output VAT instead of reducing it.
An error of double its own value, in the direction that accuses the taxpayer.

**What it should do.** Add the canonical field and its aliases here, then detect a
credit note by its reference to an earlier invoice and cross-check that reference
against the population.

### 1.4 · Nothing publishes what the document cannot support

**Severity: medium.** The registers carry no tax treatment, no clearance status
and no delivery date, so whole rule families never fire. Step 1 knows this - it
knows which canonical fields mapped - but nothing says so.

A round showing only structural findings then reads as *the rules found nothing
wrong* when it means *the rules had nothing to work with*.

**What it should do.** Publish what the attached documents enable and what they
do not, from the mapped fields, beside the pack.

### Decision - the classification approach stands for the POC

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
not fixed - see 1.2 for the check that would settle it.

Improvement worth making later, when the POC is past: let an auditor's
correction teach the table. Today a reassigned sheet or a corrected column is
recorded against that sheet and forgotten, so the next file with the same odd
headers asks again. Storing the resolved pairs would compound with use and stay
reviewable, which a model would not.

**Accepting the approach does not dispose of 1.1.** That defect bypasses
classification rather than being part of it - the engine scored the file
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
a file and relying on the override to place it - the behaviour just removed. Its
subject is the auditor moving a sheet, so it now lands the sheet on the engine's
own reading and moves it from there.

**Running the integration tests.** `conftest.py` defaults `TEST_DATABASE_URL` to
port 55432, which nothing in the compose file serves, so all 152 integration
tests error out as connection failures on a plain `pytest`. Against a local
Postgres:

    TEST_DATABASE_URL="postgresql+psycopg://audit@localhost:5432/audit_test" \
      uv run --extra dev pytest

Worth settling that default rather than leaving the suite looking broken.

---

## Step 2 · Parse

**What it does.** Turns mapped columns into stored rows. Registers go through
`app/ingest/registers.py`, the return through `app/ingest/returns.py`. On the
worked case: 16 boxes, 1,870 sales lines, 918 purchase lines, one subtotal
skipped from each register with its reason and source recorded.

The register parser is careful. It finds its header wherever it sits, maps the
columns to canonical names, and afterwards reads every cell **by name**, so a
column nobody asked for is never read. Subtotal lines are separated with a
stated reason rather than counted as invoices.

The return parser was not, and in this flow the return is the document that
usually arrives first and alone.

### 2.1 · A rate column became the VAT figure - FIXED

**Severity: critical.** The return parser took the first two numbers on a row as
the value and the VAT, wherever they sat. It never read a header. Many returns
carry a rate between the two:

```
Description            Amount        Rate    VAT
Standard rated sales   42,810,938    0.15    6,421,640

parsed →  amount = 42,810,938.07     vat = 0.15
```

Output VAT of 6.4 million read as fifteen halalas, silently. The reconciliation
then compares that against the register's real output VAT and reports the whole
6.4 million as an unexplained difference - a fabricated under-declaration
against a taxpayer who filed correctly.

It had never surfaced because the demo pack writes label, amount, VAT and
nothing else. The only layout ever exercised is the one the heuristic happens to
get right.

**Fixed in two layers.** Where the sheet carries a header, the columns are read
by name exactly as a register's are, so an extra column is not read at all.
Where it does not, position is used but checked first: a rate is written either
as a fraction or as a whole percentage, and either way it is tiny beside the
figure it is charged on. The judgement is made per column over the whole sheet
rather than per row, because one line can be ambiguous - a zero-rated box reads
0.00 either way - while a column carrying 0.15 down a return is not.

The guard is bounded so it cannot overfire: VAT of 15.00 on sales of 100.00 stays
a VAT figure, because nothing on that row is a hundred times larger.

Changed: `app/ingest/returns.py`. Tests: six added, 565 pass.
Samples: `docs/samples/vat-return-layouts.xlsx` - five layouts, what each
produced before and after.

### 2.2 · A return's box labels have one spelling each - OPEN

**Corrected.** This was first recorded as `zero_rated_sales` having no aliases.
That key does not exist: the box is `zero_rated_domestic_sales` and it does have
one. The check behind the original entry used a key that was never in the
schema, and the entry stood until it was re-read.

The real defect is thinner and wider. Every box carries exactly one spelling
plus its number:

    standard_rated_sales        ('standard rated sales', '1', 'box 1')
    zero_rated_domestic_sales   ('zero rated domestic sales', '3', 'box 3')
    exempt_sales                ('exempt sales', '5', 'box 5')

and `_match_box` compares by equality or substring, with no fuzzy fallback. So a
return that words a box even slightly differently loses it:

    "Zero rated domestic sales"  -> matches
    "Zero rated sales"           -> no match

The register's dictionary carries five to eight spellings per field, Arabic
among them, and falls back to character similarity for anything misspelt. The
return, which is the document an audit usually starts from, has neither.

Taken with 2.3 this is one defect rather than two: an unrecognised box goes to
`unmatched_rows` and is discarded, so a return can lose a box and say nothing.
What the sales boxes are actually called on a real ZATCA return is the open
question, and it is why a genuine return heads the sample request.

### 2.3 · Unrecognised rows are collected and thrown away - OPEN

**Severity: medium.** `unmatched_rows` is populated at `returns.py` and read by
nothing - not stored on the dataset, not returned by the API. A line the parser
does not recognise disappears without trace, which is also what makes 2.2
invisible: the zero-rated line lands there and is discarded.

The register's equivalent, `skipped_rows`, is stored and surfaced with a reason
and a source. The return should do the same.

### Noted for step 3

The register's arithmetic check (`SR-ARI-001`) verifies amount + VAT = total on
every line, and the return has footing checks of its own. Both would catch a
mis-parse - but both run at step 3 and report it as **the taxpayer's arithmetic
error**. A parsing mistake filed as misconduct, at HIGH severity, on a path that
can reach a letter. Worth settling when step 3 is reviewed: the same arithmetic
means one thing when scattered rows fail and another when every row does.

### 2.1 · A correction found by the samples

The first cut of the rate check judged each row against the rest of its own row,
and a real return broke it. Boxes declared at nil carry a rate like any other
line:

    Private healthcare / education to citizens   0.00   0.15   0.00

There is nothing on that row to compare 0.15 against, so the check answered "not
a rate" and one nil line cleared the whole column of suspicion. The rate was read
as the VAT again on every other row.

A nil line abstains now rather than voting. The unit tests missed it because
their rows were minimal; the sample workbooks, built as a real return, found it
immediately. Worth remembering: the fixtures that look like the real document
are the ones that catch this class of bug.

### 2.4 · A stated kind is assigned to sheets that plainly are not it - DEFERRED

Not for now, by the auditor's call. It needs a multi-tab file *and* a stated
kind to reach, and uploading the same file unlabelled works. Recorded so it
is a known boundary rather than a surprise: `vat-return-05-on-second-tab.xlsx`
will keep producing an empty return until this is picked up.

**Severity: high.** Found while checking the samples through the API.

`vat-return-05-on-second-tab.xlsx` is a cover sheet followed by the return, which
is an ordinary way for a taxpayer to send one. Uploaded stating `VAT_RETURN`,
*both* tabs are assigned VAT_RETURN - the cover included, because the only test
applied is whether the sheet has any rows at all. `_ingest_vat_return` then parses
`sources[0]`, which is the cover, finds no boxes, and the case holds a VAT return
dataset with nothing in it:

    vat-return-05-on-second-tab.xlsx    total sales: -    output VAT: -
    sheets: Cover=VAT_RETURN, Return=VAT_RETURN

With no kind stated, classification handles this correctly on its own: the cover
scores zero and only the return is assigned. So this is the same shape as 1.1 -
a stated kind applied without reference to what the sheet actually is - and it
produces the failure the solution design calls the most expensive way to be
wrong: a false *"they did not send it"* about a document the taxpayer did send.

The fix belongs with 1.1's: a stated kind should be applied to the sheets that
could plausibly be that kind, not to every sheet in the file.

### Sample returns

`docs/samples/` carries five complete, internally consistent returns for the same
taxpayer and period. Same figures throughout - standard rated sales
42,810,938.07, output VAT 6,421,640.71, net VAT due 3,362,859.43 - so any
difference between them is the layout and nothing else.

| File | Layout | Before | Now |
|---|---|---|---|
| 01 standard | label, value, VAT | correct | correct |
| 02 with rate column | header naming the columns, rate between | VAT read as 0.15 | correct |
| 03 rate no header | rate column, nothing naming it | VAT read as 0.15 | correct |
| 04 rate as percent | rate written as 15 | VAT read as 15.00 | correct |
| 05 on second tab | cover sheet, then the return | empty dataset | **still empty - see 2.4** |

### 2.5 · Evidence figures bypassed the money parser - FIXED

**Severity: high.** Found by asking why only the return had been examined.

A register's cells go through `money()`, which handles the ways a figure is
actually written. Eight variants put through the register parser, seven read
correctly: `"1,000.00"`, `"SAR 1,000.00"`, `"(1,000.00)"` as a negative,
`"05/01/2025"` as a date, a subtotal mid-sheet, a blank row inside the data. Only
a header below row twelve failed, and it failed loudly.

Evidence sheets went through none of it. `_ingest_evidence` stored every cell as
raw text, and the rules called `Decimal()` on it:

    "61000000"           -> EXCEPTION  Declared sales differ by SAR 18,189,061.93
    "61,000,000.00"      -> NOT_RUN    Rule did not complete: InvalidOperation
    "SAR 61,000,000.00"  -> NOT_RUN    Rule did not complete: InvalidOperation

A trial balance exported the ordinary way disabled the trial-balance checks. The
round survived, because the executor catches a rule that raises - that part was
right - but the auditor was shown a Python exception class as the reason, and
`checks_ran` simply dropped with nothing said. Accounting systems export with
separators by default, so on real files these checks had probably never run.

**Fixed at ingest.** Evidence columns that carry money are declared per dataset
kind and parsed through `money()` on the way in, so every rule against every
evidence type gets what a register already gets. Only those columns: an account
code is an identifier, and `4000` becoming `4000.00` would stop it matching.

A figure that still will not parse is stored as written - it is the auditor's
document and the text is evidence of what arrived - and the rules now report it
by name rather than raising: *"A revenue line in the trial balance could not be
read: credit reads 'see attached'."*

Verified end to end with `docs/samples/trial-balance-formatted.xlsx`, whose
figures carry a currency prefix and separators:

    EV-TB-001  EXCEPTION  Declared sales differ from trial balance revenue by SAR 2,193,630.07.
    EV-TB-002  PASSED     Output VAT agrees with the control account.

Changed: `app/investigation/ingestion.py`, `app/rules/evidence.py`.
Tests: four added, 569 pass.

Alongside it, unfixed: the evidence alias table is thin. `Dr`/`Cr`, `Code`,
`Type` and `Description` all map, but `"Account Title"` does not reach
`account_name`.

---

## Step 6 · Rounds and the handoff

Not reviewed. One finding so far, met while walking the app rather than reading it.

### 6.1 · A round can be re-run over evidence that has not moved - OPEN

**Severity: medium.** Found by an auditor clicking the button twice on a case
holding one document.

A round is meant to be an immutable analysis of a pinned set of inputs. Nothing
checks whether those inputs have changed since the last one, so a second click
produces a second round over the same bytes:

    round 1  INITIAL   57 checks  0 flags  pinned 2eb2dbd9
    round 2  ENHANCED  57 checks  0 flags  pinned 2eb2dbd9

Identical checksum, identical result. The trigger changed from INITIAL to
ENHANCED, so the platform distinguishes the two clicks; it just does not ask
whether there was anything new to analyse.

**Why it matters.** The round count reaches the audit report, which states
*"N round(s) executed"*. The case file would then claim the audit was worked
twice where one analysis happened - not a wrong figure about the taxpayer, but a
wrong statement about what the Authority did, in a document that gets signed.
Every lifecycle comparison between the two rounds also reads UNCHANGED, which is
noise in a trail meant to show what moved.

**What it should do.** The checksum is already pinned per round, so the inputs
are known to be identical before anything runs. Either decline and say the
evidence has not changed since round N, or make it a deliberate act - a button
that reads *re-run over unchanged evidence* rather than one that looks like
ordinary progress.

Worth settling alongside the rest of step 6, since it is the same question in
another form: what makes a round a round.

### Noted from the same walkthrough

The case period is 2025-01-01 to 2025-12-31 and the return uploaded covers
2025-01-01 to 2025-03-31. Nothing remarked on it, which is 3.4 reproduced in
ordinary use rather than in a constructed test.

---

## Later work

### 1.3 · Credit notes cannot be represented - FIXED

A credit note cancels or reduces an earlier supply, so it must reduce the tax
for the period. It was recognisable only by a negative amount, and both
conventions for writing one are in use: some systems write the figures negative,
others keep the sign in a document-type column and write them positive. A note
written positively was read as another supply and **added** to the tax due.

    INV-0001                                    100,000.00   VAT 15,000.00
    INV-0002                                     60,000.00   VAT  9,000.00
    CN-0001  adjusts INV-0001, written as       +40,000.00   VAT +6,000.00

    before   200,000.00 / 30,000.00
    after    120,000.00 / 18,000.00

An error of double the note's own value, in the direction that accuses the
taxpayer.

**What identifies a credit note is that it references an earlier invoice.**
Nothing else on a register does, which is why the sign could never do this job.
`original_invoice_number` is now a canonical field with its own aliases, stored
on the row and indexed.

The line keeps the figures as the taxpayer wrote them, because that is evidence
of what arrived. What changes is what the line *contributes*: a referenced line
reduces the period whichever sign it carries, and one already written negatively
is not negated a second time. Only aggregation is signed - per-line checks read
the raw figures, because `amount + VAT = total` still holds on a note written
either way.

**A new check, SR-CRN-001 / PR-CRN-001.** A credit note only evidences a
reduction if the supply it reduces is in the population. One pointing at an
invoice the register does not contain may be adjusting a supply from an earlier
period or from none at all, and an untraceable reduction in tax is exactly what
an auditor is looking for.

**NEG-001 changed meaning.** It excludes lines already identified as credit
notes and reports what is left: a negative nobody has explained, which is the
case it was always about. The CREDIT-NOTES flag now gathers both, and its
wording says which is which.

Changed: `ingest/mapping.py`, `ingest/registers.py`, `rules/registry.py`,
`rules/registers.py`, `investigation/models.py`, `ingestion.py`,
`orchestrator.py`, `flags.py`, migration `0011`.
Tests: five added, 583 pass.
Sample: `docs/samples/sales-register-with-credit-note.xlsx`.

### L1a · The legal basis comes from a reviewed table - FIXED

A confirmed finding took its citation from a similarity search over the corpus:
the flag's topic tags were embedded and the highest-scoring passages became the
legal basis, travelling on into the taxpayer's letter. Nobody chose them. On the
worked case a zero-rating evidence question was founded on the rule about time
of supply, because both mention exports.

Two runs over identical evidence could cite differently, which is the property a
tax authority cannot defend.

`app/domain/legal_basis.py` holds the reviewed mapping, **committed empty**. A
finding whose code is not in it carries no basis at all, and the auditor supplies
one - the outcome screen already allows it. An empty field somebody must
complete is honest where a plausible article nobody selected is not.

Retrieval is untouched and keeps its own job: showing an auditor what a passage
says. It no longer decides.

**Outstanding: L1b.** Thirteen rows, one per flag the platform can raise, each
needing an instrument, an article and what follows. A specialist's afternoon,
not an engineering task. `unmapped()` lists what is left.

Changed: `app/domain/legal_basis.py` (new), `investigation/service.py`.
Tests: five added.
