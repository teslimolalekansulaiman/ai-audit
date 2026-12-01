#!/usr/bin/env bash
#
# Render the Cloud Run service spec and apply it. Run by the deploy step of
# deploy/cloudbuild.sidecar.yaml, which passes every substitution in as an
# environment variable of the same name without its leading underscore.
#
# A file rather than an inline script because Cloud Build caps a step argument
# at 10,000 characters, and this one grew past it - taking the whole build down
# with an error about "build step 6 arg 1" that says nothing about which step
# or why. It belongs in a file anyway: it is shell, and shell in a YAML string
# is checked by nobody.
set -euo pipefail

if [ -n "${DEV_ACTOR}" ]; then
  echo "WARNING: recording every sign-off as ${DEV_ACTOR}."
fi

OLLAMA_TAG="$(cat /workspace/ollama-tag)"

# Read rather than assumed. A service that does not exist yet, or one
# that has never had IAP, both answer no - which is correct, and is why
# a failed describe is not an error here.
IAP="${IAP}"
if [ "$IAP" = "preserve" ]; then
  IAP=false
  if gcloud run services describe "${SERVICE}" --region "${REGION}" \
       --format='yaml(metadata.annotations)' 2>/dev/null \
       | grep -q "iap-enabled: 'true'"; then
    IAP=true
  fi
  echo "IAP: carrying forward the service's current setting ($IAP)."
fi

# Two independent questions - where generation comes from, where
# embeddings come from - and the sidecar exists only if either answer
# is "here". Written as fragments spliced into the spec below, because
# a heredoc cannot branch and a heredoc terminator cannot be indented.
#
# The indentation of these printf arguments is 8 spaces shallower than
# the identical lines in that heredoc. That is not a mistake: YAML
# strips the block scalar's indent from the heredoc and strips nothing
# from a quoted argument. Matching them by eye yields a spec that fails
# to parse several minutes into a build.
: > /workspace/llm-endpoint.yaml

# Generation is remote when a provider serves it over the network - which is no
# longer the same question as "is a base URL set". Anthropic's SDK reaches its
# own API without one, so a blank LLM_BASE_URL stopped meaning "serve it
# locally" the moment a second target existed.
#
# Asked once here because three later decisions read it and all three were
# wrong while they read the URL: the egress mode (a service on all-traffic
# egress cannot reach a public endpoint), whether the ollama sidecar is
# attached, and whether the model image is built at all. On Anthropic that
# combination attached a multi-gigabyte sidecar to serve nothing, and sent the
# build to fetch weights no revision would reference.
LLM_TARGET="${LLM_TARGET:-openai_compatible}"
if [ "${LLM_TARGET}" = "anthropic" ] || [ -n "${LLM_BASE_URL}" ]; then
  GENERATION_REMOTE=true
else
  GENERATION_REMOTE=false
fi
echo "Generation: ${LLM_TARGET} (remote: ${GENERATION_REMOTE})"

if [ "${LLM_TARGET}" = "anthropic" ]; then
  if [ -z "${LLM_SECRET}" ]; then
    echo "Refusing: LLM_TARGET=anthropic needs a key and _LLM_SECRET names none." >&2
    echo "  read -rs -p 'key: ' K; echo" >&2
    echo "  printf '%s' \"\$K\" | gcloud secrets create eaudit-anthropic-api-key --data-file=-" >&2
    exit 1
  fi
  # No base URL: the SDK reaches Anthropic on its own, and the setting that
  # would override it is ANTHROPIC_GATEWAY_URL - deliberately not named here,
  # because a gateway is the thing this deployment stopped using.
  printf '%s\n' \
    "            - name: ANTHROPIC_API_KEY" \
    "              valueFrom:" \
    "                secretKeyRef:" \
    "                  name: ${LLM_SECRET}" \
    "                  key: latest" \
    >> /workspace/llm-endpoint.yaml
elif [ -n "${LLM_BASE_URL}" ]; then
  if [ -z "${LLM_SECRET}" ]; then
    echo "Refusing: a gateway needs a key and _LLM_SECRET names none." >&2
    echo "  read -rs -p 'key: ' K; echo" >&2
    echo "  printf '%s' \"\$K\" | gcloud secrets create eaudit-llm-api-key --data-file=-" >&2
    exit 1
  fi
  printf '%s\n' \
    "            - name: OPENAI_COMPATIBLE_BASE_URL" \
    "              value: ${LLM_BASE_URL}" \
    "            - name: OPENAI_COMPATIBLE_API_KEY" \
    "              valueFrom:" \
    "                secretKeyRef:" \
    "                  name: ${LLM_SECRET}" \
    "                  key: latest" \
    >> /workspace/llm-endpoint.yaml
