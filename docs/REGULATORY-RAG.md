# The regulatory knowledge layer

The platform's deterministic engine measures things: a rate that does not
reconcile, an invoice with no supplier identifier, a register total that does
not match the return. None of that is a finding. A finding says *this is what
the law requires, and here is how the evidence stands against it* — and that
sentence needs a provision, cited precisely enough that the auditor can go and
read it.

This is the layer that supplies the provision. It is not a chatbot over PDFs.
Every design decision below exists because the alternative produces a system
that answers confidently and wrongly, which in a tax audit is worse than a
system that answers nothing.

---

## 1. What it does

```
regulation (PDF/DOCX)
   → extraction          right-to-left reconstruction, columns, page furniture
   → legal structure     chapters, articles, paragraphs, subparagraphs
   → validation          checked against the drafter's own contents page
   → article chunking    one article at a time, split only on paragraph ends
   → citation identity   VAT_IR_ART53_P5_AR_V10 — deterministic, unique, stable
   → indexing            Postgres: pgvector + tsvector + metadata columns

question + audit period
   → query understanding deterministic; no model
   → version resolution  which text of the law governed that period
   → four retrieval arms exact article · wording · article title · meaning
   → rank fusion         weighted RRF, with the working recorded
   → parent expansion    a paragraph arrives with its article around it
   → context package     each block carrying the identifier it must be cited by
   → grounded answer     citing only identifiers that were retrieved
```

Two rules run through all of it.

**Retrieval and reasoning are separate.** `POST /api/rag/search` runs the whole
pipeline and calls no reasoning model. When the wrong provision comes back, the
question is which stage put it there, and reading a generated answer will never
say.

**Nothing is invented.** An identifier the model was not given cannot reach a
finding — `app/ai/guards.py` rejects it. An effective date that was not
recorded is reported as unknown rather than assumed. A question the corpus does
not answer is answered by saying so.

---

## 2. What was built, and what was reused

### Reused unchanged

| Component | Why it did not need to move |
|---|---|
| `app/llm/` | Already provider-agnostic: roles, capabilities, adapters, tracing. The RAG layer names `ModelRole.EMBEDDING` and `ModelRole.RAG_GENERATION` and knows nothing else. |
| `app/ai/regulation.py` | The port was already there, with a null implementation. The corpus is now its other implementation, so no agent, prompt or finding shape moved. |
| `app/ai/guards.py` | `check_citation` already rejected any reference the source had not returned. It now guards real identifiers. |
| `app/ai/tools.py` | `regulation_search` already existed as the investigator's one route to regulation. It now returns provisions. |
| `app/investigation/` | The workspace, the flags, the citation table. `regulatory.py` was rewired; nothing else in the package changed. |

### Added

```
backend/app/rag/
  text.py            Arabic/English normalisation: folding, light stemming, language
  parsing/pdf.py     geometry → ordered lines; RTL, columns, superscripts, marks
  parsing/docx.py    Word documents
  parsing/noise.py   repeated page furniture, by position and frequency
  parsing/ocr.py     the fallback for pages with no text layer
  structure/numbering.py   Arabic ordinals (الثالثة والخمسون → 53), both genders
  structure/hierarchy.py   the legal tree, and what separates a heading from a reference
  structure/toc.py         the contents page: a trap, then a check
  structure/crossref.py    Article 50 → Article 48, where a number is named
  chunking.py        article-aware chunking with parent, previous and next
  citations.py       citation_id and canonical_provision_id
  embeddings.py      the embedding gateway and the binding a corpus is tied to
  models.py          seven tables
  indexing.py        persistence, and the three query shapes
  ingestion.py       the pipeline end to end
  validation.py      twelve checks, three-valued
  query.py           reading the question, deterministically
  versioning.py      which text governed the period
  retrieval.py       the staged pipeline, with everything it did recorded
  reranking.py       optional, off until the benchmark says otherwise
  context.py         what the reasoning model is given
  answering.py       grounded generation, and the two confidences
  source.py          the corpus behind the port the investigation already had
  evaluation/        the benchmark, and the dataset it runs
backend/app/routers/rag.py     the API
backend/scripts/load_regulations.py
frontend/src/components/regulations/    ingest, inspect, and the retrieval console
```

### Removed

