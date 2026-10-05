# The regulatory corpus

The instruments the platform retrieves from. They are kept in the repository so
an ingestion is reproducible: the evaluation dataset in
`backend/app/rag/evaluation/cases.json` names articles of *these* documents, and
a benchmark scored against a different file is not comparable.

| File | Instrument | Language | Version |
|---|---|---|---|
| `vat-law-ar.pdf` | نظام ضريبة القيمة المضافة - VAT Law, Royal Decree M/113 as amended by M/52 and Royal Order A/638 | Arabic | 53 articles |
| `vat-implementing-regulations-ar.pdf` | اللائحة التنفيذية لنظام ضريبة القيمة المضافة - VAT Implementing Regulations, tenth version | Arabic | 79 articles plus two inserted by amendment |

Both are the Arabic texts, which are the authoritative ones. Neither carries an
English text, and that is visible in the benchmark: questions asked in English
score far below the same questions asked in Arabic, because closing that gap is
the job of the embedding model rather than of anything in the pipeline. See
`docs/REGULATORY-RAG.md`.

Loading them is `backend/scripts/load_regulations.py`, or the **Regulations → Load a
regulation** screen. The effective dates are entered by the operator: both
documents state their amending instruments in Hijri, and the platform records
what it is told rather than converting dates itself.
