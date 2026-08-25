"""Placeholder for the AI and RAG layer.

Nothing is implemented yet. The intended shape when that work starts:

* ``ingest``    - chunk and embed taxpayer submissions and audit evidence
* ``retrieval`` - similarity search over those chunks (pgvector, same database)
* ``agents``    - assessment helpers that cite retrieved evidence

The database image in ``docker-compose.yml`` already ships the ``vector``
extension so embeddings can live alongside the case data rather than in a
separate store.
"""
