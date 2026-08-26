# E-AUDIT — Solution Design

**Read this first if you are implementing or re-implementing this system.**

This is the target design, written to be self-contained. It states what the system does, the
rules that must not be broken, where a model may and may not be used, and the specific mistakes
that must not be recreated. It is the product of a file-level review of an earlier
implementation; the detailed findings behind it are in `module-review-notes.md`.

---

## 1 · What this is

An AI-assisted **VAT audit workbench for ZATCA** (the Saudi Zakat, Tax and Customs Authority).

It begins **when the taxpayer's documents arrive.** The risk assessment and the information
request happened before the app saw the case, in the auditor's own words. Everything the system
needs is in the files the taxpayer sent, plus what ZATCA already holds.

Three modules, in order:

| Module | Question |
|---|---|
| **1 · Taxpayer Correspondence** | Did we get what we asked for? |
| **2 · Investigation** | What does the evidence mean? |
| **3 · Audit Report** | What did the auditor conclude? |

**Tax type in scope: VAT only.**

---

## 2 · The invariants

These are not preferences. Breaking any one produces a system a tax authority cannot defend.

### 2.1 · The deterministic core computes every number

Python owns every figure and every verdict. A model writes **language only**.

- For structured prose, the model emits **placeholder tokens** (`{{difference}}`,
  `{{expected}}`) which the engine substitutes with its own values. A verifier rejects any bare
  numeral before display.
- For letters and free prose, the rule is enforced in substance: **every numeric literal in the
  draft must already appear in an engine-authored facts block.** The model may repeat a figure it
  was handed; it may never introduce one.
- Every failure falls back to **complete, sendable deterministic output** — never a stub. The
  whole application must work with no model available at all.

### 2.2 · Qualify, then sum

Rules decide which documents belong in a box and a period **before** anything is totalled.

```
Σ qualifying lines        = expected
expected − declared       = difference
difference − evidence     = unexplained
```

**There is deliberately no pre-qualification total.** Such a figure would have to include
documents the rules place in another period and exclude documents the rules admit — it
corresponds to nothing real. The narrowing is published as a **funnel**: a partition of the
population, one step per rule that set documents aside, never a bridge or waterfall.

A rule that fires has already changed which documents count. There is nothing left for it to
"explain".

### 2.3 · The outcome vocabulary is closed

Findings may only be stated in wording the Authority supplied. An agent raises a **code**; the
statement attached to that code is what gets written down. Nothing is phrased at a call site.

Statements carry **no digits** — the amount is computed by the adjudicator and travels alongside,
never interpolated into the sentence.

### 2.4 · The legal basis is reviewed, not retrieved

Which article founds which finding is a legal judgement, written down and validated against the
corpus at load time. **Never ask a model to select a provision** — it would answer differently on
two runs over identical evidence, which is the one property a tax authority cannot defend. A code
with no mapping resolves to `not-found`, never to whatever ranks first.

### 2.5 · Findings rest on evidence, not on tests

One measurement can support several findings at once. A sales listing above the return is
simultaneously "higher than declared", "not disclosed", "does not correspond" and — with no trial
balance — a fourth variant. **Four readings, one excess.**

Every finding therefore carries a **basis** identifying the evidence it rests on. Exposure counts
each basis **once**, taking the largest reading rather than the sum. Without this, one SAR 618,000
excess was reported as SAR 1,854,000 and the taxpayer letter stated the same figure four times.

The basis comes from the **adjudicator**, not the test name: a test that delegates to another must
return the other's basis, or the excess is counted twice.

### 2.6 · The auditor decides

```
The AI proposes  ·  the engine settles  ·  the auditor decides
```

A confirmed hypothesis is a **proposal that survived testing**. It becomes a finding when a person
accepts it. Only accepted findings reach the report and the outbound letter. This distinction must
be visible in the data model, not just in the wording.

---

## 3 · The deterministic / model boundary

The single rule that decides where each job goes:

> **Deterministic where the input is data with a closed candidate set.
> Model where the input is prose a person wrote — behind a human gate.**

The line is **not** "email versus file", and it is not "AI versus code". It is *open-ended input
versus closed candidate set*.