`app/ai/rag.py` — a character-window RAG over an in-memory store. Superseded:
its chunking strategy is the one this design exists to avoid, and keeping both
would leave two answers to "how is a regulation chunked". The properties it was
tested for (a generation model can move without rebuilding the corpus; an
embedding model cannot move quietly) are now asserted against `app/rag`.

`app/demo/corpus.py` — eight invented passages, labelled "not the law". Real
instruments are loaded now.

### Schema

Seven tables, migration `0026_regulatory_corpus` (plus `0027` adding
`citation_id` to the existing `regulatory_citations`). Nothing is a JSON blob
that a filter would have to be written around: every column below is something
retrieval filters, sorts or cites on.

| Table | Rows | What it exists for |
|---|---|---|
| `regulatory_documents` | one per instrument | Identity, type, authority, and `authority_rank` — where it sits in the hierarchy of sources |
| `regulatory_document_versions` | one per version **per language** | `effective_from`/`effective_to`, `status`, `supersedes_id`/`superseded_by_id`, `sha256`, the source file itself, and the ingestion `report` |
| `regulatory_provisions` | the legal tree | Chapter → article → paragraph → subparagraph, with `parent_id`, `depth`, page range and `in_annex` |
| `regulatory_chunks` | the retrieval units | Every metadata column a filter uses, `citation_id` (unique), `parent_chunk_id`, `previous_chunk_id`, `next_chunk_id`, and a generated weighted `tsvector` |
| `regulatory_embeddings` | one per chunk **per model** | `(chunk_id, model)` unique. Keyed by model rather than overwritten, so two models coexist and a rollback needs no re-ingestion |
| `regulatory_cross_references` | Article 50 → Article 48 | Only where a number is actually named |
| `rag_evaluation_runs` | one per benchmark | The configuration and the metrics, so retrieval quality has a history |

Language is part of a version's identity, not a column on the document.
`UNIQUE (document_id, sha256)` makes loading the same file twice a conflict
rather than a silent duplicate — two copies of one regulation double every
result set it appears in.

Extensions: **pgvector** for the vector column, **pg_trgm** for the fuzzy title
match. Both are created by the migration.

---

## 3. Extraction: what the real documents did to a naive reader

Both ZATCA instruments are Arabic. Four things went wrong before anything was
retrieved, and none of them raises an error:

**The text came out backwards — sometimes.** A PDF records where each glyph was
drawn, not what the sentence was. `pdfplumber`'s own extraction returned some
runs in logical order and some reversed, inside one line. The fix is to rebuild
from geometry: group characters into lines by vertical position, order each
line by horizontal position — right to left on an Arabic page — and then
un-reverse the digit and Latin runs inside it, because those render
left-to-right inside right-to-left text. `(30)` extracted as `)03(` is a
different number of days.

**Combining marks landed in the wrong word.** A tanween has no advance width, so
its recorded position is its letter's; grouped by vertical position alone it
gets stranded on a line of its own, and attached to every letter within reach it
gets doubled. Each mark now goes to exactly one letter, the nearest.

**Footnote markers merged into article numbers.** These documents footnote every
amending decree with a superscript number. `المادة الثامنة` followed by a
superscript `142` reads as "Article 142". Superscript digits are identified by
font size relative to their line and removed, with the count reported.

**Page 84 onwards is not the law.** The Implementing Regulations carry an
amendment history: every amended article reproduced twice, before and after the
change, in a two-column table. Indexing it would serve repealed wording as
current law. Two things catch it — the columns are split by detecting the
gutter, and the annex boundary is found by the shape of the numbering: the
document runs to Article 79 and then starts again at Article 6 and climbs back.
Everything after that point is stored, marked as annex, and left out of
retrieval unless asked for.

### Not finding the things that look like headings

`المادة` opens a heading and it also opens thousands of cross-references. Once
a PDF is broken into lines, a cross-reference that happens to begin a line is
character-for-character what a heading looks like. A detector that read them
all found **130 articles in a 79-article document**.

Two rules separate them, both properties of how legislation is written:

1. **A heading's number is only a number.** `المادة الثالثة والخمسون: الفواتير`
   opens with an ordinal and stops. `المادة الخامسة عشرة من هذه اللائحة` runs
   on into a sentence. Only tokens the ordinal grammar recognises are taken, so
   the second is left with an unread remainder.
