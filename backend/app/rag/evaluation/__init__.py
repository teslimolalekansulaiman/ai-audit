"""Measuring whether the right provision came back.

The question this answers is not whether the assistant sounds knowledgeable. It
is whether, for a question with a known answer in the corpus, the provision
that answers it appeared in the results - and where.

That distinction is the whole reason this package exists. A fluent answer built
on the wrong article is the failure mode of every legal RAG system, it is
invisible to anyone reading the answer, and it is trivially visible here.
"""

from .runner import METRICS, load_cases, run

__all__ = ["METRICS", "load_cases", "run"]