else
  # localhost: the containers share a network namespace, so this
  # crosses no network and needs no credential. The placeholder key is
  # required anyway - Ollama checks nothing, but the client refuses to
  # call without one and says "Missing credentials", which reads as a
  # mistake rather than as the client's own requirement.
  printf '%s\n' \
    "            - name: OPENAI_COMPATIBLE_BASE_URL" \
    "              value: http://localhost:11434/v1" \
    "            - name: OPENAI_COMPATIBLE_API_KEY" \
    "              value: ollama-local" \
    >> /workspace/llm-endpoint.yaml
fi

# Embeddings follow generation unless told otherwise, so the same host
# needs no second block - and gets no second credential to rotate.
if [ "${EMBEDDING_BASE_URL}" = "${LLM_BASE_URL}" ] && [ -n "${LLM_BASE_URL}" ]; then
  echo "Embeddings follow generation to ${LLM_BASE_URL}."
elif [ -n "${EMBEDDING_BASE_URL}" ]; then
  EMB_SECRET="${EMBEDDING_SECRET}"
  [ -z "$EMB_SECRET" ] && EMB_SECRET="${LLM_SECRET}"
  if [ -z "$EMB_SECRET" ]; then
    echo "Refusing: embeddings at ${EMBEDDING_BASE_URL} need a key," >&2
    echo "and neither _EMBEDDING_SECRET nor _LLM_SECRET names one." >&2
    exit 1
  fi
  printf '%s\n' \
    "            - name: EMBEDDING_TARGET" \
    "              value: openai_compatible" \
    "            - name: EMBEDDING_BASE_URL" \
    "              value: ${EMBEDDING_BASE_URL}" \
    "            - name: EMBEDDING_API_KEY" \
    "              valueFrom:" \
    "                secretKeyRef:" \
    "                  name: $EMB_SECRET" \
    "                  key: latest" \
    >> /workspace/llm-endpoint.yaml
elif [ "${GENERATION_REMOTE}" = true ]; then
  # Generation has moved and embeddings have not. Pinned explicitly,
  # because left to follow LLM_TARGET they would move too - and every
  # vector already in the corpus would become unreachable by the model
  # now asked to search it. Retrieval returns nothing, and every part
  # of the system reports itself healthy while it does.
  printf '%s\n' \
    "            - name: EMBEDDING_TARGET" \
    "              value: openai_compatible" \
    "            - name: EMBEDDING_BASE_URL" \
    "              value: http://localhost:11434/v1" \
    "            - name: EMBEDDING_API_KEY" \
    "              value: ollama-local" \
    >> /workspace/llm-endpoint.yaml
fi