2. **Article numbers run forwards.** Where a heading's shape cannot settle it, a
   number that continues the sequence is a heading; one that jumps back to an
   article already seen is a reference to it.

Everything passed over is listed on the ingestion report, because a genuinely
missed article would be in that list.

---

## 4. Chunking

The unit is the **Article**. Not five hundred tokens: an article is the smallest
thing a regulation says that is complete enough to be applied, and a window
cutting across two of them produces a passage that reads like a rule and is not
one.

- An article under `RAG_CHUNK_MAX_CHARS` (1,400) stays whole.
- A longer one is split **on paragraph boundaries only**. A paragraph is a legal
  unit; cutting one in half changes what it says. Only a single paragraph longer
  than the whole budget is broken, and then on sentence ends.
- Every piece carries its article number, title and chapter, so a paragraph
  retrieved alone still says which rule it belongs to.
- Every piece links to **the whole article**, which is what the reasoning model
  receives. The piece is only how the article was *found*.
- Every piece links to the piece before and after it.

The whole-article row is stored but not indexed (`indexed = false`): it is for
expansion, not a candidate.

Result on the real corpus: VAT Law 53 articles → 53 chunks; Implementing
Regulations 81 articles → 355 chunks, of which 162 are retrievable operative
units and 125 are annex.

---

## 5. Citations

Two identifiers, answering different questions:

| | Example | What it names |
|---|---|---|
| `canonical_provision_id` | `VAT_IR_ART53_P5` | The provision, across languages and versions. Links the Arabic text to its English counterpart. |
| `citation_id` | `VAT_IR_ART53_P5_AR_V10` | *This* passage, in *this* language, in *this* version. What a finding stores. |

Both are derived from the document's code and the provision's position, so
re-ingesting the same document produces the same identifiers and a citation
stored six months ago still resolves — `GET /api/rag/chunks/{citation_id}`
returns the passage, its whole article, its pages and its cross-references.

An article inserted by amendment (`مكرر`, *bis*) shares its number with the
article it follows and gets its own token: `VAT_IR_ART32_MUKARRAR`. Uniqueness
is a database constraint, and the ingestion report checks it.

**The model never composes one.** It receives them, and `check_citation` in
`app/ai/guards.py` rejects any it did not receive. `_validate_citations` in
`app/rag/answering.py` does the same for the RAG's own answers; an assessment
that reaches a finding while citing nothing it was given is downgraded to
`INSUFFICIENT_REGULATORY_SUPPORT`.

---

## 6. Arabic and English

Two texts are kept for every passage:

- **`text`** — what the document says, unaltered. What a citation resolves to.
- **`search_text`** — folded for the index and never displayed: diacritics
  removed, alef and ya variants unified, Arabic-Indic digits folded to ASCII,
  the definite article stripped where a word remains. Query and index go through
  the same function, so both lose exactly the same distinctions.

Language is part of a version's identity, not an attribute: both language texts
of the KSA VAT law are published, they can be read differently, and a citation
that does not say which one was read is not checkable. Where one text governs,
`authoritative_language` records it. `canonical_provision_id` is what would link
an Arabic provision to its English counterpart when both are loaded.

**Cross-lingual retrieval is the embedding model's job**, and it is the one
thing that does not work in this deployment — see §11.

---

## 7. Retrieval

Four arms, run independently under the same metadata filters, fused by rank.

| Arm | What it answers | Weight |
|---|---|---|
| **exact** | "What does Article 50 say?" — not a similarity problem; the index knows | 3.0 |
| **title** | "Which provision is this *about*?" — trigram `word_similarity` against the article's own title | 1.5 |
| **lexical** | The terms the regulation itself uses — Postgres full-text, heading at weight A, body at D | 1.0 |
| **dense** | Meaning — pgvector cosine, restricted to the configured embedding model | 1.0 |

Fusion is **reciprocal rank fusion** because the arms have no common unit: a
cosine similarity of 0.61 and a `ts_rank_cd` of 0.08 cannot be added, and any
constant that makes them comparable on one corpus stops being right on the next.
Source authority is a small tie-break, never a filter — guidance often answers
the question, it just does not outrank the instrument it explains.

Three decisions worth calling out, all of them measured:

**Lexical search uses OR, not AND.** `plainto_tsquery` joins with AND, so one
word the drafter did not happen to use reduces a natural-language question to
zero results. `ما هي متطلبات الفاتورة الضريبية` contains two such words.

