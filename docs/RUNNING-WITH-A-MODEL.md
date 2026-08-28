# Running the AI features against a real model

The platform ships pointed at an offline stand-in, so every AI capability
degrades to something honest and nothing needs credentials to demo. This is how
to point it at a real model instead, and what to expect from each option.

Connecting one is configuration. There is no code change and no code branch:
`LLM_TARGET` selects an adapter, everything else is passed through it, and the
architecture tests fail the build if a provider name, a model name or a URL
appears above the adapter layer.

Check what is live at any point with:

```
GET /api/llm/readiness
```

It reports each AI capability, whether it is available, what is missing if not,
and what happens instead. On the shipped default every capability reports
`available: false` with a reason — which is the point, because a platform whose
AI is switched off looks identical to one whose AI does nothing.

---

## Option 1 — a hosted model (recommended for judging quality)

Any host speaking the OpenAI protocol. Anthropic exposes one alongside its own
API:

```bash
LLM_TARGET=openai_compatible
OPENAI_COMPATIBLE_BASE_URL=https://api.anthropic.com/v1
OPENAI_COMPATIBLE_API_KEY=<your key>
LLM_DEFAULT_MODEL=<a Claude model id>
LLM_CAPABILITIES=json_output,tool_calling,temperature
```

Put these in `.env`, which is gitignored. Never commit a key.

## Option 2 — Ollama on your own machine (free, good for proving the plumbing)

Ollama speaks the same protocol, so the platform cannot tell the difference.

```bash
# 1. Install Ollama, then pull a model. Bigger is markedly better here:
#    the investigator has to emit a probe spec as structured JSON, which is
#    where small models fall over first.
ollama pull qwen2.5:14b        # or llama3.1:8b if RAM is tight

# 2. Point the backend at it. Ollama ignores the key but the field is required.
LLM_TARGET=openai_compatible
OPENAI_COMPATIBLE_BASE_URL=http://127.0.0.1:11434/v1
OPENAI_COMPATIBLE_API_KEY=ollama
LLM_DEFAULT_MODEL=qwen2.5:14b
LLM_CAPABILITIES=json_output,temperature
LLM_TIMEOUT_SECONDS=180        # CPU inference over a case snapshot is slow
```

This must run on the same machine as the backend, or somewhere the backend can
reach. Ollama on a laptop is not reachable from a cloud container.

### What a local model will and will not tell you

It will tell you the plumbing works end to end against real generated text:
whether the investigator's JSON parses, whether the probe specs it authors are
valid, whether the guards fire on real output, whether the challenger produces
a genuine alternative rather than a restatement.

It will not tell you whether the investigation is any *good*. That is a
judgement about the model, and a 7B model scoring badly on the eval says nothing
about the platform. Use a local model to prove it runs; use a frontier model to
find out whether it is worth running.

---

## Scoring it

The demo pack plants sixteen defects and records what each one is, which makes
it a ground truth the platform did not write for itself.

```bash
cd backend
pytest tests/eval -m eval -s
```

Reports what was found, what was missed, and what was raised that nothing
planted. That last number matters most: an assistant raising plausible
non-issues costs more attention than it saves. There is deliberately no pass
threshold — any number picked before seeing a real run would be arbitrary, and
the first response to a failing arbitrary threshold is to lower it.

Skipped entirely when no model is configured, because a green tick on an
unmeasured run is worse than a skip.

## Notes on smaller models

The AI layer is built to survive them, but they need help:

- **Declare `json_output`** in `LLM_CAPABILITIES`. Without it the platform
  refuses the call rather than hoping — a capability an agent needs and the
  model does not declare fails loudly rather than degrading the audit silently.
- **Fenced and prefaced answers are handled.** A model that returns
  ` ```json … ``` `, or opens with "Here is the JSON:", is read correctly.
  What is not repaired is malformed JSON: that is treated as a refusal, because
  a guessed-at value entering an audit file is the failure this whole layer is
  arranged to prevent.
- **Raise `LLM_TIMEOUT_SECONDS`.** The case snapshot is a few thousand tokens
  and CPU prompt processing is slow.
- **Expect the investigator to be the hardest stage.** It has to author a probe
  spec against a fixed vocabulary. An invalid spec is refused by the engine and
  the hypothesis is recorded as untested — correct behaviour, but a small model
  will hit it often.