# The models served beside the application, offered as a choice rather
# than as the configuration. Both endpoints are configured at once and
# the profile below decides which is used, so switching is a row in a
# table instead of six minutes of build.
#
# The credential for each endpoint stays here, in the environment, and
# never goes into LLM_PROFILES: a key in a profile would be a secret in
# a value that a database row selects.
if [ "${LOCAL_MODELS}" = "true" ]; then
  if [ "${LLM_TARGET}" != "openai_compatible" ]; then
    # localhost: the containers share a network namespace, so this
    # crosses no network and needs no credential. The placeholder is
    # required anyway - Ollama checks nothing, but the client refuses to
    # call without one and says "Missing credentials", which reads as a
    # mistake rather than as the client's own requirement.
    printf '%s\n' \
      "            - name: OPENAI_COMPATIBLE_BASE_URL" \
      "              value: http://localhost:11434/v1" \
      "            - name: OPENAI_COMPATIBLE_API_KEY" \
      "              value: ollama-local" \
      >> /workspace/llm-endpoint.yaml
  fi

  # Every role is cleared by name. A role left set would be asked of the
  # local model under the hosted model's id - the switch would appear to
  # work and every call would fail on a model that is not there.
  CLEARED=""
  for ROLE in AUDIT_REASONING DOCUMENT_ANALYSIS RAG_GENERATION REPORT_GENERATION \
              CLASSIFICATION SAMPLE_DRAFTING CASE_CHAT HYPOTHESIS CHALLENGE \
              TRANSLATION; do
    LOWER="$(echo "${ROLE}" | tr '[:upper:]' '[:lower:]')"
    CLEARED="${CLEARED}, \"llm_role_${LOWER}_model\": \"\""
  done

  # The configured models are offered under a name too, and the profile
  # that names them sets nothing: an empty overlay resolves to the
  # environment field for field, so what is deployed gets a name on the
  # screen without its values being written down a second time where
  # they could drift from it.
  PROFILES="{\"${HOSTED_PROFILE_NAME}\": {}"
  PROFILES="${PROFILES}, \"${LOCAL_PROFILE_NAME}\": {"
  PROFILES="${PROFILES}\"llm_target\": \"openai_compatible\""
  PROFILES="${PROFILES}, \"llm_default_model\": \"${LOCAL_GENERATION_MODEL}\""
  PROFILES="${PROFILES}, \"llm_capabilities\": \"${LOCAL_CAPABILITIES}\""
  # What this endpoint will take at once, which is not what the work wants.
  # The sidecar answers one request at a time; the sweep screens twelve
  # batches together because they are independent of each other. Sent twelve,
  # eleven queue, and the round takes as long as the queue rather than as long
  # as the model - which reads as the local models being slow when it is the
  # deployment asking for a parallelism they never had.
  PROFILES="${PROFILES}, \"llm_max_concurrency\": ${LOCAL_MAX_CONCURRENCY}"
  if [ -n "${LOCAL_EMBEDDING_MODEL}" ]; then
    # Embeddings move with it, as a set. The model decides whether retrieval
    # reaches anything - a corpus is found only by a query embedded under the
    # same name - and the batching is a property of this endpoint rather than a
    # preference: the sidecar returns one vector per input, where the gateway
    # returns exactly one however many are sent.
    #
    # Switching to a model the corpus has no vectors under does not fail. The
    # application keeps retrieval where the vectors are and says it did.
    PROFILES="${PROFILES}, \"llm_embedding_model\": \"${LOCAL_EMBEDDING_MODEL}\""
    PROFILES="${PROFILES}, \"embedding_target\": \"openai_compatible\""
    PROFILES="${PROFILES}, \"embedding_base_url\": \"http://localhost:11434/v1\""
    PROFILES="${PROFILES}, \"llm_embedding_batch_size\": ${LOCAL_EMBEDDING_BATCH_SIZE}"
    PROFILES="${PROFILES}, \"llm_embedding_concurrency\": ${LOCAL_EMBEDDING_CONCURRENCY}"
  fi
  PROFILES="${PROFILES}${CLEARED}}}"

  printf '%s\n' \
    "            - name: LLM_PROFILES" \
    "              value: '${PROFILES}'" \
    >> /workspace/llm-endpoint.yaml
  echo "Offering local models as '${LOCAL_PROFILE_NAME}' beside '${HOSTED_PROFILE_NAME}'."
fi