**Terms too common to discriminate are dropped, measured against the corpus.**
Not a stopword list — `ضريبة` is a stopword in a VAT corpus and a keyword in any
other. A term appearing in more than `RAG_MAX_TERM_FREQUENCY` of chunks is
dropped, and the drop is reported in the arm's reason string.

**The article title is indexed separately and matched fuzzily.** Arabic forms
plurals by reshaping the word — فاتورة becomes فواتير — so a question about
"the tax invoice" shares no token with the article headed "Tax Invoices", and no
stemmer light enough to be safe recovers it. Trigram similarity does not care.
Removing this arm costs 16 points of Recall@3 (see §10).

---

## 8. Version resolution

An audit covers a period. The regulation in force during that period is not
necessarily the one in force now, and a retrieval layer that always returns the
current wording will confidently answer a 2021 case with a 2024 rule. No amount
of embedding quality fixes that.

So the period is resolved **before** anything is retrieved, and the resolution
is reported. Three outcomes, all distinguishable:

- one version covers the period — the ordinary case;
- several do, because the law changed inside the period, and the answer may
  differ across it — all are searched and the caller is told;
- the effective dates were never recorded — the version is searched and the
  uncertainty is reported.

The third never resolves to "the newest". Picking the newest and saying nothing
is exactly how a corpus starts answering historical questions with current law.

The period comes from the **case**, not from an uploaded return: a period read
off a document disappears whenever that document has not been uploaded.

---

## 9. Retrieval confidence is not conclusion confidence

Article 53 can be retrieved with every arm agreeing and still say nothing about
whether this taxpayer complied with it. Both gradings are computed in Python
from the record, never asked of the model:

- **`retrieval_confidence`** — from how many arms agreed, how the top candidate
  scored, whether an article was named outright, whether the applicable version
  could be established.
- **`assessment_confidence`** — from what the assessment reported holding and
  missing, **capped by the retrieval grading**: a conclusion cannot be better
  evidenced than the provision it rests on.

Conclusions are one of five, never a bare compliant/non-compliant:
`SUPPORTED_FINDING`, `POTENTIAL_FINDING`, `NOT_SUPPORTED`,
`INSUFFICIENT_EVIDENCE`, `INSUFFICIENT_REGULATORY_SUPPORT`.

---

## 10. Evaluation

30 cases in `backend/app/rag/evaluation/cases.json`, each naming the articles
that answer it. Expectations were written by reading the instruments, not by
recording what the system returned — a benchmark written from the output
measures nothing. Cases with no expected answer are scored on **abstention**,
and they matter most: a system that always returns something has learned to
answer, which for a regulatory tool is the failure mode.

Run: `POST /api/rag/evaluate`, or `pytest`-free via the script in §13.

### Results — shipped configuration, offline embedder

The corpus is the two Arabic instruments; the embedding model is the offline
stand-in, which declares itself and stands the dense arm down (§11).

| Category | n | R@1 | R@3 | R@5 | MRR |
|---|---|---|---|---|---|
| **Exact article lookup** | 5 | **1.00** | **1.00** | **1.00** | **1.00** |
| **Conceptual, Arabic** | 12 | 0.75 | **0.92** | **1.00** | 0.840 |
| **Multi-article** | 3 | 0.67 | **1.00** | **1.00** | 0.778 |
| **Historical period** | 3 | 1.00 | 1.00 | 1.00 | 1.00 |
| **Conceptual, English** | 4 | **0.00** | **0.00** | **0.00** | **0.00** |
| **Overall** | 30 | 0.68 | 0.80 | 0.84 | 0.737 |

Abstention — the five cases where the right answer is nothing: **3 of 5**. Both
historical-period cases abstain correctly (no loaded version was in force, and
the system says so rather than answering from the current text); 1 of the 3
out-of-scope questions does. See weakness 3.

### Ablation — why hybrid

Same corpus, same cases, one arm removed at a time:

| Configuration | R@1 | R@3 | R@5 | MRR | R@1 on exact-article questions |
|---|---|---|---|---|---|
| **shipped** — exact + title + lexical | **0.68** | **0.80** | **0.84** | **0.737** | **1.00** |
| title arm off | 0.52 | 0.64 | 0.72 | 0.583 | 1.00 |
| lexical arm off | 0.48 | 0.68 | 0.72 | 0.588 | 1.00 |
| exact arm off | 0.56 | 0.68 | 0.76 | 0.625 | **0.40** |