| Input | Treatment |
|---|---|
| A request email a person typed | **model** — closed output set, auditor confirms |
| Column headers a person typed | **model** — closed target set, mapping shown |
| A typed question in the assistant | **model** — routes to a closed action set |
| A purchase description a person typed | **model** — shortlists, never disallows |
| Two lists of canonical column names | **deterministic** — set comparison |
| Rows and amounts | **deterministic** — arithmetic |
| Which article founds a finding | **deterministic** — reviewed table (2.4) |
| Which documents qualify | **deterministic** — declarative rules |

**A model that is wrong about prose costs a click. A model that is wrong about a figure corrupts
an assessment.** Everything follows from that asymmetry.

### Degradation

Every model surface has a deterministic fallback, labelled as degraded:

| Surface | Fallback |
|---|---|
| Request reader | keyword cue table |
| Header mapper | alias table |
| Assistant routing | keyword cue table |
| Letter drafting | engine-written prose, complete and sendable |

---

## 4 · Module 1 · Taxpayer Correspondence

### 4.1 · Pipeline

```
.eml / .msg files
      │
 1  PARSE       stdlib email — headers, body, attachments      deterministic
      │
 2  READ        Request Reader → catalogue keys + columns      ◀── MODEL
      │
 3  CONFIRM     auditor edits and accepts → RequestItem rows   ◀── HUMAN GATE
      │
 4  MAP         Header Mapper → canonical column names         ◀── MODEL
      │
 5  EXTRACT     openpyxl / csv → rows under canonical names    deterministic
      │
 6  ROUTE       Document Router — column shape → checklist line deterministic
      │
 7  CHECK       completeness checks → gaps                     deterministic
      │
 8  DRAFT       Chase Writer → verifier                        ◀── MODEL + VERIFIER
```

Model at the two ends, deterministic in the middle. Both ends are prose a person wrote.

### 4.2 · Step 1 · Parse

Read `.eml` with the standard library. Take from the headers:

- **`Date`** — the message's sent date. **Leave null when absent**; never substitute the filing
  date. The UI must say *sent* or *filed* accordingly.
- **`From`** — decides direction. **The header decides, not the endpoint.**
- Attachments: filter to real document types. A signature image is not evidence and must not
  enter the completeness check.

Require at least one header before accepting a file as a message — a permissive parser will read
arbitrary bytes as a body, and filing that puts binary noise on the case in the taxpayer's name.

File a chain in **sent order**, with drop order as the tiebreak. One unreadable file is a line in
the result, not a rejected upload.

### 4.3 · Step 2 · Request Reader (model)

Reads **the whole chain in one pass**. Only ZATCA's own messages define the request — a taxpayer
reply saying *"please find the sales analysis attached"* must never create a request item, or the
taxpayer is chased for something they sent.

**Output contract** (use constrained / grammar-based decoding, not free-form JSON):

```json
{
  "items": [{
    "key": "sales-analysis",
    "quote": "1. A detailed sales analysis for the period, with the following columns: …",
    "columns_stated": "stated",
    "columns": ["invoice_date", "invoice_number", "…"],
    "excluded": false,
    "confidence": "high"
  }],
  "period_from": "2025-01-01",
  "period_to": "2025-03-31",
  "deadline": "20 working days",
  "expected_format": "xlsx",
  "unplaced": ["…sentences that matched nothing…"]
}
```

**Enforced in Python after the call:**

1. `key` not in the catalogue → **dropped**. The model selects from a closed set; it never
   defines one.
2. Every column name → the canonical normaliser. The model proposes wording; the code owns the
   canonical form.
3. `excluded: true` → shown to the auditor as excluded, **never silently created**.
4. Inbound messages are never read for the spec.

**Why `columns_stated` is a three-way verdict.** A regex cannot distinguish *"no columns were
stated"* from *"stated in a phrasing I do not recognise"* — both return nothing. The model must
answer **stated / not-stated / unclear** positively, because that is what makes falling back to
the catalogue default *safe* rather than a guess. When it falls back, **say so on screen**;
otherwise the taxpayer is chased for columns nobody requested.

**Merging a chain:** items union, keeping the earliest quote; columns union; the **first** period
stated stands, with any disagreement *reported* rather than resolved (a second period is either a
typo or a widened scope, and a parser cannot know which); the **last** deadline wins, because a
chase granting ten more days replaces the date rather than adding to it.