# A gateway offered beside whatever this deployment is configured as.
#
# The mirror image of the block above: there, hosted models are configured and
# the sidecar is the alternative; here the sidecar is configured and a gateway
# is the alternative. The machinery is the same because a profile moves
# llm_target, and each target carries its own endpoint in the environment.
#
# HUMAIN is that second endpoint, not a second provider: with
# HUMAIN_PROTOCOL=openai it builds the same LiteLLM adapter openai_compatible
# builds. Using openai_compatible for both was the obvious thing and does not
# work - one target has one base URL, a profile may not move it, and a profile
# may never carry the credential that would distinguish them.
if [ -n "${REMOTE_PROFILE_NAME}" ]; then
  if [ -z "${REMOTE_BASE_URL}" ]; then
    echo "Refusing: ${REMOTE_PROFILE_NAME} is offered and names no base URL." >&2
    exit 1
  fi
  if [ -z "${REMOTE_SECRET}" ]; then
    echo "Refusing: ${REMOTE_PROFILE_NAME} reaches ${REMOTE_BASE_URL} over the" >&2
    echo "network and names no secret to authenticate with." >&2
    exit 1
  fi
  if [ -z "${HOSTED_PROFILE_NAME}" ]; then
    echo "Refusing: a gateway is offered and the configured models have no" >&2
    echo "name, so the screen would offer one choice and nothing to go back to." >&2
    exit 1
  fi

  # The credential is here, in the environment, and never in LLM_PROFILES: a
  # key in a profile would be a secret in a value that a database row selects.
  printf '%s\n' \
    "            - name: HUMAIN_BASE_URL" \
    "              value: ${REMOTE_BASE_URL}" \
    "            - name: HUMAIN_PROTOCOL" \
    "              value: openai" \
    "            - name: HUMAIN_API_KEY" \
    "              valueFrom:" \
    "                secretKeyRef:" \
    "                  name: ${REMOTE_SECRET}" \
    "                  key: latest" \
    >> /workspace/llm-endpoint.yaml

  # Every role cleared by name, for the reason the block above clears them: a
  # role left naming the sidecar's model would ask the gateway for gemma3:4b,
  # the switch would appear to work, and every call would fail on a model that
  # is not there.
  CLEARED=""
  for ROLE in AUDIT_REASONING DOCUMENT_ANALYSIS RAG_GENERATION REPORT_GENERATION \
              CLASSIFICATION SAMPLE_DRAFTING CASE_CHAT HYPOTHESIS CHALLENGE \
              TRANSLATION; do
    LOWER="$(echo "${ROLE}" | tr '[:upper:]' '[:lower:]')"
    CLEARED="${CLEARED}, \"llm_role_${LOWER}_model\": \"\""
  done

  PROFILES="{\"${HOSTED_PROFILE_NAME}\": {}"
  PROFILES="${PROFILES}, \"${REMOTE_PROFILE_NAME}\": {"
  PROFILES="${PROFILES}\"llm_target\": \"humain\""
  PROFILES="${PROFILES}, \"llm_default_model\": \"${REMOTE_GENERATION_MODEL}\""
  PROFILES="${PROFILES}, \"llm_capabilities\": \"${REMOTE_CAPABILITIES}\""
  PROFILES="${PROFILES}, \"llm_max_output_tokens\": ${REMOTE_MAX_OUTPUT_TOKENS}"
  PROFILES="${PROFILES}, \"llm_max_concurrency\": ${REMOTE_MAX_CONCURRENCY}"
  # Embeddings are deliberately absent, and absent is what keeps retrieval
  # working. The corpus is found only by a query embedded under the model that
  # produced its vectors; naming an embedding field here would move retrieval
  # to a model the corpus has nothing under, and it would return no passages
  # with every component reporting healthy. The sidecar keeps them.
  PROFILES="${PROFILES}${CLEARED}}}"

  printf '%s\n' \
    "            - name: LLM_PROFILES" \
    "              value: '${PROFILES}'" \
    >> /workspace/llm-endpoint.yaml
  echo "Offering ${REMOTE_BASE_URL} as '${REMOTE_PROFILE_NAME}' beside '${HOSTED_PROFILE_NAME}'."
  echo "Retrieval stays on ${EMBEDDING_MODEL} either way."
fi

# Chosen from where the models are, because the two cannot disagree:
# a remote endpoint with all-traffic egress is a service that cannot
# reach it.
EGRESS="${VPC_EGRESS}"
if [ -z "$EGRESS" ]; then
  # A profile counts, and this is the case that would be missed. A deployment
  # serving everything from the sidecar reaches nothing public and is given
  # all-traffic, which routes every packet through a VPC that has no Cloud NAT.
  # Offer a gateway beside it and the switch takes, the screen agrees, and
  # every call fails with "[Errno 101] Network is unreachable" - the failure
  # this file already carries a warning about for generation, arriving by a
  # route the warning did not cover. Egress is fixed at deploy time, so no
  # profile can correct it afterwards.
  if [ "${GENERATION_REMOTE}" = true ] || [ -n "${EMBEDDING_BASE_URL}" ] \
     || [ -n "${REMOTE_BASE_URL}" ]; then
    EGRESS=private-ranges-only
  else
    EGRESS=all-traffic
  fi
fi
echo "VPC egress: $EGRESS"