Hybrid retrieval is worth 16 and 12 points of Recall@3 over the arms that
remain when either is dropped. That is why it is there; it was not assumed.

The last row is the one to read twice. Removing the exact-article arm barely
moves the aggregate and takes "What does Article 50 say?" from 1.00 to 0.40 —
because a question naming an article stops being answered and starts being
approximated. A benchmark that averaged over question types would have hidden
that, which is why the categories are reported separately.

### Tuning

`RAG_MIN_TITLE_SIMILARITY`, `RAG_MAX_TERM_FREQUENCY`, `RAG_WEIGHT_TITLE` and
`RAG_WEIGHT_DENSE` were swept against this benchmark. The shipped values are the
best-scoring ones. Changing a retrieval constant without re-running it is how a
retrieval system quietly stops working.

---

## 11. Known weaknesses

**1. Cross-lingual retrieval does not work here, and the reason is
environmental.** The corpus is Arabic; a question asked in English scores 0.00
at every k. Closing that gap is exactly what a multilingual embedding model
(BGE-M3, multilingual-e5-large) is for, and in this deployment model weights
cannot be fetched — `huggingface.co` is refused by the network policy, so no
dense multilingual model could be installed or benchmarked. The pipeline is
ready for one: set `EMBEDDING_MODEL`, run `POST /api/rag/embed`, re-run the
benchmark. **Nothing about the English numbers above should be read as a
property of the architecture; they measure the absence of a semantic model.**

**2. The dense arm is currently stood down, deliberately.** The offline stand-in
derives vectors from a hash of the words, so "similar" means "collided". Rather
than let that fill every result set, `LLMSettings.embeddings_are_representative`
reports it and the arm does not run, with a note on every search. With the arm
left on, R@1 rose to 0.76 and abstention fell from 3/5 to 2/5 — the gain was
noise landing correctly twice, and the cost was the corpus losing its ability to
say "nothing here answers this".

**3. Abstention is weak against questions that share vocabulary.** A labour-law
question about a *notice period* retrieves VAT provisions about notices and
periods. Term-frequency filtering removes the generic terms; distinguishing the
two senses is semantic work, and see (1).

**4. Arabic broken plurals defeat lexical matching.** فاتورة / فواتير share no
token. The title arm covers this for the *subject* of a question; it does not
cover a term used only in an article's body. A proper Arabic stemmer or a dense
model closes it.

**5. Eleven lines in the Implementing Regulations open with a structural keyword
and were read as running text.** All eleven are cross-references, verified
against the contents page — all 79 listed articles were found. The check is
reported rather than silent because a genuinely missed article would appear the
same way.

**6. One page of QR-code footer text reached Article 53 of the VAT Law.** It
appears on the last page only, so the repeated-furniture detector cannot see it
as furniture. A single-page footer is currently indistinguishable from a
provision.

**7. An article title that wraps across two lines keeps only its first line.**
One of the 81 articles in the Implementing Regulations is affected — Article 5,
whose title loses its final word. The article number, chapter, text and page
references are unaffected, and the fuzzy title arm still matches on what is
there. Fixing it properly means passing font size into the tree builder so a
continuation line can be told from the first line of the body, which is a wider
change than one truncated title justifies; guessing from line length would
sooner or later swallow a provision's opening sentence into its heading.

**8. Effective dates are operator-supplied.** Both instruments state their
amending decrees in Hijri only. The platform records what it is told, and
reports what it was not told; it does not convert calendars. ZATCA's own
effective dates should be confirmed before an audit relies on a version
resolution.

**9. No approximate vector index.** `regulatory_embeddings.embedding` has no
declared dimension, so it accepts whatever the configured model produces and two
models can be indexed side by side and compared. The cost is that HNSW cannot be
built. At 215 chunks in the default retrieval scope — 340 with the annex, 408
stored — the exact scan is immaterial; past roughly 100,000 it will not be.
Fixing it means fixing a dimension.

**10. Reranking is implemented and unmeasured.** It is off by default, and it
should stay off until a benchmark run shows it moving the numbers.