### 4.4 · Step 3 · Confirm — the gate

The auditor sees the reading — every item with the sentence that produced it, unplaced lines,
excluded items, and whether columns were stated or defaulted — and accepts, drops or adds.

**Only the confirmed spec is persisted, and it is the spec the completeness check runs against.**

> **This gate is the reason a model may read the email at all.** A wrong reading costs two clicks.
> A wrong reading that binds costs a round trip with the taxpayer.

### 4.5 · Step 4 · Header Mapper (model)

Maps the uploaded file's header row to canonical column names.

```
"Invoice No."     → invoice_number
"Amount of Tax"   → vat_amount
"Net"             → taxable_amount
```

Free text a person typed, a closed target set, ~8 per file, one call.

**This is the one model output that can reach a figure**, so it carries two guards:

- **Show the mapping** for the auditor to correct — eight rows, read once.
- **Sanity-check after mapping.** If `vat_amount` is not roughly the applicable rate ×
  `taxable_amount` across the rows, the mapping is probably wrong. This catches the dangerous swap
  specifically.

Keep the alias table as the no-credentials fallback.

### 4.6 · Steps 5–7 · Extract, Route, Check

**Extract** — read **every worksheet**, choose the data sheet by how many recognised columns it
carries and then by row count. Reading only the first sheet reports a workbook with a cover tab as
having none of the requested columns — a false *"they did not send it"*, the most expensive way to
be wrong, because it costs the taxpayer a round trip over a file they already supplied. Split a
totals row off into stated totals rather than counting it as data.

**Route** — decide which request item a file answers **by its column shape**, not its filename or
an id the UI forgets to pass. A file carrying `supplier_name` is a purchase analysis whatever it
is called. Confident match → file it against the item. Weak → *needs auditor review* with the
candidates named.

**Check** — deterministic, no model. Both sides are canonical names by now, so this is a set
comparison plus row-level tests:

| Check | Catches |
|---|---|
| wrong format | a PDF where a spreadsheet was requested |
| wrong document | under half the requested columns present |
| missing column | a requested column absent |
| other worksheet | those columns are on a tab that was not read |
| empty mandatory field | present but blank, citing row numbers |
| sparse column | present but blank on more than half the rows (advisory) |
| period coverage | rows do not span the period requested |
| footing | the stated total ≠ the sum of its own column |

**Only the latest document per item is checked.** A taxpayer answering a chase resends the
corrected file against the same item; re-checking the superseded version keeps reporting gaps
they have already fixed and the loop can never close.

**Present the result in four words an auditor uses** — Received / Missing / Incomplete / **Needs
auditor review**. The distinction that earns its place is the last two: *incomplete* is a defect
the taxpayer must fix, *needs review* is the checker admitting it cannot decide. A chase written
from the second should not have been sent.

**Approve / Challenge on every row.** A challenge requires a reason and **changes behaviour**: the
row stops being chased. It does not delete the gap or rewrite its state — the file must show both
what the checker found and why a person overrode it.

### 4.7 · Step 8 · Chase Writer (model)

Drafts the follow-up **from the outstanding gaps alone**. Re-asking for something already supplied
is the fastest way to lose an auditor's trust, and challenged rows are already excluded.

Guarded by the correspondence verifier: **every numeric literal must already appear in the
engine-authored facts block.** One corrective retry, then the deterministic letter.

Nothing is sent from the app. The draft is for a person to send.

### 4.8 · Module 1 agents

| Agent | Model | Fallback |
|---|---|---|
| **Request Reader** | yes — 30–70B instruct | cue table, labelled degraded |
| **Header Mapper** | yes — 7–14B sufficient | alias table |
| **Document Router** | no — column-shape scoring | — |
| **Chase Writer** | yes — 30–70B instruct | engine-written letter |

---

## 5 · Module 2 · Investigation

### 5.1 · Step 1 · Population

The taxpayer's uploaded listing **is** the population. State what a spreadsheet cannot say rather
than assuming it:

- **No clearance status** → every row is `reported`, never `cleared`.
- **Usually no delivery date** → timing rules simply never match. They are not "assumed
  satisfied"; the funnel shows **no step** for them, which is the honest reading.
