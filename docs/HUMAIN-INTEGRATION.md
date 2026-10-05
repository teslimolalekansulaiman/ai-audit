# HUMAIN integration

HUMAIN is the mandatory production target. This document records what the
platform already handles, and what must still be obtained from HUMAIN before
production deployment.

**Nothing on this page is invented.** Every value that HUMAIN has not supplied
is marked `PENDING`. No placeholder has been guessed and written into the code.

---

## 1. Current status

| Area | Status |
| --- | --- |
| Provider-agnostic architecture | Done |
| Model selection by logical role | Done, configuration-driven |
| Capability declaration and enforcement | Done |
| Execution traceability | Done |
| HUMAIN Path A (OpenAI-compatible endpoint) | **Implemented and tested** against a stub server; needs only real values |
| HUMAIN Path B (HUMAIN-native contract) | Adapter and transport in place; request/response mapping `PENDING` HUMAIN's schema |
| Which path applies | `PENDING` - see item 1 below |

---

## 2. Information required from HUMAIN

### Interface and connection

| # | Item | Needed for | Status |
| --- | --- | --- | --- |
| 1 | **API protocol** - is the model exposed over an OpenAI-compatible API, or a HUMAIN-specific one? | Decides Path A vs Path B | `PENDING` |
| 2 | **Base URL** of the inference endpoint | `HUMAIN_BASE_URL` | `PENDING` |
| 3 | **Authentication method** - header name, scheme, token format; or OAuth/mTLS if not a static key | `HUMAIN_API_KEY`, `HUMAIN_AUTH_HEADER`, `HUMAIN_AUTH_SCHEME` | `PENDING` |
| 4 | **API version** parameter, if the endpoint is versioned | `HUMAIN_API_VERSION` | `PENDING` |
| 5 | **Request and response schema** (Path B only) | The four mapping functions in `app/llm/adapters/humain.py` | `PENDING` |
| 6 | **Endpoint paths** for completions and embeddings (Path B only) | `HUMAIN_COMPLETIONS_PATH`, `HUMAIN_EMBEDDINGS_PATH` | `PENDING` |

### Models

| # | Item | Needed for | Status |
| --- | --- | --- | --- |
| 7 | **Available model / deployment identifiers** | `HUMAIN_MODEL` and the per-role overrides | `PENDING` |
| 8 | **Embedding model availability** and its identifier | `LLM_EMBEDDING_MODEL` | `PENDING` |
| 9 | **Embedding vector dimensions** | `LLM_EMBEDDING_DIMENSIONS`, pgvector column width | `PENDING` |
| 10 | **Context window** per model | `LLM_CONTEXT_WINDOW`; enforced against agent requirements | `PENDING` |
| 11 | **Maximum output tokens** per model | `LLM_MAX_OUTPUT_TOKENS` | `PENDING` |

### Capabilities

Each of these maps to a value in `LLM_CAPABILITIES`. An agent that requires a
capability the configured model does not declare fails explicitly - it does not
silently degrade.

| # | Capability | `LLM_CAPABILITIES` value | Status |
| --- | --- | --- | --- |
| 12 | Structured / JSON output | `json_output` | `PENDING` |
| 13 | Function / tool calling | `tool_calling` | `PENDING` |
| 14 | Vision | `vision` | `PENDING` |
| 15 | Document understanding | `document_understanding` | `PENDING` |
| 16 | Streaming | `streaming` | `PENDING` |
| 17 | Reasoning controls | `reasoning_controls` | `PENDING` |
| 18 | Temperature support and accepted range | `temperature` | `PENDING` |
| 19 | Other supported inference parameters (top_p, penalties, stop sequences) | per-role overrides | `PENDING` |

### Operational

| # | Item | Needed for | Status |
| --- | --- | --- | --- |
| 20 | **Rate limits** - requests/min, tokens/min, concurrency | `LLM_MAX_RETRIES`, batching in RAG ingestion | `PENDING` |
| 21 | **Timeout constraints** - server-side maximum request duration | `LLM_TIMEOUT_SECONDS` | `PENDING` |
| 22 | **Retry guidance** - which status codes are retryable, backoff expectations | Retry policy | `PENDING` |
| 23 | **Data residency** - where prompts and completions are processed and stored | ZATCA data-handling compliance | `PENDING` |
| 24 | **Logging / data retention** - what HUMAIN retains, for how long, and whether it can be disabled | Taxpayer confidentiality | `PENDING` |
| 25 | **Network requirements** - public internet, VPN, or private endpoint / peering | Deployment networking | `PENDING` |
| 26 | **TLS / certificate requirements** - private CA, client certificates, pinning | Transport configuration | `PENDING` |

> Items 23 and 24 are the ones to resolve early. This platform processes
> taxpayer data, so where prompts are processed and what is retained affects
> whether audit evidence may be sent at all - not merely how the client is
> configured.

---

## 3. What happens when the information arrives

### If HUMAIN is OpenAI-compatible (Path A)

**No code changes.** Set the environment and deploy:

```bash
LLM_TARGET=humain
HUMAIN_PROTOCOL=openai
HUMAIN_BASE_URL=<item 2>
HUMAIN_API_KEY=<item 3>
HUMAIN_MODEL=<item 7>
LLM_EMBEDDING_MODEL=<item 8>
LLM_CAPABILITIES=<items 12-18>
LLM_CONTEXT_WINDOW=<item 10>
```

This path is already exercised by `tests/test_openai_compatible_endpoint.py`,
which runs the agents against a stub OpenAI-compatible server and asserts that
base URL, model id, credentials, custom headers and inference parameters all
reach the wire from configuration alone.

### If HUMAIN uses its own contract (Path B)

Set `HUMAIN_PROTOCOL=native` and implement four functions in
`app/llm/adapters/humain.py`:

- `_build_completion_payload`
- `_parse_completion_response`
- `_build_embedding_payload`
- `_parse_embedding_response`

They currently raise `PendingHumainSpecification`. The surrounding transport -
URL construction, authentication header, timeout, retries - is already
configuration-driven.

**No other file in the repository changes.** Not the VAT audit agents, not the
investigation workflows, not the RAG orchestration, not the prompts, not the
regulatory logic, not the report generation, not the frontend. This is enforced
by `tests/test_llm_architecture.py`, which fails if a HUMAIN reference appears
in code outside `app/llm/`.

---

## 4. Open decisions for us, not HUMAIN

| Decision | Note |
| --- | --- |
| Role-to-model mapping | Every logical role may start on one HUMAIN model and be split later without code change. Needs item 7 first. |
| Vector store | RAG currently uses an in-memory store. Production target is pgvector in the existing database; the `vector` extension already ships in the compose image. Needs item 9 for the column width. |
| Fallback model | `LLM_FALLBACK_MODEL` is supported but unset. Whether a second HUMAIN deployment should back the primary is a resilience decision, pending item 7. |
| Config endpoint exposure | `GET /api/llm/config` returns the redacted configuration and should sit behind authentication once the API has any. |

---

## 5. Configuration reference

All variables are listed with empty values in [`.env.example`](../.env.example).
Secrets may be supplied directly (`HUMAIN_API_KEY`) or by naming the variable
that holds them (`HUMAIN_API_KEY_ENV`), so a secret manager can inject the value
without it appearing in any committed file.