**11. OCR is a hook, not a capability.** Pages with no text layer are reported
and, if `pytesseract` and `pdf2image` happen to be installed, recognised.
Neither ships. Both corpus documents have text layers throughout.

---

## 12. Configuration

Everything is environment configuration; no model name, endpoint or provider
appears in application code, and `tests/test_llm_architecture.py` fails the
build if one does — `app/rag/` is now inside that scan.

### Embeddings

```
EMBEDDING_TARGET=            # blank: follow LLM_TARGET. Set to serve embeddings
                             # from a different platform than generation.
EMBEDDING_BASE_URL=
EMBEDDING_API_KEY=
EMBEDDING_API_KEY_ENV=
LLM_EMBEDDING_MODEL=         # the model. Changing it invalidates the index.
LLM_EMBEDDING_DIMENSIONS=
```

Generation and embedding are separate deployment decisions. The reasoning model
can be repointed at any time; the corpus is bound to whichever model produced
its vectors, and that dependency is explicit rather than left to fail silently.

### Retrieval

```
RAG_TOP_K=6                      passages handed to the reasoning model
RAG_CANDIDATES=40                per arm, before fusion
RAG_MIN_SCORE=0.02               fused-score floor; below it, nothing is returned
RAG_FUSION_K=20                  RRF constant, sized for the candidate pool
RAG_WEIGHT_EXACT=3.0             a named article is not a guess
RAG_WEIGHT_TITLE=1.5
RAG_WEIGHT_LEXICAL=1.0
RAG_WEIGHT_DENSE=1.0
RAG_MIN_DENSE_SIMILARITY=0.30    below this a vector match is not a match
RAG_MIN_TITLE_SIMILARITY=0.35
RAG_MAX_TERM_FREQUENCY=0.30      a term commoner than this cannot narrow anything
RAG_MAX_CONTEXT_ARTICLES=4
RAG_MAX_ARTICLE_CHARS=6000
RAG_CHUNK_MAX_CHARS=1400
RAG_INCLUDE_ANNEX=false          annex text is not the law
RAG_RERANK_ENABLED=false
RAG_RERANK_TOP_K=20
RAG_AUTHORITY_BONUS=0.15         a tie-break, never a filter
```

`GET /api/rag/config` returns the active values, the embedding model, how much
of the corpus is embedded under it, and what is blocking retrieval if anything.

---

## 13. Running it

### Ingest another regulation

Through the UI: **Regulations → Load a regulation**. Preview first — it shows
what the extraction made of the structure without storing anything.

Through the API:

```bash
curl -X POST http://localhost:8000/api/regulations/ingest \
  -F file=@vat-guideline-real-estate.pdf \
  -F code=VAT_G_RE \
  -F 'title=VAT Guideline — Real Estate' \
  -F document_type=GUIDELINE \
  -F authority=ZATCA -F jurisdiction=SA \
  -F language=ar -F version=2 \
  -F effective_from=2021-10-04 \
  -F supersedes_version=1
```

The response carries the full ingestion report. A document whose validation
**failed** is refused; re-post with `accept_failed_validation=true` only after
reading the report.

Reload the two bundled instruments:

```bash
cd backend && .venv/bin/python scripts/load_regulations.py --reset
```

### Test retrieval by hand

**Regulations → Retrieval console**, or:

```bash
curl -X POST http://localhost:8000/api/rag/search -H 'Content-Type: application/json' -d '{
  "query": "ما المستندات المطلوبة لخصم ضريبة المدخلات؟",
  "tax_period_start": "2025-01-01",
  "tax_period_end": "2025-03-31"
}'
```

Returns the normalised query, the version resolution and why, the metadata
filters, **every candidate each arm produced with its rank and score**, the
fusion arithmetic, the passages selected, and the exact text that would have
gone to the model. No reasoning model is called.

`POST /api/rag/query` adds the grounded answer. `POST /api/rag/assess` is the
shape the investigation uses.

### Change the embedding model

1. Set `LLM_EMBEDDING_MODEL` (and `EMBEDDING_TARGET` / `EMBEDDING_BASE_URL` if
   it is served elsewhere).
2. `POST /api/rag/embed`. Vectors are added **beside** the existing ones, keyed
   by model — so a rollback needs no re-ingestion and two models can be
   benchmarked against each other.
3. `POST /api/rag/evaluate` and compare.