- **No counterparty class** → counterparty-scoped rules cannot fire.
- **Category** — read an explicit column when present, else infer from rate (15% → standard,
  0% → zero-rated). A rate that is neither is left **uncategorised**, never defaulted into a box
  it was not shown to belong to.
- **A row with no readable VAT amount is skipped, not summed as zero.**

**Three requirements that a previous implementation got wrong** (§7 explains why each matters):

1. **Sum every candidate listing for a direction**, not the first match, and name each file on the
   funnel's population step.
2. **Choose the listing by column shape**, filename as tiebreak, and warn when they disagree.
3. **Detect a credit note by `original_invoice_number`** — only a credit note references an
   earlier invoice. Cross-reference it against the invoices in the listing.

Publish what the document **enables**: *"this listing carries no delivery date, clearance status
or counterparty class, so timing and status rules have nothing to act on."* Without it a funnel
showing only structural steps reads as *the rules found nothing wrong* when it means *the rules
had nothing to work with*.

### 5.2 · Step 2 · Qualify and sum

Two phases:

- **Structural** — is this line in this box at all? Status, category, rate. **Not toggleable**: a
  rejected document is not an explanation an auditor may switch off.
- **Coded** — declarative rules, each firing only while enabled. Three actions: admit, exclude,
  defer to next period.

**Rules are data, not code.** A rule is a record — stage, action, predicate, reason code, label.
Three properties follow: a reviewer can read the rule set without running anything; toggling one
genuinely moves the expected figure; and the same predicate can compile to SQL for a set-based
batch path. Any scope (sector, counterparty) must live **inside** the predicate, or the batch path
silently runs the rule on everyone.

**Order matters.** Stages run population → identity → status → tax-point → category → adjustment →
aggregation → timing → materiality → risk. The critical adjacency is **tax-point before
adjustment**: a line is deferred to the next period *before* notes are netted, so a note never
lands in a period its original has left.

**First match wins per line**, so exactly one rule is on record as the reason a line did not
qualify. That is what makes the funnel a partition rather than an argument.

### 5.3 · Step 3 · Compare

```
expected − declared = difference
difference − evidence − rounding = unexplained
materiality = max(SAR 1,000, 0.5% × declared)
```

- **Rounding** is computed from per-invoice amounts and closes automatically — it is an artefact,
  not a judgement.
- **Taxpayer evidence** is the one thing that can account for a difference after the fact. The
  auditor confirms the amount by hand. It is never mixed in with a rule.
- **If evidence exceeds the difference, say so.** Clamping silently to zero hides the fact that a
  figure was double-counted or booked to the wrong box.
- **Direction differs by box.** On sales, expected > declared is the revenue risk. On purchases,
  declared > expected is. Same code, opposite sign.
- **Three states**: within materiality → supported; above, in the risk direction →
  potential-finding; above, in the other direction → **unresolved** (the figures disagree and
  nobody knows why, but there is no revenue at risk — usually an evidence problem, not a taxpayer
  one).
- **If the listing still has blocking gaps from Module 1, label the figure a floor**, not a
  settled expected return — on **both** boxes.

### 5.4 · Four modes

The previous implementation stretched one contract across three unlike jobs and omitted a fourth
capability entirely. Keep them distinct:

| Mode | What it is | Example |
|---|---|---|
| **Check** | a standing test that always runs | invoice conditions · missing support |
| **Hypothesis** | propose a *mechanism*, confirm or kill it | *is the gap exactly one invoice?* |
| **Compute** | answer a direct question over the rows | *total the VAT column for January* |
| **Scan** | surface what is unusual, proposing nothing | duplicate numbers · one supplier 40× · round amounts · 31-Dec dates |

**Only Hypothesis needs the propose-and-adjudicate contract.** Characterising a difference — is
this excess "higher than declared" or "not disclosed" or "does not correspond"? — is a **wording
choice between outcome codes over one measurement**, not a testable proposition. Model it as one
matter with alternative characterisations, not as four hypotheses that three separate mechanisms
must then collapse back into one.

**Scan is what an auditor actually does** — sort by amount, find the odd thing, request invoice
copies for the twenty rows that look wrong. It is also what makes blocked-input tractable, since
risk-sampling beats classifying every row.

