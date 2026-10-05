# Readings / Semantics: grouping, Rule 15/16/22, and a new bank-counterparty check

**Status: proposal. Nothing here is implemented.**

This is written against the code as it stands on `dev`. Every claim about current
behaviour names the file it was read from.

---

## 0. Three findings that change the brief

Read these first - each one changes what you asked for.

### 0.1 Rule 23 is already taken

`app/domain/rule_schedule.py` is a **transcription** of the issued audit rule
schedule - 27 rows, verbatim, with the articles the schedule names. Rule 23 is:

> **23** · *Standard-rated imports with VAT paid at Customs (do not request from taxpayer)* ·
> "Compare the total import value on which VAT was calculated at Customs with the import
> value deducted in the VAT return." · Article 49

All 27 numbers are used. The module's contract is explicit: *"This module states
what the schedule says"*, and a rule the schedule leaves without an article carries
none here either. Adding a row 28 would be inventing a rule the approved document
does not contain - the same class of fabrication CLAUDE.md §3 forbids for citations.

**Recommendation: the bank-counterparty check becomes Rule 22's second question,
not a new rule.** See §6.1. It is the same document ("Bank accounts"), the same
article (14), and - decisively - the dependency you asked for in "Important
Interaction Between Rule 22 and Rule 23" falls out for free, because a second
question is put only to what the first question left in.

`ReadingRule` already supports multiple questions per rule; rules 24 and 26 each
carry two. The alternative (its own card, no schedule number, no article) is
possible but needs `ReadingRule.row` made optional, and produces a card that has
to explain why it cites nothing.

### 0.2 Article 50 has seven limbs, and your taxonomy is missing one

Read from `docs/regulations/vat-implementing-regulations-ar.pdf`, p.121 - the
amended text (Board resolution 24-06-01, 19 Nov 2024). Article 50(1):

> A taxable person is not considered to have incurred the expenses relating to the
> following goods or services for the purposes of carrying on the economic activity,
> and is not allowed to deduct the input tax relating to those expenses, **unless the
> taxable person re-supplies those goods or services as taxable supplies**:

| | Limb | Its own exception |
|---|---|---|
| (a) | Any form of entertainment, sporting or cultural services, or attendance at events of an entertainment character | - |
| (b) | Hospitality services and catering of food and drink | unless a statutory obligation in force in the Kingdom requires providing them to employees **at the workplace** |
| (c) | **Insurance or healthcare services provided to employees and their dependants** | unless a statutory obligation in force in the Kingdom requires providing them to employees |
| (d) | Purchase or lease of restricted vehicles, as defined in 50(2) | the 50(2) carve-outs |
| (e) | **Insurance on** restricted vehicles, or any repair, modification, maintenance or similar service on them | the 50(2) carve-outs |
| (f) | Fuel used in restricted vehicles | the 50(2) carve-outs |
| (g) | Any goods or services designated for personal use, or for purposes other than the activity's purposes | - |

Article 50(2): a *restricted vehicle* is any vehicle designed to carry **no more
than 10 persons**, excluding: (a) trucks, cranes and similar heavy equipment used
exclusively for the activity and not available for private use; (b) vehicles bought
or leased for re-supply as a taxable supply by sale or lease, or for use in a
similar activity; (c) vehicles registered as emergency vehicles - ambulances, fire,
security, guarding; (d) vehicles used exclusively for the activity and not available
for private use.

Against your proposed groups:

- Your 1, 2, 3, 5, 6 map exactly onto (a), (b), (d), (f), (g). ✅
- Your 4 "Restricted Vehicles - Repairs / Maintenance" must be widened: limb (e)
  also covers **insurance on the restricted vehicle**. Insurance appears twice in
  Article 50 - on employees in (c), on vehicles in (e) - and putting a motor
  policy under (c) or an employee policy under (e) is a defensible-looking error
  in a letter.
- **Limb (c) is missing from your list entirely.** This is not academic: the
  docstring of `app/investigation/deductibility.py` records the real case that
  created this module - a **SAR 63,218.25 medical-insurance line** that the old
  keyword list missed. Employee insurance and healthcare is its own limb of
  Article 50, and it is the limb with the most consequential exception (a
  statutory obligation makes it recoverable). It needs its own group.

**Recommendation: the grouping taxonomy is the article's own limbs, (a)–(g), plus
a residual.** Legally defensible by construction, and it answers "do not invent
Article 50 categories" by never inventing one.

**On gifts, employee expenses and personal purchases:** none of these is an
Article 50 limb. A gift is dealt with by Article 15 (deemed supplies) and
Article 49 (purpose of the activity), not Article 50. So they are **semantic
indicators**, not categories - the reading's *reason* names the indicator
("described as an Eid gift"), and the *group* is limb (g) where it engages one.
A "Gifts" group would be a category nobody legislated, sitting in a letter
under a citation that does not support it.

### 0.3 The readings layer is keyed on wordings, not transactions

This is the single fact that shapes the whole design. `app/investigation/receipts.py`
and `reading_service.py` store **one reading per distinct description text, per
taxpayer, per question** (`ReceiptReading`, unique on `taxpayer_id + question +
fingerprint`). The auditor confirms a *wording*; the answer applies to every row
carrying it.

That is deliberate and worth keeping: it is what stops two identical descriptions
coming back on opposite sides of the same comparison, it makes a 4,000-line
register a handful of model calls, and it carries answers into next period.

Your requirement - *"if there are 18 catering transactions and one has a legitimate
business explanation, exclude that transaction"* - cannot be met by changing the
reading, because all 18 may carry the same words. It needs a **second, row-level
layer** that the auditor owns. See §7.2.

---

## 1. Current state

### 1.1 The Readings tab

`frontend/src/components/investigation/ReadingsTab.tsx` renders one `RuleCard` per
entry in `app/investigation/readings.py::rules()` - five cards today: **15, 16, 22,
24, 26**. Each card carries, from the transcribed schedule: rule number, title, the
document it applies to, the instrument and article, the rule text verbatim, the
action verbatim, and a caveat naming what the reading does *not* cover.

Under each card, one block per `Question`. Each block states what it asks, the three
answers with **what each answer does to the check**, the population it reads, and
the check it feeds. Then a panel:

- `WordingsPanel.tsx` - the generic one, serving rules 15, 16, 24, 26.
- `ReceiptsReview.tsx` - rule 22 only, because deposits carry accounts and an
  exclusion taxonomy the generic panel knows nothing about.

`WordingsPanel` already groups rows by label (ENGAGES / ORDINARY / UNCLEAR / not
read), orders within a group by the tax riding on each, shows 15 then collapses the
rest, and offers **"Agree all N"** - so bulk confirmation of a *classification*
already exists.

### 1.2 Rule 15 - Article 50

| Layer | Where |
|---|---|
| Question | `app/investigation/deductibility.py::DEDUCTIBILITY_QUESTION` - a `Criteria` |
| Key | `questions.py::DEDUCTIBILITY_QUESTION_KEY = "PR-BLK"` |
| Population | `populations.PURCHASES` |
| Runner | `reading_service.run/view/pending` |
| Classifier | `ai/sweep.py::apply_criteria` → `ai/prompts.py::LINE_CLASSIFICATION` v1.3.0 |
| Store | `ReceiptReading` |
| Consumer | `app/rules/registers.py::blocked_input_vat` (`PR-BLK-001`) |
| Flag | `app/investigation/flags.py` - `INPUT-VAT-DEDUCTIBILITY` |
| Evidence | `EvidenceStrategy(PURCHASE_INVOICE, …)` on that flag |

The question is asked **positively and without categories**: *is this expenditure an
auditor would have to satisfy themselves about* - the docstring is explicit that a
list of categories in the criteria "would be a list of the answers we happened to
think of". `PR-BLK-001` emits **one `ExceptionRecord` per flagged row**, marked
`status: INDICATOR ONLY`, and reports how much of the register nothing could
classify. There is a residual keyword fast path (`_BLOCKED_HINTS`) used only where
no reading exists.

**So: no grouping at all today. The output is the flat list you want replaced.**

### 1.3 Rule 16 - Article 49

`app/investigation/coherence.py`. Same pipeline, different key (`RULE-16`), same
population. Its `Criteria` are built **per case** by `asked_of()`, which puts the
taxpayer's registered activities and the **40 largest distinct sales wordings**
into `established` - and declares the sample a sample, with the count left out,
so the reader does not treat it as the whole of what the taxpayer sells.

Its answers are already framed as an observation, not a disallowance:

| Answer | Effect (as shown today) |
|---|---|
| ENGAGES | "Ask the taxpayer about it - Joins the observation, with its value. **Nothing is disallowed by this.**" |
| NOT_ENGAGED | "Fits what they sell" |
| UNCLEAR | "Could not tell" |

The card carries `_RATIO_CAVEAT`, which says plainly that the reading covers only
the first of the rule's three tests.

**So: your "should not automatically create a finding" is already honoured in
substance.** What is missing is the two activity profiles and the percentages.

### 1.4 Rule 22 - bank deposits vs declared sales

The most developed of the three, and **it already has named groups**.

`receipts.py::RECEIPT_QUESTION` declares four `Disqualifier`s with `key=`:

| Key | Label | `stated` |
|---|---|---|
| `INTERNAL_TRANSFER` | Inter-account transfers | true - rule 22 names it |
| `OWNER_FUNDING` | Owners' deposits | true |
| `FINANCING` | Financing | true |
| `OTHER_NON_SUPPLY` | Not payment for a supply, and not an exclusion rule 22 names | **false** |

The prompt gives the model these names in brackets and takes back `excluded_under`;
`Criteria.keys` is the whitelist and *a name not on it is dropped* (`ai/criteria.py`).
`ReceiptReading.disqualifier` stores it. `receipts_service.view` returns
`excluded_under`, `excluded_under_label` and `exclusion_stated` per wording, and
`ReceiptsReview.tsx` makes the auditor choose which exclusion when they say "not a
supply".

**Ownership verification already exists - for account numbers.**
`app/investigation/bank_accounts.py`:

- `TaxpayerBankAccount`, held at taxpayer level, with an `AccountSource`
  (STATEMENT is the strong one - the auditor holds the statement).
- `adopt_from_statements()` adopts accounts the case's own statements declare.
- `receipts.question_for(accounts)` puts the known accounts into `established`, and
  the prompt says: *"Where a line turns on one of those facts and what it names is
  not in the established list, you do not know, and that is UNCLEAR."*
- The model **copies** the reference it reads (`names_account` → `account_reference`);
  Python checks membership. "Reading is the model's, membership is Python's."
- `receipts_service.pending()` counts every unestablished account as an outstanding
  decision - the comment records a screen that once said "All settled" over five
  such accounts and SAR 368m.

The docstring states your principle almost word for word: *"anyone could drop a
deposit out of the test by typing 'internal transfer' beside it."*

**The gap is exactly the one you identified:** this works when the description names
an **account reference**. It does nothing when the description names a
**counterparty by name** - "TRANSFER TO ABC TRADING CO". Nothing compares that
name to the taxpayer's own name, because the taxpayer's names are nowhere in the
established facts.

### 1.5 Decisions and Request Information today

Three separate mechanisms, all reusable:

1. **Reading confirmation** - `POST /readings/{number}/{key}/confirm` (batch) and
   `/receipts/{key}/label` (relabel, recorded as confirmed by the auditor).
   `receipts.record()` **never overwrites**; `relabel()` is the deliberate override.
2. **Group decision on an issue** - `PATCH /issues/{key}` (`service.decide_issue`)
   writes one `ExceptionStatus` + reason to **every exception under the cause**.
   The docstring: *"Accepting seventy-eight rows one at a time is data entry, not
   review."* This is the precedent for your group decisions. It has no
   deselection.
3. **Request Information** - `EvidenceRecommendation`, planned by
   `evidence_plan.py` (asks what is already held, consolidates overlaps, states what
   answering would settle), approved via `PATCH /recommendations/{id}`.
   `service.create_recommendation()` makes an auditor-originated one, already
   `APPROVED`, with `sample_references` for transaction-level scope.

**One constraint found:** `create_recommendation` requires a `flag_state_id` in the
current round and **returns `None` if the round has no flag states at all**. A
Readings-originated request on a clean case would silently fail. This must be fixed
(§7.6).

---

## 2. Gap analysis