# The sidecar, only where something local is still asked for.
: > /workspace/ollama-container.yaml
if [ "${GENERATION_REMOTE}" != true ] || [ -z "${EMBEDDING_BASE_URL}" ] \
   || [ "${LOCAL_MODELS}" = "true" ]; then
  if [ "${LOCAL_MODELS}" = "true" ] && [ "${GENERATION_REMOTE}" = true ]; then
    echo "Sidecar: standing by, for the profile that uses it."
  elif [ "${GENERATION_REMOTE}" = true ]; then
    echo "Sidecar: serving embeddings."
  else
    echo "Sidecar: serving generation and embeddings."
  fi
  printf '%s\n' \
    "        # No ports. Reached on localhost by the container above." \
    "        - name: ollama" \
    "          image: ${REGION}-docker.pkg.dev/${PROJECT_ID}/${REPO}/${OLLAMA_IMAGE}:$OLLAMA_TAG" \
    "          env:" \
    "            - name: OLLAMA_HOST" \
    "              value: 0.0.0.0:11434" \
    "            - name: OLLAMA_KEEP_ALIVE" \
    "              value: \"-1\"" \
    "            - name: OLLAMA_NUM_PARALLEL" \
    "              value: \"${OLLAMA_PARALLEL}\"" \
    "            - name: OLLAMA_CONTEXT_LENGTH" \
    "              value: \"${CONTEXT_LENGTH}\"" \
    "          resources:" \
    "            limits:" \
    "              cpu: \"${OLLAMA_CPU}\"" \
    "              memory: ${OLLAMA_MEMORY}" \
    > /workspace/ollama-container.yaml
else
  echo "No sidecar: nothing is served locally."
fi

cat > /workspace/service.yaml <<YAML
apiVersion: serving.knative.dev/v1
kind: Service
metadata:
  name: ${SERVICE}
  annotations:
    run.googleapis.com/ingress: all
    run.googleapis.com/iap-enabled: "$IAP"