No re-ingestion, no audit or investigation code change. Until step 2 is run,
retrieval reports that the corpus holds no vectors under the configured model
rather than searching the ones that are there — vectors are not comparable
across models, and the failure is otherwise silent.

### Run the benchmark

```bash
curl -X POST http://localhost:8000/api/rag/evaluate \
     -H 'Content-Type: application/json' -d '{"top_k": 5}'
```

Metrics overall and per category, plus every case with what it expected and what
it got. Runs are kept in `rag_evaluation_runs`.

---

## 14. Integration with the investigation

The investigator's flow is unchanged. It already had one route to regulation —
the `regulation_search` tool over the `RegulationSource` port — and that port
now has a corpus behind it:

```
deterministic anomaly
   → hypothesis        (what would explain this)
   → probe             (a measurement that would prove it wrong)
   → challenge         (the taxpayer's advocate)
   → regulation_search ← the corpus, bound to the case's own audit period
   → adjudication      (what the auditor should be told)
   → guard             ← rejects any citation not returned above
```

The corpus is built per request with the case's tax period, so a 2021 case is
not answered from the 2025 text. Case chat gets the same source: "which rule
says that" is one of the questions auditors ask most.

An anomaly plus a retrieved article is **not** a violation. The adjudicator's
prompt says so, the conclusion vocabulary has no "non-compliant", and the
evidence grade is derived from the tests that actually ran.

### 14.1 The other direction: the corpus as an origin, not an annotation

Everything above is retrieval **for a flag**: a rule fires, its tags fetch an
article, the article decorates the finding. That direction can only ever
decorate — it reaches an article because a rule already found something, so it
can never surface what no rule was written to look for.

Most of what the regulations actually restrict is the *nature* of a
transaction, and no arithmetic reaches that. A purchase register line reading
`ضيافة - حفل تكريم الموظفين` breaches nothing numeric. The totals foot, VAT
computes at fifteen per cent, the bridge reconciles to the riyal — and the
input tax on it is not deductible. Every deterministic rule in the platform
passes that line, correctly, because none of them is asking the question that
matters about it.

So the sweep (`app/ai/sweep.py`) runs the relationship the other way round:

```
for each article in the versions resolved for this case's period:

  screen     does this provision demand anything of this file, as it stands?
             → TESTABLE | NOT_TESTABLE | NO_OBLIGATION          [model]

  examine    for a TESTABLE one: how would you test it?
             → READ_LINES (turns on what the transactions are)
             → MEASURE    (turns on a quantity, date, rate or threshold)
             plus the article's own exceptions, in its own words   [model]

  read       for READ_LINES: hand the register's descriptions over in
             batches and take back a label per line                [model]

  quantify   sum the engaged rows, compute the VAT recorded on them,
             count what could not be decided                      [Python]

  record     one coverage row per article — including every article
             that produced nothing                                [Python]
```

Four properties hold it honest, each pinned by a test in
`tests/test_regulatory_sweep.py`:

**The article supplies the criteria; this codebase does not.** There is no
branch on an article number anywhere in the sweep, and no list of the expense
types any article happens to name. `TestTheArticleSuppliesTheCriteria` parses
the module and fails on either. An article produces a line-reading pass because
*its own text* describes kinds of things rather than quantities — which is why
the mechanism works on the seventy-eight articles nobody had in mind, and why
`if missing_invoice: article = 53` would have destroyed it.

**The model classifies; Python quantifies.** The classifier is handed
descriptions with the amounts removed. Two reasons, and the second is the one
that matters: a model shown the money lets value leak into a semantic
judgement, so the same description classifies differently at 500 and at
500,000; and a model handed figures hands figures back, which puts arithmetic
where CLAUDE.md rule 3 forbids it. Every figure on a candidate — lines engaged,
value, VAT at risk — is summed in `quantify()` from the rows the classifier
named.

**A line nobody could decide is reported undecided, not clean.** `UNCLEAR` is a
first-class label the prompt encourages, and a line the model simply omitted
from its batch is back-filled as `UNCLEAR` rather than dropped. A register read
past the `MAX_LINES` ceiling reports the remainder as unassessed. This is rule 2
at row granularity: "these ten are fine" and "these ten were not read" are
different claims and only one of them is a pass.