| Requirement | State | Work |
|---|---|---|
| Rule → Group → Transactions → Decision | Rule 22 groups exclusions only; 15/16 flat | **Build**, once, for all four |
| Article 50 limb taxonomy | None | **Build** - 7 limbs + residual |
| Group counts and value | `Population.money()` exists, per wording | **Aggregate** |
| Expand group → transactions | `Wording.rows` holds them; never rendered | **Render** |
| Evidence per transaction | `reason` per wording, not per row | Partial - reason is per wording by design |
| Deselect a transaction | Nothing | **Build** - row-override table |
| Group decision | `decide_issue` precedent | **Build** for readings |
| Classification ≠ finding | Enforced today by the confirm gate | Keep; make the two stages visible |
| Rule 16 profiles + % | Nothing | **Build** - model groups, **Python computes shares** |
| Rule 16: no Confirm Finding | Already an observation | Remove the affordance |
| Rule 22 groups | 4 of your 7 exist | Add `REFUND_REVERSAL`; ENGAGES and UNCLEAR are already the other two |
| Counterparty ownership | Account refs only | **Build** - names, aliases, normalisation |
| Bank counterparty vs sales | Nothing | **Build** as Rule 22's 2nd question |
| RFI sync, one state | `create_recommendation` exists | **Wire**, and fix the flag-state constraint |
| Traceability | `InvestigationEvent`, `ReceiptReading` provenance (model, prompt_version, trace_id) | Extend to groups and overrides |

**What has to be removed or changed, not just added:**

- `receipts.Reading.is_excluded` folds `EXCLUDED` and `NOT_ENGAGED` into one answer.
  For Rule 15 that is wrong once grouping exists: *"hospitality, but the employer is
  statutorily required to provide it"* (EXCLUDED - reached by Article 50, exception
  applies) and *"raw materials"* (NOT_ENGAGED - never reached) are opposite auditor
  stories and must be separate groups. This is a real defect the redesign fixes.
- `DEDUCTIBILITY_QUESTION.criteria` currently states a category-free question. It
  gains named limbs. **The docstring's warning still binds**: the limbs are the
  article's, not ours, and the residual exists so a line that fits none is visible
  rather than forced into the nearest.
- `_BLOCKED_HINTS` (the keyword fast path in `PR-BLK-001`) cannot assign a limb. A
  row flagged only by keyword must land in the residual, never in a limb - a
  keyword is not a regulatory classification.
- Rule 16's `ENGAGES` answer label "Ask the taxpayer about it" stays; the
  **Confirm Finding** affordance must not appear on its groups.

---

## 3. Rule 15 plan

### 3.1 Taxonomy

Eight groups for lines the criteria reach, keyed on the article's own limbs:

| Key | On screen | Source |
|---|---|---|
| `A50_ENTERTAINMENT` | Entertainment, sporting or cultural services | 50(1)(a) |
| `A50_HOSPITALITY` | Hospitality and catering of food and drink | 50(1)(b) |
| `A50_EMPLOYEE_COVER` | Insurance or healthcare for employees and dependants | 50(1)(c) |
| `A50_VEHICLE_ACQUISITION` | Purchase or lease of restricted vehicles | 50(1)(d) |
| `A50_VEHICLE_UPKEEP` | Insurance, repair, modification or maintenance of restricted vehicles | 50(1)(e) |
| `A50_VEHICLE_FUEL` | Fuel used in restricted vehicles | 50(1)(f) |
| `A50_NON_BUSINESS` | Personal use, or purposes other than the activity's | 50(1)(g) |
| `A50_LIMB_UNPLACED` | Engages Article 50, but no limb could be established | residual |

Plus three groups that are *not* Article 50 populations and must be visibly separate:

- **Reached, but an exception applies** (`EXCLUDED`) - the chapeau re-supply
  exception, the two statutory-obligation exceptions, the four 50(2) carve-outs.
  Each row says which.
- **Ordinary business input** (`NOT_ENGAGED`).
- **Could not tell** (`UNCLEAR`) and **Not yet read** - already distinguished today
  by `LineVerdict.answered`; keep both.

### 3.2 Classification mechanism

Minimal, symmetric extension of what Rule 22 already does:

```python
# app/ai/criteria.py  - mirrors Disqualifier exactly
@dataclass(frozen=True, slots=True)
class Engager:
    """One limb of the criteria a line may engage under, and a name to file it under."""
    fact: str
    key: str = ""

@dataclass(frozen=True, slots=True)
class Criteria:
    ...
    engaging: tuple[Engager | str, ...] = ()      # new
    @property
    def limbs(self) -> tuple[Engager, ...]: ...
    @property
    def limb_keys(self) -> tuple[str, ...]: ...   # the whitelist

@dataclass(slots=True)
class LineVerdict:
    ...
    engaged_under: str = ""     # new; must be in Criteria.limb_keys or it is dropped
```

`LINE_CLASSIFICATION` goes to **v1.4.0**: the prompt gains `engaged_under`, described
exactly as `excluded_under` is - *"Use one of those names exactly, or an empty
string. Never invent a name: one that is not in the list is discarded, and a line
forced under a limb that does not describe it is worse than a line left unnamed."*
Because the version is part of `ReceiptReading.prompt_version`, existing readings
stay valid and simply carry no limb - they land in `A50_LIMB_UNPLACED` until re-read.

`ReceiptReading` gains `engaged_under: String(32)`.

**One limb per line.** The limbs do not differ in consequence - every one of (a)–(g)
blocks the input tax - so multi-membership doubles the counts and buys nothing. A
hotel bill for a corporate entertainment event is filed under one limb and the
*reason* names the other. Where the auditor disagrees, they move it (§7.2).

### 3.3 Regulatory / RAG usage

The limb text goes into the `Criteria` **as a transcription**, in the same spirit as
`rule_schedule.py`: the article's words, with `SOURCE` naming the PDF and page it
was copied from, checkable against the original. It is *not* retrieved at runtime -
retrieval gave different citations on identical evidence, which is why
`rule_schedule.py` exists at all.

The RAG corpus stays where it is useful: the existing regulatory sweep
(`ai/sweep.py`) and the Copilot continue to search it. A group's card cites
`Implementing Regulations, Article 50` from the schedule row, as today.

**Each group states its own exception on the card.** That is the "classification ≠
finding" reminder, placed where the decision is made:

> **(b) Hospitality and catering of food and drink** - 17 transactions · SAR 12,300 input VAT
> *Input tax is blocked unless the taxable person is under a statutory obligation in
> force in the Kingdom to provide these services to its employees at the workplace,
> or re-supplies them as a taxable supply. Neither is established from the register.*

### 3.4 Actions

**Confirm finding** · **Request information** · **Disregard** - see §7.3 for what
each writes.

---

## 4. Rule 16 plan

### 4.1 What it becomes

An informational semantic overview, in three parts:

1. **What the taxpayer appears to sell** - sales register descriptions grouped, with
   share of value.
2. **What the taxpayer appears to purchase** - the same for purchases.
3. **Items requiring review** - the purchases the existing coherence reading marked
   `ENGAGES`, grouped.

### 4.2 The profiles

A new question type - not a per-line label but a taxonomy over wordings. Reuse the
pattern already proven by the accounting taxonomy (tasks #60–63): **the model
proposes named groups and assigns wordings to them; Python does every number; the
auditor confirms.**

- Input: the distinct wordings of the register (`receipts.distinct`) - already the
  unit of work, already deduplicated.
- Model output per wording: a group label it proposes, plus a short reason.
  The model proposes the vocabulary because a fixed list of activity categories
  would be CLAUDE.md §1's failure mode with the vocabulary on the other side.
- **Python computes the shares** from `Population.money()` over each wording's rows.
  CLAUDE.md §3: no arithmetic by model. The model never sees an amount - this is
  already true of `LINE_CLASSIFICATION` and stays true.
- **The taxonomy declares itself incomplete.** Wordings the model could not place
  are an explicit *Unclassified* slice with its own share, and rows with no
  description at all are counted separately - `app/rules/transactions.py` already
  has the "a transaction that describes nothing can be tested by nothing" precedent.

Rendering:

```
What the taxpayer appears to sell          (from 1,204 sales lines · 86 distinct descriptions)
  Electronics                     64.2%    SAR 3,110,400
  Mobile accessories              21.1%    SAR 1,022,800
  Repair and services              9.8%    SAR   474,900
  Other                            3.1%    SAR   150,200
  Could not be placed              1.8%    SAR    87,300      ← named, not hidden
```

### 4.3 The observation

Assembled in Python from the two profiles and the coherence readings - not written
by a model:

> The purchase profile is broadly consistent with the apparent retail activity.
> **12 purchases** (SAR 84,200, SAR 12,630 input VAT) describe goods or services
> whose relationship to the observed sales activity is not evident from the register.

Expandable to the 12, each with its reading's reason.

### 4.4 Actions and removals

- Actions: **Request information** · **Disregard**. No Confirm Finding - as you
  asked, and consistent with the rule's own action ("raise an observation").
- The explanatory line goes on the card, beside the existing `_RATIO_CAVEAT`:
  *"Indicative semantic analysis. Most informative for trading and retail
  activities; it is not restricted to them."*
- **No taxpayer-type gate.** A hardcoded "retail only" would be a
  jurisdiction/sector assumption of exactly the kind CLAUDE.md §1 forbids. The
  profiles are shown for every taxpayer; where the register cannot support them
  (no descriptions, one wording) the panel says so, which is the honest form of
  "not useful here".

---

## 5. Rule 22 plan

### 5.1 Groups

Six, of which four already exist:

| Group | Today | Note |
|---|---|---|
| Potential sales receipts | `ENGAGES` | ✅ stays in the comparison |
| Inter-account transfers | `INTERNAL_TRANSFER` | ✅ **now gated on ownership** - §5.2 |
| Owner / shareholder deposits | `OWNER_FUNDING` | ✅ |
| Financing / loans | `FINANCING` | ✅ |
| Refunds / reversals | - | **new** `REFUND_REVERSAL`, `stated=False` |
| Other non-sales receipts | `OTHER_NON_SUPPLY` | ✅ keeps its role as the honest residual |
| Unclassified / requires information | `UNCLEAR` | ✅ |

`REFUND_REVERSAL` splits out of `OTHER_NON_SUPPLY`. It must carry `stated=False`
like its parent: rule 22 names **three** exclusions, and the screen already
distinguishes "an exclusion the rule authorises" from "a judgement the rule does not
make". That distinction is load-bearing and must not be blurred by the new group.

### 5.2 Inter-account transfer: ownership verification

**Current:** works for account *references*, described in §1.4. **Missing:**
counterparty *names*.

Five steps, each landing on the correct side of the read/compute split:

**Step 1 - the model copies the counterparty it reads.** New `counterparty_name` on
`LineVerdict` and `ReceiptReading`, described in the prompt exactly as
`names_account` is: *"copied exactly from the description, or an empty string where
it names none. Copy it; never complete it, correct it or infer one that is not
written."* No Python regex for "a company name" - that would be a pattern for one
language's company names.

`BankLine.counterparty_ref` already exists and is used where the statement has a
structured column; it is preferred over the read name when present.

**Step 2 - the taxpayer's own identity becomes an established fact.** New
`TaxpayerAlias` table, modelled on `TaxpayerBankAccount` down to the `remember()`
semantics (a second claim never overwrites the first):

```
TaxpayerAlias(taxpayer_id, name, normalised, script, source, confirmed_by, created_at)
AliasSource: REGISTRATION | STATEMENT_HOLDER | INVOICE | AUDITOR
```

Seeded from `Taxpayer.name`, from the bank statement's account-holder field where
the parse captured one, and from the sales register's own issuer name where present.
Auditors can add trade names.

Both the taxpayer's names and the known accounts go into `Criteria.established`, so
the model is finally given the fact it is asked to apply.

**Step 3 - Python decides ownership.** New `app/domain/identity.py`:

```
normalise(name) ->
  strip tatweel and diacritics; unify أ/إ/آ→ا, ى→ي, ة→ه;
  strip legal suffixes in both scripts (شركة، مؤسسة، ذ.م.م، للتجارة | Co, Company, LLC, Est, Trading);
  fold case; collapse whitespace and punctuation
```

Three outcomes, and **only the first two are decidable by machine**:

| Verdict | Basis |
|---|---|
| `ESTABLISHED` | the named account is on the taxpayer's list, **or** the normalised counterparty equals a normalised taxpayer alias |
| `NOT_ESTABLISHED` | a counterparty was named, and it matches no account and no alias |
| `UNKNOWN` | no counterparty and no account could be read from the description |

A **near** match (token overlap, `SequenceMatcher` above a threshold) is **never**
`ESTABLISHED`. It is surfaced as a *proposal*: "ABC Trading Est. resembles the
taxpayer's name - confirm this is the same entity?" - the same shape as the existing
unknown-account question. Fuzzy matching that established ownership on its own
would be the keyword defect one layer up.

**Step 4 - the gate.** A reading of `INTERNAL_TRANSFER` whose ownership is not
`ESTABLISHED` **does not take the deposit out of the comparison.** It is presented
as *Unclassified / requires information*, with the reason written by Python:

> **Inter-account transfer: not established.** The description indicates a transfer
> to "ABC Trading Co." The bank account belongs to "XYZ Trading Co." Nothing on this
> case establishes that ABC Trading Co. is another account of the taxpayer.

**Step 5 - counting.** `receipts_service.pending()` already counts unestablished
accounts as outstanding decisions; it gains unestablished counterparties on the same
footing, for the same reason.

### 5.3 Group review UI

As §8, with two Rule-22-specific columns in the drill-down: the ownership verdict,
and whether the exclusion is one rule 22 states.

---

## 6. The bank-counterparty check

### 6.1 Identity

**Rule 22, second question.** Key `RULE-22-CP`. Platform check code `BANK-CP-001`.
Document: *Bank accounts*. Article: 14, from the same schedule row - not invented.

`readings.py::rules()` gains a second `Question` under rule 22's `ReadingRule`,
exactly as rules 24 and 26 carry two:

```python
Question(
    key="RULE-22-CP",
    asking="Whether a receipt left in the comparison can be traced to a customer in the sales register",
    population=None,                       # its own service, like the first
    feeds="The deposits-against-sales bridge, and the observation on untraced receipts",
    answers=(...),
)
```

If you would rather it appeared as its own card, say so - it needs
`ReadingRule.row` made optional and a card that explains why it cites nothing.

### 6.2 Dependency on the first question - the sequencing you asked for

This is the whole reason for making it a second question rather than a separate rule.
Its population is **derived, never re-classified**:

```
every credit on the case's current bank statements
  └─ minus deposits whose Rule 22 reading is CONFIRMED and NOT_ENGAGED
     and whose exclusion is sufficiently supported:
        INTERNAL_TRANSFER   → only where ownership is ESTABLISHED
        OWNER_FUNDING       → yes
        FINANCING           → yes
        REFUND_REVERSAL     → yes
        OTHER_NON_SUPPLY    → yes (a judgement, but a recorded one)
  = deposits that are potential sales receipts, or that nothing has settled
```

So an owner's SAR 500,000 never reaches the counterparty check, and a transfer whose
ownership is *merely asserted* does - which is the right way round. Unconfirmed
readings stay in, because an unconfirmed reading counts for nothing anywhere else on
this platform either.

The panel states its own population out loud: *"Run over 63 of 187 credits. 124 were
excluded by settled Rule 22 readings."* A check that silently narrowed its population
would be CLAUDE.md §2's failure mode.

### 6.3 Matching

```
bank line → counterparty (BankLine.counterparty_ref, else the model-read name)
          → normalise (app/domain/identity.py, §5.2)
          → look up in a normalised index of the sales register
```

The sales side is already there: `RegisterRow.counterparty_name`,
`counterparty_tax_id`, `invoice_number`, `description`. The index is built in Python
over `counterparty_name` (normalised) and `counterparty_tax_id` (exact), with a
second pass over `description` and `invoice_number` for a reference quoted in the
bank narrative.

Three outcomes:

| Outcome | Basis |
|---|---|
| **Matched** | normalised name equal, or tax ID equal, or the narrative quotes an invoice number present in the register |
| **Partially matched** | a near match only - token overlap or `SequenceMatcher` over threshold. Shown as a candidate with its score **as a basis, never as a confidence number** |
| **Unmatched** | nothing |

**Amounts are never required to agree.** As you say: one receipt settles several
invoices, one invoice is paid in instalments, timing differs. The panel shows bank
receipts and related sales side by side **without computing a variance**, because a
difference between them is not by itself a finding, and a number labelled
"difference" invites treating it as one.

Existing reconciliation is reused rather than duplicated:
`app/rules/recon_bridges.py` and `recon_catalogue.py` own the deposits-vs-sales
bridge, and a matched counterparty becomes supporting evidence *for that bridge*
rather than a second, parallel reconciliation.

### 6.4 Grouping and actions

Grouped by normalised counterparty, as you asked:

```
▸ Matched counterparties            31   SAR 2,940,000 received · SAR 2,911,500 invoiced
▸ Partially matched                  5   SAR   184,000 - a candidate each, for you to confirm
▾ Unmatched counterparties           8   SAR   412,000
    ABC Trading            3 txns · SAR  42,500 · 0 sales-register matches
    DEF LLC                7 txns · SAR 118,000 · 0 matches
    Mohammed Trading Est.  2 txns · SAR  17,500 · weak match: "Mohammad Trading Establishment"
```

Actions: **Request information** · **Disregard**. **No Confirm Finding** - an
unmatched receipt is not undeclared sales, and the panel says so in those words.
The recorded outcome is *requires explanation*.

---

## 7. Data-model changes

### 7.1 Extending what exists

| Change | Why |
|---|---|
| `ReceiptReading.engaged_under: String(32)` | which limb, mirroring `disqualifier` |
| `ReceiptReading.counterparty_name: String(255)` | the name the model copied |
| `Criteria.engaging` / `Engager` / `LineVerdict.engaged_under` | §3.2 |
| `LINE_CLASSIFICATION` → v1.4.0 | the two new fields |
| New disqualifier `REFUND_REVERSAL` | §5.1 |

### 7.2 Row-level auditor override - the new concept

```
ReadingRowOverride
  id, case_id, question,                      -- case, not taxpayer: this is about a row
  source_kind (REGISTER_ROW | BANK_LINE), source_row_id,
  action (EXCLUDE_FROM_GROUP | MOVE_TO_GROUP),
  to_group,                                   -- when moving
  reason  (required),
  actor, created_at
  UNIQUE (case_id, question, source_row_id)
```

The reading stays the model's answer for the *wording*; this is the auditor's answer
for the *row*. Per case, because a transaction belongs to a period; the wording
reading stays per taxpayer, because a phrase does not.

Your example is one `EXCLUDE_FROM_GROUP` row with a reason, and the group then reads
*"18 identified · 17 selected · 1 excluded by you"*.

### 7.3 Group decision

```
ReadingGroupDecision
  id, case_id, question, group_key,
  decision (CONFIRM_FINDING | REQUEST_INFORMATION | DISREGARD),
  note,
  recommendation_id  -> evidence_recommendations.id   (nullable; §7.6)
  members_at_decision  JSONB   -- the row ids included when it was taken
  actor, decided_at
  UNIQUE (case_id, question, group_key)
```

`members_at_decision` is the traceability you asked for: a later round that re-reads
the register and changes a group's membership must not silently change what the
auditor decided about. The screen shows *"decided over 17 transactions; 2 have since
been added"* rather than absorbing them.

**Which decisions each question offers is declared on the `Question`**, not
hardcoded - the `WordingsPanel` precedent ("the answers come from the question"):

| Question | Confirm finding | Request information | Disregard |
|---|---|---|---|
| Rule 15 | ✅ | ✅ | ✅ |
| Rule 16 | - | ✅ | ✅ |
| Rule 22 | ✅ (*Confirm classification*) | ✅ | ✅ |
| Rule 22-CP | - | ✅ | ✅ |

### 7.4 Taxpayer identity

`TaxpayerAlias` - §5.2.

### 7.5 Rule 16 profiles

```
ActivityProfileEntry
  id, case_id, side (SALES | PURCHASES),
  fingerprint, wording, group_label, reason,
  model, prompt_version, trace_id,
  confirmed, confirmed_by, confirmed_at
  UNIQUE (case_id, side, fingerprint)
```

Per case rather than per taxpayer, because a profile is a statement about a period.
Shares are **never stored** - computed from the rows on every read, so they cannot
drift from the register.

### 7.6 The Request Information fix

`EvidenceRecommendation.flag_state_id` becomes **nullable**, and
`create_recommendation` stops returning `None` when a round holds no flag states. A
request that traces to a Readings group traces to a *group*, not to a flag, and
forcing it onto an unrelated flag state (which is what the current fallback does -
`select(FlagState.id).where(round_id == …).limit(1)`) corrupts the trace it exists to
preserve.

`ReadingGroupDecision.recommendation_id` is the whole of the synchronisation: the
group's request state is **read from** that `EvidenceRecommendation`, never copied.
Approve it in the central plan and the group shows approved; create it from the group
and it arrives in the plan already approved. **There is one row and therefore one
state** - which is the only way to satisfy "there must not be two independent
approval states".

### 7.7 Migration

One Alembic revision: 2 columns on `receipt_readings`, 1 nullability change on
`evidence_recommendations`, 4 new tables, 2 new enum values. No data migration -
existing readings carry no limb and land in the residual until re-read, which is
true rather than assumed.

---

## 8. UI

### 8.1 The screen

`ReadingsTab` keeps its `RuleCard` - the number, article, rule text, action and
caveat all stay, and are the part an auditor already trusts. The panel inside changes.

**New shared component `ReadingGroups.tsx`**, serving all four questions, following
`WordingsPanel`'s discipline: the groups, their labels, their statutory notes and
the decisions available all arrive **from the question**, never hardcoded in the
component.

```
Rule 15 - Purchases whose input tax may be restricted     [Implementing Regulations, Article 50]
Standard-rated purchases analysis (where there are no exempt sales)
"Check whether purchases fall under restricted/non-deductible purchases…"
Where it applies: If Article 50 applies to the purchases, the input VAT may not be deducted.

412 purchase lines · 87 distinct descriptions · 14 not yet read · 9 could not be told

▸ (a) Entertainment, sporting or cultural services         8 txns · SAR  4,850 VAT   ● awaiting you
▸ (b) Hospitality and catering of food and drink          17 txns · SAR 12,300 VAT   ✓ finding confirmed
▸ (c) Employee insurance and healthcare                    2 txns · SAR 63,218 VAT   ● awaiting you
▸ (d) Purchase or lease of restricted vehicles             4 txns · SAR  9,100 VAT
▸ (e) Insurance, repair or maintenance of restricted vehicles   6 txns · SAR  3,400 VAT
▸ (f) Fuel used in restricted vehicles                    11 txns · SAR  2,780 VAT
▸ (g) Personal use or non-business purposes                6 txns · SAR  5,900 VAT
▸ Engages Article 50, limb not established                 3 txns · SAR  1,200 VAT
▸ Reached by Article 50, but an exception applies          5 txns · SAR 18,400 VAT
▸ Ordinary business input                                340 txns
▸ Could not tell from the description                      9 txns
▸ Not yet read                                            14 txns
```

### 8.2 Expanded

```
▾ (b) Hospitality and catering of food and drink           17 txns · SAR 12,300 input VAT

  Input tax on these is blocked unless the taxable person is under a statutory
  obligation in force in the Kingdom to provide them to its employees at the
  workplace, or re-supplies them as a taxable supply. Neither is established
  from the register.                                    [Article 50(1)(b)]

  ☑  Supplier          Description              Invoice   Net        VAT      Why it is here
  ☑  مطعم الأصيل        بوفيه حفل نهاية العام      INV-4412  18,400.00  2,760.00  "بوفيه حفل" - catering for an event
  ☐  Gulf Catering Co   Staff canteen - monthly   INV-4530  42,000.00  6,300.00  catering of food and drink
      └ excluded by Mohammed Al-Balawi - "Contractual obligation to feed site staff; obtaining the contract."
  ☑  Hilton Riyadh      Accommodation, 3 nights   INV-4610  ...

  17 identified · 16 selected · 1 excluded by you

  [ Confirm finding ]   [ Request information ]   [ Disregard ]
```

### 8.3 Behaviour

- **Groups collapsed by default**, ordered: actionable first (a group with a decision
  outstanding), then by input VAT at risk. The precedent is `WordingsPanel`'s
  "ordered by the tax riding on each, because that is the order an auditor wants to
  argue in".
- **Two stages stay two.** Agreeing the *classification* (existing, per wording)
  remains a distinct act from deciding *what to do about the group*. A group whose
  readings are unconfirmed shows "4 readings not yet agreed" and its decision buttons
  are disabled, because a decision over a proposal nobody has checked is the thing
  the confirm gate exists to prevent.
- **Deselection before deciding.** Unticking asks for a reason and writes a
  `ReadingRowOverride`. Rows may also be **moved** to another group.
- **A decided group stays open to change** - the decision is amendable and the change
  is recorded.
- RTL detection, `sar()`, `Chip`, `Notice`, `StateNotice` all reused unchanged.

### 8.4 Components

| Reuse | Replace | New |
|---|---|---|
| `ReadingsTab` shell, `RuleCard`, `QuestionBlock` | `WordingsPanel` → becomes the flat fallback for questions with no taxonomy (24, 26) | `ReadingGroups.tsx` |
| `primitives.tsx`, `StateNotice`, `display.sar` | `ReceiptsReview` → its unknown-accounts panel is kept, its wording list gives way to groups | `GroupDecisionBar.tsx` |
| `IssueDetailPanel` layout, `AddFindingModal` form | | `ActivityProfile.tsx` (Rule 16) |
| `bank_accounts` unknown-account confirm UI | | `CounterpartyIdentity.tsx` |

---

## 9. Workflow integration

**Confirm finding (Rule 15, Rule 22)** - writes `ExceptionStatus` to the exceptions
under the group, exactly as `service.decide_issue` does today, and the group's
selected rows become the flag's population for evidence planning. The existing
consolidation (CLAUDE.md §4) is unaffected: a group *is* one cause, which is what
consolidation has been trying to recover from a flat list.

**Request information** - creates an `EvidenceRecommendation`
(`origin=AUDITOR`, `status=APPROVED`) with `sample_references` = the **selected** rows,
`scope_note` naming the rule, group and article, and `proves` naming what the answer
would settle. `evidence_plan` then consolidates it against the rest of the round,
which is where two groups wanting the same supplier's invoices become one request.
One row, one state (§7.6).

**Disregard** - records the decision with its reason on the timeline. Not silence:
deciding not to pursue a group is a decision somebody will want to read.

**Subsequent rounds** - a new round re-reads only wordings with no answer. Group
membership is recomputed; `members_at_decision` shows what has moved since. Evidence
that arrives and changes a classification needs `relabel()` (which exists) plus a
new **re-open** affordance on a confirmed reading, recording the old value - today
`record()` refuses to overwrite and `relabel()` is reachable only from the deposits
screen.

**Audit report** - `app/investigation/report.py` gains the group as a section unit,
so the report reads *"Article 50(1)(b), hospitality and catering: 17 transactions,
SAR 12,300 input tax"* rather than 17 rows. The traceability chain you listed -
rule, group, transactions, source document and row, AI classification and reasoning,
regulatory reference, auditor decision, exclusions, requests, evidence received,
conclusion - is then readable end to end.

---

## 10. Edge cases

| Case | Position |
|---|---|
| **Arabic/English counterparty names** | `identity.normalise` handles both scripts. Where the same entity appears in both, they are two `TaxpayerAlias` rows, not a transliteration the platform invents. No romanisation is attempted - it would encode one transliteration convention. |
| **Fuzzy false positives** | A near match **never** establishes ownership or a sales match on its own. It is a proposal the auditor confirms. This is the single most important guard in the whole design. |
| **Multiple taxpayer bank accounts** | Already handled - `TaxpayerBankAccount` is a set at taxpayer level, and `adopt_from_statements` adds every account the case's statements declare. |
| **Same-bank transfer that is NOT taxpayer-owned** | Exactly the case §5.2 is built for. "Internal" in a narrative is a word; ownership is the list. |
| **Missing account-holder information** | `declared_by_statements` already reports absence rather than guessing. With no holder and no alias, ownership is `UNKNOWN`, the deposit stays in the comparison, and the question is put to the taxpayer. |
| **Grouped payments / partial payments / one receipt many invoices / one invoice many receipts** | Rule 22-CP matches **counterparties, not amounts**, and computes no variance. This is why. |
| **Owner name ≠ taxpayer name** | An owner's personal name is not a taxpayer alias. A deposit from a person whose name is not the entity's is `OWNER_FUNDING` if the reading says so - and that exclusion is `stated=True`, so it needs no ownership test. |
| **Trade name vs legal name** | `TaxpayerAlias` with `source=AUDITOR`, confirmed once, reused next period - the `bank_accounts.remember` pattern exactly. |
| **Refunds / reversals** | Their own group. A refund *of* a purchase and a credit note *to* a customer are different; the reading's reason distinguishes them and the auditor decides. |
| **Ambiguous descriptions** | `UNCLEAR` - and the prompt already says to use it freely, with no penalty. |
| **Missing sales descriptions** | Rule 16's profile counts them as a named slice. Rule 16's coherence question already returns the bare criteria where no sales register is attached, so the reader is told nothing is established rather than guessing. |
| **A transaction fitting two Article 50 limbs** | One limb, because the consequence is identical across limbs; the reason names the other. §3.2. |
| **Article 50 exceptions** | Their own group - *"reached, but an exception applies"* - never folded into "ordinary business input". This separation is new and is a genuine fix. |
| **Auditor overrides the AI classification** | Three levels: `relabel()` for the wording, `MOVE_TO_GROUP` for one row, `EXCLUDE_FROM_GROUP` to take a row out. All recorded with actor and reason. |
| **Later evidence changes a classification** | Needs the re-open affordance (§9). Without it the platform holds an answer the evidence has overtaken. |
| **A group empties after a re-run** | Shown with its decision and zero members, not deleted - a decision that has lost its population is something the auditor should see, not something that vanishes. |
| **No model connected** | Every panel already reports `NO_MODEL` distinctly from "nothing to read" and "all answered". Groups inherit that: no groups, and the reason says which. |

---

## 11. Testing

New files, in the repo's naming style, each named for the property it holds:

**`test_article_50_limbs_are_the_articles_own.py`**
- every limb key maps to a transcribed limb of Article 50(1)(a)–(g); no eighth
- a verdict naming a limb not in `Criteria.limb_keys` is dropped, not stored
- a row flagged only by `_BLOCKED_HINTS` lands in the residual, never in a limb
- `EXCLUDED` and `NOT_ENGAGED` land in different groups
- a group with no members still reports; a limb with no rows is visible with zero

**`test_a_group_decision_that_leaves_rows_out.py`**
- 18 rows, 1 excluded with a reason → the decision covers 17; the 18th carries none
- an excluded row keeps its classification (the exclusion is about the decision)
- `members_at_decision` is fixed at the moment of decision; a later addition shows
  as added rather than being absorbed
- a group whose readings are unconfirmed refuses a decision, and says why
- `MOVE_TO_GROUP` moves one row without touching the wording's reading

**`test_keyword_is_not_ownership_evidence.py`** - your two examples, verbatim:
- "TRANSFER TO ABC TRADING CO" + holder "XYZ Trading Co." → `NOT_ESTABLISHED`,
  group *Unclassified / requires information*, deposit **stays in** the comparison
- "Transfer to XYZ Trading Company" + holder "XYZ Trading Co." → `ESTABLISHED`
- "تحويل داخلي" with no counterparty and no account → `UNKNOWN`, not excluded
- "تحويل إلى شركة إكس واي زد للتجارة" against an Arabic alias → `ESTABLISHED`
- a near match alone never reaches `ESTABLISHED`
- an `INTERNAL_TRANSFER` reading with `UNKNOWN` ownership does not reduce the
  comparison population - asserted on the figure, not on the label

**`test_a_counterparty_that_is_not_in_the_sales_register.py`**
- ABC Trading, 3 receipts, 0 register matches → **Unmatched**, decisions are
  Request information / Disregard only; `CONFIRM_FINDING` is rejected by the API
- matched by tax ID where the name differs
- matched where the bank receipt is 42,500 and the invoices total 41,900 - **matched,
  and no variance is reported**
- one receipt against three invoices, and three receipts against one invoice
- a deposit settled as `OWNER_FUNDING` never reaches this question
- an `INTERNAL_TRANSFER` with unestablished ownership **does** reach it
- the panel states its population and what was excluded from it

**`test_an_activity_profile_that_admits_what_it_could_not_place.py`**
- shares are computed in Python and sum to 100% including the unplaced slice
- no amount reaches the model
- rows with no description are counted separately from rows that could not be placed
- a register with one wording says so rather than reporting 100% of one category
- Rule 16 offers no Confirm Finding - asserted at the API, not only in the UI

**`test_one_request_one_state.py`**
- Request information from a group creates exactly one `EvidenceRecommendation`
- approving it centrally shows approved on the group; rejecting shows rejected
- a round with no flag states can still carry a Readings-originated request
  (the §7.6 fix - this test fails today)
- two groups asking for the same document kind consolidate into one request
  and both traces survive

**Extensions to existing suites:** `test_engine_neutrality.py` gains a check that no
limb label or group key encodes a sector, a language or a taxpayer;
`test_ambiguity_suppression.py` gains the case of a register whose descriptions were
scrubbed - groups must report what they could not classify rather than showing a
clean taxonomy over nothing.

---

## 12. Files

**Backend - change**

| File | Change |
|---|---|
| `app/ai/criteria.py` | `Engager`, `Criteria.engaging/limbs/limb_keys`, `LineVerdict.engaged_under`, `.counterparty_name` |
| `app/ai/prompts.py` | `LINE_CLASSIFICATION` → v1.4.0 |
| `app/ai/sweep.py` | pass limbs; parse and whitelist the two new fields |
| `app/investigation/deductibility.py` | the seven limbs, transcribed, with `SOURCE` |
| `app/investigation/coherence.py` | keep the question; add the profile question |
| `app/investigation/receipts.py` | `REFUND_REVERSAL`; `Reading.engaged_under`, `.counterparty_name`; stop folding `EXCLUDED` into `NOT_ENGAGED` for grouping |
| `app/investigation/questions.py` | new keys and labels |
| `app/investigation/readings.py` | groups on `Question`; decisions on `Question`; rule 22's second question; `view()` returns groups |
| `app/investigation/reading_service.py` | group the view; carry limbs through |
| `app/investigation/receipts_service.py` | ownership gate; count unestablished counterparties |
| `app/investigation/bank_accounts.py` | unchanged - reused |
| `app/investigation/models.py` | 2 columns, 4 tables |
| `app/investigation/enums.py` | `GroupDecision`, `OverrideAction`, `AliasSource`, `OwnershipVerdict` |
| `app/investigation/schemas.py` | group, member, decision, profile, counterparty |
| `app/investigation/service.py` | `create_recommendation` flag-state fix |
| `app/investigation/evidence_plan.py` | accept a group as a candidate origin |
| `app/investigation/report.py` | group as a report unit |
| `app/routers/investigation.py` | group view, group decide, row override, alias confirm, counterparty confirm |
| `app/rules/registers.py` | `PR-BLK-001` reports per limb; keyword hits to the residual |
| `app/models.py` | `TaxpayerAlias` |
| `alembic/versions/00xx_…` | one revision |

**Backend - new**

`app/domain/identity.py` · `app/domain/article_50.py` (the transcription) ·
`app/investigation/reading_groups.py` (grouping and decisions, one module for all
four questions) · `app/investigation/counterparty.py` (extraction, matching, the
Rule 22-CP service) · `app/investigation/activity_profile.py` (Rule 16)

**Frontend - change**

`components/investigation/ReadingsTab.tsx` (route to the new panel) ·
`WordingsPanel.tsx` (becomes the fallback for 24/26) · `ReceiptsReview.tsx` (keep
unknown-accounts, drop the flat wording list) · `investigation/types.ts` ·
`investigation/api.ts`

**Frontend - new**

`ReadingGroups.tsx` · `GroupDecisionBar.tsx` · `ActivityProfile.tsx` ·
`CounterpartyIdentity.tsx`

---

## Decisions needed before implementation

1. **The new check as Rule 22's second question** (recommended) or as its own
   card with no schedule number?
2. **Article 50 limb (c) - employee insurance and healthcare - as its own group?**
   Recommended; it is a limb of the article and the case that created this module.
3. **Limb (e) widened to include insurance on restricted vehicles?** Recommended;
   the article puts it there.
4. **`REFUND_REVERSAL` split out of `OTHER_NON_SUPPLY`?** Yours to call - it is not
   one of rule 22's three stated exclusions and will be marked as such.
5. **Rule 16 profiles for every taxpayer** (recommended) or gated somehow?
6. Sequencing: one change at a time, or all four rules together?