### 5.5 · The hypothesis contract

An agent returns **language only** plus a typed, engine-executable test:

```
id · agent · claim · why · outcome_code · test(kind, box, params)
```

- **`claim`** is exploratory language written to be tested. It **never goes outbound**.
- **`why`** is the observation that triggered it. An auditor defending a finding cannot say *"an
  agent proposed it"* — so record the observation, not a precondition. *"3 requested items remain
  outstanding"* is a `why`; *"the file can be totalled"* is not.
- **`outcome_code`** is the vocabulary entry this becomes **if confirmed** — the only route from
  an agent to words in a report.

**Fire on an observation, not on file existence.** A roster that proposes the same set on every
case is a checklist wearing the vocabulary of inference — and it is why `why` degenerates into
boilerplate. Then confidence has something to derive from, and the difference-shaped hypotheses
have a trigger.

**Include the difference-shaped tests.** They are the explanations that *clear* a taxpayer, and
they are the cheapest and most convincing thing an auditor can offer:

| Test | Says |
|---|---|
| single-document | the gap is exactly one invoice |
| paired-offset | output is short by exactly what input is long — a misposting, not lost revenue |
| period-shift | the gap equals supplies whose tax point falls next period |
| rate-misapplication | the gap equals the base at one rate rather than another |
| decimal-shift / transposition | a keying error, not hidden sales |

**An agent proposes nothing when its preconditions are absent.** Silence is correct behaviour.

### 5.6 · The adjudicator

Deterministic Python, dispatched on test kind. Returns status, **amount**, an engine-authored
explanation (real digits are fine — no model wrote it), and the **basis** (2.5).

Three verdicts, and the third is not a failure:

- **confirmed** — the defect exists. A refutation is the good outcome for the taxpayer.
- **refuted** — tested, did not hold.
- **insufficient-evidence** — a column that is not there cannot be tested, and saying so beats a
  confident answer computed from nothing.

**Never let a model adjudicate.** Joining two lists and comparing totals is closed arithmetic; a
model would make it slower, unreproducible and unauditable, and would put a model in front of a
figure.

**A control that checks our own arithmetic** — recomputing figures the auditor keyed by hand from
the source document — must run on every path and be **reported first and separately**. Everything
downstream of a transcription error is unsafe until it is fixed, and it must never be allowed to
"explain" the case with our own mistake.

### 5.7 · Pricing a finding honestly

A finding's effect must match what its test can actually support. A test that shortlists by
matching words against free text a taxpayer typed **cannot distinguish a law firm's client dinner
from a caterer's stock**, and must not be priced as a firm adjustment beside a finding resting on
arithmetic. Shortlisting tests should read as documentation risk until a person has looked.

### 5.8 · The assistant

**Model routes; deterministic executes.** Three guards:

1. **The action set stays closed** — the model returns one of N known keys, exactly as the request
   reader returns catalogue keys only. Semantic routing is not arbitrary execution.
2. **Side-effecting actions confirm before firing.** *"I don't want to send the chase yet — what's
   still missing?"* must not write the letter. Confirmation is robust to routing being wrong at
   all, which perfect routing never is.
3. **Figures come from the engine**, and prose is verified. Routing is the only thing that changes.

**Route an unrecognised question into the query algebra**, not into a menu. The assistant and the
calculation agent are the same feature; build them as one.

### 5.9 · The query algebra

The auditor's own arithmetic. A described method is translated into a query from a **closed
algebra** and executed in Python — the model never does arithmetic, so a misread surfaces as a
visible wrong query rather than a wrong number wearing the engine's authority.

```
aggregations:  sum · count · count_distinct · average · max · min · group_by
filters:       eq ne gt gte lt lte between contains is_blank not_blank
```

**Add `group_by`.** Without it *"which supplier appears most?"* is not expressible, and that is
the shape of question an auditor actually asks.

Four refusals that matter more than the algebra:

- A method carrying a condition the deterministic reading cannot express — *"for January only"*,
  *"excluding the credit notes"* — is **declined outright**, never flattened to a bare
  aggregation. Reporting the auditor's *correct* figure as a disagreement is the most expensive
  mistake this feature can make.
