"""The regulatory knowledge layer.

An article-aware retrieval system over ZATCA's VAT instruments, built so that
what it returns can be checked. The stages are separate modules because they
fail differently and are debugged differently:

    parsing/     bytes to ordered lines, including the right-to-left
                 reconstruction Arabic PDFs need
    structure/   lines to a legal tree: chapters, articles, paragraphs
    chunking     the tree to retrieval units, one article at a time
    citations    the identifiers a finding is allowed to cite
    embeddings   the vector gateway, and the binding a corpus is tied to
    indexing     persistence, and the three ways the index is queried
    ingestion    the pipeline, end to end
    validation   what is checked before a document is trusted
    query        reading the question, deterministically
    versioning   which text of the law governed the period
    retrieval    the staged pipeline, with everything it did recorded
    reranking    optional, off until the benchmark says otherwise
    context      what the reasoning model is given
    answering    grounded generation, and the two confidences
    source       the corpus behind the port the investigation already had
    evaluation   the benchmark all of the above is tuned against

Two rules run through all of it. Retrieval and reasoning stay apart: this
package finds provisions and never concludes anything about a taxpayer. And
nothing is invented: an identifier a model was not given cannot reach a
finding, an effective date that was not recorded is reported as unknown, and a
question the corpus does not answer is answered by saying so.
"""

from .answering import Answer, Assessment, Conclusion, Grade
from .config import RagSettings, get_rag_settings
from .context import Package
from .ingestion import IngestionRefused, Metadata, ingest, parse
from .retrieval import Evidence, Request, Result
from .source import CorpusRegulationSource
from .validation import Report, Verdict

__all__ = [
    "Answer",
    "Assessment",
    "Conclusion",
    "CorpusRegulationSource",
    "Evidence",
    "Grade",
    "IngestionRefused",
    "Metadata",
    "Package",
    "RagSettings",
    "Report",
    "Request",
    "Result",
    "Verdict",
    "get_rag_settings",
    "ingest",
    "parse",
]