spec:
  template:
    metadata:
      annotations:
        autoscaling.knative.dev/minScale: "0"
        autoscaling.knative.dev/maxScale: "${MAX_INSTANCES}"
        run.googleapis.com/cloudsql-instances: ${SQL_INSTANCE}
        run.googleapis.com/network-interfaces: '[{"network":"${NETWORK}","subnetwork":"${SUBNET}"}]'
        run.googleapis.com/vpc-access-egress: $EGRESS
    spec:
      serviceAccountName: ${RUN_SA}
      containerConcurrency: ${CONCURRENCY}
      # An hour, because an investigation round is a request that runs for
      # minutes rather than milliseconds: it sweeps the registers, reads the
      # bank narratives and the purchase descriptions, screens the regulatory
      # corpus and then reasons about every signal it raised. Each of those is
      # model calls, and on this deployment they are model calls on a CPU - the
      # article sweep alone has taken eight minutes, which is why
      # LLM_TIMEOUT_SECONDS below allows 480 for a single one.
      #
      # It was 600, and 600 is smaller than one round. A round that did all of
      # its work was killed mid-flight and answered 504, with no exception type
      # and no reference to look up, because nothing in the application had
      # failed - the request was simply still running when the platform gave up
      # on it.
      #
      # `cloudbuild.single.yaml` raised its own ceiling to 3600 for exactly this
      # and said so in a comment. This is the deployment that actually serves
      # the product, and it kept the number that had already been identified as
      # the fault.
      #
      # The ceiling is not the fix and is not treated as one. What made a
      # timeout expensive was losing everything the round had paid for; the
      # round now commits the deterministic half before any model is called and
      # each enrichment phase as it finishes, so being interrupted costs the
      # unfinished phase rather than the whole run. This number only has to be
      # larger than a round that is allowed to keep its work.
      timeoutSeconds: 3600
      containers:
        # The only container with a port. Cloud Run routes ingress here.
        - name: app
          image: ${REGION}-docker.pkg.dev/${PROJECT_ID}/${REPO}/${SERVICE}:${SHORT_SHA}
          ports:
            - containerPort: 8080
          env:
            - name: DATABASE_URL
              valueFrom:
                secretKeyRef:
                  name: ${DB_SECRET}
                  key: latest
            # One protocol, two possible hosts. Nothing above app/llm/
            # knows which is serving, which is the point of the adapter
            # layer - and why pointing this at HUMAIN later is this
            # same setting rather than a change to any agent.
            - name: LLM_TARGET
              value: ${LLM_TARGET}
            __LLM_ENDPOINT__
            # Generation. Every role that is not embeddings resolves to
            # this unless an operator overrides that role by name.
            - name: LLM_DEFAULT_MODEL
              value: "${GENERATION_MODEL}"
            # Embeddings, and not the same model. Set to the model that
            # produced the corpus vectors; changing it strands them.
            - name: LLM_EMBEDDING_MODEL
              value: "${EMBEDDING_MODEL}"
            - name: LLM_CAPABILITIES
              value: "${CAPABILITIES}"
            # Only honoured where LLM_CAPABILITIES also names reasoning_controls;
            # otherwise it is dropped before the call and the omission traced.
            - name: LLM_REASONING_EFFORT
              value: "${REASONING_EFFORT}"
            # Audit reasoning. Blank: the default model serves it.
            - name: LLM_ROLE_AUDIT_REASONING_MODEL
              value: "${REASONING_MODEL}"
            # Document analysis. Blank: the default model serves it.
            - name: LLM_ROLE_DOCUMENT_ANALYSIS_MODEL
              value: "${READING_MODEL}"
            # Answering from retrieved regulation. Blank: the default model serves it.
            - name: LLM_ROLE_RAG_GENERATION_MODEL
              value: "${RAG_MODEL}"
            # Drafting prose an auditor signs. Blank: the default model serves it.
            - name: LLM_ROLE_REPORT_GENERATION_MODEL
              value: "${REPORT_MODEL}"
            # Inventing sample material. Blank: the default model serves it.
            - name: LLM_ROLE_SAMPLE_DRAFTING_MODEL
              value: "${DRAFTING_MODEL}"
            # Applying criteria to register lines. Blank: the default serves it.
            - name: LLM_ROLE_CLASSIFICATION_MODEL
              value: "${CLASSIFY_MODEL}"
            # Answering an auditor's question about a case, with the arithmetic
            # recomputed and four guards over the answer. Blank: the default.
            - name: LLM_ROLE_CASE_CHAT_MODEL
              value: "${CHAT_MODEL}"
            # Proposing explanations for a flag. Blank: the default serves it.
            - name: LLM_ROLE_HYPOTHESIS_MODEL
              value: "${HYPOTHESIS_MODEL}"
            # Arguing a hypothesis is wrong. Blank: the default serves it.
            - name: LLM_ROLE_CHALLENGE_MODEL
              value: "${CHALLENGE_MODEL}"
            # Putting the email an auditor is writing into Arabic, its figures
            # checked in Python. Blank: the default serves it.
            - name: LLM_ROLE_TRANSLATION_MODEL
              value: "${TRANSLATE_MODEL}"
            - name: LLM_CONTEXT_WINDOW
              value: "${CONTEXT_LENGTH}"
            - name: LLM_MAX_OUTPUT_TOKENS
              value: "${MAX_OUTPUT_TOKENS}"
            - name: LLM_EMBEDDING_DIMENSIONS
              value: "${EMBEDDING_DIMENSIONS}"
            - name: LLM_EMBEDDING_BATCH_SIZE
              value: "${EMBEDDING_BATCH_SIZE}"
            - name: LLM_EMBEDDING_CONCURRENCY
              value: "${EMBEDDING_CONCURRENCY}"
            # Generation on CPU is minutes, not seconds, and the timeout
            # has to allow for it - an answer abandoned at 180s looks to
            # the auditor like a model that cannot answer. Kept under
            # timeoutSeconds above, so the platform's own limit is what
            # ends a genuinely stuck call.
            - name: LLM_TIMEOUT_SECONDS
              value: "480"
            - name: DEV_ACTOR
              value: "${DEV_ACTOR}"
          # Per-container CPU must be a fraction up to 1, or one of
          # 1, 2, 4, 6, 8 - not any integer, and the instance total is
          # bound by the same list.
          resources:
            limits:
              cpu: "${APP_CPU}"
              memory: ${APP_MEMORY}
        __OLLAMA_CONTAINER__
YAML

# An empty serviceAccountName is invalid; the default account is what an
# unconfigured project has, and is expressed by omitting the field.
if [ -z "${RUN_SA}" ]; then
  sed -i '/serviceAccountName:/d' /workspace/service.yaml
fi

# Off is the absence of the annotation, not the annotation saying false.
# Removing it is what `--no-iap` does, and it is the state every service
# that has never had IAP is already in.
if [ "$IAP" != "true" ]; then
  sed -i '/iap-enabled:/d' /workspace/service.yaml
fi

# Spliced rather than branched inside the heredoc, which cannot: one
# of two fragments, written at the indentation of the env list it
# joins. A secret is referenced by name, so no key value appears in
# the rendered spec, in this build's log, or anywhere on disk.
sed -i -e '/__LLM_ENDPOINT__/{r /workspace/llm-endpoint.yaml' -e 'd}' \
  -e '/__OLLAMA_CONTAINER__/{r /workspace/ollama-container.yaml' -e 'd}' \
  /workspace/service.yaml

cat /workspace/service.yaml
gcloud run services replace /workspace/service.yaml \
  --region "${REGION}" --quiet