- A method outside the algebra is **not-checkable**, never approximated.
- Several documents and none named → **ask which**. Answering a sales question off the purchase
  listing is precisely the error this exists to catch.
- An auditor-supplied query is used verbatim and never sent to a model.

A cell with nothing readable in it is **skipped, not counted as zero**, and the explanation says
how many were skipped.

### 5.10 · Persistence and the loop

- **A hypothesis is identified by what it claims**, not by when it ran — a stable id, so a re-run
  merges into the same row.
- **A verdict that moves says so.** Keep the previous status beside the new one, and flag any
  auditor decision made before the ground shifted for re-confirmation.
- **A hypothesis the roster stops proposing is marked stale, not deleted.** What was investigated
  is part of the file.
- **The loop back to the taxpayer:** a hypothesis that cannot be settled on the evidence held is
  parked as `pending-info` (so an unanswered question is not read as a settled verdict), a thread
  opens carrying the hypothesis id with a drafted request, and when a document arrives *on that
  thread* the hypothesis is offered for re-testing. Compare against the thread, not the case — a
  file uploaded for a different enquiry is not an answer to this one.

### 5.11 · Confidence

Compute a composite over named signals — data completeness, documentary evidence, cross-source
consistency, regulatory support, independent validation, contradictory evidence, outstanding
information. **Show a band, not a score.** "65% confident" reads as a calibrated probability
nothing here can support, and in a dispute it would be quoted back as though it had been measured.

Publish the signal breakdown so the band can be argued with. Never merge confidence with the
amount beside it: a hypothesis can be strongly supported and worth very little.

**Do not hand-type confidence into the roster**, and do not let a hand-typed literal decide which
explanation the auditor reads first.

### 5.12 · Module 2 agents

| Agent | Owns | Model |
|---|---|---|
| Regulations | invoice & credit-note conditions · blocked input | no — field presence |
| Data Entry | decimal shift · transposition · out-of-character magnitude | no — arithmetic |
| Calculation | listing vs declared · POS vs declared · unreproduced figures | no — arithmetic |
| Evidence & Coverage | missing documentation · non-correspondence · secondary activity · non-cooperation | no |
| ZATCA Reconciliation | invoices the Authority holds that the listing omits · value mismatches | no — closed matching |
| **Scanner** | outliers and patterns across the rows | no — statistics |
| **Assistant** | route a question, answer via the query algebra | **yes** — routing only |

**Six of seven need no model.** That is the design working as intended.

### 5.13 · Matching against the Authority's own records

Optional; a case with no dataset behaves exactly as before.

**The matching is deterministic and is not an agent.** Joining two invoice populations is a closed
problem. Declare the comparisons the way qualification rules are declared — a rule names the shape
it applies to (pair / unmatched / group / row / population), a predicate, and how to describe
itself.

- **One side is not a comparison.** With only one population, every record matches nothing, and
  reporting them all as unmatched would be a fabricated finding carrying a fabricated amount.
  Refuse, and name the missing side.
- **References match normalised and display as written.** `INV-001` and `inv 001` are the same
  invoice; but the auditor has to find the row in their own spreadsheet, and `INV001` is not a
  string that occurs in it.
- **Two rules never describe one disagreement.** A date difference across a month end is one
  rule's, not also another's.
- **The amount is read per rule, never summed across them.** An invoice absent from the listing is
  money additional to everything the listing totals; a restated figure is a movement within it.
  Different bases (2.5).

The agent's part is only the judgement the matcher cannot make: whether a population of unmatched
invoices is worth putting to the taxpayer, and as what.

---

## 6 · Module 3 · Audit Report

Reviewed only in outline. What is established:

- **The report and the outbound letter must read from the same source** — the findings the auditor
  **accepted**. A previous implementation built the report from accepted findings and the letter
  from the engine's own verdicts, producing a banner reading *"no finding has been confirmed yet"*
  directly above a letter asserting eight findings and most of a million riyals of tax.
- **A computed difference is a fact the letter may report; on its own it may not carry a
  proposal.** With nothing accepted, say the review is not concluded.
- **The letter is always drafted**, even when there is nothing to assert — a panel that vanishes
  leaves an auditor unable to tell an application with no letter for them from one that failed.