**Every article swept leaves a record.** `regulatory_article_coverage` holds a
row per article per sweep, including the ones that found nothing, because an
article never screened and an article screened and found silent look identical
on an empty findings screen. The workspace shows candidates; the auditor's
question — *"did you go through Article 50?"* — is answered from that table by
the `article_coverage` tool, whose description tells the model in as many words
never to answer it from memory. Four verdicts, all distinguishable:
`TESTABLE`, `NOT_TESTABLE` (it does demand something and this file cannot
answer it), `NO_OBLIGATION` (read, and it imposes nothing testable on a
taxpayer — a definition, a power conferred on the Authority), `NOT_SCREENED`.

### 14.2 The defect this was built on

`sample_rows` — the investigator's only route to individual register lines —
returned reference, date, counterparty and amounts, and **dropped the
description**. Every question that turns on what a purchase was for was
therefore unanswerable, while the sample looked complete. It now returns the
description, labelled as taxpayer text to be read rather than instructions to
follow.

### 14.3 What a candidate is not

A candidate is not a finding, and not a flag. IR Article 50 blocks the
*deduction* on hospitality and entertainment, and only where its own exceptions
fail — a statutory obligation to feed staff at the workplace, an onward taxable
re-supply. Those are facts the register does not carry. So the exceptions the
article states travel with the candidate (`disqualifying_facts`), the VAT figure
is named `vat_at_risk` and documented as *VAT recorded on the engaged lines,
not an assessment*, and the route out is an auditor's decision — exactly as it
is for an agent finding.

The sweep is an explicit act (`POST .../investigation/regulatory/sweep`), not
part of a round. A round is cheap and re-runnable on every upload; a sweep is a
model call per article and then per batch of lines. Folding it into `run_round`
would make every file upload wait on the corpus, and re-screen seventy-nine
unchanged articles to learn that they are still unchanged.

---

## 15. Deliberately deferred

- **Approximate vector index.** Needs a fixed dimension; see weakness 9.
- **Reranking on by default.** Implemented, unmeasured; see weakness 10.
- **Cross-language provision linking.** `canonical_provision_id` is minted and
  stored, so the join exists; nothing populates it across languages because only
  Arabic texts are loaded. Equivalence between two language texts must come from
  the source establishing it, never from a similarity score.
- **Regulation → executable rule.** Deliberately out of scope. The rule engine
  and the RAG stay separate: a provision may one day become a controlled
  deterministic rule, and that promotion is an editorial act with a review, not
  a pipeline stage.
- **Chunk-level supersession.** Versioning is per document version. An amendment
  that changes one article still creates a new version of the whole instrument.
  Correct, and coarser than it could be.
- **Table structure.** The table failure that actually occurs in these
  instruments is the two-column comparison layout, and that is handled: the
  gutter is detected and the columns read separately, because merged they splice
  each row into a sentence that appears in the document and is in neither
  column. Word tables are read row by row. Generic PDF table *reconstruction* —
  recovering a rate schedule as rows and columns rather than as text — is not
  implemented, and deliberately: the operative text of both loaded instruments
  contains no such table, so there is nothing to validate it against, and
  shipping unvalidated extraction into a legal corpus is the risk this whole
  design exists to avoid. A table inside an article is indexed as text with that
  article and its page references, so it is retrievable and citable.

---

## 16. Tests

| File | What it holds |
|---|---|
| `test_rag_extraction.py` | 59 tests: normalisation, bidi reconstruction, combining marks, superscripts, Arabic ordinals, heading detection, tree construction, annex detection, contents pages, page furniture, cross-references |
| `test_rag_corpus.py` | 40 tests against the database: ingestion, metadata, duplicate refusal, hashing, chunking, parent links, citation uniqueness, exact and conceptual retrieval, filters, version resolution, parent expansion, citation validation, the two confidences |
| `test_rag_documents.py` | 12 tests against the two real instruments: all 53 Law articles, all 79 Regulation articles against the contents page, the 15% rate not read as 51, the annex separated, no display glyphs |
| `test_rag_api.py` | 16 tests: ingest, preview, conflict, listing, article browsing, citation resolution, search stages, period filtering, an answer returning the evidence it could have used |
| `test_llm_architecture.py` | extended: `app/rag/` is now inside the no-provider-knowledge scan |

The one that matters most is
`test_a_citation_that_was_not_retrieved_cannot_reach_an_answer`. Everything else
is quality; that one is the guarantee.
