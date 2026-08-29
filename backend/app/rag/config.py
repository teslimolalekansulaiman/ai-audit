"""Retrieval configuration.

Every number that decides what comes back is here, named, with the reason it
has the value it has. None of them is a constant buried in a query: a
similarity threshold hidden three call frames down is a policy decision nobody
can find, and "0.7 looked about right" is not a defensible basis for what an
auditor is shown.

They are tuned against :mod:`app.rag.evaluation`, and the values that ship are
the ones that scored best there. Changing one and not re-running the benchmark
is how a retrieval system quietly stops working.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

_BACKEND_DIR = Path(__file__).resolve().parent.parent.parent
_ENV_FILES = (_BACKEND_DIR.parent / ".env", _BACKEND_DIR / ".env", Path(".env"))


class RagSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=_ENV_FILES, env_prefix="", extra="ignore")

    # --- what comes back ----------------------------------------------------
    #: Passages handed to the reasoning model. Small: the model has to be able
    #: to say which provision it relied on, and a reader has to be able to check.
    rag_top_k: int = 6
    #: Candidates each retrieval arm produces before they are fused. Larger than
    #: TOP_K on purpose - fusion can only rank what it was given, and the
    #: provision that answers a conceptual question is often the fourth or fifth
    #: hit of one arm and the first of another.
    rag_candidates: int = 40
    #: Articles whose full text may be expanded into the context package.
    rag_max_context_articles: int = 4
    #: Characters of one article's text that may go into the context package.
    #: Beyond this the article is sent as the retrieved part plus its heading.
    rag_max_article_chars: int = 6000

    # --- how relevance is judged --------------------------------------------
    #: Below this fused score a candidate is dropped. Deliberately low: the
    #: honest reading of a fused rank score is "this arm ranked it highly",
    #: not "this is legally relevant", and the second judgement is the
    #: auditor's. Raising it trades recall for a cleaner-looking screen.
    rag_min_score: float = 0.02
    #: Reciprocal-rank-fusion constant. Higher flattens the weighting between
    #: arms; lower lets a first-place hit in one arm dominate. The textbook 60
    #: is for pools of thousands; over forty candidates it compresses every
    #: rank into a band narrower than the threshold, so a rank-1 hit and a
    #: rank-40 hit become indistinguishable.
    rag_fusion_k: int = 20
    #: Per-arm floors. An arm with no floor returns its quota of candidates for
    #: every query, however unrelated - which is how a corpus that should have
    #: said "nothing here answers this" ends up returning its five nearest
    #: passages instead.
    #: Cosine similarity below which a vector match is not a match.
    rag_min_dense_similarity: float = 0.30
    #: Trigram similarity below which an article's title is not the subject of
    #: the question, only a phrase that shares some letters with it.
    rag_min_title_similarity: float = 0.35
    #: A term appearing in more than this share of the corpus cannot narrow
    #: anything and is dropped from the lexical query, with the drop reported.
    rag_max_term_frequency: float = 0.30

    #: Relative weight of each retrieval arm in the fusion.
    rag_weight_dense: float = 1.0
    rag_weight_lexical: float = 1.0
    #: The article-title arm. Weighted above the body arm because an article's
    #: title states its subject, and a question is usually about a subject.
    rag_weight_title: float = 1.5
    #: Exact article lookup is weighted heavily because it is not a guess:
    #: "what does Article 50 say" has a right answer and the index knows it.
    rag_weight_exact: float = 3.0

    # --- reranking ----------------------------------------------------------
    #: Off unless a reranker is configured and evaluation shows it earns its
    #: latency. A second model in the path that does not improve recall is cost
    #: and opacity for nothing.
    rag_rerank_enabled: bool = False
    rag_rerank_top_k: int = 20

    # --- what is eligible ---------------------------------------------------
    #: Annex text - an amendment history reproducing superseded wording - is
    #: indexed but not retrieved unless asked for. It is not the law.
    rag_include_annex: bool = False
    #: Guidance ranks below legislation. Applied as a tie-break on authority,
    #: never as a filter: guidance often answers the question, it just does not
    #: outrank the instrument it explains.
    rag_authority_bonus: float = 0.15

    # --- ingestion ----------------------------------------------------------
    rag_chunk_max_chars: int = 1400

    @property
    def fusion_weights(self) -> dict[str, float]:
        return {
            "dense": self.rag_weight_dense,
            "lexical": self.rag_weight_lexical,
            "title": self.rag_weight_title,
            "exact": self.rag_weight_exact,
        }

    def describe(self) -> dict[str, object]:
        return {
            "top_k": self.rag_top_k,
            "candidates": self.rag_candidates,
            "min_score": self.rag_min_score,
            "fusion_k": self.rag_fusion_k,
            "weights": self.fusion_weights,
            "min_dense_similarity": self.rag_min_dense_similarity,
            "min_title_similarity": self.rag_min_title_similarity,
            "max_term_frequency": self.rag_max_term_frequency,
            "rerank_enabled": self.rag_rerank_enabled,
            "rerank_top_k": self.rag_rerank_top_k,
            "max_context_articles": self.rag_max_context_articles,
            "include_annex": self.rag_include_annex,
            "chunk_max_chars": self.rag_chunk_max_chars,
        }


@lru_cache
def get_rag_settings() -> RagSettings:
    return RagSettings()