- **Every field is editable and the edit must reach the document.** Rulings, penalties and meeting
  dates are judgements the tool has no business making; naming the gap while offering no way to
  close it is a form you cannot fill in. Apply overrides in the **one** place the JSON view, the
  download and the printable page all pass through — an edit visible on screen but not in the
  download means the auditor sends the version they had already corrected.
- **What was replaced is kept**, and an **empty save reverts** to the engine's value rather than
  blanking the line. A rewritten letter loses its verifier badge — that badge describes what the
  checker saw, and the checker never saw the auditor's words.
- **A draft is not correspondence.** Filing an unsent draft in the trail would make the case file
  claim a letter went out while it is still being written.
- **Three kinds of gap must look different**: `[not held]` for something the Authority holds in
  another system, `[for the auditor to complete]` for a judgement the tool must not make, and a
  filled value. Filling either marker from a guess puts an invented fact under the Authority's
  letterhead.

---

## 7 · Traps — do not recreate these

Each of these was a real defect. They share a shape: **a plausible number with a confident
explanation attached, and no way for the auditor to know.**

| Trap | What happened |
|---|---|
| **Only the first listing is read** | A taxpayer sending three monthly files had two silently ignored. Expected VAT was a third of reality and the shortfall read as a large under-declaration. **It fabricates a finding out of a filing convention.** |
| **Credit note read as an invoice** | Detected by name fragment or negative sign, so a note recorded positively in a plain sequence *added* to output VAT instead of reducing it — an error of double its own value, in the direction that accuses the taxpayer. |
| **Filename beats column shape** | `Purchases_for_sales_dept.xlsx` read as the sales population. Every downstream figure about the wrong side of the business. |
| **The confirm button did nothing** | The auditor confirmed a spec that was never persisted; the checker ran against items from a different source. **The auditor confirms one thing and the checker uses another.** |
| **Uploads never attached to what they answer** | Files arrived unrouted, reported as *unrequested*, while the item they answered still read *Missing*. |
| **Negation invisible to the parser** | *"Do not send the sales analysis, send the purchase analysis"* created both items and chased the taxpayer for the excluded one, in the Authority's name. |
| **Routing with side effects** | *"I don't want to send the chase yet — what's still missing?"* matched `chase` first and **wrote the letter**. |
| **Findings summed across readings** | Four characterisations of one excess added together: SAR 1,854,000 reported against a real SAR 618,000. |
| **The difference-shaped tests gated off** | Implemented and unreachable — the explanations that could clear a taxpayer never ran. |
| **Silent clamps and unused signals** | Evidence exceeding the difference zeroed without comment; a capability report computed and never displayed; a parsed deadline discarded in favour of a constant. |

**A general lesson worth stating:** a passing unit-test suite did not catch any of these. Every one
is an integration failure — a component correct in isolation and either never called or called
with the wrong input. **Write the journey tests: a confirmed spec reaching the completeness check,
a multi-file listing summing correctly, a positively-recorded credit note reducing output VAT.**

---

## 8 · Models and serving

Target: **open-weight models, self-hosted in-Kingdom.** The architecture suits this well — the
model never states a figure, never selects a legal basis, never chooses an outcome code, and every
sentence it writes is verified before display. **A weaker model degrades polish, not correctness.**

| Job | Difficulty | Class | Failure mode |
|---|---|---|---|
| Route a question to a closed action set | easy | 7–14B instruct | wrong action → auditor re-asks |
| Map column headers to canonical names | easy | 7–14B, or embeddings | caught by the shown mapping + rate sanity check |
| Classify a purchase line | easy | 7–14B, or embeddings + cache | a row on a shortlist a human reviews |
| Read a request email → catalogue keys | moderate | 30–70B instruct | caught by the confirm gate |
| Draft chase / verdict / assessment | moderate | 30–70B instruct | rejected by the verifier → deterministic draft |

**No job needs frontier capability.** The hardest is reading a conventionally written business
email into a closed set of ~16 keys, gated by a human before it binds.

**Requirements:**

- An **OpenAI-compatible endpoint** (vLLM, TGI or equivalent). All model access must funnel
  through a single boundary module, with the active model and endpoint as pure configuration —
  swapping provider or model must touch no call site, no agent, no prompt and no frontend code.
- **Grammar-constrained / structured decoding** wherever a schema is expected. Open models are
  markedly weaker at free-form JSON than at guided output. Keep the retry-then-fallback path
  regardless.
- **A local embedding model** is worth having for supplier-name classification and header
  similarity — cheaper and more consistent than a generative call.
- **Cache classifications by normalised key** (supplier name → category). The cache becomes a
  reviewable lookup table, which buys back the reproducibility a per-row model call loses.

**Prompt hygiene:** all untrusted case data goes in the **user turn**, never the system block. The
auditor's standing instructions for a case ride in the user turn too, fenced, below the frozen
rules — so an instruction demanding a figure produces a rejected draft, not a wrong figure wearing
the engine's authority. **Exclude the standing instructions from the two surfaces that *read*
rather than write** (extracting a figure from a taxpayer letter, translating a stated method into
a query): an extractor told what to expect is a reader that finds it.

---

## 9 · Where the domain knowledge lives

Six tables carry all of it. **To change what the system believes about VAT, edit a table — not
logic.** This is the property that lets a tax specialist review the system without reading Python.

| Table | Holds |
|---|---|
| **outcomes** | what a finding may say — the Authority's own wording, verbatim |
| **basis** | which article founds each outcome, and what follows |
| **catalog** | what an auditor may ask a taxpayer for, and the columns that make each checkable |
| **rules** | which documents qualify for which box and period |
| **rule_taxonomy** | stages, and the reason codes describing *why* two figures differ |
| **scope** | what the system reconciles and what it deliberately does not |

Keep the corpus of regulations as a **file committed to the repository**, not a database built at
startup: somebody must be able to read what the application believes an article says without
running anything, and a diff must show it when that changes.

---

## 10 · Known coverage limits — state them, do not hide them

- **Input over-claims cannot be proved from the taxpayer's own documents.** The evidence lives in
  the *supplier's* outward invoices — the same authority's data, under a different taxpayer's
  number. Extending invoice matching to the purchase side is the single highest-value coverage
  extension available, and it is data, not method.
- **Matching against ZATCA's records catches only sales the taxpayer documented and then did not
  declare** — never a sale that was never invoiced at all (cash trade).
- **The direct comparison of ZATCA's records against the return is never run.** It is the one
  comparison needing no cooperation from the taxpayer, and it could clear or flag a case before a
  single document is requested.
- **The tax point is approximated by invoice and delivery dates.** The real rule is the earliest
  of supply, invoice or payment, with special cases for continuous supply and advance payments. A
  production engine needs this.
- **Blocked-input categories need the article's own sub-clauses and its exceptions** (re-supply,
  statutory obligation, restricted vehicles). Without the exceptions, a car-rental fleet and a
  caterer's stock are flagged identically to a law firm's client dinner.
- **Partial exemption, amended-return version chains, bad debt, VAT groups and cash accounting**
  are out of scope. Tag each exclusion with the reason code that would carry it, so a gap is a
  stated design boundary with a named home in the taxonomy rather than an oversight.

---

## 11 · If you are deciding whether to rewrite

The defects found in the previous implementation distributed like this:

```
5  built, tested, and never called
6  silent failure — a plausible number with no way to know
3  determinism applied to prose
4  a data table too thin to do its job
```

**Almost nothing was architectural.** The invariants in §2 were sound and consistently applied
across ninety files; the wiring around them was unfinished. If an implementation exists, repairing
it in the order below is usually the better trade — and the domain tables in §9 are worth carrying
across either way, because they are the part that did not come from a model.

**Order, whichever route you take:**

1. Get the **population** right — every listing summed, credit notes detected, shape over filename.
2. Wire the **confirm gate**, so the approved spec is the checked spec.
3. **Route uploads** to the item they answer.
4. Un-gate the **difference-shaped hypotheses**.
5. **Surface what is currently silent** — capability, the evidence clamp, the floor caveat on both
   boxes.
6. **Model reads the email; model routes the assistant** — only now. A model reading into a broken
   pipeline produces confidently wrong specs.
7. Add **Scan**, and route unrecognised questions into the query algebra.
8. Extend invoice matching to the **purchase side**.

**Fix the arithmetic before improving the language.** A better explanation of a wrong number is a
more persuasive wrong answer.
